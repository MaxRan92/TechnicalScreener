"""Setup library nello Scanner: tessere dei setup salvati, disegno del pattern, scheda delle specifiche.

I disegni sono illustrazioni del pattern (non dati reali), scelti in base alla condizione principale.
"""
from __future__ import annotations

import base64
import html

from .setups import CONDITION_LABELS, CONDITIONS, PARAM_SPECS
from .i18n import pick

# Condizione "principale" di un setup (decide disegno, tag e descrizione predefinita): la prima in quest'ordine
ORDER = ["lateral_base", "weekly_channel", "rsi_divergence", "flag", "volatility_contraction", "gap", "relative_strength",
         "moving_average", "new_high_low", "near_52w_high", "performance", "rsi", "ma_cross", "volume_surge",
         "above_sma"]


def condition_order() -> list[str]:
    """Condizioni nel menu «Add condition»: prima i pattern, poi i mattoni generici."""
    return [c for c in ORDER if c in CONDITIONS] + [c for c in CONDITIONS if c not in ORDER]

DESCRIPTIONS = {
    "lateral_base": "Liquid stocks that have moved sideways for at least a year in a well-defined range and are now "
                    "at the top of the base, or have just broken out.",
    "weekly_channel": "A weekly channel lasting more than a year, with the price in the upper part of the channel.",
    "near_52w_high": "Stocks trading close to their 52-week high.",
    "volume_surge": "Unusual volume compared with the 50-day average.",
    "above_sma": "Price above its moving average.",
    "flag": "A sharp advance (the pole) followed by a short, shallow pullback (the flag), with the price close to the peak.",
    "rsi_divergence": "Price makes a lower low while RSI makes a higher low (bullish), or a higher high with a lower RSI high (bearish): momentum is fading against the move.",
    "volatility_contraction": "Volatility drying up: the daily range shrinks and the price trades in a tight band.",
    "gap": "A recent price gap that is still open.",
    "moving_average": "Price in a defined position relative to a moving average.",
    "relative_strength": "Stocks outperforming most of the market over the past year.",
    "new_high_low": "Stocks setting a new high or low.",
    "performance": "Stocks with a given return over a period.",
    "rsi": "RSI within a chosen range.",
    "ma_cross": "Moving averages in a given order or just crossed.",
}

TAGS = {
    "lateral_base": ["Weekly", "Base", "Breakout"],
    "weekly_channel": ["Weekly", "Channel", "Trend"],
    "near_52w_high": ["Daily", "Momentum"],
    "volume_surge": ["Daily", "Volume"],
    "above_sma": ["Daily", "Trend"],
    "flag": ["Daily", "Flag", "Momentum"],
    "rsi_divergence": ["Daily", "Divergence", "Reversal"],
    "volatility_contraction": ["Daily", "Contraction"],
    "gap": ["Daily", "Gap"],
    "moving_average": ["Trend", "Moving average"],
    "relative_strength": ["Relative strength", "Leaders"],
    "new_high_low": ["Momentum"],
    "performance": ["Momentum"],
    "rsi": ["Oscillator"],
    "ma_cross": ["Trend"],
}


def main_type(setup: dict) -> str | None:
    if setup.get("pattern") in _TH_KEYS:     # i modelli dichiarano il loro disegno
        return setup["pattern"]
    types = [c["type"] for c in setup.get("conditions", []) if not c.get("negate")]
    return next((t for t in ORDER if t in types), types[0] if types else None)


def description(setup: dict) -> str:
    return setup.get("description") or DESCRIPTIONS.get(main_type(setup) or "", "Custom setup.")


def tags(setup: dict) -> list[str]:
    return list(setup.get("tags") or TAGS.get(main_type(setup) or "", ["Custom"]))


