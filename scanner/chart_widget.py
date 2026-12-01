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


def candles(daily: pd.DataFrame, timeframe: str) -> list[dict]:
    data = ind.to_weekly(daily) if timeframe == "W" else daily.tail(750)
    data = data.dropna(subset=["Open", "High", "Low", "Close"])
    return [
        {"timestamp": _ms(t), "open": float(r.Open), "high": float(r.High), "low": float(r.Low),
         "close": float(r.Close), "volume": float(r.Volume)}
        for t, r in data.iterrows()
    ]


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
                  drawings: list[dict] | None = None, note: str = "", context: str | None = None,
                  subtitle: str = "", height: int = 480, key: str = "chart", status: dict | None = None,
                  prefs: dict | None = None):
    """Mostra il grafico (height = altezza dell'area prezzi; i pannelli indicatori si aggiungono sotto).
    Ritorna l'ultima azione del grafico: save_drawings, save_gallery o prefs (oppure None)."""
    cs = candles(daily, timeframe)
    if not cs:
        return None
    ovs = drawings if drawings is not None else auto_overlays(daily, overlay)
    lang = get_lang()
    last = cs[-1]
    sub = subtitle or t("chart.sub", tf=t(f"tf.{timeframe}"), d=pd.Timestamp(last["timestamp"], unit="ms").date(),
                        c=f"{last['close']:.2f}")
    return _get_component()(
        candles=cs, overlays=ovs, symbol=symbol, timeframe=timeframe, subtitle=sub, note=note,
        context=context, height=height, log=True, status=status, prefs=prefs, lang=lang,
        # cambiando lingua il grafico si ricrea, così anche le etichette delle linee automatiche cambiano
        render_key=f"{symbol}|{timeframe}|{context}|{len(cs)}|{lang}",
        key=key, default=None,
    )
