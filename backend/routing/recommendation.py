from itertools import pairwise

from .risk import FACTORS, LABELS, LEVELS, classify_weather


PRIORITY = ('severe_miles', 'high_miles', 'average_risk', 'travel_time')
ADVANTAGE = ('fewer Severe miles', 'fewer High miles', 'a lower distance-weighted risk score', 'a shorter travel time')


def assess_route(route, load_weight, interval):
    checkpoints = route['checkpoints']
    for checkpoint in checkpoints:
        checkpoint['risk'] = classify_weather(checkpoint.get('weather'), load_weight)

    miles_by_level = dict.fromkeys(LABELS, 0.0)
    complete = len(checkpoints) >= 2 and all(point['risk']['complete'] for point in checkpoints)
    no_travel = any(point['risk']['score'] == 4 for point in checkpoints)
    for previous, current in pairwise(checkpoints):
        miles = current['distance_from_origin_miles'] - previous['distance_from_origin_miles']
        # The worse endpoint governs the interval. A gap or unknown endpoint makes
        # the interval unknown unless a No Travel condition is already known.
        in_range = miles <= interval + 1e-6
        complete = complete and in_range
        scores = (previous['risk']['score'], current['risk']['score'])
        if 4 in scores:
            level = 'no_travel'
        elif None in scores or not in_range:
            level = 'unknown'
        else:
            level = LEVELS[max(scores)]
        miles_by_level[level] += miles

    known_miles = sum(miles_by_level[level] for level in LEVELS)
    weighted = sum(score * miles_by_level[level] for score, level in enumerate(LEVELS))
    if no_travel:
        level = 'no_travel'
    elif not complete:
        level = 'unknown'
    else:
        level = next((level for level in reversed(LEVELS) if miles_by_level[level] > 0), 'low')

    reasons = []
    if no_travel:
        reasons.append('Contains a No Travel condition.')
    if not complete:
        reasons.append('Essential weather coverage is incomplete.')
    hazards = []
    for key, name, *_ in FACTORS:
        scores = (point['risk']['factors'][key]['score'] for point in checkpoints)
        peak = max((score for score in scores if score is not None), default=0)
        if peak > 0:
            hazards.append({'factor': name, 'level': LEVELS[peak], 'label': LABELS[LEVELS[peak]]})
    route['risk_summary'] = {
        'level': level,
        'label': LABELS[level],
        'miles': {key: round(miles, 6) for key, miles in miles_by_level.items()},
        'average_score': weighted / known_miles if known_miles else None,
        'eligible': not reasons,
        'coverage_complete': complete,
        'hazards': hazards,
        'cargo_escalations': sorted({point['risk']['cargo_escalation'] for point in checkpoints
                                     if point['risk']['cargo_escalation']}),
        'exclusion_reason': ' '.join(reasons) if reasons else None,
    }


def _priority(route):
    summary = route['risk_summary']
    return summary['miles']['severe'], summary['miles']['high'], summary['average_score'], route['durationSeconds']


def _compare(winner, alternative):
    summary = alternative['risk_summary']
    if not summary['eligible']:
        criterion = 'excluded'
        reason = f'{alternative["name"]} was excluded. {summary["exclusion_reason"]}'
    else:
        first_difference = next((i for i, (a, b) in enumerate(zip(_priority(winner), _priority(alternative))) if a != b), None)
        if first_difference is None:
            criterion = 'tie'
            reason = f'{winner["name"]} and {alternative["name"]} tied on all four criteria. TomTom’s route order breaks the tie.'
        else:
            criterion = PRIORITY[first_difference]
            reason = f'{winner["name"]} has {ADVANTAGE[first_difference]} than {alternative["name"]}.'

    risk_differences = {level: None for level in ('high', 'severe')}
    if summary['coverage_complete']:
        risk_differences = {level: round(summary['miles'][level] - winner['risk_summary']['miles'][level], 6)
                            for level in risk_differences}
    return {'route_id': alternative['id'], 'criterion': criterion, 'reason': reason,
            'extra_seconds': alternative['durationSeconds'] - winner['durationSeconds'],
            'extra_miles': round(alternative['distanceMiles'] - winner['distanceMiles'], 6),
            'high_miles_avoided': risk_differences['high'], 'severe_miles_avoided': risk_differences['severe']}


def recommend_route(routes):
    fastest = min((route['durationSeconds'] for route in routes), default=None)
    fastest_route_ids = [route['id'] for route in routes if route['durationSeconds'] == fastest]
    eligible = sorted((route for route in routes if route['risk_summary']['eligible']), key=_priority)
    if not eligible:
        levels = [route['risk_summary']['level'] for route in routes]
        explanation = 'No route is recommended. Every route contains a No Travel condition or has incomplete essential weather coverage.'
        if levels and all(level == 'no_travel' for level in levels):
            explanation = 'No suitable route is available. Every route contains a No Travel condition.'
        elif levels and all(level == 'unknown' for level in levels):
            explanation = 'A reliable recommendation is unavailable because every route has incomplete essential weather coverage.'
        return {
            'route_id': None,
            'explanation': explanation,
            'fastest_route_ids': fastest_route_ids,
            'fastest_alternative_id': None,
            'comparisons': [],
        }

    winner = eligible[0]
    alternatives = [route for route in routes if route['id'] != winner['id']]
    comparisons = [_compare(winner, route) for route in alternatives]
    fastest_alternative = min(alternatives, key=lambda route: route['durationSeconds'], default=None)
    if len(eligible) == 1:
        explanation = f'{winner["name"]} has complete essential weather and passes the No Travel eligibility check.'
    else:
        reference = fastest_alternative if winner['durationSeconds'] > fastest else eligible[1]
        explanation = next(comparison['reason'] for comparison in comparisons if comparison['route_id'] == reference['id'])
    return {'route_id': winner['id'], 'explanation': explanation, 'fastest_route_ids': fastest_route_ids,
            'fastest_alternative_id': fastest_alternative['id'] if fastest_alternative else None,
            'comparisons': comparisons}
