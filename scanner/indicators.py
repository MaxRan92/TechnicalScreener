"""Calcoli tecnici: weekly, canali, massimi 52 settimane, liquidità."""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd


def to_weekly(daily: pd.DataFrame) -> pd.DataFrame:
    w = daily.resample("W-FRI").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    )
    return w.dropna(subset=["Close"])


def avg_volume(daily: pd.DataFrame, days: int = 20) -> float:
    return float(daily["Volume"].tail(days).mean())


def avg_dollar_volume(daily: pd.DataFrame, days: int = 20) -> float:
    d = daily.tail(days)
    return float((d["Close"] * d["Volume"]).mean())


def high_52w(daily: pd.DataFrame, use_close: bool = False) -> float:
    col = "Close" if use_close else "High"
    return float(daily[col].tail(252).max())


# --------------------------------------------------------------------------- #
# Canale di prezzo su base settimanale
# --------------------------------------------------------------------------- #
@dataclass
class Divergence:
    """Divergenza tra prezzo e RSI: due minimi (rialzista) o due massimi (ribassista) del prezzo."""
    kind: str               # "bullish" | "bearish"
    t1: pd.Timestamp
    p1: float
    r1: float
    t2: pd.Timestamp
    p2: float
    r2: float
    timeframe: str = "D"
    tm: pd.Timestamp | None = None      # divergenza su 3 punti: il punto di mezzo
    pm: float | None = None
    rm: float | None = None


@dataclass
class Channel:
    weeks: int            # durata del canale (settimane)
    slope_annual: float   # pendenza annualizzata (0.20 = +20%/anno)
    width_pct: float      # ampiezza del canale (upper/lower - 1)
    upper_touches: int
    lower_touches: int
    swings: int           # alternanze bordo alto <-> bordo basso
    violations: int       # settimane uscite dal canale oltre la tolleranza
    position: float       # 0 = sul bordo inferiore, 1 = sul bordo superiore
    upper_now: float      # valore attuale della linea superiore
    lower_now: float
    # parametri della retta (in log) per ridisegnarla: log(p) = a + b*x + offset
    a: float
    b: float
    off_up: float
    off_lo: float
    start: pd.Timestamp
    end: pd.Timestamp

    def to_dict(self):
        d = asdict(self)
        d["start"] = str(self.start.date())
        d["end"] = str(self.end.date())
        return d


def _count_touches(resid: np.ndarray, level: float, band: float, upper: bool, min_gap: int) -> int:
    """Conta i contatti distinti con un bordo (separati da almeno min_gap settimane)."""
    hits = resid >= level - band if upper else resid <= level + band
    idx = np.flatnonzero(hits)
    touches, last = 0, -10**9
    for i in idx:
        if i - last >= min_gap:
            touches += 1
        last = i
    return touches


def _count_swings(rh, rl, off_up, off_lo, band) -> int:
    """Quante volte il prezzo passa da un bordo all'altro (U->L o L->U)."""
    state, swings = 0, 0
    for h, l in zip(rh, rl):
        s = 1 if h >= off_up - band else (-1 if l <= off_lo + band else 0)
        if s and s != state:
            if state:
                swings += 1
            state = s
    return swings


