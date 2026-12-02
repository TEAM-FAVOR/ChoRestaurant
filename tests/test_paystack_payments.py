import hashlib
import hmac
import json
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Address, UserRole
from apps.menu.models import Category, FoodItem
from apps.orders.models import Order, OrderStatus, PaymentMethod
from apps.payments.models import Payment, PaymentStatus
from apps.payments.services import to_subunits

User = get_user_model()


@override_settings(
    PAYSTACK_SECRET_KEY="sk_test_unit_mock_key",
    DEFAULT_CURRENCY="GHS",
    CELERY_TASK_ALWAYS_EAGER=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SMS_PROVIDER="console",
)
class PaystackIntegrationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="paystack_cust",
            email="paystack-cust@gmail.com",
            phone="0549920363",
            password="Password123!",
            role=UserRole.CUSTOMER,
        )
        self.category = Category.objects.create(name="Grills")
        self.dish = FoodItem.objects.create(
            category=self.category,
            name="Banku & Grilled Tilapia",
            price=Decimal("85.50"),
            is_available=True,
        )
        self.address = Address.objects.create(
            user=self.customer,
            label="Home",
            line1="Market Circle",
            city="Takoradi",
            state="Western",
            is_default=True,
        )

    def test_to_subunits_converts_ghs_to_pesewas(self):
        self.assertEqual(to_subunits(Decimal("85.50")), 8550)
        self.assertEqual(to_subunits(Decimal("100.00")), 10000)

    @patch("apps.payments.services.requests.get")
    @patch("apps.payments.services.requests.post")
    def test_checkout_with_paystack_redirects_and_callback_confirms_order(self, mock_post, mock_get):
        init_resp = MagicMock()
        init_resp.status_code = 200
        init_resp.json.return_value = {
            "status": True,
            "message": "Authorization URL created",
            "data": {
                "authorization_url": "https://checkout.paystack.com/test_auth_123",
                "access_code": "acc_123",
                "reference": "PAY-MOCK",
            },
        }
        mock_post.return_value = init_resp

        self.client.force_login(self.customer)
        self.client.post(reverse("orders:cart-add", args=[self.dish.pk]), {"quantity": 1})

        checkout_resp = self.client.post(
            reverse("orders:checkout"),
            {
                "address_id": str(self.address.pk),
                "payment_method": PaymentMethod.CARD,
            },
        )
        self.assertEqual(checkout_resp.status_code, 302)
        self.assertEqual(checkout_resp["Location"], "https://checkout.paystack.com/test_auth_123")

        order = Order.objects.get(customer=self.customer)
        payment = Payment.objects.get(order=order)
        self.assertEqual(payment.status, PaymentStatus.PENDING)
        self.assertEqual(payment.currency, "GHS")

        # Verify request payload sent to Paystack initialize endpoint
        _, post_kwargs = mock_post.call_args
        self.assertEqual(post_kwargs["json"]["amount"], to_subunits(order.total))
        self.assertEqual(post_kwargs["json"]["currency"], "GHS")
        self.assertIn("mobile_money", post_kwargs["json"]["channels"])
        self.assertIn("card", post_kwargs["json"]["channels"])

        # Simulate Paystack callback redirect with verified success
        verify_resp = MagicMock()
        verify_resp.status_code = 200
        verify_resp.json.return_value = {
            "status": True,
            "data": {
                "status": "success",
                "amount": to_subunits(order.total),
                "channel": "mobile_money",
                "gateway_response": "Approved",
                "reference": payment.reference,
            },
        }
        mock_get.return_value = verify_resp

        cb = self.client.get(reverse("payments:paystack-callback"), {"reference": payment.reference})
        self.assertEqual(cb.status_code, 302)
        self.assertEqual(cb["Location"], reverse("orders:order-detail", args=[order.reference]))

        payment.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(payment.status, PaymentStatus.SUCCESS)
        self.assertEqual(payment.channel, "mobile_money")
        self.assertIsNotNone(payment.paid_at)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)

        detail = self.client.get(reverse("orders:order-detail", args=[order.reference]))
        self.assertContains(detail, "Paid via Paystack")

    @patch("apps.payments.services.requests.get")
    def test_webhook_verifies_hmac_signature_and_confirms_order(self, mock_get):
        order = Order.objects.create(
            customer=self.customer,
            address=self.address,
            status=OrderStatus.PENDING,
            payment_method=PaymentMethod.CARD,
            subtotal=Decimal("50.00"),
            delivery_fee=Decimal("10.00"),
            total=Decimal("60.00"),
        )
        payment = Payment.objects.create(
            order=order,
            customer=self.customer,
            amount=Decimal("60.00"),
            currency="GHS",
        )

        # Reject invalid signature
        raw_body = json.dumps({"event": "charge.success", "data": {"reference": payment.reference}}).encode("utf-8")
        bad_resp = self.client.post(
            reverse("payments:paystack-webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE="invalid-sig",
        )
        self.assertEqual(bad_resp.status_code, 400)

        # Accept valid HMAC-SHA512 signature
        verify_resp = MagicMock()
        verify_resp.status_code = 200
        verify_resp.json.return_value = {
            "status": True,
            "data": {
                "status": "success",
                "amount": 6000,
                "channel": "card",
                "gateway_response": "Successful",
                "reference": payment.reference,
            },
        }
        mock_get.return_value = verify_resp

        valid_sig = hmac.new(b"sk_test_unit_mock_key", raw_body, hashlib.sha512).hexdigest()
        ok_resp = self.client.post(
            reverse("payments:paystack-webhook"),
            data=raw_body,
            content_type="application/json",
            HTTP_X_PAYSTACK_SIGNATURE=valid_sig,
        )
        self.assertEqual(ok_resp.status_code, 200)
        payment.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(payment.status, PaymentStatus.SUCCESS)
        self.assertEqual(order.status, OrderStatus.CONFIRMED)

    @patch("apps.payments.services.requests.get")
    def test_underpaid_amount_does_not_mark_payment_paid(self, mock_get):
        order = Order.objects.create(
            customer=self.customer,
            address=self.address,
            status=OrderStatus.PENDING,
            payment_method=PaymentMethod.CARD,
            subtotal=Decimal("100.00"),
            delivery_fee=Decimal("10.00"),
            total=Decimal("110.00"),
        )
        payment = Payment.objects.create(
            order=order,
            customer=self.customer,
            amount=Decimal("110.00"),
            currency="GHS",
        )
        verify_resp = MagicMock()
        verify_resp.status_code = 200
        verify_resp.json.return_value = {
            "status": True,
            "data": {
                "status": "success",
                "amount": 500,  # tampered/underpaid
                "channel": "card",
                "gateway_response": "Approved",
                "reference": payment.reference,
            },
        }
        mock_get.return_value = verify_resp

        self.client.get(reverse("payments:paystack-callback"), {"reference": payment.reference})
        payment.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(payment.status, PaymentStatus.FAILED)
        self.assertEqual(order.status, OrderStatus.PENDING)
