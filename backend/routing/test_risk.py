from django.test import SimpleTestCase

from .recommendation import assess_route, recommend_route
from .risk import classify_weather


def conditions(wind=0, rain=0, snow=0):
    return {'wind_speed_mph': wind, 'rain_inches_per_hour': rain, 'snowfall_inches_per_hour': snow}


def route(points):
    return {'id': 'a', 'name': 'Route A', 'durationSeconds': 1000, 'distanceMiles': points[-1][0],
            'checkpoints': [{'distance_from_origin_miles': miles, 'weather': weather} for miles, weather in points]}


class RiskTests(SimpleTestCase):
    def test_all_weather_threshold_boundaries(self):
        cases = {
            'wind': ((24.9, 0), (25, 1), (34.9, 1), (35, 2), (44.9, 2), (45, 3), (54.9, 3), (55, 4)),
            'rain': ((.099, 0), (.10, 1), (.101, 1), (.249, 1), (.25, 2), (.251, 2),
                     (.499, 2), (.50, 3), (.501, 3), (.999, 3), (1, 3), (1.001, 4)),
            'snow': ((.499, 0), (.5, 1), (.501, 1), (.999, 1), (1, 2), (1.001, 2),
                     (1.999, 2), (2, 3), (2.001, 3), (2.999, 3), (3, 3), (3.001, 4)),
        }
        for factor, values in cases.items():
            for value, expected in values:
                with self.subTest(factor=factor, value=value):
                    assessment = classify_weather(conditions(**{factor: value}), 30000)
                    self.assertEqual(assessment['factors'][factor]['score'], expected)
                    self.assertEqual(assessment['score'], expected)

    def test_strict_weight_boundaries_and_weather_can_outweigh_override(self):
        for wind, weight, expected in (
            (34.999, 50000, 1), (35, 39999.99, 2), (35, 40000, 2), (35, 40000.01, 3),
            (44.999, 40000.01, 3), (45, 29999.99, 3), (45, 30000, 3), (45, 30000.01, 4),
            (54.999, 30000.01, 4), (55, 1, 4),
        ):
            with self.subTest(wind=wind, weight=weight):
                self.assertEqual(classify_weather(conditions(wind=wind), weight)['score'], expected)
        risk = classify_weather(conditions(wind=40, snow=3.01), 45000)
        self.assertEqual(risk['score'], 4)
        self.assertIn('40,000 lb', risk['explanation'])

    def test_explanation_rounds_readings_for_display_only(self):
        risk = classify_weather(conditions(wind=24.944, rain=0.015748, snow=0.123456), 30000)
        self.assertEqual(risk['explanation'], 'Wind 24.9 mph is Low. Rain 0.016 in/hr is Low. Snow 0.123 in/hr is Low.')

        for rain, level, label in [(0.2499, 'moderate', 'Moderate'), (0.25, 'high', 'High')]:
            with self.subTest(rain=rain):
                risk = classify_weather(conditions(rain=rain, snow=0.5), 30000)
                self.assertEqual(risk['factors']['rain']['level'], level)
                self.assertEqual(risk['explanation'], f'Wind 0 mph is Low. Rain 0.25 in/hr is {label}. Snow 0.5 in/hr is Moderate.')

    def test_missing_does_not_hide_known_no_travel_or_become_low(self):
        self.assertEqual(classify_weather(conditions(), 30000)['level'], 'low')
        unknown = classify_weather(conditions(rain=None), 30000)
        self.assertEqual(unknown['level'], 'unknown')
        self.assertFalse(unknown['complete'])
        self.assertIsNone(unknown['score'])
        self.assertIn('rain', unknown['explanation'])
        severe = classify_weather(conditions(wind=55, rain=None), 30000)
        self.assertEqual(severe['level'], 'no_travel')
        self.assertFalse(severe['complete'])

    def test_assessment_load_examples_and_explanations(self):
        cases = (
            (40, 39999, 'high', None), (40, 40000, 'high', None), (40, 40001, 'severe', '40,000 lb'),
            (50, 29999, 'severe', None), (50, 30000, 'severe', None), (50, 30001, 'no_travel', '30,000 lb'),
            (55, 1000, 'no_travel', None), (55, 45000, 'no_travel', None),
        )
        for wind, load, expected, escalation in cases:
            with self.subTest(wind=wind, load=load):
                assessed = classify_weather(conditions(wind=wind), load)
                self.assertEqual(assessed['level'], expected)
                if escalation:
                    self.assertIn(escalation, assessed['explanation'])
                else:
                    self.assertNotIn('cargo over', assessed['explanation'])

    def test_actual_partial_segment_miles_and_weighted_score(self):
        result = route([(0, conditions()), (25, conditions(wind=40)), (50, conditions()), (55, conditions(rain=0.5))])
        assess_route(result, 30000, 25)
        risk = result['risk_summary']
        self.assertEqual(risk['level'], 'severe')
        self.assertEqual(risk['miles']['high'], 50)
        self.assertEqual(risk['miles']['severe'], 5)
        self.assertEqual(sum(risk['miles'].values()), 55)
        self.assertAlmostEqual(risk['average_score'], (50 * 2 + 5 * 3) / 55, places=6)

    def test_missing_weather_and_no_travel_exclude_routes(self):
        unknown_route = route([(0, conditions()), (25, conditions(rain=None)), (30, conditions())])
        blocked_route = route([(0, conditions()), (25, conditions(wind=55)), (30, None)])
        assess_route(unknown_route, 30000, 25)
        assess_route(blocked_route, 30000, 25)
        self.assertEqual(unknown_route['risk_summary']['miles']['unknown'], 30)
        self.assertIsNone(unknown_route['risk_summary']['average_score'])
        self.assertEqual(blocked_route['risk_summary']['miles']['no_travel'], 30)
        self.assertIsNone(recommend_route([unknown_route, blocked_route])['route_id'])
        self.assertIn('Every route contains a No Travel condition', recommend_route([blocked_route])['explanation'])
        self.assertIn('every route has incomplete essential weather', recommend_route([unknown_route])['explanation'])

    def test_uncovered_checkpoint_gap_is_unknown(self):
        result = route([(0, conditions()), (50, conditions())])
        assess_route(result, 30000, 25)
        self.assertEqual(result['risk_summary']['miles']['unknown'], 50)
        self.assertFalse(result['risk_summary']['eligible'])

    def test_lexicographical_recommendation_priorities(self):
        def candidate(name, severe, high, average, duration, eligible=True):
            return {'id': name, 'name': name, 'durationSeconds': duration, 'distanceMiles': 100, 'risk_summary': {
                'eligible': eligible, 'coverage_complete': True, 'exclusion_reason': 'Contains a No Travel condition.',
                'miles': {'severe': severe, 'high': high}, 'average_score': average,
            }}

        for criterion, expected, next_best in (
            ('severe_miles', candidate('expected', 1, 10, 2.4, 500), candidate('other', 2, 0, 1.1, 100)),
            ('high_miles', candidate('expected', 1, 1, 2.4, 500), candidate('other', 1, 2, 1.1, 100)),
            ('average_risk', candidate('expected', 1, 1, 1.1, 500), candidate('other', 1, 1, 1.2, 100)),
            ('travel_time', candidate('expected', 1, 1, 1.1, 100), candidate('other', 1, 1, 1.1, 500)),
        ):
            excluded = candidate('excluded', 0, 0, 0, 1, eligible=False)
            with self.subTest(expected=expected):
                result = recommend_route([excluded, next_best, expected])
                self.assertEqual(result['route_id'], 'expected')
                self.assertEqual(result['fastest_route_ids'], ['excluded'])
                self.assertEqual([item['criterion'] for item in result['comparisons']], ['excluded', criterion])

    def test_compares_fastest_route_and_exposes_precise_tradeoffs(self):
        preferred = route([(0, conditions(wind=40)), (25, conditions()), (40, conditions())])
        fastest = route([(0, conditions(rain=.5)), (25, conditions()), (45, conditions())])
        fastest.update(id='b', name='Route B', durationSeconds=850)
        for alternative in [preferred, fastest]:
            assess_route(alternative, 40000, 25)

        result = recommend_route([fastest, preferred])
        self.assertEqual(result['route_id'], 'a')
        self.assertEqual(result['fastest_alternative_id'], 'b')
        self.assertEqual(result['comparisons'], [{
            'route_id': 'b', 'criterion': 'severe_miles', 'reason': 'Route A has fewer Severe miles than Route B.',
            'extra_seconds': -150, 'extra_miles': 5, 'high_miles_avoided': -25, 'severe_miles_avoided': 25,
        }])
        self.assertEqual(fastest['risk_summary']['hazards'], [{'factor': 'Rain', 'level': 'severe', 'label': 'Severe'}])

    def test_complete_tie_and_fastest_winner(self):
        first = route([(0, conditions()), (25, conditions())])
        second = {**route([(0, conditions()), (25, conditions())]), 'id': 'b', 'name': 'Route B'}
        for alternative in [first, second]:
            assess_route(alternative, 40000, 25)
        tied = recommend_route([first, second])
        self.assertEqual(tied['route_id'], 'a')
        self.assertEqual(tied['fastest_route_ids'], ['a', 'b'])
        self.assertEqual(tied['comparisons'][0]['criterion'], 'tie')
        second['durationSeconds'] += 1
        self.assertEqual(recommend_route([first, second])['fastest_route_ids'], ['a'])

    def test_eligibility_with_mixed_and_uniform_exclusions(self):
        safe = route([(0, conditions()), (25, conditions())])
        blocked = {**route([(0, conditions(wind=50)), (25, conditions())]), 'id': 'b', 'name': 'Route B'}
        missing = {**route([(0, conditions(rain=None)), (25, conditions())]), 'id': 'c', 'name': 'Route C'}
        for alternative in [safe, blocked, missing]:
            assess_route(alternative, 40001, 25)
        point_risk = blocked['checkpoints'][0]['risk']
        self.assertEqual((point_risk['base_level'], point_risk['level']), ('severe', 'no_travel'))
        self.assertIn('30,000 lb', point_risk['cargo_escalation'])
        self.assertEqual(blocked['risk_summary']['cargo_escalations'], [point_risk['cargo_escalation']])
        mixed = recommend_route([blocked, missing, safe])
        self.assertEqual(mixed['route_id'], 'a')
        self.assertEqual([option['criterion'] for option in mixed['comparisons']], ['excluded', 'excluded'])
        self.assertIsNone(mixed['comparisons'][1]['high_miles_avoided'])
        for alternatives, reason in (
            ([blocked, {**blocked, 'id': 'd'}], 'Every route contains a No Travel condition'),
            ([missing, {**missing, 'id': 'd'}], 'every route has incomplete essential weather'),
            ([blocked, missing], 'No Travel condition or has incomplete'),
        ):
            with self.subTest(reason=reason):
                result = recommend_route(alternatives)
                self.assertIsNone(result['route_id'])
                self.assertIn(reason, result['explanation'])
