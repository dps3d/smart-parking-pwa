"""
Database models for Bosco Lviv Parking.

Designed with explicit table names and simple relational structure so the schema
can be easily shared or reproduced in PostgreSQL/SQLite by other services (IoT/ANPR).
"""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from .utils import format_duration_uk, format_plate, normalize_plate


TWOPLACES = Decimal("0.01")


class Tariff(models.Model):
    """Configurable parking tariff rules."""

    name = models.CharField("Назва тарифу", max_length=100, default="Стандартний тариф Bosco Lviv")
    hourly_rate = models.DecimalField(
        "Погодинна ставка (₴)", max_digits=8, decimal_places=2, default=Decimal("40.00")
    )
    free_minutes = models.PositiveIntegerField("Пільговий період (хв)", default=15)
    daily_max = models.DecimalField(
        "Добовий ліміт (₴)",
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        default=Decimal("300.00"),
    )
    exit_window_minutes = models.PositiveIntegerField(
        "Вікно на виїзд після оплати (хв)", default=15
    )
    qr_ttl_seconds = models.PositiveIntegerField(
        "Час дії одноразового QR-токена (сек)", default=300
    )
    is_active = models.BooleanField("Активний", default=True)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        db_table = "parking_tariffs"
        verbose_name = "Тариф"
        verbose_name_plural = "Тарифи"
        ordering = ["-is_active", "-updated_at"]

    def __str__(self) -> str:
        return f"{self.name} (₴{self.hourly_rate}/год, {self.free_minutes} хв безкоштовно)"

    @classmethod
    def get_active(cls) -> "Tariff":
        tariff = cls.objects.filter(is_active=True).first()
        if tariff is None:
            tariff = cls.objects.create(
                name="Стандартний тариф Bosco Lviv",
                hourly_rate=Decimal("40.00"),
                free_minutes=15,
                daily_max=Decimal("300.00"),
                exit_window_minutes=15,
                qr_ttl_seconds=300,
                is_active=True,
            )
        return tariff


class Vehicle(models.Model):
    """Driver's linked license plate in the PWA."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="vehicles",
        verbose_name="Водій",
    )
    plate_number = models.CharField(
        "Держномер (нормалізований)", max_length=16, db_index=True
    )
    label = models.CharField(
        "Примітка (необов’язково)", max_length=80, blank=True, default=""
    )
    is_default = models.BooleanField("Основне авто", default=False)
    created_at = models.DateTimeField("Додано", auto_now_add=True)

    class Meta:
        db_table = "parking_vehicles"
        verbose_name = "Автомобіль"
        verbose_name_plural = "Автомобілі"
        ordering = ["-is_default", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "plate_number"], name="uniq_user_vehicle_plate"
            )
        ]

    def save(self, *args, **kwargs):
        self.plate_number = normalize_plate(self.plate_number)
        super().save(*args, **kwargs)

    @property
    def formatted_plate(self) -> str:
        return format_plate(self.plate_number)

    @property
    def region_name(self) -> str:
        from .validators import UA_REGION_CODES

        return UA_REGION_CODES.get(self.plate_number[:2], "")

    def __str__(self) -> str:
        return self.formatted_plate


class NotificationPreference(models.Model):
    """Per-user notification toggles stored in DB."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_pref",
        verbose_name="Користувач",
    )
    master_enabled = models.BooleanField("Сповіщення увімкнені", default=True)
    on_session_start = models.BooleanField("Початок паркувальної сесії", default=True)
    on_grace_ending = models.BooleanField("Завершення пільгового часу", default=True)
    on_exit_window_closing = models.BooleanField("Закриття вікна виїзду", default=False)
    updated_at = models.DateTimeField("Оновлено", auto_now=True)

    class Meta:
        db_table = "parking_notification_prefs"
        verbose_name = "Налаштування сповіщень"
        verbose_name_plural = "Налаштування сповіщень"

    def __str__(self) -> str:
        state = "УВІМК" if self.master_enabled else "ВИМК"
        return f"Сповіщення {self.user.username} ({state})"


