"""Dashboard web (Streamlit): imposta i parametri, lancia lo scan, guarda i grafici.

Avvio locale:   streamlit run app.py
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from scanner import chart_widget, data, drawings, pricedb, remote, saved, ui, watchlist
from scanner import indicators as ind
from scanner.scan import load_user_config, loosest_filters, public_columns, run_setup, save_user_config
from scanner.storage import GitHubStore, LocalStore, user_folder
from scanner.setups import CONDITION_LABELS, CONDITIONS, PARAM_SPECS

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="PB Technical Screener", page_icon=str(ROOT / "assets" / "favicon.png"), layout="wide")


# --------------------------------------------------------------------------- #
# Dati (in cache per non riscaricare a ogni click)
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=6 * 3600, show_spinner="Carico l'universo titoli…")
def get_universe(ucfg_json: str) -> pd.DataFrame:
    return data.load_universe(json.loads(ucfg_json))


@st.cache_data(ttl=6 * 3600, show_spinner="Scarico i prezzi storici (può richiedere qualche minuto)…")
def get_prices(tickers: tuple[str, ...]) -> dict:
    return data.download_prices(list(tickers), period="6y")


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def search_cached(q: str) -> list[dict]:
    return data.search_tickers(q)


def ticker_suggestions(q: str) -> list[tuple[str, str]]:
    """Suggerimenti mentre scrivi: (etichetta, ticker)."""
    q = (q or "").strip()
    opts = [(f"{r['name']}  ·  {r['symbol']}  ·  {r['exchange']}" + ("  ·  ETF" if r["type"] == "ETF" else ""), r["symbol"])
            for r in search_cached(q)]
    # se hai scritto direttamente un ticker (es. RFG.MI), offrilo comunque
    looks_like_ticker = "." in q or q.isupper() or not opts
    if q and " " not in q and len(q) <= 12 and looks_like_ticker and q.upper() not in [o[1] for o in opts]:
        opts.append((f"Usa «{q.upper()}» come ticker", q.upper()))
    return opts


@st.cache_data(ttl=3600)
def get_one(ticker: str) -> pd.DataFrame:
    return data.download_one(ticker, "5y")


def compute_overlay(daily: pd.DataFrame, setup: dict):
    """Ricalcola base o canale per il grafico (usato quando non è nei risultati)."""
    conds = {c["type"]: c.get("params", {}) for c in setup.get("conditions", [])}
    weekly = ind.to_weekly(daily)
    if "lateral_base" in conds:
        return ind.longest_base(weekly, conds["lateral_base"])
    if "weekly_channel" in conds:
        return ind.longest_channel(weekly, conds["weekly_channel"])
    return None


# --------------------------------------------------------------------------- #
# Grafico con disegni + salvataggio
# --------------------------------------------------------------------------- #
def chart_prefs() -> dict:
    """Indicatori scelti dall'utente (valgono per tutti i grafici)."""
    if "chart_prefs" not in st.session_state:
        st.session_state["chart_prefs"] = drawings.load_prefs(STORE)
    return st.session_state["chart_prefs"]


def handle_chart_event(val, setup_name: str, chart_id: str | None = None) -> None:
    """Azioni dal grafico (ognuna registrata una sola volta, poi l'esito torna al grafico):
    - save_drawings: disegni del titolo (in galleria: aggiorna il grafico salvato aperto);
    - save_gallery: nuova istantanea in Grafici salvati;
    - prefs: indicatori scelti."""
    if not val or val.get("action") not in ("save_drawings", "save_gallery", "prefs"):
        return
    seen = st.session_state.setdefault("_saved_nonces", set())
    nonce = val.get("nonce")
    if nonce in seen:
        return
    seen.add(nonce)
    action, sym = val["action"], val.get("symbol", "")
    if action == "prefs":
        try:
            st.session_state["chart_prefs"] = drawings.save_prefs(STORE, val.get("prefs") or {})
        except Exception as e:
            st.toast(f"Preferenze indicatori non salvate: {e}")
        return
    try:
        if action == "save_drawings" and chart_id:
            saved.save(STORE, val, setup=setup_name, chart_id=chart_id)
            msg = "Grafico salvato aggiornato"
        elif action == "save_drawings":
            drawings.save(STORE, sym, val.get("drawings", []), val.get("note", ""), val.get("timeframe", "W"))
            msg = f"Disegni di {sym} salvati"
        else:
            saved.save(STORE, val, setup=setup_name)
            msg = "Aggiunto a Grafici salvati"
        st.session_state["_save_status"] = {"nonce": nonce, "ok": True, "msg": msg, "action": action}
    except Exception as e:
        st.session_state["_save_status"] = {"nonce": nonce, "ok": False, "action": action,
                                            "error": f"{type(e).__name__}: {e}"}
        st.session_state["_save_error"] = f"Errore nel salvataggio: {type(e).__name__}: {e}"
    st.rerun()


