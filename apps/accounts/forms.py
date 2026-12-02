"""
Django forms for user registration, login, profile updates, and delivery addresses.
Can be rendered directly in Developer 2's customer templates or validated via standard POST views.
Owned by Developer 1.
"""
from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Address, CustomerProfile, RiderProfile, User, UserRole, VehicleType
from .services import authenticate_user


class CustomerRegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    phone = forms.CharField(max_length=20, required=False)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "first_name", "last_name", "phone")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email address already exists.")
        return email


class EmailOrUsernameLoginForm(forms.Form):
    identifier = forms.CharField(
        label="Username or email",
        max_length=254,
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter your username or email",
                "autocomplete": "username",
                "autofocus": True,
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "placeholder": "Enter your password",
                "autocomplete": "current-password",
            }
        ),
    )

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user_cache = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        identifier = cleaned_data.get("identifier")
        password = cleaned_data.get("password")

        if identifier and password:
            self.user_cache = authenticate_user(self.request, identifier, password)
            if self.user_cache is None:
                raise forms.ValidationError("Invalid username/email or password.")
            if not self.user_cache.is_active:
                raise forms.ValidationError("This account is inactive.")
        return cleaned_data

    def get_user(self) -> User | None:
        return self.user_cache


class UserProfileUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "phone")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instance and self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("This email address is already in use.")
        return email


class CustomerNotificationPreferencesForm(forms.ModelForm):
    class Meta:
        model = CustomerProfile
        fields = ("notify_email", "notify_sms")


class AddressForm(forms.ModelForm):
    class Meta:
        model = Address
        fields = (
            "label",
            "line1",
            "line2",
            "city",
            "state",
            "postal_code",
            "country",
            "latitude",
            "longitude",
            "is_default",
        )


class RiderRegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    phone = forms.CharField(max_length=20, required=True)
    vehicle_type = forms.ChoiceField(
        choices=VehicleType.choices,
        initial=VehicleType.MOTORCYCLE,
        label="Vehicle type",
    )
    plate_number = forms.CharField(
        max_length=20,
        required=False,
        label="License plate number",
        widget=forms.TextInput(attrs={"placeholder": "e.g. WR-4521-26"}),
    )
    location_consent = forms.BooleanField(
        required=False,
        initial=True,
        label="Allow live GPS location sharing during active deliveries",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "first_name", "last_name", "phone")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email address already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = UserRole.RIDER
        user.email = self.cleaned_data["email"]
        if commit:
            user.save()
            profile, _ = RiderProfile.objects.get_or_create(user=user)
            profile.vehicle_type = self.cleaned_data["vehicle_type"]
            profile.plate_number = (self.cleaned_data.get("plate_number") or "").strip().upper() or None
            profile.location_consent = bool(self.cleaned_data.get("location_consent", False))
            profile.is_available = True
            profile.is_verified = False
            profile.save(
                update_fields=[
                    "vehicle_type",
                    "plate_number",
                    "location_consent",
                    "is_available",
                    "is_verified",
                    "updated_at",
                ]
            )
        return user


class StaffCreationForm(UserCreationForm):
    STAFF_ROLE_CHOICES = (
        (UserRole.STAFF, "Restaurant Staff (Kitchen & Dispatch)"),
        (UserRole.ADMIN, "Administrator (Full Management Access)"),
    )

    email = forms.EmailField(required=True, label="Work email")
    first_name = forms.CharField(max_length=150, required=True)
    last_name = forms.CharField(max_length=150, required=True)
    phone = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(
        choices=STAFF_ROLE_CHOICES,
        initial=UserRole.STAFF,
        label="Workspace role",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email", "first_name", "last_name", "phone", "role")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("A user with this email address already exists.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        role = self.cleaned_data["role"]
        user.role = role
        user.email = self.cleaned_data["email"]
        user.is_email_verified = True
        if role == UserRole.ADMIN:
            user.is_staff = True
        if commit:
            user.save()
        return user


class RiderProfileForm(forms.ModelForm):
    class Meta:
        model = RiderProfile
        fields = (
            "vehicle_type",
            "plate_number",
            "is_available",
            "location_consent",
        )