class ParkingSession(models.Model):
    """Single parking lifecycle session from entry ANPR scan to exit."""

    class Status(models.TextChoices):
        ENTERING = "ENTERING", "Заїжджає (очікує фотоелемент)"
        ACTIVE = "ACTIVE", "Активна на паркінгу"
        PAYMENT_REQUIRED = "PAYMENT_REQUIRED", "Очікує оплати на виїзді"
        PAID = "PAID", "Оплачено (вікно виїзду)"
        CLOSED = "CLOSED", "Завершена"
        MANUAL_CLOSED = "MANUAL_CLOSED", "Закрита диспетчером"
        CANCELLED = "CANCELLED", "Скасована (не заїхав)"

    OPEN_STATUSES = (
        Status.ENTERING,
        Status.ACTIVE,
        Status.PAYMENT_REQUIRED,
        Status.PAID,
    )

    plate_number = models.CharField("Держномер", max_length=16, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="parking_sessions",
        verbose_name="Водій (якщо прив’язано)",
    )
    vehicle = models.ForeignKey(
        Vehicle,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sessions",
        verbose_name="Автомобіль",
    )
    tariff = models.ForeignKey(
        Tariff,
        on_delete=models.PROTECT,
        related_name="sessions",
        verbose_name="Тариф",
    )
    status = models.CharField(
        "Статус",
        max_length=24,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    location_name = models.CharField(
        "Локація", max_length=120, default=settings.PARKING_LOCATION_NAME
    )
    entry_gate = models.CharField("В’їзна стійка", max_length=32, default="E-01")
    exit_gate = models.CharField("Виїзна стійка", max_length=32, blank=True, default="")
    anpr_confidence = models.DecimalField(
        "Точність ANPR (%)", max_digits=5, decimal_places=2, default=Decimal("99.20")
    )

    entry_time = models.DateTimeField("Час в’їзду", default=timezone.now, db_index=True)
    paid_at = models.DateTimeField("Час оплати", null=True, blank=True)
    paid_until = models.DateTimeField("Виїзд дозволено до", null=True, blank=True)
    exit_time = models.DateTimeField("Час виїзду", null=True, blank=True)

    gross_amount = models.DecimalField(
        "Повна сума без пільги (₴)", max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    discount_amount = models.DecimalField(
        "Пільгова знижка (₴)", max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    amount_paid = models.DecimalField(
        "Фактично сплачено (₴)", max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    is_grace_exit = models.BooleanField("Виїзд у пільговий період", default=False)
    notes = models.CharField("Примітка", max_length=255, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "parking_sessions"
        verbose_name = "Паркувальна сесія"
        verbose_name_plural = "Паркувальні сесії"
        ordering = ["-entry_time"]

    def save(self, *args, **kwargs):
        self.plate_number = normalize_plate(self.plate_number)
        super().save(*args, **kwargs)

    @property
    def formatted_plate(self) -> str:
        return format_plate(self.plate_number)

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN_STATUSES

    def elapsed_seconds(self, at_time=None) -> int:
        end_ref = self.exit_time or at_time or timezone.now()
        return max(0, int((end_ref - self.entry_time).total_seconds()))

    @property
    def duration_display(self) -> str:
        return format_duration_uk(self.elapsed_seconds())

    def has_valid_exit_window(self, at_time=None) -> bool:
        now_ref = at_time or timezone.now()
        return (
            self.status == self.Status.PAID
            and self.paid_until is not None
            and now_ref <= self.paid_until
        )

    def exit_window_remaining_seconds(self, at_time=None) -> int:
        if not self.paid_until:
            return 0
        now_ref = at_time or timezone.now()
        return max(0, int((self.paid_until - now_ref).total_seconds()))

    def calculate_fee_breakdown(self, at_time=None) -> dict:
        """
        Calculate exact parking fee at `at_time` (or now / exit_time).
        Supports grace period, daily cap, active paid exit window, and overstay surcharge.
        """
        now_ref = self.exit_time or at_time or timezone.now()
        elapsed = self.elapsed_seconds(now_ref)
        rate = self.tariff.hourly_rate
        free_seconds = self.tariff.free_minutes * 60

        gross = ((Decimal(elapsed) / Decimal(3600)) * rate).quantize(
            TWOPLACES, rounding=ROUND_HALF_UP
        )

        if elapsed <= free_seconds:
            net_total = Decimal("0.00")
            discount = gross
            in_grace = True
        else:
            billable_seconds = elapsed - free_seconds
            net_total = ((Decimal(billable_seconds) / Decimal(3600)) * rate).quantize(
                TWOPLACES, rounding=ROUND_HALF_UP
            )
            if self.tariff.daily_max and net_total > self.tariff.daily_max:
                net_total = self.tariff.daily_max
            discount = max(Decimal("0.00"), (gross - net_total).quantize(TWOPLACES))
            in_grace = False

        if self.has_valid_exit_window(now_ref):
            amount_due = Decimal("0.00")
        else:
            amount_due = max(Decimal("0.00"), (net_total - self.amount_paid).quantize(TWOPLACES))

        return {
            "elapsed_seconds": elapsed,
            "in_grace_period": in_grace,
            "gross_amount": gross,
            "discount_amount": discount,
            "net_total": net_total,
            "already_paid": self.amount_paid,
            "amount_due": amount_due,
        }

    def __str__(self) -> str:
        return f"#{self.pk} · {self.formatted_plate} ({self.status})"


class Payment(models.Model):
    """Payment transaction or zero-fee grace settlement for a parking session."""

    class Channel(models.TextChoices):
        PWA = "PWA", "Кабінет PWA"
        QR_PWA = "QR_PWA", "Одноразовий QR у PWA"
        POS = "POS", "POS-термінал виїзду"
        GRACE = "GRACE", "Пільговий період"
        MANUAL = "MANUAL", "Ручне закриття"

    class Status(models.TextChoices):
        PENDING = "PENDING", "В обробці"
        SUCCESS = "SUCCESS", "Успішно"
        FAILED = "FAILED", "Помилка"

    receipt_number = models.CharField("Номер квитанції", max_length=24, unique=True, db_index=True)
    session = models.ForeignKey(
        ParkingSession,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="Паркувальна сесія",
    )
    amount = models.DecimalField("Сума сплати (₴)", max_digits=8, decimal_places=2)
    gross_amount = models.DecimalField(
        "Сума до знижки (₴)", max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    discount_amount = models.DecimalField(
        "Знижка пільгового часу (₴)", max_digits=8, decimal_places=2, default=Decimal("0.00")
    )
    channel = models.CharField(
        "Канал оплати", max_length=16, choices=Channel.choices, default=Channel.PWA
    )
    provider_label = models.CharField(
        "Спосіб оплати", max_length=48, default="Apple Pay"
    )
    status = models.CharField(
        "Статус", max_length=16, choices=Status.choices, default=Status.SUCCESS
    )
    created_at = models.DateTimeField("Час транзакції", default=timezone.now)

    class Meta:
        db_table = "parking_payments"
        verbose_name = "Оплата / Квитанція"
        verbose_name_plural = "Оплати та квитанції"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.receipt_number} — ₴{self.amount} ({self.provider_label})"


class QRToken(models.Model):
    """One-time short-lived QR session token displayed on the exit gate TFT screen."""

    token = models.CharField("Одноразовий токен", max_length=32, unique=True, db_index=True)
    session = models.ForeignKey(
        ParkingSession,
        on_delete=models.CASCADE,
        related_name="qr_tokens",
        verbose_name="Сесія",
    )
    gate_id = models.CharField("Виїзна стійка", max_length=32, default="X-01")
    amount_snapshot = models.DecimalField(
        "Зафіксована сума (₴)", max_digits=8, decimal_places=2
    )
    expires_at = models.DateTimeField("Діє до")
    used_at = models.DateTimeField("Використано о", null=True, blank=True)
    is_invalidated = models.BooleanField("Анульовано", default=False)
    created_at = models.DateTimeField("Створено", auto_now_add=True)

    class Meta:
        db_table = "parking_qr_tokens"
        verbose_name = "Одноразовий QR-токен"
        verbose_name_plural = "Одноразові QR-токени"
        ordering = ["-created_at"]

    @classmethod
    def issue_for_session(
        cls, session: ParkingSession, amount: Decimal, gate_id: str = "X-01"
    ) -> "QRToken":
        """Invalidate previous unused tokens for the session and issue a fresh short token."""
        cls.objects.filter(
            session=session, used_at__isnull=True, is_invalidated=False
        ).update(is_invalidated=True)

        ttl = session.tariff.qr_ttl_seconds
        token_str = secrets.token_hex(4)  # 8-char hex e.g. '9f3a8c1b' (compact for TFT QR)
        return cls.objects.create(
            token=token_str,
            session=session,
            gate_id=gate_id,
            amount_snapshot=amount,
            expires_at=timezone.now() + timedelta(seconds=ttl),
        )

    @property
    def is_valid(self) -> bool:
        return (
            not self.is_invalidated
            and self.used_at is None
            and timezone.now() < self.expires_at
        )

    def remaining_seconds(self) -> int:
        if not self.is_valid:
            return 0
        return max(0, int((self.expires_at - timezone.now()).total_seconds()))

    def consume(self):
        self.used_at = timezone.now()
        self.is_invalidated = True
        self.save(update_fields=["used_at", "is_invalidated"])

    def __str__(self) -> str:
        state = "ДІЙСНИЙ" if self.is_valid else "НЕДІЙСНИЙ"
        return f"/q/{self.token} ({state})"


class GateEvent(models.Model):
    """Audit log of entry/exit gate scans, barrier commands, and manual overrides."""

    class Direction(models.TextChoices):
        ENTRY = "ENTRY", "В’їзд"
        EXIT = "EXIT", "Виїзд"

    class EventType(models.TextChoices):
        SCAN = "SCAN", "ANPR зчитування номера"
        BARRIER_OPEN = "BARRIER_OPEN", "Відкриття шлагбаума (OPEN)"
        PAYMENT_PROMPT = "PAYMENT_PROMPT", "Запит оплати (QR / POS)"
        VEHICLE_PASSED = "VEHICLE_PASSED", "Перетин фотоелемента"
        MANUAL_OPEN = "MANUAL_OPEN", "Ручне відкриття диспетчером"
        CANCELLED = "CANCELLED", "Скасування в’їзду"

    gate_id = models.CharField("Код стійки", max_length=32, default="E-01")
    direction = models.CharField(
        "Напрямок", max_length=12, choices=Direction.choices, default=Direction.ENTRY
    )
    event_type = models.CharField(
        "Тип події", max_length=24, choices=EventType.choices, default=EventType.SCAN
    )
    plate_number = models.CharField("Держномер", max_length=16, blank=True, default="")
    session = models.ForeignKey(
        ParkingSession,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="gate_events",
        verbose_name="Сесія",
    )
    message = models.CharField("Повідомлення", max_length=255, blank=True, default="")
    created_at = models.DateTimeField("Час події", default=timezone.now, db_index=True)

    class Meta:
        db_table = "parking_gate_events"
        verbose_name = "Подія стійки"
        verbose_name_plural = "Події стійок"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"[{self.gate_id}] {self.event_type} · {self.plate_number or '—'}"
