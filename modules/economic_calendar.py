from __future__ import annotations

import asyncio
import html
import logging
import math
import re
import time
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from config import SETTINGS
from core.utils import parse_dt, utc_iso

logger = logging.getLogger(__name__)

PRIMARY_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FALLBACK_URL = "https://cdn-nfs.faireconomy.media/ff_calendar_thisweek.json"
_CACHE_SECONDS = 1800
_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_FETCH_LOCK = asyncio.Lock()

_IMPACT_ORDER = {"high": 3, "medium": 2, "low": 1, "holiday": 0, "non-economic": 0, "": 0}
_CURRENCY_FLAGS = {
    "USD": "🇺🇸",
    "EUR": "🇪🇺",
    "GBP": "🇬🇧",
    "JPY": "🇯🇵",
    "CAD": "🇨🇦",
    "AUD": "🇦🇺",
    "NZD": "🇳🇿",
    "CHF": "🇨🇭",
    "CNY": "🇨🇳",
}
_PERSIAN_ALIASES = {
    "Non-Farm Employment Change": "اشتغال غیرکشاورزی آمریکا (NFP)",
    "Unemployment Rate": "نرخ بیکاری",
    "CPI m/m": "تورم مصرف‌کننده ماهانه",
    "CPI y/y": "تورم مصرف‌کننده سالانه",
    "Core CPI m/m": "تورم هسته ماهانه",
    "Core PCE Price Index m/m": "تورم هسته PCE",
    "Federal Funds Rate": "تصمیم نرخ بهره فدرال رزرو",
    "FOMC Press Conference": "کنفرانس خبری فدرال رزرو",
    "ECB Press Conference": "کنفرانس خبری بانک مرکزی اروپا",
    "Main Refinancing Rate": "تصمیم نرخ بهره بانک مرکزی اروپا",
    "Advance GDP q/q": "رشد اقتصادی آمریکا",
    "Retail Sales m/m": "خرده‌فروشی ماهانه",
    "ISM Manufacturing PMI": "شاخص مدیران خرید تولید آمریکا",
    "ISM Services PMI": "شاخص مدیران خرید خدمات آمریکا",
}
_HIGH_VALUE_TERMS = (
    "non-farm", "nonfarm", "payroll", "unemployment", "cpi", "pce", "fomc", "federal funds",
    "fed chair", "ecb", "refinancing rate", "gdp", "retail sales", "ism manufacturing",
    "ism services", "jolts", "adp", "employment change", "rate statement", "press conference",
)


def _clean(value: Any, limit: int = 300) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _float(value: Any) -> float | None:
    text = _clean(value, 80).replace(",", "").replace("%", "")
    if not text or text in {"-", "—", "n/a", "N/A"}:
        return None
    match = re.search(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _parse_event_datetime(value: Any) -> datetime | None:
    raw = _clean(value, 80)
    if not raw:
        return None
    parsed = parse_dt(raw)
    if parsed is not None:
        return parsed
    # Some calendar exports may omit a colon in the UTC offset.
    fixed = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", raw)
    try:
        parsed = datetime.fromisoformat(fixed.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalize_impact(value: Any) -> str:
    text = _clean(value, 30).casefold()
    if "high" in text:
        return "high"
    if "medium" in text or "med" == text:
        return "medium"
    if "low" in text:
        return "low"
    if "holiday" in text:
        return "holiday"
    return text or "unknown"


def _event_id(country: str, title: str, when: datetime | None) -> str:
    stamp = when.astimezone(UTC).strftime("%Y%m%d%H%M") if when else "unknown"
    slug = re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")[:42] or "event"
    return f"{country}-{stamp}-{slug}"


def normalize_event(item: dict[str, Any]) -> dict[str, Any] | None:
    title = _clean(item.get("title") or item.get("event") or item.get("name"), 220)
    currency = _clean(item.get("country") or item.get("currency"), 10).upper()
    when = _parse_event_datetime(item.get("date") or item.get("datetime") or item.get("timestamp"))
    if not title or not currency or when is None:
        return None
    impact = _normalize_impact(item.get("impact"))
    actual = _clean(item.get("actual"), 60)
    forecast = _clean(item.get("forecast"), 60)
    previous = _clean(item.get("previous"), 60)
    return {
        "id": _event_id(currency, title, when),
        "title": title,
        "title_fa": _PERSIAN_ALIASES.get(title, title),
        "currency": currency,
        "datetime": when.isoformat(),
        "impact": impact,
        "actual": actual,
        "forecast": forecast,
        "previous": previous,
        "source": "Forex Factory weekly export",
        "fetched_at": utc_iso(),
    }


async def _fetch_url(url: str) -> list[dict[str, Any]]:
    timeout = httpx.Timeout(max(8, SETTINGS.request_timeout_seconds))
    headers = {
        "Accept": "application/json,text/plain,*/*",
        "User-Agent": "VordexFXBot/3.13.2 (+economic-calendar)",
    }
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers=headers) as client:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, list):
        raise RuntimeError("پاسخ تقویم اقتصادی معتبر نیست")
    rows: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        normalized = normalize_event(item)
        if normalized:
            rows.append(normalized)
    rows.sort(key=lambda row: str(row.get("datetime") or ""))
    if not rows:
        raise RuntimeError("تقویم اقتصادی خالی دریافت شد")
    return rows


