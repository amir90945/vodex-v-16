from __future__ import annotations

import importlib
from pathlib import Path

import core.process_lock as process_lock

ROOT = Path(__file__).resolve().parents[1]


def test_polling_uses_infinite_bootstrap_retries() -> None:
    source = (ROOT / "bot.py").read_text(encoding="utf-8")
    assert "bootstrap_retries=-1" in source


def test_docker_healthcheck_accepts_live_main_during_bootstrap() -> None:
    source = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "/proc/1/cmdline" in source
    assert "b'main.py' in cmd" in source


def test_railway_skips_shared_process_lock(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("ENABLE_PROCESS_LOCK", raising=False)
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    monkeypatch.setattr(process_lock, "_HANDLE", None)
    assert process_lock.acquire_single_instance(tmp_path / "bot.lock") is False


def test_explicit_lock_setting_overrides_railway(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    monkeypatch.setenv("ENABLE_PROCESS_LOCK", "true")
    monkeypatch.setattr(process_lock, "_HANDLE", None)
    assert process_lock.acquire_single_instance(tmp_path / "bot.lock") is True


def test_config_accepts_accidental_key_prefix_and_quotes(monkeypatch) -> None:
    monkeypatch.setenv("BOT_TOKEN", '"BOT_TOKEN=123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ_abcdefghijk"')
    monkeypatch.setenv("ADMIN_IDS", "[123456789]")
    monkeypatch.setenv("PUBLIC_CHANNEL_ID", '"-1001111111111"')
    monkeypatch.setenv("PRIVATE_CHANNEL_ID", "PRIVATE_CHANNEL_ID=-1002222222222")
    import config

    reloaded = importlib.reload(config)
    assert reloaded.SETTINGS.bot_token.startswith("123456789:")
    assert reloaded.SETTINGS.public_channel_id == -1001111111111
    assert reloaded.SETTINGS.private_channel_id == -1002222222222
    reloaded.SETTINGS.validate()