# --------------------------------------------------------------------------- disegni
_TH = {
    "lateral_base": (
        '<rect x="14" y="30" width="196" height="50" fill="#2dd4bf" opacity="0.07"/>'
        '<path d="M10 30 H250" stroke="#f59e0b" stroke-width="1.6"/><path d="M10 80 H250" stroke="#2dd4bf" stroke-width="1.6"/>'
        '<path d="M10 100 L22 72 L38 34 L56 50 L72 78 L92 52 L110 33 L128 60 L146 79 L166 55 L184 36 L200 64 L214 52 '
        'L226 31 L240 14 L250 8" fill="none" stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<circle cx="226" cy="31" r="6" fill="none" stroke="#facc15" stroke-width="1.6"/>'),
    "weekly_channel": (
        '<path d="M10 88 L250 18" stroke="#f59e0b" stroke-width="1.6"/><path d="M10 104 L250 44" stroke="#2dd4bf" stroke-width="1.6"/>'
        '<path d="M10 100 L34 84 L52 92 L80 70 L100 80 L128 58 L148 68 L176 46 L196 54 L222 30 L240 26" fill="none" '
        'stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'),
    "near_52w_high": (
        '<path d="M10 24 H250" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 4"/>'
        '<path d="M10 96 L40 80 L62 88 L96 60 L120 70 L150 46 L176 54 L204 34 L228 38 L248 27" fill="none" '
        'stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<circle cx="248" cy="27" r="5" fill="none" stroke="#facc15" stroke-width="1.6"/>'),
    "volume_surge": (
        '<path d="M10 50 L60 46 L110 52 L160 44 L210 48 L250 20" fill="none" stroke="#e2e8f0" stroke-width="2" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        + "".join(f'<rect x="{12 + i * 20}" y="{92 - h}" width="12" height="{h}" fill="#26a69a" opacity="0.7"/>'
                  for i, h in enumerate([10, 14, 9, 12, 11, 13, 10, 12, 9, 11, 14]))
        + '<rect x="232" y="44" width="12" height="48" fill="#facc15"/>'),
    "above_sma": (
        '<path d="M10 86 C70 80 120 66 250 40" fill="none" stroke="#3b82f6" stroke-width="2"/>'
        '<path d="M10 92 L40 78 L64 86 L92 64 L118 72 L146 52 L170 58 L198 40 L224 44 L248 26" fill="none" '
        'stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'),
    "flag": (
        '<path d="M10 96 L40 92 L70 95 L96 90 L120 86 L136 60 L150 40 L164 20" fill="none" stroke="#e2e8f0" stroke-width="2" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M164 20 L176 30 L188 26 L200 36 L212 32 L224 40 L236 36" fill="none" stroke="#e2e8f0" stroke-width="2" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M160 18 L240 30" stroke="#f59e0b" stroke-width="1.4"/><path d="M168 34 L240 46" stroke="#2dd4bf" stroke-width="1.4"/>'
        '<path d="M236 36 L250 16" stroke="#e2e8f0" stroke-width="2" stroke-dasharray="3 3"/>'
        '<path d="M118 100 L118 88 M164 100 L164 88" stroke="#e2e8f0" stroke-width="1" opacity="0.5"/>'),
    "rsi_divergence": (
        '<path d="M8 10 L24 20 L34 16 L50 34 L62 28 L74 46 L84 40 L96 56 L108 50 L118 44 L130 52 L144 62 L156 58 '
        'L168 64 L176 60 L186 54 L200 40 L214 30 L230 22 L250 14" fill="none" stroke="#e2e8f0" stroke-width="1.8" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M96 56 L170 66" stroke="#facc15" stroke-width="1.4"/>'
        '<circle cx="96" cy="56" r="4" fill="none" stroke="#facc15" stroke-width="1.4"/>'
        '<circle cx="168" cy="64" r="4" fill="none" stroke="#facc15" stroke-width="1.4"/>'
        '<path d="M0 74 H260" stroke="#1f2a3d" stroke-width="1"/>'
        '<path d="M8 80 L30 86 L50 96 L70 92 L92 102 L104 96 L120 88 L140 94 L160 99 L170 96 L186 88 L210 82 L250 78" '
        'fill="none" stroke="#a78bfa" stroke-width="1.6" stroke-linejoin="round"/>'
        '<path d="M92 102 L162 98" stroke="#facc15" stroke-width="1.4"/>'
        '<path d="M0 101 H260" stroke="#facc15" stroke-width=".8" stroke-dasharray="3 3" opacity=".6"/>'),
    "rsi_divergence_3": (
        '<path d="M8 10 L24 20 L34 16 L50 34 L62 28 L74 46 L84 40 L96 56 L108 50 L118 46 L130 61 L142 54 L156 58 '
        'L168 64 L176 60 L186 54 L200 40 L214 30 L230 22 L250 14" fill="none" stroke="#e2e8f0" stroke-width="1.8" '
        'stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M96 56 L170 66" stroke="#facc15" stroke-width="1.4"/>'
        '<circle cx="96" cy="56" r="4" fill="none" stroke="#facc15" stroke-width="1.4"/>'
        '<circle cx="130" cy="61" r="4" fill="none" stroke="#facc15" stroke-width="1.4"/>'
        '<circle cx="168" cy="64" r="4" fill="none" stroke="#facc15" stroke-width="1.4"/>'
        '<path d="M0 74 H260" stroke="#1f2a3d" stroke-width="1"/>'
        '<path d="M8 80 L30 86 L50 96 L70 92 L92 102 L104 96 L116 92 L130 100 L144 93 L160 99 L170 96 L186 88 L210 82 '
        'L250 78" fill="none" stroke="#a78bfa" stroke-width="1.6" stroke-linejoin="round"/>'
        '<path d="M92 102 L162 98" stroke="#facc15" stroke-width="1.4"/>'
        '<path d="M0 101 H260" stroke="#facc15" stroke-width=".8" stroke-dasharray="3 3" opacity=".6"/>'),
    "volatility_contraction": (
        '<path d="M10 60 L30 20 L50 92 L72 30 L94 84 L116 40 L136 74 L156 48 L174 66 L190 54 L204 62 L216 56 L228 60 L238 57 L250 30" '
        'fill="none" stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<path d="M30 20 L238 54" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 3"/>'
        '<path d="M50 92 L238 62" stroke="#2dd4bf" stroke-width="1.4" stroke-dasharray="4 3"/>'),
    "gap": (
        '<path d="M10 80 L40 74 L70 82 L100 72 L128 78" fill="none" stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round"/>'
        '<rect x="128" y="44" width="10" height="26" fill="#facc15" opacity="0.25"/>'
        '<path d="M138 44 L170 36 L200 40 L230 28 L250 24" fill="none" stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round"/>'
        + "".join(f'<rect x="{12 + i * 20}" y="{104 - h}" width="10" height="{h}" fill="#26a69a" opacity="0.6"/>'
                  for i, h in enumerate([6, 8, 5, 7, 6, 7]))
        + '<rect x="132" y="78" width="10" height="26" fill="#facc15"/>'),
    "moving_average": (
        '<path d="M10 92 C80 80 150 60 250 36" fill="none" stroke="#3b82f6" stroke-width="2"/>'
        '<path d="M10 84 L40 66 L60 74 L90 46 L116 30 L140 50 L160 62 L176 56 L200 34 L226 22 L248 14" fill="none" '
        'stroke="#e2e8f0" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<circle cx="160" cy="62" r="6" fill="none" stroke="#facc15" stroke-width="1.6"/>'),
    "relative_strength": (
        '<path d="M10 70 L50 74 L90 66 L130 72 L170 64 L210 68 L250 62" fill="none" stroke="#e2e8f0" stroke-width="1.6" '
        'stroke-dasharray="4 4" opacity="0.7"/>'
        '<path d="M10 82 L40 70 L70 72 L100 54 L130 50 L160 36 L190 34 L220 20 L250 12" fill="none" stroke="#22c55e" '
        'stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<text x="250" y="102" fill="#22c55e" font-size="12" font-weight="700" text-anchor="end">RS 95</text>'),
    "new_high_low": (
        '<path d="M10 40 H210" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 4"/>'
        '<path d="M10 90 L40 50 L70 70 L100 42 L130 76 L160 60 L190 44 L215 36 L240 22" fill="none" stroke="#e2e8f0" '
        'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
        '<circle cx="215" cy="36" r="5" fill="none" stroke="#facc15" stroke-width="1.6"/>'),
    "rsi": (
        '<path d="M10 30 H250" stroke="#facc15" stroke-width="1" stroke-dasharray="4 4"/>'
        '<path d="M10 86 H250" stroke="#facc15" stroke-width="1" stroke-dasharray="4 4"/>'
        '<path d="M10 58 L30 40 L50 70 L72 34 L96 80 L120 50 L146 64 L170 44 L196 72 L222 52 L250 60" fill="none" '
        'stroke="#a78bfa" stroke-width="2" stroke-linejoin="round"/>'),
    "ma_cross": (
        '<path d="M10 40 C80 50 150 70 250 50" fill="none" stroke="#3b82f6" stroke-width="2"/>'
        '<path d="M10 90 C90 90 140 60 250 24" fill="none" stroke="#f59e0b" stroke-width="2"/>'
        '<circle cx="168" cy="58" r="6" fill="none" stroke="#facc15" stroke-width="1.6"/>'),
    "performance": (
        '<path d="M10 92 L50 84 L90 70 L130 64 L170 44 L210 36 L250 16" fill="none" stroke="#e2e8f0" stroke-width="2" '
        'stroke-linejoin="round"/><path d="M90 100 H250" stroke="#e2e8f0" stroke-width="1" opacity="0.5"/>'
        '<text x="170" y="96" fill="#22c55e" font-size="12" font-weight="700" text-anchor="middle">+30%</text>'),
    None: ('<path d="M10 80 L60 60 L110 70 L160 40 L210 50 L250 30" fill="none" stroke="#e2e8f0" stroke-width="2" '
           'stroke-dasharray="5 5" stroke-linecap="round"/>'),
}


