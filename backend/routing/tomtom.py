import json
import logging
import ssl
from datetime import UTC, datetime
from http.client import HTTPException, IncompleteRead
from itertools import pairwise
from math import cos, hypot, isfinite, radians
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode

import truststore
from django.views.decorators.debug import sensitive_variables

from .geocoding import dominant_municipality, matches_us_locality, us_city_and_state, us_city_state_zip
from .performance import measure_stage
from .provider_http import open_https, read_json, read_payload


BASE_URL = 'https://api.tomtom.com'
logger = logging.getLogger('django')
CONNECT_TIMEOUT_SECONDS = 4
GEOCODING_READ_TIMEOUT_SECONDS = 8
ROUTING_READ_TIMEOUT_SECONDS = 14
REQUESTED_ROUTE_COUNT = 3
METERS_PER_MILE = 1609.344
MIN_MATCH_CONFIDENCE = 0.75
AMBIGUITY_MARGIN = 0.05
GEOMETRY_TOLERANCE_METERS = 25
ROUTING_BUDGET_SECONDS = 34
ALTERNATIVE_WINDOW_SECONDS = 19
ALTERNATIVE_CONNECT_TIMEOUT_SECONDS = 2
ALTERNATIVE_READ_TIMEOUT_SECONDS = 6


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


