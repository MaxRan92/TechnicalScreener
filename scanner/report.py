"""Report PDF della scheda Systematic: setup, regole, campione, portafoglio, risultati, grafici e trade.

build_pdf(...) restituisce i byte del PDF. Grafici con matplotlib (Figure, senza pyplot: si può usare in un
thread), impaginazione con reportlab. Font DejaVu (incluso in matplotlib) per i simboli come ≤ e →.
"""
from __future__ import annotations

import io
import os
from datetime import datetime

import numpy as np
import pandas as pd

from . import library
from . import systematic as sy
from .i18n import fmt_date, t

TEAL, TEAL_D, RED, GREEN, GREY, AMBER, INK = "#14b8a6", "#0f766e", "#dc2626", "#16a34a", "#64748b", "#d97706", "#0f172a"


# --------------------------------------------------------------------------- formati
def _pct(x, d=1, sign=True) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    return f"{x:+.{d}%}" if sign else f"{x:.{d}%}"


def _num(x, fmt="{:.2f}") -> str:
    return fmt.format(x) if x is not None and np.isfinite(x) else "–"


def _day(n) -> str:
    return fmt_date(pd.Timestamp(int(n), unit="D")) if n is not None and int(n) >= 0 else "–"


def _when(x) -> str:
    """Data leggibile da epoch (secondi) o da testo ISO; '–' se manca."""
    if x in (None, ""):
        return "–"
    try:
        try:
            ts = pd.Timestamp(float(x), unit="s")            # epoch in secondi (anche come testo)
        except (TypeError, ValueError):
            ts = pd.Timestamp(str(x))
        return fmt_date(ts.date().isoformat())
    except Exception:
        return str(x)


def _iso(n) -> str:
    return str(pd.Timestamp(int(n), unit="D").date()) if n is not None and int(n) >= 0 else ""


# --------------------------------------------------------------------------- testi delle regole
def describe_rules(r: dict) -> list[tuple[str, str]]:
    long_ = r.get("direction", "long") == "long"
    rows = [(t("sy.direction"), t("sy.long") if long_ else t("sy.short"))]
    e = r.get("entry", "open")
    rows.append((t("sy.entry"), t(f"sy.e_{e}") + (f" · {t('sy.entry_valid')}: {int(r.get('entry_valid', 3))}" if e == "stop" else "")))

    def kind(prefix, typ, v, unit_pct=True):
        if typ in (None, "none") or not v:
            return t("sy.none")
        lab = t(f"sy.{prefix}_{typ}")
        if typ == "pct":
            return f"{lab}: {v:.1%}"
        if typ == "atr":
            return f"{lab}: {v:g} × ATR"
        if typ == "low":
            return f"{lab}: {int(v)}"
        if typ == "r":
            return f"{lab}: {v:g} R"
        return f"{lab}: {v}"
    rows.append((t("sy.sl"), kind("sl", r.get("sl_type"), r.get("sl"))))
    rows.append((t("sy.tp"), kind("tp", r.get("tp_type"), r.get("tp"))))
    rows.append((t("sy.trail"), kind("tr", r.get("trail_type"), r.get("trail"))))
    tu, tv = r.get("time_unit", "none"), int(r.get("time", 0) or 0)
    rows.append((t("sy.time"), t("sy.t_none") if tu == "none" or not tv else f"{tv} {t('sy.t_' + tu).lower()}"))
    mm, mv = r.get("max_loss_mode", "none"), float(r.get("max_loss", 0) or 0)
    rows.append((t("sy.ml"), t("sy.ml_none") if mm not in ("cap", "skip") or not mv
                 else t(f"sy.ml_{mm}").replace("X%", f"{mv:.0%}")))
    rows.append((t("sy.cost"), f"{float(r.get('cost', 0)):.2%}"))
    return rows


def describe_sample(sample: dict, one: bool, span: tuple[int, int] | None = None) -> list[tuple[str, str]]:
    a, b = int(sample.get("from", 0)), int(sample.get("to", 0))
    if span:
        a, b = max(a, span[0]), min(b, span[1])
    rows = [(t("sy.from") + " – " + t("sy.to"), f"{_iso(a)} → {_iso(b)}"),
            (t("sy.mode"), t("sy.m_all") if sample.get("mode") != "random"
             else f"{t('sy.m_random')}: N = {int(sample.get('n', 0)):,} (seed {int(sample.get('seed', 0))})"),
            (t("sy.one"), "✓" if one else "–")]
    return rows