def _as_img(svg: str, alt: str) -> str:
    """Streamlit toglie gli SVG scritti dentro l'HTML: li passo come immagine (data URI)."""
    svg = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    if "font-size" in svg:
        svg = svg.replace("<text ", '<text font-family="Inter, Segoe UI, Arial, sans-serif" ')
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
    return f'<img src="{uri}" alt="{html.escape(alt)}" style="width:100%;display:block">'


_TH_KEYS = set(k for k in _TH if k and k != "rsi_divergence_3")


def _th_key(setup: dict) -> str | None:
    """Chiave del disegno: il tipo principale, con la variante a 3 punti per la divergenza RSI."""
    mt = main_type(setup)
    if mt == "rsi_divergence" and any(c.get("type") == "rsi_divergence" and str((c.get("params") or {}).get("points", "2")) == "3"
                                      for c in setup.get("conditions", [])):
        return "rsi_divergence_3"
    return mt


def thumbnail(setup: dict) -> str:
    body = _TH.get(_th_key(setup), _TH[None])
    return _as_img(f'<svg width="260" height="110" viewBox="0 0 260 110">{body}</svg>', "Pattern")


def illustration(setup: dict) -> str:
    """Disegno grande del pattern con le etichette dei livelli."""
    return _as_img(_illustration_svg(setup), "Pattern example")


