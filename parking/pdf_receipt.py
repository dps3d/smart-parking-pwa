"""
Generate clean downloadable Ukrainian PDF parking receipts using fpdf2.
"""
from pathlib import Path
from django.utils import timezone
from fpdf import FPDF

from .models import Payment
from .utils import format_duration_uk


FONT_CANDIDATES_REGULAR = (
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf",
    "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)

FONT_CANDIDATES_BOLD = (
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def _find_font_path(candidates: tuple[str, ...]) -> str | None:
    for path in candidates:
        if Path(path).is_file():
            return path
    return None


def build_receipt_pdf_bytes(payment: Payment) -> bytes:
    """Render an A5 electronic parking receipt PDF and return raw bytes."""
    session = payment.session
    pdf = FPDF(orientation="P", unit="mm", format=(148, 210))
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    reg_font = _find_font_path(FONT_CANDIDATES_REGULAR)
    bold_font = _find_font_path(FONT_CANDIDATES_BOLD) or reg_font

    if reg_font:
        pdf.add_font("SansUA", style="", fname=reg_font)
        pdf.add_font("SansUA", style="B", fname=bold_font)
        font_family = "SansUA"
        currency = "₴"
    else:
        font_family = "Helvetica"
        currency = "UAH "

    # Dark header band (#0B101B)
    pdf.set_fill_color(11, 16, 27)
    pdf.rect(10, 10, 128, 26, style="F")

    pdf.set_xy(16, 15)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(font_family, "B", 13)
    pdf.cell(0, 6, "BOSCO LVIV PARKING", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(16)
    pdf.set_text_color(148, 163, 184)
    pdf.set_font(font_family, "", 8.5)
    pdf.cell(
        0,
        5,
        f"Електронна квитанція #{payment.receipt_number}",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.ln(10)
    pdf.set_text_color(15, 23, 42)

    entry_local = timezone.localtime(session.entry_time)
    end_ref = session.exit_time or payment.created_at
    end_local = timezone.localtime(end_ref)
    duration_sec = max(0, int((end_ref - session.entry_time).total_seconds()))
    duration_str = format_duration_uk(duration_sec)

    rows = [
        ("Локація", session.location_name),
        ("Держномер авто", session.formatted_plate),
        ("В’їзна стійка", f"Ворота {session.entry_gate}"),
        ("Час в’їзду", entry_local.strftime("%d.%m.%Y %H:%M:%S")),
        ("Час розрахунку", end_local.strftime("%d.%m.%Y %H:%M:%S")),
        ("Тривалість стоянки", duration_str),
        (
            "Тариф",
            f"{currency}{session.tariff.hourly_rate}/год ({session.tariff.free_minutes} хв пільгові)",
        ),
        ("Спосіб оплати", payment.provider_label),
        ("Статус транзакції", "УСПІШНО (ВИЇЗД ДОЗВОЛЕНО)"),
    ]

    for label, value in rows:
        pdf.set_x(14)
        pdf.set_font(font_family, "", 9)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(52, 7.5, label, border="B")

        pdf.set_font(font_family, "B", 9)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(68, 7.5, str(value), border="B", align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)

    # Financial summary box
    pdf.set_fill_color(248, 250, 252)
    y_box = pdf.get_y()
    pdf.rect(14, y_box, 120, 28, style="F")

    pdf.set_xy(18, y_box + 3)
    pdf.set_font(font_family, "", 8.5)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(60, 6, "Нараховано за час стоянки:")
    pdf.set_text_color(15, 23, 42)
    pdf.cell(52, 6, f"{currency}{payment.gross_amount:.2f}", align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_x(18)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(60, 6, f"Пільгові {session.tariff.free_minutes} хв:")
    pdf.set_text_color(5, 150, 105)
    pdf.cell(
        52,
        6,
        f"-{currency}{payment.discount_amount:.2f}",
        align="R",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    pdf.set_x(18)
    pdf.set_font(font_family, "B", 11)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(60, 9, "УСЬОГО СПЛАЧЕНО:")
    pdf.set_text_color(0, 82, 255)
    pdf.cell(52, 9, f"{currency}{payment.amount:.2f}", align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(8)
    pdf.set_font(font_family, "", 7.5)
    pdf.set_text_color(148, 163, 184)
    pdf.multi_cell(
        0,
        4.2,
        "Дякуємо за користування безталонною системою Bosco Lviv Parking (Free-Flow ANPR). "
        "Документ сформовано автоматично.",
        align="C",
    )

    return bytes(pdf.output())
