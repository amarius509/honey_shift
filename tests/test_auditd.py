"""Teste pentru sursa auditd. Folosesc înregistrări în formatul real din audit.log (fără auditd real)."""
import os
import time

from agent import auditd
from agent.generator import HONEY_DIR, create_honeyfiles

SECRET = os.path.join(HONEY_DIR, "Passwords_Backup.txt")


def audit_lines(serial, path, ts=None, comm="cat", exe="/usr/bin/cat", pid=4242, auid=1000, uid=1000,
                key="honeyshare", success="yes", cwd="/home/kali", name=None, enriched=False):
    ts = ts if ts is not None else time.time()
    stamp = f"audit({ts:.3f}:{serial})"
    extra = ""
    if enriched:  # LOG_FORMAT=ENRICHED: câmpuri MAJUSCULE după separatorul 0x1d
        extra = '\x1dARCH=x86_64 SYSCALL=openat AUID="kali" UID="kali" GID="kali"'
    return [
        f'type=SYSCALL msg={stamp}: arch=c000003e syscall=257 success={success} exit=3 a0=ffffff9c '
        f'items=1 ppid=1000 pid={pid} auid={auid} uid={uid} gid=1000 euid={uid} tty=pts0 ses=3 '
        f'comm="{comm}" exe="{exe}" key="{key}"{extra}\n',
        f'type=CWD msg={stamp}: cwd="{cwd}"\n',
        f'type=PATH msg={stamp}: item=0 name="{name or path}" inode=1234 dev=08:01 mode=0100644 '
        f'ouid=1000 ogid=1000 rdev=00:00 nametype=NORMAL cap_fp=0 cap_fi=0 cap_fe=0 cap_fver=0\n',
        f'type=PROCTITLE msg={stamp}: proctitle=636174\n',
        f'type=EOE msg={stamp}: \n',
    ]


def feed(src, lines):
    for line in lines:
        src.feed(line)


def make_source():
    s = auditd.AuditSource(log_path="/nonexistent", own_pid=999999)
    s.active = True
    return s


def test_parse_record_basic():
    rtype, ts, serial, fields = auditd.parse_record(audit_lines(7, SECRET, ts=1700000000.123)[0])
    assert rtype == "SYSCALL" and serial == "7" and ts == 1700000000.123
    assert fields["comm"] == "cat" and fields["key"] == "honeyshare" and fields["auid"] == "1000"


def test_lookup_returns_user_and_process():
    s = make_source()
    feed(s, audit_lines(1, SECRET, comm="cat"))
    hit = s.lookup(SECRET, wait=0)
    assert hit is not None and hit.process == "cat" and hit.pid == 4242
    assert hit.user  # "kali" dacă există în sistem, altfel uid-ul ca text


def test_no_match_returns_none():
    s = make_source()
    feed(s, audit_lines(1, SECRET))
    assert s.lookup(os.path.join(HONEY_DIR, "alt_fisier.txt"), wait=0) is None


def test_old_record_outside_window_ignored():
    s = make_source()
    feed(s, audit_lines(1, SECRET, ts=time.time() - 30))
    assert s.lookup(SECRET, wait=0) is None


def test_own_pid_ignored():
    s = auditd.AuditSource(log_path="/nonexistent", own_pid=4242)
    s.active = True
    feed(s, audit_lines(1, SECRET, pid=4242))
    assert s.lookup(SECRET, wait=0) is None


def test_other_key_and_failed_access_ignored():
    s = make_source()
    feed(s, audit_lines(1, SECRET, key="altceva"))
    feed(s, audit_lines(2, SECRET, success="no"))
    assert s.lookup(SECRET, wait=0) is None


def test_relative_path_uses_cwd():
    s = make_source()
    feed(s, audit_lines(1, SECRET, name="Passwords_Backup.txt", cwd=HONEY_DIR))
    assert s.lookup(SECRET, wait=0).process == "cat"


def test_hex_encoded_comm_and_name():
    s = make_source()
    lines = audit_lines(1, SECRET)
    lines[0] = lines[0].replace('comm="cat"', "comm=6D79207072 6F63".replace(" ", ""))  # "my proc"
    lines[2] = lines[2].replace(f'name="{SECRET}"', "name=" + SECRET.encode().hex().upper())
    feed(s, lines)
    hit = s.lookup(SECRET, wait=0)
    assert hit is not None and hit.process == "my proc"


