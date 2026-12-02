"""
Web views for the Notifications Inbox (mounted at /notifications/).
Allows authenticated users to view In-App, Email, and SMS notifications,
mark items as read, and test Email/SMS delivery.
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.notifications.models import Notification, NotificationChannel
from apps.notifications.services import enqueue_notification, mark_all_read, mark_read


@login_required
@require_GET
def inbox_view(request: HttpRequest) -> HttpResponse:
    channel_filter = request.GET.get("channel", "").strip().upper()
    qs = Notification.objects.for_user(request.user).order_by("-created_at")
    if channel_filter in NotificationChannel.values:
        qs = qs.filter(channel=channel_filter)
    else:
        channel_filter = ""

    notifications = list(qs[:100])
    unread = Notification.objects.for_user(request.user).unread().count()
    email_mode = "SMTP" if getattr(settings, "EMAIL_HOST", "") else "Console (dev)"
    sms_provider = getattr(settings, "SMS_PROVIDER", "console")

    return render(
        request,
        "notifications/inbox.html",
        {
            "nav": "notifications",
            "notifications": notifications,
            "channel_filter": channel_filter,
            "unread_count": unread,
            "email_mode": email_mode,
            "sms_provider": sms_provider,
        },
    )


@login_required
@require_POST
def mark_read_view(request: HttpRequest, pk: int) -> HttpResponse:
    notification = get_object_or_404(Notification, pk=pk, user=request.user)
    mark_read(notification)
    return redirect("notifications:inbox")


@login_required
@require_POST
def mark_all_read_view(request: HttpRequest) -> HttpResponse:
    updated = mark_all_read(request.user)
    if updated:
        messages.success(request, f"Marked {updated} notification(s) as read.")
    return redirect("notifications:inbox")


@login_required
@require_POST
def send_test_notification_view(request: HttpRequest) -> HttpResponse:
    channel = request.POST.get("channel", NotificationChannel.EMAIL).strip().upper()
    if channel not in NotificationChannel.values:
        messages.error(request, "Invalid notification channel.")
        return redirect("notifications:inbox")

    result = enqueue_notification(
        user=request.user,
        title="Test notification",
        message=(
            f"This is a live {channel} test notification from "
            f"{getattr(settings, 'RESTAURANT_NAME', 'Cho Restaurant')}."
        ),
        channel=channel,
        event="system.test",
    )
    if result is None:
        messages.error(
            request,
            f"Could not send {channel} test: enable {channel} notifications in your profile and ensure your email/phone is saved.",
        )
    else:
        messages.success(request, f"Dispatched {channel} test notification.")
    return redirect("notifications:inbox")
