"""Verificări înainte de salvare: fără date reale, fără cod executabil.

Două niveluri:
  * validate_template(): ce a scris modelul AI. Trebuie să conțină DOAR text și locuri goale ({NAME}...).
    Orice valoare „literală” sensibilă (e-mail, IBAN, telefon, token, cheie) => respins.
  * validate_content(): fișierul final. Fără cod executabil, fără formule CSV, IBAN cu cifră de control
    invalidă, carduri invalide Luhn, e-mailuri doar pe domeniul firmei sau domenii rezervate.
Limitele sunt documentate în docs/HONEYAI.md: validatorul reduce riscul, nu îl elimină.
"""
import json
import re

PLACEHOLDERS = {
    "NAME", "USERNAME", "EMAIL", "PHONE", "IBAN", "AMOUNT", "SALARY", "PASSWORD", "AWS_KEY_ID",
    "AWS_SECRET", "TOKEN", "HOST", "IP", "DATE", "ID", "DEPT", "COMPANY", "DOMAIN", "URL",
}
PLACEHOLDER_RE = re.compile(r"\{([A-Z_]+)\}")

MAX_BYTES = 20_000
MAX_LINES = 400
ALLOWED_TYPES = {"csv", "txt", "json"}

RESERVED_TLDS = ("example", "invalid", "test", "localhost")  # TLD-uri rezervate (RFC 2606)
RESERVED_EXACT = {"example.com", "example.org", "example.net"}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")
IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
LONG_TOKEN_RE = re.compile(r"[A-Za-z0-9+/]{24,}")
CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
LONG_DIGITS_RE = re.compile(r"\d[\d ()-]{7,}\d")
SECRET_FORMATS = re.compile(r"AKIA[0-9A-Z]{12,}|-----BEGIN|eyJ[A-Za-z0-9_-]{10,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpr]-")

# Marcaje de cod executabil / de atac (insensibile la majuscule)
EXEC_MARKERS = [
    r"^\s*#!", r"<\s*script", r"<\?php", r"\bpowershell\b", r"\bcmd\.exe\b", r"/bin/(?:ba)?sh\b",
    r"\beval\s*\(", r"\bexec\s*\(", r"\bos\.system\b", r"\bsubprocess\b", r"\bimport\s+os\b",
    r"\bcurl\b[^\n]*\|", r"\bwget\b", r"\bbase64\s+-d\b", r"\binvoke-", r"\bnc\s+-e\b", r"\bchmod\s+\+x\b",
    r"\bjavascript:", r"<\s*iframe", r"\bdocument\.cookie\b", r"\bwindow\.location\b",
    r"\$\(", r"`", r"\brm\s+-", r"\|\s*(?:ba)?sh\b", r"&&", r"\bsudo\b", r"\bmkfifo\b",
]
EXEC_RE = re.compile("|".join(EXEC_MARKERS), re.IGNORECASE | re.MULTILINE)
BINARY_MAGIC = ("MZ", "\x7fELF", "PK\x03\x04", "%PDF")


class ValidationError(ValueError):
    pass


def luhn_valid(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def iban_mod97_valid(iban):
    s = iban.replace(" ", "").upper()
    rearranged = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in rearranged)
    return int(num) % 97 == 1


def _check_exec(text, where):
    if any(text.startswith(m) for m in BINARY_MAGIC):
        raise ValidationError(f"{where}: antet de fișier binar/executabil")
    m = EXEC_RE.search(text)
    if m:
        raise ValidationError(f"{where}: conține ceva ce seamănă cu cod executabil ({m.group(0).strip()[:30]!r})")
    if any(ord(c) < 32 and c not in "\n\r\t" for c in text):
        raise ValidationError(f"{where}: caractere de control")


def _domain_ok(domain, allowed_domains):
    d = domain.lower().rstrip(".")
    if d in RESERVED_EXACT or d.rsplit(".", 1)[-1] in RESERVED_TLDS:
        return True
    return any(d == a or d.endswith("." + a) for a in (x.lower() for x in allowed_domains if x))