def test_auid_survives_sudo_and_unset_falls_back_to_uid():
    s = make_source()
    feed(s, audit_lines(1, SECRET, auid=0, uid=0))  # root real
    assert s.lookup(SECRET, wait=0).user == "root"
    s2 = make_source()
    feed(s2, audit_lines(1, SECRET, auid=4294967295, uid=0))  # fără sesiune de login
    assert s2.lookup(SECRET, wait=0).user == "root"


def test_enriched_format_uses_names():
    s = make_source()
    feed(s, audit_lines(1, SECRET, enriched=True))
    assert s.lookup(SECRET, wait=0).user == "kali"


def test_group_without_eoe_is_flushed():
    s = make_source()
    feed(s, [l for l in audit_lines(1, SECRET) if "type=EOE" not in l])
    assert s.lookup(SECRET, wait=0) is None
    s.flush_stale(max_age=-1)
    assert s.lookup(SECRET, wait=0) is not None


def test_check_reports_reasons(tmp_path, monkeypatch):
    ok, reason = auditd.AuditSource(log_path=str(tmp_path / "lipsa.log")).check()
    assert not ok and "nu există" in reason
    f = tmp_path / "audit.log"
    f.write_text("")
    monkeypatch.setattr(os, "access", lambda *a, **k: False)
    ok, reason = auditd.AuditSource(log_path=str(f)).check()
    assert not ok and "sudo" in reason


def test_start_without_log_is_harmless(tmp_path):
    s = auditd.AuditSource(log_path=str(tmp_path / "lipsa.log"))
    assert s.start() is False and s.active is False
    assert s.lookup(SECRET, wait=0) is None  # fallback: niciun efect


def test_tail_thread_sees_new_lines_and_rotation(tmp_path):
    log = tmp_path / "audit.log"
    log.write_text("".join(audit_lines(1, SECRET, ts=time.time() - 500)))  # istoric vechi, ignorat
    s = auditd.AuditSource(log_path=str(log), own_pid=999999)
    assert s.start()
    try:
        time.sleep(0.3)
        with open(log, "a") as f:
            f.write("".join(audit_lines(2, SECRET, comm="less")))
        hit = s.lookup(SECRET, wait=3)
        assert hit is not None and hit.process == "less"
        # rotație: fișierul e înlocuit cu unul nou
        log.rename(tmp_path / "audit.log.1")
        log.write_text("".join(audit_lines(3, SECRET, comm="vim")))
        time.sleep(0.4)
        with open(log, "a") as f:
            f.write("".join(audit_lines(4, SECRET, comm="nano")))
        deadline = time.time() + 3
        while time.time() < deadline and s.lookup(SECRET, wait=0).process != "nano":
            time.sleep(0.1)
        assert s.lookup(SECRET, wait=0).process == "nano"
    finally:
        s.stop()


def test_monitor_enriches_real_inotify_events(monkeypatch):
    """inotify real (watchdog) + înregistrare audit simulată -> username/process_name completate."""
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
        feed(s, audit_lines(1, SECRET, comm="cat"))
        with open(SECRET) as f:  # „atacatorul” deschide documentul
            f.read()
        deadline = time.time() + 3
        while time.time() < deadline and not events:
            time.sleep(0.1)
        assert events, "monitorul nu a emis niciun eveniment"
        ev = events[0]
        assert ev["document_id"] == "HS-002" and ev["event_type"] == "FILE_OPENED"
        assert ev["process_name"] == "cat" and ev["username"] and ev["source"] == "inotify+auditd"

        # alt document, fără înregistrare audit: câmpurile rămân null, source rămâne inotify
        events.clear()
        other = os.path.join(HONEY_DIR, "Clients_Contacts.csv")
        with open(other) as f:
            f.read()
        deadline = time.time() + 3
        while time.time() < deadline and not events:
            time.sleep(0.1)
        assert events and events[0]["username"] is None and events[0]["process_name"] is None
        assert events[0]["source"] == "inotify"
    finally:
        obs.stop()
        obs.join()
