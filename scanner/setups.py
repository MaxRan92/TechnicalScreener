"""Registro delle CONDIZIONI combinabili in un setup.

Per aggiungere un nuovo criterio: scrivi una funzione
    def cond_xxx(daily, weekly, params) -> (bool, dict_di_metriche)
e registrala con @condition("xxx"). Poi usala nel config YAML.
"""
from __future__ import annotations

from typing import Callable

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
