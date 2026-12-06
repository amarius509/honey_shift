"""Verificari simple pentru honeyshare.sh (nu porneste servere)."""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "honeyshare.sh")


def run(*args):
    return subprocess.run(["bash", SCRIPT, *args], capture_output=True, text=True, timeout=20)


def test_syntax_ok():
    assert subprocess.run(["bash", "-n", SCRIPT]).returncode == 0


def test_script_is_executable():
    assert os.access(SCRIPT, os.X_OK)


def test_help_lists_commands():
    r = run("help")
    assert r.returncode == 0
    for word in ("start", "stop", "status", "reset", "demo"):
        assert word in r.stdout


def test_unknown_command_fails():
    assert run("nu-exista").returncode == 2


def test_reset_without_tty_requires_yes():
    r = subprocess.run(["bash", SCRIPT, "reset"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    assert r.returncode != 0
    assert "--yes" in r.stderr
