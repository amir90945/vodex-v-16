from __future__ import annotations

import csv
import io
import secrets
from datetime import timedelta
from typing import Any

from core.db import next_id
from core.utils import parse_dt, utc_iso, utc_now

ALERT_ASSETS = {"dollar": "دلار آزاد", "tether": "تتر", "gold18": "طلای ۱۸ عیار"}
SIGNAL_RESULTS = {"target": "تارگت", "tp1": "تارگت ۱", "tp2": "تارگت ۲", "tp3": "تارگت ۳", "tp4": "تارگت ۴", "tp5": "تارگت ۵", "breakeven": "ریسک‌فری", "partial_close": "بستن بخشی", "manual_close": "بستن دستی", "no_entry": "ورود نداده", "stop": "استاپ", "cancelled": "کنسل‌شده"}


def record_user_reward(
    db: dict[str, Any],
    user_id: int | str,
    title: str,
    *,
    reward_type: str,
    detail: str = "",
    source: str = "system",
    status: str = "delivered",
    reference_id: str | int | None = None,
) -> dict[str, Any]:
    item = {
        "id": next_id(db, "user_reward"),
        "user_id": str(user_id),
        "title": str(title)[:200],
        "type": str(reward_type)[:40],
        "detail": str(detail)[:1000],
        "source": str(source)[:80],
        "status": status if status in {"pending", "delivered", "cancelled"} else "delivered",
        "reference_id": str(reference_id or ""),
        "created_at": utc_iso(),
        "delivered_at": utc_iso() if status == "delivered" else None,
    }
    db.setdefault("user_rewards", []).append(item)
    db["user_rewards"] = db["user_rewards"][-5000:]
    return item


def rewards_for_user(db: dict[str, Any], user_id: int | str, *, limit: int = 50) -> list[dict[str, Any]]:
    uid = str(user_id)
    rows = [row for row in db.get("user_rewards", []) if isinstance(row, dict) and str(row.get("user_id")) == uid]
    rows.sort(key=lambda row: str(row.get("created_at") or ""), reverse=True)
    return rows[: max(1, limit)]


def update_reward_status(db: dict[str, Any], reference_id: str | int, status: str) -> None:
    ref = str(reference_id)
    for row in reversed(db.get("user_rewards", [])):
        if isinstance(row, dict) and str(row.get("reference_id") or "") == ref:
            row["status"] = status
            if status == "delivered":
                row["delivered_at"] = utc_iso()
            return


def set_reward_points(db: dict[str, Any], reward_id: int | str, points: int) -> dict[str, Any]:
    value = int(points)
    if value < 1 or value > 1_000_000:
        raise ValueError("امتیاز جایزه باید بین ۱ تا ۱٬۰۰۰٬۰۰۰ باشد")
    target = int(reward_id)
    for item in db.setdefault("settings", {}).setdefault("rewardItems", []):
        if isinstance(item, dict) and int(item.get("id", 0) or 0) == target:
            item["points"] = value
            item["updated_at"] = utc_iso()
            return item
    raise ValueError("جایزه پیدا نشد")


def create_price_alert(
    db: dict[str, Any],
    user_id: int | str,
    asset: str,
    condition: str,
    target_price: float,
) -> dict[str, Any]:
    if asset not in ALERT_ASSETS:
        raise ValueError("دارایی نامعتبر است")
    if condition not in {"above", "below"}:
        raise ValueError("شرط هشدار نامعتبر است")
    price = float(target_price)
    if price <= 0:
        raise ValueError("قیمت هدف باید بیشتر از صفر باشد")
    uid = str(user_id)
    active_count = sum(
        1
        for row in db.get("price_alerts", [])
        if isinstance(row, dict) and row.get("status") == "active" and str(row.get("user_id")) == uid
    )
    if active_count >= 20:
        raise ValueError("حداکثر ۲۰ هشدار فعال می‌توانید داشته باشید")
    alert = {
        "id": next_id(db, "price_alert"),
        "user_id": uid,
        "asset": asset,
        "condition": condition,
        "target_price": price,
        "status": "active",
        "created_at": utc_iso(),
        "triggered_at": None,
    }
    db.setdefault("price_alerts", []).append(alert)
    db["price_alerts"] = db["price_alerts"][-5000:]
    return alert


def user_price_alerts(db: dict[str, Any], user_id: int | str, *, active_only: bool = False) -> list[dict[str, Any]]:
    uid = str(user_id)
    rows = [row for row in db.get("price_alerts", []) if isinstance(row, dict) and str(row.get("user_id")) == uid]
    if active_only:
        rows = [row for row in rows if row.get("status") == "active"]
    rows.sort(key=lambda row: int(row.get("id", 0)), reverse=True)
    return rows


