"""
Google OAuth 2.0 / OpenID Connect authentication for ChoRestaurant Customers & Riders.
Allows customers and delivery riders to sign in or create an account with their Gmail.
Admin and Staff accounts remain strictly password-authenticated.
"""
import hmac
import re
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET

from .models import CustomerProfile, GoogleAccount, RiderProfile, User, UserRole

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_TIMEOUT_SECONDS = 10
ALLOWED_GOOGLE_ROLES = (UserRole.CUSTOMER, UserRole.RIDER)


def is_google_oauth_configured() -> bool:
    return bool(
        getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "").strip()
        and getattr(settings, "GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    )


def _google_redirect_uri(request: HttpRequest) -> str:
    configured = getattr(settings, "GOOGLE_OAUTH_REDIRECT_URI", "").strip()
    if configured:
        return configured
    return request.build_absolute_uri(reverse("accounts:google-callback"))


def _safe_next_url(request: HttpRequest, candidate: str) -> str:
    candidate = (candidate or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return ""


def _generate_unique_username(email: str) -> str:
    local_part = (email.split("@")[0] if "@" in email else "cho_user").lower()
    base = re.sub(r"[^a-z0-9_]", "_", local_part).strip("_") or "cho_user"
    base = base[:24]
    candidate = base
    suffix = 1
    while User.objects.filter(username__iexact=candidate).exists():
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _role_home_url(user: User) -> str:
    if user.role == UserRole.RIDER:
        return reverse("delivery:rider-dashboard")
    return reverse("home")


def _next_allowed_for_user(user: User, next_url: str) -> bool:
    if not next_url:
        return False
    if next_url.startswith("/dashboard") or next_url.startswith("/admin"):
        return False
    if next_url.startswith("/delivery/rider") and user.role != UserRole.RIDER:
        return False
    return True


@require_GET
def google_login_start(request: HttpRequest) -> HttpResponse:
    if not is_google_oauth_configured():
        messages.info(
            request,
            "Google Sign-In is not configured yet. Add GOOGLE_OAUTH_CLIENT_ID and GOOGLE_OAUTH_CLIENT_SECRET in .env.",
        )
        return redirect("accounts:login")

    requested_role = (request.GET.get("role") or UserRole.CUSTOMER).strip().upper()
    if requested_role not in ALLOWED_GOOGLE_ROLES:
        requested_role = UserRole.CUSTOMER

    next_url = _safe_next_url(request, request.GET.get("next", ""))
    state = secrets.token_urlsafe(32)
    request.session["google_oauth_state"] = state
    request.session["google_oauth_role"] = requested_role
    request.session["google_oauth_next"] = next_url

    params = {
        "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
        "redirect_uri": _google_redirect_uri(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    }
    return redirect(f"{GOOGLE_AUTH_URL}?{urlencode(params)}")


@require_GET
def google_login_callback(request: HttpRequest) -> HttpResponse:
    if not is_google_oauth_configured():
        messages.error(request, "Google Sign-In is not configured.")
        return redirect("accounts:login")

    if request.GET.get("error"):
        messages.info(request, "Google sign-in was cancelled.")
        return redirect("accounts:login")

    returned_state = (request.GET.get("state") or "").strip()
    expected_state = request.session.pop("google_oauth_state", "")
    requested_role = request.session.pop("google_oauth_role", UserRole.CUSTOMER)
    next_url = request.session.pop("google_oauth_next", "")
    code = (request.GET.get("code") or "").strip()

    if not returned_state or not expected_state or not hmac.compare_digest(returned_state, expected_state):
        messages.error(request, "Google sign-in session expired or failed security verification. Please try again.")
        return redirect("accounts:login")

    if not code:
        messages.error(request, "Google did not return an authorization code.")
        return redirect("accounts:login")

    try:
        token_resp = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_OAUTH_CLIENT_ID,
                "client_secret": settings.GOOGLE_OAUTH_CLIENT_SECRET,
                "redirect_uri": _google_redirect_uri(request),
                "grant_type": "authorization_code",
            },
            timeout=GOOGLE_TIMEOUT_SECONDS,
        )
        token_resp.raise_for_status()
        access_token = token_resp.json().get("access_token", "")
        if not access_token:
            raise RuntimeError("Missing access_token from Google.")

        userinfo_resp = requests.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=GOOGLE_TIMEOUT_SECONDS,
        )
        userinfo_resp.raise_for_status()
        profile = userinfo_resp.json()
    except Exception:
        messages.error(request, "Could not complete Google sign-in right now. Please try again.")
        return redirect("accounts:login")

    google_sub = str(profile.get("sub") or "").strip()
    email = str(profile.get("email") or "").strip().lower()
    email_verified = bool(profile.get("email_verified", False))
    first_name = str(profile.get("given_name") or "").strip()[:150]
    last_name = str(profile.get("family_name") or "").strip()[:150]
    picture_url = str(profile.get("picture") or "").strip()[:500]

    if not google_sub or not email or not email_verified:
        messages.error(request, "Your Google account must have a verified email address to sign in.")
        return redirect("accounts:login")

    if requested_role not in ALLOWED_GOOGLE_ROLES:
        requested_role = UserRole.CUSTOMER

    created_new = False
    with transaction.atomic():
        linked = GoogleAccount.objects.select_related("user").filter(google_sub=google_sub).first()
        user = linked.user if linked else User.objects.filter(email__iexact=email).first()

        if user is not None:
            if user.role not in ALLOWED_GOOGLE_ROLES or user.is_superuser or user.is_staff:
                messages.error(
                    request,
                    "Google Sign-In is only enabled for Customer and Rider accounts. Staff and Admins must sign in with password.",
                )
                return redirect("accounts:login")
            if not user.is_active:
                messages.error(request, "This account is currently deactivated. Contact ChoRestaurant support.")
                return redirect("accounts:login")
            if not user.is_email_verified:
                user.is_email_verified = True
                user.save(update_fields=["is_email_verified", "updated_at"])
            GoogleAccount.objects.update_or_create(
                user=user,
                defaults={
                    "google_sub": google_sub,
                    "email": email,
                    "picture_url": picture_url,
                },
            )
        else:
            created_new = True
            user = User(
                username=_generate_unique_username(email),
                email=email,
                first_name=first_name,
                last_name=last_name,
                role=requested_role,
                is_email_verified=True,
                is_active=True,
            )
            user.set_unusable_password()
            user.save()
            if requested_role == UserRole.RIDER:
                RiderProfile.objects.get_or_create(
                    user=user,
                    defaults={"is_available": True, "is_verified": False},
                )
            else:
                CustomerProfile.objects.get_or_create(user=user)
            GoogleAccount.objects.create(
                user=user,
                google_sub=google_sub,
                email=email,
                picture_url=picture_url,
            )

    guest_session_key = request.session.session_key
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    if user.role == UserRole.CUSTOMER:
        from apps.orders.views import merge_guest_cart_into_user_cart

        merge_guest_cart_into_user_cart(guest_session_key, user)

    if created_new:
        try:
            from apps.notifications.events import notify_welcome_user

            role_label = "Dispatch Rider" if user.role == UserRole.RIDER else "Customer"
            notify_welcome_user(user, role_label=role_label)
        except Exception:
            pass
        if user.role == UserRole.RIDER:
            messages.success(
                request,
                "Rider account created with Google! Complete your phone & vehicle details in your profile while awaiting staff verification.",
            )
        else:
            messages.success(request, "Welcome to ChoRestaurant! Signed in with Google.")
    else:
        messages.success(request, f"Welcome back, {user.first_name or user.username}!")

    return redirect(next_url if _next_allowed_for_user(user, next_url) else _role_home_url(user))
