from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from config import is_admin as is_primary_admin
from core.utils import utc_iso

PERMISSION_SIGNALS = "signals"
PERMISSION_SIGNAL_RESULTS = "signal_results"
PERMISSION_CHANNEL_MANAGEMENT = "channel_management"
PERMISSION_MARKET_INTELLIGENCE = "market_intelligence"
PERMISSION_PAYMENTS = "payments"
PERMISSION_VIP_SETTINGS = "vip_settings"
PERMISSION_DISCOUNTS = "discounts"
PERMISSION_EDUCATION = "education"
PERMISSION_CONTESTS = "contests"
PERMISSION_CONTEST_STATS = "contest_stats"
PERMISSION_MISSIONS = "missions"
PERMISSION_VIP_EXTENSION = "vip_extension"
PERMISSION_REWARD_REQUESTS = "reward_requests"
PERMISSION_DASHBOARD = "dashboard"
PERMISSION_AUDIT_LOGS = "audit_logs"
PERMISSION_LEADERBOARD = "leaderboard"
PERMISSION_TICKETS = "tickets"
PERMISSION_FAQ = "faq"
PERMISSION_USERS = "users"
PERMISSION_BROADCAST = "broadcast"
PERMISSION_USER_REWARDS = "user_rewards"
PERMISSION_REWARD_POINTS = "reward_points"
PERMISSION_EXPORT_CSV = "export_csv"
PERMISSION_ADMIN_MANAGEMENT = "admin_management"
PERMISSION_CRM = "crm"
PERMISSION_AUTOMATIONS = "automations"
PERMISSION_RENEWALS = "renewals"
PERMISSION_TWO_STEP_APPROVALS = "two_step_approvals"
PERMISSION_ADMIN_SHIFTS = "admin_shifts"
PERMISSION_BACKUPS = "backups"
PERMISSION_PAID_EDUCATION = "paid_education"

ALL_PERMISSIONS = (
    PERMISSION_SIGNALS,
    PERMISSION_SIGNAL_RESULTS,
    PERMISSION_CHANNEL_MANAGEMENT,
    PERMISSION_MARKET_INTELLIGENCE,
    PERMISSION_PAYMENTS,
    PERMISSION_VIP_SETTINGS,
    PERMISSION_DISCOUNTS,
    PERMISSION_EDUCATION,
    PERMISSION_CONTESTS,
    PERMISSION_CONTEST_STATS,
    PERMISSION_MISSIONS,
    PERMISSION_VIP_EXTENSION,
    PERMISSION_REWARD_REQUESTS,
    PERMISSION_DASHBOARD,
    PERMISSION_AUDIT_LOGS,
    PERMISSION_LEADERBOARD,
    PERMISSION_TICKETS,
    PERMISSION_FAQ,
    PERMISSION_USERS,
    PERMISSION_BROADCAST,
    PERMISSION_USER_REWARDS,
    PERMISSION_REWARD_POINTS,
    PERMISSION_EXPORT_CSV,
    PERMISSION_ADMIN_MANAGEMENT,
    PERMISSION_CRM,
    PERMISSION_AUTOMATIONS,
    PERMISSION_RENEWALS,
    PERMISSION_TWO_STEP_APPROVALS,
    PERMISSION_ADMIN_SHIFTS,
    PERMISSION_BACKUPS,
    PERMISSION_PAID_EDUCATION,
)

