"""Template context processors for static asset cache-busting and app branding."""
from pathlib import Path
from django.conf import settings


def pwa_assets(request):
    css_path = Path(settings.BASE_DIR) / "static" / "css" / "app.css"
    js_path = Path(settings.BASE_DIR) / "static" / "js" / "app.js"
    try:
        version = max(int(css_path.stat().st_mtime), int(js_path.stat().st_mtime))
    except OSError:
        version = 3
    return {
        "asset_version": version,
        "parking_brand": settings.PARKING_BRAND_NAME,
        "parking_location": settings.PARKING_LOCATION_NAME,
    }
