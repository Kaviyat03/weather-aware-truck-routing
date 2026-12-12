import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import format_datetime
from io import BytesIO
from threading import Event
from time import monotonic, time
from unittest.mock import ANY, Mock, call, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.core.cache import caches
from django.test import SimpleTestCase, override_settings

from .performance import RoutePerformance
from .weather import ForecastError, OpenMeteoClient, attach_weather, forecast_hour


NOW = datetime(2030, 1, 1, 12, 15, tzinfo=UTC)
REFERENCE = int(NOW.replace(minute=0).timestamp())


def provider_location(**changes):
    hourly = {
        'time': [REFERENCE, REFERENCE + 3600], 'wind_speed_10m': [25, 0], 'rain': [1.27, 0],
        'showers': [1.27, 0], 'snowfall': [7.62, None], 'temperature_2m': [-10, 40], 'weather_code': [73, 0],
    }
    hourly.update(changes)
    return {
        'utc_offset_seconds': 0,
        'hourly_units': {'wind_speed_10m': 'mp/h', 'rain': 'mm', 'showers': 'mm', 'snowfall': 'cm',
                         'temperature_2m': '°F', 'weather_code': 'wmo code'},
        'hourly': hourly,
    }


def checkpoint(lat, lon, eta=NOW):
    return {'latitude': lat, 'longitude': lon, 'estimated_arrival_time_utc': eta.isoformat()}


