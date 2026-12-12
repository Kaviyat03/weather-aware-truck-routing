import json
import ssl
from datetime import UTC, datetime
from http.client import HTTPException, IncompleteRead
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode

import truststore
from django.views.decorators.debug import sensitive_variables

from .geocoding import dominant_municipality, matches_us_municipality, us_city_and_state
from .performance import measure_stage
from .provider_http import open_https, read_json, read_payload


BASE_URL = 'https://api.tomtom.com'
CONNECT_TIMEOUT_SECONDS = 4
GEOCODING_READ_TIMEOUT_SECONDS = 8
ROUTING_READ_TIMEOUT_SECONDS = 14
REQUESTED_ROUTE_COUNT = 3
METERS_PER_MILE = 1609.344
MIN_MATCH_CONFIDENCE = 0.75
AMBIGUITY_MARGIN = 0.05


class TomTomError(Exception):
    def __init__(self, code, message, status, field=None, *, operation=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.field = field
        self.operation = operation
        self.provider_status = None
        self.transport_phase = None


def _provider_http_error(status):
    if 400 <= status < 500:
        return TomTomError('provider_request_rejected', 'TomTom rejected the request. Check the locations and departure time.', 502)
    return TomTomError('provider_http_error', 'TomTom returned a service error. Try again shortly.', 502)


def _bad_response_error(operation=None):
    return TomTomError('provider_bad_response', 'TomTom returned an incomplete or invalid response.', 502, operation=operation)


def _timeout_error():
    return TomTomError('provider_timeout', 'The routing service timed out. Try Find Routes again.', 504)


def _no_routes_error():
    return TomTomError('no_routes', 'No truck routes were found. Try endpoints near a truck-accessible road.', 422, operation='routing')


def _transport_error(error):
    if isinstance(error, TimeoutError):
        return _timeout_error()
    if isinstance(error, ssl.SSLError):
        message = 'Django could not establish a secure connection to TomTom. Check the backend TLS configuration.'
        if isinstance(error, ssl.SSLCertVerificationError):
            message = 'Django could not verify the TomTom TLS certificate. Check the system certificate trust store.'
        return TomTomError('provider_tls_error', message, 502)
    return TomTomError('provider_network_error', 'Django could not reach TomTom. Check the backend network connection.', 502)


def _retryable_transport(error, operation):
    if isinstance(error, TimeoutError):
        return operation == 'geocoding' or getattr(error, 'provider_phase', None) == 'connect'
    return isinstance(error, (ConnectionError, IncompleteRead, EOFError))


@sensitive_variables()
def _translate_http_error(error):
    with error:
        if error.code in (408, 504):
            return _timeout_error()
        if error.code == 401:
            return TomTomError(
                'provider_invalid_credentials', 'TomTom rejected the API key. Check that backend/.env contains a current key and restart Django.', 502,
            )
        if error.code in (403, 429):
            # TomTom can return XML for quota and authentication failures.
            body = read_payload(error, 8192).lower() if error.code == 403 else b''
            quota_markers = (b'quota', b'rate limit', b'ratelimit', b'volume limit', b'over qps', b'over queries per second')
            if error.code == 429 or any(marker in body for marker in quota_markers):
                return TomTomError(
                    'provider_quota', 'TomTom request limit reached. Try again later or check the account quota.', 429,
                )
            return TomTomError(
                'provider_access_denied', 'TomTom denied access. Check that this key is enabled for Geocoding and Routing in MyTomTom.', 502,
            )
        if error.code in (400, 500):
            try:
                code = json.loads(read_payload(error, 8192)).get('detailedError', {}).get('code')
            except (ValueError, AttributeError):
                return _provider_http_error(error.code)
            if code in ('NO_ROUTE_FOUND', 'MAP_MATCHING_FAILURE'):
                return _no_routes_error()
            if code == 'COMPUTE_TIME_LIMIT_EXCEEDED':
                return _timeout_error()
    return _provider_http_error(error.code)


def _point(data):
    latitude = float(data['latitude'])
    longitude = float(data['longitude'])
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError('Invalid provider coordinates.')
    return {'latitude': latitude, 'longitude': longitude}


def _location(candidate):
    label = candidate['address']['freeformAddress']
    if not isinstance(label, str) or not label.strip():
        raise ValueError('Missing location label.')
    return {'label': label, **_point({
        'latitude': candidate['position']['lat'], 'longitude': candidate['position']['lon'],
    })}


def _same_position(first, second):
    return first['latitude'] == second['latitude'] and first['longitude'] == second['longitude']


def _match_confidence(candidate):
    score = (candidate.get('matchConfidence') or {}).get('score')
    return score if type(score) in (int, float) and 0 <= score <= 1 else None


def _choose_geocode(candidates, city_state, field):
    if city_state:
        candidates = [
            candidate for candidate in candidates
            if matches_us_municipality(candidate, city_state)
            and (_match_confidence(candidate) or 0) >= MIN_MATCH_CONFIDENCE
        ]
    if not candidates:
        return None

    best = candidates[0]
    confidence = _match_confidence(best)
    if confidence is not None and confidence < MIN_MATCH_CONFIDENCE:
        return None

    position = _location(best)
    matches = {(position['latitude'], position['longitude']): best}
    for candidate in candidates[1:]:
        score = _match_confidence(candidate)
        if city_state or confidence is None or score is None or score >= confidence - AMBIGUITY_MARGIN:
            location = _location(candidate)
            matches.setdefault((location['latitude'], location['longitude']), candidate)

    if len(matches) == 1:
        return position
    if city_state:
        municipality = dominant_municipality(matches.values())
        if municipality is not None:
            return _location(municipality)

    message = (
        f'Multiple places match the {field}. Enter a street address or ZIP code.' if city_state
        else f'Add a state, country, or street address to narrow down the {field}.'
    )
    raise TomTomError('ambiguous_location', message, 422, field)


def _polyline_deltas(encoded):
    value = shift = 0
    for character in encoded:
        part = ord(character) - 63
        if not 0 <= part <= 63 or shift > 30:
            raise ValueError('Invalid encoded polyline.')
        value |= (part & 31) << shift
        if part < 32:
            yield ~(value >> 1) if value & 1 else value >> 1
            value = shift = 0
        else:
            shift += 5
    if shift:
        raise ValueError('Incomplete encoded polyline.')


def _leg_points(leg):
    if 'points' in leg:
        return [_point(point) for point in leg['points']]

    precision = leg['encodedPolylinePrecision']
    if precision not in (5, 7):
        raise ValueError('Invalid encoded polyline precision.')
    multiplier = 10 ** precision
    latitude = longitude = 0
    points = []
    deltas = _polyline_deltas(leg['encodedPolyline'])
    for latitude_delta, longitude_delta in zip(deltas, deltas, strict=True):
        latitude += latitude_delta
        longitude += longitude_delta
        points.append(_point({'latitude': latitude / multiplier, 'longitude': longitude / multiplier}))
    return points


def _normalize_route(route, number):
    summary = route['summary']
    distance = summary['lengthInMeters']
    duration = summary['travelTimeInSeconds']
    arrival = datetime.fromisoformat(summary['arrivalTime'])
    coordinates = [point for leg in route['legs'] for point in _leg_points(leg)]
    if (type(distance) is not int or distance <= 0 or type(duration) is not int
            or duration <= 0 or arrival.utcoffset() is None or len(coordinates) < 2):
        raise ValueError('Incomplete route summary or geometry.')

    # TomTom progress entries refer to indices in the joined route geometry.
    progress = []
    for sample in route.get('progress') or []:
        index = sample['pointIndex']
        distance_meters = sample.get('distanceInMeters')
        travel_time = sample.get('travelTimeInSeconds')
        if type(index) is not int or not 0 <= index < len(coordinates):
            raise ValueError('Invalid route progress index.')
        for value in (distance_meters, travel_time):
            if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
                raise ValueError('Invalid route progress measurement.')
        progress.append({
            'pointIndex': index,
            'distanceMeters': distance_meters,
            'travelTimeSeconds': travel_time,
        })

    return {
        'id': f'route-{number}',
        'name': f'Route {number}',
        'distanceMiles': distance / METERS_PER_MILE,
        'durationSeconds': duration,
        'arrivalTime': arrival.astimezone(UTC).isoformat().replace('+00:00', 'Z'),
        'coordinates': coordinates,
        'progress': progress,
    }


class TomTomClient:
    def __init__(self, api_key, *, profile=None):
        if not api_key:
            raise TomTomError('missing_api_key', 'Set TOMTOM_API_KEY in backend/.env and restart Django.', 503)
        if not api_key.isascii() or not api_key.isalnum():
            raise TomTomError(
                'invalid_api_key', 'Replace TOMTOM_API_KEY in backend/.env with a valid MyTomTom key and restart Django.', 503,
            )
        self._api_key = api_key
        self._profile = profile
        self._tls_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)

    @sensitive_variables()
    def _request_json(self, path, parameters, *, operation):
        url = f'{BASE_URL}{path}?{urlencode([*parameters, ("key", self._api_key)])}'
        read_timeout = ROUTING_READ_TIMEOUT_SECONDS if operation == 'routing' else GEOCODING_READ_TIMEOUT_SECONDS
        for attempt in range(2):
            if self._profile:
                self._profile.count(f'tomtom_{operation}')
            try:
                with open_https(url, connect_timeout=CONNECT_TIMEOUT_SECONDS, read_timeout=read_timeout,
                                context=self._tls_context) as response:
                    data = read_json(response)
            except HTTPError as error:
                try:
                    failure = _translate_http_error(error)
                except (OSError, HTTPException, EOFError):
                    failure = _provider_http_error(error.code)
                failure.provider_status = error.code
            except (OSError, HTTPException, EOFError) as error:
                reason = error.reason if isinstance(error, URLError) else error
                if attempt == 0 and _retryable_transport(reason, operation):
                    continue
                failure = _transport_error(reason)
                failure.transport_phase = getattr(reason, 'provider_phase', 'response')
            except ValueError:
                failure = _bad_response_error()
            else:
                if isinstance(data, dict):
                    return data
                failure = _bad_response_error()

            failure.operation = operation
            raise failure from None

    def geocode(self, query, field):
        city_state = us_city_and_state(query)
        params = [('limit', 5)]
        if city_state:
            params.extend([('countrySet', 'US'), ('entityTypeSet', 'Municipality')])
        data = self._request_json(
            f'/search/2/geocode/{quote(query, safe="")}.json', params, operation='geocoding',
        )
        try:
            candidates = data['results']
            if not isinstance(candidates, list):
                raise ValueError('Invalid geocoding response.')
            location = _choose_geocode(candidates, city_state, field)
            if location is not None:
                return location
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise _bad_response_error('geocoding') from None
        raise TomTomError(
            'invalid_location', f'The {field} could not be located. Check the spelling or enter a full address.', 422, field,
        )

    def calculate_routes(self, origin, destination, departure):
        start = f'{origin["latitude"]},{origin["longitude"]}'
        end = f'{destination["latitude"]},{destination["longitude"]}'
        data = self._request_json(f'/routing/1/calculateRoute/{start}:{end}/json', [
            ('travelMode', 'truck'),
            ('vehicleCommercial', 'true'),
            ('maxAlternatives', REQUESTED_ROUTE_COUNT - 1),
            ('departAt', departure.isoformat(timespec='seconds')),
            ('routeRepresentation', 'encodedPolyline'),
            ('extendedRouteRepresentation', 'distance'),
            ('extendedRouteRepresentation', 'travelTime'),
        ], operation='routing')
        try:
            routes = data['routes']
            if not isinstance(routes, list):
                raise ValueError('Invalid routes response.')
            if not routes:
                raise _no_routes_error()
            return [_normalize_route(route, index) for index, route in enumerate(routes, start=1)]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise _bad_response_error('routing') from None

    def plan_trip(self, origin_query, destination_query, departure):
        with measure_stage(self._profile, 'geocoding'):
            origin = self.geocode(origin_query, 'origin')
            destination = self.geocode(destination_query, 'destination')
        if _same_position(origin, destination):
            raise TomTomError(
                'same_location',
                'Origin and destination resolve to the same place. Choose a different destination.',
                422,
                'destination',
            )

        with measure_stage(self._profile, 'routing'):
            routes = self.calculate_routes(origin, destination, departure)
        return {
            'origin': origin,
            'destination': destination,
            'requestedRouteCount': REQUESTED_ROUTE_COUNT,
            'routeCount': len(routes),
            'routes': routes,
        }
