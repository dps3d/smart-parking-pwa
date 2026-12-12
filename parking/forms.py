"""Authentication forms for Bosco Lviv Parking drivers."""
from django import forms
from django.contrib.auth import authenticate, get_user_model

from .utils import normalize_plate

User = get_user_model()


class DriverLoginForm(forms.Form):
    email = forms.CharField(
        label="Email",
        max_length=150,
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "oleg@bosco.lviv.ua",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Пароль",
        widget=forms.PasswordInput(
            attrs={
                "class": "input-field",
                "placeholder": "••••••••",
                "autocomplete": "current-password",
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        identifier = (cleaned.get("email") or "").strip()
        password = cleaned.get("password") or ""

        if identifier and password:
            username = identifier
            user_by_email = User.objects.filter(email__iexact=identifier).first()
            if user_by_email:
                username = user_by_email.username

            self.user_cache = authenticate(
                self.request, username=username, password=password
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
        max_length=60,
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "Олег",
                "autocomplete": "given-name",
            }
        ),
    )
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "class": "input-field",
                "placeholder": "driver@example.com",
                "autocomplete": "email",
            }
        ),
    )
    password = forms.CharField(
        label="Пароль",
        min_length=6,
        widget=forms.PasswordInput(
            attrs={
                "class": "input-field",
                "placeholder": "Мінімум 6 символів",
                "autocomplete": "new-password",
            }
        ),
    )
    plate_number = forms.CharField(
        label="Держномер авто (необов’язково)",
        max_length=16,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "input-field font-mono",
                "placeholder": "BC 1234 AA",
                "style": "text-transform:uppercase; letter-spacing:0.06em;",
            }
        ),
    )
    vehicle_label = forms.CharField(
        label="Марка авто (необов’язково)",
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": "input-field",
                "placeholder": "Škoda Octavia · Сірий",
            }
        ),
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if (
            User.objects.filter(email__iexact=email).exists()
            or User.objects.filter(username__iexact=email).exists()
        ):
            raise forms.ValidationError("Користувач із таким email вже зареєстрований.")
        return email

    def clean_plate_number(self):
        raw = self.cleaned_data.get("plate_number", "").strip()
        if not raw:
            return ""
        norm = normalize_plate(raw)
        if len(norm) < 4:
            raise forms.ValidationError("Введіть коректний номер авто (мінімум 4 символи).")
        return norm
