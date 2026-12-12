"""
Strict field & Ukrainian state license plate (DSTU 4278) validation engine.

Returns both standard Django errors and structured rule-by-rule reports for the
toggleable Validation Inspector (`settings.VALIDATION_INSPECTOR_ENABLED`).
"""
import re
from django.utils import timezone

from .utils import transliterate_plate_raw

# Complete official Ukrainian license plate region codes (DSTU 4278:2019 / 2021)
UA_REGION_CODES: dict[str, str] = {
    "AA": "м. Київ",
    "KA": "м. Київ",
    "AB": "Вінницька область",
    "KB": "Вінницька область",
    "AC": "Волинська область",
    "KC": "Волинська область",
    "AE": "Дніпропетровська область",
    "KE": "Дніпропетровська область",
    "AH": "Донецька область",
    "KH": "Донецька область",
    "AI": "Київська область",
    "KI": "Київська область",
    "AK": "АР Крим",
    "KK": "АР Крим",
    "AM": "Житомирська область",
    "KM": "Житомирська область",
    "AO": "Закарпатська область",
    "KO": "Закарпатська область",
    "AP": "Запорізька область",
    "KP": "Запорізька область",
    "AT": "Івано-Франківська область",
    "KT": "Івано-Франківська область",
    "AX": "Харківська область",
    "KX": "Харківська область",
    "BA": "Кіровоградська область",
    "HA": "Кіровоградська область",
    "BB": "Луганська область",
    "HB": "Луганська область",
    "BC": "Львівська область",
    "HC": "Львівська область",
    "BE": "Миколаївська область",
    "HE": "Миколаївська область",
    "BH": "Одеська область",
    "HH": "Одеська область",
    "BI": "Полтавська область",
    "HI": "Полтавська область",
    "BK": "Рівненська область",
    "HK": "Рівненська область",
    "BM": "Сумська область",
    "HM": "Сумська область",
    "BO": "Тернопільська область",
    "HO": "Тернопільська область",
    "BT": "Херсонська область",
    "HT": "Херсонська область",
    "BX": "Хмельницька область",
    "HX": "Хмельницька область",
    "CA": "Черкаська область",
    "IA": "Черкаська область",
    "CB": "Чернігівська область",
    "IB": "Чернігівська область",
    "CE": "Чернівецька область",
    "IE": "Чернівецька область",
    "CH": "м. Севастополь",
    "IH": "м. Севастополь",
    "II": "Загальнодержавна серія",
    "DI": "Онлайн-реєстрація (Дія)",
    "PD": "Онлайн-реєстрація (Дія)",
    "ED": "Електронний договір",
    "DC": "Електронний договір",
}

ALLOWED_PLATE_LETTERS = set("ABCEHIKMOPTXYZD")
ALLOWED_SERIES_LETTERS = set("ABCEHIKMOPTXYZ")

NAME_REGEX = re.compile(r"^[A-Za-zА-Яа-яІіЇїЄєҐґ][A-Za-zА-Яа-яІіЇїЄєҐґ'’\- ]*[A-Za-zА-Яа-яІіЇїЄєҐґ]$")
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


GLOBAL_VALIDATION_CATALOG = [
    {
        "module": "Держномер авто (ДСТУ 4278)",
        "scope": "Реєстрація, Мої авто, Симулятор стійок E-01 / X-01",
        "rules": [
            "Обов’язкове поле (не порожнє) та транслітерація кирилиці в латиницю.",
            "Дозволені лише літери ДСТУ (A, B, C, E, H, I, K, M, O, P, T, X + електросерії Y, Z), цифри, пробіл або дефіс.",
            "Сувора структура з 8 знаків: 2 літери регіону + 4 цифри + 2 літери серії (XX 0000 XX).",
            "Перевірка коду регіону за офіційним довідником України (BC/HC — Львівська, AA/KA — Київ та ін., усього 60 кодів).",
            "Цифрова комбінація в діапазоні 0001–9999 (комбінація 0000 заборонена ДСТУ).",
        ],
    },
    {
        "module": "Профіль та авторизація водія",
        "scope": "Реєстрація (/register/) та Вхід (/login/)",
        "rules": [
            "Ім’я: від 2 до 40 символів, тільки укр./лат. літери, апостроф або дефіс (без цифр і спецсимволів).",
            "Email: формат user@domain.tld без пробілів, перевірка унікальності у БД.",
            "Пароль (реєстрація): 8–64 символи, без пробілів, мінімум 1 літера та 1 цифра.",
            "Пароль (вхід): непорожній, мінімум 6 символів + перевірка облікових даних.",
        ],
    },
    {
        "module": "Платіжні реквізити та QR-токени",
        "scope": "Оплата карткою, одноразовий гостьовий QR (/q/<token>/)",
        "rules": [
            "Номер банківської картки: 16 цифр + контрольна сума за алгоритмом Луна (Luhn).",
            "Термін дії картки: формат MM/YY (місяць 01–12, картка не прострочена) та CVV2 (рівно 3 цифри).",
            "Одноразовий QR-токен: перевірка існування, невикористаності та дії TTL (5 хв).",
        ],
    },
    {
        "module": "Тарифи та паркувальні сесії",
        "scope": "Панель диспетчера (/dispatcher/) та бізнес-логіка сесій",
        "rules": [
            "Захист від дублювання: одне авто не може мати дві відкриті сесії одночасно.",
            "Ліміт гаража водія: до 5 прив’язаних держномерів на один акаунт, унікальність номера.",
            "Параметри тарифу: ставка 1–2000 ₴/год, пільговий час 0–180 хв, вікно виїзду 5–60 хв.",
        ],
    },
]


