"""HoneyShare agent - sursă OPȚIONALĂ auditd (HoneyFusion).

inotify (watchdog) spune CE s-a întâmplat cu fișierul, dar nu și CINE. auditd (kernel audit)
știe utilizatorul și procesul. Acest modul citește /var/log/audit/audit.log, reține în memorie
ultimele accese la documentele-capcană, iar monitorul completează `username` și `process_name`
în evenimentele inotify.

Reguli:
- Opțional: dacă auditd lipsește, nu rulează sau fișierul de log nu poate fi citit, agentul merge
  exact ca înainte (username/process_name rămân null, source rămâne "inotify").
- Nu inventăm nimic: dacă nu găsim o înregistrare audit potrivită, câmpurile rămân null.
- Citirile proprii ale agentului (hash SHA-256, self-test) sunt ignorate după PID.

IP-ul sursă (adăugat ulterior): dacă accesul vine dintr-o sesiune SSH, auditd a notat la login
(înregistrările USER_LOGIN / USER_START ale sshd) adresa clientului și numărul sesiunii (`ses`).
Același `ses` apare în înregistrarea fișierului atins, deci îl legăm: `ses` -> IP. Dacă sesiunea a
început înainte de pornirea agentului, căutăm înregistrarea în audit.log (istoric); ca ultimă
variantă citim utmp prin `who` după terminal. Fără IP (acces local sau sesiune necunoscută) câmpul
`source_ip` rămâne null. IP-ul NU se ghicește din procese (un `cat` s-a terminat până îl citim).

Cerințe pe sistem (vezi agent/setup_auditd.sh): pachetul auditd instalat, regula
`auditctl -w <HONEY_DIR> -p rwa -k honeyshare` încărcată, agentul pornit cu drept de citire
pe /var/log/audit/audit.log (de obicei: sudo).
"""
import ipaddress
import logging
import os
import pwd
import re
import shutil
import subprocess
import threading
import time
from collections import OrderedDict, deque, namedtuple

log = logging.getLogger("honeyshare.auditd")

AUDIT_LOG = os.environ.get("AUDIT_LOG", "/var/log/audit/audit.log")
AUDIT_KEY = os.environ.get("AUDIT_KEY", "honeyshare")
MATCH_WINDOW = 2.0   # secunde: cât de aproape în timp trebuie să fie înregistrarea audit de evenimentul inotify
KEEP_SECONDS = 120   # cât ținem înregistrările în memorie
UNSET_AUID = 4294967295  # auid „nesetat” (procese fără sesiune de login)

Hit = namedtuple("Hit", "ts path user process pid ses tty", defaults=(None, None))
MAX_SESSIONS = 2000  # câte sesiuni (ses -> IP) ținem minte
SESSION_TYPES = ("USER_LOGIN", "USER_START")

_HEADER = re.compile(r"^type=(\w+) msg=audit\((\d+\.\d+):(\d+)\):\s*(.*)$")
_FIELD = re.compile(r'(\w+)=("[^"]*"|\S*)')
_HEXVAL = re.compile(r"^[0-9A-Fa-f]{2,}$")
_ENCODED_KEYS = {"name", "comm", "exe", "cwd", "key", "AUID", "UID"}


def _decode(key, value):
    """Scoate ghilimelele; valorile hex (nume cu spații/caractere speciale) sunt decodate."""
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        return value[1:-1]
    if key in _ENCODED_KEYS and len(value) % 2 == 0 and _HEXVAL.match(value):
        try:
            return bytes.fromhex(value).decode("utf-8", "replace")
        except ValueError:
            pass
    return value


def parse_record(line):
    """Una linie din audit.log -> (tip, timestamp, serial, {câmp: valoare}) sau None."""
    m = _HEADER.match(line.replace("\x1d", " ").strip())
    if not m:
        return None
    rtype, ts, serial, rest = m.groups()
    fields = {k: _decode(k, v) for k, v in _FIELD.findall(rest)}
    return rtype, float(ts), serial, fields


def valid_ip(value):
    """Adresa IP normalizată (text) sau None. `?`, `-`, nume de gazdă și text arbitrar sunt respinse."""
    if not value:
        return None
    try:
        return str(ipaddress.ip_address(str(value).strip().strip("'")))
    except ValueError:
        return None


def _valid_ses(value):
    return bool(value) and value.isdigit() and int(value) != UNSET_AUID


def _norm(path):
    return os.path.realpath(os.path.normpath(path))


