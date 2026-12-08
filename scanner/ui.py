"""Stile della dashboard: CSS, intestazione, riquadri KPI e tabelle formattate."""
from __future__ import annotations

import html
import re

import pandas as pd

from .i18n import fmt_date, get_lang, t

# Palette (coerente con .streamlit/config.toml e con il grafico)
BG, PANEL, BORDER = "#0b1120", "#131c2e", "#1f2a3d"
TEXT, MUTED = "#e2e8f0", "#e2e8f0"   # niente testi grigi: anche quelli secondari sono chiari
TEAL, GREEN, RED, ORANGE = "#2dd4bf", "#22c55e", "#ef4444", "#f59e0b"
NEW_BG = "#3d3410"   # giallo scuro: titoli entrati nello screener nell'ultima seduta

CSS = f"""
<style>
/* layout */
.block-container {{ padding-top: 1.4rem; padding-bottom: 2rem; max-width: 1500px; }}
header[data-testid="stHeader"] {{ background: transparent; }}
/* setup library */
.lib-tile {{ display: flex; flex-direction: column; gap: 10px; }}
.lib-thumb {{ background: {BG}; border: 1px solid #1a2436; border-radius: 8px; padding: 8px; }}
.lib-name {{ font-size: 15px; font-weight: 700; color: #ffffff; }}
.lib-desc {{ font-size: 12.5px; line-height: 1.45; color: {TEXT}; min-height: 54px; }}
.lib-tags {{ display: flex; gap: 6px; flex-wrap: wrap; }}
.lib-tag {{ font-size: 11px; font-weight: 600; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 999px; padding: 2px 9px; }}
.lib-stats {{ font-size: 12px; color: {TEXT}; border-top: 1px solid #1a2436; padding-top: 8px; }}
.lib-stats b {{ color: #facc15; }}
.lib-specs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 18px 26px; }}
.lib-gt {{ font-size: 11px; letter-spacing: .12em; text-transform: uppercase; font-weight: 700; color: {TEAL}; margin-bottom: 4px; }}
.lib-kv {{ display: flex; justify-content: space-between; gap: 14px; padding: 6px 0; border-bottom: 1px solid #1a2436; font-size: 13px; color: {TEXT}; }}
.lib-kv b {{ color: #ffffff; font-weight: 600; text-align: right; }}
.lib-title {{ font-size: 22px; font-weight: 700; color: #ffffff; }}
.lib-sub {{ font-size: 13.5px; line-height: 1.5; color: {TEXT}; max-width: 780px; margin-top: 4px; }}
.lib-note {{ font-size: 12px; color: {TEXT}; margin-top: 6px; }}
.lib-new {{ display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; min-height: 196px;
  text-align: center; }}
.lib-new .lib-name {{ font-size: 16px; }}
.st-key-lib_panel {{ background: #0f1729; border: 1px solid {BORDER}; border-radius: 12px; padding: 18px; }}
.st-key-tile_open {{ border-color: #14b8a6 !important; background: rgba(20,184,166,.08); }}
.st-key-tile_new {{ border-style: dashed !important; border-color: #2a3a55 !important; }}
.st-key-setup_detail {{ border-color: #14b8a6 !important; background: {PANEL}; }}
.acct {{ text-align: right; font-size: .8rem; color: {TEXT}; }}
/* riga dei comandi dello scanner */
.ctl-label {{ font-size: .875rem; color: {TEXT}; line-height: 1.25rem; height: 1.25rem; margin-bottom: .3rem;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.st-key-ctl_row [data-testid="stButton"] button, .st-key-ctl_row [data-testid="stPopover"] button {{ min-height: 44px; }}
.st-key-ctl_row [data-testid="stMultiSelect"] div[role="group"][data-rac] {{ min-height: 44px; }}   /* stessa altezza in tutta la riga */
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
.quote {{ margin: 0; display:flex; align-items:center; gap: 18px; max-width: 620px; background: {PANEL};
  border: 1px solid {BORDER}; border-radius: 10px; padding: 12px 18px; }}
.quote blockquote {{ margin: 0; font-size: .95rem; line-height: 1.4; font-style: italic; color: {TEXT}; }}
.quote figcaption {{ margin-top: 6px; font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; color: {MUTED}; font-weight: 600; }}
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
.section .setup-name {{ color: {TEAL}; }}
.section .setup-sub {{ margin-left: 14px; }}
.ticker-head {{ display:flex; align-items:baseline; gap: 12px; margin: 10px 0 2px; }}
.ticker-head .sym {{ font-size: 1.25rem; font-weight: 700; color: {TEXT}; letter-spacing: .02em; }}
.ticker-head .nm {{ font-size: .9rem; color: {MUTED}; }}
.ticker-head .px {{ font-size: .9rem; color: {TEXT}; font-variant-numeric: tabular-nums; }}
.pos {{ color: {GREEN}; }} .neg {{ color: {RED}; }}
/* schede: pulsanti affiancati, come i timeframe del grafico */
.stTabs [role="tablist"] {{ gap: 0 !important; border: 0 !important; box-shadow: none !important; margin-bottom: 14px; }}
.stTabs [role="tablist"]::before, .stTabs [role="tablist"]::after {{ display: none !important; }}
.stTabs [data-testid="stTab"] {{ height: 44px; padding: 0 30px !important; margin: 0 0 0 -1px; border: 1px solid {BORDER};
  background: {PANEL}; display: flex; align-items: center; justify-content: center; transition: background .15s; }}
.stTabs [data-testid="stTab"]:first-child {{ border-radius: 8px 0 0 8px; margin-left: 0; }}
.stTabs [data-testid="stTab"]:last-child {{ border-radius: 0 8px 8px 0; }}
.stTabs [data-testid="stTab"]:hover {{ background: #18233a; }}
.stTabs [data-testid="stTab"] p {{ font-size: .84rem !important; font-weight: 700 !important; letter-spacing: .09em;
  text-transform: uppercase; color: {MUTED}; margin: 0; }}
.stTabs [data-testid="stTab"]:hover p {{ color: {TEXT}; }}
.stTabs [data-testid="stTab"][aria-selected="true"] {{ border-color: #14b8a6; background: rgba(20,184,166,.13);
  position: relative; z-index: 1; }}
.stTabs [data-testid="stTab"][aria-selected="true"] p {{ color: {TEAL}; }}
.stTabs [data-testid="stTab"] > div[data-rac] {{ display: none; }}   /* sottolineatura della scheda attiva */
/* sidebar */
section[data-testid="stSidebar"] h2, section[data-testid="stSidebar"] h3 {{
  font-size: .7rem !important; text-transform: uppercase; letter-spacing: .12em; color: {MUTED} !important; font-weight: 600 !important;
  border-bottom: 1px solid {BORDER}; padding-bottom: 6px; margin-top: 10px; }}
section[data-testid="stSidebar"] label p {{ font-size: .8rem; color: {TEXT}; }}
/* testi segnaposto nei campi: chiari e leggibili */
input::placeholder, textarea::placeholder {{ color: #cbd5e1 !important; opacity: 1 !important; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{ color: {TEXT} !important; opacity: 1 !important; }}
/* bottoni */
.stButton button, .stDownloadButton button {{ font-weight: 600; font-size: .82rem; letter-spacing: .02em; }}
/* caption */
[data-testid="stCaptionContainer"] {{ color: {MUTED}; }}
/* card dei grafici salvati */
[data-testid="stVerticalBlockBorderWrapper"] {{ background: {PANEL}; }}
/* indicatore di caricamento in alto a destra: cerchio che gira al posto dell'omino che corre */
[data-testid="stStatusWidgetRunningManIcon"] {{ display: none !important; }}
[data-testid="stStatusWidgetRunningIcon"] {{ display: flex; align-items: center; justify-content: center;
    width: 1.6rem; height: 1.6rem; }}
[data-testid="stStatusWidgetRunningIcon"]::before {{ content: ""; width: 18px; height: 18px; border-radius: 50%;
    border: 2.5px solid rgba(45, 212, 191, .25); border-top-color: #2dd4bf; animation: pb-spin .8s linear infinite; }}
@keyframes pb-spin {{ to {{ transform: rotate(360deg); }} }}
/* attese (caricamento prezzi, esecuzione setup, aggiornamento database): riquadro verde che pulsa */
@keyframes pb-pulse {{
  0%, 100% {{ transform: scale(1); box-shadow: 0 0 0 0 rgba(20, 184, 166, 0); }}
  50% {{ transform: scale(1.04); box-shadow: 0 0 22px 3px rgba(20, 184, 166, .35); }}
}}
@keyframes pb-glow {{
  0%, 100% {{ box-shadow: 0 0 0 0 rgba(20, 184, 166, 0); }}
  50% {{ box-shadow: 0 0 22px 3px rgba(20, 184, 166, .35); }}
}}
[data-testid="stSpinner"] > div, .pb-loading {{
  display: inline-flex !important; align-items: center; gap: 12px; padding: 11px 20px; margin: 6px 0 4px;
  border: 1.5px solid #14b8a6; border-radius: 10px; background: rgba(20, 184, 166, .12);
  animation: pb-pulse 1.6s ease-in-out infinite; transform-origin: left center; }}
[data-testid="stSpinner"] > div > div, [data-testid="stSpinner"] [role="status"] {{ display: flex; align-items: center; }}
[data-testid="stSpinner"] > div > span {{ display: flex; align-items: center; }}
[data-testid="stSpinner"] p {{ line-height: 1.2; }}
[data-testid="stSpinner"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
[data-testid="stSpinner"] p, .pb-loading span {{ color: {TEXT} !important; font-weight: 600; font-size: .95rem; margin: 0; }}
[data-testid="stSpinnerIcon"], [data-testid="stExpanderIconSpinner"], .pb-loading i {{
  border-color: rgba(45, 212, 191, .25) !important; border-top-color: #2dd4bf !important; }}
.pb-loading i {{ display: inline-block; width: 18px; height: 18px; border-radius: 50%; border: 2.5px solid;
  animation: pb-spin .8s linear infinite; flex: none; }}
.pb-loading small {{ color: {TEXT}; opacity: .85; font-weight: 400; font-size: .8rem; margin-left: 4px; }}
/* aggiornamento in corso (riquadro di stato): bordo verde che pulsa, titolo che si ingrandisce */
[data-testid="stExpander"]:has(summary [data-testid="stExpanderIconSpinner"]) details {{
  border: 1.5px solid #14b8a6 !important; background: rgba(20, 184, 166, .08); animation: pb-glow 1.6s ease-in-out infinite; }}
[data-testid="stExpander"] summary:has([data-testid="stExpanderIconSpinner"]) > span {{
  animation: pb-pulse-text 1.6s ease-in-out infinite; transform-origin: left center; }}
[data-testid="stExpander"] summary:has([data-testid="stExpanderIconSpinner"]) p {{ font-weight: 600; font-size: .95rem; }}
.tr-sess {{ display: flex; align-items: center; gap: 12px; margin: 4px 0 8px; }}
.tr-sess span {{ display: block; font-size: .72rem; letter-spacing: .12em; text-transform: uppercase; color: #2dd4bf; font-weight: 700; }}
.tr-sess b {{ font-size: 1.2rem; color: {TEXT}; margin-right: 10px; }}
.tr-sess small {{ color: {TEXT}; opacity: .85; }}
.tr-kpis > div:empty, .tr-kpis > div:has(> span:empty) {{ visibility: hidden; }}
.tr-kpis {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; margin: 4px 0 10px; }}
.tr-kpis > div {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 8px; padding: 10px 12px; }}
.tr-kpis span {{ display: block; font-size: .72rem; letter-spacing: .08em; text-transform: uppercase; color: {TEXT}; }}
.tr-kpis b {{ display: block; font-size: 1.15rem; margin-top: 4px; color: {TEXT}; white-space: nowrap; }}
.tr-kpis b.pos {{ color: #22c55e; }} .tr-kpis b.neg {{ color: #ef4444; }}
/* spiegazione al passaggio del mouse sui riquadri KPI (ⓘ) */
.tr-kpis > div[data-tip] {{ position: relative; cursor: help; }}
.tr-kpis > div[data-tip] span i {{ font-style: normal; opacity: .65; margin-left: 5px; letter-spacing: 0; }}
.tr-kpis > div[data-tip]:hover {{ border-color: #14b8a6; }}
.tr-kpis > div[data-tip]:hover::after {{ content: attr(data-tip); position: absolute; top: calc(100% + 6px); left: 0; z-index: 60;
  width: max-content; max-width: 320px; background: #0b1120; color: {TEXT}; border: 1px solid #14b8a6; border-radius: 8px;
  padding: 9px 11px; font-size: .8rem; font-weight: 400; line-height: 1.45; letter-spacing: 0; text-transform: none;
  white-space: normal; box-shadow: 0 10px 28px rgba(0,0,0,.5); pointer-events: none; }}
.tr-kpis > div.tip-r[data-tip]:hover::after {{ left: auto; right: 0; }}
/* legenda dei grafici: tratto nel colore e nello stile della serie */
.pb-legend {{ display: flex; flex-wrap: wrap; gap: 6px 20px; margin: 0 0 10px; font-size: .82rem; color: {TEXT}; }}
.pb-legend > span {{ display: inline-flex; align-items: center; gap: 7px; }}
@keyframes pb-pulse-text {{ 0%, 100% {{ transform: scale(1); }} 50% {{ transform: scale(1.05); }} }}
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

def _img(svg: str, w: int, h: int, alt: str = "") -> str:
    """SVG come immagine (data URI): st.html non accetta SVG inline."""
    import base64

    src = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return f'<img src="{src}" width="{w}" height="{h}" alt="{html.escape(alt)}">'


# Citazioni in testata: ne viene scelta una a caso a ogni apertura della pagina (vedi app.py)
QUOTES = [
    ("If I really like a fundamental thesis and the chart stinks, I won\u2019t do it.", "Stanley Druckenmiller"),
    ("You don\u2019t have to make it back the way that you lost it.", "Warren Buffett"),
    ("Losers average losers.", "Paul Tudor Jones"),
    ("I always say you could publish rules in a newspaper and no one would follow them.", "Richard Dennis"),
    ("If you don\u2019t bet, you can\u2019t win. If you lose all your chips, you can\u2019t bet.", "Larry Hite"),
    ("Know what you own, and know why you own it.", "Peter Lynch"),
    ("Patterns in investor behavior rhyme from cycle to cycle, creating profound opportunities at the extremes.",
     "Howard Marks"),
    ("I have always found it profitable to study my mistakes.", "Edwin Lef\u00e8vre, Reminiscences of a Stock Operator"),
    ("It\u2019s liquidity that moves markets.", "Stanley Druckenmiller"),
    ("Selling your winners and holding your losers is like cutting the flowers and watering the weeds.", "Peter Lynch"),
    ("Being too far ahead of your time is indistinguishable from being wrong.",
     "Wall Street maxim quoted by Howard Marks"),
    ("The whole secret to winning in the stock market is to lose the least amount possible when you\u2019re not right.",
     "William O\u2019Neil"),
    ("After all, you only find out who is swimming naked when the tide goes out.", "Warren Buffett"),
    ("It\u2019s not whether you\u2019re right or wrong that\u2019s important, but how much money you make when you\u2019re "
     "right and how much you lose when you\u2019re wrong.", "Stanley Druckenmiller, on a lesson learned from George Soros"),
    ("I just wait until there is money lying in the corner, and all I have to do is go over there and pick it up.",
     "Jim Rogers"),
    ("Where you want to be is always in control, never wishing, always trading, and always first and foremost "
     "protecting your ass.", "Paul Tudor Jones"),
    ("In the long term, there is a 100 percent correlation between the success of the company and the success of "
     "its stock.", "Peter Lynch"),
    ("Market action discounts everything.", "John J. Murphy"),
    ("Trading is more about the discipline to follow a system, flexibility with price action, and ego control than "
     "a formal financial education.", "Linda Bradford Raschke"),
    ("I would tell that trader to think of each trade as one of the next one thousand trades he\u2019s going to make.",
     "Tom Basso"),
    ("Volatility is almost always a fee, not a fine.", "Morgan Housel"),
    ("Investing is a probabilistic exercise.", "Michael Mauboussin"),
    ("Wall Street has a few prudent principles; the trouble is that they are always forgotten when they are most "
     "needed.", "Benjamin Graham"),
    ("The secret to investing is to figure out the value of something \u2013 and then pay a lot less.", "Joel Greenblatt"),
    ("Risk is not inherent in an investment; it is always relative to the price paid.", "Seth Klarman"),
    ("Patience can produce uncommon profits.", "Philip Carret"),
    ("The big money is not in the buying and selling, but in the waiting.", "Charlie Munger"),
    ("Successful investment is a blend of standing your own ground and listening to the market.", "Anthony Bolton"),
    ("The key to trading success is emotional discipline.", "Victor Sperandeo"),
    ("Heads I win, tails I don\u2019t lose much.", "Mohnish Pabrai"),
    ("Three steps: only invest in good companies, try not to overpay, try and do nothing.", "Terry Smith"),
    ("The time to buy stocks is when they are on sale, and not when they are high priced because everyone wants "
     "to own them.", "Christopher H. Browne"),
    ("If the stock moves to new high ground, but the volume is only up 10 percent, I would be wary.", "David Ryan"),
]


def header(date_text: str = "", generated: str = "", quote: int = 0) -> str:
    """Testata: logo PB Technical Screener + una citazione (indice in QUOTES)."""
    if date_text:
        info = f'{t("hdr.prices_at")} <b>{html.escape(date_text)}</b>' + (f"  ·  {html.escape(generated)}" if generated else "")
    else:
        info = html.escape(t("hdr.tagline"))
    text, author = QUOTES[quote % len(QUOTES)]
    return (
        '<div class="app-header">'
        f'<div class="brand">{_img(LOGO_SVG, 58, 50)}<div><div class="brand-name">PB TECHNICAL <span>SCREENER</span></div>'
        f'<div class="brand-info">{info}</div></div></div>'
        f'<figure class="quote"><div><blockquote>\u201c{html.escape(text)}\u201d</blockquote>'
        f'<figcaption>\u2014 {html.escape(author)}</figcaption></div></figure>'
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


def button_note(key: str, text: str) -> str:
    """Riga piccola DENTRO un pulsante (es. ultimo aggiornamento sotto "Update price database")."""
    esc = text.replace("\\", "\\\\").replace('"', '\\"')
    sel = f".st-key-{key} button"
    return (f'<style>{sel} [data-testid="stMarkdownContainer"]::after {{ content: "{esc}"; display: block; '
            f'font-size: .66rem; font-weight: 500; letter-spacing: .01em; opacity: .78; margin-top: 1px; }}'
            f'{sel} p {{ line-height: 1.15; }} {sel} {{ padding-top: 2px; padding-bottom: 2px; }}'
            f'{sel}:disabled {{ opacity: 1; cursor: default; color: {TEXT}; border-color: {BORDER}; }}</style>')


def setup_title(name: str, sub: str = "") -> str:
    """Titolo dei risultati di un setup (in verde) con l'ora dello scan (in grigio)."""
    extra = f'<span class="setup-sub">{html.escape(sub)}</span>' if sub else ""
    return f'<div class="section"><span class="setup-name">{html.escape(name)}</span>{extra}</div>'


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
    "rs_rating": ("RS rating", "RS rating", "{:.0f}"),
    "rsi": ("RSI", "RSI", "{:.0f}"),
    "rsiw": ("RSI (wk)", "RSI (sett.)", "{:.0f}"),
    "atr_ratio": ("ATR short/long", "ATR breve/lungo", "{:.2f}"),
    "tight_range": ("Recent range", "Range recente", "{:.1%}"),
    "gap_pct": ("Gap", "Gap", "{:+.1%}"),
    "gap_days_ago": ("Gap (days ago)", "Gap (giorni fa)", "{:.0f}"),
    "pole_gain": ("Pole", "Asta", "{:+.0%}"),
    "flag_days": ("Flag (days)", "Bandiera (giorni)", "{:.0f}"),
    "flag_depth": ("Flag depth", "Profondità bandiera", "{:.1%}"),
    "div_rsi1": ("RSI 1st", "RSI 1°", "{:.0f}"),
    "div_rsi2": ("RSI 2nd", "RSI 2°", "{:.0f}"),
    "div_price_chg": ("Price 2nd vs 1st", "Prezzo 2° vs 1°", "{:+.1%}"),
    "div_gap": ("Bars between", "Barre tra i due", "{:.0f}"),
    "div_age": ("2nd point (bars ago)", "2° punto (barre fa)", "{:.0f}"),
    "div_rsi_slope": ("RSI slope /10 bars", "Pendenza RSI /10 barre", "{:.1f}"),
    "market_cap": ("Market cap", "Market cap", "big"),
    "avg_volume": ("Avg. vol. 20d", "Vol. medio 20g", "big"),
    "sector": ("Sector", "Settore", None),
    "note": ("Note", "Nota", None),
    "added": ("Added on", "Aggiunto il", None),
}
SIGNED = {"chg_1d", "chg_since_added", "upside_to_target", "gap_pct"}


