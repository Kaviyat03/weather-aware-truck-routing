from bisect import bisect_left
from datetime import UTC, timedelta
from itertools import pairwise
from math import asin, atan2, cos, degrees, hypot, radians, sin, sqrt

from .tomtom import METERS_PER_MILE


EARTH_RADIUS_METERS = 6_371_008.8
DISTANCE_TOLERANCE_MILES = 1e-9


def _central_angle(start, end):
    start_lat, start_lon = start
    end_lat, end_lon = end
    haversine = sin((end_lat - start_lat) / 2) ** 2
    haversine += cos(start_lat) * cos(end_lat) * sin((end_lon - start_lon) / 2) ** 2
    return 2 * asin(sqrt(min(1, haversine)))


def _interpolate_position(start, end, fraction):
    # Interpolate along the great circle between neighboring polyline vertices.
    angle = _central_angle(start, end)
    if angle == 0:
        return {'latitude': degrees(start[0]), 'longitude': degrees(start[1])}

    start_lat, start_lon = start
    end_lat, end_lon = end
    start_weight = sin((1 - fraction) * angle) / sin(angle)
    end_weight = sin(fraction * angle) / sin(angle)
    x = start_weight * cos(start_lat) * cos(start_lon) + end_weight * cos(end_lat) * cos(end_lon)
    y = start_weight * cos(start_lat) * sin(start_lon) + end_weight * cos(end_lat) * sin(end_lon)
    z = start_weight * sin(start_lat) + end_weight * sin(end_lat)
    return {'latitude': degrees(atan2(z, hypot(x, y))), 'longitude': degrees(atan2(y, x))}


def _progress_anchors(progress, field, last_index, total, units=1):
    endpoints = [(0, 0), (last_index, total)]
    anchors = endpoints[:1]
    for sample in sorted(progress, key=lambda item: item['pointIndex']):
        index = sample['pointIndex']
        observed = sample.get(field)
        if observed is None or index in (0, last_index):
            continue

        value = observed / units
        prior_index, prior_value = anchors[-1]
        if not prior_value <= value <= total or (index == prior_index and value != prior_value):
            return endpoints
        if index != prior_index:
            anchors.append((index, value))
    return [*anchors, endpoints[-1]]


def _vertex_distances(geometry_distances, anchors):
    if any(geometry_distances[start] == geometry_distances[end] and start_miles != end_miles
           for (start, start_miles), (end, end_miles) in pairwise(anchors)):
        anchors = [anchors[0], anchors[-1]]

    distances = [0.0]
    for (start, start_miles), (end, end_miles) in pairwise(anchors):
        geometry_start = geometry_distances[start]
        span = geometry_distances[end] - geometry_start
        if span:
            scale = (end_miles - start_miles) / span
            distances.extend(min(end_miles, start_miles + (geometry_distances[index] - geometry_start) * scale)
                             for index in range(start + 1, end))
        else:
            distances.extend([start_miles] * (end - start - 1))
        distances.append(end_miles)
    return distances


def _elapsed_seconds(target, timing_distances, timing_seconds):
    right = bisect_left(timing_distances, target)
    if timing_distances[right] == target:
        return round(timing_seconds[right])
    left = right - 1
    fraction = (target - timing_distances[left]) / (timing_distances[right] - timing_distances[left])
    return round(timing_seconds[left] + fraction * (timing_seconds[right] - timing_seconds[left]))


def generate_checkpoints(route, departure, interval):
    """Sample a normalized TomTom route at multiples of interval miles.

    Without usable interior timing anchors, distribute the provider's total duration
    proportionally to route distance. Without interior distance anchors, scale the
    measured polyline lengths to the provider's total distance.
    """
    coordinates = route['coordinates']
    total_miles = route['distanceMiles']
    total_seconds = route['durationSeconds']
    progress = route['progress']
    departure_utc = departure.astimezone(UTC)
    last_index = len(coordinates) - 1
    checkpoints = []

    def append_checkpoint(position, distance, elapsed, vertex_index):
        arrival = departure_utc + timedelta(seconds=elapsed)
        checkpoints.append({
            'checkpoint_id': f'{route["id"]}-checkpoint-{len(checkpoints) + 1}',
            **position,
            'geometry_vertex_index': vertex_index,
            'distance_from_origin_miles': round(distance, 6),
            'cumulative_travel_time_seconds': elapsed,
            'estimated_arrival_time_utc': arrival.isoformat().replace('+00:00', 'Z'),
        })

    append_checkpoint(coordinates[0], 0, 0, 0)
    if interval < total_miles - DISTANCE_TOLERANCE_MILES:
        points = [(radians(point['latitude']), radians(point['longitude'])) for point in coordinates]
        geometry_distances = [0.0]
        for start, end in pairwise(points):
            geometry_distances.append(geometry_distances[-1] + EARTH_RADIUS_METERS * _central_angle(start, end))

        # Coincident vertices cannot locate interior samples. Preserve the real endpoints.
        if geometry_distances[-1] > 0:
            distance_anchors = _progress_anchors(progress, 'distanceMeters', last_index, total_miles, METERS_PER_MILE)
            vertex_distances = _vertex_distances(geometry_distances, distance_anchors)
            time_anchors = _progress_anchors(progress, 'travelTimeSeconds', last_index, total_seconds)
            timing_distances = [vertex_distances[index] for index, _ in time_anchors]
            timing_seconds = [seconds for _, seconds in time_anchors]

            target = interval
            while target < total_miles - DISTANCE_TOLERANCE_MILES:
                right = bisect_left(vertex_distances, target)
                position = coordinates[right]
                if vertex_distances[right] != target:
                    left = right - 1
                    fraction = (target - vertex_distances[left]) / (vertex_distances[right] - vertex_distances[left])
                    position = _interpolate_position(points[left], points[right], fraction)
                elapsed = _elapsed_seconds(target, timing_distances, timing_seconds)
                # The vertex at or immediately after this checkpoint on the route.
                append_checkpoint(position, target, elapsed, right)
                target += interval

    append_checkpoint(coordinates[-1], total_miles, total_seconds, last_index)
    return checkpoints
