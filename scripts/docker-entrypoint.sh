#!/bin/sh
set -eu

# Railway/Docker volumes can be mounted as root-owned directories even though
# the application itself runs as an unprivileged user. Prepare only the paths
# used by the bot, then drop privileges before Python starts.
cd /app

DB_FILE_VALUE="${DB_FILE:-data/database.json}"
LOG_DIR_VALUE="${LOG_DIR:-logs}"
BACKUP_DIR_VALUE="${BACKUP_DIR:-data/backups}"
HEARTBEAT_FILE_VALUE="${HEARTBEAT_FILE:-data/heartbeat.json}"

case "$DB_FILE_VALUE" in /*) DB_PATH="$DB_FILE_VALUE" ;; *) DB_PATH="/app/$DB_FILE_VALUE" ;; esac
case "$LOG_DIR_VALUE" in /*) LOG_PATH="$LOG_DIR_VALUE" ;; *) LOG_PATH="/app/$LOG_DIR_VALUE" ;; esac
case "$BACKUP_DIR_VALUE" in /*) BACKUP_PATH="$BACKUP_DIR_VALUE" ;; *) BACKUP_PATH="/app/$BACKUP_DIR_VALUE" ;; esac
case "$HEARTBEAT_FILE_VALUE" in /*) HEARTBEAT_PATH="$HEARTBEAT_FILE_VALUE" ;; *) HEARTBEAT_PATH="/app/$HEARTBEAT_FILE_VALUE" ;; esac

mkdir -p "$(dirname "$DB_PATH")" "$LOG_PATH" "$BACKUP_PATH" "$(dirname "$HEARTBEAT_PATH")"
chown -R vordex:vordex "$(dirname "$DB_PATH")" "$LOG_PATH" "$BACKUP_PATH" "$(dirname "$HEARTBEAT_PATH")"

exec gosu vordex "$@"
