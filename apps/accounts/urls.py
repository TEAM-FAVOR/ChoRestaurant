"""
Web URL routes for Accounts (mounted at /accounts/).
Owned by Developer 1.
"""
from django.urls import path

from . import google_auth, passkeys, views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register_view, name="register"),
    path("register/rider/", views.register_rider_view, name="register-rider"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("google/login/", google_auth.google_login_start, name="google-login"),
    path("google/callback/", google_auth.google_login_callback, name="google-callback"),
    path("passkeys/register/options/", passkeys.passkey_register_options, name="passkey-register-options"),
    path("passkeys/register/verify/", passkeys.passkey_register_verify, name="passkey-register-verify"),
    path("passkeys/<int:pk>/delete/", passkeys.passkey_delete, name="passkey-delete"),
    path("passkeys/login/options/", passkeys.passkey_login_options, name="passkey-login-options"),
    path("passkeys/login/verify/", passkeys.passkey_login_verify, name="passkey-login-verify"),
    path("profile/", views.profile_view, name="profile"),
    path("addresses/", views.address_list_create_view, name="addresses"),
    path("addresses/<int:pk>/edit/", views.address_edit_view, name="address-edit"),
    path("addresses/<int:pk>/delete/", views.address_delete_view, name="address-delete"),
    path(
        "addresses/<int:pk>/set-default/",
        views.address_set_default_view,
        name="address-set-default",
    ),
]
