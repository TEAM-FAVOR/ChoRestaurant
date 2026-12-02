"""
Template context processors exposing shared restaurant metadata, localization defaults
(Ghana & GHS), and role flags to all templates.
"""
from django.conf import settings
from django.db.models import Sum


def _cart_item_count(request) -> int:
    try:
        from apps.orders.models import Cart, CartItem

        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False):
            cart = Cart.objects.filter(user=user).first()
        else:
            session = getattr(request, "session", None)
            session_key = getattr(session, "session_key", None)
            cart = Cart.objects.filter(session_key=session_key, user__isnull=True).first() if session_key else None
        if cart is None:
            return 0
        return CartItem.objects.filter(cart=cart).aggregate(total=Sum("quantity"))["total"] or 0
    except Exception:
        return 0


def _restaurant_origin() -> tuple[str, str]:
    try:
        from apps.core.models import RestaurantSettings

        cfg = RestaurantSettings.get_solo()
        return str(cfg.origin_latitude), str(cfg.origin_longitude)
    except Exception:
        return (
            str(getattr(settings, "RESTAURANT_LATITUDE", "4.901600")),
            str(getattr(settings, "RESTAURANT_LONGITUDE", "-1.783100")),
        )


def _unread_notification_count(request) -> int:
    try:
        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            return 0
        from apps.notifications.models import Notification

        return Notification.objects.for_user(user).unread().count()
    except Exception:
        return 0


def restaurant_context(request) -> dict:
    user = getattr(request, "user", None)
    is_auth = bool(user and getattr(user, "is_authenticated", False))
    user_role = getattr(user, "role", None) if is_auth else None
    rest_lat, rest_lng = _restaurant_origin()

    return {
        "RESTAURANT_NAME": getattr(settings, "RESTAURANT_NAME", "Cho Restaurant"),
        "RESTAURANT_LATITUDE": rest_lat,
        "RESTAURANT_LONGITUDE": rest_lng,
        "DEFAULT_COUNTRY": getattr(settings, "DEFAULT_COUNTRY", "Ghana"),
        "DEFAULT_CURRENCY": getattr(settings, "DEFAULT_CURRENCY", "GHS"),
        "CURRENCY_SYMBOL": getattr(settings, "CURRENCY_SYMBOL", "GH₵"),
        "CURRENT_USER_ROLE": user_role,
        "IS_CUSTOMER": is_auth and user_role == "CUSTOMER",
        "IS_STAFF_ROLE": is_auth and user_role in ("STAFF", "ADMIN"),
        "IS_RIDER": is_auth and user_role == "RIDER",
        "IS_ADMIN_ROLE": is_auth and (user_role == "ADMIN" or getattr(user, "is_superuser", False)),
        "CART_ITEM_COUNT": _cart_item_count(request),
        "UNREAD_NOTIFICATION_COUNT": _unread_notification_count(request),
        "GEOAPIFY_API_KEY": getattr(settings, "GEOAPIFY_API_KEY", ""),
    }
