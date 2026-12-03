"""
Unified cross-app adapter for Developer 5 (dashboard, promotions, reviews).

Centralizes all model/field references to Developer 1 (User, menu),
Developer 3 (orders), and Developer 4 (delivery) so changes in those apps
only require updating this module.
"""
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError

# --- Dev 3: orders (aligned with apps/orders/models.py & docs/schema.sql) ----
ORDER_STATUSES = (
    "PENDING",
    "CONFIRMED",
    "PREPARING",
    "READY_FOR_PICKUP",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
)
PAYMENT_STATUSES = ("PENDING", "SUCCESS", "FAILED", "REFUNDED")
ORDER_DELIVERED_STATUS = "DELIVERED"
ORDER_CANCELLED_STATUS = "CANCELLED"
ORDER_OWNER_FIELD = "customer_id"
ORDER_STATUS_FIELD = "status"
ORDER_SUBTOTAL_FIELD = "subtotal"
ORDER_DELIVERY_FEE_FIELD = "delivery_fee"


def order_owner_id(order):
    return getattr(order, ORDER_OWNER_FIELD)


def order_status(order):
    return getattr(order, ORDER_STATUS_FIELD)


def order_is_delivered(order):
    return order_status(order) == ORDER_DELIVERED_STATUS


def order_subtotal(order):
    return Decimal(str(getattr(order, ORDER_SUBTOTAL_FIELD)))


def order_delivery_fee(order):
    return Decimal(str(getattr(order, ORDER_DELIVERY_FEE_FIELD)))


# --- Localization (Dev 1 confirmed: Ghana / GHS) -----------------------------
def currency_code():
    return getattr(settings, "DEFAULT_CURRENCY", getattr(settings, "CURRENCY_CODE", "GHS"))


# --- Roles (schema: accounts_user.role = CUSTOMER / STAFF / RIDER / ADMIN) ---
ROLE_ADMIN, ROLE_STAFF = "ADMIN", "STAFF"
DASHBOARD_ADMIN_ROLES = (ROLE_ADMIN,)          # reports, promotions, review moderation
STAFF_AREA_ROLES = (ROLE_STAFF, ROLE_ADMIN)    # staff order screens & live board


def user_role(user):
    """Dev 1's User.role if present, else fall back to Django's flags."""
    role = getattr(user, "role", None)
    if role:
        return str(role).upper()
    if getattr(user, "is_superuser", False):
        return ROLE_ADMIN
    if getattr(user, "is_staff", False):
        return ROLE_STAFF
    return "CUSTOMER"


def is_dashboard_user(user):
    """True for authenticated STAFF or ADMIN users."""
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return user_role(user) in STAFF_AREA_ROLES or bool(getattr(user, "is_staff", False))


def is_admin_user(user):
    """True for authenticated ADMIN users (or Django superusers)."""
    if not is_dashboard_user(user):
        return False
    return user_role(user) in DASHBOARD_ADMIN_ROLES or bool(getattr(user, "is_superuser", False))


# --- Lazy model lookups ------------------------------------------------------
ORDER_MODEL_LABEL = "orders.Order"
ORDERITEM_MODEL_LABEL = "orders.OrderItem"
HISTORY_MODEL_LABEL = "orders.OrderStatusHistory"
DELIVERY_MODEL_LABEL = "delivery.Delivery"

ORDER_MODEL = ("orders", "Order")
ORDER_ITEM_MODEL = ("orders", "OrderItem")
HISTORY_MODEL = ("orders", "OrderStatusHistory")
DELIVERY_MODEL = ("delivery", "Delivery")


def _model(label):
    try:
        return apps.get_model(label)
    except (LookupError, ValueError):
        return None


def order_model():
    return _model(ORDER_MODEL_LABEL)


def orderitem_model():
    return _model(ORDERITEM_MODEL_LABEL)


def order_item_model():
    return _model(ORDERITEM_MODEL_LABEL)


def history_model():
    return _model(HISTORY_MODEL_LABEL)


def delivery_model():
    return _model(DELIVERY_MODEL_LABEL)


