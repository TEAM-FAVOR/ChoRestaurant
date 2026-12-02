from django.urls import path

from . import api_views, board_views, staff_views, views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("reports/", views.reports, name="reports"),
    path("api/reports/summary/", api_views.report_summary, name="report-summary"),
    path("promotions/", views.promo_list, name="promos"),
    path("promotions/new/", views.promo_create, name="promo_create"),
    path("promotions/<int:pk>/edit/", views.promo_edit, name="promo_edit"),
    path("promotions/<int:pk>/toggle/", views.promo_toggle, name="promo_toggle"),
    path("campaigns/", views.campaign_list, name="campaigns"),
    path("campaigns/new/", views.campaign_create, name="campaign_create"),
    path("campaigns/<int:pk>/edit/", views.campaign_edit, name="campaign_edit"),
    path("reviews/", views.review_list, name="reviews"),
    path("reviews/<int:pk>/hide/", views.review_hide, name="review_hide"),
    path("reviews/<int:pk>/restore/", views.review_restore, name="review_restore"),
    path("team/", views.team_list, name="team_list"),
    path("team/new/", views.staff_create, name="staff_create"),
    path("team/<int:pk>/toggle/", views.staff_toggle, name="staff_toggle"),
    path("api/reviews/", api_views.reviews_feed, name="reviews-feed"),
    path("api/reviews/<int:pk>/hide/", api_views.hide_review, name="reviews-hide"),
    path("api/reviews/<int:pk>/restore/", api_views.restore_review, name="reviews-restore"),
    path("orders/board/", board_views.board_page, name="orders-board"),
    path("api/orders/board/", board_views.board_feed, name="orders-board-feed"),
    path("api/orders/<str:reference>/advance/", board_views.advance_order, name="orders-advance"),
    path("staff/", views.staff_home, name="staff_home"),
    path("staff/orders/", staff_views.staff_orders, name="staff_orders"),
    path("staff/orders/<str:reference>/", staff_views.staff_order_detail, name="staff_order_detail"),
    path("staff/orders/<str:reference>/status/", staff_views.staff_order_status, name="staff_order_status"),
    path("staff/dispatch/", staff_views.staff_dispatch, name="staff_dispatch"),
    path("staff/dispatch/<str:reference>/assign/", staff_views.staff_assign_rider, name="staff_assign_rider"),
    path("staff/dispatch/riders/<int:pk>/verify/", staff_views.staff_rider_verify, name="staff_rider_verify"),
    path("staff/menu/", staff_views.staff_menu, name="staff_menu"),
    path("staff/menu/items/new/", staff_views.staff_item_create, name="staff_item_create"),
    path("staff/menu/items/<int:pk>/edit/", staff_views.staff_item_edit, name="staff_item_edit"),
    path("staff/menu/items/<int:pk>/toggle/", staff_views.staff_item_toggle, name="staff_item_toggle"),
    path("staff/menu/categories/new/", staff_views.staff_category_create, name="staff_category_create"),
    path("profile/", views.profile, name="profile"),
]
