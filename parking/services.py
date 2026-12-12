"""
Multichannel Payment Hub service (PWA cabinet, one-time Guest QR, POS terminal, Grace period).
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from .models import GateEvent, ParkingSession, Payment, QRToken
from .utils import generate_receipt_number


PAYMENT_METHOD_LABELS = {
    "apple": "Apple Pay",
    "google": "Google Pay",
    "card": "Банківська картка",
    "pos": "POS-термінал NFC",
}


@transaction.atomic
def settle_session_payment(
    session: ParkingSession,
    channel: str = Payment.Channel.PWA,
    method_key: str = "apple",
    card_last4: str = "4243",
    qr_token: QRToken | None = None,
    close_session: bool = False,
) -> Payment:
    """
    Atomically settle the current amount due for a parking session:
    1. Calculate exact fee breakdown (handles grace period & partial overstay surcharge).
    2. Create a Payment receipt record.
    3. Consume / invalidate all active one-time QR tokens for this session.
    4. Activate exit window (or close immediately if car passed exit gate) and log GateEvent.
    """
    now = timezone.now()
    fee = session.calculate_fee_breakdown(now)
    amount_due: Decimal = fee["amount_due"]
    in_grace: bool = fee["in_grace_period"]

    if in_grace and amount_due == Decimal("0.00"):
        effective_channel = Payment.Channel.GRACE
        provider_label = "Пільговий період"
    else:
        effective_channel = channel
        if method_key == "card" and card_last4:
            provider_label = f"Картка •• {card_last4[-4:]}"
        else:
            provider_label = PAYMENT_METHOD_LABELS.get(method_key, method_key)

    receipt_no = generate_receipt_number(now)
    while Payment.objects.filter(receipt_number=receipt_no).exists():
        receipt_no = generate_receipt_number(now)

    payment = Payment.objects.create(
        receipt_number=receipt_no,
        session=session,
        amount=amount_due,
        gross_amount=fee["gross_amount"],
        discount_amount=fee["discount_amount"],
        channel=effective_channel,
        provider_label=provider_label,
        status=Payment.Status.SUCCESS,
        created_at=now,
    )

    # Invalidate all unused QR tokens for this session
    if qr_token is not None:
        qr_token.consume()
    QRToken.objects.filter(
        session=session, is_invalidated=False
    ).update(is_invalidated=True, used_at=now)

    was_at_exit_gate = session.status == ParkingSession.Status.PAYMENT_REQUIRED
    exit_gate = session.exit_gate or "X-01"

    session.gross_amount = fee["gross_amount"]
    session.discount_amount = fee["discount_amount"]
    session.amount_paid = (session.amount_paid + amount_due).quantize(Decimal("0.01"))
    session.paid_at = now
    session.paid_until = now + timedelta(minutes=session.tariff.exit_window_minutes)
    session.is_grace_exit = in_grace and session.amount_paid == Decimal("0.00")

    if close_session:
        session.status = ParkingSession.Status.CLOSED
        session.exit_gate = exit_gate
        session.exit_time = now
    else:
        session.status = ParkingSession.Status.PAID
        if was_at_exit_gate and not session.exit_gate:
            session.exit_gate = exit_gate

    session.save()

    gate_msg = (
        f"Пільговий виїзд (₴0.00) — шлагбаум {exit_gate} відкрито"
        if effective_channel == Payment.Channel.GRACE
        else f"Оплачено ₴{amount_due} ({provider_label}) — виїзд дозволено ({session.tariff.exit_window_minutes} хв)"
    )
    GateEvent.objects.create(
        gate_id=exit_gate,
        direction=GateEvent.Direction.EXIT,
        event_type=GateEvent.EventType.BARRIER_OPEN,
        plate_number=session.plate_number,
        session=session,
        message=gate_msg,
        created_at=now,
    )

    return payment
