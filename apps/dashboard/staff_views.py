"""
Staff & Kitchen Operations views (mounted under /dashboard/staff/...).
Accessible to STAFF and ADMIN roles via @role_required(*STAFF).
Provides:
  - Staff Order Management & Order Detail (advance status, cancel, inspect history)
  - Rider Dispatch Console (assign riders to ready orders, monitor deliveries, verify riders)
  - Menu & Availability Management (toggle availability, create/edit dishes & categories)
"""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps import dev5_adapter as adapter
from apps.accounts.models import RiderProfile
from apps.core.permissions import role_required
from apps.delivery import services as delivery_services
from apps.delivery.models import ACTIVE_STATUSES as ACTIVE_DELIVERY_STATUSES
from apps.delivery.models import Delivery
from apps.menu.forms import CategoryForm, FoodItemForm
from apps.menu.models import Category, FoodItem
from apps.menu.services import toggle_food_availability
from apps.orders import services as order_services
from apps.orders.models import Order, OrderStatus

STAFF = adapter.STAFF_AREA_ROLES


def _ctx(request, active, **extra):
    return {
        "active": active,
        "user_role": adapter.user_role(request.user),
        "currency": adapter.currency_code(),
        **extra,
    }


# ---------------------------------------------------------------------------
# Staff Orders Queue & Detail
# ---------------------------------------------------------------------------
@role_required(*STAFF)
@require_GET
def staff_orders(request):
    status_filter = request.GET.get("status", "").strip().upper()
    q = request.GET.get("q", "").strip()

    qs = Order.objects.select_related("customer").prefetch_related("items").order_by("-placed_at")
    if status_filter in OrderStatus.values:
        qs = qs.filter(status=status_filter)
    else:
        status_filter = ""

    if q:
        qs = qs.filter(
            Q(reference__icontains=q)
            | Q(customer__username__icontains=q)
            | Q(customer__first_name__icontains=q)
            | Q(customer__last_name__icontains=q)
            | Q(delivery_city__icontains=q)
        )

    counts = dict(
        Order.objects.values_list("status").annotate(n=Count("pk")).order_by()
    )
    status_tabs = [
        {"value": "", "label": "All", "count": sum(counts.values())},
        *[
            {"value": code, "label": label, "count": counts.get(code, 0)}
            for code, label in OrderStatus.choices
        ],
    ]

    orders = list(qs[:100])
    for order in orders:
        order.next_status = adapter.STAFF_NEXT_STATUS.get(order.status)
        order.next_label = adapter.STAFF_NEXT_LABEL.get(order.status)

    return render(
        request,
        "staff/orders.html",
        _ctx(
            request,
            "staff_orders",
            orders=orders,
            status_filter=status_filter,
            status_tabs=status_tabs,
            q=q,
        ),
    )


@role_required(*STAFF)
@require_GET
def staff_order_detail(request, reference):
    order = get_object_or_404(
        Order.objects.select_related("customer", "address").prefetch_related(
            "items", "status_history__changed_by"
        ),
        reference=reference,
    )
    delivery = Delivery.objects.select_related("rider__user").filter(order_reference=order.reference).first()
    available_riders = list(delivery_services.list_riders(available_only=True))
    allowed_next = order_services.ALLOWED_ORDER_TRANSITIONS.get(order.status, ())

    return render(
        request,
        "staff/order_detail.html",
        _ctx(
            request,
            "staff_orders",
            order=order,
            delivery=delivery,
            available_riders=available_riders,
            next_status=adapter.STAFF_NEXT_STATUS.get(order.status),
            next_label=adapter.STAFF_NEXT_LABEL.get(order.status),
            can_cancel=OrderStatus.CANCELLED in allowed_next,
            can_mark_delivered=OrderStatus.DELIVERED in allowed_next,
            can_dispatch=(
                order.status == OrderStatus.READY_FOR_PICKUP and delivery is None
            ),
        ),
    )


@role_required(*STAFF)
@require_POST
def staff_order_status(request, reference):
    order = get_object_or_404(Order, reference=reference)
    new_status = request.POST.get("status", "").strip().upper()
    note = request.POST.get("note", "").strip()[:250]

    try:
        order_services.update_order_status(
            order=order,
            new_status=new_status,
            actor=request.user,
            note=note,
        )
        messages.success(request, f"Order {order.reference} updated to {order.get_status_display()}.")
    except (order_services.InvalidOrderTransition, ValidationError, PermissionDenied) as exc:
        messages.error(request, str(exc))

    next_target = request.POST.get("next")
    if next_target == "list":
        return redirect("dashboard:staff_orders")
    return redirect("dashboard:staff_order_detail", reference=order.reference)


# ---------------------------------------------------------------------------
# Staff Rider Dispatch Console
# ---------------------------------------------------------------------------
@role_required(*STAFF)
@require_GET
def staff_dispatch(request):
    assigned_refs = set(Delivery.objects.values_list("order_reference", flat=True))
    ready_orders = list(
        Order.objects.select_related("customer", "address")
        .prefetch_related("items")
        .filter(status=OrderStatus.READY_FOR_PICKUP)
        .exclude(reference__in=assigned_refs)
        .order_by("placed_at")
    )
    active_deliveries = list(
        Delivery.objects.select_related("rider__user", "customer")
        .filter(status__in=ACTIVE_DELIVERY_STATUSES)
        .order_by("-assigned_at")
    )
    recent_deliveries = list(
        Delivery.objects.select_related("rider__user", "customer")
        .exclude(status__in=ACTIVE_DELIVERY_STATUSES)
        .order_by("-updated_at")[:15]
    )
    riders = list(RiderProfile.objects.select_related("user").order_by("-is_available", "-is_verified", "user__username"))
    available_riders = [r for r in riders if r.is_available and r.is_verified and r.user.is_active]

    return render(
        request,
        "staff/dispatch.html",
        _ctx(
            request,
            "staff_dispatch",
            ready_orders=ready_orders,
            active_deliveries=active_deliveries,
            recent_deliveries=recent_deliveries,
            riders=riders,
            available_riders=available_riders,
        ),
    )


