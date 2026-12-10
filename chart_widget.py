"""Grafico interattivo con strumenti di disegno (componente Streamlit in scanner/chart_component)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import indicators as ind
from .i18n import get_lang, t

_COMPONENT_DIR = Path(__file__).resolve().parent / "chart_component"
_component = None


def _get_component():
    global _component
    if _component is None:
        import streamlit.components.v1 as components

        _component = components.declare_component("drawing_chart", path=str(_COMPONENT_DIR))
    return _component


def _ms(ts: pd.Timestamp) -> int:
    return int(pd.Timestamp(ts).tz_localize(None).value // 1_000_000)


TIMEFRAMES = ("5m", "H", "D", "W", "M")   # 5 minuti, orario, giornaliero, settimanale, mensile
INTRADAY = ("5m", "H")


def to_monthly(daily: pd.DataFrame) -> pd.DataFrame:
    m = daily.resample("MS").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
    return m.dropna(subset=["Close"])


def with_intraday(daily: pd.DataFrame | None, intraday: pd.DataFrame | None, live: bool = False) -> pd.DataFrame:
    """Giornaliero del database + le sedute ricavate dalle barre intraday: quelle non ancora nel
    database e, a mercato aperto, la seduta in corso aggiornata."""
    if intraday is None or intraday.empty:
        return daily if daily is not None else pd.DataFrame()
    days = intraday.groupby(intraday.index.normalize()).agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna(subset=["Close"])
    if daily is None or daily.empty:
        return days
    daily = daily[["Open", "High", "Low", "Close", "Volume"]]
    last = daily.index[-1].normalize()
    if len(days) and days.index[-1] == last:
        # la seduta più recente del database può essere stata salvata a mercato aperto (aggiornamento
        # lanciato di giorno): quella ricavata dalle barre intraday è più aggiornata
        return pd.concat([daily.iloc[:-1], days.iloc[[-1]]])
    newer = days[days.index > last]
    return pd.concat([daily, newer]) if len(newer) else daily


def _num(x: float) -> float:
    return float(f"{float(x):.6g}")


def bars(daily: pd.DataFrame, timeframe: str, intraday: pd.DataFrame | None = None) -> list[list]:
    """Candele compatte [ms, open, high, low, close, volume] per il timeframe scelto
    (5m e 1H dalle barre intraday passate in `intraday`)."""
    if timeframe in INTRADAY:
        data = intraday if intraday is not None else pd.DataFrame()
    elif timeframe == "W":
        data = ind.to_weekly(daily)
    elif timeframe == "M":
        data = to_monthly(daily)
    else:
        data = daily          # tutto lo storico: il grafico si apre sugli ultimi anni, il resto scorrendo
    if data is None or data.empty:
        return []
    data = data.dropna(subset=["Open", "High", "Low", "Close"])
    idx = data.index
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_localize(None)
    ms = pd.DatetimeIndex(idx).as_unit("ms").asi8.tolist()   # qualunque unità interna (ns, us…)
    cols = [[_num(x) for x in data[c].to_numpy()] for c in ("Open", "High", "Low", "Close")]
    vol = data["Volume"].fillna(0).astype(float).tolist()
    return [[m, o, h, l, c, v] for m, o, h, l, c, v in zip(ms, *cols, vol)]


def auto_overlays(daily: pd.DataFrame, overlay) -> list[dict]:
    """Resistenza/supporto/target (base) o bordi del canale, come disegni modificabili."""
    out = []
    if isinstance(overlay, ind.Base):
        t0 = _ms(overlay.start)
        for label, value, color, dashed in (
            (t("ov.res"), overlay.resistance, "#f59e0b", False),
            (t("ov.sup"), overlay.support, "#2dd4bf", False),
            (t("ov.target"), overlay.target, "#22c55e", True),
        ):
            out.append({
                "name": "labeledHLine",
                "points": [{"timestamp": t0, "value": float(value)}],
                "extendData": {"label": label},
                "styles": {"line": {"color": color, "size": 2 if not dashed else 1,
                                    "style": "dashed" if dashed else "solid"},
                           "text": {"color": color}},
            })
    elif isinstance(overlay, ind.Divergence):
        bull = overlay.kind == "bullish"
        color = "#facc15"
        out.append({"name": "segment",
                    "points": [{"timestamp": _ms(overlay.t1), "value": float(overlay.p1)},
                               {"timestamp": _ms(overlay.t2), "value": float(overlay.p2)}],
                    "styles": {"line": {"color": color, "size": 2}}})
        out.append({"name": "segment", "pane": "rsi",     # la linea dell'RSI, nel suo pannello
                    "points": [{"timestamp": _ms(overlay.t1), "value": float(overlay.r1)},
                               {"timestamp": _ms(overlay.t2), "value": float(overlay.r2)}],
                    "styles": {"line": {"color": color, "size": 2}}})
        lab = {"line": {"color": color}, "polygon": {"color": color},
               "text": {"color": "#0b1120", "backgroundColor": color, "borderColor": color, "size": 11, "weight": 700}}
        chg = overlay.p2 / overlay.p1 - 1
        pts = [(overlay.t1, overlay.p1, overlay.r1, f"{overlay.p1:,.2f}"),
               (overlay.t2, overlay.p2, overlay.r2, f"{overlay.p2:,.2f} ({chg:+.1%})")]
        if getattr(overlay, "tm", None) is not None:        # divergenza su 3 punti
            pts.insert(1, (overlay.tm, overlay.pm, overlay.rm, f"{overlay.pm:,.2f}"))
        for tt, pp, rr, txt in pts:
            # etichetta del prezzo sul punto del prezzo, etichetta dell'RSI sul punto dell'RSI
            out.append({"name": "simpleAnnotation", "points": [{"timestamp": _ms(tt), "value": float(pp)}],
                        "extendData": txt, "styles": lab})
            out.append({"name": "simpleAnnotation", "pane": "rsi", "points": [{"timestamp": _ms(tt), "value": float(rr)}],
                        "extendData": f"RSI {rr:.0f}", "styles": lab})
    elif isinstance(overlay, ind.Channel):
        w = ind.to_weekly(daily).loc[overlay.start : overlay.end]
        x = np.array([0.0, len(w) - 1.0])
        for off in (overlay.off_up, overlay.off_lo):
            vals = np.exp(overlay.a + overlay.b * x + off)
            out.append({"name": "segment",
                        "points": [{"timestamp": _ms(w.index[0]), "value": float(vals[0])},
                                   {"timestamp": _ms(w.index[-1]), "value": float(vals[1])}],
                        "styles": {"line": {"color": "#2dd4bf", "size": 2}}})
    return out


def drawing_chart(daily: pd.DataFrame, symbol: str, overlay=None, timeframe: str = "W", *,
                  intraday: pd.DataFrame | None = None, live: bool = False, updated: str = "",
                  drawings: list[dict] | None = None, note: str = "", context: str | None = None,
                  subtitle: str = "", height: int = 400, key: str = "chart", status: dict | None = None,
                  prefs: dict | None = None, dirty: bool = False, in_watchlist: bool = False,
                  view_from: pd.Timestamp | None = None):
    """Mostra il grafico (height = altezza dell'area prezzi; i pannelli indicatori si aggiungono sotto).
    view_from: il grafico si apre mostrando da quella data in poi (altrimenti le ultime barre).
    Il timeframe si sceglie con i pulsanti nella barra del grafico (evento "tf").
    Ritorna l'ultima azione del grafico: save_drawings, save_gallery, prefs, tf o watch (oppure None)."""
    notice = ""
    tf = timeframe if timeframe in TIMEFRAMES else "W"
    cs = bars(daily, tf, intraday)
    if not cs and tf in INTRADAY:                 # intraday non disponibile (Yahoo non risponde)
        notice, tf = t("chart.no_intraday"), "D"
        cs = bars(daily, tf)
    if not cs:
        return None
    ovs = drawings if drawings is not None else auto_overlays(daily, overlay)
    lang = get_lang()
    last = cs[-1]
    if subtitle:
        sub = subtitle
    elif live:
        sub = t("chart.sub_live", tf=t(f"tf.{tf}"), ts=updated, c=f"{last[4]:.2f}")
    else:
        # settimanale e mensile: la data dell'ultima seduta, non quella dell'etichetta della barra
        when = pd.Timestamp(last[0], unit="ms") if tf in INTRADAY else daily.index[-1]
        sub = t("chart.sub", tf=t(f"tf.{tf}"), d=when.strftime("%Y-%m-%d %H:%M") if tf in INTRADAY else when.date(),
                c=f"{last[4]:.2f}")
    return _get_component()(
        candles=cs, overlays=ovs, view_from=_ms(view_from) if view_from is not None else None, symbol=symbol, timeframe=tf, subtitle=sub, note=note, live=live,
        context=context, height=height, log=True, status=status, prefs=prefs, lang=lang, dirty=dirty,
        notice=notice, in_watchlist=in_watchlist,
        # stesso titolo/timeframe/lingua: il grafico NON si ricrea, riceve solo le candele nuove
        # (zoom e disegni restano dove sono); cambiando uno di questi si ricrea
        render_key=f"{symbol}|{tf}|{context}|{lang}",
        key=key, default=None,
    )


# --------------------------------------------------------------------------- simulatore (scheda Training)
_TRAINER_DIR = Path(__file__).resolve().parent / "trainer_component"
_trainer = None


def trainer_chart(episode: dict, *, title: str = "", key: str = "trainer", review: dict | None = None,
                  save_status: dict | None = None, balance: float = 10_000.0):
    """Grafico del simulatore: tutta la simulazione (Next day, ordini, stop/target) avviene nel browser.
    Ritorna {"action": "trades"|"new", "episode", "trades", "nonce"} quando un trade si chiude o si chiede
    un nuovo grafico, altrimenti None."""
    global _trainer
    if _trainer is None:
        import streamlit.components.v1 as components
        _trainer = components.declare_component("trainer_chart", path=str(_TRAINER_DIR))
    ep = {k: episode[k] for k in ("id", "symbol", "name", "sector", "setup", "start", "candles", "levels", "dates", "scale")}
    return _trainer(episode=ep, title=title, lang=get_lang(), key=key, review=review, save_status=save_status,
                    balance=float(balance), default=None)
