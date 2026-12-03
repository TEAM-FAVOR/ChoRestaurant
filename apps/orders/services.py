"""
Order lifecycle service (apps.orders.services).
Handles validated order status transitions, role authorization, timestamp updates,
and immutable OrderStatusHistory audit trail writes.
Used by the Staff Live Order Board, Staff Order Management, and Rider Dispatch.
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.permissions import ROLE_ADMIN, ROLE_RIDER, ROLE_STAFF, user_has_role
from apps.orders.models import Order, OrderStatus, OrderStatusHistory


class InvalidOrderTransition(ValidationError):
    """Raised when an order cannot move to the requested status."""


ALLOWED_ORDER_TRANSITIONS = {
    OrderStatus.PENDING: (OrderStatus.CONFIRMED, OrderStatus.CANCELLED),
    OrderStatus.CONFIRMED: (OrderStatus.PREPARING, OrderStatus.CANCELLED),
    OrderStatus.PREPARING: (OrderStatus.READY_FOR_PICKUP, OrderStatus.CANCELLED),
    OrderStatus.READY_FOR_PICKUP: (
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
        OrderStatus.CANCELLED,
    ),
    OrderStatus.OUT_FOR_DELIVERY: (OrderStatus.DELIVERED, OrderStatus.CANCELLED),
    OrderStatus.DELIVERED: (),
    OrderStatus.CANCELLED: (),
}


def _assert_can_transition(actor, new_status: str) -> None:
    if actor is None or not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Authentication is required to update order status.")
    if user_has_role(actor, ROLE_STAFF, ROLE_ADMIN):
        return
    if user_has_role(actor, ROLE_RIDER) and new_status in (
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
    ):
        return
    raise PermissionDenied("You do not have permission to perform this order transition.")


@transaction.atomic
def update_order_status(*, order: Order, new_status: str, actor, note: str = "") -> Order:
    """Validate and apply an order status change, writing an immutable history record."""
    if new_status not in OrderStatus.values:
        raise InvalidOrderTransition(f"Unknown order status: {new_status}")

    _assert_can_transition(actor, new_status)

    current = order.status
    allowed = ALLOWED_ORDER_TRANSITIONS.get(current, ())
    if new_status not in allowed:
        raise InvalidOrderTransition(
            f"Cannot transition order {order.reference} from {current} to {new_status}."
        )

    now = timezone.now()
    order.status = new_status
    update_fields = ["status", "updated_at"]

    if new_status == OrderStatus.CONFIRMED and order.confirmed_at is None:
        order.confirmed_at = now
        update_fields.append("confirmed_at")
    elif new_status == OrderStatus.DELIVERED:
        order.delivered_at = now
        update_fields.append("delivered_at")
    elif new_status == OrderStatus.CANCELLED:
        order.cancelled_at = now
        update_fields.append("cancelled_at")
        if note:
            order.cancellation_reason = note
            update_fields.append("cancellation_reason")

    order.save(update_fields=update_fields)
    OrderStatusHistory.objects.create(
        order=order,
        status=new_status,
        changed_by=actor if getattr(actor, "is_authenticated", False) else None,
        note=note or f"Status updated from {current} to {new_status}.",
    )

    def _dispatch_notification():
        try:
            from apps.notifications.events import notify_order_event

            notify_order_event(
                user=order.customer,
                order_reference=order.reference,
                status=new_status,
                message=(
                    f"Order {order.reference} is now {order.get_status_display().lower()}."
                    + (f" {note}" if note else "")
                ),
            )
        except Exception:
            pass

    transaction.on_commit(_dispatch_notification)
    return order
