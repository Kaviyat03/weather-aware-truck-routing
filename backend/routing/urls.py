from django.urls import path
from .views import find_routes, health_check

urlpatterns = [
    path('health/', health_check, name='health_check'),
    path('routes/', find_routes, name='find_routes'),
]
