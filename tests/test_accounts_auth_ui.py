import pytest
from django.urls import reverse

pytestmark = [pytest.mark.django_db]


def test_login_page_renders_glassmorphism_template(client):
    resp = client.get(reverse("accounts:login"))
    assert resp.status_code == 200
    assert "accounts/login.html" in [t.name for t in resp.templates]
    assert b"glass-system.css" in resp.content
    assert b"auth.css" in resp.content
    assert b"Foundation Home" not in resp.content


def test_login_invalid_credentials_returns_401_with_error(client, admin_user):
    resp = client.post(
        reverse("accounts:login"),
        {"identifier": admin_user.username, "password": "wrong-password"},
    )
    assert resp.status_code == 401
    assert b"Invalid username/email or password." in resp.content


def test_login_redirects_admin_and_staff_to_dashboard(client, admin_user, staff):
    resp = client.post(
        reverse("accounts:login"),
        {"identifier": admin_user.username, "password": "pass12345"},
    )
    assert resp.status_code == 302
    assert resp["Location"] == reverse("dashboard:home")

    client.post(reverse("accounts:logout"))

    resp_staff = client.post(
        reverse("accounts:login"),
        {"identifier": staff.email, "password": "pass12345"},
    )
    assert resp_staff.status_code == 302
    assert resp_staff["Location"] == reverse("dashboard:home")


def test_login_redirects_rider_and_customer_to_role_home(client, rider, user):
    resp_rider = client.post(
        reverse("accounts:login"),
        {"identifier": rider.username, "password": "pass12345"},
    )
    assert resp_rider.status_code == 302
    assert resp_rider["Location"] == reverse("delivery:rider-dashboard")

    client.post(reverse("accounts:logout"))

    resp_cust = client.post(
        reverse("accounts:login"),
        {"identifier": user.username, "password": "pass12345"},
    )
    assert resp_cust.status_code == 302
    assert resp_cust["Location"] == reverse("accounts:profile")


def test_login_respects_safe_next_and_blocks_external_open_redirect(client, admin_user):
    resp = client.post(
        reverse("accounts:login") + "?next=/dashboard/orders/board/",
        {"identifier": admin_user.username, "password": "pass12345"},
    )
    assert resp.status_code == 302
    assert resp["Location"] == "/dashboard/orders/board/"

    client.post(reverse("accounts:logout"))

    resp_evil = client.post(
        reverse("accounts:login") + "?next=https://evil.example/phish",
        {"identifier": admin_user.username, "password": "pass12345"},
    )
    assert resp_evil.status_code == 302
    assert resp_evil["Location"] == reverse("dashboard:home")


def test_logout_requires_post_and_clears_session(client, admin_user):
    client.force_login(admin_user)
    assert client.get(reverse("accounts:logout")).status_code == 405
    resp = client.post(reverse("accounts:logout"))
    assert resp.status_code == 302
    assert resp["Location"] == reverse("accounts:login")
    assert client.get(reverse("dashboard:reports")).status_code == 302


def test_register_profile_and_addresses_render_templates(client):
    reg_get = client.get(reverse("accounts:register"))
    assert reg_get.status_code == 200
    assert "accounts/register.html" in [t.name for t in reg_get.templates]

    reg_post = client.post(
        reverse("accounts:register"),
        {
            "username": "new_cust",
            "email": "new_cust@example.com",
            "first_name": "Nana",
            "last_name": "Yaa",
            "phone": "+233240009999",
            "password1": "StrongPass123!",
            "password2": "StrongPass123!",
        },
    )
    assert reg_post.status_code == 302
    assert reg_post["Location"] == reverse("accounts:profile")

    prof = client.get(reverse("accounts:profile"))
    assert prof.status_code == 200
    assert "accounts/profile.html" in [t.name for t in prof.templates]

    addrs = client.get(reverse("accounts:addresses"))
    assert addrs.status_code == 200
    assert "accounts/addresses.html" in [t.name for t in addrs.templates]


def test_admin_profile_stays_inside_dashboard_without_customer_addresses(client, admin_user, user):
    client.force_login(admin_user)

    redirect_resp = client.get(reverse("accounts:profile"))
    assert redirect_resp.status_code == 302
    assert redirect_resp["Location"] == reverse("dashboard:profile")

    dash_prof = client.get(reverse("dashboard:profile"))
    assert dash_prof.status_code == 200
    assert "admin/dashboard/profile.html" in [t.name for t in dash_prof.templates]
    assert b"Account &amp; Security" in dash_prof.content
    assert b"Saved addresses" not in dash_prof.content

    update_resp = client.post(
        reverse("dashboard:profile"),
        {
            "action": "update_profile",
            "first_name": "Kwame",
            "last_name": "Admin",
            "email": admin_user.email,
            "phone": "+233240000111",
        },
    )
    assert update_resp.status_code == 302
    admin_user.refresh_from_db()
    assert admin_user.first_name == "Kwame" and admin_user.last_name == "Admin"

    client.force_login(user)
    assert client.get(reverse("dashboard:profile")).status_code == 403
