"""Template context processors for static asset cache-busting, branding, and dev validation inspector."""
import json
from pathlib import Path
from django.conf import settings

from .validators import GLOBAL_VALIDATION_CATALOG, UA_REGION_CODES


def pwa_assets(request):
    static_dir = Path(settings.BASE_DIR) / "static"
    tracked = [
        static_dir / "css" / "app.css",
        static_dir / "js" / "app.js",
        static_dir / "js" / "validation_inspector.js",
    ]
    mtimes = []
    for p in tracked:
        try:
            mtimes.append(int(p.stat().st_mtime))
        except OSError:
            pass
    version = max(mtimes) if mtimes else 4

    inspector_on = getattr(settings, "VALIDATION_INSPECTOR_ENABLED", False)
    return {
        "asset_version": version,
        "parking_brand": settings.PARKING_BRAND_NAME,
        "parking_location": settings.PARKING_LOCATION_NAME,
        "validation_inspector_enabled": inspector_on,
        "global_validation_catalog": GLOBAL_VALIDATION_CATALOG if inspector_on else [],
        "ua_region_codes_json": (
            json.dumps(UA_REGION_CODES, ensure_ascii=False) if inspector_on else "{}"
        ),
    }
