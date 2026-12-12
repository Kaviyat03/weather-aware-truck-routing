from bisect import bisect_right


LEVELS = ('low', 'moderate', 'high', 'severe', 'no_travel')
LABELS = dict(zip(LEVELS, ('Low', 'Moderate', 'High', 'Severe', 'No Travel')))
LABELS['unknown'] = 'Unknown'
FACTORS = (
    ('wind', 'Wind', 'wind_speed_mph', 'mph', (25, 35, 45), 55, True),
    ('rain', 'Rain', 'rain_inches_per_hour', 'in/hr', (0.10, 0.25, 0.50), 1.00, False),
    ('snow', 'Snow', 'snowfall_inches_per_hour', 'in/hr', (0.5, 1.0, 2.0), 3.0, False),
)


def classify_weather(weather, load_weight):
    weather = weather or {}
    factors = {}
    missing = []
    explanations = []
    for key, name, field, unit, thresholds, no_travel, inclusive in FACTORS:
        value = weather.get(field)
        if value is None:
            missing.append(name.lower())
            factors[key] = {'level': 'unknown', 'score': None}
            continue
        beyond_limit = value >= no_travel if inclusive else value > no_travel
        score = 4 if beyond_limit else bisect_right(thresholds, value)
        level = LEVELS[score]
        factors[key] = {'level': level, 'score': score}
        precision = 1 if key == 'wind' else 3
        display_value = f'{value:.{precision}f}'.rstrip('0').rstrip('.')
        explanations.append(f'{name} {display_value} {unit} is {LABELS[level]}.')

    base_score = max((factor['score'] for factor in factors.values() if factor['score'] is not None), default=0)
    base_level = LEVELS[base_score] if base_score == 4 or not missing else 'unknown'
    wind = weather.get('wind_speed_mph')
    wind_override = 0
    cargo_escalation = None
    if wind is not None:
        if wind >= 55:
            wind_override = 4
            explanations.append('Wind at or above 55 mph is No Travel for every load.')
        elif wind >= 45 and load_weight > 30000:
            wind_override = 4
            cargo_escalation = 'Wind from 45 to below 55 mph with cargo over 30,000 lb is No Travel.'
        elif 35 <= wind < 45 and load_weight > 40000:
            wind_override = 3
            cargo_escalation = 'Wind from 35 to below 45 mph with cargo over 40,000 lb is Severe.'

    if cargo_escalation:
        explanations.append(cargo_escalation)
    highest = max(wind_override, base_score)
    if missing:
        explanations.append(f'Forecast unavailable for {", ".join(missing)}.')
    score = highest if highest == 4 or not missing else None
    level = LEVELS[score] if score is not None else 'unknown'
    return {'level': level, 'label': LABELS[level], 'score': score, 'complete': not missing,
            'base_level': base_level, 'cargo_escalation': cargo_escalation,
            'factors': factors, 'explanation': ' '.join(explanations)}