def chart_with_drawings(daily: pd.DataFrame, sym: str, ov, tf: str, key: str) -> None:
    """Grafico disegnabile. Ricarica i disegni salvati per il titolo (o, per i grafici fatti con la
    versione precedente, quelli dell'ultimo grafico in galleria). I prezzi sono sempre quelli aggiornati."""
    layer = drawings.get(STORE, sym)
    draw, note = None, ""
    # la riga di testo c'è sempre: se comparisse solo dopo il salvataggio, il grafico verrebbe ricreato
    if layer:
        draw, note = layer.get("drawings", []), layer.get("note", "")
        st.caption(f"Disegni di {sym} salvati il {fmt_ts(layer.get('updated_at', ''))}. "
                   "I prezzi si aggiornano comunque con le nuove sedute.")
    else:
        prev = saved.list_saved(STORE, sym)
        if prev:
            draw, note = prev[0]["drawings"], prev[0].get("note", "")
            st.caption(f"Disegni dall'ultimo grafico di {sym} in galleria ({prev[0]['updated_at'][:10]}). "
                       "«Salva disegni» li associa al titolo.")
        else:
            st.caption("Disegna con gli strumenti a sinistra; «Salva disegni» li associa al titolo, "
                       "«Indicatori» aggiunge SMA, EMA, Bollinger, MACD.")
    val = chart_widget.drawing_chart(daily, sym, ov, tf, drawings=draw, note=note, key=f"chart_{key}",
                                     status=st.session_state.get("_save_status"), prefs=chart_prefs())
    handle_chart_event(val, setup["name"])


def clickable_table(view: pd.DataFrame, styled, key: str) -> int:
    """Tabella in cui basta cliccare una cella qualsiasi per selezionare la riga. Ritorna l'indice."""
    event = st.dataframe(styled, width="stretch", hide_index=True, on_select="rerun",
                         selection_mode=["single-row", "single-cell"], key=f"tbl_{key}", placeholder="–")
    sel = event.selection if event else None
    cands = []
    if sel is not None:
        cands += list(sel.get("rows", []) if isinstance(sel, dict) else getattr(sel, "rows", []))
        cells = sel.get("cells", []) if isinstance(sel, dict) else getattr(sel, "cells", [])
        cands += [c[0] for c in cells]
    prev = st.session_state.get(f"cur_{key}", 0)
    new = [c for c in cands if c != prev]
    cur = new[0] if new else (cands[0] if cands else prev)
    cur = int(cur) if 0 <= int(cur) < len(view) else 0
    st.session_state[f"cur_{key}"] = cur
    return cur


def symbol_name(sym: str) -> str:
    hit = next((r for r in search_cached(sym) if r["symbol"].upper() == sym.upper()), None)
    return hit["name"] if hit else sym


def watch_button(sym: str, name: str = "", price: float | None = None, key: str = "") -> None:
    """Pulsante "Aggiungi alla watchlist" / "Rimuovi dalla watchlist"."""
    if watchlist.contains(STORE, sym):
        if st.button("In watchlist  ·  Rimuovi", key=f"wl_rm_{key}_{sym}", width="stretch"):
            watchlist.remove(STORE, sym)
            st.toast(f"{sym} rimosso dalla watchlist")
            st.rerun()
    else:
        if st.button("Aggiungi alla watchlist", key=f"wl_add_{key}_{sym}", type="primary", width="stretch"):
            watchlist.add(STORE, sym, name or symbol_name(sym), price)
            st.toast(f"{sym} aggiunto alla watchlist")
            st.rerun()


def tf_select(key: str, default: str = "W") -> str:
    """Selettore Settimanale / Giornaliero."""
    labels = {"W": "Settimanale", "D": "Giornaliero"}
    v = st.segmented_control("Timeframe", ["W", "D"], default=default, format_func=labels.get, key=f"tf_{key}",
                             label_visibility="collapsed")
    return v or default


def chg_1d(daily: pd.DataFrame | None) -> float | None:
    if daily is None or len(daily) < 2:
        return None
    return float(daily["Close"].iloc[-1] / daily["Close"].iloc[-2] - 1)


def chart_toolbar(sym: str, name: str, daily: pd.DataFrame | None, key: str, price=None, tf_default="W") -> str:
    """Riga sopra il grafico: ticker, prezzo e variazione · timeframe · watchlist."""
    c1, c2, c3 = st.columns([4, 1.6, 1.6], vertical_alignment="center")
    close = float(daily["Close"].iloc[-1]) if daily is not None and len(daily) else None
    c1.html(ui.ticker_head(sym, name, close, chg_1d(daily)))
    with c2:
        tf = tf_select(key, tf_default)
    with c3:
        watch_button(sym, name, price if price is not None else close, key)
    return tf


def param_widget(key: str, spec: dict, value, wkey: str):
    """Controllo generato dalla specifica del parametro (vedi scanner/setups.py)."""
    label = spec.get("label", key)
    if spec.get("bool"):
        return st.checkbox(label, value=bool(value), key=wkey)
    if spec.get("pct"):
        v = st.number_input(label, min_value=spec["min"], max_value=spec["max"], step=spec["step"],
                            value=float(value) * 100, key=wkey)
        return v / 100
    if isinstance(spec.get("step"), int):
        return int(st.number_input(label, min_value=spec["min"], max_value=spec["max"], step=spec["step"],
                                   value=int(value), key=wkey))
    return float(st.number_input(label, min_value=float(spec["min"]), max_value=float(spec["max"]),
                                 step=float(spec["step"]), value=float(value), key=wkey))


