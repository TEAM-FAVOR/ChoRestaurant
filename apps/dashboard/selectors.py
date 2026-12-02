"""
Report data for the dashboard. The calculations are plain functions over lists of
dicts, so they are tested without a database and do not care where rows come from.
load_orders / load_order_items read Dev 3's models when the 'orders' app exists and
fall back to deterministic mock data until then (see apps/dev5_adapter.py).
"""
import random
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone

from apps import dev5_adapter as adapter

ZERO = Decimal("0.00")
CENT = Decimal("0.01")

FOODS = [("Jollof rice & chicken", 5), ("Waakye special", 4), ("Banku & grilled tilapia", 3),
         ("Kelewele", 3), ("Fried rice & beef", 2), ("Red red & plantain", 2)]


def using_mock():
    return adapter.order_model() is None or getattr(settings, "DASHBOARD_USE_MOCK", False)


def date_range(days, today=None):
    end = today or timezone.localdate()
    return end - timedelta(days=days - 1), end


def _days(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


# ----- data sources -----------------------------------------------------------
def mock_orders(start, end):
    today, rows = timezone.localdate(), []
    for day in _days(start, end):
        rng = random.Random(day.toordinal())
        for _ in range(rng.randint(8, 14) + (6 if day.weekday() in (4, 5) else 0)):
            roll = rng.random()
            status = "CANCELLED" if roll < 0.06 else "DELIVERED"
            if day == today and roll > 0.8:
                status = rng.choice(["PENDING", "PREPARING", "OUT_FOR_DELIVERY"])
            fee = Decimal(rng.choice([8, 10, 12, 15]))
            rows.append({"day": day, "status": status, "total": Decimal(rng.randint(35, 140)) + fee,
                         "delivery_fee": fee, "discount_total": ZERO})
    return rows


def mock_items(start, end):
    items = []
    for day in _days(start, end):
        rng = random.Random(day.toordinal() + 7)
        for name, weight in FOODS:
            items.append({"name": name, "quantity": rng.randint(0, 5) * weight})
    return items


def load_orders(start, end):
    if using_mock():
        return mock_orders(start, end)
    qs = adapter.order_model().objects.filter(placed_at__date__gte=start, placed_at__date__lte=end)
    return [{"day": timezone.localtime(r["placed_at"]).date(), "status": r["status"], "total": r["total"],
             "delivery_fee": r["delivery_fee"], "discount_total": r["discount_total"]}
            for r in qs.values("placed_at", "status", "total", "delivery_fee", "discount_total")]


def load_order_items(start, end):
    if using_mock() or adapter.orderitem_model() is None:
        return mock_items(start, end)
    qs = (adapter.orderitem_model().objects
          .filter(order__placed_at__date__gte=start, order__placed_at__date__lte=end)
          .exclude(order__status="CANCELLED"))
    return [{"name": r["name_snapshot"], "quantity": r["quantity"]}
            for r in qs.values("name_snapshot", "quantity")]


# ----- calculations (pure) ----------------------------------------------------
def revenue_summary(rows):
    delivered = [r for r in rows if r["status"] == adapter.ORDER_DELIVERED_STATUS]
    cancelled = sum(1 for r in rows if r["status"] == "CANCELLED")
    revenue = sum((Decimal(r["total"]) for r in delivered), ZERO)
    return {
        "revenue": revenue,
        "orders": len(rows) - cancelled,
        "delivered": len(delivered),
        "cancelled": cancelled,
        "avg_order": (revenue / len(delivered)).quantize(CENT) if delivered else ZERO,
        "cancel_rate": (Decimal(cancelled) * 100 / len(rows)).quantize(Decimal("0.1")) if rows else ZERO,
    }


def daily_sales(rows, start, end):
    out = {d: {"day": d, "orders": 0, "cancelled": 0, "revenue": ZERO} for d in _days(start, end)}
    for r in rows:
        d = out.get(r["day"])
        if d is None:
            continue
        if r["status"] == "CANCELLED":
            d["cancelled"] += 1
        else:
            d["orders"] += 1
        if r["status"] == adapter.ORDER_DELIVERED_STATUS:
            d["revenue"] += Decimal(r["total"])

    days = list(out.values())
    top = max((d["revenue"] for d in days), default=ZERO)

    previous_revenue = None
    for d in days:
        d["pct"] = int(d["revenue"] / top * 100) if top else 0

        current_revenue = d["revenue"]

        if previous_revenue is None:
            d["trend"] = "neutral"
            d["change_label"] = "No previous-day comparison"
        elif current_revenue > previous_revenue:
            d["trend"] = "up"
            if previous_revenue == ZERO:
                d["change_label"] = "New"
            else:
                change = (
                    (current_revenue - previous_revenue) * 100 / previous_revenue
                ).quantize(Decimal("0.1"))
                d["change_label"] = f"+{change}%"
        elif current_revenue < previous_revenue:
            d["trend"] = "down"
            change = (
                (current_revenue - previous_revenue) * 100 / previous_revenue
            ).quantize(Decimal("0.1"))
            d["change_label"] = f"{change}%"
        else:
            d["trend"] = "neutral"
            d["change_label"] = "0.0%"

        previous_revenue = current_revenue

    return days


def status_breakdown(rows):
    counts = Counter(r["status"] for r in rows)
    return [(s, counts[s]) for s in adapter.ORDER_STATUSES if counts[s]]


def popular_food(items, limit=6):
    totals = Counter()
    for i in items:
        totals[i["name"]] += i["quantity"]
    ranked = [(n, q) for n, q in totals.most_common(limit) if q > 0]
    top = ranked[0][1] if ranked else 0
    return [{"name": n, "quantity": q, "pct": int(q / top * 100)} for n, q in ranked]


def review_analytics():
    from apps.reviews import services
    from apps.reviews.models import Rating, Review
    visible = Review.objects.filter(is_visible=True)
    dist = {value: visible.filter(overall_rating=value).count() for value in Rating.values}
    biggest = max(dist.values(), default=0)
    return {
        "averages": services.average_ratings(visible),
        "hidden": Review.objects.filter(is_visible=False).count(),
        "distribution": [{"label": label, "count": dist[value],
                          "pct": int(dist[value] / biggest * 100) if biggest else 0}
                         for value, label in Rating.choices],
    }


def promo_status(promo, now=None):
    now = now or timezone.now()
    if not promo.is_active:
        return "Inactive", "mute"
    if now < promo.valid_from:
        return "Scheduled", "warn"
    if promo.valid_until is not None and now > promo.valid_until:
        return "Expired", "bad"
    if promo.max_uses is not None and promo.used_count >= promo.max_uses:
        return "Used up", "bad"
    return "Live", "good"