def _strings(template):
    if isinstance(template.get("lines"), list):
        yield from (x for x in template["lines"] if isinstance(x, str))
    for key in ("header", "row"):
        if isinstance(template.get(key), str):
            yield template[key]


def validate_template(template, kind):
    """Șablonul scris de model: structură corectă, doar locuri goale permise, fără valori literale sensibile."""
    if not isinstance(template, dict):
        raise ValidationError("șablonul nu e un obiect JSON")
    if kind == "table":
        if not isinstance(template.get("header"), str) or not isinstance(template.get("row"), str):
            raise ValidationError("pentru tabel trebuie 'header' și 'row' (text)")
        if template["header"].count(",") != template["row"].count(","):
            raise ValidationError("header și row au număr diferit de coloane")
        if not PLACEHOLDER_RE.search(template["row"]):
            raise ValidationError("row nu conține niciun loc gol {…}")
    else:
        lines = template.get("lines")
        if not isinstance(lines, list) or not lines or not all(isinstance(x, str) for x in lines):
            raise ValidationError("pentru text trebuie 'lines' = listă de texte")
        if len(lines) > 60:
            raise ValidationError("prea multe linii")
    joined = "\n".join(_strings(template))
    if len(joined) > MAX_BYTES:
        raise ValidationError("șablon prea mare")
    for name in PLACEHOLDER_RE.findall(joined):
        if name not in PLACEHOLDERS:
            raise ValidationError(f"loc gol necunoscut: {{{name}}}")
    literal = PLACEHOLDER_RE.sub("", joined)  # ce rămâne după ce scoatem locurile goale
    _check_exec(joined, "șablon")
    if EMAIL_RE.search(literal):
        raise ValidationError("șablonul conține o adresă de e-mail literală (folosește {EMAIL})")
    if IBAN_RE.search(literal):
        raise ValidationError("șablonul conține un IBAN literal (folosește {IBAN})")
    if IPV4_RE.search(literal):
        raise ValidationError("șablonul conține o adresă IP literală (folosește {IP})")
    if SECRET_FORMATS.search(literal) or LONG_TOKEN_RE.search(literal):
        raise ValidationError("șablonul conține un token/o cheie literală (folosește {TOKEN}, {AWS_SECRET})")
    if LONG_DIGITS_RE.search(literal):
        raise ValidationError("șablonul conține un șir lung de cifre (telefon/card/CNP) literal")
    return template


def validate_content(content, file_type, allowed_domains=()):
    """Fișierul final, înainte de a fi scris pe disc."""
    ext = (file_type or "").lower().lstrip(".")
    if ext not in ALLOWED_TYPES:
        raise ValidationError(f"tip de fișier nepermis pentru conținut generat: {ext!r}")
    if not isinstance(content, str) or not content.strip():
        raise ValidationError("conținut gol")
    if len(content.encode("utf-8")) > MAX_BYTES:
        raise ValidationError(f"conținut mai mare de {MAX_BYTES} octeți")
    if content.count("\n") > MAX_LINES:
        raise ValidationError(f"conținut cu mai mult de {MAX_LINES} linii")
    _check_exec(content, "conținut")
    if ext == "csv":
        for line in content.splitlines():
            for cell in line.split(","):
                c = cell.strip().strip('"')
                if c[:1] in ("=", "@") or re.match(r"^[+-]\s*\w+\s*\|", c):
                    raise ValidationError("celulă CSV care poate fi interpretată ca formulă")
    if ext == "json":
        try:
            json.loads(content)
        except ValueError:
            raise ValidationError("JSON invalid")
    for m in EMAIL_RE.finditer(content):
        if not _domain_ok(m.group(1), allowed_domains):
            raise ValidationError(f"adresă de e-mail pe un domeniu care nu aparține firmei: {m.group(1)}")
    for m in IBAN_RE.finditer(content):
        try:
            valid = iban_mod97_valid(m.group(0))
        except ValueError:
            continue
        if valid:
            raise ValidationError("conține un IBAN cu cifră de control VALIDĂ (ar putea fi real)")
    for m in CARD_RE.finditer(content):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            raise ValidationError("conține un număr care trece testul Luhn (ar putea fi un card real)")
    return content
