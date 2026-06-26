from __future__ import annotations

from datetime import timedelta

import pytest

from core.db import migrate_db
from core.utils import utc_iso, utc_now
from modules.channel_management import (
    due_scheduled_signals,
    ensure_channel_management,
    live_status_text,
    normalize_invite_link,
    parse_schedule_time,
    schedule_signal,
    set_force_join,
    signal_board_page,
    smart_pin_text,
    update_scheduled_signal,
)
from modules.management_suite import set_signal_lifecycle


def fresh_db() -> dict:
    return migrate_db({})


def add_signal(db: dict, signal_id: int = 1, *, target: str = "both") -> dict:
    row = {
        "id": signal_id,
        "symbol": "XAUUSD",
        "side": "buy",
        "entry": "2300",
        "targets": ["2310", "2320", "2330", "2340", "2350", "2360"],
        "stop": "2290",
        "risk": "1",
        "target": target,
        "delivered_channels": ["public", "private"] if target == "both" else [target],
        "status": "open",
        "created_at": utc_iso(),
        "lifecycle_history": [],
        "highest_target_hit": 0,
    }
    db["signals"].append(row)
    return row


def test_schema_v13_contains_channel_management_defaults() -> None:
    db = fresh_db()
    assert db["schema_version"] == 15
    settings = ensure_channel_management(db, public_channel_id=-100123, private_channel_id=-100456)
    assert settings["smart_pin"]["enabled"] is True
    assert settings["live_status"]["enabled"] is True
    assert settings["force_join"]["channel_id"] == -100123


def test_force_join_link_validation_and_storage() -> None:
    db = fresh_db()
    assert normalize_invite_link("@VordexFX") == "https://t.me/VordexFX"
    row = set_force_join(
        db,
        enabled=True,
        invite_link="https://t.me/+AbCdEf12345",
        channel_id=-1001234567890,
    )
    assert row["enabled"] is True
    assert row["invite_link"].startswith("https://t.me/")
    with pytest.raises(ValueError):
        normalize_invite_link("https://example.com/channel")


def test_schedule_parser_and_queue_lifecycle() -> None:
    db = fresh_db()
    now = utc_now() + timedelta(days=1)
    run_at = parse_schedule_time(
        (now + timedelta(hours=6)).strftime("%Y-%m-%d %H:%M"),
        timezone="UTC",
        now=now,
    )
    row = schedule_signal(
        db,
        payload={"symbol": "XAUUSD", "entry": "2300"},
        target="public",
        run_at=run_at,
        admin_id=5,
    )
    assert row["status"] == "pending"
    assert due_scheduled_signals(db, now=run_at + timedelta(seconds=1))[0]["id"] == row["id"]
    update_scheduled_signal(db, row["id"], status="processing")
    update_scheduled_signal(db, row["id"], status="sent", signal_id=99)
    assert row["signal_id"] == 99
    assert due_scheduled_signals(db, now=run_at + timedelta(minutes=1)) == []


def test_board_filters_active_signals_and_paginates() -> None:
    db = fresh_db()
    add_signal(db, 1, target="public")
    add_signal(db, 2, target="private")
    closed = add_signal(db, 3, target="both")
    closed["status"] = "stop"
    public, page, pages = signal_board_page(db, channel="public", page=0, page_size=1)
    assert [row["id"] for row in public] == [1]
    assert page == 0 and pages == 1
    all_rows, _, _ = signal_board_page(db, channel="all", page=0, page_size=10)
    assert {row["id"] for row in all_rows} == {1, 2}


def test_live_status_and_smart_pin_reflect_signal_progress() -> None:
    db = fresh_db()
    row = add_signal(db)
    set_signal_lifecycle(db, row["id"], "entry_hit", 10)
    set_signal_lifecycle(db, row["id"], "tp1", 10)
    status = live_status_text(row)
    assert "وضعیت زنده سیگنال #1" in status
    assert "✅ TP1" in status
    assert "⏳ TP2" in status
    pin = smart_pin_text(db, "public")
    assert "#1" in pin and "TP1" in pin


def test_lifecycle_is_idempotent_and_supports_tp6() -> None:
    db = fresh_db()
    row = add_signal(db)
    set_signal_lifecycle(db, row["id"], "entry_hit", 10)
    with pytest.raises(ValueError, match="قبلاً"):
        set_signal_lifecycle(db, row["id"], "entry_hit", 10)
    for index in range(1, 6):
        set_signal_lifecycle(db, row["id"], f"tp{index}", 10)
    set_signal_lifecycle(db, row["id"], "tp6", 10)
    assert row["status"] == "target_complete"
    assert row["highest_target_hit"] == 6
    with pytest.raises(ValueError):
        set_signal_lifecycle(db, row["id"], "tp6", 10)
