"""
Customer storefront Cart, Checkout, Order History, and Order Review views
(mounted at /orders/). Integrates Dev 1 (menu, addresses, delivery fee),
Dev 3 (Cart, Order, OrderItem, OrderStatusHistory), Dev 4 (Delivery tracking),
and Dev 5 (PromoCode validation/redemption & Review submission).
"""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import Address
from apps.core.maps import MapsFacade
from apps.core.models import DeliveryFeeMode, RestaurantSettings
from apps.core.utils import quantize_money
from apps.delivery.models import Delivery
from apps.menu.models import FoodItem
from apps.orders.models import Cart, CartItem, Order, OrderItem, OrderStatus, OrderStatusHistory, PaymentMethod
from apps.promotions import services as promo_services
from apps.reviews import services as review_services
from apps.reviews.models import Rating, Review

ZERO = Decimal("0.00")

PROGRESS_STEPS = [
    (OrderStatus.PENDING, "Placed"),
    (OrderStatus.CONFIRMED, "Confirmed"),
    (OrderStatus.PREPARING, "Preparing"),
    (OrderStatus.READY_FOR_PICKUP, "Ready"),
    (OrderStatus.OUT_FOR_DELIVERY, "On the way"),
    (OrderStatus.DELIVERED, "Delivered"),
]


def _ensure_session_key(request: HttpRequest) -> str:
    if not request.session.session_key:
        request.session.create()
    return request.session.session_key


def merge_guest_cart_into_user_cart(session_key: str | None, user) -> None:
    """Merge any anonymous session cart into the authenticated user's cart."""
    if not session_key or not user or not getattr(user, "is_authenticated", False):
        return
    guest_cart = Cart.objects.filter(session_key=session_key, user__isnull=True).first()
    if guest_cart is None:
        return
    user_cart, _ = Cart.objects.get_or_create(user=user)
    if guest_cart.pk == user_cart.pk:
        return
    for g_item in guest_cart.items.select_related("fooditem"):
        existing = CartItem.objects.filter(cart=user_cart, fooditem=g_item.fooditem).first()
        if existing:
            existing.quantity = min(99, existing.quantity + g_item.quantity)
            existing.unit_price = g_item.fooditem.price
            existing.save()
        else:
            CartItem.objects.create(
                cart=user_cart,
                fooditem=g_item.fooditem,
                quantity=g_item.quantity,
                unit_price=g_item.fooditem.price,
            )
    guest_cart.delete()


def _get_or_create_cart(request: HttpRequest) -> Cart:
    if request.user.is_authenticated:
        merge_guest_cart_into_user_cart(request.session.session_key, request.user)
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart

    session_key = _ensure_session_key(request)
    cart, _ = Cart.objects.get_or_create(session_key=session_key, user__isnull=True)
    return cart


def _get_existing_cart(request: HttpRequest) -> Cart | None:
    if request.user.is_authenticated:
        return Cart.objects.filter(user=request.user).first()
    session_key = request.session.session_key
    if not session_key:
        return None
    return Cart.objects.filter(session_key=session_key, user__isnull=True).first()


def _parse_pinned_coords(lat_raw: str, lng_raw: str) -> tuple[Decimal, Decimal] | None:
    try:
        if not lat_raw or not lng_raw:
            return None
        lat = Decimal(str(lat_raw).strip()).quantize(Decimal("0.000001"))
        lng = Decimal(str(lng_raw).strip()).quantize(Decimal("0.000001"))
        if Decimal("-90") <= lat <= Decimal("90") and Decimal("-180") <= lng <= Decimal("180"):
            return lat, lng
    except Exception:
        return None
    return None


def _calculate_delivery_fee(
    subtotal: Decimal,
    address: Address | None = None,
    fallback_address_text: str = "",
    pinned_coords: tuple[Decimal, Decimal] | None = None,
) -> tuple[Decimal, bool]:
    """Return (delivery_fee, needs_manual_review) using RestaurantSettings + MapsFacade."""
    settings_obj = RestaurantSettings.get_solo()
    if settings_obj.free_delivery_threshold and subtotal >= settings_obj.free_delivery_threshold:
        return ZERO, False

    if settings_obj.delivery_fee_mode == DeliveryFeeMode.FLAT:
        return quantize_money(settings_obj.flat_delivery_fee), False

    lat = pinned_coords[0] if pinned_coords else (address.latitude if address else None)
    lng = pinned_coords[1] if pinned_coords else (address.longitude if address else None)
    if (lat is None or lng is None) and fallback_address_text:
        coords = MapsFacade.geocode_address(fallback_address_text)
        if coords:
            lat, lng = coords

    if lat is not None and lng is not None:
        route = MapsFacade.evaluate_destination(lat, lng)
        extra_km = max(Decimal("0.00"), route.distance_km - settings_obj.base_distance_km)
        fee = settings_obj.base_delivery_fee + (extra_km * settings_obj.per_km_fee)
        return quantize_money(fee), False

    return quantize_money(settings_obj.flat_delivery_fee), True


