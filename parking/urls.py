from django.urls import path
from . import views

app_name = "parking"

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path("demo-login/", views.demo_login_view, name="demo_login"),
    path("logout/", views.logout_view, name="logout"),
    path("manifest.json", views.pwa_manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("offline/", views.offline_view, name="offline"),
    path("api/v1/health/", views.healthcheck, name="healthcheck"),
]
