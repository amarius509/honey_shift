"""Teste pentru IP-ul sursă în agent (auditd: sesiune SSH -> IP). Înregistrări în formatul real din audit.log."""
import os
import subprocess
import time

from agent import auditd
from agent.generator import HONEY_DIR, create_honeyfiles

from test_auditd import SECRET, audit_lines, feed, make_source


def login_lines(serial, ses, addr, rtype="USER_START", exe="/usr/sbin/sshd", res="success", ts=None):
    """Înregistrările pe care sshd le scrie la login (formatul auditd real, cu msg='...' între apostrofuri)."""
    stamp = f"audit({(ts if ts is not None else time.time()):.3f}:{serial})"
    if rtype == "USER_START":
        msg = (f"pid=2210 uid=0 auid=1000 ses={ses} subj=unconfined msg='op=PAM:session_open grantors=pam_loginuid,pam_unix "
               f'acct="kali" exe="{exe}" hostname={addr} addr={addr} terminal=ssh res={res}\'')
    else:  # USER_LOGIN
        msg = (f"pid=2210 uid=0 auid=1000 ses={ses} subj=unconfined msg='op=login id=1000 "
               f'exe="{exe}" hostname=? addr={addr} terminal=/dev/pts/0 res={res}\'')
    return [f"type={rtype} msg={stamp}: {msg}\n", f"type=EOE msg={stamp}: \n"]


def hit_for(src):
    return src.lookup(SECRET, wait=0)


def test_ssh_session_ip_is_attached_to_access():
    s = make_source()
    feed(s, login_lines(10, 3, "192.168.1.50"))            # ses=3 = sesiunea din audit_lines
    feed(s, audit_lines(11, SECRET))
    hit = hit_for(s)
    assert hit.ses == "3" and hit.tty == "pts0"
    assert s.remote_ip(hit) == "192.168.1.50"


def test_user_login_record_also_works_and_ipv6():
    s = make_source()
    feed(s, login_lines(10, 3, "fe80::1", rtype="USER_LOGIN"))
    feed(s, audit_lines(11, SECRET))
    assert s.remote_ip(hit_for(s)) == "fe80::1"


def test_local_session_has_no_ip_and_does_not_ask_who(monkeypatch):
    s = make_source()
    feed(s, login_lines(10, 3, "?"))                       # login local: addr=?
    feed(s, audit_lines(11, SECRET))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("who nu trebuia apelat")))
    assert s.remote_ip(hit_for(s)) is None


def test_sudo_in_same_session_does_not_erase_ip():
    s = make_source()
    feed(s, login_lines(10, 3, "10.0.0.7"))
    feed(s, login_lines(12, 3, "?", exe="/usr/bin/sudo"))  # sudo: addr=?, aceeași sesiune
    feed(s, audit_lines(13, SECRET))
    assert s.remote_ip(hit_for(s)) == "10.0.0.7"


def test_failed_login_hostnames_and_garbage_are_ignored():
    s = make_source()
    feed(s, login_lines(10, 3, "10.0.0.7", res="failed"))
    feed(s, login_lines(11, 3, "evil.example.com"))        # nume, nu IP
    feed(s, login_lines(12, 3, "<script>alert(1)</script>"))
    feed(s, audit_lines(13, SECRET))
    s_none = s.remote_ip(hit_for(s))
    assert s_none is None


def test_history_scan_for_session_started_before_agent(tmp_path):
    log = tmp_path / "audit.log"
    log.write_text("".join(login_lines(5, 3, "172.16.0.9", ts=time.time() - 3600)
                           + login_lines(6, 4, "172.16.0.10", ts=time.time() - 3000)))
    s = auditd.AuditSource(log_path=str(log), own_pid=999999)
    s.active = True
    feed(s, audit_lines(11, SECRET))                       # ses=3
    assert s.remote_ip(hit_for(s)) == "172.16.0.9"         # nu 172.16.0.10 (ses=4)
    assert "3" in s._scanned


def test_history_scan_runs_once_per_session(tmp_path, monkeypatch):
    log = tmp_path / "audit.log"
    log.write_text("")                                     # nicio înregistrare de login pentru ses=3
    s = auditd.AuditSource(log_path=str(log), own_pid=999999)
    s.active = True
    feed(s, audit_lines(11, SECRET))
    calls = []
    monkeypatch.setattr(s, "_ip_from_utmp", lambda tty: calls.append(tty))
    hit = hit_for(s)
    s.remote_ip(hit)
    monkeypatch.setattr(s, "_scan_history", lambda ses: (_ for _ in ()).throw(AssertionError("rescanare")))
    s.remote_ip(hit)
    assert calls == ["pts0", "pts0"]                       # fallback utmp, după un singur scan


def test_utmp_fallback_parses_who(monkeypatch):
    out = ("kali     pts/0        2026-12-06 10:00 (192.168.1.50)\n"
           "alice    pts/1        2026-12-06 10:05 (evil.example.com)\n"
           "bob      tty1         2026-12-06 09:00\n")
    monkeypatch.setattr(auditd.shutil, "which", lambda name: "/usr/bin/who")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))
    assert auditd.AuditSource._ip_from_utmp("pts0") == "192.168.1.50"
    assert auditd.AuditSource._ip_from_utmp("pts1") is None      # nume de gazdă, nu IP
    assert auditd.AuditSource._ip_from_utmp("tty1") is None      # login local
    assert auditd.AuditSource._ip_from_utmp("(none)") is None


def test_inactive_source_or_no_hit_gives_none():
    s = auditd.AuditSource(log_path="/nonexistent", own_pid=999999)
    assert s.remote_ip(None) is None
    assert s.remote_ip(auditd.Hit(1.0, "/x", "u", "p", 1, "3", "pts0")) is None  # inactiv


def test_old_hit_constructor_still_works():
    h = auditd.Hit(1.0, "/x", "kali", "cat", 4242)
    assert h.ses is None and h.tty is None


def test_monitor_event_carries_source_ip_over_ssh(monkeypatch):
    from watchdog.observers import Observer
    from agent import monitor
    create_honeyfiles()
    s = make_source()
    monkeypatch.setattr(auditd, "_source", s)
    events = []
    obs = Observer()
    obs.schedule(monitor.Handler(events.append), HONEY_DIR, recursive=False)
    obs.start()
    try:
        feed(s, login_lines(10, 3, "192.168.1.50"))
        feed(s, audit_lines(11, SECRET, comm="cat"))
        with open(SECRET) as f:
            f.read()
        deadline = time.time() + 3
        while time.time() < deadline and not events:
            time.sleep(0.1)
        assert events, "monitorul nu a emis niciun eveniment"
        ev = events[0]
        assert ev["source_ip"] == "192.168.1.50" and ev["username"] and ev["process_name"] == "cat"

        # fără înregistrare audit: source_ip este null (nu inventăm nimic)
        events.clear()
        with open(os.path.join(HONEY_DIR, "Clients_Contacts.csv")) as f:
            f.read()
        deadline = time.time() + 3
        while time.time() < deadline and not events:
            time.sleep(0.1)
        assert events and events[0]["source_ip"] is None
    finally:
        obs.stop()
        obs.join()
