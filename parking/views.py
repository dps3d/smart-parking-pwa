from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.templatetags.static import static

from .models import Tariff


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


def dashboard_view(request):
    """Initial PWA shell landing (upgraded to live session dashboard in Step 5)."""
    tariff = Tariff.get_active()
    return render(
        request,
        "parking/shell_preview.html",
        {
            "tariff": tariff,
            "show_bottom_nav": True,
            "active_tab": "dashboard",
            "active_area": "pwa",
        },
    )
