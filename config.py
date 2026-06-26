from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


def _load_local_env(path: Path) -> None:
    """Load a simple .env file without overriding real environment variables."""
    if not path.is_file():
        return
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            os.environ.setdefault(key, value)
    except OSError:
        # Deployment managers such as Docker/Systemd inject variables directly;
        # an unreadable optional local .env must not hide those values.
        return


_load_local_env(BASE_DIR / ".env")


def _clean_env_value(name: str, raw: str) -> str:
    """Normalize values pasted from Railway, .env files, or copied code blocks."""
    value = str(raw or "").strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩−–—", "01234567890123456789---"))
    if value.startswith("```") and value.endswith("```"):
        value = value.strip("`").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1].strip()
    # Accept accidental pastes such as ``BOT_TOKEN=123:abc`` in the value field.
    prefix = f"{name}="
    if value.upper().startswith(prefix.upper()):
        value = value[len(prefix):].strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1].strip()
    return value


def _first_env(*names: str, default: str = "") -> str:
    """Return the first non-empty normalized environment value."""
    for name in names:
        value = os.getenv(name)
        if value is None:
            continue
        cleaned = _clean_env_value(name, value)
        if cleaned:
            return cleaned
    return default


def _int(name: str, default: int = 0, *aliases: str) -> int:
    value = _first_env(name, *aliases, default=str(default))
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer") from exc


def _ints(name: str, *aliases: str) -> tuple[int, ...]:
    raw = _first_env(name, *aliases)
    if not raw:
        return ()
    # Accept common Railway/UI formats: `1,2`, `1 2`, `[1, 2]`, or `1;2`.
    cleaned = raw.strip().strip("[](){}")
    parts = [part for part in re.split(r"[,;\s]+", cleaned) if part]
    try:
        return tuple(dict.fromkeys(int(part.strip().strip("'\"")) for part in parts))
    except ValueError as exc:
        raise RuntimeError(f"{name} must contain numeric Telegram user IDs") from exc


def _url(name: str) -> str:
    return _first_env(name).rstrip("/")


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    admin_ids: tuple[int, ...]
    public_channel_id: int
    private_channel_id: int
    bot_username: str
    support_username: str
    signal_brand_handle: str
    signal_brand_name: str
    webapp_url: str
    db_file: Path
    log_dir: Path
    backup_dir: Path
    heartbeat_file: Path
    timezone: str
    vip_check_interval_seconds: int
    contest_check_interval_seconds: int
    order_notification_interval_seconds: int
    heartbeat_interval_seconds: int
    heartbeat_max_age_seconds: int
    request_timeout_seconds: int
    referral_batch_size: int
    referral_batch_points: int
    default_contest_duration_minutes: int
    image_render_concurrency: int

    @property
    def has_webapp(self) -> bool:
        return self.webapp_url.startswith("https://")

    def validate(self) -> None:
        errors: list[str] = []
        token_pattern = re.compile(r"^[0-9]{6,12}:[A-Za-z0-9_-]{20,}$")
        if not token_pattern.fullmatch(self.bot_token):
            errors.append("BOT_TOKEN is missing or has an invalid format")
        if not self.admin_ids or any(value <= 0 for value in self.admin_ids):
            errors.append("ADMIN_IDS must contain positive numeric Telegram user IDs")

        for name, value in (
            ("PUBLIC_CHANNEL_ID", self.public_channel_id),
            ("PRIVATE_CHANNEL_ID", self.private_channel_id),
        ):
            # Channel-dependent features remain disabled when an ID is omitted;
            # a missing optional channel must not take the whole bot offline.
            if value and (not str(value).startswith("-100") or len(str(abs(value))) < 10):
                errors.append(f"{name} must be a Telegram channel ID starting with -100")
        if self.public_channel_id and self.public_channel_id == self.private_channel_id:
            errors.append("PUBLIC_CHANNEL_ID and PRIVATE_CHANNEL_ID must be different")

        if self.webapp_url and not self.webapp_url.startswith("https://"):
            errors.append("WEBAPP_URL must use HTTPS")
        if self.bot_username and not re.fullmatch(r"[A-Za-z0-9_]{5,32}", self.bot_username):
            errors.append("BOT_USERNAME has an invalid Telegram username format")
        if self.support_username and not re.fullmatch(r"[A-Za-z0-9_]{3,32}", self.support_username):
            errors.append("SUPPORT_USERNAME has an invalid Telegram username format")
        if not re.fullmatch(r"@[A-Za-z0-9_]{3,32}", self.signal_brand_handle):
            errors.append("SIGNAL_BRAND_HANDLE has an invalid format")
        if not 2 <= len(self.signal_brand_name) <= 40 or any(ord(ch) < 32 for ch in self.signal_brand_name):
            errors.append("SIGNAL_BRAND_NAME must be 2-40 printable characters")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError:
            errors.append("BOT_TIMEZONE is not a valid IANA timezone")
        if errors:
            raise RuntimeError("Invalid configuration: " + "; ".join(errors))


