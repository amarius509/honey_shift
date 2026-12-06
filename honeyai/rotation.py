"""Rotire și învățare: ce capcane se retrag, ce tipuri se creează.

Reguli (deterministe, explicabile - fără AI aici):
  * se înlocuiește ~30% din capcanele HoneyAI active (minim 1);
  * se retrag DOAR capcane niciodată atinse (cele atinse au dovedit că atrag atacatori), cele mai vechi întâi;
  * tipul noilor capcane se alege după greutatea trendului x (1 + atingeri istorice ale tipului);
    tipurile cu capcane existente dar niciodată atinse primesc greutate redusă (x0,5);
  * după fiecare alegere greutatea tipului scade (x0,6), ca să nu fie toate capcanele de același tip.
"""
import math
import random
from datetime import datetime, timezone


def _parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def trend_weights(trends, touch_stats, active_docs):
    stats = (touch_stats or {}).get("trends", {})
    have = {}
    for d in active_docs:
        have[d["trend_id"]] = have.get(d["trend_id"], 0) + 1
    weights, why = {}, {}
    for t in trends:
        touches = int(stats.get(t["id"], {}).get("touches", 0))
        w = float(t.get("weight", 1)) * (1 + touches)
        note = f"greutate {t.get('weight', 1)} x (1 + {touches} atingeri)"
        if have.get(t["id"], 0) > 0 and touches == 0:
            w *= 0.5
            note += " x0,5 (există capcane de acest tip, niciodată atinse)"
        weights[t["id"]] = w
        why[t["id"]] = note
    return weights, why


def pick_trends(count, weights, rng):
    w = dict(weights)
    picked = []
    for _ in range(count):
        ids = list(w)
        chosen = rng.choices(ids, weights=[max(w[i], 0.01) for i in ids], k=1)[0]
        picked.append(chosen)
        w[chosen] *= 0.6
    return picked


def plan_rotation(active_docs, touch_stats, trends, *, max_traps, fraction, rng=None, now=None, min_age_days=0):
    """active_docs: capcanele HoneyAI active (dict cu document_id, trend_id, created_at).
    Întoarce {"retire": [{"document_id", "reason"}], "create": [{"trend_id", "reason"}]}."""
    rng = rng or random.Random()
    now = now or datetime.now(timezone.utc)
    doc_touch = (touch_stats or {}).get("documents", {})
    n = len(active_docs)

    retire = []
    if n > 0 and fraction > 0:
        want = max(1, math.floor(fraction * n + 0.5))
        untouched = []
        for d in active_docs:
            if int(doc_touch.get(d["document_id"], {}).get("touches", 0)) > 0:
                continue
            age = (now - _parse(d["created_at"])).days
            if age >= min_age_days:
                untouched.append((age, d))
        untouched.sort(key=lambda x: -x[0])  # cele mai vechi întâi
        for age, d in untouched[:want]:
            retire.append({"document_id": d["document_id"],
                           "reason": f"niciodată atinsă, activă de {age} zile (rotire ~{int(fraction * 100)}%)"})

    need = max(0, max_traps - n) + len(retire)
    weights, why = trend_weights(trends, touch_stats, active_docs)
    create = [{"trend_id": tid, "reason": why[tid]} for tid in pick_trends(need, weights, rng)]
    return {"retire": retire, "create": create}
