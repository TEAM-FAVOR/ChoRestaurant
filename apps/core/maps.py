"""
Maps & Distance Facade (Architecture §4.4 & §4.5).
Supports Geoapify Geocoding & Routing APIs when GEOAPIFY_API_KEY is configured,
with automatic offline-safe Haversine fallback when no API key is set.
"""
import hashlib
import math
from dataclasses import dataclass
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache

from .models import RestaurantSettings
from .utils import haversine_distance_km


@dataclass(frozen=True)
class RouteEstimate:
    distance_km: Decimal
    within_delivery_radius: bool
    estimated_travel_minutes: int
    origin_lat: Decimal
    origin_lng: Decimal
    destination_lat: Decimal
    destination_lng: Decimal


class MapsFacade:
    """
    Central facade for geocoding, location distance, delivery eligibility, and travel ETA.
    """

    DEFAULT_AVG_SPEED_KMH = 25.0  # Urban motorcycle dispatch average speed
    GEOAPIFY_GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
    GEOAPIFY_ROUTING_URL = "https://api.geoapify.com/v1/routing"
    REQUEST_TIMEOUT_SECONDS = 2.5
    CACHE_TTL_SECONDS = 900

    @classmethod
    def get_api_key(cls) -> str:
        return (getattr(settings, "GEOAPIFY_API_KEY", "") or "").strip()

    @classmethod
    def geocode_address(
        cls,
        address_text: str,
        country_code: str = "gh",
    ) -> tuple[Decimal, Decimal] | None:
        """
        Resolve a human-readable street address to (latitude, longitude) via Geoapify,
        strongly biased to the restaurant's local service area (Takoradi, 35km radius)
        so local searches do not erroneously resolve to Accra or other distant cities.
        """
        api_key = cls.get_api_key()
        query = (address_text or "").strip()
        if not api_key or not query:
            return None

        origin_lat, origin_lng = cls.get_restaurant_origin()
        cache_key = "maps:geo:v2:" + hashlib.md5(
            f"{country_code.lower()}:{origin_lat}:{origin_lng}:{query.lower()}".encode("utf-8")
        ).hexdigest()
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        # 1. Search strictly within 35 km of the restaurant origin (Sekondi-Takoradi) first
        # 2. Fall back to country-wide search biased toward restaurant origin only if nothing found locally
        attempts = [
            {
                "text": query,
                "limit": 1,
                "format": "json",
                "filter": f"circle:{origin_lng},{origin_lat},35000",
                "bias": f"proximity:{origin_lng},{origin_lat}",
                "apiKey": api_key,
            },
            {
                "text": query,
                "limit": 1,
                "format": "json",
                "filter": f"countrycode:{country_code.lower()}" if country_code else "",
                "bias": f"proximity:{origin_lng},{origin_lat}",
                "apiKey": api_key,
            },
        ]

        for params in attempts:
            clean_params = {k: v for k, v in params.items() if v}
            try:
                response = requests.get(
                    cls.GEOAPIFY_GEOCODE_URL,
                    params=clean_params,
                    timeout=cls.REQUEST_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                results = response.json().get("results") or []
                if results:
                    first = results[0]
                    lat = Decimal(str(first["lat"])).quantize(Decimal("0.000001"))
                    lng = Decimal(str(first["lon"])).quantize(Decimal("0.000001"))
                    result = (lat, lng)
                    cache.set(cache_key, result, cls.CACHE_TTL_SECONDS)
                    return result
            except Exception:
                return None

        return None

    @classmethod
    def driving_route_estimate(
        cls,
        origin_lat: Decimal | float,
        origin_lng: Decimal | float,
        dest_lat: Decimal | float,
        dest_lng: Decimal | float,
    ) -> tuple[Decimal, int] | None:
        """
        Fetch real road distance (km) and travel time (minutes) via Geoapify Routing API.
        Returns None when GEOAPIFY_API_KEY is unset or if routing fails.
        """
        api_key = cls.get_api_key()
        if not api_key:
            return None

        route_sig = f"{float(origin_lat):.4f},{float(origin_lng):.4f}|{float(dest_lat):.4f},{float(dest_lng):.4f}"
        cache_key = "maps:route:" + hashlib.md5(route_sig.encode("utf-8")).hexdigest()
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        params = {
            "waypoints": f"{origin_lat},{origin_lng}|{dest_lat},{dest_lng}",
            "mode": "motorcycle",
            "apiKey": api_key,
        }
        try:
            response = requests.get(
                cls.GEOAPIFY_ROUTING_URL,
                params=params,
                timeout=cls.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            features = response.json().get("features") or []
            if not features:
                return None
            props = features[0].get("properties") or {}
            meters = float(props.get("distance", 0))
            seconds = float(props.get("time", 0))
            if meters <= 0:
                return None
            distance_km = Decimal(str(meters / 1000.0)).quantize(Decimal("0.01"))
            eta_minutes = max(5, math.ceil(seconds / 60.0) + 3)
            result = (distance_km, eta_minutes)
            cache.set(cache_key, result, cls.CACHE_TTL_SECONDS)
            return result
        except Exception:
            return None

    @classmethod
    def get_restaurant_origin(cls) -> tuple[Decimal, Decimal]:
        config = RestaurantSettings.get_solo()
        return config.origin_latitude, config.origin_longitude

    @classmethod
    def calculate_distance_from_restaurant(
        cls,
        dest_lat: Decimal | float,
        dest_lng: Decimal | float,
    ) -> Decimal:
        origin_lat, origin_lng = cls.get_restaurant_origin()
        routed = cls.driving_route_estimate(origin_lat, origin_lng, dest_lat, dest_lng)
        if routed is not None:
            return routed[0]
        return haversine_distance_km(origin_lat, origin_lng, dest_lat, dest_lng)

    @classmethod
    def estimate_travel_minutes(
        cls,
        distance_km: Decimal | float,
        avg_speed_kmh: float = DEFAULT_AVG_SPEED_KMH,
    ) -> int:
        dist = float(distance_km)
        if dist <= 0:
            return 5
        minutes = math.ceil((dist / avg_speed_kmh) * 60.0) + 5
        return max(5, minutes)

    @classmethod
    def evaluate_destination(
        cls,
        dest_lat: Decimal | float,
        dest_lng: Decimal | float,
    ) -> RouteEstimate:
        config = RestaurantSettings.get_solo()
        origin_lat = config.origin_latitude
        origin_lng = config.origin_longitude
        d_lat = Decimal(str(dest_lat))
        d_lng = Decimal(str(dest_lng))

        routed = cls.driving_route_estimate(origin_lat, origin_lng, d_lat, d_lng)
        if routed is not None:
            distance_km, travel_minutes = routed
        else:
            distance_km = haversine_distance_km(origin_lat, origin_lng, d_lat, d_lng)
            travel_minutes = cls.estimate_travel_minutes(distance_km)
        within_radius = distance_km <= config.max_delivery_radius_km

        return RouteEstimate(
            distance_km=distance_km,
            within_delivery_radius=within_radius,
            estimated_travel_minutes=travel_minutes,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            destination_lat=d_lat,
            destination_lng=d_lng,
        )
