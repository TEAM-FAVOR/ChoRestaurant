from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps import dev5_adapter as adapter
from apps.accounts.forms import StaffCreationForm, UserProfileUpdateForm
from apps.accounts.models import RiderProfile, User, UserRole
from apps.core.permissions import role_required
from apps.promotions.models import Campaign, PromoCode
from apps.reviews import services as review_services
from apps.reviews.models import Rating, Review

from . import selectors
from .forms import CampaignForm, PromoCodeForm

ADMIN = adapter.DASHBOARD_ADMIN_ROLES
STAFF = adapter.STAFF_AREA_ROLES


def _ctx(request, active, **extra):
    return {"active": active, "user_role": adapter.user_role(request.user),
            "currency": adapter.currency_code(), **extra}


@role_required(*STAFF)
def home(request):
    if adapter.user_role(request.user) in ADMIN:
        return redirect("dashboard:reports")
    return redirect("dashboard:staff_home")


# ----- staff ------------------------------------------------------------------
@role_required(*STAFF)
def staff_home(request):
    from apps.accounts.models import RiderProfile
    from apps.delivery.models import Delivery
    from apps.menu.models import FoodItem
    from apps.orders.models import Order, OrderStatus

    today = timezone.localdate()
    rows = selectors.load_orders(today, today)

    active_kitchen_count = Order.objects.filter(
        status__in=(OrderStatus.PENDING, OrderStatus.CONFIRMED, OrderStatus.PREPARING)
    ).count()
    assigned_refs = set(Delivery.objects.values_list("order_reference", flat=True))
    awaiting_dispatch_count = (
        Order.objects.filter(status=OrderStatus.READY_FOR_PICKUP)
        .exclude(reference__in=assigned_refs)
        .count()
    )
    available_riders_count = RiderProfile.objects.filter(
        is_available=True, is_verified=True, user__is_active=True
    ).count()
    sold_out_items_count = FoodItem.objects.filter(is_available=False).count()
    recent_orders = list(
        Order.objects.select_related("customer")
        .exclude(status__in=(OrderStatus.DELIVERED, OrderStatus.CANCELLED))
        .order_by("placed_at")[:8]
    )

    return render(
        request,
        "staff/home.html",
        _ctx(
            request,
            "staff",
            today=today,
            summary=selectors.revenue_summary(rows),
            statuses=selectors.status_breakdown(rows),
            mock=selectors.using_mock(),
            active_kitchen_count=active_kitchen_count,
            awaiting_dispatch_count=awaiting_dispatch_count,
            available_riders_count=available_riders_count,
            sold_out_items_count=sold_out_items_count,
            recent_orders=recent_orders,
        ),
    )


# ----- reports ----------------------------------------------------------------
def _days(value):
    return int(value) if value in ("7", "14", "30") else 14


@role_required(*ADMIN)
def reports(request):
    days = _days(request.GET.get("days"))
    status = request.GET.get("status", "")
    start, end = selectors.date_range(days)
    rows = selectors.load_orders(start, end)
    if status in adapter.ORDER_STATUSES:
        rows = [r for r in rows if r["status"] == status]
    else:
        status = ""
    return render(request, "admin/dashboard/reports.html", _ctx(
        request, "reports", days=days, status=status, start=start, end=end,
        all_statuses=adapter.ORDER_STATUSES, summary=selectors.revenue_summary(rows),
        daily=selectors.daily_sales(rows, start, end), breakdown=selectors.status_breakdown(rows),
        popular=selectors.popular_food(selectors.load_order_items(start, end)),
        reviews=selectors.review_analytics(), mock=selectors.using_mock()))


