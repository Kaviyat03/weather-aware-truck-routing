import json
import logging
import ssl
from collections import deque
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.client import HTTPException
from math import ceil, isfinite
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode

import truststore
from django.conf import settings
from django.core.cache import caches
from django.views.decorators.debug import sensitive_variables

from .provider_http import open_https, read_json, read_payload


logger = logging.getLogger(__name__)
SECONDS_PER_HOUR = 3600
SLIDER_HOURS = 48
MAX_FORECAST_DAYS = 16
MILLIMETERS_PER_INCH = Decimal('25.4')
CENTIMETERS_PER_INCH = Decimal('2.54')
CONNECT_TIMEOUT_SECONDS = 8
READ_TIMEOUT_SECONDS = 20
FIRST_BATCH_ATTEMPT_SECONDS = 18
FORECAST_BUDGET_SECONDS = 36
MAX_ATTEMPTS = 3
MAX_INLINE_RETRY_DELAY = 2
TRANSIENT_STATUSES = {408, 500, 502, 503, 504}
RATE_LIMIT_COOLDOWNS = {'concurrency': 60, 'minute': 60, 'hour': 3600, 'day': 86_400, 'month': 86_400, 'unknown': 60}
_upstream_lock = Lock()

HOURLY_FIELDS = (
    'wind_speed_mph', 'rain_inches_per_hour', 'snowfall_inches_per_hour', 'temperature_f', 'weather_code',
)
ESSENTIAL_FIELDS = HOURLY_FIELDS[:3]
PROVIDER_UNITS = {
    'wind_speed_10m': ('mp/h', 'mph'),
    'rain': ('mm',),
    'showers': ('mm',),
    'snowfall': ('cm',),
    'temperature_2m': ('°F',),
    'weather_code': ('wmo code',),
}
ISSUE_MESSAGES = {
    'forecast_timeout': 'Open-Meteo timed out. Some forecasts may be unavailable.',
    'forecast_rate_limited': 'Open-Meteo reached its request limit. Some forecasts may be unavailable.',
    'forecast_provider_error': 'Open-Meteo could not return some forecasts.',
    'forecast_horizon': 'One or more checkpoints fall beyond the forecast window.',
    'forecast_incomplete': 'Some checkpoints lack wind, rainfall, or snowfall forecasts at their ETA.',
}


class ForecastError(Exception):
    def __init__(self, code, *, retryable=False, retry_after=None, rate_window='unknown'):
        super().__init__(code)
        self.retryable = retryable
        self.retry_after = retry_after
        self.rate_window = rate_window


