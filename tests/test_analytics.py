from __future__ import annotations

from datetime import UTC, datetime, timedelta

from core.db import migrate_db
from core.utils import utc_iso
from modules.analytics import admin_dashboard_snapshot, user_account_snapshot


def fresh_db() -> dict:
    return migrate_db({})


def test_user_account_snapshot_aggregates_personal_data() -> None:
    now = datetime(2026, 6, 26, 12, 0, tzinfo=UTC)
    db = fresh_db()
    db["users"] = {
        "10": {"id": 10, "first_name": "Ali", "created_at": utc_iso(now - timedelta(days=30)), "last_seen_at": utc_iso(now)},
        "20": {"id": 20, "first_name": "Sara", "created_at": utc_iso(now - timedelta(days=10)), "last_seen_at": utc_iso(now)},
    }
    db["user_points"] = {"10": 120, "20": 300}
    db["vip_users"]["10"] = {"status": "active", "expires_at": utc_iso(now + timedelta(days=5))}
    db["vip_orders"] = [
        {"order_id": "VIP-1", "user_id": 10, "status": "approved", "price": 500_000, "created_at": utc_iso(now - timedelta(days=5))},
        {"order_id": "VIP-2", "user_id": 10, "status": "pending", "price": 600_000, "created_at": utc_iso(now)},
    ]
    db["lessons"] = [{"id": 7, "title": "Risk", "access_type": "paid", "price": 100_000}]
    db["education_access"] = {"10": {"7": {"granted_at": utc_iso(now)}}}
    db["education_orders"] = [
        {"order_id": "EDU-1", "user_id": "10", "lesson_id": 7, "lesson_title": "Risk", "status": "approved", "price": 100_000, "created_at": utc_iso(now)}
    ]
    db["tickets"] = [{"id": 1, "user_id": "10", "status": "open", "created_at": utc_iso(now), "updated_at": utc_iso(now)}]
    db["price_alerts"] = [{"id": 1, "user_id": "10", "status": "active"}]
    db["user_referrals"] = {"10": {"invited": ["31", "32"], "points_awarded": 20}}

    result = user_account_snapshot(db, 10, now=now)

    assert result["vip_active"] is True
    assert result["vip_days_left"] == 5
    assert result["vip_approved_count"] == 1
    assert result["vip_pending_count"] == 1
    assert result["vip_spend"] == 500_000
    assert result["accessible_lesson_count"] == 1
    assert result["open_ticket_count"] == 1
    assert result["active_alert_count"] == 1
    assert result["referral_count"] == 2
    assert result["rank"] == 2


def test_user_account_snapshot_handles_empty_or_legacy_sections() -> None:
    db = fresh_db()
    db["users"]["99"] = {"id": 99}
    result = user_account_snapshot(db, 99, now=datetime(2026, 6, 26, tzinfo=UTC))
    assert result["vip_active"] is False
    assert result["vip_order_count"] == 0
    assert result["education_order_count"] == 0
    assert result["ticket_count"] == 0
    assert result["rank"] == 1


def test_admin_dashboard_uses_canonical_ticket_key_and_calculates_revenue() -> None:
    now = datetime(2026, 6, 26, 12, 0, tzinfo=UTC)
    db = fresh_db()
    db["users"] = {
        "1": {"id": 1, "created_at": utc_iso(now - timedelta(hours=1)), "last_seen_at": utc_iso(now)},
        "2": {"id": 2, "created_at": utc_iso(now - timedelta(days=20)), "last_seen_at": utc_iso(now - timedelta(days=10))},
    }
    db["tickets"] = [
        {"id": 1, "user_id": "1", "status": "open", "created_at": utc_iso(now - timedelta(days=2)), "updated_at": utc_iso(now - timedelta(days=2))},
        {"id": 2, "user_id": "2", "status": "closed", "created_at": utc_iso(now - timedelta(days=3)), "updated_at": utc_iso(now), "closed_at": utc_iso(now)},
    ]
    db["vip_orders"] = [
        {"order_id": "A", "user_id": 1, "status": "approved", "price": 500_000, "approved_at": utc_iso(now - timedelta(hours=1))},
        {"order_id": "B", "user_id": 1, "status": "approved", "price": 600_000, "approved_at": utc_iso(now - timedelta(days=5))},
        {"order_id": "C", "user_id": 2, "status": "pending", "price": 700_000, "created_at": utc_iso(now)},
    ]
    db["education_orders"] = [
        {"order_id": "EDU-1", "user_id": "2", "status": "approved", "price": 100_000, "reviewed_at": utc_iso(now - timedelta(hours=2))}
    ]

    result = admin_dashboard_snapshot(db, now=now, timezone="UTC")

    assert result["support"]["open"] == 1
    assert result["support"]["stale_24h"] == 1
    assert result["support"]["closed_7d"] == 1
    assert result["sales"]["total"]["today"] == 600_000
    assert result["sales"]["total"]["days_7"] == 1_200_000
    assert result["vip"]["pending_orders"] == 1
    assert result["users"]["unique_vip_buyers"] == 1
    assert result["users"]["repeat_vip_buyers"] == 1
    assert result["users"]["segments"]["repeat_buyer"] == 1


def test_admin_dashboard_tracks_vip_expiry_and_signal_performance() -> None:
    now = datetime(2026, 6, 26, 12, 0, tzinfo=UTC)
    db = fresh_db()
    db["users"] = {"1": {"id": 1}, "2": {"id": 2}, "3": {"id": 3}}
    db["vip_users"] = {
        "1": {"status": "active", "expires_at": utc_iso(now + timedelta(days=3))},
        "2": {"status": "active", "expires_at": utc_iso(now + timedelta(days=20))},
        "3": {"status": "expired", "expires_at": utc_iso(now - timedelta(days=1))},
    }
    db["signals"] = [
        {"id": 1, "status": "target_complete", "highest_target_hit": 3, "profit_percent": 2.5},
        {"id": 2, "status": "stop", "profit_percent": -1.0},
        {"id": 3, "status": "open"},
        {"id": 4, "status": "cancelled"},
    ]

    result = admin_dashboard_snapshot(db, now=now)

    assert result["vip"]["active"] == 2
    assert result["vip"]["expiring_7d"] == 1
    assert result["vip"]["expired"] == 1
    assert result["signals"]["active"] == 1
    assert result["signals"]["wins"] == 1
    assert result["signals"]["losses"] == 1
    assert result["signals"]["win_rate"] == 50.0
    assert result["signals"]["profit_percent_sum"] == 1.5
