from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Address, CustomerProfile, UserRole
from apps.delivery.models import RiderProfile
from apps.menu.models import Category, FoodItem
from apps.notifications.events import notify_order_event
from apps.notifications.models import Notification, NotificationChannel, NotificationStatus
from apps.notifications.providers import normalize_phone_number, send_sms
from apps.orders.models import Order, OrderStatus
from apps.orders.services import update_order_status

User = get_user_model()


class PhoneNormalizationAndSMSProviderTests(TestCase):
    def test_normalize_phone_number_ghana_formats(self):
        self.assertEqual(normalize_phone_number("0549920363"), "233549920363")
        self.assertEqual(normalize_phone_number("+233 24 123 4567"), "233241234567")
        self.assertEqual(normalize_phone_number("00233201234567"), "233201234567")
        self.assertEqual(normalize_phone_number("233551234567"), "233551234567")

    def test_normalize_phone_number_rejects_empty_or_short(self):
        with self.assertRaises(RuntimeError):
            normalize_phone_number("")
        with self.assertRaises(RuntimeError):
            normalize_phone_number("12345")

    @override_settings(SMS_PROVIDER="console", SMS_SENDER_ID="ChoKitchen")
    def test_console_sms_provider(self):
        result = send_sms(phone_number="0549920363", title="Order confirmed", message="Your order is confirmed.")
        self.assertEqual(result["provider"], "console")
        self.assertEqual(result["to"], "+233549920363")
        self.assertEqual(result["status"], "sent")

    @override_settings(SMS_PROVIDER="arkesel", ARKESEL_API_KEY="ark-test-key", SMS_SENDER_ID="ChoKitchen")
    @patch("apps.notifications.providers.requests.post")
    def test_arkesel_sms_provider(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"status": "success"}
        mock_post.return_value = mock_resp

        result = send_sms(phone_number="0549920363", title="Order update", message="Ready for pickup.")
        self.assertEqual(result["provider"], "arkesel")
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["headers"]["api-key"], "ark-test-key")
        self.assertEqual(kwargs["json"]["recipients"], ["233549920363"])
        self.assertEqual(kwargs["json"]["sender"], "ChoKitchen")

    @override_settings(SMS_PROVIDER="arkesel", ARKESEL_API_KEY="")
    def test_arkesel_missing_key_raises(self):
        with self.assertRaises(RuntimeError):
            send_sms(phone_number="0549920363", message="Hello")

    @override_settings(SMS_PROVIDER="hubtel", HUBTEL_CLIENT_ID="cid", HUBTEL_CLIENT_SECRET="csec")
    @patch("apps.notifications.providers.requests.get")
    def test_hubtel_sms_provider(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_get.return_value = mock_resp

        result = send_sms(phone_number="0241234567", message="Rider is on the way")
        self.assertEqual(result["provider"], "hubtel")
        mock_get.assert_called_once()
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["params"]["clientid"], "cid")
        self.assertEqual(kwargs["params"]["to"], "233241234567")

    @override_settings(
        SMS_PROVIDER="twilio",
        TWILIO_ACCOUNT_SID="AC123",
        TWILIO_AUTH_TOKEN="tok123",
        TWILIO_FROM_NUMBER="+15005550006",
    )
    @patch("apps.notifications.providers.requests.post")
    def test_twilio_sms_provider(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"sid": "SM123"}
        mock_post.return_value = mock_resp

        result = send_sms(phone_number="0551112222", message="Order delivered")
        self.assertEqual(result["provider"], "twilio")
        self.assertEqual(result["sid"], "SM123")
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["data"]["To"], "+233551112222")

    @override_settings(
        SMS_PROVIDER="webhook",
        NOTIFICATION_SMS_GATEWAY_URL="https://sms.example.test/send",
        SMS_GATEWAY_API_KEY="secret-bearer",
    )
    @patch("apps.notifications.providers.requests.post")
    def test_webhook_sms_provider(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 202
        mock_post.return_value = mock_resp

        result = send_sms(phone_number="0201112222", message="Test webhook")
        self.assertEqual(result["provider"], "webhook")
        _, kwargs = mock_post.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer secret-bearer")

    @override_settings(
        SMS_PROVIDER="telegram",
        TELEGRAM_BOT_TOKEN="123456:ABC-DEF",
        TELEGRAM_CHAT_ID="987654321",
    )
    @patch("apps.notifications.providers.requests.post")
    def test_telegram_free_phone_alert_provider(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": True, "result": {"message_id": 42}}
        mock_post.return_value = mock_resp

        result = send_sms(phone_number="0549920363", title="Order confirmed", message="Your jollof is cooking!")
        self.assertEqual(result["provider"], "telegram")
        self.assertEqual(result["message_id"], 42)
        args, kwargs = mock_post.call_args
        self.assertIn("api.telegram.org/bot123456:ABC-DEF/sendMessage", args[0])
        self.assertEqual(kwargs["json"]["chat_id"], "987654321")

    @override_settings(
        SMS_PROVIDER="callmebot",
        CALLMEBOT_API_KEY="654321",
        CALLMEBOT_PHONE="",
    )
    @patch("apps.notifications.providers.requests.get")
    def test_callmebot_whatsapp_free_provider(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = "Message queued."
        mock_get.return_value = mock_resp

        result = send_sms(phone_number="0549920363", title="Order delivered", message="Enjoy your meal!")
        self.assertEqual(result["provider"], "callmebot")
        self.assertEqual(result["to"], "+233549920363")
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["params"]["phone"], "+233549920363")
        self.assertEqual(kwargs["params"]["apikey"], "654321")

    @override_settings(SMS_PROVIDER="unknown-gateway")
    def test_unsupported_sms_provider_raises(self):
        with self.assertRaises(RuntimeError):
            send_sms(phone_number="0549920363", message="Hello")


@override_settings(
    CELERY_TASK_ALWAYS_EAGER=True,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    SMS_PROVIDER="console",
)
class EmailAndSMSWorkflowNotificationTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(
            username="sms-customer",
            email="sms-customer@example.com",
            phone="0549920363",
            first_name="Kwame",
            last_name="Mensah",
            password="Password123!",
            role=UserRole.CUSTOMER,
        )
        self.profile = CustomerProfile.objects.get(user=self.customer)
        self.profile.notify_email = True
        self.profile.notify_sms = True
        self.profile.save()

        self.staff = User.objects.create_user(
            username="notif-kitchen-staff",
            email="staff@example.com",
            phone="0240001111",
            password="Password123!",
            role=UserRole.STAFF,
        )

    @patch("apps.notifications.events.publish_order_status")
    @patch("apps.notifications.tasks.publish_user_notification")
    def test_order_event_sends_in_app_html_email_and_sms_when_opted_in(self, mock_pub, mock_status):
        notify_order_event(
            user=self.customer,
            order_reference="ORD-SMS-100",
            status="PREPARING",
        )
        notifs = Notification.objects.for_user(self.customer)
        self.assertEqual(notifs.count(), 3)
        self.assertSetEqual(
            set(notifs.values_list("channel", flat=True)),
            {NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.SMS},
        )
        self.assertTrue(all(n.status == NotificationStatus.SENT for n in notifs))

        # Verify branded HTML email attachment
        self.assertEqual(len(mail.outbox), 1)
        sent_email = mail.outbox[0]
        self.assertIn("ORD-SMS-100", sent_email.body)
        self.assertTrue(sent_email.alternatives)
        html_content, mime = sent_email.alternatives[0]
        self.assertEqual(mime, "text/html")
        self.assertIn("Cho Restaurant", html_content)
        self.assertIn("ORD-SMS-100", html_content)

    @patch("apps.notifications.events.publish_order_status")
    @patch("apps.notifications.tasks.publish_user_notification")
    def test_order_event_skips_sms_when_customer_opted_out(self, mock_pub, mock_status):
        self.profile.notify_sms = False
        self.profile.save()

        notify_order_event(
            user=self.customer,
            order_reference="ORD-NOSMS-101",
            status="CONFIRMED",
        )
        channels = set(Notification.objects.for_user(self.customer).values_list("channel", flat=True))
        self.assertEqual(channels, {NotificationChannel.IN_APP, NotificationChannel.EMAIL})

    @patch("apps.notifications.events.publish_order_status")
    @patch("apps.notifications.tasks.publish_user_notification")
    def test_checkout_and_status_transition_trigger_email_and_sms(self, mock_pub, mock_status):
        category = Category.objects.create(name="Rice Dishes")
        item = FoodItem.objects.create(
            category=category,
            name="Jollof Special",
            price=Decimal("75.00"),
            is_available=True,
        )
        address = Address.objects.create(
            user=self.customer,
            label="Home",
            line1="Market Circle",
            city="Takoradi",
            state="Western",
            is_default=True,
        )

        self.client.force_login(self.customer)
        self.client.post(reverse("orders:cart-add", args=[item.pk]), {"quantity": 1})

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("orders:checkout"),
                {
                    "address_id": str(address.pk),
                    "payment_method": "CASH",
                    "notes": "Call at gate",
                },
            )
        self.assertEqual(response.status_code, 302)
        order = Order.objects.get(customer=self.customer)

        # Customer receives IN_APP, EMAIL, SMS for order.placed; staff receives IN_APP
        customer_placed = Notification.objects.filter(
            user=self.customer, order_reference=order.reference, event="order.placed"
        )
        self.assertSetEqual(
            set(customer_placed.values_list("channel", flat=True)),
            {NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.SMS},
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.staff,
                order_reference=order.reference,
                channel=NotificationChannel.IN_APP,
            ).exists()
        )

        # Staff confirms the order via update_order_status
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            update_order_status(order=order, new_status=OrderStatus.CONFIRMED, actor=self.staff)

        customer_confirmed = Notification.objects.filter(
            user=self.customer, order_reference=order.reference, event="order.confirmed"
        )
        self.assertSetEqual(
            set(customer_confirmed.values_list("channel", flat=True)),
            {NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.SMS},
        )
        self.assertEqual(len(mail.outbox), 1)

    @patch("apps.notifications.tasks.publish_user_notification")
    def test_rider_registration_and_verification_trigger_notifications(self, mock_pub):
        response = self.client.post(
            reverse("accounts:register-rider"),
            {
                "username": "takoradi_rider_notif",
                "first_name": "Kojo",
                "last_name": "Asante",
                "email": "kojo-rider@example.com",
                "phone": "0559876543",
                "vehicle_type": "MOTORCYCLE",
                "plate_number": "WR-4421-26",
                "location_consent": "on",
                "password1": "StrongPass123!",
                "password2": "StrongPass123!",
            },
        )
        self.assertEqual(response.status_code, 302)
        rider_user = User.objects.get(username="takoradi_rider_notif")
        welcome_channels = set(
            Notification.objects.filter(user=rider_user, event="account.welcome").values_list("channel", flat=True)
        )
        self.assertEqual(
            welcome_channels,
            {NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.SMS},
        )

        # Staff verifies rider
        rider_profile = RiderProfile.objects.get(user=rider_user)
        self.client.force_login(self.staff)
        verify_resp = self.client.post(reverse("dashboard:staff_rider_verify", args=[rider_profile.pk]))
        self.assertEqual(verify_resp.status_code, 302)

        verify_channels = set(
            Notification.objects.filter(user=rider_user, event="rider.verification").values_list("channel", flat=True)
        )
        self.assertEqual(
            verify_channels,
            {NotificationChannel.IN_APP, NotificationChannel.EMAIL, NotificationChannel.SMS},
        )

    @patch("apps.notifications.tasks.publish_user_notification")
    def test_notifications_inbox_filter_read_and_test_dispatch(self, mock_pub):
        self.client.force_login(self.customer)

        # Trigger Test Email and Test SMS via inbox buttons
        resp_email = self.client.post(reverse("notifications:send-test"), {"channel": "EMAIL"})
        self.assertEqual(resp_email.status_code, 302)
        resp_sms = self.client.post(reverse("notifications:send-test"), {"channel": "SMS"})
        self.assertEqual(resp_sms.status_code, 302)

        self.assertTrue(Notification.objects.filter(user=self.customer, channel=NotificationChannel.EMAIL).exists())
        self.assertTrue(Notification.objects.filter(user=self.customer, channel=NotificationChannel.SMS).exists())

        # Inbox renders and filters by SMS
        inbox_resp = self.client.get(reverse("notifications:inbox") + "?channel=SMS")
        self.assertEqual(inbox_resp.status_code, 200)
        self.assertContains(inbox_resp, "Test notification")
        self.assertEqual(len(inbox_resp.context["notifications"]), 1)

        # Mark single read
        sms_notif = Notification.objects.get(user=self.customer, channel=NotificationChannel.SMS)
        self.client.post(reverse("notifications:mark-read", args=[sms_notif.pk]))
        sms_notif.refresh_from_db()
        self.assertTrue(sms_notif.is_read)

        # Mark all read
        self.client.post(reverse("notifications:mark-all-read"))
        self.assertEqual(Notification.objects.for_user(self.customer).unread().count(), 0)
