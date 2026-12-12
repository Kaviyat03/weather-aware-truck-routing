from datetime import UTC
from math import isfinite

from django.utils import timezone
from rest_framework import serializers

from .weather import forecast_hour, forecast_horizon


class PlaceField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError('Enter a city or street address.')
        return super().to_internal_value(data)


class DepartureField(serializers.DateTimeField):
    def enforce_timezone(self, value):
        if timezone.is_naive(value):
            raise serializers.ValidationError('Include a timezone offset or Z.')
        return super().enforce_timezone(value)


class CargoWeightField(serializers.FloatField):
    def to_internal_value(self, data):
        try:
            value = super().to_internal_value(data)
        except OverflowError:
            value = float('inf')
        if isinstance(data, bool) or not isfinite(value) or value <= 0:
            raise serializers.ValidationError('Enter a finite load weight greater than 0 lb.')
        return value


class TripRequestSerializer(serializers.Serializer):
    origin = PlaceField(max_length=200)
    destination = PlaceField(max_length=200)
    departureTime = DepartureField(default_timezone=UTC)
    loadWeight = CargoWeightField()
    interval = serializers.ChoiceField(choices=[10, 25, 50])

    def validate_departureTime(self, value):
        # TomTom receives whole-second departures, which also anchor checkpoint ETAs and caching.
        value = value.replace(microsecond=0)
        now = timezone.now()
        if value <= now:
            raise serializers.ValidationError('Departure time must be in the future.')
        if forecast_hour(value) >= forecast_horizon(now).timestamp():
            raise serializers.ValidationError('Departure falls beyond the weather forecast window. Choose an earlier departure.')
        return value

    def validate(self, attrs):
        if attrs['origin'].casefold() == attrs['destination'].casefold():
            raise serializers.ValidationError({'destination': 'Origin and destination must be different.'})
        return attrs
