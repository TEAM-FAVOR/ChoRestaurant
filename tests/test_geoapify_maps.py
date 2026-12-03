from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from apps.accounts.models import RiderProfile
from apps.core.maps import MapsFacade
from apps.delivery.services import assign_delivery

pytestmark = [pytest.mark.django_db]


def test_geocode_returns_none_without_api_key(settings):
    settings.GEOAPIFY_API_KEY = ""
    with patch("apps.core.maps.requests.get") as mock_get:
        assert MapsFacade.geocode_address("14 Independence Ave, Takoradi") is None
        mock_get.assert_not_called()


def test_geocode_resolves_coordinates_with_api_key(settings):
    settings.GEOAPIFY_API_KEY = "test-geoapify-key"
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"results": [{"lat": 4.901601, "lon": -1.783102}]}
    mock_resp.raise_for_status.return_value = None

    with patch("apps.core.maps.requests.get", return_value=mock_resp) as mock_get:
        coords = MapsFacade.geocode_address("Ease Ashun C-35, Takoradi")

    assert coords == (Decimal("4.901601"), Decimal("-1.783102"))
    assert mock_get.call_args.kwargs["params"]["apiKey"] == "test-geoapify-key"


def test_driving_route_uses_geoapify_and_falls_back_on_error(settings):
    settings.GEOAPIFY_API_KEY = "test-geoapify-key"
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "features": [{"properties": {"distance": 6420, "time": 900}}]
    }
    mock_resp.raise_for_status.return_value = None

    with patch("apps.core.maps.requests.get", return_value=mock_resp):
        routed = MapsFacade.driving_route_estimate(5.603717, -0.186964, 5.573100, -0.196900)
    assert routed == (Decimal("6.42"), 18)

    with patch("apps.core.maps.requests.get", side_effect=OSError("offline")):
        est = MapsFacade.evaluate_destination(5.573100, -0.196900)
    assert est.distance_km > Decimal("0.00")
    assert est.estimated_travel_minutes >= 5


def test_assign_delivery_geocodes_missing_coordinates(settings, staff, user, rider):
    settings.GEOAPIFY_API_KEY = "test-geoapify-key"
    profile, _ = RiderProfile.objects.get_or_create(user=rider)
    profile.is_available = True
    profile.is_verified = True
    profile.save()

    with patch.object(
        MapsFacade,
        "geocode_address",
        return_value=(Decimal("5.573100"), Decimal("-0.196900")),
    ) as mock_geo, patch.object(
        MapsFacade,
        "driving_route_estimate",
        return_value=(Decimal("4.20"), 14),
    ):
        delivery = assign_delivery(
            order_reference="ORD-GEO-001",
            customer=user,
            destination_address="14 Independence Ave, Takoradi",
            actor=staff,
        )

    mock_geo.assert_called_once()
    assert delivery.destination_lat == Decimal("5.573100")
    assert delivery.destination_lng == Decimal("-0.196900")
    assert delivery.distance_km == Decimal("4.20")
