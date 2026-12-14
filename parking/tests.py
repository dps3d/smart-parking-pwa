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
        call_command("seed_demo")

        # Anonymous screens: login, register, expired guest QR
        for url in [
            reverse("parking:login"),
            reverse("parking:register"),
            reverse("parking:guest_qr_checkout", args=["unknown-token"]),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertNotContains(resp, "validation_inspector.js")
            self.assertNotContains(resp, "global-validation-modal")
            self.assertNotContains(resp, "data-live-inspector")
            self.assertNotContains(resp, "ДЕМО ДЛЯ ЗАХИСТУ")
            self.assertNotContains(resp, "Згенерувати новий демо-QR")
            self.assertNotContains(resp, "Гість (QR)")

        # Authenticated driver screens + simulator + dispatcher
        driver = User.objects.get(email="oleg@bosco.lviv.ua")
        self.client.force_login(driver)
        for url in [
            reverse("parking:dashboard"),
            reverse("parking:vehicles"),
            reverse("parking:history"),
            reverse("parking:simulator"),
            reverse("parking:dispatcher"),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200)
            self.assertNotContains(resp, "validation_inspector.js")
            self.assertNotContains(resp, "global-validation-modal")
            self.assertNotContains(resp, "data-live-inspector")
            self.assertNotContains(resp, "Демо-керування сесією")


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



class VehicleGarageAndNotificationTests(TestCase):
    def setUp(self):
        self.client.post(reverse("parking:demo_login"))
        self.user = User.objects.get(email="oleg@bosco.lviv.ua")

    def test_add_valid_plate_and_reject_invalid_or_duplicate(self):
        resp = self.client.get(reverse("parking:vehicles"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "BC 1234 AA")
        self.assertContains(resp, "Львівська область")

        # Invalid region code must fail
        bad = self.client.post(reverse("parking:vehicles"), {"plate_number": "ZZ 1234 AA"})
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(self.user.vehicles.count(), 2)

        # Duplicate plate must fail
        dup = self.client.post(reverse("parking:vehicles"), {"plate_number": "вс 1234 аа"})
        self.assertEqual(dup.status_code, 200)
        self.assertEqual(self.user.vehicles.count(), 2)

        # Valid new Lviv HC plate succeeds
        ok = self.client.post(reverse("parking:vehicles"), {"plate_number": "нс 4501 ае"})
        self.assertRedirects(ok, reverse("parking:vehicles"))
        self.assertTrue(self.user.vehicles.filter(plate_number="HC4501AE").exists())

    def test_garage_limit_of_five_and_cannot_delete_last_vehicle(self):
        for plate in ["KA1111AA", "KA2222AA", "KA3333AA"]:
            self.client.post(reverse("parking:vehicles"), {"plate_number": plate})
        self.assertEqual(self.user.vehicles.count(), 5)

        # 6th plate must be rejected by garage_limit rule
        sixth = self.client.post(reverse("parking:vehicles"), {"plate_number": "KA4444AA"})
        self.assertEqual(sixth.status_code, 200)
        self.assertEqual(self.user.vehicles.count(), 5)

        # Delete down to 1 vehicle; attempting to delete the last one must be blocked
        while self.user.vehicles.count() > 1:
            v = self.user.vehicles.first()
            self.client.post(reverse("parking:vehicle_delete", args=[v.id]))
        self.assertEqual(self.user.vehicles.count(), 1)

        last_v = self.user.vehicles.first()
        self.client.post(reverse("parking:vehicle_delete", args=[last_v.id]))
        self.assertEqual(self.user.vehicles.count(), 1)
        self.assertTrue(self.user.vehicles.first().is_default)

    def test_notification_preference_ajax_toggle(self):
        resp = self.client.post(
            reverse("parking:vehicle_toggle_notification"),
            {"key": "master_enabled"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(resp.status_code, 200)
        prefs = resp.json()["prefs"]
        self.assertFalse(prefs["master_enabled"])
        self.assertFalse(prefs["on_session_start"])

        # Turning a child switch ON automatically re-enables master_enabled
        resp2 = self.client.post(
            reverse("parking:vehicle_toggle_notification"),
            {"key": "on_grace_ending"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        prefs2 = resp2.json()["prefs"]
        self.assertTrue(prefs2["master_enabled"])
        self.assertTrue(prefs2["on_grace_ending"])



class PaymentHubAndPdfReceiptTests(TestCase):
    def setUp(self):
        self.client.post(reverse("parking:demo_login"))
        self.user = User.objects.get(email="oleg@bosco.lviv.ua")
        self.session = ParkingSession.objects.filter(
            user=self.user, status=ParkingSession.Status.ACTIVE
        ).first()

    def test_apple_pay_settles_session_and_generates_valid_pdf_receipt(self):
        resp = self.client.post(
            reverse("parking:pay_session", args=[self.session.id]),
            {"method": "apple"},
        )
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, ParkingSession.Status.PAID)
        self.assertTrue(self.session.has_valid_exit_window())

        payment = self.session.payments.first()
        self.assertIsNotNone(payment)
        self.assertEqual(payment.provider_label, "Apple Pay")
        self.assertRedirects(
            resp, reverse("parking:payment_success", args=[payment.receipt_number])
        )

        success_page = self.client.get(
            reverse("parking:payment_success", args=[payment.receipt_number])
        )
        self.assertEqual(success_page.status_code, 200)
        self.assertContains(success_page, "Виїзд дозволено")
        self.assertContains(success_page, payment.receipt_number)

        pdf_resp = self.client.get(
            reverse("parking:receipt_pdf", args=[payment.receipt_number])
        )
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(pdf_resp.content.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_resp.content), 1000)

    def test_card_payment_enforces_luhn_validation(self):
        bad_resp = self.client.post(
            reverse("parking:pay_session", args=[self.session.id]),
            {
                "method": "card",
                "card_number": "4149 4991 0824 4242",  # fails Luhn
                "card_expiry": "08/29",
                "card_cvv": "842",
            },
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, ParkingSession.Status.ACTIVE)

        good_resp = self.client.post(
            reverse("parking:pay_session", args=[self.session.id]),
            {
                "method": "card",
                "card_number": "4149 4991 0824 4243",  # passes Luhn
                "card_expiry": "08/29",
                "card_cvv": "842",
            },
        )
        self.session.refresh_from_db()
        self.assertEqual(self.session.status, ParkingSession.Status.PAID)
        payment = self.session.payments.first()
        self.assertEqual(payment.provider_label, "Картка •• 4243")
        self.assertEqual(good_resp.status_code, 302)



class ParkingHistoryTests(TestCase):
    def setUp(self):
        self.client.post(reverse("parking:demo_login"))

    def test_history_renders_all_paid_and_grace_filters(self):
        all_resp = self.client.get(reverse("parking:history"))
        self.assertEqual(all_resp.status_code, 200)
        self.assertContains(all_resp, "Минулі сесії")
        self.assertContains(all_resp, "RX-2612-44A1")
        self.assertContains(all_resp, "ПІЛЬГОВИЙ ЧАС")

        paid_resp = self.client.get(reverse("parking:history") + "?filter=paid")
        self.assertEqual(paid_resp.status_code, 200)
        self.assertContains(paid_resp, "RX-2612-44A1")
        self.assertNotContains(paid_resp, "RX-2612-21C0")

        grace_resp = self.client.get(reverse("parking:history") + "?filter=grace")
        self.assertEqual(grace_resp.status_code, 200)
        self.assertContains(grace_resp, "RX-2612-21C0")
        self.assertNotContains(grace_resp, "RX-2612-44A1")



class GuestOneTimeQRTests(TestCase):
    def setUp(self):
        self.tariff = Tariff.get_active()
        self.session = ParkingSession.objects.create(
            plate_number="AA0512KP",
            tariff=self.tariff,
            status=ParkingSession.Status.PAYMENT_REQUIRED,
            entry_gate="E-01",
            exit_gate="X-01",
            entry_time=timezone.now() - timedelta(hours=2, minutes=18),
        )
        fee = self.session.calculate_fee_breakdown()
        self.qr = QRToken.issue_for_session(self.session, fee["amount_due"], gate_id="X-01")

    def test_guest_checkout_and_one_time_token_consumption(self):
        # Accessible without login
        get_resp = self.client.get(reverse("parking:guest_qr_checkout", args=[self.qr.token]))
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, "AA 0512 KP")
        self.assertContains(get_resp, "НЕ ОПЛАЧЕНО")

        api_resp = self.client.get(reverse("parking:api_qr_session", args=[self.qr.token]))
        self.assertEqual(api_resp.status_code, 200)
        self.assertTrue(api_resp.json()["valid"])

        # Pay via Google Pay
        pay_resp = self.client.post(
            reverse("parking:guest_qr_pay", args=[self.qr.token]),
            {"method": "google"},
            follow=True,
        )
        self.assertEqual(pay_resp.status_code, 200)
        self.assertContains(pay_resp, "Виїзд дозволено")
        self.assertContains(pay_resp, "Наступного разу без QR-коду")

        self.qr.refresh_from_db()
        self.assertFalse(self.qr.is_valid)

        # Second open of same QR token must be rejected
        reuse_resp = self.client.get(reverse("parking:guest_qr_checkout", args=[self.qr.token]))
        self.assertEqual(reuse_resp.status_code, 200)
        self.assertContains(reuse_resp, "QR-код вже використано")

        api_reuse = self.client.get(reverse("parking:api_qr_session", args=[self.qr.token]))
        self.assertEqual(api_reuse.status_code, 410)

    def test_expired_qr_token_and_demo_refresh(self):
        self.qr.expires_at = timezone.now() - timedelta(seconds=5)
        self.qr.save(update_fields=["expires_at"])

        exp_resp = self.client.get(reverse("parking:guest_qr_checkout", args=[self.qr.token]))
        self.assertEqual(exp_resp.status_code, 200)
        self.assertContains(exp_resp, "Термін дії QR-коду вийшов")

        refresh_resp = self.client.post(reverse("parking:demo_refresh_guest_qr"), follow=True)
        self.assertEqual(refresh_resp.status_code, 200)
        self.assertContains(refresh_resp, "/q/demo9f3a")
        self.assertContains(refresh_resp, "НЕ ОПЛАЧЕНО")



class GateAndPosSimulatorTests(TestCase):
    def setUp(self):
        self.tariff = Tariff.get_active()

    def test_entry_exit_qr_pos_and_photocell_lifecycle(self):
        # Invalid region plate rejected at Entry Gate E-01
        bad = self.client.post(
            reverse("parking:simulator_entry"),
            {"plate_number": "ZZ 1234 AA", "backdate_minutes": "45"},
        )
        self.assertEqual(bad.status_code, 200)
        self.assertFalse(ParkingSession.objects.filter(plate_number="ZZ1234AA").exists())

        # Valid EV plate enters (backdated 45 min so payment is required on exit)
        entry_resp = self.client.post(
            reverse("parking:simulator_entry"),
            {"plate_number": "KA 8821 YA", "backdate_minutes": "45"},
            follow=True,
        )
        self.assertEqual(entry_resp.status_code, 200)
        session = ParkingSession.objects.get(plate_number="KA8821YA")
        self.assertEqual(session.status, ParkingSession.Status.ACTIVE)

        # Car approaches Exit Gate X-01 -> generates scannable SVG QR code
        exit_resp = self.client.post(
            reverse("parking:simulator_exit"),
            {"plate_number": "KA 8821 YA"},
            follow=True,
        )
        self.assertEqual(exit_resp.status_code, 200)
        self.assertContains(exit_resp, "data:image/svg+xml;base64,")
        session.refresh_from_db()
        self.assertEqual(session.status, ParkingSession.Status.PAYMENT_REQUIRED)

        status_before = self.client.get(
            reverse("parking:api_exit_gate_status", args=[session.id])
        ).json()
        self.assertEqual(status_before["action"], "SHOW_PAYMENT")

        # Tap POS NFC terminal -> settles payment and opens exit gate
        pos_resp = self.client.post(
            reverse("parking:simulator_pos_pay", args=[session.id]),
            follow=True,
        )
        self.assertEqual(pos_resp.status_code, 200)
        self.assertContains(pos_resp, "ШЛАГБАУМ OPEN")

        status_after = self.client.get(
            reverse("parking:api_exit_gate_status", args=[session.id])
        ).json()
        self.assertEqual(status_after["action"], "OPEN")

        # Confirm IR photocell exit pass -> CLOSED
        self.client.post(
            reverse("parking:simulator_passed", args=[session.id]),
            {"action": "confirm_exit"},
        )
        session.refresh_from_db()
        self.assertEqual(session.status, ParkingSession.Status.CLOSED)

    def test_entry_rollback_cancels_session(self):
        self.client.post(
            reverse("parking:simulator_entry"),
            {"plate_number": "BC 5544 AA", "backdate_minutes": "0"},
        )
        session = ParkingSession.objects.get(plate_number="BC5544AA")
        self.client.post(
            reverse("parking:simulator_passed", args=[session.id]),
            {"action": "cancel_entry"},
        )
        session.refresh_from_db()
        self.assertEqual(session.status, ParkingSession.Status.CANCELLED)



class DispatcherDashboardTests(TestCase):
    def setUp(self):
        call_command("seed_demo")
        self.tariff = Tariff.get_active()

    def test_dispatcher_dashboard_and_search_render(self):
        resp = self.client.get(reverse("parking:dispatcher"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Панель керування паркінгом")
        self.assertContains(resp, "BC 1234 AA")

        search_resp = self.client.get(reverse("parking:dispatcher") + "?q=вс+1234")
        self.assertEqual(search_resp.status_code, 200)
        self.assertContains(search_resp, "BC 1234 AA")

    def test_dispatcher_tariff_validation_and_update(self):
        bad = self.client.post(
            reverse("parking:dispatcher_tariff"),
            {
                "hourly_rate": "-5",
                "free_minutes": "500",
                "exit_window_minutes": "2",
                "daily_max": "5",
                "qr_ttl_seconds": "10",
            },
        )
        self.assertEqual(bad.status_code, 200)
        self.tariff.refresh_from_db()
        self.assertEqual(self.tariff.hourly_rate, Decimal("40.00"))

        ok = self.client.post(
            reverse("parking:dispatcher_tariff"),
            {
                "hourly_rate": "50",
                "free_minutes": "20",
                "exit_window_minutes": "15",
                "daily_max": "350",
                "qr_ttl_seconds": "300",
            },
        )
        self.assertRedirects(ok, reverse("parking:dispatcher"))
        self.tariff.refresh_from_db()
        self.assertEqual(self.tariff.hourly_rate, Decimal("50.00"))
        self.assertEqual(self.tariff.free_minutes, 20)

    def test_manual_gate_open_and_manual_session_close(self):
        self.client.post(reverse("parking:dispatcher_manual_gate"), {"gate_id": "X-01"})
        from .models import GateEvent

        self.assertTrue(
            GateEvent.objects.filter(
                gate_id="X-01", event_type=GateEvent.EventType.MANUAL_OPEN
            ).exists()
        )

        open_sess = ParkingSession.objects.filter(
            status__in=ParkingSession.OPEN_STATUSES
        ).first()
        self.client.post(reverse("parking:dispatcher_close_session", args=[open_sess.id]))
        open_sess.refresh_from_db()
        self.assertEqual(open_sess.status, ParkingSession.Status.MANUAL_CLOSED)
