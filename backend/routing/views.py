import json
from datetime import datetime
from hashlib import sha256
from time import monotonic

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from .checkpoints import generate_checkpoints
from .performance import measure_stage
from .recommendation import assess_route, recommend_route
from .serializers import TripRequestSerializer
from .tomtom import REQUESTED_ROUTE_COUNT, TomTomClient, TomTomError
from .weather import OpenMeteoClient, attach_weather, forecast_hour, forecast_horizon


# Leave time for response processing before the frontend's 60-second deadline.
TRIP_RESPONSE_BUDGET_SECONDS = 55


def _truck_routes(trip, profile):
    client = TomTomClient(settings.TOMTOM_API_KEY, profile=profile)
    origin, destination, departure = trip['origin'], trip['destination'], trip['departureTime']
    if not settings.ROUTE_CACHE_SECONDS:
        return client.plan_trip(origin, destination, departure)

    trip_key = json.dumps([origin.casefold(), destination.casefold(), departure.isoformat(timespec='seconds')])
    key = f'truck-routes:v3:{sha256(trip_key.encode()).hexdigest()}'
    result = cache.get(key)
    if result is not None and result['routeCount'] == REQUESTED_ROUTE_COUNT:
        if profile:
            profile.cache_hit = True
        return result

    result = client.plan_trip(origin, destination, departure)
    if result['routeCount'] == REQUESTED_ROUTE_COUNT:
        cache.set(key, result, timeout=settings.ROUTE_CACHE_SECONDS)
    return result


@api_view(['GET'])
def health_check(request):
    return Response({
        "status": "success",
        "message": "Weather-Aware Truck Routing API is running"
    })


@api_view(['POST'])
@parser_classes([JSONParser])
def find_routes(request):
    deadline = monotonic() + TRIP_RESPONSE_BUDGET_SECONDS
    serializer = TripRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response({
            'code': 'invalid_trip',
            'message': 'Check the trip details and try again.',
            'fields': serializer.errors,
        }, status=status.HTTP_400_BAD_REQUEST)

    trip = serializer.validated_data
    profile = getattr(request, 'route_performance', None)
    try:
        result = _truck_routes(trip, profile)
    except TomTomError as error:
        body = {'code': error.code, 'message': str(error)}
        if error.field:
            body['fields'] = {error.field: [str(error)]}
        if error.operation:
            body['operation'] = error.operation
        if error.provider_status is not None:
            body['providerStatus'] = error.provider_status
        if error.transport_phase:
            body['transportPhase'] = error.transport_phase
        return Response(body, status=error.status)

    with measure_stage(profile, 'checkpoints'):
        for route in result['routes']:
            route['checkpoints'] = generate_checkpoints(route, trip['departureTime'], trip['interval'])

    as_of = timezone.now()
    cutoff = forecast_horizon(as_of).timestamp()
    if all(forecast_hour(datetime.fromisoformat(route['checkpoints'][-1]['estimated_arrival_time_utc'])) >= cutoff
           for route in result['routes']):
        message = 'Every truck route arrives beyond the weather forecast window. Choose an earlier departure.'
        return Response({'code': 'invalid_trip', 'message': message, 'fields': {'departureTime': [message]}},
                        status=status.HTTP_400_BAD_REQUEST)

    with measure_stage(profile, 'weather'):
        result['weather'] = attach_weather(
            result['routes'], OpenMeteoClient(settings.OPEN_METEO_API_KEY), as_of, profile, deadline=deadline,
        )
    with measure_stage(profile, 'risk'):
        for route in result['routes']:
            assess_route(route, trip['loadWeight'], trip['interval'])
    with measure_stage(profile, 'recommendation'):
        result['recommendation'] = recommend_route(result['routes'])
    return Response(result)
