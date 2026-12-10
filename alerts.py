"""Alert via email: ogni sera, dopo la chiusura USA, i titoli entrati oggi nello screener scelto.

- Impostazioni per utente: alerts.json nello storage (email, setup, attivo, invio anche senza novità).
- find_new(): esegue il setup e tiene solo i titoli con data del segnale = ultima seduta.
- chart_png(): grafico settimanale con resistenza/supporto/target (immagine per la mail).
- build_email(): oggetto + HTML (tabella sopra, grafici sotto uno dopo l'altro) + immagini.
- send_email(): invio via SMTP (es. Gmail con "password per le app"), gratuito.
L'invio automatico lo fa GitHub Actions (update_prices.py --alerts); la dashboard mostra
l'anteprima e può mandare una mail di prova.
"""
from __future__ import annotations

import base64
import html
import re
import io
import json
import smtplib
import ssl
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd

from . import indicators as ind
from .scan import run_setup

PATH = "alerts.json"
MAX_CHARTS = 15

DEFAULT = {"enabled": False, "email": "", "setup": "", "setup_def": None, "send_empty": False}   # formato vecchio (1 alert)

# Più alert per utente. mode: "new" = solo i titoli entrati nell'ultima seduta; "last10" = gli ultimi 10 segnali
# del setup, con l'etichetta NEW su quelli nuovi. time: "close" = subito dopo la chiusura USA (~22:05 in Italia)
# oppure un'ora italiana "HH:00" (si usa l'ultima seduta disponibile).
ALERT_DEFAULT = {"id": "", "enabled": True, "email": "", "setup": "", "setup_def": None, "mode": "new",
                 "time": "close", "send_empty": False}
MODES = ("new", "last10")
TIMES = ["close"] + [f"{h:02d}:00" for h in range(24)]
LAST_N = 10
GRACE_HOURS = 3          # GitHub può ritardare le esecuzioni programmate: l'alert parte entro 3 ore dall'orario


# --------------------------------------------------------------------------- impostazioni
def recipients(text: str) -> list[str]:
    """Più indirizzi separati da virgola, punto e virgola, spazi o a capo (senza doppioni)."""
    import re

    out = []
    for a in re.split(r"[,;\s]+", text or ""):
        a = a.strip().lower()
        if a and a not in out:
            out.append(a)
    return out


def valid(addr: str) -> bool:
    import re

    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", addr))


def normalize(raw) -> list[dict]:
    """Elenco degli alert da alerts.json (anche dal formato vecchio con un solo alert)."""
    import uuid
    if isinstance(raw, dict) and isinstance(raw.get("alerts"), list):
        items = raw["alerts"]
    elif isinstance(raw, dict) and (raw.get("setup") or raw.get("email")):
        items = [{**raw, "mode": "new", "time": "close"}]
    else:
        items = []
    out = []
    for a in items:
        a = {**ALERT_DEFAULT, **{k: v for k, v in a.items() if k in ALERT_DEFAULT}}
        a["id"] = a["id"] or uuid.uuid4().hex[:8]
        a["mode"] = a["mode"] if a["mode"] in MODES else "new"
        a["time"] = a["time"] if a["time"] in TIMES else "close"
        out.append(a)
    return out


def load(store) -> list[dict]:
    try:
        return normalize(json.loads(store.read_text(PATH) or "{}"))
    except Exception:
        return []


def save(store, items: list[dict]) -> list[dict]:
    clean = [{k: a.get(k, v) for k, v in ALERT_DEFAULT.items()} for a in items]
    store.write_text(PATH, json.dumps({"alerts": clean}, indent=1, ensure_ascii=False), "Alert email")
    return clean


def due(time_: str, now) -> bool:
    """Alert a orario fisso: da inviare se l'ora italiana è tra l'orario scelto e le 3 ore successive."""
    if time_ == "close":
        return False
    h = int(time_[:2])
    start = now.replace(hour=h, minute=0, second=0, microsecond=0)
    return start <= now < start + pd.Timedelta(hours=GRACE_HOURS)