def _illustration_svg(setup: dict) -> str:
    mt = main_type(setup)
    if mt == "lateral_base":
        return ('<svg width="640" height="300" viewBox="0 0 640 300">'
                '<rect x="70" y="80" width="470" height="120" fill="#2dd4bf" opacity="0.06"/>'
                '<path d="M10 80 H560" stroke="#f59e0b" stroke-width="1.8"/><path d="M10 200 H560" stroke="#2dd4bf" stroke-width="1.8"/>'
                '<path d="M10 22 H560" stroke="#22c55e" stroke-width="1.3" stroke-dasharray="6 5"/>'
                '<path d="M10 260 L40 200 L70 92 L110 130 L150 196 L195 128 L235 84 L275 150 L318 198 L360 140 L400 88 '
                'L440 160 L482 196 L515 120 L540 84 L560 60 L580 44" fill="none" stroke="#e2e8f0" stroke-width="2.4" '
                'stroke-linejoin="round" stroke-linecap="round"/>'
                '<circle cx="548" cy="76" r="11" fill="none" stroke="#facc15" stroke-width="2"/>'
                '<text x="566" y="84" fill="#f59e0b" font-size="12" font-weight="700">Resistance</text>'
                '<text x="566" y="204" fill="#2dd4bf" font-size="12" font-weight="700">Support</text>'
                '<text x="566" y="26" fill="#22c55e" font-size="12" font-weight="700">Target</text>'
                '<text x="500" y="64" fill="#facc15" font-size="12" font-weight="700" text-anchor="end">signal: close near resistance</text>'
                '<path d="M70 284 H540" stroke="#e2e8f0" stroke-width="1" opacity="0.6"/>'
                '<text x="305" y="298" fill="#e2e8f0" font-size="12" text-anchor="middle">base length, depth, tests and swings</text>'
                '</svg>')
    if mt == "weekly_channel":
        return ('<svg width="640" height="300" viewBox="0 0 640 300">'
                '<path d="M10 220 L600 50" stroke="#f59e0b" stroke-width="1.8"/><path d="M10 280 L600 110" stroke="#2dd4bf" stroke-width="1.8"/>'
                '<path d="M10 40 H600" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="4 5" opacity="0.7"/>'
                '<path d="M10 260 L70 210 L120 240 L190 180 L240 205 L310 140 L360 165 L430 105 L480 125 L550 72 L590 60" '
                'fill="none" stroke="#e2e8f0" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>'
                '<text x="14" y="34" fill="#e2e8f0" font-size="12">52-week high</text>'
                '<text x="470" y="80" fill="#f59e0b" font-size="12" font-weight="700">Upper line</text>'
                '<text x="470" y="170" fill="#2dd4bf" font-size="12" font-weight="700">Lower line</text></svg>')
    return f'<svg width="260" height="110" viewBox="0 0 260 110">{_TH.get(_th_key(setup), _TH[None])}</svg>'


