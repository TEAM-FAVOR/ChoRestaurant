"""
Paystack API service for ChoRestaurant (Ghana GHS — Mobile Money & Card).
Handles transaction initialization, server-side verification, order auto-confirmation,
payment notifications, and HMAC-SHA512 webhook signature validation.
"""
import hashlib
import hmac
import logging
from decimal import Decimal

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.orders.models import Order, OrderStatus, OrderStatusHistory, PaymentMethod
from apps.payments.models import Payment, PaymentStatus

logger = logging.getLogger(__name__)

PAYSTACK_BASE_URL = "https://api.paystack.co"
PAYSTACK_TIMEOUT_SECONDS = 12


class PaystackError(RuntimeError):
    """Raised when Paystack API initialization or verification fails."""


def is_paystack_configured() -> bool:
    return bool(getattr(settings, "PAYSTACK_SECRET_KEY", "").strip())


def to_subunits(amount: Decimal) -> int:
    """Convert GHS/currency amount to pesewas/kobo integer subunits."""
    return int((Decimal(str(amount)) * Decimal("100")).quantize(Decimal("1")))


def _paystack_headers() -> dict:
    secret = getattr(settings, "PAYSTACK_SECRET_KEY", "").strip()
    if not secret:
        raise PaystackError("PAYSTACK_SECRET_KEY is not configured in .env.")
    return {
        "Authorization": f"Bearer {secret}",
        "Content-Type": "application/json",
    }


def verify_webhook_signature(raw_body: bytes, signature_header: str) -> bool:
    secret = getattr(settings, "PAYSTACK_SECRET_KEY", "").strip()
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def initialize_paystack_payment(*, order: Order, callback_url: str) -> Payment:
    """Create a pending Payment record and initialize a Paystack hosted checkout session."""
    if not order.customer or not order.customer.email:
        raise PaystackError("Customer email address is required for Paystack payment.")
    if order.total <= Decimal("0.00"):
        raise PaystackError("Order total must be greater than 0 for Paystack payment.")

    currency = getattr(settings, "DEFAULT_CURRENCY", "GHS") or "GHS"
    payment = Payment.objects.create(
        order=order,
        customer=order.customer,
        provider="PAYSTACK",
        amount=order.total,
        currency=currency,
        status=PaymentStatus.PENDING,
    )

    payload = {
        "email": order.customer.email,
        "amount": to_subunits(order.total),
        "currency": currency,
        "reference": payment.reference,
        "callback_url": callback_url,
        "channels": ["mobile_money", "card", "bank"],
        "metadata": {
            "order_reference": order.reference,
            "order_id": order.pk,
            "customer_id": order.customer_id,
            "restaurant": getattr(settings, "RESTAURANT_NAME", "Cho Restaurant"),
        },
    }

    try:
        resp = requests.post(
            f"{PAYSTACK_BASE_URL}/transaction/initialize",
            headers=_paystack_headers(),
            json=payload,
            timeout=PAYSTACK_TIMEOUT_SECONDS,
        )
        data = resp.json()
    except Exception as exc:
        payment.status = PaymentStatus.FAILED
        payment.gateway_response = str(exc)[:255]
        payment.save(update_fields=["status", "gateway_response", "updated_at"])
        raise PaystackError(f"Could not reach Paystack: {exc}") from exc

    if resp.status_code >= 400 or not data.get("status"):
        msg = data.get("message") or f"Paystack returned HTTP {resp.status_code}"
        payment.status = PaymentStatus.FAILED
        payment.gateway_response = str(msg)[:255]
        payment.raw_response = data if isinstance(data, dict) else {}
        payment.save(update_fields=["status", "gateway_response", "raw_response", "updated_at"])
        raise PaystackError(msg)

    tx_data = data.get("data") or {}
    payment.authorization_url = tx_data.get("authorization_url", "")
    payment.access_code = tx_data.get("access_code", "")
    payment.raw_response = data
    payment.save(update_fields=["authorization_url", "access_code", "raw_response", "updated_at"])
    return payment


