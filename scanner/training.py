"""Scheda Training: sceglie grafici storici a caso (casi in cui un setup si è acceso, oppure un grafico
qualsiasi con pochi filtri) e li prepara per il simulatore: prezzi riscalati e date nascoste."""
from __future__ import annotations

import time
import uuid

import numpy as np
import pandas as pd

from . import indicators as ind
from . import setups as _setups
from .scan import evaluate, needs_rs

BEFORE = 500          # sedute mostrate prima del caso (circa 2 anni)
MIN_BEFORE = 260      # storico minimo prima del caso
AFTER = 500           # sedute disponibili dopo il caso per "Next day" (circa 2 anni)
MIN_AFTER = 60
FAKE_T0 = 946_684_800_000      # 2000-01-01 in ms: le candele hanno date finte, una al giorno
DAY_MS = 86_400_000
LEVEL_KEYS = {"resistance": "resistance", "support": "support", "channel_upper": "channel", "channel_lower": "channel"}

# Condizioni veloci prima di quelle pesanti (stesso risultato: devono essere vere tutte)
_HEAVY = {"lateral_base": 3, "weekly_channel": 2, "flag": 1}


def _ordered(setup: dict) -> dict:
    s = dict(setup)
    s["conditions"] = sorted(setup.get("conditions", []), key=lambda c: _HEAVY.get(c["type"], 0))
    return s


def week_ends(daily: pd.DataFrame) -> tuple[np.ndarray, pd.DataFrame]:
    """Posizione dell'ultima seduta di ogni settimana e settimanale completo (riga k = settimana k)."""
    per = daily.index.to_period("W-FRI")
    last = np.r_[per[1:] != per[:-1], True]
    return np.flatnonzero(last), ind.to_weekly(daily)


def find_cases(symbol: str, daily: pd.DataFrame, setup: dict, *, years: tuple[int, int] | None = None,
               rs: pd.DataFrame | None = None, budget: float = 30.0) -> list[dict]:
    """Settimane in cui il setup si accende (vero ora, falso la settimana prima), valutando il titolo
    alla fine di ogni settimana solo con i dati disponibili fino a quel giorno."""
    if needs_rs(setup):
        if rs is None or symbol not in rs.columns:
            return []
        _setups.RS_RANKS = rs
    setup = _ordered(setup)
    ends, weekly = week_ends(daily)
    if len(weekly) != len(ends):            # non dovrebbe succedere: settimane senza sedute
        return []
    n, out, prev, t0 = len(daily), [], False, time.time()
    min_hist = max(MIN_BEFORE, int(setup.get("filters", {}).get("min_history_days", 300)))
    with ind.reuse_base_choice():
        for k, pos in enumerate(ends):
            if pos < min_hist or pos > n - 1 - MIN_AFTER:
                prev = False
                continue
            day = daily.index[pos]
            if years and not (years[0] <= day.year <= years[1]):
                prev = False
                continue
            try:
                row = evaluate(symbol, daily.iloc[:pos + 1], setup, None, weekly=weekly.iloc[:k + 1])
            except Exception:
                row = None
            ok = row is not None
            if ok and not prev:
                out.append({"symbol": symbol, "pos": int(pos), "date": day, "metrics": row})
            prev = ok
            if time.time() - t0 > budget:
                break
    return out


def light_positions(daily: pd.DataFrame, f: dict) -> np.ndarray:
    """Sedute utilizzabili per un grafico qualsiasi: prezzo e controvalore medio minimi, storico prima e dopo."""
    c = daily["Close"].to_numpy()
    dv = (daily["Close"] * daily["Volume"]).rolling(20).mean().to_numpy()
    ok = (c >= f.get("min_price", 0)) & (np.nan_to_num(dv) >= f.get("min_dollar_volume", 0))
    idx = np.arange(len(c))
    ok &= (idx >= MIN_BEFORE) & (idx <= len(c) - 1 - MIN_AFTER)
    yrs = f.get("years")
    if yrs:
        y = daily.index.year.to_numpy()
        ok &= (y >= yrs[0]) & (y <= yrs[1])
    return np.flatnonzero(ok)


def _candidates(archive, rng: np.random.Generator) -> list[str]:
    """Titoli in ordine casuale, ma prima quelli dei gruppi già in memoria (online ogni gruppo nuovo è un
    file da scaricare): ogni tanto si cambia gruppo, così i grafici restano vari."""
    idx = archive.index()
    idx = idx[idx["n"] >= MIN_BEFORE + MIN_AFTER + 20]
    syms = idx["symbol"].tolist()
    rng.shuffle(syms)
    loaded = set(getattr(archive, "_shards", {}))
    if loaded and rng.random() < 0.75:
        shard = dict(zip(idx["symbol"], idx["shard"]))
        syms = [x for x in syms if shard[x] in loaded] + [x for x in syms if shard[x] not in loaded]
    return syms


