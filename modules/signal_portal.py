from __future__ import annotations

from typing import Any

from core.db import next_id
from core.utils import utc_iso
from modules.management_suite import FINAL_SIGNAL_STATUSES, signal_status_label


def ensure_signal_portal(db: dict[str, Any]) -> dict[str, Any]:
    """Normalize the current signal cycle, archive and user choices.

    Internal signal ids stay globally unique. ``display_number`` is the number
    shown to users and may restart from one whenever an admin starts a new
    cycle.
    """
    archive = db.setdefault("signal_archive", [])
    if not isinstance(archive, list):
        archive = []
        db["signal_archive"] = archive

    choices = db.setdefault("user_signal_choices", {})
    if not isinstance(choices, dict):
        choices = {}
        db["user_signal_choices"] = choices

    cycle = db.setdefault("signal_cycle", {})
    if not isinstance(cycle, dict):
        cycle = {}
        db["signal_cycle"] = cycle
    cycle_id = max(1, int(cycle.get("current_id", 1) or 1))
    cycle.setdefault("current_id", cycle_id)
    if not cycle.get("started_at"):
        cycle["started_at"] = utc_iso()
    cycle.setdefault("started_by", "migration")
    reset_history = cycle.setdefault("reset_history", [])
    if not isinstance(reset_history, list):
        reset_history = []
        cycle["reset_history"] = reset_history

    highest = 0
    signals = db.setdefault("signals", [])
    if not isinstance(signals, list):
        signals = []
        db["signals"] = signals
    for row in signals:
        if not isinstance(row, dict):
            continue
        row.setdefault("cycle_id", cycle_id)
        if not int(row.get("display_number", 0) or 0):
            row["display_number"] = int(row.get("id", 0) or 0)
        if int(row.get("cycle_id", cycle_id) or cycle_id) == cycle_id:
            highest = max(highest, int(row.get("display_number", 0) or 0))
    next_number = max(1, int(cycle.get("next_number", 1) or 1), highest + 1)
    cycle["next_number"] = next_number
    return cycle


def reserve_signal_identity(db: dict[str, Any]) -> dict[str, int]:
    cycle = ensure_signal_portal(db)
    display_number = max(1, int(cycle.get("next_number", 1) or 1))
    cycle["next_number"] = display_number + 1
    return {
        "id": next_id(db, "signal"),
        "cycle_id": int(cycle.get("current_id", 1) or 1),
        "display_number": display_number,
    }


def release_reserved_signal_number(db: dict[str, Any], identity: dict[str, int]) -> bool:
    """Return the last display number when signal rendering failed before storage."""
    cycle = ensure_signal_portal(db)
    cycle_id = int(identity.get("cycle_id", 0) or 0)
    display_number = int(identity.get("display_number", 0) or 0)
    if cycle_id != int(cycle.get("current_id", 1) or 1):
        return False
    if int(cycle.get("next_number", 1) or 1) != display_number + 1:
        return False
    if any(
        isinstance(row, dict)
        and int(row.get("cycle_id", 0) or 0) == cycle_id
        and signal_display_number(row) == display_number
        for row in db.get("signals", [])
    ):
        return False
    cycle["next_number"] = max(1, display_number)
    return True


def signal_display_number(row: dict[str, Any] | None) -> int:
    if not isinstance(row, dict):
        return 0
    return int(row.get("display_number", 0) or row.get("id", 0) or 0)


def current_signal_cycle(db: dict[str, Any]) -> dict[str, Any]:
    return dict(ensure_signal_portal(db))


def reset_signal_cycle(db: dict[str, Any], admin_id: int | str) -> dict[str, Any]:
    cycle = ensure_signal_portal(db)
    now = utc_iso()
    old_cycle_id = int(cycle.get("current_id", 1) or 1)
    current_rows = [row for row in db.get("signals", []) if isinstance(row, dict)]
    archive = db.setdefault("signal_archive", [])
    for row in current_rows:
        saved = dict(row)
        saved["archived_at"] = now
        saved["archived_by"] = str(admin_id)
        saved["archive_reason"] = "signal_number_reset"
        archive.append(saved)
    db["signal_archive"] = archive[-20000:]
    db["signals"] = []

    cancelled_schedules = 0
    for row in db.get("scheduled_signals", []):
        if not isinstance(row, dict) or row.get("status") not in {"pending", "retry"}:
            continue
        row["status"] = "cancelled"
        row["cancelled_at"] = now
        row["cancelled_by"] = str(admin_id)
        row["cancel_reason"] = "signal_number_reset"
        cancelled_schedules += 1

    history = cycle.setdefault("reset_history", [])
    history.append(
        {
            "cycle_id": old_cycle_id,
            "started_at": cycle.get("started_at"),
            "ended_at": now,
            "reset_by": str(admin_id),
            "archived_signals": len(current_rows),
            "cancelled_schedules": cancelled_schedules,
        }
    )
    cycle["reset_history"] = history[-100:]
    cycle["current_id"] = old_cycle_id + 1
    cycle["next_number"] = 1
    cycle["started_at"] = now
    cycle["started_by"] = str(admin_id)
    return {
        "old_cycle_id": old_cycle_id,
        "new_cycle_id": old_cycle_id + 1,
        "archived_signals": len(current_rows),
        "cancelled_schedules": cancelled_schedules,
        "reset_at": now,
    }


