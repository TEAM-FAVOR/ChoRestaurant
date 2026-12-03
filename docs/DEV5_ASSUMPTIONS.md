# Dev 5 assumptions (promotions, reviews, reports, QA)

Status: PROPOSAL. Dev 5 builds on this unless someone objects. Reply on the PR.

## Settled by Dev 1's merged foundation
- Country / currency: Ghana / GHS (config/settings/base.py: DEFAULT_COUNTRY, DEFAULT_CURRENCY).
- Roles: accounts.User.role = CUSTOMER, STAFF, RIDER, ADMIN. Dev 5 uses apps.core.permissions.role_required.
- Custom User, menu.FoodItem and TimeStampedModel are used as they are. Dev 5 does not modify them.

## Taken from docs/schema.sql
- Order status: PENDING, CONFIRMED, PREPARING, READY_FOR_PICKUP, OUT_FOR_DELIVERY, DELIVERED, CANCELLED
- Payment status: PENDING, SUCCESS, FAILED, REFUNDED
- Delivery status: ASSIGNED, IN_TRANSIT, DELIVERED, FAILED, CANCELLED
- Discount type: PERCENTAGE, FIXED. Review rating: VERY_BAD .. EXCELLENT, one review per order.
- Revenue = sum of orders_order.total where status = DELIVERED (as in vw_daily_sales).

## Schema additions Dev 5 proposes (need team approval)
- promotions_promocode: per_user_limit (INT NULL, default 1), max_discount_amount (NUMERIC(12,2) NULL),
  applies_to_delivery_fee (BOOLEAN default FALSE; PRD: delivery fees excluded unless a promo targets them)
- new table promotions_promoredemption (promo, user, order_id UNIQUE, discount_amount, redeemed_at):
  idempotent redemption and per-customer limits
- reviews_review: hidden_reason, hidden_by_id, hidden_at (moderation audit trail)

## Checkout contract with Dev 3
- validate_promo(code, subtotal, user, delivery_fee) -> PromoResult(valid, discount, reason, message, promo). Read-only.
- After payment status is SUCCESS (server-verified): record_redemption(code=, user=, order_id=, discount_amount=).
  Idempotent per order. A failed or abandoned payment never uses up a code.
- Dev 3 stores discount_total on the order. Dev 5 reports read stored snapshots.
- Until orders.Order exists, Dev 5 stores order_id as a plain integer (OneToOne later) and
  dashboard reports use mock data. Reports read orders.Order / orders.OrderItem automatically once they exist
  (fields: placed_at, status, total, delivery_fee, discount_total; order items: name_snapshot, quantity).

## Requests for other developers
- Dev 1 (one line, shared file): in config/urls.py add
  path("dashboard/", include("apps.dashboard.urls"))
- Dev 3: valid status transitions; services for listing, updating, cancelling and refunding orders.
- Dev 4: delivery event names/payloads; how to register Celery tasks (promotion scheduling, report exports).
- Dev 2: who builds the review form and the promo banner display.
- Lead: API_DOCUMENTATION.md section for promotions/reviews, PR reviewer for Dev 5, first integration demo date.