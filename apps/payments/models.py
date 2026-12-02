"""
Payment models for Paystack Ghana (Mobile Money & Card) integration.
"""
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.utils import generate_unique_reference, quantize_money


class PaymentStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    SUCCESS = "SUCCESS", "Paid"
    FAILED = "FAILED", "Failed"
    REFUNDED = "REFUNDED", "Refunded"
    ABANDONED = "ABANDONED", "Abandoned"


class Payment(TimeStampedModel):
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.CASCADE,
        related_name="payments",
    )
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payments",
    )
    reference = models.CharField(max_length=100, unique=True, db_index=True)
    provider = models.CharField(max_length=30, default="PAYSTACK")
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    currency = models.CharField(max_length=10, default="GHS")
    status = models.CharField(
        max_length=20,
        choices=PaymentStatus.choices,
        default=PaymentStatus.PENDING,
        db_index=True,
    )
    channel = models.CharField(max_length=50, blank=True, default="")
    authorization_url = models.URLField(max_length=500, blank=True, default="")
    access_code = models.CharField(max_length=120, blank=True, default="")
    gateway_response = models.CharField(max_length=255, blank=True, default="")
    raw_response = models.JSONField(default=dict, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "payments_payment"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["order", "status"], name="idx_payment_order_status"),
            models.Index(fields=["reference"], name="idx_payment_reference"),
        ]

    def __str__(self) -> str:
        return f"{self.reference} ({self.status} - {self.currency} {self.amount})"

    def save(self, *args, **kwargs):
        if not self.reference:
            ref = generate_unique_reference("PAY")
            while Payment.objects.filter(reference=ref).exists():
                ref = generate_unique_reference("PAY")
            self.reference = ref
        self.amount = quantize_money(self.amount)
        super().save(*args, **kwargs)
