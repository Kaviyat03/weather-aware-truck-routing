import json
import ssl
from datetime import timedelta
from http.client import IncompleteRead
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from django.core.cache import cache, caches
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APISimpleTestCase

from .tomtom import TomTomClient, TomTomError
from .weather import ForecastError, forecast_hour, forecast_horizon


TEST_KEY = 'MockTomTomKeyForTests123456'
PROVIDER_URL = f'https://api.tomtom.com/example?key={TEST_KEY}'


def geocode_result(label, lat, lon, confidence=1, *, city=None, state=None):
    result = {
        'address': {'freeformAddress': label},
        'position': {'lat': lat, 'lon': lon},
        'matchConfidence': {'score': confidence},
    }
    if city:
        result['entityType'] = 'Municipality'
        result['address'].update(municipality=city, countrySubdivision=state, countryCode='US')
    return result


ORIGIN = geocode_result('Chicago, Illinois, USA', 41.88, -87.63, city='Chicago', state='Illinois')
DESTINATION = geocode_result('Indianapolis, Indiana, USA', 39.77, -86.16, city='Indianapolis', state='IN')


def municipality_with_bounds(label, city, state, position, size):
    lat, lon = position['lat'], position['lon']
    result = geocode_result(label, lat, lon, city=city, state=state)
    result['boundingBox'] = {
        'topLeftPoint': {'lat': lat + size, 'lon': lon - size},
        'btmRightPoint': {'lat': lat - size, 'lon': lon + size},
    }
    return result


def provider_response(body):
    return BytesIO(json.dumps(body).encode())


def provider_failure(status, body=b''):
    return HTTPError(PROVIDER_URL, status, PROVIDER_URL, None, BytesIO(body))


