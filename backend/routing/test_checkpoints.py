from datetime import datetime, timedelta, timezone

from django.test import SimpleTestCase

from .checkpoints import generate_checkpoints
from .tomtom import METERS_PER_MILE


DEPARTURE = datetime(2030, 1, 1, 23, 30, tzinfo=timezone(timedelta(hours=-6)))


def make_route(distance, *, duration=4000, points=((0, 0), (0, 1)), progress=()):
    return {
        'id': 'route-1',
        'distanceMiles': distance,
        'durationSeconds': duration,
        'coordinates': [{'latitude': lat, 'longitude': lon} for lat, lon in points],
        'progress': progress,
    }


class CheckpointTests(SimpleTestCase):
    def test_supported_intervals_include_final_partial_segment(self):
        route = make_route(107.5)
        for interval in (10, 25, 50):
            with self.subTest(interval=interval):
                checkpoints = generate_checkpoints(route, DEPARTURE, interval)
                self.assertEqual([cp['distance_from_origin_miles'] for cp in checkpoints],
                                 [*range(0, 107, interval), 107.5])
                self.assertEqual(checkpoints[0]['longitude'], route['coordinates'][0]['longitude'])
                self.assertEqual(checkpoints[-1]['longitude'], route['coordinates'][-1]['longitude'])
                self.assertEqual(checkpoints[-1]['cumulative_travel_time_seconds'], route['durationSeconds'])

    def test_exact_interval_boundary_includes_destination_once(self):
        checkpoints = generate_checkpoints(make_route(100), DEPARTURE, 25)
        self.assertEqual([cp['distance_from_origin_miles'] for cp in checkpoints], [0, 25, 50, 75, 100])
        self.assertEqual(checkpoints[-1]['checkpoint_id'], 'route-1-checkpoint-5')

    def test_short_route_includes_origin_and_destination(self):
        route = make_route(3, duration=120, points=((4, 5), (5, 6)))
        start, end = generate_checkpoints(route, DEPARTURE, 10)
        self.assertEqual((start['latitude'], start['longitude']), (4, 5))
        self.assertEqual((end['latitude'], end['longitude']), (5, 6))
        self.assertEqual(start['estimated_arrival_time_utc'], '2030-01-02T05:30:00Z')
        self.assertEqual(end['estimated_arrival_time_utc'], '2030-01-02T05:32:00Z')

    def test_distance_and_timing_anchors_follow_bent_route(self):
        route = make_route(100, duration=3000, points=((0, 0), (0, 0.1), (1, 0.1)), progress=[
            {'pointIndex': 1, 'distanceMeters': 30 * METERS_PER_MILE, 'travelTimeSeconds': 1000},
        ])
        checkpoints = generate_checkpoints(route, DEPARTURE, 25)
        self.assertAlmostEqual(checkpoints[1]['latitude'], 0)
        self.assertAlmostEqual(checkpoints[1]['longitude'], 0.1 * 25 / 30)
        self.assertAlmostEqual(checkpoints[2]['latitude'], 20 / 70)
        self.assertAlmostEqual(checkpoints[2]['longitude'], 0.1)
        self.assertEqual([cp['cumulative_travel_time_seconds'] for cp in checkpoints], [0, 833, 1571, 2286, 3000])
        self.assertEqual([cp['geometry_vertex_index'] for cp in checkpoints], [0, 1, 2, 2, 2])
        arrivals = [datetime.fromisoformat(cp['estimated_arrival_time_utc']) for cp in checkpoints]
        self.assertTrue(all(first < second for first, second in zip(arrivals, arrivals[1:])))
        for checkpoint, arrival in zip(checkpoints, arrivals):
            self.assertEqual(arrival - DEPARTURE, timedelta(seconds=checkpoint['cumulative_travel_time_seconds']))

    def test_fallback_uses_polyline_length_and_provider_duration(self):
        route = make_route(100, points=((0, 0), (0, 0.1), (0, 1)))
        checkpoints = generate_checkpoints(route, DEPARTURE, 25)
        self.assertAlmostEqual(checkpoints[1]['longitude'], 0.25)
        self.assertEqual(checkpoints[1]['cumulative_travel_time_seconds'], 1000)

    def test_partial_timing_uses_available_anchors(self):
        route = make_route(100, points=((0, 0), (0, 0.5), (0, 1)), progress=[
            {'pointIndex': 1, 'distanceMeters': None, 'travelTimeSeconds': 1000},
        ])
        checkpoints = generate_checkpoints(route, DEPARTURE, 25)
        self.assertEqual([cp['cumulative_travel_time_seconds'] for cp in checkpoints], [0, 500, 1000, 2500, 4000])

    def test_inconsistent_timing_falls_back_without_discarding_distance_anchors(self):
        route = make_route(100, points=((0, 0), (0, 0.2), (0, 0.6), (0, 1)), progress=[
            {'pointIndex': 1, 'distanceMeters': 25 * METERS_PER_MILE, 'travelTimeSeconds': 2000},
            {'pointIndex': 2, 'distanceMeters': 50 * METERS_PER_MILE, 'travelTimeSeconds': 1500},
        ])
        checkpoints = generate_checkpoints(route, DEPARTURE, 25)
        self.assertAlmostEqual(checkpoints[1]['longitude'], 0.2)
        self.assertEqual([cp['cumulative_travel_time_seconds'] for cp in checkpoints], [0, 1000, 2000, 3000, 4000])

    def test_interpolation_handles_duplicate_vertices_and_antimeridian(self):
        route = make_route(100, points=((0, 179), (0, 179), (0, -179)))
        checkpoints = generate_checkpoints(route, DEPARTURE, 50)
        self.assertAlmostEqual(abs(checkpoints[1]['longitude']), 180)
        self.assertAlmostEqual(checkpoints[1]['latitude'], 0)

    def test_coincident_geometry_only_returns_real_endpoints(self):
        route = make_route(100, points=((0, 1), (0, 1)))
        checkpoints = generate_checkpoints(route, DEPARTURE, 25)
        self.assertEqual([cp['distance_from_origin_miles'] for cp in checkpoints], [0, 100])
