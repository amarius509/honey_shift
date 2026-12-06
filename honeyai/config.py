"""Configurare HoneyAI din variabile de mediu / .env (nicio valoare secretă în cod)."""
import os
from dataclasses import dataclass, field

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PKG_DIR)


def load_dotenv_if_present():
    """Încarcă .env din rădăcina proiectului sau din HONEYAI_ENV_FILE (ex. /etc/honeyai/honeyai.env)."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv lipsește: folosim doar variabilele de mediu
        return
    path = os.environ.get("HONEYAI_ENV_FILE") or os.path.join(ROOT, ".env")
    if os.path.isfile(path):
        load_dotenv(path)


def _int(env, name, default):
    try:
        return int(env.get(name, default))
    except (TypeError, ValueError):
        return default


def _float(env, name, default):
    try:
        return float(env.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class Profile:
    """Ce știe HoneyAI despre firmă. DOAR domeniul și departamentele - niciodată date reale."""
    company: str = "Clinica Demo"
    domain: str = "clinica-demo.example"   # .example e rezervat (RFC 2606): nu poate fi un domeniu real
    departments: list = field(default_factory=lambda: ["HR", "Financiar", "IT"])
    sector: str = "clinică"


@dataclass
class Settings:
    profile: Profile
    backend_url: str = "http://127.0.0.1:5000"
    api_key: str = ""
    llm: str = "auto"                       # auto | ollama | anthropic | faker
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "llama3.2:3b"
    ollama_timeout: float = 180.0
    anthropic_key: str = ""
    anthropic_model: str = "claude-haiku-5-5"
    max_traps: int = 8
    replace_fraction: float = 0.3
    min_age_days: int = 0
    verify_timeout: float = 45.0
    trends_file: str = os.path.join(PKG_DIR, "trends.json")


def load_settings(env=None):
    env = os.environ if env is None else env
    deps = [d.strip() for d in env.get("HONEYAI_DEPARTMENTS", "HR,Financiar,IT").split(",") if d.strip()]
    profile = Profile(
        company=env.get("HONEYAI_COMPANY_NAME", "Clinica Demo").strip() or "Clinica Demo",
        domain=env.get("HONEYAI_COMPANY_DOMAIN", "clinica-demo.example").strip().lower() or "clinica-demo.example",
        departments=deps or ["IT"],
        sector=env.get("HONEYAI_SECTOR", "clinică").strip() or "clinică",
    )
    return Settings(
        profile=profile,
        backend_url=(env.get("HONEYAI_BACKEND_URL") or env.get("BACKEND_URL") or "http://127.0.0.1:5000").rstrip("/"),
        api_key=env.get("HONEYAI_API_KEY", "").strip(),
        llm=env.get("HONEYAI_LLM", "auto").strip().lower(),
        ollama_url=env.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        ollama_model=env.get("HONEYAI_OLLAMA_MODEL", "llama3.2:3b").strip(),
        ollama_timeout=_float(env, "HONEYAI_OLLAMA_TIMEOUT", 180.0),
        anthropic_key=env.get("ANTHROPIC_API_KEY", "").strip(),
        anthropic_model=env.get("HONEYAI_ANTHROPIC_MODEL", "claude-haiku-5-5").strip(),
        max_traps=max(1, _int(env, "HONEYAI_MAX_TRAPS", 8)),
        replace_fraction=min(1.0, max(0.0, _float(env, "HONEYAI_REPLACE_FRACTION", 0.3))),
        min_age_days=max(0, _int(env, "HONEYAI_MIN_AGE_DAYS", 0)),
        verify_timeout=max(0.0, _float(env, "HONEYAI_VERIFY_TIMEOUT", 45.0)),
        trends_file=env.get("HONEYAI_TRENDS_FILE") or os.path.join(PKG_DIR, "trends.json"),
    )
