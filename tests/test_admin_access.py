from __future__ import annotations

from dataclasses import replace

import bot
from core.db import migrate_db
from modules.admin_access import (
    ALL_PERMISSIONS,
    PERMISSION_ADMIN_MANAGEMENT,
    PERMISSION_CONTEST_STATS,
    PERMISSION_EDUCATION,
    PERMISSION_PAYMENTS,
    PERMISSION_REWARD_POINTS,
    PERMISSION_SIGNAL_RESULTS,
    PERMISSION_SIGNALS,
    PERMISSION_USERS,
    has_permission,
    is_any_admin,
    remove_delegated_admin,
    set_permissions,
    toggle_permission,
    upsert_delegated_admin,
)


def _patch_primary_admin(monkeypatch, *admin_ids: int) -> None:
    monkeypatch.setattr(bot, "SETTINGS", replace(bot.SETTINGS, admin_ids=tuple(admin_ids)))
    import config

    monkeypatch.setattr(config, "SETTINGS", replace(config.SETTINGS, admin_ids=tuple(admin_ids)))


def _callbacks(rows) -> set[str]:
    return {
        button.callback_data
        for row in rows
        for button in row
        if button.callback_data
    }


def _reachable_admin_callbacks(user_id: int) -> set[str]:
    callbacks = _callbacks(bot.admin_menu(user_id))
    for category in bot._admin_navigation_categories():
        callbacks.update(_callbacks(bot.admin_category_menu(category, user_id)))
    return callbacks


def test_delegated_admin_permissions_are_independent(monkeypatch) -> None:
    _patch_primary_admin(monkeypatch, 1)
    db = migrate_db({})

    upsert_delegated_admin(db, 200, [PERMISSION_SIGNALS], 1)
    assert is_any_admin(db, 200)
    assert has_permission(db, 200, PERMISSION_SIGNALS)
    assert not has_permission(db, 200, PERMISSION_EDUCATION)

    toggle_permission(db, 200, PERMISSION_EDUCATION, 1)
    assert has_permission(db, 200, PERMISSION_SIGNALS)
    assert has_permission(db, 200, PERMISSION_EDUCATION)

    toggle_permission(db, 200, PERMISSION_SIGNALS, 1)
    assert not has_permission(db, 200, PERMISSION_SIGNALS)
    assert has_permission(db, 200, PERMISSION_EDUCATION)


def test_all_permissions_can_be_granted_and_revoked_together(monkeypatch) -> None:
    _patch_primary_admin(monkeypatch, 1)
    db = migrate_db({})
    upsert_delegated_admin(db, 201, [], 1)

    row = set_permissions(db, 201, ALL_PERMISSIONS, 1)
    assert tuple(row["permissions"]) == ALL_PERMISSIONS
    assert all(has_permission(db, 201, permission) for permission in ALL_PERMISSIONS)

    row = set_permissions(db, 201, [], 1)
    assert row["permissions"] == []
    assert not is_any_admin(db, 201)


def test_delegated_admin_removal_revokes_all_access(monkeypatch) -> None:
    _patch_primary_admin(monkeypatch, 1)
    db = migrate_db({})
    upsert_delegated_admin(db, 300, [PERMISSION_SIGNALS, PERMISSION_EDUCATION], 1)
    assert remove_delegated_admin(db, 300)
    assert not is_any_admin(db, 300)
    assert not has_permission(db, 300, PERMISSION_SIGNALS)


def test_primary_admin_cannot_be_added_as_delegated(monkeypatch) -> None:
    import pytest

    _patch_primary_admin(monkeypatch, 10)
    db = migrate_db({})
    with pytest.raises(ValueError, match="ادمین اصلی"):
        upsert_delegated_admin(db, 10, [PERMISSION_SIGNALS], 10)


