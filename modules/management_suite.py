from __future__ import annotations

import json
import secrets
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

from core.db import next_id, validate_database_payload
from core.utils import parse_dt, utc_iso, utc_now

SIGNAL_LIFECYCLE_LABELS = {
    "open": "فعال / در انتظار ورود",
    "entry_hit": "ورود انجام شد",
    "tp1": "تارگت ۱",
    "tp2": "تارگت ۲",
    "tp3": "تارگت ۳",
    "tp4": "تارگت ۴",
    "tp5": "تارگت ۵",
    "tp6": "تارگت ۶",
    "tp7": "تارگت ۷",
    "tp8": "تارگت ۸",
    "tp9": "تارگت ۹",
    "tp10": "تارگت ۱۰",
    "target_complete": "تمام تارگت‌ها لمس شد",
    "breakeven": "ریسک‌فری / سر‌به‌سر",
    "partial_close": "بستن بخشی از معامله",
    "manual_close": "بستن دستی",
    "no_entry": "ورود داده نشد",
    "stop": "استاپ",
    "cancelled": "لغوشده",
}
FINAL_SIGNAL_STATUSES = {"target_complete", "manual_close", "no_entry", "stop", "cancelled"}

AUTOMATION_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "vip_reminders_enabled": True,
    "vip_reminder_days": [7, 3, 1, 0],
    "renewal_discount_percent": 15,
    "renewal_code_expiry_days": 7,
    "early_renewal_bonus_days": 2,
    "inactive_enabled": False,
    "inactive_days": 30,
    "inactive_discount_percent": 10,
    "pending_payment_enabled": True,
    "pending_payment_hours": 3,
    "high_points_enabled": False,
    "high_points_threshold": 1000,
    "high_points_discount_percent": 10,
}

APPROVAL_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "operations": ["restore_backup", "broadcast_all", "bulk_vip_extension", "admin_remove", "admin_all_permissions"],
    "payment_threshold": 10_000_000,
    "expires_minutes": 30,
}


def _find_signal(db: dict[str, Any], signal_id: int | str) -> dict[str, Any]:
    target = int(signal_id)
    for row in reversed(db.get("signals", [])):
        if isinstance(row, dict) and int(row.get("id", 0) or 0) == target:
            return row
    raise ValueError("سیگنال پیدا نشد")


def signal_status_label(status: str) -> str:
    return SIGNAL_LIFECYCLE_LABELS.get(str(status), str(status))


