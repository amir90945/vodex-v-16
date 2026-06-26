from __future__ import annotations

import io
import zipfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from core.db import SCHEMA_VERSION, migrate_db
from core.domain import add_points, register_user
from core.utils import utc_iso
from modules.user_intelligence import (
    build_user_profile,
    full_user_export_zip,
    record_user_activity,
    user_master_csv,
)


def fresh_db() -> dict:
    return migrate_db({})


def test_schema_v11_has_user_ledgers_and_profiles() -> None:
    db = fresh_db()
    assert db["schema_version"] == SCHEMA_VERSION == 15
    assert isinstance(db["point_history"], list)
    assert isinstance(db["user_activity"], list)
    assert isinstance(db["user_profiles"], dict)


def test_points_ledger_tracks_received_spent_and_balance() -> None:
    db = fresh_db()
    register_user(db, SimpleNamespace(id=10, username="ali", first_name="Ali", last_name=""))
    assert add_points(db, 10, 100, "mission") == 100
    assert add_points(db, 10, -35, "reward:1") == 65

    profile = build_user_profile(db, 10)
    assert profile["points_current"] == 65
    assert profile["points_received"] == 100
    assert profile["points_spent"] == 35
    assert profile["point_transaction_count"] == 2
    assert db["point_history"][-1]["balance_after"] == 65
    assert db["point_history"][-1]["direction"] == "spent"


def test_user_classification_counts_purchases_renewals_and_activity() -> None:
    now = datetime(2026, 6, 26, 12, tzinfo=UTC)
    db = fresh_db()
    db["users"]["21"] = {
        "id": 21,
        "username": "loyal",
        "created_at": utc_iso(now - timedelta(days=100)),
        "last_seen_at": utc_iso(now),
    }
    db["vip_users"]["21"] = {"status": "active", "expires_at": utc_iso(now + timedelta(days=10))}
    db["vip_orders"] = [
        {
            "order_id": f"VIP-{index}",
            "user_id": 21,
            "status": "approved",
            "price": 1_000_000,
            "approved_at": utc_iso(now - timedelta(days=index)),
        }
        for index in range(1, 5)
    ]
    record_user_activity(db, 21, "callback:u_account", created_at=utc_iso(now))

    profile = build_user_profile(db, 21, now=now)
    assert profile["vip_purchase_count"] == 4
    assert profile["vip_renewal_count"] == 3
    assert profile["vip_spend"] == 4_000_000
    assert profile["primary_category"] == "loyal_buyer"
    assert "vip_active" in profile["segments"]
    assert "high_value" in profile["segments"]
    assert profile["activity_summary"]["total"] == 1


def test_legacy_points_are_reconciled_without_duplication() -> None:
    first = migrate_db({"user_points": {"7": 80}})
    assert first["point_history"][-1]["amount"] == 80
    second = migrate_db(first)
    rows = [row for row in second["point_history"] if row["user_id"] == "7"]
    assert sum(int(row["amount"]) for row in rows) == 80
    assert len(rows) == 1


def test_full_user_export_contains_master_activity_points_and_json() -> None:
    db = fresh_db()
    register_user(db, SimpleNamespace(id=42, username="tester", first_name="Test", last_name="User"))
    add_points(db, 42, 50, "welcome")
    record_user_activity(db, 42, "callback:u_account")

    archive_bytes = full_user_export_zip(db)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        names = set(archive.namelist())
        assert {
            "users_master.csv",
            "points_ledger.csv",
            "user_activity.csv",
            "vip_orders.csv",
            "user_database.json",
            "README_FA.txt",
        }.issubset(names)
        assert "tester" in archive.read("users_master.csv").decode("utf-8-sig")
        assert "welcome" in archive.read("points_ledger.csv").decode("utf-8-sig")
        assert "callback:u_account" in archive.read("user_activity.csv").decode("utf-8-sig")

    assert "primary_category" in user_master_csv(db).decode("utf-8-sig")