def fit_channel(
    weekly: pd.DataFrame,
    weeks: int,
    quantile: float = 0.95,
    touch_band: float = 0.15,
    tolerance_pct: float = 0.03,
    min_gap: int = 4,
) -> Channel | None:
    """Canale lineare (in scala log) sulle ultime `weeks` barre settimanali.

    - La retta centrale è una regressione dei prezzi tipici (H+L+C)/3.
    - Il bordo superiore/inferiore è il quantile dei residui di High/Low:
      con quantile 0.95 qualche spike isolato non rompe il canale.
    - touch_band: un contatto = barra entro il 15% dell'ampiezza dal bordo.
    - tolerance_pct: una barra che esce dal bordo di più del 3% è una "violazione".
    """
    w = weekly.tail(weeks)
    if len(w) < weeks:
        return None
    x = np.arange(len(w), dtype=float)
    typical = np.log((w["High"] + w["Low"] + w["Close"]).to_numpy() / 3.0)
    b, a = np.polyfit(x, typical, 1)
    line = a + b * x
    rh = np.log(w["High"].to_numpy()) - line
    rl = np.log(w["Low"].to_numpy()) - line
    off_up = float(np.quantile(rh, quantile))
    off_lo = float(np.quantile(rl, 1 - quantile))
    width = off_up - off_lo
    if width <= 0:
        return None
    tol = np.log(1 + tolerance_pct)
    violations = int(np.sum(rh > off_up + tol) + np.sum(rl < off_lo - tol))
    band = touch_band * width
    up_t = _count_touches(rh, off_up, band, True, min_gap)
    lo_t = _count_touches(rl, off_lo, band, False, min_gap)
    swings = _count_swings(rh, rl, off_up, off_lo, band)
    last_line = a + b * x[-1]
    upper_now = float(np.exp(last_line + off_up))
    lower_now = float(np.exp(last_line + off_lo))
    close = float(w["Close"].iloc[-1])
    position = (np.log(close) - (last_line + off_lo)) / width
    return Channel(
        weeks=len(w),
        slope_annual=float(np.exp(b * 52) - 1),
        width_pct=float(np.exp(width) - 1),
        upper_touches=up_t,
        lower_touches=lo_t,
        swings=swings,
        violations=violations,
        position=float(position),
        upper_now=upper_now,
        lower_now=lower_now,
        a=float(a),
        b=float(b),
        off_up=off_up,
        off_lo=off_lo,
        start=w.index[0],
        end=w.index[-1],
    )


def channel_is_valid(ch: Channel, p: dict) -> bool:
    return (
        ch.upper_touches >= p.get("min_touches", 2)
        and ch.lower_touches >= p.get("min_touches", 2)
        and ch.swings >= p.get("min_swings", 3)
        and ch.violations <= p.get("max_violations", 3)
        and p.get("min_width_pct", 0.0) <= ch.width_pct <= p.get("max_width_pct", 0.6)
        and p.get("min_slope_annual", -1.0) <= ch.slope_annual <= p.get("max_slope_annual", 5.0)
    )


def _channel_quick(lh, ll, ty, n: int, p: dict) -> bool:
    """Gli stessi requisiti di channel_is_valid(fit_channel(...)) in ordine di costo, con uscita anticipata."""
    x = np.arange(n, dtype=float)
    y = ty[-n:]
    b, a = np.polyfit(x, y, 1)
    slope = float(np.exp(b * 52) - 1)
    if not (p.get("min_slope_annual", -1.0) <= slope <= p.get("max_slope_annual", 5.0)):
        return False
    line = a + b * x
    rh, rl = lh[-n:] - line, ll[-n:] - line
    q = p.get("quantile", 0.95)
    off_up, off_lo = float(np.quantile(rh, q)), float(np.quantile(rl, 1 - q))
    width = off_up - off_lo
    if width <= 0 or not (p.get("min_width_pct", 0.0) <= float(np.exp(width) - 1) <= p.get("max_width_pct", 0.6)):
        return False
    tol = np.log(1 + p.get("tolerance_pct", 0.03))
    if int(np.sum(rh > off_up + tol) + np.sum(rl < off_lo - tol)) > p.get("max_violations", 3):
        return False
    band, gap = p.get("touch_band", 0.15) * width, p.get("min_gap_weeks", 4)
    if _count_touches(rh, off_up, band, True, gap) < p.get("min_touches", 2):
        return False
    if _count_touches(rl, off_lo, band, False, gap) < p.get("min_touches", 2):
        return False
    return _count_swings(rh, rl, off_up, off_lo, band) >= p.get("min_swings", 3)