# --------------------------------------------------------------------------- specifiche
def _money(x) -> str:
    x = float(x or 0)
    for u, d in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if x >= d:
            return f"{x / d:,.1f}".rstrip("0").rstrip(".") + u
    return f"{x:,.0f}"


def _val(spec: dict, v) -> str:
    if "options" in spec:
        return pick(spec["options"].get(v, v)) if isinstance(spec["options"].get(v), dict) else str(v)
    if spec.get("bool"):
        return "on" if v else "off"
    if v is None:
        return "–"
    if spec.get("pct"):
        return f"{float(v) * 100:g}%"
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


def _kv(k: str, v: str) -> str:
    return (f'<div class="lib-kv"><span>{html.escape(k)}</span><b>{html.escape(v)}</b></div>')


def _group(title: str, rows: list[tuple[str, str]]) -> str:
    return f'<div class="lib-group"><div class="lib-gt">{html.escape(title)}</div>{"".join(_kv(a, b) for a, b in rows)}</div>'


def specs_rows(setup: dict) -> list[tuple[str, list[tuple[str, str]]]]:
    """Filtri e condizioni del setup come gruppi di righe (etichetta, valore)."""
    f = setup.get("filters", {})
    from .i18n import t
    groups = [(t("sb.liquidity"), [
        (t("rp.f_mcap"), "≥ $" + _money(f.get("min_market_cap", 0))),
        (t("rp.f_vol"), "≥ " + _money(f.get("min_avg_volume", 0))),
        (t("rp.f_dvol"), "≥ $" + _money(f.get("min_avg_dollar_volume", 0))),
        (t("rp.f_price"), f"≥ ${float(f.get('min_price', 0)):g}"),
        (t("rp.f_hist"), f"≥ {int(f.get('min_history_days', 0))}"),
    ])]
    for c in setup.get("conditions", []):
        specs = PARAM_SPECS.get(c["type"], {})
        p = c.get("params", {})
        rows = [(pick(s_.get("label", k)), _val(s_, p.get(k))) for k, s_ in specs.items() if k in p]
        title = pick(CONDITION_LABELS.get(c["type"], c["type"]))
        groups.append((("NOT · " + title) if c.get("negate") else title, rows))
    return groups


