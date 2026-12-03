from django.urls import path

from . import views

app_name = "notifications"

urlpatterns = [
    path("", views.inbox_view, name="inbox"),
    path("<int:pk>/read/", views.mark_read_view, name="mark-read"),
    path("read-all/", views.mark_all_read_view, name="mark-all-read"),
    path("test/", views.send_test_notification_view, name="send-test"),
]