def longest_channel(weekly: pd.DataFrame, p: dict) -> Channel | None:
    """Il canale valido più lungo tra min_weeks e max_weeks (passo `step`): si prova dal più lungo e ci si
    ferma al primo valido (stesso risultato che provarli tutti), con i controlli rapidi prima di costruirlo."""
    min_w = int(p.get("min_weeks", 52))
    max_w = int(min(p.get("max_weeks", 156), len(weekly)))
    step = int(p.get("step_weeks", 4))
    lengths = list(range(min_w, max_w + 1, step))
    if not lengths:
        return None
    hh, lo, cc = (weekly[k].to_numpy(dtype=float) for k in ("High", "Low", "Close"))
    lh, ll, ty = np.log(hh), np.log(lo), np.log((hh + lo + cc) / 3.0)
    for n in reversed(lengths):
        if not _channel_quick(lh, ll, ty, n, p):
            continue
        ch = fit_channel(weekly, n, quantile=p.get("quantile", 0.95), touch_band=p.get("touch_band", 0.15),
                         tolerance_pct=p.get("tolerance_pct", 0.03), min_gap=p.get("min_gap_weeks", 4))
        if ch is not None and channel_is_valid(ch, p):
            return ch
    return None


def longest_channel_slow(weekly: pd.DataFrame, p: dict) -> Channel | None:
    """Versione di riferimento (per i test): prova tutte le durate."""
    min_w = int(p.get("min_weeks", 52))
    max_w = int(min(p.get("max_weeks", 156), len(weekly)))
    step = int(p.get("step_weeks", 4))
    best = None
    for n in range(min_w, max_w + 1, step):
        ch = fit_channel(weekly, n, quantile=p.get("quantile", 0.95), touch_band=p.get("touch_band", 0.15),
                         tolerance_pct=p.get("tolerance_pct", 0.03), min_gap=p.get("min_gap_weeks", 4))
        if ch is not None and channel_is_valid(ch, p):
            best = ch
    return best


# --------------------------------------------------------------------------- #
# Base laterale (consolidamento orizzontale) per setup di breakout
# --------------------------------------------------------------------------- #
@dataclass
class Base:
    weeks: int             # durata della base (settimane)
    resistance: float      # tetto della base
    support: float         # pavimento della base
    depth_pct: float       # resistenza/supporto - 1
    slope_annual: float    # inclinazione interna (deve essere ~0)
    res_touches: int
    sup_touches: int
    swings: int
    violations: int
    dist_to_res: float     # (prezzo/resistenza - 1): -0.02 = 2% sotto, +0.03 = breakout del 3%
    vol_dryup: float       # volume ultime 4 settimane / volume medio della base (<1 = volumi in calo)
    prior_advance: float   # rialzo nelle settimane prima della base
    target: float          # obiettivo "measured move" = resistenza + altezza della base
    start: pd.Timestamp
    end: pd.Timestamp

    def to_dict(self):
        d = asdict(self)
        d["start"], d["end"] = str(self.start.date()), str(self.end.date())
        return d


def _week_arrays(weekly: pd.DataFrame) -> dict:
    """Colonne settimanali come array numpy (molto più veloce che affettare il DataFrame a ogni prova)."""
    return {"h": weekly["High"].to_numpy(dtype=float), "l": weekly["Low"].to_numpy(dtype=float),
            "c": weekly["Close"].to_numpy(dtype=float), "v": weekly["Volume"].to_numpy(dtype=float),
            "idx": weekly.index}


