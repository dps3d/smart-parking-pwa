"""Authentication and parking forms with strict DSTU 4278 & field validation reports."""
from django import forms
from django.contrib.auth import authenticate, get_user_model

from .validators import (
    validate_card_payment_detailed,
    validate_email_detailed,
    validate_first_name_detailed,
    validate_password_detailed,
    validate_ua_plate_detailed,
)

User = get_user_model()


class DriverLoginForm(forms.Form):
    email = forms.CharField(
        label="Email",
        required=False,
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "oleg@bosco.lviv.ua",
                "autocomplete": "email",
                "data-validate": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Пароль",
        required=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "input-field",
                "placeholder": "••••••••",
                "autocomplete": "current-password",
                "data-validate": "login_password",
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        self.validation_reports = []
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        raw_email = cleaned.get("email") or ""
        raw_pwd = cleaned.get("password") or ""

        email_rep = validate_email_detailed(raw_email)
        pwd_rep = validate_password_detailed(raw_pwd, strict=False)
        self.validation_reports = [email_rep, pwd_rep]

        if not email_rep["valid"]:
            self.add_error("email", email_rep["errors"][0])
        if not pwd_rep["valid"]:
            self.add_error("password", pwd_rep["errors"][0])

        if email_rep["valid"] and pwd_rep["valid"]:
            identifier = email_rep["normalized"]
            username = identifier
            user_by_email = User.objects.filter(email__iexact=identifier).first()
            if user_by_email:
                username = user_by_email.username

            self.user_cache = authenticate(
                self.request, username=username, password=raw_pwd
            )
            auth_ok = self.user_cache is not None and self.user_cache.is_active
            self.validation_reports.append(
                {
                    "field": "credentials",
                    "field_label": "Перевірка облікових даних у БД",
                    "valid": auth_ok,
                    "rules": [
                        {
                            "code": "db_auth",
                            "label": "Збіг Email та хешу пароля у БД",
                            "passed": auth_ok,
                            "detail": (
                                "Акаунт знайдено, пароль вірний"
                                if auth_ok
                                else "Акаунт із таким email не знайдено або пароль невірний"
                            ),
                        }
                    ],
                    "errors": [] if auth_ok else ["Невірний email або пароль."],
                }
            )
            if self.user_cache is None:
                raise forms.ValidationError("Невірний email або пароль.")
            if not self.user_cache.is_active:
                raise forms.ValidationError("Цей обліковий запис вимкнено.")
        return cleaned

    def get_user(self):
        return self.user_cache


class DriverRegistrationForm(forms.Form):
    first_name = forms.CharField(
        label="Ваше ім’я",
        required=False,
        max_length=60,
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "Олег",
                "autocomplete": "given-name",
                "data-validate": "first_name",
            }
        ),
    )
    email = forms.CharField(
        label="Email",
        required=False,
        max_length=150,
        widget=forms.EmailInput(
            attrs={
                "class": "input-field",
                "placeholder": "driver@bosco.lviv.ua",
                "autocomplete": "email",
                "data-validate": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Пароль",
        required=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "input-field",
                "placeholder": "Мінімум 8 символів (літери + цифри)",
                "autocomplete": "new-password",
                "data-validate": "password",
            }
        ),
    )
    plate_number = forms.CharField(
        label="Держномер авто",
        required=False,
        max_length=16,
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "BC 1234 AA",
                "autocomplete": "off",
                "style": "text-transform:uppercase; letter-spacing:0.06em;",
                "data-validate": "plate_number",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        self.validation_reports = []
        self.plate_meta = {}
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()

        name_rep = validate_first_name_detailed(cleaned.get("first_name") or "")
        email_rep = validate_email_detailed(cleaned.get("email") or "")
        pwd_rep = validate_password_detailed(cleaned.get("password") or "", strict=True)
        plate_rep = validate_ua_plate_detailed(cleaned.get("plate_number") or "")

        # Extra DB uniqueness check on email
        if email_rep["valid"]:
            norm_email = email_rep["normalized"]
            exists = (
                User.objects.filter(email__iexact=norm_email).exists()
                or User.objects.filter(username__iexact=norm_email).exists()
            )
            email_rep["rules"].append(
                {
                    "code": "email_unique",
                    "label": "Унікальність Email у базі даних",
                    "passed": not exists,
                    "detail": (
                        "Email вільний для реєстрації"
                        if not exists
                        else f"Email «{norm_email}» вже зареєстрований у системі"
                    ),
                }
            )
            if exists:
                email_rep["valid"] = False
                email_rep["errors"].append("Користувач із таким email вже зареєстрований.")

        self.validation_reports = [name_rep, email_rep, pwd_rep, plate_rep]
        self.plate_meta = plate_rep

        if not name_rep["valid"]:
            self.add_error("first_name", name_rep["errors"][0])
        else:
            cleaned["first_name"] = name_rep["normalized"]

        if not email_rep["valid"]:
            self.add_error("email", email_rep["errors"][0])
        else:
            cleaned["email"] = email_rep["normalized"]

        if not pwd_rep["valid"]:
            self.add_error("password", pwd_rep["errors"][0])

        if not plate_rep["valid"]:
            self.add_error("plate_number", plate_rep["errors"][0])
        else:
            cleaned["plate_number"] = plate_rep["normalized"]

        return cleaned


class AddVehicleForm(forms.Form):
    MAX_VEHICLES_PER_USER = 5

    plate_number = forms.CharField(
        label="Держномер авто",
        required=False,
        max_length=16,
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "AA 0001 AA",
                "autocomplete": "off",
                "style": "text-transform:uppercase; letter-spacing:0.06em;",
                "data-validate": "plate_number",
            }
        ),
    )

    def __init__(self, user=None, *args, **kwargs):
        self.user = user
        self.validation_reports = []
        super().__init__(*args, **kwargs)

    def clean(self):
        from .models import Vehicle

        cleaned = super().clean()
        plate_rep = validate_ua_plate_detailed(cleaned.get("plate_number") or "")

        if self.user is not None:
            current_count = Vehicle.objects.filter(user=self.user).count()
            within_limit = current_count < self.MAX_VEHICLES_PER_USER
            plate_rep["rules"].append(
                {
                    "code": "garage_limit",
                    "label": f"Ліміт гаража (до {self.MAX_VEHICLES_PER_USER} авто)",
                    "passed": within_limit,
                    "detail": (
                        f"У гаражі {current_count} з {self.MAX_VEHICLES_PER_USER} авто"
                        if within_limit
                        else f"Досягнуто максимум ({self.MAX_VEHICLES_PER_USER} авто)"
                    ),
                }
            )
            if not within_limit:
                plate_rep["valid"] = False
                plate_rep["errors"].append(
                    f"Досягнуто ліміт у {self.MAX_VEHICLES_PER_USER} автомобілів."
                )

            if plate_rep["normalized"]:
                already_exists = Vehicle.objects.filter(
                    plate_number=plate_rep["normalized"]
                ).exists()
                plate_rep["rules"].append(
                    {
                        "code": "plate_unique",
                        "label": "Унікальність номера в системі",
                        "passed": not already_exists,
                        "detail": (
                            "Номер ще не прив’язаний до жодного профілю"
                            if not already_exists
                            else f"Номер {plate_rep['formatted']} вже додано у системі"
                        ),
                    }
                )
                if already_exists:
                    plate_rep["valid"] = False
                    plate_rep["errors"].append("Цей держномер вже прив’язаний у системі.")

        self.validation_reports = [plate_rep]

        if not plate_rep["valid"]:
            self.add_error("plate_number", plate_rep["errors"][0])
        else:
            cleaned["plate_number"] = plate_rep["normalized"]

        return cleaned