def validate_ua_plate_detailed(raw_plate: str) -> dict:
    """
    Validate a Ukrainian state license plate step-by-step according to DSTU 4278.
    Returns dict with `valid`, `normalized`, `formatted`, `region_name`, `rules`, `errors`.
    """
    raw = (raw_plate or "").strip()
    translit = transliterate_plate_raw(raw)
    compact = re.sub(r"[\s\-]+", "", translit)

    rules = []

    # Rule 1: Non-empty
    not_empty = len(compact) > 0
    rules.append(
        {
            "code": "not_empty",
            "label": "Поле заповнене",
            "passed": not_empty,
            "detail": "Значення введено" if not_empty else "Держномер є обов’язковим полем",
        }
    )

    # Rule 2: Only allowed symbols (no Ж, Щ, Ї, Q, W, %, etc.)
    illegal_chars = sorted(
        {ch for ch in compact if not (ch.isdigit() or ch in ALLOWED_PLATE_LETTERS)}
    )
    chars_ok = not_empty and len(illegal_chars) == 0
    rules.append(
        {
            "code": "allowed_chars",
            "label": "Допустимі символи ДСТУ",
            "passed": chars_ok,
            "detail": (
                "Усі символи належать абетці ДСТУ 4278"
                if chars_ok
                else (
                    f"Недопустимі символи: {', '.join(illegal_chars)} "
                    "(дозволені лише А,В,Е,І,К,М,Н,О,Р,С,Т,Х,У/Y,Z та цифри)"
                    if illegal_chars
                    else "Очікується введення символів"
                )
            ),
        }
    )

    # Rule 3: Exact 8-char structure LLDDDDLL
    structure_match = bool(re.match(r"^[A-Z]{2}\d{4}[A-Z]{2}$", compact))
    if structure_match:
        struct_detail = f"Структура коректна: {compact[:2]} · {compact[2:6]} · {compact[6:]}"
    elif not not_empty:
        struct_detail = "Очікується формат XX 0000 XX (8 знаків)"
    elif len(compact) != 8:
        struct_detail = (
            f"Довжина {len(compact)} симв. замість 8 (потрібно: 2 літери + 4 цифри + 2 літери)"
        )
    else:
        struct_detail = (
            f"Порушено порядок «2 літери + 4 цифри + 2 літери» у значенні «{compact}»"
        )

    rules.append(
        {
            "code": "structure",
            "label": "Формат XX 0000 XX (8 знаків)",
            "passed": structure_match,
            "detail": struct_detail,
        }
    )

    # Rule 4: Official Ukrainian region prefix (first 2 chars)
    region_code = compact[:2] if len(compact) >= 2 else ""
    region_name = UA_REGION_CODES.get(region_code, "")
    region_ok = bool(region_name) and region_code.isalpha()
    rules.append(
        {
            "code": "region_code",
            "label": "Код регіону України",
            "passed": region_ok,
            "detail": (
                f"{region_code} — {region_name}"
                if region_ok
                else (
                    f"Невідомий код регіону «{region_code}» (напр. BC/HC — Львівська, AA/KA — Київ)"
                    if len(region_code) == 2
                    else "Введіть перші 2 літери коду регіону (напр. BC)"
                )
            ),
        }
    )

    # Rule 5: 4 digits 0001..9999 (0000 forbidden)
    digits_part = compact[2:6] if len(compact) >= 6 else ""
    digits_is_num = len(digits_part) == 4 and digits_part.isdigit()
    digits_non_zero = digits_is_num and digits_part != "0000"
    if digits_non_zero:
        digits_detail = f"Числова серія {digits_part} у межах 0001–9999"
    elif digits_part == "0000":
        digits_detail = "Комбінація «0000» заборонена стандартом ДСТУ 4278 (дозволено 0001–9999)"
    elif len(digits_part) > 0:
        digits_detail = f"Позиції 3–6 («{digits_part}») мають містити рівно 4 цифри"
    else:
        digits_detail = "Очікуються 4 цифри номера (0001–9999)"

    rules.append(
        {
            "code": "digits_range",
            "label": "Числова частина (0001–9999)",
            "passed": digits_non_zero,
            "detail": digits_detail,
        }
    )

    # Rule 6: Suffix 2 series letters
    series_part = compact[6:8] if len(compact) >= 8 else ""
    bad_series = [ch for ch in series_part if ch not in ALLOWED_SERIES_LETTERS]
    series_ok = len(series_part) == 2 and len(bad_series) == 0
    if series_ok:
        ev_note = " (електромобільна серія)" if any(c in "YZ" for c in series_part) else ""
        series_detail = f"Серія «{series_part}» валідна{ev_note}"
    elif len(series_part) == 2 and bad_series:
        series_detail = (
            f"Серія «{series_part}» містить недопустимі символи ({', '.join(bad_series)})"
        )
    else:
        series_detail = "Очікуються 2 останні літери серії (напр. AA, KT, YA)"

    rules.append(
        {
            "code": "series_letters",
            "label": "Літери серії (позиції 7–8)",
            "passed": series_ok,
            "detail": series_detail,
        }
    )

    all_passed = all(r["passed"] for r in rules)
    formatted = f"{compact[:2]} {compact[2:6]} {compact[6:8]}" if all_passed else compact
    errors = [r["detail"] for r in rules if not r["passed"]]

    return {
        "field": "plate_number",
        "field_label": "Держномер авто",
        "valid": all_passed,
        "raw": raw,
        "normalized": compact if all_passed else compact[:16],
        "formatted": formatted,
        "region_code": region_code if region_ok else "",
        "region_name": region_name,
        "rules": rules,
        "errors": errors,
    }


