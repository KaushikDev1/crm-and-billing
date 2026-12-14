import re
from io import BytesIO

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils.text import slugify
from PIL import Image

from apps.accounts.models import User
from .models import CafeSettings, Tenant


class PhoneField(forms.RegexField):
    def __init__(self):
        super().__init__(r"^\+?[0-9]{10,15}\Z", label="Phone",
                         help_text="10–15 digits, optionally starting with +.")


class SignupForm(UserCreationForm):
    cafe = forms.CharField(max_length=150, label="Cafe name")
    first_name = forms.CharField(max_length=150, label="Owner name")
    email = forms.EmailField(max_length=150, help_text="Use this email as your username.")
    phone = PhoneField()

    class Meta:
        model = User
        fields = ("cafe", "first_name", "email", "phone")

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(
            username__iexact=email
        ).exists():
            raise forms.ValidationError("This email is already registered.")
        self.instance.username = email
        return email

    def clean_cafe(self):
        name = self.cleaned_data["cafe"]
        self.slug = slugify(name.replace("_", "-"))[:50].strip("-")
        if not self.slug or Tenant.objects.filter(slug=self.slug).exists():
            raise forms.ValidationError("Choose a unique cafe name with Latin letters or numbers.")
        return name


def valid_gstin(value):
    if not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", value):
        return False
    if int(value[:2]) not in {*range(1, 39), 97, 99}:
        return False
    total = 0
    for index, char in enumerate(value[:-1]):
        product = int(char, 36) * (1 + index % 2)
        total += sum(divmod(product, 36))
    return (-total) % 36 == int(value[-1], 36)


class ProfileForm(forms.ModelForm):
    phone = PhoneField()
    address = forms.CharField(max_length=500, widget=forms.Textarea(attrs={"rows": 3}))
    gstin = forms.CharField(required=False, label="GSTIN (required for GST)")
    fssai = forms.RegexField(r"^[0-9]{14}\Z", required=False, label="FSSAI number (14 digits, optional)")
    logo = forms.FileField(required=False, label="Logo (optional PNG or JPEG, up to 2 MB)")
    remove_logo = forms.BooleanField(required=False)

    class Meta:
        model = CafeSettings
        fields = ("business_name", "phone", "address", "gstin", "fssai")

    def clean_gstin(self):
        value = self.cleaned_data["gstin"].upper()
        if value and not valid_gstin(value):
            raise forms.ValidationError("Check the GSTIN format and check digit.")
        if not value and self.instance.gst_enabled:
            raise forms.ValidationError("Disable GST before removing the GSTIN.")
        return value

    def clean_logo(self):
        upload = self.cleaned_data["logo"]
        if not upload:
            return None
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Maximum upload size is 2 MB.")
        try:
            with Image.open(upload, formats=["PNG", "JPEG"]) as image:
                if image.width * image.height > 4_000_000:
                    raise forms.ValidationError("Use an image below four megapixels.")
                image.thumbnail((512, 512))
                pixels = image.convert("RGBA")
                pixels.info.clear()
                output = BytesIO()
                pixels.save(output, format="PNG")
                return output.getvalue()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise forms.ValidationError("Choose a valid PNG or JPEG.") from exc


class BillingForm(forms.ModelForm):
    service_charge = forms.DecimalField(required=False, min_value=0, max_value=100,
                                        decimal_places=2, label="Service charge (%)")

    class Meta:
        model = CafeSettings
        fields = ("gst_enabled", "gst_rate", "inclusive", "service_charge",
                  "printer", "footer", "sample_menu")
        labels = {"gst_enabled": "Enable GST", "gst_rate": "Default GST rate",
                  "inclusive": "Prices include GST", "footer": "Bill footer",
                  "sample_menu": "Request sample menu when menu setup becomes available"}

    def clean_service_charge(self):
        return self.cleaned_data["service_charge"] or 0

    def clean_gst_enabled(self):
        enabled = self.cleaned_data["gst_enabled"]
        if enabled and not self.instance.gstin:
            raise forms.ValidationError("Add a GSTIN in the previous step first.")
        return enabled
