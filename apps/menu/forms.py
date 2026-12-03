"""
Django forms for Category and FoodItem administration.
Supports direct image uploads (PC / phone camera & gallery) and optional image URL import.
"""
from io import BytesIO
from urllib.parse import urlparse

import requests
from django import forms
from django.core.files.base import ContentFile
from django.utils.text import slugify
from PIL import Image

from .models import Category, FoodItem

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
IMAGE_FETCH_TIMEOUT_SECONDS = 8


def _download_validated_image(url: str, fallback_name: str) -> ContentFile:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise forms.ValidationError("Image URL must start with http:// or https://.")
    try:
        resp = requests.get(
            url,
            timeout=IMAGE_FETCH_TIMEOUT_SECONDS,
            headers={"User-Agent": "ChoRestaurant-MediaFetcher/1.0"},
        )
        resp.raise_for_status()
    except Exception as exc:
        raise forms.ValidationError(f"Could not download image from URL: {exc}") from exc

    raw = resp.content
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise forms.ValidationError("Image must be non-empty and under 5 MB.")

    try:
        img = Image.open(BytesIO(raw))
        img_format = (img.format or "JPEG").lower()
        img.verify()
    except Exception as exc:
        raise forms.ValidationError("The URL did not return a valid image file.") from exc

    ext = "jpg" if img_format == "jpeg" else img_format
    safe_base = slugify(fallback_name or "dish")[:40] or "dish"
    return ContentFile(raw, name=f"{safe_base}.{ext}")


class _ImageUrlMixin(forms.ModelForm):
    image_url = forms.URLField(
        required=False,
        label="Or paste an image URL",
        widget=forms.URLInput(
            attrs={
                "placeholder": "https://example.com/jollof.jpg (optional)",
            }
        ),
        help_text="Upload a photo from your device above, or paste a direct image link.",
    )

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image and hasattr(image, "size") and image.size > MAX_IMAGE_BYTES:
            raise forms.ValidationError("Image file must be 5 MB or smaller.")
        return image

    def clean(self):
        cleaned = super().clean()
        uploaded = self.files.get("image")
        url = (cleaned.get("image_url") or "").strip()
        if url and not uploaded:
            cleaned["_fetched_image"] = _download_validated_image(url, cleaned.get("name", "food"))
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        fetched = self.cleaned_data.get("_fetched_image")
        if fetched is not None:
            instance.image.save(fetched.name, fetched, save=False)
        if commit:
            instance.save()
        return instance


class CategoryForm(_ImageUrlMixin):
    class Meta:
        model = Category
        fields = (
            "name",
            "description",
            "image",
            "sort_order",
            "is_active",
        )
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Rice Dishes, Grills, Drinks"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Short category description…"}),
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
        }


class FoodItemForm(_ImageUrlMixin):
    class Meta:
        model = FoodItem
        fields = (
            "category",
            "name",
            "description",
            "price",
            "image",
            "prep_time_minutes",
            "is_available",
            "is_featured",
        )
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Smoky Jollof with Grilled Chicken"}),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "Ingredients, portion size, spice notes…"}),
            "price": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "prep_time_minutes": forms.NumberInput(attrs={"min": "0", "step": "1"}),
            "image": forms.ClearableFileInput(attrs={"accept": "image/*"}),
        }
