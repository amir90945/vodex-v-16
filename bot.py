from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import uuid
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Update, WebAppInfo
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from telegram.warnings import PTBUserWarning

from config import SETTINGS, is_admin
from core.db import load_db, next_id, with_db
from core.domain import (
    DISCOUNT_TIERS,
    activate_vip,
    add_points,
    apply_referral,
    assign_discount_from_pool,
    audit,
    claim_vip_order_approval,
    complete_mission,
    create_reward_request,
    discount_stock_snapshot,
    ensure_discount_system,
    ensure_referral,
    finalize_vip_order_approval,
    find_vip_order,
    is_vip,
    payment_settings_ready,
    projected_vip_expiry,
    record_event,
    recover_stale_order_claim,
    refill_discount_pool,
    register_user,
    release_discount,
    release_vip_order_approval,
    reserve_discount,
    resolve_registered_user_id,
    return_discount_to_pool,
    stale_vip_order_claims,
    store_vip_order_processing_invite,
    validate_discount,
)
from core.heartbeat import write_heartbeat
from core.process_lock import acquire_single_instance
from core.rate_limit import allow as rate_limit_allow
from core.utils import (
    chunk_text,
    configure_logging,
    display_dt,
    esc,
    parse_dt,
    parse_finite_float,
    parse_positive_int,
    utc_iso,
    utc_now,
)
from modules.admin_access import (
    ALL_PERMISSIONS,
    PERMISSION_ADMIN_MANAGEMENT,
    PERMISSION_ADMIN_SHIFTS,
    PERMISSION_AUDIT_LOGS,
    PERMISSION_AUTOMATIONS,
    PERMISSION_BACKUPS,
    PERMISSION_BROADCAST,
    PERMISSION_CHANNEL_MANAGEMENT,
    PERMISSION_CONTEST_STATS,
    PERMISSION_CONTESTS,
    PERMISSION_CRM,
    PERMISSION_DASHBOARD,
    PERMISSION_DISCOUNTS,
    PERMISSION_EDUCATION,
    PERMISSION_EXPORT_CSV,
    PERMISSION_FAQ,
    PERMISSION_LABELS,
    PERMISSION_LEADERBOARD,
    PERMISSION_MARKET_INTELLIGENCE,
    PERMISSION_MISSIONS,
    PERMISSION_PAID_EDUCATION,
    PERMISSION_PAYMENTS,
    PERMISSION_RENEWALS,
    PERMISSION_REWARD_POINTS,
    PERMISSION_REWARD_REQUESTS,
    PERMISSION_SHORT_LABELS,
    PERMISSION_SIGNAL_RESULTS,
    PERMISSION_SIGNALS,
    PERMISSION_TICKETS,
    PERMISSION_TWO_STEP_APPROVALS,
    PERMISSION_USER_REWARDS,
    PERMISSION_USERS,
    PERMISSION_VIP_EXTENSION,
    PERMISSION_VIP_SETTINGS,
    delegated_admins,
    get_delegated_admin,
    normalize_admin_id,
    remove_delegated_admin,
    set_permissions,
    toggle_permission,
    upsert_delegated_admin,
)
from modules.admin_access import (
    has_permission as delegated_has_permission,
)
from modules.admin_access import (
    is_any_admin as db_is_any_admin,
)
from modules.advanced_features import (
    ALERT_ASSETS,
    active_ban,
    create_price_alert,
    delete_price_alert,
    find_registered_user,
    random_reward_recipients,
    record_user_reward,
    register_signal_record,
    reset_signal_channel_stats,
    reset_signal_result,
    rewards_for_user,
    set_reward_points,
    set_user_ban,
    signal_channel_stats,
    signal_channel_stats_reset_at,
    transactions_csv,
    triggered_price_alerts,
    unban_user,
    update_reward_status,
    user_price_alerts,
    user_segments,
)
from modules.analytics import admin_dashboard_snapshot, user_account_snapshot
from modules.calculator import calculate_position_size
from modules.channel_management import (
    due_scheduled_signals,
    ensure_channel_management,
    get_channel_management,
    live_status_text,
    normalize_invite_link,
    parse_schedule_time,
    schedule_signal,
    scheduled_signal_rows,
    set_channel_option,
    set_force_join,
    signal_age_minutes,
    signal_board_page,
    smart_pin_text,
    update_scheduled_signal,
)
from modules.contest import (
    add_candle_guess,
    add_chart_answer,
    add_price_guess,
    end_candle_contest,
    end_chart_contest,
    end_price_contest,
    get_open_candle_contest,
    get_open_chart_contest,
    get_open_price_contest,
    get_unsettled_price_contest,
    mark_deadline_notification_result,
    refresh_all_contests,
    start_candle_contest,
    start_chart_contest,
    start_price_contest,
)
from modules.crypto_prices import CryptoQuote, fetch_crypto_quote, popular_crypto_assets, search_crypto
from modules.economic_calendar import (
    filter_events as filter_economic_events,
)
from modules.economic_calendar import (
    render_admin_event as render_admin_calendar_event,
)
from modules.economic_calendar import (
    render_public_calendar,
)
from modules.economic_calendar import (
    render_selected_events as render_selected_calendar_events,
)
from modules.iran_prices import IranMarketQuote, fetch_iran_market_snapshot
from modules.league import get_league, get_level
from modules.management_suite import (
    FINAL_SIGNAL_STATUSES,
    add_crm_note,
    analyst_performance,
    approval_settings,
    approve_education_order,
    automation_settings,
    create_backup,
    create_education_order,
    create_pending_approval,
    crm_summary,
    edit_signal,
    find_education_order,
    has_education_access,
    inactive_automation_events,
    is_admin_on_shift,
    issue_custom_discount,
    list_backups,
    load_backup,
    mark_automation_log,
    mark_renewal_event,
    operation_requires_approval,
    pending_approvals,
    renewal_events,
    resolve_pending_approval,
    set_admin_shift,
    set_crm_follow_up,
    set_signal_lifecycle,
    set_signal_metrics,
    signal_status_label,
    toggle_admin_shift,
    toggle_crm_tag,
    tracking_candidates,
    update_automation_setting,
)
from modules.market_intelligence import (
    api_states,
    build_market_snapshot,
    build_outlooks,
    create_briefing,
    ensure_market_intelligence,
    get_briefing,
    latest_snapshot,
    morning_generation_due,
    render_economy,
    render_energy,
    render_filings,
    render_morning_brief,
    render_news,
    render_outlook,
    render_selected_news,
    save_snapshot,
    set_briefing_status,
    test_api_connections,
)
from modules.market_intelligence import (
    update_settings as update_market_intelligence_settings,
)
from modules.prices import fetch_price
from modules.signal_portal import (
    current_signal_cycle,
    get_user_signal_choice,
    release_reserved_signal_number,
    reserve_signal_identity,
    reset_signal_cycle,
    set_user_signal_choice,
    signal_display_number,
    signal_portal_stats,
    user_signal_status_text,
    user_visible_signals,
)
from modules.signal_reference import find_signal_by_delivery, parse_signal_reply_status, signal_reference
from modules.stock_prices import StockQuote, fetch_stock_quote, popular_stocks, search_stocks
from modules.support import (
    admin_tickets,
    append_ticket_message,
    create_faq,
    create_ticket,
    delete_faq,
    find_faq,
    find_ticket,
    set_ticket_status,
    user_tickets,
)
from modules.user_intelligence import (
    build_user_profile,
    full_user_export_zip,
    points_ledger_csv,
    record_user_activity,
    user_activity_csv,
    user_master_csv,
)
from modules.vip import check_expired_vips, restore_vip_channel_access

logger = logging.getLogger(__name__)
warnings.filterwarnings("ignore", message="If 'per_message=False'.*", category=PTBUserWarning)

(
    BUY_COUPON,
    BUY_RECEIPT,
    CALC_SYMBOL,
    CALC_BALANCE,
    CALC_RISK,
    CALC_ENTRY,
    CALC_SL,
    PRICE_GUESS,
    CANDLE_GUESS,
    SIG_SYMBOL,
    SIG_TYPE,
    SIG_ENTRY,
    SIG_TP,
    SIG_SL,
    SIG_RISK,
    SIG_TARGET,
    VIP_FIELD_VALUE,
    DISC_PERCENT,
    DISC_SEND_UID,
    DISC_SEND_PERCENT,
    LESSON_INPUT,
    PRICE_CONTEST_SYMBOL,
    PRICE_CONTEST_MEDIA,
    PRICE_CONTEST_DURATION,
    PRICE_CONTEST_FINAL,
    CHART_CONTEST_INPUT,
    CHART_CONTEST_FINAL,
    CANDLE_CONTEST_FINAL,
    MISSION_INPUT,
    VIP_EXT_UID,
    VIP_EXT_DAYS,
    CHART_CONTEST_DURATION,
    CANDLE_CONTEST_DURATION,
    MISSION_MANUAL_UID,
    MISSION_MANUAL_ID,
    TICKET_NEW_MESSAGE,
    TICKET_USER_REPLY,
    TICKET_ADMIN_REPLY,
    FAQ_ADD_QUESTION,
    FAQ_ADD_ANSWER,
    CONTEST_REWARD_INPUT,
    PRICE_ALERT_ASSET,
    PRICE_ALERT_CONDITION,
    PRICE_ALERT_VALUE,
    USDT_CONVERT_AMOUNT,
    ADMIN_USER_SEARCH,
    ADMIN_USER_POINTS,
    ADMIN_USER_BAN_REASON,
    BROADCAST_SEGMENT,
    BROADCAST_MESSAGE,
    DISC_RANDOM_PERCENT,
    DISC_RANDOM_COUNT,
    REWARD_POINTS_INPUT,
    SIG_TIMEFRAME,
    SIG_ANALYSIS,
    SIG_VOLATILITY,
    SIG_STRATEGY,
    SIG_CONFIDENCE,
    SIG_NOTES,
    ADMIN_ADD_ID,
    ADMIN_PRIVATE_CHANNEL_DAYS,
    CRM_NOTE_INPUT,
    CRM_TAG_INPUT,
    CRM_FOLLOWUP_INPUT,
    AUTOMATION_SETTING_INPUT,
    ADMIN_SHIFT_INPUT,
    SIGNAL_EDIT_INPUT,
    SIGNAL_METRICS_INPUT,
    EDUCATION_RECEIPT,
) = range(69)

SIG_SCHEDULE_TIME, FORCE_JOIN_LINK_INPUT, CRYPTO_SEARCH_INPUT, STOCK_SEARCH_INPUT = range(69, 73)

SYMBOLS = ["XAUUSD", "EURUSD", "GBPUSD", "USDJPY", "XAGUSD", "US100", "BTCUSD"]


def back(callback: str) -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton("🔙 بازگشت", callback_data=callback)]]


def webapp_row() -> list[InlineKeyboardButton] | None:
    if not SETTINGS.has_webapp:
        return None
    parsed = urlparse(SETTINGS.webapp_url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    query["bot"] = SETTINGS.bot_username
    url = urlunparse(parsed._replace(query=urlencode(query)))
    return [InlineKeyboardButton("🚀 ورود به اپ حرفه‌ای", web_app=WebAppInfo(url=url))]


def with_webapp(rows: list[list[InlineKeyboardButton]]) -> list[list[InlineKeyboardButton]]:
    row = webapp_row()
    return ([row] if row else []) + rows


def _is_any_admin(user_id: int | str) -> bool:
    return db_is_any_admin(load_db(), user_id)


def _has_admin_permission(user_id: int | str, permission: str) -> bool:
    db = load_db()
    return delegated_has_permission(db, user_id, permission) and is_admin_on_shift(db, user_id)


def _has_any_admin_permission(user_id: int | str, *permissions: str) -> bool:
    if is_admin(user_id):
        return True
    return any(_has_admin_permission(user_id, permission) for permission in permissions)


def _admin_ids_for_permission(permission: str) -> list[int]:
    db = load_db()
    ids = {
        int(admin_id)
        for admin_id in SETTINGS.admin_ids
        if is_admin_on_shift(db, admin_id)
    }
    for uid, row in delegated_admins(db).items():
        if row.get("active", True) and permission in row.get("permissions", []) and is_admin_on_shift(db, uid):
            ids.add(int(uid))
    return sorted(ids)


def _user_navigation_items() -> dict[str, dict[str, Any]]:
    # The public home is intentionally shallow. Less-used features live in one
    # predictable "more" screen instead of four overlapping categories.
    return {
        "more": {
            "title": "✨ امکانات بیشتر",
            "subtitle": "هشدار، مسابقه، مأموریت، امتیاز، جایزه و راهنمای ربات",
            "items": [
                ("🔔 هشدار قیمت", "price_alerts"),
                ("🎯 مسابقه‌ها", "u_contests"),
                ("✅ مأموریت‌های من", "u_missions"),
                ("🏆 امتیاز و لیگ", "u_score"),
                ("🏅 جدول برترین‌ها", "u_leaderboard"),
                ("🎁 فروشگاه جوایز", "u_rewards"),
                ("🎀 جایزه‌های من", "u_my_rewards"),
                ("👥 معرفی دوستان", "u_referral"),
                ("❓ راهنمای ربات", "u_faq"),
            ],
        },
    }


def _user_home_snapshot(user_id: int | str) -> dict[str, Any]:
    db = load_db()
    try:
        account = user_account_snapshot(db, user_id)
    except Exception:
        logger.exception("Could not build user home snapshot")
        account = {}
    try:
        stats = signal_portal_stats(db, user_id, vip=is_vip(db, user_id))
    except Exception:
        logger.exception("Could not build signal home snapshot")
        stats = {}
    return {"account": account, "signals": stats}


def user_home_text(user_id: int | str) -> str:
    snapshot = _user_home_snapshot(user_id)
    account = snapshot["account"]
    signals = snapshot["signals"]
    name = _account_display_name(account) if account else "معامله‌گر"
    vip_label = "VIP فعال" if bool(account.get("vip_active")) else "حساب عادی"
    active_signals = int(signals.get("open", 0) or 0)
    return (
        "⚡ <b>VordexFX PRO</b>\n"
        f"سلام <b>{esc(name)}</b> 👋\n\n"
        f"💎 {vip_label}  •  📡 {active_signals} سیگنال باز\n\n"
        "کار اصلی‌ات را مستقیم انتخاب کن؛ امکانات فرعی داخل «بیشتر» قرار گرفته‌اند."
    )


def main_menu(user_id: int | str) -> list[list[InlineKeyboardButton]]:
    vip_label = "💎 پنل VIP" if is_vip(load_db(), user_id) else "💎 خرید VIP"
    rows = [
        [
            InlineKeyboardButton("📡 سیگنال‌های من", callback_data="u_signal_portal"),
            InlineKeyboardButton("💹 قیمت بازار", callback_data="u_price"),
        ],
        [
            InlineKeyboardButton("🗓 خبرهای مهم امروز", callback_data="u_calendar"),
            InlineKeyboardButton("🧮 ماشین‌حساب ریسک", callback_data="u_calc"),
        ],
        [
            InlineKeyboardButton("🎓 آموزش", callback_data="u_edu"),
            InlineKeyboardButton(vip_label, callback_data="u_vip"),
        ],
        [
            InlineKeyboardButton("👤 حساب من", callback_data="u_account"),
            InlineKeyboardButton("🎫 پشتیبانی", callback_data="u_support"),
        ],
        [
            InlineKeyboardButton("✨ امکانات بیشتر", callback_data="nav_user:more"),
            InlineKeyboardButton("🔄 بروزرسانی", callback_data="home"),
        ],
    ]
    if _is_any_admin(user_id):
        rows.append([InlineKeyboardButton("🛠 مرکز مدیریت", callback_data="admin_home")])
    return with_webapp(rows)


def user_category_menu(category: str) -> list[list[InlineKeyboardButton]]:
    section = _user_navigation_items().get(category) or _user_navigation_items()["more"]
    items = [InlineKeyboardButton(label, callback_data=callback) for label, callback in section["items"]]
    rows = [items[index : index + 2] for index in range(0, len(items), 2)]
    rows.append([InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")])
    return rows


def user_category_text(category: str, user_id: int | str) -> str:
    section = _user_navigation_items().get(category) or _user_navigation_items()["more"]
    db = load_db()
    snapshot = user_account_snapshot(db, user_id)
    return (
        f"🏠 منوی اصلی  ›  <b>{section['title']}</b>\n\n"
        f"{section['subtitle']}\n\n"
        f"⭐ امتیاز شما: <b>{int(snapshot.get('points', 0) or 0):,}</b>\n"
        "یک گزینه را انتخاب کن:"
    )


def _admin_menu_items() -> list[tuple[str, str, str]]:
    return [
        ("📡 ارسال سیگنال", "a_signal", PERMISSION_SIGNALS),
        ("📥 پرداخت‌های معلق", "a_pending", PERMISSION_PAYMENTS),
        ("💳 تنظیمات VIP", "a_vip_settings", PERMISSION_VIP_SETTINGS),
        ("🎟 مدیریت تخفیف", "a_disc", PERMISSION_DISCOUNTS),
        ("📚 مدیریت آموزش", "a_edu", PERMISSION_EDUCATION),
        ("🎯 مسابقه‌ها", "a_contest", PERMISSION_CONTESTS),
        ("✅ مأموریت‌ها", "a_missions", PERMISSION_MISSIONS),
        ("👑 تمدید VIP", "a_vip_ext", PERMISSION_VIP_EXTENSION),
        ("🎁 درخواست جوایز", "a_reward_requests", PERMISSION_REWARD_REQUESTS),
        ("📊 داشبورد", "a_dashboard", PERMISSION_DASHBOARD),
        ("📜 لاگ ادمین", "a_logs", PERMISSION_AUDIT_LOGS),
        ("🏆 لیدربورد", "a_leaderboard", PERMISSION_LEADERBOARD),
        ("🎫 مدیریت تیکت‌ها", "a_tickets", PERMISSION_TICKETS),
        ("❓ مدیریت سوالات", "a_faq", PERMISSION_FAQ),
        ("📊 آمار مسابقه‌ها", "a_contest_stats", PERMISSION_CONTEST_STATS),
        ("📈 نتایج سیگنال", "a_signal_results", PERMISSION_SIGNAL_RESULTS),
        ("📺 مدیریت کانال", "a_channel_center", PERMISSION_CHANNEL_MANAGEMENT),
        ("📰 اخبار و اقتصاد", "a_market_intel", PERMISSION_MARKET_INTELLIGENCE),
        ("👥 مدیریت کاربران", "a_users", PERMISSION_USERS),
        ("📣 ارسال همگانی", "a_broadcast", PERMISSION_BROADCAST),
        ("🎁 جوایز کاربران", "a_user_rewards", PERMISSION_USER_REWARDS),
        ("⚙️ امتیاز جوایز", "a_reward_points", PERMISSION_REWARD_POINTS),
        ("🗂 CRM کاربران", "a_crm", PERMISSION_CRM),
        ("🤖 اتوماسیون مدیریتی", "a_automations", PERMISSION_AUTOMATIONS),
        ("♻️ تمدید هوشمند", "a_renewals", PERMISSION_RENEWALS),
        ("🔐 تأیید دومرحله‌ای", "a_approvals", PERMISSION_TWO_STEP_APPROVALS),
        ("🕒 شیفت ادمین‌ها", "a_shifts", PERMISSION_ADMIN_SHIFTS),
        ("💾 بکاپ و بازیابی", "a_backups", PERMISSION_BACKUPS),
        ("🎓 پرداخت آموزش", "a_edu_orders", PERMISSION_PAID_EDUCATION),
        ("👮 مدیریت ادمین‌ها", "a_admins", PERMISSION_ADMIN_MANAGEMENT),
        ("📦 خروجی اطلاعات", "a_export_csv", PERMISSION_EXPORT_CSV),
    ]


def _admin_navigation_categories() -> dict[str, dict[str, Any]]:
    return {
        "trading": {
            "title": "📡 سیگنال و کانال",
            "subtitle": "ساخت، انتشار، پیگیری نتیجه و مدیریت چرخه سیگنال‌ها",
            "callbacks": ["a_signal", "a_signal_results", "a_channel_center"],
        },
        "content": {
            "title": "📰 محتوا و تعامل",
            "subtitle": "اخبار، آموزش، مسابقه، مأموریت و ارتباط با کاربران",
            "callbacks": ["a_market_intel", "a_edu", "a_contest", "a_missions", "a_faq", "a_broadcast"],
        },
        "sales": {
            "title": "💳 فروش و اشتراک",
            "subtitle": "پرداخت‌ها، VIP، تخفیف، تمدید و سفارش‌های آموزشی",
            "callbacks": ["a_pending", "a_vip_settings", "a_disc", "a_vip_ext", "a_renewals", "a_edu_orders"],
        },
        "users": {
            "title": "👥 کاربران و CRM",
            "subtitle": "پرونده کاربران، پشتیبانی، جوایز و ارتباط مشتریان",
            "callbacks": ["a_users", "a_crm", "a_tickets", "a_reward_requests", "a_user_rewards", "a_reward_points"],
        },
        "analytics": {
            "title": "📊 آمار و گزارش‌ها",
            "subtitle": "داشبورد، عملکرد، لاگ‌ها و خروجی اطلاعات",
            "callbacks": ["a_dashboard", "a_logs", "a_leaderboard", "a_contest_stats", "a_export_csv"],
        },
        "system": {
            "title": "⚙️ سیستم و امنیت",
            "subtitle": "اتوماسیون، تأییدها، شیفت‌ها، بکاپ و مدیران",
            "callbacks": ["a_automations", "a_approvals", "a_shifts", "a_backups", "a_admins"],
        },
    }


def _admin_granted_permissions(user_id: int | str) -> set[str]:
    if is_admin(user_id):
        return set(ALL_PERMISSIONS)
    row = get_delegated_admin(load_db(), user_id) or {}
    return set(row.get("permissions", [])) if row.get("active", True) else set()


def _admin_items_by_callback() -> dict[str, tuple[str, str, str]]:
    return {callback: (label, callback, permission) for label, callback, permission in _admin_menu_items()}


def _admin_category_available(category: str, granted: set[str]) -> bool:
    section = _admin_navigation_categories().get(category, {})
    item_map = _admin_items_by_callback()
    return any(item_map[callback][2] in granted for callback in section.get("callbacks", []) if callback in item_map)


def _admin_counts() -> dict[str, int]:
    db = load_db()
    current_cycle = int(current_signal_cycle(db).get("current_id", 1) or 1)
    active_signals = sum(
        1
        for row in db.get("signals", [])
        if isinstance(row, dict)
        and int(row.get("cycle_id", current_cycle) or current_cycle) == current_cycle
        and str(row.get("status") or "open") not in FINAL_SIGNAL_STATUSES
    )
    pending_payments = sum(
        1 for row in db.get("vip_orders", [])
        if isinstance(row, dict) and row.get("status") in {"pending", "approving"}
    )
    pending_education = sum(
        1 for row in db.get("education_orders", [])
        if isinstance(row, dict) and row.get("status") in {"pending", "approving"}
    )
    open_tickets = sum(
        1 for row in db.get("tickets", [])
        if isinstance(row, dict) and row.get("status") == "open"
    )
    pending_rewards = sum(
        1 for row in db.get("reward_requests", [])
        if isinstance(row, dict) and row.get("status") in {"pending", "requested"}
    )
    pending_approvals_count = sum(
        1 for row in db.get("pending_approvals", [])
        if isinstance(row, dict) and row.get("status") == "pending"
    )
    scheduled = sum(
        1 for row in db.get("scheduled_signals", [])
        if isinstance(row, dict) and row.get("status") in {"pending", "retry"}
    )
    return {
        "trading": active_signals + scheduled,
        "content": 0,
        "sales": pending_payments + pending_education,
        "users": open_tickets + pending_rewards,
        "analytics": 0,
        "system": pending_approvals_count,
        "active_signals": active_signals,
        "scheduled": scheduled,
        "pending_payments": pending_payments,
        "open_tickets": open_tickets,
        "pending_approvals": pending_approvals_count,
        "users_total": len(db.get("users", {})),
    }


def admin_home_text(user_id: int | str) -> str:
    counts = _admin_counts()
    role = "مدیر اصلی" if is_admin(user_id) else "مدیر محدود"
    return (
        "🛠 <b>VordexFX Command Center</b>\n"
        f"سطح دسترسی: <b>{role}</b>\n\n"
        f"📡 سیگنال باز: <b>{counts['active_signals']}</b>  •  🕒 زمان‌بندی: <b>{counts['scheduled']}</b>\n"
        f"💳 پرداخت معلق: <b>{counts['pending_payments']}</b>  •  🎫 تیکت باز: <b>{counts['open_tickets']}</b>\n"
        f"🔐 تأیید معلق: <b>{counts['pending_approvals']}</b>  •  👥 کاربران: <b>{counts['users_total']:,}</b>\n\n"
        "مرکز موردنظر را انتخاب کنید:"
    )


def admin_menu(user_id: int | str) -> list[list[InlineKeyboardButton]]:
    granted = _admin_granted_permissions(user_id)
    counts = _admin_counts()
    rows: list[list[InlineKeyboardButton]] = []
    quick: list[InlineKeyboardButton] = []
    if PERMISSION_SIGNALS in granted:
        quick.append(InlineKeyboardButton("⚡ ارسال سیگنال", callback_data="a_signal"))
    if PERMISSION_DASHBOARD in granted:
        quick.append(InlineKeyboardButton("📊 داشبورد", callback_data="a_dashboard"))
    if quick:
        rows.append(quick)
    category_buttons: list[InlineKeyboardButton] = []
    for key, section in _admin_navigation_categories().items():
        if not _admin_category_available(key, granted):
            continue
        count = counts.get(key, 0)
        suffix = f" · {count}" if count else ""
        category_buttons.append(
            InlineKeyboardButton(f"{section['title']}{suffix}", callback_data=f"admin_cat:{key}")
        )
    rows.extend(category_buttons[index : index + 2] for index in range(0, len(category_buttons), 2))
    rows.append(
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data="admin_home"),
            InlineKeyboardButton("🏠 منوی کاربر", callback_data="home"),
        ]
    )
    return rows


def admin_category_menu(category: str, user_id: int | str) -> list[list[InlineKeyboardButton]]:
    granted = _admin_granted_permissions(user_id)
    section = _admin_navigation_categories().get(category)
    if not section:
        return [[InlineKeyboardButton("↩️ مرکز مدیریت", callback_data="admin_home")]]
    item_map = _admin_items_by_callback()
    buttons: list[InlineKeyboardButton] = []
    for callback in section["callbacks"]:
        item = item_map.get(callback)
        if not item or item[2] not in granted:
            continue
        buttons.append(InlineKeyboardButton(item[0], callback_data=item[1]))
    if category == "trading" and PERMISSION_SIGNALS in granted:
        buttons.append(InlineKeyboardButton("🔁 شروع دوره جدید", callback_data="a_signal_cycle"))
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    rows.append(
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"admin_cat:{category}"),
            InlineKeyboardButton("↩️ مرکز مدیریت", callback_data="admin_home"),
        ]
    )
    return rows


def admin_category_text(category: str) -> str:
    section = _admin_navigation_categories().get(category)
    if not section:
        return "🛠 <b>مرکز مدیریت</b>"
    counts = _admin_counts()
    extra = ""
    if category == "trading":
        extra = f"\n\n📡 باز: <b>{counts['active_signals']}</b>  •  زمان‌بندی: <b>{counts['scheduled']}</b>"
    elif category == "sales":
        extra = f"\n\n💳 پرداخت معلق: <b>{counts['pending_payments']}</b>"
    elif category == "users":
        extra = f"\n\n🎫 تیکت باز: <b>{counts['open_tickets']}</b>"
    elif category == "system":
        extra = f"\n\n🔐 تأیید معلق: <b>{counts['pending_approvals']}</b>"
    return (
        f"🛠 مرکز مدیریت  ›  <b>{section['title']}</b>\n\n"
        f"{section['subtitle']}"
        f"{extra}\n\n"
        "عملیات موردنظر را انتخاب کنید:"
    )


async def require_admin(
    update: Update,
    permission: str | None = None,
    *,
    allow_limited: bool = False,
) -> bool:
    user = update.effective_user
    allowed = False
    if user:
        if is_admin(user.id):
            allowed = True
        elif permission:
            allowed = _has_admin_permission(user.id, permission)
        elif allow_limited:
            allowed = _is_any_admin(user.id)
    if allowed:
        return True
    if update.callback_query:
        await update.callback_query.answer("❌ شما به این بخش دسترسی ندارید.", show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text("❌ شما به این بخش دسترسی ندارید.")
    return False


async def edit(query, text: str, rows: list[list[InlineKeyboardButton]] | None = None) -> None:
    try:
        await query.edit_message_text(
            text=text,
            reply_markup=InlineKeyboardMarkup(rows) if rows else None,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except BadRequest as exc:
        if "Message is not modified" not in str(exc):
            logger.warning("Could not edit Telegram message: %s", exc)
    except TelegramError:
        logger.exception("Could not edit Telegram message")


async def reply(update: Update, text: str, rows: list[list[InlineKeyboardButton]] | None = None) -> None:
    await update.effective_message.reply_text(
        text=text,
        reply_markup=InlineKeyboardMarkup(rows) if rows else None,
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )


async def mark_callback_message(query, suffix: str) -> None:
    """Update either a text message or a photo caption after an admin action."""
    try:
        if query.message.photo:
            base = query.message.caption_html or esc(query.message.caption or "")
            await query.edit_message_caption(caption=base + suffix, parse_mode=ParseMode.HTML, reply_markup=None)
        else:
            base = query.message.text_html or esc(query.message.text or "")
            await query.edit_message_text(text=base + suffix, parse_mode=ParseMode.HTML, reply_markup=None)
    except BadRequest as exc:
        if "Message is not modified" not in str(exc):
            logger.warning("Could not mark callback message: %s", exc)
    except TelegramError:
        logger.exception("Could not mark callback message")


def register_current_user(update: Update) -> None:
    if not update.effective_user:
        return
    with_db(lambda db: register_user(db, update.effective_user))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return

    def mutate(db: dict) -> tuple[bool, int | None]:
        was_new = str(user.id) not in db.setdefault("users", {})
        register_user(db, user)
        inviter: int | None = None
        if was_new and context.args:
            ok, _, inviter = apply_referral(db, user.id, context.args[0])
            if not ok:
                inviter = None
        return was_new, inviter

    _, inviter = with_db(mutate)
    if inviter:
        try:
            await context.bot.send_message(inviter, "🎉 یک کاربر جدید با لینک معرف شما وارد ربات شد.")
        except TelegramError:
            logger.info("Could not notify referrer %s", inviter)

    if not _is_any_admin(user.id) and not await _user_has_required_membership(context, user.id):
        text, rows = _force_join_prompt()
        await reply(update, text, rows)
        return

    destination = context.args[0].lower() if context.args else ""
    web_destinations = {
        "web_calc": ("🧮 برای شروع ماشین‌حساب روی دکمه زیر بزنید.", "u_calc", "شروع ماشین‌حساب"),
        "web_vip": ("💎 برای مشاهده وضعیت و گزینه‌های VIP روی دکمه زیر بزنید.", "u_vip", "مشاهده VIP"),
        "web_edu": ("📚 برای ورود به کتابخانه آموزشی روی دکمه زیر بزنید.", "u_edu", "ورود به آموزش"),
        "web_contests": ("🎯 برای مشاهده مسابقات روی دکمه زیر بزنید.", "u_contests", "مشاهده مسابقات"),
        "web_signals": ("📡 برای ورود به مرکز سیگنال‌ها روی دکمه زیر بزنید.", "u_signal_portal", "مشاهده سیگنال‌ها"),
        "web_prices": ("💹 برای مشاهده بازار زنده روی دکمه زیر بزنید.", "u_price", "مشاهده قیمت‌ها"),
        "web_news": ("🗓 برای مشاهده خبرهای مهم امروز روی دکمه زیر بزنید.", "u_calendar", "مشاهده تقویم امروز"),
        "web_account": ("👤 برای ورود به داشبورد حساب روی دکمه زیر بزنید.", "u_account", "مشاهده حساب"),
        "web_support": ("🎫 برای ورود به پشتیبانی روی دکمه زیر بزنید.", "u_support", "ورود به پشتیبانی"),
        "web_rewards": ("🎁 برای ورود به باشگاه جوایز روی دکمه زیر بزنید.", "u_rewards", "مشاهده جوایز"),
    }
    if destination in web_destinations:
        text, callback, label = web_destinations[destination]
        await reply(
            update,
            text,
            [[InlineKeyboardButton(label, callback_data=callback)], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]],
        )
        return

    await reply(update, user_home_text(user.id), main_menu(user.id))


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    register_current_user(update)
    if not _is_any_admin(user.id) and not await _user_has_required_membership(context, user.id):
        text, rows = _force_join_prompt()
        await reply(update, text, rows)
        return
    await reply(update, user_home_text(user.id), main_menu(user.id))


async def signals_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(
        update,
        "📡 <b>مرکز سیگنال‌ها</b>\nسیگنال‌های دوره فعلی، وضعیت زنده و برآیند شخصی شما.",
        [
            [InlineKeyboardButton("مشاهده سیگنال‌ها", callback_data="u_signal_portal")],
            [InlineKeyboardButton("🏠 مرکز فرمان", callback_data="home")],
        ],
    )


async def prices_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(
        update,
        "💹 <b>بازار زنده</b>\nقیمت بازار ایران، فارکس، ارز دیجیتال، نفت و سهام.",
        [
            [InlineKeyboardButton("مشاهده قیمت‌ها", callback_data="u_price")],
            [InlineKeyboardButton("🏠 مرکز فرمان", callback_data="home")],
        ],
    )


async def account_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(
        update,
        "👤 <b>حساب من</b>\nوضعیت VIP، امتیازها، خریدها و فعالیت‌های شما.",
        [
            [InlineKeyboardButton("ورود به حساب", callback_data="u_account")],
            [InlineKeyboardButton("🏠 مرکز فرمان", callback_data="home")],
        ],
    )


async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(
        update,
        "🎫 <b>پشتیبانی</b>\nتیکت جدید ثبت کنید یا پاسخ‌های قبلی را پیگیری کنید.",
        [
            [InlineKeyboardButton("ورود به پشتیبانی", callback_data="u_support")],
            [InlineKeyboardButton("❓ سوالات متداول", callback_data="u_faq")],
            [InlineKeyboardButton("🏠 مرکز فرمان", callback_data="home")],
        ],
    )


async def home_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    register_current_user(update)
    await edit(query, user_home_text(query.from_user.id), main_menu(query.from_user.id))
    return ConversationHandler.END


async def user_navigation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    category = str(query.data or "").split(":", 1)[1] if ":" in str(query.data or "") else ""
    await edit(
        query,
        user_category_text(category, query.from_user.id),
        user_category_menu(category),
    )
    return ConversationHandler.END


async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await reply(update, "عملیات لغو شد.", main_menu(update.effective_user.id))
    return ConversationHandler.END


def _ascii_digits(value: str) -> str:
    table = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    return str(value).translate(table)


def _normalize_card_number(value: str) -> str:
    digits = "".join(ch for ch in _ascii_digits(value) if ch.isdigit())
    if len(digits) != 16:
        raise ValueError("شماره کارت باید دقیقاً ۱۶ رقم باشد.")
    return "-".join(digits[index : index + 4] for index in range(0, 16, 4))


def _payment_unavailable_text() -> str:
    return (
        "⚠️ <b>خرید VIP موقتاً غیرفعال است.</b>\n"
        "ادمین باید قیمت، شماره کارت ۱۶رقمی، نام صاحب کارت و مدت اشتراک را کامل کند."
    )


def _order_caption(order: dict[str, Any]) -> str:
    status_labels = {
        "pending": "⏳ در انتظار بررسی",
        "approving": "🔄 در حال تأیید",
        "approved": "✅ تأییدشده",
        "rejected": "❌ ردشده",
    }
    username = str(order.get("username") or "").strip()
    user_label = f"@{esc(username)}" if username else "بدون یوزرنیم"
    return (
        "💳 <b>سفارش VIP</b>\n"
        f"👤 {esc(order.get('first_name') or 'کاربر')} — {user_label}\n"
        f"🆔 کاربر: <code>{esc(order.get('user_id'))}</code>\n"
        f"💰 مبلغ پایه: <b>{int(order.get('base_price', order.get('price', 0)) or 0):,} تومان</b>\n"
        f"💵 مبلغ نهایی: <b>{int(order.get('price', 0) or 0):,} تومان</b>\n"
        f"🎟 تخفیف: <b>{int(order.get('discount_percent', 0) or 0)}٪</b> — "
        f"<code>{esc(order.get('coupon') or '—')}</code>\n"
        f"📦 سفارش: <code>{esc(order.get('order_id'))}</code>\n"
        f"📌 وضعیت: <b>{status_labels.get(str(order.get('status')), esc(order.get('status') or '—'))}</b>\n"
        f"🕒 ثبت: <b>{display_dt(order.get('created_at'))}</b>"
    )


def _order_keyboard(order: dict[str, Any], *, page: int | None = None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if order.get("status") == "pending":
        rows.append(
            [
                InlineKeyboardButton("✅ تأیید امن", callback_data=f"approve:{order['order_id']}"),
                InlineKeyboardButton("❌ رد", callback_data=f"reject:{order['order_id']}"),
            ]
        )
    if page is not None:
        rows.append([InlineKeyboardButton("🔙 فهرست سفارش‌ها", callback_data=f"a_pending:{max(0, page)}")])
    return InlineKeyboardMarkup(rows)


async def _notify_admins_about_order(bot, order: dict[str, Any]) -> bool:
    caption = _order_caption(order)
    keyboard = _order_keyboard(order)
    success = False
    for admin_id in _admin_ids_for_permission(PERMISSION_PAYMENTS):
        try:
            if order.get("receipt_file_id"):
                await bot.send_photo(
                    admin_id,
                    order["receipt_file_id"],
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=keyboard,
                )
            else:
                await bot.send_message(admin_id, caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            success = True
        except TelegramError:
            logger.exception("Could not notify admin %s about order %s", admin_id, order.get("order_id"))
    return success


def _notification_retry_at(attempts: int) -> str:
    delay_seconds = min(21_600, 60 * (2 ** min(max(1, attempts), 8)))
    return utc_iso(utc_now() + timedelta(seconds=delay_seconds))


def _notification_due(order: dict[str, Any], prefix: str) -> bool:
    retry_at = parse_dt(order.get(f"{prefix}_notification_next_retry_at"))
    return retry_at is None or retry_at <= utc_now()


def _mark_order_admin_notified(db: dict[str, Any], order_id: str) -> None:
    order = find_vip_order(db, order_id)
    if order:
        order["admin_notified_at"] = utc_iso()
        order["admin_notification_last_error"] = None
        order["admin_notification_next_retry_at"] = None


def _mark_order_admin_notify_failed(db: dict[str, Any], order_id: str) -> None:
    order = find_vip_order(db, order_id)
    if order:
        attempts = int(order.get("admin_notification_attempts", 0) or 0) + 1
        order["admin_notification_attempts"] = attempts
        order["admin_notification_last_error"] = "all admin notifications failed"
        order["admin_notification_next_retry_at"] = _notification_retry_at(attempts)


async def _notify_order_user(bot, order: dict[str, Any]) -> bool:
    status = order.get("status")
    if status == "approved":
        text = (
            "✅ <b>پرداخت شما تأیید شد.</b>\n"
            f"اشتراک تا <b>{display_dt(order.get('expires_at'))}</b> فعال است."
        )
        if order.get("invite_link"):
            text += f"\n\n🔗 لینک یک‌بارمصرف ورود به کانال VIP:\n{esc(order['invite_link'])}"
    elif status == "rejected":
        text = "❌ سفارش VIP شما تأیید نشد. برای پیگیری با پشتیبانی تماس بگیرید."
    else:
        return False
    try:
        await bot.send_message(int(order["user_id"]), text, parse_mode=ParseMode.HTML)
        return True
    except TelegramError:
        logger.exception("Could not notify order user %s for %s", order.get("user_id"), order.get("order_id"))
        return False


def _mark_order_user_notification(db: dict[str, Any], order_id: str, success: bool) -> None:
    order = find_vip_order(db, order_id)
    if not order:
        return
    if success:
        order["user_notified_at"] = utc_iso()
        order["user_notification_last_error"] = None
        order["user_notification_next_retry_at"] = None
    else:
        attempts = int(order.get("user_notification_attempts", 0) or 0) + 1
        order["user_notification_attempts"] = attempts
        order["user_notification_last_error"] = "telegram delivery failed"
        order["user_notification_next_retry_at"] = _notification_retry_at(attempts)


# ───────────────────────────────── VIP purchase ──────────────────────────────
async def u_vip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    register_current_user(update)
    db = load_db()
    settings = db.get("vip_settings", {})
    price = int(settings.get("price", 0) or 0)
    vip = db.get("vip_users", {}).get(str(query.from_user.id), {})
    status_line = ""
    if is_vip(db, query.from_user.id):
        status_line = f"\n✅ اشتراک فعال تا: <b>{display_dt(vip.get('expires_at'))}</b>\n"
    pending = next(
        (
            order
            for order in reversed(db.get("vip_orders", []))
            if str(order.get("user_id")) == str(query.from_user.id)
            and order.get("status") in {"pending", "approving"}
        ),
        None,
    )
    if pending:
        status_line += f"\n⏳ یک سفارش در حال بررسی دارید: <code>{esc(pending.get('order_id'))}</code>\n"
    ready = payment_settings_ready(db)
    purchase_rows = (
        [
            [
                InlineKeyboardButton("✅ کوپن دارم", callback_data="buy_has_coupon"),
                InlineKeyboardButton("❌ بدون کوپن", callback_data="buy_no_coupon"),
            ],
            back("home")[0],
        ]
        if ready
        else [back("home")[0]]
    )
    guidance = "پس از پرداخت، فقط تصویر فیش را ارسال کنید." if ready else _payment_unavailable_text()
    await edit(
        query,
        "💎 <b>اشتراک VIP</b>\n\n"
        f"💰 مبلغ: <b>{price:,} تومان</b>\n"
        f"💳 شماره کارت: <code>{esc(settings.get('card_number') or 'تنظیم نشده')}</code>\n"
        f"👤 به نام: <b>{esc(settings.get('owner_name') or 'تنظیم نشده')}</b>\n"
        f"🗓 مدت اشتراک: <b>{int(settings.get('duration_days', 30) or 30)} روز</b>\n"
        f"{status_line}\n{guidance}",
        with_webapp(purchase_rows),
    )
    return ConversationHandler.END



async def buy_has_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    if not payment_settings_ready(load_db()):
        await edit(query, _payment_unavailable_text(), back("u_vip"))
        return ConversationHandler.END
    await edit(query, "🎟 کد تخفیف را ارسال کنید:", back("u_vip"))
    return BUY_COUPON



async def buy_no_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    if not payment_settings_ready(load_db()):
        await edit(query, _payment_unavailable_text(), back("u_vip"))
        return ConversationHandler.END
    context.user_data["buy_coupon"] = None
    await edit(query, "📸 تصویر فیش پرداخت را ارسال کنید:", back("u_vip"))
    return BUY_RECEIPT



async def buy_coupon_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    code = (update.message.text or "").strip().upper()

    def validate(db: dict):
        return validate_discount(db, code, update.effective_user.id)

    valid, message, item = with_db(validate)
    if not valid or not item:
        await reply(update, f"❌ {esc(message)}\nدوباره کد را وارد کنید یا /cancel بزنید.")
        return BUY_COUPON
    context.user_data["buy_coupon"] = code
    context.user_data["buy_discount_percent"] = int(item["percent"])
    price = int(load_db().get("vip_settings", {}).get("price", 0) or 0)
    final_price = max(0, round(price * (100 - int(item["percent"])) / 100))
    if final_price == 0:
        await reply(update, "✅ کوپن ۱۰۰٪ معتبر است؛ سفارش برای تأیید ادمین ثبت می‌شود.")
        await submit_vip_order(update, context, receipt_file_id=None)
        return ConversationHandler.END
    await reply(
        update, f"✅ کوپن <b>{item['percent']}٪</b> اعمال شد. مبلغ نهایی: <b>{final_price:,} تومان</b>\nاکنون تصویر فیش را ارسال کنید."
    )
    return BUY_RECEIPT


def _create_pending_order(
    db: dict,
    user: Any,
    coupon_code: str | None,
    receipt_file_id: str | None,
) -> tuple[dict | None, str | None]:
    if not payment_settings_ready(db):
        return None, "تنظیمات پرداخت VIP کامل نیست."
    existing = next(
        (
            order
            for order in db.setdefault("vip_orders", [])
            if str(order.get("user_id")) == str(user.id)
            and order.get("status") in {"pending", "approving"}
        ),
        None,
    )
    if existing:
        return None, "یک سفارش در حال بررسی دارید."

    price = int(db.get("vip_settings", {}).get("price", 0) or 0)
    discount = None
    if coupon_code:
        valid, message, discount = validate_discount(db, coupon_code, user.id)
        if not valid or not discount:
            return None, message

    percent = int(discount.get("percent", 0)) if discount else 0
    final_price = max(0, round(price * (100 - percent) / 100))
    if final_price > 0 and not receipt_file_id:
        return None, "برای این سفارش باید تصویر فیش ارسال شود."

    order_id = uuid.uuid4().hex[:10].upper()
    order = {
        "order_id": order_id,
        "user_id": int(user.id),
        "username": user.username or "",
        "first_name": user.first_name or "",
        "base_price": price,
        "discount_percent": percent,
        "price": final_price,
        "coupon": coupon_code or "",
        "receipt_file_id": receipt_file_id,
        "status": "pending",
        "created_at": utc_iso(),
        "admin_notified_at": None,
        "admin_notification_attempts": 0,
        "user_notified_at": None,
        "user_notification_attempts": 0,
    }
    if discount:
        reserve_discount(discount, order_id)
    db["vip_orders"].append(order)
    return order, None



async def submit_vip_order(update: Update, context: ContextTypes.DEFAULT_TYPE, receipt_file_id: str | None) -> bool:
    coupon = context.user_data.get("buy_coupon")
    order, error = with_db(lambda db: _create_pending_order(db, update.effective_user, coupon, receipt_file_id))
    if not order:
        await reply(update, f"❌ {esc(error or 'ثبت سفارش انجام نشد.')}", main_menu(update.effective_user.id))
        return False

    notified = await _notify_admins_about_order(context.bot, order)
    with_db(
        lambda db: _mark_order_admin_notified(db, order["order_id"])
        if notified
        else _mark_order_admin_notify_failed(db, order["order_id"])
    )
    note = "" if notified else "\n⚠️ اعلان ادمین موقتاً ناموفق بود و ربات خودکار دوباره تلاش می‌کند."
    await reply(
        update,
        f"✅ سفارش <code>{order['order_id']}</code> ثبت شد و در انتظار بررسی است.{note}",
        main_menu(update.effective_user.id),
    )
    context.user_data.pop("buy_coupon", None)
    context.user_data.pop("buy_discount_percent", None)
    return True



async def buy_receipt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    photo = update.message.photo[-1] if update.message and update.message.photo else None
    if not photo:
        await reply(update, "❌ لطفاً فیش را به‌صورت تصویر ارسال کنید.")
        return BUY_RECEIPT
    await submit_vip_order(update, context, photo.file_id)
    return ConversationHandler.END


async def buy_receipt_invalid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await reply(update, "❌ فقط تصویر فیش قابل قبول است. تصویر را ارسال کنید یا /cancel بزنید.")
    return BUY_RECEIPT


async def admin_approve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAYMENTS):
        return
    query = update.callback_query
    await query.answer("در حال تأیید امن…")
    order_id = query.data.split(":", 1)[1]
    admin_id = int(query.from_user.id)

    claimed = with_db(lambda db: claim_vip_order_approval(db, order_id, admin_id))
    if not claimed:
        await mark_callback_message(query, "\n\n⚠️ <b>این سفارش قبلاً پردازش شده یا در حال پردازش است.</b>")
        return

    snapshot = load_db()
    days = int(snapshot.get("vip_settings", {}).get("duration_days", 30) or 30)
    automation = automation_settings(snapshot)
    bonus_days = int(automation.get("early_renewal_bonus_days", 0) or 0) if is_vip(snapshot, claimed["user_id"]) else 0
    days += bonus_days
    expiry = projected_vip_expiry(snapshot, claimed["user_id"], days)
    invite_url: str | None = None
    try:
        invite_url = await restore_vip_channel_access(context.bot, int(claimed["user_id"]), utc_iso(expiry))
        stored = with_db(
            lambda db: store_vip_order_processing_invite(db, order_id, admin_id, invite_url or "")
        )
        if not stored:
            if invite_url:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_url,
                )
            with_db(
                lambda db: release_vip_order_approval(
                    db, order_id, admin_id, "approval claim changed before finalization"
                )
            )
            await mark_callback_message(query, "\n\n⚠️ <b>سفارش توسط عملیات دیگری تغییر کرده است.</b>")
            return
    except Exception as exc:
        logger.exception("Could not prepare VIP channel access for order %s", order_id)
        error_text = str(exc)
        with_db(lambda db, error=error_text: release_vip_order_approval(db, order_id, admin_id, error))
        await mark_callback_message(
            query,
            "\n\n❌ <b>تأیید انجام نشد؛ ساخت لینک یا دسترسی کانال ناموفق بود. سفارش همچنان معلق است.</b>",
        )
        return

    try:
        approved = with_db(
            lambda db: finalize_vip_order_approval(db, order_id, admin_id, invite_url or "", expiry)
        )
    except Exception as exc:
        logger.exception("Could not finalize approved order %s", order_id)
        error_text = str(exc)
        with_db(lambda db, error=error_text: release_vip_order_approval(db, order_id, admin_id, error))
        try:
            if invite_url:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_url,
                )
        except TelegramError:
            logger.exception("Could not revoke unused invite link for order %s", order_id)
        await mark_callback_message(query, "\n\n❌ <b>ثبت نهایی تأیید ناموفق بود؛ سفارش معلق باقی ماند.</b>")
        return

    if not approved:
        try:
            if invite_url:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_url,
                )
        except TelegramError:
            logger.exception("Could not revoke unused invite link for order %s", order_id)
        await mark_callback_message(query, "\n\n⚠️ <b>سفارش توسط عملیات دیگری پردازش شده است.</b>")
        return

    notified = await _notify_order_user(context.bot, approved)
    with_db(lambda db: _mark_order_user_notification(db, order_id, notified))
    suffix = "\n\n✅ <b>تأیید شد و لینک ورود ساخته شد.</b>"
    if not notified:
        suffix += "\n⚠️ ارسال پیام به کاربر ناموفق بود؛ ربات خودکار دوباره تلاش می‌کند."
    await mark_callback_message(query, suffix)



async def admin_reject(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAYMENTS):
        return
    query = update.callback_query
    await query.answer()
    order_id = query.data.split(":", 1)[1]

    def reject(db: dict) -> tuple[dict | None, str | None]:
        order = find_vip_order(db, order_id)
        if not order or order.get("status") != "pending":
            return None, "سفارش قبلاً پردازش شده، در حال تأیید است یا وجود ندارد."
        release_discount(db, order)
        order.update(
            {
                "status": "rejected",
                "rejected_at": utc_iso(),
                "rejected_by": int(query.from_user.id),
                "user_notified_at": None,
                "user_notification_attempts": 0,
            }
        )
        audit(db, query.from_user.id, "reject_vip", order_id)
        return dict(order), None

    rejected, error = with_db(reject)
    if not rejected:
        await mark_callback_message(query, f"\n\n⚠️ <b>{esc(error or 'رد سفارش انجام نشد.')}</b>")
        return
    notified = await _notify_order_user(context.bot, rejected)
    with_db(lambda db: _mark_order_user_notification(db, order_id, notified))
    suffix = "\n\n❌ <b>رد شد</b>"
    if not notified:
        suffix += "\n⚠️ پیام کاربر در صف تلاش مجدد قرار گرفت."
    await mark_callback_message(query, suffix)



# ───────────────────────────── Risk calculator ────────────────────────────────
async def u_calc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    rows = with_webapp([[InlineKeyboardButton(symbol, callback_data=f"calc:{symbol}")] for symbol in SYMBOLS] + back("home"))
    await edit(query, "🧮 <b>ماشین‌حساب مدیریت ریسک</b>\nنماد را انتخاب کنید:", rows)
    return CALC_SYMBOL


async def calc_symbol(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    context.user_data["calc"] = {"symbol": query.data.split(":", 1)[1]}
    await edit(query, "💰 موجودی حساب به دلار را وارد کنید؛ مثال: <code>1000</code>", back("u_calc"))
    return CALC_BALANCE


async def calc_balance(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        context.user_data["calc"]["balance"] = parse_finite_float(update.message.text, positive=True, maximum=1_000_000_000)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}\nعدد معتبر وارد کنید:")
        return CALC_BALANCE
    rows = [
        [
            InlineKeyboardButton("۰.۵٪", callback_data="risk:0.5"),
            InlineKeyboardButton("۱٪", callback_data="risk:1"),
            InlineKeyboardButton("۲٪", callback_data="risk:2"),
            InlineKeyboardButton("۳٪", callback_data="risk:3"),
        ],
        [InlineKeyboardButton("✏️ ورود دستی", callback_data="risk:manual")],
    ]
    await reply(update, "📉 درصد ریسک را انتخاب کنید:", rows)
    return CALC_RISK


async def calc_risk_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    value = query.data.split(":", 1)[1]
    if value == "manual":
        await edit(query, "📉 درصد ریسک را وارد کنید؛ حداکثر ۲۰:", back("u_calc"))
        return CALC_RISK
    context.user_data["calc"]["risk"] = float(value)
    await edit(query, "📍 قیمت ورود را وارد کنید:", back("u_calc"))
    return CALC_ENTRY


async def calc_risk_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        context.user_data["calc"]["risk"] = parse_finite_float(update.message.text, positive=True, maximum=20)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CALC_RISK
    await reply(update, "📍 قیمت ورود را وارد کنید:")
    return CALC_ENTRY


async def calc_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        context.user_data["calc"]["entry"] = parse_finite_float(update.message.text, positive=True, maximum=1_000_000_000_000_000)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CALC_ENTRY
    await reply(update, "🛑 قیمت حد ضرر را وارد کنید:")
    return CALC_SL


async def calc_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not rate_limit_allow(update.effective_user.id, "risk_calculation", 2):
        await reply(update, "⏳ لطفاً دو ثانیه صبر کنید و دوباره ارسال کنید.")
        return CALC_SL
    try:
        stop = parse_finite_float(update.message.text, positive=True, maximum=1_000_000_000_000_000)
        data = context.user_data["calc"]
        result = calculate_position_size(
            symbol=data["symbol"],
            balance_usd=data["balance"],
            risk_percent=data["risk"],
            entry_price=data["entry"],
            stop_price=stop,
            current_price=data["entry"],
        )
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}", [[InlineKeyboardButton("🔁 شروع دوباره", callback_data="u_calc")]])
        return ConversationHandler.END
    except Exception:
        logger.exception("Risk calculator failed")
        await reply(update, "❌ محاسبه انجام نشد. دوباره تلاش کنید.", [[InlineKeyboardButton("🔁 شروع دوباره", callback_data="u_calc")]])
        return ConversationHandler.END

    with_db(lambda db: record_event(db, update.effective_user.id, "risk_calculator"))
    text = (
        "📊 <b>نتیجه مدیریت ریسک</b>\n\n"
        f"📌 نماد: <b>{esc(result['symbol'])}</b>\n"
        f"💰 موجودی: <b>${data['balance']:,.2f}</b>\n"
        f"📉 مبلغ ریسک: <b>${result['risk_amount']:,.2f}</b>\n"
        f"📏 فاصله ورود تا حد ضرر: <b>{result['distance']:,.6f}</b>\n"
        f"📦 حجم پیشنهادی: <b>{result['lot']:.3f} Lot</b>"
    )
    if result["below_minimum"]:
        text += f"\n⚠️ حجم محاسبه‌شده از حداقل {result['min_lot']} لات کمتر است."
    if result.get("note"):
        text += f"\n\nℹ️ {esc(result['note'])}"
    text += "\n\n<i>این ابزار آموزشی است؛ مشخصات قرارداد بروکر خود را بررسی کنید.</i>"
    await reply(
        update,
        text,
        [[InlineKeyboardButton("🔁 محاسبه دوباره", callback_data="u_calc"), InlineKeyboardButton("🏠 خانه", callback_data="home")]],
    )
    return ConversationHandler.END


# ─────────────────────────────── Market prices ─────────────────────────────────
async def u_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("🇮🇷 دلار، تتر و طلای ایران", callback_data="iran_prices")],
        [InlineKeyboardButton("🪙 قیمت ارزهای دیجیتال", callback_data="crypto_menu")],
        [InlineKeyboardButton("📈 قیمت سهام", callback_data="stock_menu"), InlineKeyboardButton("🛢 قیمت نفت و انرژی", callback_data="price_energy")],
        [InlineKeyboardButton("🔔 هشدار قیمت شخصی", callback_data="price_alerts"), InlineKeyboardButton("🪙 تبدیل تتر به تومان", callback_data="usdt_convert")],
        [InlineKeyboardButton("🥇 GOLD", callback_data="price:XAUUSD"), InlineKeyboardButton("EUR/USD", callback_data="price:EURUSD")],
        [InlineKeyboardButton("GBP/USD", callback_data="price:GBPUSD"), InlineKeyboardButton("USD/JPY", callback_data="price:USDJPY")],
        back("home")[0],
    ]
    await edit(query, "💹 بازار موردنظر را انتخاب کنید:", with_webapp(rows))


async def price_fetch(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    symbol = query.data.split(":", 1)[1]
    if not rate_limit_allow(query.from_user.id, f"price:{symbol}", 3):
        await query.answer("لطفاً چند ثانیه صبر کنید.", show_alert=False)
        return
    await query.answer("در حال دریافت…")
    try:
        price = await fetch_price(symbol)
        decimals = 2 if symbol == "XAUUSD" else 5 if symbol != "USDJPY" else 3
        text = f"💹 <b>{esc(symbol)}</b>: <code>{price:,.{decimals}f}</code>"
    except ValueError as exc:
        text = f"❌ {esc(exc)}"
    except Exception:
        logger.exception("Price fetch failed for %s", symbol)
        text = "❌ دریافت قیمت ممکن نشد. کمی بعد دوباره تلاش کنید."
    await edit(
        query,
        text,
        [
            [
                InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"price:{symbol}"),
                InlineKeyboardButton("🔙 بازگشت", callback_data="u_price"),
            ]
        ],
    )


def _format_crypto_price(value: float | None) -> str:
    if value is None:
        return "—"
    if value >= 1_000:
        return f"${value:,.2f}"
    if value >= 1:
        return f"${value:,.4f}"
    if value >= 0.01:
        return f"${value:,.6f}"
    return f"${value:,.10f}".rstrip("0").rstrip(".")


def _format_compact_usd(value: float | None) -> str:
    if value is None:
        return "—"
    for suffix, divisor in (("T", 1_000_000_000_000), ("B", 1_000_000_000), ("M", 1_000_000), ("K", 1_000)):
        if abs(value) >= divisor:
            return f"${value / divisor:,.2f}{suffix}"
    return f"${value:,.2f}"


def _crypto_quote_text(quote: CryptoQuote) -> str:
    change = quote.change_24h
    if change is None:
        change_text = "—"
    else:
        icon = "🟢" if change >= 0 else "🔴"
        change_text = f"{icon} <b>{change:+.2f}%</b>"
    rank = f"#{quote.market_cap_rank}" if quote.market_cap_rank else "—"
    return "\n".join(
        [
            f"🪙 <b>{esc(quote.name)} ({esc(quote.symbol)})</b>",
            "",
            f"💵 قیمت: <code>{esc(_format_crypto_price(quote.price_usd))}</code>",
            f"📊 تغییر ۲۴ ساعت: {change_text}",
            f"⬆️ سقف ۲۴ ساعت: <code>{esc(_format_crypto_price(quote.high_24h))}</code>",
            f"⬇️ کف ۲۴ ساعت: <code>{esc(_format_crypto_price(quote.low_24h))}</code>",
            f"💧 حجم ۲۴ ساعت: <code>{esc(_format_compact_usd(quote.volume_24h))}</code>",
            f"🏦 ارزش بازار: <code>{esc(_format_compact_usd(quote.market_cap))}</code>",
            f"🏅 رتبه بازار: <b>{esc(rank)}</b>",
            "",
            f"🕒 به‌روزرسانی: <b>{esc(display_dt(quote.updated_at.isoformat()))}</b>",
            f"📡 منبع: <code>{esc(quote.source)}</code>",
            "<i>قیمت‌ها صرفاً اطلاع‌رسانی هستند و ممکن است با صرافی شما اختلاف جزئی داشته باشند.</i>",
        ]
    )


def _crypto_quote_rows(coin_id: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"crypto_refresh:{coin_id}"),
            InlineKeyboardButton("🔍 جستجوی ارز", callback_data="crypto_search"),
        ],
        [InlineKeyboardButton("🪙 ارزهای دیجیتال", callback_data="crypto_menu"), InlineKeyboardButton("🔙 بازار", callback_data="u_price")],
    ]


async def crypto_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    popular = popular_crypto_assets()
    rows = [
        [
            InlineKeyboardButton(f"{popular[index].symbol}", callback_data=f"crypto_coin:{popular[index].coin_id}"),
            InlineKeyboardButton(f"{popular[index + 1].symbol}", callback_data=f"crypto_coin:{popular[index + 1].coin_id}"),
        ]
        for index in range(0, min(len(popular), 8), 2)
    ]
    rows.insert(0, [InlineKeyboardButton("🔍 جستجوی نام یا نماد ارز", callback_data="crypto_search")])
    rows.append([InlineKeyboardButton("🔙 بازگشت به قیمت بازار", callback_data="u_price")])
    await edit(
        query,
        "🪙 <b>قیمت ارزهای دیجیتال</b>\n\nنام یا نماد ارز را جستجو کنید؛ مثال: <code>Bitcoin</code>، <code>BTC</code> یا <code>بیت کوین</code>.",
        rows,
    )


async def crypto_search_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "🔍 <b>جستجوی ارز دیجیتال</b>\n\nنام یا نماد ارز را ارسال کنید؛ مثال: <code>ETH</code>، <code>Solana</code> یا <code>اتریوم</code>.",
        [[InlineKeyboardButton("🔙 بازگشت", callback_data="crypto_menu")]],
    )
    return CRYPTO_SEARCH_INPUT


async def crypto_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    if not rate_limit_allow(user_id, "crypto_search", 2):
        await reply(update, "⏳ لطفاً چند ثانیه صبر کنید و دوباره جستجو کنید.", back("crypto_menu"))
        return CRYPTO_SEARCH_INPUT
    query_text = update.effective_message.text or ""
    try:
        results = await search_crypto(query_text, limit=8)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", [[InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="crypto_search")]])
        return CRYPTO_SEARCH_INPUT
    except Exception:
        logger.exception("Crypto search failed for %r", query_text)
        await reply(update, "❌ سرویس جستجوی ارز دیجیتال موقتاً در دسترس نیست.", back("crypto_menu"))
        return ConversationHandler.END

    if not results:
        await reply(
            update,
            "🔎 نتیجه‌ای پیدا نشد. نماد انگلیسی ارز را امتحان کنید؛ مانند <code>BTC</code> یا <code>LINK</code>.",
            [[InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="crypto_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="crypto_menu")]],
        )
        return CRYPTO_SEARCH_INPUT

    rows = []
    for item in results:
        rank = f" #{item.market_cap_rank}" if item.market_cap_rank else ""
        label = f"{item.name} ({item.symbol}){rank}"
        rows.append([InlineKeyboardButton(label[:60], callback_data=f"crypto_pick:{item.coin_id}")])
    rows.append([InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="crypto_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="crypto_menu")])
    await reply(update, f"🔍 نتایج جستجو برای <b>{esc(query_text.strip())}</b>:", rows)
    return CRYPTO_SEARCH_INPUT


async def _show_crypto_quote(query, coin_id: str, *, force: bool = False) -> None:
    if not rate_limit_allow(query.from_user.id, f"crypto_quote:{coin_id}", 2):
        await query.answer("لطفاً چند ثانیه صبر کنید.", show_alert=False)
        return
    await query.answer("در حال دریافت قیمت…")
    try:
        quote = await fetch_crypto_quote(coin_id, force=force)
        text = _crypto_quote_text(quote)
        rows = _crypto_quote_rows(quote.coin_id)
    except ValueError as exc:
        text = f"❌ {esc(exc)}"
        rows = [[InlineKeyboardButton("🔍 جستجوی دوباره", callback_data="crypto_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="crypto_menu")]]
    except Exception:
        logger.exception("Crypto quote failed for %s", coin_id)
        text = "❌ دریافت قیمت این ارز ممکن نشد. کمی بعد دوباره تلاش کنید."
        rows = [[InlineKeyboardButton("🔄 تلاش دوباره", callback_data=f"crypto_refresh:{coin_id}"), InlineKeyboardButton("🔙 بازگشت", callback_data="crypto_menu")]]
    await edit(query, text, rows)


async def crypto_search_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    coin_id = query.data.split(":", 1)[1]
    await _show_crypto_quote(query, coin_id)
    return ConversationHandler.END


async def crypto_coin_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    coin_id = query.data.split(":", 1)[1]
    await _show_crypto_quote(query, coin_id, force=query.data.startswith("crypto_refresh:"))


def _stock_quote_text(quote: StockQuote) -> str:
    change = quote.change_percent
    if change is None:
        change_text = "—"
    else:
        icon = "🟢" if change >= 0 else "🔴"
        change_text = f"{icon} <b>{change:+.2f}%</b>"
    volume = f"{quote.volume:,}" if quote.volume is not None else "—"
    return "\n".join(
        [
            f"📈 <b>{esc(quote.symbol)}</b>",
            "",
            f"💵 قیمت: <code>${quote.price:,.4f}</code>" if quote.price is not None else "💵 قیمت: —",
            f"📊 تغییر: {change_text}",
            f"🔓 بازشدن: <code>${quote.open:,.4f}</code>" if quote.open is not None else "🔓 بازشدن: —",
            f"⬆️ سقف: <code>${quote.high:,.4f}</code>" if quote.high is not None else "⬆️ سقف: —",
            f"⬇️ کف: <code>${quote.low:,.4f}</code>" if quote.low is not None else "⬇️ کف: —",
            f"⏮ بسته‌شدن قبلی: <code>${quote.previous_close:,.4f}</code>" if quote.previous_close is not None else "⏮ بسته‌شدن قبلی: —",
            f"📦 حجم: <code>{volume}</code>",
            f"📅 آخرین روز معاملاتی: <b>{esc(quote.latest_trading_day or '—')}</b>",
            "",
            f"📡 منبع: <code>{esc(quote.source)}</code>",
            "<i>ممکن است داده پلن رایگان با تأخیر نمایش داده شود.</i>",
        ]
    )


def _stock_quote_rows(symbol: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"stock_refresh:{symbol}"),
            InlineKeyboardButton("🔍 جستجوی سهام", callback_data="stock_search"),
        ],
        [InlineKeyboardButton("📈 سهام محبوب", callback_data="stock_menu"), InlineKeyboardButton("🔙 بازار", callback_data="u_price")],
    ]


async def stock_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    popular = popular_stocks()
    rows: list[list[InlineKeyboardButton]] = [[InlineKeyboardButton("🔍 جستجوی شرکت یا نماد", callback_data="stock_search")]]
    for index in range(0, len(popular), 2):
        pair = popular[index : index + 2]
        rows.append([InlineKeyboardButton(symbol, callback_data=f"stock_quote:{symbol}") for symbol, _ in pair])
    rows.append([InlineKeyboardButton("🔙 بازگشت به قیمت بازار", callback_data="u_price")])
    await edit(
        query,
        "📈 <b>قیمت سهام جهانی</b>\n\nنماد یا نام شرکت را جستجو کنید؛ مثال: <code>AAPL</code>، <code>Microsoft</code> یا <code>NVIDIA</code>.",
        rows,
    )


async def stock_search_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "🔍 <b>جستجوی سهام</b>\n\nنام شرکت یا نماد بورسی را ارسال کنید.",
        [[InlineKeyboardButton("🔙 بازگشت", callback_data="stock_menu")]],
    )
    return STOCK_SEARCH_INPUT


async def stock_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    if not rate_limit_allow(user_id, "stock_search", 5):
        await reply(update, "⏳ لطفاً چند ثانیه صبر کنید.", back("stock_menu"))
        return STOCK_SEARCH_INPUT
    term = update.effective_message.text or ""
    try:
        results = await search_stocks(term, limit=8)
    except (ValueError, RuntimeError) as exc:
        await reply(update, f"❌ {esc(exc)}", [[InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="stock_search")]])
        return STOCK_SEARCH_INPUT
    except Exception:
        logger.exception("Stock search failed for %r", term)
        await reply(update, "❌ دریافت نتیجه جستجوی سهام ممکن نشد.", back("stock_menu"))
        return ConversationHandler.END
    if not results:
        await reply(
            update,
            "🔎 نتیجه‌ای پیدا نشد. نماد انگلیسی شرکت را امتحان کنید.",
            [[InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="stock_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="stock_menu")]],
        )
        return STOCK_SEARCH_INPUT
    rows = []
    for item in results:
        suffix = f" | {item.region}" if item.region else ""
        rows.append([InlineKeyboardButton(f"{item.symbol} — {item.name}{suffix}"[:62], callback_data=f"stock_pick:{item.symbol}")])
    rows.append([InlineKeyboardButton("🔁 جستجوی دوباره", callback_data="stock_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="stock_menu")])
    await reply(update, f"🔍 نتایج برای <b>{esc(term.strip())}</b>:", rows)
    return STOCK_SEARCH_INPUT


async def _show_stock_quote(query, symbol: str, *, force: bool = False) -> None:
    if not rate_limit_allow(query.from_user.id, f"stock_quote:{symbol}", 5):
        await query.answer("لطفاً چند ثانیه صبر کنید.", show_alert=False)
        return
    await query.answer("در حال دریافت قیمت…")
    try:
        quote = await fetch_stock_quote(symbol, force=force)
        text = _stock_quote_text(quote)
        rows = _stock_quote_rows(quote.symbol)
    except (ValueError, RuntimeError) as exc:
        text = f"❌ {esc(exc)}"
        rows = [[InlineKeyboardButton("🔍 جستجوی دوباره", callback_data="stock_search"), InlineKeyboardButton("🔙 بازگشت", callback_data="stock_menu")]]
    except Exception:
        logger.exception("Stock quote failed for %s", symbol)
        text = "❌ دریافت قیمت این سهم ممکن نشد."
        rows = [[InlineKeyboardButton("🔄 تلاش دوباره", callback_data=f"stock_refresh:{symbol}"), InlineKeyboardButton("🔙 بازگشت", callback_data="stock_menu")]]
    await edit(query, text, rows)


async def stock_search_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    symbol = query.data.split(":", 1)[1]
    await _show_stock_quote(query, symbol)
    return ConversationHandler.END


async def stock_quote_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    symbol = query.data.split(":", 1)[1]
    await _show_stock_quote(query, symbol, force=query.data.startswith("stock_refresh:"))


def _format_iran_quote(icon: str, quote: IranMarketQuote) -> str:
    change = ""
    if quote.change_percent is not None:
        arrow = "🟢" if quote.change_percent >= 0 else "🔴"
        change = f"  {arrow} <b>{quote.change_percent:+.2f}%</b>"
    estimate = " <i>(برآوردی)</i>" if quote.estimated else ""
    return f"{icon} <b>{esc(quote.title)}</b>: <code>{quote.price:,.0f}</code> {esc(quote.unit)}{change}{estimate}"


async def iran_prices(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not rate_limit_allow(query.from_user.id, "iran_prices", 4):
        await query.answer("لطفاً چند ثانیه صبر کنید.", show_alert=False)
        return
    await query.answer("در حال دریافت قیمت‌های ایران…")
    force = str(query.data or "") == "iran_prices_refresh"
    try:
        snapshot = await fetch_iran_market_snapshot(force=force)
        updated = display_dt(snapshot.fetched_at)
        lines = [
            "🇮🇷 <b>قیمت بازار ایران</b>",
            "",
            _format_iran_quote("💵", snapshot.dollar),
            _format_iran_quote("🪙", snapshot.tether),
            _format_iran_quote("🥇", snapshot.gold18),
            "",
            f"🕒 آخرین به‌روزرسانی: <b>{esc(updated)}</b>",
            f"📡 منبع: <code>{esc(' | '.join(snapshot.sources))}</code>",
        ]
        if snapshot.stale:
            lines.append("⚠️ سرویس زنده موقتاً قطع است؛ آخرین قیمت ذخیره‌شده نمایش داده می‌شود.")
        if snapshot.dollar.estimated or snapshot.gold18.estimated:
            lines.append("ℹ️ موارد برآوردی از قیمت زنده تتر ایران و انس جهانی محاسبه شده‌اند.")
        lines.append("<i>قیمت‌ها صرفاً اطلاع‌رسانی هستند و ممکن است با بازار لحظه‌ای اختلاف داشته باشند.</i>")
        text = "\n".join(lines)
    except Exception:
        logger.exception("Iran market prices failed")
        text = "❌ دریافت قیمت دلار، تتر و طلای ایران ممکن نشد. کمی بعد دوباره تلاش کنید."
    await edit(
        query,
        text,
        [[
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data="iran_prices_refresh"),
            InlineKeyboardButton("🔙 بازگشت", callback_data="u_price"),
        ]],
    )



async def _market_snapshot_for_display(*, force: bool = False) -> dict[str, Any]:
    previous = with_db(lambda db: latest_snapshot(db))
    try:
        snapshot = await build_market_snapshot(force=force)
        if isinstance(previous, dict) and previous:
            stale_sources: list[str] = []
            for key in ("calendar", "news", "quotes", "fred", "world_bank", "energy", "filings"):
                current = snapshot.get(key)
                old_value = previous.get(key)
                if not current and old_value:
                    snapshot[key] = old_value
                    stale_sources.append(key)
            if stale_sources:
                snapshot["stale_sources"] = stale_sources
                snapshot["outlooks"] = build_outlooks(snapshot)
        with_db(lambda db: save_snapshot(db, snapshot))
        return snapshot
    except Exception:
        logger.exception("Market intelligence collection failed")
        return previous


def _calendar_user_rows(period: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("امروز", callback_data="u_calendar:today"),
            InlineKeyboardButton("فردا", callback_data="u_calendar:tomorrow"),
            InlineKeyboardButton("۷ روز", callback_data="u_calendar:week"),
        ],
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"u_calendar_refresh:{period}"),
            InlineKeyboardButton("🏠 منوی اصلی", callback_data="home"),
        ],
    ]


async def user_economic_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    data = str(query.data or "")
    period = data.split(":", 1)[1] if ":" in data else "today"
    if period not in {"today", "tomorrow", "week"}:
        period = "today"
    force = data.startswith("u_calendar_refresh:")
    if not rate_limit_allow(query.from_user.id, "economic_calendar", 5):
        await query.answer("لطفاً چند ثانیه صبر کنید.")
        return
    await query.answer("در حال دریافت تقویم…")
    snapshot = await _market_snapshot_for_display(force=force)
    events = snapshot.get("calendar", []) if isinstance(snapshot, dict) else []
    if not isinstance(events, list) or not events:
        await edit(
            query,
            "⚠️ تقویم اقتصادی موقتاً در دسترس نیست. آخرین داده معتبر پس از برقراری اتصال نمایش داده می‌شود.",
            _calendar_user_rows(period),
        )
        return
    await edit(query, render_public_calendar(events, period=period), _calendar_user_rows(period))


def _calendar_admin_rows(context: ContextTypes.DEFAULT_TYPE) -> list[list[InlineKeyboardButton]]:
    events = context.user_data.get("mi_calendar_events", [])
    selected = set(context.user_data.get("mi_calendar_selected", set()))
    period = str(context.user_data.get("mi_calendar_period") or "today")
    include_analysis = bool(context.user_data.get("mi_calendar_analysis", False))
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("امروز", callback_data="mi_calendar_period:today"),
            InlineKeyboardButton("فردا", callback_data="mi_calendar_period:tomorrow"),
            InlineKeyboardButton("۷ روز", callback_data="mi_calendar_period:week"),
        ]
    ]
    for index, event in enumerate(events[:18]):
        mark = "☑️" if index in selected else "⬜️"
        title = str(event.get("title_fa") or event.get("title") or "خبر")[:28]
        currency = str(event.get("currency") or "")
        rows.append(
            [
                InlineKeyboardButton(f"{mark} {currency} | {title}", callback_data=f"mi_calendar_toggle:{index}"),
                InlineKeyboardButton("جزئیات", callback_data=f"mi_calendar_detail:{index}"),
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    f"تحلیل در پیام: {'روشن' if include_analysis else 'خاموش'}",
                    callback_data="mi_calendar_analysis_toggle",
                ),
                InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"mi_admin_calendar_refresh:{period}"),
            ],
            [
                InlineKeyboardButton("📢 ارسال عمومی", callback_data="mi_calendar_send:public"),
                InlineKeyboardButton("🔒 ارسال VIP", callback_data="mi_calendar_send:private"),
            ],
            [InlineKeyboardButton("📣 ارسال هر دو", callback_data="mi_calendar_send:both")],
            [InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")],
        ]
    )
    return rows


def _calendar_admin_text(context: ContextTypes.DEFAULT_TYPE) -> str:
    events = context.user_data.get("mi_calendar_events", [])
    selected = set(context.user_data.get("mi_calendar_selected", set()))
    period = str(context.user_data.get("mi_calendar_period") or "today")
    labels = {"today": "امروز", "tomorrow": "فردا", "week": "هفت روز آینده"}
    lines = [
        f"🗓 <b>تقویم اقتصادی {labels.get(period, 'امروز')}</b>",
        "",
        f"خبرهای مهم/متوسط: <b>{len(events)}</b>",
        f"انتخاب‌شده برای انتشار: <b>{len(selected)}</b>",
        "",
        "روی هر خبر تیک بزنید؛ جزئیات، Forecast/Previous/Actual و تحلیل اثر فقط در این پنل دیده می‌شود.",
    ]
    return "\n".join(lines)


async def market_admin_calendar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    data = str(query.data or "")
    force = data.startswith("mi_admin_calendar_refresh:")
    period = data.split(":", 1)[1] if ":" in data else str(context.user_data.get("mi_calendar_period") or "today")
    if period not in {"today", "tomorrow", "week"}:
        period = "today"
    await query.answer("در حال دریافت تقویم…")
    snapshot = await _market_snapshot_for_display(force=force)
    raw_events = snapshot.get("calendar", []) if isinstance(snapshot, dict) else []
    events = filter_economic_events(raw_events if isinstance(raw_events, list) else [], period=period, min_impact="medium")
    context.user_data["mi_calendar_events"] = events[:30]
    context.user_data["mi_calendar_selected"] = set()
    context.user_data["mi_calendar_period"] = period
    context.user_data.setdefault("mi_calendar_analysis", False)
    await edit(query, _calendar_admin_text(context), _calendar_admin_rows(context))


async def market_admin_calendar_period(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await market_admin_calendar(update, context)


async def market_admin_calendar_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    index = int(str(query.data).split(":", 1)[1])
    events = context.user_data.get("mi_calendar_events", [])
    if not isinstance(events, list) or not (0 <= index < len(events)):
        await query.answer("فهرست منقضی شده؛ دوباره بروزرسانی کنید.", show_alert=True)
        return
    selected = set(context.user_data.get("mi_calendar_selected", set()))
    if index in selected:
        selected.remove(index)
    else:
        selected.add(index)
    context.user_data["mi_calendar_selected"] = selected
    await query.answer("انتخاب شد")
    await edit(query, _calendar_admin_text(context), _calendar_admin_rows(context))


async def market_admin_calendar_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    index = int(str(query.data).split(":", 1)[1])
    events = context.user_data.get("mi_calendar_events", [])
    if not isinstance(events, list) or not (0 <= index < len(events)):
        await query.answer("فهرست منقضی شده است.", show_alert=True)
        return
    await query.answer()
    await edit(
        query,
        render_admin_calendar_event(events[index]),
        [[InlineKeyboardButton("🔙 فهرست تقویم", callback_data=f"mi_calendar_back:{context.user_data.get('mi_calendar_period', 'today')}")]],
    )


async def market_admin_calendar_analysis_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    context.user_data["mi_calendar_analysis"] = not bool(context.user_data.get("mi_calendar_analysis", False))
    await query.answer("تنظیم شد")
    await edit(query, _calendar_admin_text(context), _calendar_admin_rows(context))


async def market_admin_calendar_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    destination = str(query.data).split(":", 1)[1]
    events = context.user_data.get("mi_calendar_events", [])
    selected = sorted(set(context.user_data.get("mi_calendar_selected", set())))
    if not isinstance(events, list) or not selected:
        await query.answer("حداقل یک خبر را انتخاب کنید.", show_alert=True)
        return
    text = render_selected_calendar_events(
        events,
        selected,
        include_analysis=bool(context.user_data.get("mi_calendar_analysis", False)),
    )
    await query.answer("در حال انتشار…")
    message_ids: list[int] = []
    errors: list[str] = []
    for channel_id in _market_explicit_channels(destination):
        try:
            for chunk in chunk_text(text, 3900):
                message = await context.bot.send_message(
                    chat_id=channel_id,
                    text=chunk,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                message_ids.append(int(message.message_id))
        except TelegramError as exc:
            errors.append(f"{channel_id}:{exc.__class__.__name__}")
    def _record(db: dict[str, Any]) -> None:
        root = ensure_market_intelligence(db)
        rows = root.setdefault("calendar_publications", [])
        rows.append(
            {
                "created_at": datetime.now(UTC).isoformat(),
                "created_by": str(query.from_user.id),
                "destination": destination,
                "event_ids": [str(events[i].get("id") or "") for i in selected if 0 <= i < len(events)],
                "include_analysis": bool(context.user_data.get("mi_calendar_analysis", False)),
                "message_ids": message_ids,
                "errors": errors,
            }
        )
        root["calendar_publications"] = rows[-300:]
        audit(db, query.from_user.id, "economic_calendar_publish", f"{destination}:{len(selected)}")
    with_db(_record)
    if message_ids:
        context.user_data["mi_calendar_selected"] = set()
        warning = f"\n⚠️ خطای بخشی: <code>{esc(', '.join(errors))}</code>" if errors else ""
        await edit(query, f"✅ {len(selected)} خبر تقویم منتشر شد.{warning}", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
    else:
        await edit(query, f"❌ انتشار انجام نشد: <code>{esc(', '.join(errors) or 'کانال تنظیم نشده')}</code>", _calendar_admin_rows(context))


def _market_user_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [InlineKeyboardButton("🛢 قیمت نفت و انرژی", callback_data="price_energy"), InlineKeyboardButton("📈 قیمت سهام", callback_data="stock_menu")],
        [InlineKeyboardButton("🔄 بروزرسانی", callback_data="mi_refresh"), InlineKeyboardButton("🔙 خانه", callback_data="home")],
    ]


async def u_market_intel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    # Legacy entry point: keep old buttons alive but route users to the new,
    # public-safe economic calendar instead of exposing provider news details.
    query = update.callback_query
    if not rate_limit_allow(query.from_user.id, "economic_calendar", 5):
        await query.answer("لطفاً چند ثانیه صبر کنید.")
        return
    await query.answer("در حال دریافت خبرهای مهم امروز…")
    snapshot = await _market_snapshot_for_display(force=str(query.data or "") == "mi_refresh")
    events = snapshot.get("calendar", []) if isinstance(snapshot, dict) else []
    if not isinstance(events, list) or not events:
        await edit(query, "⚠️ تقویم اقتصادی موقتاً در دسترس نیست.", _calendar_user_rows("today"))
        return
    await edit(query, render_public_calendar(events, period="today"), _calendar_user_rows("today"))


async def market_energy_price(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not rate_limit_allow(query.from_user.id, "market_energy", 8):
        await query.answer("لطفاً چند ثانیه صبر کنید.", show_alert=False)
        return
    await query.answer("در حال دریافت قیمت نفت…")
    snapshot = await _market_snapshot_for_display(force=False)
    text = render_energy(snapshot) if snapshot else "⚠️ داده نفت و انرژی در دسترس نیست."
    await edit(
        query,
        text,
        [[InlineKeyboardButton("🔄 بروزرسانی", callback_data="price_energy"), InlineKeyboardButton("🔙 قیمت بازار", callback_data="u_price")]],
    )


async def market_intel_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer("در حال آماده‌سازی…")
    key = query.data.split(":", 1)[1]
    snapshot = await _market_snapshot_for_display(force=False)
    renderers = {
        "gold": lambda value: render_outlook(value, "gold"),
        "eurusd": lambda value: render_outlook(value, "eurusd"),
        "news": render_news,
        "economy": render_economy,
        "energy": render_energy,
        "filings": render_filings,
    }
    renderer = renderers.get(key)
    text = renderer(snapshot) if renderer and snapshot else "⚠️ داده این بخش در دسترس نیست."
    await edit(
        query,
        text,
        [[InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"mi_view:{key}"), InlineKeyboardButton("🔙 مرکز ادمین", callback_data="a_market_intel")]],
    )


async def market_latest_brief(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer("گزارش‌های کامل پس از تأیید ادمین در کانال منتشر می‌شوند.", show_alert=True)


def _market_admin_panel_text(root: dict[str, Any]) -> str:
    settings = root.get("settings", {}) if isinstance(root.get("settings"), dict) else {}
    latest_pending = None
    for row in reversed(root.get("briefings", [])):
        if isinstance(row, dict) and row.get("status") == "pending":
            latest_pending = row
            break
    destination_labels = {"public": "کانال عمومی", "private": "کانال VIP", "both": "هر دو کانال"}
    states = api_states()
    ready_count = sum(1 for state in states if state.configured)
    lines = [
        "📰 <b>مرکز اخبار، اقتصاد و تحلیل بازار</b>",
        "",
        f"🤖 تولید خودکار صبحگاهی: {'✅ روشن' if settings.get('auto_generate', True) else '❌ خاموش'}",
        f"🕒 زمان تولید: <b>{esc(settings.get('morning_time') or '07:30')}</b> ({esc(SETTINGS.timezone)})",
        f"📣 مقصد انتشار پس از تأیید: <b>{destination_labels.get(str(settings.get('destination')), 'کانال عمومی')}</b>",
        f"🔌 منابع آماده: <b>{ready_count}/{len(states)}</b>",
        f"⏳ گزارش در انتظار تأیید: <b>{'#' + str(latest_pending.get('id')) if latest_pending else 'ندارد'}</b>",
        "",
        "گزارش صبحگاهی هیچ‌وقت بدون تأیید ادمین در کانال منتشر نمی‌شود.",
    ]
    return "\n".join(lines)


def _market_admin_rows(root: dict[str, Any]) -> list[list[InlineKeyboardButton]]:
    settings = root.get("settings", {}) if isinstance(root.get("settings"), dict) else {}
    latest_pending = next(
        (row for row in reversed(root.get("briefings", [])) if isinstance(row, dict) and row.get("status") == "pending"),
        None,
    )
    destination_labels = {"public": "عمومی", "private": "VIP", "both": "هر دو"}
    rows = [
        [
            InlineKeyboardButton("🗓 تقویم اقتصادی", callback_data="mi_admin_calendar"),
            InlineKeyboardButton("📰 خبرهای تحلیلی", callback_data="mi_admin_news"),
        ],
        [InlineKeyboardButton("🧠 ساخت گزارش صبحگاهی", callback_data="mi_admin_generate")],
        [
            InlineKeyboardButton("🥇 سناریوی طلا", callback_data="mi_admin_scenario:gold"),
            InlineKeyboardButton("💶 سناریوی EUR/USD", callback_data="mi_admin_scenario:eurusd"),
        ],
        [
            InlineKeyboardButton("🌍 جزئیات اقتصاد", callback_data="mi_view:economy"),
            InlineKeyboardButton("🏢 گزارش‌های SEC", callback_data="mi_view:filings"),
        ],
    ]
    if latest_pending:
        rows.append([InlineKeyboardButton(f"✅ بررسی گزارش #{latest_pending.get('id')}", callback_data=f"mi_admin_review:{latest_pending.get('id')}")])
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    f"صبحگاهی: {'روشن' if settings.get('auto_generate', True) else 'خاموش'}",
                    callback_data="mi_admin_toggle:auto_generate",
                ),
                InlineKeyboardButton(
                    f"مقصد: {destination_labels.get(str(settings.get('destination')), 'عمومی')}",
                    callback_data="mi_admin_destination",
                ),
            ],
            [
                InlineKeyboardButton("07:00", callback_data="mi_admin_time:0700"),
                InlineKeyboardButton("07:30", callback_data="mi_admin_time:0730"),
                InlineKeyboardButton("08:00", callback_data="mi_admin_time:0800"),
                InlineKeyboardButton("08:30", callback_data="mi_admin_time:0830"),
            ],
            [InlineKeyboardButton("🔌 وضعیت APIها", callback_data="mi_admin_apis")],
            [InlineKeyboardButton("🔙 پنل ادمین", callback_data="admin_home")],
        ]
    )
    return rows


async def a_market_intel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer()
    root = with_db(lambda db: dict(ensure_market_intelligence(db)))
    await edit(query, _market_admin_panel_text(root), _market_admin_rows(root))


def _market_explicit_channels(destination: str) -> list[int]:
    channels: list[int] = []
    if destination in {"public", "both"} and SETTINGS.public_channel_id:
        channels.append(int(SETTINGS.public_channel_id))
    if destination in {"private", "both"} and SETTINGS.private_channel_id:
        channels.append(int(SETTINGS.private_channel_id))
    return channels


async def _publish_market_text(bot, text: str, destination: str) -> tuple[list[int], list[str]]:
    message_ids: list[int] = []
    errors: list[str] = []
    for channel_id in _market_explicit_channels(destination):
        try:
            for part in chunk_text(text, 3900):
                message = await bot.send_message(
                    channel_id,
                    part,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                message_ids.append(int(message.message_id))
        except TelegramError as exc:
            errors.append(f"{channel_id}:{exc.__class__.__name__}")
    return message_ids, errors


def _market_news_selection_text(snapshot: dict[str, Any], selected: set[int]) -> str:
    news = snapshot.get("news", []) if isinstance(snapshot.get("news"), list) else []
    lines = ["📰 <b>انتخاب خبرهای مهم برای انتشار</b>", "", "روی شماره هر خبر بزنید تا تیک بخورد:", ""]
    if not news:
        lines.append("⚠️ خبری در Snapshot فعلی وجود ندارد.")
    for index, item in enumerate(news[:12]):
        icon = "✅" if index in selected else "▫️"
        lines.append(f"{icon} <b>{index + 1}.</b> {esc(str(item.get('title') or 'بدون عنوان')[:230])}")
    lines.extend(["", f"انتخاب‌شده: <b>{len(selected)}</b>"])
    return "\n".join(lines)


def _market_news_selection_rows(count: int, selected: set[int]) -> list[list[InlineKeyboardButton]]:
    buttons = [
        InlineKeyboardButton(f"{'✅' if index in selected else '▫️'} {index + 1}", callback_data=f"mi_news_toggle:{index}")
        for index in range(min(12, count))
    ]
    rows = [buttons[index : index + 4] for index in range(0, len(buttons), 4)]
    rows.extend(
        [
            [
                InlineKeyboardButton("📢 ارسال عمومی", callback_data="mi_news_send:public"),
                InlineKeyboardButton("🔒 ارسال VIP", callback_data="mi_news_send:private"),
            ],
            [InlineKeyboardButton("📡 ارسال هر دو", callback_data="mi_news_send:both")],
            [InlineKeyboardButton("🔄 دریافت خبر تازه", callback_data="mi_admin_news_refresh"), InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")],
        ]
    )
    return rows


async def market_admin_news(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    force = str(query.data or "") == "mi_admin_news_refresh"
    await query.answer("در حال دریافت خبرها…")
    snapshot = await _market_snapshot_for_display(force=force)
    context.user_data["mi_news_selected"] = set()
    context.user_data["mi_news_snapshot"] = snapshot or {}
    news = snapshot.get("news", []) if isinstance(snapshot, dict) and isinstance(snapshot.get("news"), list) else []
    await edit(query, _market_news_selection_text(snapshot or {}, set()), _market_news_selection_rows(len(news), set()))


async def market_admin_news_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    index = int(query.data.split(":", 1)[1])
    selected = context.user_data.setdefault("mi_news_selected", set())
    if not isinstance(selected, set):
        selected = set()
        context.user_data["mi_news_selected"] = selected
    if index in selected:
        selected.remove(index)
    else:
        selected.add(index)
    await query.answer("انتخاب بروزرسانی شد")
    snapshot = context.user_data.get("mi_news_snapshot")
    if not isinstance(snapshot, dict):
        snapshot = with_db(lambda db: latest_snapshot(db))
    news = snapshot.get("news", []) if isinstance(snapshot.get("news"), list) else []
    selected.intersection_update(range(len(news)))
    await edit(query, _market_news_selection_text(snapshot, selected), _market_news_selection_rows(len(news), selected))


async def market_admin_news_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    destination = query.data.split(":", 1)[1]
    selected = context.user_data.get("mi_news_selected", set())
    if not isinstance(selected, set) or not selected:
        await query.answer("حداقل یک خبر را انتخاب کنید.", show_alert=True)
        return
    snapshot = context.user_data.get("mi_news_snapshot")
    if not isinstance(snapshot, dict):
        snapshot = with_db(lambda db: latest_snapshot(db))
    text = render_selected_news(snapshot, sorted(selected))
    await query.answer("در حال انتشار…")
    message_ids, errors = await _publish_market_text(context.bot, text, destination)
    with_db(
        lambda db: audit(
            db,
            query.from_user.id,
            "market_selected_news_publish",
            f"{destination}:{','.join(str(index) for index in sorted(selected))}:{len(message_ids)}",
        )
    )
    if message_ids:
        context.user_data["mi_news_selected"] = set()
        context.user_data.pop("mi_news_snapshot", None)
        warning = f"\n⚠️ خطای بخشی: <code>{esc(', '.join(errors))}</code>" if errors else ""
        await edit(query, f"✅ {len(selected)} خبر منتخب منتشر شد.{warning}", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
    else:
        await edit(query, f"❌ انتشار انجام نشد: <code>{esc(', '.join(errors) or 'کانال تنظیم نشده')}</code>", [[InlineKeyboardButton("🔙 انتخاب خبرها", callback_data="mi_admin_news")]])


def _market_scenario_rows(asset: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("📢 ارسال عمومی", callback_data=f"mi_scenario_send:{asset}:public"),
            InlineKeyboardButton("🔒 ارسال VIP", callback_data=f"mi_scenario_send:{asset}:private"),
        ],
        [InlineKeyboardButton("📡 ارسال هر دو", callback_data=f"mi_scenario_send:{asset}:both")],
        [InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"mi_admin_scenario:{asset}"), InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")],
    ]


async def market_admin_scenario(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    asset = query.data.split(":", 1)[1]
    if asset not in {"gold", "eurusd"}:
        await query.answer("سناریو نامعتبر است.", show_alert=True)
        return
    await query.answer("در حال ساخت سناریو…")
    snapshot = await _market_snapshot_for_display(force=False)
    text = render_outlook(snapshot, asset) if snapshot else "⚠️ داده کافی برای سناریو وجود ندارد."
    await edit(query, text, _market_scenario_rows(asset))


async def market_admin_scenario_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    _, asset, destination = query.data.split(":", 2)
    if asset not in {"gold", "eurusd"} or destination not in {"public", "private", "both"}:
        await query.answer("درخواست نامعتبر است.", show_alert=True)
        return
    snapshot = with_db(lambda db: latest_snapshot(db))
    if not snapshot:
        snapshot = await _market_snapshot_for_display(force=True)
    text = render_outlook(snapshot, asset) if snapshot else "⚠️ داده کافی برای سناریو وجود ندارد."
    await query.answer("در حال انتشار…")
    message_ids, errors = await _publish_market_text(context.bot, text, destination)
    with_db(lambda db: audit(db, query.from_user.id, "market_scenario_publish", f"{asset}:{destination}:{len(message_ids)}"))
    if message_ids:
        warning = f"\n⚠️ خطای بخشی: <code>{esc(', '.join(errors))}</code>" if errors else ""
        await edit(query, f"✅ سناریوی {'طلا' if asset == 'gold' else 'EUR/USD'} منتشر شد.{warning}", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
    else:
        await edit(query, f"❌ انتشار انجام نشد: <code>{esc(', '.join(errors) or 'کانال تنظیم نشده')}</code>", _market_scenario_rows(asset))


def _market_review_rows(briefing_id: int) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("✅ تأیید و انتشار", callback_data=f"mi_admin_approve:{briefing_id}"),
            InlineKeyboardButton("❌ رد گزارش", callback_data=f"mi_admin_reject:{briefing_id}"),
        ],
        [InlineKeyboardButton("🔄 تولید مجدد", callback_data=f"mi_admin_regenerate:{briefing_id}")],
        [InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")],
    ]


async def _create_market_briefing(*, created_by: str, force: bool) -> dict[str, Any]:
    snapshot = await build_market_snapshot(force=force)
    text = render_morning_brief(snapshot)
    return with_db(lambda db: create_briefing(db, snapshot, text, created_by=created_by))


async def market_admin_generate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer("در حال دریافت خبرها و داده‌ها…")
    try:
        row = await _create_market_briefing(created_by=str(query.from_user.id), force=True)
        with_db(lambda db: audit(db, query.from_user.id, "market_brief_generate", str(row.get("id"))))
        preview = chunk_text(str(row.get("text") or ""), 3000)[0]
        await edit(query, f"📝 <b>پیش‌نویس گزارش #{row.get('id')}</b>\n\n{preview}", _market_review_rows(int(row["id"])))
    except Exception as exc:
        logger.exception("Could not generate market briefing")
        await edit(query, f"❌ ساخت گزارش انجام نشد: <code>{esc(str(exc)[:300])}</code>", [[InlineKeyboardButton("🔙 بازگشت", callback_data="a_market_intel")]])


async def market_admin_review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer()
    briefing_id = int(query.data.split(":", 1)[1])
    row = with_db(lambda db: dict(get_briefing(db, briefing_id) or {}))
    if not row:
        await edit(query, "❌ گزارش موردنظر پیدا نشد.", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
        return
    status = esc(row.get("status") or "—")
    preview = chunk_text(str(row.get("text") or ""), 3000)[0]
    await edit(query, f"📝 <b>گزارش #{briefing_id}</b> — وضعیت: <b>{status}</b>\n\n{preview}", _market_review_rows(briefing_id))


def _market_destination_channels(settings: dict[str, Any]) -> list[int]:
    destination = str(settings.get("destination") or "public")
    channels: list[int] = []
    if destination in {"public", "both"}:
        channels.append(SETTINGS.public_channel_id)
    if destination in {"private", "both"}:
        channels.append(SETTINGS.private_channel_id)
    return [channel_id for channel_id in channels if channel_id]


async def market_admin_approve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer("در حال انتشار…")
    briefing_id = int(query.data.split(":", 1)[1])
    row, settings = with_db(
        lambda db: (
            dict(get_briefing(db, briefing_id) or {}),
            dict(ensure_market_intelligence(db).get("settings", {})),
        )
    )
    if not row:
        await edit(query, "❌ گزارش موردنظر پیدا نشد.", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
        return
    if row.get("status") == "published":
        await edit(query, "ℹ️ این گزارش قبلاً منتشر شده است.", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
        return
    message_ids: list[int] = []
    errors: list[str] = []
    for channel_id in _market_destination_channels(settings):
        try:
            for chunk in chunk_text(str(row.get("text") or ""), 3900):
                message = await context.bot.send_message(
                    chat_id=channel_id,
                    text=chunk,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                )
                message_ids.append(int(message.message_id))
        except TelegramError as exc:
            errors.append(f"{channel_id}:{exc.__class__.__name__}")
            logger.warning("Could not publish market briefing %s to %s", briefing_id, channel_id)
    status = "published" if message_ids else "failed"
    with_db(
        lambda db: (
            set_briefing_status(
                db,
                briefing_id,
                status,
                reviewer=query.from_user.id,
                message_ids=message_ids,
                error=",".join(errors),
            ),
            audit(db, query.from_user.id, "market_brief_publish", f"{briefing_id}:{status}"),
        )
    )
    if status == "published":
        warning = f"\n⚠️ خطای بخشی: <code>{esc(', '.join(errors))}</code>" if errors else ""
        await edit(query, f"✅ گزارش #{briefing_id} در کانال منتشر شد.{warning}", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])
    else:
        await edit(query, f"❌ انتشار کامل نشد. خطا: <code>{esc(', '.join(errors) or 'unknown')}</code>", _market_review_rows(briefing_id))


async def market_admin_reject(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer("رد شد")
    briefing_id = int(query.data.split(":", 1)[1])
    try:
        with_db(
            lambda db: (
                set_briefing_status(db, briefing_id, "rejected", reviewer=query.from_user.id),
                audit(db, query.from_user.id, "market_brief_reject", str(briefing_id)),
            )
        )
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await edit(query, f"❌ گزارش #{briefing_id} رد شد و در کانال منتشر نمی‌شود.", [[InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])


async def market_admin_regenerate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    old_id = int(query.data.split(":", 1)[1])
    await query.answer("در حال تولید مجدد…")
    try:
        row = await _create_market_briefing(created_by=str(query.from_user.id), force=True)
        with_db(
            lambda db: (
                set_briefing_status(db, old_id, "rejected", reviewer=query.from_user.id),
                audit(db, query.from_user.id, "market_brief_regenerate", f"{old_id}->{row.get('id')}"),
            )
        )
        preview = chunk_text(str(row.get("text") or ""), 3000)[0]
        await edit(
            query,
            f"🔄 <b>نسخه جدید گزارش #{row.get('id')}</b>\n\n{preview}",
            _market_review_rows(int(row["id"])),
        )
    except Exception as exc:
        logger.exception("Could not regenerate market briefing")
        await edit(query, f"❌ تولید مجدد ناموفق بود: <code>{esc(str(exc)[:300])}</code>", [[InlineKeyboardButton("🔙 بازگشت", callback_data="a_market_intel")]])


async def market_admin_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    key = query.data.split(":", 1)[1]
    if key != "auto_generate":
        await query.answer("گزینه نامعتبر است.", show_alert=True)
        return
    with_db(
        lambda db: update_market_intelligence_settings(
            db,
            auto_generate=not bool(ensure_market_intelligence(db).get("settings", {}).get("auto_generate", True)),
        )
    )
    await query.answer("تنظیم شد")
    root = with_db(lambda db: dict(ensure_market_intelligence(db)))
    await edit(query, _market_admin_panel_text(root), _market_admin_rows(root))


async def market_admin_destination(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    order = ["public", "private", "both"]
    current = with_db(lambda db: str(ensure_market_intelligence(db).get("settings", {}).get("destination") or "public"))
    next_value = order[(order.index(current) + 1) % len(order)] if current in order else "public"
    with_db(lambda db: update_market_intelligence_settings(db, destination=next_value))
    await query.answer("مقصد تغییر کرد")
    root = with_db(lambda db: dict(ensure_market_intelligence(db)))
    await edit(query, _market_admin_panel_text(root), _market_admin_rows(root))


async def market_admin_time(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    raw = query.data.split(":", 1)[1]
    value = f"{raw[:2]}:{raw[2:]}"
    with_db(lambda db: update_market_intelligence_settings(db, morning_time=value))
    await query.answer(f"زمان روی {value} تنظیم شد")
    root = with_db(lambda db: dict(ensure_market_intelligence(db)))
    await edit(query, _market_admin_panel_text(root), _market_admin_rows(root))


async def market_admin_apis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MARKET_INTELLIGENCE):
        return
    query = update.callback_query
    await query.answer("در حال تست واقعی اتصال‌ها…")
    results = await test_api_connections()
    icons = {"ok": "✅", "empty": "⚠️", "missing": "⚪️", "error": "❌"}
    lines = ["🔌 <b>تست واقعی APIها</b>", ""]
    for row in results:
        lines.append(
            f"{icons.get(str(row.get('status')), '⚠️')} <b>{esc(row.get('name') or 'API')}</b> — {esc(row.get('detail') or '—')}"
        )
    lines.extend(
        [
            "",
            "نام‌های جایگزین Variable نیز پشتیبانی می‌شوند؛ مقدار کلید را بدون فاصله و بدون عبارت KEY= وارد کنید.",
            "تقویم اقتصادی و World Bank بدون کلید کار می‌کنند.",
        ]
    )
    await edit(query, "\n".join(lines), [[InlineKeyboardButton("🔄 تست دوباره", callback_data="mi_admin_apis"), InlineKeyboardButton("🔙 مرکز اخبار", callback_data="a_market_intel")]])


async def _notify_market_briefing_admins(bot, row: dict[str, Any]) -> None:
    preview = chunk_text(str(row.get("text") or ""), 2800)[0]
    text = f"🌅 <b>گزارش صبحگاهی #{row.get('id')} آماده تأیید است</b>\n\n{preview}"
    markup = InlineKeyboardMarkup(_market_review_rows(int(row["id"])))
    for admin_id in _admin_ids_for_permission(PERMISSION_MARKET_INTELLIGENCE):
        try:
            await bot.send_message(admin_id, text, parse_mode=ParseMode.HTML, disable_web_page_preview=True, reply_markup=markup)
        except TelegramError:
            logger.warning("Could not notify market intelligence admin %s", admin_id)


async def market_morning_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    local_now = datetime.now(ZoneInfo(SETTINGS.timezone))
    if not with_db(lambda db: morning_generation_due(db, local_now)):
        return
    try:
        row = await _create_market_briefing(created_by="scheduler", force=True)
        await _notify_market_briefing_admins(context.bot, row)
    except Exception:
        logger.exception("Morning market briefing generation failed")


def _user_signal_rows(db: dict[str, Any], user_id: int, page: int) -> tuple[str, list[list[InlineKeyboardButton]]]:
    vip = is_vip(db, user_id)
    signals = user_visible_signals(db, vip=vip)
    cycle = current_signal_cycle(db)
    page_size = 8
    total_pages = max(1, (len(signals) + page_size - 1) // page_size)
    current = max(0, min(int(page), total_pages - 1))
    selected = signals[current * page_size : (current + 1) * page_size]
    lines = [
        "📡 <b>سیگنال‌های کانال</b>",
        f"دوره فعلی: <b>#{int(cycle.get('current_id', 1) or 1)}</b>",
        f"دسترسی: <b>{'عمومی + VIP' if vip else 'کانال عمومی'}</b>",
        "",
    ]
    rows: list[list[InlineKeyboardButton]] = []
    if not selected:
        lines.append("در دوره فعلی هنوز سیگنالی منتشر نشده است.")
    for row in selected:
        signal_id = int(row.get("id", 0) or 0)
        number = signal_display_number(row)
        choice = get_user_signal_choice(db, user_id, signal_id)
        choice_icon = "✅" if choice and choice.get("choice") == "taken" else "🚫" if choice and choice.get("choice") == "skipped" else "▫️"
        status = user_signal_status_text(row)
        lines.append(f"{choice_icon} <b>#{number}</b> | {esc(row.get('symbol'))} | {esc(status)}")
        rows.append(
            [
                InlineKeyboardButton(
                    f"#{number} | {str(row.get('symbol') or '-')} | {status}"[:62],
                    callback_data=f"user_signal_view:{signal_id}",
                )
            ]
        )
    nav: list[InlineKeyboardButton] = []
    if current > 0:
        nav.append(InlineKeyboardButton("◀️ قبلی", callback_data=f"u_signal_portal:{current - 1}"))
    if current < total_pages - 1:
        nav.append(InlineKeyboardButton("بعدی ▶️", callback_data=f"u_signal_portal:{current + 1}"))
    if nav:
        rows.append(nav)
    rows.extend(
        [
            [InlineKeyboardButton("📊 برآیند سیگنال‌ها", callback_data="user_signal_stats"), InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"u_signal_portal:{current}")],
            [InlineKeyboardButton("🔙 خانه", callback_data="home")],
        ]
    )
    lines.extend(["", f"صفحه <b>{current + 1}</b> از <b>{total_pages}</b>"])
    return "\n".join(lines), rows


async def user_signal_portal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    try:
        page = int(query.data.split(":", 1)[1]) if ":" in str(query.data) else 0
    except (TypeError, ValueError):
        page = 0
    db = load_db()
    text, rows = _user_signal_rows(db, query.from_user.id, page)
    await edit(query, text, rows)


def _find_user_visible_signal(db: dict[str, Any], user_id: int, signal_id: int) -> dict[str, Any] | None:
    vip = is_vip(db, user_id)
    return next((row for row in user_visible_signals(db, vip=vip) if int(row.get("id", 0) or 0) == signal_id), None)


def _user_signal_detail_text(db: dict[str, Any], user_id: int, row: dict[str, Any]) -> str:
    signal_id = int(row.get("id", 0) or 0)
    choice = get_user_signal_choice(db, user_id, signal_id)
    choice_text = "✅ سیگنال گرفتم" if choice and choice.get("choice") == "taken" else "🚫 سیگنال نگرفتم" if choice and choice.get("choice") == "skipped" else "هنوز انتخاب نکرده‌اید"
    targets = "\n".join(
        f"{'✅' if index <= int(row.get('highest_target_hit', 0) or 0) else '🎯'} TP{index}: <code>{esc(value)}</code>"
        for index, value in enumerate(row.get("targets", []), start=1)
    )
    history = [item for item in row.get("lifecycle_history", []) if isinstance(item, dict)]
    updates = []
    for item in history[-5:]:
        event = str(item.get("event") or item.get("to") or "open")
        updates.append(f"• {esc(signal_status_label(event))} — {display_dt(item.get('at'))}")
    lines = [
        f"📡 <b>سیگنال #{signal_display_number(row)}</b>",
        f"نماد: <b>{esc(row.get('symbol'))}</b>",
        f"نوع: <b>{esc(str(row.get('side') or '').upper())}</b>",
        f"📍 ورود: <code>{esc(row.get('entry'))}</code>",
        targets,
        f"🛑 حد ضرر: <code>{esc(row.get('stop'))}</code>",
        f"📌 وضعیت فعلی: <b>{esc(user_signal_status_text(row))}</b>",
        f"👤 انتخاب شما: <b>{choice_text}</b>",
    ]
    if row.get("profit_percent") is not None:
        lines.append(f"📈 برآیند ثبت‌شده: <b>{float(row.get('profit_percent', 0) or 0):+.2f}%</b>")
    if updates:
        lines.extend(["", "<b>آخرین بروزرسانی‌ها:</b>", *updates])
    return "\n".join(lines)


def _user_signal_detail_rows(row: dict[str, Any]) -> list[list[InlineKeyboardButton]]:
    signal_id = int(row.get("id", 0) or 0)
    return [
        [
            InlineKeyboardButton("✅ سیگنال گرفتم", callback_data=f"user_signal_choice:{signal_id}:taken"),
            InlineKeyboardButton("🚫 سیگنال نگرفتم", callback_data=f"user_signal_choice:{signal_id}:skipped"),
        ],
        [InlineKeyboardButton("📊 برآیند سیگنال‌ها", callback_data="user_signal_stats"), InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"user_signal_view:{signal_id}")],
        [InlineKeyboardButton("🔙 فهرست سیگنال‌ها", callback_data="u_signal_portal:0")],
    ]


async def user_signal_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    signal_id = int(query.data.split(":", 1)[1])
    db = load_db()
    row = _find_user_visible_signal(db, query.from_user.id, signal_id)
    if not row:
        await edit(query, "❌ این سیگنال در دوره فعلی یا سطح دسترسی شما موجود نیست.", [[InlineKeyboardButton("🔙 فهرست", callback_data="u_signal_portal:0")]])
        return
    await edit(query, _user_signal_detail_text(db, query.from_user.id, row), _user_signal_detail_rows(row))


async def user_signal_choice_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    _, signal_id_text, choice = query.data.split(":", 2)
    signal_id = int(signal_id_text)
    db = load_db()
    row = _find_user_visible_signal(db, query.from_user.id, signal_id)
    if not row:
        await query.answer("سیگنال در دسترس نیست.", show_alert=True)
        return
    with_db(lambda current: set_user_signal_choice(current, query.from_user.id, signal_id, choice))
    with_db(
        lambda current: record_user_activity(
            current,
            query.from_user.id,
            "signal_taken" if choice == "taken" else "signal_skipped",
            source="signal_portal",
            detail=f"#{signal_display_number(row)} {row.get('symbol')}",
            metadata={"signal_id": signal_id, "display_number": signal_display_number(row), "choice": choice},
        )
    )
    await query.answer("انتخاب شما ثبت شد ✅", show_alert=True)
    refreshed = load_db()
    current_row = _find_user_visible_signal(refreshed, query.from_user.id, signal_id)
    await edit(query, _user_signal_detail_text(refreshed, query.from_user.id, current_row or row), _user_signal_detail_rows(current_row or row))


async def user_signal_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    stats = signal_portal_stats(db, query.from_user.id, vip=is_vip(db, query.from_user.id))
    text = (
        f"📊 <b>برآیند سیگنال‌های دوره #{stats['cycle_id']}</b>\n\n"
        f"کل سیگنال‌های قابل مشاهده: <b>{stats['total']}</b>\n"
        f"🏆 برد کامل: <b>{stats['full_win']}</b>\n"
        f"✅ برد جزئی: <b>{stats['partial_win']}</b>\n"
        f"🟦 ریسک‌فری: <b>{stats['breakeven']}</b>\n"
        f"🛑 زیان: <b>{stats['loss']}</b>\n"
        f"🚫 بدون ورود: <b>{stats['no_entry']}</b>\n"
        f"❌ لغوشده: <b>{stats['cancelled']}</b>\n"
        f"⏳ باز: <b>{stats['open']}</b>\n\n"
        f"👤 <b>برآیند انتخاب‌های شما</b>\n"
        f"گرفته‌اید: <b>{stats['taken']}</b> | نگرفته‌اید: <b>{stats['skipped']}</b>\n"
        f"برد: <b>{stats['taken_wins']}</b> | زیان: <b>{stats['taken_losses']}</b> | ریسک‌فری: <b>{stats['taken_breakeven']}</b>\n"
        f"در انتظار نتیجه: <b>{stats['taken_open']}</b>\n"
        f"نرخ برد معاملات تعیین‌تکلیف‌شده شما: <b>{stats['taken_win_rate']:.1f}%</b>\n"
        f"مجموع سود/زیان ثبت‌شده برای سیگنال‌های گرفته‌شده: <b>{stats['taken_profit_sum']:+.2f}%</b>"
    )
    await edit(query, text, [[InlineKeyboardButton("🔄 بروزرسانی", callback_data="user_signal_stats"), InlineKeyboardButton("🔙 سیگنال‌ها", callback_data="u_signal_portal:0")]])


async def admin_signal_cycle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    cycle = current_signal_cycle(db)
    active = len([row for row in db.get("signals", []) if isinstance(row, dict)])
    pending = len([row for row in db.get("scheduled_signals", []) if isinstance(row, dict) and row.get("status") in {"pending", "retry"}])
    archived = len([row for row in db.get("signal_archive", []) if isinstance(row, dict)])
    text = (
        "🔁 <b>مدیریت دوره شماره‌گذاری سیگنال</b>\n\n"
        f"دوره فعلی: <b>#{int(cycle.get('current_id', 1) or 1)}</b>\n"
        f"شماره سیگنال بعدی: <b>#{int(cycle.get('next_number', 1) or 1)}</b>\n"
        f"سیگنال‌های دوره فعلی: <b>{active}</b>\n"
        f"ارسال‌های زمان‌بندی‌شده: <b>{pending}</b>\n"
        f"سیگنال‌های آرشیوشده: <b>{archived}</b>\n\n"
        "با شروع دوره جدید، تمام سیگنال‌های فعلی در دیتابیس آرشیو و از دسترسی کاربران دوره فعلی حذف می‌شوند؛ شماره سیگنال بعدی از #1 شروع خواهد شد."
    )
    rows = [
        [InlineKeyboardButton("⚠️ شروع دوره جدید", callback_data="a_signal_cycle_confirm")],
        [InlineKeyboardButton("🔙 پنل ادمین", callback_data="admin_home")],
    ]
    await edit(query, text, rows)


async def admin_signal_cycle_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "⚠️ <b>تأیید نهایی شروع دوره جدید</b>\n\nاین عملیات سیگنال‌های فعلی را پاک نمی‌کند؛ آن‌ها را در آرشیو دیتابیس نگه می‌دارد، اما فهرست کاربران و شماره‌گذاری جاری از نو شروع می‌شود.",
        [
            [InlineKeyboardButton("✅ بله؛ آرشیو و شروع از #1", callback_data="a_signal_cycle_reset")],
            [InlineKeyboardButton("❌ انصراف", callback_data="a_signal_cycle")],
        ],
    )


async def admin_signal_cycle_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return
    query = update.callback_query
    await query.answer("در حال شروع دوره جدید…")
    result = with_db(lambda db: reset_signal_cycle(db, query.from_user.id))
    with_db(
        lambda db: audit(
            db,
            query.from_user.id,
            "signal_cycle_reset",
            f"{result['old_cycle_id']}->{result['new_cycle_id']}:{result['archived_signals']}",
        )
    )
    await _sync_smart_pin(context.bot)
    await edit(
        query,
        "✅ <b>دوره جدید سیگنال شروع شد</b>\n\n"
        f"دوره قبلی: <b>#{result['old_cycle_id']}</b>\n"
        f"دوره جدید: <b>#{result['new_cycle_id']}</b>\n"
        f"سیگنال‌های آرشیوشده: <b>{result['archived_signals']}</b>\n"
        f"زمان‌بندی‌های لغوشده: <b>{result['cancelled_schedules']}</b>\n"
        "شماره سیگنال بعدی: <b>#1</b>",
        [[InlineKeyboardButton("📡 ساخت سیگنال جدید", callback_data="a_signal"), InlineKeyboardButton("🔙 پنل", callback_data="admin_home")]],
    )



async def price_alerts_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("➕ هشدار جدید", callback_data="price_alert_new")],
        [InlineKeyboardButton("📋 هشدارهای من", callback_data="price_alert_list")],
        back("u_price")[0],
    ]
    await edit(query, "🔔 <b>هشدار قیمت شخصی</b>\nهنگامی که قیمت دلار، تتر یا طلای ۱۸ عیار به عدد موردنظر برسد، ربات پیام می‌دهد.", rows)
    return ConversationHandler.END


async def price_alert_new(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("💵 دلار آزاد", callback_data="pa_asset:dollar")],
        [InlineKeyboardButton("🪙 تتر", callback_data="pa_asset:tether")],
        [InlineKeyboardButton("🥇 طلای ۱۸ عیار", callback_data="pa_asset:gold18")],
        back("price_alerts")[0],
    ]
    await edit(query, "دارایی موردنظر را انتخاب کنید:", rows)
    return PRICE_ALERT_ASSET


async def price_alert_asset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    asset = query.data.split(":", 1)[1]
    if asset not in ALERT_ASSETS:
        await query.answer("دارایی نامعتبر است", show_alert=True)
        return ConversationHandler.END
    context.user_data["price_alert"] = {"asset": asset}
    rows = [[
        InlineKeyboardButton("بالاتر یا مساوی", callback_data="pa_cond:above"),
        InlineKeyboardButton("پایین‌تر یا مساوی", callback_data="pa_cond:below"),
    ], back("price_alerts")[0]]
    await edit(query, f"شرط هشدار برای <b>{ALERT_ASSETS[asset]}</b> را انتخاب کنید:", rows)
    return PRICE_ALERT_CONDITION


async def price_alert_condition(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    condition = query.data.split(":", 1)[1]
    context.user_data.setdefault("price_alert", {})["condition"] = condition
    await edit(query, "قیمت هدف را به تومان وارد کنید؛ مثال: <code>85000</code>", back("price_alerts"))
    return PRICE_ALERT_VALUE


async def price_alert_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    raw = (update.effective_message.text or "").replace(",", "").strip()
    try:
        target = float(raw)
        data = context.user_data.get("price_alert") or {}
        alert = with_db(lambda db: create_price_alert(db, update.effective_user.id, data["asset"], data["condition"], target))
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return PRICE_ALERT_VALUE
    context.user_data.pop("price_alert", None)
    relation = "بالاتر از" if alert["condition"] == "above" else "پایین‌تر از"
    await reply(update, f"✅ هشدار ثبت شد.\n{ALERT_ASSETS[alert['asset']]} {relation} <b>{alert['target_price']:,.0f}</b> تومان", back("price_alerts"))
    return ConversationHandler.END


async def price_alert_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        await query.answer()
    except TelegramError:
        pass
    alerts = user_price_alerts(load_db(), query.from_user.id, active_only=True)
    lines = ["📋 <b>هشدارهای فعال من</b>"]
    rows: list[list[InlineKeyboardButton]] = []
    for row in alerts[:20]:
        relation = "≥" if row.get("condition") == "above" else "≤"
        lines.append(f"• #{row['id']} | {ALERT_ASSETS.get(row.get('asset'), row.get('asset'))} {relation} {float(row.get('target_price',0)):,.0f} تومان")
        rows.append([InlineKeyboardButton(f"🗑 حذف هشدار #{row['id']}", callback_data=f"pa_delete:{row['id']}")])
    if not alerts:
        lines.append("هشدار فعالی ندارید.")
    rows.append(back("price_alerts")[0])
    await edit(query, "\n".join(lines), rows)


async def price_alert_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    alert_id = int(query.data.split(":", 1)[1])
    ok = with_db(lambda db: delete_price_alert(db, query.from_user.id, alert_id))
    await query.answer("حذف شد" if ok else "هشدار پیدا نشد", show_alert=True)
    await price_alert_list(update, context)


async def usdt_convert_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    await edit(query, "🪙 مقدار تتر را وارد کنید؛ مثال: <code>125.5</code>", back("u_price"))
    return USDT_CONVERT_AMOUNT


async def usdt_convert_amount(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    raw = (update.effective_message.text or "").replace(",", "").strip()
    try:
        amount = float(raw)
        if amount <= 0 or amount > 1_000_000_000:
            raise ValueError("مقدار تتر نامعتبر است")
        snapshot = await fetch_iran_market_snapshot()
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return USDT_CONVERT_AMOUNT
    except Exception:
        logger.exception("USDT converter failed")
        await reply(update, "❌ دریافت قیمت تتر ممکن نشد؛ کمی بعد دوباره تلاش کنید.", back("u_price"))
        return ConversationHandler.END
    toman = amount * snapshot.tether.price
    await reply(
        update,
        f"🪙 <b>{amount:,.4f} USDT</b>\n≈ <b>{toman:,.0f} تومان</b>\n\nقیمت هر تتر: <code>{snapshot.tether.price:,.0f}</code> تومان\nمنبع: {esc(snapshot.tether.source)}",
        [[InlineKeyboardButton("🔁 تبدیل دوباره", callback_data="usdt_convert"), InlineKeyboardButton("🔙 بازار", callback_data="u_price")]],
    )
    return ConversationHandler.END


async def check_price_alerts_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    db = load_db()
    if not any(isinstance(row, dict) and row.get("status") == "active" for row in db.get("price_alerts", [])):
        return
    try:
        snapshot = await fetch_iran_market_snapshot()
        prices = {"dollar": snapshot.dollar.price, "tether": snapshot.tether.price, "gold18": snapshot.gold18.price}
        rows = with_db(lambda database: triggered_price_alerts(database, prices))
    except Exception:
        logger.exception("Price alert check failed")
        return
    for row in rows:
        try:
            relation = "بالاتر از" if row.get("condition") == "above" else "پایین‌تر از"
            await context.bot.send_message(
                int(row["user_id"]),
                f"🔔 <b>هشدار قیمت فعال شد</b>\n{ALERT_ASSETS.get(row.get('asset'), row.get('asset'))} به {float(row.get('trigger_price',0)):,.0f} تومان رسید.\nشرط شما: {relation} {float(row.get('target_price',0)):,.0f} تومان",
                parse_mode=ParseMode.HTML,
            )
        except TelegramError:
            logger.warning("Could not deliver price alert %s", row.get("id"))
            def restore(database: dict[str, Any], alert_id: int = int(row.get("id", 0) or 0)) -> None:
                for item in database.get("price_alerts", []):
                    if isinstance(item, dict) and int(item.get("id", 0) or 0) == alert_id:
                        item["status"] = "active"
                        item["triggered_at"] = None
                        item.pop("trigger_price", None)
                        break
            with_db(restore)

# ───────────────────────────── User account center ───────────────────────────
_ACCOUNT_ORDER_STATUS = {
    "pending": "⏳ در انتظار بررسی",
    "approving": "🔄 در حال تأیید",
    "approved": "✅ تأییدشده",
    "rejected": "❌ ردشده",
}


def _account_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("💎 اشتراک و خریدها", callback_data="account_vip"),
            InlineKeyboardButton("🎓 آموزش‌های من", callback_data="account_education"),
        ],
        [
            InlineKeyboardButton("🏆 امتیاز و جوایز", callback_data="account_rewards"),
            InlineKeyboardButton("📋 فعالیت و پشتیبانی", callback_data="account_activity"),
        ],
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data="u_account"),
            InlineKeyboardButton("🏠 منوی اصلی", callback_data="home"),
        ],
    ]


def _account_back() -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton("🔙 حساب من", callback_data="u_account")]]


def _account_display_name(snapshot: dict[str, Any]) -> str:
    user = snapshot.get("user", {})
    full_name = " ".join(
        value.strip()
        for value in (str(user.get("first_name") or ""), str(user.get("last_name") or ""))
        if value.strip()
    )
    return full_name or str(user.get("username") or snapshot.get("user_id") or "کاربر")


async def u_account(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    register_current_user(update)
    db = load_db()
    snapshot = user_account_snapshot(db, query.from_user.id)
    points = int(snapshot["points"])
    rank = snapshot.get("rank")
    vip_text = (
        f"فعال تا {display_dt(snapshot.get('vip_expires_at'))} — {int(snapshot.get('vip_days_left', 0))} روز باقی‌مانده"
        if snapshot.get("vip_active")
        else "غیرفعال"
    )
    await edit(
        query,
        "👤 <b>حساب من</b>\n\n"
        f"سلام <b>{esc(_account_display_name(snapshot))}</b> 👋\n"
        f"🆔 شناسه: <code>{esc(snapshot['user_id'])}</code>\n"
        f"📅 عضویت از: <b>{display_dt(snapshot.get('created_at'))}</b>\n"
        f"🕒 آخرین فعالیت: <b>{display_dt(snapshot.get('last_seen_at'))}</b>\n\n"
        f"🏷 دسته کاربر: <b>{esc(snapshot.get('primary_category_label') or 'کاربر عادی')}</b>\n"
        f"💎 وضعیت VIP: <b>{esc(vip_text)}</b>\n"
        f"⭐ مانده امتیاز: <b>{points:,}</b> | رتبه: <b>{rank or '—'}</b>\n"
        f"➕ امتیاز دریافتی: <b>{int(snapshot.get('points_received', 0)):,}</b>"
        f" | ➖ خرج‌شده: <b>{int(snapshot.get('points_spent', 0)):,}</b>\n"
        f"🎖 سطح: <b>{esc(get_level(points, db))}</b> | لیگ: <b>{esc(get_league(points))}</b>\n\n"
        f"🧾 خرید VIP: <b>{snapshot['vip_approved_count']}</b> تأییدشده"
        f" | تمدید: <b>{snapshot.get('vip_renewal_count', 0)}</b>"
        f" | <b>{snapshot['vip_pending_count']}</b> در انتظار\n"
        f"🎓 آموزش خریداری‌شده: <b>{snapshot['accessible_lesson_count']}</b>\n"
        f"🎫 تیکت باز: <b>{snapshot['open_ticket_count']}</b>\n"
        f"🔔 هشدار قیمت فعال: <b>{snapshot['active_alert_count']}</b>",
        _account_rows(),
    )


async def account_vip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    snapshot = user_account_snapshot(load_db(), query.from_user.id)
    vip_text = (
        f"✅ فعال تا {display_dt(snapshot.get('vip_expires_at'))}"
        if snapshot.get("vip_active")
        else "❌ غیرفعال"
    )
    lines = [
        "💎 <b>اشتراک و خریدهای من</b>",
        "",
        f"وضعیت اشتراک: <b>{vip_text}</b>",
        f"روز باقی‌مانده: <b>{int(snapshot.get('vip_days_left', 0))}</b>",
        f"تعداد سفارش‌ها: <b>{snapshot['vip_order_count']}</b>",
        f"خریدهای تأییدشده: <b>{snapshot['vip_approved_count']}</b>",
        f"تعداد تمدیدها: <b>{snapshot.get('vip_renewal_count', 0)}</b>",
        f"مجموع پرداخت تأییدشده: <b>{int(snapshot['vip_spend']):,} تومان</b>",
        "",
        "<b>آخرین سفارش‌ها</b>",
    ]
    orders = snapshot["vip_orders"][:8]
    if not orders:
        lines.append("هنوز سفارش VIP ثبت نشده است.")
    for row in orders:
        status = _ACCOUNT_ORDER_STATUS.get(str(row.get("status")), str(row.get("status") or "نامشخص"))
        lines.append(
            f"• <code>{esc(row.get('order_id'))}</code> | {int(row.get('price', 0) or 0):,} تومان"
            f" | {esc(status)} | {display_dt(row.get('created_at'))}"
        )
    rows = [
        [InlineKeyboardButton("💎 خرید/تمدید VIP", callback_data="u_vip")],
        *_account_back(),
    ]
    await edit(query, "\n".join(lines), rows)


async def account_education(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    snapshot = user_account_snapshot(load_db(), query.from_user.id)
    lines = [
        "🎓 <b>آموزش‌های من</b>",
        "",
        f"دسترسی فعال: <b>{snapshot['accessible_lesson_count']}</b> آموزش",
        f"سفارش تأییدشده: <b>{snapshot['education_approved_count']}</b>",
        f"سفارش در انتظار: <b>{snapshot['education_pending_count']}</b>",
        f"مجموع پرداخت: <b>{int(snapshot['education_spend']):,} تومان</b>",
        "",
        "<b>آموزش‌های در دسترس</b>",
    ]
    lessons = snapshot["accessible_lessons"][:12]
    if not lessons:
        lines.append("هنوز آموزش پولی برای حساب شما فعال نشده است.")
    for lesson in lessons:
        lines.append(f"• {esc(lesson.get('title') or 'بدون عنوان')}")
    lines.extend(["", "<b>آخرین سفارش‌ها</b>"])
    orders = snapshot["education_orders"][:6]
    if not orders:
        lines.append("سفارشی ثبت نشده است.")
    for row in orders:
        status = _ACCOUNT_ORDER_STATUS.get(str(row.get("status")), str(row.get("status") or "نامشخص"))
        lines.append(
            f"• <code>{esc(row.get('order_id'))}</code> | {esc(row.get('lesson_title') or 'آموزش')}"
            f" | {esc(status)}"
        )
    rows = [[InlineKeyboardButton("📚 ورود به آموزش", callback_data="u_edu")], *_account_back()]
    await edit(query, "\n".join(lines), rows)


async def account_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    snapshot = user_account_snapshot(db, query.from_user.id)
    points = int(snapshot["points"])
    lines = [
        "🏆 <b>امتیاز، معرفی و جوایز</b>",
        "",
        f"⭐ امتیاز فعلی: <b>{points:,}</b>",
        f"➕ کل امتیاز دریافتی: <b>{int(snapshot.get('points_received', 0)):,}</b>",
        f"➖ کل امتیاز خرج‌شده: <b>{int(snapshot.get('points_spent', 0)):,}</b>",
        f"🔄 تعداد گردش‌های امتیاز: <b>{int(snapshot.get('point_transaction_count', 0))}</b>",
        f"🎖 سطح: <b>{esc(get_level(points, db))}</b>",
        f"🏅 لیگ: <b>{esc(get_league(points))}</b>",
        f"📊 رتبه کل: <b>{snapshot.get('rank') or '—'}</b>",
        f"👥 دعوت موفق: <b>{snapshot['referral_count']}</b>",
        f"🎁 امتیاز معرفی: <b>{snapshot['referral_points']}</b>",
        f"📦 جوایز ثبت‌شده: <b>{snapshot['reward_count']}</b>",
        f"⏳ درخواست جایزه در انتظار: <b>{snapshot['pending_reward_count']}</b>",
        "",
        "<b>آخرین جوایز</b>",
    ]
    rewards = list(reversed(snapshot["rewards"]))[:6]
    if not rewards:
        lines.append("هنوز جایزه‌ای در حساب شما ثبت نشده است.")
    for row in rewards:
        lines.append(
            f"• {esc(row.get('title') or row.get('reward_name') or 'جایزه')}"
            f" | {esc(row.get('status') or 'نامشخص')}"
        )
    rows = [
        [InlineKeyboardButton("🎁 فروشگاه جوایز", callback_data="u_rewards"), InlineKeyboardButton("👥 لینک معرف", callback_data="u_referral")],
        [InlineKeyboardButton("🏅 لیدربورد", callback_data="u_leaderboard"), InlineKeyboardButton("✅ مأموریت‌ها", callback_data="u_missions")],
        *_account_back(),
    ]
    await edit(query, "\n".join(lines), rows)


async def account_activity(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    snapshot = user_account_snapshot(load_db(), query.from_user.id)
    lines = [
        "📋 <b>فعالیت و پشتیبانی</b>",
        "",
        f"🎫 کل تیکت‌ها: <b>{snapshot['ticket_count']}</b>",
        f"🟢 تیکت باز: <b>{snapshot['open_ticket_count']}</b>",
        f"🔔 هشدار قیمت فعال: <b>{snapshot['active_alert_count']}</b>",
        f"✅ مأموریت انجام‌شده: <b>{snapshot['completed_mission_count']}/{snapshot['mission_count']}</b>",
        f"📊 کل فعالیت ثبت‌شده: <b>{int(snapshot.get('activity_total', 0)):,}</b>",
        f"🕒 آخرین رویداد: <b>{display_dt(snapshot.get('last_activity_at'))}</b>",
        "",
        "<b>آخرین تیکت‌ها</b>",
    ]
    tickets = snapshot["tickets"][:6]
    if not tickets:
        lines.append("هنوز تیکتی ثبت نکرده‌اید.")
    for row in tickets:
        icon = "🟢" if row.get("status") == "open" else "⚪️"
        lines.append(
            f"• {icon} #{int(row.get('id', 0) or 0)} — {esc(row.get('subject') or 'پشتیبانی')}"
            f" | {display_dt(row.get('updated_at') or row.get('created_at'))}"
        )
    rows = [
        [InlineKeyboardButton("🎫 مرکز پشتیبانی", callback_data="u_support"), InlineKeyboardButton("🔔 هشدارهای قیمت", callback_data="price_alerts")],
        *_account_back(),
    ]
    await edit(query, "\n".join(lines), rows)


# ─────────────────────── Score, referrals, rewards, missions ─────────────────
async def u_score(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    points = int(db.get("user_points", {}).get(str(query.from_user.id), 0))
    vip = db.get("vip_users", {}).get(str(query.from_user.id), {})
    vip_text = f"فعال تا {display_dt(vip.get('expires_at'))}" if is_vip(db, query.from_user.id) else "غیرفعال"
    await edit(
        query,
        "🏆 <b>وضعیت حساب شما</b>\n\n"
        f"⭐ امتیاز: <b>{points}</b>\n"
        f"🎖 سطح: <b>{esc(get_level(points, db))}</b>\n"
        f"🏅 لیگ: <b>{esc(get_league(points))}</b>\n"
        f"💎 VIP: <b>{esc(vip_text)}</b>",
        back("home"),
    )


async def u_leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    top = sorted(db.get("user_points", {}).items(), key=lambda item: (-int(item[1]), item[0]))[:10]
    lines = ["🏆 <b>لیدربورد TOP 10</b>", ""]
    medals = ["🥇", "🥈", "🥉"]
    for index, (uid, points) in enumerate(top):
        user = db.get("users", {}).get(str(uid), {})
        name = user.get("username") or user.get("first_name") or uid
        prefix = medals[index] if index < 3 else f"{index + 1}."
        lines.append(f"{prefix} {esc(name)} — <b>{int(points)}</b>")
    if not top:
        lines.append("هنوز امتیازی ثبت نشده است.")
    await edit(query, "\n".join(lines), back("home"))


async def u_referral(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    data = with_db(lambda db: ensure_referral(db, query.from_user.id))
    link = f"https://t.me/{SETTINGS.bot_username}?start={data['code']}"
    await edit(
        query,
        "👥 <b>لینک معرفی شما</b>\n\n"
        f"🔗 <code>{esc(link)}</code>\n\n"
        f"👤 دعوت‌های ثبت‌شده: <b>{len(data.get('invited', []))}</b>\n"
        f"⭐ امتیاز دریافت‌شده: <b>{int(data.get('points_awarded', 0))}</b>\n\n"
        f"هر {SETTINGS.referral_batch_size} دعوت معتبر، {SETTINGS.referral_batch_points} امتیاز دارد.",
        back("home"),
    )


async def u_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    with_db(ensure_discount_system)
    db = load_db()
    points = int(db.get("user_points", {}).get(str(query.from_user.id), 0))
    rows: list[list[InlineKeyboardButton]] = []
    for item in db.get("settings", {}).get("rewardItems", []):
        icon = "✅" if points >= int(item.get("points", 0)) else "🔒"
        rows.append(
            [
                InlineKeyboardButton(
                    f"{icon} {item.get('name')} ({int(item.get('points', 0))} امتیاز)", callback_data=f"redeem:{item.get('id')}"
                )
            ]
        )
    rows += back("home")
    await edit(query, f"🎁 <b>فروشگاه جوایز</b>\n⭐ امتیاز شما: <b>{points}</b>", with_webapp(rows))


async def redeem_reward(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    try:
        reward_id = int(query.data.split(":", 1)[1])
    except ValueError:
        await query.answer("جایزه نامعتبر است.", show_alert=True)
        return

    def redeem(db: dict) -> tuple[str, dict | None, str | None]:
        ensure_discount_system(db)
        uid = str(query.from_user.id)
        item = next((item for item in db.get("settings", {}).get("rewardItems", []) if int(item.get("id", -1)) == reward_id), None)
        if not item:
            return "error", None, "جایزه پیدا نشد."
        points = int(db.get("user_points", {}).get(uid, 0))
        cost = int(item.get("points", 0))
        if points < cost:
            return "error", None, f"امتیاز کافی ندارید ({points}/{cost})."
        add_points(db, uid, -cost, f"reward:{reward_id}")
        discount = int(item.get("discountPct", 0) or 0)
        if discount > 0:
            try:
                code, auto_created = assign_discount_from_pool(
                    db,
                    discount,
                    uid,
                    issued_via=f"reward:{reward_id}",
                    allow_auto_create=True,
                )
            except ValueError as exc:
                add_points(db, uid, cost, f"reward_refund:{reward_id}")
                return "error", None, str(exc)
            remaining = discount_stock_snapshot(db).get(discount, 0)
            reward = record_user_reward(
                db,
                uid,
                item["name"],
                reward_type="discount",
                detail=f"{code['percent']}% | {code['code']}",
                source="reward_shop",
                status="delivered",
                reference_id=code["code"],
            )
            return "discount", {"item": item, "code": code, "remaining": remaining, "auto_created": auto_created, "reward": reward}, None
        request = create_reward_request(db, uid, item)
        reward = record_user_reward(
            db,
            uid,
            item["name"],
            reward_type="manual",
            detail="در انتظار تحویل ادمین",
            source="reward_shop",
            status="pending",
            reference_id=request["id"],
        )
        return "request", {"item": item, "request": request, "reward": reward}, None

    kind, payload, error = with_db(redeem)
    if kind == "error" or not payload:
        await query.answer(error or "دریافت جایزه انجام نشد.", show_alert=True)
        return
    if kind == "discount":
        code = payload["code"]
        await edit(
            query,
            f"✅ جایزه به‌صورت خودکار تحویل شد.\n\n🎟 کد اختصاصی <b>{code['percent']}٪</b> شما:\n<code>{code['code']}</code>\nمهلت: {display_dt(code['expires_at'])}",
            back("u_rewards"),
        )
        if int(payload.get("remaining", 0)) <= 1:
            for admin_id in _admin_ids_for_permission(PERMISSION_DISCOUNTS):
                try:
                    await context.bot.send_message(
                        admin_id,
                        f"⚠️ موجودی کد تخفیف {code['percent']}٪ به {int(payload.get('remaining', 0))} رسیده است. از پنل تخفیف موجودی را شارژ کنید.",
                    )
                except TelegramError:
                    logger.exception("Could not send discount low-stock warning")
        return

    request_data = payload["request"]
    for admin_id in _admin_ids_for_permission(PERMISSION_REWARD_REQUESTS):
        try:
            await context.bot.send_message(
                admin_id,
                "🎁 <b>درخواست جایزه جدید</b>\n"
                f"🆔 درخواست: <code>{request_data['id']}</code>\n"
                f"👤 کاربر: <code>{query.from_user.id}</code>\n"
                f"🎁 جایزه: <b>{esc(request_data['reward_name'])}</b>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("✅ انجام شد", callback_data=f"reward_done:{request_data['id']}")]]
                ),
            )
        except TelegramError:
            logger.exception("Could not notify admin about reward request")
    await edit(query, "✅ درخواست جایزه ثبت شد. ادمین پس از بررسی با شما تماس می‌گیرد.", back("u_rewards"))



async def u_my_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    rows = rewards_for_user(load_db(), query.from_user.id, limit=15)
    lines = ["🎁 <b>جایزه‌های من</b>", ""]
    status_text = {"pending": "⏳ در انتظار", "delivered": "✅ تحویل‌شده", "cancelled": "❌ لغوشده"}
    for item in rows:
        lines.append(
            f"• #{item['id']} | <b>{esc(item.get('title'))}</b>\n"
            f"  {status_text.get(item.get('status'), esc(item.get('status')))} | {display_dt(item.get('created_at'))}"
            + (f"\n  <code>{esc(str(item.get('detail') or '')[:120])}</code>" if item.get('detail') else "")
        )
    if not rows:
        lines.append("هنوز جایزه‌ای برای شما ثبت نشده است.")
    await edit(query, "\n".join(lines), back("home"))


async def a_user_rewards(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_USER_REWARDS):
        return
    query = update.callback_query
    await query.answer()
    uid = None
    if ":" in str(query.data):
        uid = query.data.split(":", 1)[1]
    rows = load_db().get("user_rewards", [])
    if uid:
        rows = [row for row in rows if str(row.get("user_id")) == str(uid)]
    rows = list(reversed(rows))[:15]
    lines = ["🎁 <b>جوایز کاربران</b>", ""]
    for item in rows:
        lines.append(
            f"• #{item.get('id')} | کاربر <code>{esc(item.get('user_id'))}</code> | {esc(item.get('title'))} | {esc(item.get('status'))}"
            + (f" | <code>{esc(str(item.get('detail') or '')[:120])}</code>" if item.get('detail') else "")
        )
    if not rows:
        lines.append("جایزه‌ای ثبت نشده است.")
    await edit(query, "\n".join(lines), back("admin_home"))


async def a_reward_points(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_REWARD_POINTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    items = load_db().get("settings", {}).get("rewardItems", [])
    rows = [[InlineKeyboardButton(f"{item.get('name')} — {int(item.get('points',0))} امتیاز", callback_data=f"reward_points:{item.get('id')}")] for item in items]
    rows.append(back("admin_home")[0])
    await edit(query, "⚙️ جایزه‌ای را برای تغییر امتیاز انتخاب کنید:", rows)
    return ConversationHandler.END


async def reward_points_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_REWARD_POINTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["reward_points_id"] = int(query.data.split(":", 1)[1])
    await edit(query, "امتیاز جدید جایزه را وارد کنید:", back("a_reward_points"))
    return REWARD_POINTS_INPUT


async def reward_points_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_REWARD_POINTS):
        return ConversationHandler.END
    try:
        points = int((update.effective_message.text or "").replace(",", "").strip())
        reward_id = int(context.user_data.get("reward_points_id"))
        item = with_db(lambda db: set_reward_points(db, reward_id, points))
        with_db(lambda db: audit(db, update.effective_user.id, "reward_points_change", f"{reward_id}:{points}"))
    except (ValueError, TypeError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return REWARD_POINTS_INPUT
    context.user_data.pop("reward_points_id", None)
    await reply(update, f"✅ امتیاز «{esc(item.get('name'))}» به <b>{points}</b> تغییر کرد.", back("a_reward_points"))
    return ConversationHandler.END


async def u_missions(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    completed = db.get("user_missions", {}).get(str(query.from_user.id), {})
    lines = ["✅ <b>مأموریت‌های شما</b>", ""]
    for mission in db.get("missions", []):
        done = completed.get(str(mission.get("id")), {}).get("completed")
        icon = "✅" if done else "⏳"
        lines.append(f"{icon} {esc(mission.get('title'))} — <b>{int(mission.get('reward', 0))} امتیاز</b>")
    if not db.get("missions"):
        lines.append("مأموریتی تعریف نشده است.")
    await edit(query, "\n".join(lines), back("home"))


# ───────────────────────────── Education / FAQ ───────────────────────────────
def _categories(db: dict) -> list[str]:
    return sorted({str(item.get("category", "")).strip() for item in db.get("lessons", []) if str(item.get("category", "")).strip()})


async def u_edu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    lessons = [item for item in db.get("lessons", []) if isinstance(item, dict)]
    if not lessons:
        await edit(query, "📚 هنوز درسی اضافه نشده است.", back("home"))
        return
    free_count = sum(1 for item in lessons if str(item.get("access_type") or "free") == "free")
    paid_count = sum(1 for item in lessons if str(item.get("access_type") or "free") == "paid")
    rows = [
        [InlineKeyboardButton(f"🆓 آموزش رایگان ({free_count})", callback_data="edu_type:free")],
        [InlineKeyboardButton(f"💳 آموزش پولی ({paid_count})", callback_data="edu_type:paid")],
        back("home")[0],
    ]
    await edit(
        query,
        "📚 <b>آموزش‌های VordexFX</b>\n\nآموزش‌های رایگان مستقیماً باز می‌شوند. برای آموزش پولی، پس از واریز و تأیید ادمین دسترسی دائمی فعال می‌شود.",
        with_webapp(rows),
    )


async def edu_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    access_type = query.data.split(":", 1)[1]
    db = load_db()
    categories = sorted(
        {
            str(item.get("category", "")).strip()
            for item in db.get("lessons", [])
            if isinstance(item, dict)
            and str(item.get("access_type") or "free") == access_type
            and str(item.get("category", "")).strip()
        }
    )
    if not categories:
        await edit(query, "در این بخش آموزشی ثبت نشده است.", back("u_edu"))
        return
    rows = [
        [InlineKeyboardButton(f"📂 {category}", callback_data=f"edu_cat:{access_type}:{index}")]
        for index, category in enumerate(categories)
    ]
    rows += back("u_edu")
    title = "رایگان" if access_type == "free" else "پولی"
    await edit(query, f"📚 <b>آموزش‌های {title}</b>\nدسته را انتخاب کنید:", rows)


async def edu_category(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    db = load_db()
    parts = query.data.split(":")
    try:
        if len(parts) == 3:
            access_type, index_text = parts[1], parts[2]
            categories = sorted(
                {
                    str(item.get("category", "")).strip()
                    for item in db.get("lessons", [])
                    if isinstance(item, dict)
                    and str(item.get("access_type") or "free") == access_type
                    and str(item.get("category", "")).strip()
                }
            )
            category = categories[int(index_text)]
        else:
            access_type = "free"
            categories = _categories(db)
            category = categories[int(parts[1])]
    except (ValueError, IndexError):
        await query.answer("دسته پیدا نشد؛ دوباره وارد آموزش شوید.", show_alert=True)
        return
    lessons = [
        item
        for item in db.get("lessons", [])
        if item.get("category") == category and str(item.get("access_type") or "free") == access_type
    ]
    rows = []
    for lesson in lessons:
        allowed = (
            is_vip(db, query.from_user.id)
            if lesson.get("vip")
            else has_education_access(db, query.from_user.id, lesson)
        )
        price = int(lesson.get("price", 0) or 0)
        suffix = "" if access_type == "free" else f" — {price:,} تومان"
        rows.append(
            [
                InlineKeyboardButton(
                    f"{'📖' if allowed else '🔒'} {lesson.get('title')}{suffix}",
                    callback_data=f"lesson:{lesson.get('id')}",
                )
            ]
        )
    rows.append([InlineKeyboardButton("🔙 دسته‌ها", callback_data=f"edu_type:{access_type}")])
    await edit(query, f"📂 <b>{esc(category)}</b>", rows)


async def edu_lesson(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not rate_limit_allow(query.from_user.id, "lesson_open", 1):
        await query.answer("کمی آهسته‌تر لطفاً.", show_alert=False)
        return
    await query.answer()
    try:
        lesson_id = int(query.data.split(":", 1)[1])
    except ValueError:
        await query.answer("درس نامعتبر است.", show_alert=True)
        return

    def fetch(db: dict[str, Any]):
        lesson = next((item for item in db.get("lessons", []) if int(item.get("id", -1)) == lesson_id), None)
        if not lesson:
            return None, False
        allowed = (
            is_vip(db, query.from_user.id)
            if lesson.get("vip")
            else has_education_access(db, query.from_user.id, lesson)
        )
        if allowed:
            lesson["views"] = int(lesson.get("views", 0)) + 1
        return dict(lesson), allowed

    lesson, allowed = with_db(fetch)
    if not lesson:
        await query.answer("درس پیدا نشد.", show_alert=True)
        return
    if not allowed:
        price = int(lesson.get("price", 0) or 0)
        settings = load_db().get("vip_settings", {})
        card = str(settings.get("card_number") or "تنظیم نشده")
        owner = str(settings.get("owner_name") or "تنظیم نشده")
        rows = [
            [InlineKeyboardButton("💳 خرید و ارسال فیش", callback_data=f"edu_buy:{lesson_id}")],
            [InlineKeyboardButton("🔙 آموزش پولی", callback_data="edu_type:paid")],
        ]
        await edit(
            query,
            f"🔒 <b>{esc(lesson.get('title'))}</b>\n\n"
            f"مبلغ: <b>{price:,} تومان</b>\n"
            f"شماره کارت: <code>{esc(card)}</code>\n"
            f"به نام: <b>{esc(owner)}</b>\n\n"
            "پس از واریز، تصویر فیش را ارسال کنید. دسترسی پس از تأیید ادمین دائمی باز می‌شود.",
            rows,
        )
        return
    raw_chunks = chunk_text(str(lesson.get("text", "")), limit=3300)
    title = esc(lesson.get("title"))
    first = f"📖 <b>{title}</b>\n\n{esc(raw_chunks[0] if raw_chunks else '')}\n\n👁 {int(lesson.get('views', 0))} بازدید"
    await edit(query, first, [[InlineKeyboardButton("🔙 آموزش", callback_data="u_edu")]])
    for extra in raw_chunks[1:]:
        await query.message.reply_text(esc(extra), parse_mode=ParseMode.HTML)


async def education_buy_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    lesson_id = int(query.data.split(":", 1)[1])
    db = load_db()
    lesson = next(
        (item for item in db.get("lessons", []) if int(item.get("id", 0) or 0) == lesson_id),
        None,
    )
    if not lesson or str(lesson.get("access_type") or "free") != "paid":
        await query.answer("این آموزش قابل خرید نیست", show_alert=True)
        return ConversationHandler.END
    if has_education_access(db, query.from_user.id, lesson):
        await query.answer("دسترسی این آموزش قبلاً برای شما فعال شده است", show_alert=True)
        return ConversationHandler.END
    vip_settings = db.get("vip_settings", {})
    if int(lesson.get("price", 0) or 0) <= 0 or not str(vip_settings.get("card_number") or "").strip() or not str(
        vip_settings.get("owner_name") or ""
    ).strip():
        await query.answer("اطلاعات پرداخت این آموزش هنوز توسط ادمین کامل نشده است", show_alert=True)
        return ConversationHandler.END
    context.user_data["education_lesson_id"] = lesson_id
    await edit(query, "📸 تصویر واضح فیش پرداخت آموزش را ارسال کنید:", back("u_edu"))
    return EDUCATION_RECEIPT


async def education_receipt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    lesson_id = context.user_data.pop("education_lesson_id", None)
    if not lesson_id or not update.message.photo:
        await reply(update, "❌ تصویر فیش دریافت نشد. دوباره تلاش کنید.")
        return EDUCATION_RECEIPT
    try:
        order = with_db(
            lambda db: create_education_order(db, update.effective_user.id, lesson_id, update.message.photo[-1].file_id)
        )
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", back("u_edu"))
        return ConversationHandler.END
    caption = (
        "🎓 <b>پرداخت آموزش جدید</b>\n"
        f"سفارش: <code>{order['order_id']}</code>\n"
        f"کاربر: <code>{order['user_id']}</code>\n"
        f"آموزش: <b>{esc(order['lesson_title'])}</b>\n"
        f"مبلغ: <b>{int(order['price']):,} تومان</b>"
    )
    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ تأیید", callback_data=f"edu_order_approve:{order['order_id']}"),
            InlineKeyboardButton("❌ رد", callback_data=f"edu_order_reject:{order['order_id']}"),
        ]]
    )
    for admin_id in _admin_ids_for_permission(PERMISSION_PAID_EDUCATION):
        try:
            await context.bot.send_photo(admin_id, order["receipt_file_id"], caption=caption, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        except TelegramError:
            logger.exception("Could not notify admin about education order %s", order["order_id"])
    await reply(update, "✅ فیش ثبت شد. بعد از بررسی ادمین، نتیجه برای شما ارسال می‌شود.", back("u_edu"))
    return ConversationHandler.END


async def education_receipt_invalid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await reply(update, "❌ لطفاً فقط تصویر فیش را ارسال کنید.")
    return EDUCATION_RECEIPT


async def education_order_review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAID_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    action, order_id = query.data.split(":", 1)
    approve = action.endswith("approve")
    try:
        order = with_db(lambda db: approve_education_order(db, order_id, query.from_user.id, approve))
        with_db(lambda db: audit(db, query.from_user.id, "education_order_review", f"{order_id}:{approve}"))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    try:
        if approve:
            text = f"✅ پرداخت آموزش «{esc(order['lesson_title'])}» تأیید شد و دسترسی شما فعال است."
        else:
            text = f"❌ پرداخت آموزش «{esc(order['lesson_title'])}» تأیید نشد. برای پیگیری تیکت بزنید."
        await context.bot.send_message(int(order["user_id"]), text, parse_mode=ParseMode.HTML)
    except TelegramError:
        logger.warning("Could not notify education buyer %s", order.get("user_id"))
    await mark_callback_message(query, "✅ بررسی شد" if approve else "❌ رد شد")


async def a_edu_orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAID_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    orders = [row for row in reversed(load_db().get("education_orders", [])) if isinstance(row, dict)]
    pending = [row for row in orders if row.get("status") == "pending"][:30]
    rows = []
    for row in pending:
        rows.append([
            InlineKeyboardButton(
                f"#{row['order_id']} | {row.get('lesson_title')} | {int(row.get('price', 0)):,}",
                callback_data=f"edu_order_view:{row['order_id']}",
            )
        ])
    rows += back("admin_home")
    await edit(query, f"🎓 <b>پرداخت‌های آموزش</b>\nدر انتظار: <b>{len(pending)}</b>", rows)


async def education_order_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAID_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    order_id = query.data.split(":", 1)[1]
    order = find_education_order(load_db(), order_id)
    if not order:
        await query.answer("سفارش پیدا نشد", show_alert=True)
        return
    rows = [[
        InlineKeyboardButton("✅ تأیید", callback_data=f"edu_order_approve:{order_id}"),
        InlineKeyboardButton("❌ رد", callback_data=f"edu_order_reject:{order_id}"),
    ], back("a_edu_orders")[0]]
    caption = (
        f"🎓 <b>{esc(order.get('lesson_title'))}</b>\n"
        f"سفارش: <code>{order_id}</code>\n"
        f"کاربر: <code>{order.get('user_id')}</code>\n"
        f"مبلغ: <b>{int(order.get('price', 0)):,} تومان</b>\n"
        f"وضعیت: <b>{esc(order.get('status'))}</b>"
    )
    try:
        await query.message.reply_photo(order.get("receipt_file_id"), caption=caption, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
    except TelegramError:
        await edit(query, caption, rows)


async def u_support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    tickets = user_tickets(load_db(), query.from_user.id)
    open_count = sum(1 for item in tickets if item.get("status") == "open")
    rows = [[InlineKeyboardButton("➕ ثبت تیکت جدید", callback_data="ticket_new")]]
    if tickets:
        rows.append([InlineKeyboardButton(f"📋 تیکت‌های من ({len(tickets)})", callback_data="ticket_user_list")])
    rows += back("home")
    await edit(
        query,
        "🎫 <b>پشتیبانی تیکتی</b>\n\n"
        "پیام شما مستقیماً برای ادمین ارسال می‌شود و پاسخ را داخل همین ربات دریافت می‌کنید.\n"
        f"تیکت باز: <b>{open_count}</b>",
        rows,
    )
    return ConversationHandler.END


async def ticket_new_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "📝 <b>ثبت تیکت جدید</b>\n\nمشکل یا سؤال خود را کامل در یک پیام بنویسید:",
        back("u_support"),
    )
    return TICKET_NEW_MESSAGE


async def ticket_new_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    body = (update.effective_message.text or "").strip()
    try:
        ticket = with_db(
            lambda db: create_ticket(
                db,
                update.effective_user.id,
                body,
                subject=(body.splitlines()[0] if body else "پشتیبانی")[:80],
            )
        )
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", back("u_support"))
        return ConversationHandler.END

    username = f"@{update.effective_user.username}" if update.effective_user.username else "بدون نام کاربری"
    admin_text = (
        f"🎫 <b>تیکت جدید #{ticket['id']}</b>\n"
        f"کاربر: <code>{update.effective_user.id}</code> — {esc(username)}\n\n"
        f"{esc(body[:3400])}"
    )
    rows = [[InlineKeyboardButton("مشاهده و پاسخ", callback_data=f"ticket_a:{ticket['id']}")]]
    for admin_id in _admin_ids_for_permission(PERMISSION_TICKETS):
        try:
            await context.bot.send_message(admin_id, admin_text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
        except TelegramError:
            logger.warning("Could not notify admin %s about ticket %s", admin_id, ticket["id"])
    await reply(
        update,
        f"✅ تیکت <b>#{ticket['id']}</b> ثبت شد. پاسخ ادمین در همین ربات ارسال می‌شود.",
        [[InlineKeyboardButton("مشاهده تیکت", callback_data=f"ticket_u:{ticket['id']}")], back("home")[0]],
    )
    return ConversationHandler.END


def _ticket_detail_text(ticket: dict[str, Any], *, admin_view: bool = False) -> str:
    status = "🟢 باز" if ticket.get("status") == "open" else "🔴 بسته"
    lines = [
        f"🎫 <b>تیکت #{int(ticket.get('id', 0))}</b>",
        f"وضعیت: <b>{status}</b>",
    ]
    if admin_view:
        lines.append(f"کاربر: <code>{esc(ticket.get('user_id'))}</code>")
    lines.append("")
    messages = ticket.get("messages", [])
    visible = messages[-8:]
    if len(messages) > len(visible):
        lines.append(f"… {len(messages) - len(visible)} پیام قدیمی‌تر نمایش داده نشده است.")
    for item in visible:
        sender = "👨‍💼 ادمین" if item.get("sender") == "admin" else "👤 کاربر"
        body = str(item.get("text") or "")
        if len(body) > 520:
            body = body[:517] + "…"
        lines.append(f"<b>{sender}:</b> {esc(body)}")
    result = "\n\n".join(lines)
    return result[:3900]


async def ticket_user_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    tickets = user_tickets(load_db(), query.from_user.id)
    if not tickets:
        await edit(query, "هنوز تیکتی ثبت نکرده‌اید.", back("u_support"))
        return
    rows = []
    for item in tickets[:30]:
        icon = "🟢" if item.get("status") == "open" else "🔴"
        rows.append([InlineKeyboardButton(f"{icon} تیکت #{item['id']} — {str(item.get('subject', 'پشتیبانی'))[:28]}", callback_data=f"ticket_u:{item['id']}")])
    rows += back("u_support")
    await edit(query, "📋 <b>تیکت‌های من</b>", rows)


async def ticket_user_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    ticket_id = query.data.split(":", 1)[1]
    ticket = find_ticket(load_db(), ticket_id)
    if not ticket or str(ticket.get("user_id")) != str(query.from_user.id):
        await query.answer("تیکت پیدا نشد.", show_alert=True)
        return
    await query.answer()
    rows = []
    if ticket.get("status") == "open":
        rows.append([InlineKeyboardButton("✍️ ارسال پاسخ", callback_data=f"ticket_u_reply:{ticket['id']}")])
    rows += back("ticket_user_list")
    await edit(query, _ticket_detail_text(ticket), rows)


async def ticket_user_reply_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    ticket_id = int(query.data.split(":", 1)[1])
    ticket = find_ticket(load_db(), ticket_id)
    if not ticket or str(ticket.get("user_id")) != str(query.from_user.id) or ticket.get("status") != "open":
        await query.answer("این تیکت برای پاسخ‌دادن در دسترس نیست.", show_alert=True)
        return ConversationHandler.END
    await query.answer()
    context.user_data["ticket_user_reply_id"] = ticket_id
    await edit(query, f"پاسخ خود را برای تیکت <b>#{ticket_id}</b> ارسال کنید:", back(f"ticket_u:{ticket_id}"))
    return TICKET_USER_REPLY


async def ticket_user_reply_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    ticket_id = context.user_data.pop("ticket_user_reply_id", None)
    if not ticket_id:
        await reply(update, "❌ فرایند پاسخ منقضی شده است.", back("u_support"))
        return ConversationHandler.END
    body = (update.effective_message.text or "").strip()
    try:
        ticket = with_db(lambda db: append_ticket_message(db, ticket_id, "user", update.effective_user.id, body))
    except (ValueError, PermissionError) as exc:
        await reply(update, f"❌ {esc(exc)}", back("u_support"))
        return ConversationHandler.END
    admin_text = f"💬 <b>پاسخ جدید در تیکت #{ticket_id}</b>\nکاربر: <code>{update.effective_user.id}</code>\n\n{esc(body[:3400])}"
    rows = [[InlineKeyboardButton("مشاهده و پاسخ", callback_data=f"ticket_a:{ticket_id}")]]
    for admin_id in _admin_ids_for_permission(PERMISSION_TICKETS):
        try:
            await context.bot.send_message(admin_id, admin_text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
        except TelegramError:
            logger.warning("Could not notify admin %s about ticket reply %s", admin_id, ticket_id)
    await reply(update, "✅ پاسخ شما ثبت و برای ادمین ارسال شد.", [[InlineKeyboardButton("بازگشت به تیکت", callback_data=f"ticket_u:{ticket['id']}")]])
    return ConversationHandler.END


async def a_tickets(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_TICKETS):
        return
    query = update.callback_query
    await query.answer()
    tickets = admin_tickets(load_db())
    open_rows = [item for item in tickets if item.get("status") == "open"]
    rows = []
    for item in open_rows[:30]:
        rows.append([InlineKeyboardButton(f"🟢 #{item['id']} | کاربر {item.get('user_id')} | {str(item.get('subject', ''))[:22]}", callback_data=f"ticket_a:{item['id']}")])
    if not rows:
        rows.append([InlineKeyboardButton("تیکت بازی وجود ندارد", callback_data="a_tickets")])
    closed_count = len(tickets) - len(open_rows)
    if closed_count:
        rows.append([InlineKeyboardButton(f"🔴 تیکت‌های بسته ({closed_count})", callback_data="a_tickets_closed")])
    rows += back("admin_home")
    await edit(query, f"🎫 <b>مدیریت تیکت‌ها</b>\n\nباز: <b>{len(open_rows)}</b> | کل: <b>{len(tickets)}</b>", rows)
    return ConversationHandler.END


async def ticket_admin_closed_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TICKETS):
        return
    query = update.callback_query
    await query.answer()
    closed = admin_tickets(load_db(), status="closed")
    rows = [
        [InlineKeyboardButton(f"🔴 #{item['id']} | کاربر {item.get('user_id')} | {str(item.get('subject', ''))[:22]}", callback_data=f"ticket_a:{item['id']}")]
        for item in closed[:30]
    ]
    rows += back("a_tickets")
    await edit(query, f"🔴 <b>تیکت‌های بسته</b>\n\nتعداد: <b>{len(closed)}</b>", rows)


async def ticket_admin_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TICKETS):
        return
    query = update.callback_query
    ticket_id = query.data.split(":", 1)[1]
    ticket = find_ticket(load_db(), ticket_id)
    if not ticket:
        await query.answer("تیکت پیدا نشد.", show_alert=True)
        return
    await query.answer()
    rows = []
    if ticket.get("status") == "open":
        rows.append([
            InlineKeyboardButton("✍️ پاسخ", callback_data=f"ticket_a_reply:{ticket['id']}"),
            InlineKeyboardButton("🔒 بستن", callback_data=f"ticket_a_close:{ticket['id']}"),
        ])
    else:
        rows.append([InlineKeyboardButton("🔓 بازکردن دوباره", callback_data=f"ticket_a_open:{ticket['id']}")])
    rows += back("a_tickets")
    await edit(query, _ticket_detail_text(ticket, admin_view=True), rows)


async def ticket_admin_reply_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_TICKETS):
        return ConversationHandler.END
    query = update.callback_query
    ticket_id = int(query.data.split(":", 1)[1])
    ticket = find_ticket(load_db(), ticket_id)
    if not ticket or ticket.get("status") != "open":
        await query.answer("تیکت باز پیدا نشد.", show_alert=True)
        return ConversationHandler.END
    await query.answer()
    context.user_data["ticket_admin_reply_id"] = ticket_id
    await edit(query, f"پاسخ ادمین برای تیکت <b>#{ticket_id}</b> را ارسال کنید:", back(f"ticket_a:{ticket_id}"))
    return TICKET_ADMIN_REPLY


async def ticket_admin_reply_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_TICKETS):
        return ConversationHandler.END
    ticket_id = context.user_data.pop("ticket_admin_reply_id", None)
    if not ticket_id:
        await reply(update, "❌ فرایند پاسخ منقضی شده است.", back("a_tickets"))
        return ConversationHandler.END
    body = (update.effective_message.text or "").strip()
    try:
        ticket = with_db(lambda db: append_ticket_message(db, ticket_id, "admin", update.effective_user.id, body))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", back("a_tickets"))
        return ConversationHandler.END
    with_db(lambda db: audit(db, update.effective_user.id, "ticket_reply", str(ticket_id)))
    try:
        await context.bot.send_message(
            int(ticket["user_id"]),
            f"💬 <b>پاسخ ادمین به تیکت #{ticket_id}</b>\n\n{esc(body[:3400])}",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("مشاهده تیکت", callback_data=f"ticket_u:{ticket_id}")]]),
        )
    except TelegramError:
        logger.warning("Could not notify user %s about ticket %s", ticket.get("user_id"), ticket_id)
    await reply(update, "✅ پاسخ ارسال شد.", [[InlineKeyboardButton("بازگشت به تیکت", callback_data=f"ticket_a:{ticket_id}")]])
    return ConversationHandler.END


async def ticket_admin_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TICKETS):
        return
    query = update.callback_query
    action, ticket_id = query.data.split(":", 1)
    existing = find_ticket(load_db(), ticket_id)
    if not existing:
        await query.answer("تیکت پیدا نشد.", show_alert=True)
        return
    await query.answer()
    status = "closed" if action == "ticket_a_close" else "open"
    ticket = with_db(lambda db: set_ticket_status(db, ticket_id, status))
    with_db(lambda db: audit(db, query.from_user.id, f"ticket_{status}", str(ticket_id)))
    try:
        label = "بسته شد" if status == "closed" else "دوباره باز شد"
        await context.bot.send_message(int(ticket["user_id"]), f"🎫 تیکت #{ticket_id} توسط ادمین {label}.")
    except TelegramError:
        logger.warning("Could not notify user about ticket status %s", ticket_id)
    rows = []
    if ticket.get("status") == "open":
        rows.append([
            InlineKeyboardButton("✍️ پاسخ", callback_data=f"ticket_a_reply:{ticket['id']}"),
            InlineKeyboardButton("🔒 بستن", callback_data=f"ticket_a_close:{ticket['id']}"),
        ])
    else:
        rows.append([InlineKeyboardButton("🔓 بازکردن دوباره", callback_data=f"ticket_a_open:{ticket['id']}")])
    rows += back("a_tickets")
    await edit(query, _ticket_detail_text(ticket, admin_view=True), rows)


async def u_faq(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    faqs = load_db().get("faq", [])
    if not faqs:
        await edit(query, "❓ هنوز سؤال متداولی ثبت نشده است.", back("home"))
        return
    rows = [[InlineKeyboardButton(f"❓ {str(item.get('q'))[:45]}", callback_data=f"faq:{item.get('id')}")] for item in faqs[:40]]
    rows += back("home")
    await edit(query, "❓ <b>سؤالات متداول</b>", rows)


async def faq_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    item = find_faq(load_db(), query.data.split(":", 1)[1])
    if not item:
        await query.answer("سؤال پیدا نشد.", show_alert=True)
        return
    await query.answer()
    question = str(item.get("q") or "")[:300]
    answer = str(item.get("a") or "")[:3300]
    await edit(query, f"❓ <b>{esc(question)}</b>\n\n💬 {esc(answer)}", back("u_faq"))


async def a_faq(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_FAQ):
        return
    query = update.callback_query
    await query.answer()
    faqs = load_db().get("faq", [])
    rows = [[InlineKeyboardButton("➕ افزودن سؤال متداول", callback_data="faq_add")]]
    for item in faqs[:40]:
        rows.append([InlineKeyboardButton(f"🗑 حذف #{item.get('id')} — {str(item.get('q'))[:34]}", callback_data=f"faq_delete:{item.get('id')}")])
    rows += back("admin_home")
    await edit(query, f"❓ <b>مدیریت سوالات متداول</b>\n\nتعداد: <b>{len(faqs)}</b>", rows)
    return ConversationHandler.END


async def faq_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_FAQ):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data.pop("faq_question", None)
    await edit(query, "متن سؤال متداول را ارسال کنید:", back("a_faq"))
    return FAQ_ADD_QUESTION


async def faq_add_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_FAQ):
        return ConversationHandler.END
    question = (update.effective_message.text or "").strip()
    if not question:
        await reply(update, "❌ سؤال نمی‌تواند خالی باشد.")
        return FAQ_ADD_QUESTION
    context.user_data["faq_question"] = question[:300]
    await reply(update, "حالا پاسخ این سؤال را ارسال کنید:", back("a_faq"))
    return FAQ_ADD_ANSWER


async def faq_add_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_FAQ):
        return ConversationHandler.END
    question = context.user_data.pop("faq_question", None)
    if not question:
        await reply(update, "❌ فرایند افزودن سؤال منقضی شده است.", back("a_faq"))
        return ConversationHandler.END
    try:
        item = with_db(lambda db: create_faq(db, question, update.effective_message.text))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", back("a_faq"))
        return ConversationHandler.END
    with_db(lambda db: audit(db, update.effective_user.id, "faq_add", str(item["id"])))
    await reply(update, f"✅ سؤال متداول <b>#{item['id']}</b> اضافه شد.", back("a_faq"))
    return ConversationHandler.END


async def faq_delete_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_FAQ):
        return
    query = update.callback_query
    faq_id = query.data.split(":", 1)[1]
    item = with_db(lambda db: delete_faq(db, faq_id))
    if not item:
        await query.answer("سؤال پیدا نشد.", show_alert=True)
        return
    await query.answer()
    with_db(lambda db: audit(db, query.from_user.id, "faq_delete", str(faq_id)))
    faqs = load_db().get("faq", [])
    rows = [[InlineKeyboardButton("➕ افزودن سؤال متداول", callback_data="faq_add")]]
    for faq in faqs[:40]:
        rows.append([InlineKeyboardButton(f"🗑 حذف #{faq.get('id')} — {str(faq.get('q'))[:34]}", callback_data=f"faq_delete:{faq.get('id')}")])
    rows += back("admin_home")
    await edit(query, f"✅ سؤال حذف شد.\n\nتعداد باقی‌مانده: <b>{len(faqs)}</b>", rows)


# ───────────────────────────── User contests ─────────────────────────────────
async def u_contests(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    rows = with_webapp(
        [
            [InlineKeyboardButton("🎯 پیش‌بینی قیمت", callback_data="contest_price")],
            [InlineKeyboardButton("📊 مسابقه چارت", callback_data="contest_chart")],
            [InlineKeyboardButton("🕯 مسابقه کندل", callback_data="contest_candle")],
            back("home")[0],
        ]
    )
    await edit(query, "🎯 <b>مسابقه‌ها</b>", rows)
    return ConversationHandler.END


async def contest_price_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    contest = with_db(get_open_price_contest)
    if not contest:
        await edit(query, "❌ مسابقه قیمت فعالی وجود ندارد.", back("u_contests"))
        return ConversationHandler.END
    caption = (
        "🎯 <b>مسابقه پیش‌بینی قیمت</b>\n"
        f"{esc(contest.get('question')) + chr(10) if contest.get('question') else ''}"
        f"📌 نماد: <b>{esc(contest.get('symbol'))}</b>\n"
        f"⏰ پایان: <b>{display_dt(contest.get('ends_at'))}</b>\n\n"
        f"نزدیک‌ترین پاسخ <b>{int(contest.get('reward_points', 5))}</b> امتیاز دریافت می‌کند. قیمت پیش‌بینی‌شده را ارسال کنید:"
    )
    if contest.get("photo_file_id"):
        await query.message.reply_photo(contest["photo_file_id"], caption=caption, parse_mode=ParseMode.HTML)
        await edit(query, "📩 جزئیات مسابقه ارسال شد؛ اکنون عدد پیش‌بینی را بفرستید.", back("u_contests"))
    else:
        await edit(query, caption, back("u_contests"))
    return PRICE_GUESS


async def contest_price_guess(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not rate_limit_allow(update.effective_user.id, "price_guess", 2):
        await reply(update, "⏳ لطفاً کمی صبر کنید.")
        return PRICE_GUESS
    try:
        guess = parse_finite_float(update.message.text, positive=True)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return PRICE_GUESS
    result = with_db(lambda db: add_price_guess(db, update.effective_user.id, guess))
    messages = {
        "OK": f"✅ پیش‌بینی <b>{guess}</b> ثبت شد.",
        "NO_ACTIVE": "❌ مسابقه فعال نیست یا زمان آن تمام شده است.",
        "ALREADY": "⚠️ قبلاً در این مسابقه پاسخ ثبت کرده‌اید.",
    }
    await reply(update, messages.get(result, "❌ ثبت پاسخ انجام نشد."), back("u_contests"))
    return ConversationHandler.END


async def contest_chart_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    contest = with_db(get_open_chart_contest)
    if not contest:
        await edit(query, "❌ مسابقه چارت فعالی وجود ندارد.", back("u_contests"))
        return ConversationHandler.END
    rows = [
        [
            InlineKeyboardButton("📈 صعودی", callback_data="chart_answer:UP"),
            InlineKeyboardButton("📉 نزولی", callback_data="chart_answer:DOWN"),
            InlineKeyboardButton("➡️ خنثی", callback_data="chart_answer:FLAT"),
        ],
        back("u_contests")[0],
    ]
    text = (
        f"📊 <b>مسابقه چارت</b>\n{esc(contest.get('question'))}\n"
        f"⏰ پایان: {display_dt(contest.get('ends_at'))}\n"
        f"🏆 امتیاز پاسخ صحیح: <b>{int(contest.get('reward_points', 5))}</b>"
    )
    if contest.get("photo_file_id"):
        await query.message.reply_photo(
            contest["photo_file_id"], caption=text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows)
        )
        await edit(query, "📩 سؤال مسابقه ارسال شد.", back("u_contests"))
    else:
        await edit(query, text, rows)
    return ConversationHandler.END


async def chart_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not rate_limit_allow(query.from_user.id, "chart_answer", 2):
        await query.answer("لطفاً کمی صبر کنید.", show_alert=False)
        return
    await query.answer()
    choice = query.data.split(":", 1)[1]
    result = with_db(lambda db: add_chart_answer(db, query.from_user.id, choice))
    messages = {
        "OK": f"✅ پاسخ <b>{esc(choice)}</b> ثبت شد.",
        "ALREADY": "⚠️ قبلاً پاسخ ثبت کرده‌اید.",
        "NO_ACTIVE": "❌ مسابقه فعال نیست یا زمان آن تمام شده است.",
        "INVALID": "❌ پاسخ نامعتبر است.",
    }
    await edit(query, messages.get(result, "❌ ثبت پاسخ انجام نشد."), back("u_contests"))


async def contest_candle_join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    contest = with_db(get_open_candle_contest)
    if not contest:
        await edit(query, "❌ مسابقه کندل فعالی وجود ندارد.", back("u_contests"))
        return ConversationHandler.END
    rewards = contest.get("reward_by_rank", {"1": 5, "2": 3, "3": 1})
    await edit(
        query,
        f"🕯 <b>مسابقه کندل</b>\n⏰ پایان: {display_dt(contest.get('ends_at'))}\n"
        f"🏆 امتیازها: اول {int(rewards.get('1', 5))}، دوم {int(rewards.get('2', 3))}، سوم {int(rewards.get('3', 1))}\n"
        "قیمت بسته‌شدن را ارسال کنید:",
        back("u_contests"),
    )
    return CANDLE_GUESS


async def candle_guess(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not rate_limit_allow(update.effective_user.id, "candle_guess", 2):
        await reply(update, "⏳ لطفاً کمی صبر کنید.")
        return CANDLE_GUESS
    try:
        guess = parse_finite_float(update.message.text, positive=True)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CANDLE_GUESS
    result = with_db(lambda db: add_candle_guess(db, update.effective_user.id, guess))
    messages = {
        "OK": f"✅ پیش‌بینی <b>{guess}</b> ثبت شد.",
        "ALREADY": "⚠️ قبلاً پاسخ ثبت کرده‌اید.",
        "NO_ACTIVE": "❌ مسابقه فعال نیست یا زمان آن تمام شده است.",
    }
    await reply(update, messages.get(result, "❌ ثبت پاسخ انجام نشد."), back("u_contests"))
    return ConversationHandler.END



def _activity_descriptor(update: Update) -> tuple[str, str, dict[str, Any]]:
    if update.callback_query:
        data = str(update.callback_query.data or "unknown")[:120]
        return f"callback:{data}", "callback", {"callback_data": data}
    message = update.effective_message
    if not message:
        return "update:unknown", "telegram", {}
    text = str(message.text or "")
    if text.startswith("/"):
        command = text.split(maxsplit=1)[0].split("@", 1)[0][:80]
        return f"command:{command}", "command", {}
    if message.photo:
        return "message:photo", "message", {}
    if message.document:
        return "message:document", "message", {"mime_type": str(message.document.mime_type or "")[:80]}
    if message.video:
        return "message:video", "message", {}
    if message.voice:
        return "message:voice", "message", {}
    if text:
        return "message:text", "message", {"length": len(text)}
    return "message:other", "message", {}


async def user_activity_guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or _is_any_admin(user.id):
        return
    action, source, metadata = _activity_descriptor(update)

    def mutate(db: dict[str, Any]) -> None:
        register_user(db, user)
        record_user_activity(db, user.id, action, source=source, metadata=metadata)

    with_db(mutate)


async def banned_guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or _is_any_admin(user.id):
        return
    ban = active_ban(load_db(), user.id)
    if not ban:
        return
    text = "🚫 دسترسی شما به ربات مسدود شده است."
    if ban.get("reason"):
        text += f"\nدلیل: {esc(ban['reason'])}"
    if ban.get("expires_at"):
        text += f"\nپایان محدودیت: {display_dt(ban['expires_at'])}"
    if update.callback_query:
        await update.callback_query.answer("دسترسی شما مسدود است.", show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text(text, parse_mode=ParseMode.HTML)
    raise ApplicationHandlerStop


async def _user_has_required_membership(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    db = load_db()
    settings = get_channel_management(
        db,
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    ).get("force_join", {})
    if not settings.get("enabled"):
        return True
    channel_id = int(settings.get("channel_id", 0) or 0)
    if not channel_id:
        logger.error("Force join is enabled without a channel_id; access is left open")
        return True
    cache = context.application.bot_data.setdefault("force_join_cache", {})
    cached = cache.get(str(user_id))
    now = utc_now()
    if isinstance(cached, dict):
        checked_at = parse_dt(cached.get("checked_at"))
        if checked_at and checked_at > now - timedelta(seconds=120):
            return bool(cached.get("member"))
    try:
        member = await context.bot.get_chat_member(channel_id, user_id)
        member_status = str(member.status)
        allowed = member_status in {"creator", "owner", "administrator", "member"}
        if member_status == "restricted":
            allowed = bool(getattr(member, "is_member", False))
    except BadRequest as exc:
        detail = str(exc).lower()
        if any(token in detail for token in ("user not found", "participant_id_invalid", "member not found")):
            allowed = False
        else:
            logger.exception("Could not verify mandatory channel membership for %s", user_id)
            # Configuration or a temporary Telegram issue must not lock every user out.
            return True
    except TelegramError:
        logger.exception("Could not verify mandatory channel membership for %s", user_id)
        # A temporary Telegram outage must not lock every user out of the bot.
        return True
    cache[str(user_id)] = {"member": allowed, "checked_at": utc_iso(now)}
    return allowed


def _force_join_prompt() -> tuple[str, list[list[InlineKeyboardButton]]]:
    settings = get_channel_management(
        load_db(),
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    ).get("force_join", {})
    title = esc(settings.get("title") or "کانال رسمی")
    link = str(settings.get("invite_link") or "").strip()
    rows: list[list[InlineKeyboardButton]] = []
    if link:
        rows.append([InlineKeyboardButton(f"📢 عضویت در {title}", url=link)])
    rows.append([InlineKeyboardButton("✅ عضو شدم؛ بررسی کن", callback_data="force_join_check")])
    return (
        "🔒 <b>عضویت در کانال الزامی است</b>\n\n"
        f"برای استفاده از امکانات ربات ابتدا عضو <b>{title}</b> شوید و سپس دکمه بررسی را بزنید.",
        rows,
    )


async def force_join_guard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or chat.type != "private" or _is_any_admin(user.id):
        return
    if update.callback_query and str(update.callback_query.data or "") == "force_join_check":
        return
    if update.effective_message and str(update.effective_message.text or "").startswith("/start"):
        return
    if await _user_has_required_membership(context, user.id):
        return
    register_current_user(update)
    text, rows = _force_join_prompt()
    if update.callback_query:
        await update.callback_query.answer("ابتدا عضو کانال شوید.", show_alert=True)
        try:
            await edit(update.callback_query, text, rows)
        except TelegramError:
            pass
    elif update.effective_message:
        await reply(update, text, rows)
    raise ApplicationHandlerStop


async def force_join_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    register_current_user(update)
    context.application.bot_data.setdefault("force_join_cache", {}).pop(str(query.from_user.id), None)
    if await _user_has_required_membership(context, query.from_user.id):
        await query.answer("عضویت تأیید شد ✅", show_alert=True)
        await edit(query, "✅ عضویت شما تأیید شد. اکنون می‌توانید از ربات استفاده کنید.", main_menu(query.from_user.id))
        return
    await query.answer("هنوز عضویت شما تأیید نشده است.", show_alert=True)
    text, rows = _force_join_prompt()
    await edit(query, text, rows)


async def a_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["admin_user_search_mode"] = "users"
    await edit(query, "👥 آیدی عددی یا نام کاربری کاربر را وارد کنید:", back("admin_home"))
    return ADMIN_USER_SEARCH


async def a_crm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["admin_user_search_mode"] = "crm"
    await edit(query, "🗂 برای بازکردن پرونده CRM، آیدی عددی یا نام کاربری را وارد کنید:", back("admin_home"))
    return ADMIN_USER_SEARCH


def _admin_user_profile_text(db: dict[str, Any], uid: str, user: dict[str, Any]) -> str:
    profile = build_user_profile(db, uid)
    points = int(profile.get("points_current", 0))
    vip = db.get("vip_users", {}).get(uid)
    vip_active = is_vip(db, uid)
    ban = active_ban(db, uid)
    vip_suffix = f" تا {display_dt(vip.get('expires_at'))}" if vip_active and vip else ""
    return (
        "👤 <b>پروفایل کامل کاربر</b>\n\n"
        f"🆔 <code>{uid}</code>\n"
        f"نام: {esc(user.get('first_name') or '-')} {esc(user.get('last_name') or '')}\n"
        f"نام کاربری: @{esc(user.get('username') or '-')}\n"
        f"🏷 دسته: <b>{esc(profile.get('primary_category_label') or 'کاربر عادی')}</b>\n"
        f"⭐ مانده: <b>{points:,}</b> | دریافتی: <b>{int(profile.get('points_received', 0)):,}</b>"
        f" | خرج‌شده: <b>{int(profile.get('points_spent', 0)):,}</b>\n"
        f"💎 VIP: <b>{'فعال' if vip_active else 'غیرفعال'}</b>{vip_suffix}\n"
        f"🧾 خرید اشتراک: <b>{int(profile.get('vip_purchase_count', 0))}</b>"
        f" | تمدید: <b>{int(profile.get('vip_renewal_count', 0))}</b>"
        f" | هزینه: <b>{int(profile.get('vip_spend', 0)):,}</b> تومان\n"
        f"🎓 خرید آموزش: <b>{int(profile.get('education_purchase_count', 0))}</b>\n"
        f"🎫 تیکت‌ها: <b>{int(profile.get('ticket_count', 0))}</b>\n"
        f"🎁 جوایز: <b>{int(profile.get('reward_count', 0))}</b>\n"
        f"📊 کل فعالیت: <b>{int(profile.get('activity_summary', {}).get('total', 0)):,}</b>\n"
        f"🚫 وضعیت مسدودی: <b>{'مسدود' if ban else 'آزاد'}</b>\n"
        f"آخرین فعالیت: {display_dt(profile.get('activity_summary', {}).get('last_at') or user.get('last_seen_at'))}"
    )


async def admin_user_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    mode = str(context.user_data.get("admin_user_search_mode") or "users")
    permission = PERMISSION_CRM if mode == "crm" else PERMISSION_USERS
    if not await require_admin(update, permission):
        return ConversationHandler.END
    try:
        uid, user = find_registered_user(load_db(), update.effective_message.text or "")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return ADMIN_USER_SEARCH
    context.user_data["admin_user_uid"] = uid
    db = load_db()
    if mode == "crm":
        summary = with_db(lambda database: crm_summary(database, uid))
        profile = summary["profile"]
        tags = "، ".join(profile.get("tags", [])) or "بدون برچسب"
        notes = profile.get("notes", [])
        last_notes = "\n".join(
            f"• {esc(item.get('text'))} — ادمین <code>{esc(item.get('admin_id'))}</code>"
            for item in notes[-3:]
            if isinstance(item, dict)
        ) or "یادداشتی ثبت نشده است."
        text = (
            _admin_user_profile_text(db, uid, user)
            + "\n\n🗂 <b>اطلاعات CRM</b>\n"
            + f"🏷 برچسب‌ها: {esc(tags)}\n"
            + f"📌 وضعیت: <b>{esc(profile.get('status', 'normal'))}</b>\n"
            + f"👮 ادمین مسئول: <code>{esc(profile.get('assigned_admin') or '-')}</code>\n"
            + f"⏰ پیگیری بعدی: {display_dt(profile.get('follow_up_at')) if profile.get('follow_up_at') else '-'}\n"
            + f"💰 خرید VIP تأییدشده: <b>{summary['vip_approved']}</b> | {summary['vip_spend']:,} تومان\n"
            + f"🎓 خرید آموزش: <b>{summary['education_orders']}</b> | {summary['education_spend']:,} تومان\n"
            + f"🎫 تیکت‌ها: <b>{summary['tickets']}</b> (باز: {summary['open_tickets']})\n"
            + f"👥 معرفی موفق: <b>{summary['referrals']}</b>\n"
            + f"🎁 جوایز: <b>{summary['rewards']}</b>\n\n"
            + f"📝 <b>آخرین یادداشت‌ها</b>\n{last_notes}"
        )
        rows = [
            [
                InlineKeyboardButton("📝 افزودن یادداشت", callback_data="crm_note"),
                InlineKeyboardButton("🏷 افزودن/حذف برچسب", callback_data="crm_tag"),
            ],
            [
                InlineKeyboardButton("⏰ تعیین پیگیری", callback_data="crm_followup"),
                InlineKeyboardButton("✅ بستن پیگیری", callback_data="crm_followup_clear"),
            ],
            [
                InlineKeyboardButton("📦 سفارش‌های VIP", callback_data=f"crm_orders:{uid}"),
                InlineKeyboardButton("🎓 خریدهای آموزش", callback_data=f"crm_edu:{uid}"),
            ],
            [InlineKeyboardButton("🔎 پرونده کاربر دیگر", callback_data="a_crm"), InlineKeyboardButton("🔙 پنل", callback_data="admin_home")],
        ]
        await reply(update, text, rows)
        return ConversationHandler.END
    rows = [
        [InlineKeyboardButton("➕ افزایش امتیاز", callback_data="admin_user_points:add"), InlineKeyboardButton("➖ کاهش امتیاز", callback_data="admin_user_points:sub")],
        [InlineKeyboardButton("🚫 مسدودی ۷ روزه", callback_data="admin_user_ban:7"), InlineKeyboardButton("⛔ مسدودی دائم", callback_data="admin_user_ban:perm")],
        [InlineKeyboardButton("✅ رفع مسدودی", callback_data="admin_user_unban"), InlineKeyboardButton("🎁 مشاهده جوایز", callback_data=f"a_user_rewards:{uid}")],
        [InlineKeyboardButton("🗂 مشاهده CRM کامل", callback_data=f"crm_open:{uid}")],
        [InlineKeyboardButton("➕ افزودن به کانال خصوصی", callback_data="admin_private_add")],
        [InlineKeyboardButton("➖ حذف از کانال خصوصی", callback_data="admin_private_remove")],
        [InlineKeyboardButton("🔎 جستجوی کاربر دیگر", callback_data="a_users"), InlineKeyboardButton("🔙 پنل", callback_data="admin_home")],
    ]
    await reply(update, _admin_user_profile_text(db, uid, user), rows)
    return ConversationHandler.END


async def admin_user_points_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("admin_user_uid")
    if not uid:
        await query.answer("ابتدا کاربر را جستجو کنید", show_alert=True)
        return ConversationHandler.END
    context.user_data["admin_points_mode"] = query.data.split(":", 1)[1]
    await edit(query, "مقدار و دلیل را به شکل زیر بفرستید:\n<code>50 | جایزه فعالیت</code>", back("a_users"))
    return ADMIN_USER_POINTS


async def admin_user_points_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    try:
        amount_text, reason = [part.strip() for part in (update.effective_message.text or "").split("|", 1)]
        amount = int(amount_text.replace(",", ""))
        if amount <= 0 or amount > 1_000_000:
            raise ValueError("مقدار باید بین ۱ تا ۱٬۰۰۰٬۰۰۰ باشد")
        uid = str(context.user_data["admin_user_uid"])
        mode = context.user_data.get("admin_points_mode")
        signed = amount if mode == "add" else -amount
        total = with_db(lambda db: add_points(db, uid, signed, f"admin:{update.effective_user.id}:{reason}"))
        with_db(lambda db: audit(db, update.effective_user.id, "user_points_change", f"{uid}:{signed}:{reason}"))
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return ADMIN_USER_POINTS
    await reply(update, f"✅ امتیاز کاربر <code>{uid}</code> تغییر کرد. موجودی جدید: <b>{total}</b>", back("admin_home"))
    return ConversationHandler.END


async def admin_user_ban_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("admin_user_uid")
    if not uid:
        await query.answer("ابتدا کاربر را جستجو کنید", show_alert=True)
        return ConversationHandler.END
    value = query.data.split(":", 1)[1]
    context.user_data["admin_ban_days"] = None if value == "perm" else int(value)
    await edit(query, "دلیل مسدودی را بنویسید:", back("a_users"))
    return ADMIN_USER_BAN_REASON


async def admin_user_ban_reason(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    uid = str(context.user_data.get("admin_user_uid") or "")
    reason = (update.effective_message.text or "").strip()
    try:
        row = with_db(lambda db: set_user_ban(db, uid, days=context.user_data.get("admin_ban_days"), reason=reason, admin_id=update.effective_user.id))
        with_db(lambda db: audit(db, update.effective_user.id, "user_ban", f"{uid}:{row.get('expires_at') or 'permanent'}"))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return ADMIN_USER_BAN_REASON
    await reply(update, f"✅ کاربر <code>{uid}</code> مسدود شد.", back("admin_home"))
    return ConversationHandler.END


async def admin_user_unban(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_USERS):
        return
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("admin_user_uid")
    if not uid:
        await query.answer("ابتدا کاربر را جستجو کنید", show_alert=True)
        return
    ok = with_db(lambda db: unban_user(db, uid))
    with_db(lambda db: audit(db, query.from_user.id, "user_unban", str(uid)))
    await query.answer("رفع مسدودی انجام شد" if ok else "کاربر مسدود نبود", show_alert=True)
    await edit(query, "✅ عملیات انجام شد.", back("admin_home"))


async def admin_private_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    query = update.callback_query
    uid = context.user_data.get("admin_user_uid")
    if not uid:
        await query.answer("ابتدا کاربر را جستجو کنید", show_alert=True)
        return ConversationHandler.END
    await query.answer()
    await edit(
        query,
        "مدت دسترسی کاربر به کانال خصوصی را به روز وارد کنید:\n"
        "مثال: <code>30</code>\n\n"
        "حداقل ۱ روز و حداکثر ۳۶۵۰ روز.",
        back("a_users"),
    )
    return ADMIN_PRIVATE_CHANNEL_DAYS


async def admin_private_add_days(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_USERS):
        return ConversationHandler.END
    uid = str(context.user_data.get("admin_user_uid") or "")
    try:
        days = parse_positive_int(update.effective_message.text or "")
        if days > 3650:
            raise ValueError("مدت دسترسی نمی‌تواند بیشتر از ۳۶۵۰ روز باشد")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return ADMIN_PRIVATE_CHANNEL_DAYS

    snapshot = load_db()
    if uid not in snapshot.get("users", {}) and uid not in snapshot.get("vip_users", {}):
        await reply(update, "❌ کاربر در دیتابیس پیدا نشد.", back("a_users"))
        return ConversationHandler.END

    expiry = projected_vip_expiry(snapshot, uid, days)
    invite_link: str | None = None
    try:
        invite_link = await restore_vip_channel_access(context.bot, int(uid), utc_iso(expiry))
    except TelegramError:
        logger.exception("Could not prepare private-channel access for %s", uid)
        await reply(
            update,
            "❌ ساخت لینک یک‌بارمصرف یا آماده‌سازی دسترسی کانال ناموفق بود. دسترسی ادمین ربات در کانال را بررسی کنید.",
            back("a_users"),
        )
        return ConversationHandler.END

    def commit_access(db: dict[str, Any]) -> dict[str, Any] | None:
        if uid not in db.get("users", {}) and uid not in db.get("vip_users", {}):
            return None
        record = activate_vip(db, uid, days, invite_link=invite_link, fixed_expires_at=expiry)
        audit(db, update.effective_user.id, "private_channel_add", f"{uid}/{days}d")
        return record

    try:
        record = with_db(commit_access)
    except Exception:
        logger.exception("Could not commit private-channel access for %s", uid)
        record = None

    if not record:
        try:
            if invite_link:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_link,
                )
        except TelegramError:
            logger.warning("Could not revoke unused private-channel invite for %s", uid)
        await reply(update, "❌ ثبت نهایی دسترسی انجام نشد.", back("a_users"))
        return ConversationHandler.END

    notification_sent = True
    try:
        await context.bot.send_message(
            int(uid),
            "✅ دسترسی شما به کانال خصوصی فعال شد.\n"
            f"⏳ پایان دسترسی: {display_dt(record['expires_at'])}\n"
            "🔗 لینک یک‌بارمصرف ورود:\n"
            f"{invite_link}",
        )
    except TelegramError:
        notification_sent = False
        logger.info("Could not send private-channel invite to %s", uid)

    delivery_note = "لینک برای کاربر ارسال شد." if notification_sent else "ارسال پیام به کاربر ناموفق بود؛ لینک را دستی برای او بفرستید."
    await reply(
        update,
        f"✅ دسترسی کاربر <code>{uid}</code> تا {display_dt(record['expires_at'])} فعال شد.\n"
        f"{delivery_note}\n\n🔗 <code>{esc(invite_link)}</code>",
        back("a_users"),
    )
    return ConversationHandler.END


async def admin_private_remove(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_USERS):
        return
    query = update.callback_query
    uid = str(context.user_data.get("admin_user_uid") or "")
    if not uid:
        await query.answer("ابتدا کاربر را جستجو کنید", show_alert=True)
        return
    await query.answer()

    current = load_db().get("vip_users", {}).get(uid, {})
    invite_link = str(current.get("invite_link") or "")
    if invite_link:
        try:
            await context.bot.revoke_chat_invite_link(
                chat_id=SETTINGS.private_channel_id,
                invite_link=invite_link,
            )
        except TelegramError:
            logger.info("Stored invite for %s was already invalid or could not be revoked", uid)

    def queue_removal(db: dict[str, Any]) -> None:
        record = db.setdefault("vip_users", {}).setdefault(uid, {})
        record.update(
            {
                "status": "expired",
                "expires_at": utc_iso(),
                "invite_link": None,
                "updated_at": utc_iso(),
                "channel_removed_at": None,
                "channel_removal_status": "pending",
                "channel_removal_phase": "ban",
                "channel_removal_attempts": 0,
                "channel_removal_next_retry_at": None,
                "channel_removal_last_error": None,
            }
        )
        audit(db, query.from_user.id, "private_channel_remove", uid)

    with_db(queue_removal)
    await check_expired_vips(context)
    result = load_db().get("vip_users", {}).get(uid, {})
    if result.get("channel_removed_at"):
        await edit(query, f"✅ کاربر <code>{uid}</code> از کانال خصوصی حذف شد.", back("a_users"))
    else:
        await edit(
            query,
            f"⚠️ حذف کاربر <code>{uid}</code> ثبت شد، اما تلگرام فعلاً عملیات را کامل نکرد. ربات به‌صورت خودکار دوباره تلاش می‌کند.",
            back("a_users"),
        )


async def a_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_BROADCAST):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("همه کاربران", callback_data="bcast_segment:all")],
        [InlineKeyboardButton("کاربران عادی", callback_data="bcast_segment:normal"), InlineKeyboardButton("VIPها", callback_data="bcast_segment:vip")],
        [InlineKeyboardButton("غیرفعال‌های ۳۰ روزه", callback_data="bcast_segment:inactive"), InlineKeyboardButton("برندگان", callback_data="bcast_segment:winners")],
        back("admin_home")[0],
    ]
    await edit(query, "📣 گروه دریافت‌کننده را انتخاب کنید:", rows)
    return BROADCAST_SEGMENT


async def broadcast_segment(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_BROADCAST):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    segment = query.data.split(":", 1)[1]
    context.user_data["broadcast_segment"] = segment
    count = len(user_segments(load_db(), segment))
    await edit(query, f"پیام همگانی را بفرستید. تعداد دریافت‌کنندگان: <b>{count}</b>", back("admin_home"))
    return BROADCAST_MESSAGE


async def broadcast_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_BROADCAST):
        return ConversationHandler.END
    segment = context.user_data.get("broadcast_segment", "all")
    recipients = user_segments(load_db(), segment)
    message = update.effective_message.text or ""
    if segment == "all" and operation_requires_approval(load_db(), "broadcast_all"):
        row = with_db(
            lambda db: create_pending_approval(
                db,
                "broadcast_all",
                {"message": message},
                update.effective_user.id,
                description=f"ارسال پیام همگانی برای {len(recipients)} کاربر",
            )
        )
        await _notify_pending_approval(context, row)
        await reply(update, "🔐 پیام برای تأیید ادمین دوم ثبت شد و پس از تأیید ارسال می‌شود.", back("admin_home"))
        return ConversationHandler.END
    sent = 0
    failed = 0
    for uid in recipients:
        try:
            await context.bot.send_message(uid, message)
            sent += 1
        except TelegramError:
            failed += 1
        if (sent + failed) % 25 == 0:
            await asyncio.sleep(0.8)
    def store_broadcast(db: dict[str, Any]) -> None:
        db.setdefault("broadcasts", []).append({"admin_id": str(update.effective_user.id), "segment": segment, "sent": sent, "failed": failed, "created_at": utc_iso()})
        db["broadcasts"] = db["broadcasts"][-500:]

    with_db(store_broadcast)
    with_db(lambda db: audit(db, update.effective_user.id, "broadcast", f"{segment}:{sent}/{failed}"))
    await reply(update, f"✅ ارسال همگانی تمام شد.\nموفق: <b>{sent}</b>\nناموفق: <b>{failed}</b>", back("admin_home"))
    return ConversationHandler.END


async def a_export_csv(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "📦 <b>مرکز خروجی اطلاعات کاربران</b>\n\n"
        "خروجی کامل شامل دسته‌بندی کاربران، خرید و تمدید اشتراک، گردش امتیاز، فعالیت‌ها، جوایز، تیکت‌ها و فایل JSON کاربرمحور است.",
        [
            [InlineKeyboardButton("🗜 دانلود بسته کامل ZIP", callback_data="a_export_full")],
            [
                InlineKeyboardButton("👥 خلاصه کاربران CSV", callback_data="a_export_users"),
                InlineKeyboardButton("📋 فعالیت‌ها CSV", callback_data="a_export_activity"),
            ],
            [
                InlineKeyboardButton("⭐ دفتر امتیاز CSV", callback_data="a_export_points"),
                InlineKeyboardButton("💳 تراکنش‌ها CSV", callback_data="a_export_transactions"),
            ],
            back("admin_home")[0],
        ],
    )


async def _send_export_document(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    filename: str,
    content: bytes,
    caption: str,
    audit_action: str,
) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    query = update.callback_query
    await query.answer("در حال ساخت فایل…")
    document = io.BytesIO(content)
    document.name = filename
    await context.bot.send_document(query.from_user.id, document, caption=caption)
    with_db(lambda db: audit(db, query.from_user.id, audit_action, filename))


async def admin_export_full(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    content = with_db(full_user_export_zip)
    await _send_export_document(
        update,
        context,
        filename=f"vordex-user-database-{stamp}.zip",
        content=content,
        caption="📦 خروجی کامل و دسته‌بندی‌شده اطلاعات کاربران",
        audit_action="export_user_database_zip",
    )


async def admin_export_users(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    content = with_db(user_master_csv)
    await _send_export_document(
        update,
        context,
        filename="vordex-users-master.csv",
        content=content,
        caption="👥 خلاصه کامل کاربران و دسته‌بندی‌ها",
        audit_action="export_users_master_csv",
    )


async def admin_export_activity(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    await _send_export_document(
        update,
        context,
        filename="vordex-user-activity.csv",
        content=user_activity_csv(load_db()),
        caption="📋 تاریخچه فعالیت‌های کاربران",
        audit_action="export_user_activity_csv",
    )


async def admin_export_points(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    await _send_export_document(
        update,
        context,
        filename="vordex-points-ledger.csv",
        content=points_ledger_csv(load_db()),
        caption="⭐ دفتر کل امتیازهای دریافتی و خرج‌شده",
        audit_action="export_points_ledger_csv",
    )


async def admin_export_transactions(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EXPORT_CSV):
        return
    await _send_export_document(
        update,
        context,
        filename="vordex-transactions.csv",
        content=transactions_csv(load_db()),
        caption="💳 خروجی تراکنش‌ها و جوایز",
        audit_action="export_transactions_csv",
    )


# ─────────────────────────────── Admin general ────────────────────────────────
def _delegated_admin_text(uid: str, row: dict[str, Any]) -> str:
    permissions = set(row.get("permissions", []))
    enabled = [PERMISSION_LABELS[item] for item in ALL_PERMISSIONS if item in permissions]
    enabled_lines = "\n".join(f"✅ {esc(label)}" for label in enabled) or "❌ هیچ دسترسی فعالی ندارد."
    return (
        "👮 <b>مدیریت دسترسی ادمین</b>\n\n"
        f"آیدی عددی: <code>{esc(uid)}</code>\n"
        f"دسترسی فعال: <b>{len(permissions)} از {len(ALL_PERMISSIONS)}</b>\n\n"
        f"{enabled_lines}\n\n"
        "با دکمه‌های زیر هر دسترسی را مستقل فعال یا غیرفعال کنید."
    )


def _delegated_admin_rows(uid: str, row: dict[str, Any]) -> list[list[InlineKeyboardButton]]:
    permissions = set(row.get("permissions", []))
    permission_buttons = [
        InlineKeyboardButton(
            f"{'✅' if permission in permissions else '❌'} {PERMISSION_SHORT_LABELS[permission]}",
            callback_data=f"admin_perm:{uid}:{permission}",
        )
        for permission in ALL_PERMISSIONS
    ]
    rows = [permission_buttons[index : index + 2] for index in range(0, len(permission_buttons), 2)]
    rows.extend(
        [
            [
                InlineKeyboardButton("✅ فعال‌سازی همه", callback_data=f"admin_perm_all:{uid}:on"),
                InlineKeyboardButton("🚫 لغو همه", callback_data=f"admin_perm_all:{uid}:off"),
            ],
            [InlineKeyboardButton("🗑 حذف کامل ادمین", callback_data=f"admin_remove:{uid}")],
            [InlineKeyboardButton("🔙 فهرست ادمین‌ها", callback_data="a_admins")],
        ]
    )
    return rows


def _delegated_admin_self_edit_error(actor_id: int | str, target_id: int | str) -> str | None:
    if is_admin(actor_id):
        return None
    try:
        if int(actor_id) == int(target_id):
            return "ادمین واگذارشده نمی‌تواند دسترسی‌های خودش را تغییر دهد."
    except (TypeError, ValueError):
        return "آیدی ادمین معتبر نیست."
    return None


async def a_admins(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    admins = delegated_admins(load_db())
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton("➕ افزودن ادمین با آیدی عددی", callback_data="admin_add")]
    ]
    for uid, row in sorted(admins.items(), key=lambda item: int(item[0])):
        count = len(set(row.get("permissions", [])))
        rows.append(
            [InlineKeyboardButton(f"👤 {uid} | {count}/{len(ALL_PERMISSIONS)} دسترسی", callback_data=f"admin_manage:{uid}")]
        )
    rows.append(back("admin_home")[0])
    text = (
        "👮 <b>مدیریت ادمین‌ها و دسترسی‌ها</b>\n\n"
        "ادمین‌های اصلی از متغیر <code>ADMIN_IDS</code> خوانده می‌شوند و از این قسمت حذف نمی‌شوند.\n"
        "برای هر ادمین می‌توانید تمام بخش‌های پنل را جداگانه فعال یا غیرفعال کنید. "
        "مجوز «مدیریت ادمین‌ها» به فرد اجازه می‌دهد برای سایر افراد ادمین بسازد و دسترسی تعیین کند."
    )
    if not admins:
        text += "\n\nهنوز ادمین واگذارشده‌ای ثبت نشده است."
    await edit(query, text, rows)


async def admin_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "آیدی عددی تلگرام فرد را وارد کنید.\n\nنمونه: <code>123456789</code>\nفرد می‌تواند با دستور <code>/id</code> آیدی خود را ببیند.",
        back("a_admins"),
    )
    return ADMIN_ADD_ID


async def admin_add_id_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return ConversationHandler.END
    raw = _ascii_digits(update.effective_message.text or "").strip()
    if not raw.isdigit():
        await reply(update, "❌ آیدی باید فقط شامل عدد باشد. دوباره وارد کنید:", back("a_admins"))
        return ADMIN_ADD_ID
    try:
        uid = normalize_admin_id(raw)
        error = _delegated_admin_self_edit_error(update.effective_user.id, uid)
        if error:
            raise ValueError(error)
        row = with_db(lambda db: upsert_delegated_admin(db, uid, [], update.effective_user.id))
        with_db(lambda db: audit(db, update.effective_user.id, "delegated_admin_add", uid))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}", back("a_admins"))
        return ADMIN_ADD_ID
    await reply(
        update,
        _delegated_admin_text(uid, row) + "\n\nاکنون دسترسی‌های موردنظر را فعال کنید.",
        _delegated_admin_rows(uid, row),
    )
    return ConversationHandler.END


async def admin_manage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    uid = query.data.split(":", 1)[1]
    error = _delegated_admin_self_edit_error(query.from_user.id, uid)
    if error:
        await query.answer(error, show_alert=True)
        return
    row = get_delegated_admin(load_db(), uid)
    if not row:
        await edit(query, "❌ این ادمین پیدا نشد.", back("a_admins"))
        return
    await edit(query, _delegated_admin_text(uid, row), _delegated_admin_rows(uid, row))


async def admin_permission_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    _, uid, permission = query.data.split(":", 2)
    error = _delegated_admin_self_edit_error(query.from_user.id, uid)
    if error:
        await query.answer(error, show_alert=True)
        return
    try:
        row = with_db(lambda db: toggle_permission(db, uid, permission, query.from_user.id))
        with_db(lambda db: audit(db, query.from_user.id, "delegated_admin_permission", f"{uid}:{permission}"))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await edit(query, _delegated_admin_text(uid, row), _delegated_admin_rows(uid, row))


async def admin_permissions_all(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    _, uid, mode = query.data.split(":", 2)
    error = _delegated_admin_self_edit_error(query.from_user.id, uid)
    if error:
        await query.answer(error, show_alert=True)
        return
    if operation_requires_approval(load_db(), "admin_all_permissions"):
        row = with_db(
            lambda db: create_pending_approval(
                db,
                "admin_all_permissions",
                {"uid": uid, "mode": mode},
                query.from_user.id,
                description=f"{'اعطای همه دسترسی‌ها به' if mode == 'on' else 'لغو همه دسترسی‌های'} ادمین {uid}",
            )
        )
        await _notify_pending_approval(context, row)
        await edit(query, "🔐 تغییر همه مجوزها برای تأیید ادمین دوم ارسال شد.", back("a_admins"))
        return
    permissions = ALL_PERMISSIONS if mode == "on" else ()
    try:
        row = with_db(lambda db: set_permissions(db, uid, permissions, query.from_user.id))
        with_db(lambda db: audit(db, query.from_user.id, "delegated_admin_permissions_all", f"{uid}:{mode}"))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await edit(query, _delegated_admin_text(uid, row), _delegated_admin_rows(uid, row))


async def admin_remove(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    uid = query.data.split(":", 1)[1]
    error = _delegated_admin_self_edit_error(query.from_user.id, uid)
    if error:
        await query.answer(error, show_alert=True)
        return
    if operation_requires_approval(load_db(), "admin_remove"):
        row = with_db(
            lambda db: create_pending_approval(
                db,
                "admin_remove",
                {"uid": uid},
                query.from_user.id,
                description=f"حذف کامل دسترسی ادمین {uid}",
            )
        )
        await _notify_pending_approval(context, row)
        await edit(query, "🔐 حذف ادمین برای تأیید ادمین دوم ارسال شد.", back("a_admins"))
        return
    try:
        removed = with_db(lambda db: remove_delegated_admin(db, uid))
        if removed:
            with_db(lambda db: audit(db, query.from_user.id, "delegated_admin_remove", uid))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await edit(query, "✅ دسترسی ادمین به‌طور کامل حذف شد." if removed else "❌ ادمین پیدا نشد.", back("a_admins"))


async def admin_home(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, allow_limited=True):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(query, admin_home_text(query.from_user.id), admin_menu(query.from_user.id))
    return ConversationHandler.END


async def admin_navigation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, allow_limited=True):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    category = str(query.data or "").split(":", 1)[1] if ":" in str(query.data or "") else ""
    granted = _admin_granted_permissions(query.from_user.id)
    if not _admin_category_available(category, granted):
        await query.answer("به این مرکز دسترسی ندارید.", show_alert=True)
        return ConversationHandler.END
    await edit(
        query,
        admin_category_text(category),
        admin_category_menu(category, query.from_user.id),
    )
    return ConversationHandler.END


async def a_pending(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAYMENTS):
        return
    query = update.callback_query
    await query.answer()
    try:
        page = int(query.data.split(":", 1)[1]) if ":" in query.data else 0
    except (TypeError, ValueError):
        page = 0
    page = max(0, page)
    rows_all = [
        item
        for item in reversed(load_db().get("vip_orders", []))
        if isinstance(item, dict) and item.get("status") in {"pending", "approving"}
    ]
    page_size = 10
    max_page = max(0, (len(rows_all) - 1) // page_size)
    page = min(page, max_page)
    pending = rows_all[page * page_size : (page + 1) * page_size]
    if not pending:
        await edit(query, "📥 سفارش معلقی وجود ندارد.", back("admin_home"))
        return
    rows: list[list[InlineKeyboardButton]] = []
    for order in pending:
        state = "🔄" if order.get("status") == "approving" else "📄"
        rows.append(
            [
                InlineKeyboardButton(
                    f"{state} {order.get('order_id')} | {int(order.get('price', 0) or 0):,}",
                    callback_data=f"pending_detail:{order.get('order_id')}:{page}",
                )
            ]
        )
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ قبلی", callback_data=f"a_pending:{page - 1}"))
    if page < max_page:
        nav.append(InlineKeyboardButton("بعدی ▶️", callback_data=f"a_pending:{page + 1}"))
    if nav:
        rows.append(nav)
    rows += back("admin_home")
    await edit(
        query,
        f"📥 <b>پرداخت‌های در حال بررسی</b>\nتعداد کل: {len(rows_all)}\nصفحه {page + 1} از {max_page + 1}",
        rows,
    )


async def pending_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_PAYMENTS):
        return
    query = update.callback_query
    await query.answer()
    parts = query.data.split(":")
    order_id = parts[1] if len(parts) > 1 else ""
    try:
        page = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        page = 0
    order = find_vip_order(load_db(), order_id)
    if not order:
        await query.answer("سفارش پیدا نشد.", show_alert=True)
        return
    caption = _order_caption(order)
    markup = _order_keyboard(order, page=page)
    try:
        if order.get("receipt_file_id"):
            await context.bot.send_photo(
                chat_id=query.message.chat.id,
                photo=order["receipt_file_id"],
                caption=caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        else:
            await context.bot.send_message(
                chat_id=query.message.chat.id,
                text=caption + "\n\nℹ️ این سفارش کوپن ۱۰۰٪ دارد و فیش ندارد.",
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
    except TelegramError:
        logger.exception("Could not display pending order %s", order_id)
        await query.answer("نمایش جزئیات ناموفق بود؛ لاگ سرور را بررسی کنید.", show_alert=True)



def _dashboard_rows(user_id: int | str, current_page: str) -> list[list[InlineKeyboardButton]]:
    labels = [
        ("overview", "📊 خلاصه"),
        ("sales", "💰 فروش"),
        ("users", "👥 کاربران"),
        ("support", "🎫 پشتیبانی"),
        ("signals", "📡 سیگنال"),
        ("system", "⚙️ سیستم"),
    ]
    buttons = [
        InlineKeyboardButton(("✅ " if page == current_page else "") + label, callback_data=f"a_dash:{page}")
        for page, label in labels
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    actions: list[InlineKeyboardButton] = []
    if _has_admin_permission(user_id, PERMISSION_PAYMENTS):
        actions.append(InlineKeyboardButton("📥 پرداخت‌های معلق", callback_data="a_pending"))
    if _has_admin_permission(user_id, PERMISSION_TICKETS):
        actions.append(InlineKeyboardButton("🎫 تیکت‌های باز", callback_data="a_tickets"))
    if actions:
        rows.append(actions[:2])
    actions = []
    if _has_admin_permission(user_id, PERMISSION_PAID_EDUCATION):
        actions.append(InlineKeyboardButton("🎓 پرداخت آموزش", callback_data="a_edu_orders"))
    if _has_admin_permission(user_id, PERMISSION_CRM):
        actions.append(InlineKeyboardButton("🗂 CRM", callback_data="a_crm"))
    if actions:
        rows.append(actions[:2])
    rows.append(
        [
            InlineKeyboardButton("🔄 تازه‌سازی", callback_data=f"a_dash:{current_page}"),
            InlineKeyboardButton("🔙 پنل مدیریت", callback_data="admin_home"),
        ]
    )
    return rows


def _dashboard_text(snapshot: dict[str, Any], page: str) -> str:
    users = snapshot["users"]
    vip = snapshot["vip"]
    sales = snapshot["sales"]
    support = snapshot["support"]
    signals = snapshot["signals"]
    engagement = snapshot["engagement"]
    system = snapshot["system"]

    if page == "sales":
        return (
            "💰 <b>داشبورد فروش و درآمد</b>\n\n"
            "<b>درآمد کل VIP + آموزش</b>\n"
            f"امروز: <b>{sales['total']['today']:,} تومان</b> ({sales['total']['today_count']} پرداخت)\n"
            f"۷ روز: <b>{sales['total']['days_7']:,} تومان</b> ({sales['total']['days_7_count']} پرداخت)\n"
            f"۳۰ روز: <b>{sales['total']['days_30']:,} تومان</b> ({sales['total']['days_30_count']} پرداخت)\n"
            f"کل دوره: <b>{sales['total']['all']:,} تومان</b> ({sales['total']['all_count']} پرداخت)\n\n"
            "<b>تفکیک درآمد</b>\n"
            f"💎 VIP در ۳۰ روز: <b>{sales['vip']['days_30']:,} تومان</b>\n"
            f"🎓 آموزش در ۳۰ روز: <b>{sales['education']['days_30']:,} تومان</b>\n"
            f"📥 سفارش VIP معلق: <b>{vip['pending_orders']}</b>\n"
            f"🎓 پرداخت آموزش معلق: <b>{sales['pending_education']}</b>\n\n"
            "<b>شاخص‌های فروش</b>\n"
            f"نرخ تبدیل به خریدار VIP: <b>{users['conversion_rate']:.1f}٪</b>\n"
            f"نرخ خریدار تکراری: <b>{users['renewal_rate']:.1f}٪</b>\n"
            f"خریداران VIP یکتا: <b>{users['unique_vip_buyers']}</b>\n"
            f"خریداران تکراری: <b>{users['repeat_vip_buyers']}</b>"
        )

    if page == "users":
        total = max(1, int(users["total"]))
        segments = users.get("segments", {})
        return (
            "👥 <b>داشبورد کاربران</b>\n\n"
            f"کل کاربران: <b>{users['total']:,}</b>\n"
            f"کاربر جدید امروز: <b>{users['new_today']}</b>\n"
            f"کاربر جدید ۷ روز: <b>{users['new_7d']}</b>\n"
            f"کاربر جدید ۳۰ روز: <b>{users['new_30d']}</b>\n\n"
            "<b>فعالیت کاربران</b>\n"
            f"فعال در ۲۴ ساعت: <b>{users['active_24h']}</b> ({users['active_24h'] / total * 100:.1f}٪)\n"
            f"فعال در ۷ روز: <b>{users['active_7d']}</b> ({users['active_7d'] / total * 100:.1f}٪)\n"
            f"فعال در ۳۰ روز: <b>{users['active_30d']}</b> ({users['active_30d'] / total * 100:.1f}٪)\n\n"
            "<b>اشتراک و وضعیت</b>\n"
            f"VIP فعال: <b>{vip['active']}</b>\n"
            f"منقضی‌شونده تا ۷ روز: <b>{vip['expiring_7d']}</b>\n"
            f"VIP منقضی: <b>{vip['expired']}</b>\n"
            f"کاربران مسدود: <b>{users['banned']}</b>\n\n"
            "<b>دسته‌بندی مشتریان</b>\n"
            f"خریدار بار اول: <b>{int(segments.get('first_buyer', 0))}</b>\n"
            f"خریدار تکراری: <b>{int(segments.get('repeat_buyer', 0))}</b>\n"
            f"مشتری وفادار: <b>{int(segments.get('loyal_buyer', 0))}</b>\n"
            f"مشتری باارزش: <b>{int(segments.get('high_value', 0))}</b>\n"
            f"خرج‌کننده امتیاز: <b>{int(segments.get('points_spender', 0))}</b>\n"
            f"کاربر غیرفعال: <b>{int(segments.get('inactive_user', 0))}</b>"
        )

    if page == "support":
        return (
            "🎫 <b>داشبورد پشتیبانی و تعامل</b>\n\n"
            f"تیکت باز: <b>{support['open']}</b>\n"
            f"تیکت بدون رسیدگی بیش از ۲۴ ساعت: <b>{support['stale_24h']}</b>\n"
            f"تیکت بسته‌شده در ۷ روز: <b>{support['closed_7d']}</b>\n"
            f"کل تیکت‌ها: <b>{support['total']}</b>\n"
            f"درخواست جایزه معلق: <b>{support['pending_rewards']}</b>\n\n"
            "<b>تعامل کاربران</b>\n"
            f"هشدار قیمت فعال: <b>{engagement['active_price_alerts']}</b>\n"
            f"مأموریت تکمیل‌شده: <b>{engagement['completed_missions']}</b>\n"
            f"جوایز تحویل‌شده: <b>{engagement['delivered_rewards']}</b>\n"
            f"کمپین‌های ۷ روز اخیر: <b>{engagement['broadcasts_7d']}</b>\n"
            f"ارسال موفق کمپین: <b>{engagement['broadcast_sent_7d']}</b>\n"
            f"ارسال ناموفق کمپین: <b>{engagement['broadcast_failed_7d']}</b>"
        )

    if page == "signals":
        return (
            "📡 <b>داشبورد عملکرد سیگنال‌ها</b>\n\n"
            f"کل سیگنال‌ها: <b>{signals['total']}</b>\n"
            f"سیگنال فعال: <b>{signals['active']}</b>\n"
            f"سیگنال نهایی‌شده: <b>{signals['final']}</b>\n"
            f"برد محاسبه‌شده: <b>{signals['wins']}</b>\n"
            f"باخت محاسبه‌شده: <b>{signals['losses']}</b>\n"
            f"نرخ برد: <b>{signals['win_rate']:.1f}٪</b>\n"
            f"مجموع سود/زیان ثبت‌شده: <b>{signals['profit_percent_sum']:+.2f}٪</b>\n\n"
            "ℹ️ نرخ برد فقط از سیگنال‌هایی محاسبه می‌شود که نتیجه قابل تشخیص دارند."
        )

    if page == "system":
        return (
            "⚙️ <b>داشبورد سلامت سیستم</b>\n\n"
            f"نسخه ساختار دیتابیس: <b>{system['database_schema']}</b>\n"
            f"ادمین محدود فعال: <b>{system['delegated_admins']}</b>\n"
            f"عملیات منتظر تأیید دوم: <b>{system['pending_approvals']}</b>\n"
            f"فعالیت ادمین در ۲۴ ساعت: <b>{system['admin_logs_24h']}</b>\n"
            f"آخرین فعالیت مدیریتی: <b>{display_dt(system.get('latest_admin_activity_at'))}</b>\n"
            f"آخرین ارسال همگانی: <b>{display_dt(engagement.get('latest_broadcast_at'))}</b>\n\n"
            f"درس‌ها: <b>{sales['lessons_total']}</b> | پولی: <b>{sales['paid_lessons']}</b>\n"
            f"کد تخفیف فعال: <b>{snapshot['discounts']['active']}</b>\n"
            f"بکاپ موجود: <b>{snapshot['backups']['count']}</b>\n"
            f"آخرین بکاپ: <b>{display_dt(snapshot['backups'].get('latest_at'))}</b>"
        )

    return (
        "📊 <b>داشبورد مدیریت واقعی</b>\n"
        f"آخرین بروزرسانی: <b>{display_dt(snapshot.get('generated_at'))}</b>\n\n"
        "<b>💰 وضعیت مالی</b>\n"
        f"درآمد امروز: <b>{sales['total']['today']:,} تومان</b>\n"
        f"درآمد ۳۰ روز: <b>{sales['total']['days_30']:,} تومان</b>\n"
        f"پرداخت معلق: <b>{vip['pending_orders'] + sales['pending_education']}</b>\n\n"
        "<b>👥 کاربران و VIP</b>\n"
        f"کل کاربران: <b>{users['total']:,}</b> | جدید امروز: <b>{users['new_today']}</b>\n"
        f"فعال ۲۴ ساعت: <b>{users['active_24h']}</b> | فعال ۷ روز: <b>{users['active_7d']}</b>\n"
        f"VIP فعال: <b>{vip['active']}</b> | رو به انقضا: <b>{vip['expiring_7d']}</b>\n"
        f"نرخ تبدیل VIP: <b>{users['conversion_rate']:.1f}٪</b>\n\n"
        "<b>🚨 مرکز اقدام</b>\n"
        f"تیکت باز: <b>{support['open']}</b> | معوق بالای ۲۴ ساعت: <b>{support['stale_24h']}</b>\n"
        f"درخواست جایزه: <b>{support['pending_rewards']}</b>\n"
        f"تأیید دومرحله‌ای معلق: <b>{system['pending_approvals']}</b>\n\n"
        "<b>📡 عملکرد سیگنال</b>\n"
        f"فعال: <b>{signals['active']}</b> | نهایی: <b>{signals['final']}</b> | نرخ برد: <b>{signals['win_rate']:.1f}٪</b>"
    )


def _dashboard_snapshot() -> dict[str, Any]:
    db = load_db()
    snapshot = admin_dashboard_snapshot(db, timezone=SETTINGS.timezone)
    snapshot["discounts"] = {
        "active": sum(
            1
            for row in db.get("discount_codes", {}).values()
            if isinstance(row, dict) and row.get("status") == "active"
        )
    }
    try:
        backups = list_backups(SETTINGS.backup_dir)
        latest_backup = backups[0] if backups else None
        latest_at = datetime.fromtimestamp(latest_backup.stat().st_mtime, tz=UTC).isoformat() if latest_backup else None
    except OSError:
        logger.exception("Could not read backup metadata for dashboard")
        backups = []
        latest_at = None
    snapshot["backups"] = {"count": len(backups), "latest_at": latest_at}
    return snapshot


async def _render_admin_dashboard(query: Any, page: str) -> None:
    allowed_pages = {"overview", "sales", "users", "support", "signals", "system"}
    normalized = page if page in allowed_pages else "overview"
    snapshot = _dashboard_snapshot()
    await edit(query, _dashboard_text(snapshot, normalized), _dashboard_rows(query.from_user.id, normalized))


async def a_dashboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_DASHBOARD):
        return
    query = update.callback_query
    await query.answer()
    await _render_admin_dashboard(query, "overview")


async def admin_dashboard_page(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_DASHBOARD):
        return
    query = update.callback_query
    await query.answer()
    page = query.data.split(":", 1)[1] if ":" in query.data else "overview"
    await _render_admin_dashboard(query, page)


async def a_logs(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_AUDIT_LOGS):
        return
    query = update.callback_query
    await query.answer()
    logs = load_db().get("admin_logs", [])[-15:]
    lines = ["📜 <b>آخرین رویدادهای مدیریتی</b>", ""]
    for item in reversed(logs):
        lines.append(
            f"• {display_dt(item.get('created_at'))} | <code>{esc(item.get('admin_id'))}</code> | {esc(item.get('action'))} | {esc(item.get('details', ''))}"
        )
    if not logs:
        lines.append("لاگی ثبت نشده است.")
    await edit(query, "\n".join(lines), back("admin_home"))


async def a_leaderboard(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_LEADERBOARD):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    top = sorted(db.get("user_points", {}).items(), key=lambda item: (-int(item[1]), item[0]))[:20]
    lines = ["🏆 <b>لیدربورد مدیریتی TOP 20</b>", ""]
    for index, (uid, points) in enumerate(top, start=1):
        user = db.get("users", {}).get(str(uid), {})
        name = user.get("username") or user.get("first_name") or uid
        lines.append(f"{index}. {esc(name)} — <code>{esc(uid)}</code> — <b>{int(points)}</b>")
    if not top:
        lines.append("هنوز امتیازی ثبت نشده است.")
    await edit(query, "\n".join(lines), back("admin_home"))


async def a_contest_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CONTEST_STATS):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    price_contests = db.get("contests", [])
    chart = db.get("chart_contest", {})
    candle = db.get("candle_contest", {})
    total_price_participants = sum(len(item.get("participants", {})) for item in price_contests)
    await edit(
        query,
        "📊 <b>آمار مسابقات</b>\n\n"
        f"🎯 مسابقات قیمت: <b>{len(price_contests)}</b>\n"
        f"👥 مجموع شرکت قیمت: <b>{total_price_participants}</b>\n"
        f"📊 وضعیت چارت: <b>{esc(chart.get('status', 'ندارد'))}</b> — {len(chart.get('answers', {}))} پاسخ\n"
        f"🕯 وضعیت کندل: <b>{esc(candle.get('status', 'ندارد'))}</b> — {len(candle.get('answers', {}))} پاسخ",
        back("admin_home"),
    )


async def a_reward_requests(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_REWARD_REQUESTS):
        return
    query = update.callback_query
    await query.answer()
    requests = [item for item in reversed(load_db().get("reward_requests", [])) if item.get("status") == "pending"][:30]
    if not requests:
        await edit(query, "🎁 درخواست جایزه معلقی وجود ندارد.", back("admin_home"))
        return
    rows = [
        [InlineKeyboardButton(f"✅ #{item['id']} | {item['reward_name']} | {item['user_id']}", callback_data=f"reward_done:{item['id']}")]
        for item in requests
    ]
    rows += back("admin_home")
    await edit(query, "🎁 <b>درخواست‌های جایزه</b>", rows)


async def reward_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_REWARD_REQUESTS):
        return
    query = update.callback_query
    await query.answer()
    try:
        request_id = int(query.data.split(":", 1)[1])
    except ValueError:
        await query.answer("شناسه نامعتبر است.", show_alert=True)
        return

    def done(db: dict):
        item = next((item for item in db.get("reward_requests", []) if int(item.get("id", -1)) == request_id), None)
        if not item or item.get("status") != "pending":
            return None
        item.update({"status": "completed", "completed_at": utc_iso(), "completed_by": query.from_user.id})
        update_reward_status(db, request_id, "delivered")
        audit(db, query.from_user.id, "reward_completed", str(request_id))
        return dict(item)

    item = with_db(done)
    if not item:
        await query.answer("درخواست قبلاً پردازش شده است.", show_alert=True)
        return
    try:
        await context.bot.send_message(int(item["user_id"]), f"✅ درخواست جایزه «{item['reward_name']}» توسط ادمین انجام شد.")
    except TelegramError:
        logger.exception("Could not notify reward user")
    await edit(query, "✅ درخواست جایزه انجام‌شده ثبت شد.", back("a_reward_requests"))


# ───────────────────────────── Admin VIP settings ─────────────────────────────
async def a_vip_settings(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_SETTINGS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    settings = load_db().get("vip_settings", {})
    rows = [
        [InlineKeyboardButton("💰 تغییر قیمت", callback_data="vip_field:price")],
        [InlineKeyboardButton("💳 تغییر شماره کارت", callback_data="vip_field:card_number")],
        [InlineKeyboardButton("👤 تغییر نام صاحب کارت", callback_data="vip_field:owner_name")],
        [InlineKeyboardButton("🗓 تغییر مدت اشتراک", callback_data="vip_field:duration_days")],
        back("admin_home")[0],
    ]
    await edit(
        query,
        "💳 <b>تنظیمات VIP</b>\n\n"
        f"💰 قیمت: <b>{int(settings.get('price', 0)):,}</b> تومان\n"
        f"💳 کارت: <code>{esc(settings.get('card_number') or '—')}</code>\n"
        f"👤 نام: <b>{esc(settings.get('owner_name') or '—')}</b>\n"
        f"🗓 مدت: <b>{int(settings.get('duration_days', 30))} روز</b>",
        rows,
    )
    return VIP_FIELD_VALUE


async def vip_field_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_SETTINGS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    field = query.data.split(":", 1)[1]
    if field not in {"price", "card_number", "owner_name", "duration_days"}:
        await query.answer("فیلد نامعتبر است.", show_alert=True)
        return ConversationHandler.END
    context.user_data["vip_field"] = field
    prompts = {
        "price": "💰 قیمت جدید را به تومان وارد کنید:",
        "card_number": "💳 شماره کارت جدید را وارد کنید:",
        "owner_name": "👤 نام صاحب کارت را وارد کنید:",
        "duration_days": "🗓 تعداد روز اشتراک را وارد کنید:",
    }
    await edit(query, prompts[field], back("a_vip_settings"))
    return VIP_FIELD_VALUE


async def vip_field_value(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_SETTINGS):
        return ConversationHandler.END
    field = context.user_data.get("vip_field")
    raw = (update.message.text or "").strip()
    if field not in {"price", "card_number", "owner_name", "duration_days"}:
        await reply(update, "❌ ابتدا یک فیلد را از پنل انتخاب کنید.")
        return ConversationHandler.END
    try:
        if field == "price":
            value: Any = parse_positive_int(_ascii_digits(raw), maximum=10_000_000_000)
        elif field == "duration_days":
            value = parse_positive_int(_ascii_digits(raw), maximum=3650)
        elif field == "card_number":
            value = _normalize_card_number(raw)
        else:
            if not 2 <= len(raw) <= 60 or any(ord(char) < 32 for char in raw):
                raise ValueError("نام صاحب کارت باید بین ۲ تا ۶۰ کاراکتر معتبر باشد.")
            value = raw
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return VIP_FIELD_VALUE

    def mutate(db: dict) -> None:
        db.setdefault("vip_settings", {})[field] = value
        safe_detail = f"{field}=updated" if field in {"card_number", "owner_name"} else f"{field}={value}"
        audit(db, update.effective_user.id, "vip_setting", safe_detail)

    with_db(mutate)
    context.user_data.pop("vip_field", None)
    await reply(update, "✅ تنظیمات ذخیره شد.", [[InlineKeyboardButton("🔙 تنظیمات VIP", callback_data="a_vip_settings")]])
    return ConversationHandler.END



# ───────────────────────────── Admin discounts ────────────────────────────────
def _discount_stock_text(db: dict[str, Any]) -> str:
    stock = discount_stock_snapshot(db)
    return " | ".join(f"{tier}٪: {stock[tier]}" for tier in DISCOUNT_TIERS)


async def a_disc(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return
    query = update.callback_query
    await query.answer()
    with_db(ensure_discount_system)
    db = load_db()
    rows = [
        [InlineKeyboardButton("📦 شارژ موجودی کدها", callback_data="disc_create")],
        [InlineKeyboardButton("📤 ارسال کد به کاربر", callback_data="disc_send")],
        [InlineKeyboardButton("🎲 ارسال رندوم به چند کاربر", callback_data="disc_random")],
        [InlineKeyboardButton("📋 موجودی و آخرین کدها", callback_data="disc_list")],
        back("admin_home")[0],
    ]
    await edit(
        query,
        "🎟 <b>مدیریت کدهای تخفیف</b>\n\n"
        "پنج دسته ثابت فعال هستند: ۱۰، ۲۰، ۳۰، ۴۰ و ۵۰ درصد.\n"
        f"📦 موجودی فعلی: <code>{_discount_stock_text(db)}</code>",
        rows,
    )
    return ConversationHandler.END


async def disc_create_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    stock = discount_stock_snapshot(load_db())
    rows = [
        [InlineKeyboardButton(f"{tier}٪ — موجودی {stock[tier]}", callback_data=f"disc_percent:{tier}")]
        for tier in DISCOUNT_TIERS
    ]
    rows.append(back("a_disc")[0])
    await edit(query, "دسته را انتخاب کنید. پس از تأیید، ۵ کد جدید به موجودی آن دسته اضافه می‌شود:", rows)
    return DISC_PERCENT


async def disc_percent_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    percent = int(query.data.split(":", 1)[1])
    rows = [
        [InlineKeyboardButton("✅ تأیید و ساخت ۵ کد", callback_data=f"disc_refill_do:{percent}")],
        [InlineKeyboardButton("❌ انصراف", callback_data="a_disc")],
    ]
    await edit(query, f"۵ کد جدید برای دسته <b>{percent}٪</b> ساخته شود؟", rows)
    return DISC_PERCENT


async def disc_refill_do(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    percent = int(query.data.split(":", 1)[1])

    def refill(db: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[int, int]]:
        created = refill_discount_pool(db, percent, count=5)
        audit(db, query.from_user.id, "discount_pool_refill", f"{percent}% x5")
        return created, discount_stock_snapshot(db)

    created, stock = with_db(refill)
    codes = "\n".join(f"<code>{esc(item['code'])}</code>" for item in created)
    await edit(
        query,
        f"✅ پنج کد {percent}٪ ساخته شد.\n\n{codes}\n\n📦 موجودی جدید: <b>{stock[percent]}</b>",
        back("a_disc"),
    )
    return ConversationHandler.END


async def disc_send_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "👤 آیدی عددی یا نام کاربری کاربر را بفرستید.\n\n"
        "نمونه: <code>123456789</code> یا <code>@username</code>\n"
        "برای ارسال با نام کاربری، کاربر باید حداقل یک‌بار ربات را Start کرده باشد.",
        back("a_disc"),
    )
    return DISC_SEND_UID


async def disc_send_uid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    try:
        uid = resolve_registered_user_id(load_db(), update.effective_message.text)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return DISC_SEND_UID
    context.user_data["disc_target_uid"] = uid
    stock = discount_stock_snapshot(load_db())
    rows = [
        [InlineKeyboardButton(f"{tier}٪ — موجودی {stock[tier]}", callback_data=f"disc_send_percent:{tier}")]
        for tier in DISCOUNT_TIERS
    ]
    rows.append(back("a_disc")[0])
    await reply(update, f"کاربر <code>{uid}</code> انتخاب شد. درصد را انتخاب کنید:", rows)
    return DISC_SEND_PERCENT


async def disc_send_percent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("disc_target_uid")
    if not uid:
        await query.answer("شناسه کاربر موجود نیست؛ دوباره شروع کنید.", show_alert=True)
        return ConversationHandler.END
    percent = int(query.data.split(":", 1)[1])

    def assign(db: dict[str, Any]) -> tuple[dict[str, Any], bool, int]:
        item, auto_created = assign_discount_from_pool(
            db,
            percent,
            uid,
            issued_via=f"admin:{query.from_user.id}",
            allow_auto_create=True,
        )
        remaining = discount_stock_snapshot(db)[percent]
        record_user_reward(
            db,
            uid,
            f"کد تخفیف {percent}٪",
            reward_type="discount",
            detail=item["code"],
            source="admin_discount",
            status="delivered",
            reference_id=item["code"],
        )
        audit(db, query.from_user.id, "send_discount", f"{item['code']}->{uid}")
        return item, auto_created, remaining

    item, auto_created, remaining = with_db(assign)
    try:
        await context.bot.send_message(
            uid,
            f"🎟 کد تخفیف اختصاصی <b>{percent}٪</b> شما:\n<code>{item['code']}</code>\n"
            f"مهلت: {display_dt(item['expires_at'])}",
            parse_mode=ParseMode.HTML,
        )
    except TelegramError:
        logger.exception("Could not send discount to user %s", uid)
        with_db(lambda db: (return_discount_to_pool(db, item["code"], uid), update_reward_status(db, item["code"], "cancelled")))
        await edit(
            query,
            "⚠️ ارسال تلگرام ناموفق بود و کد دوباره به موجودی برگشت. "
            "کاربر باید ابتدا ربات را Start کند.",
            back("a_disc"),
        )
        return ConversationHandler.END
    source_note = "\nℹ️ موجودی خالی بود و ربات یک کد جدید ساخت." if auto_created else ""
    await edit(
        query,
        f"✅ کد <code>{item['code']}</code> برای کاربر <code>{uid}</code> ارسال شد.\n"
        f"📦 موجودی باقی‌مانده دسته {percent}٪: <b>{remaining}</b>{source_note}",
        back("a_disc"),
    )
    context.user_data.pop("disc_target_uid", None)
    return ConversationHandler.END



async def disc_random_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    stock = discount_stock_snapshot(load_db())
    rows = [[InlineKeyboardButton(f"{tier}٪ — موجودی {stock[tier]}", callback_data=f"disc_random_percent:{tier}")] for tier in DISCOUNT_TIERS]
    rows.append(back("a_disc")[0])
    await edit(query, "🎲 دسته تخفیف برای ارسال تصادفی را انتخاب کنید:", rows)
    return DISC_RANDOM_PERCENT


async def disc_random_percent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["disc_random_percent"] = int(query.data.split(":", 1)[1])
    eligible = len(random_reward_recipients(load_db(), 10_000))
    await edit(query, f"تعداد برندگان را وارد کنید. کاربران واجد شرایط: <b>{eligible}</b>\nحداکثر ۱۰۰ نفر.", back("a_disc"))
    return DISC_RANDOM_COUNT


async def disc_random_count(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return ConversationHandler.END
    try:
        count = int((update.effective_message.text or "").strip())
        if not 1 <= count <= 100:
            raise ValueError("تعداد باید بین ۱ تا ۱۰۰ باشد")
        percent = int(context.user_data["disc_random_percent"])
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return DISC_RANDOM_COUNT
    recipients = random_reward_recipients(load_db(), count)
    if not recipients:
        await reply(update, "❌ کاربر واجد شرایطی وجود ندارد.", back("a_disc"))
        return ConversationHandler.END
    sent: list[int] = []
    failed: list[int] = []
    for uid in recipients:
        def assign(db: dict[str, Any], user_id: int = uid):
            item, _ = assign_discount_from_pool(db, percent, user_id, issued_via=f"random:{update.effective_user.id}", allow_auto_create=True)
            record_user_reward(
                db,
                user_id,
                f"کد تخفیف تصادفی {percent}٪",
                reward_type="discount",
                detail=item["code"],
                source="admin_random_discount",
                status="delivered",
                reference_id=item["code"],
            )
            return item
        item = with_db(assign)
        try:
            await context.bot.send_message(
                uid,
                f"🎉 شما به‌صورت تصادفی برنده کد تخفیف <b>{percent}٪</b> شدید!\n<code>{item['code']}</code>\nمهلت: {display_dt(item['expires_at'])}",
                parse_mode=ParseMode.HTML,
            )
            sent.append(uid)
        except TelegramError:
            failed.append(uid)
            with_db(lambda db, code=item["code"], user_id=uid: (return_discount_to_pool(db, code, user_id), update_reward_status(db, code, "cancelled")))
        await asyncio.sleep(0.05)
    with_db(lambda db: audit(db, update.effective_user.id, "random_discount", f"{percent}%:{len(sent)}/{len(failed)}"))
    context.user_data.pop("disc_random_percent", None)
    await reply(
        update,
        f"✅ قرعه‌کشی کد تخفیف تمام شد.\nارسال موفق: <b>{len(sent)}</b>\nارسال ناموفق: <b>{len(failed)}</b>",
        back("a_disc"),
    )
    return ConversationHandler.END


async def disc_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_DISCOUNTS):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    codes = list(db.get("discount_codes", {}).values())
    codes.sort(key=lambda item: item.get("created_at", ""), reverse=True)
    lines = [
        "📋 <b>موجودی کدهای تخفیف</b>",
        f"<code>{_discount_stock_text(db)}</code>",
        "",
        "<b>آخرین کدها</b>",
    ]
    for item in codes[:30]:
        lines.append(
            f"• <code>{esc(item.get('code'))}</code> | {int(item.get('percent', 0))}٪ | "
            f"{esc(item.get('status'))} | کاربر: <code>{esc(item.get('assigned_to') or 'موجودی')}</code>"
        )
    if not codes:
        lines.append("کدی وجود ندارد.")
    await edit(query, "\n".join(lines), back("a_disc"))


# ───────────────────────────── Admin education ────────────────────────────────
async def a_edu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("➕ افزودن درس", callback_data="lesson_add")],
        [InlineKeyboardButton("📋 فهرست و حذف", callback_data="lesson_list")],
        back("admin_home")[0],
    ]
    await edit(query, "📚 <b>مدیریت آموزش</b>", rows)
    return ConversationHandler.END


async def lesson_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_EDUCATION):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "درس را با این قالب در یک پیام ارسال کنید:\n"
        "<code>دسته | عنوان | free/paid | قیمت | متن درس</code>\n\n"
        "برای درس رایگان مقدار <code>free | 0</code> و برای درس پولی مثلاً <code>paid | 250000</code> وارد کنید.",
        back("a_edu"),
    )
    return LESSON_INPUT


async def lesson_add_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_EDUCATION):
        return ConversationHandler.END
    parts = [part.strip() for part in (update.message.text or "").split("|", 4)]
    if len(parts) != 5 or parts[2].lower() not in {"free", "paid"}:
        await reply(
            update,
            "❌ قالب صحیح نیست. مثال:\n<code>مقدماتی | مدیریت ریسک | paid | 250000 | متن کامل درس</code>",
        )
        return LESSON_INPUT
    category, title, access_type, price_raw, text = parts
    try:
        price = max(0, int(price_raw.replace(",", "")))
    except ValueError:
        await reply(update, "❌ قیمت باید عدد باشد.")
        return LESSON_INPUT
    access_type = access_type.lower()
    if access_type == "paid" and price <= 0:
        await reply(update, "❌ برای آموزش پولی قیمت بیشتر از صفر وارد کنید.")
        return LESSON_INPUT
    if not category or not title or not text:
        await reply(update, "❌ دسته، عنوان و متن نباید خالی باشند.")
        return LESSON_INPUT

    def add(db: dict[str, Any]):
        lesson = {
            "id": next_id(db, "lesson"),
            "category": category[:80],
            "title": title[:150],
            "access_type": access_type,
            "price": price if access_type == "paid" else 0,
            "vip": False,
            "text": text[:50_000],
            "views": 0,
            "created_at": utc_iso(),
        }
        db.setdefault("lessons", []).append(lesson)
        audit(db, update.effective_user.id, "lesson_add", str(lesson["id"]))
        return lesson

    lesson = with_db(add)
    kind = "پولی" if lesson["access_type"] == "paid" else "رایگان"
    await reply(
        update,
        f"✅ درس <b>{esc(lesson['title'])}</b> به‌صورت <b>{kind}</b> با شناسه <code>{lesson['id']}</code> ثبت شد.",
        [[InlineKeyboardButton("🔙 آموزش", callback_data="a_edu")]],
    )
    return ConversationHandler.END


async def lesson_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    lessons = load_db().get("lessons", [])
    if not lessons:
        await edit(query, "درسی ثبت نشده است.", back("a_edu"))
        return
    rows = [
        [InlineKeyboardButton(f"🗑 #{item['id']} | {item['title']}", callback_data=f"lesson_delete:{item['id']}")] for item in lessons[-40:]
    ]
    rows += back("a_edu")
    await edit(query, "📋 برای حذف، درس را انتخاب کنید:", rows)


async def lesson_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_EDUCATION):
        return
    query = update.callback_query
    await query.answer()
    try:
        lesson_id = int(query.data.split(":", 1)[1])
    except ValueError:
        return

    def delete(db: dict) -> bool:
        before = len(db.get("lessons", []))
        db["lessons"] = [item for item in db.get("lessons", []) if int(item.get("id", -1)) != lesson_id]
        changed = len(db["lessons"]) != before
        if changed:
            audit(db, query.from_user.id, "lesson_delete", str(lesson_id))
        return changed

    changed = with_db(delete)
    await edit(query, "✅ درس حذف شد." if changed else "❌ درس پیدا نشد.", back("lesson_list"))


# ───────────────────────────── Admin missions ─────────────────────────────────
async def a_missions(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return
    query = update.callback_query
    await query.answer()
    missions = load_db().get("missions", [])
    lines = ["✅ <b>مدیریت مأموریت‌ها</b>", ""]
    for item in missions:
        lines.append(
            f"#{item.get('id')} — {esc(item.get('title'))} | {int(item.get('reward', 0))} امتیاز | <code>{esc(item.get('event'))}</code>"
        )
    rows = [
        [InlineKeyboardButton("➕ افزودن", callback_data="mission_add")],
        [InlineKeyboardButton("🎁 تکمیل دستی برای کاربر", callback_data="mission_manual")],
        [InlineKeyboardButton("🗑 حذف", callback_data="mission_delete_menu")],
        back("admin_home")[0],
    ]
    await edit(query, "\n".join(lines), rows)
    return ConversationHandler.END


async def mission_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "مأموریت را با قالب زیر ارسال کنید:\n"
        "<code>عنوان | امتیاز | event</code>\n\n"
        "eventهای خودکار: <code>risk_calculator</code>، <code>join_chart_contest</code>، <code>win_contest</code>\n"
        "برای مأموریت نمایشی از <code>manual</code> استفاده کنید.",
        back("a_missions"),
    )
    return MISSION_INPUT


async def mission_add_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return ConversationHandler.END
    parts = [part.strip() for part in (update.message.text or "").split("|", 2)]
    if len(parts) != 3:
        await reply(update, "❌ قالب صحیح نیست.")
        return MISSION_INPUT
    title, reward_raw, event = parts
    try:
        reward = parse_positive_int(reward_raw, maximum=100_000)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return MISSION_INPUT
    allowed = {"risk_calculator", "join_chart_contest", "win_contest", "manual"}
    if event not in allowed:
        await reply(update, "❌ event معتبر نیست.")
        return MISSION_INPUT

    def add(db: dict):
        item = {"id": next_id(db, "mission"), "title": title[:150], "reward": reward, "event": event, "created_at": utc_iso()}
        db.setdefault("missions", []).append(item)
        audit(db, update.effective_user.id, "mission_add", str(item["id"]))
        return item

    item = with_db(add)
    await reply(update, f"✅ مأموریت #{item['id']} ثبت شد.", [[InlineKeyboardButton("🔙 مأموریت‌ها", callback_data="a_missions")]])
    return ConversationHandler.END


async def mission_manual_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(query, "شناسه عددی کاربر را وارد کنید:", back("a_missions"))
    return MISSION_MANUAL_UID


async def mission_manual_uid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return ConversationHandler.END
    try:
        uid = parse_positive_int(update.message.text)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return MISSION_MANUAL_UID
    context.user_data["mission_manual_uid"] = uid
    manual = [item for item in load_db().get("missions", []) if item.get("event") == "manual"]
    if not manual:
        await reply(update, "❌ مأموریت manual ثبت نشده است.", back("a_missions"))
        return ConversationHandler.END
    rows = [[InlineKeyboardButton(f"#{item['id']} | {item['title']}", callback_data=f"mission_manual_id:{item['id']}")] for item in manual[:40]]
    rows += back("a_missions")
    await reply(update, "مأموریت دستی را انتخاب کنید:", rows)
    return MISSION_MANUAL_ID


async def mission_manual_complete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("mission_manual_uid")
    try:
        mission_id = int(query.data.split(":", 1)[1])
    except (ValueError, IndexError):
        await query.answer("مأموریت نامعتبر است.", show_alert=True)
        return ConversationHandler.END

    def complete(db: dict) -> tuple[dict | None, bool]:
        mission = next((item for item in db.get("missions", []) if int(item.get("id", -1)) == mission_id and item.get("event") == "manual"), None)
        if not mission:
            return None, False
        changed = complete_mission(db, uid, mission)
        if changed:
            audit(db, query.from_user.id, "mission_manual_complete", f"{uid}/{mission_id}")
        return dict(mission), changed

    mission, changed = with_db(complete)
    if not mission:
        await query.answer("مأموریت پیدا نشد.", show_alert=True)
        return ConversationHandler.END
    if not changed:
        await edit(query, "⚠️ این مأموریت قبلاً برای کاربر تکمیل شده است.", back("a_missions"))
        return ConversationHandler.END
    try:
        await context.bot.send_message(int(uid), f"🎁 مأموریت «{mission['title']}» برای شما تکمیل شد و {int(mission.get('reward', 0))} امتیاز گرفتید.")
    except TelegramError:
        logger.info("Could not notify manual mission user %s", uid)
    await edit(query, "✅ مأموریت دستی تکمیل و امتیاز ثبت شد.", back("a_missions"))
    return ConversationHandler.END


async def mission_delete_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return
    query = update.callback_query
    await query.answer()
    missions = load_db().get("missions", [])
    rows = [[InlineKeyboardButton(f"🗑 #{item['id']} | {item['title']}", callback_data=f"mission_delete:{item['id']}")] for item in missions]
    rows += back("a_missions")
    await edit(query, "مأموریت موردنظر را انتخاب کنید:", rows)


async def mission_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_MISSIONS):
        return
    query = update.callback_query
    await query.answer()
    mission_id = int(query.data.split(":", 1)[1])

    def delete(db: dict) -> bool:
        before = len(db.get("missions", []))
        db["missions"] = [item for item in db.get("missions", []) if int(item.get("id", -1)) != mission_id]
        changed = before != len(db["missions"])
        if changed:
            audit(db, query.from_user.id, "mission_delete", str(mission_id))
        return changed

    await edit(query, "✅ حذف شد." if with_db(delete) else "❌ پیدا نشد.", back("a_missions"))


# ───────────────────────────── Admin VIP extension ────────────────────────────
async def a_vip_ext(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_EXTENSION):
        return
    query = update.callback_query
    await query.answer()
    rows = [
        [InlineKeyboardButton("👤 تمدید یک کاربر", callback_data="vip_extend_one")],
        [InlineKeyboardButton("👥 تمدید همه VIPهای فعال", callback_data="vip_extend_all")],
        back("admin_home")[0],
    ]
    await edit(query, "👑 <b>تمدید اشتراک VIP</b>", rows)
    return ConversationHandler.END


async def vip_extend_one_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_EXTENSION):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["vip_extend_all"] = False
    await edit(query, "شناسه عددی کاربر را وارد کنید:", back("a_vip_ext"))
    return VIP_EXT_UID


async def vip_extend_all_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_EXTENSION):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["vip_extend_all"] = True
    rows = [[InlineKeyboardButton(f"{days} روز", callback_data=f"vip_days:{days}") for days in (7, 15, 30, 90)], back("a_vip_ext")[0]]
    await edit(query, "مدت تمدید همه کاربران فعال را انتخاب کنید:", rows)
    return VIP_EXT_DAYS


async def vip_extend_uid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_EXTENSION):
        return ConversationHandler.END
    try:
        uid = parse_positive_int(update.message.text)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return VIP_EXT_UID
    context.user_data["vip_extend_uid"] = uid
    rows = [[InlineKeyboardButton(f"{days} روز", callback_data=f"vip_days:{days}") for days in (7, 15, 30, 90)]]
    await reply(update, "مدت تمدید را انتخاب کنید:", rows)
    return VIP_EXT_DAYS


async def vip_extend_days(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_VIP_EXTENSION):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    days = int(query.data.split(":", 1)[1])
    extend_all = bool(context.user_data.get("vip_extend_all"))

    if extend_all:
        if operation_requires_approval(load_db(), "bulk_vip_extension"):
            row = with_db(
                lambda db: create_pending_approval(
                    db,
                    "bulk_vip_extension",
                    {"days": days},
                    query.from_user.id,
                    description=f"تمدید همه VIPهای فعال به مدت {days} روز",
                )
            )
            await _notify_pending_approval(context, row)
            await edit(query, "🔐 تمدید گروهی برای تأیید ادمین دوم ارسال شد.", back("a_vip_ext"))
            return ConversationHandler.END

        def extend(db: dict):
            count = 0
            for uid in list(db.get("vip_users", {})):
                if is_vip(db, uid):
                    activate_vip(db, uid, days)
                    count += 1
            audit(db, query.from_user.id, "vip_extend_all", f"{days}d/{count}")
            return count

        count = with_db(extend)
        await edit(query, f"✅ {count} کاربر فعال، {days} روز تمدید شدند.", back("a_vip_ext"))
        return ConversationHandler.END

    uid = context.user_data.get("vip_extend_uid")
    if not uid:
        await query.answer("شناسه کاربر مشخص نیست.", show_alert=True)
        return ConversationHandler.END

    snapshot = load_db()
    if str(uid) not in snapshot.get("users", {}) and str(uid) not in snapshot.get("vip_users", {}):
        await query.answer("کاربر در دیتابیس پیدا نشد.", show_alert=True)
        return ConversationHandler.END
    expiry = projected_vip_expiry(snapshot, uid, days)

    invite_link: str | None = None
    try:
        # Access must be ready before committing the extension. This prevents an
        # active VIP record without a usable way to enter the private channel.
        invite_link = await restore_vip_channel_access(context.bot, int(uid), utc_iso(expiry))
    except TelegramError:
        logger.exception("Could not prepare channel access for VIP extension %s", uid)
        await edit(
            query,
            "❌ تمدید ثبت نشد؛ ساخت لینک ورود یا دسترسی کانال ناموفق بود. دسترسی‌های ربات را بررسی و دوباره تلاش کنید.",
            back("a_vip_ext"),
        )
        return ConversationHandler.END

    def commit_extension(db: dict):
        if str(uid) not in db.get("users", {}) and str(uid) not in db.get("vip_users", {}):
            return None
        record = activate_vip(
            db,
            uid,
            days,
            invite_link=invite_link,
            fixed_expires_at=expiry,
        )
        audit(db, query.from_user.id, "vip_extend_one", f"{uid}/{days}d")
        return record

    try:
        record = with_db(commit_extension)
    except Exception:
        logger.exception("Could not commit VIP extension for %s", uid)
        record = None

    if not record:
        try:
            if invite_link:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_link,
                )
        except TelegramError:
            logger.warning("Could not revoke unused extension invite for %s", uid)
        await edit(query, "❌ ثبت نهایی تمدید انجام نشد؛ هیچ تغییری در اشتراک ثبت نشد.", back("a_vip_ext"))
        return ConversationHandler.END

    user_text = (
        f"✅ اشتراک VIP شما {days} روز تمدید شد. پایان جدید: {display_dt(record['expires_at'])}"
        f"\n🔗 لینک ورود جدید: {invite_link}"
    )
    try:
        await context.bot.send_message(uid, user_text)
    except TelegramError:
        logger.info("Could not notify extended VIP %s", uid)
    await edit(
        query,
        f"✅ کاربر <code>{uid}</code> تا {display_dt(record['expires_at'])} تمدید شد و لینک جدید ساخته شد.",
        back("a_vip_ext"),
    )
    return ConversationHandler.END


# ───────────────────────────── Admin contests ─────────────────────────────────
def _contest_reward_settings(db: dict[str, Any] | None = None) -> dict[str, int]:
    source = (db or load_db()).setdefault("settings", {}).setdefault("contestRewards", {})
    defaults = {"price": 5, "chart": 5, "candle1": 5, "candle2": 3, "candle3": 1}
    result: dict[str, int] = {}
    for key, default in defaults.items():
        try:
            result[key] = min(100_000, max(0, int(source.get(key, default))))
        except (TypeError, ValueError):
            result[key] = default
    return result


def _save_contest_rewards(db: dict[str, Any], values: dict[str, int]) -> dict[str, int]:
    normalized = {key: min(100_000, max(0, int(value))) for key, value in values.items()}
    db.setdefault("settings", {})["contestRewards"] = normalized
    return normalized


async def a_contest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    price = with_db(get_unsettled_price_contest)
    chart = db.get("chart_contest", {})
    candle = db.get("candle_contest", {})
    rewards = _contest_reward_settings(db)
    text = (
        "🎯 <b>مدیریت مسابقات</b>\n\n"
        f"قیمت: <b>{esc(price.get('status') if price else 'ندارد')}</b> | جایزه: {rewards['price']}\n"
        f"چارت: <b>{esc(chart.get('status', 'ندارد'))}</b> | جایزه: {rewards['chart']}\n"
        f"کندل: <b>{esc(candle.get('status', 'ندارد'))}</b> | رتبه‌ها: "
        f"{rewards['candle1']}/{rewards['candle2']}/{rewards['candle3']}"
    )
    rows = [
        [
            InlineKeyboardButton("▶️ شروع قیمت", callback_data="price_contest_start"),
            InlineKeyboardButton("⏹ پایان قیمت", callback_data="price_contest_end"),
        ],
        [
            InlineKeyboardButton("▶️ شروع چارت", callback_data="chart_contest_start"),
            InlineKeyboardButton("⏹ پایان چارت", callback_data="chart_contest_end"),
        ],
        [
            InlineKeyboardButton("▶️ شروع کندل", callback_data="candle_contest_start"),
            InlineKeyboardButton("⏹ پایان کندل", callback_data="candle_contest_end"),
        ],
        [InlineKeyboardButton("🎖 تنظیم امتیاز مسابقه‌ها", callback_data="contest_rewards_set")],
        back("admin_home")[0],
    ]
    await edit(query, text, rows)
    return ConversationHandler.END


async def contest_rewards_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    rewards = _contest_reward_settings()
    await edit(
        query,
        "🎖 <b>تنظیم امتیاز مسابقه‌ها</b>\n\n"
        "پنج عدد را به این ترتیب ارسال کنید:\n"
        "قیمت | چارت | کندل رتبه اول | رتبه دوم | رتبه سوم\n\n"
        f"مقادیر فعلی: <code>{rewards['price']} | {rewards['chart']} | {rewards['candle1']} | {rewards['candle2']} | {rewards['candle3']}</code>",
        back("a_contest"),
    )
    return CONTEST_REWARD_INPUT


async def contest_rewards_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    parts = [item for item in re.split(r"[,|/\s]+", update.effective_message.text.strip()) if item]
    if len(parts) != 5:
        await reply(update, "❌ دقیقاً پنج عدد بفرستید. مثال: <code>10 | 8 | 10 | 5 | 2</code>")
        return CONTEST_REWARD_INPUT
    try:
        values = [int(item) for item in parts]
    except ValueError:
        await reply(update, "❌ همه مقادیر باید عدد صحیح باشند.")
        return CONTEST_REWARD_INPUT
    if any(value < 0 or value > 100_000 for value in values):
        await reply(update, "❌ هر امتیاز باید بین صفر تا ۱۰۰٬۰۰۰ باشد.")
        return CONTEST_REWARD_INPUT
    payload = dict(zip(("price", "chart", "candle1", "candle2", "candle3"), values, strict=True))
    saved = with_db(lambda db: _save_contest_rewards(db, payload))
    with_db(lambda db: audit(db, update.effective_user.id, "contest_rewards_update", str(saved)))
    await reply(
        update,
        "✅ امتیاز مسابقه‌ها ذخیره شد. این مقادیر برای مسابقه‌های جدید استفاده می‌شوند.",
        [[InlineKeyboardButton("🔙 مسابقه‌ها", callback_data="a_contest")]],
    )
    return ConversationHandler.END


def _contest_duration_rows(prefix: str) -> list[list[InlineKeyboardButton]]:
    values = [(30, "۳۰ دقیقه"), (60, "۱ ساعت"), (360, "۶ ساعت"), (1440, "۲۴ ساعت")]
    default = SETTINGS.default_contest_duration_minutes
    if default not in {item[0] for item in values}:
        values.append((default, f"پیش‌فرض ({default} دقیقه)"))
    return [
        [InlineKeyboardButton(label, callback_data=f"{prefix}:{minutes}") for minutes, label in values[:2]],
        [InlineKeyboardButton(label, callback_data=f"{prefix}:{minutes}") for minutes, label in values[2:]],
        back("a_contest")[0],
    ]


async def price_contest_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    if with_db(get_unsettled_price_contest):
        await query.answer("یک مسابقه قیمت تسویه‌نشده وجود دارد.", show_alert=True)
        return ConversationHandler.END
    rows = [[InlineKeyboardButton(symbol, callback_data=f"pc_symbol:{symbol}")] for symbol in SYMBOLS]
    rows += back("a_contest")
    await edit(query, "نماد مسابقه را انتخاب کنید:", rows)
    return PRICE_CONTEST_SYMBOL


async def price_contest_symbol(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["price_contest"] = {"symbol": query.data.split(":", 1)[1], "question": "", "photo_file_id": None}
    rows = [[InlineKeyboardButton("⏭ بدون رسانه و سؤال", callback_data="pc_media_skip")], back("a_contest")[0]]
    await edit(query, "در صورت نیاز عکس مسابقه را با سؤال در کپشن ارسال کنید؛ یا فقط سؤال متنی بفرستید.", rows)
    return PRICE_CONTEST_MEDIA


async def price_contest_media(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    data = context.user_data.get("price_contest")
    if not data:
        await reply(update, "❌ فرایند مسابقه منقضی شده است.")
        return ConversationHandler.END
    if update.message.photo:
        data["photo_file_id"] = update.message.photo[-1].file_id
        data["question"] = (update.message.caption or "").strip()[:500]
    else:
        data["question"] = (update.message.text or "").strip()[:500]
    await reply(update, "مدت مسابقه را انتخاب کنید:", _duration_rows("pc_duration"))
    return PRICE_CONTEST_DURATION


async def price_contest_media_skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(query, "مدت مسابقه را انتخاب کنید:", _duration_rows("pc_duration"))
    return PRICE_CONTEST_DURATION


def _duration_rows(prefix: str) -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("۱ ساعت", callback_data=f"{prefix}:60"),
            InlineKeyboardButton("۶ ساعت", callback_data=f"{prefix}:360"),
            InlineKeyboardButton("۲۴ ساعت", callback_data=f"{prefix}:1440"),
        ],
        back("a_contest")[0],
    ]


async def price_contest_duration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    duration = int(query.data.split(":", 1)[1])
    data = context.user_data.get("price_contest") or {}
    try:
        contest = with_db(
            lambda db: start_price_contest(
                db,
                data["symbol"],
                duration,
                question=data.get("question", ""),
                photo_file_id=data.get("photo_file_id"),
                reward_points=_contest_reward_settings(db)["price"],
            )
        )
    except (ValueError, KeyError) as exc:
        await edit(query, f"❌ {esc(exc)}", back("a_contest"))
        return ConversationHandler.END
    with_db(lambda db: audit(db, query.from_user.id, "price_contest_start", contest["id"]))
    context.user_data.pop("price_contest", None)
    await edit(
        query,
        f"✅ مسابقه {esc(contest['symbol'])} تا {display_dt(contest['ends_at'])} شروع شد. "
        f"جایزه برنده: {int(contest.get('reward_points', 5))} امتیاز.",
        back("a_contest"),
    )
    return ConversationHandler.END


async def price_contest_end(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    contest = with_db(get_unsettled_price_contest)
    if not contest:
        await query.answer("مسابقه تسویه‌نشده‌ای وجود ندارد.", show_alert=True)
        return ConversationHandler.END
    await edit(query, f"قیمت نهایی <b>{esc(contest.get('symbol'))}</b> را وارد کنید:", back("a_contest"))
    return PRICE_CONTEST_FINAL


async def price_contest_final(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    try:
        final_price = parse_finite_float(update.message.text, positive=True)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return PRICE_CONTEST_FINAL
    contest, results = with_db(lambda db: end_price_contest(db, final_price))
    if not contest:
        await reply(update, "❌ مسابقه‌ای برای پایان وجود ندارد.")
        return ConversationHandler.END
    winners = [item for item in results if item.get("points")]
    with_db(
        lambda db: [
            record_user_reward(
                db,
                winner["uid"],
                "جایزه مسابقه قیمت",
                reward_type="points",
                detail=f"{winner['points']} امتیاز",
                source="contest:price",
                reference_id=contest["id"],
            )
            for winner in winners
        ]
    )
    for winner in winners:
        try:
            await context.bot.send_message(int(winner["uid"]), f"🏆 شما برنده مسابقه قیمت شدید و {winner['points']} امتیاز دریافت کردید.")
        except TelegramError:
            logger.info("Could not notify price contest winner %s", winner["uid"])
    with_db(lambda db: audit(db, update.effective_user.id, "price_contest_end", contest["id"]))
    lines = [f"✅ مسابقه با قیمت <b>{final_price}</b> پایان یافت.", f"شرکت‌کننده: {len(results)}"]
    for row in results[:5]:
        lines.append(f"#{row['rank']} | <code>{row['uid']}</code> | {row['guess']} | اختلاف {row['diff']:.6f} | +{row['points']}")
    await reply(update, "\n".join(lines), [[InlineKeyboardButton("🔙 مسابقات", callback_data="a_contest")]])
    return ConversationHandler.END


async def chart_contest_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    existing = load_db().get("chart_contest", {})
    if existing.get("status") in {"active", "awaiting_result"}:
        await query.answer("مسابقه چارت تسویه‌نشده وجود دارد.", show_alert=True)
        return ConversationHandler.END
    await edit(
        query, "عکس چارت را با سؤال در کپشن ارسال کنید؛ یا سؤال را فقط به‌صورت متن بفرستید.", back("a_contest")
    )
    return CHART_CONTEST_INPUT


async def chart_contest_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    photo_id = update.message.photo[-1].file_id if update.message.photo else None
    question = (update.message.caption if update.message.photo else update.message.text) or "جهت بعدی بازار؟"
    context.user_data["chart_contest"] = {"question": question[:500], "photo_file_id": photo_id}
    await reply(update, "مدت مسابقه چارت را انتخاب کنید:", _contest_duration_rows("chart_duration"))
    return CHART_CONTEST_DURATION


async def chart_contest_duration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    data = context.user_data.get("chart_contest")
    if not data:
        await query.answer("اطلاعات مسابقه منقضی شده است.", show_alert=True)
        return ConversationHandler.END
    try:
        minutes = int(query.data.split(":", 1)[1])
        contest = with_db(
            lambda db: start_chart_contest(
                db,
                data["question"],
                data.get("photo_file_id"),
                minutes,
                _contest_reward_settings(db)["chart"],
            )
        )
    except (ValueError, KeyError) as exc:
        await query.answer(str(exc), show_alert=True)
        return ConversationHandler.END
    with_db(lambda db: audit(db, query.from_user.id, "chart_contest_start", f"{contest['id']}:{minutes}m"))
    context.user_data.pop("chart_contest", None)
    await edit(
        query,
        f"✅ مسابقه چارت تا {display_dt(contest['ends_at'])} شروع شد. "
        f"امتیاز هر برنده: {int(contest.get('reward_points', 5))}.",
        back("a_contest"),
    )
    return ConversationHandler.END


async def chart_contest_end(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    contest = load_db().get("chart_contest", {})
    if contest.get("status") not in {"active", "awaiting_result"}:
        await query.answer("مسابقه تسویه‌نشده‌ای وجود ندارد.", show_alert=True)
        return ConversationHandler.END
    rows = [
        [
            InlineKeyboardButton("📈 UP", callback_data="chart_final:UP"),
            InlineKeyboardButton("📉 DOWN", callback_data="chart_final:DOWN"),
            InlineKeyboardButton("➡️ FLAT", callback_data="chart_final:FLAT"),
        ],
        back("a_contest")[0],
    ]
    await edit(query, "پاسخ صحیح را انتخاب کنید:", rows)
    return CHART_CONTEST_FINAL


async def chart_contest_final(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    answer = query.data.split(":", 1)[1]
    try:
        contest, winners = with_db(lambda db: end_chart_contest(db, answer))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return CHART_CONTEST_FINAL
    if not contest:
        await query.answer("مسابقه‌ای وجود ندارد.", show_alert=True)
        return ConversationHandler.END
    with_db(
        lambda db: [
            record_user_reward(
                db,
                uid,
                "جایزه مسابقه چارت",
                reward_type="points",
                detail=f"{int(contest.get('reward_points', 5))} امتیاز",
                source="contest:chart",
                reference_id=contest["id"],
            )
            for uid in winners
        ]
    )
    for uid in winners:
        try:
            await context.bot.send_message(
                int(uid),
                f"🏆 پاسخ مسابقه چارت شما صحیح بود و {int(contest.get('reward_points', 5))} امتیاز دریافت کردید.",
            )
        except TelegramError:
            logger.info("Could not notify chart winner %s", uid)
    with_db(lambda db: audit(db, query.from_user.id, "chart_contest_end", f"{contest['id']}:{answer}"))
    await edit(query, f"✅ مسابقه با پاسخ <b>{answer}</b> پایان یافت. برندگان: <b>{len(winners)}</b>", back("a_contest"))
    return ConversationHandler.END


async def candle_contest_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    existing = load_db().get("candle_contest", {})
    if existing.get("status") in {"active", "awaiting_result"}:
        await query.answer("مسابقه کندل تسویه‌نشده وجود دارد.", show_alert=True)
        return ConversationHandler.END
    await edit(query, "مدت مسابقه کندل را انتخاب کنید:", _contest_duration_rows("candle_duration"))
    return CANDLE_CONTEST_DURATION


async def candle_contest_duration(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    try:
        minutes = int(query.data.split(":", 1)[1])
        contest = with_db(
            lambda db: start_candle_contest(
                db,
                minutes,
                {
                    1: _contest_reward_settings(db)["candle1"],
                    2: _contest_reward_settings(db)["candle2"],
                    3: _contest_reward_settings(db)["candle3"],
                },
            )
        )
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return ConversationHandler.END
    with_db(lambda db: audit(db, query.from_user.id, "candle_contest_start", f"{contest['id']}:{minutes}m"))
    rewards = contest.get("reward_by_rank", {})
    await edit(
        query,
        f"✅ مسابقه کندل تا {display_dt(contest['ends_at'])} فعال شد. "
        f"امتیاز رتبه‌ها: {rewards.get('1', 0)}/{rewards.get('2', 0)}/{rewards.get('3', 0)}.",
        back("a_contest"),
    )
    return ConversationHandler.END


async def candle_contest_end(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    contest = load_db().get("candle_contest", {})
    if contest.get("status") not in {"active", "awaiting_result"}:
        await query.answer("مسابقه تسویه‌نشده‌ای وجود ندارد.", show_alert=True)
        return ConversationHandler.END
    await edit(query, "قیمت نهایی بسته‌شدن کندل را وارد کنید:", back("a_contest"))
    return CANDLE_CONTEST_FINAL


async def candle_contest_final(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CONTESTS):
        return ConversationHandler.END
    try:
        final_price = parse_finite_float(update.message.text, positive=True)
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CANDLE_CONTEST_FINAL
    contest, results = with_db(lambda db: end_candle_contest(db, final_price))
    if not contest:
        await reply(update, "❌ مسابقه‌ای وجود ندارد.")
        return ConversationHandler.END
    with_db(
        lambda db: [
            record_user_reward(
                db,
                row["uid"],
                f"رتبه {row['rank']} مسابقه کندل",
                reward_type="points",
                detail=f"{row['points']} امتیاز",
                source="contest:candle",
                reference_id=contest["id"],
            )
            for row in results[:3]
            if int(row.get("points", 0) or 0) > 0
        ]
    )
    for row in results[:3]:
        try:
            await context.bot.send_message(int(row["uid"]), f"🏆 رتبه {row['rank']} مسابقه کندل؛ {row['points']} امتیاز دریافت کردید.")
        except TelegramError:
            logger.info("Could not notify candle winner %s", row["uid"])
    with_db(lambda db: audit(db, update.effective_user.id, "candle_contest_end", contest["id"]))
    lines = [f"✅ مسابقه کندل با قیمت {final_price} پایان یافت."]
    for row in results[:5]:
        lines.append(f"#{row['rank']} | <code>{row['uid']}</code> | {row['guess']} | +{row['points']}")
    await reply(update, "\n".join(lines), [[InlineKeyboardButton("🔙 مسابقات", callback_data="a_contest")]])
    return ConversationHandler.END


# ───────────────────────────── Admin signal flow ──────────────────────────────
async def a_signal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    rows = [[InlineKeyboardButton(symbol, callback_data=f"sig_symbol:{symbol}")] for symbol in SYMBOLS]
    rows.append([InlineKeyboardButton("✏️ وارد کردن نماد دلخواه", callback_data="sig_symbol:manual")])
    rows += back("admin_home")
    await edit(query, "📡 نماد سیگنال را انتخاب کنید یا نماد بروکر را دقیقاً وارد کنید:", rows)
    return SIG_SYMBOL


def _signal_side_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [InlineKeyboardButton("🟢 BUY", callback_data="sig_side:buy"), InlineKeyboardButton("🔴 SELL", callback_data="sig_side:sell")],
        back("a_signal")[0],
    ]


async def signal_symbol(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    value = query.data.split(":", 1)[1]
    if value == "manual":
        context.user_data.pop("signal", None)
        await edit(
            query,
            "✏️ نماد را دقیقاً مطابق نام بروکر وارد کنید؛ مثال: <code>XAUUSD</code>، <code>BTCUSDT</code> یا <code>NAS100.cash</code>",
            back("a_signal"),
        )
        return SIG_SYMBOL

    from modules.signal import normalize_signal_symbol

    context.user_data["signal"] = {"symbol": normalize_signal_symbol(value)}
    await edit(query, "نوع سیگنال را انتخاب کنید:", _signal_side_rows())
    return SIG_TYPE


async def signal_symbol_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    from modules.signal import normalize_signal_symbol

    try:
        symbol = normalize_signal_symbol(update.message.text or "")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_SYMBOL
    context.user_data["signal"] = {"symbol": symbol}
    await reply(update, f"✅ نماد ثبت شد: <code>{esc(symbol)}</code>\nنوع سیگنال را انتخاب کنید:", _signal_side_rows())
    return SIG_TYPE


async def signal_side(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    context.user_data["signal"]["side"] = query.data.split(":", 1)[1]
    await edit(query, "📍 قیمت ورود را وارد کنید:", back("a_signal"))
    return SIG_ENTRY


async def signal_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    from modules.signal import normalize_signal_price

    try:
        value = normalize_signal_price(update.message.text or "", "قیمت ورود")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_ENTRY
    context.user_data["signal"]["entry"] = value
    await reply(update, "🎯 اهداف را با کاما جدا کنید؛ مثال: <code>1920, 1925, 1930</code>")
    return SIG_TP


async def signal_targets(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    values = [part.strip() for part in (update.message.text or "").split(",") if part.strip()]
    if not 1 <= len(values) <= 10:
        await reply(update, "❌ بین ۱ تا ۱۰ هدف وارد کنید.")
        return SIG_TP
    from modules.signal import normalize_signal_price, validate_signal_targets

    try:
        values = [normalize_signal_price(value, f"هدف {index}") for index, value in enumerate(values, start=1)]
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_TP

    data = context.user_data.get("signal", {})
    try:
        validate_signal_targets(data.get("entry", ""), values, data.get("side", ""))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}\nاهداف را دوباره وارد کنید:")
        return SIG_TP
    context.user_data["signal"]["targets"] = values
    await reply(update, "🛑 حد ضرر را وارد کنید:")
    return SIG_SL


async def signal_stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    from modules.signal import normalize_signal_price, validate_signal_stop

    try:
        value = normalize_signal_price(update.message.text or "", "حد ضرر")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_SL

    data = context.user_data.get("signal", {})
    try:
        validate_signal_stop(data.get("entry", ""), value, data.get("side", ""))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}\nحد ضرر را دوباره وارد کنید:")
        return SIG_SL
    context.user_data["signal"]["stop"] = value
    rows = [
        [
            InlineKeyboardButton("۰.۵٪", callback_data="sig_risk:0.5"),
            InlineKeyboardButton("۱٪", callback_data="sig_risk:1"),
            InlineKeyboardButton("۲٪", callback_data="sig_risk:2"),
        ],
        [InlineKeyboardButton("✏️ دستی", callback_data="sig_risk:manual")],
    ]
    await reply(update, "⚡ درصد ریسک را انتخاب کنید:", rows)
    return SIG_RISK


async def signal_risk_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    value = query.data.split(":", 1)[1]
    if value == "manual":
        await edit(query, "درصد ریسک را وارد کنید؛ حداکثر ۲۰:", back("a_signal"))
        return SIG_RISK
    context.user_data["signal"]["risk"] = value
    await edit(query, "⏱ تایم‌فریم را وارد کنید؛ مثال: <code>15M</code>، <code>1H</code> یا <code>4H</code>", back("a_signal"))
    return SIG_TIMEFRAME


async def signal_risk_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    from modules.signal import normalize_signal_risk

    try:
        value = normalize_signal_risk(update.message.text or "")
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_RISK
    context.user_data["signal"]["risk"] = value
    await reply(update, "⏱ تایم‌فریم را وارد کنید؛ مثال: <code>15M</code>، <code>1H</code> یا <code>4H</code>", back("a_signal"))
    return SIG_TIMEFRAME



async def signal_timeframe(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    value = (update.effective_message.text or "").strip().upper()
    if not 1 <= len(value) <= 10:
        await reply(update, "❌ تایم‌فریم باید ۱ تا ۱۰ کاراکتر باشد.")
        return SIG_TIMEFRAME
    context.user_data["signal"]["timeframe"] = value
    await reply(update, "📊 نوع تحلیل را وارد کنید؛ مثال: <code>TECHNICAL</code>، <code>FUNDAMENTAL</code> یا <code>HYBRID</code>")
    return SIG_ANALYSIS


async def signal_analysis(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    value = (update.effective_message.text or "").strip().upper()
    if not 2 <= len(value) <= 18:
        await reply(update, "❌ نوع تحلیل باید ۲ تا ۱۸ کاراکتر باشد.")
        return SIG_ANALYSIS
    context.user_data["signal"]["analysis"] = value
    await reply(update, "⚡ نوسان بازار را وارد کنید؛ مثال: <code>LOW</code>، <code>MEDIUM</code> یا <code>HIGH</code>")
    return SIG_VOLATILITY


async def signal_volatility(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    value = (update.effective_message.text or "").strip().upper()
    if not 2 <= len(value) <= 12:
        await reply(update, "❌ نوسان باید ۲ تا ۱۲ کاراکتر باشد.")
        return SIG_VOLATILITY
    context.user_data["signal"]["volatility"] = value
    await reply(update, "🧭 استراتژی را وارد کنید؛ مثال: <code>TREND FOLLOWING</code> یا <code>BREAKOUT</code>")
    return SIG_STRATEGY


async def signal_strategy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    value = (update.effective_message.text or "").strip().upper()
    if not 2 <= len(value) <= 22:
        await reply(update, "❌ استراتژی باید ۲ تا ۲۲ کاراکتر باشد.")
        return SIG_STRATEGY
    context.user_data["signal"]["strategy"] = value
    await reply(update, "💎 میزان اطمینان را وارد کنید؛ مثال: <code>MEDIUM</code> یا <code>HIGH</code>")
    return SIG_CONFIDENCE


async def signal_confidence(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    value = (update.effective_message.text or "").strip().upper()
    if not 2 <= len(value) <= 12:
        await reply(update, "❌ میزان اطمینان باید ۲ تا ۱۲ کاراکتر باشد.")
        return SIG_CONFIDENCE
    context.user_data["signal"]["confidence"] = value
    await reply(update, "📝 حداکثر سه نکته را با علامت <code>|</code> جدا کنید. برای بدون توضیح، <code>-</code> بفرستید.")
    return SIG_NOTES


async def signal_notes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    raw = (update.effective_message.text or "").strip()
    notes = [] if raw == "-" else [part.strip()[:180] for part in raw.split("|") if part.strip()][:3]
    context.user_data["signal"]["notes"] = notes
    await reply(update, "مقصد ارسال را انتخاب کنید:", _signal_target_rows())
    return SIG_TARGET


def _signal_target_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("📢 عمومی", callback_data="sig_target:public"),
            InlineKeyboardButton("🔒 خصوصی", callback_data="sig_target:private"),
            InlineKeyboardButton("🔁 هر دو", callback_data="sig_target:both"),
        ],
        back("a_signal")[0],
    ]


def _signal_preview_text(data: dict[str, Any], target: str) -> str:
    destination = {"public": "📢 کانال عمومی", "private": "🔒 کانال VIP", "both": "🔁 هر دو کانال"}.get(target, target)
    targets = "\n".join(
        f"🎯 TP{index}: <code>{esc(value)}</code>" for index, value in enumerate(data.get("targets", []), start=1)
    )
    side = str(data.get("side") or "").upper()
    return (
        "👁 <b>پیش‌نمایش نهایی سیگنال</b>\n\n"
        f"مقصد: <b>{destination}</b>\n"
        f"نماد: <b>{esc(data.get('symbol'))}</b>\n"
        f"نوع: <b>{esc(side)}</b>\n"
        f"📍 Entry: <code>{esc(data.get('entry'))}</code>\n"
        f"{targets}\n"
        f"🛑 SL: <code>{esc(data.get('stop'))}</code>\n"
        f"⚡ Risk: <b>{esc(data.get('risk'))}%</b>\n"
        f"⏱ Timeframe: <b>{esc(data.get('timeframe', '1H'))}</b>\n"
        f"📊 Analysis: <b>{esc(data.get('analysis', 'TECHNICAL'))}</b>\n\n"
        "شماره سیگنال هنگام انتشار قطعی تخصیص داده می‌شود."
    )


def _signal_preview_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("✅ انتشار الآن", callback_data="sig_publish_now"),
            InlineKeyboardButton("🕒 زمان‌بندی", callback_data="sig_schedule_start"),
        ],
        [
            InlineKeyboardButton("🎯 تغییر مقصد", callback_data="sig_preview_target"),
            InlineKeyboardButton("❌ لغو", callback_data="a_signal"),
        ],
    ]


async def _publish_signal_payload(
    bot,
    data: dict[str, Any],
    target: str,
    admin_id: int | str,
    *,
    scheduled_id: int | None = None,
) -> tuple[dict[str, Any], list[str]]:
    from modules.signal import create_signal_async, send_signal_with_receipts

    identity = with_db(reserve_signal_identity)
    signal_id = int(identity["id"])
    display_number = int(identity["display_number"])
    cycle_id = int(identity["cycle_id"])
    try:
        signal = await create_signal_async(
            data["symbol"],
            data["entry"],
            list(data["targets"]),
            data["stop"],
            data["side"],
            data["risk"],
            brand_handle=SETTINGS.signal_brand_handle,
            timeframe=data.get("timeframe", "1H"),
            analysis=data.get("analysis", "TECHNICAL"),
            volatility=data.get("volatility", "MEDIUM"),
            strategy=data.get("strategy", "TREND FOLLOWING"),
            confidence=data.get("confidence", "HIGH"),
            notes=data.get("notes") or [],
            signal_id=display_number,
        )
    except Exception:
        with_db(lambda db: release_reserved_signal_number(db, identity))
        raise
    try:
        errors, deliveries = await send_signal_with_receipts(
            bot,
            signal,
            target,
            SETTINGS.public_channel_id,
            SETTINGS.private_channel_id,
        )
    except Exception:
        with_db(lambda db: release_reserved_signal_number(db, identity))
        raise

    def store(db: dict[str, Any]) -> dict[str, Any]:
        requested_channels = [name for name in ("public", "private") if target in {name, "both"}]
        failed_channels = set()
        if any(str(item).startswith("عمومی:") for item in errors):
            failed_channels.add("public")
        if any(str(item).startswith("خصوصی:") for item in errors):
            failed_channels.add("private")
        delivered_channels = [name for name in requested_channels if name not in failed_channels]
        record = register_signal_record(
            db,
            {
                **data,
                "id": signal_id,
                "display_number": display_number,
                "cycle_id": cycle_id,
                "target": target,
                "requested_channels": requested_channels,
                "delivered_channels": delivered_channels,
                "created_at": utc_iso(),
                "admin_id": int(admin_id) if str(admin_id).isdigit() else str(admin_id),
                "errors": list(errors),
                "deliveries": deliveries,
                "lifecycle_history": [],
                "highest_target_hit": 0,
                "scheduled_id": scheduled_id,
            },
        )
        audit(db, admin_id, "send_signal", f"{record['id']}:{data['symbol']}:{target}")
        return record

    stored = with_db(store)
    await _sync_signal_live_status(bot, stored, create_if_missing=True)
    await _sync_smart_pin(bot)
    return stored, errors


async def signal_target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    target = query.data.split(":", 1)[1]
    data = context.user_data.get("signal")
    if not data:
        await query.answer("اطلاعات سیگنال منقضی شده است.", show_alert=True)
        return ConversationHandler.END
    context.user_data["signal_target"] = target
    await edit(query, _signal_preview_text(data, target), _signal_preview_rows())
    return SIG_TARGET


async def signal_preview_target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(query, "مقصد ارسال را انتخاب کنید:", _signal_target_rows())
    return SIG_TARGET


async def signal_publish_now(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer("در حال ساخت و انتشار…")
    data = context.user_data.get("signal")
    target = context.user_data.get("signal_target")
    if not data or target not in {"public", "private", "both"}:
        await edit(query, "❌ اطلاعات پیش‌نمایش منقضی شده است؛ سیگنال را دوباره بسازید.", back("a_signal"))
        return ConversationHandler.END
    try:
        record, errors = await _publish_signal_payload(context.bot, data, target, query.from_user.id)
    except Exception:
        logger.exception("Signal generation failed")
        await edit(query, "❌ ساخت یا ارسال سیگنال انجام نشد. جزئیات در لاگ ثبت شد.", back("admin_home"))
        return ConversationHandler.END
    context.user_data.pop("signal", None)
    context.user_data.pop("signal_target", None)
    if errors:
        text = (
            f"⚠️ سیگنال <code>{signal_reference(signal_display_number(record))}</code> ثبت شد اما بخشی از ارسال ناموفق بود:\n"
            + "\n".join(esc(item) for item in errors)
        )
    else:
        text = (
            "✅ سیگنال با موفقیت منتشر شد.\n"
            f"شناسه پیگیری: <code>{signal_reference(signal_display_number(record))}</code>\n\n"
            "پیام وضعیت زنده زیر سیگنال ساخته شد و از این پس همان پیام بروزرسانی می‌شود."
        )
    await edit(query, text, [[InlineKeyboardButton("📡 مدیریت سیگنال", callback_data=f"sig_result_view:{record['id']}")], *back("a_channel_center")])
    return ConversationHandler.END


async def signal_schedule_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    if not context.user_data.get("signal") or not context.user_data.get("signal_target"):
        await edit(query, "❌ اطلاعات سیگنال منقضی شده است.", back("a_signal"))
        return ConversationHandler.END
    await edit(
        query,
        "🕒 <b>زمان انتشار را وارد کنید</b>\n\n"
        "قالب کامل: <code>2026-06-27 18:30</code>\n"
        "یا فقط ساعت: <code>18:30</code>؛ اگر ساعت گذشته باشد برای فردا تنظیم می‌شود.\n"
        f"منطقه زمانی: <b>{esc(SETTINGS.timezone)}</b>",
        back("a_signal"),
    )
    return SIG_SCHEDULE_TIME


async def signal_schedule_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNALS):
        return ConversationHandler.END
    data = context.user_data.get("signal")
    target = context.user_data.get("signal_target")
    if not data or target not in {"public", "private", "both"}:
        await reply(update, "❌ اطلاعات سیگنال منقضی شده است.", back("a_signal"))
        return ConversationHandler.END
    try:
        run_at = parse_schedule_time(update.effective_message.text or "", timezone=SETTINGS.timezone)
        row = with_db(
            lambda db: schedule_signal(
                db,
                payload=data,
                target=target,
                run_at=run_at,
                admin_id=update.effective_user.id,
            )
        )
        with_db(lambda db: audit(db, update.effective_user.id, "schedule_signal", f"{row['id']}:{row['run_at']}"))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIG_SCHEDULE_TIME
    context.user_data.pop("signal", None)
    context.user_data.pop("signal_target", None)
    await reply(
        update,
        "✅ سیگنال زمان‌بندی شد.\n"
        f"شناسه زمان‌بندی: <code>Q-{row['id']}</code>\n"
        f"زمان اجرا: <b>{display_dt(row['run_at'])}</b>",
        [[InlineKeyboardButton("🕒 صف زمان‌بندی", callback_data="channel_schedules")], *back("a_channel_center")],
    )
    return ConversationHandler.END



async def a_signal_results(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    signals = [
        row
        for row in reversed(load_db().get("signals", []))
        if isinstance(row, dict) and str(row.get("id", "")).isdigit()
    ]
    open_rows = [row for row in signals if str(row.get("status", "open")) not in FINAL_SIGNAL_STATUSES][:20]
    closed_rows = [row for row in signals if str(row.get("status", "open")) in FINAL_SIGNAL_STATUSES][:10]
    rows: list[list[InlineKeyboardButton]] = []
    for row in open_rows:
        rows.append([
            InlineKeyboardButton(
                f"#{signal_display_number(row)} | {row.get('symbol')} | {signal_status_label(str(row.get('status', 'open')))}",
                callback_data=f"sig_result_view:{row.get('id')}",
            )
        ])
    if closed_rows:
        rows.append([InlineKeyboardButton("— آخرین برآیندهای ثبت‌شده —", callback_data="sig_results_noop")])
    for row in closed_rows:
        result_label = signal_status_label(str(row.get("status")))
        rows.append([
            InlineKeyboardButton(
                f"#{signal_display_number(row)} | {row.get('symbol')} | {result_label}",
                callback_data=f"sig_result_view:{row.get('id')}",
            )
        ])
    rows.extend([
        [InlineKeyboardButton("📊 آمار کانال عمومی", callback_data="sig_stats:public"), InlineKeyboardButton("🔒 آمار کانال خصوصی", callback_data="sig_stats:private")],
        [InlineKeyboardButton("🏅 رتبه‌بندی تحلیل‌گران", callback_data="sig_analysts"), InlineKeyboardButton("🤖 ردیابی خودکار", callback_data="sig_tracking")],
        back("admin_home")[0],
    ])
    text = "📈 <b>نتایج سیگنال‌ها</b>\nسیگنال‌های باز را انتخاب و نتیجه نهایی را ثبت کنید."
    if not open_rows:
        text += "\n\nسیگنال بازی وجود ندارد."
    await edit(query, text, rows)


async def signal_results_noop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()


def _signal_management_rows(row: dict[str, Any]) -> list[list[InlineKeyboardButton]]:
    signal_id = int(row.get("id", 0) or 0)
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("📍 ورود انجام شد", callback_data=f"sig_lifecycle:{signal_id}:entry_hit"),
            InlineKeyboardButton("🟦 ریسک‌فری", callback_data=f"sig_lifecycle:{signal_id}:breakeven"),
        ]
    ]
    targets = list(row.get("targets", []))[:10]
    target_buttons = [
        InlineKeyboardButton(f"🎯 TP{index}", callback_data=f"sig_lifecycle:{signal_id}:tp{index}")
        for index, _ in enumerate(targets, start=1)
    ]
    rows.extend([target_buttons[index : index + 3] for index in range(0, len(target_buttons), 3)])
    rows.extend(
        [
            [
                InlineKeyboardButton("✂️ بستن بخشی", callback_data=f"sig_lifecycle:{signal_id}:partial_close"),
                InlineKeyboardButton("✋ بستن دستی", callback_data=f"sig_lifecycle:{signal_id}:manual_close"),
            ],
            [
                InlineKeyboardButton("🛑 استاپ", callback_data=f"sig_lifecycle:{signal_id}:stop"),
                InlineKeyboardButton("🚫 ورود نداد", callback_data=f"sig_lifecycle:{signal_id}:no_entry"),
                InlineKeyboardButton("❌ لغو", callback_data=f"sig_lifecycle:{signal_id}:cancelled"),
            ],
            [
                InlineKeyboardButton("✏️ ویرایش سیگنال", callback_data=f"sig_edit_menu:{signal_id}"),
                InlineKeyboardButton("📐 ثبت درصد و R/R", callback_data=f"sig_metrics:{signal_id}"),
            ],
        ]
    )
    if str(row.get("status") or "open") != "open":
        rows.append([InlineKeyboardButton("🔄 ری‌استارت کامل نتیجه", callback_data=f"sig_result_reset:{signal_id}")])
    rows.append(back("a_signal_results")[0])
    return rows


def _signal_current_text(row: dict[str, Any]) -> str:
    side = str(row.get("side", "")).upper()
    label = "🟢 BUY" if side == "BUY" else "🔴 SELL"
    targets = "\n".join(
        f"🎯 TP{index}: <code>{esc(value)}</code>" for index, value in enumerate(row.get("targets", []), start=1)
    )
    update_note = f"\n\n📝 بروزرسانی: {esc(row.get('update_note'))}" if row.get("update_note") else ""
    status = signal_status_label(str(row.get("status") or "open"))
    return (
        f"<b>{label} SIGNAL</b>\n"
        f"🆔 شناسه سیگنال: <code>{signal_reference(signal_display_number(row))}</code>\n\n"
        f"📌 <b>{esc(row.get('symbol'))}</b>\n"
        f"📍 Entry: <code>{esc(row.get('entry'))}</code>\n"
        f"{targets}\n"
        f"🛑 SL: <code>{esc(row.get('stop'))}</code>\n"
        f"⚡ Risk: <b>{esc(row.get('risk'))}%</b>\n"
        f"⏱ Timeframe: <b>{esc(row.get('timeframe', '1H'))}</b>\n"
        f"📌 وضعیت: <b>{esc(status)}</b>{update_note}\n\n"
        "<i>مدیریت سرمایه را رعایت کنید.</i>"
    )


def _signal_destination_chat_ids(row: dict[str, Any]) -> list[int]:
    chats = {
        int(item["chat_id"])
        for item in row.get("deliveries", [])
        if isinstance(item, dict) and str(item.get("chat_id", "")).lstrip("-").isdigit()
    }
    if chats:
        return sorted(chats)
    channels = row.get("delivered_channels")
    selected = set(channels) if isinstance(channels, list) else {
        name for name in ("public", "private") if row.get("target") in {name, "both"}
    }
    if "public" in selected and SETTINGS.public_channel_id:
        chats.add(int(SETTINGS.public_channel_id))
    if "private" in selected and SETTINGS.private_channel_id:
        chats.add(int(SETTINGS.private_channel_id))
    return sorted(chats)


async def _refresh_signal_channel_messages(bot, row: dict[str, Any], *, rebuild_media: bool = False) -> int:
    errors = 0
    text = _signal_current_text(row)
    image_path: str | None = None
    if rebuild_media and any(
        isinstance(item, dict) and item.get("message_type") == "photo" for item in row.get("deliveries", [])
    ):
        try:
            from modules.signal import create_signal_async

            rendered = await create_signal_async(
                str(row.get("symbol") or ""),
                str(row.get("entry") or ""),
                [str(value) for value in row.get("targets", [])],
                str(row.get("stop") or ""),
                str(row.get("side") or ""),
                str(row.get("risk") or "1"),
                brand_handle=SETTINGS.signal_brand_handle,
                timeframe=str(row.get("timeframe") or "1H"),
                analysis=str(row.get("analysis") or "TECHNICAL"),
                volatility=str(row.get("volatility") or "MEDIUM"),
                strategy=str(row.get("strategy") or "TREND FOLLOWING"),
                confidence=str(row.get("confidence") or "HIGH"),
                notes=list(row.get("notes") or []),
                signal_id=signal_display_number(row),
            )
            image_path = str(rendered.get("image_path") or "")
        except Exception:
            logger.exception("Could not rebuild signal image #%s", row.get("id"))
            errors += 1

    try:
        for delivery in row.get("deliveries", []):
            if not isinstance(delivery, dict):
                continue
            try:
                if delivery.get("message_type") == "photo":
                    if image_path and os.path.exists(image_path):
                        with open(image_path, "rb") as photo:
                            await bot.edit_message_media(
                                chat_id=int(delivery["chat_id"]),
                                message_id=int(delivery["message_id"]),
                                media=InputMediaPhoto(media=photo, caption=text, parse_mode=ParseMode.HTML),
                            )
                    else:
                        await bot.edit_message_caption(
                            chat_id=int(delivery["chat_id"]),
                            message_id=int(delivery["message_id"]),
                            caption=text,
                            parse_mode=ParseMode.HTML,
                        )
                else:
                    await bot.edit_message_text(
                        chat_id=int(delivery["chat_id"]),
                        message_id=int(delivery["message_id"]),
                        text=text,
                        parse_mode=ParseMode.HTML,
                    )
            except BadRequest as exc:
                if "Message is not modified" not in str(exc):
                    errors += 1
            except (TelegramError, KeyError, TypeError, ValueError):
                errors += 1
    finally:
        if image_path and os.path.exists(image_path):
            try:
                os.remove(image_path)
            except OSError:
                logger.warning("Could not delete rebuilt signal image %s", image_path)
    return errors


def _store_live_status_message(signal_id: int, chat_id: int, original_message_id: int, status_message_id: int) -> None:
    def mutate(db: dict[str, Any]) -> None:
        for signal in db.get("signals", []):
            if not isinstance(signal, dict) or int(signal.get("id", 0) or 0) != int(signal_id):
                continue
            for delivery in signal.get("deliveries", []):
                if not isinstance(delivery, dict):
                    continue
                if int(delivery.get("chat_id", 0) or 0) == int(chat_id) and int(delivery.get("message_id", 0) or 0) == int(original_message_id):
                    delivery["status_message_id"] = int(status_message_id)
                    delivery["status_message_updated_at"] = utc_iso()
                    return
    with_db(mutate)


async def _sync_signal_live_status(bot, row: dict[str, Any], *, create_if_missing: bool = True) -> int:
    settings = get_channel_management(
        load_db(),
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    )
    if not settings.get("live_status", {}).get("enabled", True):
        return 0
    text = live_status_text(row)
    errors = 0
    for delivery in [item for item in row.get("deliveries", []) if isinstance(item, dict)]:
        chat_id = int(delivery.get("chat_id", 0) or 0)
        original_message_id = int(delivery.get("message_id", 0) or 0)
        status_message_id = int(delivery.get("status_message_id", 0) or 0)
        if not chat_id or not original_message_id:
            continue
        if status_message_id:
            try:
                await bot.edit_message_text(
                    chat_id=chat_id,
                    message_id=status_message_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                )
                continue
            except BadRequest as exc:
                if "Message is not modified" in str(exc):
                    continue
                logger.warning("Live status message missing for signal #%s: %s", row.get("id"), exc)
            except TelegramError:
                logger.exception("Could not edit live status for signal #%s", row.get("id"))
        if not create_if_missing:
            errors += 1
            continue
        try:
            message = await bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=ParseMode.HTML,
                reply_to_message_id=original_message_id,
                allow_sending_without_reply=True,
            )
            if message is not None and getattr(message, "message_id", None) is not None and int(row.get("id", 0) or 0) > 0:
                _store_live_status_message(
                    int(row.get("id", 0) or 0),
                    chat_id,
                    original_message_id,
                    int(message.message_id),
                )
        except TelegramError:
            logger.exception("Could not create live status for signal #%s", row.get("id"))
            errors += 1
    return errors


async def _sync_smart_pin(bot) -> int:
    db = load_db()
    settings = get_channel_management(
        db,
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    )
    pin = settings.get("smart_pin", {})
    if not pin.get("enabled", True):
        return 0
    errors = 0
    for channel, chat_id in (("public", SETTINGS.public_channel_id), ("private", SETTINGS.private_channel_id)):
        if not chat_id:
            continue
        key = f"{channel}_message_id"
        message_id = int(pin.get(key, 0) or 0)
        text = smart_pin_text(db, channel)
        if message_id:
            existing_ok = False
            try:
                await bot.edit_message_text(chat_id=chat_id, message_id=message_id, text=text, parse_mode=ParseMode.HTML)
                existing_ok = True
            except BadRequest as exc:
                if "Message is not modified" in str(exc):
                    existing_ok = True
            except TelegramError:
                logger.exception("Could not edit smart pin for %s", channel)
            if existing_ok:
                try:
                    await bot.pin_chat_message(chat_id=chat_id, message_id=message_id, disable_notification=True)
                    continue
                except TelegramError:
                    logger.exception("Could not repin smart board for %s", channel)
        try:
            message = await bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML, disable_notification=True)
            await bot.pin_chat_message(chat_id=chat_id, message_id=message.message_id, disable_notification=True)
            with_db(
                lambda database, c=channel, mid=int(message.message_id): set_channel_option(
                    database,
                    "smart_pin",
                    f"{c}_message_id",
                    mid,
                    public_channel_id=SETTINGS.public_channel_id,
                    private_channel_id=SETTINGS.private_channel_id,
                )
            )
        except TelegramError:
            logger.exception("Could not create smart pin for %s", channel)
            errors += 1
    return errors


async def signal_result_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    signal_id = int(query.data.split(":", 1)[1])
    row = next((item for item in load_db().get("signals", []) if int(item.get("id", 0) or 0) == signal_id), None)
    if not row:
        await query.answer("سیگنال پیدا نشد", show_alert=True)
        return
    history = row.get("lifecycle_history", [])
    lines = [
        f"📡 <b>مدیریت سیگنال #{signal_display_number(row)}</b>",
        f"نماد: <b>{esc(row.get('symbol'))}</b>",
        f"نوع: <b>{esc(str(row.get('side','')).upper())}</b>",
        f"ورود: <code>{esc(row.get('entry'))}</code>",
        f"هدف‌ها: <code>{esc(', '.join(row.get('targets', [])))}</code>",
        f"حد ضرر: <code>{esc(row.get('stop'))}</code>",
        f"وضعیت: <b>{esc(signal_status_label(str(row.get('status','open'))))}</b>",
        f"بالاترین تارگت: <b>TP{int(row.get('highest_target_hit', 0) or 0)}</b>" if row.get("highest_target_hit") else "بالاترین تارگت: <b>هنوز هیچ‌کدام</b>",
        f"سود/زیان ثبت‌شده: <b>{float(row.get('profit_percent', 0) or 0):.2f}%</b>",
        f"R/R: <b>{float(row.get('rr', 0) or 0):.2f}</b>",
        f"تعداد بروزرسانی‌ها: <b>{len(history)}</b>",
    ]
    if row.get("result_note"):
        lines.append(f"یادداشت نتیجه: {esc(row.get('result_note'))}")
    await edit(query, "\n".join(lines), _signal_management_rows(row))


def _signal_result_message(row: dict[str, Any]) -> str:
    status = str(row.get("status") or "open")
    icon = {
        "entry_hit": "📍",
        "breakeven": "🟦",
        "partial_close": "✂️",
        "manual_close": "✋",
        "no_entry": "🚫",
        "stop": "🛑",
        "cancelled": "❌",
    }.get(status, "🎯" if status.startswith("tp") else "📌")
    metrics = ""
    if row.get("profit_percent") is not None or row.get("rr") is not None:
        metrics = f"\nسود/زیان: <b>{float(row.get('profit_percent', 0) or 0):.2f}%</b> | R/R: <b>{float(row.get('rr', 0) or 0):.2f}</b>"
    return (
        f"{icon} <b>بروزرسانی سیگنال #{signal_display_number(row)}</b>\n"
        f"نماد: <b>{esc(row.get('symbol'))}</b>\n"
        f"نوع: <b>{esc(str(row.get('side','')).upper())}</b>\n"
        f"وضعیت: <b>{esc(signal_status_label(status))}</b>{metrics}"
    )


async def _publish_signal_update(bot, row: dict[str, Any], message: str) -> int:
    """Update one live reply per signal instead of creating noisy repeated replies."""
    settings = get_channel_management(
        load_db(),
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    )
    if settings.get("live_status", {}).get("enabled", True):
        errors = await _sync_signal_live_status(bot, row, create_if_missing=True)
        errors += await _sync_smart_pin(bot)
        return errors

    errors = 0
    deliveries = [item for item in row.get("deliveries", []) if isinstance(item, dict)]
    for delivery in deliveries:
        try:
            await bot.send_message(
                chat_id=int(delivery["chat_id"]),
                text=message,
                parse_mode=ParseMode.HTML,
                reply_to_message_id=int(delivery["message_id"]),
                allow_sending_without_reply=True,
            )
        except (TelegramError, KeyError, TypeError, ValueError):
            errors += 1
    errors += await _sync_smart_pin(bot)
    return errors


async def signal_reply_status_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Allow a channel admin to reply to the original signal with a short status."""
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat or not message.reply_to_message:
        return

    configured_channels = {
        int(chat_id)
        for chat_id in (SETTINGS.public_channel_id, SETTINGS.private_channel_id)
        if chat_id
    }
    if int(chat.id) not in configured_channels:
        return

    db_snapshot = load_db()
    linked = find_signal_by_delivery(db_snapshot, chat.id, message.reply_to_message.message_id)
    if not linked:
        return

    raw_text = message.text or message.caption or ""
    status = parse_signal_reply_status(raw_text, target_count=len(linked.get("targets", [])))
    if not status:
        return

    actor_id: int | str = update.effective_user.id if update.effective_user else f"channel:{chat.id}"

    def apply_status(db: dict[str, Any]) -> dict[str, Any]:
        current = find_signal_by_delivery(db, chat.id, message.reply_to_message.message_id)
        if not current:
            raise ValueError("سیگنال مرتبط پیدا نشد")
        row = set_signal_lifecycle(
            db,
            int(current["id"]),
            status,
            actor_id,
            source="channel_reply",
        )
        audit(db, actor_id, "signal_channel_reply", f"{row['id']}:{status}:{chat.id}")
        return row

    try:
        row = with_db(apply_status)
    except ValueError:
        logger.exception("Could not apply signal status from channel reply")
        return

    errors = await _refresh_signal_channel_messages(context.bot, row)
    errors += await _publish_signal_update(context.bot, row, _signal_result_message(row))
    if errors:
        logger.warning("Signal reply status #%s completed with %s Telegram errors", row.get("id"), errors)


async def signal_lifecycle_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    _, signal_id_text, status = query.data.split(":", 2)
    try:
        row = with_db(lambda db: set_signal_lifecycle(db, int(signal_id_text), status, query.from_user.id))
        with_db(lambda db: audit(db, query.from_user.id, "signal_lifecycle", f"{signal_id_text}:{status}"))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    message = _signal_result_message(row)
    errors = await _refresh_signal_channel_messages(context.bot, row)
    errors += await _publish_signal_update(context.bot, row, message)
    suffix = f"\n⚠️ {errors} عملیات کانال ناموفق بود." if errors else "\n✅ کانال‌ها بروزرسانی شدند."
    await edit(query, message + suffix, _signal_management_rows(row))


async def signal_edit_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    signal_id = int(query.data.split(":", 1)[1])
    rows = [
        [
            InlineKeyboardButton("🛑 تغییر استاپ", callback_data=f"sig_edit:{signal_id}:stop"),
            InlineKeyboardButton("📍 تغییر ورود", callback_data=f"sig_edit:{signal_id}:entry"),
        ],
        [
            InlineKeyboardButton("🎯 افزودن تارگت", callback_data=f"sig_edit:{signal_id}:add_target"),
            InlineKeyboardButton("📝 توضیح بروزرسانی", callback_data=f"sig_edit:{signal_id}:note"),
        ],
        [InlineKeyboardButton("🔙 سیگنال", callback_data=f"sig_result_view:{signal_id}")],
    ]
    await edit(query, "✏️ موردی را که می‌خواهید ویرایش کنید انتخاب کنید:", rows)


async def signal_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    _, signal_id, field = query.data.split(":", 2)
    context.user_data["signal_edit_id"] = int(signal_id)
    context.user_data["signal_edit_field"] = field
    prompts = {
        "stop": "حد ضرر جدید را وارد کنید:",
        "entry": "قیمت ورود جدید را وارد کنید:",
        "add_target": "تارگت جدید را وارد کنید:",
        "note": "متن بروزرسانی برای کاربران را وارد کنید:",
    }
    await edit(query, prompts.get(field, "مقدار جدید را وارد کنید:"), back(f"sig_result_view:{signal_id}"))
    return SIGNAL_EDIT_INPUT


async def signal_edit_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return ConversationHandler.END
    signal_id = context.user_data.get("signal_edit_id")
    field = context.user_data.get("signal_edit_field")
    value = (update.effective_message.text or "").strip()
    try:
        if field in {"stop", "entry", "add_target"}:
            from modules.signal import normalize_signal_price

            value = normalize_signal_price(value, "قیمت")
        row = with_db(lambda db: edit_signal(db, signal_id, update.effective_user.id, field, value))
        with_db(lambda db: audit(db, update.effective_user.id, "signal_edit", f"{signal_id}:{field}"))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIGNAL_EDIT_INPUT
    errors = await _refresh_signal_channel_messages(context.bot, row, rebuild_media=field in {"stop", "entry", "add_target"})
    update_message = f"✏️ <b>سیگنال #{signal_display_number(row)} بروزرسانی شد</b>\n{esc(str(row.get('update_note') or field))}"
    errors += await _publish_signal_update(context.bot, row, update_message)
    context.user_data.pop("signal_edit_id", None)
    context.user_data.pop("signal_edit_field", None)
    await reply(
        update,
        f"✅ سیگنال ویرایش شد.{' تعداد خطای کانال: ' + str(errors) if errors else ''}",
        [[InlineKeyboardButton("🔙 بازگشت به سیگنال", callback_data=f"sig_result_view:{signal_id}")]],
    )
    return ConversationHandler.END


async def signal_metrics_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    signal_id = int(query.data.split(":", 1)[1])
    context.user_data["signal_metrics_id"] = signal_id
    await edit(
        query,
        "اطلاعات را با قالب زیر بفرستید:\n"
        "<code>سود/زیان درصد | R/R | بیشترین سود شناور | بیشترین ضرر شناور | توضیح</code>\n\n"
        "مثال: <code>2.5 | 1.8 | 3.2 | -0.6 | خروج کامل در TP2</code>",
        back(f"sig_result_view:{signal_id}"),
    )
    return SIGNAL_METRICS_INPUT


async def signal_metrics_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return ConversationHandler.END
    parts = [part.strip() for part in (update.effective_message.text or "").split("|", 4)]
    if len(parts) != 5:
        await reply(update, "❌ قالب صحیح نیست.")
        return SIGNAL_METRICS_INPUT
    try:
        profit, rr, favorable, adverse = [float(value.replace(",", "")) for value in parts[:4]]
        signal_id = int(context.user_data["signal_metrics_id"])
        row = with_db(
            lambda db: set_signal_metrics(
                db,
                signal_id,
                update.effective_user.id,
                profit_percent=profit,
                rr=rr,
                max_favorable=favorable,
                max_adverse=adverse,
                note=parts[4],
            )
        )
        with_db(lambda db: audit(db, update.effective_user.id, "signal_metrics", str(signal_id)))
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return SIGNAL_METRICS_INPUT
    context.user_data.pop("signal_metrics_id", None)
    await reply(
        update,
        f"✅ جزئیات نتیجه سیگنال #{signal_display_number(row)} ثبت شد.\n{_signal_result_message(row)}",
        [[InlineKeyboardButton("🔙 سیگنال", callback_data=f"sig_result_view:{signal_id}")]],
    )
    return ConversationHandler.END


async def signal_result_set_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    _, signal_id_text, result = query.data.split(":", 2)
    status = "tp1" if result == "target" else result
    try:
        row = with_db(lambda db: set_signal_lifecycle(db, int(signal_id_text), status, query.from_user.id))
        with_db(lambda db: audit(db, query.from_user.id, "signal_result", f"{signal_id_text}:{status}"))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    message = _signal_result_message(row)
    errors = await _refresh_signal_channel_messages(context.bot, row)
    errors += await _publish_signal_update(context.bot, row, message)
    await _sync_smart_pin(context.bot)
    suffix = f"\n⚠️ بروزرسانی نتیجه در {errors} عملیات کانال ناموفق بود." if errors else "\n✅ پیام اصلی، وضعیت زنده و برد کانال بروزرسانی شدند."
    rows = [
        [InlineKeyboardButton("🔄 ری‌استارت و ثبت مجدد برآیند", callback_data=f"sig_result_reset:{row.get('id')}")],
        back("a_signal_results")[0],
    ]
    await edit(query, message + suffix, rows)


async def signal_result_reset_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    signal_id = int(query.data.split(":", 1)[1])
    try:
        row = with_db(lambda db: reset_signal_result(db, signal_id, query.from_user.id))
        with_db(lambda db: audit(db, query.from_user.id, "signal_result_reset", str(signal_id)))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    errors = await _refresh_signal_channel_messages(context.bot, row)
    errors += await _sync_signal_live_status(context.bot, row)
    await _sync_smart_pin(context.bot)
    rows = _signal_management_rows(row)
    warning = f"\n⚠️ {errors} عملیات بروزرسانی کانال ناموفق بود." if errors else "\n✅ پیام اصلی و وضعیت زنده نیز پاک‌سازی شدند."
    await edit(
        query,
        f"🔄 برآیند سیگنال <code>#{signal_display_number(row)}</code> ری‌استارت شد.\nنتیجه جدید را انتخاب کنید:\n\n"
        f"نماد: <b>{esc(row.get('symbol'))}</b>{warning}",
        rows,
    )


def _signal_stats_text(db: dict[str, Any], channel: str, days: int | None = None) -> str:
    stats = signal_channel_stats(db, channel, days=days)
    title = "کانال عمومی" if channel == "public" else "کانال خصوصی"
    period_title = "کل دوره" if days is None else f"{days} روز اخیر"
    reset_at = signal_channel_stats_reset_at(db, channel)
    reset_line = f"\nشروع برآیند فعلی: <b>{display_dt(reset_at)}</b>" if reset_at else ""
    return (
        f"📊 <b>برآیند دقیق سیگنال‌های {title}</b>\n"
        f"بازه: <b>{period_title}</b>{reset_line}\n\n"
        f"کل سیگنال‌ها: <b>{stats['total']}</b>\n"
        f"⏳ در انتظار ورود: <b>{stats['waiting_entry']}</b>\n"
        f"📍 معامله فعال: <b>{stats['active_trade']}</b>\n\n"
        f"🏆 برد کامل: <b>{stats['full_win']}</b>\n"
        f"✅ برد جزئی: <b>{stats['partial_win']}</b>\n"
        f"🟦 سربه‌سر: <b>{stats['breakeven']}</b>\n"
        f"🛑 زیان: <b>{stats['loss']}</b>\n"
        f"🚫 بدون ورود: <b>{stats['no_entry']}</b>\n"
        f"❌ لغوشده: <b>{stats['cancelled']}</b>\n\n"
        f"📈 نرخ برد معاملات تعیین‌تکلیف‌شده: <b>{stats['win_rate']:.1f}%</b>\n"
        f"💹 مجموع سود/زیان ثبت‌شده: <b>{stats['profit_percent_sum']:+.2f}%</b>\n"
        f"📐 میانگین R/R ثبت‌شده: <b>{stats['average_rr']:.2f}</b>"
    )


async def signal_stats_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    channel = query.data.split(":", 1)[1]
    text = _signal_stats_text(load_db(), channel)
    rows = [
        [InlineKeyboardButton("📤 ارسال برآیند کل دوره", callback_data=f"sig_stats_send:{channel}:all")],
        [InlineKeyboardButton("📤 ارسال برآیند ۷ روزه", callback_data=f"sig_stats_send:{channel}:7"), InlineKeyboardButton("📤 ارسال برآیند ۳۰ روزه", callback_data=f"sig_stats_send:{channel}:30")],
        [InlineKeyboardButton("🔄 شروع مجدد برآیند این کانال", callback_data=f"sig_stats_reset:{channel}")],
        back("a_signal_results")[0],
    ]
    await edit(query, text, rows)


async def signal_stats_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    channel = query.data.split(":", 1)[1]
    reset_at = with_db(lambda db: reset_signal_channel_stats(db, channel, query.from_user.id))
    with_db(lambda db: audit(db, query.from_user.id, "signal_stats_reset", f"{channel}:{reset_at}"))
    text = _signal_stats_text(load_db(), channel)
    rows = [
        [InlineKeyboardButton("📤 ارسال برآیند کل دوره", callback_data=f"sig_stats_send:{channel}:all")],
        [InlineKeyboardButton("📤 ارسال برآیند ۷ روزه", callback_data=f"sig_stats_send:{channel}:7"), InlineKeyboardButton("📤 ارسال برآیند ۳۰ روزه", callback_data=f"sig_stats_send:{channel}:30")],
        [InlineKeyboardButton("🔄 شروع مجدد برآیند این کانال", callback_data=f"sig_stats_reset:{channel}")],
        back("a_signal_results")[0],
    ]
    await edit(query, "✅ مبنای برآیند از همین لحظه شروع شد.\n\n" + text, rows)


async def signal_stats_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    _, channel, period = query.data.split(":", 2)
    days = None if period == "all" else int(period)
    text = _signal_stats_text(load_db(), channel, days=days)
    chat_id = SETTINGS.public_channel_id if channel == "public" else SETTINGS.private_channel_id
    try:
        await context.bot.send_message(chat_id, text, parse_mode=ParseMode.HTML)
    except TelegramError:
        await query.answer("ارسال گزارش ناموفق بود", show_alert=True)
        return
    await query.answer("گزارش ارسال شد", show_alert=True)



async def _channel_runtime_snapshot(bot, channel: str, chat_id: int) -> dict[str, Any]:
    result: dict[str, Any] = {"channel": channel, "chat_id": chat_id, "healthy": False, "members": None, "title": "—", "error": ""}
    try:
        chat = await bot.get_chat(chat_id)
        result["title"] = str(chat.title or chat.username or chat_id)
        result["members"] = await bot.get_chat_member_count(chat_id)
        me = await bot.get_me()
        membership = await bot.get_chat_member(chat_id, me.id)
        status = str(membership.status)
        result["healthy"] = status in {"creator", "administrator"}
        result["admin_status"] = status
        result["can_post"] = bool(getattr(membership, "can_post_messages", True))
        result["can_edit"] = bool(getattr(membership, "can_edit_messages", True))
        result["can_pin"] = bool(getattr(membership, "can_pin_messages", True))
    except TelegramError as exc:
        result["error"] = str(exc)[:180]
    return result


def _channel_db_metrics(db: dict[str, Any], channel: str) -> dict[str, Any]:
    rows = [row for row in db.get("signals", []) if isinstance(row, dict)]
    selected: list[dict[str, Any]] = []
    for row in rows:
        delivered = row.get("delivered_channels")
        if isinstance(delivered, list):
            if channel in delivered:
                selected.append(row)
        elif row.get("target") in {channel, "both"}:
            selected.append(row)
    active = sum(1 for row in selected if str(row.get("status") or "open") not in FINAL_SIGNAL_STATUSES)
    failures = 0
    for row in rows:
        requested = row.get("requested_channels")
        delivered = row.get("delivered_channels")
        if isinstance(requested, list) and channel in requested and (not isinstance(delivered, list) or channel not in delivered):
            failures += 1
    latest = max((parse_dt(row.get("created_at")) for row in selected), default=None)
    return {"active": active, "failures": failures, "latest": latest, "total": len(selected)}


async def a_channel_center(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, answer_query: bool = True
) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    if answer_query:
        await query.answer("در حال بررسی کانال‌ها…")
    with_db(
        lambda db: ensure_channel_management(
            db,
            public_channel_id=SETTINGS.public_channel_id,
            private_channel_id=SETTINGS.private_channel_id,
        )
    )
    public, private = await asyncio.gather(
        _channel_runtime_snapshot(context.bot, "public", SETTINGS.public_channel_id),
        _channel_runtime_snapshot(context.bot, "private", SETTINGS.private_channel_id),
    )
    db = load_db()
    public_metrics = _channel_db_metrics(db, "public")
    private_metrics = _channel_db_metrics(db, "private")
    settings = get_channel_management(
        db,
        public_channel_id=SETTINGS.public_channel_id,
        private_channel_id=SETTINGS.private_channel_id,
    )
    schedules = scheduled_signal_rows(db)
    force = settings.get("force_join", {})
    smart = settings.get("smart_pin", {})
    live = settings.get("live_status", {})

    def channel_block(icon: str, title: str, runtime: dict[str, Any], metrics: dict[str, Any]) -> str:
        health = "🟢 سالم" if runtime.get("healthy") and runtime.get("can_post") else "🔴 نیازمند بررسی"
        members = f"{int(runtime['members']):,}" if isinstance(runtime.get("members"), int) else "نامشخص"
        last_send = display_dt(metrics["latest"]) if metrics.get("latest") else "هنوز ارسالی ثبت نشده"
        return (
            f"{icon} <b>{title}</b>\n"
            f"وضعیت اتصال: <b>{health}</b>\n"
            f"اعضا: <b>{members}</b>\n"
            f"آخرین ارسال: <b>{last_send}</b>\n"
            f"سیگنال فعال: <b>{metrics['active']}</b> | ارسال ناموفق: <b>{metrics['failures']}</b>"
        )

    text = (
        "📺 <b>مرکز مدیریت کانال</b>\n\n"
        + channel_block("📢", "کانال عمومی", public, public_metrics)
        + "\n\n"
        + channel_block("🔒", "کانال VIP", private, private_metrics)
        + "\n\n"
        f"🕒 صف زمان‌بندی: <b>{len(schedules)}</b>\n"
        f"📌 پین هوشمند: <b>{'فعال' if smart.get('enabled', True) else 'خاموش'}</b>\n"
        f"📊 پیام وضعیت زنده: <b>{'فعال' if live.get('enabled', True) else 'خاموش'}</b>\n"
        f"🔐 عضویت اجباری: <b>{'فعال' if force.get('enabled') else 'خاموش'}</b>"
    )
    rows = [
        [InlineKeyboardButton("📋 برد سیگنال‌ها", callback_data="sig_board:all:0"), InlineKeyboardButton("🕒 زمان‌بندی‌ها", callback_data="channel_schedules")],
        [InlineKeyboardButton("📌 بروزرسانی پین", callback_data="channel_pin_refresh"), InlineKeyboardButton("⚙️ تنظیم پین", callback_data="channel_pin_toggle")],
        [InlineKeyboardButton("📊 وضعیت زنده", callback_data="channel_live_toggle"), InlineKeyboardButton("🔐 عضویت اجباری", callback_data="force_join_panel")],
        [InlineKeyboardButton("📈 آمار عمومی", callback_data="sig_stats:public"), InlineKeyboardButton("📈 آمار VIP", callback_data="sig_stats:private")],
        [InlineKeyboardButton("🔄 بروزرسانی مرکز", callback_data="a_channel_center")],
        back("admin_home")[0],
    ]
    await edit(query, text, rows)


async def signal_board(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    await query.answer()
    _, channel, page_text = query.data.split(":", 2)
    rows_data, page, total_pages = signal_board_page(load_db(), channel=channel, page=int(page_text), page_size=8)
    label = {"all": "همه کانال‌ها", "public": "عمومی", "private": "VIP"}[channel]
    text = f"📋 <b>برد سیگنال‌های فعال</b>\nفیلتر: <b>{label}</b> | صفحه {page + 1} از {total_pages}\n\n"
    if rows_data:
        text += "هر سیگنال را برای مدیریت سریع انتخاب کنید."
    else:
        text += "سیگنال فعالی در این بخش وجود ندارد."
    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton("همه", callback_data="sig_board:all:0"),
            InlineKeyboardButton("عمومی", callback_data="sig_board:public:0"),
            InlineKeyboardButton("VIP", callback_data="sig_board:private:0"),
        ]
    ]
    for item in rows_data:
        highest = int(item.get("highest_target_hit", 0) or 0)
        state = f"TP{highest}" if highest else signal_status_label(str(item.get("status") or "open"))
        age = signal_age_minutes(item)
        rows.append([
            InlineKeyboardButton(
                f"#{item.get('id')} | {item.get('symbol')} | {state} | {age}دقیقه",
                callback_data=f"sig_result_view:{item.get('id')}",
            )
        ])
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ قبلی", callback_data=f"sig_board:{channel}:{page - 1}"))
    if page + 1 < total_pages:
        nav.append(InlineKeyboardButton("بعدی ➡️", callback_data=f"sig_board:{channel}:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([InlineKeyboardButton("🔄 بروزرسانی", callback_data=f"sig_board:{channel}:{page}")])
    rows.append(back("a_channel_center")[0])
    await edit(query, text, rows)


async def channel_schedules(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, answer_query: bool = True
) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    if answer_query:
        await query.answer()
    schedules = scheduled_signal_rows(load_db())[:20]
    rows: list[list[InlineKeyboardButton]] = []
    lines = ["🕒 <b>صف انتشار زمان‌بندی‌شده</b>", ""]
    if not schedules:
        lines.append("موردی در صف وجود ندارد.")
    for item in schedules:
        payload = item.get("payload", {}) if isinstance(item.get("payload"), dict) else {}
        status = {"pending": "⏳", "processing": "🔄", "failed": "⚠️"}.get(str(item.get("status")), "•")
        lines.append(
            f"{status} <code>Q-{item.get('id')}</code> | <b>{esc(payload.get('symbol') or '-')}</b> | "
            f"{display_dt(item.get('run_at'))} | تلاش {int(item.get('attempts', 0) or 0)}"
        )
        if item.get("status") in {"pending", "failed"}:
            rows.append([InlineKeyboardButton(f"❌ لغو Q-{item.get('id')}", callback_data=f"channel_schedule_cancel:{item.get('id')}")])
    rows.append([InlineKeyboardButton("➕ ساخت سیگنال زمان‌بندی‌شده", callback_data="a_signal")])
    rows.append(back("a_channel_center")[0])
    await edit(query, "\n".join(lines), rows)


async def channel_schedule_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    schedule_id = int(query.data.split(":", 1)[1])
    try:
        with_db(lambda db: update_scheduled_signal(db, schedule_id, status="cancelled"))
        with_db(lambda db: audit(db, query.from_user.id, "cancel_scheduled_signal", str(schedule_id)))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await query.answer("ارسال زمان‌بندی‌شده لغو شد", show_alert=True)
    await channel_schedules(update, context, answer_query=False)


async def channel_pin_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    current = get_channel_management(
        load_db(), public_channel_id=SETTINGS.public_channel_id, private_channel_id=SETTINGS.private_channel_id
    ).get("smart_pin", {}).get("enabled", True)
    enabled = not bool(current)
    with_db(
        lambda db: set_channel_option(
            db,
            "smart_pin",
            "enabled",
            enabled,
            public_channel_id=SETTINGS.public_channel_id,
            private_channel_id=SETTINGS.private_channel_id,
        )
    )
    if enabled:
        await _sync_smart_pin(context.bot)
    else:
        settings = get_channel_management(
            load_db(), public_channel_id=SETTINGS.public_channel_id, private_channel_id=SETTINGS.private_channel_id
        ).get("smart_pin", {})
        for channel, chat_id in (("public", SETTINGS.public_channel_id), ("private", SETTINGS.private_channel_id)):
            message_id = int(settings.get(f"{channel}_message_id", 0) or 0)
            if message_id:
                try:
                    await context.bot.unpin_chat_message(chat_id=chat_id, message_id=message_id)
                except TelegramError:
                    logger.warning("Could not unpin smart board in %s", channel)
    await query.answer("پین هوشمند فعال شد" if enabled else "پین هوشمند خاموش شد", show_alert=True)
    await a_channel_center(update, context, answer_query=False)


async def channel_pin_refresh(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    errors = await _sync_smart_pin(context.bot)
    await query.answer("پین‌ها بروزرسانی شدند" if not errors else f"{errors} خطا در بروزرسانی پین", show_alert=True)
    await a_channel_center(update, context, answer_query=False)


async def channel_live_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    current = get_channel_management(
        load_db(), public_channel_id=SETTINGS.public_channel_id, private_channel_id=SETTINGS.private_channel_id
    ).get("live_status", {}).get("enabled", True)
    enabled = not bool(current)
    with_db(
        lambda db: set_channel_option(
            db,
            "live_status",
            "enabled",
            enabled,
            public_channel_id=SETTINGS.public_channel_id,
            private_channel_id=SETTINGS.private_channel_id,
        )
    )
    if enabled:
        for row in signal_board_page(load_db(), channel="all", page=0, page_size=20)[0]:
            await _sync_signal_live_status(context.bot, row, create_if_missing=True)
    await query.answer("پیام وضعیت زنده فعال شد" if enabled else "پیام وضعیت زنده خاموش شد", show_alert=True)
    await a_channel_center(update, context, answer_query=False)


async def force_join_panel(
    update: Update, context: ContextTypes.DEFAULT_TYPE, *, answer_query: bool = True
) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    if answer_query:
        await query.answer()
    row = get_channel_management(
        load_db(), public_channel_id=SETTINGS.public_channel_id, private_channel_id=SETTINGS.private_channel_id
    ).get("force_join", {})
    link = esc(row.get("invite_link") or "تنظیم نشده")
    text = (
        "🔐 <b>مدیریت عضویت اجباری</b>\n\n"
        f"وضعیت: <b>{'فعال' if row.get('enabled') else 'خاموش'}</b>\n"
        f"کانال بررسی: <code>{int(row.get('channel_id', 0) or 0)}</code>\n"
        f"عنوان: <b>{esc(row.get('title') or 'کانال رسمی')}</b>\n"
        f"لینک عضویت: <code>{link}</code>\n\n"
        "ربات باید در کانال ادمین باشد تا بتواند عضویت کاربران را بررسی کند."
    )
    rows = [
        [InlineKeyboardButton("روشن/خاموش", callback_data="force_join_toggle"), InlineKeyboardButton("🔗 تنظیم لینک", callback_data="force_join_link_start")],
        [InlineKeyboardButton("🧪 بررسی دسترسی ربات", callback_data="force_join_test")],
        back("a_channel_center")[0],
    ]
    await edit(query, text, rows)


async def force_join_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    current = get_channel_management(
        load_db(), public_channel_id=SETTINGS.public_channel_id, private_channel_id=SETTINGS.private_channel_id
    ).get("force_join", {})
    enabled = not bool(current.get("enabled"))
    if enabled and not str(current.get("invite_link") or "").strip():
        await query.answer("ابتدا لینک عضویت کانال را تنظیم کنید", show_alert=True)
        return
    with_db(
        lambda db: set_force_join(
            db,
            enabled=enabled,
            channel_id=SETTINGS.public_channel_id,
            public_channel_id=SETTINGS.public_channel_id,
            private_channel_id=SETTINGS.private_channel_id,
        )
    )
    context.application.bot_data.pop("force_join_cache", None)
    with_db(lambda db: audit(db, query.from_user.id, "force_join_toggle", str(enabled)))
    await query.answer("عضویت اجباری فعال شد" if enabled else "عضویت اجباری خاموش شد", show_alert=True)
    await force_join_panel(update, context, answer_query=False)


async def force_join_link_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    await edit(
        query,
        "🔗 لینک عمومی یا خصوصی عضویت کانال را ارسال کنید.\n"
        "نمونه: <code>https://t.me/VordexFX</code> یا <code>https://t.me/+InviteHash</code>",
        back("force_join_panel"),
    )
    return FORCE_JOIN_LINK_INPUT


async def force_join_link_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return ConversationHandler.END
    try:
        link = normalize_invite_link(update.effective_message.text or "")
        row = with_db(
            lambda db: set_force_join(
                db,
                invite_link=link,
                channel_id=SETTINGS.public_channel_id,
                public_channel_id=SETTINGS.public_channel_id,
                private_channel_id=SETTINGS.private_channel_id,
            )
        )
        with_db(lambda db: audit(db, update.effective_user.id, "force_join_link", link))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return FORCE_JOIN_LINK_INPUT
    await reply(update, f"✅ لینک عضویت ذخیره شد:\n<code>{esc(row['invite_link'])}</code>", back("force_join_panel"))
    return ConversationHandler.END


async def force_join_test(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CHANNEL_MANAGEMENT):
        return
    query = update.callback_query
    snapshot = await _channel_runtime_snapshot(context.bot, "public", SETTINGS.public_channel_id)
    if snapshot.get("healthy"):
        await query.answer("دسترسی ربات به کانال صحیح است ✅", show_alert=True)
    else:
        await query.answer("ربات ادمین کانال نیست یا دسترسی کافی ندارد ❌", show_alert=True)


async def scheduled_signal_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    due = due_scheduled_signals(load_db(), limit=5)
    for item in due:
        schedule_id = int(item.get("id", 0) or 0)

        def claim(db: dict[str, Any], sid: int = schedule_id) -> dict[str, Any] | None:
            current = next(
                (row for row in db.get("scheduled_signals", []) if isinstance(row, dict) and int(row.get("id", 0) or 0) == sid),
                None,
            )
            if not current or current.get("status") not in {"pending", "failed"}:
                return None
            if current.get("status") == "failed" and int(current.get("attempts", 0) or 0) >= 3:
                return None
            return update_scheduled_signal(db, sid, status="processing")

        claimed = with_db(claim)
        if not claimed:
            continue
        try:
            record, errors = await _publish_signal_payload(
                context.bot,
                dict(claimed.get("payload") or {}),
                str(claimed.get("target") or "public"),
                str(claimed.get("admin_id") or "scheduled"),
                scheduled_id=schedule_id,
            )
            if not record.get("delivered_channels"):
                raise RuntimeError("ارسال زمان‌بندی‌شده به هیچ کانالی تحویل نشد")
            sent_signal_id = int(record["id"])
            with_db(
                lambda db, sid=schedule_id, signal_id=sent_signal_id: update_scheduled_signal(
                    db, sid, status="sent", signal_id=signal_id
                )
            )
            admin_id = str(claimed.get("admin_id") or "")
            if admin_id.isdigit():
                try:
                    suffix = f"\n⚠️ خطاها: {', '.join(errors)}" if errors else ""
                    await context.bot.send_message(
                        int(admin_id),
                        f"✅ سیگنال زمان‌بندی‌شده Q-{schedule_id} با شماره #{record['id']} منتشر شد.{suffix}",
                    )
                except TelegramError:
                    logger.info("Could not notify scheduling admin %s", admin_id)
        except Exception as error:
            logger.exception("Scheduled signal Q-%s failed", schedule_id)
            error_text = str(error)

            def fail(
                db: dict[str, Any], sid: int = schedule_id, detail: str = error_text
            ) -> dict[str, Any]:
                row = update_scheduled_signal(db, sid, status="failed", error=detail)
                row["run_at"] = utc_iso(utc_now() + timedelta(minutes=5))
                return row

            failed = with_db(fail)
            if int(failed.get("attempts", 0) or 0) >= 3:
                admin_id = str(failed.get("admin_id") or "")
                if admin_id.isdigit():
                    try:
                        await context.bot.send_message(int(admin_id), f"❌ انتشار زمان‌بندی Q-{schedule_id} پس از ۳ تلاش ناموفق ماند.")
                    except TelegramError:
                        pass


# ───────────────────── CRM, automation, shifts and backups ───────────────────
def _crm_view_payload(uid: str) -> tuple[str, list[list[InlineKeyboardButton]]]:
    db = load_db()
    user = db.get("users", {}).get(str(uid), {})
    summary = with_db(lambda database: crm_summary(database, uid))
    profile = summary["profile"]
    tags = "، ".join(profile.get("tags", [])) or "بدون برچسب"
    notes = profile.get("notes", [])
    last_notes = "\n".join(
        f"• {esc(item.get('text'))} — <code>{esc(item.get('admin_id'))}</code>"
        for item in notes[-5:]
        if isinstance(item, dict)
    ) or "یادداشتی ثبت نشده است."
    text = (
        _admin_user_profile_text(db, uid, user)
        + "\n\n🗂 <b>CRM کامل</b>\n"
        + f"🏷 برچسب‌ها: {esc(tags)}\n"
        + f"📌 وضعیت: <b>{esc(profile.get('status', 'normal'))}</b>\n"
        + f"👮 مسئول پیگیری: <code>{esc(profile.get('assigned_admin') or '-')}</code>\n"
        + f"⏰ زمان پیگیری: {display_dt(profile.get('follow_up_at')) if profile.get('follow_up_at') else '-'}\n"
        + f"💰 خرید VIP: <b>{summary['vip_approved']}</b> تأیید | <b>{summary['vip_spend']:,}</b> تومان\n"
        + f"🎓 آموزش پولی: <b>{summary['education_orders']}</b> سفارش | <b>{summary['education_spend']:,}</b> تومان\n"
        + f"🎫 تیکت: <b>{summary['tickets']}</b> | باز: <b>{summary['open_tickets']}</b>\n"
        + f"👥 معرفی موفق: <b>{summary['referrals']}</b>\n"
        + f"🎁 جوایز: <b>{summary['rewards']}</b>\n\n"
        + f"📝 <b>آخرین یادداشت‌ها</b>\n{last_notes}"
    )
    rows = [
        [
            InlineKeyboardButton("📝 یادداشت", callback_data="crm_note"),
            InlineKeyboardButton("🏷 برچسب", callback_data="crm_tag"),
        ],
        [
            InlineKeyboardButton("⏰ تعیین پیگیری", callback_data="crm_followup"),
            InlineKeyboardButton("✅ بستن پیگیری", callback_data="crm_followup_clear"),
        ],
        [
            InlineKeyboardButton("📦 سفارش‌های VIP", callback_data=f"crm_orders:{uid}"),
            InlineKeyboardButton("🎓 خرید آموزش", callback_data=f"crm_edu:{uid}"),
        ],
        [InlineKeyboardButton("🔎 کاربر دیگر", callback_data="a_crm"), InlineKeyboardButton("🔙 پنل", callback_data="admin_home")],
    ]
    return text, rows


async def crm_open(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CRM):
        return
    query = update.callback_query
    await query.answer()
    uid = query.data.split(":", 1)[1]
    if uid not in load_db().get("users", {}):
        await query.answer("کاربر پیدا نشد", show_alert=True)
        return
    context.user_data["admin_user_uid"] = uid
    text, rows = _crm_view_payload(uid)
    await edit(query, text, rows)


async def crm_note_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    if not context.user_data.get("admin_user_uid"):
        await query.answer("ابتدا کاربر را انتخاب کنید", show_alert=True)
        return ConversationHandler.END
    await edit(query, "📝 یادداشت داخلی CRM را وارد کنید:", back("a_crm"))
    return CRM_NOTE_INPUT


async def crm_note_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    uid = context.user_data.get("admin_user_uid")
    try:
        with_db(lambda db: add_crm_note(db, uid, update.effective_user.id, update.effective_message.text or ""))
        with_db(lambda db: audit(db, update.effective_user.id, "crm_note", str(uid)))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CRM_NOTE_INPUT
    text, rows = _crm_view_payload(str(uid))
    await reply(update, "✅ یادداشت ثبت شد.\n\n" + text, rows)
    return ConversationHandler.END


async def crm_tag_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    if not context.user_data.get("admin_user_uid"):
        await query.answer("ابتدا کاربر را انتخاب کنید", show_alert=True)
        return ConversationHandler.END
    await edit(query, "🏷 نام برچسب را بنویسید. اگر قبلاً وجود داشته باشد حذف می‌شود:", back("a_crm"))
    return CRM_TAG_INPUT


async def crm_tag_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    uid = context.user_data.get("admin_user_uid")
    try:
        profile = with_db(lambda db: toggle_crm_tag(db, uid, update.effective_message.text or ""))
        with_db(lambda db: audit(db, update.effective_user.id, "crm_tag", str(uid)))
    except ValueError as exc:
        await reply(update, f"❌ {esc(exc)}")
        return CRM_TAG_INPUT
    await reply(
        update,
        "✅ برچسب‌ها بروزرسانی شد: " + esc("، ".join(profile.get("tags", [])) or "بدون برچسب"),
        [[InlineKeyboardButton("🔙 CRM کاربر", callback_data=f"crm_open:{uid}")]],
    )
    return ConversationHandler.END


async def crm_followup_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    if not context.user_data.get("admin_user_uid"):
        await query.answer("ابتدا کاربر را انتخاب کنید", show_alert=True)
        return ConversationHandler.END
    await edit(
        query,
        "⏰ زمان پیگیری را به شکل زیر وارد کنید:\n<code>2026-07-01 14:30</code>\nزمان بر اساس منطقه زمانی سرور ثبت می‌شود.",
        back("a_crm"),
    )
    return CRM_FOLLOWUP_INPUT


async def crm_followup_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_CRM):
        return ConversationHandler.END
    from datetime import datetime
    from zoneinfo import ZoneInfo

    uid = context.user_data.get("admin_user_uid")
    raw = (update.effective_message.text or "").strip()
    try:
        local_dt = datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(SETTINGS.timezone))
        profile = with_db(lambda db: set_crm_follow_up(db, uid, update.effective_user.id, utc_iso(local_dt)))
        with_db(lambda db: audit(db, update.effective_user.id, "crm_followup", f"{uid}:{profile.get('follow_up_at')}"))
    except (ValueError, TypeError) as exc:
        await reply(update, f"❌ زمان نامعتبر است: {esc(exc)}")
        return CRM_FOLLOWUP_INPUT
    await reply(
        update,
        f"✅ پیگیری برای {display_dt(profile.get('follow_up_at'))} ثبت شد.",
        [[InlineKeyboardButton("🔙 CRM کاربر", callback_data=f"crm_open:{uid}")]],
    )
    return ConversationHandler.END


async def crm_followup_clear(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CRM):
        return
    query = update.callback_query
    await query.answer()
    uid = context.user_data.get("admin_user_uid")
    if not uid:
        await query.answer("ابتدا کاربر را انتخاب کنید", show_alert=True)
        return
    with_db(lambda db: set_crm_follow_up(db, uid, query.from_user.id, None))
    with_db(lambda db: audit(db, query.from_user.id, "crm_followup_clear", str(uid)))
    text, rows = _crm_view_payload(str(uid))
    await edit(query, "✅ پیگیری بسته شد.\n\n" + text, rows)


async def crm_orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CRM):
        return
    query = update.callback_query
    await query.answer()
    uid = query.data.split(":", 1)[1]
    orders = [row for row in reversed(load_db().get("vip_orders", [])) if str(row.get("user_id")) == uid][:20]
    lines = [f"📦 <b>سفارش‌های VIP کاربر {uid}</b>", ""]
    for row in orders:
        lines.append(
            f"• <code>{esc(row.get('order_id'))}</code> | {int(row.get('price', 0)):,} تومان | "
            f"{esc(row.get('status'))} | {display_dt(row.get('created_at'))}"
        )
    if not orders:
        lines.append("سفارشی ثبت نشده است.")
    await edit(query, "\n".join(lines), [[InlineKeyboardButton("🔙 CRM", callback_data=f"crm_open:{uid}")]])


async def crm_education_orders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_CRM):
        return
    query = update.callback_query
    await query.answer()
    uid = query.data.split(":", 1)[1]
    orders = [row for row in reversed(load_db().get("education_orders", [])) if str(row.get("user_id")) == uid][:20]
    lines = [f"🎓 <b>خریدهای آموزش کاربر {uid}</b>", ""]
    for row in orders:
        lines.append(
            f"• <code>{esc(row.get('order_id'))}</code> | {esc(row.get('lesson_title'))} | "
            f"{int(row.get('price', 0)):,} تومان | {esc(row.get('status'))}"
        )
    if not orders:
        lines.append("خرید آموزشی ثبت نشده است.")
    await edit(query, "\n".join(lines), [[InlineKeyboardButton("🔙 CRM", callback_data=f"crm_open:{uid}")]])


def _automation_panel_text(settings: dict[str, Any]) -> str:
    def icon(value: Any) -> str:
        return "✅" if value else "❌"
    return (
        "🤖 <b>اتوماسیون مدیریتی</b>\n\n"
        f"کل سیستم: {icon(settings.get('enabled'))}\n"
        f"یادآوری تمدید: {icon(settings.get('vip_reminders_enabled'))} | روزها: <code>{','.join(map(str, settings.get('vip_reminder_days', [])))}</code>\n"
        f"هدیه تمدید: <b>{int(settings.get('renewal_discount_percent', 0))}٪</b> | اعتبار کد: <b>{int(settings.get('renewal_code_expiry_days', 7))} روز</b>\n"
        f"پاداش تمدید زودهنگام: <b>{int(settings.get('early_renewal_bonus_days', 0))} روز</b>\n"
        f"کاربر غیرفعال: {icon(settings.get('inactive_enabled'))} | بعد از <b>{int(settings.get('inactive_days', 30))} روز</b> | کد <b>{int(settings.get('inactive_discount_percent', 0))}٪</b>\n"
        f"پرداخت معلق: {icon(settings.get('pending_payment_enabled'))} | هشدار بعد از <b>{int(settings.get('pending_payment_hours', 3))} ساعت</b>\n"
        f"امتیاز بالا: {icon(settings.get('high_points_enabled'))} | آستانه <b>{int(settings.get('high_points_threshold', 1000))}</b> | کد <b>{int(settings.get('high_points_discount_percent', 0))}٪</b>"
    )


def _automation_rows() -> list[list[InlineKeyboardButton]]:
    return [
        [
            InlineKeyboardButton("روشن/خاموش کل", callback_data="auto_toggle:enabled"),
            InlineKeyboardButton("روشن/خاموش تمدید", callback_data="auto_toggle:vip_reminders_enabled"),
        ],
        [
            InlineKeyboardButton("📅 روزهای یادآوری", callback_data="auto_set:vip_reminder_days"),
            InlineKeyboardButton("🎟 درصد هدیه", callback_data="auto_set:renewal_discount_percent"),
        ],
        [
            InlineKeyboardButton("⏳ اعتبار کد", callback_data="auto_set:renewal_code_expiry_days"),
            InlineKeyboardButton("➕ روز هدیه تمدید", callback_data="auto_set:early_renewal_bonus_days"),
        ],
        [
            InlineKeyboardButton("غیرفعال روشن/خاموش", callback_data="auto_toggle:inactive_enabled"),
            InlineKeyboardButton("روز غیرفعالی", callback_data="auto_set:inactive_days"),
        ],
        [
            InlineKeyboardButton("درصد بازگشت", callback_data="auto_set:inactive_discount_percent"),
            InlineKeyboardButton("پرداخت معلق روشن/خاموش", callback_data="auto_toggle:pending_payment_enabled"),
        ],
        [InlineKeyboardButton("ساعت هشدار پرداخت", callback_data="auto_set:pending_payment_hours")],
        [
            InlineKeyboardButton("امتیاز بالا روشن/خاموش", callback_data="auto_toggle:high_points_enabled"),
            InlineKeyboardButton("آستانه امتیاز", callback_data="auto_set:high_points_threshold"),
        ],
        [InlineKeyboardButton("درصد هدیه امتیاز", callback_data="auto_set:high_points_discount_percent")],
        back("admin_home")[0],
    ]


async def a_automations(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_AUTOMATIONS):
        return
    query = update.callback_query
    await query.answer()
    settings = with_db(automation_settings)
    await edit(query, _automation_panel_text(settings), _automation_rows())


async def a_renewals(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_RENEWALS):
        return
    query = update.callback_query
    await query.answer()
    settings = with_db(automation_settings)
    active = sum(1 for uid in load_db().get("vip_users", {}) if is_vip(load_db(), uid))
    text = (
        "♻️ <b>تمدید هوشمند VIP</b>\n\n"
        f"VIP فعال: <b>{active}</b>\n"
        f"روزهای یادآوری: <code>{','.join(map(str, settings.get('vip_reminder_days', [])))}</code>\n"
        f"کد هدیه: <b>{int(settings.get('renewal_discount_percent', 0))}٪</b>\n"
        f"اعتبار کد: <b>{int(settings.get('renewal_code_expiry_days', 7))} روز</b>\n"
        f"پاداش تمدید پیش از انقضا: <b>{int(settings.get('early_renewal_bonus_days', 0))} روز</b>"
    )
    rows = [
        [InlineKeyboardButton("📅 روزهای یادآوری", callback_data="auto_set:vip_reminder_days")],
        [InlineKeyboardButton("🎟 درصد کد هدیه", callback_data="auto_set:renewal_discount_percent")],
        [InlineKeyboardButton("⏳ اعتبار کد", callback_data="auto_set:renewal_code_expiry_days")],
        [InlineKeyboardButton("➕ روز هدیه", callback_data="auto_set:early_renewal_bonus_days")],
        [InlineKeyboardButton("📤 اجرای آزمایشی اکنون", callback_data="renewal_run_now")],
        back("admin_home")[0],
    ]
    await edit(query, text, rows)


async def automation_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user_id = update.effective_user.id
    if not _has_any_admin_permission(user_id, PERMISSION_AUTOMATIONS, PERMISSION_RENEWALS):
        await require_admin(update, PERMISSION_AUTOMATIONS)
        return
    query = update.callback_query
    await query.answer()
    key = query.data.split(":", 1)[1]
    current = bool(automation_settings(load_db()).get(key))
    settings = with_db(lambda db: update_automation_setting(db, key, not current))
    with_db(lambda db: audit(db, query.from_user.id, "automation_toggle", f"{key}:{not current}"))
    await edit(query, _automation_panel_text(settings), _automation_rows())


async def automation_setting_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not _has_any_admin_permission(update.effective_user.id, PERMISSION_AUTOMATIONS, PERMISSION_RENEWALS):
        await require_admin(update, PERMISSION_AUTOMATIONS)
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    key = query.data.split(":", 1)[1]
    context.user_data["automation_setting_key"] = key
    prompts = {
        "vip_reminder_days": "روزهای یادآوری را با کاما وارد کنید؛ مثال: <code>7,3,1,0</code>",
        "renewal_discount_percent": "درصد کد هدیه تمدید را بین ۰ تا ۱۰۰ وارد کنید:",
        "renewal_code_expiry_days": "مدت اعتبار کد هدیه را به روز وارد کنید:",
        "early_renewal_bonus_days": "تعداد روز هدیه تمدید زودهنگام را وارد کنید:",
        "inactive_days": "پس از چند روز عدم فعالیت پیام بازگشت ارسال شود؟",
        "inactive_discount_percent": "درصد کد بازگشت را وارد کنید:",
        "pending_payment_hours": "چند ساعت بعد از پرداخت معلق به ادمین هشدار داده شود؟",
        "high_points_threshold": "آستانه امتیاز را وارد کنید:",
        "high_points_discount_percent": "درصد هدیه امتیاز بالا را وارد کنید:",
    }
    await edit(query, prompts.get(key, "مقدار جدید را وارد کنید:"), back("a_automations"))
    return AUTOMATION_SETTING_INPUT


async def automation_setting_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not _has_any_admin_permission(update.effective_user.id, PERMISSION_AUTOMATIONS, PERMISSION_RENEWALS):
        await require_admin(update, PERMISSION_AUTOMATIONS)
        return ConversationHandler.END
    key = context.user_data.get("automation_setting_key")
    raw = (update.effective_message.text or "").strip()
    try:
        value: Any = [int(part.strip()) for part in raw.split(",") if part.strip()] if key == "vip_reminder_days" else int(raw.replace(",", ""))
        settings = with_db(lambda db: update_automation_setting(db, key, value))
        with_db(lambda db: audit(db, update.effective_user.id, "automation_setting", f"{key}:{value}"))
    except (ValueError, TypeError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return AUTOMATION_SETTING_INPUT
    context.user_data.pop("automation_setting_key", None)
    await reply(update, "✅ تنظیم ذخیره شد.\n\n" + _automation_panel_text(settings), _automation_rows())
    return ConversationHandler.END


async def _run_automation_cycle(context: ContextTypes.DEFAULT_TYPE) -> dict[str, int]:
    counts = {"renewal": 0, "inactive": 0, "pending": 0, "followup": 0, "high_points": 0}
    settings = with_db(automation_settings)
    if not settings.get("enabled"):
        return counts
    events = with_db(renewal_events)
    for event in events:
        existing_code = str(event.get("code") or "")
        code_item = load_db().get("discount_codes", {}).get(existing_code) if existing_code else None
        percent = int(settings.get("renewal_discount_percent", 0) or 0)
        try:
            if percent > 0 and not code_item:
                code_item = with_db(
                    lambda db, uid=event["user_id"], pct=percent: issue_custom_discount(
                        db,
                        uid,
                        pct,
                        expires_days=int(settings.get("renewal_code_expiry_days", 7) or 7),
                        source="smart_renewal",
                    )
                )
            if code_item:
                issued_code = str(code_item.get("code") or "")
                with_db(
                    lambda db, ev=event, code=issued_code: db.get("vip_users", {})
                    .get(str(ev["user_id"]), {})
                    .setdefault("renewal_reminders", {})
                    .setdefault(ev["key"], {})
                    .update({"code": code})
                )
            days_left = int(event["days_left"])
            deadline = "امروز" if days_left == 0 else f"{days_left} روز دیگر"
            code_text = f"\n🎟 کد هدیه {percent}٪: <code>{code_item['code']}</code>" if code_item else ""
            await context.bot.send_message(
                event["user_id"],
                "♻️ <b>یادآوری تمدید اشتراک</b>\n"
                f"اشتراک شما {deadline} منقضی می‌شود. برای جلوگیری از قطع دسترسی تمدید کنید.{code_text}",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💎 تمدید اشتراک", callback_data="u_vip")]]),
            )
            with_db(
                lambda db, ev=event, code=code_item: mark_renewal_event(
                    db, ev["user_id"], ev["key"], success=True, code=(code or {}).get("code", "")
                )
            )
            counts["renewal"] += 1
        except TelegramError as exc:
            with_db(
                lambda db, ev=event, error=exc.__class__.__name__, code=code_item: mark_renewal_event(
                    db, ev["user_id"], ev["key"], success=False, code=(code or {}).get("code", ""), error=error
                )
            )
    inactive = with_db(inactive_automation_events)
    for event in inactive:
        try:
            percent = int(settings.get("inactive_discount_percent", 0) or 0)
            item = None
            if percent > 0:
                item = with_db(
                    lambda db, uid=event["user_id"], pct=percent: issue_custom_discount(
                        db, uid, pct, expires_days=7, source="inactive_return"
                    )
                )
            code_text = f"\n🎟 کد بازگشت {percent}٪: <code>{item['code']}</code>" if item else ""
            await context.bot.send_message(
                event["user_id"],
                f"👋 مدتی است از ربات استفاده نکرده‌اید. امکانات و آموزش‌های جدید منتظر شماست.{code_text}",
                parse_mode=ParseMode.HTML,
            )
            with_db(lambda db, key=event["key"]: mark_automation_log(db, key, success=True))
            counts["inactive"] += 1
        except TelegramError as exc:
            with_db(lambda db, key=event["key"], error=exc.__class__.__name__: mark_automation_log(db, key, success=False, detail=error))
    if settings.get("high_points_enabled"):
        threshold = int(settings.get("high_points_threshold", 1000) or 1000)
        percent = int(settings.get("high_points_discount_percent", 0) or 0)
        for uid, points in load_db().get("user_points", {}).items():
            if int(points or 0) < threshold:
                continue
            key = f"high_points:{uid}:{threshold}"
            log_row = load_db().get("automation_log", {}).get(key, {})
            if isinstance(log_row, dict) and log_row.get("status") in {"pending", "sent"}:
                continue
            existing_code = str(log_row.get("code") or "") if isinstance(log_row, dict) else ""
            item = load_db().get("discount_codes", {}).get(existing_code) if existing_code else None
            with_db(
                lambda db, event_key=key, old_code=existing_code: db.setdefault("automation_log", {}).update(
                    {event_key: {"status": "pending", "created_at": utc_iso(), "code": old_code}}
                )
            )
            try:
                if percent > 0 and not item:
                    item = with_db(
                        lambda db, user_id=uid, pct=percent: issue_custom_discount(
                            db, user_id, pct, expires_days=7, source="high_points"
                        )
                    )
                code_text = f"\n🎟 کد هدیه {percent}٪: <code>{item['code']}</code>" if item else ""
                await context.bot.send_message(
                    int(uid),
                    f"🏆 امتیاز شما به {int(points):,} رسیده است؛ تبریک!{code_text}",
                    parse_mode=ParseMode.HTML,
                )
                issued_code = (item or {}).get("code", "")
                with_db(
                    lambda db, event_key=key, code=issued_code: db.setdefault(
                        "automation_log", {}
                    ).setdefault(event_key, {}).update(
                        {"status": "sent", "updated_at": utc_iso(), "code": code}
                    )
                )
                counts["high_points"] += 1
            except TelegramError as exc:
                issued_code = (item or {}).get("code", "")
                error_name = exc.__class__.__name__
                with_db(
                    lambda db, event_key=key, code=issued_code, error=error_name: db.setdefault(
                        "automation_log", {}
                    ).setdefault(event_key, {}).update(
                        {"status": "failed", "updated_at": utc_iso(), "code": code, "detail": error}
                    )
                )
    now = utc_now()
    if settings.get("pending_payment_enabled"):
        threshold = int(settings.get("pending_payment_hours", 3) or 3)
        for order in load_db().get("vip_orders", []):
            if not isinstance(order, dict) or order.get("status") != "pending" or order.get("automation_pending_alert_at"):
                continue
            created = parse_dt(order.get("created_at"))
            if created is None or now - created < timedelta(hours=threshold):
                continue
            delivered = False
            for admin_id in _admin_ids_for_permission(PERMISSION_PAYMENTS):
                try:
                    await context.bot.send_message(
                        admin_id,
                        f"⏰ پرداخت <code>{esc(order.get('order_id'))}</code> بیش از {threshold} ساعت در انتظار بررسی است.",
                        parse_mode=ParseMode.HTML,
                    )
                    delivered = True
                except TelegramError:
                    pass
            if delivered:
                order_id = order.get("order_id")
                with_db(
                    lambda db, oid=order_id: next(
                        (
                            row.update({"automation_pending_alert_at": utc_iso()})
                            for row in db.get("vip_orders", [])
                            if row.get("order_id") == oid
                        ),
                        None,
                    )
                )
                counts["pending"] += 1
    for uid, profile in load_db().get("crm_profiles", {}).items():
        if not isinstance(profile, dict) or profile.get("follow_up_notified_at"):
            continue
        due = parse_dt(profile.get("follow_up_at"))
        if due is None or due > now:
            continue
        admin_id = profile.get("assigned_admin")
        if not admin_id:
            continue
        try:
            await context.bot.send_message(
                int(admin_id),
                f"⏰ زمان پیگیری CRM کاربر <code>{uid}</code> رسیده است.",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("بازکردن CRM", callback_data=f"crm_open:{uid}")]]),
            )
            with_db(lambda db, user_id=uid: db["crm_profiles"][user_id].update({"follow_up_notified_at": utc_iso()}))
            counts["followup"] += 1
        except TelegramError:
            pass
    return counts


async def automation_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await _run_automation_cycle(context)
    except Exception:
        logger.exception("Automation cycle failed")


async def renewal_run_now(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_RENEWALS):
        return
    query = update.callback_query
    await query.answer("در حال اجرا…")
    counts = await _run_automation_cycle(context)
    await edit(
        query,
        "✅ اجرای اتوماسیون تمام شد.\n"
        f"یادآوری تمدید: <b>{counts['renewal']}</b>\n"
        f"بازگشت کاربران: <b>{counts['inactive']}</b>\n"
        f"پرداخت معلق: <b>{counts['pending']}</b>\n"
        f"پیگیری CRM: <b>{counts['followup']}</b>\n"
        f"هدیه امتیاز بالا: <b>{counts['high_points']}</b>",
        back("a_renewals"),
    )


async def a_shifts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_SHIFTS):
        return
    query = update.callback_query
    await query.answer()
    db = load_db()
    admin_ids = sorted({*map(int, SETTINGS.admin_ids), *[int(uid) for uid in delegated_admins(db)]})
    rows = []
    lines = ["🕒 <b>شیفت ادمین‌ها</b>", "روزها: ۰ دوشنبه تا ۶ یکشنبه", ""]
    today = utc_now().date()
    for admin_id in admin_ids:
        shift = db.get("admin_shifts", {}).get(str(admin_id))
        actions_today = sum(
            1
            for item in db.get("admin_logs", [])
            if isinstance(item, dict)
            and str(item.get("admin_id")) == str(admin_id)
            and (parse_dt(item.get("created_at")) or utc_now()).date() == today
        )
        on_shift = is_admin_on_shift(db, admin_id)
        if shift:
            status = "فعال" if shift.get("enabled", True) else "غیرفعال"
            lines.append(
                f"• <code>{admin_id}</code> | {status} | {'🟢 داخل شیفت' if on_shift else '🔴 خارج شیفت'} | "
                f"{','.join(map(str, shift.get('days', [])))} | {shift.get('start')} تا {shift.get('end')} | "
                f"عملیات امروز: <b>{actions_today}</b>"
            )
        else:
            lines.append(f"• <code>{admin_id}</code> | بدون محدودیت شیفت | عملیات امروز: <b>{actions_today}</b>")
        rows.append([InlineKeyboardButton(f"تنظیم {admin_id}", callback_data=f"shift_set:{admin_id}")])
        if shift:
            rows[-1].append(InlineKeyboardButton("روشن/خاموش", callback_data=f"shift_toggle:{admin_id}"))
    rows += back("admin_home")
    await edit(query, "\n".join(lines), rows)


async def shift_set_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_ADMIN_SHIFTS):
        return ConversationHandler.END
    query = update.callback_query
    await query.answer()
    admin_id = query.data.split(":", 1)[1]
    context.user_data["shift_admin_id"] = admin_id
    await edit(
        query,
        "شیفت را با قالب زیر وارد کنید:\n<code>روزها | شروع | پایان</code>\n"
        "مثال: <code>0,1,2,3,4 | 09:00 | 18:00</code>\n"
        "روزها از ۰ دوشنبه تا ۶ یکشنبه است.",
        back("a_shifts"),
    )
    return ADMIN_SHIFT_INPUT


async def shift_set_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await require_admin(update, PERMISSION_ADMIN_SHIFTS):
        return ConversationHandler.END
    parts = [part.strip() for part in (update.effective_message.text or "").split("|")]
    if len(parts) != 3:
        await reply(update, "❌ قالب صحیح نیست.")
        return ADMIN_SHIFT_INPUT
    try:
        days = [int(value.strip()) for value in parts[0].split(",") if value.strip()]
        admin_id = context.user_data["shift_admin_id"]
        row = with_db(
            lambda db: set_admin_shift(
                db, admin_id, days, parts[1], parts[2], SETTINGS.timezone, update.effective_user.id
            )
        )
        with_db(lambda db: audit(db, update.effective_user.id, "admin_shift_set", str(admin_id)))
    except (ValueError, KeyError) as exc:
        await reply(update, f"❌ {esc(exc)}")
        return ADMIN_SHIFT_INPUT
    context.user_data.pop("shift_admin_id", None)
    await reply(
        update,
        f"✅ شیفت ادمین <code>{row['admin_id']}</code> ثبت شد: {row['start']} تا {row['end']}",
        back("a_shifts"),
    )
    return ConversationHandler.END


async def shift_toggle_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_ADMIN_SHIFTS):
        return
    query = update.callback_query
    await query.answer()
    admin_id = query.data.split(":", 1)[1]
    try:
        row = with_db(lambda db: toggle_admin_shift(db, admin_id))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await query.answer("شیفت فعال شد" if row.get("enabled") else "شیفت غیرفعال شد", show_alert=True)
    await a_shifts(update, context)


def _backup_index_path(index: int) -> Path:
    backups = list_backups(SETTINGS.backup_dir, limit=30)
    if index < 0 or index >= len(backups):
        raise ValueError("بکاپ پیدا نشد")
    return backups[index]


async def a_backups(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_BACKUPS):
        return
    query = update.callback_query
    await query.answer()
    backups = list_backups(SETTINGS.backup_dir, limit=10)
    rows = [[InlineKeyboardButton("➕ ساخت بکاپ فوری", callback_data="backup_create")]]
    lines = ["💾 <b>بکاپ و بازیابی</b>", f"تعداد بکاپ قابل نمایش: <b>{len(backups)}</b>", ""]
    for index, path in enumerate(backups):
        size_kb = path.stat().st_size / 1024
        lines.append(f"{index + 1}. <code>{esc(path.name)}</code> — {size_kb:.1f} KB")
        rows.append(
            [
                InlineKeyboardButton(f"📥 دریافت #{index + 1}", callback_data=f"backup_get:{index}"),
                InlineKeyboardButton(f"♻️ بازیابی #{index + 1}", callback_data=f"backup_restore:{index}"),
            ]
        )
    rows += back("admin_home")
    await edit(query, "\n".join(lines), rows)


async def backup_create_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_BACKUPS):
        return
    query = update.callback_query
    await query.answer("در حال ساخت…")
    path = create_backup(load_db(), SETTINGS.backup_dir, label=f"admin-{query.from_user.id}")
    with_db(lambda db: audit(db, query.from_user.id, "backup_create", path.name))
    with path.open("rb") as handle:
        await context.bot.send_document(query.from_user.id, handle, caption=f"✅ بکاپ ساخته شد: {path.name}")
    await a_backups(update, context)


async def backup_get_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_BACKUPS):
        return
    query = update.callback_query
    await query.answer()
    try:
        path = _backup_index_path(int(query.data.split(":", 1)[1]))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    with path.open("rb") as handle:
        await context.bot.send_document(query.from_user.id, handle, caption=f"💾 {path.name}")


async def _notify_pending_approval(context: ContextTypes.DEFAULT_TYPE, row: dict[str, Any]) -> None:
    keyboard = InlineKeyboardMarkup(
        [[
            InlineKeyboardButton("✅ تأیید دوم", callback_data=f"approval_accept:{row['token']}"),
            InlineKeyboardButton("❌ رد", callback_data=f"approval_reject:{row['token']}"),
        ]]
    )
    for admin_id in _admin_ids_for_permission(PERMISSION_TWO_STEP_APPROVALS):
        if str(admin_id) == str(row.get("requested_by")):
            continue
        try:
            await context.bot.send_message(
                admin_id,
                "🔐 <b>درخواست تأیید عملیات حساس</b>\n"
                f"درخواست‌کننده: <code>{row.get('requested_by')}</code>\n"
                f"عملیات: <b>{esc(row.get('operation'))}</b>\n"
                f"شرح: {esc(row.get('description'))}\n"
                f"مهلت: {display_dt(row.get('expires_at'))}",
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        except TelegramError:
            logger.warning("Could not send two-step approval to admin %s", admin_id)


async def backup_restore_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_BACKUPS):
        return
    query = update.callback_query
    await query.answer()
    try:
        path = _backup_index_path(int(query.data.split(":", 1)[1]))
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    if operation_requires_approval(load_db(), "restore_backup"):
        row = with_db(
            lambda db: create_pending_approval(
                db,
                "restore_backup",
                {"filename": path.name},
                query.from_user.id,
                description=f"بازیابی دیتابیس از {path.name}",
            )
        )
        await _notify_pending_approval(context, row)
        await edit(query, "🔐 درخواست بازیابی برای تأیید ادمین دوم ارسال شد.", back("a_backups"))
        return
    payload = load_backup(path, SETTINGS.backup_dir)
    safety = create_backup(load_db(), SETTINGS.backup_dir, label="before-restore")
    with_db(lambda db: (db.clear(), db.update(payload)))
    await edit(
        query,
        f"✅ دیتابیس از بکاپ بازیابی شد.\nبکاپ ایمنی قبل از بازیابی: <code>{esc(safety.name)}</code>",
        back("admin_home"),
    )


APPROVAL_OPERATION_LABELS = {
    "restore_backup": "بازیابی بکاپ",
    "broadcast_all": "ارسال همگانی",
    "bulk_vip_extension": "تمدید گروهی VIP",
    "admin_remove": "حذف ادمین",
    "admin_all_permissions": "همه مجوزهای ادمین",
}


async def a_approvals(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TWO_STEP_APPROVALS):
        return
    query = update.callback_query
    await query.answer()
    settings = with_db(approval_settings)
    pending = with_db(pending_approvals)
    active_operations = set(settings.get("operations", []))
    rows = [[InlineKeyboardButton("روشن/خاموش سیستم", callback_data="approval_toggle")]]
    operation_buttons = [
        InlineKeyboardButton(
            f"{'✅' if operation in active_operations else '❌'} {label}",
            callback_data=f"approval_op:{operation}",
        )
        for operation, label in APPROVAL_OPERATION_LABELS.items()
    ]
    rows.extend([operation_buttons[index : index + 2] for index in range(0, len(operation_buttons), 2)])
    rows.append(
        [
            InlineKeyboardButton("⏱ ۱۵ دقیقه", callback_data="approval_expiry:15"),
            InlineKeyboardButton("⏱ ۳۰ دقیقه", callback_data="approval_expiry:30"),
            InlineKeyboardButton("⏱ ۶۰ دقیقه", callback_data="approval_expiry:60"),
        ]
    )
    lines = [
        "🔐 <b>کنترل دومرحله‌ای</b>",
        f"وضعیت: <b>{'فعال' if settings.get('enabled') else 'غیرفعال'}</b>",
        f"مهلت تأیید: <b>{int(settings.get('expires_minutes', 30))} دقیقه</b>",
        f"درخواست در انتظار: <b>{len(pending)}</b>",
        "هر عملیات حساس را جداگانه روشن یا خاموش کنید.",
        "",
    ]
    for row in pending[:20]:
        lines.append(
            f"• #{row.get('id')} | {esc(row.get('operation'))} | درخواست‌کننده <code>{row.get('requested_by')}</code>"
        )
        rows.append(
            [
                InlineKeyboardButton("✅ تأیید", callback_data=f"approval_accept:{row['token']}"),
                InlineKeyboardButton("❌ رد", callback_data=f"approval_reject:{row['token']}"),
            ]
        )
    rows += back("admin_home")
    await edit(query, "\n".join(lines), rows)


async def approval_toggle_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TWO_STEP_APPROVALS):
        return
    query = update.callback_query
    await query.answer()
    def toggle(db: dict[str, Any]) -> bool:
        settings = approval_settings(db)
        settings["enabled"] = not bool(settings.get("enabled"))
        settings["updated_at"] = utc_iso()
        return bool(settings["enabled"])
    enabled = with_db(toggle)
    await query.answer("فعال شد" if enabled else "غیرفعال شد", show_alert=True)
    await a_approvals(update, context)


async def approval_operation_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TWO_STEP_APPROVALS):
        return
    query = update.callback_query
    await query.answer()
    operation = query.data.split(":", 1)[1]
    if operation not in APPROVAL_OPERATION_LABELS:
        await query.answer("عملیات نامعتبر است", show_alert=True)
        return

    def toggle(db: dict[str, Any]) -> bool:
        settings = approval_settings(db)
        operations = set(settings.get("operations", []))
        if operation in operations:
            operations.remove(operation)
            enabled = False
        else:
            operations.add(operation)
            enabled = True
        settings["operations"] = [name for name in APPROVAL_OPERATION_LABELS if name in operations]
        settings["updated_at"] = utc_iso()
        return enabled

    enabled = with_db(toggle)
    await query.answer("برای این عملیات فعال شد" if enabled else "برای این عملیات غیرفعال شد", show_alert=True)
    await a_approvals(update, context)


async def approval_expiry_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TWO_STEP_APPROVALS):
        return
    query = update.callback_query
    await query.answer()
    minutes = int(query.data.split(":", 1)[1])
    if minutes not in {15, 30, 60}:
        await query.answer("زمان نامعتبر است", show_alert=True)
        return
    with_db(lambda db: approval_settings(db).update({"expires_minutes": minutes, "updated_at": utc_iso()}))
    await query.answer(f"مهلت روی {minutes} دقیقه تنظیم شد", show_alert=True)
    await a_approvals(update, context)


async def _execute_approved_action(context: ContextTypes.DEFAULT_TYPE, row: dict[str, Any]) -> str:
    operation = row.get("operation")
    payload = row.get("payload", {})
    if operation == "restore_backup":
        path = SETTINGS.backup_dir / str(payload.get("filename"))
        restored = load_backup(path, SETTINGS.backup_dir)
        safety = create_backup(load_db(), SETTINGS.backup_dir, label="before-restore")
        with_db(lambda db: (db.clear(), db.update(restored)))
        return f"دیتابیس از {path.name} بازیابی شد؛ بکاپ ایمنی {safety.name} ساخته شد"
    if operation == "admin_remove":
        uid = str(payload.get("uid"))
        with_db(lambda db: remove_delegated_admin(db, uid))
        return f"ادمین {uid} حذف شد"
    if operation == "admin_all_permissions":
        uid = str(payload.get("uid"))
        mode = str(payload.get("mode"))
        with_db(lambda db: set_permissions(db, uid, ALL_PERMISSIONS if mode == "on" else (), row.get("requested_by")))
        return f"مجوزهای ادمین {uid} بروزرسانی شد"
    if operation == "bulk_vip_extension":
        days = int(payload.get("days", 0) or 0)
        def extend(db: dict[str, Any]) -> int:
            count = 0
            for uid in list(db.get("vip_users", {})):
                if is_vip(db, uid):
                    activate_vip(db, uid, days)
                    count += 1
            return count
        count = with_db(extend)
        return f"{count} کاربر به مدت {days} روز تمدید شدند"
    if operation == "broadcast_all":
        message = str(payload.get("message") or "")
        sent = 0
        failed = 0
        for uid in user_segments(load_db(), "all"):
            try:
                await context.bot.send_message(uid, message)
                sent += 1
            except TelegramError:
                failed += 1
            if (sent + failed) % 25 == 0:
                await asyncio.sleep(0.8)
        with_db(
            lambda db: db.setdefault("broadcasts", []).append(
                {
                    "admin_id": str(row.get("requested_by")),
                    "segment": "all",
                    "sent": sent,
                    "failed": failed,
                    "created_at": utc_iso(),
                    "two_step": True,
                }
            )
        )
        return f"ارسال همگانی انجام شد؛ موفق {sent}، ناموفق {failed}"
    raise ValueError("عملیات تأییدشده پشتیبانی نمی‌شود")


async def approval_review_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_TWO_STEP_APPROVALS):
        return
    query = update.callback_query
    await query.answer()
    action, token = query.data.split(":", 1)
    approve = action.endswith("accept")
    try:
        row = with_db(lambda db: resolve_pending_approval(db, token, query.from_user.id, approve))
        result = "درخواست رد شد"
        if approve:
            result = await _execute_approved_action(context, row)
            with_db(
                lambda db: next(
                    (
                        item.update({"executed_at": utc_iso(), "execution_result": result})
                        for item in db.get("pending_admin_actions", [])
                        if item.get("token") == token
                    ),
                    None,
                )
            )
        with_db(lambda db: audit(db, query.from_user.id, "two_step_review", f"{token}:{approve}"))
    except (ValueError, TelegramError) as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await mark_callback_message(query, "✅ " + result if approve else "❌ درخواست رد شد")
    try:
        await context.bot.send_message(int(row["requested_by"]), f"🔐 نتیجه عملیات: {result}")
    except TelegramError:
        pass


async def signal_analysts(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    rows = analyst_performance(load_db())
    lines = ["🏅 <b>رتبه‌بندی تحلیل‌گران</b>", ""]
    for index, item in enumerate(rows[:20], start=1):
        lines.append(
            f"{index}. ادمین <code>{esc(item['admin_id'])}</code> | سیگنال {item['total']} | "
            f"وین‌ریت <b>{item['win_rate']:.1f}%</b> | میانگین R/R <b>{item['average_rr']:.2f}</b> | "
            f"سود ثبت‌شده <b>{item['profit_sum']:.2f}%</b> | بهترین نماد <b>{esc(item['best_symbol'])}</b>"
        )
    if not rows:
        lines.append("داده‌ای برای رتبه‌بندی وجود ندارد.")
    await edit(query, "\n".join(lines), back("a_signal_results"))


async def signal_tracking_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    settings = load_db().get("settings", {}).get("signalTracking", {})
    enabled = bool(settings.get("enabled", True))
    auto_publish = bool(settings.get("auto_publish", False))
    supported = "XAUUSD، EURUSD، GBPUSD، USDJPY"
    rows = [
        [InlineKeyboardButton("روشن/خاموش ردیابی", callback_data="sig_tracking_toggle:enabled")],
        [InlineKeyboardButton("روشن/خاموش انتشار خودکار", callback_data="sig_tracking_toggle:auto_publish")],
        [InlineKeyboardButton("🔍 بررسی همین حالا", callback_data="sig_tracking_run")],
        back("a_signal_results")[0],
    ]
    await edit(
        query,
        "🤖 <b>ردیابی خودکار سیگنال</b>\n\n"
        f"ردیابی: <b>{'فعال' if enabled else 'غیرفعال'}</b>\n"
        f"انتشار خودکار نتیجه: <b>{'فعال' if auto_publish else 'نیازمند تأیید ادمین'}</b>\n"
        f"نمادهای پشتیبانی‌شده: <code>{supported}</code>\n\n"
        "برای جلوگیری از نتیجه اشتباه، حالت پیش‌فرض فقط پیشنهاد نتیجه به ادمین است.",
        rows,
    )


async def signal_tracking_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    key = query.data.split(":", 1)[1]
    def toggle(db: dict[str, Any]) -> bool:
        settings = db.setdefault("settings", {}).setdefault("signalTracking", {})
        settings[key] = not bool(settings.get(key, key == "enabled"))
        settings["updated_at"] = utc_iso()
        return bool(settings[key])
    value = with_db(toggle)
    await query.answer("فعال شد" if value else "غیرفعال شد", show_alert=True)
    await signal_tracking_panel(update, context)


async def _run_signal_tracking(context: ContextTypes.DEFAULT_TYPE) -> int:
    db = load_db()
    settings = db.get("settings", {}).get("signalTracking", {})
    if not settings.get("enabled", True):
        return 0
    symbols = {
        str(row.get("symbol") or "").upper().replace("/", "")
        for row in db.get("signals", [])
        if isinstance(row, dict) and str(row.get("status") or "open") not in FINAL_SIGNAL_STATUSES
    }
    prices: dict[str, float] = {}
    for symbol in symbols & {"XAUUSD", "EURUSD", "GBPUSD", "USDJPY"}:
        try:
            prices[symbol] = await fetch_price(symbol)
        except Exception:
            logger.warning("Could not fetch tracking price for %s", symbol)
    proposals = with_db(lambda database: tracking_candidates(database, prices))
    auto_publish = bool(settings.get("auto_publish", False))
    for proposal in proposals:
        if auto_publish:
            row = with_db(
                lambda database, item=proposal: set_signal_lifecycle(
                    database,
                    item["signal_id"],
                    item["event"],
                    "auto",
                    price=item["price"],
                    source="price_tracker",
                )
            )
            await _refresh_signal_channel_messages(context.bot, row)
            await _publish_signal_update(context.bot, row, _signal_result_message(row))
        else:
            keyboard = InlineKeyboardMarkup(
                [[
                    InlineKeyboardButton(
                        "✅ ثبت نتیجه",
                        callback_data=f"sig_track_accept:{proposal['signal_id']}:{proposal['event']}",
                    ),
                    InlineKeyboardButton(
                        "❌ رد پیشنهاد",
                        callback_data=f"sig_track_reject:{proposal['signal_id']}:{proposal['event']}",
                    ),
                ]]
            )
            for admin_id in _admin_ids_for_permission(PERMISSION_SIGNAL_RESULTS):
                try:
                    await context.bot.send_message(
                        admin_id,
                        "🤖 <b>پیشنهاد ردیاب قیمت</b>\n"
                        f"سیگنال: <code>#{proposal.get('display_number', proposal['signal_id'])}</code> | {esc(proposal['symbol'])}\n"
                        f"قیمت: <code>{proposal['price']}</code>\n"
                        f"رویداد پیشنهادی: <b>{esc(signal_status_label(proposal['event']))}</b>",
                        parse_mode=ParseMode.HTML,
                        reply_markup=keyboard,
                    )
                except TelegramError:
                    pass
    return len(proposals)


async def signal_tracking_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await _run_signal_tracking(context)
    except Exception:
        logger.exception("Signal tracking cycle failed")


async def signal_tracking_run(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer("در حال بررسی…")
    count = await _run_signal_tracking(context)
    await query.answer(f"{count} رویداد جدید پیدا شد", show_alert=True)


async def signal_tracking_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, PERMISSION_SIGNAL_RESULTS):
        return
    query = update.callback_query
    await query.answer()
    action, signal_id_text, event = query.data.split(":", 2)
    if action.endswith("reject"):
        await mark_callback_message(query, "❌ پیشنهاد رد شد")
        return
    try:
        row = with_db(
            lambda db: set_signal_lifecycle(
                db, int(signal_id_text), event, query.from_user.id, source="tracker_confirmed"
            )
        )
    except ValueError as exc:
        await query.answer(str(exc), show_alert=True)
        return
    await _refresh_signal_channel_messages(context.bot, row)
    await _publish_signal_update(context.bot, row, _signal_result_message(row))
    await mark_callback_message(query, "✅ نتیجه ثبت شد")

# ───────────────────────────── Application setup ──────────────────────────────
async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await reply(update, f"👤 User ID: <code>{update.effective_user.id}</code>\n💬 Chat ID: <code>{update.effective_chat.id}</code>")



async def heartbeat_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    write_heartbeat(
        SETTINGS.heartbeat_file,
        status="running",
        details={"bot_username": SETTINGS.bot_username},
    )


async def post_shutdown(application: Application) -> None:
    try:
        write_heartbeat(
            SETTINGS.heartbeat_file,
            status="stopped",
            details={"bot_username": SETTINGS.bot_username},
        )
    except OSError:
        logger.exception("Could not write shutdown heartbeat")
    try:
        from modules.signal import shutdown_signal_executor
        shutdown_signal_executor()
    except Exception:
        logger.exception("Could not shut down signal image executor")


async def check_order_notifications(context: ContextTypes.DEFAULT_TYPE) -> None:
    # Recover abandoned approval claims. Any one-use invite created before a
    # process crash is revoked best-effort before the order becomes pending.
    stale_rows = with_db(stale_vip_order_claims)
    for order in stale_rows:
        revoke_error = ""
        invite_link = str(order.get("processing_invite_link") or "")
        if invite_link:
            try:
                await context.bot.revoke_chat_invite_link(
                    chat_id=SETTINGS.private_channel_id,
                    invite_link=invite_link,
                )
            except BadRequest:
                # Already revoked/expired/not found is safe for recovery.
                pass
            except TelegramError as exc:
                revoke_error = f"invite revoke failed: {exc.__class__.__name__}"
                logger.warning("Could not revoke stale approval invite for %s", order.get("order_id"))
        stale_order_id = str(order.get("order_id"))
        with_db(
            lambda db, oid=stale_order_id, err=revoke_error: recover_stale_order_claim(db, oid, err)
        )

    def collect(db: dict) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        admin_rows = [
            dict(order)
            for order in db.get("vip_orders", [])
            if isinstance(order, dict)
            and order.get("status") == "pending"
            and not order.get("admin_notified_at")
            and _notification_due(order, "admin")
        ][-20:]
        user_rows = [
            dict(order)
            for order in db.get("vip_orders", [])
            if isinstance(order, dict)
            and order.get("status") in {"approved", "rejected"}
            and not order.get("user_notified_at")
            and _notification_due(order, "user")
        ][-50:]
        return admin_rows, user_rows

    admin_rows, user_rows = with_db(collect)
    for order in admin_rows:
        success = await _notify_admins_about_order(context.bot, order)
        with_db(
            lambda db, oid=order["order_id"], ok=success: _mark_order_admin_notified(db, oid)
            if ok
            else _mark_order_admin_notify_failed(db, oid)
        )
    for order in user_rows:
        success = await _notify_order_user(context.bot, order)
        with_db(lambda db, oid=order["order_id"], ok=success: _mark_order_user_notification(db, oid, ok))


async def check_contest_deadlines(context: ContextTypes.DEFAULT_TYPE) -> None:
    candidates = with_db(refresh_all_contests)
    if not candidates:
        return
    labels = {"price": "قیمت", "chart": "چارت", "candle": "کندل"}
    for item in candidates:
        text = (
            f"⏰ زمان مسابقه {labels.get(item.get('type'), item.get('type'))} پایان یافت.\n"
            f"شناسه: <code>{esc(item.get('id'))}</code>\n"
            "برای ثبت نتیجه وارد پنل مسابقات شوید."
        )
        delivered = False
        errors: list[str] = []
        for admin_id in _admin_ids_for_permission(PERMISSION_CONTESTS):
            try:
                await context.bot.send_message(admin_id, text, parse_mode=ParseMode.HTML)
                delivered = True
            except TelegramError as exc:
                errors.append(exc.__class__.__name__)
                logger.warning("Could not notify admin %s about contest deadline", admin_id)
        error_summary = ",".join(errors)
        with_db(
            lambda db, row=item, ok=delivered, err=error_summary: mark_deadline_notification_result(
                db,
                str(row.get("type")),
                str(row.get("id")),
                success=ok,
                error=err,
            )
        )



async def post_init(application: Application) -> None:
    load_db()  # creates/migrates the database before accepting updates
    if application.job_queue is None:
        raise RuntimeError('JobQueue is unavailable. Install "python-telegram-bot[job-queue]".')
    write_heartbeat(
        SETTINGS.heartbeat_file,
        status="running",
        details={"bot_username": SETTINGS.bot_username},
    )
    application.job_queue.run_repeating(
        heartbeat_job,
        interval=SETTINGS.heartbeat_interval_seconds,
        first=SETTINGS.heartbeat_interval_seconds,
        name="application-heartbeat",
    )
    application.job_queue.run_repeating(
        check_expired_vips,
        interval=SETTINGS.vip_check_interval_seconds,
        first=15,
        name="vip-expiry-check",
    )
    application.job_queue.run_repeating(
        check_contest_deadlines,
        interval=SETTINGS.contest_check_interval_seconds,
        first=30,
        name="contest-deadline-check",
    )
    application.job_queue.run_repeating(
        check_order_notifications,
        interval=SETTINGS.order_notification_interval_seconds,
        first=45,
        name="order-notification-retry",
    )
    application.job_queue.run_repeating(
        check_price_alerts_job,
        interval=120,
        first=60,
        name="personal-price-alerts",
    )
    application.job_queue.run_repeating(
        automation_job,
        interval=3600,
        first=90,
        name="management-automation",
    )
    application.job_queue.run_repeating(
        signal_tracking_job,
        interval=300,
        first=120,
        name="signal-price-tracking",
    )
    application.job_queue.run_repeating(
        scheduled_signal_job,
        interval=60,
        first=20,
        name="scheduled-signal-publisher",
    )
    application.job_queue.run_repeating(
        market_morning_job,
        interval=300,
        first=75,
        name="morning-market-briefing",
    )
    await application.bot.set_my_commands(
        [
            ("start", "شروع و نمایش مرکز فرمان"),
            ("menu", "بازکردن منوی دسته‌بندی‌شده"),
            ("signals", "مشاهده سیگنال‌های کانال"),
            ("prices", "مشاهده قیمت بازار"),
            ("account", "داشبورد حساب من"),
            ("support", "پشتیبانی و تیکت‌ها"),
            ("id", "نمایش شناسه کاربر و چت"),
            ("cancel", "لغو عملیات جاری"),
        ]
    )
    me = await application.bot.get_me()
    logger.info("VordexFX bot started as @%s", me.username)



async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled update error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text("❌ خطای پیش‌بینی‌نشده‌ای رخ داد. دوباره تلاش کنید.")
        except TelegramError:
            pass


async def unknown_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Recover stale buttons by opening their nearest live menu instead of leaving them dead."""
    query = update.callback_query
    data = str(query.data or "")
    context.user_data.clear()

    recovery_routes = (
        (("buy_",), u_vip),
        (("calc:", "risk:"), u_calc),
        (("contest_price", "contest_candle", "chart_answer:"), u_contests),
        (("sig_result", "sig_stats", "a_signal_results"), a_signal_results),
        (("sig_",), a_signal),
        (("vip_field:",), a_vip_settings),
        (("disc_",), a_disc),
        (("price_alert", "pa_", "usdt_convert"), u_price),
        (("admin_user", "admin_private", "bcast_", "a_users", "a_broadcast"), admin_home),
        (("admin_add", "admin_manage:", "admin_perm:", "admin_perm_all:", "admin_remove:", "a_admins"), a_admins),
        (("reward_points:", "a_reward_points"), a_reward_points),
        (("lesson_",), a_edu),
        (("mission_",), a_missions),
        (("vip_extend", "vip_days:"), a_vip_ext),
        (("ticket_u",), u_support),
        (("ticket_a",), a_tickets),
        (("faq_add", "faq_delete:"), a_faq),
        (("faq:",), u_faq),
        (("price_contest", "pc_", "chart_contest", "chart_duration:", "chart_final:", "candle_contest", "candle_duration:", "contest_rewards_set"), a_contest),
        (("approve:", "reject:", "pending_detail:", "a_pending:"), a_pending),
        (("reward_done:",), a_reward_requests),
        (("redeem:",), u_rewards),
        (("edu_cat:", "lesson:"), u_edu),
        (("price:", "price_energy", "iran_prices", "crypto_", "stock_"), u_price),
        (("nav_user:",), home_callback),
        (("admin_cat:",), admin_home),
        (("u_signal_portal", "user_signal_"), user_signal_portal),
        (("a_signal_cycle",), admin_signal_cycle),
        (("mi_admin", "mi_news", "mi_scenario", "a_market_intel"), a_market_intel),
        (("mi_", "u_market_intel"), u_market_intel),
    )
    for prefixes, callback in recovery_routes:
        if any(data == prefix or data.startswith(prefix) for prefix in prefixes):
            await callback(update, context)
            return

    await query.answer("منوی دکمه قدیمی تازه‌سازی شد.", show_alert=False)
    await edit(query, user_home_text(query.from_user.id), main_menu(query.from_user.id))


def build_application() -> Application:
    app = Application.builder().token(SETTINGS.bot_token).post_init(post_init).post_shutdown(post_shutdown).build()

    buy_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(buy_has_coupon, pattern=r"^buy_has_coupon$"),
            CallbackQueryHandler(buy_no_coupon, pattern=r"^buy_no_coupon$"),
        ],
        states={
            BUY_COUPON: [MessageHandler(filters.TEXT & ~filters.COMMAND, buy_coupon_text)],
            BUY_RECEIPT: [
                MessageHandler(filters.PHOTO, buy_receipt),
                MessageHandler(~filters.PHOTO & ~filters.COMMAND, buy_receipt_invalid),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(u_vip, pattern=r"^u_vip$")],
        allow_reentry=True,
        per_message=False,
    )

    calc_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(u_calc, pattern=r"^u_calc$")],
        states={
            CALC_SYMBOL: [CallbackQueryHandler(calc_symbol, pattern=r"^calc:")],
            CALC_BALANCE: [MessageHandler(filters.TEXT & ~filters.COMMAND, calc_balance)],
            CALC_RISK: [
                CallbackQueryHandler(calc_risk_button, pattern=r"^risk:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, calc_risk_text),
            ],
            CALC_ENTRY: [MessageHandler(filters.TEXT & ~filters.COMMAND, calc_entry)],
            CALC_SL: [MessageHandler(filters.TEXT & ~filters.COMMAND, calc_stop)],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(u_calc, pattern=r"^u_calc$"),
            CallbackQueryHandler(home_callback, pattern=r"^home$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    user_contest_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(contest_price_join, pattern=r"^contest_price$"),
            CallbackQueryHandler(contest_candle_join, pattern=r"^contest_candle$"),
        ],
        states={
            PRICE_GUESS: [MessageHandler(filters.TEXT & ~filters.COMMAND, contest_price_guess)],
            CANDLE_GUESS: [MessageHandler(filters.TEXT & ~filters.COMMAND, candle_guess)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(u_contests, pattern=r"^u_contests$")],
        allow_reentry=True,
        per_message=False,
    )

    signal_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(a_signal, pattern=r"^a_signal$")],
        states={
            SIG_SYMBOL: [
                CallbackQueryHandler(signal_symbol, pattern=r"^sig_symbol:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, signal_symbol_text),
            ],
            SIG_TYPE: [CallbackQueryHandler(signal_side, pattern=r"^sig_side:")],
            SIG_ENTRY: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_entry)],
            SIG_TP: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_targets)],
            SIG_SL: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_stop)],
            SIG_RISK: [
                CallbackQueryHandler(signal_risk_button, pattern=r"^sig_risk:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, signal_risk_text),
            ],
            SIG_TIMEFRAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_timeframe)],
            SIG_ANALYSIS: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_analysis)],
            SIG_VOLATILITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_volatility)],
            SIG_STRATEGY: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_strategy)],
            SIG_CONFIDENCE: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_confidence)],
            SIG_NOTES: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_notes)],
            SIG_TARGET: [
                CallbackQueryHandler(signal_target, pattern=r"^sig_target:(?:public|private|both)$"),
                CallbackQueryHandler(signal_preview_target, pattern=r"^sig_preview_target$"),
                CallbackQueryHandler(signal_publish_now, pattern=r"^sig_publish_now$"),
                CallbackQueryHandler(signal_schedule_start, pattern=r"^sig_schedule_start$"),
            ],
            SIG_SCHEDULE_TIME: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_schedule_input)],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(a_signal, pattern=r"^a_signal$"),
            CallbackQueryHandler(admin_home, pattern=r"^admin_home$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    vip_settings_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(a_vip_settings, pattern=r"^a_vip_settings$")],
        states={
            VIP_FIELD_VALUE: [
                CallbackQueryHandler(vip_field_select, pattern=r"^vip_field:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, vip_field_value),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(a_vip_settings, pattern=r"^a_vip_settings$"),
            CallbackQueryHandler(admin_home, pattern=r"^admin_home$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    discount_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(disc_create_start, pattern=r"^disc_create$"),
            CallbackQueryHandler(disc_send_start, pattern=r"^disc_send$"),
            CallbackQueryHandler(disc_random_start, pattern=r"^disc_random$"),
        ],
        states={
            DISC_PERCENT: [
                CallbackQueryHandler(disc_percent_select, pattern=r"^disc_percent:"),
                CallbackQueryHandler(disc_refill_do, pattern=r"^disc_refill_do:"),
            ],
            DISC_SEND_UID: [MessageHandler(filters.TEXT & ~filters.COMMAND, disc_send_uid)],
            DISC_SEND_PERCENT: [CallbackQueryHandler(disc_send_percent, pattern=r"^disc_send_percent:")],
            DISC_RANDOM_PERCENT: [CallbackQueryHandler(disc_random_percent, pattern=r"^disc_random_percent:")],
            DISC_RANDOM_COUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, disc_random_count)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_disc, pattern=r"^a_disc$")],
        allow_reentry=True,
        per_message=False,
    )

    price_alert_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(price_alert_new, pattern=r"^price_alert_new$"),
            CallbackQueryHandler(usdt_convert_start, pattern=r"^usdt_convert$"),
        ],
        states={
            PRICE_ALERT_ASSET: [CallbackQueryHandler(price_alert_asset, pattern=r"^pa_asset:")],
            PRICE_ALERT_CONDITION: [CallbackQueryHandler(price_alert_condition, pattern=r"^pa_cond:")],
            PRICE_ALERT_VALUE: [MessageHandler(filters.TEXT & ~filters.COMMAND, price_alert_value)],
            USDT_CONVERT_AMOUNT: [MessageHandler(filters.TEXT & ~filters.COMMAND, usdt_convert_amount)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(u_price, pattern=r"^u_price$")],
        allow_reentry=True,
        per_message=False,
    )

    crypto_search_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(crypto_search_start, pattern=r"^crypto_search$")],
        states={
            CRYPTO_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, crypto_search_input),
                CallbackQueryHandler(crypto_search_pick, pattern=r"^crypto_pick:[a-z0-9-]+$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(crypto_search_start, pattern=r"^crypto_search$"),
            CallbackQueryHandler(crypto_menu, pattern=r"^crypto_menu$"),
            CallbackQueryHandler(u_price, pattern=r"^u_price$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    stock_search_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(stock_search_start, pattern=r"^stock_search$")],
        states={
            STOCK_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, stock_search_input),
                CallbackQueryHandler(stock_search_pick, pattern=r"^stock_pick:[A-Z0-9.\-]+$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(stock_search_start, pattern=r"^stock_search$"),
            CallbackQueryHandler(stock_menu, pattern=r"^stock_menu$"),
            CallbackQueryHandler(u_price, pattern=r"^u_price$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    admin_user_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(a_users, pattern=r"^a_users$"),
            CallbackQueryHandler(admin_user_points_start, pattern=r"^admin_user_points:"),
            CallbackQueryHandler(admin_user_ban_start, pattern=r"^admin_user_ban:"),
            CallbackQueryHandler(admin_private_add_start, pattern=r"^admin_private_add$"),
        ],
        states={
            ADMIN_USER_SEARCH: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_user_search)],
            ADMIN_USER_POINTS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_user_points_input)],
            ADMIN_USER_BAN_REASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_user_ban_reason)],
            ADMIN_PRIVATE_CHANNEL_DAYS: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_private_add_days)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(admin_home, pattern=r"^admin_home$")],
        allow_reentry=True,
        per_message=False,
    )

    admin_access_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_add_start, pattern=r"^admin_add$")],
        states={ADMIN_ADD_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, admin_add_id_input)]},
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(a_admins, pattern=r"^a_admins$"),
            CallbackQueryHandler(admin_home, pattern=r"^admin_home$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    broadcast_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(a_broadcast, pattern=r"^a_broadcast$")],
        states={
            BROADCAST_SEGMENT: [CallbackQueryHandler(broadcast_segment, pattern=r"^bcast_segment:")],
            BROADCAST_MESSAGE: [MessageHandler(filters.TEXT & ~filters.COMMAND, broadcast_message)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(admin_home, pattern=r"^admin_home$")],
        allow_reentry=True,
        per_message=False,
    )

    reward_points_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(reward_points_select, pattern=r"^reward_points:")],
        states={REWARD_POINTS_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, reward_points_input)]},
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_reward_points, pattern=r"^a_reward_points$")],
        allow_reentry=True,
        per_message=False,
    )

    lesson_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(lesson_add_start, pattern=r"^lesson_add$")],
        states={LESSON_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, lesson_add_input)]},
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_edu, pattern=r"^a_edu$")],
        allow_reentry=True,
        per_message=False,
    )

    mission_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(mission_add_start, pattern=r"^mission_add$"),
            CallbackQueryHandler(mission_manual_start, pattern=r"^mission_manual$"),
        ],
        states={
            MISSION_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, mission_add_input)],
            MISSION_MANUAL_UID: [MessageHandler(filters.TEXT & ~filters.COMMAND, mission_manual_uid)],
            MISSION_MANUAL_ID: [CallbackQueryHandler(mission_manual_complete, pattern=r"^mission_manual_id:")],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_missions, pattern=r"^a_missions$")],
        allow_reentry=True,
        per_message=False,
    )

    vip_extension_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(vip_extend_one_start, pattern=r"^vip_extend_one$"),
            CallbackQueryHandler(vip_extend_all_start, pattern=r"^vip_extend_all$"),
        ],
        states={
            VIP_EXT_UID: [MessageHandler(filters.TEXT & ~filters.COMMAND, vip_extend_uid)],
            VIP_EXT_DAYS: [CallbackQueryHandler(vip_extend_days, pattern=r"^vip_days:")],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_vip_ext, pattern=r"^a_vip_ext$")],
        allow_reentry=True,
        per_message=False,
    )

    ticket_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(ticket_new_start, pattern=r"^ticket_new$"),
            CallbackQueryHandler(ticket_user_reply_start, pattern=r"^ticket_u_reply:\d+$"),
            CallbackQueryHandler(ticket_admin_reply_start, pattern=r"^ticket_a_reply:\d+$"),
        ],
        states={
            TICKET_NEW_MESSAGE: [MessageHandler(filters.TEXT & ~filters.COMMAND, ticket_new_message)],
            TICKET_USER_REPLY: [MessageHandler(filters.TEXT & ~filters.COMMAND, ticket_user_reply_message)],
            TICKET_ADMIN_REPLY: [MessageHandler(filters.TEXT & ~filters.COMMAND, ticket_admin_reply_message)],
        },
        fallbacks=[
            CommandHandler("cancel", cancel_command),
            CallbackQueryHandler(u_support, pattern=r"^u_support$"),
            CallbackQueryHandler(a_tickets, pattern=r"^a_tickets$"),
        ],
        allow_reentry=True,
        per_message=False,
    )

    faq_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(faq_add_start, pattern=r"^faq_add$")],
        states={
            FAQ_ADD_QUESTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, faq_add_question)],
            FAQ_ADD_ANSWER: [MessageHandler(filters.TEXT & ~filters.COMMAND, faq_add_answer)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_faq, pattern=r"^a_faq$")],
        allow_reentry=True,
        per_message=False,
    )

    contest_reward_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(contest_rewards_start, pattern=r"^contest_rewards_set$")],
        states={CONTEST_REWARD_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, contest_rewards_input)]},
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_contest, pattern=r"^a_contest$")],
        allow_reentry=True,
        per_message=False,
    )

    admin_contest_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(price_contest_start, pattern=r"^price_contest_start$"),
            CallbackQueryHandler(price_contest_end, pattern=r"^price_contest_end$"),
            CallbackQueryHandler(chart_contest_start, pattern=r"^chart_contest_start$"),
            CallbackQueryHandler(chart_contest_end, pattern=r"^chart_contest_end$"),
            CallbackQueryHandler(candle_contest_start, pattern=r"^candle_contest_start$"),
            CallbackQueryHandler(candle_contest_end, pattern=r"^candle_contest_end$"),
        ],
        states={
            PRICE_CONTEST_SYMBOL: [CallbackQueryHandler(price_contest_symbol, pattern=r"^pc_symbol:")],
            PRICE_CONTEST_MEDIA: [
                CallbackQueryHandler(price_contest_media_skip, pattern=r"^pc_media_skip$"),
                MessageHandler((filters.PHOTO | filters.TEXT) & ~filters.COMMAND, price_contest_media),
            ],
            PRICE_CONTEST_DURATION: [CallbackQueryHandler(price_contest_duration, pattern=r"^pc_duration:")],
            PRICE_CONTEST_FINAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, price_contest_final)],
            CHART_CONTEST_INPUT: [MessageHandler((filters.PHOTO | filters.TEXT) & ~filters.COMMAND, chart_contest_input)],
            CHART_CONTEST_DURATION: [CallbackQueryHandler(chart_contest_duration, pattern=r"^chart_duration:")],
            CHART_CONTEST_FINAL: [CallbackQueryHandler(chart_contest_final, pattern=r"^chart_final:")],
            CANDLE_CONTEST_DURATION: [CallbackQueryHandler(candle_contest_duration, pattern=r"^candle_duration:")],
            CANDLE_CONTEST_FINAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, candle_contest_final)],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(a_contest, pattern=r"^a_contest$")],
        allow_reentry=True,
        per_message=False,
    )

    management_suite_conversation = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(crm_note_start, pattern=r"^crm_note$"),
            CallbackQueryHandler(crm_tag_start, pattern=r"^crm_tag$"),
            CallbackQueryHandler(crm_followup_start, pattern=r"^crm_followup$"),
            CallbackQueryHandler(automation_setting_start, pattern=r"^auto_set:[a-z_]+$"),
            CallbackQueryHandler(shift_set_start, pattern=r"^shift_set:\d+$"),
            CallbackQueryHandler(signal_edit_start, pattern=r"^sig_edit:\d+:(?:stop|entry|add_target|note)$"),
            CallbackQueryHandler(signal_metrics_start, pattern=r"^sig_metrics:\d+$"),
            CallbackQueryHandler(force_join_link_start, pattern=r"^force_join_link_start$"),
            CallbackQueryHandler(education_buy_start, pattern=r"^edu_buy:\d+$"),
        ],
        states={
            CRM_NOTE_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, crm_note_input)],
            CRM_TAG_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, crm_tag_input)],
            CRM_FOLLOWUP_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, crm_followup_input)],
            AUTOMATION_SETTING_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, automation_setting_input)],
            ADMIN_SHIFT_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, shift_set_input)],
            SIGNAL_EDIT_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_edit_input)],
            SIGNAL_METRICS_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, signal_metrics_input)],
            FORCE_JOIN_LINK_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, force_join_link_input)],
            EDUCATION_RECEIPT: [
                MessageHandler(filters.PHOTO, education_receipt),
                MessageHandler(~filters.PHOTO & ~filters.COMMAND, education_receipt_invalid),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_command), CallbackQueryHandler(admin_home, pattern=r"^admin_home$")],
        allow_reentry=True,
        per_message=False,
    )

    app.add_handler(CallbackQueryHandler(force_join_guard), group=-3)
    app.add_handler(MessageHandler(filters.ALL, force_join_guard), group=-3)
    app.add_handler(CallbackQueryHandler(user_activity_guard), group=-2)
    app.add_handler(MessageHandler(filters.ALL, user_activity_guard), group=-2)
    app.add_handler(CallbackQueryHandler(banned_guard), group=-1)
    app.add_handler(MessageHandler(filters.ALL, banned_guard), group=-1)
    app.add_handler(
        MessageHandler(
            filters.ChatType.CHANNEL & filters.REPLY & (filters.TEXT | filters.CAPTION),
            signal_reply_status_handler,
        ),
        group=1,
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", menu_command))
    app.add_handler(CommandHandler("signals", signals_command))
    app.add_handler(CommandHandler("prices", prices_command))
    app.add_handler(CommandHandler("account", account_command))
    app.add_handler(CommandHandler("support", support_command))
    app.add_handler(CommandHandler("id", id_command))
    app.add_handler(CommandHandler("cancel", cancel_command))

    for conversation in (
        buy_conversation,
        calc_conversation,
        user_contest_conversation,
        signal_conversation,
        vip_settings_conversation,
        discount_conversation,
        price_alert_conversation,
        crypto_search_conversation,
        stock_search_conversation,
        admin_user_conversation,
        admin_access_conversation,
        broadcast_conversation,
        reward_points_conversation,
        lesson_conversation,
        mission_conversation,
        vip_extension_conversation,
        ticket_conversation,
        faq_conversation,
        contest_reward_conversation,
        admin_contest_conversation,
        management_suite_conversation,
    ):
        app.add_handler(conversation)

    simple_handlers = [
        (r"^home$", home_callback),
        (r"^nav_user:(?:more|trade|growth|club|account)$", user_navigation),
        (r"^admin_cat:(?:trading|content|sales|users|analytics|system)$", admin_navigation),
        (r"^force_join_check$", force_join_check),
        (r"^admin_home$", admin_home),
        (r"^a_channel_center$", a_channel_center),
        (r"^a_market_intel$", a_market_intel),
        (r"^mi_admin_calendar$", market_admin_calendar),
        (r"^mi_admin_calendar_refresh:(?:today|tomorrow|week)$", market_admin_calendar),
        (r"^mi_calendar_period:(?:today|tomorrow|week)$", market_admin_calendar_period),
        (r"^mi_calendar_back:(?:today|tomorrow|week)$", market_admin_calendar_period),
        (r"^mi_calendar_toggle:\d+$", market_admin_calendar_toggle),
        (r"^mi_calendar_detail:\d+$", market_admin_calendar_detail),
        (r"^mi_calendar_analysis_toggle$", market_admin_calendar_analysis_toggle),
        (r"^mi_calendar_send:(?:public|private|both)$", market_admin_calendar_send),
        (r"^mi_admin_news(?:_refresh)?$", market_admin_news),
        (r"^mi_news_toggle:\d+$", market_admin_news_toggle),
        (r"^mi_news_send:(?:public|private|both)$", market_admin_news_send),
        (r"^mi_admin_scenario:(?:gold|eurusd)$", market_admin_scenario),
        (r"^mi_scenario_send:(?:gold|eurusd):(?:public|private|both)$", market_admin_scenario_send),
        (r"^mi_admin_generate$", market_admin_generate),
        (r"^mi_admin_review:\d+$", market_admin_review),
        (r"^mi_admin_approve:\d+$", market_admin_approve),
        (r"^mi_admin_reject:\d+$", market_admin_reject),
        (r"^mi_admin_regenerate:\d+$", market_admin_regenerate),
        (r"^mi_admin_toggle:auto_generate$", market_admin_toggle),
        (r"^mi_admin_destination$", market_admin_destination),
        (r"^mi_admin_time:\d{4}$", market_admin_time),
        (r"^mi_admin_apis$", market_admin_apis),
        (r"^sig_board:(?:all|public|private):\d+$", signal_board),
        (r"^channel_schedules$", channel_schedules),
        (r"^channel_schedule_cancel:\d+$", channel_schedule_cancel),
        (r"^channel_pin_toggle$", channel_pin_toggle),
        (r"^channel_pin_refresh$", channel_pin_refresh),
        (r"^channel_live_toggle$", channel_live_toggle),
        (r"^force_join_panel$", force_join_panel),
        (r"^force_join_toggle$", force_join_toggle),
        (r"^force_join_test$", force_join_test),
        (r"^a_crm$", a_crm),
        (r"^crm_open:\d+$", crm_open),
        (r"^crm_followup_clear$", crm_followup_clear),
        (r"^crm_orders:\d+$", crm_orders),
        (r"^crm_edu:\d+$", crm_education_orders),
        (r"^a_automations$", a_automations),
        (r"^a_renewals$", a_renewals),
        (r"^auto_toggle:[a-z_]+$", automation_toggle),
        (r"^renewal_run_now$", renewal_run_now),
        (r"^a_shifts$", a_shifts),
        (r"^shift_toggle:\d+$", shift_toggle_handler),
        (r"^a_backups$", a_backups),
        (r"^backup_create$", backup_create_handler),
        (r"^backup_get:\d+$", backup_get_handler),
        (r"^backup_restore:\d+$", backup_restore_handler),
        (r"^a_approvals$", a_approvals),
        (r"^approval_toggle$", approval_toggle_handler),
        (r"^approval_op:[a-z_]+$", approval_operation_toggle),
        (r"^approval_expiry:(?:15|30|60)$", approval_expiry_handler),
        (r"^approval_(?:accept|reject):[A-Za-z0-9]+$", approval_review_handler),
        (r"^a_edu_orders$", a_edu_orders),
        (r"^edu_order_view:EDU-\d+$", education_order_view),
        (r"^edu_order_(?:approve|reject):EDU-\d+$", education_order_review),
        (r"^a_admins$", a_admins),
        (r"^admin_manage:\d+$", admin_manage),
        (r"^admin_perm:\d+:[a-z_]+$", admin_permission_toggle),
        (r"^admin_perm_all:\d+:(?:on|off)$", admin_permissions_all),
        (r"^admin_remove:\d+$", admin_remove),
        (r"^u_account$", u_account),
        (r"^u_signal_portal(?::\d+)?$", user_signal_portal),
        (r"^user_signal_view:\d+$", user_signal_view),
        (r"^user_signal_choice:\d+:(?:taken|skipped)$", user_signal_choice_handler),
        (r"^user_signal_stats$", user_signal_stats),
        (r"^account_vip$", account_vip),
        (r"^account_education$", account_education),
        (r"^account_rewards$", account_rewards),
        (r"^account_activity$", account_activity),
        (r"^u_vip$", u_vip),
        (r"^u_price$", u_price),
        (r"^u_calendar(?::(?:today|tomorrow|week))?$", user_economic_calendar),
        (r"^u_calendar_refresh:(?:today|tomorrow|week)$", user_economic_calendar),
        (r"^price_energy$", market_energy_price),
        (r"^(?:u_market_intel|mi_refresh)$", u_market_intel),
        (r"^mi_view:(?:gold|eurusd|news|economy|energy|filings)$", market_intel_view),
        (r"^mi_latest_brief$", market_latest_brief),
        (r"^crypto_menu$", crypto_menu),
        (r"^crypto_(?:coin|refresh):[a-z0-9-]+$", crypto_coin_view),
        (r"^stock_menu$", stock_menu),
        (r"^stock_(?:quote|refresh):[A-Z0-9.\-]+$", stock_quote_view),
        (r"^price:", price_fetch),
        (r"^iran_prices(?:_refresh)?$", iran_prices),
        (r"^price_alerts$", price_alerts_menu),
        (r"^price_alert_list$", price_alert_list),
        (r"^pa_delete:\d+$", price_alert_delete),
        (r"^u_score$", u_score),
        (r"^u_contests$", u_contests),
        (r"^contest_chart$", contest_chart_join),
        (r"^chart_answer:", chart_answer),
        (r"^u_referral$", u_referral),
        (r"^u_rewards$", u_rewards),
        (r"^u_my_rewards$", u_my_rewards),
        (r"^redeem:", redeem_reward),
        (r"^u_missions$", u_missions),
        (r"^u_edu$", u_edu),
        (r"^edu_type:(?:free|paid)$", edu_type),
        (r"^edu_cat:", edu_category),
        (r"^lesson:", edu_lesson),
        (r"^u_support$", u_support),
        (r"^ticket_user_list$", ticket_user_list),
        (r"^ticket_u:\d+$", ticket_user_detail),
        (r"^u_faq$", u_faq),
        (r"^faq:\d+$", faq_answer),
        (r"^u_leaderboard$", u_leaderboard),
        (r"^approve:", admin_approve),
        (r"^reject:", admin_reject),
        (r"^a_pending(?::\d+)?$", a_pending),
        (r"^pending_detail:[A-Z0-9]+(?::\d+)?$", pending_detail),
        (r"^a_dashboard$", a_dashboard),
        (r"^a_dash:(?:overview|sales|users|support|signals|system)$", admin_dashboard_page),
        (r"^a_logs$", a_logs),
        (r"^a_tickets$", a_tickets),
        (r"^a_tickets_closed$", ticket_admin_closed_list),
        (r"^ticket_a:\d+$", ticket_admin_detail),
        (r"^ticket_a_(?:close|open):\d+$", ticket_admin_status),
        (r"^a_faq$", a_faq),
        (r"^faq_delete:\d+$", faq_delete_admin),
        (r"^a_leaderboard$", a_leaderboard),
        (r"^a_contest_stats$", a_contest_stats),
        (r"^a_reward_requests$", a_reward_requests),
        (r"^a_user_rewards(?::\d+)?$", a_user_rewards),
        (r"^a_reward_points$", a_reward_points),
        (r"^admin_user_unban$", admin_user_unban),
        (r"^admin_private_remove$", admin_private_remove),
        (r"^a_export_csv$", a_export_csv),
        (r"^a_export_full$", admin_export_full),
        (r"^a_export_users$", admin_export_users),
        (r"^a_export_activity$", admin_export_activity),
        (r"^a_export_points$", admin_export_points),
        (r"^a_export_transactions$", admin_export_transactions),
        (r"^a_signal_results$", a_signal_results),
        (r"^a_signal_cycle$", admin_signal_cycle),
        (r"^a_signal_cycle_confirm$", admin_signal_cycle_confirm),
        (r"^a_signal_cycle_reset$", admin_signal_cycle_reset),
        (r"^sig_results_noop$", signal_results_noop),
        (r"^sig_result_view:\d+$", signal_result_view),
        (r"^sig_lifecycle:\d+:[a-z0-9_]+$", signal_lifecycle_handler),
        (r"^sig_edit_menu:\d+$", signal_edit_menu),
        (r"^sig_analysts$", signal_analysts),
        (r"^sig_tracking$", signal_tracking_panel),
        (r"^sig_tracking_toggle:(?:enabled|auto_publish)$", signal_tracking_toggle),
        (r"^sig_tracking_run$", signal_tracking_run),
        (r"^sig_track_(?:accept|reject):\d+:[a-z0-9_]+$", signal_tracking_decision),
        (r"^sig_result_set:\d+:(?:target|stop|cancelled)$", signal_result_set_handler),
        (r"^sig_result_reset:\d+$", signal_result_reset_handler),
        (r"^sig_stats:(?:public|private)$", signal_stats_view),
        (r"^sig_stats_reset:(?:public|private)$", signal_stats_reset),
        (r"^sig_stats_send:(?:public|private):(?:all|7|30)$", signal_stats_send),
        (r"^reward_done:", reward_done),
        (r"^a_disc$", a_disc),
        (r"^disc_list$", disc_list),
        (r"^a_edu$", a_edu),
        (r"^lesson_list$", lesson_list),
        (r"^lesson_delete:", lesson_delete),
        (r"^a_missions$", a_missions),
        (r"^mission_delete_menu$", mission_delete_menu),
        (r"^mission_delete:", mission_delete),
        (r"^a_vip_ext$", a_vip_ext),
        (r"^a_contest$", a_contest),
    ]
    for pattern, callback in simple_handlers:
        app.add_handler(CallbackQueryHandler(callback, pattern=pattern))

    app.add_handler(CallbackQueryHandler(unknown_callback))
    app.add_error_handler(error_handler)
    return app


def main() -> None:
    configure_logging()
    SETTINGS.validate()
    locked = acquire_single_instance(SETTINGS.db_file.parent / ".vordex-bot.lock", wait_seconds=5)
    if not locked:
        logger.info("Process lock disabled for Railway rolling deployment")
    if not SETTINGS.public_channel_id or not SETTINGS.private_channel_id:
        logger.warning("One or more channel IDs are not configured; channel-only features will remain unavailable")
    with_db(ensure_discount_system)
    application = build_application()
    logger.info("Starting polling with resilient Telegram bootstrap retries")
    application.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
        bootstrap_retries=-1,
    )


if __name__ == "__main__":
    main()
