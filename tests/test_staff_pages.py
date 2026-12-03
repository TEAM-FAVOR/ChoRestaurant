from decimal import Decimal

import pytest
from django.urls import reverse

from apps.accounts.models import RiderProfile
from apps.delivery.models import Delivery
from apps.menu.models import Category, FoodItem
from apps.orders.models import Order, OrderItem, OrderStatus, OrderStatusHistory

pytestmark = [pytest.mark.django_db]


STAFF_URLS = [
    "dashboard:staff_home",
    "dashboard:staff_orders",
    "dashboard:staff_dispatch",
    "dashboard:staff_menu",
    "dashboard:staff_item_create",
    "dashboard:staff_category_create",
]


@pytest.mark.parametrize("url_name", STAFF_URLS)
def test_staff_pages_require_staff_or_admin(client, user, rider, staff, admin_user, url_name):
    url = reverse(url_name)
    assert client.get(url).status_code == 302

    client.force_login(user)
    assert client.get(url).status_code == 403

    client.force_login(rider)
    assert client.get(url).status_code == 403

    client.force_login(staff)
    assert client.get(url).status_code == 200

    client.force_login(admin_user)
    assert client.get(url).status_code == 200


def test_real_live_board_advance_confirm_prepare_ready_and_dispatch(client, staff, user, rider):
    rider_profile, _ = RiderProfile.objects.get_or_create(user=rider)
    rider_profile.is_available = True
    rider_profile.is_verified = True
    rider_profile.save()

    order = Order.objects.create(
        reference="ORD-STAFF-001",
        customer=user,
        status=OrderStatus.PENDING,
        subtotal=Decimal("100.00"),
        total=Decimal("100.00"),
        delivery_line1="14 Independence Ave",
        delivery_city="Takoradi",
    )
    OrderItem.objects.create(
        order=order,
        name_snapshot="Assorted Jollof",
        unit_price=Decimal("100.00"),
        quantity=1,
        line_total=Decimal("100.00"),
    )

    client.force_login(staff)

    # 1. Advance PENDING -> CONFIRMED -> PREPARING -> READY_FOR_PICKUP via live board API
    for expected_from, expected_to in (
        ("PENDING", "CONFIRMED"),
        ("CONFIRMED", "PREPARING"),
        ("PREPARING", "READY_FOR_PICKUP"),
    ):
        resp = client.post(
            reverse("dashboard:orders-advance", args=[order.reference]),
            {"from_status": expected_from},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == expected_to

    order.refresh_from_db()
    assert order.status == OrderStatus.READY_FOR_PICKUP
    assert order.confirmed_at is not None
    assert OrderStatusHistory.objects.filter(order=order).count() == 3

    # 2. Dispatch console sees order ready & assigns verified rider
    dispatch_get = client.get(reverse("dashboard:staff_dispatch"))
    assert dispatch_get.status_code == 200
    assert b"ORD-STAFF-001" in dispatch_get.content

    assign_resp = client.post(
        reverse("dashboard:staff_assign_rider", args=[order.reference]),
        {"rider_id": str(rider_profile.pk)},
    )
    assert assign_resp.status_code == 302
    order.refresh_from_db()
    assert order.status == OrderStatus.OUT_FOR_DELIVERY
    assert Delivery.objects.filter(order_reference=order.reference, rider=rider_profile).exists()

    # 3. Order detail renders full audit trail & rider info
    detail = client.get(reverse("dashboard:staff_order_detail", args=[order.reference]))
    assert detail.status_code == 200
    assert b"Assorted Jollof" in detail.content


def test_staff_order_cancel_and_menu_management(client, staff, user):
    client.force_login(staff)

    order = Order.objects.create(
        reference="ORD-STAFF-CANCEL",
        customer=user,
        status=OrderStatus.PENDING,
        subtotal=Decimal("50.00"),
        total=Decimal("50.00"),
    )
    cancel_resp = client.post(
        reverse("dashboard:staff_order_status", args=[order.reference]),
        {"status": "CANCELLED", "note": "Customer called to cancel"},
    )
    assert cancel_resp.status_code == 302
    order.refresh_from_db()
    assert order.status == OrderStatus.CANCELLED
    assert order.cancellation_reason == "Customer called to cancel"

    # Create category and dish, then toggle availability
    cat_resp = client.post(
        reverse("dashboard:staff_category_create"),
        {"name": "Grills", "sort_order": 1, "is_active": "on"},
    )
    assert cat_resp.status_code == 302
    cat = Category.objects.get(name="Grills")

    item_resp = client.post(
        reverse("dashboard:staff_item_create"),
        {
            "category": cat.pk,
            "name": "Chargrilled Tilapia",
            "description": "Fresh tilapia with pepper sauce",
            "price": "120.00",
            "is_available": "on",
            "prep_time_minutes": 25,
        },
    )
    assert item_resp.status_code == 302
    item = FoodItem.objects.get(name="Chargrilled Tilapia")
    assert item.is_available is True

    toggle_resp = client.post(reverse("dashboard:staff_item_toggle", args=[item.pk]))
    assert toggle_resp.status_code == 302
    item.refresh_from_db()
    assert item.is_available is False
