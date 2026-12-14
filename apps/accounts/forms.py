from django import forms
from django.contrib.auth.forms import UserCreationForm

from apps.tenants.models import Membership
from .models import User


class LoginForm(forms.Form):
    cafe = forms.SlugField(label="Cafe slug")
    username = forms.CharField(max_length=150)
    method = forms.ChoiceField(choices=[("password", "Password"), ("pin", "Tablet PIN")])
    credential = forms.CharField(label="Password or PIN", strip=False, widget=forms.PasswordInput)


class StaffForm(UserCreationForm):
    email = forms.EmailField()
    role = forms.ChoiceField()
    pin = forms.RegexField(r"^[0-9]{6}\Z", label="Tablet PIN (6 digits)",
                           strip=False, widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("username", "email")

    def __init__(self, roles, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [(role.value, role.label) for role in roles]
