from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.core.management import call_command
from django.db.models import Q, Sum
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import (
    AddVehicleForm,
    CheckoutPaymentForm,
    DriverLoginForm,
    DriverRegistrationForm,
    GateScanForm,
    TariffSettingsForm,
)
from .models import GateEvent, NotificationPreference, ParkingSession, Payment, QRToken, Tariff, Vehicle
from .pdf_receipt import build_receipt_pdf_bytes
from .services import settle_session_payment
from .utils import format_duration_uk, generate_qr_svg_data_uri, normalize_plate

User = get_user_model()

UK_WEEKDAYS = ("ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "НД")
UK_MONTHS_SHORT = (
    "",
    "СІЧ",
    "ЛЮТ",
    "БЕР",
    "КВІ",
    "ТРА",
    "ЧЕР",
    "ЛИП",
    "СЕР",
    "ВЕР",
    "ЖОВ",
    "ЛИС",
    "ГРУ",
)


def _format_uk_today_header(dt=None) -> str:
    local_dt = timezone.localtime(dt or timezone.now())
    wd = UK_WEEKDAYS[local_dt.weekday()]
    mon = UK_MONTHS_SHORT[local_dt.month]
    return f"{wd} · {local_dt.day:02d} {mon}"


def _driver_display_meta(user):
    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    name = first or user.email.split("@")[0] or user.username
    if first and last:
        initials = f"{first[0]}{last[0]}".upper()
    elif first:
        initials = first[:2].upper()
    else:
        initials = (user.username[:2] or "ВО").upper()
    return name, initials


def _find_user_active_session(user):
    """Find open session linked to user or matching any of the user's linked license plates."""
    user_vehicles = list(user.vehicles.all())
    plate_map = {v.plate_number: v for v in user_vehicles}

    query = Q(user=user)
    if plate_map:
        query |= Q(plate_number__in=list(plate_map.keys()))

    session = (
        ParkingSession.objects.select_related("tariff", "vehicle")
        .filter(query, status__in=ParkingSession.OPEN_STATUSES)
        .order_by("-entry_time")
        .first()
    )

    if session and session.user_id is None and session.plate_number in plate_map:
        matched_vehicle = plate_map[session.plate_number]
        session.user = user
        session.vehicle = matched_vehicle
        session.save(update_fields=["user", "vehicle", "updated_at"])

    return session


def healthcheck(request):
    """Lightweight health endpoint for verifying server status."""
    return JsonResponse(
        {
            "status": "ok",
            "app": settings.PARKING_BRAND_NAME,
            "location": settings.PARKING_LOCATION_NAME,
        }
    )


def pwa_manifest(request):
    """Web App Manifest for standalone mobile installation."""
    manifest_data = {
        "id": "/",
        "name": f"{settings.PARKING_BRAND_NAME} — Розумний Паркінг",
        "short_name": "Bosco Parking",
        "description": "Безталонна система паркування Free-Flow ANPR",
        "lang": "uk",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0B101B",
        "theme_color": "#0B101B",
        "icons": [
            {
                "src": static("icons/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-maskable-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
            {
                "src": static("icons/icon.svg"),
                "sizes": "any",
                "type": "image/svg+xml",
                "purpose": "any",
            },
        ],
    }
    return JsonResponse(
        manifest_data,
        content_type="application/manifest+json",
        json_dumps_params={"ensure_ascii": False},
    )


def service_worker(request):
    """Root-scoped Service Worker for offline App Shell caching."""
    response = render(
        request,
        "parking/sw.js",
        content_type="application/javascript",
    )
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def offline_view(request):
    """Cached offline fallback page."""
    return render(
        request,
        "parking/offline.html",
        {
            "show_bottom_nav": False,
            "active_area": "pwa",
        },
    )


def login_view(request):
    """Driver email + password login page."""
    if request.user.is_authenticated:
        return redirect("parking:dashboard")

    next_url = request.GET.get("next") or request.POST.get("next") or ""

    if request.method == "POST":
        form = DriverLoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            name, _ = _driver_display_meta(user)
            messages.success(request, f"Вітаємо, {name}!")
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}
            ):
                return redirect(next_url)
            return redirect("parking:dashboard")
    else:
        form = DriverLoginForm(request)

    return render(
        request,
        "parking/login.html",
        {
            "form": form,
            "next_url": next_url,
            "show_bottom_nav": False,
            "active_area": "pwa",
        },
    )


def register_view(request):
    """Driver registration with mandatory Ukrainian license plate validation (DSTU 4278)."""
    if request.user.is_authenticated:
        return redirect("parking:dashboard")

    if request.method == "POST":
        form = DriverRegistrationForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            user = User.objects.create_user(
                username=email,
                email=email,
                password=form.cleaned_data["password"],
                first_name=form.cleaned_data["first_name"],
            )
            NotificationPreference.objects.get_or_create(user=user)

            plate = form.cleaned_data["plate_number"]
            vehicle = Vehicle.objects.create(
                user=user,
                plate_number=plate,
                label="",
                is_default=True,
            )
            # Automatically bind any open guest session matching this plate
            ParkingSession.objects.filter(
                plate_number=vehicle.plate_number,
                user__isnull=True,
                status__in=ParkingSession.OPEN_STATUSES,
            ).update(user=user, vehicle=vehicle)

            login(request, user)
            messages.success(
                request,
                f"Акаунт створено! Номер {vehicle.formatted_plate} прив’язано.",
            )
            return redirect("parking:dashboard")
    else:
        form = DriverRegistrationForm()

    return render(
        request,
        "parking/register.html",
        {
            "form": form,
            "show_bottom_nav": False,
            "active_area": "pwa",
        },
    )


@require_POST
def demo_login_view(request):
    """One-click demo driver login for thesis presentations (auto-seeds if DB is empty)."""
    demo_user = User.objects.filter(email__iexact="oleg@bosco.lviv.ua").first()
    if demo_user is None:
        call_command("seed_demo")
        demo_user = User.objects.get(email__iexact="oleg@bosco.lviv.ua")

    login(request, demo_user)
    messages.info(request, "Демо-вхід виконано (Олег · BC 1234 AA)")
    return redirect("parking:dashboard")


@require_POST
def logout_view(request):
    """Sign out driver and return to login screen."""
    logout(request)
    messages.info(request, "Ви вийшли з облікового запису.")
    return redirect("parking:login")


@login_required
def dashboard_view(request):
    """Main driver PWA screen with live active session timer and fee breakdown."""
    tariff = Tariff.get_active()
    driver_name, driver_initials = _driver_display_meta(request.user)
    default_vehicle = (
        request.user.vehicles.filter(is_default=True).first()
        or request.user.vehicles.first()
    )

    active_session = _find_user_active_session(request.user)
    fee = None
    timer_hm = "00:00"
    timer_s = "00"
    in_exit_window = False
    exit_window_remaining = 0
    exit_window_mmss = "00:00"

    if active_session:
        now = timezone.now()
        fee = active_session.calculate_fee_breakdown(now)
        elapsed = fee["elapsed_seconds"]
        hours = elapsed // 3600
        minutes = (elapsed % 3600) // 60
        seconds = elapsed % 60
        timer_hm = f"{hours:02d}:{minutes:02d}"
        timer_s = f"{seconds:02d}"

        in_exit_window = active_session.has_valid_exit_window(now)
        if in_exit_window:
            exit_window_remaining = active_session.exit_window_remaining_seconds(now)
            exit_window_mmss = (
                f"{exit_window_remaining // 60:02d}:{exit_window_remaining % 60:02d}"
            )

    return render(
        request,
        "parking/dashboard.html",
        {
            "today_label": _format_uk_today_header(),
            "tariff": tariff,
            "driver_name": driver_name,
            "driver_initials": driver_initials,
            "default_vehicle": default_vehicle,
            "active_session": active_session,
            "last_payment": active_session.payments.first() if active_session else None,
            "pay_form": CheckoutPaymentForm(),
            "fee": fee,
            "timer_hm": timer_hm,
            "timer_s": timer_s,
            "in_exit_window": in_exit_window,
            "exit_window_remaining": exit_window_remaining,
            "exit_window_mmss": exit_window_mmss,
            "show_bottom_nav": True,
            "active_tab": "dashboard",
            "active_area": "pwa",
        },
    )


@login_required
def active_session_api(request):
    """JSON endpoint `GET /api/v1/pwa/sessions/active/` for live PWA session sync."""
    session = _find_user_active_session(request.user)
    if not session:
        return JsonResponse({"active": False})

    now = timezone.now()
    fee = session.calculate_fee_breakdown(now)
    return JsonResponse(
        {
            "active": True,
            "session_id": session.id,
            "plate": session.formatted_plate,
            "status": session.status,
            "entry_gate": session.entry_gate,
            "entry_time": timezone.localtime(session.entry_time).strftime("%H:%M"),
            "elapsed_seconds": fee["elapsed_seconds"],
            "duration_min": fee["elapsed_seconds"] // 60,
            "in_grace_period": fee["in_grace_period"],
            "already_paid": str(fee["already_paid"]),
            "amount": str(fee["amount_due"]),
            "in_exit_window": session.has_valid_exit_window(now),
            "exit_window_seconds": session.exit_window_remaining_seconds(now),
        }
    )


@login_required
@require_POST
def demo_simulate_entry_view(request):
    """Quick demo helper to simulate a fresh entry scan at Gate E-01 for the driver's car."""
    vehicle = (
        request.user.vehicles.filter(is_default=True).first()
        or request.user.vehicles.first()
    )
    if not vehicle:
        messages.error(request, "Спочатку додайте держномер авто у вкладці «Мої авто».")
        return redirect("parking:dashboard")

    now = timezone.now()
    # Close any previous open demo session for this user so a fresh 00:00 timer starts cleanly
    ParkingSession.objects.filter(
        Q(user=request.user) | Q(plate_number=vehicle.plate_number),
        status__in=ParkingSession.OPEN_STATUSES,
    ).update(
        status=ParkingSession.Status.CLOSED,
        exit_time=now,
        notes="Завершено при перезапуску демо-заїзду",
    )

    tariff = Tariff.get_active()
    session = ParkingSession.objects.create(
        plate_number=vehicle.plate_number,
        user=request.user,
        vehicle=vehicle,
        tariff=tariff,
        status=ParkingSession.Status.ACTIVE,
        entry_gate="E-01",
        anpr_confidence=Decimal("99.50"),
        entry_time=now,
    )
    GateEvent.objects.create(
        gate_id="E-01",
        direction=GateEvent.Direction.ENTRY,
        event_type=GateEvent.EventType.BARRIER_OPEN,
        plate_number=vehicle.plate_number,
        session=session,
        message="Демо-в’їзд: ANPR 99.5% — шлагбаум відкрито",
        created_at=now,
    )

    pref = NotificationPreference.objects.filter(user=request.user).first()
    if pref is None or (pref.master_enabled and pref.on_session_start):
        messages.info(
            request,
            f"Заїзд {vehicle.formatted_plate} зафіксовано! Перші {tariff.free_minutes} хв безкоштовно.",
        )

    return redirect("parking:dashboard")


@login_required
def vehicles_view(request):
    """Driver garage screen: linked DSTU 4278 plates and DB notification toggles."""
    pref, _ = NotificationPreference.objects.get_or_create(user=request.user)

    if request.method == "POST":
        form = AddVehicleForm(user=request.user, data=request.POST)
        if form.is_valid():
            plate = form.cleaned_data["plate_number"]
            has_any = request.user.vehicles.exists()
            vehicle = Vehicle.objects.create(
                user=request.user,
                plate_number=plate,
                label="",
                is_default=not has_any,
            )
            # Claim any open guest session with this plate
            ParkingSession.objects.filter(
                plate_number=vehicle.plate_number,
                user__isnull=True,
                status__in=ParkingSession.OPEN_STATUSES,
            ).update(user=request.user, vehicle=vehicle)

            messages.success(request, f"Номер {vehicle.formatted_plate} прив’язано!")
            return redirect("parking:vehicles")
    else:
        form = AddVehicleForm(user=request.user)

    vehicles = list(request.user.vehicles.all())
    return render(
        request,
        "parking/vehicles.html",
        {
            "vehicles": vehicles,
            "form": form,
            "pref": pref,
            "show_bottom_nav": True,
            "active_tab": "vehicles",
            "active_area": "pwa",
        },
    )


@login_required
@require_POST
def vehicle_set_default_view(request, vehicle_id: int):
    vehicle = get_object_or_404(Vehicle, id=vehicle_id, user=request.user)
    request.user.vehicles.update(is_default=False)
    vehicle.is_default = True
    vehicle.save(update_fields=["is_default"])
    messages.info(request, f"Номер {vehicle.formatted_plate} обрано основним.")
    return redirect("parking:vehicles")


@login_required
@require_POST
def vehicle_delete_view(request, vehicle_id: int):
    vehicle = get_object_or_404(Vehicle, id=vehicle_id, user=request.user)
    if request.user.vehicles.count() <= 1:
        messages.error(request, "Має залишатися хоча б один прив’язаний номер авто.")
        return redirect("parking:vehicles")

    was_default = vehicle.is_default
    formatted = vehicle.formatted_plate
    vehicle.delete()

    if was_default:
        replacement = request.user.vehicles.first()
        if replacement:
            replacement.is_default = True
            replacement.save(update_fields=["is_default"])

    messages.info(request, f"Номер {formatted} видалено.")
    return redirect("parking:vehicles")


@login_required
@require_POST
def vehicle_toggle_notification_view(request):
    """Toggle notification preferences in DB (matching pwa.html master/child toggle logic)."""
    pref, _ = NotificationPreference.objects.get_or_create(user=request.user)
    allowed_keys = {
        "master_enabled",
        "on_session_start",
        "on_grace_ending",
        "on_exit_window_closing",
    }
    key = (request.POST.get("key") or "").strip()
    if key not in allowed_keys:
        return JsonResponse({"ok": False, "error": "Invalid key"}, status=400)

    new_val = not getattr(pref, key)
    setattr(pref, key, new_val)

    if key == "master_enabled" and not new_val:
        pref.on_session_start = False
        pref.on_grace_ending = False
        pref.on_exit_window_closing = False
    elif key != "master_enabled" and new_val:
        pref.master_enabled = True
    elif key != "master_enabled" and not any(
        [pref.on_session_start, pref.on_grace_ending, pref.on_exit_window_closing]
    ):
        pref.master_enabled = False

    pref.save()

    payload = {
        "ok": True,
        "prefs": {
            "master_enabled": pref.master_enabled,
            "on_session_start": pref.on_session_start,
            "on_grace_ending": pref.on_grace_ending,
            "on_exit_window_closing": pref.on_exit_window_closing,
        },
    }
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(payload)

    messages.info(request, "Налаштування сповіщень оновлено.")
    return redirect("parking:vehicles")



@login_required
@require_POST
def pay_session_view(request, session_id: int):
    """Settle driver's active parking session via mock Payment Hub and open exit window."""
    user_plates = list(request.user.vehicles.values_list("plate_number", flat=True))
    session = get_object_or_404(
        ParkingSession.objects.select_related("tariff"),
        Q(user=request.user) | Q(plate_number__in=user_plates),
        id=session_id,
    )

    if not session.is_open:
        messages.info(request, "Цю паркувальну сесію вже завершено.")
        return redirect("parking:dashboard")

    if session.has_valid_exit_window():
        existing_payment = session.payments.first()
        if existing_payment:
            return redirect("parking:payment_success", receipt_number=existing_payment.receipt_number)
        return redirect("parking:dashboard")

    pay_form = CheckoutPaymentForm(request.POST)
    if not pay_form.is_valid():
        # Re-render dashboard with validation inspector errors open on card form
        tariff = Tariff.get_active()
        driver_name, driver_initials = _driver_display_meta(request.user)
        default_vehicle = (
            request.user.vehicles.filter(is_default=True).first()
            or request.user.vehicles.first()
        )
        now = timezone.now()
        fee = session.calculate_fee_breakdown(now)
        elapsed = fee["elapsed_seconds"]
        return render(
            request,
            "parking/dashboard.html",
            {
                "today_label": _format_uk_today_header(),
                "tariff": tariff,
                "driver_name": driver_name,
                "driver_initials": driver_initials,
                "default_vehicle": default_vehicle,
                "active_session": session,
                "last_payment": session.payments.first(),
                "pay_form": pay_form,
                "fee": fee,
                "timer_hm": f"{elapsed // 3600:02d}:{(elapsed % 3600) // 60:02d}",
                "timer_s": f"{elapsed % 60:02d}",
                "in_exit_window": False,
                "exit_window_remaining": 0,
                "exit_window_mmss": "00:00",
                "show_bottom_nav": True,
                "active_tab": "dashboard",
                "active_area": "pwa",
            },
        )

    payment = settle_session_payment(
        session=session,
        channel=Payment.Channel.PWA,
        method_key=pay_form.cleaned_data["method"],
        card_last4=pay_form.cleaned_data.get("card_last4") or "4243",
    )
    messages.success(request, f"Оплату підтверджено! Квитанція #{payment.receipt_number}")
    return redirect("parking:payment_success", receipt_number=payment.receipt_number)


def payment_success_view(request, receipt_number: str):
    """Payment confirmation & barrier opening timeline screen (works for both PWA and Guest QR)."""
    payment = get_object_or_404(
        Payment.objects.select_related("session", "session__tariff"),
        receipt_number=receipt_number,
    )
    session = payment.session
    is_guest_flow = (
        request.GET.get("flow") == "guest"
        or payment.channel == Payment.Channel.QR_PWA
    )
    end_ref = session.exit_time or payment.created_at
    duration_sec = max(0, int((end_ref - session.entry_time).total_seconds()))

    return render(
        request,
        "parking/payment_success.html",
        {
            "payment": payment,
            "session": session,
            "exit_gate": session.exit_gate or "X-01",
            "duration_text": format_duration_uk(duration_sec),
            "is_guest_flow": is_guest_flow,
            "show_bottom_nav": False,
            "active_area": "guest" if is_guest_flow else "pwa",
        },
    )


def receipt_pdf_view(request, receipt_number: str):
    """Generate and stream downloadable PDF parking receipt."""
    payment = get_object_or_404(
        Payment.objects.select_related("session", "session__tariff"),
        receipt_number=receipt_number,
    )
    pdf_bytes = build_receipt_pdf_bytes(payment)
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="receipt-{payment.receipt_number}.pdf"'
    return response


UK_MONTHS_FULL = (
    "",
    "СІЧЕНЬ",
    "ЛЮТИЙ",
    "БЕРЕЗЕНЬ",
    "КВІТЕНЬ",
    "ТРАВЕНЬ",
    "ЧЕРВЕНЬ",
    "ЛИПЕНЬ",
    "СЕРПЕНЬ",
    "ВЕРЕСЕНЬ",
    "ЖОВТЕНЬ",
    "ЛИСТОПАД",
    "ГРУДЕНЬ",
)

UK_MONTHS_GENITIVE = (
    "",
    "СІЧЕНЬ",
    "ЛЮТИЙ",
    "БЕРЕЗЕНЬ",
    "КВІТЕНЬ",
    "ТРАВЕНЬ",
    "ЧЕРВЕНЬ",
    "ЛИПЕНЬ",
    "СЕРПЕНЬ",
    "ВЕРЕСЕНЬ",
    "ЖОВТЕНЬ",
    "ЛИСТОПАД",
    "ГРУДЕНЬ",
)


@login_required
def history_view(request):
    """Driver parking history screen with monthly spend summary, filters, and receipt modal."""
    allowed_filters = {"all", "paid", "grace"}
    current_filter = request.GET.get("filter", "all").strip().lower()
    if current_filter not in allowed_filters:
        current_filter = "all"

    user_plates = list(request.user.vehicles.values_list("plate_number", flat=True))
    base_qs = (
        ParkingSession.objects.select_related("tariff")
        .prefetch_related("payments")
        .filter(
            Q(user=request.user) | Q(plate_number__in=user_plates),
            status__in=[
                ParkingSession.Status.PAID,
                ParkingSession.Status.CLOSED,
                ParkingSession.Status.MANUAL_CLOSED,
            ],
        )
        .order_by("-entry_time")
    )

    # Monthly spend summary for current calendar month
    now_local = timezone.localtime()
    month_total_spent = Decimal("0.00")
    month_session_count = 0
    month_total_sec = 0

    all_sessions = list(base_qs)
    for sess in all_sessions:
        ref_dt = timezone.localtime(sess.exit_time or sess.paid_at or sess.entry_time)
        if ref_dt.year == now_local.year and ref_dt.month == now_local.month:
            month_total_spent += sess.amount_paid
            month_session_count += 1
            month_total_sec += sess.elapsed_seconds()

    # Apply filter and group by month
    grouped_dict: dict[str, list[dict]] = {}
    for sess in all_sessions:
        is_grace = sess.is_grace_exit or sess.amount_paid == Decimal("0.00")
        if current_filter == "paid" and is_grace:
            continue
        if current_filter == "grace" and not is_grace:
            continue

        payment = sess.payments.first()
        entry_loc = timezone.localtime(sess.entry_time)
        end_dt = sess.exit_time or sess.paid_at or timezone.now()
        end_loc = timezone.localtime(end_dt)

        month_key = f"{UK_MONTHS_FULL[end_loc.month]} {end_loc.year}"
        dur_sec = max(0, int((end_dt - sess.entry_time).total_seconds()))

        item = {
            "session_id": sess.id,
            "day": f"{end_loc.day:02d}",
            "weekday": UK_WEEKDAYS[end_loc.weekday()],
            "place": sess.location_name,
            "plate": sess.formatted_plate,
            "duration": format_duration_uk(dur_sec),
            "amount": f"{sess.amount_paid:.2f}",
            "gross": f"{sess.gross_amount:.2f}",
            "discount": f"{sess.discount_amount:.2f}",
            "is_grace": is_grace,
            "receipt_number": payment.receipt_number if payment else "",
            "method": payment.provider_label if payment else ("Пільговий період" if is_grace else "Закрито"),
            "date_full": f"{entry_loc.strftime('%d.%m.%Y, %H:%M')} – {end_loc.strftime('%H:%M')}",
        }
        grouped_dict.setdefault(month_key, []).append(item)

    grouped_months = [
        {"month_title": title, "items": items}
        for title, items in grouped_dict.items()
    ]

    return render(
        request,
        "parking/history.html",
        {
            "current_filter": current_filter,
            "current_month_title": UK_MONTHS_GENITIVE[now_local.month],
            "month_total_spent": f"{month_total_spent:.2f}",
            "month_session_count": month_session_count,
            "month_total_duration": format_duration_uk(month_total_sec),
            "grouped_months": grouped_months,
            "show_bottom_nav": True,
            "active_tab": "history",
            "active_area": "pwa",
        },
    )



def _inspect_qr_token(token_str: str):
    """Return (qr_token, error_title, error_detail, existing_payment)."""
    qr_token = (
        QRToken.objects.select_related("session", "session__tariff")
        .filter(token=token_str)
        .first()
    )
    if qr_token is None:
        return (
            None,
            "QR-код не знайдено",
            f"Одноразовий код «{token_str}» не існує в системі або посилання пошкоджене.",
            None,
        )

    session = qr_token.session
    existing_payment = session.payments.first()

    if qr_token.used_at is not None or session.status in (
        ParkingSession.Status.PAID,
        ParkingSession.Status.CLOSED,
        ParkingSession.Status.MANUAL_CLOSED,
    ):
        return (
            qr_token,
            "QR-код вже використано",
            "Оплату за цією паркувальною сесією вже підтверджено. Повторне списання заблоковано.",
            existing_payment,
        )

    if qr_token.is_invalidated:
        return (
            qr_token,
            "QR-код анульовано",
            "Для цієї сесії було згенеровано новіший одноразовий QR-код на виїзній стійці.",
            existing_payment,
        )

    if timezone.now() >= qr_token.expires_at:
        return (
            qr_token,
            "Термін дії QR-коду вийшов",
            "Час життя одноразового токена (TTL 5 хв) закінчився. Відскануйте свіжий QR-код на стійці.",
            existing_payment,
        )

    return (qr_token, "", "", existing_payment)


def guest_qr_checkout_view(request, token: str):
    """Public guest payment screen opened by scanning one-time QR on exit gate (/q/<token>/)."""
    qr_token, err_title, err_detail, existing_payment = _inspect_qr_token(token)

    if err_title:
        return render(
            request,
            "parking/guest_checkout.html",
            {
                "qr_token": qr_token,
                "token_error": True,
                "token_error_title": err_title,
                "token_error_detail": err_detail,
                "existing_payment": existing_payment,
                "show_bottom_nav": False,
                "active_area": "guest",
            },
        )

    session = qr_token.session
    now = timezone.now()
    fee = session.calculate_fee_breakdown(now)
    rem_sec = qr_token.remaining_seconds()

    return render(
        request,
        "parking/guest_checkout.html",
        {
            "qr_token": qr_token,
            "session": session,
            "fee": fee,
            "now_time_str": timezone.localtime(now).strftime("%H:%M"),
            "duration_text": format_duration_uk(fee["elapsed_seconds"]),
            "qr_remaining_seconds": rem_sec,
            "qr_remaining_mmss": f"{rem_sec // 60:02d}:{rem_sec % 60:02d}",
            "pay_form": CheckoutPaymentForm(),
            "show_card_form": False,
            "show_bottom_nav": False,
            "active_area": "guest",
        },
    )


@require_POST
def guest_qr_pay_view(request, token: str):
    """Process one-time QR guest payment without registration and consume token."""
    qr_token, err_title, err_detail, _ = _inspect_qr_token(token)
    if err_title:
        messages.error(request, err_title)
        return redirect("parking:guest_qr_checkout", token=token)

    pay_form = CheckoutPaymentForm(request.POST)
    session = qr_token.session

    if not pay_form.is_valid():
        now = timezone.now()
        fee = session.calculate_fee_breakdown(now)
        rem_sec = qr_token.remaining_seconds()
        return render(
            request,
            "parking/guest_checkout.html",
            {
                "qr_token": qr_token,
                "session": session,
                "fee": fee,
                "now_time_str": timezone.localtime(now).strftime("%H:%M"),
                "duration_text": format_duration_uk(fee["elapsed_seconds"]),
                "qr_remaining_seconds": rem_sec,
                "qr_remaining_mmss": f"{rem_sec // 60:02d}:{rem_sec % 60:02d}",
                "pay_form": pay_form,
                "show_card_form": True,
                "show_bottom_nav": False,
                "active_area": "guest",
            },
        )

    payment = settle_session_payment(
        session=session,
        channel=Payment.Channel.QR_PWA,
        method_key=pay_form.cleaned_data["method"],
        card_last4=pay_form.cleaned_data.get("card_last4") or "4243",
        qr_token=qr_token,
    )
    messages.success(request, f"Оплачено! Шлагбаум {qr_token.gate_id} відкривається.")
    return redirect(f"/receipts/{payment.receipt_number}/success/?flow=guest")


def api_qr_session_view(request, token: str):
    """REST endpoint `GET /api/v1/qr/<token>/` returning one-time session QR status."""
    qr_token, err_title, err_detail, _ = _inspect_qr_token(token)
    if err_title:
        return JsonResponse(
            {"valid": False, "error": err_title, "detail": err_detail},
            status=410 if qr_token else 404,
        )

    session = qr_token.session
    fee = session.calculate_fee_breakdown()
    return JsonResponse(
        {
            "valid": True,
            "token": qr_token.token,
            "session_id": session.id,
            "gate_id": qr_token.gate_id,
            "plate": session.formatted_plate,
            "duration_min": fee["elapsed_seconds"] // 60,
            "amount": str(fee["amount_due"]),
            "remaining_seconds": qr_token.remaining_seconds(),
        }
    )


@require_POST
def demo_refresh_guest_qr_view(request):
    """Demo helper: re-issue a fresh `/q/demo9f3a/` guest session for defense presentations."""
    tariff = Tariff.get_active()
    now = timezone.now()

    ParkingSession.objects.filter(
        plate_number="AA0512KP",
        status__in=ParkingSession.OPEN_STATUSES,
    ).update(status=ParkingSession.Status.CLOSED, exit_time=now)

    guest_session = ParkingSession.objects.create(
        plate_number="AA0512KP",
        user=None,
        vehicle=None,
        tariff=tariff,
        status=ParkingSession.Status.PAYMENT_REQUIRED,
        entry_gate="E-01",
        exit_gate="X-01",
        anpr_confidence=Decimal("98.90"),
        entry_time=now - timedelta(hours=2, minutes=18),
    )
    fee = guest_session.calculate_fee_breakdown(now)
    QRToken.objects.update_or_create(
        token="demo9f3a",
        defaults={
            "session": guest_session,
            "gate_id": "X-01",
            "amount_snapshot": fee["amount_due"],
            "expires_at": now + timedelta(seconds=tariff.qr_ttl_seconds),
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
        message=f"Згенеровано новий одноразовий QR /q/demo9f3a (₴{fee['amount_due']})",
        created_at=now,
    )
    messages.info(request, "Свіжий одноразовий QR-код (/q/demo9f3a/) готовий до оплати.")
    return redirect("parking:guest_qr_checkout", token="demo9f3a")



def _build_simulator_context(
    request,
    entry_form=None,
    entry_result=None,
    exit_session=None,
    exit_plate_value="",
):
    tariff = Tariff.get_active()
    open_sessions = list(
        ParkingSession.objects.select_related("tariff", "user")
        .filter(status__in=ParkingSession.OPEN_STATUSES)
        .order_by("-entry_time")
    )
    recent_events = list(GateEvent.objects.all()[:8])

    exit_mode = "idle"
    exit_open_reason = ""
    exit_fee = None
    exit_duration_text = ""
    exit_qr = None
    exit_qr_svg = ""

    if exit_session is not None:
        now = timezone.now()
        exit_fee = exit_session.calculate_fee_breakdown(now)
        exit_duration_text = format_duration_uk(exit_fee["elapsed_seconds"])

        if exit_session.status == ParkingSession.Status.CLOSED:
            exit_mode = "open"
            exit_open_reason = (
                "Пільговий виїзд (₴0.00) — сесію закрито"
                if exit_session.is_grace_exit
                else "Оплачено — проїзд підтверджено (CLOSED)"
            )
        elif exit_session.has_valid_exit_window(now):
            exit_mode = "open"
            last_pay = exit_session.payments.first()
            method_txt = f" ({last_pay.provider_label})" if last_pay else ""
            exit_open_reason = f"Сесію оплачено{method_txt} — шлагбаум X-01 відкрито!"
        elif exit_fee["in_grace_period"] or exit_fee["amount_due"] == Decimal("0.00"):
            exit_mode = "open"
            exit_open_reason = f"Пільговий період ({tariff.free_minutes} хв) — вільний виїзд!"
        else:
            exit_mode = "payment_required"
            exit_qr = (
                exit_session.qr_tokens.filter(
                    used_at__isnull=True,
                    is_invalidated=False,
                    expires_at__gt=now,
                )
                .order_by("-created_at")
                .first()
            )
            if exit_qr is None:
                exit_qr = QRToken.issue_for_session(
                    exit_session, exit_fee["amount_due"], gate_id="X-01"
                )
            qr_url = request.build_absolute_uri(f"/q/{exit_qr.token}/")
            exit_qr_svg = generate_qr_svg_data_uri(qr_url)

    return {
        "tariff": tariff,
        "entry_form": entry_form or GateScanForm(),
        "entry_result": entry_result,
        "exit_session": exit_session,
        "exit_mode": exit_mode,
        "exit_open_reason": exit_open_reason,
        "exit_fee": exit_fee,
        "exit_duration_text": exit_duration_text,
        "exit_qr": exit_qr,
        "exit_qr_svg": exit_qr_svg,
        "exit_plate_value": exit_plate_value,
        "open_sessions": open_sessions,
        "recent_events": recent_events,
        "show_bottom_nav": False,
        "active_area": "simulator",
    }


def simulator_view(request):
    """Interactive ESP32 Entry/Exit gate + POS terminal simulator (/simulator/)."""
    entry_result = None
    exit_session = None

    entry_id = request.GET.get("entry_session")
    if entry_id and entry_id.isdigit():
        entry_result = ParkingSession.objects.select_related("user", "tariff").filter(
            id=int(entry_id)
        ).first()

    exit_id = request.GET.get("exit_session")
    if exit_id and exit_id.isdigit():
        exit_session = ParkingSession.objects.select_related("user", "tariff").filter(
            id=int(exit_id)
        ).first()

    ctx = _build_simulator_context(
        request, entry_result=entry_result, exit_session=exit_session
    )
    return render(request, "parking/simulator.html", ctx)


@require_POST
def simulator_entry_view(request):
    """Simulate ANPR scan at Entry Gate E-01 (validates DSTU plate, opens barrier)."""
    form = GateScanForm(request.POST)
    if not form.is_valid():
        ctx = _build_simulator_context(request, entry_form=form)
        return render(request, "parking/simulator.html", ctx)

    plate = form.cleaned_data["plate_number"]
    backdate_min = form.cleaned_data["backdate_int"]
    now = timezone.now()

    existing = ParkingSession.objects.filter(
        plate_number=plate, status__in=ParkingSession.OPEN_STATUSES
    ).first()
    if existing:
        messages.warning(
            request,
            f"Авто {existing.formatted_plate} вже має відкриту сесію #{existing.id} на паркінгу.",
        )
        return redirect(f"/simulator/?entry_session={existing.id}")

    vehicle = Vehicle.objects.select_related("user").filter(plate_number=plate).first()
    tariff = Tariff.get_active()
    entry_dt = now - timedelta(minutes=backdate_min)

    session = ParkingSession.objects.create(
        plate_number=plate,
        user=vehicle.user if vehicle else None,
        vehicle=vehicle,
        tariff=tariff,
        status=ParkingSession.Status.ACTIVE,
        entry_gate="E-01",
        anpr_confidence=Decimal("99.40"),
        entry_time=entry_dt,
    )
    GateEvent.objects.create(
        gate_id="E-01",
        direction=GateEvent.Direction.ENTRY,
        event_type=GateEvent.EventType.BARRIER_OPEN,
        plate_number=plate,
        session=session,
        message=f"ANPR 99.4% — в’їзд дозволено (сесія #{session.id})",
        created_at=now,
    )
    messages.success(request, f"Ворота E-01: шлагбаум відкрито для {session.formatted_plate}!")
    return redirect(f"/simulator/?entry_session={session.id}")


@require_POST
def simulator_exit_view(request):
    """Simulate ANPR scan at Exit Gate X-01 (OPEN if grace/paid, else issue one-time QR)."""
    raw_plate = request.POST.get("plate_number") or ""
    norm = normalize_plate(raw_plate)
    if len(norm) < 4:
        messages.error(request, "Введіть коректний номер авто для виїзної стійки X-01.")
        return redirect("parking:simulator")

    session = (
        ParkingSession.objects.select_related("tariff", "user")
        .filter(plate_number=norm, status__in=ParkingSession.OPEN_STATUSES)
        .order_by("-entry_time")
        .first()
    )
    if not session:
        messages.error(request, f"Відкритої паркувальної сесії для номера {norm} не знайдено.")
        return redirect("parking:simulator")

    now = timezone.now()
    fee = session.calculate_fee_breakdown(now)
    session.exit_gate = "X-01"

    if session.has_valid_exit_window(now):
        session.save(update_fields=["exit_gate", "updated_at"])
        GateEvent.objects.create(
            gate_id="X-01",
            direction=GateEvent.Direction.EXIT,
            event_type=GateEvent.EventType.BARRIER_OPEN,
            plate_number=session.plate_number,
            session=session,
            message="Попередньо оплачено у PWA — автоматичне відкриття X-01",
            created_at=now,
        )
        messages.success(request, f"Ворота X-01: {session.formatted_plate} вже оплачено — OPEN!")
    elif fee["in_grace_period"] or fee["amount_due"] == Decimal("0.00"):
        settle_session_payment(
            session=session,
            channel=Payment.Channel.GRACE,
            method_key="grace",
            close_session=True,
        )
        messages.success(request, f"Ворота X-01: пільговий період для {session.formatted_plate} — OPEN!")
    else:
        session.status = ParkingSession.Status.PAYMENT_REQUIRED
        session.save(update_fields=["status", "exit_gate", "updated_at"])
        qr = QRToken.issue_for_session(session, fee["amount_due"], gate_id="X-01")
        GateEvent.objects.create(
            gate_id="X-01",
            direction=GateEvent.Direction.EXIT,
            event_type=GateEvent.EventType.PAYMENT_PROMPT,
            plate_number=session.plate_number,
            session=session,
            message=f"Потрібна оплата ₴{fee['amount_due']} (QR /q/{qr.token} або POS)",
            created_at=now,
        )
        messages.info(
            request,
            f"Ворота X-01: до сплати ₴{fee['amount_due']}. Згенеровано одноразовий QR /q/{qr.token}.",
        )

    return redirect(f"/simulator/?exit_session={session.id}")


@require_POST
def simulator_pos_pay_view(request, session_id: int):
    """Simulate contactless card / NFC tap on the Exit Gate POS terminal."""
    session = get_object_or_404(ParkingSession.objects.select_related("tariff"), id=session_id)
    if session.is_open and not session.has_valid_exit_window():
        payment = settle_session_payment(
            session=session,
            channel=Payment.Channel.POS,
            method_key="pos",
            close_session=False,
        )
        messages.success(
            request,
            f"POS NFC: оплачено ₴{payment.amount} (#{payment.receipt_number}) — шлагбаум X-01 OPEN!",
        )
    return redirect(f"/simulator/?exit_session={session.id}")


@require_POST
def simulator_passed_view(request, session_id: int):
    """Simulate IR photocell vehicle pass (CLOSED) or entry rollback (CANCELLED)."""
    session = get_object_or_404(ParkingSession, id=session_id)
    action = request.POST.get("action")
    now = timezone.now()

    if action == "cancel_entry" and session.is_open:
        session.status = ParkingSession.Status.CANCELLED
        session.exit_time = now
        session.notes = "Авто здало назад на в’їзді (фотоелемент не спрацював)"
        session.save(update_fields=["status", "exit_time", "notes", "updated_at"])
        GateEvent.objects.create(
            gate_id=session.entry_gate,
            direction=GateEvent.Direction.ENTRY,
            event_type=GateEvent.EventType.CANCELLED,
            plate_number=session.plate_number,
            session=session,
            message="Авто здало назад — сесію скасовано (CANCELLED)",
            created_at=now,
        )
        messages.info(request, f"Сесію #{session.id} скасовано (авто не заїхало).")
        return redirect("parking:simulator")

    if action == "confirm_exit" and session.status != ParkingSession.Status.CLOSED:
        session.status = ParkingSession.Status.CLOSED
        session.exit_time = now
        session.exit_gate = session.exit_gate or "X-01"
        session.save(update_fields=["status", "exit_time", "exit_gate", "updated_at"])
        GateEvent.objects.create(
            gate_id=session.exit_gate,
            direction=GateEvent.Direction.EXIT,
            event_type=GateEvent.EventType.VEHICLE_PASSED,
            plate_number=session.plate_number,
            session=session,
            message="ІЧ-фотоелемент підтвердив виїзд — сесію CLOSED",
            created_at=now,
        )
        messages.success(request, f"Авто {session.formatted_plate} виїхало (CLOSED).")
        return redirect(f"/simulator/?exit_session={session.id}")

    return redirect("parking:simulator")


def api_exit_gate_status_view(request, session_id: int):
    """Polling endpoint for simulated Exit Gate X-01 TFT screen (detects QR/PWA payment)."""
    session = get_object_or_404(ParkingSession.objects.select_related("tariff"), id=session_id)
    now = timezone.now()
    can_open = (
        session.status == ParkingSession.Status.CLOSED
        or session.has_valid_exit_window(now)
    )
    return JsonResponse(
        {
            "session_id": session.id,
            "status": session.status,
            "action": "OPEN" if can_open else "SHOW_PAYMENT",
        }
    )



def _build_dispatcher_context(request, tariff_form=None):
    tariff = Tariff.get_active()
    now_local = timezone.localtime()
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)

    kpi_active_count = ParkingSession.objects.filter(
        status__in=ParkingSession.OPEN_STATUSES
    ).count()
    kpi_today_sessions = ParkingSession.objects.filter(
        entry_time__gte=today_start
    ).count()
    today_rev = (
        Payment.objects.filter(
            status=Payment.Status.SUCCESS, created_at__gte=today_start
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )

    status_filter = (request.GET.get("status") or "all").strip().lower()
    if status_filter not in {"all", "open", "paid", "closed"}:
        status_filter = "all"

    search_query = (request.GET.get("q") or "").strip()
    qs = ParkingSession.objects.select_related("tariff", "user").prefetch_related("payments")

    if status_filter == "open":
        qs = qs.filter(status__in=ParkingSession.OPEN_STATUSES)
    elif status_filter == "paid":
        qs = qs.filter(status=ParkingSession.Status.PAID)
    elif status_filter == "closed":
        qs = qs.filter(
            status__in=[
                ParkingSession.Status.CLOSED,
                ParkingSession.Status.MANUAL_CLOSED,
                ParkingSession.Status.CANCELLED,
            ]
        )

    if search_query:
        norm_q = normalize_plate(search_query)
        qs = qs.filter(plate_number__icontains=norm_q or search_query)

    badge_map = {
        ParkingSession.Status.ENTERING: "st-active",
        ParkingSession.Status.ACTIVE: "st-active",
        ParkingSession.Status.PAYMENT_REQUIRED: "st-pay",
        ParkingSession.Status.PAID: "st-paid",
        ParkingSession.Status.CLOSED: "st-closed",
        ParkingSession.Status.MANUAL_CLOSED: "st-closed",
        ParkingSession.Status.CANCELLED: "st-cancel",
    }

    session_rows = []
    for sess in qs[:40]:
        pay = sess.payments.first()
        if sess.is_open and not sess.has_valid_exit_window():
            fee = sess.calculate_fee_breakdown()
            display_amt = f"{fee['amount_due']:.2f}"
        else:
            display_amt = f"{sess.amount_paid:.2f}"

        channel_lbl = pay.channel if pay else ("GRACE" if sess.is_grace_exit else "—")
        session_rows.append(
            {
                "session": sess,
                "payment": pay,
                "badge_class": badge_map.get(sess.status, "st-closed"),
                "duration": format_duration_uk(sess.elapsed_seconds()),
                "display_amount": display_amt,
                "channel_label": channel_lbl,
            }
        )

    if tariff_form is None:
        tariff_form = TariffSettingsForm(
            initial={
                "hourly_rate": int(tariff.hourly_rate),
                "free_minutes": tariff.free_minutes,
                "exit_window_minutes": tariff.exit_window_minutes,
                "daily_max": int(tariff.daily_max or 300),
                "qr_ttl_seconds": tariff.qr_ttl_seconds,
            }
        )

    return {
        "tariff": tariff,
        "tariff_form": tariff_form,
        "kpi_active_count": kpi_active_count,
        "kpi_today_revenue": f"{today_rev:.2f}",
        "kpi_today_sessions": kpi_today_sessions,
        "status_filter": status_filter,
        "search_query": search_query,
        "session_rows": session_rows,
        "recent_events": list(GateEvent.objects.all()[:15]),
        "show_bottom_nav": False,
        "active_area": "dispatcher",
    }


def dispatcher_view(request):
    """Custom Dispatcher Dashboard (/dispatcher/) for monitoring, tariffs, and manual overrides."""
    ctx = _build_dispatcher_context(request)
    return render(request, "parking/dispatcher.html", ctx)


@require_POST
def dispatcher_tariff_view(request):
    """Update active parking tariff parameters with strict numeric range validation."""
    form = TariffSettingsForm(request.POST)
    if not form.is_valid():
        ctx = _build_dispatcher_context(request, tariff_form=form)
        return render(request, "parking/dispatcher.html", ctx)

    tariff = Tariff.get_active()
    tariff.hourly_rate = form.cleaned_data["hourly_rate_val"]
    tariff.free_minutes = form.cleaned_data["free_minutes_val"]
    tariff.exit_window_minutes = form.cleaned_data["exit_window_minutes_val"]
    tariff.daily_max = form.cleaned_data["daily_max_val"]
    tariff.qr_ttl_seconds = form.cleaned_data["qr_ttl_seconds_val"]
    tariff.save()

    messages.success(
        request,
        f"Тариф оновлено: ₴{tariff.hourly_rate}/год · {tariff.free_minutes} хв безкоштовно.",
    )
    return redirect("parking:dispatcher")


@require_POST
def dispatcher_manual_gate_view(request):
    """Emergency manual barrier open command logged to GateEvent."""
    gate_id = (request.POST.get("gate_id") or "E-01").strip().upper()
    if gate_id not in ("E-01", "X-01"):
        gate_id = "E-01"
    direction = (
        GateEvent.Direction.ENTRY if gate_id == "E-01" else GateEvent.Direction.EXIT
    )
    GateEvent.objects.create(
        gate_id=gate_id,
        direction=direction,
        event_type=GateEvent.EventType.MANUAL_OPEN,
        plate_number="",
        message=f"Аварійне ручне відкриття стійки {gate_id} диспетчером",
    )
    messages.success(request, f"Команду ручного відкриття надіслано на стійку {gate_id}!")
    return redirect("parking:dispatcher")


@require_POST
def dispatcher_close_session_view(request, session_id: int):
    """Manually close an open session from the Dispatcher Dashboard."""
    session = get_object_or_404(ParkingSession, id=session_id)
    now = timezone.now()
    if session.is_open:
        session.status = ParkingSession.Status.MANUAL_CLOSED
        session.exit_time = now
        session.exit_gate = session.exit_gate or "X-01"
        session.notes = "Закрито вручну диспетчером"
        session.save(update_fields=["status", "exit_time", "exit_gate", "notes", "updated_at"])

        QRToken.objects.filter(session=session, is_invalidated=False).update(
            is_invalidated=True, used_at=now
        )
        GateEvent.objects.create(
            gate_id=session.exit_gate,
            direction=GateEvent.Direction.EXIT,
            event_type=GateEvent.EventType.MANUAL_OPEN,
            plate_number=session.plate_number,
            session=session,
            message=f"Сесію #{session.id} закрито вручну диспетчером (MANUAL_CLOSED)",
            created_at=now,
        )
        messages.info(request, f"Сесію #{session.id} ({session.formatted_plate}) закрито вручну.")
    return redirect("parking:dispatcher")
