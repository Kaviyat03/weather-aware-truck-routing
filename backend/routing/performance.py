import logging
from contextlib import contextmanager, nullcontext
from time import perf_counter

from django.conf import settings


logger = logging.getLogger('django')


class RoutePerformance:
    def __init__(self):
        self.durations = {}
        self.calls = dict.fromkeys(('tomtom_geocoding', 'tomtom_routing', 'open_meteo'), 0)
        self.cache_hit = False
        self.route_search = None

    @contextmanager
    def measure(self, name):
        start = perf_counter()
        try:
            yield
        finally:
            self.durations[name] = (perf_counter() - start) * 1000

    def count(self, provider, requests=1):
        self.calls[provider] += requests


def measure_stage(profile, name):
    return profile.measure(name) if profile else nullcontext()


def route_performance_middleware(get_response):
    def middleware(request):
        if not settings.ROUTE_API_TIMING or request.method != 'POST' or request.path_info != '/api/routes/':
            return get_response(request)
        profile = RoutePerformance()
        request.route_performance = profile
        with profile.measure('total'):
            response = get_response(request)
        metrics = ', '.join(f'{name};dur={milliseconds:.1f}' for name, milliseconds in profile.durations.items())
        counts = ', '.join(f'{provider}={count}' for provider, count in profile.calls.items())
        response['Server-Timing'] = metrics
        response['X-Route-API-Requests'] = counts
        response['X-Route-Cache'] = 'hit' if profile.cache_hit else 'miss'
        if profile.route_search:
            response['X-Route-Search'] = profile.route_search
        logger.info('Route API status=%s cache=%s upstream=(%s) timings=(%s)',
                    response.status_code, response['X-Route-Cache'], counts, metrics)
        return response

    return middleware