def set_signal_lifecycle(
    db: dict[str, Any],
    signal_id: int | str,
    status: str,
    admin_id: int | str,
    *,
    profit_percent: float | None = None,
    rr: float | None = None,
    note: str = "",
    price: float | None = None,
    source: str = "admin",
) -> dict[str, Any]:
    if status not in SIGNAL_LIFECYCLE_LABELS:
        raise ValueError("وضعیت سیگنال نامعتبر است")
    row = _find_signal(db, signal_id)
    previous = str(row.get("status") or "open")
    if previous in FINAL_SIGNAL_STATUSES:
        raise ValueError("نتیجه این سیگنال نهایی شده است؛ برای اصلاح ابتدا نتیجه را ری‌استارت کنید")
    target_index = int(status[2:]) if status.startswith("tp") and status[2:].isdigit() else 0
    highest_before = int(row.get("highest_target_hit", 0) or 0)
    if target_index and target_index <= highest_before:
        raise ValueError(f"TP{target_index} قبلاً برای این سیگنال ثبت شده است")
    duplicate_fields = {
        "entry_hit": "entry_hit_at",
        "breakeven": "breakeven_at",
        "partial_close": "partial_close_at",
    }
    marker = duplicate_fields.get(status)
    if marker and row.get(marker):
        raise ValueError("این وضعیت قبلاً برای سیگنال ثبت شده است")
    if previous == status:
        raise ValueError("این وضعیت قبلاً برای سیگنال ثبت شده است")
    effective_status = status
    if target_index and target_index > len(row.get("targets", [])):
        raise ValueError("شماره تارگت بیشتر از تعداد اهداف سیگنال است")
    if target_index and target_index >= len(row.get("targets", [])) > 0:
        effective_status = "target_complete"
    now = utc_iso()
    history = row.setdefault("lifecycle_history", [])
    history.append(
        {
            "from": previous,
            "to": effective_status,
            "event": status,
            "admin_id": str(admin_id),
            "at": now,
            "price": price,
            "profit_percent": profit_percent,
            "rr": rr,
            "note": str(note or "")[:1000],
            "source": source,
        }
    )
    row["lifecycle_history"] = history[-100:]
    row["status"] = effective_status
    row["updated_at"] = now
    row["last_status_admin_id"] = str(admin_id)
    row["last_status_source"] = source
    row["last_status_event"] = status
    if status == "entry_hit" and not row.get("entry_hit_at"):
        row["entry_hit_at"] = now
        row["entry_hit_price"] = price
    if status.startswith("tp") and status[2:].isdigit():
        index = int(status[2:])
        row["highest_target_hit"] = max(index, int(row.get("highest_target_hit", 0) or 0))
        row[f"tp{index}_hit_at"] = now
        row[f"tp{index}_hit_price"] = price
    if status == "breakeven":
        row["breakeven_at"] = now
    if status == "partial_close":
        row["partial_close_at"] = now
    if effective_status in FINAL_SIGNAL_STATUSES:
        row["result_at"] = now
        row["result_admin_id"] = str(admin_id)
    if profit_percent is not None:
        row["profit_percent"] = round(float(profit_percent), 4)
    if rr is not None:
        row["rr"] = round(float(rr), 4)
    if note:
        row["result_note"] = str(note)[:1000]
    return row


def set_signal_metrics(
    db: dict[str, Any],
    signal_id: int | str,
    admin_id: int | str,
    *,
    profit_percent: float,
    rr: float,
    max_favorable: float | None = None,
    max_adverse: float | None = None,
    note: str = "",
) -> dict[str, Any]:
    row = _find_signal(db, signal_id)
    row["profit_percent"] = round(float(profit_percent), 4)
    row["rr"] = round(float(rr), 4)
    row["max_favorable_percent"] = None if max_favorable is None else round(float(max_favorable), 4)
    row["max_adverse_percent"] = None if max_adverse is None else round(float(max_adverse), 4)
    row["result_note"] = str(note or "")[:1000]
    row["metrics_updated_at"] = utc_iso()
    row["metrics_admin_id"] = str(admin_id)
    return row


def edit_signal(
    db: dict[str, Any],
    signal_id: int | str,
    admin_id: int | str,
    field: str,
    value: Any,
) -> dict[str, Any]:
    allowed = {"stop", "add_target", "note", "entry"}
    if field not in allowed:
        raise ValueError("فیلد ویرایش نامعتبر است")
    row = _find_signal(db, signal_id)
    if str(row.get("status") or "open") in FINAL_SIGNAL_STATUSES:
        raise ValueError("سیگنال نهایی‌شده را نمی‌توان ویرایش کرد")

    old_value: Any
    if field == "note":
        old_value = row.get("update_note")
        new_value: Any = str(value).strip()[:1000]
        if not new_value:
            raise ValueError("متن بروزرسانی خالی است")
        row["update_note"] = new_value
    else:
        from modules.signal import normalize_signal_price, validate_signal_levels, validate_signal_targets

        entry = str(row.get("entry") or "")
        stop = str(row.get("stop") or "")
        targets = [str(item) for item in row.get("targets", [])]
        side = str(row.get("side") or "")
        clean = normalize_signal_price(str(value), "قیمت")
        if field == "add_target":
            old_value = list(targets)
            if clean in targets:
                raise ValueError("این هدف قبلاً ثبت شده است")
            if len(targets) >= 10:
                raise ValueError("حداکثر ۱۰ هدف مجاز است")
            proposed_targets = [*targets, clean]
            validate_signal_targets(entry, proposed_targets, side)
            row["targets"] = proposed_targets
            new_value = list(proposed_targets)
        elif field == "entry":
            old_value = entry
            proposed_entry = clean
            # Stop برابر Entry برای حالت ریسک‌فری مجاز است؛ در غیر این صورت ساختار کامل بررسی می‌شود.
            if stop == proposed_entry:
                validate_signal_targets(proposed_entry, targets, side)
            else:
                validate_signal_levels(proposed_entry, targets, stop, side)
            row["entry"] = proposed_entry
            new_value = proposed_entry
        else:
            old_value = stop
            proposed_stop = clean
            if proposed_stop == entry:
                validate_signal_targets(entry, targets, side)
            else:
                validate_signal_levels(entry, targets, proposed_stop, side)
            row["stop"] = proposed_stop
            new_value = proposed_stop

    now = utc_iso()
    row.setdefault("edit_history", []).append(
        {
            "field": field,
            "old": old_value,
            "new": new_value,
            "admin_id": str(admin_id),
            "at": now,
        }
    )
    row["edit_history"] = row["edit_history"][-50:]
    row["updated_at"] = now
    row["last_edited_at"] = now
    row["last_edited_by"] = str(admin_id)
    return row