def validate_first_name_detailed(raw_name: str) -> dict:
    val = (raw_name or "").strip()
    rules = []

    len_ok = 2 <= len(val) <= 40
    rules.append(
        {
            "code": "name_length",
            "label": "Довжина імені (2–40 символів)",
            "passed": len_ok,
            "detail": (
                f"Довжина коректна ({len(val)} симв.)"
                if len_ok
                else f"Поточна довжина: {len(val)} симв. (потрібно від 2 до 40)"
            ),
        }
    )

    chars_ok = bool(val) and (
        bool(NAME_REGEX.match(val))
        if len(val) >= 2
        else bool(re.match(r"^[A-Za-zА-Яа-яІіЇїЄєҐґ]+$", val))
    )
    rules.append(
        {
            "code": "name_chars",
            "label": "Тільки літери (без цифр і спецсимволів)",
            "passed": chars_ok and len_ok,
            "detail": (
                "Символи імені валідні"
                if (chars_ok and len_ok)
                else "Дозволені лише українські/латинські літери, апостроф або дефіс всередині слова"
            ),
        }
    )

    errors = [r["detail"] for r in rules if not r["passed"]]
    return {
        "field": "first_name",
        "field_label": "Ім’я водія",
        "valid": all(r["passed"] for r in rules),
        "normalized": val,
        "rules": rules,
        "errors": errors,
    }


def validate_email_detailed(raw_email: str) -> dict:
    val = (raw_email or "").strip()
    rules = []

    not_empty = len(val) > 0 and len(val) <= 120
    rules.append(
        {
            "code": "email_present",
            "label": "Поле заповнене (до 120 симв.)",
            "passed": not_empty,
            "detail": "Email введено" if not_empty else "Введіть email (до 120 символів)",
        }
    )

    no_spaces = bool(val) and (" " not in val)
    rules.append(
        {
            "code": "email_no_spaces",
            "label": "Відсутність пробілів",
            "passed": no_spaces,
            "detail": "Пробілів немає" if no_spaces else "Email не повинен містити пробілів",
        }
    )

    fmt_ok = bool(EMAIL_REGEX.match(val))
    rules.append(
        {
            "code": "email_format",
            "label": "Формат name@domain.tld",
            "passed": fmt_ok,
            "detail": (
                "Структура email валідна"
                if fmt_ok
                else "Невірний формат email (приклад: oleg@bosco.lviv.ua)"
            ),
        }
    )

    errors = [r["detail"] for r in rules if not r["passed"]]
    return {
        "field": "email",
        "field_label": "Email",
        "valid": all(r["passed"] for r in rules),
        "normalized": val.lower(),
        "rules": rules,
        "errors": errors,
    }