@role_required(*STAFF)
@require_POST
def staff_assign_rider(request, reference):
    order = get_object_or_404(Order, reference=reference)
    rider_pk = request.POST.get("rider_id", "").strip() or None
    notes = request.POST.get("notes", "").strip()[:250]

    try:
        delivery = delivery_services.assign_delivery(
            order_reference=order.reference,
            order_id=order.pk,
            customer=order.customer,
            rider=int(rider_pk) if rider_pk else None,
            notes=notes,
            actor=request.user,
        )
        if order.status == OrderStatus.READY_FOR_PICKUP:
            order_services.update_order_status(
                order=order,
                new_status=OrderStatus.OUT_FOR_DELIVERY,
                actor=request.user,
                note=f"Assigned to rider {delivery.rider.user.get_full_name() or delivery.rider.user.username}.",
            )
        rider_name = delivery.rider.user.get_full_name() or delivery.rider.user.username
        messages.success(request, f"Assigned {rider_name} to {order.reference}.")
    except (ValidationError, PermissionDenied, ValueError) as exc:
        messages.error(request, str(exc))

    if request.POST.get("next") == "order":
        return redirect("dashboard:staff_order_detail", reference=order.reference)
    return redirect("dashboard:staff_dispatch")


@role_required(*STAFF)
@require_POST
def staff_rider_verify(request, pk):
    profile = get_object_or_404(RiderProfile.objects.select_related("user"), pk=pk)
    try:
        delivery_services.set_rider_verification(profile, not profile.is_verified, actor=request.user)
        try:
            from apps.notifications.events import notify_rider_verification

            notify_rider_verification(profile.user, is_verified=profile.is_verified)
        except Exception:
            pass
        state = "verified" if profile.is_verified else "unverified"
        messages.success(request, f"Rider {profile.user.username} is now {state}.")
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:staff_dispatch")


# ---------------------------------------------------------------------------
# Staff Menu & Availability Management
# ---------------------------------------------------------------------------
@role_required(*STAFF)
@require_GET
def staff_menu(request):
    category_slug = request.GET.get("category", "").strip()
    availability = request.GET.get("availability", "all").strip()
    q = request.GET.get("q", "").strip()

    categories = list(Category.objects.all().order_by("sort_order", "name"))
    qs = FoodItem.objects.select_related("category").order_by("category__sort_order", "name")

    if category_slug:
        qs = qs.filter(category__slug=category_slug)
    if availability == "available":
        qs = qs.filter(is_available=True)
    elif availability == "sold_out":
        qs = qs.filter(is_available=False)
    else:
        availability = "all"

    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q) | Q(category__name__icontains=q))

    items = list(qs)
    total_count = FoodItem.objects.count()
    available_count = FoodItem.objects.filter(is_available=True).count()
    sold_out_count = total_count - available_count

    return render(
        request,
        "staff/menu.html",
        _ctx(
            request,
            "staff_menu",
            categories=categories,
            items=items,
            selected_category=category_slug,
            availability=availability,
            q=q,
            total_count=total_count,
            available_count=available_count,
            sold_out_count=sold_out_count,
        ),
    )


@role_required(*STAFF)
@require_POST
def staff_item_toggle(request, pk):
    item = get_object_or_404(FoodItem, pk=pk)
    toggle_food_availability(request.user, item)
    status_word = "available" if item.is_available else "marked sold out"
    messages.success(request, f"{item.name} is now {status_word}.")
    return redirect("dashboard:staff_menu")


@role_required(*STAFF)
@require_http_methods(["GET", "POST"])
def staff_item_create(request):
    form = FoodItemForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        messages.success(request, f"Added dish '{item.name}' to the menu.")
        return redirect("dashboard:staff_menu")
    return render(
        request,
        "staff/menu_form.html",
        _ctx(
            request,
            "staff_menu",
            form=form,
            item=None,
            is_category=False,
            title="New menu item",
            back=reverse("dashboard:staff_menu"),
        ),
    )


@role_required(*STAFF)
@require_http_methods(["GET", "POST"])
def staff_item_edit(request, pk):
    item = get_object_or_404(FoodItem, pk=pk)
    form = FoodItemForm(request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, f"Saved changes to '{item.name}'.")
        return redirect("dashboard:staff_menu")
    return render(
        request,
        "staff/menu_form.html",
        _ctx(
            request,
            "staff_menu",
            form=form,
            item=item,
            is_category=False,
            title=f"Edit {item.name}",
            back=reverse("dashboard:staff_menu"),
        ),
    )


@role_required(*STAFF)
@require_http_methods(["GET", "POST"])
def staff_category_create(request):
    form = CategoryForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        cat = form.save()
        messages.success(request, f"Created category '{cat.name}'.")
        return redirect("dashboard:staff_menu")
    return render(
        request,
        "staff/menu_form.html",
        _ctx(
            request,
            "staff_menu",
            form=form,
            item=None,
            is_category=True,
            title="New menu category",
            back=reverse("dashboard:staff_menu"),
        ),
    )