def resolve_setup(settings: dict, setups: list[dict]) -> dict | None:
    """Il setup salvato con quel nome; se è stato rinominato o cancellato, la copia presa al salvataggio."""
    by_name = {s["name"]: s for s in setups}
    return by_name.get(settings.get("setup")) or settings.get("setup_def")


# --------------------------------------------------------------------------- nuovi segnali
def last_session(prices: dict[str, pd.DataFrame]) -> str:
    dates = [df.index[-1] for df in prices.values() if df is not None and len(df)]
    return str(max(dates).date()) if dates else ""


def select(setup: dict, prices: dict, universe: pd.DataFrame | None, day: str, mode: str) -> pd.DataFrame:
    """Righe della mail: i nuovi del giorno, oppure gli ultimi 10 segnali (colonna _new = entrato nell'ultima seduta)."""
    if mode != "last10":
        new = find_new(setup, prices, universe, day)
        new["_new"] = True
        return new
    res = run_setup(setup, prices, universe)
    if res.empty or "signal_date" not in res:
        return res.iloc[0:0] if len(res.columns) else res
    res = res.sort_values("signal_date", ascending=False, kind="stable").head(LAST_N).reset_index(drop=True)
    res["_new"] = res["signal_date"].astype(str).str[:10] == day
    return res


def find_new(setup: dict, prices: dict, universe: pd.DataFrame | None = None, day: str | None = None) -> pd.DataFrame:
    """Titoli entrati nello screener nell'ultima seduta (sfondo giallo nella dashboard)."""
    day = day or last_session(prices)
    res = run_setup(setup, prices, universe)
    if res.empty or "signal_date" not in res:
        return res.iloc[0:0] if len(res.columns) else res
    return res[res["signal_date"].astype(str).str[:10] == day].reset_index(drop=True)


