from __future__ import annotations

import asyncio

import pytest

import bot
from core.db import migrate_db
from modules.signal_reference import find_signal_by_delivery, parse_signal_reply_status, signal_reference


def test_signal_reference_is_stable_and_searchable() -> None:
    assert signal_reference(1) == "#1"
    assert signal_reference("204") == "#204"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("TP1", "tp1"),
        ("تارگت ۲ خورد", "tp2"),
        ("هدف۳", "tp3"),
        ("✅ وضعیت: TP4", "tp4"),
        ("استاپ", "stop"),
        ("SL", "stop"),
        ("ریسک‌فری", "breakeven"),
        ("ورود انجام شد", "entry_hit"),
        ("بستن بخشی", "partial_close"),
        ("لغو", "cancelled"),
    ],
)
def test_reply_status_parser_accepts_explicit_admin_statuses(text: str, expected: str) -> None:
    assert parse_signal_reply_status(text, target_count=5) == expected


def test_reply_status_parser_rejects_ambiguous_or_missing_targets() -> None:
    assert parse_signal_reply_status("به نظرم شاید استاپ نخورد", target_count=3) is None
    assert parse_signal_reply_status("TP4", target_count=3) is None
    assert parse_signal_reply_status("یک تحلیل معمولی", target_count=3) is None


def test_signal_can_be_found_from_original_channel_delivery() -> None:
    wanted = {
        "id": 42,
        "deliveries": [
            {"chat_id": -100111, "message_id": 700, "message_type": "photo"},
            {"chat_id": -100222, "message_id": 701, "message_type": "photo"},
        ],
    }
    db = {
        "signals": [
            {"id": 41, "deliveries": [{"chat_id": -100111, "message_id": 699}]},
            wanted,
        ]
    }
    assert find_signal_by_delivery(db, -100222, 701) is wanted
    assert find_signal_by_delivery(db, -100222, 999) is None


def test_signal_update_is_sent_as_reply_to_each_original_message() -> None:
    class FakeBot:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        async def send_message(self, **kwargs):
            self.calls.append(kwargs)

    fake_bot = FakeBot()
    row = {
        "deliveries": [
            {"chat_id": -1001, "message_id": 11},
            {"chat_id": -1002, "message_id": 22},
        ]
    }
    errors = asyncio.run(bot._publish_signal_update(fake_bot, row, "status"))
    assert errors == 0
    assert [call["reply_to_message_id"] for call in fake_bot.calls] == [11, 22]
    assert all(call["allow_sending_without_reply"] is True for call in fake_bot.calls)


def test_live_status_edits_existing_reply_instead_of_sending_new(monkeypatch) -> None:
    class FakeBot:
        def __init__(self) -> None:
            self.edits: list[dict] = []
            self.sends: list[dict] = []

        async def edit_message_text(self, **kwargs):
            self.edits.append(kwargs)

        async def send_message(self, **kwargs):
            self.sends.append(kwargs)

    db = migrate_db({})
    monkeypatch.setattr(bot, "load_db", lambda: db)
    fake = FakeBot()
    row = {
        "id": 8,
        "symbol": "XAUUSD",
        "side": "buy",
        "entry": "2300",
        "targets": ["2310"],
        "stop": "2290",
        "status": "entry_hit",
        "deliveries": [{"chat_id": -1001, "message_id": 11, "status_message_id": 12}],
    }
    errors = asyncio.run(bot._publish_signal_update(fake, row, "ignored"))
    assert errors == 0
    assert fake.sends == []
    assert fake.edits[0]["message_id"] == 12
    assert "وضعیت زنده سیگنال #8" in fake.edits[0]["text"]