async def fetch_economic_calendar(*, force: bool = False) -> list[dict[str, Any]]:
    global _CACHE
    now = time.monotonic()
    if not force and _CACHE and now - _CACHE[0] < _CACHE_SECONDS:
        return [dict(row) for row in _CACHE[1]]
    async with _FETCH_LOCK:
        now = time.monotonic()
        if not force and _CACHE and now - _CACHE[0] < _CACHE_SECONDS:
            return [dict(row) for row in _CACHE[1]]
        errors: list[str] = []
        for url in (PRIMARY_URL, FALLBACK_URL):
            try:
                rows = await _fetch_url(url)
                _CACHE = (time.monotonic(), rows)
                return [dict(row) for row in rows]
            except Exception as exc:
                errors.append(exc.__class__.__name__)
                logger.warning("Economic calendar provider failed (%s): %s", url.split("/")[2], exc.__class__.__name__)
        if _CACHE:
            return [dict(row) for row in _CACHE[1]]
        raise RuntimeError(f"دریافت تقویم اقتصادی ناموفق بود ({'/'.join(errors) or 'network'})")


def local_datetime(event: dict[str, Any], timezone: str | None = None) -> datetime | None:
    parsed = parse_dt(event.get("datetime"))
    if parsed is None:
        return None
    try:
        zone = ZoneInfo(timezone or SETTINGS.timezone)
    except Exception:
        zone = UTC
    return parsed.astimezone(zone)


def filter_events(
    events: list[dict[str, Any]],
    *,
    period: str = "today",
    local_now: datetime | None = None,
    min_impact: str = "high",
    currencies: set[str] | None = None,
) -> list[dict[str, Any]]:
    try:
        zone = ZoneInfo(SETTINGS.timezone)
    except Exception:
        zone = UTC
    now = local_now.astimezone(zone) if local_now else datetime.now(zone)
    start_day: date
    end_day: date
    if period == "tomorrow":
        start_day = end_day = now.date() + timedelta(days=1)
    elif period == "week":
        start_day = now.date()
        end_day = start_day + timedelta(days=6)
    else:
        start_day = end_day = now.date()
    threshold = _IMPACT_ORDER.get(min_impact, 3)
    output: list[dict[str, Any]] = []
    for event in events:
        when = local_datetime(event, SETTINGS.timezone)
        if when is None or not (start_day <= when.date() <= end_day):
            continue
        currency = str(event.get("currency") or "").upper()
        if currencies and currency not in currencies:
            continue
        impact = str(event.get("impact") or "").casefold()
        importance = _IMPACT_ORDER.get(impact, 0)
        title = str(event.get("title") or "").casefold()
        # Keep explicitly high-value events even if the provider temporarily labels them Medium.
        if importance < threshold and not (threshold >= 3 and any(term in title for term in _HIGH_VALUE_TERMS)):
            continue
        output.append(dict(event))
    output.sort(key=lambda row: str(row.get("datetime") or ""))
    return output