def money_input(label, value, key):
    return st.number_input(label, min_value=0.0, value=float(value or 0), step=1e6 if value and value >= 1e7 else 1e5,
                           format="%.0f", key=key)


MESI = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]


def fmt_ts(iso: str) -> str:
    """Data e ora in formato breve, nel fuso italiano."""
    try:
        ts = pd.Timestamp(iso)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("Europe/Rome")
        return ts.strftime("%d/%m %H:%M")
    except Exception:
        return (iso or "")[:16].replace("T", " ")


def fmt_date(iso: str) -> str:
    try:
        d = pd.Timestamp(iso)
        return f"{d.day} {MESI[d.month - 1]} {d.year}"
    except Exception:
        return iso


# --------------------------------------------------------------------------- #
# UI
# --------------------------------------------------------------------------- #
st.html(ui.css())


# --------------------------------------------------------------------------- #
# Modalità: locale (sul proprio PC) oppure online (login Google, dati per utente su GitHub)
# --------------------------------------------------------------------------- #
def _secret(section: str, key: str, default=None):
    try:
        return st.secrets[section][key]
    except Exception:
        return default


CLOUD = bool(_secret("cloud", "enabled", False))
GH_REPO, GH_TOKEN = _secret("github", "repo"), _secret("github", "token")
ACCESS_FILE = "access.json"


def access_emails(store) -> list[str]:
    try:
        return json.loads(store.read_text(ACCESS_FILE) or "{}").get("emails", [])
    except Exception:
        return []


def login_page(message: str = "") -> None:
    st.html(ui.header())
    st.html(ui.login_card(message))
    c = st.columns([1.3, 1, 1.3])[1]
    if not st.user.is_logged_in:
        c.button("Accedi con Google", type="primary", width="stretch", on_click=st.login)
    else:
        c.button("Esci", width="stretch", on_click=st.logout)
    st.stop()


if CLOUD:
    if not (GH_REPO and GH_TOKEN):
        st.error("Configurazione incompleta: nei secrets manca la sezione [github] con repo e token.")
        st.stop()
    if not st.user.is_logged_in:
        login_page()
    EMAIL = (st.user.get("email") or "").strip().lower()
    ADMINS = {e.strip().lower() for e in _secret("cloud", "admins", [])}
    IS_ADMIN = EMAIL in ADMINS
    if "root_store" not in st.session_state:
        st.session_state["root_store"] = GitHubStore(GH_REPO, GH_TOKEN, _secret("github", "data_branch", "userdata"))
    ROOT_STORE = st.session_state["root_store"]
    if not IS_ADMIN and EMAIL not in [e.lower() for e in access_emails(ROOT_STORE)]:
        login_page(f"L'account {EMAIL} non è autorizzato. Chiedi l'accesso all'amministratore.")
    if st.session_state.get("store_email") != EMAIL:
        st.session_state["store"] = ROOT_STORE.child(user_folder(EMAIL))
        st.session_state["store_email"] = EMAIL
    STORE = st.session_state["store"]
else:
    EMAIL, IS_ADMIN, ROOT_STORE = None, True, None
    STORE = LocalStore(ROOT)

cfg = load_user_config(STORE)
RESULTS_FILE = "results/latest.json"


# --------------------------------------------------------------------------- #
# Prezzi: database locale (SQLite) oppure file pubblicati da GitHub Actions (online)
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner="Carico il database prezzi…", max_entries=1)
def db_prices(ver: str):
    return pricedb.load_all_fast()


@st.cache_data(ttl=900, show_spinner=False)
def cloud_stamp() -> str | None:
    try:
        return remote.remote_stamp(GH_REPO, GH_TOKEN)
    except Exception:
        return None


@st.cache_resource(show_spinner="Carico i prezzi…", max_entries=1)
def cloud_prices(stamp: str):
    folder = ROOT / "data_cache" / "remote"
    meta = remote.fetch(GH_REPO, GH_TOKEN, folder)
    if not meta:
        return {}, pd.DataFrame(), None
    prices, univ = pricedb.load_parquet(folder)
    return prices, univ, meta


@st.cache_data(ttl=60, show_spinner=False)
def cloud_last_run():
    try:
        return remote.last_run(GH_REPO, GH_TOKEN)
    except Exception:
        return None


if CLOUD:
    stamp = cloud_stamp()
    PRICES, UNIVERSE, cmeta = cloud_prices(stamp) if stamp else ({}, pd.DataFrame(), None)
    db_stats = {"n_symbols": len(PRICES), "n_rows": (cmeta or {}).get("n_rows", 0),
                "last_date": (cmeta or {}).get("last_date"), "updated_at": (cmeta or {}).get("updated_at"), "size_mb": 0}
else:
    _old_pkl = data.CACHE_DIR / "prices.pkl"   # cache della versione precedente: la importo una volta
    if _old_pkl.exists() and pricedb.stats()["n_symbols"] == 0:
        with st.spinner("Importo nel database i prezzi già scaricati…"):
            pricedb.import_pickle(_old_pkl)
        _old_pkl.unlink(missing_ok=True)
    db_stats = pricedb.stats()
    PRICES, UNIVERSE = db_prices(pricedb.version()) if db_stats["n_symbols"] else ({}, pd.DataFrame())

