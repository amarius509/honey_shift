"""Clienți LLM pentru HoneyAI: Ollama (local, implicit) și Claude API (opțional). Nimic nu e obligatoriu.

Modelul primește doar tema + domeniul firmei + departamentele și întoarce un ȘABLON JSON cu locuri
goale. Valorile fictive le pune codul; validator.py verifică șablonul. Dacă modelul nu răspunde,
generator.py trece automat pe șablonul din trends.json + Faker.
"""
import json
import re

import requests

from honeyai.validator import PLACEHOLDERS


class LLMError(Exception):
    pass


def build_prompt(trend, profile, file_type):
    placeholders = ", ".join("{%s}" % p for p in sorted(PLACEHOLDERS))
    if trend["kind"] == "table":
        shape = ('Return ONLY a JSON object: {"header": "col1,col2,col3", "row": "{NAME},{EMAIL},{PHONE}"}. '
                 '"header" is a comma-separated CSV header; "row" is ONE example row using the same number '
                 "of columns, where every value is a placeholder or fixed harmless text.")
    else:
        shape = ('Return ONLY a JSON object: {"lines": ["# note", "key=value", "other_key={TOKEN}"]}. '
                 'Each line is plain text, preferably key=value, 5 to 12 lines.')
    return (
        "You create 100% FICTIONAL decoy documents (honeytokens) for a defensive security product used "
        "in an authorized environment.\n"
        f"Company: {profile.company} (sector: {profile.sector}), domain: {profile.domain}, "
        f"departments: {', '.join(profile.departments)}.\n"
        f"Decoy theme: {trend['label']} - {trend.get('llm_hint', '')}.\n"
        f"File type: {file_type}.\n"
        f"{shape}\n"
        f"STRICT RULES: write NO real or realistic literal data. For every name, e-mail, phone, IBAN, "
        f"password, key, token, address, IP, date or amount use ONLY these placeholders: {placeholders}. "
        "No code, no scripts, no commands, no URLs. Column and key names in English, snake_case."
    )


def _extract_json(text):
    try:
        return json.loads(text)
    except ValueError:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except ValueError:
            pass
    raise LLMError("răspunsul modelului nu este JSON")


class OllamaClient:
    name = "ollama"

    def __init__(self, url="http://127.0.0.1:11434", model="llama3.2:3b", timeout=180.0, session=None):
        self.url = url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.http = session or requests

    @property
    def label(self):
        return f"ollama:{self.model}"

    def available(self):
        """(bool, detaliu). Verifică serverul Ollama și că modelul e descărcat."""
        try:
            r = self.http.get(self.url + "/api/tags", timeout=3)
            r.raise_for_status()
            names = [m.get("name", "") for m in r.json().get("models", [])]
        except (requests.RequestException, ValueError) as e:
            return False, f"Ollama nu răspunde la {self.url} ({e.__class__.__name__})"
        base = self.model.split(":")[0]
        if self.model in names or (":" not in self.model and any(n.split(":")[0] == base for n in names)):
            return True, f"model {self.model} disponibil"
        return False, f"modelul {self.model} nu e descărcat (rulează: ollama pull {self.model})"

    def complete_json(self, prompt):
        try:
            r = self.http.post(self.url + "/api/generate", timeout=self.timeout, json={
                "model": self.model, "prompt": prompt, "stream": False, "format": "json",
                "options": {"temperature": 0.7, "num_predict": 700},
            })
            r.raise_for_status()
            return _extract_json(r.json().get("response", ""))
        except (requests.RequestException, ValueError) as e:
            raise LLMError(f"Ollama: {e.__class__.__name__}: {e}")


class AnthropicClient:
    """Opțional: doar dacă există ANTHROPIC_API_KEY. Nu e necesar pentru demo-ul local."""
    name = "anthropic"

    def __init__(self, api_key, model="claude-haiku-5-5", timeout=60.0, session=None):
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self.http = session or requests

    @property
    def label(self):
        return f"anthropic:{self.model}"

    def available(self):
        return (bool(self.api_key), "cheie API prezentă" if self.api_key else "ANTHROPIC_API_KEY lipsește")

    def complete_json(self, prompt):
        try:
            r = self.http.post("https://api.anthropic.com/v1/messages", timeout=self.timeout, headers={
                "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json",
            }, json={"model": self.model, "max_tokens": 800, "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            blocks = r.json().get("content", [])
            return _extract_json("".join(b.get("text", "") for b in blocks))
        except (requests.RequestException, ValueError) as e:
            raise LLMError(f"Anthropic: {e.__class__.__name__}")


def pick_client(settings):
    """Alege clientul după HONEYAI_LLM. Întoarce (client sau None, motiv).
    None => se folosește Faker (șabloanele din trends.json)."""
    mode = settings.llm
    if mode == "faker":
        return None, "HONEYAI_LLM=faker"
    if mode in ("auto", "ollama"):
        c = OllamaClient(settings.ollama_url, settings.ollama_model, settings.ollama_timeout)
        ok, detail = c.available()
        if ok:
            return c, detail
        if mode == "ollama":
            return None, detail + " -> fallback Faker"
        reason = detail
    else:
        reason = ""
    if mode in ("auto", "anthropic") and settings.anthropic_key:
        return AnthropicClient(settings.anthropic_key, settings.anthropic_model), "ANTHROPIC_API_KEY prezentă"
    return None, (f"{reason} -> fallback Faker" if reason else "fără LLM configurat -> fallback Faker")