class CheckoutPaymentForm(forms.Form):
    """Validates Apple Pay / Google Pay / Bank Card (with Luhn checksum when method='card')."""

    ALLOWED_METHODS = ("apple", "google", "card")

    method = forms.CharField(required=False, initial="apple")
    card_number = forms.CharField(
        label="Номер картки",
        required=False,
        max_length=23,
        initial="4149 4991 0824 4243",
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "4149 4991 0824 4243",
                "data-validate": "card_number",
                "inputmode": "numeric",
            }
        ),
    )
    card_expiry = forms.CharField(
        label="Термін дії",
        required=False,
        max_length=5,
        initial="08/29",
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "08/29",
                "data-validate": "card_expiry",
            }
        ),
    )
    card_cvv = forms.CharField(
        label="CVV2",
        required=False,
        max_length=3,
        initial="842",
        widget=forms.PasswordInput(
            render_value=True,
            attrs={
                "class": "input-field font-mono",
                "placeholder": "842",
                "maxlength": "3",
                "data-validate": "card_cvv",
                "inputmode": "numeric",
            },
        ),
    )

    def __init__(self, *args, **kwargs):
        self.validation_reports = []
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        method = (cleaned.get("method") or "apple").strip().lower()
        if method not in self.ALLOWED_METHODS:
            self.add_error("method", "Невідомий спосіб оплати.")
            return cleaned

        cleaned["method"] = method

        if method == "card":
            card_rep = validate_card_payment_detailed(
                cleaned.get("card_number") or "",
                cleaned.get("card_expiry") or "",
                cleaned.get("card_cvv") or "",
            )
            self.validation_reports = [card_rep]
            if not card_rep["valid"]:
                self.add_error("card_number", card_rep["errors"][0])
            else:
                digits = "".join(ch for ch in (cleaned.get("card_number") or "") if ch.isdigit())
                cleaned["card_last4"] = digits[-4:]
        else:
            cleaned["card_last4"] = ""

        return cleaned