def impact_label(impact: str) -> tuple[str, str]:
    value = str(impact or "").casefold()
    if value == "high":
        return "🔴", "خیلی مهم"
    if value == "medium":
        return "🟠", "متوسط"
    if value == "low":
        return "🟡", "کم"
    return "⚪️", "اطلاع‌رسانی"


def _event_title(event: dict[str, Any]) -> str:
    return _clean(event.get("title_fa") or event.get("title"), 220)


def render_public_calendar(events: list[dict[str, Any]], *, period: str = "today", limit: int = 18) -> str:
    labels = {"today": "امروز", "tomorrow": "فردا", "week": "هفت روز آینده"}
    rows = filter_events(events, period=period, min_impact="high")
    lines = [f"🗓 <b>خبرهای مهم اقتصادی {labels.get(period, 'امروز')}</b>", ""]
    if not rows:
        lines.append("امروز خبر اقتصادی خیلی مهمی در تقویم ثبت نشده است.")
    for event in rows[:limit]:
        when = local_datetime(event)
        if when is None:
            continue
        icon, _label = impact_label(str(event.get("impact") or ""))
        currency = _clean(event.get("currency"), 10)
        flag = _CURRENCY_FLAGS.get(currency, "🌐")
        lines.append(
            f"{icon} {flag} <b>{html.escape(currency)}</b>  •  <code>{when.strftime('%H:%M')}</code>\n"
            f"{html.escape(_event_title(event))}"
        )
        lines.append("")
    lines.extend(
        [
            f"🕒 زمان‌ها بر اساس {html.escape(SETTINGS.timezone)} هستند.",
            "🔒 پیش‌بینی، مقدار قبلی، نتیجه واقعی و تحلیل اثر خبر فقط در پنل ادمین نمایش داده می‌شود.",
        ]
    )
    return "\n".join(lines)


