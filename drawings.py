"""Disegni salvati per ticker e preferenze degli indicatori, nello storage dell'utente.

- drawings/<TICKER>.json : trendline, canali, linee… di quel titolo. Vengono ricaricati in
  ogni grafico del titolo (scanner, watchlist, grafico singolo). I prezzi invece arrivano sempre
  dal database aggiornato: i disegni sono agganciati alle date, quindi le nuove sedute si
  aggiungono senza spostarli.
- chart_prefs.json : indicatori attivi e relativi periodi, validi per tutti i grafici.
"""
from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .storage import Store

ROME = ZoneInfo("Europe/Rome")
PREFS_PATH = "chart_prefs.json"

DEFAULT_PREFS = {
    "rsi": {"on": True, "period": 14},
    "sma": [{"on": False, "period": 20}, {"on": False, "period": 50}, {"on": False, "period": 200}],
    "ema": {"on": False, "period": 21},
    "boll": {"on": False, "period": 20, "mult": 2},
    "macd": {"on": False, "fast": 12, "slow": 26, "signal": 9},
    "vol": {"on": True},
}


def _path(symbol: str) -> str:
    return "drawings/" + re.sub(r"[^A-Za-z0-9._-]", "_", symbol.upper()) + ".json"


def get(store: Store, symbol: str) -> dict | None:
    t = store.read_text(_path(symbol))
    if not t:
        return None
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return None


def save(store: Store, symbol: str, drawings: list, note: str = "", timeframe: str = "W") -> None:
    data = {"symbol": symbol.upper(), "drawings": drawings, "note": note, "timeframe": timeframe,
            "updated_at": datetime.now(ROME).isoformat(timespec="seconds")}
    store.write_text(_path(symbol), json.dumps(data, ensure_ascii=False), f"Disegni {symbol.upper()}")


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in out:
            continue
        if isinstance(out[k], dict) and isinstance(v, dict):
            out[k].update({kk: vv for kk, vv in v.items() if kk in out[k]})
        elif isinstance(out[k], list) and isinstance(v, list):
            for i, item in enumerate(v[: len(out[k])]):
                if isinstance(item, dict):
                    out[k][i].update({kk: vv for kk, vv in item.items() if kk in out[k][i]})
    return out


def load_prefs(store: Store) -> dict:
    try:
        return _merge(DEFAULT_PREFS, json.loads(store.read_text(PREFS_PATH) or "{}"))
    except json.JSONDecodeError:
        return copy.deepcopy(DEFAULT_PREFS)


def save_prefs(store: Store, prefs: dict) -> dict:
    clean = _merge(DEFAULT_PREFS, prefs)
    store.write_text(PREFS_PATH, json.dumps(clean), "Preferenze indicatori")
    return clean
