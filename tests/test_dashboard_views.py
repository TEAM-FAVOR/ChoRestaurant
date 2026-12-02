from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.promotions.models import Campaign, PromoCode
from apps.reviews.models import Review

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.urls_dev5")]


@pytest.fixture(autouse=True)
def use_mock_data(settings):
    settings.DASHBOARD_USE_MOCK = True


@pytest.fixture
def admin_client(client, admin_user):
    client.force_login(admin_user)
    return client


def promo_form(**over):
    data = {"code": "welcome10", "discount_type": "PERCENTAGE", "discount_value": "10",
            "min_order_amount": "0", "per_user_limit": "1", "valid_from": "2026-11-20T09:00",
            "is_active": "on"}
    data.update(over)
    return data


def make_review(user, order_id=1, visible=True, comment="Great jollof"):
    return Review.objects.create(order_id=order_id, customer=user, overall_rating="GOOD",
                                 food_rating="EXCELLENT", service_rating="OKAY", comment=comment,
                                 is_visible=visible)


def test_reports_page_uses_mock_data_and_defaults(admin_client):
    r = admin_client.get(reverse("dashboard:reports") + "?days=99&status=NOPE")
    assert r.status_code == 200 and r.context["days"] == 14 and r.context["status"] == ""
    assert b"sample data" in r.content


def test_reports_status_filter(admin_client):
    r = admin_client.get(reverse("dashboard:reports") + "?days=7&status=CANCELLED")
    assert r.status_code == 200 and r.context["summary"]["delivered"] == 0


def test_create_promo_code(admin_client):
    r = admin_client.post(reverse("dashboard:promo_create"), promo_form())
    assert r.status_code == 302
    assert PromoCode.objects.get().code == "WELCOME10"


def test_invalid_percentage_is_rejected(admin_client):
    r = admin_client.post(reverse("dashboard:promo_create"), promo_form(discount_value="150"))
    assert r.status_code == 200 and PromoCode.objects.count() == 0


def test_duplicate_code_is_rejected(admin_client):
    admin_client.post(reverse("dashboard:promo_create"), promo_form())
    r = admin_client.post(reverse("dashboard:promo_create"), promo_form(code="WELCOME10"))
    assert r.status_code == 200 and PromoCode.objects.count() == 1


def test_toggle_promo(admin_client):
    now = timezone.now()
    promo = PromoCode.objects.create(code="X1", discount_type="FIXED", discount_value=5,
                                     valid_from=now, valid_until=now + timedelta(days=1))
    admin_client.post(reverse("dashboard:promo_toggle", args=[promo.pk]))
    promo.refresh_from_db()
    assert promo.is_active is False


def test_promo_list_shows_status(admin_client):
    now = timezone.now()
    PromoCode.objects.create(code="OLD", discount_type="FIXED", discount_value=5,
                             valid_from=now - timedelta(days=5), valid_until=now - timedelta(days=1))
    r = admin_client.get(reverse("dashboard:promos"))
    assert b"OLD" in r.content and b"Expired" in r.content


def test_create_campaign_sets_owner_and_slug(admin_client, admin_user):
    r = admin_client.post(reverse("dashboard:campaign_create"), {
        "title": "Black Friday", "discount_type": "PERCENTAGE", "discount_value": "25",
        "start_date": "2026-11-27T00:00", "end_date": "2026-11-28T00:00", "is_active": "on"})
    assert r.status_code == 302
    c = Campaign.objects.get()
    assert c.slug == "black-friday" and c.created_by == admin_user


def test_campaign_end_before_start_rejected(admin_client):
    r = admin_client.post(reverse("dashboard:campaign_create"), {
        "title": "Bad", "discount_type": "FIXED", "discount_value": "5",
        "start_date": "2026-11-28T00:00", "end_date": "2026-11-27T00:00"})
    assert r.status_code == 200 and Campaign.objects.count() == 0


def test_hide_and_restore_review(admin_client, admin_user, user):
    review = make_review(user)
    admin_client.post(reverse("dashboard:review_hide", args=[review.pk]), {"reason": "Abusive"})
    review.refresh_from_db()
    assert not review.is_visible and review.hidden_by == admin_user and review.hidden_reason == "Abusive"
    admin_client.post(reverse("dashboard:review_restore", args=[review.pk]))
    review.refresh_from_db()
    assert review.is_visible and Review.objects.count() == 1


def test_review_filters(admin_client, user, other_user):
    make_review(user, 1, True, "shown comment")
    make_review(other_user, 2, False, "hidden comment")
    r = admin_client.get(reverse("dashboard:reviews") + "?state=hidden")
    assert b"hidden comment" in r.content and b"shown comment" not in r.content
    r = admin_client.get(reverse("dashboard:reviews") + "?state=visible")
    assert b"shown comment" in r.content and b"hidden comment" not in r.content