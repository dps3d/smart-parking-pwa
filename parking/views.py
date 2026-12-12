from django.conf import settings
from django.http import JsonResponse


def healthcheck(request):
    """Lightweight health endpoint for verifying server status."""
    return JsonResponse(
        {
            "status": "ok",
            "app": settings.PARKING_BRAND_NAME,
            "location": settings.PARKING_LOCATION_NAME,
        }
    )