def _notify_order_placed(user, order_reference: str, formatted_total: str) -> None:
    try:
        from apps.notifications.events import notify_order_event

        notify_order_event(
            user=user,
            order_reference=order_reference,
            status="PLACED",
            message=f"We received your order {order_reference} ({formatted_total}). Our kitchen will confirm it shortly.",
            notify_staff=True,
        )
    except Exception:
        pass


def _safe_redirect(request: HttpRequest, fallback: str) -> HttpResponse:
    candidate = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(candidate)
    return redirect(fallback)


@require_GET
def cart_view(request: HttpRequest) -> HttpResponse:
    cart = _get_or_create_cart(request) if request.user.is_authenticated else _get_existing_cart(request)
    items = list(cart.items.select_related("fooditem", "fooditem__category")) if cart else []
    subtotal = quantize_money(sum((i.line_total for i in items), ZERO))
    total_items = sum(i.quantity for i in items)
    default_addr = (
        request.user.addresses.filter(is_default=True).first()
        if request.user.is_authenticated
        else None
    )
    estimated_fee = _calculate_delivery_fee(subtotal, default_addr)[0] if items else ZERO
    return render(
        request,
        "customer/cart.html",
        {
            "nav": "cart",
            "cart_items": items,
            "total_items": total_items,
            "subtotal": subtotal,
            "estimated_fee": estimated_fee,
            "estimated_total": quantize_money(subtotal + estimated_fee),
        },
    )


@require_POST
def cart_add_view(request: HttpRequest, item_id: int) -> HttpResponse:
    food = get_object_or_404(FoodItem.objects.available(), pk=item_id)
    try:
        qty = max(1, min(20, int(request.POST.get("quantity", 1))))
    except (TypeError, ValueError):
        qty = 1

    cart = _get_or_create_cart(request)
    cart_item, created = CartItem.objects.get_or_create(
        cart=cart,
        fooditem=food,
        defaults={"quantity": qty, "unit_price": food.price},
    )
    if not created:
        cart_item.quantity = min(99, cart_item.quantity + qty)
        cart_item.unit_price = food.price
        cart_item.save()

    messages.success(request, f"Added {qty} × {food.name} to your cart.")
    return _safe_redirect(request, "orders:cart")


@require_POST
def cart_update_view(request: HttpRequest, cart_item_id: int) -> HttpResponse:
    cart = _get_existing_cart(request)
    if cart is None:
        return redirect("orders:cart")
    cart_item = get_object_or_404(CartItem, pk=cart_item_id, cart=cart)
    try:
        qty = int(request.POST.get("quantity", 1))
    except (TypeError, ValueError):
        qty = 1

    if qty <= 0:
        cart_item.delete()
        messages.info(request, f"Removed {cart_item.fooditem.name} from your cart.")
    else:
        cart_item.quantity = min(99, qty)
        cart_item.save()
    return redirect("orders:cart")


@require_POST
def cart_remove_view(request: HttpRequest, cart_item_id: int) -> HttpResponse:
    cart = _get_existing_cart(request)
    if cart is None:
        return redirect("orders:cart")
    cart_item = get_object_or_404(CartItem, pk=cart_item_id, cart=cart)
    name = cart_item.fooditem.name
    cart_item.delete()
    messages.info(request, f"Removed {name} from your cart.")
    return redirect("orders:cart")