def validate_password_detailed(raw_password: str, strict: bool = True) -> dict:
    val = raw_password or ""
    rules = []

    if strict:
        len_ok = 8 <= len(val) <= 64
        rules.append(
            {
                "code": "pwd_len",
                "label": "Довжина від 8 до 64 символів",
                "passed": len_ok,
                "detail": (
                    f"Довжина {len(val)} симв."
                    if len_ok
                    else f"Зараз {len(val)} симв. (мінімум 8 символів)"
                ),
            }
        )
        no_space = len(val) > 0 and not any(ch.isspace() for ch in val)
        rules.append(
            {
                "code": "pwd_no_space",
                "label": "Без пробілів",
                "passed": no_space,
                "detail": "Пробіли відсутні" if no_space else "Пароль не має містити пробілів",
            }
        )
        has_letter = any(ch.isalpha() for ch in val)
        rules.append(
            {
                "code": "pwd_letter",
                "label": "Містить хоча б одну літеру",
                "passed": has_letter,
                "detail": "Літера присутня" if has_letter else "Додайте хоча б одну літеру",
            }
        )
        has_digit = any(ch.isdigit() for ch in val)
        rules.append(
            {
                "code": "pwd_digit",
                "label": "Містить хоча б одну цифру",
                "passed": has_digit,
                "detail": "Цифра присутня" if has_digit else "Додайте хоча б одну цифру (0–9)",
            }
        )
    else:
        len_ok = len(val) >= 6
        rules.append(
            {
                "code": "login_pwd_len",
                "label": "Пароль введено (мін. 6 символів)",
                "passed": len_ok,
                "detail": (
                    f"Введено {len(val)} симв."
                    if len_ok
                    else f"Пароль закороткий ({len(val)} з 6 симв.)"
                ),
            }
        )

    errors = [r["detail"] for r in rules if not r["passed"]]
    return {
        "field": "password",
        "field_label": "Пароль",
        "valid": all(r["passed"] for r in rules),
        "rules": rules,
        "errors": errors,
    }


def luhn_checksum_valid(digits: str) -> bool:
    if not digits or not digits.isdigit():
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def validate_card_payment_detailed(card_number: str, expiry: str, cvv: str) -> dict:
    """Validate card number (16 digits + Luhn), MM/YY expiry, and 3-digit CVV2."""
    digits = re.sub(r"\s+", "", card_number or "")
    exp = (expiry or "").strip()
    cvv_clean = (cvv or "").strip()

    rules = []
    len16 = len(digits) == 16 and digits.isdigit()
    luhn_ok = len16 and luhn_checksum_valid(digits)
    rules.append(
        {
            "code": "card_luhn",
            "label": "Номер картки (16 цифр + алгоритм Луна)",
            "passed": luhn_ok,
            "detail": (
                "Номер картки пройшов перевірку Луна"
                if luhn_ok
                else (
                    "Невірна контрольна сума картки за алгоритмом Луна"
                    if len16
                    else f"Потрібно рівно 16 цифр (введено {len(digits)})"
                )
            ),
        }
    )

    exp_match = re.match(r"^(\d{2})/(\d{2})$", exp)
    exp_ok = False
    exp_detail = "Формат терміну дії має бути MM/YY (напр. 08/29)"
    if exp_match:
        mm, yy = int(exp_match.group(1)), 2000 + int(exp_match.group(2))
        now = timezone.localtime()
        if not (1 <= mm <= 12):
            exp_detail = f"Невірний місяць «{mm:02d}» (допустимо 01–12)"
        elif (yy, mm) < (now.year, now.month):
            exp_detail = f"Термін дії картки ({exp}) вже минув"
        else:
            exp_ok = True
            exp_detail = f"Термін дії {exp} актуальний"

    rules.append(
        {
            "code": "card_expiry",
            "label": "Термін дії картки (MM/YY)",
            "passed": exp_ok,
            "detail": exp_detail,
        }
    )

    cvv_ok = len(cvv_clean) == 3 and cvv_clean.isdigit()
    rules.append(
        {
            "code": "card_cvv",
            "label": "Код безпеки CVV2 (3 цифри)",
            "passed": cvv_ok,
            "detail": "CVV2 коректний" if cvv_ok else "CVV2 має складатися рівно з 3 цифр",
        }
    )

    return {
        "field": "card",
        "field_label": "Банківська картка",
        "valid": all(r["passed"] for r in rules),
        "rules": rules,
        "errors": [r["detail"] for r in rules if not r["passed"]],
    }