PERMISSION_LABELS = {
    PERMISSION_SIGNALS: "ارسال سیگنال",
    PERMISSION_SIGNAL_RESULTS: "مدیریت نتایج و برآیند سیگنال",
    PERMISSION_CHANNEL_MANAGEMENT: "مرکز مدیریت کانال و عضویت اجباری",
    PERMISSION_MARKET_INTELLIGENCE: "اخبار، اقتصاد و تأیید گزارش صبحگاهی",
    PERMISSION_PAYMENTS: "بررسی و تأیید پرداخت‌ها",
    PERMISSION_VIP_SETTINGS: "تنظیمات فروش و اشتراک VIP",
    PERMISSION_DISCOUNTS: "مدیریت کدهای تخفیف",
    PERMISSION_EDUCATION: "مدیریت آموزش",
    PERMISSION_CONTESTS: "مدیریت مسابقه‌ها",
    PERMISSION_CONTEST_STATS: "مشاهده آمار مسابقه‌ها",
    PERMISSION_MISSIONS: "مدیریت مأموریت‌ها",
    PERMISSION_VIP_EXTENSION: "تمدید اشتراک VIP",
    PERMISSION_REWARD_REQUESTS: "رسیدگی به درخواست جوایز",
    PERMISSION_DASHBOARD: "مشاهده داشبورد",
    PERMISSION_AUDIT_LOGS: "مشاهده لاگ ادمین‌ها",
    PERMISSION_LEADERBOARD: "مشاهده لیدربورد مدیریتی",
    PERMISSION_TICKETS: "مدیریت تیکت‌های پشتیبانی",
    PERMISSION_FAQ: "مدیریت سوالات متداول",
    PERMISSION_USERS: "مدیریت کاربران و کانال خصوصی",
    PERMISSION_BROADCAST: "ارسال پیام همگانی",
    PERMISSION_USER_REWARDS: "مشاهده و مدیریت جوایز کاربران",
    PERMISSION_REWARD_POINTS: "تنظیم امتیاز جوایز",
    PERMISSION_EXPORT_CSV: "دریافت خروجی CSV",
    PERMISSION_ADMIN_MANAGEMENT: "افزودن و مدیریت ادمین‌ها",
    PERMISSION_CRM: "مدیریت کامل CRM کاربران",
    PERMISSION_AUTOMATIONS: "مدیریت اتوماسیون‌های ربات",
    PERMISSION_RENEWALS: "مدیریت تمدید هوشمند",
    PERMISSION_TWO_STEP_APPROVALS: "تأیید عملیات حساس",
    PERMISSION_ADMIN_SHIFTS: "مدیریت شیفت ادمین‌ها",
    PERMISSION_BACKUPS: "بکاپ و بازیابی اطلاعات",
    PERMISSION_PAID_EDUCATION: "پرداخت و دسترسی آموزش پولی",
}

PERMISSION_SHORT_LABELS = {
    PERMISSION_SIGNALS: "ارسال سیگنال",
    PERMISSION_SIGNAL_RESULTS: "نتایج سیگنال",
    PERMISSION_CHANNEL_MANAGEMENT: "مدیریت کانال",
    PERMISSION_MARKET_INTELLIGENCE: "اخبار و اقتصاد",
    PERMISSION_PAYMENTS: "پرداخت‌ها",
    PERMISSION_VIP_SETTINGS: "تنظیمات VIP",
    PERMISSION_DISCOUNTS: "تخفیف‌ها",
    PERMISSION_EDUCATION: "آموزش",
    PERMISSION_CONTESTS: "مسابقه‌ها",
    PERMISSION_CONTEST_STATS: "آمار مسابقه",
    PERMISSION_MISSIONS: "مأموریت‌ها",
    PERMISSION_VIP_EXTENSION: "تمدید VIP",
    PERMISSION_REWARD_REQUESTS: "درخواست جوایز",
    PERMISSION_DASHBOARD: "داشبورد",
    PERMISSION_AUDIT_LOGS: "لاگ ادمین",
    PERMISSION_LEADERBOARD: "لیدربورد",
    PERMISSION_TICKETS: "تیکت‌ها",
    PERMISSION_FAQ: "سوالات متداول",
    PERMISSION_USERS: "کاربران و کانال",
    PERMISSION_BROADCAST: "ارسال همگانی",
    PERMISSION_USER_REWARDS: "جوایز کاربران",
    PERMISSION_REWARD_POINTS: "امتیاز جوایز",
    PERMISSION_EXPORT_CSV: "خروجی CSV",
    PERMISSION_ADMIN_MANAGEMENT: "مدیریت ادمین‌ها",
    PERMISSION_CRM: "CRM کاربران",
    PERMISSION_AUTOMATIONS: "اتوماسیون",
    PERMISSION_RENEWALS: "تمدید هوشمند",
    PERMISSION_TWO_STEP_APPROVALS: "تأیید دومرحله‌ای",
    PERMISSION_ADMIN_SHIFTS: "شیفت ادمین",
    PERMISSION_BACKUPS: "بکاپ و بازیابی",
    PERMISSION_PAID_EDUCATION: "آموزش پولی",
}


