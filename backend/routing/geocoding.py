US_STATE_NAMES = {
    'alabama': 'AL', 'alaska': 'AK', 'arizona': 'AZ', 'arkansas': 'AR', 'california': 'CA',
    'colorado': 'CO', 'connecticut': 'CT', 'delaware': 'DE', 'district of columbia': 'DC',
    'florida': 'FL', 'georgia': 'GA', 'hawaii': 'HI', 'idaho': 'ID', 'illinois': 'IL',
    'indiana': 'IN', 'iowa': 'IA', 'kansas': 'KS', 'kentucky': 'KY', 'louisiana': 'LA',
    'maine': 'ME', 'maryland': 'MD', 'massachusetts': 'MA', 'michigan': 'MI', 'minnesota': 'MN',
    'mississippi': 'MS', 'missouri': 'MO', 'montana': 'MT', 'nebraska': 'NE', 'nevada': 'NV',
    'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
    'north carolina': 'NC', 'north dakota': 'ND', 'ohio': 'OH', 'oklahoma': 'OK', 'oregon': 'OR',
    'pennsylvania': 'PA', 'rhode island': 'RI', 'south carolina': 'SC', 'south dakota': 'SD',
    'tennessee': 'TN', 'texas': 'TX', 'utah': 'UT', 'vermont': 'VT', 'virginia': 'VA',
    'washington': 'WA', 'west virginia': 'WV', 'wisconsin': 'WI', 'wyoming': 'WY',
}
US_STATE_CODES = frozenset(US_STATE_NAMES.values())
US_COUNTRY_NAMES = {'us', 'usa', 'united states', 'united states of america'}
CITY_WORDS = {'ft': 'fort', 'mt': 'mount', 'st': 'saint'}
MIN_CITY_AREA_RATIO = 20
MAX_FRAGMENT_GAP_DEGREES = 0.05


def _state_code(value):
    name = ' '.join((value or '').casefold().replace('.', '').split())
    code = name.upper().removeprefix('US-')
    return code if code in US_STATE_CODES else US_STATE_NAMES.get(name)


def _city_name(value):
    words = (value or '').casefold().replace('.', '').split()
    return ' '.join(CITY_WORDS.get(word, word) for word in words)


def us_city_and_state(query):
    parts = [part.strip() for part in query.split(',')]
    if len(parts) == 1:
        city, _, state = parts[0].rpartition(' ')
    elif len(parts) == 2 or (len(parts) == 3 and parts[2].casefold().replace('.', '') in US_COUNTRY_NAMES):
        city, state = parts[:2]
    else:
        return None

    code = _state_code(state)
    if city and not city[0].isdigit() and code:
        return _city_name(city), code
    return None


def us_city_state_zip(query):
    city_state_query, _, postal_code = query.rpartition(' ')
    if len(postal_code) == 5 and postal_code.isascii() and postal_code.isdecimal():
        city_state = us_city_and_state(city_state_query)
        if city_state:
            return city_state, postal_code
    return None


def matches_us_locality(candidate, city_state):
    address = candidate['address']
    state = (_state_code(address.get('countrySubdivisionCode'))
             or _state_code(address.get('countrySubdivision'))
             or _state_code(address.get('countrySubdivisionName')))
    return address.get('countryCode') == 'US' and (_city_name(address.get('municipality')), state) == city_state


def _municipality_bounds(candidate):
    bounds = candidate.get('boundingBox')
    if not bounds:
        return None
    northwest = bounds['topLeftPoint']
    southeast = bounds['btmRightPoint']
    north, west = northwest['lat'], northwest['lon']
    south, east = southeast['lat'], southeast['lon']
    if -90 <= south < north <= 90 and -180 <= west < east <= 180:
        return north, west, south, east
    return None


def dominant_municipality(candidates):
    # A city can have a separate, smaller mapped fragment. Require a large difference
    # in extent and nearby bounds before treating same-name candidates as one city.
    extents = []
    for candidate in candidates:
        bounds = _municipality_bounds(candidate)
        if bounds is None:
            return None
        north, west, south, east = bounds
        extents.append(((north - south) * (east - west), bounds, candidate))

    extents.sort(key=lambda extent: extent[0], reverse=True)
    area, (north, west, south, east), main = extents[0]
    main_county = main['address'].get('countrySecondarySubdivision')
    for other_area, (other_north, other_west, other_south, other_east), other in extents[1:]:
        other_county = other['address'].get('countrySecondarySubdivision')
        gap = max(west - other_east, other_west - east, south - other_north, other_south - north)
        if (area < MIN_CITY_AREA_RATIO * other_area or gap > MAX_FRAGMENT_GAP_DEGREES
                or (main_county and other_county and main_county.casefold() != other_county.casefold())):
            return None
    return main
