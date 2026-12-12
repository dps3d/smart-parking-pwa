from datetime import timedelta
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import ParkingSession, Payment, QRToken, Tariff, Vehicle
from .utils import format_plate, normalize_plate


class HealthcheckTests(TestCase):
    def test_healthcheck_returns_ok(self):
        response = self.client.get(reverse("parking:healthcheck"))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["app"], "Bosco Lviv Parking")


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
        # 75 minutes total -> 15 min free -> 60 min billable = 40.00 UAH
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