def specs_html(setup: dict) -> str:
    f = setup.get("filters", {})
    groups = [_group("Liquidity filters", [
        ("Market cap", "≥ $" + _money(f.get("min_market_cap", 0))),
        ("Avg. volume (20d)", "≥ " + _money(f.get("min_avg_volume", 0)) + " sh"),
        ("Avg. dollar volume", "≥ $" + _money(f.get("min_avg_dollar_volume", 0))),
        ("Price", f"≥ ${float(f.get('min_price', 0)):g}"),
    ])]
    for c in setup.get("conditions", []):
        specs = PARAM_SPECS.get(c["type"], {})
        p = c.get("params", {})
        rows = [(pick(s.get("label", k)), _val(s, p.get(k))) for k, s in specs.items() if k in p]
        title = pick(CONDITION_LABELS.get(c["type"], c["type"]))
        groups.append(_group(("NOT · " + title) if c.get("negate") else title, rows))
    if not setup.get("conditions"):
        groups.append(_group("Conditions", [("None yet", "Edit parameters to add one")]))
    return f'<div class="lib-specs">{"".join(groups)}</div>'


def tile_html(setup: dict, stats: str) -> str:
    tg = "".join(f'<span class="lib-tag">{html.escape(x)}</span>' for x in tags(setup))
    return (f'<div class="lib-tile"><div class="lib-thumb">{thumbnail(setup)}</div>'
            f'<div class="lib-name">{html.escape(setup["name"])}</div>'
            f'<div class="lib-desc">{html.escape(description(setup))}</div>'
            f'<div class="lib-tags">{tg}</div><div class="lib-stats">{stats}</div></div>')


# --------------------------------------------------------------------------- modelli pronti
_LIQ = {"min_avg_volume": 500000, "min_avg_dollar_volume": 10000000, "min_market_cap": 2000000000, "min_price": 5,
        "min_history_days": 300}

TEMPLATES = [
    {"name": "Pullback to the 50-day in an uptrend",
     "description": "Stocks in an established uptrend (50-day above a rising 200-day, strong relative strength) "
                    "that have pulled back to the 50-day average with a cooled-off RSI.",
     "tags": ["Daily", "Pullback", "Trend"], "pattern": "moving_average",
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "moving_average", "params": {"timeframe": "D", "length": 50, "ema": False, "position": "near",
                                               "near_pct": 0.03, "slope_bars": 0, "min_slope_pct": 0.0}},
         {"type": "ma_cross", "params": {"timeframe": "D", "fast": 50, "slow": 200, "ema": False, "mode": "above",
                                         "within_bars": 10}},
         {"type": "moving_average", "params": {"timeframe": "D", "length": 200, "ema": False, "position": "above",
                                               "near_pct": 0.03, "slope_bars": 20, "min_slope_pct": 0.0}},
         {"type": "relative_strength", "params": {"min_rating": 70, "max_rating": 99}},
         {"type": "rsi", "params": {"timeframe": "D", "length": 14, "min_value": 35.0, "max_value": 55.0}},
     ],
     "sort_by": "rs_rating", "sort_ascending": False},
    {"name": "Volatility contraction (VCP)",
     "description": "Leaders within 15% of their 52-week high whose volatility is drying up: shorter ATR well "
                    "below the longer one and a tight two-week range, often right before a breakout.",
     "tags": ["Daily", "VCP", "Contraction"],
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "volatility_contraction", "params": {"atr_short": 10, "atr_long": 50, "max_atr_ratio": 0.75,
                                                       "tight_bars": 10, "max_range_pct": 0.10}},
         {"type": "near_52w_high", "params": {"max_distance_pct": 0.15, "use_close": False}},
         {"type": "ma_cross", "params": {"timeframe": "D", "fast": 50, "slow": 200, "ema": False, "mode": "above",
                                         "within_bars": 10}},
         {"type": "moving_average", "params": {"timeframe": "D", "length": 50, "ema": False, "position": "above",
                                               "near_pct": 0.03, "slope_bars": 0, "min_slope_pct": 0.0}},
         {"type": "relative_strength", "params": {"min_rating": 70, "max_rating": 99}},
     ],
     "sort_by": "atr_ratio", "sort_ascending": True},
    {"name": "Relative strength leaders",
     "description": "The top 10% of the market by relative strength, up at least 30% in six months and "
                    "still within 10% of the 52-week high.",
     "tags": ["Relative strength", "Leaders", "Momentum"],
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "relative_strength", "params": {"min_rating": 90, "max_rating": 99}},
         {"type": "performance", "params": {"timeframe": "D", "bars": 126, "min_return": 0.30, "max_return": 50.0}},
         {"type": "near_52w_high", "params": {"max_distance_pct": 0.10, "use_close": False}},
         {"type": "moving_average", "params": {"timeframe": "D", "length": 50, "ema": False, "position": "above",
                                               "near_pct": 0.03, "slope_bars": 0, "min_slope_pct": 0.0}},
     ],
     "sort_by": "rs_rating", "sort_ascending": False},
    {"name": "Bull flag",
     "description": "A sharp advance of at least 30% in about a month, followed by a short flag (3–15 sessions) "
                    "that gives back at most 15%, with the price within 5% of the peak.",
     "tags": ["Daily", "Flag", "Momentum"],
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "flag", "params": {"pole_bars": 20, "min_pole_gain": 0.30, "min_flag_bars": 3, "max_flag_bars": 15,
                                     "max_pullback": 0.15, "max_below_high": 0.05}},
         {"type": "moving_average", "params": {"timeframe": "D", "length": 50, "ema": False, "position": "above",
                                               "near_pct": 0.03, "slope_bars": 0, "min_slope_pct": 0.0}},
     ],
     "sort_by": "pole_gain", "sort_ascending": False},
]


