import logging
import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.client import HTTPException
from math import ceil, isfinite
from urllib.error import HTTPError
from urllib.parse import urlencode

import truststore
from django.views.decorators.debug import sensitive_variables

from .provider_http import open_https, read_json


logger = logging.getLogger(__name__)
SECONDS_PER_HOUR = 3600
SLIDER_HOURS = 48
MAX_FORECAST_DAYS = 16
MILLIMETERS_PER_INCH = Decimal('25.4')
CENTIMETERS_PER_INCH = Decimal('2.54')
BATCH_SIZE = 50
BATCH_WORKERS = 3
CONNECT_TIMEOUT_SECONDS = 4
READ_TIMEOUT_SECONDS = 8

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
    pass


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
        self._context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    @sensitive_variables()
    def fetch(self, coordinates, days):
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
        try:
            with open_https(url, connect_timeout=CONNECT_TIMEOUT_SECONDS, read_timeout=READ_TIMEOUT_SECONDS,
                            context=self._context) as response:
                data = read_json(response)
        except HTTPError as error:
            error.close()
            code = {408: 'forecast_timeout', 429: 'forecast_rate_limited', 504: 'forecast_timeout'}.get(
                error.code, 'forecast_provider_error',
            )
            logger.warning('Open-Meteo forecast request returned HTTP %s (%s).', error.code, code)
            raise ForecastError(code) from None
        except (OSError, HTTPException, EOFError, ValueError) as error:
            reason = getattr(error, 'reason', error)
            code = 'forecast_timeout' if isinstance(reason, TimeoutError) else 'forecast_provider_error'
            raise ForecastError(code) from None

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


def _batch_forecasts(client, batches, days, profile):
    def request(batch):
        try:
            return client.fetch(batch, days), None
        except ForecastError as error:
            return None, str(error)

    forecasts = {}
    issues = set()
    with ThreadPoolExecutor(max_workers=BATCH_WORKERS) as executor:
        for start in range(0, len(batches), BATCH_WORKERS):
            wave = batches[start:start + BATCH_WORKERS]
            if profile:
                profile.count('open_meteo', len(wave))
            failures = []
            for coordinates, (results, issue) in zip(wave, executor.map(request, wave)):
                if issue:
                    failures.append(issue)
                else:
                    forecasts.update(zip(coordinates, results))
            issues.update(failures)
            if 'forecast_rate_limited' in failures or len(failures) == len(wave):
                break
    return forecasts, issues


def attach_weather(routes, client, now, profile=None):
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
    batches = [coordinates[i:i + BATCH_SIZE] for i in range(0, len(coordinates), BATCH_SIZE)]
    forecasts, issues = _batch_forecasts(client, batches, days, profile)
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