def fit_base(weekly: pd.DataFrame, weeks: int, p: dict, arrays: dict | None = None) -> Base | None:
    """Base orizzontale sulle `weeks` settimane che precedono le ultime `exclude_recent_weeks`.

    Le settimane più recenti sono escluse dalla definizione della base, così un breakout
    in corso non "rompe" la base: viene invece misurato rispetto alla resistenza.
    """
    a = arrays if arrays is not None else _week_arrays(weekly)
    n_all = len(a["c"])
    excl = int(p.get("exclude_recent_weeks", 1))
    if n_all < weeks + excl:
        return None
    s, e = n_all - excl - weeks, n_all - excl
    hh, lo, cc, vv = a["h"][s:e], a["l"][s:e], a["c"][s:e], a["v"][s:e]
    q = p.get("quantile", 0.95)
    lh, ll = np.log(hh), np.log(lo)
    top, bot = float(np.quantile(lh, q)), float(np.quantile(ll, 1 - q))
    height = top - bot
    if height <= 0:
        return None
    tol = np.log(1 + p.get("tolerance_pct", 0.03))
    violations = int(np.sum(lh > top + tol) + np.sum(ll < bot - tol))
    band = p.get("touch_band", 0.15) * height
    gap = int(p.get("min_gap_weeks", 4))
    res_t = _count_touches(lh - top, 0.0, band, True, gap)
    sup_t = _count_touches(ll - bot, 0.0, band, False, gap)
    swings = _count_swings(lh, ll, top, bot, band)
    x = np.arange(len(cc), dtype=float)
    typical = np.log((hh + lo + cc) / 3.0)
    slope = float(np.exp(np.polyfit(x, typical, 1)[0] * 52) - 1)

    close = float(a["c"][-1])
    resistance, support = float(np.exp(top)), float(np.exp(bot))
    recent_vol = float(np.nanmean(a["v"][-4:]))
    base_vol = float(np.nanmean(vv))
    # rialzo che precede la base (per basi "di continuazione" alla O'Neil)
    pw = int(p.get("prior_weeks", 26))
    prior = float("nan")
    if s - pw >= 0:
        prior = float(a["c"][s] / np.nanmin(a["l"][s - pw : s]) - 1)
    return Base(
        weeks=len(cc), resistance=resistance, support=support, depth_pct=float(np.exp(height) - 1),
        slope_annual=slope, res_touches=res_t, sup_touches=sup_t, swings=swings, violations=violations,
        dist_to_res=close / resistance - 1, vol_dryup=recent_vol / base_vol if base_vol > 0 else float("nan"),
        prior_advance=prior, target=resistance * (resistance / support),
        start=a["idx"][s], end=a["idx"][e - 1],
    )


def base_is_valid(b: Base, p: dict) -> bool:
    return (
        b.res_touches >= p.get("min_res_touches", 2)
        and b.sup_touches >= p.get("min_sup_touches", 2)
        and b.swings >= p.get("min_swings", 3)
        and b.violations <= p.get("max_violations", 3)
        and p.get("min_depth_pct", 0.10) <= b.depth_pct <= p.get("max_depth_pct", 0.50)
        and abs(b.slope_annual) <= p.get("max_slope_annual", 0.10)
    )


# Durante il calcolo della data del segnale lo stesso titolo viene valutato sulle sedute passate:
# finché le settimane complete sono le stesse, la base scelta non cambia (cambiano solo prezzo e volumi
# recenti), quindi la scelta della durata viene ricordata e si rifà un solo calcolo invece di ~100.
_BASE_MEMO: dict | None = None


class reuse_base_choice:
    """Contesto per valutare UN titolo su più date: ricorda la base scelta per ogni settimana."""

    def __enter__(self):
        global _BASE_MEMO
        _BASE_MEMO = {}
        return self

    def __exit__(self, *exc):
        global _BASE_MEMO
        _BASE_MEMO = None


def _window_quantiles(a: dict, e: int, lengths: list[int], q: float) -> dict[int, tuple[float, float]]:
    """Quantili (alto dei massimi, basso dei minimi) delle finestre che finiscono in `e`, per ogni lunghezza:
    un solo passaggio che aggiunge una settimana alla volta a liste ordinate (come np.quantile "linear")."""
    import bisect
    lh, ll = a["lh"], a["ll"]
    want, out = set(lengths), {}
    hs, ls = [], []
    for m in range(1, max(lengths) + 1):
        bisect.insort(hs, float(lh[e - m]))
        bisect.insort(ls, float(ll[e - m]))
        if m in want:
            def qv(v, qq):
                x = qq * (m - 1)
                i = int(x)
                f = x - i
                return v[i] if i + 1 >= m else v[i] + (v[i + 1] - v[i]) * f
            out[m] = (qv(hs, q), qv(ls, 1 - q))
    return out


