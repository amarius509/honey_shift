"""Generarea unei capcane: șablon (LLM sau fallback) -> valori fictive -> validare -> nume realist.

Nu atinge discul și nu apelează backend-ul: întoarce un TrapSpec pe care runner.py îl trimite la
POST /api/documents. Așa tot ce e sensibil se poate testa fără rețea.
"""
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from honeyai import llm as llm_mod
from honeyai import trends as trends_mod
from honeyai.fakedata import FakeData
from honeyai.validator import ValidationError, validate_content, validate_template

log = logging.getLogger("honeyai.generator")
FILL_RETRIES = 4


@dataclass
class TrapSpec:
    trend_id: str
    trend_label: str
    trend_source: str
    generator: str            # ex. "ollama:llama3.2:3b" sau "faker"
    name: str                 # fără extensie
    file_type: str
    department: str
    content: str
    modified_at: str          # ISO UTC
    notes: list = field(default_factory=list)  # ex. de ce s-a folosit fallback (intră în jurnalul de audit)


# ---------- realism: nume de fișiere în stilul firmei ----------
def _label(domain):
    return re.sub(r"[^a-z0-9]", "", domain.split(".")[0].lower())[:6] or "corp"


def company_style(profile):
    """Același stil de nume pentru aceeași firmă (derivat din domeniu), ca să pară fișiere ale aceleiași firme."""
    return int(hashlib.sha256(profile.domain.encode()).hexdigest(), 16) % 3


def styled_name(trend, profile, department, rng, taken, year):
    stem = rng.choice(trend["name_stems"])
    dept = re.sub(r"[^A-Za-z0-9]", "", department) or "IT"
    suffix = rng.choice(["", "", "_old", "_v2", "_copy", "_final"])
    style = company_style(profile)
    if style == 0:      # Salarii_HR_2025
        base = f"{stem.title().replace(' ', '_')}_{dept}_{year}"
    elif style == 1:    # hr-salarii-2025
        base = f"{dept.lower()}-{stem.replace('_', '-').lower()}-{year}"
    else:               # CLINIC_salarii_HR
        base = f"{_label(profile.domain).upper()}_{stem}_{dept}"
    base = re.sub(r"[^A-Za-z0-9_-]", "", base + suffix)
    candidate, n = base, 2
    while candidate.lower() in taken:
        candidate = f"{base}_{n}"
        n += 1
    return candidate


def random_mtime(rng, now):
    """Dată de modificare variată (14-420 zile în urmă, ore de program) - nu toate cu aceeași oră."""
    dt = now - timedelta(days=rng.randint(14, 420))
    dt = dt.replace(hour=rng.randint(8, 18), minute=rng.randint(0, 59), second=rng.randint(0, 59), microsecond=0)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def pick_department(trend, profile, rng):
    hints = [h.lower() for h in trend.get("departments", [])]
    matching = [d for d in profile.departments if d.lower() in hints]
    return rng.choice(matching or profile.departments)


# ---------- conținut ----------
def _json_from_lines(lines):
    out = {}
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        out[k.strip()] = v.strip()
    if not out:
        raise ValidationError("nu pot construi JSON din linii key=value")
    return json.dumps(out, indent=2, ensure_ascii=False) + "\n"


def render(template, trend, file_type, fake, rng):
    if trend["kind"] == "table":
        lo, hi = trend.get("rows", [8, 14])
        rows = [fake.fill(template["row"]) for _ in range(rng.randint(lo, hi))]
        return template["header"].strip() + "\n" + "\n".join(rows) + "\n"
    lines = [fake.fill(x) for x in template["lines"]]
    if file_type == "json":
        return _json_from_lines(lines)
    return "\n".join(lines) + "\n"


def choose_file_type(trend, kind, rng):
    types = [t for t in trend["file_types"] if t in ("csv", "txt", "json")]
    if kind == "table":
        types = [t for t in types if t == "csv"] or ["csv"]
    else:
        types = [t for t in types if t in ("txt", "json")] or ["txt"]
    return rng.choice(types)


def build_template(trend, profile, client, file_type):
    """Încearcă LLM-ul; la orice problemă întoarce șablonul din trends.json. -> (template, generator, note)"""
    fallback = trend["fallback"]
    if client is None:
        return fallback, "faker", None
    try:
        raw = client.complete_json(llm_mod.build_prompt(trend, profile, file_type))
        validate_template(raw, trend["kind"])
        return raw, client.label, None
    except (llm_mod.LLMError, ValidationError) as e:
        note = f"{client.label} respins/indisponibil ({e}); folosit șablonul fallback + Faker"
        log.warning("%s", note)
        return fallback, "faker", note


def make_trap(trend, trends_data, profile, client, rng, taken, now=None):
    now = now or datetime.now(timezone.utc)
    file_type = choose_file_type(trend, trend["kind"], rng)
    department = pick_department(trend, profile, rng)
    template, generator, note = build_template(trend, profile, client, file_type)
    validate_template(template, trend["kind"])  # și fallback-ul din fișier trece prin aceleași reguli
    notes = [note] if note else []
    content = None
    for _ in range(FILL_RETRIES):
        fake = FakeData(profile, rng, now)
        try:
            content = render(template, trend, file_type, fake, rng)
            validate_content(content, file_type, allowed_domains=[profile.domain])
            break
        except ValidationError as e:
            notes.append(f"conținut respins la validare ({e}); regenerez valorile")
            content = None
    if content is None and generator != "faker":  # șablonul LLM nu a produs conținut valid
        notes.append(f"{generator}: nu a trecut validarea; trec pe fallback")
        template, generator = trend["fallback"], "faker"
        for _ in range(FILL_RETRIES):
            try:
                content = render(template, trend, file_type, FakeData(profile, rng, now), rng)
                validate_content(content, file_type, allowed_domains=[profile.domain])
                break
            except ValidationError as e:
                notes.append(f"fallback respins ({e})")
                content = None
    if content is None:
        raise ValidationError("; ".join(notes[-2:]) or "nu am putut genera conținut valid")
    modified_at = random_mtime(rng, now)
    name = styled_name(trend, profile, department, rng, taken, int(modified_at[:4]))  # anul din nume = anul modificării
    return TrapSpec(
        trend_id=trend["id"], trend_label=trend["label"], trend_source=trends_mod.source_label(trend, trends_data),
        generator=generator, name=name, file_type=file_type, department=department, content=content,
        modified_at=modified_at, notes=notes,
    )
