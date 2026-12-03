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
    assert resp_cust["Location"] == reverse("home")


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
    assert reg_post["Location"] == reverse("home")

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


def test_rider_self_registration_creates_unverified_rider_and_opens_dashboard(client):
    from apps.accounts.models import RiderProfile, User, UserRole

    get_resp = client.get(reverse("accounts:register-rider"))
    assert get_resp.status_code == 200
    assert "accounts/register_rider.html" in [t.name for t in get_resp.templates]

    post_resp = client.post(
        reverse("accounts:register-rider"),
        {
            "first_name": "Yaw",
            "last_name": "Mensah",
            "username": "rider_yaw",
            "email": "yaw.rider@example.com",
            "phone": "+233241234567",
            "vehicle_type": "MOTORCYCLE",
            "plate_number": "wr-7788-26",
            "location_consent": "on",
            "password1": "StrongRider123!",
            "password2": "StrongRider123!",
        },
    )
    assert post_resp.status_code == 302
    assert post_resp["Location"] == reverse("delivery:rider-dashboard")

    rider_user = User.objects.get(username="rider_yaw")
    assert rider_user.role == UserRole.RIDER
    profile = RiderProfile.objects.get(user=rider_user)
    assert profile.vehicle_type == "MOTORCYCLE"
    assert profile.plate_number == "WR-7788-26"
    assert profile.location_consent is True
    assert profile.is_verified is False

    dash = client.get(reverse("delivery:rider-dashboard"))
    assert dash.status_code == 200
    assert b"Verification pending" in dash.content


def test_admin_only_can_add_and_toggle_staff_members(client, admin_user, staff, user, rider):
    from apps.accounts.models import User, UserRole

    for url_name in ("dashboard:team_list", "dashboard:staff_create"):
        client.logout()
        url = reverse(url_name)
        assert client.get(url).status_code == 302
        for forbidden_user in (user, rider, staff):
            client.force_login(forbidden_user)
            assert client.get(url).status_code == 403

    client.force_login(admin_user)
    assert client.get(reverse("dashboard:team_list")).status_code == 200
    assert client.get(reverse("dashboard:staff_create")).status_code == 200

    create_resp = client.post(
        reverse("dashboard:staff_create"),
        {
            "username": "chef_kojo",
            "email": "kojo@chorestaurant.com",
            "first_name": "Kojo",
            "last_name": "Appiah",
            "phone": "+233240009900",
            "role": UserRole.STAFF,
            "password1": "KitchenPass123!",
            "password2": "KitchenPass123!",
        },
    )
    assert create_resp.status_code == 302
    assert create_resp["Location"] == reverse("dashboard:team_list")

    created_staff = User.objects.get(username="chef_kojo")
    assert created_staff.role == UserRole.STAFF
    assert created_staff.is_active is True

    # Admin cannot deactivate themselves
    client.post(reverse("dashboard:staff_toggle", args=[admin_user.pk]))
    admin_user.refresh_from_db()
    assert admin_user.is_active is True

    # Admin can deactivate & reactivate another staff member
    client.post(reverse("dashboard:staff_toggle", args=[created_staff.pk]))
    created_staff.refresh_from_db()
    assert created_staff.is_active is False

    client.post(reverse("dashboard:staff_toggle", args=[created_staff.pk]))
    created_staff.refresh_from_db()
    assert created_staff.is_active is True

    # Newly created staff member can log in and is redirected to dashboard
    client.post(reverse("accounts:logout"))
    login_resp = client.post(
        reverse("accounts:login"),
        {"identifier": "chef_kojo", "password": "KitchenPass123!"},
    )
    assert login_resp.status_code == 302
    assert login_resp["Location"] == reverse("dashboard:home")
