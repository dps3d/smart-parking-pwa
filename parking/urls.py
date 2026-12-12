from django.urls import path
from . import views

app_name = "parking"

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("manifest.json", views.pwa_manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("offline/", views.offline_view, name="offline"),
    path("api/v1/health/", views.healthcheck, name="healthcheck"),
]
