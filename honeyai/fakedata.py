"""Valori 100% fictive pentru locurile goale din șabloane (Faker + generatoare proprii).

Garanții (verificate și de validator.py):
  * IBAN: cod bancar fictiv „HNYB” și cifră de control GREȘITĂ (nu trece mod 97).
  * E-mail: nume inventate pe domeniul firmei primit în profil (sau domeniu rezervat .example).
  * IP: doar adrese private 10.x.x.x.
  * Chei/token-uri: șiruri aleatoare generate local; nu provin de la nicio platformă reală.
  * Telefon: șir aleator în format românesc; nu e verificat dacă există - de aceea documentația
    spune clar că sunt „date sintetice”, nu „numere garantat inexistente”.
"""
import random
import re
import string
from datetime import timedelta

from faker import Faker

from honeyai.validator import PLACEHOLDER_RE, PLACEHOLDERS, iban_mod97_valid

_PW_ALPHABET = string.ascii_letters + string.digits + "!#$%&*-_=+"
_B64 = string.ascii_letters + string.digits + "/+"
_HOST_KINDS = ["srv", "db", "app", "vpn", "bkp", "dc", "nas", "fw"]
_ASCII = str.maketrans("ăâîșşțţĂÂÎȘŞȚŢ", "aaisstt" + "AAISSTT")


def _slug(s):
    s = s.translate(_ASCII).lower()
    return re.sub(r"[^a-z0-9]+", ".", s).strip(".") or "user"


class FakeData:
    def __init__(self, profile, rng=None, now=None):
        from datetime import datetime, timezone
        self.profile = profile
        self.rng = rng or random.Random()
        self.now = now or datetime.now(timezone.utc)
        self.fake = Faker("ro_RO")
        self.fake.seed_instance(self.rng.randrange(2 ** 32))
        self._dept_cycle = list(profile.departments) or ["IT"]
        self._person = None  # persoana curentă dintr-un rând: NAME, USERNAME și EMAIL se potrivesc între ele

    # --- valori ---
    def NAME(self):
        self._person = self.fake.name().replace(",", " ")
        return self._person

    def USERNAME(self):
        if self._person is None:
            self._person = self.fake.name().replace(",", " ")
        parts = _slug(self._person).split(".")
        return f"{parts[0]}.{parts[-1]}" if len(parts) > 1 else parts[0]

    def EMAIL(self):
        return f"{self.USERNAME()}@{self.profile.domain}"

    def PHONE(self):
        return "07%d%d %03d %03d" % (self.rng.randint(2, 8), self.rng.randint(0, 9),
                                     self.rng.randint(0, 999), self.rng.randint(0, 999))

    def IBAN(self):
        body = "HNYB" + "".join(self.rng.choice(string.digits) for _ in range(16))
        while True:
            check = "%02d" % self.rng.randint(2, 98)
            iban = f"RO{check}{body}"
            if not iban_mod97_valid(iban):  # aproape mereu; garantăm că NU e valid
                return iban

    def AMOUNT(self):
        return str(self.rng.randint(500, 9000))

    def SALARY(self):
        return str(self.rng.randrange(3500, 18000, 50))

    def PASSWORD(self):
        pw = "".join(self.rng.choice(_PW_ALPHABET) for _ in range(self.rng.randint(10, 14)))
        return pw if pw[0] not in "=@+-" else "P" + pw  # evită formule CSV

    def AWS_KEY_ID(self):
        return "AKIA" + "".join(self.rng.choice(string.ascii_uppercase + "234567") for _ in range(16))

    def AWS_SECRET(self):
        return "".join(self.rng.choice(_B64) for _ in range(40))

    def TOKEN(self):
        return "".join(self.rng.choice(string.ascii_letters + string.digits) for _ in range(40))

    def HOST(self):
        return f"{self.rng.choice(_HOST_KINDS)}{self.rng.randint(1, 30):02d}.{self.profile.domain}"

    def IP(self):
        return f"10.{self.rng.randint(0, 250)}.{self.rng.randint(0, 250)}.{self.rng.randint(2, 250)}"

    def DATE(self):
        return (self.now - timedelta(days=self.rng.randint(5, 400))).strftime("%Y-%m-%d")

    def ID(self):
        return str(self.rng.randint(1000, 99999))

    def DEPT(self):
        return self.rng.choice(self._dept_cycle)

    def COMPANY(self):
        return self.profile.company

    def DOMAIN(self):
        return self.profile.domain

    def URL(self):
        return f"https://{self.rng.choice(['portal', 'intranet', 'mail', 'erp', 'crm'])}.{self.profile.domain}/login"

    # --- umplere ---
    def fill(self, text):
        self._person = None  # fiecare linie/rând = o persoană nouă
        def repl(m):
            name = m.group(1)
            if name not in PLACEHOLDERS:
                raise ValueError(f"loc gol necunoscut {name}")
            return str(getattr(self, name)())
        return PLACEHOLDER_RE.sub(repl, text)
