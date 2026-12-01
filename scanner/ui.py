"""Stile della dashboard: CSS, intestazione, riquadri KPI e tabelle formattate."""
from __future__ import annotations

import html

import pandas as pd

# Palette (coerente con .streamlit/config.toml e con il grafico)
BG, PANEL, BORDER = "#0b1120", "#131c2e", "#1f2a3d"
TEXT, MUTED = "#e2e8f0", "#94a3b8"
TEAL, GREEN, RED, ORANGE = "#2dd4bf", "#22c55e", "#ef4444", "#f59e0b"

CSS = f"""
<style>
/* layout */
.block-container {{ padding-top: 1.4rem; padding-bottom: 2rem; max-width: 1500px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
/* intestazione */
.app-header {{ display:flex; justify-content:space-between; align-items:flex-end; padding: 4px 0 14px;
  border-bottom: 1px solid {BORDER}; margin-bottom: 14px; }}
.app-title {{ font-size: 1.35rem; font-weight: 700; letter-spacing: .14em; color: {TEXT}; }}
.app-title span {{ color: {TEAL}; }}
.app-sub {{ font-size: .8rem; color: {MUTED}; margin-top: 4px; letter-spacing: .02em; }}
.app-date {{ font-size: .78rem; color: {MUTED}; text-align:right; line-height: 1.5; }}
.app-date b {{ color: {TEXT}; font-weight: 600; }}
/* login */
.login-card {{ max-width: 460px; margin: 60px auto 18px; background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px;
  padding: 26px 28px; text-align: center; }}
.login-title {{ font-size: .8rem; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: {TEXT}; }}
.login-text {{ font-size: .88rem; color: {MUTED}; margin-top: 10px; line-height: 1.5; }}
.login-msg {{ font-size: .85rem; color: {ORANGE}; margin-top: 14px; }}
/* KPI */
.kpis {{ display:grid; grid-template-columns: repeat(5, minmax(0,1fr)); gap: 10px; margin: 2px 0 18px; }}
.kpi {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; padding: 12px 14px; position: relative; overflow:hidden; }}
.kpi::before {{ content:""; position:absolute; left:0; top:0; bottom:0; width:3px; background: var(--accent, {TEAL}); }}
.kpi-label {{ font-size: .68rem; color: {MUTED}; text-transform: uppercase; letter-spacing: .1em; font-weight: 600; }}
.kpi-value {{ font-size: 1.55rem; font-weight: 700; color: {TEXT}; margin-top: 4px; font-variant-numeric: tabular-nums; }}
.kpi-sub {{ font-size: .74rem; color: {MUTED}; margin-top: 2px; white-space: nowrap; overflow:hidden; text-overflow: ellipsis; }}
/* titoli di sezione */
.section {{ font-size: .72rem; color: {MUTED}; text-transform: uppercase; letter-spacing: .12em; font-weight: 600;
  margin: 6px 0 8px; padding-bottom: 6px; border-bottom: 1px solid {BORDER}; }}
.ticker-head {{ display:flex; align-items:baseline; gap: 12px; margin: 10px 0 2px; }}
.ticker-head .sym {{ font-size: 1.25rem; font-weight: 700; color: {TEXT}; letter-spacing: .02em; }}
.ticker-head .nm {{ font-size: .9rem; color: {MUTED}; }}
.ticker-head .px {{ font-size: .9rem; color: {TEXT}; font-variant-numeric: tabular-nums; }}
.pos {{ color: {GREEN}; }} .neg {{ color: {RED}; }}
/* tabs */
.stTabs [data-baseweb="tab-list"] {{ gap: 22px; border-bottom: 1px solid {BORDER}; }}
.stTabs [data-baseweb="tab"] {{ height: 40px; padding: 0 2px; }}
.stTabs button[role="tab"] p, .stTabs button[role="tab"] div {{ font-size: .76rem !important; font-weight: 600 !important;
  text-transform: uppercase; letter-spacing: .1em; color: {MUTED}; }}
.stTabs button[role="tab"][aria-selected="true"] p, .stTabs button[role="tab"][aria-selected="true"] div {{ color: {TEXT}; }}
/* sidebar */
section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {{
  font-size: .7rem !important; text-transform: uppercase; letter-spacing: .12em; color: {MUTED} !important; font-weight: 600 !important;
  border-bottom: 1px solid {BORDER}; padding-bottom: 6px; margin-top: 10px; }}
section[data-testid="stSidebar"] label p {{ font-size: .8rem; color: #cbd5e1; }}
/* bottoni */
.stButton button, .stDownloadButton button {{ font-weight: 600; font-size: .82rem; letter-spacing: .02em; }}
/* caption */
[data-testid="stCaptionContainer"] {{ color: {MUTED}; }}
/* card dei grafici salvati */
[data-testid="stVerticalBlockBorderWrapper"] {{ background: {PANEL}; }}
</style>
"""


def css() -> str:
    return CSS


def header(date_text: str = "", generated: str = "") -> str:
    right = ""
    if date_text:
        right = f'<div class="app-date">Prezzi al <b>{html.escape(date_text)}</b>' + \
                (f"<br>{html.escape(generated[:1].upper() + generated[1:])}" if generated else "") + "</div>"
    return (f'<div class="app-header"><div><div class="app-title">SETUP <span>SCANNER</span></div>'
            f'<div class="app-sub">Screener di setup tecnici · basi laterali e breakout · dati Yahoo Finance</div></div>'
            f"{right}</div>")


