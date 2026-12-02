from datetime import date, timedelta
from decimal import Decimal

from apps.dashboard import selectors
from apps.promotions.models import PromoCode
from django.utils import timezone

D = Decimal
DAY = date(2026, 11, 10)


def row(status, total, day=DAY):
    return {"day": day, "status": status, "total": D(total), "delivery_fee": D(10), "discount_total": D(0)}


def test_revenue_counts_only_delivered_orders():
    s = selectors.revenue_summary([row("DELIVERED", 100), row("DELIVERED", 50), row("PENDING", 80), row("CANCELLED", 70)])
    assert s["revenue"] == D("150.00") and s["orders"] == 3 and s["delivered"] == 2
    assert s["cancelled"] == 1 and s["avg_order"] == D("75.00") and s["cancel_rate"] == D("25.0")


def test_summary_of_nothing_is_zero():
    s = selectors.revenue_summary([])
    assert s["revenue"] == 0 and s["avg_order"] == 0 and s["cancel_rate"] == 0


def test_daily_sales_zero_fills_the_range():
    start, end = DAY - timedelta(days=2), DAY
    days = selectors.daily_sales([row("DELIVERED", 100), row("CANCELLED", 30)], start, end)
    assert [d["day"] for d in days] == [start, start + timedelta(days=1), end]
    assert days[-1]["revenue"] == D("100") and days[-1]["orders"] == 1 and days[-1]["cancelled"] == 1
    assert days[0]["revenue"] == 0 and days[-1]["pct"] == 100 and days[0]["pct"] == 0


def test_daily_sales_calculates_day_over_day_trends():
    start = DAY - timedelta(days=2)
    rows = [
        row("DELIVERED", 100, start),
        row("DELIVERED", 150, start + timedelta(days=1)),
        row("DELIVERED", 75, DAY),
    ]

    days = selectors.daily_sales(rows, start, DAY)

    assert days[0]["trend"] == "neutral"
    assert days[0]["change_label"] == "No previous-day comparison"
    assert days[1]["trend"] == "up"
    assert days[1]["change_label"] == "+50.0%"
    assert days[2]["trend"] == "down"
    assert days[2]["change_label"] == "-50.0%"


def test_daily_sales_handles_zero_previous_revenue():
    start = DAY - timedelta(days=1)
    rows = [row("DELIVERED", 0, start), row("DELIVERED", 120, DAY)]

    days = selectors.daily_sales(rows, start, DAY)

    assert days[1]["trend"] == "up"
    assert days[1]["change_label"] == "New"


def test_daily_sales_marks_unchanged_revenue_neutral():
    start = DAY - timedelta(days=1)
    rows = [row("DELIVERED", 80, start), row("DELIVERED", 80, DAY)]

    days = selectors.daily_sales(rows, start, DAY)

    assert days[1]["trend"] == "neutral"
    assert days[1]["change_label"] == "0.0%"

def test_rows_outside_the_range_are_ignored():
    days = selectors.daily_sales([row("DELIVERED", 100, DAY - timedelta(days=30))], DAY, DAY)
    assert days[0]["revenue"] == 0


def test_popular_food_aggregates_and_ranks():
    items = [{"name": "Jollof", "quantity": 3}, {"name": "Waakye", "quantity": 1},
             {"name": "Jollof", "quantity": 2}, {"name": "Kelewele", "quantity": 0}]
    ranked = selectors.popular_food(items)
    assert [(r["name"], r["quantity"]) for r in ranked] == [("Jollof", 5), ("Waakye", 1)]
    assert ranked[0]["pct"] == 100 and ranked[1]["pct"] == 20


def test_status_breakdown_follows_schema_order():
    rows = [row("DELIVERED", 1), row("PENDING", 1), row("DELIVERED", 1)]
    assert selectors.status_breakdown(rows) == [("PENDING", 1), ("DELIVERED", 2)]


def test_mock_data_is_deterministic():
    assert selectors.mock_orders(DAY, DAY) == selectors.mock_orders(DAY, DAY)
    assert selectors.mock_items(DAY, DAY) == selectors.mock_items(DAY, DAY)


def test_promo_status_labels():
    now = timezone.now()
    def p(**kw):
        base = dict(code="X", is_active=True, valid_from=now - timedelta(days=1),
                    valid_until=now + timedelta(days=1), max_uses=None, used_count=0)
        base.update(kw)
        return PromoCode(**base)
    assert selectors.promo_status(p())[0] == "Live"
    assert selectors.promo_status(p(is_active=False))[0] == "Inactive"
    assert selectors.promo_status(p(valid_from=now + timedelta(hours=1)))[0] == "Scheduled"
    assert selectors.promo_status(p(valid_until=now - timedelta(hours=1)))[0] == "Expired"
    assert selectors.promo_status(p(valid_until=None))[0] == "Live"
    assert selectors.promo_status(p(max_uses=5, used_count=5))[0] == "Used up"