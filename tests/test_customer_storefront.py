from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Address
from apps.menu.models import Category, FoodItem
from apps.orders.models import Order, OrderStatus
from apps.promotions.models import DiscountType, PromoCode
from apps.reviews.models import Review

pytestmark = [pytest.mark.django_db]


@pytest.fixture
def sample_dish(db):
    cat = Category.objects.create(name="Rice Dishes")
    return FoodItem.objects.create(
        category=cat,
        name="Jollof Rice & Grilled Chicken",
        description="Smoky Ghanaian jollof served with spicy grilled chicken.",
        price=Decimal("75.00"),
        is_available=True,
        is_featured=True,
        prep_time_minutes=20,
    )


def test_storefront_home_menu_category_and_dish_render_customer_templates(client, sample_dish):
    home = client.get(reverse("home"))
    assert home.status_code == 200
    assert "customer/home.html" in [t.name for t in home.templates]
    assert b"Jollof Rice" in home.content

    menu = client.get(reverse("menu:menu-list"))
    assert menu.status_code == 200
    assert "customer/menu_list.html" in [t.name for t in menu.templates]

    cat = client.get(reverse("menu:category-detail", args=[sample_dish.category.slug]))
    assert cat.status_code == 200
    assert "customer/category_detail.html" in [t.name for t in cat.templates]

    detail = client.get(reverse("menu:food-detail", args=[sample_dish.slug]))
    assert detail.status_code == 200
    assert "customer/food_detail.html" in [t.name for t in detail.templates]


def test_full_customer_cart_checkout_promo_and_review_flow(client, user, sample_dish):
    # 1. Guest adds item to cart before logging in
    add_resp = client.post(reverse("orders:cart-add", args=[sample_dish.pk]), {"quantity": 2})
    assert add_resp.status_code == 302

    cart_resp = client.get(reverse("orders:cart"))
    assert cart_resp.status_code == 200
    assert b"Jollof Rice" in cart_resp.content

    # 2. Customer signs in -> lands on storefront, guest cart merges automatically
    login_resp = client.post(
        reverse("accounts:login"),
        {"identifier": user.username, "password": "pass12345"},
    )
    assert login_resp.status_code == 302
    assert login_resp["Location"] == reverse("home")

    # Create a saved address and an active promo code
    addr = Address.objects.create(
        user=user,
        label="Home",
        line1="14 Independence Ave",
        city="Takoradi",
        state="Greater Takoradi",
        latitude=Decimal("5.573100"),
        longitude=Decimal("-0.196900"),
        is_default=True,
    )
    now = timezone.now()
    promo = PromoCode.objects.create(
        code="CHO10",
        discount_type=DiscountType.PERCENTAGE,
        discount_value=Decimal("10.00"),
        valid_from=now - timedelta(days=1),
        valid_until=now + timedelta(days=7),
        is_active=True,
    )

    # 3. Checkout with promo code
    checkout_get = client.get(reverse("orders:checkout"))
    assert checkout_get.status_code == 200

    checkout_post = client.post(
        reverse("orders:checkout"),
        {
            "address_id": str(addr.pk),
            "payment_method": "CASH",
            "promo_code": "cho10",
            "notes": "Call at gate",
        },
    )
    assert checkout_post.status_code == 302
    order = Order.objects.get(customer=user)
    assert order.subtotal == Decimal("150.00")
    assert order.discount_total == Decimal("15.00")
    assert order.items.count() == 1
    assert order.status_history.count() == 1
    promo.refresh_from_db()
    assert promo.used_count == 1

    # 4. Order list and detail render cleanly
    assert client.get(reverse("orders:order-list")).status_code == 200
    detail = client.get(reverse("orders:order-detail", args=[order.reference]))
    assert detail.status_code == 200
    assert order.reference.encode() in detail.content

    # 5. Once delivered, customer can submit a review
    order.status = OrderStatus.DELIVERED
    order.save(update_fields=["status"])
    rev_post = client.post(
        reverse("orders:order-review", args=[order.reference]),
        {
            "overall_rating": "EXCELLENT",
            "food_rating": "EXCELLENT",
            "service_rating": "GOOD",
            "comment": "Best jollof in Takoradi!",
        },
    )
    assert rev_post.status_code == 302
    assert Review.objects.filter(order_id=order.pk, customer=user).exists()