def seed_templates(cfg: dict) -> bool:
    """Aggiunge una sola volta i modelli alla libreria dell'utente (spenti in «Run all»).
    Se poi l'utente li elimina non tornano: restano disponibili da «From a template»."""
    migrated = _migrate(cfg)
    seeded = set(cfg.get("seeded_templates") or [])
    have = {s["name"] for s in cfg.get("setups", [])}
    changed = False
    for tpl in TEMPLATES:
        if tpl["name"] in seeded:
            continue
        if tpl["name"] not in have:
            new = {**tpl, "enabled": False}
            cfg.setdefault("setups", []).append(new)
        seeded.add(tpl["name"])
        changed = True
    if changed:
        cfg["seeded_templates"] = sorted(seeded)
    return changed or migrated


_DIV_OLD = {"kind": "bullish", "timeframe": "D", "rsi_length": 14, "pivot_bars": 3, "min_gap": 5, "max_gap": 60,
            "within_bars": 10, "rsi_zone": 40.0, "min_rsi_diff": 2.0, "confirm": False}
_DIV_DESC = ("After a decline, price makes a lower low (at least 5% lower) while the {tf} RSI makes a clearly higher low (first low in "
             "oversold territory, RSI ≤ 40). Both trendlines are clean: price and RSI don't break below their line "
             "between the two lows, and price hasn't made a new low since. Momentum is fading: a possible reversal.")