if "scan" not in st.session_state:
    try:
        saved_run = json.loads(STORE.read_text(RESULTS_FILE) or "null")
        if saved_run:
            st.session_state["scan"] = {
                "meta": {"run_at": saved_run.get("run_at", ""), "date": saved_run.get("date", "")},
                "results": {k: pd.DataFrame(v) for k, v in saved_run.get("results", {}).items()},
            }
    except Exception:
        pass

prices_meta = {"n": len(PRICES), "last_date": db_stats["last_date"], "downloaded_at": db_stats["updated_at"] or ""} \
    if PRICES else None
scan_state = st.session_state.get("scan")
all_rows = pd.concat([df for df in (scan_state or {}).get("results", {}).values() if len(df)], ignore_index=True) \
    if scan_state and any(len(df) for df in scan_state["results"].values()) else pd.DataFrame()

hdr_right = ""
if prices_meta:
    hdr_right = fmt_date(prices_meta["last_date"])
st.html(ui.header(hdr_right, f"scan delle {fmt_ts(scan_state['meta']['run_at'])}" if scan_state else ""))
dist = all_rows["dist_to_res"] if "dist_to_res" in all_rows else pd.Series(dtype=float)
st.html(ui.kpis([
    ("Prezzi", fmt_date(prices_meta["last_date"]) if prices_meta else "–",
     f"{prices_meta['n']:,} titoli · aggiornati {fmt_ts(prices_meta['downloaded_at'])}" if prices_meta else "database vuoto", ui.TEAL),
    ("Segnali", str(len(all_rows)), f"scan delle {fmt_ts(scan_state['meta']['run_at'])}" if scan_state else "nessuno scan eseguito", ui.TEAL),
    ("Breakout in corso", str(int((dist > 0).sum())), "sopra la resistenza", ui.GREEN),
    ("Vicini alla resistenza", str(int(((dist >= -0.03) & (dist <= 0)).sum())), "entro il 3% sotto", ui.ORANGE),
    ("Watchlist", str(len(watchlist.load(STORE))), "titoli seguiti", "#3b82f6"),
]))

if st.session_state.get("_save_toast"):
    st.toast(st.session_state.pop("_save_toast"))
if st.session_state.get("_save_error"):
    st.error(st.session_state.pop("_save_error"))

_tab_names = ["Scanner", "Watchlist", "Grafico", "Grafici salvati"] + (["Utenti"] if CLOUD and IS_ADMIN else [])
_tabs = st.tabs(_tab_names)
tab_scan, tab_watch, tab_chart, tab_saved = _tabs[:4]
tab_users = _tabs[4] if len(_tabs) > 4 else None

with st.sidebar:
    if CLOUD:
        st.caption(f"Accesso come **{EMAIL}**" + ("  ·  amministratore" if IS_ADMIN else ""))
        st.button("Esci", on_click=st.logout, width="stretch", key="btn_logout")
    st.header("Setup")
    names = [s["name"] for s in cfg["setups"]]
    idx = st.selectbox("Setup in modifica", range(len(names)), format_func=lambda i: names[i])
    setup = copy.deepcopy(cfg["setups"][idx])

    setup["name"] = st.text_input("Nome", setup["name"])
    setup["enabled"] = st.toggle("Preselezionato nello scanner", setup.get("enabled", True))

    st.subheader("Filtri di liquidità")
    f = setup.setdefault("filters", {})
    f["min_market_cap"] = money_input("Market cap minima ($)", f.get("min_market_cap", 0), "mcap")
    f["min_avg_volume"] = money_input("Volume medio minimo (azioni/giorno)", f.get("min_avg_volume", 0), "vol")
    f["min_avg_dollar_volume"] = money_input("Controvalore medio minimo ($/giorno)", f.get("min_avg_dollar_volume", 0), "dvol")
    f["min_price"] = st.number_input("Prezzo minimo ($)", 0.0, 10000.0, float(f.get("min_price", 0)), 1.0)

    st.subheader("Condizioni")
    for ci, c in enumerate(setup.get("conditions", [])):
        with st.expander(CONDITION_LABELS.get(c["type"], c["type"]), expanded=True):
            specs = PARAM_SPECS.get(c["type"], {})
            for k, spec in specs.items():
                default = c.get("params", {}).get(k, spec.get("min", 0))
                c.setdefault("params", {})[k] = param_widget(k, spec, default, f"{idx}-{ci}-{k}")
            if st.button("Rimuovi condizione", key=f"rm{ci}"):
                setup["conditions"].pop(ci)
                cfg["setups"][idx] = setup
                save_user_config(STORE, cfg)
                st.rerun()

    new_c = st.selectbox("Aggiungi condizione", [None] + list(CONDITIONS),
                         format_func=lambda x: "Seleziona…" if x is None else CONDITION_LABELS.get(x, x))
    if new_c and st.button("Aggiungi condizione", key="add_cond"):
        defaults = {k: (False if s.get("bool") else s.get("min", 0)) for k, s in PARAM_SPECS[new_c].items()}
        setup.setdefault("conditions", []).append({"type": new_c, "params": defaults})
        cfg["setups"][idx] = setup
        save_user_config(STORE, cfg)
        st.rerun()

    st.divider()
    c1, c2 = st.columns(2)
    if c1.button("Salva", type="primary", width="stretch"):
        cfg["setups"][idx] = setup
        save_user_config(STORE, cfg)
        st.success("Setup salvato.")
    if c2.button("Duplica", width="stretch"):
        dup = copy.deepcopy(setup)
        dup["name"] += " (copia)"
        cfg["setups"].append(dup)
        save_user_config(STORE, cfg)
        st.rerun()
    st.download_button("Scarica setups.yaml", yaml.safe_dump({**cfg, "setups": [setup if i == idx else s for i, s in enumerate(cfg["setups"])]},
                                                              sort_keys=False, allow_unicode=True), "setups.yaml",
                       width="stretch")