def _quick_valid(a: dict, weeks: int, p: dict, tb: tuple[float, float] | None = None) -> bool:
    """Gli stessi requisiti di base_is_valid(fit_base(...)), calcolati in ordine di costo con uscita anticipata."""
    n_all = len(a["c"])
    excl = int(p.get("exclude_recent_weeks", 1))
    if n_all < weeks + excl:
        return False
    s, e = n_all - excl - weeks, n_all - excl
    if "lh" not in a:
        a["lh"], a["ll"] = np.log(a["h"]), np.log(a["l"])
        a["ty"] = np.log((a["h"] + a["l"] + a["c"]) / 3.0)
    lh, ll = a["lh"][s:e], a["ll"][s:e]
    q = p.get("quantile", 0.95)
    top, bot = tb if tb is not None else (float(np.quantile(lh, q)), float(np.quantile(ll, 1 - q)))
    height = top - bot
    if height <= 0:
        return False
    depth = float(np.exp(height) - 1)
    if not (p.get("min_depth_pct", 0.10) <= depth <= p.get("max_depth_pct", 0.50)):
        return False
    tol = np.log(1 + p.get("tolerance_pct", 0.03))
    if int(np.sum(lh > top + tol) + np.sum(ll < bot - tol)) > p.get("max_violations", 3):
        return False
    y = a["ty"][s:e]
    x = np.arange(len(y), dtype=float)
    xm = x - x.mean()
    slope = float(np.exp((xm @ (y - y.mean())) / (xm @ xm) * 52) - 1)
    if abs(slope) > p.get("max_slope_annual", 0.10) * 1.000001:
        return False
    band = p.get("touch_band", 0.15) * height
    gap = int(p.get("min_gap_weeks", 4))
    if _count_touches(lh - top, 0.0, band, True, gap) < p.get("min_res_touches", 2):
        return False
    if _count_touches(ll - bot, 0.0, band, False, gap) < p.get("min_sup_touches", 2):
        return False
    return _count_swings(lh, ll, top, bot, band) >= p.get("min_swings", 3)


def longest_base(weekly: pd.DataFrame, p: dict) -> Base | None:
    """La base valida più lunga tra min_weeks e max_weeks: 'the longer the base, the higher in space'."""
    excl = int(p.get("exclude_recent_weeks", 1))
    min_w, step = int(p.get("min_weeks", 52)), int(p.get("step_weeks", 2))
    max_w = int(min(p.get("max_weeks", 260), len(weekly) - excl))
    a = _week_arrays(weekly)
    key = None
    if _BASE_MEMO is not None and excl >= 1 and len(weekly) > excl:
        key = (len(weekly), weekly.index[-excl - 1], repr(sorted(p.items())))
        if key in _BASE_MEMO:
            n = _BASE_MEMO[key]
            return fit_base(weekly, n, p, a) if n else None
    # La più lunga valida: dalla più lunga in giù, con controlli rapidi (stessi calcoli di fit_base,
    # interrotti al primo requisito mancato); la base trovata viene poi ricalcolata per intero.
    best = None
    lengths = list(range(min_w, max_w + 1, step))
    tbs = {}
    if lengths:
        if "lh" not in a:
            a["lh"], a["ll"] = np.log(a["h"]), np.log(a["l"])
            a["ty"] = np.log((a["h"] + a["l"] + a["c"]) / 3.0)
        tbs = _window_quantiles(a, len(a["c"]) - excl, lengths, p.get("quantile", 0.95))
    for n in reversed(lengths):
        if not _quick_valid(a, n, p, tbs.get(n)):
            continue
        b = fit_base(weekly, n, p, a)
        if b is not None and base_is_valid(b, p):
            best = b
            break
    if key is not None:
        _BASE_MEMO[key] = best.weeks if best is not None else 0
    return best