def load_settings() -> Settings:
    db_raw = os.getenv("DB_FILE", "data/database.json").strip()
    db_path = Path(db_raw)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    log_raw = os.getenv("LOG_DIR", "logs").strip()
    log_dir = Path(log_raw)
    if not log_dir.is_absolute():
        log_dir = BASE_DIR / log_dir

    backup_raw = os.getenv("BACKUP_DIR", "data/backups").strip()
    backup_dir = Path(backup_raw)
    if not backup_dir.is_absolute():
        backup_dir = BASE_DIR / backup_dir

    heartbeat_raw = os.getenv("HEARTBEAT_FILE", "data/heartbeat.json").strip()
    heartbeat_file = Path(heartbeat_raw)
    if not heartbeat_file.is_absolute():
        heartbeat_file = BASE_DIR / heartbeat_file

    admin_ids = _ints("ADMIN_IDS", "TELEGRAM_ADMIN_IDS")
    legacy_admin = _int("ADMIN_ID", 0, "TELEGRAM_ADMIN_ID")
    if legacy_admin and legacy_admin not in admin_ids:
        admin_ids = (*admin_ids, legacy_admin)

    return Settings(
        bot_token=_first_env("BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN"),
        admin_ids=admin_ids,
        public_channel_id=_int("PUBLIC_CHANNEL_ID", 0, "PUBLIC_CHANNEL", "CHANNEL_ID"),
        private_channel_id=_int("PRIVATE_CHANNEL_ID", 0, "VIP_CHANNEL_ID", "PRIVATE_CHANNEL"),
        bot_username=_first_env("BOT_USERNAME", default="VordexFX_bot").lstrip("@").removeprefix("https://t.me/"),
        support_username=_first_env("SUPPORT_USERNAME").lstrip("@").removeprefix("https://t.me/"),
        signal_brand_handle=("@" + _first_env("SIGNAL_BRAND_HANDLE", default="VordexFX").lstrip("@").removeprefix("https://t.me/")),
        signal_brand_name=_first_env("SIGNAL_BRAND_NAME", default="VORDEXFX"),
        webapp_url=_url("WEBAPP_URL"),
        db_file=db_path,
        log_dir=log_dir,
        backup_dir=backup_dir,
        heartbeat_file=heartbeat_file,
        timezone=_first_env("BOT_TIMEZONE", default="Asia/Tehran"),
        vip_check_interval_seconds=max(300, _int("VIP_CHECK_INTERVAL_SECONDS", 900)),
        contest_check_interval_seconds=max(60, _int("CONTEST_CHECK_INTERVAL_SECONDS", 300)),
        order_notification_interval_seconds=max(60, _int("ORDER_NOTIFICATION_INTERVAL_SECONDS", 300)),
        heartbeat_interval_seconds=max(15, _int("HEARTBEAT_INTERVAL_SECONDS", 30)),
        heartbeat_max_age_seconds=max(60, _int("HEARTBEAT_MAX_AGE_SECONDS", 120)),
        request_timeout_seconds=max(3, _int("REQUEST_TIMEOUT_SECONDS", 10)),
        referral_batch_size=max(1, _int("REFERRAL_BATCH_SIZE", 5)),
        referral_batch_points=max(1, _int("REFERRAL_BATCH_POINTS", 2)),
        default_contest_duration_minutes=max(1, _int("DEFAULT_CONTEST_DURATION_MINUTES", 1440)),
        image_render_concurrency=max(1, min(4, _int("IMAGE_RENDER_CONCURRENCY", 2))),
    )


SETTINGS = load_settings()


def is_admin(user_id: int | str) -> bool:
    try:
        return int(user_id) in SETTINGS.admin_ids
    except (TypeError, ValueError):
        return False
