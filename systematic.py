"""Scheda Systematic: backtest di un trading system costruito su un setup.

1. Segnali storici. Il setup viene valutato su tutto l'archivio (dal 1999) come se lo scanner girasse ogni
   sera (o a fine settimana per i setup settimanali): il segnale è la seduta in cui il setup si accende.
   Per non metterci ore, un prefiltro vettoriale scarta in blocco le sedute in cui il setup non può essere
   vero; la valutazione esatta (la stessa dello scanner) gira solo sulle candidate.
   La scansione è lunga: gira in un processo separato (l'app resta usabile), un gruppo di titoli alla volta
   in ordine casuale, quindi i risultati parziali sono già un campione casuale. Per ogni segnale salva il
   percorso dei prezzi (20 sedute prima, 260 dopo), più alcuni ingressi a caso come termine di paragone.
2. Simulazione. Regole di ingresso e uscita applicate a tutti i segnali insieme (numpy): istantanea.
3. Statistiche: distribuzione dei rendimenti, KPI, curva del capitale di un portafoglio, anni, ottimizzatore.

Avvio del processo:  python -m scanner.systematic <cartella del lavoro>
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import threading
import time
import warnings
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

from . import indicators as ind
from . import setups as _setups
from .history import BENCHMARKS as BENCH
from .scan import evaluate, needs_rs, needs_weekly

VERSION = 1
PRE, POST = 20, 260                 # sedute salvate prima e dopo il segnale
T = PRE + 1 + POST
CTRL_PER_TICKER = 3                 # ingressi a caso per titolo (termine di paragone)
MAX_SIGNALS = 120_000               # oltre: il setup è troppo largo per essere un segnale
REASONS = ["SL", "TP", "Trail", "Time", "Horizon", "Open", "NoEntry", "Skip", "Wide"]   # Wide: stop troppo lontano, trade saltato
CLOSED = (0, 1, 2, 3, 4)            # trade chiusi (Open = ancora aperto all'ultimo dato)
EPS = 1e-9


# =========================================================================== #
# Identità del setup
# =========================================================================== #
def eval_freq(setup: dict) -> str:
    """Ogni seduta ("D") o a fine settimana ("W", setup su grafico settimanale: base, canale, timeframe W)."""
    return "W" if needs_weekly(setup) else "D"


def setup_key(setup: dict) -> str:
    """Stessa definizione (condizioni e filtri) = stessi segnali, qualunque sia il nome."""
    core = {"conditions": setup.get("conditions", []), "filters": setup.get("filters", {}),
            "freq": eval_freq(setup), "v": VERSION}
    return hashlib.sha1(json.dumps(core, sort_keys=True, default=str).encode()).hexdigest()[:14]


# =========================================================================== #
# Prefiltro vettoriale: per ogni condizione una maschera sulle barre del suo grafico.
# exact=True: stessa regola della condizione; False: condizione necessaria (mai scarta un caso vero).
# =========================================================================== #
def _ma(close: pd.Series, n: int, ema: bool) -> pd.Series:
    return close.ewm(span=n, adjust=False).mean() if ema else close.rolling(n).mean()


def _arr(x) -> np.ndarray:
    return np.asarray(x, dtype=float)


def _ge(a, b) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.nan_to_num(_arr(a), nan=-np.inf) >= _arr(b) - EPS * np.maximum(1.0, np.abs(_arr(b)))


def _le(a, b) -> np.ndarray:
    with np.errstate(invalid="ignore"):
        return np.nan_to_num(_arr(a), nan=np.inf) <= _arr(b) + EPS * np.maximum(1.0, np.abs(_arr(b)))


def _rolling_any(m: np.ndarray, k: int) -> np.ndarray:
    return pd.Series(m.astype(float)).rolling(max(1, k), min_periods=1).max().to_numpy() > 0


def _bars(df: pd.DataFrame) -> np.ndarray:
    return np.arange(1, len(df) + 1)          # lunghezza della serie se finisse a quella barra


def _filters_mask(daily: pd.DataFrame, f: dict) -> np.ndarray:
    c, v = daily["Close"], daily["Volume"]
    nd = int(f.get("volume_days", 20))
    m = _bars(daily) >= f.get("min_history_days", 300)
    m &= _ge(c, f.get("min_price", 0))
    if f.get("min_avg_volume", 0):
        m &= _ge(v.rolling(nd, min_periods=1).mean(), f["min_avg_volume"])
    if f.get("min_avg_dollar_volume", 0):
        m &= _ge((c * v).rolling(nd, min_periods=1).mean(), f["min_avg_dollar_volume"])
    return m


def _divergence_mask(df: pd.DataFrame, p: dict) -> np.ndarray:
    """Barre in cui può esserci una divergenza: un secondo minimo (massimo) recente, mai superato dopo,
    con un primo minimo alla distanza giusta, più alto del 5%, con RSI nella zona e in salita."""
    k, n_rsi = int(p.get("pivot_bars", 3)), int(p.get("rsi_length", 14))
    max_gap, min_gap = int(p.get("max_gap", 80)), int(p.get("min_gap", 15))
    within = max(int(p.get("within_bars", 10)), k)
    need = max_gap + within + k + 1
    bull = p.get("kind", "bullish") == "bullish"
    x = (df["Low"] if bull else df["High"]).to_numpy(dtype=float)
    n = len(x)
    out = np.zeros(n, bool)
    if n < 2 * k + 2:
        return out
    rsi = _setups._rsi(df["Close"], n_rsi).to_numpy()
    from numpy.lib.stride_tricks import sliding_window_view
    win = sliding_window_view(x, 2 * k + 1)
    ext = win.min(axis=1) if bull else win.max(axis=1)
    piv = np.flatnonzero(x[k:n - k] == ext) + k
    if not len(piv):
        return out
    zone = p.get("rsi_zone", 40.0 if bull else 60.0)
    diff, slope_min = p.get("min_rsi_diff", 5.0), p.get("min_rsi_slope", 1.0)
    dmin = p.get("min_price_diff", 0.05)
    close, hi_, lo_ = df["Close"].to_numpy(), df["High"].to_numpy(), df["Low"].to_numpy()
    for i2 in piv:
        lo = np.searchsorted(piv, i2 - max_gap)
        hi = np.searchsorted(piv, i2 - min_gap, side="right")
        i1s = piv[lo:hi]
        if not len(i1s):
            continue
        r1, r2 = rsi[i1s], rsi[i2]
        with np.errstate(invalid="ignore"):
            if bull:
                okp = (x[i2] <= x[i1s] * (1 - dmin) + 1e-12) & (x[i2] < x[i1s]) & (r1 <= zone + 0.5)
                rise = r2 - r1
            else:
                okp = (x[i2] >= x[i1s] * (1 + dmin) - 1e-12) & (x[i2] > x[i1s]) & (r1 >= zone - 0.5)
                rise = r1 - r2
            ok = okp & (rise >= diff - 0.5) & (rise / (i2 - i1s) * 10 >= slope_min - 0.05)
        if not ok.any():
            continue
        a, b = i2 + k, min(n - 1, i2 + within)
        if a > b:
            continue
        seg = x[i2 + 1:b + 1]
        broken = np.flatnonzero(seg < x[i2]) if bull else np.flatnonzero(seg > x[i2])
        if len(broken):
            b = min(b, i2 + broken[0])          # dalla barra che va oltre il secondo punto: non vale più
        js = np.arange(a, b + 1)
        js = js[js < (i2 + 1 + broken[0] if len(broken) else n)]
        if p.get("confirm", False):
            js = js[(close[js] > hi_[i2]) if bull else (close[js] < lo_[i2])]
        out[js] = True
    out &= _bars(df) >= need + n_rsi * 3
    return out


def _base_mask(weekly: pd.DataFrame, p: dict) -> np.ndarray:
    """Base laterale: le ultime min_weeks settimane fanno parte di ogni base possibile, e al massimo
    max_violations di esse superano la resistenza oltre la tolleranza. Quindi la resistenza è almeno
    il (max_violations+1)-esimo massimo più alto di quelle settimane, e il prezzo (al massimo X% sotto
    la resistenza) deve stare sopra quella soglia."""
    excl, min_w = int(p.get("exclude_recent_weeks", 1)), int(p.get("min_weeks", 52))
    mv, tol = int(p.get("max_violations", 3)), p.get("tolerance_pct", 0.03)
    mb = p.get("max_below_res_pct", 0.03)
    h, c = weekly["High"].to_numpy(dtype=float), weekly["Close"].to_numpy(dtype=float)
    n = len(h)
    out = np.zeros(n, bool)
    if n < min_w + excl or mv + 1 > min_w:
        return out
    from numpy.lib.stride_tricks import sliding_window_view
    w = sliding_window_view(h, min_w)                        # finestra j = settimane [j, j+min_w)
    kth = -np.partition(-w, mv, axis=1)[:, mv]               # (mv+1)-esimo valore più alto
    k_idx = np.arange(n)
    j = k_idx + 1 - excl - min_w                             # finestra che finisce prima delle escluse
    ok = j >= 0
    thr = np.full(n, np.inf)
    thr[ok] = kth[j[ok]] * (1 - mb) / (1 + tol) * (1 - 1e-9)
    out = c >= thr
    return out


def cond_mask(ctype: str, p: dict, daily: pd.DataFrame, weekly: pd.DataFrame | None, symbol: str,
              rs: pd.DataFrame | None) -> tuple[np.ndarray, bool, str]:
    """(maschera, esatta, grafico "D"/"W") per una condizione non negata."""
    tf = p.get("timeframe", "D") if ctype in TF_TYPES else ("W" if ctype in ("lateral_base", "weekly_channel") else "D")
    df = weekly if tf == "W" else daily
    if df is None:
        return np.ones(len(daily), bool), False, "D"
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    nb = _bars(df)
    if ctype == "near_52w_high":
        x = c if p.get("use_close", False) else h
        hi = x.rolling(252, min_periods=1).max()
        return _le((hi - c) / hi, p.get("max_distance_pct", 0.03)), True, tf
    if ctype == "above_sma":
        n = int(p.get("length", 200))
        return c.to_numpy() > c.rolling(n, min_periods=1).mean().to_numpy() * (1 - 1e-12), True, tf
    if ctype == "volume_surge":
        avg = v.shift(1).rolling(50, min_periods=1).mean().to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            ratio = np.where(avg > 0, v.to_numpy() / avg, 0.0)
        return _ge(ratio, p.get("multiple", 2.0)), True, tf
    if ctype == "moving_average":
        n, k = int(p.get("length", 50)), int(p.get("slope_bars", 0))
        ma = _ma(c, n, p.get("ema", False)).to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            dist = c.to_numpy() / ma - 1
        pos = p.get("position", "above")
        m = (dist > -1e-12) if pos == "above" else (dist < 1e-12) if pos == "below" else _le(np.abs(dist), p.get("near_pct", 0.03))
        if k > 0:
            with np.errstate(invalid="ignore", divide="ignore"):
                slope = ma / np.r_[np.full(k, np.nan), ma[:-k]] - 1
            m &= _ge(slope, p.get("min_slope_pct", 0.0))
        m &= nb >= n + k + 1
        return np.nan_to_num(m, nan=False).astype(bool), True, tf
    if ctype == "ma_cross":
        f, sl = int(p.get("fast", 50)), int(p.get("slow", 200))
        ema = p.get("ema", False)
        diff = (_ma(c, f, ema) - _ma(c, sl, ema)).to_numpy()
        mode = p.get("mode", "above")
        valid = np.isfinite(diff)
        if mode == "above":
            m = valid & (diff > -1e-12)
        elif mode == "below":
            m = valid & (diff < 1e-12)
        else:
            want = 1.0 if mode == "cross_up" else 0.0
            sgn = np.where(valid, (diff > 0).astype(float), want)
            other = _rolling_any(sgn != want, int(p.get("within_bars", 10)) + 1)
            m = valid & (sgn == want) & other
        return m & (nb >= max(f, sl) + 2), mode in ("above", "below"), tf
    if ctype == "performance":
        n = int(p.get("bars", 63))
        r = (c / c.shift(n) - 1).to_numpy()
        return _ge(r, p.get("min_return", -1.0)) & _le(r, p.get("max_return", 50.0)) & (nb > n), True, tf
    if ctype == "relative_strength":
        if rs is None or symbol not in rs.columns:
            return np.zeros(len(df), bool), True, tf
        ridx = rs.index.values.astype("datetime64[ns]")
        days = df.index.values.astype("datetime64[ns]")
        pos = np.searchsorted(ridx, days)
        okp = pos < len(ridx)
        vals = np.full(len(days), np.nan)
        col = rs[symbol].to_numpy(dtype=float)
        gap = np.full(len(days), np.inf)
        gap[okp] = (ridx[pos[okp]] - days[okp]) / np.timedelta64(1, "D")
        vals[okp] = col[pos[okp]]
        ok = okp & (gap <= 6) & np.isfinite(vals)
        vi = np.where(ok, np.floor(np.nan_to_num(vals)), np.nan)        # int(v) come nella condizione
        return ok & _ge(vi, p.get("min_rating", 80)) & _le(vi, p.get("max_rating", 99)), True, tf
    if ctype == "rsi":
        n = int(p.get("length", 14))
        r = _setups._rsi(c, n).to_numpy()
        r = np.where(np.isnan(r), 100.0, r)
        return _ge(r, p.get("min_value", 0)) & _le(r, p.get("max_value", 100)) & (nb >= n * 3), True, tf
    if ctype == "volatility_contraction":
        a_s, a_l = int(p.get("atr_short", 10)), int(p.get("atr_long", 50))
        prev = c.shift(1)
        tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
        m = nb >= max(a_s, a_l) + 2
        if p.get("max_atr_ratio", 0.75) > 0:
            ratio = tr.rolling(a_s, min_periods=1).mean() / np.maximum(tr.rolling(a_l, min_periods=1).mean(), 1e-12)
            m &= _le(ratio, p.get("max_atr_ratio", 0.75))
        k = int(p.get("tight_bars", 10))
        if k > 0:
            rng = h.rolling(k, min_periods=1).max() / l.rolling(k, min_periods=1).min() - 1
            m &= _le(rng, p.get("max_range_pct", 0.10))
        return m, True, tf
    if ctype == "new_high_low":
        n, k = int(p.get("lookback", 252)), int(p.get("within_bars", 1))
        hi = p.get("kind", "high") == "high"
        x = c if p.get("use_close") else (h if hi else l)
        with np.errstate(invalid="ignore"):
            e = (x > x.shift(1).rolling(n).max()) if hi else (x < x.shift(1).rolling(n).min())
        return _rolling_any(e.to_numpy(), k) & (nb >= n + k), True, tf
    if ctype == "gap":
        k = int(p.get("within_bars", 5))
        up = p.get("direction", "up") == "up"
        g = (l / h.shift(1) - 1) if up else (h / l.shift(1) - 1)
        e = _ge(g, p.get("min_gap_pct", 0.03)) if up else _ge(-g, p.get("min_gap_pct", 0.03))
        mult = p.get("min_volume_multiple", 0)
        if mult > 0:
            avg = v.shift(1).rolling(50, min_periods=1).mean().to_numpy()
            with np.errstate(invalid="ignore", divide="ignore"):
                e &= (avg > 0) & _ge(v.to_numpy() / avg, mult)
        return _rolling_any(e, k) & (nb >= 60 + k), not p.get("must_hold", True), tf
    if ctype == "flag":
        pole, fmax = int(p.get("pole_bars", 20)), int(p.get("max_flag_bars", 15))
        peak = h.shift(1).rolling(fmax).max()
        lmin = l.shift(1).rolling(fmax + pole).min()
        m = _le(1 - c / peak, p.get("max_below_high", 0.05)) & _ge(peak / lmin - 1, p.get("min_pole_gain", 0.3))
        return m & (nb >= pole + fmax + 2), False, tf
    if ctype == "rsi_divergence":
        return _divergence_mask(df, p), False, tf
    if ctype == "lateral_base":
        return _base_mask(df, p), False, tf
    return np.ones(len(df), bool), False, tf        # weekly_channel e condizioni nuove: nessun prefiltro


TF_TYPES = {"moving_average", "ma_cross", "performance", "rsi", "new_high_low", "rsi_divergence"}


# =========================================================================== #
# Segnali di un titolo
# =========================================================================== #
def scan_ticker(symbol: str, daily: pd.DataFrame, setup: dict, rs: pd.DataFrame | None = None,
                rng: np.random.Generator | None = None, *, check: bool = True, meta: dict | None = None,
                since: int | None = None, force_check: bool = False, state: bool = False):
    """Posizioni (nelle sedute giornaliere) dei segnali e di alcuni ingressi a caso. check=False: solo il
    prefiltro (usato nei test). meta: dati del titolo per i filtri (capitalizzazione, come lo scanner);
    since: valuta solo dalla seduta `since` in poi (più una prima, per sapere se il setup era già acceso);
    force_check: conferma sempre con la valutazione completa; state=True restituisce anche griglia ed esiti."""
    freq = eval_freq(setup)
    n = len(daily)
    empty = (np.array([], int), np.array([], int)) + ((np.array([], int), np.array([], bool)) if state else ())
    if n < 30:
        return empty
    if freq == "W":
        from .training import week_ends
        ends, weekly = week_ends(daily)
        if len(ends) != len(weekly):
            return empty
        grid = ends
    else:
        weekly, grid = None, np.arange(n)
    f = setup.get("filters", {})
    filt = _filters_mask(daily, f)[grid]
    cand = filt.copy()
    exact = True
    for c in setup.get("conditions", []):
        try:
            m, ex, tf = cond_mask(c["type"], c.get("params", {}), daily, weekly, symbol, rs)
        except Exception:
            m, ex, tf = np.ones(n, bool), False, "D"
        mg = m[grid] if (freq == "W" and tf == "D") else m
        if c.get("negate"):
            if ex:
                cand &= ~mg
            else:
                exact = False
            continue
        cand &= mg
        exact = exact and ex
    if since is not None:                       # solo la finestra recente (più il punto prima)
        g0 = max(0, int(np.searchsorted(grid, since)) - 1)
        cand[:g0] = False
    if force_check:
        exact = False
    ok = cand.copy()
    if check and not exact and cand.any():
        if needs_rs(setup):
            _setups.RS_RANKS = rs
        with ind.reuse_base_choice():
            for g in np.flatnonzero(cand):
                pos = int(grid[g])
                try:
                    wk = weekly.iloc[:g + 1] if weekly is not None else None
                    ok[g] = evaluate(symbol, daily.iloc[:pos + 1], setup, meta, weekly=wk) is not None
                except Exception:
                    ok[g] = False
    prev = np.r_[False, ok[:-1]]
    sig = grid[ok & ~prev]
    if since is not None:
        sig = sig[sig >= since]
    ctrl = np.array([], int)
    if rng is not None:
        pool = grid[filt]
        if len(pool):
            ctrl = np.sort(rng.choice(pool, size=min(CTRL_PER_TICKER, len(pool)), replace=False))
    if state:
        return sig.astype(int), ctrl.astype(int), np.asarray(grid, int), ok
    return sig.astype(int), ctrl.astype(int)


def _end_reason(sym: str, df: pd.DataFrame, setup: dict, meta: dict | None, last_on: int, end: int) -> str:
    """Perché una divergenza si è spenta: "low" se il prezzo è andato oltre il secondo punto (nuovo minimo, o nuovo
    massimo per la ribassista), "age" se il secondo punto è diventato troppo vecchio. "" per gli altri setup."""
    div = next((c for c in setup.get("conditions", []) if c.get("type") == "rsi_divergence" and not c.get("negate")), None)
    if div is None:
        return ""
    try:
        res = evaluate(sym, df.iloc[:last_on + 1], setup, meta)
        ov = (res or {}).get("_overlay")
        if not isinstance(ov, ind.Divergence):
            return ""
        seg = df.loc[pd.Timestamp(ov.t2):].iloc[:max(1, end - int(df.index.searchsorted(pd.Timestamp(ov.t2))) + 1)]
        bull = ov.kind == "bullish"
        broke = (seg["Low"].min() < ov.p2) if bull else (seg["High"].max() > ov.p2)
        return "low" if broke else "age"
    except Exception:
        return ""


def recent_signals(prices: dict[str, pd.DataFrame], setup: dict, universe: pd.DataFrame | None = None,
                   weeks: int = 8, rs: pd.DataFrame | None = None) -> pd.DataFrame:
    """Tutti i segnali delle ultime `weeks` settimane sui prezzi dello scanner, anche quelli non più accesi.
    Stessa convenzione dello scanner: la data del segnale è il primo giorno in cui il setup si è acceso (per i
    setup settimanali con la settimana in corso). Per ogni segnale: stato (ancora attivo o finito, e quando),
    variazione dalla chiusura del segnale a oggi, massimo e minimo da allora."""
    meta_by = universe.set_index("symbol").to_dict("index") if universe is not None and len(universe) else {}
    if needs_rs(setup):
        _setups.RS_RANKS = rs
    freq = eval_freq(setup)
    rows = []
    for sym, df in prices.items():
        if df is None or len(df) < 60 or sym in BENCH:
            continue
        start = df.index[-1] - pd.Timedelta(weeks=int(weeks))
        since = int(np.searchsorted(df.index.values, np.datetime64(start)))
        meta = meta_by.get(sym)
        try:
            sig, _, grid, ok = scan_ticker(sym, df, setup, rs, None, meta=meta, since=since, force_check=True, state=True)
        except Exception:
            continue
        for p in sig:
            g = int(np.searchsorted(grid, p))
            first = int(p)
            if freq == "W":                     # come lo scanner: primo giorno acceso nella settimana in corso
                q = int(grid[g - 1]) if g > 0 else max(0, p - 5)
                with ind.reuse_base_choice():
                    for d_ in range(p - 1, q, -1):
                        try:
                            if evaluate(sym, df.iloc[:d_ + 1], setup, meta) is None:
                                break
                        except Exception:
                            break
                        first = d_
            off = np.flatnonzero(~ok[g + 1:])
            end = None if not len(off) else int(grid[g + 1 + off[0]])
            why = ""
            if end is not None:
                last_on = int(grid[g + off[0]])            # ultimo punto (della griglia) con il setup acceso
                if freq == "W":                            # come lo scanner: primo giorno spento
                    with ind.reuse_base_choice():
                        for d_ in range(last_on + 1, end):
                            try:
                                if evaluate(sym, df.iloc[:d_ + 1], setup, meta) is None:
                                    end = d_
                                    break
                            except Exception:
                                end = d_
                                break
                            last_on = d_
                why = _end_reason(sym, df, setup, meta, last_on, end)
            c0 = float(df["Close"].iloc[first])
            after = df.iloc[first + 1:]
            rows.append({
                "signal_date": str(df.index[first].date()), "symbol": sym, "name": (meta or {}).get("name", ""),
                "active": end is None, "ended": str(df.index[end].date()) if end is not None else "", "why": why,
                "close_signal": c0, "close_now": float(df["Close"].iloc[-1]),
                "since": float(df["Close"].iloc[-1] / c0 - 1),
                "best": float(after["High"].max() / c0 - 1) if len(after) else 0.0,
                "worst": float(after["Low"].min() / c0 - 1) if len(after) else 0.0,
                "market_cap": (meta or {}).get("market_cap"), "sector": (meta or {}).get("sector", ""),
                "_pos": first})
    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["signal_date", "symbol"], ascending=[False, True]).reset_index(drop=True)
    return out


def extract(daily: pd.DataFrame, positions: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Percorso dei prezzi attorno a ogni posizione: OHLC (M, T, 4) diviso per la chiusura del segnale,
    giorni (M, T) dal 1970 (-1 = seduta mancante) e chiusura del segnale."""
    positions = np.asarray(positions, int)
    if not len(positions):
        return np.zeros((0, T, 4), np.float32), np.zeros((0, T), np.int32), np.zeros(0)
    px = daily[["Open", "High", "Low", "Close"]].to_numpy(dtype=float)
    dd = daily.index.values.astype("datetime64[D]").astype(np.int64)
    idx = positions[:, None] + np.arange(-PRE, POST + 1)[None, :]
    valid = (idx >= 0) & (idx < len(daily))
    ci = np.clip(idx, 0, len(daily) - 1)
    close0 = px[positions, 3]
    path = px[ci] / close0[:, None, None]
    path[~valid] = np.nan
    days = np.where(valid, dd[ci], -1).astype(np.int32)
    return path.astype(np.float32), days, close0