class GateScanForm(forms.Form):
    """Validates license plate scanned by Entry (E-01) or Exit (X-01) gate simulator."""

    BACKDATE_CHOICES = (
        ("0", "Щойно (0 хв — пільговий час)"),
        ("45", "45 хв тому (потрібна оплата)"),
        ("138", "2 год 18 хв тому (потрібна оплата)"),
    )

    plate_number = forms.CharField(
        label="Держномер авто (ANPR)",
        required=False,
        max_length=16,
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "BC 1234 AA",
                "autocomplete": "off",
                "style": "text-transform:uppercase; letter-spacing:0.06em;",
                "data-validate": "plate_number",
            }
        ),
    )
    backdate_minutes = forms.ChoiceField(
        label="Імітація часу заїзду (для тесту)",
        required=False,
        choices=BACKDATE_CHOICES,
        initial="0",
        widget=forms.Select(attrs={"class": "input-field"}),
    )

    def __init__(self, *args, **kwargs):
        self.validation_reports = []
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        plate_rep = validate_ua_plate_detailed(cleaned.get("plate_number") or "")
        self.validation_reports = [plate_rep]
        if not plate_rep["valid"]:
            self.add_error("plate_number", plate_rep["errors"][0])
        else:
            cleaned["plate_number"] = plate_rep["normalized"]
        try:
            cleaned["backdate_int"] = max(0, int(cleaned.get("backdate_minutes") or "0"))
        except ValueError:
            cleaned["backdate_int"] = 0
        return cleaned



class TariffSettingsForm(forms.Form):
    """Validates active tariff parameters edited in Dispatcher Dashboard."""

    hourly_rate = forms.CharField(
        label="Погодинна ставка (₴)",
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "input-field font-mono",
                "step": "1",
                "data-validate": "hourly_rate",
            }
        ),
    )
    free_minutes = forms.CharField(
        label="Пільговий час (хв)",
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "input-field font-mono",
                "step": "1",
                "data-validate": "free_minutes",
            }
        ),
    )
    exit_window_minutes = forms.CharField(
        label="Вікно виїзду (хв)",
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "input-field font-mono",
                "step": "1",
                "data-validate": "exit_window",
            }
        ),
    )
    daily_max = forms.CharField(
        label="Добовий ліміт (₴)",
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "input-field font-mono",
                "step": "10",
            }
        ),
    )
    qr_ttl_seconds = forms.CharField(
        label="Дія QR-коду (сек)",
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": "input-field font-mono",
                "step": "30",
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        self.validation_reports = []
        super().__init__(*args, **kwargs)

    def _check_decimal(self, raw, field, label, min_v, max_v, unit):
        from decimal import Decimal, InvalidOperation

        val_str = (raw or "").strip().replace(",", ".")
        try:
            num = Decimal(val_str)
            ok = Decimal(str(min_v)) <= num <= Decimal(str(max_v))
            detail = (
                f"Значення {num} {unit} у допустимих межах"
                if ok
                else f"Значення {num} поза діапазоном {min_v}–{max_v} {unit}"
            )
        except (InvalidOperation, ValueError):
            num = None
            ok = False
            detail = f"Введіть коректне число від {min_v} до {max_v} {unit}"

        report = {
            "field": field,
            "field_label": label,
            "valid": ok,
            "rules": [
                {
                    "code": f"{field}_range",
                    "label": f"Діапазон {min_v}–{max_v} {unit}",
                    "passed": ok,
                    "detail": detail,
                }
            ],
            "errors": [] if ok else [detail],
        }
        return num, report

    def clean(self):
        cleaned = super().clean()

        rate, r_rep = self._check_decimal(
            cleaned.get("hourly_rate"), "hourly_rate", "Погодинна ставка", 1, 2000, "₴"
        )
        free_m, f_rep = self._check_decimal(
            cleaned.get("free_minutes"), "free_minutes", "Пільговий час", 0, 180, "хв"
        )
        exit_m, e_rep = self._check_decimal(
            cleaned.get("exit_window_minutes"), "exit_window_minutes", "Вікно виїзду", 5, 60, "хв"
        )
        daily, d_rep = self._check_decimal(
            cleaned.get("daily_max"), "daily_max", "Добовий ліміт", 10, 10000, "₴"
        )
        ttl, t_rep = self._check_decimal(
            cleaned.get("qr_ttl_seconds"), "qr_ttl_seconds", "TTL QR-коду", 60, 1800, "сек"
        )

        self.validation_reports = [r_rep, f_rep, e_rep, d_rep, t_rep]

        if not r_rep["valid"]:
            self.add_error("hourly_rate", r_rep["errors"][0])
        else:
            cleaned["hourly_rate_val"] = rate.quantize(rate.__class__("0.01"))

        if not f_rep["valid"]:
            self.add_error("free_minutes", f_rep["errors"][0])
        else:
            cleaned["free_minutes_val"] = int(free_m)

        if not e_rep["valid"]:
            self.add_error("exit_window_minutes", e_rep["errors"][0])
        else:
            cleaned["exit_window_minutes_val"] = int(exit_m)

        if not d_rep["valid"]:
            self.add_error("daily_max", d_rep["errors"][0])
        else:
            cleaned["daily_max_val"] = daily.quantize(daily.__class__("0.01"))

        if not t_rep["valid"]:
            self.add_error("qr_ttl_seconds", t_rep["errors"][0])
        else:
            cleaned["qr_ttl_seconds_val"] = int(ttl)

        return cleaned