def colspec(col: str):
    """Colonne fisse più quelle che dipendono dai parametri (es. dist_ma50, perf_63d, dist_ma30w)."""
    if col in COLUMNS:
        return COLUMNS[col]
    m = re.fullmatch(r"dist_ma(\d+)(w?)", col)
    if m:
        lab = f"MA{m.group(1)}" + (" wk" if m.group(2) else "")
        return (f"Dist. {lab}", f"Dist. {lab}", "{:+.1%}")
    m = re.fullmatch(r"perf_(\d+)([dw])", col)
    if m:
        return (f"Perf. {m.group(1)}{m.group(2)}", f"Perf. {m.group(1)}{'g' if m.group(2) == 'd' else 's'}", "{:+.0%}")
    return None


def _ordered_cols(df: pd.DataFrame) -> list[str]:
    fixed = [c for c in COLUMNS if c in df.columns]
    dyn = [c for c in df.columns if c not in COLUMNS and colspec(c)]
    if dyn and "market_cap" in fixed:           # le colonne dinamiche prima di market cap
        i = fixed.index("market_cap")
        return fixed[:i] + dyn + fixed[i:]
    return fixed + dyn


def col_title(col: str) -> str:
    en, it, _ = colspec(col)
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
    cols = _ordered_cols(df)
    if "sector" in cols and df["sector"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("sector")
    if "note" in cols and df["note"].fillna("").astype(str).str.strip().eq("").all():
        cols.remove("note")
    view = df[cols].copy()
    for c in cols:
        if colspec(c)[2] == "date":   # vere date: l'ordinamento cliccando l'intestazione resta cronologico
            view[c] = pd.to_datetime(view[c], errors="coerce")
        elif colspec(c)[2]:  # colonne numeriche: None -> NaN (mostrato come "–")
            view[c] = pd.to_numeric(view[c], errors="coerce")
    title = {c: col_title(c) for c in cols}
    view = view.rename(columns=title)
    fmt = {}
    for c in cols:
        f = colspec(c)[2]
        if f == "big":
            fmt[title[c]] = _big
        elif f == "date":
            fmt[title[c]] = _date
        elif f:
            fmt[title[c]] = f
    styler = view.style.format(fmt, na_rep="–")
    signed = [title[c] for c in cols if c in SIGNED or c.startswith(("perf_", "dist_ma"))]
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


def loading_box(text: str, sub: str = "") -> str:
    """Riquadro verde che pulsa con un cerchio che gira (stesso stile delle attese di Streamlit)."""
    extra = f"<small>{html.escape(sub)}</small>" if sub else ""
    return f'<div class="pb-loading" role="status"><i></i><span>{html.escape(text)}{extra}</span></div>'


def legend(items: list[tuple[str, str, str]]) -> str:
    """Legenda di un grafico: (tipo, colore #rrggbb, etichetta); tipo = line, dash, dot, band (chiara), band2 (scura).
    Tratti fatti con bordi CSS (st.html non accetta disegni SVG)."""
    import html as _h

    def rgba(c: str, a: float) -> str:
        c = c.lstrip("#")
        return f"rgba({int(c[0:2], 16)},{int(c[2:4], 16)},{int(c[4:6], 16)},{a})"

    def mark(kind: str, color: str) -> str:
        if kind.startswith("band"):
            return (f'<i style="display:inline-block;width:26px;height:11px;border-radius:2px;'
                    f'background:{rgba(color, .18 if kind == "band" else .38)}"></i>')
        style = {"line": "solid", "dash": "dashed", "dot": "dotted"}[kind]
        return f'<i style="display:inline-block;width:26px;height:0;border-top:3px {style} {color}"></i>'
    return '<div class="pb-legend">' + "".join(f"<span>{mark(k, c)}{_h.escape(t)}</span>" for k, c, t in items) + "</div>"