TEMPLATES += [
    {"name": "RSI bullish divergence – daily",
     "description": _DIV_DESC.format(tf="14-day") + " Lows 15–80 sessions apart.",
     "tags": ["Daily", "Divergence", "Reversal"], "pattern": "rsi_divergence",
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "rsi_divergence", "params": {"kind": "bullish", "timeframe": "D", "rsi_length": 14, "pivot_bars": 3,
                                               "min_gap": 15, "max_gap": 80, "within_bars": 10, "rsi_zone": 40.0,
                                               "min_rsi_diff": 5.0, "min_rsi_slope": 1.0, "line_tolerance": 0.005,
                                               "min_price_diff": 0.05, "confirm": False}},
     ],
     "sort_by": "div_age", "sort_ascending": True},
    {"name": "RSI bullish divergence – weekly",
     "description": _DIV_DESC.format(tf="14-week") + " Lows 6–52 weeks apart.",
     "tags": ["Weekly", "Divergence", "Reversal"], "pattern": "rsi_divergence",
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "rsi_divergence", "params": {"kind": "bullish", "timeframe": "W", "rsi_length": 14, "pivot_bars": 2,
                                               "min_gap": 6, "max_gap": 52, "within_bars": 6, "rsi_zone": 40.0,
                                               "min_rsi_diff": 5.0, "min_rsi_slope": 1.0, "line_tolerance": 0.01,
                                               "min_price_diff": 0.05, "confirm": False}},
     ],
     "sort_by": "div_age", "sort_ascending": True},
    {"name": "RSI bullish divergence – weekly, 3 points",
     "description": ("Three lower lows in price with three higher lows in the 14-week RSI, all on the two trendlines: the first low "
                     "in deep oversold territory (RSI ≤ 30), a middle low and the last low, each lower than the one before, "
                     "with the RSI higher each time. The middle point is at most 3% from the price line and 3 RSI points from "
                     "the RSI line. Lows 6–78 weeks apart, price line tolerance 2.5%, no new low since. In theory stronger "
                     "than the two-point divergence: compare them in Systematic."),
     "tags": ["Weekly", "Divergence", "Reversal"], "pattern": "rsi_divergence",
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "rsi_divergence", "params": {"kind": "bullish", "timeframe": "W", "rsi_length": 14, "pivot_bars": 2,
                                               "min_gap": 6, "max_gap": 78, "within_bars": 6, "rsi_zone": 30.0,
                                               "min_rsi_diff": 5.0, "min_rsi_slope": 1.0, "line_tolerance": 0.025,
                                               "min_price_diff": 0.05, "confirm": False, "points": "3",
                                               "mid_tolerance": 0.03, "mid_rsi_tolerance": 3.0}},
     ],
     "sort_by": "div_age", "sort_ascending": True},
    {"name": "RSI bullish divergence – weekly (wide)",
     "description": ("Wider version of the weekly divergence, to compare in Systematic: lows up to 78 weeks apart (instead of 52) "
                     "and price line tolerance 2.5% (instead of 1%), so slow declines in steps also qualify. First low in "
                     "deep oversold territory (14-week RSI ≤ 30), second low at least 5% lower with the RSI at least 5 points "
                     "higher, no new low since. Lows 6–78 weeks apart."),
     "tags": ["Weekly", "Divergence", "Reversal"], "pattern": "rsi_divergence",
     "filters": dict(_LIQ),
     "conditions": [
         {"type": "rsi_divergence", "params": {"kind": "bullish", "timeframe": "W", "rsi_length": 14, "pivot_bars": 2,
                                               "min_gap": 6, "max_gap": 78, "within_bars": 6, "rsi_zone": 30.0,
                                               "min_rsi_diff": 5.0, "min_rsi_slope": 1.0, "line_tolerance": 0.025,
                                               "min_price_diff": 0.05, "confirm": False}},
     ],
     "sort_by": "div_age", "sort_ascending": True},
]


def _migrate(cfg: dict) -> bool:
    """La prima versione di «RSI bullish divergence» (troppo permissiva) diventa la versione giornaliera nuova,
    solo se l'utente non l'ha modificata."""
    import copy
    changed = False
    new = next(t for t in TEMPLATES if t["name"] == "RSI bullish divergence – daily")
    names = {x["name"] for x in cfg.get("setups", [])}
    for i, x in enumerate(cfg.get("setups", [])):
        c = x.get("conditions") or []
        if (x.get("name") == "RSI bullish divergence" and len(c) == 1 and c[0].get("type") == "rsi_divergence"
                and c[0].get("params") == _DIV_OLD and new["name"] not in names):
            cfg["setups"][i] = {**copy.deepcopy(new), "enabled": x.get("enabled", False)}
            changed = True
    return changed
