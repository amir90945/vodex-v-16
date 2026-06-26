from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from core.db import migrate_db
from modules import market_intelligence as mi


def fresh_db() -> dict:
    return migrate_db({})


def sample_snapshot() -> dict:
    return {
        "generated_at": "2026-06-26T05:00:00+00:00",
        "news": [
            {
                "title": "Fed signals rate cut as weak jobs raise recession concerns",
                "summary": "Dovish policy and risk-off demand support safe haven assets.",
                "sentiment": -0.2,
            }
        ],
        "quotes": {
            "XAU/USD": {"price": 2400.0, "percent_change": 0.8},
            "EUR/USD": {"price": 1.08, "percent_change": 0.3},
        },
        "fred": {
            "DGS10": {"value": 4.1, "change": -0.06},
            "DTWEXBGS": {"value": 120.0, "change": -0.4},
            "T10YIE": {"value": 2.3, "change": 0.03},
            "DEXUSEU": {"value": 1.08, "change": 0.003},
        },
        "world_bank": [
            {"label": "رشد GDP آمریکا", "value": 1.8},
            {"label": "رشد GDP منطقه یورو", "value": 2.1},
        ],
        "energy": [{"series": "RWTC", "label": "نفت WTI", "price": 80, "change_pct": 1.2}],
        "filings": [],
        "errors": {},
    }


def test_schema_v13_contains_market_intelligence_defaults() -> None:
    db = fresh_db()
    assert db["schema_version"] == 15
    root = mi.ensure_market_intelligence(db)
    assert root["settings"]["morning_time"] == "07:30"
    assert root["settings"]["destination"] == "public"
    assert root["briefings"] == []


def test_outlook_probabilities_are_bounded_and_explainable() -> None:
    snapshot = sample_snapshot()
    outlooks = mi.build_outlooks(snapshot)
    gold = outlooks["gold"]
    eur = outlooks["eurusd"]
    assert gold["direction"] == "صعودی"
    assert eur["direction"] == "صعودی"
    for row in (gold, eur):
        assert row["bullish_probability"] + row["neutral_probability"] + row["bearish_probability"] == 100
        assert 0 <= row["confidence"] <= 78
        assert row["reasons"]


def test_user_headlines_hide_summary_links_and_sentiment() -> None:
    snapshot = sample_snapshot()
    snapshot["news"][0]["url"] = "https://example.com/private-detail"
    text = mi.render_news_headlines(snapshot)
    assert "Fed signals rate cut" in text
    assert "Dovish policy" not in text
    assert "example.com" not in text
    assert "احساس خبر" not in text


def test_selected_news_contains_admin_approved_details() -> None:
    snapshot = sample_snapshot()
    text = mi.render_selected_news(snapshot, [0])
    assert "Fed signals rate cut" in text
    assert "Dovish policy" in text


def test_briefing_lifecycle_and_settings() -> None:
    db = fresh_db()
    snapshot = sample_snapshot()
    snapshot["outlooks"] = mi.build_outlooks(snapshot)
    row = mi.create_briefing(db, snapshot, mi.render_morning_brief(snapshot), created_by="scheduler")
    assert row["status"] == "pending"
    stored = mi.get_briefing(db, row["id"])
    assert stored is not None
    mi.set_briefing_status(db, row["id"], "published", reviewer=42, message_ids=[100, 101])
    assert stored["status"] == "published"
    assert stored["channel_message_ids"] == [100, 101]
    settings = mi.update_settings(db, morning_time="08:00", destination="both", auto_generate=False)
    assert settings["morning_time"] == "08:00"
    assert settings["destination"] == "both"
    assert settings["auto_generate"] is False


def test_morning_generation_due_uses_local_time_and_once_per_day() -> None:
    db = fresh_db()
    zone = ZoneInfo("Asia/Tehran")
    assert mi.morning_generation_due(db, datetime(2026, 6, 26, 7, 29, tzinfo=zone)) is False
    assert mi.morning_generation_due(db, datetime(2026, 6, 26, 7, 30, tzinfo=zone)) is True
    db["market_intelligence"]["last_generated_date"] = "2026-06-26"
    assert mi.morning_generation_due(db, datetime(2026, 6, 26, 9, 0, tzinfo=zone)) is False


def test_eia_energy_parser(monkeypatch) -> None:
    monkeypatch.setenv("EIA_API_KEY", "demo-key")

    async def fake_get_json(url, *, params=None, headers=None, timeout_seconds=None):
        assert "petroleum/pri/spt" in url
        return {
            "response": {
                "data": [
                    {"series": "RWTC", "period": "2026-06-25", "value": "80"},
                    {"series": "RWTC", "period": "2026-06-24", "value": "78"},
                    {"series": "RBRTE", "period": "2026-06-25", "value": "84"},
                    {"series": "RBRTE", "period": "2026-06-24", "value": "82"},
                ]
            }
        }

    monkeypatch.setattr(mi, "_get_json", fake_get_json)
    rows = asyncio.run(mi.fetch_eia_energy())
    assert {row["series"] for row in rows} == {"RWTC", "RBRTE"}
    assert next(row for row in rows if row["series"] == "RWTC")["change_pct"] > 2.5


