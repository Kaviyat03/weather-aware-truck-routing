import json
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase

from .weather import BATCH_SIZE, ForecastError, OpenMeteoClient, attach_weather, forecast_hour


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


class ForecastTests(SimpleTestCase):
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
        client = Mock()
        client.fetch.return_value = [
            {REFERENCE + 3600: [25, 0.1, 0, 33, 61], REFERENCE + 7200: [0, 0, 0, 31, 0]},
            {},
        ]
        result = attach_weather([{'checkpoints': [start, missing]}, {'checkpoints': [later]}], client, NOW)
        client.fetch.assert_called_once_with([(40, -80), (42, -82)], 3)
        self.assertEqual(start['weather']['forecast_time_utc'], '2030-01-01T13:00:00Z')
        self.assertEqual(later['weather']['wind_speed_mph'], 0)
        self.assertIsNone(missing['weather'])
        self.assertEqual([start['forecast_location_index'], later['forecast_location_index'], missing['forecast_location_index']], [0, 0, 1])
        self.assertEqual(result['complete_checkpoints'], 2)
        self.assertEqual(result['total_checkpoints'], 3)
        self.assertEqual(len(result['locations'][0]['hourly']), 49)
        self.assertIsNone(result['locations'][0]['hourly'][0])

    def test_caps_forecast_horizon_and_batches_and_stops_after_quota(self):
        points = [checkpoint(40 + index / 100, -80, NOW + timedelta(days=20)) for index in range(BATCH_SIZE * 4)]
        client = Mock()
        client.fetch.side_effect = ForecastError('forecast_rate_limited')
        with self.assertLogs('routing.weather', level='WARNING') as logs:
            result = attach_weather([{'checkpoints': points}], client, NOW)
        self.assertEqual(client.fetch.call_count, 3)
        self.assertTrue(all(call.args[1] == 16 and len(call.args[0]) == BATCH_SIZE for call in client.fetch.call_args_list))
        self.assertTrue(all(point['weather'] is None for point in points))
        self.assertEqual(result['complete_checkpoints'], 0)
        self.assertEqual(len(result['issues']), 3)
        self.assertIn(f'No complete arrival forecasts for {len(points)} checkpoints', logs.output[0])
        self.assertIn('forecast_rate_limited', logs.output[0])
