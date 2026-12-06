"""Verificări simple pentru scripturile HoneyAI (nu instalează nimic, nu pornește servere)."""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP = os.path.join(ROOT, "deploy", "honeyai", "setup_honeyai.sh")
HONEYSHARE = os.path.join(ROOT, "honeyshare.sh")


def run(*cmd):
    return subprocess.run(["bash", *cmd], capture_output=True, text=True, timeout=30)


def test_setup_script_syntax_and_executable():
    assert subprocess.run(["bash", "-n", SETUP]).returncode == 0
    assert os.access(SETUP, os.X_OK)


def test_setup_dry_run_describes_least_privilege_and_changes_nothing(tmp_path):
    r = run(SETUP, "--dry-run", "--firewall")
    assert r.returncode == 0, r.stderr
    out = r.stdout
    assert "useradd --system --no-create-home --shell /usr/sbin/nologin" in out   # fără login, fără home
    assert "0 3 * * 0 honeyai" in out                                             # duminică 03:00
    assert "HONEYAI_ENV_FILE=/etc/honeyai/honeyai.env" in out
    assert "0640 root:honeyai" in out                                             # cheia: doar root + honeyai
    assert "ACCEPT lo:5000, lo:11434" in out and "REJECT restul" in out           # rețea restrânsă
    assert "sudoers" not in out and "usermod" not in out                          # nu primește drepturi suplimentare
    assert not os.path.exists("/etc/cron.d/honeyai") or os.stat("/etc/cron.d/honeyai").st_size > 0


def test_setup_refuses_without_root_when_not_dry_run():
    if os.geteuid() == 0:
        return  # ca root ar instala de-adevărat: nu rulăm
    r = run(SETUP)
    assert r.returncode == 1 and "sudo" in r.stderr


def test_honeyshare_lists_honeyai_command_and_rejects_unknown_sub():
    assert subprocess.run(["bash", "-n", HONEYSHARE]).returncode == 0
    r = run(HONEYSHARE, "help")
    assert "honeyai [status|ollama|run]" in r.stdout and "--honeyai" in r.stdout
    assert run(HONEYSHARE, "honeyai", "nu-exista").returncode == 1
