"""
Management command to send a real live test Email and/or SMS directly to a phone.
Usage:
    python manage.py test_phone_alerts --email you@gmail.com --phone 0549920363
"""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string

from apps.notifications.providers import send_sms


class Command(BaseCommand):
    help = "Send a live test Email and/or SMS directly to a recipient's email and phone."

    def add_arguments(self, parser):
        parser.add_argument("--email", type=str, default="", help="Recipient email address")
        parser.add_argument("--phone", type=str, default="", help="Recipient phone number (e.g. 0549920363)")

    def handle(self, *args, **options):
        email = (options["email"] or "").strip()
        phone = (options["phone"] or "").strip()
        restaurant = getattr(settings, "RESTAURANT_NAME", "Cho Restaurant")

        self.stdout.write(f"Active Email Backend : {settings.EMAIL_BACKEND}")
        self.stdout.write(f"Active SMTP Host     : {getattr(settings, 'EMAIL_HOST', '') or '(not set - console only)'}")
        self.stdout.write(f"Active SMS Provider  : {getattr(settings, 'SMS_PROVIDER', 'console')}")

        if email:
            html_body = render_to_string(
                "emails/notification.html",
                {
                    "restaurant_name": restaurant,
                    "recipient_name": email.split("@")[0],
                    "title": "Live Email Test",
                    "message": f"Your live email notifications from {restaurant} are working!",
                    "order_reference": "TEST-EMAIL",
                },
            )
            try:
                send_mail(
                    subject=f"{restaurant} — Live Email Test",
                    message=f"Your live email notifications from {restaurant} are working!",
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[email],
                    html_message=html_body,
                    fail_silently=False,
                )
                if settings.EMAIL_BACKEND.endswith("smtp.EmailBackend"):
                    self.stdout.write(self.style.SUCCESS(f"Email sent via SMTP to {email}"))
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            "Email only logged to console! Set EMAIL_HOST, EMAIL_HOST_USER, and EMAIL_HOST_PASSWORD in .env to deliver to your inbox."
                        )
                    )
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"Email failed: {exc}"))

        if phone:
            try:
                result = send_sms(
                    phone_number=phone,
                    title=restaurant,
                    message="Your live SMS alerts from Cho Restaurant are working!",
                )
                if result.get("provider") == "console":
                    self.stdout.write(
                        self.style.WARNING(
                            "SMS only logged to console! Set ARKESEL_API_KEY (or Hubtel/Twilio keys) in .env to deliver real SMS to your phone."
                        )
                    )
                else:
                    self.stdout.write(self.style.SUCCESS(f"SMS sent via {result.get('provider')} to {result.get('to')}: {result}"))
            except Exception as exc:
                self.stderr.write(self.style.ERROR(f"SMS failed: {exc}"))

        if not email and not phone:
            self.stdout.write("Pass --email and/or --phone to send a live test.")
