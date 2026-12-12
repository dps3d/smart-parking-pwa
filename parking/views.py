from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.core.management import call_command
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import DriverLoginForm, DriverRegistrationForm
from .models import NotificationPreference, ParkingSession, Tariff, Vehicle

User = get_user_model()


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
    """Driver registration with optional immediate license plate binding."""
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
                first_name=form.cleaned_data["first_name"].strip(),
            )
            NotificationPreference.objects.get_or_create(user=user)

            plate = form.cleaned_data.get("plate_number")
            if plate:
                label = (form.cleaned_data.get("vehicle_label") or "").strip() or "Моє авто"
                vehicle = Vehicle.objects.create(
                    user=user,
                    plate_number=plate,
                    label=label,
                    is_default=True,
                )
                # Automatically bind any open guest session matching this plate
                ParkingSession.objects.filter(
                    plate_number=vehicle.plate_number,
                    user__isnull=True,
                    status__in=ParkingSession.OPEN_STATUSES,
                ).update(user=user, vehicle=vehicle)

            login(request, user)
            messages.success(request, "Акаунт створено! Ласкаво просимо до Bosco Parking.")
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
    """Driver PWA home (upgraded to full live session dashboard in Step 5)."""
    tariff = Tariff.get_active()
    driver_name, driver_initials = _driver_display_meta(request.user)
    default_vehicle = request.user.vehicles.filter(is_default=True).first() or request.user.vehicles.first()
    primary_plate = default_vehicle.formatted_plate if default_vehicle else "BC 1234 AA"

    return render(
        request,
        "parking/shell_preview.html",
        {
            "tariff": tariff,
            "driver_name": driver_name,
            "driver_initials": driver_initials,
            "primary_plate": primary_plate,
            "show_bottom_nav": True,
            "active_tab": "dashboard",
            "active_area": "pwa",
        },
    )