# setup disponibili per lo scanner: quelli salvati, con le modifiche in corso per quello aperto a sinistra
setups_now = [setup if i == idx else s for i, s in enumerate(cfg["setups"])]
setups_by_name = {s["name"]: s for s in setups_now}


def show_results(res: pd.DataFrame, prices: dict | None, key: str, res_setup: dict):
    """Tabella cliccabile: selezionando una riga, il grafico sotto mostra quel titolo."""
    if res.empty:
        st.info("Nessun titolo soddisfa i criteri di questo setup.")
        return
    view, styled = ui.pretty(public_columns(res))
    st.caption("Clicca su una riga per aprirne il grafico.")
    i = clickable_table(view, styled, key)
    row = res.iloc[i]
    sym = row["symbol"]
    daily = prices[sym] if prices and sym in prices else get_one(sym)
    tf = chart_toolbar(sym, row.get("name", ""), daily, key, row.get("close"))
    if daily is None or daily.empty:
        st.warning(f"Nessun dato per {sym}.")
        return
    ov = row.get("_overlay") if "_overlay" in res else None
    if ov is None or (isinstance(ov, float) and pd.isna(ov)):
        ov = compute_overlay(daily, res_setup)
    chart_with_drawings(daily, sym, ov, tf, key)


with tab_scan:
    # ------------------------------------------------------------------ 1. prezzi
    st.html(ui.section("1  ·  Database prezzi"))

    def run_update(add_new: bool = True, new_limit: int = 0, rebuild: bool = False):
        """Aggiorna (o crea) il database: solo le sedute mancanti per i titoli già presenti,
        storico completo per quelli nuovi."""
        with st.status("Aggiorno il database prezzi…", expanded=True) as status:
            if rebuild:
                pricedb.reset()
            st.write("Elenco titoli e market cap…")
            univ = data.load_universe(cfg.get("universe", {}))
            univ = data.prefilter_universe(univ, loosest_filters(cfg["setups"]))
            followed = [w["symbol"] for w in watchlist.load(STORE)] + [g["symbol"] for g in saved.list_saved(STORE)] + \
                [json.loads(f.read_text(encoding="utf-8")).get("symbol", "") for f in (ROOT / "drawings").glob("*.json")]
            tickers = univ["symbol"].tolist() + [t for t in followed if t]
            st.write(f"{len(tickers):,} titoli da seguire (filtri di liquidità dei setup + watchlist, grafici salvati e disegni).")
            bar = st.progress(0.0)
            summary = pricedb.update(
                tickers, univ, add_new=add_new, new_limit=new_limit, log=st.write,
                progress=lambda d, t, fase: bar.progress(min(d / max(t, 1), 1.0), text=f"{fase}: {d:,} / {t:,}"))
            parts = [f"{summary['updated']:,} aggiornati"]
            if summary["new"]:
                parts.append(f"{summary['new']:,} nuovi")
            if summary["refreshed"]:
                parts.append(f"{summary['refreshed']:,} riscaricati per split/dividendi")
            if summary["failed"]:
                parts.append(f"{summary['failed']:,} non disponibili")
            status.update(label=f"Database aggiornato in {summary['seconds']:.0f} s: " + ", ".join(parts), state="complete")
        db_prices.clear()
        st.rerun()

    if CLOUD:
        if not PRICES:
            st.info("Il database prezzi online non è ancora disponibile: viene creato dal primo avvio del workflow "
                    "«Aggiorna prezzi» su GitHub (20–30 minuti).")
        else:
            n_rows = db_stats["n_rows"]
            rows_txt = f"{n_rows / 1e6:,.1f} mln di sedute" if n_rows >= 1e6 else f"{n_rows:,} sedute"
            st.caption(f"{db_stats['n_symbols']:,} titoli  ·  {rows_txt}  ·  ultima seduta {fmt_date(db_stats['last_date'])}  ·  "
                       f"aggiornato il {fmt_ts(db_stats['updated_at'] or '')}  ·  aggiornamento automatico ogni sera "
                       "(lun–ven) dopo la chiusura USA")
        if IS_ADMIN:
            a1, a2 = st.columns([4, 1.2], vertical_alignment="center")
            run_info = cloud_last_run()
            if run_info:
                stato = {"completed": {"success": "completato", "failure": "fallito", "cancelled": "annullato"}
                         .get(run_info["conclusion"], run_info["conclusion"] or "terminato"),
                         "in_progress": "in corso", "queued": "in coda"}.get(run_info["status"], run_info["status"])
                a1.caption(f"Ultimo aggiornamento automatico: {stato}, avviato il {fmt_ts(run_info['started'])}  ·  "
                           f"[dettagli su GitHub]({run_info['url']})")
            if a2.button("Aggiorna ora", width="stretch", key="btn_dispatch",
                         help="Avvia subito l'aggiornamento su GitHub (visibile solo all'amministratore)"):
                try:
                    remote.dispatch_update(GH_REPO, GH_TOKEN)
                    cloud_last_run.clear()
                    cloud_stamp.clear()
                    st.toast("Aggiornamento avviato su GitHub: i nuovi prezzi arrivano in qualche minuto.")
                except Exception as e:
                    st.error(f"Non riesco ad avviare l'aggiornamento: {e}")
    elif not db_stats["n_symbols"]:
        st.caption("Il database è vuoto. Il primo scarico prende 6 anni di storico per tutti i titoli che passano "
                   "i filtri di liquidità dei tuoi setup (10–20 minuti). Dopo basterà aggiornarlo: solo le sedute nuove.")
        p1, p2 = st.columns([4, 1.2], vertical_alignment="bottom")
        limit = p1.slider("Numero massimo di titoli (0 = tutti; per una prova veloce prova 300)", 0, 3000, 0, 100)
        if p2.button("Crea database", type="primary", width="stretch", key="btn_build"):
            run_update(new_limit=limit)
    else:
        p1, p2 = st.columns([4, 1.2], vertical_alignment="center")
        n_rows = db_stats["n_rows"]
        rows_txt = f"{n_rows / 1e6:,.1f} mln di sedute" if n_rows >= 1e6 else f"{n_rows:,} sedute"
        p1.caption(f"{db_stats['n_symbols']:,} titoli  ·  {rows_txt}  ·  "
                   f"{max(db_stats['size_mb'], 0.1):,.0f} MB  ·  ultima seduta {fmt_date(db_stats['last_date'])}  ·  "
                   f"aggiornato il {fmt_ts(db_stats['updated_at'] or '')}")
        if p2.button("Aggiorna", type="primary", width="stretch", key="btn_update",
                     help="Scarica solo le sedute mancanti e aggiunge i titoli nuovi che rientrano nei filtri"):
            run_update()
        with st.expander("Opzioni database"):
            o1, o2 = st.columns(2)
            add_new = o1.toggle("Aggiungi i titoli nuovi che rientrano nei filtri", True)
            new_limit = o1.number_input("Numero massimo di titoli nuovi per aggiornamento (0 = tutti)", 0, 5000, 0, 100)
            if o1.button("Aggiorna con queste opzioni"):
                run_update(add_new=add_new, new_limit=int(new_limit))
            o2.caption("Ricostruire cancella il database e riscarica tutto lo storico (10–20 minuti). "
                       "Di norma non serve: split e dividendi vengono gestiti in automatico.")
            with o2.popover("Ricostruisci da zero"):
                st.write("Cancellare il database e riscaricare tutto?")
                if st.button("Conferma", type="primary", key="btn_rebuild"):
                    run_update(rebuild=True)

    # ------------------------------------------------------------------ 2. setup
    st.html(ui.section("2  ·  Esegui i setup salvati"))
    r1, r2 = st.columns([4, 1.2], vertical_alignment="bottom")
    default_sel = [s["name"] for s in setups_now if s.get("enabled", True)] or [setups_now[0]["name"]]
    chosen = r1.multiselect("Setup da eseguire", list(setups_by_name), default=default_sel, key="run_setups")
    run = r2.button("Esegui scanner", type="primary", width="stretch", disabled=not (prices_meta and chosen), key="btn_run")
    st.caption("Per il setup aperto nel pannello a sinistra vengono usati i parametri mostrati, anche se non ancora salvati.")
    if run:
        prices = PRICES
        univ = UNIVERSE
        results = {}
        with st.spinner("Eseguo i setup…"):
            for name in chosen:
                results[name] = run_setup(setups_by_name[name], prices, univ)
        meta = {"run_at": pd.Timestamp.now(tz="Europe/Rome").isoformat(timespec="seconds"), "date": prices_meta["last_date"]}
        st.session_state["scan"] = {"meta": meta, "results": results}
        try:
            STORE.write_text(RESULTS_FILE, json.dumps({**meta, "results": {k: public_columns(v).to_dict("records")
                                                                          for k, v in results.items()}}, default=str),
                             "Ultimo scan")
        except Exception as e:
            st.warning(f"Risultati non salvati: {e}")
        st.rerun()

    # ------------------------------------------------------------------ 3. risultati
    if scan_state:
        st.html(ui.section(f"3  ·  Risultati  ·  scan delle {fmt_ts(scan_state['meta']['run_at'])}  ·  "
                           f"prezzi al {fmt_date(scan_state['meta'].get('date', ''))}"))
        prices = PRICES
        for name, res in scan_state["results"].items():
            st.html(ui.section(f"{name}  ·  {len(res)} titoli"))
            show_results(res, prices, f"scan_{name}", setups_by_name.get(name, setup))

