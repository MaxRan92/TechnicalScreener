"""Registro delle CONDIZIONI combinabili in un setup.

Per aggiungere un nuovo criterio: scrivi una funzione
    def cond_xxx(daily, weekly, params) -> (bool, dict_di_metriche)
e registrala con @condition("xxx"). Poi usala nel config YAML.
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from . import indicators as ind

CONDITIONS: dict[str, Callable] = {}

# Descrizione dei parametri: usata dalla web app per generare i controlli
PARAM_SPECS: dict[str, dict] = {}


def _l(en: str, it: str) -> dict:
    """Etichetta nelle due lingue della dashboard (vedi scanner/i18n.py, funzione pick)."""
    return {"en": en, "it": it}


# Nomi leggibili delle condizioni (dashboard)
CONDITION_LABELS = {
    "lateral_base": _l("Lateral base", "Base laterale"),
    "near_52w_high": _l("Near 52-week high", "Vicino al massimo 52 settimane"),
    "weekly_channel": _l("Weekly channel", "Canale settimanale"),
    "above_sma": _l("Above moving average", "Sopra la media mobile"),
    "volume_surge": _l("Volume surge", "Picco di volume"),
    "moving_average": _l("Price vs moving average", "Prezzo e media mobile"),
    "ma_cross": _l("Moving average cross", "Incrocio di medie mobili"),
    "performance": _l("Performance over a period", "Performance nel periodo"),
    "relative_strength": _l("Relative strength rating", "Forza relativa (rating)"),
    "rsi": _l("RSI range", "RSI in un intervallo"),
    "volatility_contraction": _l("Volatility contraction", "Contrazione di volatilità"),
    "new_high_low": _l("New high / low", "Nuovo massimo / minimo"),
    "gap": _l("Gap", "Gap"),
    "flag": _l("Flag after a strong advance", "Bandierina dopo un forte rialzo"),
    "rsi_divergence": _l("RSI divergence", "Divergenza RSI"),
}


def condition(name: str, params: dict | None = None):
    def deco(fn):
        CONDITIONS[name] = fn
        PARAM_SPECS[name] = params or {}
        return fn

    return deco


@condition(
    "near_52w_high",
    {
        "max_distance_pct": {"label": _l("Max distance from 52w high (%)", "Distanza max dal max 52w (%)"), "min": 0.0, "max": 25.0, "step": 0.5, "pct": True},
        "use_close": {"label": _l("Use closes (instead of intraday highs)", "Usa le chiusure (invece dei massimi intraday)"), "bool": True},
    },
)
def cond_near_52w_high(daily: pd.DataFrame, weekly: pd.DataFrame, p: dict):
    hi = ind.high_52w(daily, p.get("use_close", False))
    close = float(daily["Close"].iloc[-1])
    dist = (hi - close) / hi
    return dist <= p.get("max_distance_pct", 0.03), {"high_52w": hi, "dist_52w_high": dist}


@condition(
    "weekly_channel",
    {
        "min_weeks": {"label": _l("Minimum channel length (weeks)", "Durata minima canale (settimane)"), "min": 26, "max": 260, "step": 1},
        "max_weeks": {"label": _l("Maximum length searched (weeks)", "Durata massima cercata (settimane)"), "min": 26, "max": 260, "step": 1},
        "min_touches": {"label": _l("Minimum touches per boundary", "Contatti minimi per bordo"), "min": 1, "max": 6, "step": 1},
        "min_swings": {"label": _l("Minimum swings between boundaries (top↔bottom)", "Oscillazioni minime tra i bordi (alto↔basso)"), "min": 1, "max": 12, "step": 1},
        "max_violations": {"label": _l("Weeks outside the channel tolerated", "Uscite dal canale tollerate (settimane)"), "min": 0, "max": 15, "step": 1},
        "tolerance_pct": {"label": _l("Breach tolerance (%)", "Tolleranza uscita (%)"), "min": 0.0, "max": 10.0, "step": 0.5, "pct": True},
        "min_width_pct": {"label": _l("Minimum channel width (%)", "Ampiezza minima canale (%)"), "min": 0.0, "max": 100.0, "step": 1.0, "pct": True},
        "max_width_pct": {"label": _l("Maximum channel width (%)", "Ampiezza massima canale (%)"), "min": 5.0, "max": 200.0, "step": 1.0, "pct": True},
        "min_slope_annual": {"label": _l("Minimum annual slope (%)", "Pendenza minima annua (%)"), "min": -50.0, "max": 200.0, "step": 1.0, "pct": True},
        "max_slope_annual": {"label": _l("Maximum annual slope (%)", "Pendenza massima annua (%)"), "min": -50.0, "max": 300.0, "step": 1.0, "pct": True},
        "min_position": {"label": _l("Minimum position in the channel (0=bottom, 1=top)", "Posizione minima nel canale (0=basso, 1=alto)"), "min": 0.0, "max": 1.2, "step": 0.05},
    },
)
def cond_weekly_channel(daily: pd.DataFrame, weekly: pd.DataFrame, p: dict):
    ch = ind.longest_channel(weekly, p)
    if ch is None:
        return False, {}
    ok = ch.position >= p.get("min_position", 0.0)
    return ok, {
        "channel_weeks": ch.weeks,
        "channel_slope_y": ch.slope_annual,
        "channel_width": ch.width_pct,
        "channel_pos": ch.position,
        "touches_up": ch.upper_touches,
        "touches_lo": ch.lower_touches,
        "swings": ch.swings,
        "channel_upper": ch.upper_now,
        "channel_lower": ch.lower_now,
        "_overlay": ch,
    }


@condition(
    "above_sma",
    {
        "length": {"label": _l("Moving average (days)", "Media mobile (giorni)"), "min": 5, "max": 300, "step": 1},
    },
)
def cond_above_sma(daily, weekly, p):
    n = int(p.get("length", 200))
    sma = float(daily["Close"].tail(n).mean())
    close = float(daily["Close"].iloc[-1])
    return close > sma, {f"sma{n}": sma}


@condition(
    "volume_surge",
    {
        "multiple": {"label": _l("Today's volume / 50-day average ≥", "Volume oggi / media 50gg ≥"), "min": 1.0, "max": 10.0, "step": 0.1},
    },
)
def cond_volume_surge(daily, weekly, p):
    v = float(daily["Volume"].iloc[-1])
    avg = float(daily["Volume"].iloc[-51:-1].mean())
    ratio = v / avg if avg > 0 else 0.0
    return ratio >= p.get("multiple", 2.0), {"vol_ratio": ratio}


@condition(
    "lateral_base",
    {
        "min_weeks": {"label": _l("Minimum base length (weeks)", "Durata minima base (settimane)"), "min": 8, "max": 260, "step": 1},
        "max_weeks": {"label": _l("Maximum length searched (weeks)", "Durata massima cercata (settimane)"), "min": 26, "max": 520, "step": 1},
        "max_slope_annual": {"label": _l("Maximum base slope (±%/year)", "Inclinazione max della base (±%/anno)"), "min": 0.0, "max": 50.0, "step": 1.0, "pct": True},
        "min_depth_pct": {"label": _l("Minimum base depth (%)", "Profondità minima base (%)"), "min": 0.0, "max": 100.0, "step": 1.0, "pct": True},
        "max_depth_pct": {"label": _l("Maximum base depth (%)", "Profondità massima base (%)"), "min": 5.0, "max": 200.0, "step": 1.0, "pct": True},
        "min_res_touches": {"label": _l("Minimum resistance tests", "Test minimi della resistenza"), "min": 1, "max": 8, "step": 1},
        "min_sup_touches": {"label": _l("Minimum support tests", "Test minimi del supporto"), "min": 1, "max": 8, "step": 1},
        "min_swings": {"label": _l("Minimum support↔resistance swings", "Oscillazioni minime supporto↔resistenza"), "min": 1, "max": 12, "step": 1},
        "max_violations": {"label": _l("Weeks outside the base tolerated", "Uscite dalla base tollerate (settimane)"), "min": 0, "max": 15, "step": 1},
        "tolerance_pct": {"label": _l("Breach tolerance (%)", "Tolleranza uscita (%)"), "min": 0.0, "max": 10.0, "step": 0.5, "pct": True},
        "max_below_res_pct": {"label": _l("Price at most X% below resistance", "Prezzo al massimo X% sotto la resistenza"), "min": 0.0, "max": 25.0, "step": 0.5, "pct": True},
        "max_above_res_pct": {"label": _l("Breakout already under way: at most X% above", "Breakout già avvenuto: al massimo X% sopra"), "min": 0.0, "max": 25.0, "step": 0.5, "pct": True},
        "max_vol_dryup": {"label": _l("4-week volume / base volume ≤ (0 = ignore)", "Volume 4 sett. / volume base ≤ (0 = ignora)"), "min": 0.0, "max": 3.0, "step": 0.05},
        "min_prior_advance": {"label": _l("Minimum advance before the base (%, 0 = ignore)", "Rialzo minimo prima della base (%, 0 = ignora)"), "min": 0.0, "max": 300.0, "step": 5.0, "pct": True},
        "exclude_recent_weeks": {"label": _l("Recent weeks excluded from the base", "Settimane recenti escluse dalla base"), "min": 0, "max": 8, "step": 1},
    },
)
def cond_lateral_base(daily, weekly, p):
    b = ind.longest_base(weekly, p)
    if b is None:
        return False, {}
    ok = -p.get("max_below_res_pct", 0.03) <= b.dist_to_res <= p.get("max_above_res_pct", 0.03)
    if p.get("max_vol_dryup", 0) > 0:
        ok = ok and b.vol_dryup <= p["max_vol_dryup"]
    if p.get("min_prior_advance", 0) > 0:
        ok = ok and b.prior_advance >= p["min_prior_advance"]
    return ok, {
        "base_weeks": b.weeks,
        "base_since": str(b.start.date()),
        "dist_to_res": b.dist_to_res,
        "resistance": b.resistance,
        "support": b.support,
        "base_depth": b.depth_pct,
        "target": b.target,
        "upside_to_target": b.target / float(daily["Close"].iloc[-1]) - 1,
        "res_touches": b.res_touches,
        "sup_touches": b.sup_touches,
        "swings": b.swings,
        "vol_dryup": b.vol_dryup,
        "prior_advance": b.prior_advance,
        "_overlay": b,
    }


# =========================================================================== #
# Mattoni generici (dic 2026): combinabili per costruire quasi ogni setup tecnico
# =========================================================================== #
TIMEFRAME = {"label": _l("Timeframe", "Timeframe"), "options": {"D": _l("Daily", "Giornaliero"), "W": _l("Weekly", "Settimanale")}}
EMA = {"label": _l("Exponential (EMA) instead of simple (SMA)", "Esponenziale (EMA) invece di semplice (SMA)"), "bool": True}


def _frame(daily, weekly, p):
    return weekly if p.get("timeframe", "D") == "W" else daily


def _suffix(p) -> str:
    return "w" if p.get("timeframe", "D") == "W" else ""


def _ma(close: pd.Series, n: int, ema: bool) -> pd.Series:
    return close.ewm(span=n, adjust=False).mean() if ema else close.rolling(n).mean()


@condition("moving_average", {
    "timeframe": TIMEFRAME,
    "length": {"label": _l("Moving average length (bars)", "Lunghezza media (barre)"), "min": 5, "max": 300, "step": 1},
    "ema": EMA,
    "position": {"label": _l("Price position", "Posizione del prezzo"), "options": {
        "above": _l("Above the average", "Sopra la media"),
        "below": _l("Below the average", "Sotto la media"),
        "near": _l("Near the average (pullback)", "Vicino alla media (pullback)")}},
    "near_pct": {"label": _l("“Near” = within ±X% of the average", "«Vicino» = entro ±X% dalla media"), "min": 0.0, "max": 20.0, "step": 0.5, "pct": True},
    "slope_bars": {"label": _l("Slope measured over N bars (0 = ignore slope)", "Pendenza misurata su N barre (0 = ignora)"), "min": 0, "max": 120, "step": 1},
    "min_slope_pct": {"label": _l("Minimum change of the average over those bars (%)", "Variazione minima della media in quelle barre (%)"), "min": -50.0, "max": 50.0, "step": 0.5, "pct": True},
})
def cond_moving_average(daily, weekly, p):
    df = _frame(daily, weekly, p)
    n = int(p.get("length", 50))
    if len(df) < n + int(p.get("slope_bars", 0)) + 1:
        return False, {}
    ma = _ma(df["Close"], n, p.get("ema", False))
    close, m = float(df["Close"].iloc[-1]), float(ma.iloc[-1])
    dist = close / m - 1
    pos = p.get("position", "above")
    ok = dist > 0 if pos == "above" else dist < 0 if pos == "below" else abs(dist) <= p.get("near_pct", 0.03)
    k = int(p.get("slope_bars", 0))
    out = {f"dist_ma{n}{_suffix(p)}": dist}
    if k > 0:
        slope = m / float(ma.iloc[-1 - k]) - 1
        ok = ok and slope >= p.get("min_slope_pct", 0.0)
    return ok, out


@condition("ma_cross", {
    "timeframe": TIMEFRAME,
    "fast": {"label": _l("Fast average (bars)", "Media veloce (barre)"), "min": 3, "max": 200, "step": 1},
    "slow": {"label": _l("Slow average (bars)", "Media lenta (barre)"), "min": 5, "max": 300, "step": 1},
    "ema": EMA,
    "mode": {"label": _l("Rule", "Regola"), "options": {
        "above": _l("Fast above slow", "Veloce sopra la lenta"),
        "below": _l("Fast below slow", "Veloce sotto la lenta"),
        "cross_up": _l("Fast crossed above slow recently", "Veloce ha incrociato al rialzo di recente"),
        "cross_down": _l("Fast crossed below slow recently", "Veloce ha incrociato al ribasso di recente")}},
    "within_bars": {"label": _l("“Recently” = within the last N bars", "«Di recente» = nelle ultime N barre"), "min": 1, "max": 60, "step": 1},
})
def cond_ma_cross(daily, weekly, p):
    df = _frame(daily, weekly, p)
    f, sl = int(p.get("fast", 50)), int(p.get("slow", 200))
    if len(df) < max(f, sl) + 2:
        return False, {}
    diff = (_ma(df["Close"], f, p.get("ema", False)) - _ma(df["Close"], sl, p.get("ema", False))).dropna()
    mode = p.get("mode", "above")
    if mode == "above":
        return bool(diff.iloc[-1] > 0), {}
    if mode == "below":
        return bool(diff.iloc[-1] < 0), {}
    k = int(p.get("within_bars", 10))
    sign = (diff > 0).astype(int).to_numpy()
    want = 1 if mode == "cross_up" else 0
    if sign[-1] != want:
        return False, {}
    recent = sign[-(k + 1):]
    return bool((recent != want).any()), {}


@condition("performance", {
    "timeframe": TIMEFRAME,
    "bars": {"label": _l("Period (bars)", "Periodo (barre)"), "min": 1, "max": 260, "step": 1},
    "min_return": {"label": _l("Minimum return (%)", "Rendimento minimo (%)"), "min": -100.0, "max": 1000.0, "step": 1.0, "pct": True},
    "max_return": {"label": _l("Maximum return (%)", "Rendimento massimo (%)"), "min": -100.0, "max": 5000.0, "step": 1.0, "pct": True},
})
def cond_performance(daily, weekly, p):
    df = _frame(daily, weekly, p)
    n = int(p.get("bars", 63))
    if len(df) <= n:
        return False, {}
    r = float(df["Close"].iloc[-1]) / float(df["Close"].iloc[-1 - n]) - 1
    return p.get("min_return", -1.0) <= r <= p.get("max_return", 50.0), {f"perf_{n}{'w' if _suffix(p) else 'd'}": r}


# Forza relativa: rating 1–99 del titolo rispetto a tutto l'universo scaricato, stile IBD
# (rendimento a 3, 6, 9 e 12 mesi, con peso doppio sugli ultimi 3). Le classifiche per data
# vengono calcolate da scan.run_setup e messe qui; evaluate indica il titolo in esame.
RS_RANKS: pd.DataFrame | None = None     # righe = date, colonne = ticker, valori 1–99
CURRENT: dict = {"symbol": None}


def rs_scores(daily: pd.DataFrame, last: int = 300) -> pd.Series:
    c = daily["Close"]
    sc = 0.4 * (c / c.shift(63) - 1) + 0.2 * (c / c.shift(126) - 1) + 0.2 * (c / c.shift(189) - 1) + 0.2 * (c / c.shift(252) - 1)
    return sc.tail(last)


@condition("relative_strength", {
    "min_rating": {"label": _l("Minimum RS rating (1–99)", "RS rating minimo (1–99)"), "min": 1, "max": 99, "step": 1},
    "max_rating": {"label": _l("Maximum RS rating (1–99)", "RS rating massimo (1–99)"), "min": 1, "max": 99, "step": 1},
})
def cond_relative_strength(daily, weekly, p):
    sym, ranks = CURRENT.get("symbol"), RS_RANKS
    if ranks is None or sym not in ranks.columns:
        return False, {}
    day = daily.index[-1]
    # classifica del giorno (scanner) o della settimana che contiene il giorno (archivio storico, settimane W-FRI)
    pos = ranks.index.searchsorted(day)
    if pos >= len(ranks.index) or (ranks.index[pos] - day).days > 6:
        return False, {}
    v = ranks.iat[pos, ranks.columns.get_loc(sym)]
    if pd.isna(v):
        return False, {}
    v = int(v)
    return p.get("min_rating", 80) <= v <= p.get("max_rating", 99), {"rs_rating": v}


def _rsi(close: pd.Series, n: int) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, float("nan")))


@condition("rsi", {
    "timeframe": TIMEFRAME,
    "length": {"label": _l("RSI length (bars)", "Lunghezza RSI (barre)"), "min": 2, "max": 50, "step": 1},
    "min_value": {"label": _l("RSI at least", "RSI almeno"), "min": 0.0, "max": 100.0, "step": 1.0},
    "max_value": {"label": _l("RSI at most", "RSI al massimo"), "min": 0.0, "max": 100.0, "step": 1.0},
})
def cond_rsi(daily, weekly, p):
    df = _frame(daily, weekly, p)
    n = int(p.get("length", 14))
    if len(df) < n * 3:
        return False, {}
    v = float(_rsi(df["Close"], n).iloc[-1])
    if v != v:   # NaN: solo rialzi
        v = 100.0
    return p.get("min_value", 0) <= v <= p.get("max_value", 100), {"rsi" + _suffix(p): v}


def _atr(df: pd.DataFrame, n: int) -> float:
    prev = df["Close"].shift(1)
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return float(tr.tail(n).mean())


@condition("volatility_contraction", {
    "atr_short": {"label": _l("Short ATR (days)", "ATR breve (giorni)"), "min": 3, "max": 50, "step": 1},
    "atr_long": {"label": _l("Long ATR (days)", "ATR lungo (giorni)"), "min": 10, "max": 250, "step": 1},
    "max_atr_ratio": {"label": _l("Short ATR / long ATR ≤ (0 = ignore)", "ATR breve / ATR lungo ≤ (0 = ignora)"), "min": 0.0, "max": 2.0, "step": 0.05},
    "tight_bars": {"label": _l("Tight range: last N days (0 = ignore)", "Range stretto: ultimi N giorni (0 = ignora)"), "min": 0, "max": 60, "step": 1},
    "max_range_pct": {"label": _l("Tight range: high/low range ≤ (%)", "Range stretto: max/min ≤ (%)"), "min": 1.0, "max": 50.0, "step": 0.5, "pct": True},
})
def cond_volatility_contraction(daily, weekly, p):
    a_s, a_l = int(p.get("atr_short", 10)), int(p.get("atr_long", 50))
    if len(daily) < max(a_s, a_l) + 2:
        return False, {}
    out, ok = {}, True
    if p.get("max_atr_ratio", 0.75) > 0:
        ratio = _atr(daily, a_s) / max(_atr(daily, a_l), 1e-12)
        out["atr_ratio"] = ratio
        ok = ratio <= p.get("max_atr_ratio", 0.75)
    k = int(p.get("tight_bars", 10))
    if k > 0:
        w = daily.tail(k)
        rng = float(w["High"].max()) / float(w["Low"].min()) - 1
        out["tight_range"] = rng
        ok = ok and rng <= p.get("max_range_pct", 0.10)
    return ok, out


@condition("new_high_low", {
    "kind": {"label": _l("Event", "Evento"), "options": {"high": _l("New high", "Nuovo massimo"), "low": _l("New low", "Nuovo minimo")}},
    "timeframe": TIMEFRAME,
    "lookback": {"label": _l("Highest/lowest of the last N bars", "Massimo/minimo delle ultime N barre"), "min": 5, "max": 520, "step": 1},
    "within_bars": {"label": _l("Made within the last N bars", "Fatto nelle ultime N barre"), "min": 1, "max": 30, "step": 1},
    "use_close": {"label": _l("Use closes (instead of highs/lows)", "Usa le chiusure (invece di massimi/minimi)"), "bool": True},
})
def cond_new_high_low(daily, weekly, p):
    df = _frame(daily, weekly, p)
    n, k = int(p.get("lookback", 252)), int(p.get("within_bars", 1))
    if len(df) < n + k:
        return False, {}
    hi = p.get("kind", "high") == "high"
    col = "Close" if p.get("use_close") else ("High" if hi else "Low")
    x = df[col].to_numpy()
    for j in range(k):   # j barre fa: quella barra era il nuovo estremo delle n precedenti
        i = len(x) - 1 - j
        prev = x[i - n:i]
        if (hi and x[i] > prev.max()) or (not hi and x[i] < prev.min()):
            return True, {}
    return False, {}


@condition("gap", {
    "direction": {"label": _l("Direction", "Direzione"), "options": {"up": _l("Gap up", "Gap al rialzo"), "down": _l("Gap down", "Gap al ribasso")}},
    "min_gap_pct": {"label": _l("Minimum gap (%)", "Gap minimo (%)"), "min": 0.5, "max": 50.0, "step": 0.5, "pct": True},
    "within_bars": {"label": _l("Gap within the last N days", "Gap negli ultimi N giorni"), "min": 1, "max": 30, "step": 1},
    "min_volume_multiple": {"label": _l("Gap-day volume / 50-day average ≥ (0 = ignore)", "Volume del gap / media 50gg ≥ (0 = ignora)"), "min": 0.0, "max": 20.0, "step": 0.5},
    "must_hold": {"label": _l("Gap still open (price has not closed it)", "Gap ancora aperto (il prezzo non l'ha chiuso)"), "bool": True},
})
def cond_gap(daily, weekly, p):
    k = int(p.get("within_bars", 5))
    if len(daily) < 60 + k:
        return False, {}
    o, h, l, c, v = (daily[x].to_numpy() for x in ("Open", "High", "Low", "Close", "Volume"))
    up = p.get("direction", "up") == "up"
    n = len(c)
    for j in range(k):
        i = n - 1 - j
        g = (l[i] / h[i - 1] - 1) if up else (h[i] / l[i - 1] - 1)   # gap vero: nessuna sovrapposizione
        if (up and g < p.get("min_gap_pct", 0.03)) or (not up and -g < p.get("min_gap_pct", 0.03)):
            continue
        m = p.get("min_volume_multiple", 0)
        if m > 0:
            avg = v[max(0, i - 50):i].mean()
            if avg <= 0 or v[i] / avg < m:
                continue
        if p.get("must_hold", True):
            after = l[i:] if up else h[i:]
            if (up and after.min() <= h[i - 1]) or (not up and after.max() >= l[i - 1]):
                continue
        return True, {"gap_pct": float(g), "gap_days_ago": j}
    return False, {}


@condition("flag", {
    "pole_bars": {"label": _l("Pole: advance measured over N days", "Asta: rialzo misurato su N giorni"), "min": 5, "max": 80, "step": 1},
    "min_pole_gain": {"label": _l("Pole: minimum advance (%)", "Asta: rialzo minimo (%)"), "min": 5.0, "max": 300.0, "step": 5.0, "pct": True},
    "min_flag_bars": {"label": _l("Flag: minimum length (days)", "Bandiera: durata minima (giorni)"), "min": 2, "max": 30, "step": 1},
    "max_flag_bars": {"label": _l("Flag: maximum length (days)", "Bandiera: durata massima (giorni)"), "min": 3, "max": 60, "step": 1},
    "max_pullback": {"label": _l("Flag: maximum pullback from the peak (%)", "Bandiera: ritracciamento massimo dal picco (%)"), "min": 2.0, "max": 50.0, "step": 1.0, "pct": True},
    "max_below_high": {"label": _l("Price at most X% below the peak", "Prezzo al massimo X% sotto il picco"), "min": 0.0, "max": 30.0, "step": 0.5, "pct": True},
})
def cond_flag(daily, weekly, p):
    pole, fmin, fmax = int(p.get("pole_bars", 20)), int(p.get("min_flag_bars", 3)), int(p.get("max_flag_bars", 15))
    if len(daily) < pole + fmax + 2:
        return False, {}
    h, l, c = (daily[x].to_numpy() for x in ("High", "Low", "Close"))
    n = len(c)
    win = h[n - 1 - fmax:n - 1]                     # il picco: massimo delle ultime fmax barre (esclusa l'ultima)
    peak_i = n - 1 - fmax + int(win.argmax())
    flag_bars = n - 1 - peak_i
    if not fmin <= flag_bars <= fmax:
        return False, {}
    peak = h[peak_i]
    base_low = l[max(0, peak_i - pole):peak_i + 1].min()
    gain = peak / base_low - 1
    pullback = 1 - l[peak_i + 1:].min() / peak
    below = 1 - c[-1] / peak
    ok = gain >= p.get("min_pole_gain", 0.3) and pullback <= p.get("max_pullback", 0.15) \
        and below <= p.get("max_below_high", 0.05)
    return bool(ok), {"pole_gain": float(gain), "flag_days": flag_bars, "flag_depth": float(pullback)}


@condition("rsi_divergence", {
    "kind": {"label": _l("Divergence", "Divergenza"), "options": {
        "bullish": _l("Bullish: price lower low, RSI higher low", "Rialzista: prezzo minimo più basso, RSI minimo più alto"),
        "bearish": _l("Bearish: price higher high, RSI lower high", "Ribassista: prezzo massimo più alto, RSI massimo più basso")}},
    "timeframe": TIMEFRAME,
    "rsi_length": {"label": _l("RSI length (bars)", "Lunghezza RSI (barre)"), "min": 2, "max": 50, "step": 1},
    "pivot_bars": {"label": _l("Swing low/high: bars on each side", "Minimo/massimo: barre per lato"), "min": 2, "max": 10, "step": 1},
    "min_gap": {"label": _l("Min. bars between the two lows/highs", "Barre minime tra i due minimi/massimi"), "min": 3, "max": 150, "step": 1},
    "max_gap": {"label": _l("Max. bars between the two lows/highs", "Barre massime tra i due minimi/massimi"), "min": 5, "max": 300, "step": 1},
    "within_bars": {"label": _l("Second low/high within the last N bars", "Secondo minimo/massimo nelle ultime N barre"), "min": 1, "max": 40, "step": 1},
    "rsi_zone": {"label": _l("First RSI low at most (bullish) / high at least (bearish)",
                             "RSI del primo minimo al massimo (rialzista) / del primo massimo almeno (ribassista)"),
                 "min": 0.0, "max": 100.0, "step": 1.0},
    "min_price_diff": {"label": _l("Price line: min. difference between the two lows/highs (%)",
                                   "Linea del prezzo: differenza minima tra i due minimi/massimi (%)"),
                       "min": 0.0, "max": 50.0, "step": 0.5, "pct": True},
    "min_rsi_diff": {"label": _l("RSI line: min. rise between the two points (RSI points)",
                                 "Linea RSI: salita minima tra i due punti (punti di RSI)"), "min": 0.0, "max": 40.0, "step": 0.5},
    "min_rsi_slope": {"label": _l("RSI line: min. slope (RSI points every 10 bars)",
                                  "Linea RSI: pendenza minima (punti di RSI ogni 10 barre)"), "min": 0.0, "max": 20.0, "step": 0.1},
    "line_tolerance": {"label": _l("Price line: max. breach in between (%)", "Linea del prezzo: sforamento massimo nel mezzo (%)"),
                       "min": 0.0, "max": 5.0, "step": 0.1, "pct": True},
    "confirm": {"label": _l("Confirmed: price closed back beyond the second low/high bar",
                            "Confermata: il prezzo ha chiuso oltre la barra del secondo minimo/massimo"), "bool": True},
    "points": {"label": _l("Points on the lines", "Punti sulle linee"), "options": {
        "2": _l("2 points (first and last low/high)", "2 punti (primo e ultimo minimo/massimo)"),
        "3": _l("3 points: also a middle low/high on both lines", "3 punti: anche un minimo/massimo di mezzo su entrambe le linee")}},
    "mid_tolerance": {"label": _l("3 points: max distance of the middle point from the price line (%)",
                                  "3 punti: distanza massima del punto di mezzo dalla linea del prezzo (%)"),
                      "min": 0.0, "max": 10.0, "step": 0.5, "pct": True},
    "mid_rsi_tolerance": {"label": _l("3 points: max distance of the middle point from the RSI line (RSI points)",
                                      "3 punti: distanza massima del punto di mezzo dalla linea dell'RSI (punti di RSI)"),
                          "min": 0.0, "max": 20.0, "step": 0.5},
})
def cond_rsi_divergence(daily, weekly, p):
    """Rialzista: il prezzo fa un minimo più basso (lower low) mentre l'RSI fa un minimo più alto (higher low).
    Regole perché la divergenza sia pulita:
    - i due punti sono swing low (il minimo tra `pivot_bars` barre prima e dopo), distanti almeno `min_gap` barre;
    - tra i due punti il prezzo non scende sotto la linea che li unisce (tolleranza `line_tolerance`)
      e l'RSI non scende sotto la sua linea (tolleranza 1 punto);
    - il secondo minimo è almeno `min_price_diff` (5%) sotto il primo (linea del prezzo non piatta);
    - la linea dell'RSI sale di almeno `min_rsi_diff` punti e `min_rsi_slope` punti ogni 10 barre;
    - dopo il secondo minimo il prezzo non ha fatto un minimo più basso.
    Ribassista: lo stesso, a specchio, con i massimi."""
    df = _frame(daily, weekly, p)
    k, n_rsi = int(p.get("pivot_bars", 3)), int(p.get("rsi_length", 14))
    max_gap, min_gap = int(p.get("max_gap", 80)), int(p.get("min_gap", 15))
    within = max(int(p.get("within_bars", 10)), k)
    need = max_gap + within + k + 1
    if len(df) < need + n_rsi * 3:
        return False, {}
    w = df.tail(need + 250)                           # RSI con abbastanza barre di riscaldamento
    rsi = _rsi(w["Close"], n_rsi).to_numpy()
    bull = p.get("kind", "bullish") == "bullish"
    x = (w["Low"] if bull else w["High"]).to_numpy()
    n = len(x)
    piv = []
    for i in range(max(k, n - need), n - k):          # swing confermato: servono k barre dopo
        seg = x[i - k:i + k + 1]
        if (bull and x[i] == seg.min()) or (not bull and x[i] == seg.max()):
            if not piv or i - piv[-1] > 1:
                piv.append(i)
    recent = [i for i in piv if i >= n - 1 - within]
    if not recent:
        return False, {}
    i2 = recent[-1]
    after = x[i2 + 1:]
    if len(after) and ((bull and after.min() < x[i2]) or (not bull and after.max() > x[i2])):
        return False, {}                              # dopo il secondo punto il prezzo è andato oltre: non vale
    zone = p.get("rsi_zone", 40.0 if bull else 60.0)
    diff, slope_min = p.get("min_rsi_diff", 5.0), p.get("min_rsi_slope", 1.0)
    tol = p.get("line_tolerance", 0.005)
    dmin = p.get("min_price_diff", 0.05)      # il secondo minimo almeno il 5% sotto il primo (massimo: sopra)
    for i1 in reversed([i for i in piv if min_gap <= i2 - i <= max_gap]):
        r1, r2 = rsi[i1], rsi[i2]
        if not (np.isfinite(r1) and np.isfinite(r2)):
            continue
        gap = i2 - i1
        rise = (r2 - r1) if bull else (r1 - r2)
        if bull and not (x[i2] <= x[i1] * (1 - dmin) and x[i2] < x[i1] and r1 <= zone):
            continue
        if not bull and not (x[i2] >= x[i1] * (1 + dmin) and x[i2] > x[i1] and r1 >= zone):
            continue
        if rise < diff or rise / gap * 10 < slope_min:
            continue
        j = np.arange(i1 + 1, i2)
        if len(j):
            p_line = x[i1] + (x[i2] - x[i1]) * (j - i1) / gap
            r_line = r1 + (r2 - r1) * (j - i1) / gap
            if bull and ((x[j] < p_line * (1 - tol)).any() or (rsi[j] < r_line - 1.0).any()):
                continue
            if not bull and ((x[j] > p_line * (1 + tol)).any() or (rsi[j] > r_line + 1.0).any()):
                continue
        mid = None
        if str(p.get("points", "2")) == "3":
            # 3 punti: un minimo (massimo) di mezzo, più basso (alto) del primo e più alto (basso) dell'ultimo,
            # con l'RSI tra i due, vicino a entrambe le linee. Si sceglie quello più vicino alle linee.
            mt, mrt = p.get("mid_tolerance", 0.03), p.get("mid_rsi_tolerance", 3.0)
            best = None
            for im in piv:
                if not (i1 + k < im < i2 - k):
                    continue
                rm_ = rsi[im]
                if not np.isfinite(rm_):
                    continue
                if bull and not (x[i1] > x[im] > x[i2] and r1 < rm_ < r2):
                    continue
                if not bull and not (x[i1] < x[im] < x[i2] and r1 > rm_ > r2):
                    continue
                pl = x[i1] + (x[i2] - x[i1]) * (im - i1) / gap
                rl = r1 + (r2 - r1) * (im - i1) / gap
                dp, dr = abs(x[im] / pl - 1), abs(rm_ - rl)
                if dp <= mt + 1e-12 and dr <= mrt + 1e-12:
                    score = dp / max(mt, 1e-9) + dr / max(mrt, 1e-9)
                    if best is None or score < best[0]:
                        best = (score, im)
            if best is None:
                continue
            mid = best[1]
        if p.get("confirm", False):
            c_last = w["Close"].iloc[-1]
            bar = w.iloc[i2]
            if (bull and c_last <= bar["High"]) or (not bull and c_last >= bar["Low"]):
                return False, {}
        dv = ind.Divergence("bullish" if bull else "bearish", w.index[i1], float(x[i1]), float(r1), w.index[i2],
                            float(x[i2]), float(r2), p.get("timeframe", "D"),
                            *((w.index[mid], float(x[mid]), float(rsi[mid])) if mid is not None else ()))
        return True, {"div_rsi1": float(r1), "div_rsi2": float(r2), "div_gap": int(gap), "div_age": int(n - 1 - i2),
                      "div_price_chg": float(x[i2] / x[i1] - 1), "div_rsi_slope": float(rise / gap * 10),
                      "_overlay": dv}
    return False, {}


# Valori iniziali quando si aggiunge una condizione dalla scheda del setup
DEFAULTS = {
    "near_52w_high": {"max_distance_pct": 0.05, "use_close": False},
    "above_sma": {"length": 200},
    "volume_surge": {"multiple": 2.0},
    "moving_average": {"timeframe": "D", "length": 50, "ema": False, "position": "above", "near_pct": 0.03,
                       "slope_bars": 0, "min_slope_pct": 0.0},
    "ma_cross": {"timeframe": "D", "fast": 50, "slow": 200, "ema": False, "mode": "above", "within_bars": 10},
    "performance": {"timeframe": "D", "bars": 63, "min_return": 0.20, "max_return": 50.0},
    "relative_strength": {"min_rating": 80, "max_rating": 99},
    "rsi": {"timeframe": "D", "length": 14, "min_value": 40.0, "max_value": 60.0},
    "volatility_contraction": {"atr_short": 10, "atr_long": 50, "max_atr_ratio": 0.75, "tight_bars": 10,
                               "max_range_pct": 0.10},
    "new_high_low": {"kind": "high", "timeframe": "D", "lookback": 252, "within_bars": 1, "use_close": False},
    "gap": {"direction": "up", "min_gap_pct": 0.03, "within_bars": 5, "min_volume_multiple": 1.5, "must_hold": True},
    "rsi_divergence": {"kind": "bullish", "timeframe": "D", "rsi_length": 14, "pivot_bars": 3, "min_gap": 15,
                       "max_gap": 80, "within_bars": 10, "rsi_zone": 40.0, "min_rsi_diff": 5.0, "min_rsi_slope": 1.0,
                       "line_tolerance": 0.005, "min_price_diff": 0.05, "confirm": False, "points": "2",
                       "mid_tolerance": 0.03, "mid_rsi_tolerance": 3.0},
    "flag": {"pole_bars": 20, "min_pole_gain": 0.30, "min_flag_bars": 3, "max_flag_bars": 15, "max_pullback": 0.15,
             "max_below_high": 0.05},
}


def default_params(ctype: str) -> dict:
    out = {}
    for k, sp in PARAM_SPECS.get(ctype, {}).items():
        if k in DEFAULTS.get(ctype, {}):
            out[k] = DEFAULTS[ctype][k]
        elif sp.get("bool"):
            out[k] = False
        elif "options" in sp:
            out[k] = next(iter(sp["options"]))
        else:
            out[k] = sp.get("min", 0)
    return out
