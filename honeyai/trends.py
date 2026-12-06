"""Trenduri: citește trends.json (local, curatoriat). Funcționează complet offline."""
import json

REQUIRED = ("id", "label", "kind", "fallback", "file_types", "name_stems")


class TrendsError(Exception):
    pass


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise TrendsError(f"nu pot citi trenduri din {path}: {e}")
    trends = data.get("trends")
    if not isinstance(trends, list) or not trends:
        raise TrendsError("trends.json nu conține nicio listă 'trends'")
    seen = set()
    for t in trends:
        for key in REQUIRED:
            if key not in t:
                raise TrendsError(f"trendul {t.get('id', '?')} nu are câmpul '{key}'")
        if t["id"] in seen:
            raise TrendsError(f"id duplicat: {t['id']}")
        seen.add(t["id"])
        if t["kind"] not in ("table", "text"):
            raise TrendsError(f"{t['id']}: kind trebuie să fie 'table' sau 'text'")
        t.setdefault("weight", 1)
        t.setdefault("sources", [])
        t.setdefault("departments", [])
        t.setdefault("description", "")
    data.setdefault("source", "local:trends.json")
    data.setdefault("references", [])
    return data


def by_id(data, trend_id):
    for t in data["trends"]:
        if t["id"] == trend_id:
            return t
    return None


def source_label(trend, data):
    """Textul sursei afișat în dashboard și salvat pe capcană (ex. 'Verizon DBIR; ENISA · local:trends.json')."""
    names = "; ".join(trend.get("sources") or []) or "necunoscută"
    return f"{names} · {data.get('source', 'local:trends.json')}"