with tab_chart:
    try:
        from streamlit_searchbox import st_searchbox

        t = st_searchbox(ticker_suggestions, placeholder="Cerca per nome o ticker (es. Racing Force, Ferrari, AAPL)",
                         label="Cerca titolo", key="ticker_search", debounce=300, default="AAPL")
    except ImportError:  # componente non installato: ricerca in due passi
        q = st.text_input("Cerca per nome o ticker", "AAPL")
        opts = ticker_suggestions(q)
        t = st.selectbox("Risultati", opts, format_func=lambda o: o[0])[1] if opts else None
    t = (t or "").strip().upper()
    if t:
        daily = PRICES.get(t)
        if daily is None or daily.empty:
            daily = get_one(t)
        if daily is None or daily.empty:
            st.warning("Nessun dato per questo ticker.")
        else:
            ch = compute_overlay(daily, setup)
            tf1 = chart_toolbar(t, symbol_name(t), daily, "single")
            if isinstance(ch, ind.Base):
                st.caption(f"Base laterale da {ch.weeks} settimane (dal {fmt_date(str(ch.start.date()))})  ·  resistenza "
                           f"{ch.resistance:.2f} ({ch.dist_to_res:+.1%})  ·  supporto {ch.support:.2f}  ·  profondità "
                           f"{ch.depth_pct:.0%}  ·  test res./sup. {ch.res_touches}/{ch.sup_touches}  ·  target {ch.target:.2f}")
            elif ch is not None:
                st.caption(f"Canale da {ch.weeks} settimane  ·  pendenza {ch.slope_annual:+.0%}/anno  ·  "
                           f"ampiezza {ch.width_pct:.0%}  ·  posizione {ch.position:.2f}")
            else:
                st.caption("Nessuna base o canale valido con i parametri del setup selezionato.")
            chart_with_drawings(daily, t, ch, tf1, "single")

