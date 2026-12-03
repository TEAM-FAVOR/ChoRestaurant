"""
Paystack web views & webhook endpoint (mounted at /payments/).
"""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.orders.models import Order, OrderStatus
from apps.payments.models import Payment, PaymentStatus
from apps.payments.services import (
    PaystackError,
    initialize_paystack_payment,
    is_paystack_configured,
    verify_paystack_payment,
    verify_webhook_signature,
)


@login_required
@require_POST
def paystack_initiate_view(request: HttpRequest, order_reference: str) -> HttpResponse:
    order = Order.objects.select_related("customer").filter(reference=order_reference).first()
    if order is None or (order.customer_id != request.user.pk and not request.user.is_admin_role):
        raise Http404("Order not found.")

    if order.status == OrderStatus.CANCELLED:
        messages.error(request, "Cannot pay for a cancelled order.")
        return redirect("orders:order-detail", reference=order.reference)

    if order.payments.filter(status=PaymentStatus.SUCCESS).exists():
        messages.info(request, f"Order {order.reference} is already paid.")
        return redirect("orders:order-detail", reference=order.reference)

    if not is_paystack_configured():
        messages.error(request, "Paystack is not configured yet. Add PAYSTACK_SECRET_KEY in .env.")
        return redirect("orders:order-detail", reference=order.reference)

    callback_url = request.build_absolute_uri(reverse("payments:paystack-callback"))
    try:
        payment = initialize_paystack_payment(order=order, callback_url=callback_url)
    except PaystackError as exc:
        messages.error(request, f"Could not start Paystack payment: {exc}")
        return redirect("orders:order-detail", reference=order.reference)

    return redirect(payment.authorization_url)


@require_GET
def paystack_callback_view(request: HttpRequest) -> HttpResponse:
    reference = (request.GET.get("reference") or request.GET.get("trxref") or "").strip()
    if not reference:
        messages.error(request, "Missing Paystack transaction reference.")
        return redirect("orders:order-list")

    try:
        payment = verify_paystack_payment(reference)
    except PaystackError as exc:
        messages.error(request, f"Payment verification failed: {exc}")
        fallback = Payment.objects.select_related("order").filter(reference=reference).first()
        if fallback:
            return redirect("orders:order-detail", reference=fallback.order.reference)
        return redirect("orders:order-list")

    order = payment.order
    if payment.status == PaymentStatus.SUCCESS:
        channel_label = payment.channel.replace("_", " ").title() if payment.channel else "Paystack"
        messages.success(
            request,
            f"Payment confirmed! {order.formatted_total} received via {channel_label} (Ref: {payment.reference}).",
        )
    elif payment.status == PaymentStatus.ABANDONED:
        messages.info(request, "Paystack checkout was cancelled. You can complete payment anytime below.")
    else:
        messages.error(
            request,
            f"Payment was not completed ({payment.gateway_response or payment.status}). Please try again below.",
        )

    return redirect("orders:order-detail", reference=order.reference)


@csrf_exempt
@require_POST
def paystack_webhook_view(request: HttpRequest) -> JsonResponse:
    signature = request.headers.get("X-Paystack-Signature", "")
    if not verify_webhook_signature(request.body, signature):
        return JsonResponse({"error": "Invalid Paystack signature."}, status=400)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except Exception:
        return JsonResponse({"error": "Invalid JSON payload."}, status=400)

    event = payload.get("event", "")
    data = payload.get("data") or {}
    reference = str(data.get("reference") or "").strip()

    if event == "charge.success" and reference:
        try:
            verify_paystack_payment(reference)
        except PaystackError as exc:
            return JsonResponse({"error": str(exc)}, status=400)

    return JsonResponse({"status": "ok"})
