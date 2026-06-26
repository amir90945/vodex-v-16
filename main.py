"""Stable application entry point for Railway, Docker, systemd, and local runs."""

from __future__ import annotations

import sys
import traceback


def _startup_hint(exc: BaseException) -> str:
    """Return a safe, actionable startup hint without exposing secrets."""
    message = str(exc).strip() or exc.__class__.__name__
    lowered = message.lower()
    if "bot_token" in lowered or "invalid token" in lowered:
        return (
            "BOT_TOKEN is missing or invalid. Add the exact token from @BotFather "
            "to Railway Variables (without quotes or spaces)."
        )
    if "admin_ids" in lowered or "admin_id" in lowered:
        return "Set ADMIN_IDS to one or more numeric Telegram user IDs, for example: 123456789"
    if "channel_id" in lowered or "chat not found" in lowered:
        return (
            "Set PUBLIC_CHANNEL_ID and PRIVATE_CHANNEL_ID to numeric channel IDs starting with -100, "
            "and add the bot as an administrator in both channels."
        )
    if "permission denied" in lowered:
        return "The runtime cannot write to data/logs. Use the included Docker entrypoint or a writable Railway Volume."
    if "timezone" in lowered or "zoneinfo" in lowered:
        return "BOT_TIMEZONE must be an IANA timezone such as Asia/Tehran. The Docker image includes tzdata."
    if "another vordexfx bot process" in lowered:
        return "Only one local bot process may use the same database. On Railway leave ENABLE_PROCESS_LOCK unset."
    if "conflict" in lowered and "getupdates" in lowered:
        return "Another deployment is still polling. Keep one Railway replica; this version retries until the old deployment stops."
    if "networkerror" in lowered or "connecterror" in lowered or "name resolution" in lowered:
        return "Telegram is temporarily unreachable. This version retries automatically; verify Railway outbound networking if it persists."
    return "Review the first STARTUP ERROR line in the logs and verify Railway Variables."


def run_bot() -> None:
    """Import and start the bot lazily so startup failures are diagnosable."""
    from bot import main as bot_main

    bot_main()


def main() -> None:
    """Start the VordexFX Telegram bot with clear deployment diagnostics."""
    try:
        # Lazy import lets us report configuration/import failures as startup
        # errors instead of an unhelpful bare `main.py failed` message.
        run_bot()
    except KeyboardInterrupt:
        print("VordexFX stopped by operator.", file=sys.stderr, flush=True)
    except SystemExit:
        raise
    except BaseException as exc:  # startup boundary: always log the root cause
        print(f"STARTUP ERROR [{exc.__class__.__name__}]: {exc}", file=sys.stderr, flush=True)
        print(f"STARTUP HINT: {_startup_hint(exc)}", file=sys.stderr, flush=True)
        traceback.print_exc()
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