with tab_saved:
    items = saved.list_saved(STORE)
    open_id = st.session_state.get("open_saved")
    item = saved.get(STORE, open_id) if open_id else None
    if item:
        if st.button("Torna alla galleria"):
            st.session_state.pop("open_saved", None)
            st.rerun()
        daily = PRICES.get(item["symbol"])
        if daily is None or daily.empty:
            daily = get_one(item["symbol"])
        tf_s = chart_toolbar(item["symbol"], item.get("note", ""), daily, "saved", tf_default=item.get("timeframe", "W"))
        st.caption(f"Disegni salvati il {item['updated_at'].replace('T', ' ')[:16]}  ·  prezzi aggiornati all'ultima seduta  ·  "
                   "«Salva modifiche» aggiorna questo grafico, «Salva come nuovo» ne crea un altro")
        if daily is None or daily.empty:
            st.warning("Nessun dato per questo ticker.")
        else:
            val = chart_widget.drawing_chart(daily, item["symbol"], None, tf_s, drawings=item["drawings"],
                                             note=item.get("note", ""), context=item["id"], key="chart_saved",
                                             status=st.session_state.get("_save_status"), prefs=chart_prefs())
            handle_chart_event(val, item.get("setup", ""), chart_id=item["id"])
        st.divider()

    if not items:
        st.info("Nessun grafico salvato. Apri un grafico, disegna e premi «Salva grafico» in alto a destra del grafico.")
    else:
        flt = st.text_input("Filtra per ticker o nota", key="flt_saved", placeholder="Filtra per ticker o nota",
                            label_visibility="collapsed").strip().lower()
        if flt:
            items = [i for i in items if flt in i["symbol"].lower() or flt in (i.get("note") or "").lower()]
        st.html(ui.section(f"Grafici salvati  ·  {len(items)}"))
        cols = st.columns(3)
        for n, it in enumerate(items):
            with cols[n % 3].container(border=True):
                png = saved.png_bytes(STORE, it["id"])
                if png:
                    st.image(png, width="stretch")
                tf_lbl = "Settimanale" if it.get("timeframe", "W") == "W" else "Giornaliero"
                st.html(ui.ticker_head(it["symbol"], f"{tf_lbl}  ·  {fmt_date(it['updated_at'][:10])}"))
                if it.get("note"):
                    st.write(it["note"])
                if it.get("setup"):
                    st.caption(it["setup"])
                b1, b2 = st.columns(2)
                if b1.button("Apri", key=f"open_{it['id']}", width="stretch"):
                    st.session_state["open_saved"] = it["id"]
                    st.rerun()
                with b2.popover("Elimina", width="stretch"):
                    st.write(f"Eliminare il grafico di {it['symbol']}?")
                    if st.button("Conferma eliminazione", key=f"del_{it['id']}", type="primary"):
                        saved.delete(STORE, it["id"])
                        if st.session_state.get("open_saved") == it["id"]:
                            st.session_state.pop("open_saved", None)
                        st.rerun()