def test_build_snapshot_isolates_provider_failure(monkeypatch) -> None:
    async def fail():
        raise RuntimeError("provider unavailable")

    async def news():
        return [{"title": "Fed is dovish", "summary": "rate cut", "sentiment": 0.0}]

    async def quotes():
        return {"XAU/USD": {"percent_change": 0.1}, "EUR/USD": {"percent_change": 0.1}}

    async def fred():
        return {}

    async def world():
        return []

    async def energy():
        return []

    monkeypatch.setattr(mi, "fetch_alpha_news", news)
    monkeypatch.setattr(mi, "fetch_twelve_context", quotes)
    monkeypatch.setattr(mi, "fetch_fred_context", fred)
    monkeypatch.setattr(mi, "fetch_world_bank_context", world)
    monkeypatch.setattr(mi, "fetch_eia_energy", energy)
    monkeypatch.setattr(mi, "fetch_sec_filings", fail)
    monkeypatch.setattr(mi, "_CACHE", None)
    snapshot = asyncio.run(mi.build_market_snapshot(force=True))
    assert snapshot["news"]
    assert "filings" in snapshot["errors"]
    assert snapshot["outlooks"]["gold"]["asset"] == "XAU/USD"


def test_rendered_text_contains_disclaimer() -> None:
    snapshot = sample_snapshot()
    snapshot["outlooks"] = mi.build_outlooks(snapshot)
    assert "تضمین" in mi.render_outlook(snapshot, "gold")
    assert "گزارش صبحگاهی" in mi.render_morning_brief(snapshot)
    assert "World Bank" in mi.render_economy(snapshot)


def test_alpha_news_parser_and_relevance(monkeypatch) -> None:
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "key")

    async def fake_get_json(url, *, params=None, headers=None, timeout_seconds=None):
        assert params["function"] == "NEWS_SENTIMENT"
        return {
            "feed": [
                {"title": "Small company update", "summary": "unrelated", "source": "A", "overall_sentiment_score": "0.1"},
                {"title": "Federal Reserve signals rate cut", "summary": "Dollar and gold react", "source": "B", "overall_sentiment_score": "-0.2"},
            ]
        }

    monkeypatch.setattr(mi, "_get_json", fake_get_json)
    rows = asyncio.run(mi.fetch_alpha_news())
    assert rows[0]["source"] == "B"
    assert rows[0]["sentiment"] == -0.2


def test_twelve_quote_parser(monkeypatch) -> None:
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "key")

    async def fake_get_json(url, *, params=None, headers=None, timeout_seconds=None):
        return {
            "symbol": params["symbol"],
            "close": "2400.5" if params["symbol"] == "XAU/USD" else "1.08123",
            "open": "2390",
            "high": "2410",
            "low": "2380",
            "percent_change": "0.45",
            "datetime": "2026-06-26",
        }

    monkeypatch.setattr(mi, "_get_json", fake_get_json)
    rows = asyncio.run(mi.fetch_twelve_context())
    assert rows["XAU/USD"]["price"] == 2400.5
    assert rows["EUR/USD"]["percent_change"] == 0.45


def test_fred_and_world_bank_parsers(monkeypatch) -> None:
    monkeypatch.setenv("FRED_API_KEY", "key")

    async def fake_get_json(url, *, params=None, headers=None, timeout_seconds=None):
        if "stlouisfed" in url:
            return {"observations": [{"date": "2026-06-25", "value": "4.20"}, {"date": "2026-06-24", "value": "4.10"}]}
        return [
            {"page": 1},
            [{"date": "2025", "value": 2.5, "country": {"id": "US"}}],
        ]

    monkeypatch.setattr(mi, "_get_json", fake_get_json)
    fred = asyncio.run(mi.fetch_fred_context())
    world = asyncio.run(mi.fetch_world_bank_context())
    assert fred["DGS10"]["change"] > 0.09
    assert len(world) == 4
    assert world[0]["value"] == 2.5


def test_sec_parser_uses_fair_access_user_agent(monkeypatch) -> None:
    monkeypatch.setenv("SEC_USER_AGENT", "VordexFX test@example.com")
    monkeypatch.setenv("SEC_TRACKED_COMPANIES", "TEST:0000000001")

    async def fake_get_json(url, *, params=None, headers=None, timeout_seconds=None):
        assert headers["User-Agent"] == "VordexFX test@example.com"
        return {
            "name": "Test Company",
            "filings": {
                "recent": {
                    "form": ["8-K", "4"],
                    "filingDate": ["2026-06-26", "2026-06-25"],
                    "accessionNumber": ["0000000001-26-000001", "0000000001-26-000002"],
                    "primaryDocument": ["test.htm", "form4.xml"],
                    "primaryDocDescription": ["Current report", "Insider transaction"],
                }
            },
        }

    monkeypatch.setattr(mi, "_get_json", fake_get_json)
    rows = asyncio.run(mi.fetch_sec_filings())
    assert len(rows) == 1
    assert rows[0]["form"] == "8-K"
    assert rows[0]["url"].startswith("https://www.sec.gov/Archives/")
