from django.contrib import admin

from .models import Payment


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "order", "customer", "amount", "currency", "status", "channel", "paid_at", "created_at")
    list_filter = ("status", "provider", "channel", "currency")
    search_fields = ("reference", "order__reference", "customer__email", "customer__username")
    readonly_fields = ("reference", "raw_response", "paid_at", "created_at", "updated_at")