@login_required
@require_http_methods(["GET", "POST"])
def checkout_view(request: HttpRequest) -> HttpResponse:
    cart = _get_or_create_cart(request)
    items = list(cart.items.select_related("fooditem", "fooditem__category"))
    if not items:
        messages.info(request, "Your cart is empty. Add a dish before checking out.")
        return redirect("menu:menu-list")

    addresses = list(request.user.addresses.all())
    default_address = next((a for a in addresses if a.is_default), addresses[0] if addresses else None)
    subtotal = quantize_money(sum((i.line_total for i in items), ZERO))

    from apps.payments.services import is_paystack_configured

    default_pm = PaymentMethod.CARD if is_paystack_configured() else PaymentMethod.CASH
    form_values = {
        "delivery_line1": request.POST.get("delivery_line1", "").strip() if request.method == "POST" else "",
        "delivery_city": request.POST.get("delivery_city", "Takoradi").strip() if request.method == "POST" else "Takoradi",
        "delivery_lat": request.POST.get("delivery_lat", "").strip() if request.method == "POST" else (
            str(default_address.latitude) if default_address and default_address.latitude is not None else ""
        ),
        "delivery_lng": request.POST.get("delivery_lng", "").strip() if request.method == "POST" else (
            str(default_address.longitude) if default_address and default_address.longitude is not None else ""
        ),
        "payment_method": request.POST.get("payment_method", default_pm) if request.method == "POST" else default_pm,
        "promo_code": request.POST.get("promo_code", "").strip() if request.method == "POST" else "",
        "notes": request.POST.get("notes", "").strip() if request.method == "POST" else "",
    }
    pinned_coords = _parse_pinned_coords(form_values["delivery_lat"], form_values["delivery_lng"])

    selected_address = default_address
    if request.method == "POST":
        addr_id = request.POST.get("address_id", "").strip()
        if addr_id:
            selected_address = request.user.addresses.filter(pk=addr_id).first()
        else:
            selected_address = None

    fallback_addr_text = ", ".join(
        p for p in (form_values["delivery_line1"], form_values["delivery_city"], "Ghana") if p
    )
    delivery_fee, needs_manual_review = _calculate_delivery_fee(
        subtotal,
        selected_address,
        fallback_address_text=fallback_addr_text if selected_address is None else "",
        pinned_coords=pinned_coords if selected_address is None else None,
    )
    discount_total = ZERO

    if request.method == "POST":
        if selected_address is None and not form_values["delivery_line1"] and pinned_coords is None:
            messages.error(request, "Please select a saved address, enter your street address, or pin your location on the map.")
        else:
            payment_method = (
                form_values["payment_method"]
                if form_values["payment_method"] in PaymentMethod.values
                else PaymentMethod.CASH
            )
            promo_result = None
            if form_values["promo_code"]:
                promo_result = promo_services.validate_promo(
                    code=form_values["promo_code"],
                    subtotal=subtotal,
                    user=request.user,
                    delivery_fee=delivery_fee,
                )
                if not promo_result.valid:
                    messages.error(request, promo_result.message or "Promo code could not be applied.")
                    promo_result = None
                    # Re-render checkout with error
                    total = quantize_money(max(ZERO, subtotal + delivery_fee - discount_total))
                    return render(
                        request,
                        "customer/checkout.html",
                        {
                            "nav": "cart",
                            "cart_items": items,
                            "addresses": addresses,
                            "selected_address": selected_address,
                            "subtotal": subtotal,
                            "delivery_fee": delivery_fee,
                            "discount_total": discount_total,
                            "total": total,
                            "form_values": form_values,
                        },
                        status=400,
                    )
                discount_total = promo_result.discount

            total = quantize_money(max(ZERO, subtotal + delivery_fee - discount_total))

            with transaction.atomic():
                order_address = selected_address
                if order_address is None and pinned_coords is not None:
                    order_address = Address.objects.create(
                        user=request.user,
                        label=(form_values["delivery_line1"] or "Pinned Location")[:50],
                        line1=form_values["delivery_line1"] or "Pinned Takoradi Location",
                        city=form_values["delivery_city"] or "Takoradi",
                        state="Western Region",
                        country="Ghana",
                        latitude=pinned_coords[0],
                        longitude=pinned_coords[1],
                        is_default=not addresses,
                    )
                order = Order.objects.create(
                    customer=request.user,
                    address=order_address,
                    status=OrderStatus.PENDING,
                    payment_method=payment_method,
                    subtotal=subtotal,
                    discount_total=discount_total,
                    delivery_fee=delivery_fee,
                    total=total,
                    delivery_line1=(
                        selected_address.line1 if selected_address else form_values["delivery_line1"]
                    ),
                    delivery_city=(
                        selected_address.city if selected_address else form_values["delivery_city"] or "Takoradi"
                    ),
                    delivery_state=(
                        selected_address.state if selected_address else "Western Region"
                    ),
                    notes=form_values["notes"] or None,
                    needs_manual_review=needs_manual_review,
                )
                for c_item in items:
                    OrderItem.objects.create(
                        order=order,
                        fooditem=c_item.fooditem,
                        name_snapshot=c_item.fooditem.name,
                        unit_price=c_item.fooditem.price,
                        quantity=c_item.quantity,
                        line_total=quantize_money(c_item.fooditem.price * c_item.quantity),
                    )
                OrderStatusHistory.objects.create(
                    order=order,
                    status=OrderStatus.PENDING,
                    changed_by=request.user,
                    note="Order placed by customer.",
                )
                if promo_result and promo_result.valid:
                    promo_services.record_redemption(
                        code=promo_result.promo.code,
                        user=request.user,
                        order_id=order.pk,
                        discount_amount=discount_total,
                    )
                cart.items.all().delete()
                transaction.on_commit(
                    lambda ref=order.reference, cust=request.user, amt=order.formatted_total: _notify_order_placed(
                        cust, ref, amt
                    )
                )

            if payment_method == PaymentMethod.CARD and total > ZERO:
                from apps.payments.services import (
                    PaystackError,
                    initialize_paystack_payment,
                    is_paystack_configured,
                )

                if is_paystack_configured():
                    callback_url = request.build_absolute_uri(reverse("payments:paystack-callback"))
                    try:
                        payment = initialize_paystack_payment(order=order, callback_url=callback_url)
                        return redirect(payment.authorization_url)
                    except PaystackError as exc:
                        messages.warning(
                            request,
                            f"Order {order.reference} was placed, but Paystack checkout could not open right now ({exc}). Click 'Pay with Paystack' below to try again.",
                        )
                        return redirect("orders:order-detail", reference=order.reference)

            messages.success(request, f"Order {order.reference} placed successfully!")
            return redirect("orders:order-detail", reference=order.reference)

    total = quantize_money(max(ZERO, subtotal + delivery_fee - discount_total))
    return render(
        request,
        "customer/checkout.html",
        {
            "nav": "cart",
            "cart_items": items,
            "addresses": addresses,
            "selected_address": selected_address,
            "subtotal": subtotal,
            "delivery_fee": delivery_fee,
            "discount_total": discount_total,
            "total": total,
            "form_values": form_values,
        },
    )


