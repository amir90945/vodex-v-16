from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.db import next_id
from core.utils import esc, parse_dt, utc_iso, utc_now
from modules.signal_portal import signal_display_number

FINAL_SIGNAL_STATUSES = {"target_complete", "manual_close", "no_entry", "stop", "cancelled"}

DEFAULT_CHANNEL_MANAGEMENT: dict[str, Any] = {
    "force_join": {
        "enabled": False,
        "channel_id": 0,
        "invite_link": "",
        "title": "کانال رسمی VordexFX",
    },
    "smart_pin": {
        "enabled": True,
        "public_message_id": None,
        "private_message_id": None,
        "updated_at": None,
    },
    "live_status": {"enabled": True},
}


def ensure_channel_management(
    db: dict[str, Any],
    *,
    public_channel_id: int = 0,
    private_channel_id: int = 0,
) -> dict[str, Any]:
    settings = db.setdefault("channel_management", {})
    if not isinstance(settings, dict):
        settings = {}
        db["channel_management"] = settings
    for key, default in DEFAULT_CHANNEL_MANAGEMENT.items():
        current = settings.setdefault(key, {})
        if not isinstance(current, dict):
            current = {}
            settings[key] = current
        for field, value in default.items():
            current.setdefault(field, value)
    force_join = settings["force_join"]
    if not int(force_join.get("channel_id", 0) or 0) and public_channel_id:
        force_join["channel_id"] = int(public_channel_id)
    settings.setdefault("public_channel_id", int(public_channel_id or 0))
    settings.setdefault("private_channel_id", int(private_channel_id or 0))
    db.setdefault("scheduled_signals", [])
    return settings


def normalize_invite_link(value: str) -> str:
    link = str(value or "").strip()
    if not link:
        raise ValueError("لینک عضویت خالی است")
    if link.startswith("@"):
        username = link[1:]
        if not re.fullmatch(r"[A-Za-z0-9_]{5,32}", username):
            raise ValueError("نام کاربری کانال معتبر نیست")
        return f"https://t.me/{username}"
    if not re.fullmatch(r"https://t\.me/(?:\+|joinchat/)?[A-Za-z0-9_-]{5,128}", link):
        raise ValueError("لینک باید یک آدرس معتبر t.me باشد")
    return link


def set_force_join(
    db: dict[str, Any],
    *,
    enabled: bool | None = None,
    invite_link: str | None = None,
    channel_id: int | None = None,
    title: str | None = None,
    public_channel_id: int = 0,
    private_channel_id: int = 0,
) -> dict[str, Any]:
    settings = ensure_channel_management(
        db,
        public_channel_id=public_channel_id,
        private_channel_id=private_channel_id,
    )
    row = settings["force_join"]
    if enabled is not None:
        row["enabled"] = bool(enabled)
    if invite_link is not None:
        row["invite_link"] = normalize_invite_link(invite_link)
    if channel_id is not None:
        value = int(channel_id)
        if value >= 0:
            raise ValueError("شناسه کانال باید یک عدد منفی تلگرام باشد")
        row["channel_id"] = value
    if title is not None:
        clean = str(title).strip()[:80]
        if not clean:
            raise ValueError("عنوان کانال خالی است")
        row["title"] = clean
    row["updated_at"] = utc_iso()
    return row


def set_channel_option(
    db: dict[str, Any],
    section: str,
    field: str,
    value: Any,
    *,
    public_channel_id: int = 0,
    private_channel_id: int = 0,
) -> dict[str, Any]:
    settings = ensure_channel_management(
        db,
        public_channel_id=public_channel_id,
        private_channel_id=private_channel_id,
    )
    if section not in {"smart_pin", "live_status"}:
        raise ValueError("بخش تنظیمات کانال معتبر نیست")
    row = settings[section]
    row[field] = value
    row["updated_at"] = utc_iso()
    return row


def get_channel_management(
    db: dict[str, Any],
    *,
    public_channel_id: int = 0,
    private_channel_id: int = 0,
) -> dict[str, Any]:
    return ensure_channel_management(
        db,
        public_channel_id=public_channel_id,
        private_channel_id=private_channel_id,
    )


