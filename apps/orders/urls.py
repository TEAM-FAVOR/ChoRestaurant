"""
Customer web URL routes for Cart, Checkout, Order History & Reviews (mounted at /orders/).
"""
from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("", views.order_list_view, name="order-list"),
    path("cart/", views.cart_view, name="cart"),
    path("cart/add/<int:item_id>/", views.cart_add_view, name="cart-add"),
    path("cart/update/<int:cart_item_id>/", views.cart_update_view, name="cart-update"),
    path("cart/remove/<int:cart_item_id>/", views.cart_remove_view, name="cart-remove"),
    path("checkout/", views.checkout_view, name="checkout"),
    path("<str:reference>/", views.order_detail_view, name="order-detail"),
    path("<str:reference>/review/", views.order_review_view, name="order-review"),
]