def error_response(status, reason='', retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers['Retry-After'] = retry_after
    return HTTPError('https://example.invalid/?apikey=redact', status, 'upstream error', headers,
                     BytesIO(json.dumps({'error': True, 'reason': reason}).encode()))


class ForecastTests(SimpleTestCase):
    def setUp(self):
        caches['weather'].clear()
        self.addCleanup(caches['weather'].clear)

    def test_forecast_hour_rounds_up_and_respects_offsets(self):
        self.assertEqual(forecast_hour(NOW), REFERENCE + 3600)
        self.assertEqual(forecast_hour(datetime.fromisoformat('2030-01-01T07:00:00-05:00')), REFERENCE)

    @patch('routing.weather.open_https')
    def test_batch_unit_conversion_and_missing_values(self, open_url):
        open_url.return_value = BytesIO(json.dumps([provider_location(), provider_location(rain=[None, 0])]).encode())
        rows = OpenMeteoClient().fetch([(40, -80), (42, -82)], 3)
        self.assertEqual(rows[0][REFERENCE], [25, 0.1, 3, -10, 73])
        self.assertEqual(rows[0][REFERENCE + 3600], [0, 0, None, 40, 0])
        self.assertIsNone(rows[1][REFERENCE][1])
        params = parse_qs(urlsplit(open_url.call_args.args[0]).query)
        self.assertEqual(params['latitude'], ['40,42'])
        self.assertEqual(params['wind_speed_unit'], ['mph'])
        self.assertEqual(params['precipitation_unit'], ['mm'])
        self.assertEqual(params['temperature_unit'], ['fahrenheit'])
        self.assertEqual(params['timezone'], ['GMT'])

    @patch('routing.weather.open_https')
    def test_unexpected_units_are_missing(self, open_url):
        data = provider_location()
        data['hourly_units']['snowfall'] = 'inches'
        open_url.return_value = BytesIO(json.dumps(data).encode())
        self.assertIsNone(OpenMeteoClient().fetch([(40, -80)], 3)[0][REFERENCE][2])

    @patch('routing.weather.open_https')
    def test_conversion_preserves_values_just_above_no_travel_boundaries(self, open_url):
        data = provider_location(rain=[25.40000001, 25.4], showers=[0, 0], snowfall=[7.62000001, 7.62])
        open_url.return_value = BytesIO(json.dumps(data).encode())
        rows = OpenMeteoClient().fetch([(40, -80)], 3)[0]
        self.assertGreater(rows[REFERENCE][1], 1)
        self.assertGreater(rows[REFERENCE][2], 3)
        self.assertEqual(rows[REFERENCE + 3600][1:3], [1, 3])

    @patch('routing.weather.open_https')
    def test_partial_batch_retains_only_identifiable_locations(self, open_url):
        result = provider_location()
        result['location_id'] = 1
        open_url.return_value = BytesIO(json.dumps([result]).encode())
        first, second = OpenMeteoClient().fetch([(40, -80), (42, -82)], 3)
        self.assertEqual(first, {})
        self.assertEqual(second[REFERENCE][0], 25)

    @patch('routing.weather.open_https')
    def test_sanitizes_timeout_rate_limit_and_provider_failure(self, open_url):
        for error, code in (
            (URLError(TimeoutError('sensitive provider detail')), 'forecast_timeout'),
            (HTTPError('https://example.invalid/?apikey=redact', 429, 'quota', None, BytesIO()), 'forecast_rate_limited'),
            (HTTPError('https://example.invalid/?apikey=redact', 503, 'outage', None, BytesIO()), 'forecast_provider_error'),
            (ValueError('sensitive provider detail'), 'forecast_provider_error'),
        ):
            open_url.side_effect = error
            with self.subTest(code=code), self.assertRaisesMessage(ForecastError, code):
                OpenMeteoClient().fetch([(40, -80)], 3)

    def test_matches_etas_deduplicates_across_routes_and_keeps_slider_hours(self):
        start = checkpoint(40, -80)
        later = checkpoint(40, -80, NOW + timedelta(hours=1))
        missing = checkpoint(42, -82)
        client = Mock(cache_scope='public')
        client.fetch.return_value = [
            {REFERENCE + 3600: [25, 0.1, 0, 33, 61], REFERENCE + 7200: [0, 0, 0, 31, 0]},
            {},
        ]
        result = attach_weather([{'checkpoints': [start, missing]}, {'checkpoints': [later]}], client, NOW)
        client.fetch.assert_called_once_with([(40, -80), (42, -82)], 3, timeout=ANY)
        self.assertEqual(start['weather']['forecast_time_utc'], '2030-01-01T13:00:00Z')
        self.assertEqual(later['weather']['wind_speed_mph'], 0)
        self.assertIsNone(missing['weather'])
        self.assertEqual([start['forecast_location_index'], later['forecast_location_index'], missing['forecast_location_index']], [0, 0, 1])
        self.assertEqual(result['complete_checkpoints'], 2)
        self.assertEqual(result['total_checkpoints'], 3)
        self.assertEqual(len(result['locations'][0]['hourly']), 49)
        self.assertIsNone(result['locations'][0]['hourly'][0])

    @override_settings(OPEN_METEO_BATCH_SIZE=2)
    def test_caps_forecast_horizon_and_batches_and_stops_after_quota(self):
        points = [checkpoint(40 + index / 100, -80, NOW + timedelta(days=20)) for index in range(8)]
        client = Mock(cache_scope='public')
        client.fetch.side_effect = ForecastError('forecast_rate_limited')
        with self.assertLogs('routing.weather', level='WARNING') as logs:
            result = attach_weather([{'checkpoints': points}], client, NOW)
        client.fetch.assert_called_once_with([(40, -80), (40.01, -80)], 16, timeout=ANY)
        self.assertTrue(all(point['weather'] is None for point in points))
        self.assertEqual(result['complete_checkpoints'], 0)
        self.assertEqual(len(result['issues']), 3)
        self.assertIn(f'No complete arrival forecasts for {len(points)} checkpoints', logs.output[-1])
        self.assertIn('forecast_rate_limited', logs.output[-1])

    @override_settings(OPEN_METEO_BATCH_SIZE=1)
    @patch('routing.weather.open_https')
    def test_cooldown_keeps_cached_locations_and_retries_only_after_expiry(self, open_url):
        now = time()
        open_url.side_effect = [
            BytesIO(json.dumps(provider_location(snowfall=[0, 0])).encode()),
            error_response(429, 'Hourly API request limit exceeded. Sensitive suffix must not be logged.', '120'),
            BytesIO(json.dumps(provider_location(snowfall=[0, 0])).encode()),
        ]
        with patch('django.core.cache.backends.locmem.time.time', return_value=now) as clock:
            with self.assertLogs('routing.weather', level='WARNING') as logs:
                first = attach_weather([{'checkpoints': [checkpoint(40, -80), checkpoint(41, -80)]}], OpenMeteoClient(), NOW)
            self.assertIn('quota_window=hour retry_after_seconds=120', '\n'.join(logs.output))
            self.assertNotIn('redact', '\n'.join(logs.output))
            self.assertNotIn('Sensitive suffix', '\n'.join(logs.output))
            self.assertEqual(first['complete_checkpoints'], 1)
            clock.return_value = now + 119
            again = attach_weather([{'checkpoints': [checkpoint(41, -80), checkpoint(40, -80)]}], OpenMeteoClient(), NOW)
            self.assertEqual(again['complete_checkpoints'], 1)
            self.assertIsNone(again['locations'][0]['hourly'][1])
            self.assertEqual(again['locations'][1]['hourly'][1], [0, 0, 0, 40, 0])
            self.assertEqual(open_url.call_count, 2)
            clock.return_value = now + 121
            recovered = attach_weather([{'checkpoints': [checkpoint(41, -80), checkpoint(40, -80)]}], OpenMeteoClient(), NOW)
        self.assertEqual(recovered['complete_checkpoints'], 2)
        self.assertEqual(recovered['issues'], [])
        self.assertEqual(open_url.call_count, 3)

    @patch('routing.weather.open_https')
    def test_http_date_retry_after_is_parsed(self, open_url):
        until = (datetime.now(UTC) + timedelta(seconds=90)).replace(microsecond=0)
        open_url.side_effect = error_response(429, 'Too many concurrent requests', format_datetime(until, usegmt=True))
        with self.assertRaises(ForecastError) as caught:
            OpenMeteoClient().fetch([(40, -80)], 3)
        self.assertEqual(caught.exception.rate_window, 'concurrency')
        self.assertIn(caught.exception.retry_after, range(85, 91))

    @patch('routing.weather.sleep')
    @patch('routing.weather.open_https')
    def test_transient_errors_retry_with_backoff_and_count_real_requests(self, open_url, pause):
        open_url.side_effect = [error_response(503), error_response(502),
                                BytesIO(json.dumps(provider_location(snowfall=[0, 0])).encode())]
        profile = RoutePerformance()
        result = attach_weather([{'checkpoints': [checkpoint(40, -80)]}], OpenMeteoClient(), NOW, profile)
        self.assertEqual(result['complete_checkpoints'], 1)
        self.assertEqual(profile.calls['open_meteo'], 3)
        self.assertEqual(pause.call_args_list, [call(0.5), call(1)])

    @override_settings(OPEN_METEO_BATCH_SIZE=1)
    @patch('routing.weather.sleep')
    @patch('routing.weather.open_https')
    def test_retries_only_timed_out_batch_after_untried_batches(self, open_url, pause):
        response = json.dumps(provider_location(snowfall=[0, 0])).encode()
        open_url.side_effect = [BytesIO(response), TimeoutError('response read'), BytesIO(response), BytesIO(response)]
        routes = [{'checkpoints': [checkpoint(latitude, -80)]} for latitude in (40, 41, 42)]
        profile = RoutePerformance()
        result = attach_weather(routes, OpenMeteoClient(), NOW, profile)

        latitudes = [parse_qs(urlsplit(request.args[0]).query)['latitude'][0] for request in open_url.call_args_list]
        self.assertEqual(latitudes, ['40', '41', '42', '41'])
        self.assertEqual(result['complete_checkpoints'], 3)
        self.assertEqual(result['issues'], [])
        self.assertEqual(profile.calls['open_meteo'], 4)
        first, recovery = open_url.call_args_list[0].kwargs, open_url.call_args_list[-1].kwargs
        self.assertEqual(first['read_timeout'], 12)
        self.assertEqual(recovery['connect_timeout'], 8)
        self.assertEqual(recovery['read_timeout'], 20)

    @override_settings(OPEN_METEO_BATCH_SIZE=1)
    @patch('routing.weather.sleep')
    def test_failed_retry_keeps_later_successes_and_only_reloads_missing_batch_on_repeat(self, pause):
        client = Mock(cache_scope='public')
        row = {REFERENCE + 3600: [9, 0, 0, 40, 0]}
        timeout = ForecastError('forecast_timeout', retryable=True)
        client.fetch.side_effect = [timeout, [row], timeout, [row]]
        routes = [{'checkpoints': [checkpoint(latitude, -80)]} for latitude in (40, 41)]
        first = attach_weather(routes, client, NOW)
        self.assertEqual(first['complete_checkpoints'], 1)
        self.assertIsNone(first['locations'][0]['hourly'][1])
        self.assertEqual(first['locations'][1]['hourly'][1], row[REFERENCE + 3600])
        self.assertTrue(any('timed out' in issue for issue in first['issues']))
        second = attach_weather(routes, client, NOW)
        self.assertEqual(second['complete_checkpoints'], 2)
        self.assertEqual([request.args[0] for request in client.fetch.call_args_list],
                         [[(40, -80)], [(41, -80)], [(40, -80)], [(40, -80)]])

    def test_elapsed_trip_budget_serves_cached_weather_without_starting_a_new_batch(self):
        client = Mock(cache_scope='public')
        client.fetch.return_value = [{REFERENCE + 3600: [9, 0, 0, 40, 0]}]
        attach_weather([{'checkpoints': [checkpoint(40, -80)]}], client, NOW)
        result = attach_weather([{'checkpoints': [checkpoint(40, -80), checkpoint(41, -80)]}], client, NOW,
                                deadline=monotonic() - 1)
        client.fetch.assert_called_once()
        self.assertEqual(result['complete_checkpoints'], 1)
        self.assertTrue(any('timed out' in issue for issue in result['issues']))

    @patch('routing.weather.sleep')
    @patch('routing.weather.open_https')
    def test_long_retry_after_defers_instead_of_blocking_the_trip(self, open_url, pause):
        open_url.side_effect = error_response(503, retry_after='300')
        for _ in range(2):
            result = attach_weather([{'checkpoints': [checkpoint(40, -80)]}], OpenMeteoClient(), NOW)
            self.assertEqual(result['complete_checkpoints'], 0)
        open_url.assert_called_once()
        pause.assert_not_called()

    def test_only_uncached_coordinates_are_requested_and_short_windows_cannot_mask_extended_etas(self):
        client = Mock(cache_scope='public')
        client.fetch.side_effect = lambda coords, days, **_: [{REFERENCE + 3600: [9, 0, 0, 40, 0]} for _ in coords]
        attach_weather([{'checkpoints': [checkpoint(40, -80)]}], client, NOW)
        attach_weather([{'checkpoints': [checkpoint(40, -80), checkpoint(41, -80)]}], client, NOW)
        self.assertEqual(client.fetch.call_args_list, [call([(40, -80)], 3, timeout=ANY), call([(41, -80)], 3, timeout=ANY)])
        client.fetch.side_effect = ForecastError('forecast_rate_limited')
        longer = attach_weather([{'checkpoints': [checkpoint(40, -80, NOW + timedelta(days=4))]}], client, NOW)
        client.fetch.assert_called_with([(40, -80)], 5, timeout=ANY)
        self.assertEqual(longer['locations'][0]['hourly'][1][0], 9)
        self.assertEqual(longer['complete_checkpoints'], 0)

    @override_settings(OPEN_METEO_CACHE_SECONDS=30)
    def test_cached_forecast_expires(self):
        client = Mock(cache_scope='public')
        client.fetch.return_value = [{REFERENCE + 3600: [9, 0, 0, 40, 0]}]
        now = time()
        with patch('django.core.cache.backends.locmem.time.time', return_value=now) as clock:
            for offset in (0, 29, 31):
                clock.return_value = now + offset
                attach_weather([{'checkpoints': [checkpoint(40, -80)]}], client, NOW)
                self.assertEqual(client.fetch.call_count, 1 if offset < 30 else 2)

    def test_concurrent_trips_share_a_cold_forecast_fetch(self):
        client = Mock(cache_scope='public')
        started, second_trip = Event(), Event()

        def upstream(coords, days, **kwargs):
            started.set()
            if not second_trip.wait(3):
                raise AssertionError('The concurrent trip did not start.')
            return [{REFERENCE + 3600: [9, 0, 0, 40, 0]}]

        client.fetch.side_effect = upstream

        def run():
            return attach_weather([{'checkpoints': [checkpoint(40, -80)]}], client, NOW)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(run)
            self.assertTrue(started.wait(3))
            second = pool.submit(run)
            second_trip.set()
            self.assertEqual(first.result()['complete_checkpoints'], 1)
            self.assertEqual(second.result()['complete_checkpoints'], 1)
        client.fetch.assert_called_once()