def _uid_to_name(value):
    try:
        uid = int(value)
    except (TypeError, ValueError):
        return None
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _username(sys_fields):
    """Utilizatorul real al sesiunii (auid) rămâne vizibil și după `sudo`; altfel uid-ul procesului."""
    enriched = sys_fields.get("AUID")  # format ENRICHED: AUID="kali"
    if enriched and enriched not in ("unset", "(null)"):
        return enriched
    auid = sys_fields.get("auid")
    if auid and auid.isdigit() and int(auid) != UNSET_AUID:
        return _uid_to_name(auid)
    return _uid_to_name(sys_fields.get("uid")) or sys_fields.get("UID")


def _process(sys_fields):
    comm = sys_fields.get("comm")
    if comm and comm != "(null)":
        return comm
    exe = sys_fields.get("exe")
    return os.path.basename(exe) if exe and exe != "(null)" else None


class AuditSource:
    def __init__(self, log_path=AUDIT_LOG, key=AUDIT_KEY, own_pid=None):
        self.log_path = log_path
        self.key = key
        self.own_pid = os.getpid() if own_pid is None else own_pid
        self.active = False
        self._hits = deque()
        self._lock = threading.Lock()
        self._groups = {}  # serial -> {"ts", "seen", "syscall", "cwd", "paths"}
        self._sessions = OrderedDict()  # ses -> IP (sesiune remote) sau None (sesiune locală)
        self._scanned = set()           # sesiuni pentru care am căutat deja în istoricul audit.log
        self._stop = threading.Event()
        self._thread = None

    # ---------- verificări la pornire ----------
    def check(self):
        """(ok, motiv). Nu aruncă excepții: orice problemă înseamnă doar «fără auditd»."""
        if not os.path.exists(self.log_path):
            return False, f"{self.log_path} nu există (auditd neinstalat sau oprit)"
        if not os.access(self.log_path, os.R_OK):
            return False, f"fără drept de citire pe {self.log_path} (rulează agentul cu sudo)"
        return True, ""

    def _warn_if_rule_missing(self):
        if os.geteuid() != 0 or not shutil.which("auditctl"):
            return
        try:
            out = subprocess.run(["auditctl", "-l"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return
        if self.key not in out:
            log.warning("nu găsesc nicio regulă auditd cu cheia '%s' (rulează agent/setup_auditd.sh)", self.key)

    def start(self):
        ok, reason = self.check()
        if not ok:
            log.warning("auditd INACTIV: %s. Continui doar cu inotify (username/process_name rămân null).", reason)
            return False
        self._warn_if_rule_missing()
        self.active = True
        self._thread = threading.Thread(target=self._follow, daemon=True, name="auditd-follow")
        self._thread.start()
        log.info("auditd ACTIV: citesc %s (cheie '%s')", self.log_path, self.key)
        return True

    def stop(self):
        self._stop.set()

    # ---------- citirea logului ----------
    def _follow(self):
        f, inode, from_start = None, None, False
        while not self._stop.is_set():
            if f is None:
                try:
                    f = open(self.log_path, "rb")
                    inode = os.fstat(f.fileno()).st_ino
                    if not from_start:
                        f.seek(0, os.SEEK_END)  # doar accese noi, nu istoricul vechi
                except OSError as e:
                    log.warning("nu pot deschide %s: %s (reîncerc)", self.log_path, e)
                    self._stop.wait(5)
                    continue
            line = f.readline()
            if line.endswith(b"\n"):
                self.feed(line.decode("utf-8", "replace"))
                continue
            if line:  # linie incompletă: auditd încă scrie, revenim la ea
                f.seek(-len(line), os.SEEK_CUR)
            self.flush_stale()
            self._stop.wait(0.1)
            try:  # rotația logului: alt inode sau fișier mai mic decât poziția noastră
                st = os.stat(self.log_path)
                if st.st_ino != inode or st.st_size < f.tell():
                    f.close()
                    f, from_start = None, True
            except OSError:
                f, from_start = None, True
        if f:
            f.close()

    def feed(self, line):
        """Procesează o linie din audit.log (public pentru teste)."""
        rec = parse_record(line)
        if rec is None:
            return
        rtype, ts, serial, fields = rec
        if rtype == "EOE":
            self._finish(serial)
            return
        if rtype in SESSION_TYPES:
            self._note_session(fields)
            return
        if rtype not in ("SYSCALL", "CWD", "PATH"):
            return
        g = self._groups.setdefault(serial, {"ts": ts, "seen": time.time(), "syscall": None, "cwd": None, "paths": []})
        if rtype == "SYSCALL":
            g["syscall"] = fields
        elif rtype == "CWD":
            g["cwd"] = fields.get("cwd")
        else:
            if fields.get("name") not in (None, "(null)"):
                g["paths"].append(fields["name"])

    def flush_stale(self, max_age=0.5):
        """Dacă linia EOE nu vine (unele configurații), închidem grupul după o scurtă pauză."""
        now = time.time()
        for serial in [s for s, g in self._groups.items() if now - g["seen"] > max_age]:
            self._finish(serial)

    def _finish(self, serial):
        g = self._groups.pop(serial, None)
        if not g or not g["syscall"]:
            return
        sc = g["syscall"]
        if self.key not in sc.get("key", ""):
            return  # nu e regula noastră
        if sc.get("success") == "no":
            return  # încercare eșuată (ex. permission denied): fișierul nu a fost accesat
        try:
            pid = int(sc.get("pid", -1))
        except ValueError:
            pid = -1
        if pid == self.own_pid:
            return  # citirile proprii ale agentului nu sunt alerte
        user, proc = _username(sc), _process(sc)
        ses, tty = sc.get("ses"), sc.get("tty")
        with self._lock:
            for name in g["paths"]:
                path = name if os.path.isabs(name) else os.path.join(g["cwd"] or "", name)
                self._hits.append(Hit(g["ts"], _norm(path), user, proc, pid, ses, tty))
            cutoff = time.time() - KEEP_SECONDS
            while self._hits and self._hits[0].ts < cutoff:
                self._hits.popleft()

    # ---------- IP sursă (sesiuni SSH) ----------
    def _note_session(self, fields):
        """USER_LOGIN / USER_START: leagă numărul sesiunii (`ses`) de adresa clientului (`addr`)."""
        ses = fields.get("ses")
        if not _valid_ses(ses) or fields.get("res", "").strip("'") != "success":
            return
        ip = valid_ip(fields.get("addr"))
        with self._lock:
            if ip:
                self._sessions[ses] = ip
                self._sessions.move_to_end(ses)
            else:  # login local (addr=?) sau sudo/su în aceeași sesiune: nu suprascrie un IP deja știut
                self._sessions.setdefault(ses, None)
            while len(self._sessions) > MAX_SESSIONS:
                self._sessions.popitem(last=False)

    def _scan_history(self, ses):
        """Sesiunea a început înainte de pornirea agentului: căutăm înregistrarea ei în audit.log (și .1)."""
        self._scanned.add(ses)
        needle = f"ses={ses} "
        for path in (self.log_path + ".1", self.log_path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if needle in line and ("type=USER_LOGIN" in line or "type=USER_START" in line):
                            rec = parse_record(line)
                            if rec:
                                self._note_session(rec[3])
            except OSError:
                continue

    @staticmethod
    def _ip_from_utmp(tty):
        """Ultima variantă: terminalul încă deschis apare în `who` cu adresa clientului, ex. (192.168.1.50)."""
        if not tty or tty in ("(none)", "?") or not shutil.which("who"):
            return None
        line_name = re.sub(r"^pts(\d+)$", r"pts/\1", tty)
        try:
            out = subprocess.run(["who"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        for row in out.splitlines():
            parts = row.split()
            if len(parts) >= 2 and parts[1] == line_name:
                m = re.search(r"\(([^()]+)\)\s*$", row)
                return valid_ip(m.group(1)) if m else None
        return None

    def remote_ip(self, hit):
        """IP-ul de unde s-a conectat utilizatorul care a făcut accesul `hit`, sau None (local/necunoscut)."""
        if not self.active or hit is None:
            return None
        ses = hit.ses
        if _valid_ses(ses):
            with self._lock:
                known = ses in self._sessions
                ip = self._sessions.get(ses)
            if not known and ses not in self._scanned:
                self._scan_history(ses)
                with self._lock:
                    known, ip = ses in self._sessions, self._sessions.get(ses)
            if known:
                return ip
        return self._ip_from_utmp(hit.tty)

    # ---------- interogare din monitor ----------
    def _find(self, path, now):
        best = None
        with self._lock:
            for h in self._hits:
                if h.path == path and abs(now - h.ts) <= MATCH_WINDOW:
                    if best is None or abs(now - h.ts) < abs(now - best.ts):
                        best = h
        return best

    def lookup(self, path, wait=0.6):
        """Caută cine a atins `path` chiar acum. Așteaptă puțin: înregistrarea audit poate
        ajunge în log la câteva milisecunde după evenimentul inotify. None dacă nu găsește nimic."""
        if not self.active:
            return None
        path = _norm(path)
        deadline = time.time() + wait
        while True:
            hit = self._find(path, time.time())
            if hit or time.time() >= deadline:
                return hit
            time.sleep(0.05)


_source = AuditSource()


def start(enabled=True):
    if not enabled or os.environ.get("AUDITD", "auto").lower() == "off":
        log.info("auditd dezactivat (AUDITD=off sau --no-auditd)")
        return False
    return _source.start()


def lookup(path):
    return _source.lookup(path)


def remote_ip(hit):
    return _source.remote_ip(hit)