# --------------------------------------------------------------------------- grafico (immagine)
def chart_png(daily: pd.DataFrame, symbol: str, name: str = "", overlay=None, weeks: int = 156) -> bytes:
    """Candele settimanali (ultimi ~3 anni) con resistenza, supporto e target, più i pannelli di volume e
    RSI (14, Wilder, con livelli 30/70) come nel grafico della dashboard. Tema scuro."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from .setups import _rsi

    # divergenza giornaliera: ultimi ~6 mesi in giornaliero, così si vedono i due minimi e l'RSI corrispondente
    daily_mode = isinstance(overlay, ind.Divergence) and overlay.timeframe == "D"
    wall = daily if daily_mode else ind.to_weekly(daily)
    n_bars = 130 if daily_mode else weeks
    rsi = _rsi(wall["Close"], 14).tail(n_bars)
    w = wall.tail(n_bars)
    # stesse proporzioni dei grafici della dashboard: prezzi 400 · volume 90 · RSI 175
    fig, (ax, axv, axr) = plt.subplots(3, 1, figsize=(10, 7.4), dpi=100, sharex=True,
                                       gridspec_kw={"height_ratios": [400, 90, 175], "hspace": 0.06})
    bg = "#0b1120"
    fig.patch.set_facecolor(bg)
    for a_ in (ax, axv, axr):
        a_.set_facecolor(bg)
    x = range(len(w))
    for i, (_, r) in zip(x, w.iterrows()):
        up = r.Close >= r.Open
        c = "#26a69a" if up else "#ef5350"
        ax.vlines(i, r.Low, r.High, color=c, linewidth=0.9)
        lo, hi = sorted((r.Open, r.Close))
        ax.add_patch(matplotlib.patches.Rectangle((i - 0.33, lo), 0.66, max(hi - lo, (r.High - r.Low) * 0.01 + 1e-9),
                                                  color=c))
    if isinstance(overlay, ind.Divergence):
        def _xi(ts):
            pos = w.index.searchsorted(pd.Timestamp(ts))
            return min(max(int(pos), 0), len(w) - 1)
        x1, x2 = _xi(overlay.t1), _xi(overlay.t2)
        ax.plot([x1, x2], [overlay.p1, overlay.p2], color="#facc15", linewidth=1.6)
        for xx, yy in ((x1, overlay.p1), (x2, overlay.p2)):
            ax.plot([xx], [yy], marker="o", markersize=9, markerfacecolor="none", markeredgecolor="#facc15", markeredgewidth=1.4)
        # etichette con i valori: prezzo dei due punti (il secondo con la variazione) e RSI dei due punti
        bull = overlay.kind == "bullish"
        lab = dict(color="#0b1120", fontsize=8.5, fontweight="bold", ha="center",
                   va="top" if bull else "bottom", bbox=dict(boxstyle="round,pad=0.25", fc="#facc15", ec="none"))
        off = -10 if bull else 10
        chg = overlay.p2 / overlay.p1 - 1
        ax.annotate(f"{overlay.p1:,.2f}", (x1, overlay.p1), xytext=(0, off), textcoords="offset points", **lab)
        ax.annotate(f"{overlay.p2:,.2f} ({chg:+.1%})", (x2, overlay.p2), xytext=(0, off), textcoords="offset points", **lab)
        xm = _xi(overlay.tm) if getattr(overlay, "tm", None) is not None else None
        if xm is not None:                           # divergenza su 3 punti: anche il punto di mezzo
            ax.plot([xm], [overlay.pm], marker="o", markersize=9, markerfacecolor="none", markeredgecolor="#facc15",
                    markeredgewidth=1.4)
            ax.annotate(f"{overlay.pm:,.2f}", (xm, overlay.pm), xytext=(0, off), textcoords="offset points", **lab)
        lo_, hi_ = ax.get_ylim()                     # spazio per le etichette sotto (o sopra) i due punti
        ax.set_ylim(lo_ - (hi_ - lo_) * 0.09, hi_) if bull else ax.set_ylim(lo_, hi_ + (hi_ - lo_) * 0.09)
        if daily_mode or overlay.timeframe == "W":     # la linea sull'RSI: minimo più alto / massimo più basso
            axr.plot([x1, x2], [overlay.r1, overlay.r2], color="#facc15", linewidth=1.6)
            for xx, yy in ((x1, overlay.r1), (x2, overlay.r2)):
                axr.plot([xx], [yy], marker="o", markersize=8, markerfacecolor="none", markeredgecolor="#facc15", markeredgewidth=1.3)
            axr.annotate(f"RSI {overlay.r1:.0f}", (x1, overlay.r1), xytext=(0, off), textcoords="offset points", **lab)
            axr.annotate(f"RSI {overlay.r2:.0f}", (x2, overlay.r2), xytext=(0, off), textcoords="offset points", **lab)
            if xm is not None:
                axr.plot([xm], [overlay.rm], marker="o", markersize=8, markerfacecolor="none", markeredgecolor="#facc15",
                         markeredgewidth=1.3)
                axr.annotate(f"RSI {overlay.rm:.0f}", (xm, overlay.rm), xytext=(0, off), textcoords="offset points", **lab)
    if isinstance(overlay, ind.Base):
        for val, col, ls, lab in ((overlay.resistance, "#f59e0b", "-", "Resistance"),
                                  (overlay.support, "#2dd4bf", "-", "Support"),
                                  (overlay.target, "#22c55e", "--", "Target")):
            ax.axhline(val, color=col, linestyle=ls, linewidth=1.4 if ls == "-" else 1)
            ax.text(len(w) - 0.5, val, f" {lab} {val:,.2f}", color=col, fontsize=8.5, va="bottom", ha="right",
                    fontweight="bold")
    last = float(w["Close"].iloc[-1])
    ax.axhline(last, color="#e2e8f0", linestyle=":", linewidth=0.8)
    ax.set_xlim(-1, len(w) + 0.5)
    step = max(1, len(w) // 8)
    # volume
    cols = ["#26a69a" if c >= o else "#ef5350" for o, c in zip(w["Open"], w["Close"])]
    axv.bar(list(x), w["Volume"].to_numpy(), width=0.7, color=cols, alpha=0.55)
    axv.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: f"{v / 1e9:.1f}B" if v >= 1e9 else (f"{v / 1e6:.0f}M" if v >= 1e6 else (f"{v / 1e3:.0f}K" if v > 0 else "0"))))
    axv.set_ylim(0, float(w["Volume"].max()) * 1.15 or 1)
    axv.text(0.005, 0.92, "Volume", transform=axv.transAxes, color="#e2e8f0", fontsize=8, va="top",
             bbox={"facecolor": bg, "edgecolor": "none", "pad": 1.5})
    # RSI
    axr.plot(list(x), rsi.to_numpy(), color="#a78bfa", linewidth=1.3)
    for lvl in (70, 30):
        axr.axhline(lvl, color="#facc15", linestyle="--", linewidth=0.8)
    axr.set_ylim(0, 100)      # (le etichette dell'RSI restano dentro il pannello anche vicino a 0)
    axr.set_yticks([30, 50, 70])
    last_rsi = rsi.dropna().iloc[-1] if rsi.notna().any() else float("nan")
    axr.text(0.005, 0.95, f"RSI 14  {last_rsi:.1f}", transform=axr.transAxes, color="#a78bfa", fontsize=8,
             va="top", fontweight="bold", bbox={"facecolor": bg, "edgecolor": "none", "pad": 1.5})
    axr.set_xticks(list(range(0, len(w), step)))
    axr.set_xticklabels([w.index[i].strftime("%d %b" if daily_mode else "%b %y") for i in range(0, len(w), step)])
    for a_ in (ax, axv, axr):
        a_.tick_params(colors="#e2e8f0", labelsize=8.5)
        a_.yaxis.tick_right()
        for s in a_.spines.values():
            s.set_color("#1f2a3d")
        a_.grid(color="#152033", linewidth=0.6)
    title = f"{symbol}  {name}" if name and name != symbol else symbol
    ax.set_title(f"{title}   ·   {'daily' if daily_mode else 'weekly'}   ·   last {last:,.2f}", color="#e2e8f0", fontsize=11, loc="left",
                 fontweight="bold")
    fig.subplots_adjust(left=0.02, right=0.93, top=0.94, bottom=0.06)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=bg)
    plt.close(fig)
    return buf.getvalue()


# --------------------------------------------------------------------------- email
_COLS = [("symbol", "Ticker", None), ("name", "Name", None), ("close", "Close", "{:,.2f}"),
         ("base_weeks", "Base (wks)", "{:.0f}"), ("resistance", "Resistance", "{:,.2f}"),
         ("dist_to_res", "Dist. to res.", "{:+.1%}"), ("target", "Target", "{:,.2f}"),
         ("upside_to_target", "Upside", "{:+.0%}"), ("market_cap", "Market cap", "big")]


_SKIP = {"symbol", "name", "close", "market_cap", "signal_date", "date", "sector", "avg_volume",
         "avg_dollar_volume", "base_since", "support", "sup_touches", "res_touches", "swings", "touches_up",
         "touches_lo", "vol_dryup", "prior_advance", "channel_upper", "channel_lower", "high_52w"}


def email_columns(new: pd.DataFrame) -> list[tuple]:
    """Ticker, nome e chiusura, poi le metriche del setup (al massimo 6), poi market cap."""
    if "base_weeks" in new.columns:
        return _COLS
    from .ui import _ordered_cols, colspec   # solo pandas e testi: niente Streamlit
    metric = [c for c in _ordered_cols(new) if c not in _SKIP][:6]
    return (_COLS[:3] + [(c, colspec(c)[0], colspec(c)[2]) for c in metric] + [_COLS[-1]])


_NAME_TAIL = re.compile(r"[\s,\-]*\b(class [a-z]\b.*|common stock.*|ordinary shares.*|american depositary .*|"
                        r"depositary shares.*|sponsored adr.*|adr\b.*|common shares.*|shares of beneficial .*|"
                        r"units?\b.*|warrants?\b.*)$", re.I)


def short_name(name) -> str:
    """Toglie le code tipo "Common Stock", "Ordinary Shares", "American Depositary Shares"."""
    n = _NAME_TAIL.sub("", str(name or "")).strip(" ,-")
    return n or str(name or "")


def _big(x) -> str:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return "–"
    for u, d in (("T", 1e12), ("B", 1e9), ("M", 1e6)):
        if abs(x) >= d:
            return f"{x / d:,.1f}{u}"
    return f"{x:,.0f}"


def _fmt(v, f) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "–"
    if f == "big":
        return _big(v)
    if f:
        try:
            return f.format(float(v))
        except (TypeError, ValueError):
            return html.escape(str(v))
    return html.escape(str(v))


def build_email(setup_name: str, day: str, new: pd.DataFrame, prices: dict, app_url: str = "",
                inline: str = "cid", mode: str = "new") -> tuple[str, str, dict[str, bytes]]:
    """Ritorna (oggetto, html, immagini). inline="cid" per la mail, "data" per l'anteprima nella dashboard.
    mode="last10": gli ultimi segnali del setup, con l'etichetta verde NEW su quelli dell'ultima seduta."""
    d = pd.Timestamp(day)
    day_txt = f"{d:%b} {d.day}, {d.year}" if day else ""
    n = len(new)
    last10 = mode == "last10"
    n_new = int(new["_new"].sum()) if last10 and "_new" in new else n
    if last10:
        subject = (f"PB Screener · {n_new} new · latest {n} signals · {setup_name} · {day_txt}" if n
                   else f"PB Screener · no signals · {setup_name} · {day_txt}")
    else:
        subject = (f"PB Screener · {n} new signal{'s' if n != 1 else ''} · {setup_name} · {day_txt}" if n
                   else f"PB Screener · no new signals · {setup_name} · {day_txt}")
    T, B, P = "#e2e8f0", "#1f2a3d", "#131c2e"
    cols = email_columns(new)
    if last10:      # data del segnale dopo il ticker
        cols = cols[:1] + [("signal_date", "Signal date", None)] + cols[1:]
    head = "".join(f'<th style="text-align:left;padding:8px 10px;border-bottom:1px solid {B};color:{T};'
                   f'font-size:12px;font-weight:600">{h}</th>' for _, h, _ in cols)
    rows, images, charts = [], {}, []
    for i, r in new.iterrows():
        cells = []
        for c, _, f in cols:
            v = r.get(c) if c in new.columns else None
            color = T
            if c == "dist_to_res" and v is not None and pd.notna(v):
                color = "#22c55e" if v > 0 else "#f59e0b"
            if c == "upside_to_target" and v is not None and pd.notna(v):
                color = "#22c55e" if v > 0 else "#ef4444"
            weight = "700" if c == "symbol" else "400"
            if c == "name":
                v = short_name(v)
            txt = _fmt(str(v)[:10] if c == "signal_date" and v is not None else v, f)
            if c == "symbol" and last10 and bool(r.get("_new")):
                txt += ('&nbsp;<span style="background:#22c55e;color:#052e16;font-size:10px;font-weight:800;'
                        'padding:2px 6px;border-radius:4px;letter-spacing:.05em">NEW</span>')
            cells.append(f'<td style="padding:8px 10px;border-bottom:1px solid {B};color:{color};font-size:13px;'
                         f'font-weight:{weight};{"min-width:120px;max-width:200px" if c == "name" else "white-space:nowrap"}">'
                         f'{txt}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
        sym = r["symbol"]
        if i < MAX_CHARTS and sym in prices:
            try:
                png = chart_png(prices[sym], sym, short_name(r.get("name", "")), r.get("_overlay"))
            except Exception:
                continue
            cid = f"chart{i}"
            images[cid] = png
            src = f"cid:{cid}" if inline == "cid" else "data:image/png;base64," + base64.b64encode(png).decode()
            charts.append(f'<div style="margin:0 0 18px"><img src="{src}" alt="{html.escape(sym)}" width="720" '
                          f'style="width:100%;max-width:100%;height:auto;box-sizing:border-box;border:1px solid {B};'
                          f'border-radius:8px;display:block"></div>')
    if n:
        # tabella e grafici nello stesso contenitore: i grafici prendono sempre la larghezza della tabella
        body = (f'<table role="presentation" cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse">'
                f'<tr><td style="padding:0">'
                f'<table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:{P};'
                f'border:1px solid {B};border-radius:8px">'
                f'<thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></td></tr>'
                f'<tr><td style="padding:22px 0 0">{"".join(charts)}</td></tr></table>')
        if n > MAX_CHARTS:
            body += f'<p style="color:{T};font-size:12px">Charts shown for the first {MAX_CHARTS} tickers.</p>'
    else:
        body = (f'<p style="color:{T};font-size:14px">No ticker currently meets this setup.</p>' if last10 else
                f'<p style="color:{T};font-size:14px">No ticker entered the screener on this session.</p>')
    link = (f'<p style="margin:22px 0 0"><a href="{html.escape(app_url)}" style="color:#2dd4bf;font-size:13px">'
            f'Open PB Technical Screener</a></p>') if app_url else ""
    page = (f'<div style="background:#0b1120;padding:24px 18px;font-family:Inter,Segoe UI,Roboto,Arial,sans-serif">'
            f'<table role="presentation" align="center" cellspacing="0" cellpadding="0" '
            f'style="width:100%;max-width:720px;margin:0 auto;border-collapse:collapse"><tr><td style="padding:0">'
            f'<div style="font-size:18px;font-weight:700;letter-spacing:.04em;color:{T}">PB TECHNICAL '
            f'<span style="color:#2dd4bf">SCREENER</span></div>'
            f'<div style="margin:16px 0 14px;font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:{T}">'
            f'<span style="color:#2dd4bf;font-weight:700">{html.escape(setup_name)}</span>'
            f'&nbsp;&nbsp;·&nbsp;&nbsp;{"latest signals · prices of " if last10 else "new signals on "}{day_txt}</div>'
            f'{body}{link}'
            f'<p style="color:{T};font-size:11px;margin-top:26px;opacity:.85">Technical screening tool, not investment '
            f'advice. You receive this email because alerts are enabled in PB Technical Screener (tab Alerts).</p>'
            f'</td></tr></table></div>')
    return subject, page, images


def send_email(smtp: dict, to: str, subject: str, html_body: str, images: dict[str, bytes]) -> None:
    """smtp = {host, port, user, password, sender}. Gmail: host smtp.gmail.com, port 465, password per le app."""
    msg = MIMEMultipart("related")
    msg["Subject"] = subject
    msg["From"] = smtp.get("sender") or smtp["user"]
    msg["To"] = to
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText("New signals from PB Technical Screener: open this email in HTML view.", "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)
    for cid, png in images.items():
        img = MIMEImage(png, "png")
        img.add_header("Content-ID", f"<{cid}>")
        img.add_header("Content-Disposition", "inline", filename=f"{cid}.png")
        msg.attach(img)
    host, port = smtp.get("host") or "smtp.gmail.com", int(smtp.get("port") or 465)
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
            s.login(smtp["user"], smtp["password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(smtp["user"], smtp["password"])
            s.send_message(msg)
