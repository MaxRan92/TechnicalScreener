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

DEFAULT = {"enabled": False, "email": "", "setup": "", "setup_def": None, "send_empty": False}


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


def load(store) -> dict:
    try:
        return {**DEFAULT, **json.loads(store.read_text(PATH) or "{}")}
    except Exception:
        return dict(DEFAULT)


def save(store, settings: dict) -> dict:
    clean = {k: settings.get(k, v) for k, v in DEFAULT.items()}
    store.write_text(PATH, json.dumps(clean, indent=1, ensure_ascii=False), "Alert email")
    return clean


def resolve_setup(settings: dict, setups: list[dict]) -> dict | None:
    """Il setup salvato con quel nome; se è stato rinominato o cancellato, la copia presa al salvataggio."""
    by_name = {s["name"]: s for s in setups}
    return by_name.get(settings.get("setup")) or settings.get("setup_def")


# --------------------------------------------------------------------------- nuovi segnali
def last_session(prices: dict[str, pd.DataFrame]) -> str:
    dates = [df.index[-1] for df in prices.values() if df is not None and len(df)]
    return str(max(dates).date()) if dates else ""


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
    fig, (ax, axv, axr) = plt.subplots(3, 1, figsize=(10, 6.2), dpi=100, sharex=True,
                                       gridspec_kw={"height_ratios": [3.3, 0.9, 1.1], "hspace": 0.06})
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
        ax.text(x2, overlay.p2, "  " + ("LL" if overlay.kind == "bullish" else "HH"), color="#facc15", fontsize=9,
                fontweight="bold", va="top" if overlay.kind == "bullish" else "bottom")
        if daily_mode:     # la stessa linea sull'RSI: minimo più alto (rialzista) / massimo più basso (ribassista)
            axr.plot([x1, x2], [overlay.r1, overlay.r2], color="#facc15", linewidth=1.6)
            for xx, yy in ((x1, overlay.r1), (x2, overlay.r2)):
                axr.plot([xx], [yy], marker="o", markersize=8, markerfacecolor="none", markeredgecolor="#facc15", markeredgewidth=1.3)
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
    axr.set_ylim(0, 100)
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
                inline: str = "cid") -> tuple[str, str, dict[str, bytes]]:
    """Ritorna (oggetto, html, immagini). inline="cid" per la mail, "data" per l'anteprima nella dashboard."""
    d = pd.Timestamp(day)
    day_txt = f"{d:%b} {d.day}, {d.year}" if day else ""
    n = len(new)
    subject = (f"PB Screener · {n} new signal{'s' if n != 1 else ''} · {setup_name} · {day_txt}" if n
               else f"PB Screener · no new signals · {setup_name} · {day_txt}")
    T, B, P = "#e2e8f0", "#1f2a3d", "#131c2e"
    cols = email_columns(new)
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
            cells.append(f'<td style="padding:8px 10px;border-bottom:1px solid {B};color:{color};font-size:13px;'
                         f'font-weight:{weight};white-space:nowrap">{_fmt(v, f)}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
        sym = r["symbol"]
        if i < MAX_CHARTS and sym in prices:
            try:
                png = chart_png(prices[sym], sym, str(r.get("name", "") or ""), r.get("_overlay"))
            except Exception:
                continue
            cid = f"chart{i}"
            images[cid] = png
            src = f"cid:{cid}" if inline == "cid" else "data:image/png;base64," + base64.b64encode(png).decode()
            charts.append(f'<div style="margin:0 0 18px"><img src="{src}" alt="{html.escape(sym)}" width="680" '
                          f'style="width:100%;max-width:680px;border:1px solid {B};border-radius:8px;display:block"></div>')
    if n:
        body = (f'<table cellspacing="0" cellpadding="0" style="width:100%;border-collapse:collapse;background:{P};'
                f'border:1px solid {B};border-radius:8px">'
                f'<thead><tr>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
                f'<div style="height:22px"></div>{"".join(charts)}')
        if n > MAX_CHARTS:
            body += f'<p style="color:{T};font-size:12px">Charts shown for the first {MAX_CHARTS} tickers.</p>'
    else:
        body = f'<p style="color:{T};font-size:14px">No ticker entered the screener on this session.</p>'
    link = (f'<p style="margin:22px 0 0"><a href="{html.escape(app_url)}" style="color:#2dd4bf;font-size:13px">'
            f'Open PB Technical Screener</a></p>') if app_url else ""
    page = (f'<div style="background:#0b1120;padding:24px 18px;font-family:Inter,Segoe UI,Roboto,Arial,sans-serif">'
            f'<div style="max-width:720px;margin:0 auto">'
            f'<div style="font-size:18px;font-weight:700;letter-spacing:.04em;color:{T}">PB TECHNICAL '
            f'<span style="color:#2dd4bf">SCREENER</span></div>'
            f'<div style="margin:16px 0 14px;font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:{T}">'
            f'<span style="color:#2dd4bf;font-weight:700">{html.escape(setup_name)}</span>'
            f'&nbsp;&nbsp;·&nbsp;&nbsp;new signals on {day_txt}</div>'
            f'{body}{link}'
            f'<p style="color:{T};font-size:11px;margin-top:26px;opacity:.85">Technical screening tool, not investment '
            f'advice. You receive this email because alerts are enabled in PB Technical Screener (tab Alerts).</p>'
            f'</div></div>')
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
