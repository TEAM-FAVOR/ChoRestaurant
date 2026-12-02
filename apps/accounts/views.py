"""
Authentication and account management views for ChoRestaurant (mounted at /accounts/).
Renders the ChoRestaurant glassmorphism UI templates (and returns JSON when
Accept: application/json is requested).
"""
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods

from .forms import (
    AddressForm,
    CustomerNotificationPreferencesForm,
    CustomerRegistrationForm,
    EmailOrUsernameLoginForm,
    RiderRegistrationForm,
    UserProfileUpdateForm,
)
from .google_auth import is_google_oauth_configured
from .models import Address, CustomerProfile, GoogleAccount, UserPasskey
from .serializers import AddressSerializer, UserSerializer
from .services import set_default_address


def _wants_json(request: HttpRequest) -> bool:
    return "application/json" in request.headers.get("Accept", "")


def _safe_next_url(request: HttpRequest) -> str:
    candidate = (request.GET.get("next") or request.POST.get("next") or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _next_allowed_for_user(user, next_url: str) -> bool:
    if not next_url:
        return False
    role = (getattr(user, "role", "") or "").upper()
    is_staff_or_admin = (
        role in ("ADMIN", "STAFF")
        or getattr(user, "is_superuser", False)
        or getattr(user, "is_staff", False)
    )
    if next_url.startswith("/dashboard") or next_url.startswith("/admin"):
        return is_staff_or_admin
    if next_url.startswith("/delivery/rider"):
        return role == "RIDER" or is_staff_or_admin
    return True


def _default_login_redirect(user):
    role = (getattr(user, "role", "") or "").upper()
    if role in ("ADMIN", "STAFF") or getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return redirect("dashboard:home")
    if role == "RIDER":
        return redirect("delivery:rider-dashboard")
    return redirect("home")


@require_http_methods(["GET", "POST"])
def register_view(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return _default_login_redirect(request.user)

    form = CustomerRegistrationForm(request.POST or None)
    status_code = 200
    if request.method == "POST":
        if form.is_valid():
            guest_session_key = request.session.session_key
            user = form.save()
            if user.phone:
                CustomerProfile.objects.filter(user=user).update(notify_sms=True)
            login(request, user)
            from apps.orders.views import merge_guest_cart_into_user_cart

            merge_guest_cart_into_user_cart(guest_session_key, user)
            try:
                from apps.notifications.events import notify_welcome_user

                notify_welcome_user(user)
            except Exception:
                pass
            messages.success(request, "Welcome to ChoRestaurant! Your account has been created.")
            return _default_login_redirect(user)
        status_code = 400

    if _wants_json(request):
        payload = (
            {"view": "register", "errors": form.errors}
            if status_code == 400
            else {"view": "register", "fields": list(form.fields.keys())}
        )
        return JsonResponse(payload, status=status_code)

    return render(
        request,
        "accounts/register.html",
        {"form": form, "google_oauth_enabled": is_google_oauth_configured()},
        status=status_code,
    )


@require_http_methods(["GET", "POST"])
def register_rider_view(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return _default_login_redirect(request.user)

    form = RiderRegistrationForm(request.POST or None)
    status_code = 200
    if request.method == "POST":
        if form.is_valid():
            user = form.save()
            login(request, user)
            try:
                from apps.notifications.events import notify_welcome_user

                notify_welcome_user(user, role_label="Dispatch Rider")
            except Exception:
                pass
            messages.success(
                request,
                "Rider account created! Your profile is awaiting quick verification by restaurant staff.",
            )
            return redirect("delivery:rider-dashboard")
        status_code = 400

    if _wants_json(request):
        payload = (
            {"view": "register_rider", "errors": form.errors}
            if status_code == 400
            else {"view": "register_rider", "fields": list(form.fields.keys())}
        )
        return JsonResponse(payload, status=status_code)

    return render(
        request,
        "accounts/register_rider.html",
        {"form": form, "google_oauth_enabled": is_google_oauth_configured()},
        status=status_code,
    )


@require_http_methods(["GET", "POST"])
def login_view(request: HttpRequest) -> HttpResponse:
    next_url = _safe_next_url(request)

    if request.user.is_authenticated:
        if next_url and _next_allowed_for_user(request.user, next_url):
            return redirect(next_url)
        return _default_login_redirect(request.user)

    form = EmailOrUsernameLoginForm(request, data=request.POST or None)
    status_code = 200
    if request.method == "POST":
        if form.is_valid():
            guest_session_key = request.session.session_key
            user = form.get_user()
            login(request, user)
            from apps.orders.views import merge_guest_cart_into_user_cart

            merge_guest_cart_into_user_cart(guest_session_key, user)
            if next_url and _next_allowed_for_user(user, next_url):
                return redirect(next_url)
            return _default_login_redirect(user)
        status_code = 401

    if _wants_json(request):
        payload = (
            {"view": "login", "errors": form.errors}
            if status_code != 200
            else {"view": "login", "fields": ["identifier", "password"]}
        )
        return JsonResponse(payload, status=status_code)

    return render(
        request,
        "accounts/login.html",
        {
            "nav": "login",
            "form": form,
            "next": next_url,
            "google_oauth_enabled": is_google_oauth_configured(),
        },
        status=status_code,
    )


@require_http_methods(["POST"])
def logout_view(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        logout(request)
        messages.info(request, "You have been signed out.")
    return redirect("accounts:login")


@login_required
@require_http_methods(["GET", "POST"])
def profile_view(request: HttpRequest) -> HttpResponse:
    user = request.user
    role = (getattr(user, "role", "") or "").upper()
    if (
        not _wants_json(request)
        and (role in ("ADMIN", "STAFF") or getattr(user, "is_superuser", False) or getattr(user, "is_staff", False))
    ):
        return redirect("dashboard:profile")

    customer_profile = None
    if user.is_customer:
        customer_profile, _ = CustomerProfile.objects.get_or_create(user=user)

    user_form = UserProfileUpdateForm(request.POST or None, instance=user)
    pref_form = (
        CustomerNotificationPreferencesForm(request.POST or None, instance=customer_profile)
        if customer_profile
        else None
    )

    status_code = 200
    if request.method == "POST":
        forms_valid = user_form.is_valid() and (pref_form.is_valid() if pref_form else True)
        if forms_valid:
            user_form.save()
            if pref_form:
                pref_form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("accounts:profile")
        status_code = 400

    if _wants_json(request):
        return JsonResponse({"user": UserSerializer(user).data}, status=status_code)

    return render(
        request,
        "accounts/profile.html",
        {
            "nav": "profile",
            "user_form": user_form,
            "pref_form": pref_form,
            "addresses": user.addresses.all(),
            "passkeys": UserPasskey.objects.filter(user=user),
            "google_account": GoogleAccount.objects.filter(user=user).first(),
            "google_oauth_enabled": is_google_oauth_configured(),
        },
        status=status_code,
    )


@login_required
@require_http_methods(["GET", "POST"])
def address_list_create_view(request: HttpRequest) -> HttpResponse:
    form = AddressForm(request.POST or None)
    status_code = 200
    if request.method == "POST":
        if form.is_valid():
            address = form.save(commit=False)
            address.user = request.user
            if address.latitude is None or address.longitude is None:
                from apps.core.maps import MapsFacade

                coords = MapsFacade.geocode_address(
                    ", ".join(p for p in (address.line1, address.city, address.state, address.country) if p)
                )
                if coords:
                    address.latitude, address.longitude = coords
            address.save()
            messages.success(request, "Delivery address saved.")
            return redirect("accounts:addresses")
        status_code = 400

    addresses = request.user.addresses.all()
    if _wants_json(request):
        return JsonResponse(
            {"addresses": AddressSerializer(addresses, many=True).data},
            status=status_code,
        )

    return render(
        request,
        "accounts/addresses.html",
        {"nav": "addresses", "form": form, "addresses": addresses},
        status=status_code,
    )


@login_required
@require_http_methods(["GET", "POST"])
def address_edit_view(request: HttpRequest, pk: int) -> HttpResponse:
    address = get_object_or_404(Address, pk=pk, user=request.user)
    form = AddressForm(request.POST or None, instance=address)
    status_code = 200
    if request.method == "POST":
        if form.is_valid():
            updated = form.save(commit=False)
            updated.user = request.user
            updated.save()
            messages.success(request, "Delivery address updated.")
            return redirect("accounts:addresses")
        status_code = 400

    if _wants_json(request):
        payload = {"address": AddressSerializer(address).data}
        if status_code == 400:
            payload["errors"] = form.errors
        return JsonResponse(payload, status=status_code)

    return render(
        request,
        "accounts/address_edit.html",
        {"nav": "addresses", "form": form, "address": address},
        status=status_code,
    )


@login_required
@require_http_methods(["POST"])
def address_delete_view(request: HttpRequest, pk: int) -> HttpResponse:
    address = get_object_or_404(Address, pk=pk, user=request.user)
    was_default = address.is_default
    address.delete()
    if was_default:
        next_addr = Address.objects.filter(user=request.user).order_by("-updated_at").first()
        if next_addr:
            set_default_address(request.user, next_addr.pk)
        else:
            CustomerProfile.objects.filter(user=request.user).update(default_address=None)
    messages.success(request, "Delivery address removed.")
    return redirect("accounts:addresses")


@login_required
@require_http_methods(["POST"])
def address_set_default_view(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(Address, pk=pk, user=request.user)
    set_default_address(request.user, pk)
    messages.success(request, "Default delivery address updated.")
    return redirect("accounts:addresses")
