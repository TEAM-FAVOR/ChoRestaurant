import pytest
from django.urls import reverse

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.urls_dev5")]

ADMIN_PAGES = ["dashboard:reports", "dashboard:promos", "dashboard:promo_create",
               "dashboard:campaigns", "dashboard:campaign_create", "dashboard:reviews"]
STAFF_PAGES = ["dashboard:staff_home"]


@pytest.mark.parametrize("name", ADMIN_PAGES + STAFF_PAGES)
def test_anonymous_goes_to_login(client, name):
    r = client.get(reverse(name))
    assert r.status_code == 302 and "login" in r["Location"]


@pytest.mark.parametrize("who", ["user", "rider"])
@pytest.mark.parametrize("name", ADMIN_PAGES + STAFF_PAGES)
def test_customers_and_riders_are_forbidden(client, request, who, name):
    client.force_login(request.getfixturevalue(who))
    assert client.get(reverse(name)).status_code == 403


@pytest.mark.parametrize("name", ADMIN_PAGES)
def test_staff_cannot_open_admin_pages(client, staff, name):
    client.force_login(staff)
    assert client.get(reverse(name)).status_code == 403


def test_staff_can_open_staff_page(client, staff):
    client.force_login(staff)
    assert client.get(reverse("dashboard:staff_home")).status_code == 200


@pytest.mark.parametrize("name", ADMIN_PAGES + STAFF_PAGES)
def test_admin_can_open_everything(client, admin_user, name):
    client.force_login(admin_user)
    assert client.get(reverse(name)).status_code == 200


def test_home_redirects_by_role(client, admin_user, staff):
    client.force_login(admin_user)
    assert client.get(reverse("dashboard:home")).url == reverse("dashboard:reports")
    client.force_login(staff)
    assert client.get(reverse("dashboard:home")).url == reverse("dashboard:staff_home")


def test_state_changing_urls_reject_get(client, admin_user):
    client.force_login(admin_user)
    assert client.get(reverse("dashboard:review_hide", args=[1])).status_code == 405
    assert client.get(reverse("dashboard:promo_toggle", args=[1])).status_code == 405


def test_staff_cannot_post_moderation(client, staff):
    client.force_login(staff)
    assert client.post(reverse("dashboard:review_hide", args=[1])).status_code == 403