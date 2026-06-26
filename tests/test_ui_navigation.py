from __future__ import annotations

import bot
from core.db import migrate_db


def _callbacks(rows) -> set[str]:
    return {
        button.callback_data
        for row in rows
        for button in row
        if getattr(button, "callback_data", None)
    }


def test_user_home_is_compact_and_all_features_remain_reachable(monkeypatch) -> None:
    db = migrate_db({})
    db["users"]["101"] = {
        "user_id": 101,
        "first_name": "کاربر",
        "created_at": "2026-01-01T00:00:00+00:00",
        "last_seen_at": "2026-01-02T00:00:00+00:00",
    }
    monkeypatch.setattr(bot, "load_db", lambda: db)
    monkeypatch.setattr(bot, "is_admin", lambda _uid: False)

    root = bot.main_menu(101)
    root_callbacks = _callbacks(root)
    assert len(root) <= 6
    assert {
        "u_signal_portal",
        "u_price",
        "u_calendar",
        "u_calc",
        "u_edu",
        "u_vip",
        "u_account",
        "u_support",
        "nav_user:more",
    } <= root_callbacks

    more_callbacks = _callbacks(bot.user_category_menu("more"))
    expected_more = {
        callback
        for _label, callback in bot._user_navigation_items()["more"]["items"]
    }
    assert expected_more <= more_callbacks


def test_user_more_text_is_simple_and_contextual(monkeypatch) -> None:
    db = migrate_db({})
    db["users"]["102"] = {
        "user_id": 102,
        "first_name": "سارا",
        "created_at": "2026-01-01T00:00:00+00:00",
        "last_seen_at": "2026-01-02T00:00:00+00:00",
    }
    db["user_points"]["102"] = 1250
    monkeypatch.setattr(bot, "load_db", lambda: db)

    text = bot.user_category_text("more", 102)
    assert "امکانات بیشتر" in text
    assert "1,250" in text
    # Legacy category callbacks safely fall back to the same simple screen.
    assert "امکانات بیشتر" in bot.user_category_text("trade", 102)


def test_admin_categories_cover_every_management_action(monkeypatch) -> None:
    db = migrate_db({})
    monkeypatch.setattr(bot, "load_db", lambda: db)
    monkeypatch.setattr(bot, "is_admin", lambda uid: int(uid) == 1)

    root_callbacks = _callbacks(bot.admin_menu(1))
    assert {f"admin_cat:{key}" for key in bot._admin_navigation_categories()} <= root_callbacks

    reachable: set[str] = set()
    for category in bot._admin_navigation_categories():
        reachable.update(_callbacks(bot.admin_category_menu(category, 1)))

    expected = {callback for _label, callback, _permission in bot._admin_menu_items()}
    assert expected <= reachable
    assert "a_signal_cycle" in reachable


def test_admin_home_displays_actionable_counters(monkeypatch) -> None:
    db = migrate_db({})
    db["users"]["1"] = {"user_id": 1}
    db["vip_orders"].append({"status": "pending"})
    db["tickets"].append({"status": "open"})
    monkeypatch.setattr(bot, "load_db", lambda: db)
    monkeypatch.setattr(bot, "is_admin", lambda uid: int(uid) == 1)

    text = bot.admin_home_text(1)
    assert "پرداخت معلق: <b>1</b>" in text
    assert "تیکت باز: <b>1</b>" in text
    assert "VordexFX Command Center" in text
