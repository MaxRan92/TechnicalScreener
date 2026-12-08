"""Sessioni di training: un setup per sessione, conto da $10.000 con interesse composto, classifica.

Salvate per utente in training/sessions.json:
    {"id", "name", "note", "setup", "filters", "years", "status": "active"|"ended", "legacy",
     "start_balance", "started_at", "ended_at", "trades": [ ... ]}
Ogni trade ha i campi del simulatore (lato, ingresso, uscita, R, %, giorni, motivo, MFE/MAE…) più
size_pct, notional, pnl_usd, balance_after e i dati del caso (ticker, date vere).
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

PATH = "training/sessions.json"
OLD_JOURNAL = "training/journal.json"
START_BALANCE = 10_000.0
ROME = ZoneInfo("Europe/Rome")


def _now() -> str:
    return datetime.now(ROME).isoformat(timespec="seconds")


def load(store) -> list[dict]:
    try:
        raw = store.read_text(PATH)
    except Exception:
        raw = None
    if raw:
        try:
            return json.loads(raw)
        except Exception:
            return []
    items = _from_old_journal(store)         # prima volta: i trade del vecchio diario diventano sessioni
    if items:
        save(store, items, "Training: diario convertito in sessioni")
    return items


def save(store, items: list[dict], message: str = "Training: sessioni") -> None:
    store.write_text(PATH, json.dumps(items, default=str), message)


def active(items: list[dict]) -> dict | None:
    return next((s for s in items if s.get("status") == "active"), None)


def get(items: list[dict], sid: str) -> dict | None:
    return next((s for s in items if s["id"] == sid), None)


def start(items: list[dict], setup: str, filters: dict, years: tuple, name: str = "") -> dict:
    s = {"id": uuid.uuid4().hex[:10], "name": name or "", "note": "", "setup": setup, "filters": filters,
         "years": list(years), "status": "active", "start_balance": START_BALANCE, "started_at": _now(),
         "ended_at": None, "trades": []}
    items.append(s)
    return s


def end(s: dict, name: str, note: str) -> None:
    s["status"] = "ended"
    s["ended_at"] = _now()
    s["name"] = name.strip() or default_name(s)
    s["note"] = note.strip()


def resume(s: dict) -> None:
    """Riapre una sessione conclusa: si riparte dal suo saldo, nome e note restano."""
    s["status"] = "active"
    s["resumed_at"] = _now()
    s["ended_at"] = None


def default_name(s: dict) -> str:
    return f"{s['setup']} · {str(s.get('started_at', ''))[:10]}"


def balance(s: dict) -> float:
    return float(s["trades"][-1]["balance_after"]) if s["trades"] else float(s.get("start_balance", START_BALANCE))


def add_trades(s: dict, ep: dict, trades: list[dict]) -> int:
    """Aggiunge i trade chiusi non ancora registrati (il grafico manda ogni volta l'elenco completo)."""
    have = {t["id"] for t in s["trades"]}
    n = 0
    for tr in trades:
        if tr.get("id") in have:
            continue
        d = ep["dates"]
        rec = {**tr, "symbol": ep["symbol"], "name": ep.get("name", ""), "episode": ep["id"],
               "case_date": d[ep["start"]],
               "entry_date": d[min(len(d) - 1, ep["start"] + int(tr["entry_bar"]))],
               "exit_date": d[min(len(d) - 1, ep["start"] + int(tr["exit_bar"]))],
               "scale": ep.get("scale"), "logged_at": _now()}
        if rec.get("pnl_usd") is None:      # sicurezza: ricalcolo dal saldo e dalla dimensione
            bal = balance(s)
            size = float(rec.get("size_pct") or 100) / 100
            rec["notional"] = round(bal * size, 2)
            rec["pnl_usd"] = round(bal * size * float(rec["pct"]) / 100, 2)
            rec["balance_after"] = round(bal + rec["pnl_usd"], 2)
        s["trades"].append(rec)
        n += 1
    return n


# --------------------------------------------------------------------------- statistiche
def equity(s: dict) -> list[float]:
    return [float(s.get("start_balance", START_BALANCE))] + [float(t["balance_after"]) for t in s["trades"]]


def max_drawdown(curve: list[float]) -> float:
    if len(curve) < 2:
        return 0.0
    c = np.asarray(curve, float)
    peak = np.maximum.accumulate(c)
    return float(((c - peak) / peak).min())


def stats(s: dict) -> dict:
    tr = s["trades"]
    sb = float(s.get("start_balance", START_BALANCE))
    bal = balance(s)
    out = {"n": len(tr), "balance": bal, "return": bal / sb - 1, "max_dd": max_drawdown(equity(s))}
    if tr:
        pnl = np.array([float(t["pnl_usd"]) for t in tr])
        r = np.array([float(t["r"]) for t in tr])
        gains, losses = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
        out.update({"win_rate": float((pnl > 0).mean()), "avg_r": float(r.mean()), "total_r": float(r.sum()),
                    "avg_win": float(pnl[pnl > 0].mean()) if (pnl > 0).any() else 0.0,
                    "avg_loss": float(pnl[pnl < 0].mean()) if (pnl < 0).any() else 0.0,
                    "profit_factor": float(gains / losses) if losses > 0 else (float("inf") if gains > 0 else 0.0),
                    "best": float(pnl.max()), "worst": float(pnl.min()),
                    "avg_days": float(np.mean([t.get("days", 0) for t in tr])),
                    "avg_size": float(np.mean([t.get("size_pct", 100) for t in tr]))})
    else:
        out.update({"win_rate": 0.0, "avg_r": 0.0, "total_r": 0.0, "avg_win": 0.0, "avg_loss": 0.0,
                    "profit_factor": 0.0, "best": 0.0, "worst": 0.0, "avg_days": 0.0, "avg_size": 0.0})
    return out


def setup_stats(items: list[dict], setup: str | None) -> dict:
    """Statistiche su tutte le sessioni (concluse) di un setup, o di tutti se setup è None."""
    ss = [s for s in items if s.get("status") == "ended" and (setup is None or s["setup"] == setup)]
    trades = [t for s in ss for t in s["trades"]]
    if not ss:
        return {"sessions": 0}
    rets = [stats(s)["return"] for s in ss]
    pnl = np.array([float(t["pnl_usd"]) for t in trades]) if trades else np.array([])
    r = np.array([float(t["r"]) for t in trades]) if trades else np.array([])
    gains, losses = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    return {"sessions": len(ss), "avg_return": float(np.mean(rets)), "best_return": float(np.max(rets)),
            "worst_return": float(np.min(rets)), "positive": float(np.mean([x > 0 for x in rets])),
            "trades": len(trades), "win_rate": float((pnl > 0).mean()) if len(pnl) else 0.0,
            "avg_r": float(r.mean()) if len(r) else 0.0,
            "avg_trade_pct": float(np.mean([float(t["pct"]) for t in trades])) if trades else 0.0,
            "profit_factor": float(gains / losses) if losses > 0 else (float("inf") if gains > 0 else 0.0),
            "avg_days": float(np.mean([t.get("days", 0) for t in trades])) if trades else 0.0}


def best_trades(items: list[dict], setup: str | None, n: int = 10) -> list[dict]:
    rows = []
    for s in items:
        if setup is not None and s["setup"] != setup:
            continue
        for t in s["trades"]:
            rows.append({**t, "session_id": s["id"], "session": s.get("name") or default_name(s), "setup": s["setup"]})
    rows.sort(key=lambda t: float(t["pct"]), reverse=True)
    return rows[:n]


# --------------------------------------------------------------------------- vecchio diario (prima delle sessioni)
def _from_old_journal(store) -> list[dict]:
    """I trade del vecchio diario diventano una sessione conclusa per setup (dimensione 100%)."""
    try:
        old = json.loads(store.read_text(OLD_JOURNAL) or "[]")
    except Exception:
        return []
    if not old:
        return []
    by_setup: dict[str, list] = {}
    for t in old:
        by_setup.setdefault(t.get("setup") or "Any chart", []).append(t)
    items = []
    for setup, trades in by_setup.items():
        s = {"id": uuid.uuid4().hex[:10], "name": "Before sessions", "note": "Trades made before sessions existed (size 100%).",
             "setup": setup, "filters": {}, "years": [], "status": "ended", "legacy": True,
             "start_balance": START_BALANCE, "started_at": trades[0].get("logged_at", _now()),
             "ended_at": trades[-1].get("logged_at", _now()), "trades": []}
        bal = START_BALANCE
        for t in trades:
            pnl = round(bal * float(t.get("pct", 0)) / 100, 2)
            rec = {**t, "size_pct": 100, "notional": round(bal, 2), "pnl_usd": pnl, "balance_after": round(bal + pnl, 2),
                   "episode": str(t.get("id", "")).rsplit("-", 1)[0]}
            bal += pnl
            s["trades"].append(rec)
        items.append(s)
    return items