with tab_watch:
    a1, a2 = st.columns([5, 1], vertical_alignment="bottom")
    with a1:
        try:
            from streamlit_searchbox import st_searchbox

            new_sym = st_searchbox(ticker_suggestions, placeholder="Cerca per nome o ticker da aggiungere",
                                   label="Aggiungi un titolo", key="wl_search", debounce=300)
        except ImportError:
            new_sym = st.text_input("Aggiungi un titolo (ticker)", key="wl_text")
    with a2:
        if st.button("Aggiungi", width="stretch", disabled=not new_sym, key="wl_add_btn", type="primary"):
            sym_new = new_sym.strip().upper()
            if watchlist.contains(STORE, sym_new):
                st.toast(f"{sym_new} è già in watchlist")
            else:
                watchlist.add(STORE, sym_new, symbol_name(sym_new))
                st.toast(f"{sym_new} aggiunto alla watchlist")
                st.rerun()

    items = watchlist.load(STORE)
    if not items:
        st.info("La watchlist è vuota. Aggiungi titoli da qui, dai risultati o dalla scheda «Grafico».")
    else:
        have = PRICES
        missing = tuple(i["symbol"] for i in items if i["symbol"] not in have)
        prices_wl = {**{i["symbol"]: have[i["symbol"]] for i in items if i["symbol"] in have},
                     **(get_prices(missing) if missing else {})}
        base_p = next((c["params"] for c in setup.get("conditions", []) if c["type"] == "lateral_base"), None)
        rows = []
        for it in items:
            d = prices_wl.get(it["symbol"])
            if d is None or d.empty:
                d = get_one(it["symbol"])
            r = {"symbol": it["symbol"], "name": it.get("name", ""), "close": None, "chg_1d": None,
                 "chg_since_added": None, "dist_52w_high": None, "base_weeks": None, "dist_to_res": None,
                 "note": it.get("note", ""), "added": fmt_date(it.get("added_at", "")[:10])}
            if d is not None and not d.empty:
                c = float(d["Close"].iloc[-1])
                r["close"] = c
                r["chg_1d"] = chg_1d(d)
                if it.get("added_price"):
                    r["chg_since_added"] = c / it["added_price"] - 1
                r["dist_52w_high"] = c / ind.high_52w(d) - 1
                if base_p and len(d) > 300:
                    b = ind.longest_base(ind.to_weekly(d), base_p)
                    if b:
                        r["base_weeks"], r["dist_to_res"] = b.weeks, b.dist_to_res
            rows.append(r)
        wl = pd.DataFrame(rows)
        st.html(ui.section(f"Watchlist  ·  {len(wl)} titoli"))
        view, styled = ui.pretty(wl)
        st.caption("Clicca su una riga per aprirne il grafico. Base e distanza dalla resistenza usano i parametri "
                   "del setup selezionato.")
        i = clickable_table(view, styled, "watch")
        r = wl.iloc[i]
        sym = r["symbol"]
        d = prices_wl.get(sym)
        if d is None or d.empty:
            d = get_one(sym)
        tfw = chart_toolbar(sym, r["name"], d, "watch")
        n1, n2 = st.columns([5, 1], vertical_alignment="center")
        with n1:
            note_new = st.text_input("Nota", value=r["note"], key=f"wl_note_{sym}", label_visibility="collapsed",
                                     placeholder="Nota su questo titolo (Invio per salvare)")
            if note_new != r["note"]:
                watchlist.set_note(STORE, sym, note_new)
                st.rerun()
        if d is None or d.empty:
            st.warning(f"Nessun dato per {sym}.")
        else:
            chart_with_drawings(d, sym, compute_overlay(d, setup), tfw, "watch")

if tab_users is not None:
    with tab_users:
        st.html(ui.section("Utenti autorizzati"))
        st.caption("Chi è in questa lista può entrare con il proprio account Google. Dopo averlo aggiunto, "
                   "mandagli il link dell'app. Ogni utente ha setup, watchlist e grafici salvati propri.")
        emails = access_emails(ROOT_STORE)
        u1, u2 = st.columns([4, 1], vertical_alignment="bottom")
        new_email = u1.text_input("Email da autorizzare", placeholder="nome@gmail.com", key="new_email")
        if u2.button("Autorizza", type="primary", width="stretch", key="btn_add_user"):
            e = new_email.strip().lower()
            if "@" not in e:
                st.warning("Inserisci un indirizzo email valido.")
            elif e in emails:
                st.toast(f"{e} è già autorizzato")
            else:
                ROOT_STORE.write_text(ACCESS_FILE, json.dumps({"emails": emails + [e]}, indent=1), f"Accesso: aggiunge utente")
                st.toast(f"{e} autorizzato")
                st.rerun()
        if emails:
            for e in emails:
                c1, c2 = st.columns([4, 1], vertical_alignment="center")
                c1.text(e)
                if c2.button("Rimuovi", key=f"rm_user_{e}", width="stretch"):
                    ROOT_STORE.write_text(ACCESS_FILE, json.dumps({"emails": [x for x in emails if x != e]}, indent=1),
                                          "Accesso: rimuove utente")
                    st.rerun()
        else:
            st.info("Nessun utente autorizzato oltre agli amministratori.")
        st.caption("Amministratori (impostati nei secrets dell'app): " + ", ".join(sorted(ADMINS)))
