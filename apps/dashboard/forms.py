from django import forms

from apps.promotions.models import Campaign, PromoCode

DT_FORMAT = "%Y-%m-%dT%H:%M"
DT_INPUTS = [DT_FORMAT, "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]


def _dt():
    return forms.DateTimeInput(format=DT_FORMAT, attrs={"type": "datetime-local"})


class _DateTimeForm(forms.ModelForm):
    datetime_fields = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.datetime_fields:
            self.fields[name].input_formats = DT_INPUTS


class PromoCodeForm(_DateTimeForm):
    datetime_fields = ("valid_from", "valid_until")

    class Meta:
        model = PromoCode
        fields = ["code", "campaign", "discount_type", "discount_value", "min_order_amount", "max_uses",
                  "per_user_limit", "max_discount_amount", "applies_to_delivery_fee",
                  "valid_from", "valid_until", "is_active"]
        widgets = {"valid_from": _dt(), "valid_until": _dt()}


class CampaignForm(_DateTimeForm):
    datetime_fields = ("start_date", "end_date")

    class Meta:
        model = Campaign
        fields = ["title", "slug", "description", "banner_image", "discount_type", "discount_value",
                  "start_date", "end_date", "items", "is_active"]
        widgets = {"start_date": _dt(), "end_date": _dt()}