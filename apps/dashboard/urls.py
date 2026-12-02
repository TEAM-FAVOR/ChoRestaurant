from django.urls import path

from . import api_views, board_views, views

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
    path("api/reviews/", api_views.reviews_feed, name="reviews-feed"),
    path("api/reviews/<int:pk>/hide/", api_views.hide_review, name="reviews-hide"),
    path("api/reviews/<int:pk>/restore/", api_views.restore_review, name="reviews-restore"),
    path("orders/board/", board_views.board_page, name="orders-board"),
    path("api/orders/board/", board_views.board_feed, name="orders-board-feed"),
    path("api/orders/<str:reference>/advance/", board_views.advance_order, name="orders-advance"),
    path("staff/", views.staff_home, name="staff_home"),
    path("profile/", views.profile, name="profile"),
]