def analyze_event(event: dict[str, Any]) -> dict[str, Any]:
    title = str(event.get("title") or "").casefold()
    currency = str(event.get("currency") or "").upper()
    actual = _float(event.get("actual"))
    forecast = _float(event.get("forecast"))
    previous = _float(event.get("previous"))
    comparator = actual if actual is not None else forecast
    baseline = forecast if actual is not None and forecast is not None else previous
    surprise = None if comparator is None or baseline is None else comparator - baseline

    inverse = any(term in title for term in ("unemployment", "jobless claims", "unemployment claims"))
    inflation = any(term in title for term in ("cpi", "pce", "inflation", "price index"))
    rate = any(term in title for term in ("rate", "fomc", "ecb", "refinancing"))
    growth = any(term in title for term in ("gdp", "payroll", "employment", "retail sales", "pmi", "jolts", "adp"))

    strength = 0
    reason = "برای نتیجه جهت‌دار، مقایسه مقدار واقعی با پیش‌بینی لازم است."
    if surprise is not None and (inflation or rate or growth or inverse):
        strength = -1 if (inverse and surprise > 0) else 1 if (inverse and surprise < 0) else 1 if surprise > 0 else -1 if surprise < 0 else 0
        basis = "واقعی نسبت به پیش‌بینی" if actual is not None else "پیش‌بینی نسبت به مقدار قبلی"
        reason = f"{basis}: {surprise:+.2f}"

    gold = "خنثی/نوسانی"
    eurusd = "خنثی/نوسانی"
    if currency == "USD" and strength:
        gold = "فشار نزولی محتمل" if strength > 0 else "حمایت صعودی محتمل"
        eurusd = "فشار نزولی محتمل" if strength > 0 else "حمایت صعودی محتمل"
    elif currency == "EUR" and strength:
        eurusd = "حمایت صعودی محتمل" if strength > 0 else "فشار نزولی محتمل"
        gold = "اثر غیرمستقیم و دوطرفه"
    elif currency in {"GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "CNY"}:
        gold = "اثر غیرمستقیم از مسیر دلار و ریسک بازار"
        eurusd = "اثر غیرمستقیم و محدود"

    if actual is None:
        confidence = "پایین؛ خبر هنوز منتشر نشده"
    elif surprise is None:
        confidence = "پایین؛ داده قابل مقایسه نیست"
    else:
        confidence = "متوسط؛ واکنش بازار به جزئیات گزارش وابسته است"
    return {"gold": gold, "eurusd": eurusd, "reason": reason, "confidence": confidence}


def render_admin_event(event: dict[str, Any]) -> str:
    when = local_datetime(event)
    icon, label = impact_label(str(event.get("impact") or ""))
    analysis = analyze_event(event)
    lines = [
        f"{icon} <b>{html.escape(_event_title(event))}</b>",
        "",
        f"ارز: <b>{html.escape(str(event.get('currency') or '—'))}</b>",
        f"زمان: <b>{when.strftime('%Y-%m-%d %H:%M') if when else '—'}</b> ({html.escape(SETTINGS.timezone)})",
        f"اهمیت: <b>{label}</b>",
        f"واقعی: <code>{html.escape(str(event.get('actual') or '—'))}</code>",
        f"پیش‌بینی: <code>{html.escape(str(event.get('forecast') or '—'))}</code>",
        f"قبلی: <code>{html.escape(str(event.get('previous') or '—'))}</code>",
        "",
        "<b>تحلیل سناریویی داخلی:</b>",
        f"🥇 طلا: {html.escape(analysis['gold'])}",
        f"💶 EUR/USD: {html.escape(analysis['eurusd'])}",
        f"دلیل: {html.escape(analysis['reason'])}",
        f"اطمینان: {html.escape(analysis['confidence'])}",
        "",
        "⚠️ این تحلیل قطعی نیست و فقط برای تصمیم ادمین تهیه شده است.",
    ]
    return "\n".join(lines)


def render_selected_events(events: list[dict[str, Any]], indexes: list[int], *, include_analysis: bool = False) -> str:
    selected = [events[index] for index in indexes if 0 <= index < len(events)]
    lines = ["🗓 <b>تقویم خبرهای مهم بازار</b>", ""]
    if not selected:
        return "\n".join(lines + ["خبری انتخاب نشده است."])
    for number, event in enumerate(selected, start=1):
        when = local_datetime(event)
        icon, label = impact_label(str(event.get("impact") or ""))
        currency = _clean(event.get("currency"), 10)
        lines.extend(
            [
                f"{number}. {icon} <b>{html.escape(_event_title(event))}</b>",
                f"{_CURRENCY_FLAGS.get(currency, '🌐')} {html.escape(currency)}  •  <code>{when.strftime('%H:%M') if when else '—'}</code>  •  {label}",
                f"پیش‌بینی: <code>{html.escape(str(event.get('forecast') or '—'))}</code> | قبلی: <code>{html.escape(str(event.get('previous') or '—'))}</code>",
            ]
        )
        if event.get("actual"):
            lines.append(f"واقعی: <code>{html.escape(str(event.get('actual')))}</code>")
        if include_analysis:
            analysis = analyze_event(event)
            lines.extend(
                [
                    f"🥇 طلا: {html.escape(analysis['gold'])}",
                    f"💶 EUR/USD: {html.escape(analysis['eurusd'])}",
                ]
            )
        lines.append("")
    lines.extend(
        [
            "⚠️ واکنش بازار می‌تواند با سناریوی اولیه متفاوت باشد؛ مدیریت ریسک الزامی است.",
            "منبع تقویم: Forex Factory weekly export | انتشار با تأیید ادمین",
        ]
    )
    return "\n".join(lines)
