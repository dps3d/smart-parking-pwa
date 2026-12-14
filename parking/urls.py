from django.urls import path
from . import views

app_name = "parking"

urlpatterns = [
    path("", views.dashboard_view, name="dashboard"),
    path("history/", views.history_view, name="history"),
    path("sessions/<int:session_id>/pay/", views.pay_session_view, name="pay_session"),
    path("receipts/<str:receipt_number>/success/", views.payment_success_view, name="payment_success"),
    path("receipts/<str:receipt_number>/pdf/", views.receipt_pdf_view, name="receipt_pdf"),
    path("q/<str:token>/", views.guest_qr_checkout_view, name="guest_qr_checkout"),
    path("q/<str:token>/pay/", views.guest_qr_pay_view, name="guest_qr_pay"),
    path("demo/refresh-guest-qr/", views.demo_refresh_guest_qr_view, name="demo_refresh_guest_qr"),
    path("simulator/", views.simulator_view, name="simulator"),
    path("simulator/entry/", views.simulator_entry_view, name="simulator_entry"),
    path("simulator/exit/", views.simulator_exit_view, name="simulator_exit"),
    path("simulator/pos-pay/<int:session_id>/", views.simulator_pos_pay_view, name="simulator_pos_pay"),
    path("simulator/passed/<int:session_id>/", views.simulator_passed_view, name="simulator_passed"),
    path("vehicles/", views.vehicles_view, name="vehicles"),
    path("vehicles/<int:vehicle_id>/default/", views.vehicle_set_default_view, name="vehicle_set_default"),
    path("vehicles/<int:vehicle_id>/delete/", views.vehicle_delete_view, name="vehicle_delete"),
    path("vehicles/notifications/", views.vehicle_toggle_notification_view, name="vehicle_toggle_notification"),
    path("login/", views.login_view, name="login"),
    path("register/", views.register_view, name="register"),
    path("demo-login/", views.demo_login_view, name="demo_login"),
    path("logout/", views.logout_view, name="logout"),
    path("demo/simulate-entry/", views.demo_simulate_entry_view, name="demo_simulate_entry"),
    path("manifest.json", views.pwa_manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("offline/", views.offline_view, name="offline"),
    path("api/v1/health/", views.healthcheck, name="healthcheck"),
    path("api/v1/pwa/sessions/active/", views.active_session_api, name="api_active_session"),
    path("api/v1/qr/<str:token>/", views.api_qr_session_view, name="api_qr_session"),
    path("api/v1/gates/exit/status/<int:session_id>/", views.api_exit_gate_status_view, name="api_exit_gate_status"),
]