def delete_price_alert(db: dict[str, Any], user_id: int | str, alert_id: int | str) -> bool:
    uid = str(user_id)
    target = int(alert_id)
    for row in db.get("price_alerts", []):
        if isinstance(row, dict) and int(row.get("id", 0) or 0) == target and str(row.get("user_id")) == uid:
            row["status"] = "disabled"
            row["disabled_at"] = utc_iso()
            return True
    return False


def triggered_price_alerts(db: dict[str, Any], prices: dict[str, float]) -> list[dict[str, Any]]:
    triggered: list[dict[str, Any]] = []
    for row in db.get("price_alerts", []):
        if not isinstance(row, dict) or row.get("status") != "active":
            continue
        current = prices.get(str(row.get("asset")))
        if current is None:
            continue
        target = float(row.get("target_price", 0) or 0)
        condition = row.get("condition")
        hit = current >= target if condition == "above" else current <= target
        if hit:
            row["status"] = "triggered"
            row["triggered_at"] = utc_iso()
            row["trigger_price"] = current
            triggered.append(dict(row))
    return triggered


def find_registered_user(db: dict[str, Any], value: str) -> tuple[str, dict[str, Any]]:
    raw = str(value or "").strip().lstrip("@")
    if raw.isdigit() and raw in db.get("users", {}):
        return raw, db["users"][raw]
    needle = raw.casefold()
    for uid, user in db.get("users", {}).items():
        if isinstance(user, dict) and str(user.get("username") or "").lstrip("@").casefold() == needle:
            return str(uid), user
    raise ValueError("کاربر در دیتابیس پیدا نشد")


def set_user_ban(db: dict[str, Any], user_id: int | str, *, days: int | None, reason: str, admin_id: int | str) -> dict[str, Any]:
    uid = str(user_id)
    if uid not in db.get("users", {}):
        raise ValueError("کاربر پیدا نشد")
    expires_at = None if days is None else utc_iso(utc_now() + timedelta(days=max(1, int(days))))
    record = {
        "user_id": uid,
        "status": "active",
        "reason": str(reason or "بدون توضیح")[:500],
        "expires_at": expires_at,
        "admin_id": str(admin_id),
        "created_at": utc_iso(),
    }
    db.setdefault("user_bans", {})[uid] = record
    return record


def unban_user(db: dict[str, Any], user_id: int | str) -> bool:
    return db.setdefault("user_bans", {}).pop(str(user_id), None) is not None


def active_ban(db: dict[str, Any], user_id: int | str) -> dict[str, Any] | None:
    row = db.get("user_bans", {}).get(str(user_id))
    if not isinstance(row, dict) or row.get("status") != "active":
        return None
    expiry = parse_dt(row.get("expires_at"))
    if expiry and expiry <= utc_now():
        row["status"] = "expired"
        return None
    return row


def user_segments(db: dict[str, Any], segment: str) -> list[int]:
    users = db.get("users", {})
    now = utc_now()
    winners = {
        str(row.get("user_id") or row.get("uid"))
        for row in db.get("user_rewards", [])
        if isinstance(row, dict) and row.get("source", "").startswith("contest")
    }
    result: list[int] = []
    for uid, user in users.items():
        if not str(uid).isdigit() or active_ban(db, uid):
            continue
        if segment == "vip" and str(uid) not in db.get("vip_users", {}):
            continue
        if segment == "normal" and str(uid) in db.get("vip_users", {}):
            continue
        if segment == "inactive":
            last_seen = parse_dt(user.get("last_seen_at")) if isinstance(user, dict) else None
            if last_seen and (now - last_seen).days < 30:
                continue
        if segment == "winners" and str(uid) not in winners:
            continue
        result.append(int(uid))
    return result


def random_reward_recipients(db: dict[str, Any], count: int) -> list[int]:
    eligible = user_segments(db, "all")
    amount = max(1, min(int(count), len(eligible))) if eligible else 0
    return secrets.SystemRandom().sample(eligible, amount) if amount else []