def describe_port(port: dict) -> list[tuple[str, str]]:
    cash = port.get("cash", "none")
    cash_txt = t(f"sy.cash_{cash}") + (f" {float(port.get('cash_rate', 0)):.2%}" if cash == "fixed" else "")
    return [(t("sy.capital"), f"${float(port.get('capital', 0)):,.0f}"), (t("sy.maxpos"), str(int(port.get("max_pos", 0)))),
            (t("sy.size"), f"{float(port.get('size', 0)):.0%}"), (t("sy.cash"), cash_txt)]


# --------------------------------------------------------------------------- grafici (stile chiaro, da stampa)
def _fig(w=7.2, h=2.9, rows=1, ratios=None):
    from matplotlib.figure import Figure
    fig = Figure(figsize=(w, h), dpi=200)
    axes = fig.subplots(rows, 1, sharex=True, gridspec_kw={"height_ratios": ratios} if ratios else None)
    for ax in np.atleast_1d(axes):
        ax.set_facecolor("white")
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#cbd5e1")
        ax.tick_params(colors="#334155", labelsize=7)
        ax.grid(True, color="#e2e8f0", linewidth=0.6)
        ax.yaxis.label.set_size(7.5)
        ax.xaxis.label.set_size(7.5)
    fig.patch.set_facecolor("white")
    return fig, axes


def _png(fig) -> io.BytesIO:
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    FigureCanvasAgg(fig)
    buf = io.BytesIO()
    fig.tight_layout(pad=0.6)
    fig.savefig(buf, format="png", dpi=200, facecolor="white")
    buf.seek(0)
    return buf


def chart_distribution(closed: pd.DataFrame, s: dict) -> io.BytesIO:
    import matplotlib.ticker as mt
    r = closed["ret"].to_numpy(dtype=float)
    lo, hi = np.percentile(r, 1), np.percentile(r, 99)
    rc = np.clip(r, lo, hi) * 100
    fig, ax = _fig()
    bins = np.linspace(rc.min(), rc.max(), 50)
    ax.hist(rc[rc > 0], bins=bins, color=GREEN, alpha=.85, label=None)
    ax.hist(rc[rc <= 0], bins=bins, color=RED, alpha=.85)
    for v, c, lab in ((s["mean"] * 100, TEAL_D, t("sy.mean_lbl")), (s["median"] * 100, INK, t("sy.median_lbl"))):
        ax.axvline(v, color=c, linestyle="--", linewidth=1.2)
        ax.text(v, ax.get_ylim()[1] * .97, f" {lab} {v:+.1f}%", color=c, fontsize=7, va="top", fontweight="bold")
    ax.set_xlabel(t("sy.ax_ret"))
    ax.set_ylabel(t("sy.ax_n"))
    ax.xaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    return _png(fig)


def chart_equity(p: dict, mc: dict, capital: float) -> io.BytesIO:
    import matplotlib.dates as md
    cv = p["curve"]
    fig, (ax, axd, axw) = _fig(7.2, 4.6, rows=3, ratios=[3, 1, 1])
    band = (mc or {}).get("band")
    if band is not None and len(band):
        ax.fill_between(band["date"], band["p5"], band["p95"], color=TEAL, alpha=.12, linewidth=0, label=t("sy.lg_mc90"))
        ax.fill_between(band["date"], band["p25"], band["p75"], color=TEAL, alpha=.25, linewidth=0, label=t("sy.lg_mc50"))
    cc = p.get("cash_curve")
    if cc is not None and len(cc):
        ax.plot(cc["date"], cc["equity"], color=GREY, linestyle="--", linewidth=1, label=t("sy.lg_cash"))
    ax.plot(cv["date"], cv["equity"], color=TEAL_D, linewidth=1.5, label=t("sy.lg_port"))
    vals = np.r_[cv["equity"].to_numpy(), band["p95"].to_numpy() if band is not None and len(band) else []]
    if vals.max() / max(vals.min(), 1) > 4:
        ax.set_yscale("log")
    ax.yaxis.set_major_formatter(__import__("matplotlib.ticker", fromlist=["x"]).FuncFormatter(lambda v, _: f"${v:,.0f}"))
    ax.set_ylabel(t("sy.ax_equity"))
    ax.legend(fontsize=6.5, frameon=False, loc="upper left", ncol=2)
    axd.fill_between(cv["date"], cv["dd"] * 100, 0, color=RED, alpha=.35, linewidth=0, step="post")
    axd.set_ylabel(t("sy.ax_dd") + " %")
    tl = p.get("timeline")
    if tl is not None and len(tl):
        axw.fill_between(tl["date"], tl["invested"].clip(lower=0) * 100, 0, color="#38bdf8", alpha=.45, linewidth=0, step="post")
    axw.set_ylabel(t("sy.ax_work") + " %")
    axw.xaxis.set_major_formatter(md.DateFormatter("%m/%Y"))
    return _png(fig)