# =========================================================================== #
# Processo di scansione (gira da solo, scrive i risultati in una cartella)
# =========================================================================== #
def _write_json(p: Path, obj: dict) -> None:
    tmp = p.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, default=str), encoding="utf-8")
    tmp.replace(p)


def read_state(d: Path) -> dict:
    try:
        return json.loads((Path(d) / "state.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def _archive_for(cfg: dict):
    from .history import Archive
    hist = Path(cfg["hist_dir"])
    if cfg.get("repo") and os.environ.get("PB_GH_TOKEN"):
        from . import remote
        token = os.environ["PB_GH_TOKEN"]
        info = remote.release_info(cfg["repo"], token, "history") or {}
        return Archive(hist, fetch=lambda name: remote.download_asset(cfg["repo"], token, "history", name, hist, info))
    return Archive(hist)


def _save_chunk(d: Path, tag: str, meta: list[dict], paths: list, days: list) -> None:
    if not meta:
        for suf in ("_meta.parquet", "_path.npy", "_days.npy"):
            (d / f"{tag}{suf}").unlink(missing_ok=True)
        (d / f"{tag}_empty").write_text("")
        return
    np.save(d / f"{tag}_path.npy", np.concatenate(paths))
    np.save(d / f"{tag}_days.npy", np.concatenate(days))
    pd.DataFrame(meta).to_parquet(d / f"{tag}_meta.parquet", index=False)   # per ultimo: il gruppo è completo


def run_job(d: Path) -> None:
    d = Path(d)
    cfg = json.loads((d / "job.json").read_text(encoding="utf-8"))
    st_ = read_state(d)
    lock = threading.Lock()
    state = {**st_, "status": "running", "pid": os.getpid(), "mode": cfg["mode"], "updated": time.time(),
             "error": ""}
    state.setdefault("started", time.time())

    def save(**kw):
        with lock:
            state.update(kw, updated=time.time())
            _write_json(d / "state.json", state)

    stop_evt = threading.Event()

    def beat():                     # battito: l'app capisce che il processo è vivo anche durante i download
        while not stop_evt.wait(10):
            save()

    threading.Thread(target=beat, daemon=True).start()
    try:
        os.nice(10)                 # l'app ha la precedenza
    except Exception:
        pass
    (d / "stop").unlink(missing_ok=True)
    try:
        arch = _archive_for(cfg)
        shards = arch.shard_symbols()
        setup = cfg["setup"]
        rs = arch.rs() if needs_rs(setup) else None
        _setups.RS_RANKS = rs
        seed = int(cfg["key"][:8], 16)
        order = [int(i) for i in np.random.default_rng(seed).permutation(sorted(shards))]
        wanted = None
        if cfg["mode"] == "rebuild":
            sig = pd.read_csv(d / "signals_in.csv.gz")
            wanted = {s: g for s, g in sig.groupby("symbol")}
            order = [i for i in order if any(s in wanted for s in shards[i])]
            total = sum(len(shards[i]) for i in order)
        else:
            total = sum(len(v) for v in shards.values())
        done_sh = set(int(x) for x in state.get("shards_done", []))
        done = sum(len(shards[i]) for i in done_sh if i in shards)
        prev = load_meta(d)                           # ripresa: si contano solo i gruppi completati
        prev = prev[prev["chunk"].isin([f"s{i:02d}" for i in done_sh])]
        n_sig, n_ctl = int((~prev["ctrl"].astype(bool)).sum()), int(prev["ctrl"].astype(bool).sum())
        save(total=total, done=done, n_signals=n_sig, n_controls=n_ctl, n_shards=len(order),
             shards_done=sorted(done_sh), run_started=time.time(), done0=done, archive=cfg.get("archive", ""),
             setup_name=setup.get("name", ""))
        last = 0.0
        for i in order:
            if i in done_sh:
                continue
            meta, paths, days = [], [], []
            for sym, df in arch.iter_shard(i):
                if sym in BENCH:                # indici di confronto: non sono titoli
                    done += 1
                    continue
                if (d / "stop").exists():
                    save(status="stopped")
                    return
                try:
                    if wanted is not None:
                        if sym not in wanted:
                            continue
                        g = wanted[sym]
                        dd = df.index.values.astype("datetime64[D]").astype(np.int64)
                        pos = np.searchsorted(dd, g["sig_day"].to_numpy())
                        okp = (pos < len(dd)) & (dd[np.minimum(pos, len(dd) - 1)] == g["sig_day"].to_numpy())
                        sig_pos, ctl = pos[okp], g["ctrl"].to_numpy()[okp].astype(bool)
                    else:
                        rng = np.random.default_rng(seed + zlib.crc32(sym.encode()))
                        s_, c_ = scan_ticker(sym, df, setup, rs, rng)
                        sig_pos = np.r_[s_, c_].astype(int)
                        ctl = np.r_[np.zeros(len(s_), bool), np.ones(len(c_), bool)]
                    if len(sig_pos):
                        pth, dys, c0 = extract(df, sig_pos)
                        paths.append(pth)
                        days.append(dys)
                        for j in range(len(sig_pos)):
                            meta.append({"symbol": sym, "sig_day": int(dys[j, PRE]), "sig_close": float(c0[j]),
                                         "ctrl": bool(ctl[j])})
                        n_sig += int((~ctl).sum())
                        n_ctl += int(ctl.sum())
                except Exception as e:      # un titolo con dati sporchi non ferma la scansione
                    print(f"[warn] {sym}: {e}", flush=True)
                done += 1
                if time.time() - last > 2:
                    save(done=done, n_signals=n_sig, n_controls=n_ctl)
                    last = time.time()
            _save_chunk(d, f"s{i:02d}", meta, paths, days)
            done_sh.add(i)
            save(done=done, n_signals=n_sig, n_controls=n_ctl, shards_done=sorted(done_sh))
            if n_sig > MAX_SIGNALS:
                save(status="too_many")
                return
        save(status="done", done=total, finished=time.time())
    except Exception as e:
        import traceback
        traceback.print_exc()
        save(status="error", error=f"{type(e).__name__}: {e}")
    finally:
        stop_evt.set()


# =========================================================================== #
# Lato app: avvio, stato, lettura dei risultati
# =========================================================================== #
_PROCS: dict[str, subprocess.Popen] = {}


def job_dir(root: Path, key: str) -> Path:
    return Path(root) / key


def is_running(d: Path) -> bool:
    d = Path(d)
    p = _PROCS.get(str(d))
    if p is not None:
        return p.poll() is None
    s = read_state(d)                 # processo avviato prima di un riavvio dello script: guardo il battito
    return s.get("status") == "running" and time.time() - float(s.get("updated", 0)) < 45


def status(d: Path) -> dict:
    s = read_state(d)
    if s.get("status") == "running" and not is_running(d):
        s["status"] = "stopped"
    return s


def start(d: Path, cfg: dict, token: str | None = None, root: Path | None = None) -> None:
    """cfg: mode ("scan"/"rebuild"), key, setup, hist_dir, repo (online). Riprende da dove era arrivato."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    s = read_state(d)
    if cfg["mode"] != s.get("mode") or s.get("status") in ("done", "too_many", "error") and cfg.get("fresh"):
        for f in d.glob("s[0-9][0-9]_*"):
            f.unlink(missing_ok=True)
        (d / "state.json").unlink(missing_ok=True)
    _write_json(d / "job.json", cfg)
    if not (d / "state.json").exists():
        _write_json(d / "state.json", {"status": "running", "mode": cfg["mode"], "updated": time.time(),
                                       "started": time.time(), "done": 0, "total": 0, "n_signals": 0})
    else:
        s = read_state(d)
        s.update(status="running", updated=time.time())
        _write_json(d / "state.json", s)
    (d / "stop").unlink(missing_ok=True)
    env = dict(os.environ)
    if token:
        env["PB_GH_TOKEN"] = token
    root = root or Path(__file__).resolve().parent.parent
    log = open(d / "job.log", "a", encoding="utf-8")
    _PROCS[str(d)] = subprocess.Popen([sys.executable, "-m", "scanner.systematic", str(d)], cwd=str(root), env=env,
                                      stdout=log, stderr=subprocess.STDOUT)


def stop(d: Path) -> None:
    d = Path(d)
    (d / "stop").write_text("1")
    p = _PROCS.get(str(d))
    if p is not None and p.poll() is None:
        p.terminate()
    s = read_state(d)
    if s:
        s["status"] = "stopped"
        _write_json(d / "state.json", s)


def running_jobs(root: Path) -> list[Path]:
    root = Path(root)
    return [p for p in root.iterdir() if p.is_dir() and is_running(p)] if root.exists() else []


def load_meta(d: Path) -> pd.DataFrame:
    """Elenco dei segnali (e degli ingressi a caso) già pronti, con il file e la riga del percorso."""
    frames = []
    for f in sorted(Path(d).glob("s[0-9][0-9]_meta.parquet")):
        tag = f.name[:-len("_meta.parquet")]
        m = pd.read_parquet(f)
        m["chunk"], m["row"] = tag, np.arange(len(m))
        frames.append(m)
    if not frames:
        return pd.DataFrame(columns=["symbol", "sig_day", "sig_close", "ctrl", "chunk", "row"])
    return pd.concat(frames, ignore_index=True)


def load_paths(d: Path, sel: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Percorsi delle righe scelte (nello stesso ordine), letti dai file senza caricarli tutti."""
    path = np.empty((len(sel), T, 4), np.float32)
    days = np.empty((len(sel), T), np.int32)
    if not len(sel):
        return path, days
    where = np.arange(len(sel))
    for tag, g in sel.assign(_i=where).groupby("chunk"):
        pm = np.load(Path(d) / f"{tag}_path.npy", mmap_mode="r")
        dm = np.load(Path(d) / f"{tag}_days.npy", mmap_mode="r")
        rows = g["row"].to_numpy()
        order = np.argsort(rows)
        path[g["_i"].to_numpy()[order]] = pm[rows[order]]
        days[g["_i"].to_numpy()[order]] = dm[rows[order]]
    return path, days


def signals_bytes(d: Path) -> bytes:
    """Elenco compatto dei segnali (per salvarlo nello storage e ricostruire i percorsi dopo un riavvio)."""
    m = load_meta(d)[["symbol", "sig_day", "ctrl"]]
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(m.assign(ctrl=m["ctrl"].astype(int)).to_csv(index=False).encode())
    return buf.getvalue()


# =========================================================================== #
# Simulazione
# =========================================================================== #
def simulate(path: np.ndarray, days: np.ndarray, rules: dict) -> pd.DataFrame:
    """Un trade per riga. Prezzi normalizzati (chiusura del segnale = 1).
    rules: direction long/short · entry open/close/stop (+ entry_valid barre) · sl_type none/pct/atr/low (+ sl)
    · tp_type none/pct/r/atr (+ tp) · trail_type none/pct/atr (+ trail) · time_unit none/d/w (+ time) · cost (per lato).
    Dentro la barra il percorso è O→L→H→C (barra rialzista) o O→H→L→C (ribassista); un gap oltre lo stop o
    il target esegue all'apertura."""
    M = len(path)
    s = PRE
    O, H, L, C = (path[:, :, j].astype(np.float64) for j in range(4))
    long_ = rules.get("direction", "long") == "long"
    cost = float(rules.get("cost", 0.001))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        prevc = np.concatenate([np.full((M, 1), np.nan), C[:, :-1]], axis=1)
        tr = np.fmax(H - L, np.fmax(np.abs(H - prevc), np.abs(L - prevc)))
        atr = np.nanmean(tr[:, s - 13:s + 1], axis=1)

    entry = np.full(M, np.nan)
    first = np.full(M, T, int)
    entered = np.zeros(M, bool)
    done = np.zeros(M, bool)
    stop = np.full(M, np.nan)
    tp = np.full(M, np.nan)
    stop0 = np.full(M, np.nan)
    risk = np.full(M, np.nan)
    reason = np.full(M, -1, int)
    exit_px = np.full(M, np.nan)
    exit_t = np.full(M, -1, int)
    best = np.full(M, np.nan)
    mfe = np.zeros(M)
    mae = np.zeros(M)
    lastc = C[:, s].copy()
    last_t = np.full(M, s, int)

    sl_type, sl_v = rules.get("sl_type", "none"), float(rules.get("sl", 0) or 0)
    tp_type, tp_v = rules.get("tp_type", "none"), float(rules.get("tp", 0) or 0)
    tr_type, tr_v = rules.get("trail_type", "none"), float(rules.get("trail", 0) or 0)
    t_unit, t_v = rules.get("time_unit", "none"), int(rules.get("time", 0) or 0)
    ml_mode, ml_v = rules.get("max_loss_mode", "none"), float(rules.get("max_loss", 0) or 0)
    if ml_mode not in ("cap", "skip"):
        ml_v = 0.0
    hold = t_v * (5 if t_unit == "w" else 1) if t_unit in ("d", "w") and t_v > 0 else 0

    def set_levels(ix: np.ndarray) -> None:
        if not len(ix):
            return
        e = entry[ix]
        sgn = 1.0 if long_ else -1.0
        if sl_type == "pct" and sl_v > 0:
            sl = e * (1 - sgn * sl_v)
        elif sl_type == "atr" and sl_v > 0:
            sl = e - sgn * sl_v * atr[ix]
        elif sl_type == "low" and sl_v >= 1:
            nn = max(1, min(int(sl_v), PRE + 1))      # al massimo le sedute salvate prima del segnale
            seg = (L if long_ else H)[ix, s - nn + 1:s + 1]
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                sl = np.nanmin(seg, axis=1) if long_ else np.nanmax(seg, axis=1)
        else:
            sl = np.full(len(ix), np.nan)
        wide = np.zeros(len(ix), bool)
        if ml_v > 0:                    # perdita massima per trade
            cap = e * (1 - sgn * ml_v)
            if ml_mode == "skip":       # stop più lontano del limite: il trade non si fa
                with np.errstate(invalid="ignore"):
                    wide = np.isfinite(sl) & (np.abs(e - sl) / e > ml_v + 1e-12)
            else:                       # stop limitato: il più vicino tra lo stop scelto e il limite
                sl = np.where(np.isfinite(sl), np.maximum(sl, cap) if long_ else np.minimum(sl, cap), cap)
        bad = np.isfinite(sl) & ((sl >= e) if long_ else (sl <= e))
        noentry = ~np.isfinite(e)
        rk = np.abs(e - sl) / e
        if tp_type == "pct" and tp_v > 0:
            t_ = e * (1 + sgn * tp_v)
        elif tp_type == "r" and tp_v > 0:
            t_ = e * (1 + sgn * tp_v * rk)
        elif tp_type == "atr" and tp_v > 0:
            t_ = e + sgn * tp_v * atr[ix]
        else:
            t_ = np.full(len(ix), np.nan)
        stop[ix], stop0[ix], tp[ix], risk[ix] = sl, sl, t_, rk
        best[ix] = e
        done[ix[bad | noentry | wide]] = True
        reason[ix[bad]] = 7
        reason[ix[wide & ~bad]] = 8
        reason[ix[noentry]] = 6

    mode = rules.get("entry", "open")
    valid_n = int(rules.get("entry_valid", 3) or 3)
    level = (H if long_ else L)[:, s].copy()
    if mode == "close":
        entry[:] = C[:, s]
        first[:] = s + 1
        entered[:] = True
        set_levels(np.arange(M))
    elif mode == "open":
        entry[:] = O[:, s + 1]
        first[:] = s + 1
        entered[:] = True
        set_levels(np.arange(M))

    def close_out(mask: np.ndarray, px: np.ndarray, t: int, code) -> None:
        if not mask.any():
            return
        exit_px[mask] = px[mask]
        exit_t[mask] = t
        reason[mask] = code if np.isscalar(code) else code[mask]
        done[mask] = True

    for t in range(s + 1, T):
        o, h, l, c = O[:, t], H[:, t], L[:, t], C[:, t]
        partial = np.zeros(M, bool)
        if mode == "stop" and t <= s + valid_n:
            cand = ~entered & ~done & np.isfinite(level) & np.isfinite(o)
            if long_:
                gap = cand & (o >= level)
                intra = cand & ~gap & (h >= level)
            else:
                gap = cand & (o <= level)
                intra = cand & ~gap & (l <= level)
            entry[gap], entry[intra] = o[gap], level[intra]
            new = gap | intra
            entered |= new
            first[new] = t
            set_levels(np.flatnonzero(new))
            partial = intra & ~done
        if mode == "stop" and t == s + valid_n + 1:
            miss = ~entered & ~done
            reason[miss], done[miss] = 6, True
        act = entered & ~done & (first <= t)
        if not act.any():
            if mode != "stop" or t > s + valid_n:
                if not (entered & ~done).any():
                    break
            continue
        gone = act & ~np.isfinite(c)                        # dati finiti: trade ancora aperto
        close_out(gone, lastc, 0, 5)
        exit_t[gone] = last_t[gone]
        act &= ~gone
        full = act & ~partial
        adv_first = (c >= o) if long_ else (c < o)
        if long_:
            gs = full & (o <= stop)
            gt = full & ~gs & (o >= tp)
            hit_s, hit_t = l <= stop, h >= tp
        else:
            gs = full & (o >= stop)
            gt = full & ~gs & (o <= tp)
            hit_s, hit_t = h >= stop, l <= tp
        trailing = np.isfinite(stop) & (~np.isfinite(stop0) | ((stop > stop0 + 1e-12) if long_ else (stop < stop0 - 1e-12)))
        s_code = np.where(trailing, 2, 0)
        close_out(gs, o, t, s_code)
        close_out(gt, o, t, 1)
        rem = act & ~gs & ~gt
        fs = rem & full & hit_s & (adv_first | ~hit_t)
        ft = rem & full & hit_t & ~fs
        pt = rem & partial & hit_t
        ps = rem & partial & ~hit_t & hit_s & ~adv_first
        close_out(fs | ps, stop, t, s_code)
        close_out(ft | pt, tp, t, 1)
        rem &= ~(fs | ft | pt | ps)
        if hold:
            tm = rem & (t >= first + hold - 1)
            close_out(tm, c, t, 3)
            rem &= ~tm
        if t == T - 1:
            close_out(rem, c, t, 4)
        # escursioni e trailing stop
        e = entry
        with np.errstate(invalid="ignore", divide="ignore"):
            if long_:
                mfe[act] = np.fmax(mfe[act], h[act] / e[act] - 1)
                mae[act] = np.fmin(mae[act], l[act] / e[act] - 1)
            else:
                mfe[act] = np.fmax(mfe[act], 1 - l[act] / e[act])
                mae[act] = np.fmin(mae[act], 1 - h[act] / e[act])
        upd = act & np.isfinite(c)
        lastc[upd], last_t[upd] = c[upd], t
        if tr_type in ("pct", "atr") and tr_v > 0:
            still = act & ~done
            if long_:
                best[still] = np.fmax(best[still], h[still])
                lvl = best * (1 - tr_v) if tr_type == "pct" else best - tr_v * atr
                stop[still] = np.fmax(stop[still], lvl[still])
            else:
                best[still] = np.fmin(best[still], l[still])
                lvl = best * (1 + tr_v) if tr_type == "pct" else best + tr_v * atr
                stop[still] = np.fmin(stop[still], lvl[still])

    left = entered & ~done                                   # ciclo interrotto senza uscita
    exit_px[left], exit_t[left], reason[left] = lastc[left], last_t[left], 5
    with np.errstate(invalid="ignore", divide="ignore"):
        gross = exit_px / entry - 1 if long_ else 1 - exit_px / entry
    net = gross - 2 * cost
    with np.errstate(invalid="ignore", divide="ignore"):
        r_mult = np.where(np.isfinite(risk) & (risk > 0), net / risk, np.nan)
    ok = reason <= 5
    rows = np.arange(M)
    et = np.clip(first, 0, T - 1)
    xt = np.clip(exit_t, 0, T - 1)
    out = pd.DataFrame({
        "reason": reason, "entry": entry, "exit": exit_px, "ret": np.where(ok, net, np.nan),
        "r": np.where(ok, r_mult, np.nan), "bars": np.where(ok, exit_t - first + 1, 0),
        "mfe": np.where(ok, mfe, np.nan), "mae": np.where(ok, mae, np.nan),
        "stop0": stop0, "tp0": tp,
        "entry_day": np.where(ok, days[rows, et], -1), "exit_day": np.where(ok, days[rows, xt], -1),
        "entry_t": np.where(ok, first, -1), "exit_t": np.where(ok, exit_t, -1),
    })
    # ingresso a una chiusura: la seduta di ingresso è quella del segnale
    if mode == "close":
        out.loc[ok, "entry_day"] = days[ok, s]
        out.loc[ok, "entry_t"] = s
    return out


def one_per_ticker(tr: pd.DataFrame) -> pd.Series:
    """True per i trade da tenere: niente nuovo ingresso sullo stesso titolo finché il trade precedente è aperto."""
    keep = pd.Series(False, index=tr.index)
    for _, g in tr.sort_values(["symbol", "entry_day"]).groupby("symbol", sort=False):
        last = -1
        for i, a, b in zip(g.index, g["entry_day"].to_numpy(), g["exit_day"].to_numpy()):
            if a > last:
                keep[i] = True
                last = b
    return keep


# =========================================================================== #
# Statistiche
# =========================================================================== #
def stats(tr: pd.DataFrame) -> dict:
    x = tr[tr["reason"].isin(CLOSED)]
    r = x["ret"].to_numpy(dtype=float)
    n = len(r)
    if not n:
        return {"n": 0, "n_open": int((tr["reason"] == 5).sum())}
    w, lo = r[r > 0], r[r <= 0]
    sd = float(r.std(ddof=1)) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else float("nan")
    tstat = float(r.mean() / se) if se and se > 0 else float("nan")
    pval = float(math.erfc(abs(tstat) / math.sqrt(2))) if tstat == tstat else float("nan")
    # perdite consecutive (in ordine di ingresso)
    seq = x.sort_values("entry_day")["ret"].to_numpy() <= 0
    streak = cur = 0
    for b in seq:
        cur = cur + 1 if b else 0
        streak = max(streak, cur)
    rr = x["r"].to_numpy(dtype=float)
    rr = rr[np.isfinite(rr)]
    reasons = x["reason"].value_counts(normalize=True)
    return {
        "n": n, "n_open": int((tr["reason"] == 5).sum()), "win": float((r > 0).mean()),
        "mean": float(r.mean()), "median": float(np.median(r)), "std": sd,
        "avg_win": float(w.mean()) if len(w) else 0.0, "avg_loss": float(lo.mean()) if len(lo) else 0.0,
        "payoff": float(w.mean() / -lo.mean()) if len(w) and len(lo) and lo.mean() < 0 else float("nan"),
        "pf": float(w.sum() / -lo.sum()) if len(lo) and lo.sum() < 0 else float("inf"),
        "best": float(r.max()), "worst": float(r.min()),
        "p5": float(np.percentile(r, 5)), "p25": float(np.percentile(r, 25)),
        "p75": float(np.percentile(r, 75)), "p95": float(np.percentile(r, 95)),
        "mean_r": float(rr.mean()) if len(rr) else float("nan"),
        "bars": float(x["bars"].mean()), "mfe": float(x["mfe"].mean()), "mae": float(x["mae"].mean()),
        "ci_lo": float(r.mean() - 1.96 * se) if n > 1 else float("nan"),
        "ci_hi": float(r.mean() + 1.96 * se) if n > 1 else float("nan"),
        "tstat": tstat, "pval": pval, "streak": int(streak),
        "reasons": {REASONS[int(k)]: float(v) for k, v in reasons.items()},
    }


def cash_growth(rates: pd.Series | None, fixed: float | None, first: int, last: int) -> np.ndarray | None:
    """Crescita della liquidità giorno per giorno (giorni di calendario da `first` a `last`): G[k] = valore al giorno
    first+k di 1 $ depositato al giorno first. Tasso fisso (frazione annua) oppure storico (rates: % annuo,
    es. T-bill a 3 mesi), interesse giornaliero composto. None = nessun interesse."""
    n = int(last) - int(first) + 1
    if n <= 0:
        return None
    if fixed is not None:
        daily = np.full(n, float(fixed) / 365.0)
    else:
        if rates is None or not len(rates):
            return None
        days = pd.to_datetime(np.arange(int(first), int(last) + 1), unit="D")
        r = rates.sort_index()
        r = r[~r.index.duplicated(keep="last")].reindex(r.index.union(days)).ffill().bfill().reindex(days)
        daily = r.to_numpy(dtype=float) / 100.0 / 365.0
        daily = np.nan_to_num(daily, nan=0.0)
    return np.concatenate([[1.0], np.cumprod(1.0 + daily[:-1])])


def _port_run(entry: np.ndarray, exit_: np.ndarray, ret: np.ndarray, order: np.ndarray, capital: float,
              max_pos: int, size: float, growth: np.ndarray | None = None, g0: int = 0):
    """Un portafoglio: trade in `order`, ciascuno con `size` del capitale realizzato, al massimo `max_pos`
    aperti insieme (gli altri saltati). growth: crescita della liquidità (cash_growth, dal giorno g0): la parte
    non investita matura interessi (se negativa, con la leva, li paga). Restituisce capitale finale, curva
    (giorno, capitale), presi, saltati, cronologia (giorno, posizioni aperte, quota investita) e interessi."""
    import heapq
    eq = float(capital)
    heap: list = []
    curve, tl = [], []
    taken = skipped = 0
    inv = 0.0
    interest = 0.0
    last = None
    n_g = len(growth) if growth is not None else 0

    def accrue(day: int) -> None:
        nonlocal eq, interest, last
        if growth is None:
            return
        if last is not None and day > last:
            a, b = min(max(last - g0, 0), n_g - 1), min(max(day - g0, 0), n_g - 1)
            gain = (eq - inv) * (growth[b] / growth[a] - 1.0)
            eq += gain
            interest += gain
        last = day if last is None else max(last, day)

    for i in order:
        a = int(entry[i])
        while heap and heap[0][0] < a:
            d_, pnl, al = heapq.heappop(heap)
            accrue(d_)
            eq += pnl
            inv -= al
            curve.append((d_, eq))
            tl.append((d_, len(heap), inv / eq if eq > 0 else 0.0))
        if len(heap) >= max_pos:
            skipped += 1
            continue
        accrue(a)
        al = eq * size
        heapq.heappush(heap, (int(exit_[i]), al * float(ret[i]), al))
        inv += al
        taken += 1
        tl.append((a, len(heap), inv / eq if eq > 0 else 0.0))
    while heap:
        d_, pnl, al = heapq.heappop(heap)
        accrue(d_)
        eq += pnl
        inv -= al
        curve.append((d_, eq))
        tl.append((d_, len(heap), inv / eq if eq > 0 else 0.0))
    return eq, curve, taken, skipped, tl, interest


def _order(entry: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Ordine di ingresso: per data; i segnali dello stesso giorno in ordine casuale."""
    return np.lexsort((rng.random(len(entry)), entry))


def _exposure(tl: list) -> float:
    """Quota media del capitale investita, pesata sul tempo, dal primo ingresso all'ultima uscita."""
    if len(tl) < 2:
        return 0.0
    d = np.array([x[0] for x in tl], float)
    v = np.array([x[2] for x in tl], float)
    span = d[-1] - d[0]
    return float(np.sum(v[:-1] * np.diff(d)) / span) if span > 0 else 0.0


def _max_dd(eqs: np.ndarray, capital: float) -> float:
    return float(np.min(eqs / np.maximum.accumulate(np.maximum(eqs, capital)) - 1)) if len(eqs) else 0.0


def portfolio(tr: pd.DataFrame, capital: float = 10_000, max_pos: int = 10, size: float = 0.10, seed: int = 0,
              rates: pd.Series | None = None, fixed: float | None = None) -> dict:
    """Capitale con posizioni contemporanee (interesse composto). I segnali dello stesso giorno entrano in ordine
    casuale (seed fisso: stesso risultato a ogni apertura)."""
    x = tr[tr["reason"].isin(CLOSED)]
    entry, exit_, ret = (x[c].to_numpy() for c in ("entry_day", "exit_day", "ret"))
    empty = {"curve": pd.DataFrame(columns=["date", "equity", "dd"]), "final": capital, "ret": 0.0, "cagr": 0.0, "dd": 0.0,
             "taken": 0, "skipped": 0, "years": 0.0, "exposure": 0.0, "interest": 0.0, "cash_on": False,
             "cash_only": capital, "cash_only_cagr": 0.0,
             "timeline": pd.DataFrame(columns=["date", "open", "invested"])}
    if not len(x):
        return empty
    first, last_day = int(entry.min()), int(exit_.max())
    growth = cash_growth(rates, fixed, first, last_day) if (rates is not None or fixed is not None) else None
    final, curve, taken, skipped, tl, interest = _port_run(entry, exit_, ret, _order(entry, np.random.default_rng(seed)),
                                                           capital, max_pos, size, growth, first)
    cv = pd.DataFrame(curve, columns=["day", "equity"]).groupby("day", as_index=False).last()
    first_day = int(entry.min())
    cv = pd.concat([pd.DataFrame({"day": [first_day], "equity": [float(capital)]}), cv], ignore_index=True)
    cv["date"] = pd.to_datetime(cv["day"], unit="D")
    cv["dd"] = cv["equity"] / cv["equity"].cummax().clip(lower=capital) - 1
    yrs = max((int(cv["day"].iloc[-1]) - first_day) / 365.25, 1 / 365.25)
    cagr = (final / capital) ** (1 / yrs) - 1 if final > 0 else -1.0
    tld = pd.DataFrame(tl, columns=["day", "open", "invested"]).groupby("day", as_index=False).last()
    tld["date"] = pd.to_datetime(tld["day"], unit="D")
    return {"curve": cv[["date", "equity", "dd"]], "final": float(final), "ret": final / capital - 1, "cagr": float(cagr),
            "dd": float(cv["dd"].min()), "taken": taken, "skipped": skipped, "years": yrs, "exposure": _exposure(tl),
            "timeline": tld[["date", "open", "invested"]], "interest": float(interest), "cash_on": growth is not None,
            "cash_curve": (pd.DataFrame({"date": pd.to_datetime(np.arange(first, last_day + 1, 7), unit="D"),
                                         "equity": capital * growth[::7]}) if growth is not None else None),
            "cash_only": float(capital * growth[-1]) if growth is not None else float(capital),
            "cash_only_cagr": float(growth[-1] ** (1 / yrs) - 1) if growth is not None else 0.0}


def portfolio_mc(tr: pd.DataFrame, capital: float = 10_000, max_pos: int = 10, size: float = 0.10,
                 runs: int | None = None, seed: int = 1, rates: pd.Series | None = None, fixed: float | None = None) -> dict:
    """Monte Carlo: lo stesso portafoglio rifatto molte volte, ogni volta con un ordine casuale diverso dei segnali
    che arrivano lo stesso giorno (la sola scelta arbitraria quando le posizioni non bastano per tutti)."""
    x = tr[tr["reason"].isin(CLOSED)]
    entry, exit_, ret = (x[c].to_numpy() for c in ("entry_day", "exit_day", "ret"))
    n = len(x)
    if not n:
        return {"runs": pd.DataFrame(), "band": pd.DataFrame(), "n": 0, "ties": 0.0}
    runs = runs or int(np.clip(2_500_000 // n, 50, 500))
    rng = np.random.default_rng(seed)
    first, last = int(entry.min()), int(exit_.max())
    growth = cash_growth(rates, fixed, first, last) if (rates is not None or fixed is not None) else None
    grid = np.unique(np.r_[np.arange(first, last, 14), last])
    eq_grid = np.empty((runs, len(grid)))
    rows = []
    for k in range(runs):
        final, curve, taken, skipped, tl, _ = _port_run(entry, exit_, ret, _order(entry, rng), capital, max_pos, size,
                                                        growth, first)
        dd_ = np.array([c[0] for c in curve], float)
        ee = np.array([c[1] for c in curve], float)
        pos = np.searchsorted(dd_, grid, side="right") - 1
        eq_grid[k] = np.where(pos >= 0, ee[np.maximum(pos, 0)], capital)
        yrs = max((dd_[-1] - first) / 365.25, 1 / 365.25)
        rows.append({"final": final, "cagr": (final / capital) ** (1 / yrs) - 1 if final > 0 else -1.0,
                     "dd": _max_dd(ee, capital), "exposure": _exposure(tl), "taken": taken})
    q = np.percentile(eq_grid, [5, 25, 50, 75, 95], axis=0)
    band = pd.DataFrame({"date": pd.to_datetime(grid, unit="D"), "p5": q[0], "p25": q[1], "p50": q[2], "p75": q[3], "p95": q[4]})
    ties = float(pd.Series(entry).duplicated(keep=False).mean())
    return {"runs": pd.DataFrame(rows), "band": band, "n": runs, "ties": ties}


def by_year(tr: pd.DataFrame) -> pd.DataFrame:
    x = tr[tr["reason"].isin(CLOSED)]
    if x.empty:
        return pd.DataFrame(columns=["year", "n", "mean", "win"])
    y = pd.to_datetime(x["entry_day"], unit="D").dt.year
    g = x.groupby(y)["ret"]
    return pd.DataFrame({"year": g.mean().index.astype(int), "n": g.size().to_numpy(), "mean": g.mean().to_numpy(),
                         "win": g.apply(lambda s: float((s > 0).mean())).to_numpy(),
                         "sum": g.sum().to_numpy()})


HORIZONS = (20, 60, 120)


def drift(c: np.ndarray) -> pd.DataFrame:
    """Andamento medio del prezzo dopo il segnale. c: (n, barre) variazioni dalla chiusura del segnale
    (colonna 0 = 0%). Media, mediana, 25°–75° percentile."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return pd.DataFrame({"bar": np.arange(c.shape[1]), "mean": np.nanmean(c, axis=0), "median": np.nanmedian(c, axis=0),
                             "p25": np.nanpercentile(c, 25, axis=0), "p75": np.nanpercentile(c, 75, axis=0)})


def horizon_stats(c: np.ndarray, hs=HORIZONS) -> dict:
    """A 20/60/120 sedute: media, mediana, media senza l'1% più estremo per lato, quota in rialzo, numero."""
    out = {}
    for h in hs:
        x = c[:, h] if c.shape[1] > h else np.array([])
        x = x[np.isfinite(x)]
        if not len(x):
            out[h] = {"n": 0}
            continue
        lo, hi = np.percentile(x, [1, 99])
        xt = x[(x >= lo) & (x <= hi)]
        out[h] = {"n": int(len(x)), "mean": float(x.mean()), "median": float(np.median(x)),
                  "trim": float(xt.mean()) if len(xt) else float("nan"), "up": float((x > 0).mean())}
    return out


def bench_moves(bench: pd.Series | None, days: np.ndarray, bars: int = 120) -> np.ndarray | None:
    """Variazione dell'indice nelle `bars` sedute dopo ciascun giorno (stessa forma di drift)."""
    if bench is None or not len(bench) or not len(days):
        return None
    bd = bench.index.values.astype("datetime64[D]").astype(np.int64)
    bc = bench.to_numpy(dtype=float)
    pos = np.searchsorted(bd, np.asarray(days, np.int64))
    ok = (pos < len(bd)) & (bd[np.minimum(pos, len(bd) - 1)] == np.asarray(days, np.int64))
    if not ok.any():
        return None
    idx = pos[ok][:, None] + np.arange(bars + 1)[None, :]
    valid = idx < len(bc)
    out = np.where(valid, bc[np.minimum(idx, len(bc) - 1)] / bc[pos[ok]][:, None] - 1, np.nan)
    return out


def extremes(c: np.ndarray, rows: pd.DataFrame, h: int = 120, k: int = 6) -> pd.DataFrame:
    """I movimenti più grandi a h sedute (in alto e in basso): servono a scovare errori nei dati."""
    if c is None or not len(c) or c.shape[1] <= h:
        return pd.DataFrame(columns=["symbol", "sig_day", "move"])
    x = c[:, h]
    ok = np.flatnonzero(np.isfinite(x))
    order = ok[np.argsort(x[ok])]
    pick = list(order[::-1][:k]) + list(order[:k])
    return pd.DataFrame({"symbol": rows["symbol"].to_numpy()[pick], "sig_day": rows["sig_day"].to_numpy()[pick],
                         "move": x[pick]})


def grid(path: np.ndarray, days: np.ndarray, rules: dict, sls: list[float], tps: list[float],
         tp_type: str = "pct") -> pd.DataFrame:
    """Ottimizzatore: stop loss (%) × take profit (% o R), stessi altri parametri."""
    rows = []
    for a in sls:
        for b in tps:
            rr = {**rules, "sl_type": "pct" if a > 0 else "none", "sl": a, "tp_type": tp_type if b > 0 else "none", "tp": b}
            s_ = stats(simulate(path, days, rr))
            rows.append({"sl": a, "tp": b, "n": s_.get("n", 0), "mean": s_.get("mean", np.nan),
                         "win": s_.get("win", np.nan), "pf": s_.get("pf", np.nan)})
    return pd.DataFrame(rows)


# =========================================================================== #
# Backtest completo (scheda Systematic)
# =========================================================================== #
BATCH = 5_000                       # trade simulati insieme (memoria: ~90 MB al massimo)
DRIFT_MAX = 20_000


def select(meta: pd.DataFrame, sample: dict, ctrl: bool = False) -> pd.DataFrame:
    """Segnali (o ingressi a caso) nell'intervallo di date; in modalità "random" N estratti a caso."""
    m = meta[meta["ctrl"].astype(bool) == ctrl]
    m = m[(m["sig_day"] >= int(sample.get("from", -10**9))) & (m["sig_day"] <= int(sample.get("to", 10**9)))]
    if not ctrl and sample.get("mode") == "random" and len(m) > int(sample.get("n", 200)):
        m = m.sample(n=int(sample.get("n", 200)), random_state=int(sample.get("seed", 0)))
    return m.sort_values(["sig_day", "symbol"])


def _run(d: Path, sel: pd.DataFrame, rules: dict, drift_rows: int = 0) -> tuple[pd.DataFrame, np.ndarray | None, pd.DataFrame]:
    """Simulazione a blocchi. Per al massimo `drift_rows` righe a caso tiene anche le variazioni del prezzo
    nelle 120 sedute dopo il segnale (per il grafico «After the signal»)."""
    outs, dcl, drows = [], [], []
    want = (np.sort(np.random.default_rng(1).choice(len(sel), size=min(drift_rows, len(sel)), replace=False))
            if drift_rows else np.array([], int))
    for a in range(0, len(sel), BATCH):
        part = sel.iloc[a:a + BATCH]
        path, days = load_paths(d, part)
        tr = simulate(path, days, rules)
        tr.index = part.index
        outs.append(tr)
        take = want[(want >= a) & (want < a + len(part))] - a
        if len(take):
            dcl.append(path[take, PRE:PRE + HORIZONS[-1] + 1, 3].astype(np.float32) - 1.0)
            drows.append(part.iloc[take])
    tr = pd.concat(outs) if outs else simulate(np.zeros((0, T, 4), np.float32), np.zeros((0, T), np.int32), rules)
    tr = sel[["symbol", "sig_day", "sig_close"]].join(tr)
    c = np.concatenate(dcl) if dcl else None
    rows = pd.concat(drows) if drows else sel.iloc[:0]
    return tr, c, rows


def backtest(d: Path, rules: dict, sample: dict, port: dict, one_per: bool = True,
             bench: pd.Series | None = None, rates: pd.Series | None = None) -> dict:
    """Tutto quello che mostra la scheda: trade, statistiche, portafoglio, anni, confronto con ingressi a caso e
    con l'indice (bench: chiusure dell'S&P 500 se l'archivio lo contiene)."""
    meta = load_meta(d)
    sel = select(meta, sample)
    tr, sc, srows = _run(d, sel, rules, DRIFT_MAX)
    n_noentry = int((tr["reason"] == 6).sum())
    n_skip = int((tr["reason"] == 7).sum())
    n_wide = int((tr["reason"] == 8).sum())
    tr = tr[tr["reason"] <= 5]
    dropped = 0
    if one_per and len(tr):
        keep = one_per_ticker(tr)
        dropped = int((~keep).sum())
        tr = tr[keep]
    for c in ("entry", "exit", "stop0", "tp0"):
        tr[c + "_px"] = tr[c] * tr["sig_close"]
    ctl = select(meta, {**sample, "mode": "all"}, ctrl=True)
    if len(ctl) > DRIFT_MAX:
        ctl = ctl.sample(n=DRIFT_MAX, random_state=1)
    ctr, cc, crows = _run(d, ctl, rules, DRIFT_MAX)
    ctr = ctr[ctr["reason"] <= 5]
    bs = bench_moves(bench, srows["sig_day"].to_numpy())          # l'indice negli stessi giorni dei segnali
    bc = bench_moves(bench, crows["sig_day"].to_numpy())          # e degli ingressi a caso
    dr, cdr = (drift(sc) if sc is not None else None), (drift(cc) if cc is not None else None)
    after = {"sig": horizon_stats(sc) if sc is not None else {}, "ctrl": horizon_stats(cc) if cc is not None else {},
             "bench_sig": horizon_stats(bs) if bs is not None else {}, "bench_ctrl": horizon_stats(bc) if bc is not None else {},
             "bench_drift": drift(bs) if bs is not None else None,
             "ext_ctrl": extremes(cc, crows), "ext_sig": extremes(sc, srows)}
    pargs = (port.get("capital", 10_000), int(port.get("max_pos", 10)), port.get("size", 0.10))
    mode = port.get("cash", "none")                 # interessi sulla liquidità: none / hist / fixed
    ckw = ({"rates": rates} if mode == "hist" and rates is not None
           else {"fixed": float(port.get("cash_rate", 0.0))} if mode == "fixed" else {})
    return {"trades": tr, "stats": stats(tr), "port": portfolio(tr, *pargs, **ckw), "mc": portfolio_mc(tr, *pargs, **ckw),
            "cash_missing": mode == "hist" and rates is None,
            "years": by_year(tr), "drift": dr, "ctrl_stats": stats(ctr), "ctrl_drift": cdr, "after": after,
            "n_in_range": len(sel), "n_noentry": n_noentry, "n_skip": n_skip, "n_wide": n_wide, "dropped": dropped,
            "n_symbols": int(tr["symbol"].nunique()) if len(tr) else 0}


def optimize(d: Path, rules: dict, sample: dict, sls: list[float], tps: list[float], tp_type: str = "pct",
             max_rows: int = 4000) -> pd.DataFrame:
    sel = select(load_meta(d), sample)
    if len(sel) > max_rows:
        sel = sel.sample(n=max_rows, random_state=7)
    path, days = load_paths(d, sel)
    return grid(path, days, rules, sls, tps, tp_type)


if __name__ == "__main__":
    run_job(Path(sys.argv[1]))