def _choose_geocode(candidates, city_state, field, postal=None):
    if postal:
        locality, postal_code = postal
        candidates = [
            candidate for candidate in candidates
            if candidate.get('entityType') == 'PostalCodeArea'
            and candidate['address'].get('postalCode') == postal_code
            and matches_us_locality(candidate, locality)
            and (_match_confidence(candidate) or 0) >= MIN_MATCH_CONFIDENCE
        ]
    elif city_state:
        candidates = [
            candidate for candidate in candidates
            if candidate.get('entityType') == 'Municipality' and matches_us_locality(candidate, city_state)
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
        if city_state or postal or confidence is None or score is None or score >= confidence - AMBIGUITY_MARGIN:
            location = _location(candidate)
            matches.setdefault((location['latitude'], location['longitude']), candidate)

    if len(matches) == 1:
        return position
    if city_state:
        municipality = dominant_municipality(matches.values())
        if municipality is not None:
            return _location(municipality)

    if postal:
        message = f'Multiple places match the {field} ZIP code. Enter a street address.'
    elif city_state:
        message = f'Multiple places match the {field}. Enter a street address or ZIP code.'
    else:
        message = f'Add a state, country, or street address to narrow down the {field}.'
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
    coordinates, provider_indices, joins = [], [], []
    cumulative_distance = cumulative_seconds = 0
    for leg in route['legs']:
        points = _leg_points(leg)
        if not points or (coordinates and _geometry_distance(coordinates[-1], points[0]) > GEOMETRY_TOLERANCE_METERS):
            raise ValueError('Disconnected route legs.')
        start = 0
        if coordinates and coordinates[-1] == points[0]:
            provider_indices.append(len(coordinates) - 1)
            start = 1
        provider_indices.extend(range(len(coordinates), len(coordinates) + len(points) - start))
        coordinates.extend(points[start:])
        leg_distance = (leg.get('summary') or {}).get('lengthInMeters')
        leg_seconds = (leg.get('summary') or {}).get('travelTimeInSeconds')
        if cumulative_distance is not None and all(type(value) is int and value >= 0 for value in (leg_distance, leg_seconds)):
            cumulative_distance += leg_distance
            cumulative_seconds += leg_seconds
            joins.append({'pointIndex': len(coordinates) - 1, 'distanceMeters': cumulative_distance,
                          'travelTimeSeconds': cumulative_seconds})
        else:
            cumulative_distance = None
    if (type(distance) is not int or distance <= 0 or type(duration) is not int
            or duration <= 0 or arrival.utcoffset() is None
            or not any(_geometry_distance(a, b) > 0 for a, b in pairwise(coordinates))):
        raise ValueError('Incomplete route summary or geometry.')

    # TomTom progress entries refer to indices in the joined route geometry.
    progress_by_index = {}
    samples = route.get('progress') or []
    # TomTom indices are route-wide. The terminal index identifies whether the shared leg
    # endpoints were already joined by the provider or must be remapped here.
    indices = (range(len(coordinates)) if samples and samples[-1]['pointIndex'] == len(coordinates) - 1
               else provider_indices)
    for sample in samples:
        index = sample['pointIndex']
        distance_meters = sample.get('distanceInMeters')
        travel_time = sample.get('travelTimeInSeconds')
        if type(index) is not int or not 0 <= index < len(indices):
            raise ValueError('Invalid route progress index.')
        for value in (distance_meters, travel_time):
            if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
                raise ValueError('Invalid route progress measurement.')
        joined_index = indices[index]
        progress_by_index[joined_index] = {
            'pointIndex': joined_index,
            'distanceMeters': distance_meters,
            'travelTimeSeconds': travel_time,
        }

    for join in joins:
        if 0 < join['pointIndex'] < len(coordinates) - 1 and join['distanceMeters'] <= distance and join['travelTimeSeconds'] <= duration:
            progress_by_index.setdefault(join['pointIndex'], join)

    return {
        'id': f'route-{number}',
        'name': f'Route {number}',
        'distanceMiles': distance / METERS_PER_MILE,
        'durationSeconds': duration,
        'arrivalTime': arrival.astimezone(UTC).isoformat().replace('+00:00', 'Z'),
        'coordinates': coordinates,
        'progress': sorted(progress_by_index.values(), key=lambda point: point['pointIndex']),
    }


def _geometry_distance(first, second, longitude_scale=None):
    if longitude_scale is None:
        longitude_scale = cos(radians((first['latitude'] + second['latitude']) / 2))
    longitude_delta = (second['longitude'] - first['longitude'] + 180) % 360 - 180
    return 111_195 * hypot(second['latitude'] - first['latitude'], longitude_delta * longitude_scale)


def _geometry_samples(points, sample_count=65):
    # Compare equal fractions of measured length so extra provider vertices do not imply a different route.
    longitude_scale = cos(radians((points[0]['latitude'] + points[-1]['latitude']) / 2))
    distances = [0.0]
    for first, second in pairwise(points):
        distances.append(distances[-1] + _geometry_distance(first, second, longitude_scale))

    yield points[0]
    right = 1
    for index in range(1, sample_count - 1):
        target = distances[-1] * index / (sample_count - 1)
        while distances[right] < target:
            right += 1
        start, end = points[right - 1:right + 1]
        fraction = (target - distances[right - 1]) / (distances[right] - distances[right - 1])
        longitude_delta = (end['longitude'] - start['longitude'] + 180) % 360 - 180
        yield {
            'latitude': start['latitude'] + (end['latitude'] - start['latitude']) * fraction,
            'longitude': start['longitude'] + longitude_delta * fraction,
        }
    yield points[-1]


def _same_route(first, second):
    first_points, second_points = first['coordinates'], second['coordinates']
    if first_points == second_points:
        return True
    if abs(first['distanceMiles'] - second['distanceMiles']) * METERS_PER_MILE > GEOMETRY_TOLERANCE_METERS:
        return False
    return all(_geometry_distance(a, b) <= GEOMETRY_TOLERANCE_METERS
               for a, b in zip(_geometry_samples(first_points), _geometry_samples(second_points)))


def _project(point, origin, scale):
    delta = (point['longitude'] - origin['longitude'] + 180) % 360 - 180
    return 111_195 * delta * scale, 111_195 * (point['latitude'] - origin['latitude'])


def _corridor_waypoint(route, fraction, side):
    coordinates = route['coordinates']
    length = route['distanceMiles'] * METERS_PER_MILE
    if length < 12_000:
        return None
    samples = list(_geometry_samples(coordinates))
    index = round(fraction * (len(samples) - 1))
    anchor = samples[index]
    scale = cos(radians(anchor['latitude']))
    east, north = _project(samples[index + 4], samples[index - 4], scale)
    norm = hypot(east, north)
    if norm < 100 or scale < 0.15:
        return None

    offset = min(68_000, max(4_000, length * 0.12))
    latitude = anchor['latitude'] + side * east / norm * offset / 111_195
    longitude = anchor['longitude'] - side * north / norm * offset / (111_195 * scale)
    longitude = (longitude + 180) % 360 - 180
    radius = round(offset * 0.60)
    return f'circle({latitude:.5f},{longitude:.5f},{radius})' if abs(latitude) <= 90 else None


def _distance_to_segment(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if not length_squared:
        return hypot(point[0] - start[0], point[1] - start[1])
    fraction = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared
    fraction = min(1, max(0, fraction))
    return hypot(point[0] - start[0] - fraction * dx, point[1] - start[1] - fraction * dy)


def _different_corridor(candidate, other):
    origin = other['coordinates'][0]
    scale = cos(radians(origin['latitude']))
    path = [_project(point, origin, scale) for point in _geometry_samples(other['coordinates'])]
    edges = list(pairwise(path))
    tolerance = min(2_000, max(450, other['distanceMiles'] * METERS_PER_MILE * 0.004))
    distinct = 0
    for point in _geometry_samples(candidate['coordinates']):
        position = _project(point, origin, scale)
        if all(_distance_to_segment(position, a, b) > tolerance for a, b in edges):
            distinct += 1
            if distinct >= 6:
                return True
    return False


def _retraced_distance(coordinates):
    edges = set()
    repeated = 0
    for first, second in pairwise(coordinates):
        edge = tuple(sorted((
            (first['latitude'], first['longitude']), (second['latitude'], second['longitude']),
        )))
        if edge in edges:
            repeated += _geometry_distance(first, second)
        edges.add(edge)
    return repeated


def _backward_distance(coordinates, origin, scale, east, north):
    positions = (_project(point, origin, scale) for point in coordinates)
    progress = (x * east + y * north for x, y in positions)
    return sum(max(0, previous - current) for previous, current in pairwise(progress))


def _practical_alternative(candidate, primary):
    primary_meters = primary['distanceMiles'] * METERS_PER_MILE
    path = candidate['coordinates']
    if (candidate['distanceMiles'] > primary['distanceMiles'] * 1.55
            or candidate['durationSeconds'] > primary['durationSeconds'] * 1.70
            or _retraced_distance(path) >= max(1_600, primary_meters * 0.015)):
        return False

    origin = primary['coordinates'][0]
    scale = cos(radians(origin['latitude']))
    east, north = _project(primary['coordinates'][-1], origin, scale)
    direct = hypot(east, north)
    if direct < 1_600:
        return True
    direction = (east / direct, north / direct)
    primary_reverse = _backward_distance(primary['coordinates'], origin, scale, *direction)
    candidate_reverse = _backward_distance(path, origin, scale, *direction)
    return candidate_reverse <= primary_reverse + max(3_200, primary_meters * 0.08)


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
    def _request_json(self, path, parameters, *, operation, alternative_budget=None):
        url = f'{BASE_URL}{path}?{urlencode([*parameters, ("key", self._api_key)])}'
        read_timeout = ROUTING_READ_TIMEOUT_SECONDS if operation == 'routing' else GEOCODING_READ_TIMEOUT_SECONDS
        connect_timeout = CONNECT_TIMEOUT_SECONDS
        attempts = 2
        if alternative_budget is not None:
            connect_timeout = min(ALTERNATIVE_CONNECT_TIMEOUT_SECONDS, alternative_budget / 3)
            read_timeout = min(ALTERNATIVE_READ_TIMEOUT_SECONDS, alternative_budget - connect_timeout)
            attempts = 1
        for attempt in range(attempts):
            if self._profile:
                self._profile.count(f'tomtom_{operation}')
            try:
                with open_https(url, connect_timeout=connect_timeout, read_timeout=read_timeout,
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
                if attempt + 1 < attempts and _retryable_transport(reason, operation):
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
        postal = us_city_state_zip(query)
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
            location = _choose_geocode(candidates, city_state, field, postal)
            if location is not None:
                return location
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise _bad_response_error('geocoding') from None
        raise TomTomError(
            'invalid_location', f'The {field} could not be located. Check the spelling or enter a full address.', 422, field,
        )

    def calculate_routes(self, origin, destination, departure, *, deadline=None):
        if deadline is None:
            deadline = monotonic() + ROUTING_BUDGET_SECONDS
        start = f'{origin["latitude"]},{origin["longitude"]}'
        end = f'{destination["latitude"]},{destination["longitude"]}'
        common = [
            ('travelMode', 'truck'),
            ('vehicleCommercial', 'true'),
            ('departAt', departure.isoformat(timespec='seconds')),
            ('routeRepresentation', 'encodedPolyline'),
            ('extendedRouteRepresentation', 'distance'),
            ('extendedRouteRepresentation', 'travelTime'),
        ]
        stats = dict(primary=0, attempts=0, raw=0, normalized=0, duplicates=0, rejected=0, accepted=0)
        distinct = []

        def accept(data, *, fallback=False):
            routes = data.get('routes')
            if not isinstance(routes, list):
                raise ValueError('Invalid routes response.')
            stats['raw'] += len(routes)
            if not fallback:
                stats['primary'] = len(routes)
            if not routes and not fallback:
                raise _no_routes_error()
            for route in routes:
                try:
                    candidate = _normalize_route(route, len(distinct) + 1)
                except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
                    if not fallback:
                        raise
                    stats['rejected'] += 1
                    continue
                stats['normalized'] += 1
                if any(_same_route(candidate, existing) or not _different_corridor(candidate, existing)
                       for existing in distinct):
                    stats['duplicates'] += 1
                elif distinct and not _practical_alternative(candidate, distinct[0]):
                    stats['rejected'] += 1
                elif len(distinct) < REQUESTED_ROUTE_COUNT:
                    distinct.append(candidate)

        data = self._request_json(f'/routing/1/calculateRoute/{start}:{end}/json', [
            *common, ('maxAlternatives', REQUESTED_ROUTE_COUNT - 1), ('alternativeType', 'anyRoute'),
        ], operation='routing')
        try:
            accept(data)
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise _bad_response_error('routing') from None

        deadline = min(deadline, monotonic() + ALTERNATIVE_WINDOW_SECONDS)
        attempted_waypoints = set()
        productive_side = -1
        for fraction, side in ((0.50, 1), (0.50, -1), (0.68, 0)):
            remaining = deadline - monotonic()
            if len(distinct) == REQUESTED_ROUTE_COUNT or remaining < 2:
                break
            side = side or productive_side
            waypoint = _corridor_waypoint(distinct[0], fraction, side)
            if waypoint is None or waypoint in attempted_waypoints:
                continue
            attempted_waypoints.add(waypoint)
            stats['attempts'] += 1
            previous_count = len(distinct)
            try:
                alternative = self._request_json(f'/routing/1/calculateRoute/{start}:{waypoint}:{end}/json', [
                    *common, ('maxAlternatives', 0), ('avoid', 'alreadyUsedRoads'),
                ], operation='routing', alternative_budget=remaining)
                accept(alternative, fallback=True)
            except TomTomError as error:
                logger.info('TomTom corridor attempt %d ended with %s.', stats['attempts'], error.code)
                if error.status == 429 or error.code in {'provider_access_denied', 'provider_invalid_credentials', 'provider_tls_error'}:
                    break
            except (TypeError, ValueError):
                stats['rejected'] += 1
            if len(distinct) > previous_count:
                productive_side = side

        stats['accepted'] = len(distinct)
        summary = ', '.join(f'{key}={value}' for key, value in stats.items())
        logger.info('TomTom truck route search (%s).', summary)
        if self._profile:
            self._profile.route_search = summary
        return distinct

    def plan_trip(self, origin_query, destination_query, departure):
        deadline = monotonic() + ROUTING_BUDGET_SECONDS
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
            routes = self.calculate_routes(origin, destination, departure, deadline=deadline)
        return {
            'origin': origin,
            'destination': destination,
            'requestedRouteCount': REQUESTED_ROUTE_COUNT,
            'routeCount': len(routes),
            'routes': routes,
        }
