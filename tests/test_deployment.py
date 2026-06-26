from __future__ import annotations

from pathlib import Path

from core.rate_limit import allow, reset_for_tests

ROOT = Path(__file__).resolve().parents[1]


def test_compose_uses_named_writable_volumes() -> None:
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "vordex_data:/app/data" in text
    assert "vordex_logs:/app/logs" in text
    assert "./data:/app/data" not in text
    assert "./logs:/app/logs" not in text


def test_systemd_runs_preflight_and_installs_backup_timer() -> None:
    service = (ROOT / "systemd/vordex-bot.service").read_text(encoding="utf-8")
    installer = (ROOT / "scripts/install-systemd.sh").read_text(encoding="utf-8")
    assert "ExecStartPre=" in service
    assert "python3-venv" in installer
    assert "vordex-backup.timer" in installer


def test_webapp_uses_dynamic_bot_and_section_deep_links() -> None:
    html = (ROOT / "webapp/index.html").read_text(encoding="utf-8")
    assert "params.get('bot')" in html
    assert "web_calc" in html
    assert "web_vip" in html
    assert "web_edu" in html
    assert "web_news" in html
    assert "web_account" in html


def test_rate_limiter_blocks_immediate_repeat() -> None:
    reset_for_tests()
    assert allow(1, "x", 10)
    assert not allow(1, "x", 10)
    assert allow(2, "x", 10)


def test_single_instance_lock_rejects_second_process(tmp_path) -> None:
    import subprocess
    import sys

    lock = tmp_path / "bot.lock"
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import time; from pathlib import Path; "
                "from core.process_lock import acquire_single_instance; "
                f"acquire_single_instance(Path({str(lock)!r})); print('ready', flush=True); time.sleep(10)"
            ),
        ],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout and holder.stdout.readline().strip() == "ready"
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "from pathlib import Path; from core.process_lock import acquire_single_instance; "
                    f"acquire_single_instance(Path({str(lock)!r}))"
                ),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert "Another VordexFX bot process" in result.stderr
    finally:
        holder.terminate()
        holder.wait(timeout=5)


def test_systemd_installer_resolves_its_own_source_directory() -> None:
    installer = (ROOT / "scripts/install-systemd.sh").read_text(encoding="utf-8")
    assert 'SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"' in installer
    assert 'rsync -a --delete' in installer
    assert "--exclude='data/'" in installer


def test_standard_main_entrypoint_is_available_everywhere() -> None:
    main_file = (ROOT / "main.py").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    service = (ROOT / "systemd/vordex-bot.service").read_text(encoding="utf-8")
    railway = (ROOT / "railway.toml").read_text(encoding="utf-8")

    assert "from bot import main as bot_main" in main_file
    assert 'CMD ["python", "main.py"]' in dockerfile
    assert "/opt/vordex/main.py" in service
    assert 'startCommand = "python main.py"' in railway


def test_docker_entrypoint_repairs_volume_permissions_and_drops_privileges() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    entrypoint = (ROOT / "scripts/docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "tzdata" in dockerfile
    assert "gosu" in dockerfile
    assert 'ENTRYPOINT ["/usr/local/bin/vordex-entrypoint"]' in dockerfile
    assert "if [ -f /app/scripts/docker-entrypoint.sh ]" in dockerfile
    assert "exec gosu vordex" in dockerfile
    assert "chown -R vordex:vordex" in entrypoint
    assert 'exec gosu vordex "$@"' in entrypoint


def test_docker_build_does_not_require_nested_scripts_folder() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "chmod +x /app/scripts/docker-entrypoint.sh" not in dockerfile.split("if [ -f /app/scripts/docker-entrypoint.sh ]", 1)[0]
    assert "> /usr/local/bin/vordex-entrypoint" in dockerfile
    assert "CMD python scripts/healthcheck.py" not in dockerfile


def test_main_reports_actionable_startup_errors() -> None:
    main_file = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "STARTUP ERROR" in main_file
    assert "STARTUP HINT" in main_file
    assert "def run_bot()" in main_file