def parse_schedule_time(value: str, *, timezone: str, now: datetime | None = None) -> datetime:
    raw = str(value or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    if not raw:
        raise ValueError("زمان انتشار خالی است")
    zone = ZoneInfo(timezone)
    current = (now or datetime.now(UTC)).astimezone(zone)
    parsed: datetime | None = None
    for fmt in ("%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%dT%H:%M"):
        try:
            parsed = datetime.strptime(raw, fmt).replace(tzinfo=zone)
            break
        except ValueError:
            continue
    if parsed is None and re.fullmatch(r"\d{1,2}:\d{2}", raw):
        hour, minute = (int(part) for part in raw.split(":"))
        if hour > 23 or minute > 59:
            raise ValueError("ساعت واردشده معتبر نیست")
        parsed = current.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if parsed <= current:
            parsed += timedelta(days=1)
    if parsed is None:
        raise ValueError("قالب زمان صحیح نیست؛ نمونه: 2026-06-27 18:30 یا 18:30")
    if parsed <= current + timedelta(seconds=20):
        raise ValueError("زمان انتشار باید در آینده باشد")
    if parsed > current + timedelta(days=365):
        raise ValueError("زمان انتشار نمی‌تواند بیشتر از یک سال آینده باشد")
    return parsed.astimezone(UTC)


def schedule_signal(
    db: dict[str, Any],
    *,
    payload: dict[str, Any],
    target: str,
    run_at: datetime | str,
    admin_id: int | str,
) -> dict[str, Any]:
    if target not in {"public", "private", "both"}:
        raise ValueError("مقصد سیگنال معتبر نیست")
    stamp = parse_dt(run_at) if not isinstance(run_at, datetime) else run_at
    if stamp is None:
        raise ValueError("زمان انتشار معتبر نیست")
    if stamp <= utc_now():
        raise ValueError("زمان انتشار باید در آینده باشد")
    row = {
        "id": next_id(db, "scheduled_signal"),
        "payload": dict(payload),
        "target": target,
        "run_at": utc_iso(stamp),
        "status": "pending",
        "admin_id": str(admin_id),
        "created_at": utc_iso(),
        "attempts": 0,
        "last_error": "",
        "signal_id": None,
    }
    db.setdefault("scheduled_signals", []).append(row)
    db["scheduled_signals"] = db["scheduled_signals"][-1000:]
    return row


def scheduled_signal_rows(db: dict[str, Any], *, include_done: bool = False) -> list[dict[str, Any]]:
    rows = [row for row in db.get("scheduled_signals", []) if isinstance(row, dict)]
    if not include_done:
        rows = [row for row in rows if row.get("status") in {"pending", "processing", "failed"}]
    return sorted(rows, key=lambda row: str(row.get("run_at") or ""))


def due_scheduled_signals(db: dict[str, Any], *, now: datetime | None = None, limit: int = 10) -> list[dict[str, Any]]:
    current = now or utc_now()
    due: list[dict[str, Any]] = []
    for row in scheduled_signal_rows(db):
        if row.get("status") not in {"pending", "failed"}:
            continue
        if row.get("status") == "failed" and int(row.get("attempts", 0) or 0) >= 3:
            continue
        run_at = parse_dt(row.get("run_at"))
        if run_at and run_at <= current:
            due.append(row)
        if len(due) >= max(1, int(limit)):
            break
    return due


def update_scheduled_signal(
    db: dict[str, Any],
    schedule_id: int | str,
    *,
    status: str,
    signal_id: int | None = None,
    error: str = "",
) -> dict[str, Any]:
    if status not in {"pending", "processing", "sent", "failed", "cancelled"}:
        raise ValueError("وضعیت زمان‌بندی معتبر نیست")
    target = int(schedule_id)
    for row in db.get("scheduled_signals", []):
        if isinstance(row, dict) and int(row.get("id", 0) or 0) == target:
            row["status"] = status
            row["updated_at"] = utc_iso()
            if status == "processing":
                row["attempts"] = int(row.get("attempts", 0) or 0) + 1
            if signal_id is not None:
                row["signal_id"] = int(signal_id)
            if error:
                row["last_error"] = str(error)[:1000]
            if status == "sent":
                row["sent_at"] = utc_iso()
                row["last_error"] = ""
            if status == "cancelled":
                row["cancelled_at"] = utc_iso()
            return row
    raise ValueError("زمان‌بندی پیدا نشد")


def active_signals_for_channel(db: dict[str, Any], channel: str | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in reversed(db.get("signals", [])):
        if not isinstance(row, dict) or str(row.get("status") or "open") in FINAL_SIGNAL_STATUSES:
            continue
        if channel in {"public", "private"}:
            delivered = row.get("delivered_channels")
            if isinstance(delivered, list):
                if channel not in delivered:
                    continue
            elif row.get("target") not in {channel, "both"}:
                continue
        rows.append(row)
    return rows


def signal_board_page(
    db: dict[str, Any],
    *,
    channel: str = "all",
    page: int = 0,
    page_size: int = 8,
) -> tuple[list[dict[str, Any]], int, int]:
    selected_channel = None if channel == "all" else channel
    if selected_channel not in {None, "public", "private"}:
        raise ValueError("فیلتر کانال معتبر نیست")
    rows = active_signals_for_channel(db, selected_channel)
    size = max(1, min(20, int(page_size)))
    total_pages = max(1, (len(rows) + size - 1) // size)
    current = max(0, min(int(page), total_pages - 1))
    start = current * size
    return rows[start : start + size], current, total_pages


def signal_age_minutes(row: dict[str, Any], *, now: datetime | None = None) -> int:
    created = parse_dt(row.get("created_at"))
    if created is None:
        return 0
    return max(0, int(((now or utc_now()) - created).total_seconds() // 60))


def smart_pin_text(db: dict[str, Any], channel: str) -> str:
    if channel not in {"public", "private"}:
        raise ValueError("کانال معتبر نیست")
    rows = active_signals_for_channel(db, channel)
    title = "عمومی" if channel == "public" else "VIP"
    lines = [f"📌 <b>تابلوی زنده سیگنال‌های {title}</b>", ""]
    if not rows:
        lines.append("در حال حاضر سیگنال فعالی وجود ندارد.")
    else:
        for row in rows[:15]:
            highest = int(row.get("highest_target_hit", 0) or 0)
            status = str(row.get("status") or "open")
            if highest:
                state = f"TP{highest}"
            elif status == "entry_hit":
                state = "ورود انجام شد"
            elif status == "breakeven":
                state = "ریسک‌فری"
            elif status == "partial_close":
                state = "بستن بخشی"
            else:
                state = "در انتظار"
            lines.append(
                f"• <code>#{signal_display_number(row)}</code> | <b>{row.get('symbol', '-')}</b> | "
                f"{str(row.get('side', '')).upper()} | {state}"
            )
        if len(rows) > 15:
            lines.append(f"\nو {len(rows) - 15} سیگنال فعال دیگر…")
    lines.extend(["", f"آخرین بروزرسانی: <b>{utc_now().strftime('%H:%M UTC')}</b>"])
    return "\n".join(lines)


def live_status_text(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "open")
    highest = int(row.get("highest_target_hit", 0) or 0)
    targets = list(row.get("targets", []))
    lines = [
        f"📊 <b>وضعیت زنده سیگنال #{signal_display_number(row)}</b>",
        f"نماد: <b>{esc(row.get('symbol', '-'))}</b> | {esc(str(row.get('side', '')).upper())}",
        "",
        f"{'✅' if row.get('entry_hit_at') else '⏳'} ورود: <code>{esc(row.get('entry', '-'))}</code>",
    ]
    for index, value in enumerate(targets, start=1):
        icon = "✅" if index <= highest else "⏳"
        lines.append(f"{icon} TP{index}: <code>{esc(value)}</code>")
    stop_icon = "🛑" if status == "stop" else "▫️"
    lines.append(f"{stop_icon} SL: <code>{esc(row.get('stop', '-'))}</code>")
    if row.get("breakeven_at"):
        lines.append("🟦 استاپ به نقطه ورود منتقل شده است")
    if row.get("partial_close_at"):
        lines.append("✂️ بخشی از معامله بسته شده است")
    labels = {
        "open": "در انتظار ورود",
        "entry_hit": "ورود انجام شد",
        "breakeven": "ریسک‌فری",
        "partial_close": "بستن بخشی",
        "manual_close": "بسته‌شدن دستی",
        "no_entry": "بدون ورود",
        "stop": "استاپ",
        "cancelled": "لغوشده",
        "target_complete": "تمام تارگت‌ها لمس شد",
    }
    current = labels.get(status, f"تارگت {highest}" if status.startswith("tp") else status)
    lines.extend(["", f"📌 وضعیت فعلی: <b>{esc(current)}</b>"])
    if row.get("update_note"):
        lines.append(f"📝 آخرین بروزرسانی: {esc(str(row.get('update_note'))[:300])}")
    lines.append(f"🕒 بروزرسانی: <b>{utc_now().strftime('%H:%M UTC')}</b>")
    return "\n".join(lines)
