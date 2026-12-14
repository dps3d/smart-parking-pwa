"""Helper utilities for license plate normalization, formatting, and receipt IDs."""
import re
import secrets
from django.utils import timezone

# Official Cyrillic -> Latin lookalike mapping for Ukrainian license plates (DSTU 4278)
CYRILLIC_TO_LATIN = str.maketrans(
    {
        "А": "A",
        "В": "B",
        "Е": "E",
        "І": "I",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "У": "Y",
        "Х": "X",
        "Д": "D",  # For Diia online registration series (DI, PD, ED, DC)
    }
)


def transliterate_plate_raw(raw_plate: str) -> str:
    """Uppercase and transliterate allowed Cyrillic lookalikes without stripping invalid chars."""
    if not raw_plate:
        return ""
    return raw_plate.strip().upper().translate(CYRILLIC_TO_LATIN)


def normalize_plate(raw_plate: str) -> str:
    """
    Normalize a license plate to uppercase alphanumeric Latin characters.
    Example: 'вс 1234 аа' -> 'BC1234AA'.
    """
    if not raw_plate:
        return ""
    cleaned = transliterate_plate_raw(raw_plate)
    return re.sub(r"[^A-Z0-9]", "", cleaned)[:16]


def format_plate(plate: str) -> str:
    """
    Format a normalized plate for human-friendly Ukrainian badge display.
    Example: 'BC1234AA' -> 'BC 1234 AA'.
    """
    norm = normalize_plate(plate)
    if len(norm) == 8 and norm[:2].isalpha() and norm[2:6].isdigit() and norm[6:].isalpha():
        return f"{norm[:2]} {norm[2:6]} {norm[6:]}"
    return norm


def format_duration_uk(total_seconds: int) -> str:
    """Format duration in seconds into concise Ukrainian text like '1 год 42 хв'."""
    total_seconds = max(0, int(total_seconds))
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours} год {minutes:02d} хв"
    return f"{minutes} хв"


def generate_receipt_number(dt=None) -> str:
    """Generate a unique human-readable receipt code like 'RX-2612-4F9A'."""
    dt = dt or timezone.localtime()
    yymm = dt.strftime("%y%m")
    suffix = secrets.token_hex(2).upper()
    return f"RX-{yymm}-{suffix}"



def generate_qr_svg_data_uri(content: str) -> str:
    """Generate a crisp scannable SVG QR code as a base64 data URI."""
    import base64
    from io import BytesIO
    import qrcode
    import qrcode.image.svg

    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(content)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = BytesIO()
    img.save(buf)
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"