def pick_light(archive, f: dict, rng: np.random.Generator, avoid: str | None = None, tries: int = 40):
    for sym in _candidates(archive, rng)[:tries]:
        if sym == avoid:
            continue
        df = archive.load(sym)
        if df is None:
            continue
        pos = light_positions(df, f)
        if len(pos):
            return episode(archive, sym, df, int(rng.choice(pos)), None, "")
    return None


def pick_setup(archive, setup: dict, rng: np.random.Generator, pool: list, seen: set, *,
               years=None, budget: float = 25.0, avoid: str | None = None):
    """Un caso a caso del setup. `pool` raccoglie i casi già trovati (stesso setup) e `seen` i titoli già
    esaminati: le ricerche successive partono da lì e diventano più veloci."""
    t0 = time.time()
    rs = archive.rs() if needs_rs(setup) else None
    usable = [c for c in pool if c["symbol"] != avoid]
    if len(usable) >= 6 and rng.random() < 0.6:        # spesso: un caso già trovato (istantaneo)
        c = usable[int(rng.integers(len(usable)))]
        pool.remove(c)
        return episode(archive, c["symbol"], archive.load(c["symbol"]), c["pos"], c["metrics"], setup.get("name", ""))
    found = None
    for sym in _candidates(archive, rng):
        if sym in seen or sym == avoid:
            continue
        if time.time() - t0 > budget:
            break
        seen.add(sym)
        df = archive.load(sym)
        if df is None:
            continue
        cases = find_cases(sym, df, setup, years=years, rs=rs, budget=max(3.0, budget - (time.time() - t0)))
        if cases:
            pool.extend(cases)
            found = cases
            break
    if not found:
        usable = [c for c in pool if c["symbol"] != avoid] or pool
        if not usable:
            return None
        found = usable
    c = found[int(rng.integers(len(found)))]
    if c in pool:
        pool.remove(c)
    return episode(archive, c["symbol"], archive.load(c["symbol"]), c["pos"], c["metrics"], setup.get("name", ""))


def episode(archive, symbol: str, daily: pd.DataFrame, pos: int, metrics: dict | None, setup_name: str) -> dict:
    """Prepara il caso per il simulatore: prezzi riscalati (chiusura del giorno del caso = 100),
    volumi relativi, date sostituite da date finte consecutive."""
    a = max(0, pos - BEFORE)
    b = min(len(daily), pos + 1 + AFTER)
    w = daily.iloc[a:b]
    k = 100.0 / float(daily["Close"].iloc[pos])
    pre_vol = w["Volume"].iloc[: pos - a + 1]
    vk = 1_000_000.0 / max(float(pre_vol[pre_vol > 0].mean() if (pre_vol > 0).any() else 1.0), 1e-9)
    o, h, l, c, v = (w[x].to_numpy() for x in ("Open", "High", "Low", "Close", "Volume"))
    candles = [[FAKE_T0 + j * DAY_MS, round(o[j] * k, 4), round(h[j] * k, 4), round(l[j] * k, 4),
                round(c[j] * k, 4), round(float(v[j]) * vk)] for j in range(len(w))]
    levels = []
    for key, kind in LEVEL_KEYS.items():
        val = (metrics or {}).get(key)
        if val is not None and pd.notna(val):
            levels.append({"kind": kind, "name": key, "value": round(float(val) * k, 4)})
    meta = {}
    try:
        idx = archive.index()
        r = idx[idx["symbol"] == symbol].iloc[0]
        meta = {"name": str(r.get("name") or ""), "sector": str(r.get("sector") or "")}
    except Exception:
        pass
    return {
        "id": uuid.uuid4().hex[:12], "symbol": symbol, "name": meta.get("name", ""), "sector": meta.get("sector", ""),
        "setup": setup_name, "start": pos - a, "candles": candles, "levels": levels, "scale": k,
        "dates": [d.strftime("%Y-%m-%d") for d in w.index],
        "signal_date": daily.index[pos].strftime("%Y-%m-%d"),
    }


# --------------------------------------------------------------------------- statistiche del diario
def stats(trades: list[dict]) -> dict:
    if not trades:
        return {"n": 0}
    r = np.array([float(t.get("r", 0)) for t in trades])
    wins, losses = r[r > 0], r[r <= 0]
    return {"n": len(r), "win_rate": float((r > 0).mean()), "avg_r": float(r.mean()), "total_r": float(r.sum()),
            "avg_win": float(wins.mean()) if len(wins) else 0.0, "avg_loss": float(losses.mean()) if len(losses) else 0.0,
            "best": float(r.max()), "worst": float(r.min()),
            "avg_days": float(np.mean([t.get("days", 0) for t in trades]))}
