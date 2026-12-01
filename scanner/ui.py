"""Stile della dashboard: CSS, intestazione, riquadri KPI e tabelle formattate."""
from __future__ import annotations

import html

import pandas as pd

from .i18n import fmt_date, get_lang, t

# Palette (coerente con .streamlit/config.toml e con il grafico)
BG, PANEL, BORDER = "#0b1120", "#131c2e", "#1f2a3d"
TEXT, MUTED = "#e2e8f0", "#94a3b8"
TEAL, GREEN, RED, ORANGE = "#2dd4bf", "#22c55e", "#ef4444", "#f59e0b"
NEW_BG = "#3d3410"   # giallo scuro: titoli entrati nello screener nell'ultima seduta

CSS = f"""
<style>
/* layout */
.block-container {{ padding-top: 1.4rem; padding-bottom: 2rem; max-width: 1500px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
/* selettore della lingua, in alto a destra */
.st-key-lang_bar {{ align-items: flex-end; margin: -10px 0 -6px; }}
.st-key-lang_bar button p {{ font-size: .72rem; font-weight: 700; letter-spacing: .08em; }}
/* riga dei comandi dello scanner */
.ctl-label {{ font-size: .875rem; color: {TEXT}; line-height: 1.25rem; height: 1.25rem; margin-bottom: .3rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.ctl-sub {{ font-size: .74rem; color: {MUTED}; line-height: 1.35; margin-top: .4rem; }}
.ctl-sub a {{ color: {MUTED}; }}
/* intestazione */
.app-header {{ display:flex; justify-content:space-between; align-items:center; gap: 28px; flex-wrap: wrap;
  padding: 4px 0 18px; border-bottom: 1px solid {BORDER}; margin-bottom: 14px; }}
.brand {{ display:flex; align-items:center; gap: 14px; }}
.brand-name {{ font-size: 1.3rem; font-weight: 700; letter-spacing: .04em; color: {TEXT}; line-height: 1.1; }}
.brand-name span {{ color: {TEAL}; }}
.brand-info {{ font-size: .78rem; color: {MUTED}; margin-top: 5px; }}
.brand-info b {{ color: {TEXT}; font-weight: 600; }}
.quote {{ margin: 0; display:flex; align-items:center; gap: 18px; max-width: 640px; background: {PANEL};
  border: 1px solid {BORDER}; border-radius: 10px; padding: 12px 18px; }}
.quote blockquote {{ margin: 0; font-size: .95rem; line-height: 1.4; font-style: italic; color: {TEXT}; }}
.quote figcaption {{ margin-top: 6px; font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; color: {MUTED}; font-weight: 600; }}
@media (max-width: 760px) {{ .quote img {{ display: none; }} }}
/* login */
.login-card {{ max-width: 460px; margin: 60px auto 18px; background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px;
  padding: 26px 28px; text-align: center; }}
.login-title {{ font-size: .8rem; font-weight: 700; letter-spacing: .14em; text-transform: uppercase; color: {TEXT}; }}
.login-text {{ font-size: .88rem; color: {MUTED}; margin-top: 10px; line-height: 1.5; }}
.login-msg {{ font-size: .85rem; color: {ORANGE}; margin-top: 14px; }}
/* KPI */
.kpis {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 2px 0 18px; }}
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


LOGO_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="58" height="50" viewBox="0 0 56 48">'
    '<path d="M2 16 H54" stroke="#f59e0b" stroke-width="1.6" stroke-dasharray="3 3" opacity="0.85"/>'
    '<path d="M10 30 V43" stroke="#ef5350" stroke-width="1.6"/><rect x="7" y="33" width="6" height="7" rx="1" fill="#ef5350"/>'
    '<path d="M23 24 V38" stroke="#26a69a" stroke-width="1.6"/><rect x="20" y="27" width="6" height="8" rx="1" fill="#26a69a"/>'
    '<path d="M36 21 V34" stroke="#26a69a" stroke-width="1.6"/><rect x="33" y="24" width="6" height="7" rx="1" fill="#26a69a"/>'
    '<path d="M49 5 V27" stroke="#2dd4bf" stroke-width="1.6"/><rect x="46" y="8" width="6" height="15" rx="1" fill="#2dd4bf"/>'
    "</svg>"
)

QUOTE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="58" viewBox="0 0 132 64">'
    '<path d="M4 18 H128" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 4" opacity="0.8"/>'
    '<path d="M4 26 L18 20 L30 28 L44 22 L58 34 L72 30 L86 44 L100 40 L114 54 L128 58" fill="none" '
    'stroke="#ef5350" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>'
)

def _img(svg: str, w: int, h: int, alt: str = "") -> str:
    """SVG come immagine (data URI): st.html non accetta SVG inline."""
    import base64

    src = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return f'<img src="{src}" width="{w}" height="{h}" alt="{html.escape(alt)}">'


QUOTE_TEXT = "If I really like a fundamental thesis and the chart stinks, I won\u2019t do it."
QUOTE_AUTHOR = "Stanley Druckenmiller, 2009"


def header(date_text: str = "", generated: str = "") -> str:
    """Testata: logo PB Technical Screener + citazione di Druckenmiller (in originale, in inglese)."""
    if date_text:
        info = f'{t("hdr.prices_at")} <b>{html.escape(date_text)}</b>' + (f"  ·  {html.escape(generated)}" if generated else "")
    else:
        info = html.escape(t("hdr.tagline"))
    return (
        '<div class="app-header">'
        f'<div class="brand">{_img(LOGO_SVG, 58, 50)}<div><div class="brand-name">PB TECHNICAL <span>SCREENER</span></div>'
        f'<div class="brand-info">{info}</div></div></div>'
        f'<figure class="quote">{_img(QUOTE_SVG, 120, 58, t("hdr.alt"))}<div><blockquote>\u201c{html.escape(QUOTE_TEXT)}\u201d</blockquote>'
        f'<figcaption>\u2014 {html.escape(QUOTE_AUTHOR)}</figcaption></div></figure>'
        "</div>"
    )


def login_card(message: str = "") -> str:
    msg = f'<div class="login-msg">{html.escape(message)}</div>' if message else ""
    return (f'<div class="login-card"><div class="login-title">{html.escape(t("login.title"))}</div>'
            f'<div class="login-text">{html.escape(t("login.text"))}</div>{msg}</div>')


def kpis(cards: list[tuple[str, str, str, str]]) -> str:
    """cards = [(etichetta, valore, sottotitolo, colore_accento)]"""
    out = ['<div class="kpis">']
    for label, value, sub, accent in cards:
        out.append(f'<div class="kpi" style="--accent:{accent}"><div class="kpi-label">{html.escape(label)}</div>'
                   f'<div class="kpi-value">{html.escape(str(value))}</div><div class="kpi-sub">{html.escape(sub)}</div></div>')
    out.append("</div>")
    return "".join(out)


def ctl_label(text: str = "") -> str:
    """Etichetta sopra un comando della riga dello scanner (vuota = solo per allineare)."""
    return f'<div class="ctl-label">{html.escape(text) or "&nbsp;"}</div>'


def ctl_sub(text_html: str) -> str:
    """Riga di testo piccola sotto un comando (accetta HTML già sicuro)."""
    return f'<div class="ctl-sub">{text_html}</div>'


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
COLUMNS = {  # colonna interna -> (intestazione inglese, intestazione italiana, formato)
    "signal_date": ("Signal date", "Data segnale", "date"),
    "symbol": ("Ticker", "Ticker", None),
    "name": ("Name", "Nome", None),
    "close": ("Close", "Chiusura", "{:,.2f}"),
    "chg_1d": ("1D chg.", "Var. 1g", "{:+.2%}"),
    "chg_since_added": ("Chg. since added", "Var. da inserimento", "{:+.1%}"),
    "base_weeks": ("Base (wks)", "Base (sett.)", "{:.0f}"),
    "base_since": ("Base start", "Inizio base", "date"),
    "resistance": ("Resistance", "Resistenza", "{:,.2f}"),
    "dist_to_res": ("Dist. to resistance", "Dist. resistenza", "{:+.1%}"),
    "support": ("Support", "Supporto", "{:,.2f}"),
    "base_depth": ("Depth", "Profondità", "{:.0%}"),
    "target": ("Target", "Target", "{:,.2f}"),
    "upside_to_target": ("Upside", "Potenziale", "{:+.0%}"),
    "res_touches": ("Res. tests", "Test res.", "{:.0f}"),
    "sup_touches": ("Sup. tests", "Test sup.", "{:.0f}"),
    "dist_52w_high": ("Dist. 52w high", "Dist. max 52s", "{:+.1%}"),
    "high_52w": ("52w high", "Max 52s", "{:,.2f}"),
    "channel_weeks": ("Channel (wks)", "Canale (sett.)", "{:.0f}"),
    "channel_slope_y": ("Annual slope", "Pendenza annua", "{:+.0%}"),
    "channel_width": ("Channel width", "Ampiezza canale", "{:.0%}"),
    "channel_pos": ("Channel position", "Posizione canale", "{:.2f}"),
    "vol_ratio": ("Volume / avg.", "Volume / media", "{:.1f}x"),
    "market_cap": ("Market cap", "Market cap", "big"),
    "avg_volume": ("Avg. vol. 20d", "Vol. medio 20g", "big"),
    "sector": ("Sector", "Settore", None),
    "note": ("Note", "Nota", None),
    "added": ("Added on", "Aggiunto il", None),
}
SIGNED = {"chg_1d", "chg_since_added", "upside_to_target"}


def col_title(col: str) -> str:
    en, it, _ = COLUMNS[col]
    return it if get_lang() == "it" else en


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


def _date(x) -> str:
    return fmt_date(x) if x is not None and pd.notna(x) else "–"


def pretty(df: pd.DataFrame, highlight=None):
    """Rinomina e ordina le colonne, formatta numeri e date, colora +/-.
    highlight: righe (etichette dell'indice) da evidenziare in giallo scuro. Ritorna (df_mostrato, styler)."""
    cols = [c for c in COLUMNS if c in df.columns]
    if "sector" in cols and df["sector"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("sector")
    if "note" in cols and df["note"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("note")
    view = df[cols].copy()
    for c in cols:
        if COLUMNS[c][2] == "date":   # vere date: l'ordinamento cliccando l'intestazione resta cronologico
            view[c] = pd.to_datetime(view[c], errors="coerce")
        elif COLUMNS[c][2]:  # colonne numeriche: None -> NaN (mostrato come "–")
            view[c] = pd.to_numeric(view[c], errors="coerce")
    title = {c: col_title(c) for c in cols}
    view = view.rename(columns=title)
    fmt = {}
    for c in cols:
        f = COLUMNS[c][2]
        if f == "big":
            fmt[title[c]] = _big
        elif f == "date":
            fmt[title[c]] = _date
        elif f:
            fmt[title[c]] = f
    styler = view.style.format(fmt, na_rep="–")
    signed = [title[c] for c in cols if c in SIGNED]
    if signed:
        styler = styler.map(_color, subset=signed)
    if "dist_to_res" in title:
        styler = styler.map(_color_res, subset=[title["dist_to_res"]])
    if "symbol" in title:
        styler = styler.set_properties(subset=[title["symbol"]], **{"font-weight": "600"})
    hl = set(highlight) if highlight is not None else set()
    if hl:
        styler = styler.apply(lambda r: [f"background-color: {NEW_BG}" if r.name in hl else ""] * len(r), axis=1)
    return view, styler