# ----- generic create/edit ----------------------------------------------------
def _edit(request, form_class, instance, title, back, saved, active, before_save=None):
    form = form_class(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if before_save:
            before_save(obj)
        obj.save()
        form.save_m2m()
        messages.success(request, saved)
        return redirect(back)
    return render(request, "admin/dashboard/form.html",
                  _ctx(request, active, form=form, title=title, back=reverse(back)))


# ----- promotions -------------------------------------------------------------
@role_required(*ADMIN)
def promo_list(request):
    now = timezone.now()
    promos = list(PromoCode.objects.select_related("campaign"))
    for p in promos:
        p.status_label, p.status_tone = selectors.promo_status(p, now)
    return render(request, "admin/dashboard/promo_list.html", _ctx(request, "promos", promos=promos))


@role_required(*ADMIN)
def promo_create(request):
    return _edit(request, PromoCodeForm, None, "New promo code", "dashboard:promos", "Promo code created.", "promos")


@role_required(*ADMIN)
def promo_edit(request, pk):
    return _edit(request, PromoCodeForm, get_object_or_404(PromoCode, pk=pk), "Edit promo code",
                 "dashboard:promos", "Promo code saved.", "promos")


@role_required(*ADMIN)
@require_POST
def promo_toggle(request, pk):
    promo = get_object_or_404(PromoCode, pk=pk)
    promo.is_active = not promo.is_active
    promo.save()
    messages.success(request, f"{promo.code} is now {'active' if promo.is_active else 'inactive'}.")
    return redirect("dashboard:promos")


@role_required(*ADMIN)
def campaign_list(request):
    now = timezone.now()
    campaigns = list(Campaign.objects.all())
    for c in campaigns:
        c.running = c.is_running(now)
    return render(request, "admin/dashboard/campaign_list.html", _ctx(request, "campaigns", campaigns=campaigns))


@role_required(*ADMIN)
def campaign_create(request):
    def set_owner(obj):
        obj.created_by = request.user
    return _edit(request, CampaignForm, None, "New campaign", "dashboard:campaigns",
                 "Campaign created.", "campaigns", before_save=set_owner)


@role_required(*ADMIN)
def campaign_edit(request, pk):
    return _edit(request, CampaignForm, get_object_or_404(Campaign, pk=pk), "Edit campaign",
                 "dashboard:campaigns", "Campaign saved.", "campaigns")


# ----- review moderation ------------------------------------------------------
@role_required(*ADMIN)
def review_list(request):
    state = request.GET.get("state", "all")
    qs = Review.objects.select_related("customer")
    if state == "visible":
        qs = qs.filter(is_visible=True)
    elif state == "hidden":
        qs = qs.filter(is_visible=False)
    else:
        state = "all"
    rating = request.GET.get("rating", "")
    if rating in Rating.values:
        qs = qs.filter(overall_rating=rating)
    else:
        rating = ""
    return render(request, "admin/dashboard/reviews.html", _ctx(
        request, "reviews", reviews=qs, state=state, rating=rating, ratings=Rating.choices,
        stats=selectors.review_analytics()))


@role_required(*ADMIN)
@require_POST
def review_hide(request, pk):
    review = get_object_or_404(Review, pk=pk)
    review_services.hide_review(review=review, staff_user=request.user,
                                reason=request.POST.get("reason", "").strip()[:200])
    messages.success(request, "Review hidden. It is kept, not deleted.")
    return redirect("dashboard:reviews")


@role_required(*ADMIN)
@require_POST
def review_restore(request, pk):
    review_services.restore_review(review=get_object_or_404(Review, pk=pk))
    messages.success(request, "Review restored.")
    return redirect("dashboard:reviews")


# ----- admin: team & staff management -----------------------------------------
@role_required(*ADMIN)
def team_list(request):
    members = list(
        User.objects.filter(role__in=(UserRole.STAFF, UserRole.ADMIN)).order_by("role", "username")
    )
    staff_count = sum(1 for m in members if m.role == UserRole.STAFF)
    admin_count = sum(1 for m in members if m.role == UserRole.ADMIN)
    active_count = sum(1 for m in members if m.is_active)
    pending_riders = RiderProfile.objects.filter(is_verified=False, user__is_active=True).count()
    return render(
        request,
        "admin/dashboard/team_list.html",
        _ctx(
            request,
            "team",
            members=members,
            staff_count=staff_count,
            admin_count=admin_count,
            active_count=active_count,
            pending_riders=pending_riders,
        ),
    )


@role_required(*ADMIN)
def staff_create(request):
    form = StaffCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        member = form.save()
        try:
            from apps.notifications.events import notify_welcome_user

            notify_welcome_user(member)
        except Exception:
            pass
        messages.success(
            request,
            f"Created {member.get_role_display()} account for {member.username}.",
        )
        return redirect("dashboard:team_list")
    return render(
        request,
        "admin/dashboard/form.html",
        _ctx(
            request,
            "team",
            form=form,
            title="Add staff member",
            back=reverse("dashboard:team_list"),
        ),
    )


@role_required(*ADMIN)
@require_POST
def staff_toggle(request, pk):
    member = get_object_or_404(User, pk=pk, role__in=(UserRole.STAFF, UserRole.ADMIN))
    if member.pk == request.user.pk:
        messages.error(request, "You cannot deactivate your own administrator account.")
        return redirect("dashboard:team_list")
    member.is_active = not member.is_active
    member.save(update_fields=["is_active"])
    state = "active" if member.is_active else "inactive"
    messages.success(request, f"{member.username} is now {state}.")
    return redirect("dashboard:team_list")


# ----- admin / staff profile --------------------------------------------------
@role_required(*STAFF)
def profile(request):
    user = request.user
    action = request.POST.get("action", "") if request.method == "POST" else ""
    profile_form = UserProfileUpdateForm(
        request.POST if action == "update_profile" else None,
        instance=user,
    )
    password_form = PasswordChangeForm(
        user,
        request.POST if action == "change_password" else None,
    )

    if request.method == "POST":
        if action == "update_profile" and profile_form.is_valid():
            profile_form.save()
            messages.success(request, "Account profile updated.")
            return redirect("dashboard:profile")
        if action == "change_password" and password_form.is_valid():
            updated_user = password_form.save()
            update_session_auth_hash(request, updated_user)
            messages.success(request, "Password updated successfully.")
            return redirect("dashboard:profile")

    return render(
        request,
        "admin/dashboard/profile.html",
        _ctx(
            request,
            "profile",
            profile_form=profile_form,
            password_form=password_form,
        ),
    )