def _delivered_to(row: dict[str, Any], channel: str) -> bool:
    delivered = row.get("delivered_channels")
    if isinstance(delivered, list):
        return channel in delivered
    return row.get("target") in {channel, "both"}


def user_visible_signals(db: dict[str, Any], *, vip: bool) -> list[dict[str, Any]]:
    ensure_signal_portal(db)
    rows: list[dict[str, Any]] = []
    for row in db.get("signals", []):
        if not isinstance(row, dict):
            continue
        if _delivered_to(row, "public") or (vip and _delivered_to(row, "private")):
            rows.append(row)
    rows.sort(key=lambda row: signal_display_number(row), reverse=True)
    return rows


def set_user_signal_choice(
    db: dict[str, Any],
    user_id: int | str,
    signal_id: int | str,
    choice: str,
) -> dict[str, Any]:
    if choice not in {"taken", "skipped"}:
        raise ValueError("انتخاب سیگنال نامعتبر است")
    target = int(signal_id)
    signal = next(
        (row for row in db.get("signals", []) if isinstance(row, dict) and int(row.get("id", 0) or 0) == target),
        None,
    )
    if not signal:
        raise ValueError("سیگنال در دوره فعلی پیدا نشد")
    uid = str(user_id)
    user_rows = db.setdefault("user_signal_choices", {}).setdefault(uid, {})
    key = str(target)
    previous = user_rows.get(key) if isinstance(user_rows.get(key), dict) else {}
    row = {
        "signal_id": target,
        "cycle_id": int(signal.get("cycle_id", 1) or 1),
        "display_number": signal_display_number(signal),
        "choice": choice,
        "selected_at": previous.get("selected_at") or utc_iso(),
        "updated_at": utc_iso(),
    }
    user_rows[key] = row
    return row


def get_user_signal_choice(db: dict[str, Any], user_id: int | str, signal_id: int | str) -> dict[str, Any] | None:
    rows = db.get("user_signal_choices", {}).get(str(user_id), {})
    if not isinstance(rows, dict):
        return None
    row = rows.get(str(int(signal_id)))
    return dict(row) if isinstance(row, dict) else None


def _result_bucket(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "open")
    highest = int(row.get("highest_target_hit", 0) or 0)
    profit = float(row.get("profit_percent", 0) or 0)
    if status == "target_complete":
        return "full_win"
    if status == "stop":
        return "loss"
    if status == "breakeven":
        return "breakeven"
    if status == "manual_close":
        if profit > 0:
            return "partial_win"
        if profit < 0:
            return "loss"
        return "breakeven"
    if status == "no_entry":
        return "no_entry"
    if status == "cancelled":
        return "cancelled"
    if highest > 0 or status.startswith("tp") or status == "partial_close":
        return "partial_win"
    if status in FINAL_SIGNAL_STATUSES:
        return "settled"
    return "open"


def signal_portal_stats(db: dict[str, Any], user_id: int | str, *, vip: bool) -> dict[str, Any]:
    rows = user_visible_signals(db, vip=vip)
    uid = str(user_id)
    choices = db.get("user_signal_choices", {}).get(uid, {})
    choices = choices if isinstance(choices, dict) else {}
    result: dict[str, Any] = {
        "cycle_id": int(ensure_signal_portal(db).get("current_id", 1) or 1),
        "total": len(rows),
        "open": 0,
        "full_win": 0,
        "partial_win": 0,
        "breakeven": 0,
        "loss": 0,
        "no_entry": 0,
        "cancelled": 0,
        "taken": 0,
        "skipped": 0,
        "taken_open": 0,
        "taken_wins": 0,
        "taken_losses": 0,
        "taken_breakeven": 0,
        "taken_profit_sum": 0.0,
        "taken_win_rate": 0.0,
    }
    for row in rows:
        bucket = _result_bucket(row)
        if bucket in result:
            result[bucket] += 1
        choice = choices.get(str(int(row.get("id", 0) or 0)))
        selected = str(choice.get("choice")) if isinstance(choice, dict) else ""
        if selected == "skipped":
            result["skipped"] += 1
            continue
        if selected != "taken":
            continue
        result["taken"] += 1
        result["taken_profit_sum"] += float(row.get("profit_percent", 0) or 0)
        if bucket == "open":
            result["taken_open"] += 1
        elif bucket in {"full_win", "partial_win"}:
            result["taken_wins"] += 1
        elif bucket == "loss":
            result["taken_losses"] += 1
        elif bucket == "breakeven":
            result["taken_breakeven"] += 1
    decided = result["taken_wins"] + result["taken_losses"]
    result["taken_win_rate"] = result["taken_wins"] / decided * 100 if decided else 0.0
    return result


def user_signal_status_text(row: dict[str, Any]) -> str:
    highest = int(row.get("highest_target_hit", 0) or 0)
    if str(row.get("status") or "open") == "target_complete":
        return "تمام تارگت‌ها لمس شد"
    if highest:
        return f"TP{highest} لمس شده"
    return signal_status_label(str(row.get("status") or "open"))
