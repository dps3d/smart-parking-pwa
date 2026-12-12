from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import NotificationPreference, ParkingSession, Payment, QRToken, Tariff, Vehicle
from .utils import format_plate, normalize_plate

User = get_user_model()


class HealthcheckAndPwaShellTests(TestCase):
    def test_healthcheck_returns_ok(self):
        response = self.client.get(reverse("parking:healthcheck"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["app"], "Bosco Lviv Parking")

    def test_manifest_json_served_with_standalone_display(self):
        response = self.client.get(reverse("parking:manifest"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("application/manifest+json", response["Content-Type"])
        payload = response.json()
        self.assertEqual(payload["display"], "standalone")
        self.assertEqual(payload["background_color"], "#0B101B")
        self.assertTrue(len(payload["icons"]) >= 3)

    def test_service_worker_served_at_root_scope(self):
        response = self.client.get(reverse("parking:service_worker"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        self.assertIn("CACHE_NAME", response.content.decode())

    def test_offline_renders_and_dashboard_requires_login(self):
        offline_resp = self.client.get(reverse("parking:offline"))
        self.assertEqual(offline_resp.status_code, 200)
        self.assertContains(offline_resp, "POS-термінала")

        home_resp = self.client.get(reverse("parking:dashboard"))
        self.assertEqual(home_resp.status_code, 302)
        self.assertIn("/login/", home_resp["Location"])


class AuthenticationFlowTests(TestCase):
    def test_registration_creates_vehicle_and_claims_open_guest_session(self):
        tariff = Tariff.get_active()
        guest_session = ParkingSession.objects.create(
            plate_number="BC9988KT",
            tariff=tariff,
            status=ParkingSession.Status.ACTIVE,
        )

        resp = self.client.post(
            reverse("parking:register"),
            {
                "first_name": "Тарас",
                "email": "taras@bosco.lviv.ua",
                "password": "secret123",
                "plate_number": "вс 9988 кт",
                "vehicle_label": "VW Golf",
            },
        )
        self.assertRedirects(resp, reverse("parking:dashboard"))

        user = User.objects.get(email="taras@bosco.lviv.ua")
        self.assertTrue(NotificationPreference.objects.filter(user=user).exists())
        vehicle = Vehicle.objects.get(user=user)
        self.assertEqual(vehicle.plate_number, "BC9988KT")

        guest_session.refresh_from_db()
        self.assertEqual(guest_session.user, user)
        self.assertEqual(guest_session.vehicle, vehicle)

    def test_email_login_and_logout(self):
        User.objects.create_user(
            username="ira@bosco.lviv.ua",
            email="ira@bosco.lviv.ua",
            password="password123",
            first_name="Ірина",
        )
        login_resp = self.client.post(
            reverse("parking:login"),
            {"email": "IRA@bosco.lviv.ua", "password": "password123"},
            follow=True,
        )
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, "Добрий день, Ірина")

        logout_resp = self.client.post(reverse("parking:logout"))
        self.assertRedirects(logout_resp, reverse("parking:login"))

    def test_demo_login_auto_seeds_and_logs_in(self):
        resp = self.client.post(reverse("parking:demo_login"), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Добрий день, Олег")
        self.assertContains(resp, "BC 1234 AA")


class PlateUtilsTests(TestCase):
    def test_cyrillic_and_whitespace_normalization(self):
        self.assertEqual(normalize_plate("вс 1234 аа"), "BC1234AA")
        self.assertEqual(normalize_plate("АА-0512-КР"), "AA0512KP")
        self.assertEqual(format_plate("вс1234аа"), "BC 1234 AA")


class ParkingModelBillingTests(TestCase):
    def setUp(self):
        self.tariff = Tariff.get_active()

    def test_grace_period_is_free(self):
        now = timezone.now()
        session = ParkingSession.objects.create(
            plate_number="BC1234AA",
            tariff=self.tariff,
            entry_time=now - timedelta(minutes=10),
        )
        fee = session.calculate_fee_breakdown(now)
        self.assertTrue(fee["in_grace_period"])
        self.assertEqual(fee["amount_due"], Decimal("0.00"))

    def test_billable_duration_subtracts_free_minutes(self):
        now = timezone.now()
        session = ParkingSession.objects.create(
            plate_number="BC1234AA",
            tariff=self.tariff,
            entry_time=now - timedelta(minutes=75),
        )
        fee = session.calculate_fee_breakdown(now)
        self.assertFalse(fee["in_grace_period"])
        self.assertEqual(fee["gross_amount"], Decimal("50.00"))
        self.assertEqual(fee["discount_amount"], Decimal("10.00"))
        self.assertEqual(fee["amount_due"], Decimal("40.00"))

    def test_qr_token_issue_invalidates_previous_and_consumes_once(self):
        session = ParkingSession.objects.create(
            plate_number="AA0512KP",
            tariff=self.tariff,
        )
        first = QRToken.issue_for_session(session, Decimal("60.00"))
        second = QRToken.issue_for_session(session, Decimal("65.00"))
        first.refresh_from_db()

        self.assertFalse(first.is_valid)
        self.assertTrue(second.is_valid)

        second.consume()
        self.assertFalse(second.is_valid)

    def test_seed_demo_populates_entities_idempotently(self):
        call_command("seed_demo")
        call_command("seed_demo")
        self.assertEqual(Vehicle.objects.count(), 2)
        self.assertGreaterEqual(ParkingSession.objects.count(), 7)
        self.assertEqual(Payment.objects.count(), 5)
        self.assertTrue(QRToken.objects.filter(token="demo9f3a").exists())