def normalize_admin_id(user_id: int | str) -> str:
    try:
        value = int(str(user_id).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("آیدی ادمین باید فقط عدد باشد.") from exc
    if value <= 0:
        raise ValueError("آیدی ادمین باید یک عدد مثبت باشد.")
    return str(value)


def _clean_permissions(values: Iterable[Any]) -> list[str]:
    requested = {str(value).strip() for value in values}
    return [permission for permission in ALL_PERMISSIONS if permission in requested]


def normalize_delegated_admins(db: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = db.get("delegated_admins", {})
    if not isinstance(raw, dict):
        raw = {}
    normalized: dict[str, dict[str, Any]] = {}
    for raw_uid, raw_row in raw.items():
        try:
            uid = normalize_admin_id(raw_uid)
        except ValueError:
            continue
        if is_primary_admin(uid) or not isinstance(raw_row, dict):
            continue
        permissions = raw_row.get("permissions", [])
        if not isinstance(permissions, list):
            permissions = []
        normalized[uid] = {
            "user_id": int(uid),
            "permissions": _clean_permissions(permissions),
            "active": bool(raw_row.get("active", True)),
            "created_by": str(raw_row.get("created_by") or ""),
            "created_at": str(raw_row.get("created_at") or utc_iso()),
            "updated_at": str(raw_row.get("updated_at") or raw_row.get("created_at") or utc_iso()),
        }
    db["delegated_admins"] = normalized
    return normalized


def delegated_admins(db: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = db.get("delegated_admins", {})
    return raw if isinstance(raw, dict) else {}


def get_delegated_admin(db: dict[str, Any], user_id: int | str) -> dict[str, Any] | None:
    try:
        uid = normalize_admin_id(user_id)
    except ValueError:
        return None
    return delegated_admins(db).get(uid)


def is_any_admin(db: dict[str, Any], user_id: int | str) -> bool:
    if is_primary_admin(user_id):
        return True
    row = get_delegated_admin(db, user_id)
    return bool(row and row.get("active", True) and row.get("permissions"))


def has_permission(db: dict[str, Any], user_id: int | str, permission: str) -> bool:
    if is_primary_admin(user_id):
        return True
    if permission not in ALL_PERMISSIONS:
        return False
    row = get_delegated_admin(db, user_id)
    return bool(row and row.get("active", True) and permission in row.get("permissions", []))


def upsert_delegated_admin(
    db: dict[str, Any],
    user_id: int | str,
    permissions: Iterable[str],
    created_by: int | str,
) -> dict[str, Any]:
    uid = normalize_admin_id(user_id)
    if is_primary_admin(uid):
        raise ValueError("این آیدی از قبل ادمین اصلی است و نیازی به افزودن ندارد.")
    admins = delegated_admins(db)
    now = utc_iso()
    existing = admins.get(uid, {})
    row = {
        "user_id": int(uid),
        "permissions": _clean_permissions(permissions),
        "active": True,
        "created_by": str(existing.get("created_by") or created_by),
        "created_at": str(existing.get("created_at") or now),
        "updated_at": now,
    }
    admins[uid] = row
    return row


def set_permissions(
    db: dict[str, Any],
    user_id: int | str,
    permissions: Iterable[str],
    changed_by: int | str,
) -> dict[str, Any]:
    uid = normalize_admin_id(user_id)
    existing = get_delegated_admin(db, uid)
    created_by = (existing or {}).get("created_by") or changed_by
    return upsert_delegated_admin(db, uid, permissions, created_by)


def toggle_permission(
    db: dict[str, Any],
    user_id: int | str,
    permission: str,
    changed_by: int | str,
) -> dict[str, Any]:
    if permission not in ALL_PERMISSIONS:
        raise ValueError("مجوز انتخاب‌شده معتبر نیست.")
    uid = normalize_admin_id(user_id)
    row = get_delegated_admin(db, uid)
    if row is None:
        row = upsert_delegated_admin(db, uid, [], changed_by)
    permissions = set(row.get("permissions", []))
    if permission in permissions:
        permissions.remove(permission)
    else:
        permissions.add(permission)
    return set_permissions(db, uid, permissions, changed_by)


def remove_delegated_admin(db: dict[str, Any], user_id: int | str) -> bool:
    uid = normalize_admin_id(user_id)
    if is_primary_admin(uid):
        raise ValueError("ادمین اصلی از داخل ربات قابل حذف نیست.")
    return delegated_admins(db).pop(uid, None) is not None