def _notify_payment(order: Order, status: str, message: str) -> None:
    try:
        from apps.notifications.events import notify_payment_event

        notify_payment_event(
            user=order.customer,
            order_reference=order.reference,
            status=status,
            message=message,
        )
    except Exception:
        logger.exception("Failed to send payment notification for %s", order.reference)


def verify_paystack_payment(reference: str) -> Payment:
    """Verify a Paystack transaction server-side, update Payment, and confirm Order on success."""
    payment = Payment.objects.select_related("order", "customer").filter(reference=reference).first()
    if payment is None:
        raise PaystackError(f"Payment reference {reference} was not found.")

    if payment.status == PaymentStatus.SUCCESS:
        return payment

    try:
        resp = requests.get(
            f"{PAYSTACK_BASE_URL}/transaction/verify/{reference}",
            headers=_paystack_headers(),
            timeout=PAYSTACK_TIMEOUT_SECONDS,
        )
        data = resp.json()
    except Exception as exc:
        raise PaystackError(f"Could not verify Paystack transaction: {exc}") from exc

    if resp.status_code >= 400 or not data.get("status"):
        msg = data.get("message") or f"Paystack verify failed with HTTP {resp.status_code}"
        raise PaystackError(msg)

    tx = data.get("data") or {}
    tx_status = str(tx.get("status") or "").lower()
    paid_subunits = int(tx.get("amount") or 0)
    expected_subunits = to_subunits(payment.amount)
    channel = str(tx.get("channel") or "")[:50]
    gateway_response = str(tx.get("gateway_response") or tx_status)[:255]

    with transaction.atomic():
        payment = Payment.objects.select_for_update().select_related("order", "customer").get(pk=payment.pk)
        if payment.status == PaymentStatus.SUCCESS:
            return payment

        payment.channel = channel
        payment.gateway_response = gateway_response
        payment.raw_response = data

        if tx_status == "success" and paid_subunits >= expected_subunits:
            now = timezone.now()
            payment.status = PaymentStatus.SUCCESS
            payment.paid_at = now
            payment.save(
                update_fields=["status", "channel", "gateway_response", "raw_response", "paid_at", "updated_at"]
            )

            order = payment.order
            order_update_fields = []
            if order.payment_method != PaymentMethod.CARD:
                order.payment_method = PaymentMethod.CARD
                order_update_fields.append("payment_method")
            if order.status == OrderStatus.PENDING:
                order.status = OrderStatus.CONFIRMED
                order_update_fields.append("status")
                if order.confirmed_at is None:
                    order.confirmed_at = now
                    order_update_fields.append("confirmed_at")
            if order_update_fields:
                order_update_fields.append("updated_at")
                order.save(update_fields=order_update_fields)
            if "status" in order_update_fields:
                OrderStatusHistory.objects.create(
                    order=order,
                    status=OrderStatus.CONFIRMED,
                    changed_by=order.customer,
                    note=f"Payment verified via Paystack ({channel or 'online'}, ref {payment.reference}).",
                )

            transaction.on_commit(
                lambda o=order, ch=channel, ref=payment.reference: _notify_payment(
                    o,
                    "success",
                    f"Payment of {o.formatted_total} for order {o.reference} succeeded via Paystack ({ch or 'online'}). Ref: {ref}.",
                )
            )
        elif tx_status == "abandoned":
            payment.status = PaymentStatus.ABANDONED
            payment.save(update_fields=["status", "channel", "gateway_response", "raw_response", "updated_at"])
        else:
            payment.status = PaymentStatus.FAILED
            payment.save(update_fields=["status", "channel", "gateway_response", "raw_response", "updated_at"])
            order = payment.order
            transaction.on_commit(
                lambda o=order, msg=gateway_response: _notify_payment(
                    o,
                    "failed",
                    f"Payment for order {o.reference} did not complete ({msg}). You can retry payment from your order page.",
                )
            )

    return payment