def analyst_performance(db: dict[str, Any]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in db.get("signals", []):
        if not isinstance(row, dict):
            continue
        admin_id = str(row.get("admin_id") or "unknown")
        item = grouped.setdefault(
            admin_id,
            {
                "admin_id": admin_id,
                "total": 0,
                "closed": 0,
                "wins": 0,
                "stops": 0,
                "cancelled": 0,
                "rr_sum": 0.0,
                "profit_sum": 0.0,
                "symbols": {},
            },
        )
        item["total"] += 1
        status = str(row.get("status") or "open")
        highest = int(row.get("highest_target_hit", 0) or 0)
        if status in FINAL_SIGNAL_STATUSES or status.startswith("tp") or highest:
            item["closed"] += 1
        if status.startswith("tp") or highest > 0 or float(row.get("profit_percent", 0) or 0) > 0:
            item["wins"] += 1
        if status == "stop":
            item["stops"] += 1
        if status in {"cancelled", "no_entry"}:
            item["cancelled"] += 1
        item["rr_sum"] += float(row.get("rr", 0) or 0)
        item["profit_sum"] += float(row.get("profit_percent", 0) or 0)
        symbol = str(row.get("symbol") or "-")
        symbol_data = item["symbols"].setdefault(symbol, {"total": 0, "wins": 0})
        symbol_data["total"] += 1
        if status.startswith("tp") or highest > 0 or float(row.get("profit_percent", 0) or 0) > 0:
            symbol_data["wins"] += 1
    output = []
    for item in grouped.values():
        closed = max(1, int(item["closed"]))
        symbols = item.pop("symbols")
        ranked_symbols = sorted(symbols.items(), key=lambda pair: (pair[1]["wins"] / max(1, pair[1]["total"]), pair[1]["total"]), reverse=True)
        item["win_rate"] = item["wins"] / closed * 100
        item["average_rr"] = item["rr_sum"] / closed
        item["best_symbol"] = ranked_symbols[0][0] if ranked_symbols else "-"
        output.append(item)
    output.sort(key=lambda item: (item["win_rate"], item["profit_sum"], item["total"]), reverse=True)
    return output


def tracking_candidates(db: dict[str, Any], prices: dict[str, float]) -> list[dict[str, Any]]:
    proposals: list[dict[str, Any]] = []
    for row in db.get("signals", []):
        if not isinstance(row, dict) or row.get("status") in FINAL_SIGNAL_STATUSES:
            continue
        symbol = str(row.get("symbol") or "").upper().replace("/", "")
        current = prices.get(symbol)
        if current is None:
            continue
        try:
            entry = float(row.get("entry"))
            stop = float(row.get("stop"))
            targets = [float(value) for value in row.get("targets", [])]
        except (TypeError, ValueError):
            continue
        side = str(row.get("side") or "").lower()
        entered = bool(row.get("entry_hit_at")) or str(row.get("status")) != "open"
        event = None
        if not entered:
            hit = current <= entry if side == "buy" else current >= entry
            if hit:
                event = "entry_hit"
        else:
            stop_hit = current <= stop if side == "buy" else current >= stop
            if stop_hit:
                event = "stop"
            else:
                highest = int(row.get("highest_target_hit", 0) or 0)
                for index, target in enumerate(targets, start=1):
                    if index <= highest:
                        continue
                    target_hit = current >= target if side == "buy" else current <= target
                    if target_hit:
                        event = f"tp{index}"
                if event is None:
                    continue
        proposal_key = str(event)
        if row.get("tracking_last_proposal") == proposal_key:
            continue
        row["tracking_last_proposal"] = proposal_key
        row["tracking_last_checked_at"] = utc_iso()
        proposals.append(
            {
                "signal_id": int(row["id"]),
                "display_number": int(row.get("display_number", 0) or row["id"]),
                "symbol": symbol,
                "event": event,
                "price": current,
            }
        )
    return proposals


def ensure_crm_profile(db: dict[str, Any], user_id: int | str) -> dict[str, Any]:
    uid = str(user_id)
    profile = db.setdefault("crm_profiles", {}).setdefault(
        uid,
        {
            "tags": [],
            "notes": [],
            "status": "normal",
            "assigned_admin": "",
            "follow_up_at": None,
            "created_at": utc_iso(),
            "updated_at": utc_iso(),
        },
    )
    return profile


def add_crm_note(db: dict[str, Any], user_id: int | str, admin_id: int | str, text: str) -> dict[str, Any]:
    value = str(text or "").strip()
    if not value:
        raise ValueError("یادداشت خالی است")
    profile = ensure_crm_profile(db, user_id)
    note = {"text": value[:2000], "admin_id": str(admin_id), "created_at": utc_iso()}
    profile.setdefault("notes", []).append(note)
    profile["notes"] = profile["notes"][-100:]
    profile["updated_at"] = utc_iso()
    return note


def toggle_crm_tag(db: dict[str, Any], user_id: int | str, tag: str) -> dict[str, Any]:
    value = str(tag or "").strip()[:60]
    if not value:
        raise ValueError("برچسب خالی است")
    profile = ensure_crm_profile(db, user_id)
    tags = list(profile.get("tags", []))
    if value in tags:
        tags.remove(value)
    else:
        if len(tags) >= 20:
            raise ValueError("حداکثر ۲۰ برچسب مجاز است")
        tags.append(value)
    profile["tags"] = tags
    profile["updated_at"] = utc_iso()
    return profile


def set_crm_follow_up(db: dict[str, Any], user_id: int | str, admin_id: int | str, value: str | None) -> dict[str, Any]:
    profile = ensure_crm_profile(db, user_id)
    if value:
        parsed = parse_dt(value)
        if parsed is None:
            raise ValueError("زمان پیگیری نامعتبر است")
        profile["follow_up_at"] = utc_iso(parsed)
    else:
        profile["follow_up_at"] = None
    profile["assigned_admin"] = str(admin_id)
    profile["updated_at"] = utc_iso()
    return profile


def crm_summary(db: dict[str, Any], user_id: int | str) -> dict[str, Any]:
    uid = str(user_id)
    profile = ensure_crm_profile(db, uid)
    orders = [row for row in db.get("vip_orders", []) if str(row.get("user_id")) == uid]
    approved = [row for row in orders if row.get("status") == "approved"]
    education_orders = [row for row in db.get("education_orders", []) if str(row.get("user_id")) == uid]
    paid_edu = [row for row in education_orders if row.get("status") == "approved"]
    tickets = [row for row in db.get("tickets", []) if str(row.get("user_id")) == uid]
    rewards = [row for row in db.get("user_rewards", []) if str(row.get("user_id")) == uid]
    referral = db.get("user_referrals", {}).get(uid, {})
    return {
        "profile": profile,
        "vip_orders": len(orders),
        "vip_approved": len(approved),
        "vip_spend": sum(int(row.get("price", 0) or 0) for row in approved),
        "education_orders": len(education_orders),
        "education_spend": sum(int(row.get("price", 0) or 0) for row in paid_edu),
        "tickets": len(tickets),
        "open_tickets": sum(1 for row in tickets if row.get("status") == "open"),
        "rewards": len(rewards),
        "referrals": len(referral.get("invited", [])) if isinstance(referral, dict) else 0,
        "last_order_at": max((str(row.get("created_at") or "") for row in orders + education_orders), default=""),
    }


def automation_settings(db: dict[str, Any]) -> dict[str, Any]:
    settings = db.setdefault("automation_settings", {})
    for key, value in AUTOMATION_DEFAULTS.items():
        settings.setdefault(key, value.copy() if isinstance(value, list) else value)
    return settings


def update_automation_setting(db: dict[str, Any], key: str, value: Any) -> dict[str, Any]:
    settings = automation_settings(db)
    if key not in AUTOMATION_DEFAULTS:
        raise ValueError("تنظیم اتوماسیون نامعتبر است")
    if key.endswith("_enabled") or key == "enabled":
        settings[key] = bool(value)
    elif key == "vip_reminder_days":
        days = sorted({max(0, min(90, int(x))) for x in value}, reverse=True)
        if not days:
            raise ValueError("حداقل یک روز یادآوری لازم است")
        settings[key] = days
    else:
        number = int(value)
        if "percent" in key and not 0 <= number <= 100:
            raise ValueError("درصد باید بین صفر تا صد باشد")
        if number < 0:
            raise ValueError("مقدار منفی مجاز نیست")
        settings[key] = number
    settings["updated_at"] = utc_iso()
    return settings


def renewal_events(db: dict[str, Any]) -> list[dict[str, Any]]:
    settings = automation_settings(db)
    if not settings.get("enabled") or not settings.get("vip_reminders_enabled"):
        return []
    now = utc_now()
    days_set = {int(x) for x in settings.get("vip_reminder_days", [])}
    events: list[dict[str, Any]] = []
    for uid, vip in db.get("vip_users", {}).items():
        if not isinstance(vip, dict):
            continue
        expiry = parse_dt(vip.get("expires_at"))
        if expiry is None:
            continue
        days_left = (expiry.date() - now.date()).days
        if days_left not in days_set:
            continue
        sent = vip.setdefault("renewal_reminders", {})
        key = f"{expiry.date().isoformat()}:{days_left}"
        previous = sent.get(key, {})
        if isinstance(previous, dict):
            status = previous.get("status")
            if status == "sent":
                continue
            created_at = parse_dt(previous.get("created_at"))
            if status == "pending" and created_at is not None and now - created_at < timedelta(minutes=30):
                continue
        sent[key] = {
            "status": "pending",
            "created_at": utc_iso(),
            "code": str(previous.get("code") or "") if isinstance(previous, dict) else "",
        }
        events.append(
            {
                "user_id": int(uid),
                "days_left": days_left,
                "expiry": utc_iso(expiry),
                "key": key,
                "code": str(previous.get("code") or "") if isinstance(previous, dict) else "",
            }
        )
    return events


def mark_renewal_event(db: dict[str, Any], user_id: int | str, key: str, *, success: bool, code: str = "", error: str = "") -> None:
    vip = db.get("vip_users", {}).get(str(user_id), {})
    record = vip.setdefault("renewal_reminders", {}).setdefault(key, {})
    record.update({"status": "sent" if success else "failed", "sent_at": utc_iso(), "code": code, "error": error[:300]})


def inactive_automation_events(db: dict[str, Any]) -> list[dict[str, Any]]:
    settings = automation_settings(db)
    if not settings.get("enabled") or not settings.get("inactive_enabled"):
        return []
    threshold = int(settings.get("inactive_days", 30) or 30)
    now = utc_now()
    events = []
    log = db.setdefault("automation_log", {})
    for uid, user in db.get("users", {}).items():
        if not isinstance(user, dict):
            continue
        last_seen = parse_dt(user.get("last_seen_at") or user.get("created_at"))
        if last_seen is None or (now - last_seen).days < threshold:
            continue
        key = f"inactive:{uid}:{now.date().isoformat()}"
        if log.get(key):
            continue
        log[key] = {"status": "pending", "created_at": utc_iso()}
        events.append({"user_id": int(uid), "key": key, "inactive_days": (now - last_seen).days})
    return events


def mark_automation_log(db: dict[str, Any], key: str, *, success: bool, detail: str = "") -> None:
    db.setdefault("automation_log", {}).setdefault(key, {}).update(
        {"status": "sent" if success else "failed", "updated_at": utc_iso(), "detail": detail[:500]}
    )



def issue_custom_discount(
    db: dict[str, Any],
    user_id: int | str,
    percent: int,
    *,
    expires_days: int,
    source: str,
) -> dict[str, Any]:
    value = int(percent)
    if not 1 <= value <= 100:
        raise ValueError("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد")
    uid = str(user_id)
    if not uid.isdigit() or int(uid) <= 0:
        raise ValueError("شناسه کاربر نامعتبر است")
    codes = db.setdefault("discount_codes", {})
    while True:
        code = f"VRX{value}{secrets.token_hex(4).upper()}"
        if code not in codes:
            break
    item = {
        "code": code,
        "percent": value,
        "status": "active",
        "assigned_to": uid,
        "expires_at": utc_iso(utc_now() + timedelta(days=max(1, int(expires_days)))),
        "reserved_order_id": None,
        "created_at": utc_iso(),
        "used_at": None,
        "used_by": "",
        "source": source,
        "pool": False,
        "assigned_at": utc_iso(),
        "issued_via": source,
    }
    codes[code] = item
    db.setdefault("discount_history", []).append(
        {
            "action": "issued_custom",
            "code": code,
            "percent": value,
            "user_id": uid,
            "issued_via": source,
            "created_at": utc_iso(),
        }
    )
    db["discount_history"] = db["discount_history"][-2000:]
    return item

def approval_settings(db: dict[str, Any]) -> dict[str, Any]:
    settings = db.setdefault("approval_settings", {})
    for key, value in APPROVAL_DEFAULTS.items():
        settings.setdefault(key, value.copy() if isinstance(value, list) else value)
    return settings


def operation_requires_approval(db: dict[str, Any], operation: str) -> bool:
    settings = approval_settings(db)
    return bool(settings.get("enabled") and operation in settings.get("operations", []))


def create_pending_approval(
    db: dict[str, Any],
    operation: str,
    payload: dict[str, Any],
    requested_by: int | str,
    *,
    description: str,
) -> dict[str, Any]:
    settings = approval_settings(db)
    token = secrets.token_urlsafe(8).replace("-", "").replace("_", "")[:12]
    expires_at = utc_now() + timedelta(minutes=int(settings.get("expires_minutes", 30) or 30))
    row = {
        "id": next_id(db, "admin_approval"),
        "token": token,
        "operation": operation,
        "payload": payload,
        "description": str(description)[:1000],
        "requested_by": str(requested_by),
        "status": "pending",
        "created_at": utc_iso(),
        "expires_at": utc_iso(expires_at),
        "approved_by": None,
        "approved_at": None,
        "executed_at": None,
    }
    db.setdefault("pending_admin_actions", []).append(row)
    db["pending_admin_actions"] = db["pending_admin_actions"][-500:]
    return row


def resolve_pending_approval(db: dict[str, Any], token: str, admin_id: int | str, approve: bool) -> dict[str, Any]:
    for row in reversed(db.get("pending_admin_actions", [])):
        if not isinstance(row, dict) or row.get("token") != token:
            continue
        if row.get("status") != "pending":
            raise ValueError("این درخواست قبلاً تعیین تکلیف شده است")
        if str(row.get("requested_by")) == str(admin_id):
            raise ValueError("درخواست‌کننده نمی‌تواند تأییدکننده همان عملیات باشد")
        expiry = parse_dt(row.get("expires_at"))
        if expiry is not None and expiry <= utc_now():
            row["status"] = "expired"
            raise ValueError("مهلت تأیید این عملیات تمام شده است")
        row["status"] = "approved" if approve else "rejected"
        row["approved_by"] = str(admin_id)
        row["approved_at"] = utc_iso()
        return row
    raise ValueError("درخواست تأیید پیدا نشد")


def pending_approvals(db: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for row in db.get("pending_admin_actions", []):
        if not isinstance(row, dict) or row.get("status") != "pending":
            continue
        expiry = parse_dt(row.get("expires_at"))
        if expiry is not None and expiry <= utc_now():
            row["status"] = "expired"
            continue
        rows.append(row)
    rows.sort(key=lambda item: int(item.get("id", 0)), reverse=True)
    return rows


def set_admin_shift(
    db: dict[str, Any],
    admin_id: int | str,
    days: list[int],
    start: str,
    end: str,
    timezone: str,
    changed_by: int | str,
) -> dict[str, Any]:
    day_values = sorted({int(day) for day in days})
    if not day_values or any(day < 0 or day > 6 for day in day_values):
        raise ValueError("روزهای شیفت نامعتبر است")
    for value in (start, end):
        parts = value.split(":")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            raise ValueError("ساعت باید به شکل HH:MM باشد")
        hour, minute = map(int, parts)
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            raise ValueError("ساعت نامعتبر است")
    row = {
        "admin_id": str(admin_id),
        "days": day_values,
        "start": start,
        "end": end,
        "timezone": timezone,
        "enabled": True,
        "changed_by": str(changed_by),
        "updated_at": utc_iso(),
    }
    db.setdefault("admin_shifts", {})[str(admin_id)] = row
    return row


def toggle_admin_shift(db: dict[str, Any], admin_id: int | str) -> dict[str, Any]:
    row = db.setdefault("admin_shifts", {}).get(str(admin_id))
    if not isinstance(row, dict):
        raise ValueError("برای این ادمین هنوز شیفتی ثبت نشده است")
    row["enabled"] = not bool(row.get("enabled", True))
    row["updated_at"] = utc_iso()
    return row


def is_admin_on_shift(db: dict[str, Any], admin_id: int | str, *, now=None) -> bool:
    row = db.get("admin_shifts", {}).get(str(admin_id))
    if not isinstance(row, dict) or not row.get("enabled", True):
        return True
    from zoneinfo import ZoneInfo

    current = now or utc_now()
    try:
        local = current.astimezone(ZoneInfo(str(row.get("timezone") or "UTC")))
    except Exception:
        local = current
    if local.weekday() not in {int(day) for day in row.get("days", [])}:
        return False
    start_h, start_m = map(int, str(row.get("start", "00:00")).split(":"))
    end_h, end_m = map(int, str(row.get("end", "23:59")).split(":"))
    minute = local.hour * 60 + local.minute
    start_min = start_h * 60 + start_m
    end_min = end_h * 60 + end_m
    if start_min <= end_min:
        return start_min <= minute <= end_min
    return minute >= start_min or minute <= end_min


def create_backup(db: dict[str, Any], backup_dir: Path, *, label: str = "manual") -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utc_now().strftime("%Y%m%d-%H%M%S-%f")
    safe_label = "".join(ch for ch in label.lower() if ch.isalnum() or ch in {"-", "_"})[:30] or "manual"
    target = backup_dir / f"database-{stamp}-{safe_label}.json"
    payload = validate_database_payload(db)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def list_backups(backup_dir: Path, limit: int = 20) -> list[Path]:
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.glob("database-*.json"), key=lambda path: path.stat().st_mtime, reverse=True)[:limit]


def load_backup(path: Path, backup_dir: Path) -> dict[str, Any]:
    resolved = path.resolve()
    root = backup_dir.resolve()
    if root not in resolved.parents or not resolved.is_file() or resolved.suffix.lower() != ".json":
        raise ValueError("فایل بکاپ معتبر نیست")
    raw = json.loads(resolved.read_text(encoding="utf-8"))
    return validate_database_payload(raw)


def copy_database_backup(source: Path, backup_dir: Path, label: str = "file") -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"database-{utc_now().strftime('%Y%m%d-%H%M%S')}-{label}.json"
    shutil.copy2(source, target)
    return target


def create_education_order(
    db: dict[str, Any],
    user_id: int | str,
    lesson_id: int | str,
    receipt_file_id: str,
) -> dict[str, Any]:
    lesson = next((item for item in db.get("lessons", []) if int(item.get("id", 0) or 0) == int(lesson_id)), None)
    if not lesson:
        raise ValueError("آموزش پیدا نشد")
    if str(lesson.get("access_type") or ("paid" if lesson.get("paid") else "free")) != "paid":
        raise ValueError("این آموزش رایگان است")
    price = int(lesson.get("price", 0) or 0)
    if price <= 0:
        raise ValueError("قیمت آموزش تنظیم نشده است")
    uid = str(user_id)
    if str(lesson_id) in db.get("education_access", {}).get(uid, {}):
        raise ValueError("دسترسی این آموزش قبلاً برای شما فعال شده است")
    existing = next(
        (
            row
            for row in reversed(db.get("education_orders", []))
            if str(row.get("user_id")) == uid and int(row.get("lesson_id", 0) or 0) == int(lesson_id) and row.get("status") == "pending"
        ),
        None,
    )
    if existing:
        raise ValueError("برای این آموزش یک پرداخت در انتظار بررسی دارید")
    row = {
        "order_id": f"EDU-{next_id(db, 'education_order'):06d}",
        "user_id": int(uid),
        "lesson_id": int(lesson_id),
        "lesson_title": str(lesson.get("title") or "")[:150],
        "price": price,
        "receipt_file_id": receipt_file_id,
        "status": "pending",
        "created_at": utc_iso(),
        "reviewed_at": None,
        "reviewed_by": None,
    }
    db.setdefault("education_orders", []).append(row)
    db["education_orders"] = db["education_orders"][-3000:]
    from modules.user_intelligence import record_user_activity, refresh_user_profile
    record_user_activity(
        db,
        uid,
        "education_order_created",
        source="education",
        detail=row["order_id"],
        metadata={"lesson_id": row["lesson_id"], "price": row["price"]},
    )
    refresh_user_profile(db, uid)
    return row


def find_education_order(db: dict[str, Any], order_id: str) -> dict[str, Any] | None:
    return next((row for row in db.get("education_orders", []) if row.get("order_id") == order_id), None)


def approve_education_order(db: dict[str, Any], order_id: str, admin_id: int | str, approve: bool) -> dict[str, Any]:
    row = find_education_order(db, order_id)
    if row is None:
        raise ValueError("سفارش آموزش پیدا نشد")
    if row.get("status") != "pending":
        raise ValueError("این سفارش قبلاً بررسی شده است")
    row["status"] = "approved" if approve else "rejected"
    row["reviewed_at"] = utc_iso()
    row["reviewed_by"] = str(admin_id)
    uid = str(row["user_id"])
    if approve:
        lesson_id = str(row["lesson_id"])
        db.setdefault("education_access", {}).setdefault(uid, {})[lesson_id] = {
            "order_id": order_id,
            "granted_at": utc_iso(),
            "granted_by": str(admin_id),
        }
    from modules.user_intelligence import record_user_activity, refresh_user_profile
    record_user_activity(
        db,
        uid,
        "education_order_approved" if approve else "education_order_rejected",
        source="education",
        detail=order_id,
        metadata={"lesson_id": row.get("lesson_id"), "price": int(row.get("price", 0) or 0)},
    )
    refresh_user_profile(db, uid)
    return row


def has_education_access(db: dict[str, Any], user_id: int | str, lesson: dict[str, Any]) -> bool:
    access_type = str(lesson.get("access_type") or ("paid" if lesson.get("paid") else "free"))
    if access_type == "free":
        return True
    return str(lesson.get("id")) in db.get("education_access", {}).get(str(user_id), {})