def _retry_after_seconds(headers):
    value = (headers.get('Retry-After') or '').strip() if headers is not None else ''
    if not value:
        return None
    if value.isascii() and value.isdecimal():
        return int(value) if len(value) <= 12 else None
    try:
        date = parsedate_to_datetime(value)
        return max(0, ceil((date - datetime.now(UTC)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return None


def _rate_limit_window(error):
    # Log only a fixed category. Provider bodies and headers can echo request details.
    try:
        data = json.loads(read_payload(error, 4096))
        reason = data.get('reason') if isinstance(data, dict) else None
    except (OSError, HTTPException, EOFError, ValueError):
        return 'unknown'
    if isinstance(reason, str):
        reason = reason.strip().lower()
        if reason.startswith('too many concurrent requests'):
            return 'concurrency'
        for prefix, window in (('minutely', 'minute'), ('hourly', 'hour'), ('daily', 'day'), ('monthly', 'month')):
            if reason.startswith(f'{prefix} api request limit exceeded'):
                return window
    return 'unknown'


def _utc(timestamp):
    return datetime.fromtimestamp(timestamp, UTC).isoformat().replace('+00:00', 'Z')


def forecast_hour(eta):
    """Use the hour ending at or immediately after the ETA for precipitation totals."""
    return ceil(eta.timestamp() / SECONDS_PER_HOUR) * SECONDS_PER_HOUR


def forecast_horizon(now):
    """The exclusive UTC boundary of the provider's maximum calendar-day window."""
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + timedelta(days=MAX_FORECAST_DAYS)


def _number(series, index, *, allow_negative=False):
    if index < len(series):
        value = series[index]
        if type(value) in (int, float) and isfinite(value) and (allow_negative or value >= 0):
            return value
    return None


def _hourly_forecast(location):
    hourly = location.get('hourly')
    units = location.get('hourly_units')
    if not isinstance(hourly, dict) or not isinstance(units, dict) or location.get('utc_offset_seconds') != 0:
        return {}

    timestamps = hourly.get('time')
    if not isinstance(timestamps, list):
        return {}
    series = {
        key: hourly[key] if units.get(key) in expected and isinstance(hourly.get(key), list) else []
        for key, expected in PROVIDER_UNITS.items()
    }
    hours = {}
    for index, timestamp in enumerate(timestamps):
        if type(timestamp) is not int or timestamp % SECONDS_PER_HOUR:
            continue
        wind = _number(series['wind_speed_10m'], index)
        rain = _number(series['rain'], index)
        showers = _number(series['showers'], index)
        snow = _number(series['snowfall'], index)
        temperature = _number(series['temperature_2m'], index, allow_negative=True)
        code = _number(series['weather_code'], index)
        # Preserve provider precision through conversion, including threshold values.
        rain_inches = (Decimal(str(rain)) + Decimal(str(showers))) / MILLIMETERS_PER_INCH if rain is not None and showers is not None else None
        snow_inches = Decimal(str(snow)) / CENTIMETERS_PER_INCH if snow is not None else None
        values = [
            wind,
            float(rain_inches) if rain_inches is not None else None,
            float(snow_inches) if snow_inches is not None else None,
            temperature,
            code,
        ]
        if any(value is not None for value in values):
            hours[timestamp] = values
    return hours


class OpenMeteoClient:
    def __init__(self, api_key=''):
        self._api_key = api_key
        self.cache_scope = sha256(api_key.encode()).hexdigest() if api_key else 'public'
        self._context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    @sensitive_variables()
    def fetch(self, coordinates, days, *, timeout=CONNECT_TIMEOUT_SECONDS + READ_TIMEOUT_SECONDS):
        domain = 'customer-api.open-meteo.com' if self._api_key else 'api.open-meteo.com'
        params = {
            'latitude': ','.join(str(lat) for lat, _ in coordinates),
            'longitude': ','.join(str(lon) for _, lon in coordinates),
            'hourly': ','.join(PROVIDER_UNITS),
            'wind_speed_unit': 'mph',
            'precipitation_unit': 'mm',
            'temperature_unit': 'fahrenheit',
            'timezone': 'GMT',
            'timeformat': 'unixtime',
            'forecast_days': days,
        }
        if self._api_key:
            params['apikey'] = self._api_key
        url = f'https://{domain}/v1/forecast?{urlencode(params)}'
        connect_timeout = min(CONNECT_TIMEOUT_SECONDS, timeout / 3)
        read_timeout = min(READ_TIMEOUT_SECONDS, timeout - connect_timeout)
        try:
            with open_https(url, connect_timeout=connect_timeout, read_timeout=read_timeout,
                            context=self._context) as response:
                data = read_json(response)
        except HTTPError as error:
            with error:
                retry_after = _retry_after_seconds(error.headers)
                rate_window = _rate_limit_window(error) if error.code == 429 else 'unknown'
            code = {408: 'forecast_timeout', 429: 'forecast_rate_limited', 504: 'forecast_timeout'}.get(
                error.code, 'forecast_provider_error',
            )
            logger.warning('Open-Meteo HTTP %s (%s); endpoint=%s locations=%d quota_window=%s retry_after_seconds=%s.',
                           error.code, code, domain, len(coordinates), rate_window, retry_after)
            raise ForecastError(code, retry_after=retry_after, rate_window=rate_window,
                                retryable=error.code in TRANSIENT_STATUSES) from None
        except (OSError, HTTPException, EOFError, ValueError) as error:
            reason = getattr(error, 'reason', error)
            code = 'forecast_timeout' if isinstance(reason, TimeoutError) else 'forecast_provider_error'
            if code == 'forecast_timeout':
                phase = 'connect' if getattr(reason, 'provider_phase', None) == 'connect' else 'response'
                logger.warning('Open-Meteo transport timeout; phase=%s locations=%d connect=%.1fs read=%.1fs.',
                               phase, len(coordinates), connect_timeout, read_timeout)
            raise ForecastError(code, retryable=isinstance(reason, (TimeoutError, ConnectionError, EOFError))) from None

        if isinstance(data, dict) and len(coordinates) == 1 and not data.get('error'):
            return [_hourly_forecast(data)]
        if not isinstance(data, list):
            raise ForecastError('forecast_provider_error')

        forecasts = [{} for _ in coordinates]
        for index, location in enumerate(data):
            if isinstance(location, dict):
                # A partial response can only safely be matched using explicit location IDs.
                location_id = location.get('location_id', index if len(data) == len(coordinates) else None)
                if type(location_id) is int and 0 <= location_id < len(coordinates):
                    forecasts[location_id] = _hourly_forecast(location)
        return forecasts


def _fetch_with_retry(client, batch, days, deadline, forecast_cache, cooldown_key, profile, *, recovering):
    attempts = 1 if recovering else MAX_ATTEMPTS
    timeout_limit = CONNECT_TIMEOUT_SECONDS + READ_TIMEOUT_SECONDS if recovering else FIRST_BATCH_ATTEMPT_SECONDS
    for attempt in range(attempts):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ForecastError('forecast_timeout')
        if profile:
            profile.count('open_meteo')
        try:
            return client.fetch(batch, days, timeout=min(remaining, timeout_limit))
        except ForecastError as error:
            code = str(error)
            if code == 'forecast_rate_limited':
                delay = error.retry_after if error.retry_after is not None else RATE_LIMIT_COOLDOWNS[error.rate_window]
                forecast_cache.set(cooldown_key, code, timeout=max(1, delay))
                logger.warning('Open-Meteo cooldown started for %s seconds (quota_window=%s).', max(1, delay), error.rate_window)
                raise
            delay = max(0.5 * 2 ** attempt, error.retry_after or 0)
            # Schedule a timed-out batch after the other batches get their first attempt.
            if (code == 'forecast_timeout' or not error.retryable or attempt + 1 == attempts
                    or delay > MAX_INLINE_RETRY_DELAY or monotonic() + delay >= deadline):
                if error.retryable and error.retry_after:
                    forecast_cache.set(cooldown_key, code, timeout=error.retry_after)
                raise
            sleep(delay)


def _batch_forecasts(client, coordinates, reference, days, profile, deadline):
    forecast_cache = caches['weather']
    scope = f'open-meteo:v1:{client.cache_scope}'
    cooldown_key = f'{scope}:cooldown'
    keys = {point: f'{scope}:{reference.date()}:{point[0]:.5f},{point[1]:.5f}' for point in coordinates}
    forecasts = {}

    def missing_windows():
        cached = forecast_cache.get_many(keys.values())
        forecasts.update({point: cached[key][1] for point, key in keys.items() if key in cached})
        return [point for point, key in keys.items() if key not in cached or cached[key][0] < days]

    if not missing_windows():
        return forecasts, set()

    weather_deadline = monotonic() + FORECAST_BUDGET_SECONDS
    deadline = min(deadline, weather_deadline) if deadline is not None else weather_deadline
    issues = set()
    if not _upstream_lock.acquire(timeout=max(0, deadline - monotonic())):
        return forecasts, {'forecast_timeout'} if missing_windows() else set()
    try:
        pending = missing_windows()
        if pending and (cooldown := forecast_cache.get(cooldown_key)):
            return forecasts, {cooldown}

        batch_size = settings.OPEN_METEO_BATCH_SIZE
        batches = deque((pending[start:start + batch_size], None) for start in range(0, len(pending), batch_size))
        while batches:
            batch, retry_at = batches.popleft()
            now = monotonic()
            start = max(now, retry_at) if retry_at is not None else now
            if start >= deadline:
                issues.add('forecast_timeout')
                logger.info('Open-Meteo forecast budget exhausted with %d batches pending.', len(batches) + 1)
                break
            if start > now:
                sleep(start - now)
            try:
                results = _fetch_with_retry(client, batch, days, deadline, forecast_cache, cooldown_key, profile,
                                            recovering=retry_at is not None)
            except ForecastError as error:
                code = str(error)
                if code == 'forecast_timeout' and error.retryable and not error.retry_after and retry_at is None:
                    batches.append((batch, monotonic() + 0.5))
                    continue
                issues.add(code)
                if code != 'forecast_timeout' or error.retry_after:
                    break
                continue
            fetched = dict(zip(batch, results))
            forecasts.update({point: hourly for point, hourly in fetched.items() if hourly})
            forecast_cache.set_many({
                keys[point]: (days, hourly) for point, hourly in fetched.items()
                if any(all(value is not None for value in row[:len(ESSENTIAL_FIELDS)]) for row in hourly.values())
            }, timeout=settings.OPEN_METEO_CACHE_SECONDS)
    finally:
        _upstream_lock.release()
    return forecasts, issues


def attach_weather(routes, client, now, profile=None, *, deadline=None):
    reference = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    reference_epoch = int(reference.timestamp())
    locations = {}
    for route in routes:
        for checkpoint in route['checkpoints']:
            coordinate = round(checkpoint['latitude'], 5), round(checkpoint['longitude'], 5)
            hour = forecast_hour(datetime.fromisoformat(checkpoint['estimated_arrival_time_utc']))
            locations.setdefault(coordinate, []).append((checkpoint, hour))

    last_eta = max((hour for points in locations.values() for _, hour in points), default=reference_epoch)
    end = max(reference_epoch + SLIDER_HOURS * SECONDS_PER_HOUR, last_eta)
    horizon = forecast_horizon(reference)
    days = min(MAX_FORECAST_DAYS, (datetime.fromtimestamp(end, UTC).date() - reference.date()).days + 1)
    coordinates = list(locations)
    forecasts, issues = _batch_forecasts(client, coordinates, reference, days, profile, deadline)
    if last_eta >= horizon.timestamp():
        issues.add('forecast_horizon')

    complete_count = 0
    total_count = 0
    slider_samples = []
    for (lat, lon), checkpoints in locations.items():
        location_index = len(slider_samples)
        hourly = forecasts.get((lat, lon), {})
        slider_samples.append({
            'latitude': lat,
            'longitude': lon,
            'hourly': [hourly.get(reference_epoch + offset * SECONDS_PER_HOUR) for offset in range(SLIDER_HOURS + 1)],
        })
        for checkpoint, hour in checkpoints:
            values = hourly.get(hour)
            checkpoint['forecast_location_index'] = location_index
            checkpoint['weather'] = {'forecast_time_utc': _utc(hour), **dict(zip(HOURLY_FIELDS, values))} if values else None
            total_count += 1
            if values and all(value is not None for value in values[:len(ESSENTIAL_FIELDS)]):
                complete_count += 1
    if complete_count < total_count:
        issues.add('forecast_incomplete')
    issue_codes = [issue for issue in ISSUE_MESSAGES if issue in issues]
    if total_count and not complete_count:
        logger.warning('No complete arrival forecasts for %s checkpoints (%s).', total_count, ', '.join(issue_codes))

    return {
        'reference_time_utc': _utc(reference_epoch),
        'hourly_fields': HOURLY_FIELDS,
        'locations': slider_samples,
        'complete_checkpoints': complete_count,
        'total_checkpoints': total_count,
        'issues': [ISSUE_MESSAGES[issue] for issue in issue_codes],
    }
