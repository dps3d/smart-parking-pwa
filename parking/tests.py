from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import NotificationPreference, ParkingSession, Payment, QRToken, Tariff, Vehicle
from .utils import format_plate, normalize_plate
from .validators import (
    validate_card_payment_detailed,
    validate_first_name_detailed,
    validate_password_detailed,
    validate_ua_plate_detailed,
)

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


class StrictValidatorsAndInspectorTests(TestCase):
    def test_ua_plate_region_and_dstu_rules(self):
        # Valid Lviv Cyrillic input
        lviv = validate_ua_plate_detailed("вс 1234 аа")
        self.assertTrue(lviv["valid"])
        self.assertEqual(lviv["normalized"], "BC1234AA")
        self.assertEqual(lviv["region_name"], "Львівська область")

        # Valid Kyiv EV series
        ev = validate_ua_plate_detailed("KA 0450 YA")
        self.assertTrue(ev["valid"])
        self.assertEqual(ev["region_name"], "м. Київ")

        # Invalid region code
        bad_reg = validate_ua_plate_detailed("ZZ 1234 AA")
        self.assertFalse(bad_reg["valid"])
        failed_codes = [r["code"] for r in bad_reg["rules"] if not r["passed"]]
        self.assertIn("region_code", failed_codes)

        # Forbidden 0000 digits
        zero_digits = validate_ua_plate_detailed("BC 0000 AA")
        self.assertFalse(zero_digits["valid"])
        self.assertIn("digits_range", [r["code"] for r in zero_digits["rules"] if not r["passed"]])

        # Forbidden non-DSTU letters (Щ, Ї)
        bad_chars = validate_ua_plate_detailed("BC 1234 ЩЇ")
        self.assertFalse(bad_chars["valid"])
        self.assertIn("allowed_chars", [r["code"] for r in bad_chars["rules"] if not r["passed"]])

    def test_name_password_and_luhn_validators(self):
        self.assertFalse(validate_first_name_detailed("О1")["valid"])
        self.assertTrue(validate_first_name_detailed("Мар'яна")["valid"])

        self.assertFalse(validate_password_detailed("short1", strict=True)["valid"])
        self.assertFalse(validate_password_detailed("onlyletters", strict=True)["valid"])
        self.assertTrue(validate_password_detailed("Bosco2026", strict=True)["valid"])

        self.assertTrue(
            validate_card_payment_detailed("4149 4991 0824 4243", "08/29", "842")["valid"]
        )
        self.assertFalse(
            validate_card_payment_detailed("4149 4991 0824 4242", "08/29", "842")["valid"]
        )

    @override_settings(VALIDATION_INSPECTOR_ENABLED=True)
    def test_validation_inspector_renders_when_enabled(self):
        resp = self.client.post(
            reverse("parking:register"),
            {
                "first_name": "1",
                "email": "bad-email",
                "password": "123",
                "plate_number": "ZZ 0000 ЩЩ",
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "validation_inspector.js")
        self.assertContains(resp, "Серверна перевірка полів")
        self.assertContains(resp, "Невідомий код регіону «ZZ»")

    @override_settings(VALIDATION_INSPECTOR_ENABLED=False)
    def test_validation_inspector_completely_stripped_in_prod(self):
        resp = self.client.get(reverse("parking:register"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "validation_inspector.js")
        self.assertNotContains(resp, "global-validation-modal")
        self.assertNotContains(resp, "data-live-inspector")


class AuthenticationAndDashboardTests(TestCase):
    def test_registration_requires_valid_plate_and_claims_guest_session(self):
        # Missing plate must fail
        missing_plate_resp = self.client.post(
            reverse("parking:register"),
            {
                "first_name": "Тарас",
                "email": "taras@bosco.lviv.ua",
                "password": "Secret123",
                "plate_number": "",
            },
        )
        self.assertEqual(missing_plate_resp.status_code, 200)
        self.assertFalse(User.objects.filter(email="taras@bosco.lviv.ua").exists())

        # Valid plate succeeds and claims open guest session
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
                "password": "Secret123",
                "plate_number": "вс 9988 кт",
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

    def test_demo_login_dashboard_active_api_and_simulate_entry(self):
        resp = self.client.post(reverse("parking:demo_login"), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Добрий день, Олег")
        self.assertContains(resp, "АКТИВНА СЕСІЯ")
        self.assertContains(resp, "BC 1234 AA")

        api_resp = self.client.get(reverse("parking:api_active_session"))
        self.assertEqual(api_resp.status_code, 200)
        api_data = api_resp.json()
        self.assertTrue(api_data["active"])
        self.assertEqual(api_data["plate"], "BC 1234 AA")

        # Simulate brand-new entry at 00:00 (grace period)
        sim_resp = self.client.post(reverse("parking:demo_simulate_entry"), follow=True)
        self.assertEqual(sim_resp.status_code, 200)
        self.assertContains(sim_resp, "ПІЛЬГОВИЙ ЧАС")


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