def chart_after(b: dict) -> io.BytesIO | None:
    dr, cdr = b.get("drift"), b.get("ctrl_drift")
    if dr is None:
        return None
    bdr = (b.get("after") or {}).get("bench_drift")
    fig, ax = _fig(7.2, 3.0)
    x = dr["bar"]
    ax.fill_between(x, dr["p25"] * 100, dr["p75"] * 100, color=TEAL, alpha=.15, linewidth=0, label=t("sy.lg_band"))
    ax.plot(x, dr["mean"] * 100, color=TEAL_D, linewidth=1.8, label=t("sy.lg_mean"))
    ax.plot(x, dr["median"] * 100, color=INK, linestyle="--", linewidth=1, label=t("sy.lg_median"))
    if cdr is not None:
        ax.plot(cdr["bar"], cdr["mean"] * 100, color=GREY, linewidth=1.2, label=t("sy.lg_ctrl"))
    if bdr is not None:
        ax.plot(bdr["bar"], bdr["mean"] * 100, color=AMBER, linestyle=":", linewidth=1.6, label=t("sy.lg_spy"))
    ax.axhline(0, color="#94a3b8", linewidth=0.8)
    ax.set_xlabel(t("sy.ax_bars"))
    ax.set_ylabel("%")
    ax.legend(fontsize=6.3, frameon=False, loc="upper left", ncol=2)
    return _png(fig)


def chart_years(yr: pd.DataFrame) -> io.BytesIO | None:
    if yr is None or not len(yr):
        return None
    fig, ax = _fig(7.2, 2.6)
    v = yr["mean"].to_numpy() * 100
    ax.bar(yr["year"].astype(str), v, color=[GREEN if a >= 0 else RED for a in v], alpha=.85)
    for i, (a, n) in enumerate(zip(v, yr["n"])):
        ax.text(i, max(a, 0), f"{n}", ha="center", va="bottom", fontsize=6, color=GREY)
    ax.axhline(0, color="#94a3b8", linewidth=0.8)
    ax.set_ylabel(t("sy.ax_avg") + " (%)")
    ax.tick_params(axis="x", labelrotation=90, labelsize=6.5)
    return _png(fig)


def chart_exits(closed: pd.DataFrame, s: dict) -> io.BytesIO | None:
    if not len(closed):
        return None
    from matplotlib.figure import Figure
    fig = Figure(figsize=(7.2, 2.7), dpi=200)
    ax1, ax2 = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1, 2]})
    for ax in (ax1, ax2):
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.tick_params(colors="#334155", labelsize=7)
        ax.grid(True, color="#e2e8f0", linewidth=0.6)
    rs = s.get("reasons", {})
    labs = [t(f"sy.r_{k}") for k in rs]
    ax1.barh(labs, [v * 100 for v in rs.values()], color=TEAL)
    ax1.set_xlabel("%", fontsize=7)
    ax1.set_title(t("sy.reasons"), fontsize=8)
    smp = closed.sample(n=min(2500, len(closed)), random_state=1)
    win = smp["ret"] > 0
    ax2.scatter(smp["mae"][win] * 100, smp["ret"][win] * 100, s=4, color=GREEN, alpha=.5)
    ax2.scatter(smp["mae"][~win] * 100, smp["ret"][~win] * 100, s=4, color=RED, alpha=.5)
    ax2.set_xlabel(t("sy.ax_mae"), fontsize=7)
    ax2.set_ylabel(t("sy.ax_ret"), fontsize=7)
    return _png(fig)