@override_settings(TOMTOM_API_KEY=TEST_KEY, ROUTE_CACHE_SECONDS=0)
class FindRoutesTests(APISimpleTestCase):
    def setUp(self):
        caches['weather'].clear()
        self.addCleanup(caches['weather'].clear)
        self.departure = (timezone.now() + timedelta(hours=2)).replace(microsecond=0)
        self.trip = {
            'origin': '  Chicago, IL  ',
            'destination': 'Indianapolis, IN',
            'departureTime': self.departure.isoformat(),
            'loadWeight': 18000,
            'interval': 25,
        }
        self.endpoint = reverse('find_routes')
        patcher = patch('routing.tomtom.open_https')
        self.open_url = patcher.start()
        self.addCleanup(patcher.stop)
        weather_patcher = patch('routing.weather.OpenMeteoClient.fetch', side_effect=lambda coords, days, **_: [{} for _ in coords])
        self.weather_fetch = weather_patcher.start()
        self.addCleanup(weather_patcher.stop)

    def request_routes(self, **changes):
        return self.client.post(self.endpoint, {**self.trip, **changes}, format='json')

    def provider_route(self, number=0):
        duration = 11_400 + number * 600
        arrival = (self.departure + timedelta(seconds=duration)).astimezone(timezone.get_fixed_timezone(-360))
        return {
            'summary': {
                'lengthInMeters': 300_000 + number * 10_000,
                'travelTimeInSeconds': duration,
                'arrivalTime': arrival.isoformat(),
            },
            'legs': [{'points': [
                {'latitude': 41.88, 'longitude': -87.63},
                {'latitude': 40.6, 'longitude': -87 + number * 0.1},
                {'latitude': 39.77, 'longitude': -86.16},
            ]}],
            'progress': [
                {'pointIndex': 0, 'distanceInMeters': 0, 'travelTimeInSeconds': 0},
                {'pointIndex': 2, 'distanceInMeters': 300_000 + number * 10_000, 'travelTimeInSeconds': duration},
            ],
        }

    def set_provider_routes(self, *routes, alternatives=()):
        self.open_url.side_effect = [
            provider_response({'results': [ORIGIN]}),
            provider_response({'results': [DESTINATION]}),
            provider_response({'routes': routes}),
            *(item if isinstance(item, Exception) else provider_response({'routes': item}) for item in alternatives),
            *(provider_response({'routes': []}) for _ in range(3)),
        ]

    def assert_safe_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        self.assertEqual(response.json()['code'], code)
        self.assertNotIn(TEST_KEY, response.content.decode())
        self.assertNotIn('api.tomtom.com', response.content.decode())

    def test_health_endpoint_is_preserved(self):
        response = self.client.get(reverse('health_check'), HTTP_ORIGIN='http://localhost:5173')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'success')
        self.assertEqual(response['Access-Control-Allow-Origin'], 'http://localhost:5173')

    def test_route_post_cors_preflight(self):
        response = self.client.options(
            self.endpoint, HTTP_ORIGIN='http://localhost:5173',
            HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST', HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type',
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('POST', response['Access-Control-Allow-Methods'])
        self.assertIn('content-type', response['Access-Control-Allow-Headers'])

    def test_all_fields_are_required(self):
        response = self.client.post(self.endpoint, {}, format='json')
        self.assert_safe_error(response, 400, 'invalid_trip')
        self.assertEqual(set(response.json()['fields']), set(self.trip))
        self.open_url.assert_not_called()

    def test_invalid_input_never_reaches_tomtom(self):
        bad_inputs = [
            ('origin', '   '), ('origin', 1234), ('origin', 'x' * 201),
            ('destination', 'chicago, il'), ('destination', None),
            ('departureTime', 'invalid'),
            ('departureTime', self.departure.replace(tzinfo=None).isoformat()),
            ('departureTime', (timezone.now() - timedelta(hours=1)).isoformat()),
            ('loadWeight', 0), ('loadWeight', -5), ('loadWeight', True),
            ('loadWeight', 'NaN'), ('loadWeight', 'Infinity'), ('loadWeight', 10**400),
            ('interval', 15), ('interval', 25.5),
        ]
        for field, value in bad_inputs:
            with self.subTest(field=field, value=value):
                response = self.request_routes(**{field: value})
                self.assert_safe_error(response, 400, 'invalid_trip')
                self.assertIn(field, response.json()['fields'])
        self.open_url.assert_not_called()

    def test_missing_key_returns_configuration_error(self):
        with self.settings(TOMTOM_API_KEY=''):
            self.assert_safe_error(self.request_routes(), 503, 'missing_api_key')
        self.open_url.assert_not_called()

    def test_forecast_horizon_rejects_unsupported_departure_before_provider_calls(self):
        cutoff = forecast_horizon(timezone.now())
        result = self.request_routes(departureTime=(cutoff - timedelta(minutes=30)).isoformat())
        self.assert_safe_error(result, 400, 'invalid_trip')
        self.assertIn('departureTime', result.json()['fields'])
        self.open_url.assert_not_called()
        self.weather_fetch.assert_not_called()

    def test_forecast_horizon_rejects_trip_when_every_arrival_is_unsupported(self):
        cutoff = forecast_horizon(timezone.now())
        self.departure = cutoff - timedelta(hours=2)
        self.set_provider_routes(self.provider_route())
        result = self.request_routes(departureTime=self.departure.isoformat())
        self.assert_safe_error(result, 400, 'invalid_trip')
        self.assertIn('Every truck route arrives beyond', result.json()['message'])
        self.weather_fetch.assert_not_called()

    def test_invalid_provider_route_coordinates_are_rejected(self):
        route = self.provider_route()
        route['legs'][0]['points'][1]['latitude'] = 91
        self.set_provider_routes(route)
        self.assertEqual(self.request_routes().status_code, 502)
        self.weather_fetch.assert_not_called()

    def test_placeholder_key_is_rejected_without_contacting_tomtom(self):
        placeholder = 'replace_with_your_key'
        with self.settings(TOMTOM_API_KEY=placeholder):
            response = self.request_routes()

        self.assert_safe_error(response, 503, 'invalid_api_key')
        self.assertNotContains(response, placeholder, status_code=503)
        self.open_url.assert_not_called()

    def test_three_routes_normalize_geometry_timing_and_locations(self):
        self.set_provider_routes(*(self.provider_route(number) for number in range(3)))
        response = self.request_routes(departureTime=self.departure.astimezone(timezone.get_fixed_timezone(-360)).isoformat())
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result['routeCount'], 3)
        self.assertEqual(result['requestedRouteCount'], 3)
        self.assertEqual(result['origin'], {'label': 'Chicago, Illinois, USA', 'latitude': 41.88, 'longitude': -87.63})
        self.assertEqual(result['destination']['label'], 'Indianapolis, Indiana, USA')
        route = result['routes'][0]
        self.assertEqual(route['id'], 'route-1')
        self.assertAlmostEqual(route['distanceMiles'], 186.411, places=3)
        self.assertEqual(route['durationSeconds'], 11400)
        self.assertEqual(route['arrivalTime'], (self.departure + timedelta(seconds=11400)).isoformat().replace('+00:00', 'Z'))
        self.assertEqual(route['coordinates'][1], {'latitude': 40.6, 'longitude': -87})
        self.assertEqual(route['progress'][1], {'pointIndex': 2, 'distanceMeters': 300000, 'travelTimeSeconds': 11400})
        for candidate in result['routes']:
            checkpoints = candidate['checkpoints']
            self.assertEqual(checkpoints[0]['distance_from_origin_miles'], 0)
            self.assertEqual(checkpoints[1]['distance_from_origin_miles'], 25)
            self.assertEqual(checkpoints[-1]['estimated_arrival_time_utc'], candidate['arrivalTime'])
            self.assertAlmostEqual(checkpoints[-1]['distance_from_origin_miles'], candidate['distanceMiles'], places=6)
        self.assertNotIn(TEST_KEY, response.content.decode())

        origin_url, destination_url, route_url = [urlsplit(call.args[0]) for call in self.open_url.call_args_list]
        self.assertEqual(origin_url.path, '/search/2/geocode/Chicago%2C%20IL.json')
        self.assertEqual(parse_qs(origin_url.query)['countrySet'], ['US'])
        self.assertEqual(parse_qs(origin_url.query)['entityTypeSet'], ['Municipality'])
        self.assertEqual(destination_url.path, '/search/2/geocode/Indianapolis%2C%20IN.json')
        self.assertEqual(route_url.path, '/routing/1/calculateRoute/41.88,-87.63:39.77,-86.16/json')
        parameters = parse_qs(route_url.query)
        self.assertEqual(parameters['key'], [TEST_KEY])
        self.assertEqual(parameters['travelMode'], ['truck'])
        self.assertEqual(parameters['vehicleCommercial'], ['true'])
        self.assertEqual(parameters['maxAlternatives'], ['2'])
        self.assertEqual(parameters['departAt'], [self.departure.isoformat()])
        self.assertEqual(parameters['routeRepresentation'], ['encodedPolyline'])
        self.assertEqual(parameters['extendedRouteRepresentation'], ['distance', 'travelTime'])
        self.assertNotIn('vehicleWeight', parameters)
        self.assertNotIn('supportingPoints', parameters)
        for call, read_timeout in zip(self.open_url.call_args_list, (8, 8, 14), strict=True):
            self.assertEqual(call.kwargs['connect_timeout'], 4)
            self.assertEqual(call.kwargs['read_timeout'], read_timeout)
            self.assertTrue(call.kwargs['context'].check_hostname)
            self.assertEqual(call.kwargs['context'].verify_mode, ssl.CERT_REQUIRED)

    def test_one_or_two_routes_return_actual_count_and_allow_missing_progress(self):
        first = self.provider_route()
        del first['progress']
        for routes in [(first,), (first, self.provider_route(1))]:
            with self.subTest(count=len(routes)):
                self.set_provider_routes(*routes)
                response = self.request_routes()
                self.assertEqual(response.status_code, 200)
                result = response.json()
                self.assertEqual(result['routeCount'], len(routes))
                self.assertEqual(len(result['routes']), len(routes))
                self.assertEqual(result['routes'][0]['progress'], [])

    @override_settings(ROUTE_API_TIMING=True)
    def test_waypoint_fallback_expands_one_or_two_primary_routes_to_three(self):
        for count in (1, 2):
            with self.subTest(primary=count):
                self.open_url.reset_mock()
                routes = [self.provider_route(index) for index in range(3)]
                self.set_provider_routes(*routes[:count], alternatives=[(route,) for route in routes[count:]])
                response = self.request_routes()
                self.assertEqual(response.status_code, 200)
                self.assertEqual([route['id'] for route in response.json()['routes']], ['route-1', 'route-2', 'route-3'])
                self.assertIn(f'primary={count}, attempts={3 - count}', response['X-Route-Search'])
                self.assertIn('normalized=3, duplicates=0', response['X-Route-Search'])
                self.assertEqual(self.open_url.call_count, 6 - count)
                for call in self.open_url.call_args_list[3:]:
                    url = urlsplit(call.args[0])
                    parameters = parse_qs(url.query)
                    self.assertIn(':circle(', url.path)
                    self.assertEqual(parameters['travelMode'], ['truck'])
                    self.assertEqual(parameters['vehicleCommercial'], ['true'])
                    self.assertEqual(parameters['departAt'], [self.departure.isoformat()])
                    self.assertEqual(parameters['maxAlternatives'], ['0'])
                    self.assertNotIn('vehicleWeight', parameters)
                    self.assertLessEqual(call.kwargs['read_timeout'], 6)

    @override_settings(ROUTE_API_TIMING=True)
    def test_duplicate_and_excessive_fallbacks_are_rejected(self):
        detour = self.provider_route(2)
        detour['summary']['lengthInMeters'] = 700_000
        self.set_provider_routes(self.provider_route(), self.provider_route(1), alternatives=[
            (self.provider_route(),), (detour,), (self.provider_route(2),),
        ])
        response = self.request_routes()
        self.assertEqual(response.json()['routeCount'], 3)
        self.assertIn('attempts=3, raw=5, normalized=5, duplicates=1, rejected=1, accepted=3', response['X-Route-Search'])

    @override_settings(ROUTE_API_TIMING=True)
    def test_primary_detour_and_backtracking_are_replaced_by_practical_alternatives(self):
        detour = self.provider_route(1)
        detour['summary']['lengthInMeters'] = 500_000
        backward = self.provider_route(2)
        backward['legs'][0]['points'].insert(1, {'latitude': 42.2, 'longitude': -88.1})
        backward['progress'][-1]['pointIndex'] = 3
        self.set_provider_routes(self.provider_route(), detour, backward, alternatives=[
            (self.provider_route(1),), (self.provider_route(2),),
        ])
        response = self.request_routes()
        self.assertEqual(response.json()['routeCount'], 3)
        self.assertIn('attempts=2, raw=5, normalized=5, duplicates=0, rejected=2, accepted=3',
                      response['X-Route-Search'])

    @override_settings(ROUTE_API_TIMING=True)
    def test_fallback_quota_stops_search_without_discarding_valid_routes(self):
        self.set_provider_routes(self.provider_route(), alternatives=[provider_failure(429)])
        with self.assertLogs('django', level='INFO') as logs:
            response = self.request_routes()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['routeCount'], 1)
        self.assertIn('attempts=1', response['X-Route-Search'])
        self.assertEqual(self.open_url.call_count, 4)
        self.assertNotIn(TEST_KEY, '\n'.join(logs.output))

    def test_fallback_timeout_can_try_the_other_side(self):
        self.set_provider_routes(self.provider_route(), alternatives=[
            TimeoutError(PROVIDER_URL), (self.provider_route(1),), (self.provider_route(2),),
        ])
        self.assertEqual(self.request_routes().json()['routeCount'], 3)
        self.assertEqual(self.open_url.call_count, 6)
        self.assertNotEqual(self.open_url.call_args_list[3].args[0], self.open_url.call_args_list[4].args[0])

    def test_multileg_route_joins_geometry_and_remaps_global_progress(self):
        route = self.provider_route()
        a, joint, end = route['legs'][0]['points']
        after = {'latitude': 40, 'longitude': -86.6}
        route['legs'] = [
            {'points': [a, joint], 'summary': {'lengthInMeters': 100_000, 'travelTimeInSeconds': 2_000}},
            {'points': [joint, after, end], 'summary': {'lengthInMeters': 200_000, 'travelTimeInSeconds': 9_400}},
        ]
        route['progress'] = [
            {'pointIndex': 0, 'distanceInMeters': 0, 'travelTimeInSeconds': 0},
            {'pointIndex': 3, 'distanceInMeters': 200_000, 'travelTimeInSeconds': 7_000},
            {'pointIndex': 4, 'distanceInMeters': 300_000, 'travelTimeInSeconds': 11_400},
        ]
        self.set_provider_routes(route)
        response = self.request_routes()
        self.assertEqual(response.status_code, 200)
        normalized = response.json()['routes'][0]
        self.assertEqual(normalized['coordinates'], [a, joint, after, end])
        self.assertEqual([(p['pointIndex'], p['travelTimeSeconds']) for p in normalized['progress']],
                         [(0, 0), (1, 2_000), (2, 7_000), (3, 11_400)])
        checkpoints = normalized['checkpoints']
        self.assertEqual(checkpoints[2]['cumulative_travel_time_seconds'], 1609)
        self.assertEqual(checkpoints[-1]['estimated_arrival_time_utc'], normalized['arrivalTime'])

    def test_live_contract_enriches_every_mocked_route_before_ranking(self):
        first_hour = forecast_hour(self.departure)
        rows = {first_hour + 3600 * index: [10, 0, 0, 32, 0] for index in range(6)}
        self.weather_fetch.side_effect = lambda coordinates, days, **_: [rows for _ in coordinates]
        self.set_provider_routes(self.provider_route(), self.provider_route(1))
        result = self.request_routes().json()
        self.assertEqual(result['recommendation']['route_id'], 'route-1')
        self.assertEqual(result['weather']['total_checkpoints'], result['weather']['complete_checkpoints'])
        for candidate in result['routes']:
            self.assertEqual(candidate['risk_summary']['level'], 'low')
            self.assertEqual(candidate['checkpoints'][0]['weather']['wind_speed_mph'], 10)

    def test_duplicate_geometry_does_not_become_a_third_option(self):
        first = self.provider_route()
        duplicate = self.provider_route()
        points = duplicate['legs'][0]['points']
        points.insert(1, {'latitude': (points[0]['latitude'] + points[1]['latitude']) / 2,
                          'longitude': (points[0]['longitude'] + points[1]['longitude']) / 2})
        duplicate['progress'][-1]['pointIndex'] = 3
        duplicate['summary']['travelTimeInSeconds'] += 15
        distinct = self.provider_route(1)
        distinct['summary']['lengthInMeters'] = first['summary']['lengthInMeters']
        distinct['progress'][-1]['distanceInMeters'] = first['summary']['lengthInMeters']
        self.set_provider_routes(first, duplicate, distinct)
        response = self.request_routes()

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result['routeCount'], 2)
        self.assertEqual(result['requestedRouteCount'], 3)
        self.assertEqual([route['id'] for route in result['routes']], ['route-1', 'route-2'])
        self.assertEqual(result['routes'][0]['coordinates'], first['legs'][0]['points'])
        self.assertEqual(self.open_url.call_count, 6)

    def test_fractional_departure_uses_one_instant_for_routing_and_checkpoints(self):
        self.set_provider_routes(self.provider_route())
        response = self.request_routes(departureTime=self.departure.replace(microsecond=999000).isoformat())
        self.assertEqual(response.status_code, 200)
        departure = response.json()['routes'][0]['checkpoints'][0]['estimated_arrival_time_utc']
        self.assertEqual(departure, self.departure.isoformat().replace('+00:00', 'Z'))
        parameters = parse_qs(urlsplit(self.open_url.call_args_list[2].args[0]).query)
        self.assertEqual(parameters['departAt'], [self.departure.isoformat()])
        self.assertEqual(parameters['alternativeType'], ['anyRoute'])

    def test_all_routes_with_no_travel_checkpoints_have_no_recommendation(self):
        first_hour = forecast_hour(self.departure)
        rows = {first_hour + 3600 * index: [55 if index == 0 else 10, 0, 0, 32, 0] for index in range(6)}
        self.weather_fetch.side_effect = lambda coordinates, days, **_: [rows for _ in coordinates]
        self.set_provider_routes(*(self.provider_route(index) for index in range(3)))

        response = self.request_routes()
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result['routeCount'], 3)
        self.assertEqual(result['weather']['complete_checkpoints'], result['weather']['total_checkpoints'])
        for candidate in result['routes']:
            self.assertEqual(candidate['risk_summary']['level'], 'no_travel')
            self.assertTrue(any(point['risk']['level'] == 'no_travel' for point in candidate['checkpoints']))
        self.assertIsNone(result['recommendation']['route_id'])
        self.assertIn('Every route contains a No Travel condition', result['recommendation']['explanation'])

    def test_geocoding_transport_timeout_retries_only_failed_lookup(self):
        self.open_url.side_effect = [
            URLError(TimeoutError(PROVIDER_URL)), provider_response({'results': [ORIGIN]}),
            provider_response({'results': [DESTINATION]}), provider_response({'routes': [self.provider_route(i) for i in range(3)]}),
        ]
        self.assertEqual(self.request_routes().status_code, 200)
        calls = self.open_url.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[0].args[0], calls[1].args[0])

    def test_truncated_route_body_retries_only_route_request(self):
        self.open_url.side_effect = [
            provider_response({'results': [ORIGIN]}), provider_response({'results': [DESTINATION]}),
            IncompleteRead(b''), provider_response({'routes': [self.provider_route(i) for i in range(3)]}),
        ]
        self.assertEqual(self.request_routes().status_code, 200)
        calls = self.open_url.call_args_list
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[2].args[0], calls[3].args[0])

    def test_encoded_provider_geometry_preserves_point_indices(self):
        route = self.provider_route()
        route['legs'] = [{'encodedPolyline': '_p~iF~ps|U_ulLnnqC_mqNvxq`@', 'encodedPolylinePrecision': 5}]
        self.set_provider_routes(route)
        response = self.request_routes()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['routes'][0]['coordinates'], [
            {'latitude': 38.5, 'longitude': -120.2}, {'latitude': 40.7, 'longitude': -120.95},
            {'latitude': 43.252, 'longitude': -126.453},
        ])

    @override_settings(ROUTE_CACHE_SECONDS=120, ROUTE_API_TIMING=True)
    def test_same_timed_trip_reuses_only_routes_when_interval_changes(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.set_provider_routes(*(self.provider_route(i) for i in range(3)))
        first = self.request_routes()
        second = self.request_routes(interval=50)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(self.open_url.call_count, 3)
        self.assertEqual(first['X-Route-Cache'], 'miss')
        self.assertEqual(second['X-Route-Cache'], 'hit')
        self.assertIn('tomtom_geocoding=0, tomtom_routing=0', second['X-Route-API-Requests'])
        for phase in ('geocoding', 'routing', 'checkpoints', 'weather', 'risk', 'recommendation', 'total'):
            self.assertIn(f'{phase};dur=', first['Server-Timing'])
        self.assertEqual(second.json()['routes'][0]['checkpoints'][1]['distance_from_origin_miles'], 50)

    @override_settings(ROUTE_CACHE_SECONDS=120, ROUTE_API_TIMING=True)
    def test_retry_does_not_reuse_an_incomplete_route_result(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.set_provider_routes(self.provider_route())
        self.assertEqual(self.request_routes().json()['routeCount'], 1)
        self.set_provider_routes(self.provider_route(), alternatives=[(self.provider_route(1),), (self.provider_route(2),)])
        retry = self.request_routes()
        self.assertEqual(retry.json()['routeCount'], 3)
        self.assertEqual(retry['X-Route-Cache'], 'miss')

    @override_settings(ROUTE_CACHE_SECONDS=120, ROUTE_API_TIMING=True)
    def test_departure_change_requests_fresh_geometry_and_matches_cached_forecast_to_new_eta(self):
        cache.clear()
        self.addCleanup(cache.clear)
        depart = self.departure
        first_hour = forecast_hour(depart)
        rows = {first_hour + hour * 3600: [10 + hour, 0, 0, 32, 0] for hour in range(8)}
        self.weather_fetch.side_effect = lambda coordinates, days, **_: [rows for _ in coordinates]
        self.set_provider_routes(self.provider_route())
        first = self.request_routes()
        self.departure = depart + timedelta(hours=1)
        self.set_provider_routes(self.provider_route())
        second = self.request_routes(departureTime=self.departure.isoformat())

        for result in (first, second):
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result['X-Route-Cache'], 'miss')
        self.weather_fetch.assert_called_once()
        origin_before = first.json()['routes'][0]['checkpoints'][0]
        origin_after = second.json()['routes'][0]['checkpoints'][0]
        self.assertEqual(origin_after['estimated_arrival_time_utc'], self.departure.isoformat().replace('+00:00', 'Z'))
        self.assertEqual(origin_after['weather']['wind_speed_mph'], origin_before['weather']['wind_speed_mph'] + 1)

    def test_weather_timeout_retains_routes_without_a_recommendation(self):
        self.set_provider_routes(self.provider_route(), self.provider_route(1))
        self.weather_fetch.side_effect = ForecastError('forecast_timeout')
        result = self.request_routes()
        self.assertEqual(result.status_code, 200)
        data = result.json()
        self.assertEqual(data['routeCount'], 2)
        self.assertEqual(data['weather']['complete_checkpoints'], 0)
        self.assertIsNone(data['recommendation']['route_id'])
        self.assertTrue(all(route['risk_summary']['level'] == 'unknown' for route in data['routes']))

    @override_settings(ROUTE_CACHE_SECONDS=120, ROUTE_API_TIMING=True, OPEN_METEO_API_KEY='')
    def test_weather_quota_cooldown_keeps_three_routes_across_trip_requests(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.set_provider_routes(*(self.provider_route(i) for i in range(3)))
        self.weather_fetch.side_effect = ForecastError('forecast_rate_limited', retry_after=180)
        first = self.request_routes()
        repeat = self.request_routes(loadWeight=45_000)

        for result in (first, repeat):
            self.assertEqual(result.status_code, 200)
            data = result.json()
            self.assertEqual(data['routeCount'], 3)
            self.assertEqual(data['weather']['complete_checkpoints'], 0)
            self.assertIsNone(data['recommendation']['route_id'])
            self.assertEqual(len(data['weather']['locations'][0]['hourly']), 49)
        self.weather_fetch.assert_called_once()
        self.assertIn('open_meteo=0', repeat['X-Route-API-Requests'])

    def test_invalid_and_low_confidence_locations_return_field_error(self):
        for candidates in [[], [geocode_result('Other place', 26, -85, confidence=0.5)]]:
            with self.subTest(candidates=candidates):
                self.open_url.side_effect = [provider_response({'results': candidates})]
                response = self.request_routes()
                self.assert_safe_error(response, 422, 'invalid_location')
                self.assertIn('origin', response.json()['fields'])
        self.assertEqual(self.open_url.call_count, 2)

    def test_ambiguous_location_requires_more_detail(self):
        other_city = geocode_result('Chicago, Nebraska, USA', 41.3, -96.2, confidence=0.97)
        self.open_url.side_effect = [provider_response({'results': [ORIGIN, other_city]})]
        response = self.request_routes(origin='Chicago')
        self.assert_safe_error(response, 422, 'ambiguous_location')
        self.assertIn('origin', response.json()['fields'])
        self.open_url.assert_called_once()

    def test_city_and_state_prefer_exact_municipality_over_earlier_results(self):
        wrong_state = {**ORIGIN, 'address': {**ORIGIN['address'], 'countrySubdivision': 'NE'}}
        neighborhood = {**ORIGIN, 'entityType': 'Neighbourhood', 'position': DESTINATION['position']}
        for query in ('chicago, il', 'Chicago, Illinois', 'Chicago IL', 'Chicago, IL, USA'):
            with self.subTest(query=query):
                self.open_url.side_effect = [provider_response({'results': [wrong_state, neighborhood, ORIGIN]})]
                result = TomTomClient(TEST_KEY).geocode(query, 'origin')
                self.assertEqual(result['label'], ORIGIN['address']['freeformAddress'])
                self.assertEqual(result['latitude'], ORIGIN['position']['lat'])

    def test_city_state_zip_resolves_postal_area_without_selecting_a_street(self):
        postal_area = {**ORIGIN, 'entityType': 'PostalCodeArea',
                       'address': {**ORIGIN['address'], 'postalCode': '60601'}}
        street = {**postal_area, 'entityType': None, 'position': DESTINATION['position']}
        wrong_zip = {**postal_area, 'address': {**postal_area['address'], 'postalCode': '60602'}}
        self.open_url.side_effect = [provider_response({'results': [street, wrong_zip, postal_area]})]
        result = TomTomClient(TEST_KEY).geocode('Chicago, IL 60601', 'origin')
        self.assertEqual(result['latitude'], ORIGIN['position']['lat'])

        another_area = {**postal_area, 'position': DESTINATION['position']}
        self.open_url.side_effect = [provider_response({'results': [postal_area, another_area]})]
        with self.assertRaises(TomTomError) as caught:
            TomTomClient(TEST_KEY).geocode('Chicago, IL 60601', 'origin')
        self.assertEqual(caught.exception.code, 'ambiguous_location')

    def test_city_selection_prefers_larger_municipality_over_nearby_fragment(self):
        position = ORIGIN['position']
        nearby = {**position, 'lon': position['lon'] + 0.22}
        city = municipality_with_bounds('Chicago, IL', 'Chicago', 'IL', position, 0.2)
        fragment = municipality_with_bounds('Chicago, IL', 'Chicago', 'IL', nearby, 0.015)
        self.open_url.side_effect = [provider_response({'results': [fragment, city]})]

        result = TomTomClient(TEST_KEY).geocode('Chicago, IL', 'origin')
        self.assertEqual(result['longitude'], position['lon'])

    def test_distinct_same_state_municipalities_are_still_ambiguous(self):
        position = ORIGIN['position']
        main = municipality_with_bounds('Chicago, IL', 'Chicago', 'IL', position, 0.2)
        distant = municipality_with_bounds('Chicago, IL', 'Chicago', 'IL', DESTINATION['position'], 0.015)
        nearby = {**position, 'lon': position['lon'] + 0.22}
        similar_size = municipality_with_bounds('Chicago, IL', 'Chicago', 'IL', nearby, 0.15)
        for candidate in (distant, similar_size):
            with self.subTest(candidate=candidate):
                self.open_url.side_effect = [provider_response({'results': [main, candidate]})]
                with self.assertRaises(TomTomError) as caught:
                    TomTomClient(TEST_KEY).geocode('Chicago, IL', 'origin')
                self.assertEqual(caught.exception.code, 'ambiguous_location')

    def test_explicit_us_state_rejects_other_state_matches(self):
        self.open_url.side_effect = [provider_response({'results': [ORIGIN]})]
        self.assert_safe_error(self.request_routes(origin='Chicago, TX'), 422, 'invalid_location')

    def test_aliases_with_identical_coordinates_stop_before_routing(self):
        alias = geocode_result('City of Chicago', 41.88, -87.63)
        self.open_url.side_effect = [
            provider_response({'results': [ORIGIN, alias]}), provider_response({'results': [alias]}),
        ]
        response = self.request_routes(destination='City of Chicago')
        self.assert_safe_error(response, 422, 'same_location')
        self.assertIn('destination', response.json()['fields'])
        self.assertEqual(self.open_url.call_count, 2)

    def test_no_routes_from_empty_result_or_tomtom_engine_error(self):
        self.set_provider_routes()
        self.assert_safe_error(self.request_routes(), 422, 'no_routes')
        for code in ('NO_ROUTE_FOUND', 'MAP_MATCHING_FAILURE'):
            with self.subTest(code=code):
                self.open_url.side_effect = [
                    provider_response({'results': [ORIGIN]}), provider_response({'results': [DESTINATION]}),
                    provider_failure(400, json.dumps({'detailedError': {'code': code, 'message': PROVIDER_URL}}).encode()),
                ]
                response = self.request_routes()
                self.assert_safe_error(response, 422, 'no_routes')
                self.assertEqual(response.json()['operation'], 'routing')
                self.assertEqual(response.json()['providerStatus'], 400)

    def test_malformed_route_progress_is_rejected_without_leaking_provider_data(self):
        route = self.provider_route()
        route['progress'][0]['distanceInMeters'] = PROVIDER_URL
        self.set_provider_routes(route)
        self.assert_safe_error(self.request_routes(), 502, 'provider_bad_response')

    def test_network_and_provider_failures_are_sanitized(self):
        cases = [
            (TimeoutError(PROVIDER_URL), 504, 'provider_timeout'),
            (URLError(TimeoutError(PROVIDER_URL)), 504, 'provider_timeout'),
            (ssl.SSLCertVerificationError(PROVIDER_URL), 502, 'provider_tls_error'),
            (URLError(ssl.SSLCertVerificationError(PROVIDER_URL)), 502, 'provider_tls_error'),
            (URLError(PROVIDER_URL), 502, 'provider_network_error'),
            (provider_failure(401, PROVIDER_URL.encode()), 502, 'provider_invalid_credentials'),
            (provider_failure(429), 429, 'provider_quota'),
            (provider_failure(403, b'<error>Quota exceeded</error>'), 429, 'provider_quota'),
            (provider_failure(403, PROVIDER_URL.encode()), 502, 'provider_access_denied'),
            (provider_failure(400, PROVIDER_URL.encode()), 502, 'provider_request_rejected'),
            (provider_failure(503, PROVIDER_URL.encode()), 502, 'provider_http_error'),
            (provider_failure(500, b'{"detailedError":{"code":"COMPUTE_TIME_LIMIT_EXCEEDED"}}'), 504, 'provider_timeout'),
            (BytesIO(b'Invalid JSON'), 502, 'provider_bad_response'),
            (provider_response({'results': None}), 502, 'provider_bad_response'),
        ]
        for upstream, status, code in cases:
            with self.subTest(status=status, code=code):
                self.open_url.side_effect = [upstream] * (2 if code == 'provider_timeout' and not isinstance(upstream, HTTPError) else 1)
                with self.assertLogs('django.request', level='WARNING') as logs:
                    response = self.request_routes()
                    self.assert_safe_error(response, status, code)
                    self.assertEqual(response.json()['operation'], 'geocoding')
                    self.assertEqual(response.json().get('providerStatus'), getattr(upstream, 'code', None))
                self.assertNotIn(TEST_KEY, '\n'.join(logs.output))
                self.assertNotIn('api.tomtom.com', '\n'.join(logs.output))