# --- Field names for reporting & live order board ----------------------------
# orders_order
ORDER_PLACED_AT = "placed_at"
ORDER_TOTAL = "total"
ORDER_DISCOUNT = "discount_total"
ORDER_PAYMENT_METHOD = "payment_method"
ORDER_REFERENCE = "reference"
ORDER_CUSTOMER = "customer"
ORDER_CITY = "delivery_city"

# orders_orderitem
ITEM_ORDER = "order"
ITEM_FOOD = "fooditem"
ITEM_NAME = "name_snapshot"
ITEM_QUANTITY = "quantity"
ITEM_LINE_TOTAL = "line_total"

# orders_orderstatushistory
HISTORY_ORDER = "order"
HISTORY_STATUS = "status"
HISTORY_CREATED_AT = "created_at"

# delivery_delivery (Dev 4)
DELIVERY_ORDER = "order"
DELIVERY_ORDER_ID = "order_id"
DELIVERY_STATUS = "status"
DELIVERY_ASSIGNED_AT = "assigned_at"
DELIVERY_ACCEPTED_AT = "accepted_at"
DELIVERY_PICKED_UP_AT = "picked_up_at"
DELIVERY_DELIVERED_AT = "delivered_at"
DELIVERY_FAILED_STATUS = "FAILED"
DELIVERY_CANCELLED_STATUS = "CANCELLED"
DELIVERY_DELIVERED_STATUS = "DELIVERED"
DELIVERY_STATUSES = (
    "ASSIGNED",
    "ACCEPTED",
    "PICKED_UP",
    "IN_TRANSIT",
    "DELIVERED",
    "FAILED",
    "CANCELLED",
)

# --- Live order board (apps.dashboard.board) ---------------------------------
BOARD_STATUSES = (
    "PENDING",
    "CONFIRMED",
    "PREPARING",
    "READY_FOR_PICKUP",
    "OUT_FOR_DELIVERY",
)
BOARD_LABELS = {
    "PENDING": "New",
    "CONFIRMED": "Confirmed",
    "PREPARING": "Preparing",
    "READY_FOR_PICKUP": "Ready",
    "OUT_FOR_DELIVERY": "On the way",
}
# Kitchen steps staff may advance from the board. Later steps belong to riders (Dev 4).
STAFF_NEXT_STATUS = {
    "PENDING": "CONFIRMED",
    "CONFIRMED": "PREPARING",
    "PREPARING": "READY_FOR_PICKUP",
}
STAFF_NEXT_LABEL = {
    "PENDING": "Confirm order",
    "CONFIRMED": "Start preparing",
    "PREPARING": "Mark ready",
}
LATE_AFTER_MINUTES = {
    "PENDING": 5,
    "CONFIRMED": 5,
    "PREPARING": 25,
    "READY_FOR_PICKUP": 10,
    "OUT_FOR_DELIVERY": 45,
}
BOARD_POLL_SECONDS = 10

ORDER_SERVICES_MODULE = "apps.orders.services"


class OrderServiceUnavailable(Exception):
    pass


def find_order(reference):
    model = order_model()
    if model is None:
        return None
    return model.objects.filter(**{ORDER_REFERENCE: reference}).first()


def _order_services():
    try:
        return import_module(ORDER_SERVICES_MODULE)
    except ImportError as exc:
        raise OrderServiceUnavailable("The order service is not available yet.") from exc


def update_order_status(*, order, new_status, actor, note=""):
    fn = getattr(_order_services(), "update_order_status", None)
    if fn is None:
        raise OrderServiceUnavailable("The order service is not available yet.")
    return fn(order=order, new_status=new_status, actor=actor, note=note)


def order_transition_errors():
    errors = [ValidationError, PermissionDenied]
    try:
        bad = getattr(_order_services(), "InvalidOrderTransition", None)
    except OrderServiceUnavailable:
        bad = None
    if bad:
        errors.append(bad)
    return tuple(errors)


def order_references(order_ids):
    """{order pk: reference} for the given order ids."""
    order_ids = list(order_ids)
    model = order_model()
    if not order_ids or model is None:
        return {}
    return dict(model.objects.filter(pk__in=order_ids).values_list("pk", ORDER_REFERENCE))
