from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from modules import economic_calendar as ec
from modules.api_credentials import clean_secret


def sample_rows() -> list[dict]:
    return [
        {
            "title": "Core CPI m/m",
            "country": "USD",
            "date": "2026-06-26T12:30:00+00:00",
            "impact": "High",
            "forecast": "0.3%",
            "previous": "0.2%",
            "actual": "0.4%",
        },
        {
            "title": "Minor Data",
            "country": "EUR",
            "date": "2026-06-26T14:00:00+00:00",
            "impact": "Low",
            "forecast": "1",
            "previous": "1",
        },
    ]


def test_calendar_normalization_and_filters() -> None:
    events = [ec.normalize_event(row) for row in sample_rows()]
    events = [row for row in events if row]
    now = datetime(2026, 6, 26, 9, 0, tzinfo=ZoneInfo("Asia/Tehran"))
    filtered = ec.filter_events(events, period="today", local_now=now, min_impact="high")
    assert len(filtered) == 1
    assert filtered[0]["currency"] == "USD"
    assert filtered[0]["title_fa"] == "تورم هسته ماهانه"


def test_public_calendar_hides_sensitive_details() -> None:
    events = [ec.normalize_event(sample_rows()[0])]
    text = ec.render_public_calendar([row for row in events if row], period="today")
    assert "تورم هسته ماهانه" in text
    assert "0.3%" not in text
    assert "0.4%" not in text
    assert "تحلیل" in text


def test_admin_event_and_selected_message_can_include_analysis() -> None:
    event = ec.normalize_event(sample_rows()[0])
    assert event
    detail = ec.render_admin_event(event)
    assert "0.3%" in detail
    assert "0.4%" in detail
    assert "طلا" in detail
    published = ec.render_selected_events([event], [0], include_analysis=True)
    assert "پیش‌بینی" in published
    assert "EUR/USD" in published


def test_key_cleanup_accepts_common_paste_formats() -> None:
    assert clean_secret('"abc123"') == "abc123"
    assert clean_secret("FRED_API_KEY=abc123") == "abc123"
    assert clean_secret("apikey=abc123&foo=bar") == "abc123"