def login_card(message: str = "") -> str:
    msg = f'<div class="login-msg">{html.escape(message)}</div>' if message else ""
    return (f'<div class="login-card"><div class="login-title">Accesso riservato</div>'
            f'<div class="login-text">Lo scanner è disponibile solo agli utenti autorizzati. '
            f'Accedi con il tuo account Google.</div>{msg}</div>')


def kpis(cards: list[tuple[str, str, str, str]]) -> str:
    """cards = [(etichetta, valore, sottotitolo, colore_accento)]"""
    out = ['<div class="kpis">']
    for label, value, sub, accent in cards:
        out.append(f'<div class="kpi" style="--accent:{accent}"><div class="kpi-label">{html.escape(label)}</div>'
                   f'<div class="kpi-value">{html.escape(str(value))}</div><div class="kpi-sub">{html.escape(sub)}</div></div>')
    out.append("</div>")
    return "".join(out)


def section(title: str) -> str:
    return f'<div class="section">{html.escape(title)}</div>'


def ticker_head(sym: str, name: str = "", close: float | None = None, chg: float | None = None) -> str:
    px = ""
    if close is not None and pd.notna(close):
        px = f'<span class="px">{close:,.2f}</span>'
        if chg is not None and pd.notna(chg):
            px += f' <span class="{"pos" if chg >= 0 else "neg"}">{chg:+.2%}</span>'
    nm = f'<span class="nm">{html.escape(str(name))}</span>' if name and name != sym else ""
    return f'<div class="ticker-head"><span class="sym">{html.escape(sym)}</span>{nm}{px}</div>'


# --------------------------------------------------------------------------- tabelle
COLUMNS = {  # colonna interna -> (intestazione, formato)
    "symbol": ("Ticker", None),
    "name": ("Nome", None),
    "close": ("Chiusura", "{:,.2f}"),
    "chg_1d": ("Var. 1g", "{:+.2%}"),
    "chg_since_added": ("Var. da inserimento", "{:+.1%}"),
    "base_weeks": ("Base (sett.)", "{:.0f}"),
    "base_since": ("Inizio base", None),
    "resistance": ("Resistenza", "{:,.2f}"),
    "dist_to_res": ("Dist. resistenza", "{:+.1%}"),
    "support": ("Supporto", "{:,.2f}"),
    "base_depth": ("Profondità", "{:.0%}"),
    "target": ("Target", "{:,.2f}"),
    "upside_to_target": ("Potenziale", "{:+.0%}"),
    "res_touches": ("Test res.", "{:.0f}"),
    "sup_touches": ("Test sup.", "{:.0f}"),
    "dist_52w_high": ("Dist. max 52s", "{:+.1%}"),
    "high_52w": ("Max 52s", "{:,.2f}"),
    "channel_weeks": ("Canale (sett.)", "{:.0f}"),
    "channel_slope_y": ("Pendenza annua", "{:+.0%}"),
    "channel_width": ("Ampiezza canale", "{:.0%}"),
    "channel_pos": ("Posizione canale", "{:.2f}"),
    "vol_ratio": ("Volume / media", "{:.1f}x"),
    "market_cap": ("Market cap", "big"),
    "avg_volume": ("Vol. medio 20g", "big"),
    "sector": ("Settore", None),
    "note": ("Nota", None),
    "added": ("Aggiunto il", None),
}
SIGNED = {"Var. 1g", "Var. da inserimento", "Potenziale"}


def _big(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "–"
    if pd.isna(x):
        return "–"
    for u, d in (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(x) >= d:
            return f"{x / d:,.1f}{u}"
    return f"{x:,.0f}"


def _color_res(v):
    """Distanza dalla resistenza: sopra = breakout (verde), entro il 3% sotto = arancio."""
    if isinstance(v, (int, float)) and pd.notna(v):
        if v > 0:
            return f"color: {GREEN}"
        if v >= -0.03:
            return f"color: {ORANGE}"
        return f"color: {MUTED}"
    return ""


def _color(v):
    if isinstance(v, (int, float)) and pd.notna(v):
        return f"color: {GREEN}" if v > 0 else (f"color: {RED}" if v < 0 else f"color: {MUTED}")
    return ""


def pretty(df: pd.DataFrame):
    """Rinomina e ordina le colonne, formatta numeri, colora +/-. Ritorna (df_mostrato, styler)."""
    cols = [c for c in COLUMNS if c in df.columns]
    if "sector" in cols and df["sector"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("sector")
    if "note" in cols and df["note"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("note")
    view = df[cols].copy()
    for c in cols:
        if COLUMNS[c][1]:  # colonne numeriche: None -> NaN (mostrato come "–")
            view[c] = pd.to_numeric(view[c], errors="coerce")
    view = view.rename(columns={c: COLUMNS[c][0] for c in cols})
    fmt = {}
    for c in cols:
        f = COLUMNS[c][1]
        if f == "big":
            fmt[COLUMNS[c][0]] = _big
        elif f:
            fmt[COLUMNS[c][0]] = f
    styler = view.style.format(fmt, na_rep="–")
    signed = [c for c in view.columns if c in SIGNED]
    if signed:
        styler = styler.map(_color, subset=signed)
    if "Dist. resistenza" in view:
        styler = styler.map(_color_res, subset=["Dist. resistenza"])
    styler = styler.set_properties(subset=["Ticker"], **{"font-weight": "600"}) if "Ticker" in view else styler
    return view, styler