# --------------------------------------------------------------------------- disegno del pattern (vettoriale)
# I disegni della libreria sono SVG pensati per il tema scuro: qui diventano un disegno reportlab su fondo chiaro.
_LIGHT = {"#e2e8f0": "#1e293b", "#facc15": "#ca8a04", "#1f2a3d": "#cbd5e1", "#2dd4bf": "#0d9488", "#a78bfa": "#7c3aed",
          "#22c55e": "#16a34a", "#26a69a": "#14b8a6"}


def _path_points(d: str):
    """Comandi SVG assoluti M, L, H, V, C, Z → lista di (comando, punti)."""
    import re
    tok = re.findall(r"[MLHVCZ]|-?\d*\.?\d+(?:e-?\d+)?", d)
    out, i, cmd, x, y = [], 0, None, 0.0, 0.0
    while i < len(tok):
        if tok[i] in "MLHVCZ":
            cmd = tok[i]
            i += 1
            if cmd == "Z":
                out.append(("Z", []))
                continue
        if cmd in ("M", "L"):
            x, y = float(tok[i]), float(tok[i + 1])
            out.append((cmd, [(x, y)]))
            i += 2
            cmd = "L" if cmd == "M" else cmd
        elif cmd == "H":
            x = float(tok[i])
            out.append(("L", [(x, y)]))
            i += 1
        elif cmd == "V":
            y = float(tok[i])
            out.append(("L", [(x, y)]))
            i += 1
        elif cmd == "C":
            pts = [(float(tok[i + k]), float(tok[i + k + 1])) for k in (0, 2, 4)]
            x, y = pts[-1]
            out.append(("C", pts))
            i += 6
        else:
            i += 1
    return out


def pattern_drawing(svg: str, width: float, bold: str, regular: str):
    """SVG semplice (path, rect, circle, text) → Drawing reportlab, scalato a 'width' punti, con fondo chiaro."""
    import xml.etree.ElementTree as ET
    from reportlab.graphics.shapes import Circle, Drawing, Group, Path, Rect, String
    from reportlab.lib import colors

    root = ET.fromstring(svg)
    vb = [float(v) for v in (root.get("viewBox") or f"0 0 {root.get('width')} {root.get('height')}").split()]
    W0, H0 = vb[2], vb[3]
    k = width / W0

    def col(v):
        if not v or v == "none":
            return None
        return colors.HexColor(_LIGHT.get(v.lower(), v))

    def style(sh, el, filled):
        op = float(el.get("opacity", 1))
        st = col(el.get("stroke"))
        sh.strokeColor = st
        sh.strokeWidth = float(el.get("stroke-width", 1)) if st is not None else 0
        sh.fillColor = col(el.get("fill")) if filled else None
        sh.strokeOpacity = op
        sh.fillOpacity = op
        dash = el.get("stroke-dasharray")
        if dash:
            sh.strokeDashArray = [float(v) for v in dash.replace(",", " ").split()]
        if el.get("stroke-linejoin") == "round":
            sh.strokeLineJoin = 1
        if el.get("stroke-linecap") == "round":
            sh.strokeLineCap = 1

    shapes = [Rect(0, 0, W0, H0, rx=8, ry=8, fillColor=colors.HexColor("#f8fafc"),
                   strokeColor=colors.HexColor("#e2e8f0"), strokeWidth=0.8)]
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "path":
            pa = Path()
            for cmd, pts in _path_points(el.get("d", "")):
                if cmd == "M":
                    pa.moveTo(pts[0][0], H0 - pts[0][1])
                elif cmd == "L":
                    pa.lineTo(pts[0][0], H0 - pts[0][1])
                elif cmd == "C":
                    pa.curveTo(*[v for p_ in pts for v in (p_[0], H0 - p_[1])])
                elif cmd == "Z":
                    pa.closePath()
            fill = el.get("fill", "#000") != "none"
            style(pa, el, fill)
            shapes.append(pa)
        elif tag == "rect":
            x, y, w, h = (float(el.get(a_, 0)) for a_ in ("x", "y", "width", "height"))
            r = Rect(x, H0 - y - h, w, h)
            style(r, el, True)
            r.strokeColor = col(el.get("stroke"))
            shapes.append(r)
        elif tag == "circle":
            c = Circle(float(el.get("cx")), H0 - float(el.get("cy")), float(el.get("r")))
            style(c, el, el.get("fill", "#000") != "none")
            shapes.append(c)
        elif tag == "text" and (el.text or "").strip():
            anchor = {"end": "end", "middle": "middle"}.get(el.get("text-anchor"), "start")
            shapes.append(String(float(el.get("x", 0)), H0 - float(el.get("y", 0)), el.text.strip(),
                                 fontName=bold if el.get("font-weight") in ("700", "bold") else regular,
                                 fontSize=float(el.get("font-size", 12)), fillColor=col(el.get("fill")) or colors.black,
                                 textAnchor=anchor))
    dr = Drawing(width, H0 * k)
    dr.add(Group(*shapes, transform=(k, 0, 0, k, 0, 0)))
    return dr


