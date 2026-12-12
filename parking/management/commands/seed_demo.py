"""
Seed demo data for Bosco Lviv Parking (demo driver, admin, tariff, vehicles,
active session, guest QR session, and historical receipts).
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from parking.models import (
    GateEvent,
    NotificationPreference,
    ParkingSession,
    Payment,
    QRToken,
    Tariff,
    Vehicle,
)

User = get_user_model()


class Command(BaseCommand):
    help = "Наповнити базу демонстраційними даними для показу викладачам"

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Очистити існуючі сесії, оплати, QR-токени та події перед наповненням",
        )

    def handle(self, *args, **options):
        if options["reset"]:
            GateEvent.objects.all().delete()
            QRToken.objects.all().delete()
            Payment.objects.all().delete()
            ParkingSession.objects.all().delete()
            self.stdout.write(self.style.WARNING("Попередні паркувальні сесії очищено."))

        # 1. Активний тариф
        tariff, _ = Tariff.objects.update_or_create(
            name="Стандартний тариф Bosco Lviv",
            defaults={
                "hourly_rate": Decimal("40.00"),
                "free_minutes": 15,
                "daily_max": Decimal("300.00"),
                "exit_window_minutes": 15,
                "qr_ttl_seconds": 300,
                "is_active": True,
            },
        )

        # 2. Адміністратор / диспетчер
        admin_user, created_admin = User.objects.get_or_create(
            username="admin",
            defaults={
                "email": "admin@bosco.lviv.ua",
                "first_name": "Диспетчер",
                "last_name": "Bosco",
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created_admin:
            admin_user.set_password("bosco-admin")
            admin_user.save()

        # 3. Демо-водій Олег Коваль
        driver, created_driver = User.objects.get_or_create(
            username="oleg@bosco.lviv.ua",
            defaults={
                "email": "oleg@bosco.lviv.ua",
                "first_name": "Олег",
                "last_name": "Коваль",
            },
        )
        if created_driver:
            driver.set_password("bosco-demo")
            driver.save()

        NotificationPreference.objects.get_or_create(
            user=driver,
            defaults={
                "master_enabled": True,
                "on_session_start": True,
                "on_grace_ending": True,
                "on_exit_window_closing": False,
            },
        )

        # 4. Прив'язані автомобілі Олега
        car_skoda, _ = Vehicle.objects.update_or_create(
            user=driver,
            plate_number="BC1234AA",
            defaults={"label": "Škoda Octavia · Сірий", "is_default": True},
        )
        car_tesla, _ = Vehicle.objects.update_or_create(
            user=driver,
            plate_number="BC7710KT",
            defaults={"label": "Tesla Model 3 · Білий", "is_default": False},
        )

        now = timezone.now()

        # Якщо відкритих сесій для Олега ще немає — створюємо живу активну сесію
        if not ParkingSession.objects.filter(
            user=driver, status__in=ParkingSession.OPEN_STATUSES
        ).exists():
            active_entry = now - timedelta(hours=1, minutes=47, seconds=20)
            active_session = ParkingSession.objects.create(
                plate_number=car_skoda.plate_number,
                user=driver,
                vehicle=car_skoda,
                tariff=tariff,
                status=ParkingSession.Status.ACTIVE,
                entry_gate="E-01",
                anpr_confidence=Decimal("99.40"),
                entry_time=active_entry,
            )
            GateEvent.objects.create(
                gate_id="E-01",
                direction=GateEvent.Direction.ENTRY,
                event_type=GateEvent.EventType.BARRIER_OPEN,
                plate_number=car_skoda.plate_number,
                session=active_session,
                message="ANPR 99.4% — шлагбаум відкрито автоматично",
                created_at=active_entry,
            )

        # 5. Демо гостьової сесії біля виїзду з одноразовим QR-токеном
        if not ParkingSession.objects.filter(
            plate_number="AA0512KP", status__in=ParkingSession.OPEN_STATUSES
        ).exists():
            guest_entry = now - timedelta(hours=2, minutes=18)
            guest_session = ParkingSession.objects.create(
                plate_number="AA0512KP",
                user=None,
                vehicle=None,
                tariff=tariff,
                status=ParkingSession.Status.PAYMENT_REQUIRED,
                entry_gate="E-01",
                exit_gate="X-01",
                anpr_confidence=Decimal("98.70"),
                entry_time=guest_entry,
            )
            breakdown = guest_session.calculate_fee_breakdown(now)
            QRToken.objects.update_or_create(
                token="demo9f3a",
                defaults={
                    "session": guest_session,
                    "gate_id": "X-01",
                    "amount_snapshot": breakdown["amount_due"],
                    "expires_at": now + timedelta(minutes=30),
                    "used_at": None,
                    "is_invalidated": False,
                },
            )
            GateEvent.objects.create(
                gate_id="X-01",
                direction=GateEvent.Direction.EXIT,
                event_type=GateEvent.EventType.PAYMENT_PROMPT,
                plate_number="AA0512KP",
                session=guest_session,
                message=f"Потрібна оплата ₴{breakdown['amount_due']} (QR /q/demo9f3a)",
                created_at=now - timedelta(seconds=30),
            )

        # 6. Історичні завершені поїздки для вкладки "Історія"
        historical_specs = [
            {
                "receipt": "RX-2612-44A1",
                "vehicle": car_skoda,
                "days_ago": 3,
                "duration_min": 125,
                "channel": Payment.Channel.PWA,
                "provider": "Apple Pay",
            },
            {
                "receipt": "RX-2612-39B8",
                "vehicle": car_tesla,
                "days_ago": 5,
                "duration_min": 220,
                "channel": Payment.Channel.PWA,
                "provider": "Картка •• 4242",
            },
            {
                "receipt": "RX-2612-21C0",
                "vehicle": car_skoda,
                "days_ago": 8,
                "duration_min": 12,
                "channel": Payment.Channel.GRACE,
                "provider": "Пільговий період",
            },
            {
                "receipt": "RX-2612-10D4",
                "vehicle": car_skoda,
                "days_ago": 11,
                "duration_min": 171,
                "channel": Payment.Channel.PWA,
                "provider": "Google Pay",
            },
            {
                "receipt": "RX-2611-88E2",
                "vehicle": car_tesla,
                "days_ago": 19,
                "duration_min": 90,
                "channel": Payment.Channel.POS,
                "provider": "POS-термінал NFC",
            },
        ]

        for spec in historical_specs:
            if Payment.objects.filter(receipt_number=spec["receipt"]).exists():
                continue

            exit_dt = now - timedelta(days=spec["days_ago"], hours=2)
            entry_dt = exit_dt - timedelta(minutes=spec["duration_min"])
            is_grace = spec["duration_min"] <= tariff.free_minutes

            gross = (
                (Decimal(spec["duration_min"]) / Decimal(60)) * tariff.hourly_rate
            ).quantize(Decimal("0.01"))
            if is_grace:
                paid_amt = Decimal("0.00")
                discount = gross
            else:
                billable_min = spec["duration_min"] - tariff.free_minutes
                paid_amt = (
                    (Decimal(billable_min) / Decimal(60)) * tariff.hourly_rate
                ).quantize(Decimal("0.01"))
                discount = (gross - paid_amt).quantize(Decimal("0.01"))

            hist_session = ParkingSession.objects.create(
                plate_number=spec["vehicle"].plate_number,
                user=driver,
                vehicle=spec["vehicle"],
                tariff=tariff,
                status=ParkingSession.Status.CLOSED,
                entry_gate="E-01",
                exit_gate="X-01",
                anpr_confidence=Decimal("99.10"),
                entry_time=entry_dt,
                paid_at=exit_dt - timedelta(minutes=2) if not is_grace else None,
                exit_time=exit_dt,
                gross_amount=gross,
                discount_amount=discount,
                amount_paid=paid_amt,
                is_grace_exit=is_grace,
            )

            Payment.objects.create(
                receipt_number=spec["receipt"],
                session=hist_session,
                amount=paid_amt,
                gross_amount=gross,
                discount_amount=discount,
                channel=spec["channel"],
                provider_label=spec["provider"],
                status=Payment.Status.SUCCESS,
                created_at=exit_dt,
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Демо-дані успішно завантажено! "
                "Водій: oleg@bosco.lviv.ua / bosco-demo | Адмін: admin / bosco-admin"
            )
        )