@login_required
@require_GET
def order_list_view(request: HttpRequest) -> HttpResponse:
    orders = Order.objects.filter(customer=request.user).prefetch_related("items")
    return render(
        request,
        "customer/order_list.html",
        {"nav": "orders", "orders": orders},
    )


def _get_accessible_order(user, reference: str) -> Order:
    order = Order.objects.prefetch_related("items").filter(reference=reference).first()
    if order is None:
        raise Http404("Order not found.")
    if order.customer_id != user.pk and not (user.is_admin_role or user.is_restaurant_staff):
        raise Http404("Order not found.")
    return order


@login_required
@require_GET
def order_detail_view(request: HttpRequest, reference: str) -> HttpResponse:
    order = _get_accessible_order(request.user, reference)
    step_codes = [code for code, _ in PROGRESS_STEPS]
    current_idx = step_codes.index(order.status) if order.status in step_codes else -1
    status_steps = []
    for idx, (code, label) in enumerate(PROGRESS_STEPS):
        if current_idx == -1:
            state = "pending"
        elif idx < current_idx:
            state = "done"
        elif idx == current_idx:
            state = "current"
        else:
            state = "pending"
        status_steps.append({"code": code, "label": label, "state": state})

    has_delivery = Delivery.objects.filter(order_reference=order.reference).exists()
    existing_review = Review.objects.filter(order_id=order.pk).first()
    from apps.payments.models import Payment, PaymentStatus
    from apps.payments.services import is_paystack_configured

    latest_payment = Payment.objects.filter(order=order).first()
    is_paid = Payment.objects.filter(order=order, status=PaymentStatus.SUCCESS).exists()
    can_pay_online = (
        order.status not in (OrderStatus.CANCELLED, OrderStatus.DELIVERED)
        and not is_paid
        and order.total > ZERO
        and is_paystack_configured()
    )

    return render(
        request,
        "customer/order_detail.html",
        {
            "nav": "orders",
            "order": order,
            "status_steps": status_steps,
            "has_delivery": has_delivery,
            "existing_review": existing_review,
            "rating_choices": Rating.choices,
            "latest_payment": latest_payment,
            "is_paid": is_paid,
            "can_pay_online": can_pay_online,
        },
    )


@login_required
@require_POST
def order_review_view(request: HttpRequest, reference: str) -> HttpResponse:
    order = _get_accessible_order(request.user, reference)
    try:
        review_services.submit_review(
            user=request.user,
            order=order,
            overall_rating=request.POST.get("overall_rating", ""),
            food_rating=request.POST.get("food_rating", ""),
            service_rating=request.POST.get("service_rating", ""),
            comment=request.POST.get("comment", "").strip(),
        )
        messages.success(request, "Thank you! Your review has been submitted.")
    except review_services.ReviewError as exc:
        messages.error(request, str(exc))
    return redirect("orders:order-detail", reference=order.reference)
