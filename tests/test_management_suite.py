from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from core.db import migrate_db
from core.utils import utc_iso, utc_now
from modules.management_suite import (
    add_crm_note,
    analyst_performance,
    approve_education_order,
    create_backup,
    create_education_order,
    create_pending_approval,
    crm_summary,
    edit_signal,
    has_education_access,
    is_admin_on_shift,
    load_backup,
    mark_renewal_event,
    renewal_events,
    resolve_pending_approval,
    set_admin_shift,
    set_crm_follow_up,
    set_signal_lifecycle,
    set_signal_metrics,
    toggle_crm_tag,
    tracking_candidates,
    update_automation_setting,
)


def fresh_db() -> dict:
    return migrate_db({})


def add_signal(db: dict, *, signal_id: int = 1, admin_id: int = 10) -> dict:
    row = {
        "id": signal_id,
        "admin_id": str(admin_id),
        "symbol": "XAUUSD",
        "side": "buy",
        "entry": "2300",
        "targets": ["2310", "2320", "2330"],
        "stop": "2290",
        "status": "open",
        "target": "both",
        "created_at": utc_iso(),
    }
    db.setdefault("signals", []).append(row)
    return row


def test_signal_lifecycle_edit_metrics_and_analyst_ranking() -> None:
    db = fresh_db()
    row = add_signal(db)
    set_signal_lifecycle(db, 1, "entry_hit", 10, price=2300)
    set_signal_lifecycle(db, 1, "tp1", 10, price=2310)
    edit_signal(db, 1, 10, "stop", "2300")
    set_signal_metrics(db, 1, 10, profit_percent=1.75, rr=1.8, max_favorable=2.1, max_adverse=-0.3)
    set_signal_lifecycle(db, 1, "manual_close", 10)

    assert row["entry_hit_at"]
    assert row["highest_target_hit"] == 1
    assert row["stop"] == "2300"
    assert row["profit_percent"] == 1.75
    assert row["rr"] == 1.8
    assert len(row["lifecycle_history"]) == 3
    assert row["edit_history"][0]["field"] == "stop"

    ranking = analyst_performance(db)
    assert ranking[0]["admin_id"] == "10"
    assert ranking[0]["wins"] == 1
    assert ranking[0]["best_symbol"] == "XAUUSD"


def test_tracking_candidate_is_not_repeated_until_status_changes() -> None:
    db = fresh_db()
    row = add_signal(db)
    first = tracking_candidates(db, {"XAUUSD": 2299.0})
    second = tracking_candidates(db, {"XAUUSD": 2298.5})
    assert first[0]["event"] == "entry_hit"
    assert second == []

    set_signal_lifecycle(db, row["id"], "entry_hit", "auto", source="test")
    target = tracking_candidates(db, {"XAUUSD": 2311.0})
    assert target[0]["event"] == "tp1"


def test_crm_notes_tags_followup_and_summary() -> None:
    db = fresh_db()
    db["users"]["77"] = {"id": 77, "username": "client", "created_at": utc_iso()}
    add_crm_note(db, 77, 1, "برای تمدید تماس بگیرید")
    toggle_crm_tag(db, 77, "مشتری وفادار")
    due = utc_now() + timedelta(days=1)
    set_crm_follow_up(db, 77, 1, utc_iso(due))

    summary = crm_summary(db, 77)
    profile = summary["profile"]
    assert profile["notes"][0]["text"] == "برای تمدید تماس بگیرید"
    assert "مشتری وفادار" in profile["tags"]
    assert profile["follow_up_at"]
    assert profile["assigned_admin"] == "1"


def test_failed_renewal_event_can_retry_with_same_code() -> None:
    db = fresh_db()
    expiry = utc_now() + timedelta(days=3)
    db["vip_users"]["44"] = {"expires_at": utc_iso(expiry), "renewal_reminders": {}}
    update_automation_setting(db, "vip_reminder_days", [3])

    first = renewal_events(db)
    assert len(first) == 1
    mark_renewal_event(db, 44, first[0]["key"], success=False, code="RETRY15", error="network")
    second = renewal_events(db)
    assert len(second) == 1
    assert second[0]["code"] == "RETRY15"


def test_two_step_approval_rejects_self_approval() -> None:
    db = fresh_db()
    row = create_pending_approval(db, "restore_backup", {"filename": "a.json"}, 10, description="restore")
    with pytest.raises(ValueError, match="نمی‌تواند"):
        resolve_pending_approval(db, row["token"], 10, True)
    approved = resolve_pending_approval(db, row["token"], 11, True)
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "11"


def test_shift_supports_normal_and_overnight_windows() -> None:
    db = fresh_db()
    set_admin_shift(db, 5, [0], "09:00", "18:00", "UTC", 1)
    monday_noon = datetime(2026, 6, 29, 12, 0, tzinfo=UTC)
    monday_evening = datetime(2026, 6, 29, 20, 0, tzinfo=UTC)
    assert is_admin_on_shift(db, 5, now=monday_noon)
    assert not is_admin_on_shift(db, 5, now=monday_evening)

    set_admin_shift(db, 5, [0], "22:00", "06:00", "UTC", 1)
    monday_late = datetime(2026, 6, 29, 23, 0, tzinfo=UTC)
    assert is_admin_on_shift(db, 5, now=monday_late)


def test_backup_round_trip(tmp_path) -> None:
    db = fresh_db()
    db["users"]["9"] = {"id": 9, "created_at": utc_iso()}
    path = create_backup(db, tmp_path, label="test")
    restored = load_backup(path, tmp_path)
    assert restored["users"]["9"]["id"] == 9
    assert restored["schema_version"] == db["schema_version"]


def test_paid_education_order_grants_only_purchased_lesson() -> None:
    db = fresh_db()
    paid = {"id": 1, "title": "دوره حرفه‌ای", "category": "پولی", "access_type": "paid", "price": 500_000}
    free = {"id": 2, "title": "مقدماتی", "category": "رایگان", "access_type": "free", "price": 0}
    db["lessons"] = [paid, free]

    assert not has_education_access(db, 20, paid)
    assert has_education_access(db, 20, free)
    order = create_education_order(db, 20, 1, "receipt-file")
    assert order["price"] == 500_000
    approve_education_order(db, order["order_id"], 1, True)
    assert has_education_access(db, 20, paid)
