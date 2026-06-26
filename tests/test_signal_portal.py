from __future__ import annotations

from core.db import migrate_db
from modules.signal_portal import (
    current_signal_cycle,
    reserve_signal_identity,
    reset_signal_cycle,
    set_user_signal_choice,
    signal_display_number,
    signal_portal_stats,
    user_visible_signals,
)


def test_signal_cycle_resets_display_numbers_without_reusing_internal_ids() -> None:
    db = migrate_db({})
    first = reserve_signal_identity(db)
    db["signals"].append(
        {
            **first,
            "symbol": "XAUUSD",
            "target": "public",
            "delivered_channels": ["public"],
            "status": "open",
        }
    )
    second = reserve_signal_identity(db)
    assert first["display_number"] == 1
    assert second["display_number"] == 2

    result = reset_signal_cycle(db, 99)
    assert result["archived_signals"] == 1
    assert db["signals"] == []
    assert db["signal_archive"][0]["display_number"] == 1
    assert current_signal_cycle(db)["next_number"] == 1

    third = reserve_signal_identity(db)
    assert third["display_number"] == 1
    assert third["id"] > second["id"]
    assert third["cycle_id"] == first["cycle_id"] + 1


def test_user_signal_visibility_and_personal_stats() -> None:
    db = migrate_db({})
    public = reserve_signal_identity(db)
    private = reserve_signal_identity(db)
    db["signals"] = [
        {
            **public,
            "symbol": "XAUUSD",
            "target": "public",
            "delivered_channels": ["public"],
            "status": "target_complete",
            "highest_target_hit": 2,
            "profit_percent": 2.5,
        },
        {
            **private,
            "symbol": "EURUSD",
            "target": "private",
            "delivered_channels": ["private"],
            "status": "stop",
            "profit_percent": -1.0,
        },
    ]
    assert [signal_display_number(row) for row in user_visible_signals(db, vip=False)] == [1]
    assert [signal_display_number(row) for row in user_visible_signals(db, vip=True)] == [2, 1]

    set_user_signal_choice(db, 42, public["id"], "taken")
    set_user_signal_choice(db, 42, private["id"], "taken")
    normal = signal_portal_stats(db, 42, vip=False)
    vip = signal_portal_stats(db, 42, vip=True)
    assert normal["taken"] == 1
    assert normal["taken_wins"] == 1
    assert vip["taken"] == 2
    assert vip["taken_wins"] == 1
    assert vip["taken_losses"] == 1
    assert vip["taken_profit_sum"] == 1.5


def test_reset_cancels_pending_scheduled_signals() -> None:
    db = migrate_db({})
    db["scheduled_signals"] = [{"id": 1, "status": "pending"}, {"id": 2, "status": "sent"}]
    result = reset_signal_cycle(db, 1)
    assert result["cancelled_schedules"] == 1
    assert db["scheduled_signals"][0]["status"] == "cancelled"
    assert db["scheduled_signals"][1]["status"] == "sent"