def test_delegated_admin_menu_contains_every_granted_section(monkeypatch) -> None:
    db = migrate_db({})
    db["delegated_admins"]["500"] = {
        "user_id": 500,
        "permissions": [PERMISSION_SIGNALS, PERMISSION_SIGNAL_RESULTS, PERMISSION_USERS, PERMISSION_ADMIN_MANAGEMENT],
        "active": True,
        "created_by": "1",
        "created_at": "2026-01-01T00:00:00+00:00",
        "updated_at": "2026-01-01T00:00:00+00:00",
    }
    monkeypatch.setattr(bot, "load_db", lambda: db)
    monkeypatch.setattr(bot, "is_admin", lambda _uid: False)

    root_callbacks = _callbacks(bot.admin_menu(500))
    callbacks = _reachable_admin_callbacks(500)
    assert {"admin_cat:trading", "admin_cat:users", "admin_cat:system"} <= root_callbacks
    assert {"a_signal", "a_signal_results", "a_users", "a_admins", "a_signal_cycle"} <= callbacks
    assert "a_edu" not in callbacks
    assert "a_pending" not in callbacks


def test_each_permission_controls_its_expected_menu_entries(monkeypatch) -> None:
    db = migrate_db({})
    monkeypatch.setattr(bot, "load_db", lambda: db)
    monkeypatch.setattr(bot, "is_admin", lambda _uid: False)

    expectations = {
        permission: {callback}
        for _label, callback, permission in bot._admin_menu_items()
    }
    assert len(expectations) == len(ALL_PERMISSIONS)
    assert expectations[PERMISSION_SIGNALS] == {"a_signal"}
    assert expectations[PERMISSION_SIGNAL_RESULTS] == {"a_signal_results"}
    assert expectations[PERMISSION_CONTEST_STATS] == {"a_contest_stats"}
    assert expectations[PERMISSION_REWARD_POINTS] == {"a_reward_points"}
    for permission, expected in expectations.items():
        db["delegated_admins"]["700"] = {
            "user_id": 700,
            "permissions": [permission],
            "active": True,
            "created_by": "1",
            "created_at": "2026-01-01T00:00:00+00:00",
            "updated_at": "2026-01-01T00:00:00+00:00",
        }
        callbacks = _reachable_admin_callbacks(700)
        menu_expected = expected | ({"a_signal_cycle"} if permission == PERMISSION_SIGNALS else set())
        assert menu_expected <= callbacks
        allowed_navigation = {value for value in callbacks if value.startswith("admin_cat:")}
        assert callbacks - {"home", "admin_home"} - allowed_navigation == menu_expected


def test_permission_notifications_include_primary_and_matching_delegated_admins(monkeypatch) -> None:
    _patch_primary_admin(monkeypatch, 1, 2)
    db = migrate_db({})
    upsert_delegated_admin(db, 800, [PERMISSION_PAYMENTS], 1)
    upsert_delegated_admin(db, 801, [PERMISSION_USERS], 1)
    monkeypatch.setattr(bot, "load_db", lambda: db)

    assert bot._admin_ids_for_permission(PERMISSION_PAYMENTS) == [1, 2, 800]
    assert bot._admin_ids_for_permission(PERMISSION_USERS) == [1, 2, 801]


def test_primary_admin_menu_contains_all_management_entries(monkeypatch) -> None:
    monkeypatch.setattr(bot, "is_admin", lambda uid: int(uid) == 1)
    root_callbacks = _callbacks(bot.admin_menu(1))
    callbacks = _reachable_admin_callbacks(1)
    expected = {callback for _label, callback, _permission in bot._admin_menu_items()}
    assert {f"admin_cat:{key}" for key in bot._admin_navigation_categories()} <= root_callbacks
    assert expected <= callbacks
    assert "a_signal_cycle" in callbacks


def test_admin_permission_buttons_cover_all_permissions() -> None:
    row = {"permissions": [PERMISSION_SIGNALS, PERMISSION_USERS]}
    buttons = [button for line in bot._delegated_admin_rows("123456789", row) for button in line]
    callbacks = {button.callback_data for button in buttons if button.callback_data}
    assert {f"admin_perm:123456789:{permission}" for permission in ALL_PERMISSIONS} <= callbacks
    assert "admin_perm_all:123456789:on" in callbacks
    assert "admin_perm_all:123456789:off" in callbacks
    assert all(len(callback) <= 64 for callback in callbacks)


def test_delegated_manager_cannot_edit_self(monkeypatch) -> None:
    monkeypatch.setattr(bot, "is_admin", lambda _uid: False)
    assert bot._delegated_admin_self_edit_error(900, 900)
    assert bot._delegated_admin_self_edit_error(900, 901) is None