def register_signal_record(db: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    from modules.signal_portal import ensure_signal_portal

    cycle = ensure_signal_portal(db)
    record = dict(payload)
    record.setdefault("id", next_id(db, "signal"))
    record.setdefault("cycle_id", int(cycle.get("current_id", 1) or 1))
    record.setdefault("display_number", int(record.get("id", 0) or 0))
    record.setdefault("status", "open")
    record.setdefault("result_at", None)
    record.setdefault("created_at", utc_iso())
    db.setdefault("signals", []).append(record)
    db["signals"] = db["signals"][-3000:]
    return record


def set_signal_result(db: dict[str, Any], signal_id: int | str, result: str, admin_id: int | str) -> dict[str, Any]:
    if result not in SIGNAL_RESULTS:
        raise ValueError("نتیجه سیگنال نامعتبر است")
    target = int(signal_id)
    for row in reversed(db.get("signals", [])):
        if isinstance(row, dict) and int(row.get("id", 0) or 0) == target:
            if row.get("status") != "open":
                raise ValueError("نتیجه این سیگنال قبلاً ثبت شده است")
            row["status"] = result
            row["result_at"] = utc_iso()
            row["result_admin_id"] = str(admin_id)
            return row
    raise ValueError("سیگنال پیدا نشد")


def reset_signal_result(db: dict[str, Any], signal_id: int | str, admin_id: int | str) -> dict[str, Any]:
    """Reopen a completed signal so an admin can register its result again."""
    target = int(signal_id)
    for row in reversed(db.get("signals", [])):
        if not isinstance(row, dict) or int(row.get("id", 0) or 0) != target:
            continue
        previous_status = str(row.get("status") or "open")
        if previous_status == "open":
            raise ValueError("این سیگنال از قبل برای ثبت نتیجه باز است")
        reset_at = utc_iso()
        history = row.get("result_history")
        if not isinstance(history, list):
            history = []
            row["result_history"] = history
        history.append(
            {
                "status": previous_status,
                "result_at": row.get("result_at"),
                "result_admin_id": row.get("result_admin_id"),
                "reset_at": reset_at,
                "reset_admin_id": str(admin_id),
            }
        )
        row["result_history"] = history[-20:]
        lifecycle = row.get("lifecycle_history")
        if isinstance(lifecycle, list) and lifecycle:
            row.setdefault("lifecycle_archive", []).append(
                {
                    "reset_at": reset_at,
                    "reset_admin_id": str(admin_id),
                    "history": lifecycle[-100:],
                    "highest_target_hit": int(row.get("highest_target_hit", 0) or 0),
                }
            )
            row["lifecycle_archive"] = row["lifecycle_archive"][-20:]
        row["status"] = "open"
        row["result_at"] = None
        row["result_admin_id"] = None
        row["highest_target_hit"] = 0
        row["lifecycle_history"] = []
        for key in list(row):
            if key in {"entry_hit_at", "entry_hit_price", "breakeven_at", "partial_close_at"}:
                row.pop(key, None)
            elif key.startswith("tp") and (key.endswith("_hit_at") or key.endswith("_hit_price")):
                row.pop(key, None)
        row["result_reset_at"] = reset_at
        row["result_reset_admin_id"] = str(admin_id)
        return row
    raise ValueError("سیگنال پیدا نشد")


def signal_channel_stats_reset_at(db: dict[str, Any], channel: str) -> str | None:
    if channel not in {"public", "private"}:
        raise ValueError("کانال نامعتبر است")
    payload = db.get("settings", {}).get("signalStatsResetAt", {}).get(channel)
    if isinstance(payload, dict):
        value = payload.get("reset_at")
    else:
        value = payload
    return str(value) if parse_dt(value) else None


def reset_signal_channel_stats(db: dict[str, Any], channel: str, admin_id: int | str) -> str:
    if channel not in {"public", "private"}:
        raise ValueError("کانال نامعتبر است")
    reset_at = utc_iso()
    db.setdefault("settings", {}).setdefault("signalStatsResetAt", {})[channel] = {
        "reset_at": reset_at,
        "admin_id": str(admin_id),
    }
    return reset_at


def signal_channel_stats(db: dict[str, Any], channel: str, days: int | None = None) -> dict[str, Any]:
    """Return mutually-exclusive, decision-ready channel performance metrics."""
    if channel not in {"public", "private"}:
        raise ValueError("کانال نامعتبر است")
    if days is not None and days not in {7, 30}:
        raise ValueError("بازه گزارش نامعتبر است")
    since = utc_now() - timedelta(days=days) if days is not None else None
    reset_at = parse_dt(signal_channel_stats_reset_at(db, channel))
    if reset_at is not None and (since is None or reset_at > since):
        since = reset_at
    rows: list[dict[str, Any]] = []
    for row in db.get("signals", []):
        if not isinstance(row, dict):
            continue
        if since is not None:
            created_at = parse_dt(row.get("created_at"))
            if created_at is None or created_at < since:
                continue
        delivered = row.get("delivered_channels")
        if isinstance(delivered, list):
            if channel in delivered:
                rows.append(row)
        elif row.get("target") in {channel, "both"}:
            rows.append(row)

    metrics: dict[str, Any] = {
        "total": len(rows),
        "open": 0,
        "waiting_entry": 0,
        "active_trade": 0,
        "full_win": 0,
        "partial_win": 0,
        "breakeven": 0,
        "loss": 0,
        "stop": 0,
        "manual_positive": 0,
        "manual_negative": 0,
        "no_entry": 0,
        "cancelled": 0,
        "target": 0,  # backwards-compatible total wins
        "settled": 0,
        "win_rate": 0.0,
        "profit_percent_sum": 0.0,
        "average_rr": 0.0,
    }
    rr_values: list[float] = []
    for row in rows:
        status = str(row.get("status") or "open")
        highest = int(row.get("highest_target_hit", 0) or 0)
        profit = float(row.get("profit_percent", 0) or 0)
        rr = float(row.get("rr", 0) or 0)
        metrics["profit_percent_sum"] += profit
        if rr:
            rr_values.append(rr)

        if status not in {"target", "target_complete", "manual_close", "no_entry", "stop", "cancelled"}:
            metrics["open"] += 1
            if row.get("entry_hit_at") or status != "open":
                metrics["active_trade"] += 1
            else:
                metrics["waiting_entry"] += 1
            continue
        if status in {"target", "target_complete"}:
            metrics["full_win"] += 1
            continue
        if status == "no_entry":
            metrics["no_entry"] += 1
            continue
        if status == "cancelled":
            metrics["cancelled"] += 1
            continue
        if status == "manual_close":
            if profit > 0 or highest > 0:
                metrics["partial_win"] += 1
                metrics["manual_positive"] += 1
            elif profit < 0:
                metrics["loss"] += 1
                metrics["manual_negative"] += 1
            else:
                metrics["breakeven"] += 1
            continue
        if status == "stop":
            metrics["stop"] += 1
            if highest > 0 and profit >= 0:
                metrics["partial_win"] += 1
            else:
                metrics["loss"] += 1

    metrics["target"] = metrics["full_win"] + metrics["partial_win"]
    metrics["settled"] = metrics["target"] + metrics["loss"] + metrics["breakeven"]
    decisive = metrics["target"] + metrics["loss"]
    metrics["win_rate"] = metrics["target"] / decisive * 100 if decisive else 0.0
    metrics["average_rr"] = sum(rr_values) / len(rr_values) if rr_values else 0.0
    metrics["profit_percent_sum"] = round(metrics["profit_percent_sum"], 4)
    metrics["average_rr"] = round(metrics["average_rr"], 4)
    return metrics


def users_csv(db: dict[str, Any]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["user_id", "username", "first_name", "last_name", "points", "vip", "created_at", "last_seen_at", "banned"])
    for uid, user in sorted(db.get("users", {}).items(), key=lambda pair: int(pair[0]) if str(pair[0]).isdigit() else 0):
        user = user if isinstance(user, dict) else {}
        writer.writerow([
            uid,
            user.get("username", ""),
            user.get("first_name", ""),
            user.get("last_name", ""),
            db.get("user_points", {}).get(str(uid), 0),
            "yes" if str(uid) in db.get("vip_users", {}) else "no",
            user.get("created_at", ""),
            user.get("last_seen_at", ""),
            "yes" if active_ban(db, uid) else "no",
        ])
    return output.getvalue().encode("utf-8-sig")


def transactions_csv(db: dict[str, Any]) -> bytes:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["type", "id", "user_id", "status", "amount_or_detail", "created_at"])
    for row in db.get("vip_orders", []):
        if isinstance(row, dict):
            writer.writerow(["vip_order", row.get("order_id"), row.get("user_id"), row.get("status"), row.get("price"), row.get("created_at")])
    for row in db.get("user_rewards", []):
        if isinstance(row, dict):
            writer.writerow(["reward", row.get("id"), row.get("user_id"), row.get("status"), row.get("title"), row.get("created_at")])
    for row in db.get("point_history", []):
        if isinstance(row, dict):
            writer.writerow(["points", "", row.get("user_id"), "done", row.get("amount"), row.get("created_at")])
    return output.getvalue().encode("utf-8-sig")
