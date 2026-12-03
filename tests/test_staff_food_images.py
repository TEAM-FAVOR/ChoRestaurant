import tempfile
from io import BytesIO
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import UserRole
from apps.menu.models import Category, FoodItem

User = get_user_model()


def _make_png_bytes(color=(180, 95, 50)):
    buf = BytesIO()
    img = Image.new("RGB", (64, 64), color=color)
    img.save(buf, format="PNG")
    return buf.getvalue()


class StaffFoodImageUploadTests(TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmpdir.cleanup)
        self.staff = User.objects.create_user(
            username="photo_staff",
            email="photo-staff@example.com",
            password="Password123!",
            role=UserRole.STAFF,
        )
        self.admin = User.objects.create_user(
            username="photo_admin",
            email="photo-admin@example.com",
            password="Password123!",
            role=UserRole.ADMIN,
        )
        self.customer = User.objects.create_user(
            username="photo_customer",
            email="photo-customer@example.com",
            password="Password123!",
            role=UserRole.CUSTOMER,
        )
        self.category = Category.objects.create(name="Rice Dishes")

    def test_staff_can_upload_food_image_on_create_and_see_it_on_storefront(self):
        with override_settings(MEDIA_ROOT=self.tmpdir.name):
            self.client.force_login(self.staff)
            upload = SimpleUploadedFile("jollof.png", _make_png_bytes(), content_type="image/png")

            resp = self.client.post(
                reverse("dashboard:staff_item_create"),
                {
                    "category": self.category.pk,
                    "name": "Smoky Party Jollof",
                    "description": "Served with grilled chicken & kelewele.",
                    "price": "85.00",
                    "prep_time_minutes": "20",
                    "is_available": "on",
                    "is_featured": "on",
                    "image": upload,
                },
            )
            self.assertEqual(resp.status_code, 302)
            item = FoodItem.objects.get(name="Smoky Party Jollof")
            self.assertTrue(bool(item.image))
            self.assertIn("menu/items/", item.image.name)

            # Thumbnail shows in staff menu catalog and customer storefront
            staff_menu = self.client.get(reverse("dashboard:staff_menu"))
            self.assertContains(staff_menu, item.image.url)

            store_menu = self.client.get(reverse("menu:menu-list"))
            self.assertContains(store_menu, item.image.url)

    def test_admin_can_replace_and_clear_dish_photo(self):
        with override_settings(MEDIA_ROOT=self.tmpdir.name):
            item = FoodItem.objects.create(
                category=self.category,
                name="Banku & Tilapia",
                price="110.00",
                is_available=True,
            )
            self.client.force_login(self.admin)

            upload = SimpleUploadedFile("tilapia.png", _make_png_bytes((40, 120, 90)), content_type="image/png")
            resp = self.client.post(
                reverse("dashboard:staff_item_edit", args=[item.pk]),
                {
                    "category": self.category.pk,
                    "name": "Banku & Tilapia",
                    "description": "Freshly grilled whole tilapia.",
                    "price": "110.00",
                    "prep_time_minutes": "25",
                    "is_available": "on",
                    "image": upload,
                },
            )
            self.assertEqual(resp.status_code, 302)
            item.refresh_from_db()
            self.assertTrue(bool(item.image))

            # Clear the photo
            clear_resp = self.client.post(
                reverse("dashboard:staff_item_edit", args=[item.pk]),
                {
                    "category": self.category.pk,
                    "name": "Banku & Tilapia",
                    "price": "110.00",
                    "prep_time_minutes": "25",
                    "is_available": "on",
                    "image-clear": "on",
                },
            )
            self.assertEqual(clear_resp.status_code, 302)
            item.refresh_from_db()
            self.assertFalse(bool(item.image))

    @patch("apps.menu.forms.requests.get")
    def test_staff_can_insert_food_image_from_url(self, mock_get):
        with override_settings(MEDIA_ROOT=self.tmpdir.name):
            mock_resp = MagicMock()
            mock_resp.content = _make_png_bytes((220, 140, 40))
            mock_get.return_value = mock_resp

            self.client.force_login(self.staff)
            resp = self.client.post(
                reverse("dashboard:staff_item_create"),
                {
                    "category": self.category.pk,
                    "name": "Waakye Special",
                    "price": "75.00",
                    "prep_time_minutes": "15",
                    "is_available": "on",
                    "image_url": "https://cdn.example.test/waakye.png",
                },
            )
            self.assertEqual(resp.status_code, 302)
            item = FoodItem.objects.get(name="Waakye Special")
            self.assertTrue(bool(item.image))
            self.assertTrue(item.image.name.endswith(".png"))

    def test_customer_cannot_upload_food_images(self):
        self.client.force_login(self.customer)
        resp = self.client.get(reverse("dashboard:staff_item_create"))
        self.assertEqual(resp.status_code, 403)
