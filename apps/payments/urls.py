from django.urls import path

from . import views

app_name = "payments"

urlpatterns = [
    path("paystack/initiate/<str:order_reference>/", views.paystack_initiate_view, name="paystack-initiate"),
    path("paystack/callback/", views.paystack_callback_view, name="paystack-callback"),
    path("paystack/webhook/", views.paystack_webhook_view, name="paystack-webhook"),
]