# --------------------------------------------------------------------------- impaginazione
def _fonts() -> tuple[str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    import matplotlib
    base = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")
    try:
        if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(base, "DejaVuSans.ttf")))
            pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(base, "DejaVuSans-Bold.ttf")))
        return "DejaVu", "DejaVu-Bold"
    except Exception:
        return "Helvetica", "Helvetica-Bold"


def build_pdf(setup: dict, bt: dict, rules: dict, sample: dict, port: dict, one: bool, signals_info: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from xml.sax.saxutils import escape as esc

    F, FB = _fonts()
    body = ParagraphStyle("b", fontName=F, fontSize=8.8, leading=12, textColor=colors.HexColor("#1e293b"))
    small = ParagraphStyle("s", parent=body, fontSize=7.4, leading=9.8, textColor=colors.HexColor("#475569"))
    bullet = ParagraphStyle("bl", parent=body, leftIndent=9, firstLineIndent=-9, spaceAfter=2.5)
    h1 = ParagraphStyle("h1", fontName=FB, fontSize=18, leading=22, textColor=colors.HexColor(INK))
    h2 = ParagraphStyle("h2", fontName=FB, fontSize=11.5, leading=15, textColor=colors.HexColor(TEAL_D), spaceBefore=10,
                        spaceAfter=4)
    h3 = ParagraphStyle("h3", fontName=FB, fontSize=9, leading=12, textColor=colors.HexColor(INK), spaceBefore=6, spaceAfter=2)
    W = A4[0] - 3.2 * cm
    s, p_, mc = bt["stats"], bt["port"], bt.get("mc") or {}
    tr = bt["trades"]
    closed = tr[tr["reason"].isin(sy.CLOSED)]

    def kv_table(rows, cols=2, widths=None):
        if not rows:
            return Spacer(1, 2)
        cells, line = [], []
        for a, b in rows:
            line += [Paragraph(esc(str(a)), small), Paragraph(f"<b>{esc(str(b))}</b>", body)]
            if len(line) == 2 * cols:
                cells.append(line)
                line = []
        if line:
            cells.append(line + [""] * (2 * cols - len(line)))
        cw = widths or {2: [W * .26, W * .24], 3: [W * .2, W * .133], 4: [W * .155, W * .095]}[cols] * cols
        tb = Table(cells, colWidths=cw)
        tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
                                ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return tb

    def grid_table(df: pd.DataFrame, widths=None, font=7.2):
        st_ = ParagraphStyle("g", parent=small, fontSize=font, leading=font + 2.2, textColor=colors.HexColor("#1e293b"))
        hd = ParagraphStyle("gh", parent=st_, fontName=FB)
        data = [[Paragraph(esc(str(c)), hd) for c in df.columns]]
        data += [[Paragraph(esc(str(v)), st_) for v in row] for row in df.itertuples(index=False)]
        tb = Table(data, colWidths=widths, repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6f4f1")),
                                ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
                                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                                ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
        return tb

    def img(buf, h_ratio):
        return Image(buf, width=W, height=W * h_ratio) if buf is not None else Spacer(1, 1)

    story = []
    gen = datetime.now()
    story += [Paragraph("PB Technical Screener · " + esc(t("rp.title")), small),
              Paragraph(esc(setup.get("name", "")), h1), Spacer(1, 4),
              Paragraph(esc(t("rp.generated", d=fmt_date(gen.date().isoformat()) + f" {gen:%H:%M}")), small), Spacer(1, 6)]
    # ---- sintesi
    c = bt.get("ctrl_stats") or {}
    summ = [(t("sy.k_trades"), f"{s['n']:,}"), (t("sy.k_win"), _pct(s["win"], 1, False)),
            (t("sy.k_mean"), _pct(s["mean"], 2)), (t("sy.k_median"), _pct(s["median"], 2)),
            (t("sy.k_pf"), _num(s["pf"])), (t("sy.k_cagr"), _pct(p_["cagr"])),
            (t("sy.k_dd"), _pct(p_["dd"])), (t("sy.k_work"), _pct(p_.get("exposure", 0), 0, False))]
    story += [Paragraph(esc(t("rp.summary")), h2), kv_table(summ, cols=4)]
    aft = bt.get("after") or {}
    lines = []
    if c.get("n", 0) >= 20:
        lines.append(t("rp.vs_random", m=_pct(c["mean"], 2), e=_pct(s["mean"] - c["mean"], 2)))
    bs = (aft.get("bench_sig") or {}).get(120, {})
    ss = (aft.get("sig") or {}).get(120, {})
    if bs.get("n") and ss.get("n"):
        lines.append(t("rp.vs_spy", s=_pct(ss["mean"]), b=_pct(bs["mean"]), sm=_pct(ss["median"]), bm=_pct(bs["median"])))
    if s["n"] > 1:
        lines.append(t("sy.signif", lo=_pct(s["ci_lo"], 2), hi=_pct(s["ci_hi"], 2), t=_num(s["tstat"]),
                       verdict=t("sy.sig_yes") if abs(s["tstat"]) >= 2 else t("sy.sig_no")))
    if p_.get("cash_on"):
        lines.append(t("sy.cash_cap", i=f"${p_['interest']:,.0f}", c=f"${p_['cash_only']:,.0f}", g=_pct(p_["cash_only_cagr"])))
    story.append(Spacer(1, 4))
    for ln in lines:
        story.append(Paragraph("• " + esc(ln).replace("**", ""), bullet))
    # ---- setup
    story.append(Paragraph(esc(t("rp.setup")), h2))
    desc = [Paragraph(esc(library.description(setup)), body), Spacer(1, 4),
            Paragraph(esc(t(f"sy.freq_{sy.eval_freq(setup)}")), small)]
    try:
        svg = library._illustration_svg(setup)
        cap = ParagraphStyle("cap", parent=small, fontSize=6.6, leading=8.5, alignment=1)
        if 'viewBox="0 0 640' in svg:        # disegni grandi con etichette: sopra il testo, più larghi
            pic = pattern_drawing(svg, W * 0.7, FB, F)
            pic.hAlign = "CENTER"
            story += [KeepTogether([pic, Spacer(1, 2), Paragraph(esc(t("lib.illustration")), cap)]), Spacer(1, 6)] + desc
        else:
            pic = pattern_drawing(svg, W * 0.42, FB, F)
            setup_tb = Table([[[pic, Spacer(1, 2), Paragraph(esc(t("lib.illustration")), cap)], desc]],
                             colWidths=[W * 0.42 + 6, W * 0.58 - 6])
            setup_tb.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (0, 0), 0),
                                          ("LEFTPADDING", (1, 0), (1, 0), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
            story.append(setup_tb)
    except Exception:                        # disegno non convertibile: solo testo
        story += desc
    for title, rows in library.specs_rows(setup):
        story.append(KeepTogether([Paragraph(esc(title), h3), kv_table(rows)]))
    si = signals_info or {}
    story += [Paragraph(esc(t("rp.signals")), h3),
              Paragraph(esc(t("rp.signals_txt", n=f"{int(si.get('n', 0)):,}", d=_when(si.get("when")),
                                a=_when(si.get("archive")))), body)]
    if si.get("partial"):
        story.append(Paragraph(esc(si["partial"]), small))
    # ---- regole, campione, portafoglio
    span = (int(tr["sig_day"].min()), int(tr["sig_day"].max())) if len(tr) else None
    for head, rows in ((t("sy.s2"), describe_rules(rules)), (t("sy.s3"), describe_sample(sample, one, span)),
                       (t("sy.s4"), describe_port(port))):
        story.append(KeepTogether([Paragraph(esc(head), h2), kv_table(rows)]))
    # ---- risultati dettagliati
    story += [Spacer(1, 6), Paragraph(esc(t("sy.results")), h2)]
    extra = [t("sy.summary", n=f"{s['n']:,}", s=f"{bt.get('n_symbols', 0):,}",
               a=_day(tr["entry_day"].min()) if len(tr) else "–", b=_day(tr["exit_day"].max()) if len(tr) else "–")]
    if bt.get("dropped"):
        extra.append(t("sy.summary_extra", d=f"{bt['dropped']:,}"))
    if bt.get("n_noentry"):
        extra.append(t("sy.summary_noentry", n=f"{bt['n_noentry']:,}"))
    if s.get("n_open"):
        extra.append(t("sy.summary_open", n=s["n_open"]))
    story.append(Paragraph(esc(" · ".join(extra)), small))
    story += [Paragraph(esc(t("rp.per_trade")), h3), kv_table([
        (t("sy.k_trades"), f"{s['n']:,}"), (t("sy.k_win"), _pct(s["win"], 1, False)), (t("sy.k_mean"), _pct(s["mean"], 2)),
        (t("sy.k_median"), _pct(s["median"], 2)), (t("sy.k_pf"), _num(s["pf"])), (t("sy.k_r"), _num(s["mean_r"], "{:+.2f}")),
        (t("sy.k_avg_win"), _pct(s["avg_win"])), (t("sy.k_avg_loss"), _pct(s["avg_loss"])), (t("sy.k_payoff"), _num(s["payoff"])),
        (t("sy.k_days"), _num(s["bars"], "{:.0f}")), (t("sy.k_best"), _pct(s["best"])), (t("sy.k_worst"), _pct(s["worst"])),
        (t("sy.k_streak"), str(s["streak"])), (t("sy.k_t"), _num(s["tstat"])),
        ("MFE", _pct(s["mfe"])), ("MAE", _pct(s["mae"]))], cols=3, widths=[W * .2, W * .133] * 3)]
    story += [Paragraph(esc(t("rp.portfolio")), h3), kv_table([
        (t("sy.k_final"), f"${p_['final']:,.0f}"), (t("sy.k_cagr"), _pct(p_["cagr"])), (t("sy.k_dd"), _pct(p_["dd"])),
        (t("sy.k_work"), _pct(p_.get("exposure", 0), 0, False)), (t("sy.k_taken"), f"{p_['taken']:,}"),
        (t("rp.skipped"), f"{p_['skipped']:,}"), (t("rp.years"), f"{p_['years']:.1f}"),
        (t("rp.interest"), f"${p_.get('interest', 0):,.0f}")], cols=3, widths=[W * .2, W * .133] * 3)]
    runs = mc.get("runs")
    if runs is not None and len(runs):
        q = lambda col, x: float(np.percentile(runs[col], x))
        story += [Paragraph(esc(t("sy.mc_title", n=mc["n"])), h3), kv_table([
            (t("sy.mc_final"), f"${q('final', 50):,.0f}"), (t("sy.mc_cagr"), _pct(q("cagr", 50))),
            (t("sy.mc_cagr_rng"), f"{q('cagr', 5):+.1%} / {q('cagr', 95):+.1%}"), (t("sy.mc_dd"), _pct(q("dd", 50))),
            (t("sy.mc_dd_worst"), _pct(q("dd", 5))), (t("sy.mc_work"), _pct(q("exposure", 50), 0, False))],
            cols=3, widths=[W * .2, W * .133] * 3)]
    # ---- grafici
    if len(closed):
        story.append(KeepTogether([Paragraph(esc(t("sy.t_dist")), h3), img(chart_distribution(closed, s), 2.9 / 7.2),
                                   Paragraph(esc(t("sy.pctiles", p5=_pct(s["p5"]), p25=_pct(s["p25"]), p50=_pct(s["median"]),
                                                   p75=_pct(s["p75"]), p95=_pct(s["p95"]))), small)]))
    story += [KeepTogether([Paragraph(esc(t("sy.t_equity")), h3), img(chart_equity(p_, mc, port.get("capital", 10_000)), 4.6 / 7.2),
                            Paragraph(esc(t("sy.equity_cap", c=f"${float(port.get('capital', 0)):,.0f}", f=f"${p_['final']:,.0f}",
                                            r=_pct(p_["ret"], 0), y=f"{p_['years']:.1f}", g=_pct(p_["cagr"]), d=_pct(p_["dd"]),
                                            w=_pct(p_.get("exposure", 0), 0, False), k=f"{p_['taken']:,}",
                                            s=f"{p_['skipped']:,}")), small)])]
    ca = chart_after(bt)
    if ca is not None:
        rows = []
        for k, label in (("sig", t("sy.a_sig")), ("ctrl", t("sy.a_ctrl")), ("bench_sig", t("sy.a_bench_sig")),
                         ("bench_ctrl", t("sy.a_bench_ctrl"))):
            hs = aft.get(k) or {}
            if hs.get(120, {}).get("n"):
                rows.append([label] + [_pct(hs.get(h, {}).get("mean")) for h in sy.HORIZONS] +
                            [_pct(hs[120].get("median")), _pct(hs[120].get("trim")), _pct(hs[120].get("up"), 0, False),
                             f"{hs[120]['n']:,}"])
        cols = [""] + [t("sy.a_mean_h", h=h) for h in sy.HORIZONS] + [t("sy.a_median"), t("sy.a_trim"), t("sy.a_up"), "N"]
        blk = [Paragraph(esc(t("sy.t_drift")), h3), img(ca, 3.0 / 7.2), Paragraph(esc(t("sy.drift_cap")), small)]
        if rows:
            blk += [Spacer(1, 3), grid_table(pd.DataFrame(rows, columns=cols),
                                             widths=[W * .26] + [W * .085] * 3 + [W * .1, W * .12, W * .095, W * .07])]
        story += [KeepTogether(blk)]
    cy = chart_years(bt.get("years"))
    if cy is not None:
        yr = bt["years"]
        story += [KeepTogether([Paragraph(esc(t("sy.t_years")), h3), img(cy, 2.6 / 7.2)])]
        story.append(grid_table(pd.DataFrame({t("sy.ax_year"): yr["year"], t("sy.k_trades"): yr["n"],
                                              t("sy.k_mean"): [_pct(x) for x in yr["mean"]],
                                              t("sy.k_win"): [_pct(x, 0, False) for x in yr["win"]],
                                              "Σ": [_pct(x, 0) for x in yr["sum"]]}),
                                widths=[W * .15, W * .15, W * .2, W * .2, W * .2]))
    ce = chart_exits(closed, s)
    if ce is not None:
        story += [KeepTogether([Paragraph(esc(t("sy.t_exits")), h3), img(ce, 2.7 / 7.2)])]
    # ---- trade (i più recenti)
    v = tr.sort_values("entry_day", ascending=False).head(150)
    if len(v):
        story += [PageBreak(), Paragraph(esc(t("rp.trades", n=f"{len(v):,}", tot=f"{len(tr):,}")), h2),
                  Paragraph(esc(t("rp.csv")), small), Spacer(1, 4),
                  grid_table(pd.DataFrame({
                      "Ticker": v["symbol"], t("sy.c_signal"): [_iso(x) for x in v["sig_day"]],
                      t("sy.c_entry_date"): [_iso(x) for x in v["entry_day"]], t("sy.c_entry"): [f"{x:,.2f}" for x in v["entry_px"]],
                      t("sy.c_exit_date"): [_iso(x) for x in v["exit_day"]], t("sy.c_exit"): [f"{x:,.2f}" for x in v["exit_px"]],
                      t("sy.c_reason"): [t(f"sy.r_{sy.REASONS[int(x)]}") for x in v["reason"]],
                      t("sy.c_ret"): [_pct(x) for x in v["ret"]], "R": [_num(x, "{:+.2f}") for x in v["r"]],
                      t("sy.c_days"): [str(int(x)) for x in v["bars"]]}),
                      widths=[W * .075, W * .105, W * .105, W * .105, W * .105, W * .105, W * .12, W * .1, W * .07, W * .06],
                      font=6.6)]
    # ---- note
    story += [Spacer(1, 8), Paragraph(esc(t("rp.notes")), h2)]
    for k in ("sy.bias", "rp.n_exec", "rp.n_cluster", "rp.n_past"):
        story.append(Paragraph("• " + esc(t(k)), small))

    def on_page(canv, doc):
        canv.saveState()
        canv.setFont(F, 7)
        canv.setFillColor(colors.HexColor("#64748b"))
        canv.drawString(1.6 * cm, 1.0 * cm, f"PB Technical Screener · {t('rp.title')} · {setup.get('name', '')}"[:110])
        canv.drawRightString(A4[0] - 1.6 * cm, 1.0 * cm, f"{doc.page}")
        canv.setStrokeColor(colors.HexColor(TEAL))
        canv.setLineWidth(2)
        canv.line(1.6 * cm, A4[1] - 1.1 * cm, A4[0] - 1.6 * cm, A4[1] - 1.1 * cm)
        canv.restoreState()

    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.6 * cm, title=f"{t('rp.title')} · {setup.get('name', '')}",
                            author="PB Technical Screener")
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return out.getvalue()
