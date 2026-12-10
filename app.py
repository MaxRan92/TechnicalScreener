"""Dashboard web (Streamlit): imposta i parametri, lancia lo scan, guarda i grafici.

Avvio locale:   streamlit run app.py
Testi dell'interfaccia in inglese e italiano: scanner/i18n.py
"""
from __future__ import annotations

import copy
import html
import time
import json
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st
import yaml

from scanner import (alerts, chart_widget, data, drawings, history, i18n, library, pricedb, remote, saved, sessions,
                     systematic, training, ui, watchlist)
from scanner import indicators as ind
from scanner.i18n import fmt_date, fmt_ts, n_tickers, t
from scanner.scan import (add_signal_dates, load_user_config, loosest_filters, needs_rs, prepare_rs, public_columns,
                          run_setup, save_user_config)
from scanner.storage import GitHubStore, LocalStore, user_folder
from scanner.setups import CONDITION_LABELS, CONDITIONS, PARAM_SPECS, default_params

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title="PB Technical Screener", page_icon=str(ROOT / "assets" / "favicon.png"), layout="wide",
                   initial_sidebar_state="collapsed")


# --------------------------------------------------------------------------- #
# Lingua: l'app è in inglese (i testi italiani restano in scanner/i18n.py)
# --------------------------------------------------------------------------- #
st.session_state["lang"] = "en"
if "quote" not in st.session_state:          # una citazione a caso per ogni apertura della pagina
    import random

    st.session_state["quote"] = random.randrange(len(ui.QUOTES))
QUOTE = st.session_state["quote"]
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
    st.html(ui.header(quote=QUOTE))
    st.html(ui.login_card(message))
    c = st.columns([1.3, 1, 1.3])[1]
    if not st.user.is_logged_in:
        c.button(t("login.google"), type="primary", width="stretch", on_click=st.login, key="btn_login")
    else:
        c.button(t("login.logout"), width="stretch", on_click=st.logout, key="btn_logout_login")
    st.stop()


if CLOUD:
    if not (GH_REPO and GH_TOKEN):
        st.error(t("err.config"))
        st.stop()
    if not st.user.is_logged_in:
        login_page()
    EMAIL = (st.user.get("email") or "").strip().lower()
    ADMINS = {e.strip().lower() for e in _secret("cloud", "admins", [])}
    IS_ADMIN = EMAIL in ADMINS
    if "root_store" not in st.session_state:
        # dati degli utenti: repository privato a parte (data_repo); senza, il ramo "userdata" del repo del codice
        st.session_state["root_store"] = GitHubStore(_secret("github", "data_repo") or GH_REPO,
                                                     _secret("github", "data_token") or GH_TOKEN,
                                                     _secret("github", "data_branch", "userdata"))
    ROOT_STORE = st.session_state["root_store"]
    if not IS_ADMIN and EMAIL not in [e.lower() for e in access_emails(ROOT_STORE)]:
        login_page(t("login.denied", email=EMAIL))
    if st.session_state.get("store_email") != EMAIL:
        st.session_state["store"] = ROOT_STORE.child(user_folder(EMAIL))
        st.session_state["store_email"] = EMAIL
    STORE = st.session_state["store"]
else:
    EMAIL, IS_ADMIN, ROOT_STORE = None, True, None
    STORE = LocalStore(ROOT)

# --------------------------------------------------------------------------- #
# Dati (in cache per non riscaricare a ogni click)
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=6 * 3600, show_spinner=t("spin.universe"))
def get_universe(ucfg_json: str) -> pd.DataFrame:
    return data.load_universe(json.loads(ucfg_json))


@st.cache_data(ttl=6 * 3600, show_spinner=t("spin.prices"))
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
        opts.append((t("search.use_ticker", q=q.upper()), q.upper()))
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
    if "rsi_divergence" in conds:
        from scanner.setups import CONDITIONS as _C
        ok_, m_ = _C["rsi_divergence"](daily, weekly, conds["rsi_divergence"])
        return m_.get("_overlay") if ok_ else None
    return None


def default_tf(setup: dict | None) -> str:
    """Timeframe con cui aprire il grafico: settimanale per basi e canali, giornaliero per gli altri setup."""
    conds = (setup or {}).get("conditions", [])
    types = {c["type"] for c in conds}
    if not types or types & {"lateral_base", "weekly_channel"}:
        return "W"
    if any(c.get("params", {}).get("timeframe") == "W" for c in conds):    # es. divergenza settimanale
        return "W"
    return "D"


# --------------------------------------------------------------------------- #
# Grafico con disegni + salvataggio
# --------------------------------------------------------------------------- #
def chart_prefs() -> dict:
    """Indicatori scelti dall'utente (valgono per tutti i grafici)."""
    if "chart_prefs" not in st.session_state:
        st.session_state["chart_prefs"] = drawings.load_prefs(STORE)
    return st.session_state["chart_prefs"]


def _rerun_chart() -> None:
    """Riesegue solo il grafico (più veloce); se non si può, tutta la pagina."""
    try:
        st.rerun(scope="fragment")
    except Exception:
        st.rerun()


def handle_chart_event(val, setup_name: str, chart_id: str | None = None, key: str = "", name: str = "") -> None:
    """Azioni dal grafico (ognuna registrata una sola volta, poi l'esito torna al grafico):
    - save_drawings: disegni e nota del titolo (in galleria: aggiorna il grafico salvato aperto);
    - save_gallery: nuova istantanea in Grafici salvati;
    - watch: aggiunge o toglie il titolo dalla watchlist;
    - prefs: indicatori scelti;
    - tf: timeframe scelto (i disegni non ancora salvati passano al nuovo timeframe)."""
    if not val or val.get("action") not in ("save_drawings", "save_gallery", "prefs", "tf", "watch"):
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
            st.toast(t("chart.prefs_err", e=e))
        return
    if action == "tf":
        if val.get("tf") in chart_widget.TIMEFRAMES:
            st.session_state[f"tf_{key}"] = val["tf"]
        st.session_state[f"draft_{key}"] = {"symbol": sym, "context": val.get("context"),
                                            "drawings": val.get("drawings", []), "note": val.get("note", ""),
                                            "dirty": bool(val.get("dirty"))}
        _rerun_chart()
    try:
        if action == "watch":
            if val.get("add"):
                watchlist.add(STORE, sym, name or symbol_name(sym), val.get("price"))
                msg = t("wl.added", sym=sym)
            else:
                watchlist.remove(STORE, sym)
                msg = t("wl.removed", sym=sym)
        elif action == "save_drawings" and chart_id:
            saved.save(STORE, val, setup=setup_name, chart_id=chart_id)
            msg = t("chart.updated")
        elif action == "save_drawings":
            drawings.save(STORE, sym, val.get("drawings", []), val.get("note", ""), val.get("timeframe", "W"))
            if watchlist.contains(STORE, sym):      # una sola nota per titolo: anche quella della watchlist
                watchlist.set_note(STORE, sym, val.get("note", ""))
            msg = t("chart.drawings_saved", sym=sym)
        else:
            saved.save(STORE, val, setup=setup_name)
            msg = t("chart.added_gallery")
        if action == "save_drawings":
            st.session_state.pop(f"draft_{key}", None)
        st.session_state["_save_status"] = {"nonce": nonce, "ok": True, "msg": msg, "action": action}
    except Exception as e:
        st.session_state["_save_status"] = {"nonce": nonce, "ok": False, "action": action,
                                            "error": f"{type(e).__name__}: {e}"}
        st.session_state["_save_error"] = t("chart.save_err", e=f"{type(e).__name__}: {e}")
    st.rerun()


# --------------------------------------------------------------------------- #
# Dati intraday: scaricati solo per il titolo aperto nel grafico
# --------------------------------------------------------------------------- #
LIVE_EVERY = 30   # secondi tra un aggiornamento e l'altro a mercato aperto


@st.cache_data(ttl=20, show_spinner=False)
def intraday_recent(sym: str):
    """Ultime sedute a barre orarie: candela in corso e prezzo aggiornato."""
    return data.download_intraday(sym, period="5d")


@st.cache_data(ttl=3600, show_spinner=False)
def _intraday_history(sym: str):
    for period in ("2y", "1y", "6mo"):
        df, tz, fetched = data.download_intraday(sym, period=period)
        if len(df):
            return df, tz, fetched
    raise LookupError(sym)   # un errore non resta in cache: si riprova alla volta successiva


def intraday_history(sym: str):
    """Storico orario per il grafico 1H (Yahoo: al massimo gli ultimi 730 giorni)."""
    try:
        return _intraday_history(sym)
    except LookupError:
        return pd.DataFrame(), "", ""


@st.cache_data(ttl=20, show_spinner=False)
def intraday5_recent(sym: str):
    """Barre da 5 minuti della seduta in corso (solo quando il grafico è sul 5m)."""
    return data.download_intraday(sym, period="1d", interval="5m")


@st.cache_data(ttl=600, show_spinner=False)
def _intraday5_history(sym: str):
    df, tz, fetched = data.download_intraday(sym, interval="5m", days=59)
    if len(df):
        return df, tz, fetched
    raise LookupError(sym)


def intraday5_history(sym: str):
    """Barre da 5 minuti degli ultimi 60 giorni (il massimo di Yahoo), riscaricate ogni 10 minuti."""
    try:
        return _intraday5_history(sym)
    except LookupError:
        return pd.DataFrame(), "", ""


# Archivio storico lungo (dal 1999): Training e storico completo nei grafici
HIST_DIR = ROOT / "data_cache" / ("history_remote" if CLOUD else "history")
JOURNAL = "training/journal.json"
HIST_WORKFLOW = "build-history.yml"


@st.cache_data(ttl=3600, show_spinner=False)
def history_release() -> dict | None:
    try:
        return remote.release_info(GH_REPO, GH_TOKEN, "history")
    except Exception:
        return None


@st.cache_resource(show_spinner=False, max_entries=1)
def get_archive(stamp: str) -> history.Archive:
    if CLOUD:
        info = history_release() or {}
        return history.Archive(HIST_DIR, fetch=lambda name: remote.download_asset(GH_REPO, GH_TOKEN, "history", name,
                                                                                  HIST_DIR, info))
    return history.Archive(HIST_DIR)


def archive_stamp() -> str:
    if CLOUD:
        info = history_release() or {}
        return (info.get("index.parquet") or {}).get("updated_at", "")
    p = HIST_DIR / "meta.json"
    return str(p.stat().st_mtime) if p.exists() else ""



@st.cache_data(ttl=6 * 3600, max_entries=40, show_spinner=False)
def _old_history(sym: str, stamp: str) -> pd.DataFrame | None:
    """Storico dal 1999 di un titolo: dall'archivio se c'è, altrimenti da Yahoo (una volta ogni 6 ore)."""
    arch = get_archive(stamp) if stamp else None
    df = None
    if arch is not None:
        try:
            if arch.available():
                df = arch.load(sym)
        except Exception:
            df = None
    if df is None or df.empty:
        df = data.download_one(sym, "max")
        if df is not None and len(df):
            df.index = pd.to_datetime(df.index).tz_localize(None)
            df = df[df.index >= pd.Timestamp(history.START)]
    return df if df is not None and len(df) else None


def full_history(daily: pd.DataFrame | None, sym: str) -> pd.DataFrame | None:
    """Prezzi del database (recenti) preceduti dallo storico lungo. I prezzi rettificati per dividendi e
    split possono differire tra le due fonti: la parte vecchia viene riscalata sulla seduta in comune."""
    if daily is None or daily.empty:
        return daily
    try:
        old = _old_history(sym, archive_stamp())
    except Exception:
        return daily
    if old is None or old.empty or old.index[0] >= daily.index[0]:
        return daily
    common = old.index.intersection(daily.index)
    if len(common) == 0:
        return daily
    d0 = common[0]
    k = float(daily.at[d0, "Close"]) / float(old.at[d0, "Close"])
    if not np.isfinite(k) or k <= 0:
        return daily
    older = old[old.index < daily.index[0]].copy()
    for c in ("Open", "High", "Low", "Close"):
        older[c] = older[c] * k
    older["Volume"] = older["Volume"] / k
    return pd.concat([older[daily.columns.intersection(older.columns)], daily]).sort_index()


def live_chart(daily: pd.DataFrame | None, sym: str, name: str, ov, key: str, *, tf_default="W",
               setup_name: str = "", context: str | None = None, saved_drawings: list | None = None,
               saved_note: str = "", chart_id: str | None = None, before_chart=None) -> None:
    """Titolo con prezzo e variazione, pulsante watchlist e grafico disegnabile.

    I disegni salvati per il titolo vengono ricaricati (o, per i grafici fatti con la versione
    precedente, quelli dell'ultimo grafico in galleria). Le barre intraday di Yahoo aggiungono la
    seduta in corso; a mercato aperto questa parte della pagina si riaggiorna da sola ogni 30 secondi.
    context = id del grafico salvato aperto dalla galleria (con i suoi disegni)."""
    recent, tz, _ = intraday_recent(sym)
    live_at_start = data.is_live(recent, tz)
    daily = full_history(daily, sym)     # tutto lo storico disponibile (dal 1999), scorrendo il grafico

    def body():
        rec, tzr, fetched = intraday_recent(sym)
        live = data.is_live(rec, tzr)
        if live != live_at_start:   # mercato appena aperto o chiuso: riparto con l'aggiornamento giusto
            st.rerun()
        dl = chart_widget.with_intraday(daily, rec, live)
        close = float(dl["Close"].iloc[-1]) if dl is not None and len(dl) else None
        st.html(ui.ticker_head(sym, name, close, chg_1d(dl)))
        if before_chart:
            before_chart()
        if dl is None or dl.empty:
            st.warning(t("res.no_data", sym=sym))
            return
        # disegni: quelli non ancora salvati (cambio di timeframe) > grafico della galleria > disegni del titolo
        draft = st.session_state.get(f"draft_{key}")
        if draft and (draft["symbol"] != sym or draft.get("context") != context):
            st.session_state.pop(f"draft_{key}", None)
            draft = None
        if context:
            draw, note = saved_drawings, saved_note
        else:
            layer = drawings.get(STORE, sym)
            draw, note = None, watchlist_note(sym)
            if layer:
                draw, note = layer.get("drawings", []), layer.get("note", "") or note
            else:
                prev = saved.list_saved(STORE, sym)
                if prev:
                    draw, note = prev[0]["drawings"], note or prev[0].get("note", "")
        dirty = False
        if draft:
            draw, note, dirty = draft["drawings"], draft["note"], draft["dirty"]
        tf = st.session_state.get(f"tf_{key}", tf_default)
        bars_in = None
        if tf == "H":
            bars_in = data.combine_intraday(intraday_history(sym)[0], rec)
        elif tf == "5m":
            rec5, _, fetched5 = intraday5_recent(sym)
            bars_in = data.combine_intraday(intraday5_history(sym)[0], rec5)
            fetched = fetched5 or fetched
        updated = pd.Timestamp(fetched).strftime("%H:%M:%S") if fetched else ""
        val = chart_widget.drawing_chart(dl, sym, ov, tf, intraday=bars_in, live=live, updated=updated,
                                         drawings=draw, note=note, context=context, key=f"chart_{key}",
                                         status=st.session_state.get("_save_status"), prefs=chart_prefs(),
                                         dirty=dirty, in_watchlist=watchlist.contains(STORE, sym))
        handle_chart_event(val, setup_name, chart_id=chart_id, key=key, name=name)

    st.fragment(body, run_every=LIVE_EVERY if live_at_start else None, key=f"frag_{key}")()


def clickable_table(view: pd.DataFrame, styled, key: str) -> int:
    """Tabella in cui basta cliccare una cella qualsiasi per selezionare la riga (senza la colonna di
    caselle di selezione). Ritorna l'indice."""
    event = st.dataframe(styled, width="stretch", hide_index=True, on_select="rerun",
                         selection_mode="single-cell", key=f"tbl_{key}", placeholder="–")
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


def watchlist_note(sym: str) -> str:
    """Nota della watchlist (versioni precedenti: la nota stava solo lì)."""
    return next((i.get("note", "") for i in watchlist.load(STORE) if i["symbol"] == sym), "")


def first_line(text: str, n: int = 90) -> str:
    line = (text or "").strip().split("\n")[0]
    return line if len(line) <= n else line[: n - 1] + "…"


def chg_1d(daily: pd.DataFrame | None) -> float | None:
    if daily is None or len(daily) < 2:
        return None
    return float(daily["Close"].iloc[-1] / daily["Close"].iloc[-2] - 1)


def param_widget(key: str, spec: dict, value, wkey: str):
    """Controllo generato dalla specifica del parametro (vedi scanner/setups.py)."""
    label = i18n.pick(spec.get("label", key))
    if "options" in spec:
        opts = list(spec["options"])
        return st.selectbox(label, opts, index=opts.index(value) if value in opts else 0, key=wkey,
                            format_func=lambda o: i18n.pick(spec["options"][o]))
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


cfg = load_user_config(STORE)
if library.seed_templates(cfg):      # setup di esempio aggiunti una sola volta (poi l'utente li gestisce)
    save_user_config(STORE, cfg)
RESULTS_FILE = "results/latest.json"


# --------------------------------------------------------------------------- #
# Prezzi: database locale (SQLite) oppure file pubblicati da GitHub Actions (online)
# --------------------------------------------------------------------------- #
@st.cache_resource(show_spinner=t("spin.db"), max_entries=1)
def db_prices(ver: str):
    return pricedb.load_all_fast()


@st.cache_data(ttl=900, show_spinner=False)
def cloud_stamp() -> str | None:
    try:
        return remote.remote_stamp(GH_REPO, GH_TOKEN)
    except Exception:
        return None


@st.cache_resource(show_spinner=t("spin.cloud"), max_entries=1)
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
        with st.spinner(t("spin.import")):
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
                "runs": saved_run.get("runs") or {k: saved_run.get("run_at", "") for k in saved_run.get("results", {})},
            }
    except Exception:
        pass



def save_scan(meta: dict, results: dict, runs: dict | None = None) -> None:
    try:
        STORE.write_text(RESULTS_FILE, json.dumps({**meta, "runs": runs or {}, "results": {
            k: public_columns(v).to_dict("records") for k, v in results.items()}}, default=str), "Ultimo scan")
    except Exception as e:
        st.warning(t("run.not_saved", e=e))


prices_meta = {"n": len(PRICES), "last_date": db_stats["last_date"], "downloaded_at": db_stats["updated_at"] or ""} \
    if PRICES else None
scan_state = st.session_state.get("scan")
# risultati salvati prima che esistesse la data del segnale: la calcolo una volta
if scan_state and PRICES:
    _missing = [k for k, df in scan_state["results"].items() if len(df) and "signal_date" not in df]
    if _missing:
        with st.spinner(t("res.signals_spinner")):
            for k in _missing:
                _stp = next((s for s in cfg["setups"] if s["name"] == k), None)
                if _stp:
                    scan_state["results"][k] = add_signal_dates(scan_state["results"][k], _stp, PRICES, UNIVERSE)
        save_scan(scan_state["meta"], scan_state["results"], scan_state.get("runs"))
LATEST = str((scan_state or {}).get("meta", {}).get("date") or (prices_meta or {}).get("last_date") or "")[:10]


def new_today(res: pd.DataFrame) -> pd.Series:
    """Titoli entrati nello screener nell'ultima seduta."""
    if res.empty or "signal_date" not in res or not LATEST:
        return pd.Series(False, index=res.index)
    return res["signal_date"].astype(str).str[:10] == LATEST



def rows_text(n_rows: int) -> str:
    return t("db.rows_m", n=f"{n_rows / 1e6:,.1f}") if n_rows >= 1e6 else t("db.rows", n=f"{n_rows:,}")


# --------------------------------------------------------------------------- #
# Testata e indicatori di sintesi
# --------------------------------------------------------------------------- #
hdr_right = fmt_date(prices_meta["last_date"]) if prices_meta else ""
st.html(ui.header(hdr_right, t("hdr.scan_at", ts=fmt_ts(scan_state["meta"]["run_at"])) if scan_state else "",
                  quote=QUOTE))

if st.session_state.get("_save_toast"):
    st.toast(st.session_state.pop("_save_toast"))
if st.session_state.get("_save_error"):
    st.error(st.session_state.pop("_save_error"))

if CLOUD:   # account (prima era nel pannello laterale)
    _a1, _a2 = st.container(key="acct_row").columns([9, 1.1], vertical_alignment="center")
    _a1.html(f'<div class="acct">{html.escape(t("sb.signed_in_plain", email=EMAIL))}'
             f'{html.escape(t("sb.admin")) if IS_ADMIN else ""}</div>')
    _a2.button(t("login.logout"), on_click=st.logout, width="stretch", key="btn_logout")

_tab_keys = (["scanner", "watchlist", "chart", "saved", "training", "leaderboard", "systematic", "alerts"]
             + (["users"] if CLOUD and IS_ADMIN else []))
_tab_labels = {k: t(f"tab.{k}") for k in _tab_keys}
_goto = st.session_state.pop("goto_tab", None)       # passaggio a un'altra scheda chiesto dal codice
if _goto in _tab_labels:
    st.session_state["main_tabs"] = _tab_labels[_goto]
_tabs = st.tabs(list(_tab_labels.values()), key="main_tabs", on_change="rerun")
tab_scan, tab_watch, tab_chart, tab_saved, tab_train, tab_board, tab_sys, tab_alerts = _tabs[:8]
tab_users = _tabs[8] if len(_tabs) > 8 else None

# --------------------------------------------------------------------------- #
# Setup aperto nella libreria dello Scanner (usato anche da Search e Watchlist per base e canale)
# --------------------------------------------------------------------------- #
names = [s_["name"] for s_ in cfg["setups"]]
if st.session_state.get("lib_open") not in names:
    st.session_state["lib_open"] = names[0]
OPEN = st.session_state["lib_open"]
setup = next(s_ for s_ in cfg["setups"] if s_["name"] == OPEN)
setups_now = cfg["setups"]
setups_by_name = {s_["name"]: s_ for s_ in setups_now}


def show_results(res: pd.DataFrame, prices: dict | None, key: str, res_setup: dict):
    """Tabella cliccabile: selezionando una riga, il grafico sotto mostra quel titolo."""
    if res.empty:
        st.info(t("res.none"))
        return
    view, styled = ui.pretty(public_columns(res), highlight=res.index[new_today(res)])
    i = clickable_table(view, styled, key)
    row = res.iloc[i]
    sym = row["symbol"]
    daily = prices[sym] if prices and sym in prices else get_one(sym)
    ov = row.get("_overlay") if "_overlay" in res else None
    if (ov is None or (isinstance(ov, float) and pd.isna(ov))) and daily is not None and len(daily):
        ov = compute_overlay(daily, res_setup)
    live_chart(daily, sym, row.get("name", ""), ov, key, setup_name=res_setup.get("name", ""),
               tf_default=default_tf(res_setup))


@st.cache_data(show_spinner=False, max_entries=12)
def recent_cached(setup_j: str, db_ver: str) -> pd.DataFrame:
    """Segnali delle ultime 26 settimane (anche non più attivi) sui prezzi dello scanner, calcolati una volta per
    setup e aggiornamento del database; i periodi più corti sono un filtro su questi."""
    stp = json.loads(setup_j)
    rs = prepare_rs(PRICES) if needs_rs(stp) else None
    return systematic.recent_signals(PRICES, stp, UNIVERSE, weeks=26, rs=rs)


def show_recent(setup_: dict, key: str) -> None:
    """Vista «ultime N settimane»: tutti i segnali del periodo, attivi e finiti, con l'andamento da allora."""
    c1, _ = st.columns([2, 5])
    weeks = c1.segmented_control(t("rc.weeks"), [4, 8, 13, 26], default=8, key=f"rc_weeks_{key}",
                                 format_func=lambda w: t("rc.w", n=w), help=t("rc.weeks_help")) or 8
    with st.spinner(t("rc.loading")):
        rec = recent_cached(json.dumps(setup_, sort_keys=True, default=str), pricedb.version())
    if rec is not None and len(rec):
        last = max(d.index[-1] for d in PRICES.values() if d is not None and len(d))
        rec = rec[pd.to_datetime(rec["signal_date"]) >= last - pd.Timedelta(weeks=int(weeks))].reset_index(drop=True)
    if rec is None or rec.empty:
        st.info(t("rc.none", n=weeks))
        return
    act = int(rec["active"].sum())
    st.caption(t("rc.summary", n=len(rec), a=act, m=f"{rec['since'].mean():+.1%}", up=f"{(rec['since'] > 0).mean():.0%}", w=weeks))
    view = pd.DataFrame({
        t("rc.c_date"): rec["signal_date"], "Ticker": rec["symbol"], t("rc.c_name"): rec["name"],
        t("rc.c_status"): [t("rc.active") if a else t("rc.ended", d=e) + (" · " + t(f"rc.why_{w}") if w else "")
                           for a, e, w in zip(rec["active"], rec["ended"], rec.get("why", pd.Series([""] * len(rec))))],
        t("rc.c_close0"): rec["close_signal"], t("rc.c_close"): rec["close_now"], t("rc.c_since"): rec["since"],
        t("rc.c_best"): rec["best"], t("rc.c_worst"): rec["worst"],
        t("rc.c_cap"): [ui._big(x) if x is not None and x == x else "" for x in rec["market_cap"]],
        t("rc.c_sector"): rec["sector"]})
    pc = [t("rc.c_since"), t("rc.c_best"), t("rc.c_worst")]
    styled = (view.style.format({t("rc.c_close0"): "{:,.2f}", t("rc.c_close"): "{:,.2f}", **{c: "{:+.1%}" for c in pc}})
              .map(lambda v: "color:#22c55e" if v > 0 else ("color:#ef4444" if v < 0 else ""), subset=pc)
              .map(lambda v: "color:#2dd4bf;font-weight:600" if v == t("rc.active") else "color:#94a3b8",
                   subset=[t("rc.c_status")]))
    i = clickable_table(view, styled, f"rc_{key}")
    st.caption(t("rc.cap"))
    row = rec.iloc[i]
    sym = row["symbol"]
    daily = PRICES.get(sym) if PRICES else get_one(sym)
    if daily is None or not len(daily):
        return
    try:                                    # il disegno del setup (divergenza, base…) com'era al giorno del segnale
        ov = compute_overlay(daily.iloc[:int(row["_pos"]) + 1], setup_)
    except Exception:
        ov = None
    live_chart(daily, sym, row.get("name", ""), ov, f"rc_{key}", setup_name=setup_.get("name", ""),
               tf_default=default_tf(setup_))


# --------------------------------------------------------------------------- #
# Scheda Scanner: 1. database prezzi  ·  2. esecuzione dei setup  ·  3. risultati
# --------------------------------------------------------------------------- #
with tab_scan:
    def run_update(add_new: bool = True, new_limit: int = 0, rebuild: bool = False):
        """Aggiorna (o crea) il database: solo le sedute mancanti per i titoli già presenti,
        storico completo per quelli nuovi."""
        with st.status(t("db.updating"), expanded=True) as status:
            if rebuild:
                pricedb.reset()
            st.write(t("db.universe"))
            univ = data.load_universe(cfg.get("universe", {}))
            univ = data.prefilter_universe(univ, loosest_filters(cfg["setups"]))
            followed = [w["symbol"] for w in watchlist.load(STORE)] + [g["symbol"] for g in saved.list_saved(STORE)] + \
                [json.loads(f.read_text(encoding="utf-8")).get("symbol", "") for f in (ROOT / "drawings").glob("*.json")]
            tickers = univ["symbol"].tolist() + [s for s in followed if s]
            st.write(t("db.followed", n=f"{len(tickers):,}"))
            bar = st.progress(0.0)
            summary = pricedb.update(
                tickers, univ, add_new=add_new, new_limit=new_limit, log=st.write,
                progress=lambda d, tot, fase: bar.progress(min(d / max(tot, 1), 1.0), text=f"{fase}: {d:,} / {tot:,}"))
            parts = [t("db.updated_n", n=f"{summary['updated']:,}")]
            if summary["new"]:
                parts.append(t("db.new_n", n=f"{summary['new']:,}"))
            if summary["refreshed"]:
                parts.append(t("db.refreshed_n", n=f"{summary['refreshed']:,}"))
            if summary["failed"]:
                parts.append(t("db.failed_n", n=f"{summary['failed']:,}"))
            status.update(label=t("db.done", s=f"{summary['seconds']:.0f}", parts=", ".join(parts)), state="complete")
        db_prices.clear()
        st.rerun()

    # ------------------------------------------------------------------ una riga: prezzi · setup · esegui
    do_update = None
    if db_stats["n_symbols"]:
        db_note = t("ctl.last_update", ts=fmt_ts(db_stats["updated_at"] or ""))
    else:
        db_note = t("ctl.db_not_ready") if CLOUD else t("ctl.db_empty")
    c_db, c_set, c_run = st.container(key="ctl_row").columns([2.3, 4, 1.3], vertical_alignment="top")
    with c_db.container(gap=None):
        st.html(ui.ctl_label())
        if CLOUD:
            # online i prezzi si aggiornano da soli ogni sera; l'amministratore può avviare subito l'aggiornamento
            tip = t("ctl.auto_help")
            run_info = cloud_last_run() if IS_ADMIN else None
            if IS_ADMIN:
                tip = t("run.now_help")
                if run_info:
                    if run_info["status"] == "completed":
                        stato = t({"success": "run.completed", "failure": "run.failed", "cancelled": "run.cancelled"}
                                  .get(run_info["conclusion"], "run.finished"))
                    elif run_info["status"] in ("in_progress", "queued"):
                        stato = t(f"run.{run_info['status']}")
                    else:
                        stato = run_info["status"]
                    tip += "\n\n" + t("ctl.run_info", state=stato, ts=fmt_ts(run_info["started"]), url=run_info["url"])
            if st.button(t("ctl.update_db") if IS_ADMIN else t("ctl.db"), width="stretch", key="btn_db",
                         type="primary" if IS_ADMIN else "secondary", disabled=not IS_ADMIN, help=tip):
                try:
                    remote.dispatch_update(GH_REPO, GH_TOKEN)
                    st.session_state["db_dispatched"] = time.time()
                    cloud_last_run.clear()
                    cloud_stamp.clear()
                    st.toast(t("run.started"))
                except Exception as e:
                    st.error(t("run.err", e=e))
        else:
            b1, b2 = st.columns([2.4, 1], gap="xsmall")
            empty = not db_stats["n_symbols"]
            if b1.button(t("ctl.create_db") if empty else t("ctl.update_db"), type="primary", width="stretch",
                         key="btn_db", help=t("db.empty") if empty else t("db.update_help")):
                do_update = {}
            with b2.popover(t("ctl.options"), width="stretch"):
                if empty:
                    st.caption(t("db.empty"))
                    limit = st.slider(t("db.limit"), 0, 3000, 0, 100, key="db_limit")
                    if st.button(t("ctl.create_db"), type="primary", key="btn_build"):
                        do_update = {"new_limit": limit}
                else:
                    st.caption(t("ctl.stats", n=n_tickers(db_stats["n_symbols"]), rows=rows_text(db_stats["n_rows"]),
                                 mb=f"{max(db_stats['size_mb'], 0.1):,.0f}"))
                    add_new = st.toggle(t("db.add_new"), True, key="db_add_new")
                    new_limit = st.number_input(t("db.new_limit"), 0, 5000, 0, 100, key="db_new_limit")
                    if st.button(t("db.update_opts"), key="btn_update_opts"):
                        do_update = {"add_new": add_new, "new_limit": int(new_limit)}
                    st.divider()
                    st.caption(t("db.rebuild_note"))
                    sure = st.checkbox(t("ctl.rebuild_sure"), key="db_rebuild_sure")
                    if st.button(t("db.rebuild"), disabled=not sure, key="btn_rebuild"):
                        do_update = {"rebuild": True}
        st.html(ui.button_note("btn_db", db_note))   # ultimo aggiornamento, in piccolo dentro il pulsante

    if CLOUD:
        # Mentre GitHub scarica i prezzi: riquadro che pulsa, controllato ogni 15 s; a fine lavoro l'app si ricarica
        def _db_running(info) -> bool:
            just_sent = time.time() - st.session_state.get("db_dispatched", 0) < 90
            return just_sent or bool(info and info["status"] in ("in_progress", "queued"))

        if _db_running(cloud_last_run()):
            @st.fragment(run_every=15)
            def db_watch():
                cloud_last_run.clear()
                info = cloud_last_run()
                if _db_running(info):
                    st.session_state["db_was_running"] = True
                    since = fmt_ts(info["started"]) if info and info["status"] != "completed" else ""
                    st.html(ui.loading_box(t("db.remote_running"), t("db.remote_since", ts=since) if since else ""))
                elif st.session_state.pop("db_was_running", False):
                    cloud_stamp.clear()
                    st.rerun(scope="app")
            db_watch()
    lib_open = st.session_state.setdefault("lib_expanded", True)
    with c_set.container(gap=None):
        st.html(ui.ctl_label())
        if st.button(t("lib.bar", n=len(setups_now), name=OPEN), width="stretch", key="btn_lib",
                     icon=":material/expand_less:" if lib_open else ":material/expand_more:"):
            st.session_state["lib_expanded"] = not lib_open
            st.rerun()
    with c_run.container(gap=None):
        st.html(ui.ctl_label())
        run_all = st.button(t("lib.run_all"), width="stretch", disabled=not prices_meta, key="btn_run_all",
                            help=t("lib.run_all_help"))

    if do_update is not None:
        run_update(**do_update)

    def run_setups(to_run: list[dict]) -> None:
        """Esegue i setup sui prezzi attuali e salva i risultati (gli altri setup tengono i loro)."""
        prev = st.session_state.get("scan") or {"results": {}, "runs": {}}
        results = {k: v for k, v in prev.get("results", {}).items() if k in setups_by_name}
        runs = {k: v for k, v in (prev.get("runs") or {}).items() if k in setups_by_name}
        now = pd.Timestamp.now(tz="Europe/Rome").isoformat(timespec="seconds")
        with st.spinner(t("run.spinner")):
            for stp in to_run:
                results[stp["name"]] = run_setup(stp, PRICES, UNIVERSE)
                runs[stp["name"]] = now
        meta = {"run_at": now, "date": prices_meta["last_date"]}
        st.session_state["scan"] = {"meta": meta, "results": results, "runs": runs}
        save_scan(meta, results, runs)
        st.rerun()

    if run_all:   # i setup con "Include in Run all" attivo e almeno una condizione
        run_setups([s_ for s_ in setups_now if s_.get("enabled", True) and s_.get("conditions")])

    def save_setups(new_open: str | None = None) -> None:
        save_user_config(STORE, cfg)
        if new_open:
            st.session_state["lib_open"] = new_open
        st.rerun()

    def unique_name(base: str) -> str:
        name, n = base, 2
        while name in setups_by_name:
            name, n = f"{base} {n}", n + 1
        return name

    def start_edit(name: str) -> None:
        st.session_state["lib_edit"] = name
        st.session_state["lib_draft"] = copy.deepcopy(setups_by_name.get(name) or {})
        st.session_state["lib_ver"] = st.session_state.get("lib_ver", 0) + 1

    def stop_edit() -> None:
        for k in ("lib_edit", "lib_draft"):
            st.session_state.pop(k, None)

    # ------------------------------------------------------------------ libreria: tessere dei setup
    res_all = (scan_state or {}).get("results", {})
    runs_all = (scan_state or {}).get("runs", {}) or {}
    if lib_open:
        with st.container(key="lib_panel"):
            cards = setups_now + [None]
            for row0 in range(0, len(cards), 4):
                cols = st.columns(4, gap="medium")
                for j_, (col, stp) in enumerate(zip(cols, cards[row0:row0 + 4])):
                    if stp is None:    # tessera "New setup"
                        with col.container(border=True, key="tile_new"):
                            st.html(f'<div class="lib-new"><div class="lib-name">{t("lib.new")}</div>'
                                    f'<div class="lib-desc" style="min-height:0">{t("lib.new_sub")}</div></div>')
                            n1, n2 = st.columns(2)
                            if n1.button(t("lib.blank"), width="stretch", key="lib_blank"):
                                name = unique_name(t("lib.new_name"))
                                cfg["setups"].append({"name": name, "enabled": True,
                                                      "filters": copy.deepcopy(setup.get("filters", {})),
                                                      "conditions": []})
                                start_edit(name)
                                st.session_state["lib_draft"] = copy.deepcopy(cfg["setups"][-1])
                                save_setups(name)
                            if n2.button(t("sb.duplicate"), width="stretch", key="lib_dup_tile"):
                                dup = copy.deepcopy(setup)
                                dup["name"] = unique_name(setup["name"] + t("sb.copy"))
                                cfg["setups"].append(dup)
                                start_edit(dup["name"])
                                save_setups(dup["name"])
                            with st.popover(t("lib.from_template"), width="stretch"):
                                for ti, tpl in enumerate(library.TEMPLATES):
                                    if st.button(tpl["name"], key=f"lib_tpl_{ti}", width="stretch",
                                                 help=tpl.get("description")):
                                        new = copy.deepcopy(tpl)
                                        new["name"] = unique_name(tpl["name"])
                                        new["enabled"] = True
                                        cfg["setups"].append(new)
                                        save_setups(new["name"])
                            st.download_button(t("sb.download"), yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
                                               "setups.yaml", width="stretch", key="btn_dl_setups")
                        continue
                    is_open = stp["name"] == OPEN
                    res = res_all.get(stp["name"])
                    if res is not None:
                        k_new = int(new_today(res).sum())
                        stats = t("lib.stats", ts=fmt_ts(runs_all.get(stp["name"], "")), n=len(res)) + \
                            (f" · <b>{t('lib.new_n', n=k_new)}</b>" if k_new else "")
                    else:
                        stats = t("lib.not_run")
                    with col.container(border=True, key="tile_open" if is_open else f"tile_{row0 + j_}"):
                        st.html(library.tile_html(stp, stats))
                        if st.button(t("lib.opened") if is_open else t("lib.open"), width="stretch",
                                     type="primary" if is_open else "secondary", key=f"lib_open_{stp['name']}",
                                     disabled=is_open):
                            stop_edit()
                            st.session_state["lib_open"] = stp["name"]
                            st.rerun()

            # ---------------------------------------------------------- scheda del setup aperto
            editing = st.session_state.get("lib_edit") == OPEN
            with st.container(border=True, key="setup_detail"):
                h1, h2 = st.columns([1.6, 1.4], vertical_alignment="top")
                h1.html(f'<div class="lib-title">{html.escape(OPEN)}</div>'
                        f'<div class="lib-sub">{html.escape(library.description(setup))}</div>')
                with h2:
                    b1, b2, b3, b4 = st.columns([1.25, 1, 0.9, 1.45])
                    if b1.button(t("lib.edit"), width="stretch", key="lib_edit_btn", disabled=editing):
                        start_edit(OPEN)
                        st.rerun()
                    if b2.button(t("sb.duplicate"), width="stretch", key="lib_dup"):
                        dup = copy.deepcopy(setup)
                        dup["name"] = unique_name(OPEN + t("sb.copy"))
                        cfg["setups"].append(dup)
                        save_setups(dup["name"])
                    with b3.popover(t("lib.delete"), width="stretch", disabled=len(setups_now) < 2):
                        st.write(t("lib.delete_q", name=OPEN))
                        if st.button(t("lib.delete_ok"), type="primary", key="lib_delete_ok"):
                            cfg["setups"] = [s_ for s_ in cfg["setups"] if s_["name"] != OPEN]
                            stop_edit()
                            save_setups(cfg["setups"][0]["name"])
                    if b4.button(t("lib.run"), type="primary", width="stretch", key="lib_run",
                                 disabled=not prices_meta or not setup.get("conditions")):
                        run_setups([setup])

                if editing:
                    draft = st.session_state["lib_draft"]
                    k = f"ed{st.session_state.get('lib_ver', 0)}"
                    ed = copy.deepcopy(draft)
                    e1, e2 = st.columns([1.2, 1])
                    ed["name"] = e1.text_input(t("sb.name"), draft.get("name", ""), key=f"{k}_name").strip()
                    ed["enabled"] = e2.toggle(t("lib.in_run_all"), draft.get("enabled", True), key=f"{k}_en")
                    ed["description"] = st.text_area(t("lib.description"), draft.get("description")
                                                     or library.description(draft), key=f"{k}_desc", height=80)
                    st.html(ui.section(t("sb.liquidity")))
                    fx = ed.setdefault("filters", {})
                    f1, f2, f3, f4 = st.columns(4)
                    with f1:
                        fx["min_market_cap"] = money_input(t("sb.mcap"), fx.get("min_market_cap", 0), f"{k}_mcap")
                    with f2:
                        fx["min_avg_volume"] = money_input(t("sb.vol"), fx.get("min_avg_volume", 0), f"{k}_vol")
                    with f3:
                        fx["min_avg_dollar_volume"] = money_input(t("sb.dvol"), fx.get("min_avg_dollar_volume", 0),
                                                                  f"{k}_dvol")
                    with f4:
                        fx["min_price"] = st.number_input(t("sb.price"), 0.0, 10000.0, float(fx.get("min_price", 0)), 1.0,
                                                          key=f"{k}_minp")
                    remove_ci = None
                    for ci, c in enumerate(ed.get("conditions", [])):
                        st.html(ui.section(i18n.pick(library.CONDITION_LABELS.get(c["type"], c["type"]))))
                        specs = PARAM_SPECS.get(c["type"], {})
                        c["negate"] = st.toggle(t("lib.negate"), bool(c.get("negate")), key=f"{k}_{ci}_neg",
                                                help=t("lib.negate_help"))
                        if not c["negate"]:
                            c.pop("negate", None)
                        dflt = default_params(c["type"])
                        pcols = st.columns(3)
                        for j, (pk, spec) in enumerate(specs.items()):
                            default = c.get("params", {}).get(pk, dflt.get(pk, spec.get("min", 0)))
                            with pcols[j % 3]:
                                c.setdefault("params", {})[pk] = param_widget(pk, spec, default, f"{k}_{ci}_{pk}")
                        if st.button(t("sb.remove_cond"), key=f"{k}_rm_{ci}"):
                            remove_ci = ci
                    a1, a2, _ = st.columns([2, 1, 2], vertical_alignment="bottom")
                    new_c = a1.selectbox(t("sb.add_cond"), [None] + library.condition_order(), key=f"{k}_newc",
                                         format_func=lambda x: t("sb.select") if x is None
                                         else i18n.pick(CONDITION_LABELS.get(x, x)))
                    add = a2.button(t("sb.add_cond"), key=f"{k}_add", disabled=new_c is None, width="stretch")
                    if remove_ci is not None or add:
                        if remove_ci is not None:
                            ed["conditions"].pop(remove_ci)
                        if add:
                            ed.setdefault("conditions", []).append({"type": new_c, "params": default_params(new_c)})
                        st.session_state["lib_draft"] = ed
                        st.session_state["lib_ver"] = st.session_state.get("lib_ver", 0) + 1
                        st.rerun()
                    st.divider()
                    s1, s2, _ = st.columns([1, 1, 4])
                    if s1.button(t("sb.save"), type="primary", width="stretch", key=f"{k}_save"):
                        if not ed["name"]:
                            st.warning(t("lib.need_name"))
                        elif ed["name"] != OPEN and ed["name"] in setups_by_name:
                            st.warning(t("lib.name_taken", name=ed["name"]))
                        else:
                            cfg["setups"] = [ed if s_["name"] == OPEN else s_ for s_ in cfg["setups"]]
                            sc = st.session_state.get("scan")
                            if sc and ed["name"] != OPEN:      # rinomina: i risultati seguono il setup
                                for key_ in ("results", "runs"):
                                    if OPEN in (sc.get(key_) or {}):
                                        sc[key_][ed["name"]] = sc[key_].pop(OPEN)
                                save_scan(sc["meta"], sc["results"], sc.get("runs"))
                            stop_edit()
                            st.toast(t("sb.saved"))
                            save_setups(ed["name"])
                    if s2.button(t("lib.cancel"), width="stretch", key=f"{k}_cancel"):
                        stop_edit()
                        st.rerun()
                else:
                    g1, g2 = st.columns([1.2, 1], gap="large")
                    g1.html(f'<div class="lib-thumb" style="padding:14px">{library.illustration(setup)}</div>'
                            f'<div class="lib-note">{t("lib.illustration")}</div>')
                    g2.html(library.specs_html(setup))

    # ------------------------------------------------------------------ risultati del setup aperto
    res = res_all.get(OPEN)
    if res is not None:
        st.html(ui.setup_title(OPEN, t("hdr.scan_at", ts=fmt_ts(runs_all.get(OPEN) or (scan_state or {}).get("meta", {}).get("run_at", "")))))
        res_view = st.segmented_control(t("rc.view"), ["active", "recent"], default="active", key="res_view",
                                        format_func=lambda x: t(f"rc.v_{x}"), help=t("rc.view_help")) or "active"
        if res_view == "recent" and PRICES:
            show_recent(setup, OPEN)
        else:
            show_results(res, PRICES, f"scan_{OPEN}", setup)
    elif prices_meta:
        st.html(ui.setup_title(OPEN, t("lib.not_run")))
        st.info(t("lib.press_run"))

# --------------------------------------------------------------------------- #
# Scheda Grafico: ricerca per nome o ticker
# --------------------------------------------------------------------------- #
with tab_chart:
    try:
        from streamlit_searchbox import st_searchbox

        tk = st_searchbox(ticker_suggestions, placeholder=t("ch.search_ph"),
                          label=t("ch.search_label"), key="ticker_search", debounce=300, default="AAPL")
    except ImportError:  # componente non installato: ricerca in due passi
        q = st.text_input(t("ch.search_simple"), "AAPL", key="ticker_q")
        opts = ticker_suggestions(q)
        tk = st.selectbox(t("ch.results"), opts, format_func=lambda o: o[0], key="ticker_pick")[1] if opts else None
    tk = (tk or "").strip().upper()
    if tk:
        daily = PRICES.get(tk)
        if daily is None or daily.empty:
            daily = get_one(tk)
        if daily is None or daily.empty:
            st.warning(t("ch.no_data"))
        else:
            ch = compute_overlay(daily, setup)

            def base_caption(ch=ch):
                if isinstance(ch, ind.Base):
                    st.caption(t("ch.base", w=ch.weeks, since=fmt_date(str(ch.start.date())), res=f"{ch.resistance:.2f}",
                                 dist=f"{ch.dist_to_res:+.1%}", sup=f"{ch.support:.2f}", depth=f"{ch.depth_pct:.0%}",
                                 rt=ch.res_touches, stt=ch.sup_touches, tgt=f"{ch.target:.2f}"))
                elif isinstance(ch, ind.Divergence):
                    st.caption(t("ch.div_" + ch.kind, d1=fmt_date(str(ch.t1.date())), p1=f"{ch.p1:.2f}", r1=f"{ch.r1:.0f}",
                                 d2=fmt_date(str(ch.t2.date())), p2=f"{ch.p2:.2f}", r2=f"{ch.r2:.0f}"))
                elif isinstance(ch, ind.Channel):
                    st.caption(t("ch.channel", w=ch.weeks, slope=f"{ch.slope_annual:+.0%}", width=f"{ch.width_pct:.0%}",
                                 pos=f"{ch.position:.2f}"))
                else:
                    st.caption(t("ch.none"))

            live_chart(daily, tk, symbol_name(tk), ch, "single", setup_name=setup["name"], before_chart=base_caption,
                       tf_default=default_tf(setup))

# --------------------------------------------------------------------------- #
# Scheda Grafici salvati
# --------------------------------------------------------------------------- #
with tab_saved:
    items = saved.list_saved(STORE)
    open_id = st.session_state.get("open_saved")
    item = saved.get(STORE, open_id) if open_id else None
    if item:
        if st.button(t("sv.back"), key="btn_back_gallery"):
            st.session_state.pop("open_saved", None)
            st.rerun()
        daily = PRICES.get(item["symbol"])
        if daily is None or daily.empty:
            daily = get_one(item["symbol"])
        if daily is None or daily.empty:
            st.warning(t("ch.no_data"))
        else:
            live_chart(daily, item["symbol"], first_line(item.get("note", ""), 60), None, f"saved_{item['id']}",
                       tf_default=item.get("timeframe", "W"), setup_name=item.get("setup", ""), context=item["id"],
                       saved_drawings=item["drawings"], saved_note=item.get("note", ""), chart_id=item["id"])
        st.divider()

    if not items:
        st.info(t("sv.empty"))
    else:
        flt = st.text_input(t("sv.filter"), key="flt_saved", placeholder=t("sv.filter"),
                            label_visibility="collapsed").strip().lower()
        if flt:
            items = [i for i in items if flt in i["symbol"].lower() or flt in (i.get("note") or "").lower()]
        st.html(ui.section(t("sv.section", n=len(items))))
        cols = st.columns(3)
        for n, it in enumerate(items):
            with cols[n % 3].container(border=True):
                png = saved.png_bytes(STORE, it["id"])
                if png:
                    st.image(png, width="stretch")
                tf_lbl = t(f"tf.{it.get('timeframe', 'W')}")
                st.html(ui.ticker_head(it["symbol"], f"{tf_lbl}  ·  {fmt_date(it['updated_at'][:10])}"))
                if it.get("note"):
                    nt = it["note"].strip()
                    st.write(nt if len(nt) <= 240 else nt[:239] + "…")
                if it.get("setup"):
                    st.caption(it["setup"])
                b1, b2 = st.columns(2)
                if b1.button(t("sv.open"), key=f"open_{it['id']}", width="stretch"):
                    st.session_state["open_saved"] = it["id"]
                    st.rerun()
                with b2.popover(t("sv.delete"), width="stretch"):
                    st.write(t("sv.delete_q", sym=it["symbol"]))
                    if st.button(t("sv.delete_ok"), key=f"del_{it['id']}", type="primary"):
                        saved.delete(STORE, it["id"])
                        if st.session_state.get("open_saved") == it["id"]:
                            st.session_state.pop("open_saved", None)
                        st.rerun()

# --------------------------------------------------------------------------- #
# Scheda Watchlist
# --------------------------------------------------------------------------- #
with tab_watch:
    a1, a2 = st.columns([5, 1], vertical_alignment="bottom")
    with a1:
        try:
            from streamlit_searchbox import st_searchbox

            new_sym = st_searchbox(ticker_suggestions, placeholder=t("wl.search_ph"),
                                   label=t("wl.search_label"), key="wl_search", debounce=300)
        except ImportError:
            new_sym = st.text_input(t("wl.text_label"), key="wl_text")
    with a2:
        if st.button(t("wl.add_btn"), width="stretch", disabled=not new_sym, key="wl_add_btn", type="primary"):
            sym_new = new_sym.strip().upper()
            if watchlist.contains(STORE, sym_new):
                st.toast(t("wl.already", sym=sym_new))
            else:
                watchlist.add(STORE, sym_new, symbol_name(sym_new))
                st.toast(t("wl.added", sym=sym_new))
                st.rerun()

    items = watchlist.load(STORE)
    if not items:
        st.info(t("wl.empty"))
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
                 "note": first_line((drawings.get(STORE, it["symbol"]) or {}).get("note") or it.get("note", "")),
                 "added": fmt_date(it.get("added_at", "")[:10])}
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
        st.html(ui.section(t("wl.section", n=n_tickers(len(wl)))))
        view, styled = ui.pretty(wl)
        i = clickable_table(view, styled, "watch")
        r = wl.iloc[i]
        sym = r["symbol"]
        d = prices_wl.get(sym)
        if d is None or d.empty:
            d = get_one(sym)
        ov_w = compute_overlay(d, setup) if d is not None and len(d) else None
        live_chart(d, sym, r["name"], ov_w, "watch", setup_name=setup["name"])

# --------------------------------------------------------------------------- #
# Scheda Alerts: mail giornaliera con i titoli entrati oggi nello screener scelto
# --------------------------------------------------------------------------- #
def smtp_settings() -> dict | None:
    sm = {k: _secret("smtp", k, "") for k in ("host", "port", "user", "password", "sender")}
    return sm if sm["user"] and sm["password"] else None


with tab_alerts:
    saved_setups = cfg["setups"]
    names = [s_["name"] for s_ in saved_setups]
    if "al_items" not in st.session_state:               # copia di lavoro: si salva con «Salva alert»
        st.session_state["al_stored"] = alerts.load(STORE)
        st.session_state["al_items"] = copy.deepcopy(st.session_state["al_stored"])
    items = st.session_state["al_items"]
    stored = st.session_state["al_stored"]
    smtp = smtp_settings()
    st.html(ui.section(t("al.section")))
    st.write(t("al.how"))
    if not CLOUD:
        st.caption(t("al.local"))

    def _time_label(x: str) -> str:
        return t("al.t_close") if x == "close" else t("al.t_hour", h=x)

    remove_id, preview_id, test_id = None, None, None
    for n_, a_ in enumerate(items):
        k_ = f"al_{a_['id']}"
        with st.container(border=True, key=f"alert_box_{n_}"):
            h1, h2 = st.columns([5, 1.2], vertical_alignment="center")
            title_ = a_["setup"] or t("al.untitled")
            h1.html(f'<div class="lib-title" style="font-size:1.05rem">{html.escape(t("al.alert_n", n=n_ + 1))} · '
                    f'{html.escape(title_)}</div>')
            a_["enabled"] = h2.toggle(t("al.active"), a_["enabled"], key=f"{k_}_on")
            c1, c2, c3 = st.columns([1.6, 1.6, 1.1])
            a_["setup"] = c1.selectbox(t("al.setup"), names, key=f"{k_}_setup",
                                       index=names.index(a_["setup"]) if a_["setup"] in names else 0)
            a_["mode"] = c2.selectbox(t("al.mode"), list(alerts.MODES), key=f"{k_}_mode",
                                      index=list(alerts.MODES).index(a_["mode"]),
                                      format_func=lambda m: t("al.m_" + m))
            a_["time"] = c3.selectbox(t("al.time"), alerts.TIMES, key=f"{k_}_time",
                                      index=alerts.TIMES.index(a_["time"]), format_func=_time_label)
            a_["email"] = ", ".join(alerts.recipients(st.text_input(
                t("al.email"), a_["email"] or (EMAIL or ""), key=f"{k_}_email",
                placeholder="name@gmail.com, colleague@example.com")))
            e1, e2, e3, e4 = st.columns([2.6, 1, 1, 1], vertical_alignment="bottom")
            a_["send_empty"] = e1.checkbox(t("al.send_empty") if a_["mode"] == "new" else t("al.send_empty10"),
                                           a_["send_empty"], key=f"{k_}_empty")
            if e2.button(t("al.preview"), width="stretch", key=f"{k_}_prev"):
                preview_id = a_["id"]
            if e3.button(t("al.test"), width="stretch", key=f"{k_}_test", disabled=smtp is None,
                         help=None if smtp else t("al.no_smtp")):
                test_id = a_["id"]
            if e4.button(t("al.delete"), width="stretch", key=f"{k_}_del"):
                remove_id = a_["id"]
            a_["setup_def"] = next((s_ for s_ in saved_setups if s_["name"] == a_["setup"]), a_.get("setup_def"))
            bad_ = [x for x in alerts.recipients(a_["email"]) if not alerts.valid(x)]
            if bad_:
                st.warning(t("al.bad_some", bad=", ".join(bad_)))

            if a_["id"] in (preview_id, test_id):
                if not PRICES:
                    st.warning(t("al.no_prices"))
                else:
                    stp = next(s_ for s_ in saved_setups if s_["name"] == a_["setup"])
                    day = alerts.last_session(PRICES)
                    pk_ = (json.dumps(stp, sort_keys=True, default=str), day, a_["mode"])
                    cache_ = st.session_state.setdefault("_al_prev", {})
                    if pk_ not in cache_:
                        with st.spinner(t("al.computing")):
                            cache_[pk_] = alerts.select(stp, PRICES, UNIVERSE, day, a_["mode"])
                    rows_ = cache_[pk_]
                    app_url = _secret("cloud", "app_url", "")
                    if a_["id"] == test_id:
                        to_ = [x for x in alerts.recipients(a_["email"]) if alerts.valid(x)]
                        if not to_:
                            st.warning(t("al.bad_email"))
                        else:
                            try:
                                subj, page, imgs = alerts.build_email(a_["setup"], day, rows_, PRICES, app_url, mode=a_["mode"])
                                for to in to_:
                                    alerts.send_email(smtp, to, "[Test] " + subj, page, imgs)
                                st.success(t("al.test_sent", email=", ".join(to_)))
                            except Exception as e:
                                st.error(t("al.test_err", e=f"{type(e).__name__}: {e}"))
                    subj, page, _ = alerts.build_email(a_["setup"], day, rows_, PRICES, app_url, inline="data",
                                                       mode=a_["mode"])
                    st.html(ui.section(t("al.preview_of", d=fmt_date(day))))
                    st.write(f"**{subj}**")
                    with st.container(border=True):
                        st.html(page)

    if remove_id:
        st.session_state["al_items"] = [x for x in items if x["id"] != remove_id]
        st.rerun()
    f1, f2, _ = st.columns([1.2, 1.2, 4])
    if f1.button(t("al.add"), width="stretch", key="al_add", disabled=not names):
        new_ = alerts.normalize({"alerts": [{"email": EMAIL or "", "setup": names[0] if names else ""}]})[0]
        items.append(new_)
        st.rerun()
    if f2.button(t("al.save"), type="primary", width="stretch", key="al_save"):
        bad_any = [a_ for a_ in items if a_["enabled"] and (not alerts.recipients(a_["email"]) or
                                                            any(not alerts.valid(x) for x in alerts.recipients(a_["email"])))]
        if bad_any:
            st.warning(t("al.bad_email_n", n=", ".join(str(items.index(x) + 1) for x in bad_any)))
        else:
            st.session_state["al_stored"] = alerts.save(STORE, items)
            st.session_state["al_items"] = copy.deepcopy(st.session_state["al_stored"])
            st.toast(t("al.saved"))
            st.rerun()
    if not items:
        st.info(t("al.none"))
    else:
        strip_ = lambda L_: json.dumps([{k: v for k, v in x.items() if k != "setup_def"} for x in L_], sort_keys=True)
        if strip_(items) != strip_(stored):
            st.warning(t("al.unsaved_list"))
    active_ = [a_ for a_ in stored if a_["enabled"] and a_["email"]]
    st.caption(t("al.summary", n=len(active_)) if active_ else t("al.status_off"))


# --------------------------------------------------------------------------- #
# Scheda Training: grafici storici a caso, date nascoste e prezzi riscalati, trade giorno per giorno
# --------------------------------------------------------------------------- #
def load_journal() -> list[dict]:
    try:
        return json.loads(STORE.read_text(JOURNAL) or "[]")
    except Exception:
        return []


def save_training_chart(ep: dict, ev: dict, status_key: str) -> None:
    """Salva il grafico del Training in Grafici salvati: prezzi e date veri, trade come disegni, nota con i dettagli."""
    try:
        trades = ev.get("trades") or []
        saved.save(STORE, {"symbol": ep["symbol"], "timeframe": "D", "note": training.trade_note(ep, trades),
                           "drawings": training.trade_drawings(ep, trades), "png": ev.get("png") or ""},
                   setup=ep.get("setup") or t("tr.any"))
        st.session_state[status_key] = {"nonce": ev.get("nonce"), "ok": True}
        st.toast(t("chart.added_gallery"))
    except Exception as e:
        st.session_state[status_key] = {"nonce": ev.get("nonce"), "ok": False, "error": f"{type(e).__name__}: {e}"}
    st.rerun()


def load_sessions() -> list[dict]:
    """Sessioni dell'utente (lette una volta per visita, poi tenute in memoria e riscritte a ogni modifica)."""
    if "tr_sessions" not in st.session_state:
        st.session_state["tr_sessions"] = sessions.load(STORE)
    return st.session_state["tr_sessions"]


def save_sessions(items: list[dict], msg: str) -> None:
    try:
        sessions.save(STORE, items, msg)
    except Exception as e:
        st.error(t("run.err", e=e))


def kp_html(items: list[tuple]) -> None:
    """Riquadri KPI: (etichetta, valore, classe colore[, spiegazione al passaggio del mouse])."""
    def one(i, it):
        a, b, c = it[:3]
        tip = it[3] if len(it) > 3 and it[3] else ""
        attr = f' data-tip="{html.escape(tip, quote=True)}"' + (' class="tip-r"' if i % 6 >= 4 else "") if tip else ""
        return f'<div{attr}><span>{html.escape(a)}{"<i>ⓘ</i>" if tip else ""}</span><b class="{c}">{html.escape(b)}</b></div>'
    st.html('<div class="tr-kpis">' + "".join(one(i, it) for i, it in enumerate(items)) + "</div>")


def pick_row(df: pd.DataFrame, key: str, column_config: dict | None = None) -> int | None:
    """Tabella: un clic su una cella qualsiasi seleziona la riga (niente caselle). None se nessun clic."""
    ev_ = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-cell",
                       key=key, column_config=column_config or {})
    sel_ = getattr(ev_, "selection", None) if ev_ else None
    cells_ = (sel_.get("cells", []) if isinstance(sel_, dict) else getattr(sel_, "cells", [])) if sel_ else []
    return int(cells_[0][0]) if cells_ else None


TRADE_COLS = {"exit_date": "tr.c_exit_date", "symbol": None, "side": "tr.c_side", "size_pct": "tr.c_size",
              "entry": "tr.c_entry", "exit": "tr.c_exit", "pnl_usd": "tr.c_pnl", "pct": "%", "r": "R",
              "balance_after": "tr.c_balance", "days": "tr.c_days", "reason": "tr.c_reason", "case_date": "tr.c_case"}


def trade_table(trades: list[dict], key: str, extra: dict | None = None) -> None:
    """Trade (più recenti prima); un clic apre sotto il grafico del trade, con prezzi veri."""
    if not trades:
        return
    df = pd.DataFrame(trades)
    cols = {**(extra or {}), **TRADE_COLS}
    df = df[[c for c in cols if c in df.columns]].copy()
    k = df.get("scale")
    for c in ("entry", "exit"):     # prezzi veri (nel simulatore erano riscalati a 100)
        if c in df.columns:
            df[c] = [float(v) / float(sc) if sc else float(v) for v, sc in
                     zip(df[c], [tr.get("scale") or 0 for tr in trades])]
    names = {c: ("Ticker" if c == "symbol" else (t(v) if v and v.startswith("tr.") else (v or c))) for c, v in cols.items()}
    df = df.rename(columns=names)
    cc = {names.get("pnl_usd"): st.column_config.NumberColumn(format="%+,.0f"),
          names.get("balance_after"): st.column_config.NumberColumn(format="$%,.0f"),
          "R": st.column_config.NumberColumn(format="%+.2f"), "%": st.column_config.NumberColumn(format="%+.1f"),
          names.get("entry"): st.column_config.NumberColumn(format="%.2f"),
          names.get("exit"): st.column_config.NumberColumn(format="%.2f"),
          names.get("size_pct"): st.column_config.NumberColumn(format="%d%%")}
    i = pick_row(df, f"tbl_tr_{key}", {k_: v_ for k_, v_ in cc.items() if k_})
    st.caption(t("tr.journal_hint"))
    if i is not None:
        show_review(trades[i], key, trades)


def show_review(tr: dict, key: str, pool: list[dict]) -> None:
    """Grafico di revisione: il caso del trade con tutti i trade fatti su quel grafico."""
    ep_id = tr.get("episode") or str(tr.get("id", "")).rsplit("-", 1)[0]
    cache = st.session_state.setdefault("tr_review_cache", {})
    if ep_id not in cache:
        arch_ = get_archive(archive_stamp())
        cache[ep_id] = training.review_episode(arch_, tr["symbol"], tr["case_date"], tr.get("setup", ""))
    rv_ep = cache[ep_id]
    if rv_ep is None:
        st.warning(t("tr.review_missing"))
        return
    rv_ep = {**rv_ep, "id": ep_id}
    rv_trades = [x for x in pool if (x.get("episode") or str(x.get("id", "")).rsplit("-", 1)[0]) == ep_id]
    st.html(ui.section(t("tr.review_title", sym=tr["symbol"], d=tr["case_date"])))
    ev2 = chart_widget.trainer_chart(rv_ep, title=t("tr.review"), key=f"trainer_review_{key}", review={"trades": rv_trades},
                                     save_status=st.session_state.get(f"tr_rsave_{key}"))
    if ev2 and ev2.get("action") == "save" and ev2.get("nonce") != st.session_state.get(f"tr_rnonce_{key}"):
        st.session_state[f"tr_rnonce_{key}"] = ev2.get("nonce")
        save_training_chart(rv_ep, {**ev2, "trades": rv_trades}, f"tr_rsave_{key}")


def board(items: list[dict]) -> None:
    """Classifica delle sessioni, KPI per setup, migliori trade, dettaglio di una sessione."""
    resumed = st.session_state.pop("tr_resumed", None)
    if resumed:
        st.success(t("tr.resumed_board", n=resumed))
    if not items:
        st.info(t("tr.board_empty"))
        return
    setups_b = sorted({s_["setup"] for s_ in items})
    f1, _ = st.columns([2, 5])
    sel = f1.selectbox(t("tr.filter"), ["__all__"] + setups_b, key="tr_bfilter",
                       format_func=lambda x: t("tr.all") if x == "__all__" else x)
    setup_f = None if sel == "__all__" else sel
    ag = sessions.setup_stats(items, setup_f)
    st.html(ui.section(t("tr.setup_stats", s=t("tr.all") if setup_f is None else setup_f)))
    if ag["sessions"]:
        pf_ = ag["profit_factor"]
        kp_html([(t("tr.k_sessions"), f"{ag['sessions']}", ""),
                 (t("tr.k_avg_ret"), f"{ag['avg_return']:+.1%}", "pos" if ag["avg_return"] >= 0 else "neg"),
                 (t("tr.k_best_ret"), f"{ag['best_return']:+.1%}", "pos" if ag["best_return"] >= 0 else "neg"),
                 (t("tr.k_pos"), f"{ag['positive']:.0%}", ""),
                 (t("tr.k_win"), f"{ag['win_rate']:.0%}", ""),
                 (t("tr.k_pf"), "∞" if pf_ == float("inf") else f"{pf_:.2f}", "")])
        kp_html([(t("tr.k_n"), f"{ag['trades']}", ""),
                 (t("tr.k_avg"), f"{ag['avg_r']:+.2f}R", "pos" if ag["avg_r"] >= 0 else "neg"),
                 (t("tr.k_avg_trade"), f"{ag['avg_trade_pct']:+.1f}%", "pos" if ag["avg_trade_pct"] >= 0 else "neg"),
                 (t("tr.k_worst_ret"), f"{ag['worst_return']:+.1%}", "neg" if ag["worst_return"] < 0 else ""),
                 (t("tr.k_days"), f"{ag['avg_days']:.0f}", ""), ("", "", "")])
    else:
        st.caption(t("tr.no_ended"))

    # ---------------------------------------------------------------- curve del conto di tutte le sessioni
    curves = [(s_.get("name") or sessions.default_name(s_), sessions.equity(s_)) for s_ in items
              if (setup_f is None or s_["setup"] == setup_f) and s_["trades"]]
    if curves:
        st.html(ui.section(t("tr.curves")))
        equity_multi(curves)

    # ---------------------------------------------------------------- classifica
    st.html(ui.section(t("tr.leaderboard")))
    rows = []
    for s_ in items:
        if setup_f is not None and s_["setup"] != setup_f:
            continue
        x = sessions.stats(s_)
        rows.append({"id": s_["id"], "name": (s_.get("name") or sessions.default_name(s_)) +
                     (" · " + t("tr.in_progress") if s_.get("status") == "active" else ""),
                     "setup": s_["setup"], "date": str(s_.get("started_at", ""))[:10], "trades": x["n"],
                     "ret": x["return"] * 100, "bal": x["balance"], "win": x["win_rate"] * 100,
                     "dd": x["max_dd"] * 100, "avg_r": x["avg_r"]})
    if rows:
        lb = pd.DataFrame(rows).sort_values("ret", ascending=False).reset_index(drop=True)
        lb.insert(0, "#", range(1, len(lb) + 1))
        show = lb.drop(columns="id").rename(columns={
            "name": t("tr.c_session"), "setup": "Setup", "date": t("tr.c_date"), "trades": t("tr.k_n"),
            "ret": t("tr.k_return"), "bal": t("tr.k_balance"), "win": t("tr.k_win"), "dd": t("tr.k_dd"), "avg_r": t("tr.k_avg")})
        i = pick_row(show, "tbl_board", {
            t("tr.k_return"): st.column_config.NumberColumn(format="%+.1f%%"),
            t("tr.k_balance"): st.column_config.NumberColumn(format="$%,.0f"),
            t("tr.k_win"): st.column_config.NumberColumn(format="%.0f%%"),
            t("tr.k_dd"): st.column_config.NumberColumn(format="%.1f%%"),
            t("tr.k_avg"): st.column_config.NumberColumn(format="%+.2f")})
        if i is not None:
            pick_id = lb.iloc[i]["id"]
        else:      # sessione appena conclusa, oppure quella scelta prima (resta aperta mentre si rivedono i trade)
            pick_id = st.session_state.pop("tr_board_pick", None) or st.session_state.get("tr_board_sel")
        st.session_state["tr_board_sel"] = pick_id
        st.caption(t("tr.board_hint"))
        if pick_id:
            s_ = sessions.get(items, pick_id)
            if s_:
                session_detail(items, s_)

    # ---------------------------------------------------------------- migliori trade
    best = sessions.best_trades(items, setup_f, 10)
    if best:
        st.html(ui.section(t("tr.best_trades")))
        trade_table(best, "best", {"session": "tr.c_session"})


def equity_chart(curve: list[float]) -> None:
    """Curva del conto trade dopo trade (asse dei dollari attorno ai valori, non da zero)."""
    import altair as alt
    df = pd.DataFrame({"trade": range(len(curve)), "balance": curve})
    lo, hi = min(curve), max(curve)
    pad = max((hi - lo) * 0.15, hi * 0.01)
    base = alt.Chart(df).encode(
        x=alt.X("trade:Q", title=t("tr.k_n"), axis=alt.Axis(tickMinStep=1, format="d", labelColor="#e2e8f0", titleColor="#e2e8f0", gridColor="#152033")),
        y=alt.Y("balance:Q", title=t("tr.k_balance"), scale=alt.Scale(domain=[lo - pad, hi + pad], zero=False),
                axis=alt.Axis(format="$,.0f", labelColor="#e2e8f0", titleColor="#e2e8f0", gridColor="#152033")))
    line = base.mark_line(color="#14b8a6", strokeWidth=2) + base.mark_circle(color="#2dd4bf", size=36)
    rule = alt.Chart(pd.DataFrame({"y": [curve[0]]})).mark_rule(color="#e2e8f0", strokeDash=[4, 4], opacity=.5).encode(y="y:Q")
    st.altair_chart((line + rule).properties(height=220).configure_view(strokeWidth=0)
                    .configure(background="transparent"), width="stretch")


def resume_label(s_: dict) -> str:
    x = sessions.stats(s_)
    return (f"{s_.get('name') or sessions.default_name(s_)} · {s_['setup']} · {x['n']} trade · "
            f"${x['balance']:,.0f} ({x['return']:+.1%})")


def resume_session(items: list[dict], s_: dict) -> None:
    sessions.resume(s_)
    save_sessions(items, "Training: sessione ripresa")
    st.session_state.pop("tr_episode", None)
    st.session_state["tr_resumed"] = s_.get("name") or sessions.default_name(s_)
    st.session_state["goto_tab"] = "training"           # si continua a tradare nella scheda Training
    st.rerun()


def session_kpis(s_: dict) -> None:
    x = sessions.stats(s_)
    pf_ = x["profit_factor"]
    kp_html([(t("tr.k_balance"), f"${x['balance']:,.0f}", ""),
             (t("tr.k_return"), f"{x['return']:+.1%}", "pos" if x["return"] >= 0 else "neg"),
             (t("tr.k_n"), f"{x['n']}", ""), (t("tr.k_win"), f"{x['win_rate']:.0%}", ""),
             (t("tr.k_dd"), f"{x['max_dd']:.1%}", "neg" if x["max_dd"] < 0 else ""),
             (t("tr.k_pf"), "∞" if pf_ == float("inf") else f"{pf_:.2f}", "")])
    kp_html([(t("tr.k_avg"), f"{x['avg_r']:+.2f}R", "pos" if x["avg_r"] >= 0 else "neg"),
             (t("tr.k_avg_win"), f"${x['avg_win']:+,.0f}", "pos" if x["avg_win"] > 0 else ""),
             (t("tr.k_avg_loss"), f"${x['avg_loss']:+,.0f}", "neg" if x["avg_loss"] < 0 else ""),
             (t("tr.k_best_tr"), f"${x['best']:+,.0f}", "pos" if x["best"] > 0 else ""),
             (t("tr.k_avg_size"), f"{x['avg_size']:.0f}%", ""),
             (t("tr.k_days"), f"{x['avg_days']:.0f}", "")])


def equity_multi(curves: list[tuple[str, list[float]]]) -> None:
    """Una curva del conto per sessione, trade dopo trade, tutte da $10.000."""
    import altair as alt
    rows = [{"session": n, "trade": i, "balance": v} for n, c in curves for i, v in enumerate(c)]
    df = pd.DataFrame(rows)
    lo, hi = df["balance"].min(), df["balance"].max()
    pad = max((hi - lo) * 0.1, hi * 0.01)
    ch = alt.Chart(df).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=25)).encode(
        x=alt.X("trade:Q", title=t("tr.k_n"), axis=alt.Axis(tickMinStep=1, format="d", labelColor="#e2e8f0", titleColor="#e2e8f0", gridColor="#152033")),
        y=alt.Y("balance:Q", title=t("tr.k_balance"), scale=alt.Scale(domain=[lo - pad, hi + pad], zero=False),
                axis=alt.Axis(format="$,.0f", labelColor="#e2e8f0", titleColor="#e2e8f0", gridColor="#152033")),
        color=alt.Color("session:N", title=t("tr.c_session"), scale=alt.Scale(scheme="tableau10"),
                        legend=alt.Legend(labelColor="#e2e8f0", titleColor="#e2e8f0", orient="bottom", columns=4, labelLimit=260)),
        tooltip=[alt.Tooltip("session:N", title=t("tr.c_session")), alt.Tooltip("trade:Q", title=t("tr.k_n")),
                 alt.Tooltip("balance:Q", title=t("tr.k_balance"), format="$,.0f")])
    rule = alt.Chart(pd.DataFrame({"y": [sessions.START_BALANCE]})).mark_rule(color="#e2e8f0", strokeDash=[4, 4], opacity=.5).encode(y="y:Q")
    st.altair_chart((ch + rule).properties(height=280).configure_view(strokeWidth=0).configure(background="transparent"),
                    width="stretch")


def session_detail(items: list[dict], s_: dict) -> None:
    st.html(ui.section(t("tr.detail", n=s_.get("name") or sessions.default_name(s_))))
    if s_.get("note"):
        st.caption(s_["note"])
    session_kpis(s_)
    curve = sessions.equity(s_)
    if len(curve) > 1:
        equity_chart(curve)
    trade_table(s_["trades"][::-1], "det_" + s_["id"])
    if s_.get("status") == "ended":
        busy = sessions.active(items)
        if st.button(t("tr.resume"), key=f"tr_res_{s_['id']}", type="primary", disabled=busy is not None,
                     help=t("tr.resume_busy", n=busy.get("name") or sessions.default_name(busy)) if busy else t("tr.resume_help")):
            resume_session(items, s_)
        with st.popover(t("tr.delete_session")):
            st.write(t("tr.delete_session_q"))
            if st.button(t("tr.reset_ok"), type="primary", key=f"tr_del_{s_['id']}"):
                items.remove(s_)
                save_sessions(items, "Training: sessione eliminata")
                st.rerun()


with tab_train:
    stamp_h = archive_stamp()
    arch = get_archive(stamp_h) if stamp_h else None
    if arch is None or not arch.available():
        st.html(ui.section(t("tr.section")))
        st.info(t("tr.no_archive"))
        if CLOUD:
            if IS_ADMIN:
                run_h = None
                try:
                    run_h = remote.last_run(GH_REPO, GH_TOKEN, HIST_WORKFLOW)
                except Exception:
                    pass
                if run_h and run_h["status"] in ("in_progress", "queued"):
                    st.html(ui.loading_box(t("tr.building_remote"), t("tr.remote_since", ts=fmt_ts(run_h["started"]))))
                elif st.button(t("tr.build_remote"), type="primary", key="btn_hist_remote"):
                    try:
                        remote.dispatch_update(GH_REPO, GH_TOKEN, workflow=HIST_WORKFLOW)
                        st.toast(t("tr.build_started"))
                    except Exception as e:
                        st.error(t("run.err", e=e))
            else:
                st.caption(t("tr.ask_admin"))
        else:
            lim = st.number_input(t("tr.build_limit"), 0, 10000, 0, 100, key="hist_limit")
            if st.button(t("tr.build_local"), type="primary", key="btn_hist_local"):
                from update_prices import select_tickers
                with st.status(t("tr.building"), expanded=True) as stt:
                    bar_ = st.progress(0.0)
                    tick, univ_ = select_tickers(None)
                    if lim:
                        tick = tick[:int(lim)]
                    history.build(tick, HIST_DIR, univ_, progress=lambda d, n: bar_.progress(d / max(n, 1)),
                                  log=lambda m: st.write(m))
                    stt.update(label=t("tr.built"), state="complete")
                get_archive.clear()
                st.rerun()
    else:
        hmeta = arch.meta()
        y_max = pd.Timestamp(hmeta.get("built_at") or pd.Timestamp.now()).year
        SESS = load_sessions()
        if True:
            act = sessions.active(SESS)
            ended_name = st.session_state.pop("tr_just_ended", None)
            if ended_name:
                st.success(t("tr.ended_msg", n=ended_name))
            resumed = st.session_state.get("tr_resumed")
            if resumed and act is not None:
                st.success(t("tr.resumed_msg", n=resumed))     # lo toglie la scheda Leaderboard, che viene dopo
            if act is None:
                # ---------------------------------------------------- nuova sessione
                st.html(ui.section(t("tr.new_session")))
                modes = [None] + [s_["name"] for s_ in cfg["setups"]]
                c1, c2 = st.columns([2.2, 2.2], vertical_alignment="bottom")
                mode = c1.selectbox(t("tr.mode"), modes, key="tr_mode", format_func=lambda m: t("tr.any") if m is None else m)
                years = c2.slider(t("tr.years"), 1999, y_max, (1999, y_max), key="tr_years")
                light = {}
                if mode is None:
                    l1, l2, _ = st.columns([1, 1, 2.2])
                    light["min_price"] = l1.number_input(t("tr.min_price"), 0.0, 1000.0, 5.0, 1.0, key="tr_minp")
                    light["min_dollar_volume"] = l2.number_input(t("tr.min_dvol"), 0.0, 1000.0, 5.0, 1.0, key="tr_mindv") * 1e6
                n1, n2 = st.columns([3.2, 1.2], vertical_alignment="bottom")
                sname = n1.text_input(t("tr.session_name"), key="tr_sname", placeholder=t("tr.session_name_ph"))
                if n2.button(t("tr.start_session"), type="primary", width="stretch", key="tr_start"):
                    snew = sessions.start(SESS, mode or t("tr.any"), light, years, sname)
                    snew["setup_def"] = copy.deepcopy(setups_by_name[mode]) if mode else None
                    save_sessions(SESS, "Training: nuova sessione")
                    st.session_state.pop("tr_episode", None)
                    st.rerun()
                st.caption(t("tr.session_help"))
                ended_s = [x for x in SESS if x.get("status") == "ended"]
                if ended_s:
                    st.html(ui.section(t("tr.resume_title")))
                    r1, r2 = st.columns([3.2, 1.2], vertical_alignment="bottom")
                    ended_s = sorted(ended_s, key=lambda x: str(x.get("ended_at") or ""), reverse=True)
                    rid = r1.selectbox(t("tr.resume_pick"), [x["id"] for x in ended_s], key="tr_resume_pick",
                                       format_func=lambda i: resume_label(sessions.get(SESS, i)))
                    if r2.button(t("tr.resume"), width="stretch", key="tr_resume_btn"):
                        resume_session(SESS, sessions.get(SESS, rid))
            else:
                # ---------------------------------------------------- sessione in corso
                stt = sessions.stats(act)
                head = (f'<div class="tr-sess"><div><span>{html.escape(t("tr.session"))}</span>'
                        f'<b>{html.escape(act.get("name") or act["setup"])}</b>'
                        f'<small>{html.escape(act["setup"])} · {html.escape(" – ".join(map(str, act.get("years") or [])))}</small></div>')
                st.html(head + "</div>")
                kp_html([(t("tr.k_balance"), f"${stt['balance']:,.0f}", ""),
                         (t("tr.k_return"), f"{stt['return']:+.1%}", "pos" if stt["return"] >= 0 else "neg"),
                         (t("tr.k_n"), f"{stt['n']}", ""),
                         (t("tr.k_win"), f"{stt['win_rate']:.0%}", ""),
                         (t("tr.k_avg"), f"{stt['avg_r']:+.2f}R", "pos" if stt["avg_r"] >= 0 else "neg"),
                         (t("tr.k_dd"), f"{stt['max_dd']:.1%}", "neg" if stt["max_dd"] < 0 else "")])
                b1, b2, _ = st.columns([1.2, 1.2, 4])
                new_click = b1.button(t("tr.new"), type="primary", width="stretch", key="tr_new_btn")
                new_click = new_click or st.session_state.pop("tr_want_new", False)   # "New chart" dentro il grafico
                with b2.popover(t("tr.end_session"), width="stretch"):
                    en = st.text_input(t("tr.session_name"), act.get("name") or sessions.default_name(act), key="tr_end_name")
                    note = st.text_area(t("tr.session_note"), key="tr_end_note", height=90)
                    if st.button(t("tr.end_confirm"), type="primary", key="tr_end_ok"):
                        sessions.end(act, en, note)
                        save_sessions(SESS, "Training: sessione conclusa")
                        st.session_state.pop("tr_episode", None)
                        st.session_state["tr_just_ended"] = act["name"]
                        st.session_state["tr_board_pick"] = act["id"]
                        st.session_state["goto_tab"] = "leaderboard"
                        st.rerun()

                ep = st.session_state.get("tr_episode")
                if ep is not None and ep.get("session") != act["id"]:
                    ep = None
                if ep is None and not new_click:
                    st.info(t("tr.start_hint"))
                if new_click:
                    rng = np.random.default_rng()
                    holder = st.empty()
                    with holder.container():
                        with st.spinner(t("tr.searching")):
                            yrs = tuple(act.get("years") or (1999, y_max))
                            stp = act.get("setup_def") or setups_by_name.get(act["setup"])
                            if stp is None:
                                ep_new = training.pick_light(arch, {**(act.get("filters") or {}), "years": yrs}, rng,
                                                             avoid=(ep or {}).get("symbol"))
                            else:
                                pk = "tr_pool_" + json.dumps([stp.get("filters"), stp.get("conditions"), yrs], sort_keys=True, default=str)
                                pool = st.session_state.setdefault(pk, [])
                                seen = st.session_state.setdefault(pk + "_seen", set())
                                ep_new = training.pick_setup(arch, stp, rng, pool, seen, years=yrs, avoid=(ep or {}).get("symbol"))
                    holder.empty()
                    if ep_new is None:
                        st.warning(t("tr.not_found"))
                    else:
                        ep_new["session"] = act["id"]
                        ep_new["balance0"] = sessions.balance(act)
                        ep_new["setup"] = act["setup"]
                        st.session_state["tr_episode"] = ep = ep_new
                        st.session_state["tr_n"] = len({x.get("episode") for x in act["trades"]}) + 1
                if ep:
                    ev = chart_widget.trainer_chart(ep, title=t("tr.chart_n", n=st.session_state.get("tr_n", 1)), key="trainer",
                                                    save_status=st.session_state.get("tr_save_status"),
                                                    balance=ep.get("balance0", sessions.balance(act)))
                    if ev and ev.get("nonce") != st.session_state.get("tr_nonce") and ev.get("episode") == ep["id"]:
                        st.session_state["tr_nonce"] = ev.get("nonce")
                        added = sessions.add_trades(act, ep, ev.get("trades") or [])
                        if added:
                            save_sessions(SESS, "Training: trade")
                        if ev.get("action") == "save":
                            save_training_chart(ep, ev, "tr_save_status")
                        if ev.get("action") == "new":
                            st.session_state["tr_want_new"] = True
                            st.rerun()
                        if added:
                            st.rerun()          # aggiorna saldo e statistiche della sessione qui sopra
                if act["trades"]:
                    st.html(ui.section(t("tr.session_perf")))
                    session_kpis(act)
                    equity_chart(sessions.equity(act))
                    st.html(ui.section(t("tr.session_trades")))
                    trade_table(act["trades"][::-1], "cur")
        st.caption(t("tr.archive_info", n=hmeta.get("n_symbols", 0), ts=fmt_ts(hmeta.get("built_at", ""))))


# --------------------------------------------------------------------------- #
# Scheda Leaderboard: classifica delle sessioni di training
# --------------------------------------------------------------------------- #
with tab_board:
    if arch is None or not arch.available():
        st.info(t("tr.no_archive"))
    else:
        board(load_sessions())


# --------------------------------------------------------------------------- #
# Scheda Systematic: backtest di un trading system su tutto l'archivio storico
# --------------------------------------------------------------------------- #
SYS_DIR = ROOT / "data_cache" / "systematic"
SYS_FILE = "systematic/systems.json"
SIG_FILE = "systematic/signals/{key}.csv.gz"
SIG_INFO = "systematic/signals/{key}.json"
EPOCH = pd.Timestamp("1970-01-01")
# valore iniziale dei campi numerici per ogni tipo (ogni tipo ha il suo campo: cambiando tipo non si mescolano)
SY_VALS = {"sl": {"pct": 8.0, "atr": 2.0, "low": 10.0}, "tp": {"pct": 20.0, "r": 3.0, "atr": 4.0},
           "trail": {"pct": 10.0, "atr": 3.0}, "time": {"d": 20, "w": 8}}
SY_KEYS = ["sy_dir", "sy_entry", "sy_entry_valid", "sy_sl_type", "sy_tp_type", "sy_trail_type", "sy_time_unit", "sy_ml_mode", "sy_ml",
           "sy_cost", "sy_one", "sy_mode", "sy_n", "sy_capital", "sy_maxpos", "sy_size", "sy_cash", "sy_cash_rate"] + \
          [f"sy_{k}_{x}" for k, d_ in SY_VALS.items() for x in d_]


def sy_init() -> None:
    ss = st.session_state
    defaults = {"sy_dir": "long", "sy_entry": "open", "sy_entry_valid": 3, "sy_sl_type": "atr", "sy_tp_type": "r",
                "sy_trail_type": "none", "sy_time_unit": "w", "sy_ml_mode": "none", "sy_ml": 20.0, "sy_cost": 0.10, "sy_one": True, "sy_mode": "all",
                "sy_n": 200, "sy_capital": 10_000, "sy_maxpos": 10, "sy_size": 10.0, "sy_seed": 0,
                "sy_cash": "hist", "sy_cash_rate": 3.0,
                "sy_from": pd.Timestamp("1999-01-01").date(), "sy_to": pd.Timestamp.today().date()}
    for k, v in defaults.items():
        ss.setdefault(k, v)
    for k, d_ in SY_VALS.items():
        for x, v in d_.items():
            ss.setdefault(f"sy_{k}_{x}", v)


def sy_rules() -> dict:
    ss = st.session_state
    sl_t, tp_t, tr_t, tu = ss["sy_sl_type"], ss["sy_tp_type"], ss["sy_trail_type"], ss["sy_time_unit"]
    val = lambda k, x: float(ss.get(f"sy_{k}_{x}", 0) or 0)
    return {"direction": ss["sy_dir"] or "long", "entry": ss["sy_entry"], "entry_valid": int(ss["sy_entry_valid"]),
            "sl_type": sl_t, "sl": (val("sl", sl_t) / 100 if sl_t == "pct" else val("sl", sl_t)) if sl_t != "none" else 0,
            "tp_type": tp_t, "tp": (val("tp", tp_t) / 100 if tp_t == "pct" else val("tp", tp_t)) if tp_t != "none" else 0,
            "trail_type": tr_t, "trail": (val("trail", tr_t) / 100 if tr_t == "pct" else val("trail", tr_t)) if tr_t != "none" else 0,
            "time_unit": tu, "time": int(val("time", tu)) if tu != "none" else 0, "cost": float(ss["sy_cost"]) / 100,
            "max_loss_mode": ss["sy_ml_mode"], "max_loss": float(ss["sy_ml"]) / 100 if ss["sy_ml_mode"] != "none" else 0}


def sy_day(d) -> int:
    return int((pd.Timestamp(d) - EPOCH).days)


def sy_date(n) -> str:
    return fmt_date(pd.Timestamp(int(n), unit="D")) if n is not None and int(n) >= 0 else "–"


def sy_iso(n) -> str:
    return str(pd.Timestamp(int(n), unit="D").date()) if n is not None and int(n) >= 0 else ""


@st.cache_data(show_spinner=False, ttl=900, max_entries=20)
def sy_stored(user: str, key: str) -> tuple[bytes | None, dict]:
    """Segnali salvati nello storage (per ricostruire i percorsi dopo un riavvio dell'app)."""
    try:
        b = STORE.read_bytes(SIG_FILE.format(key=key))
        info = json.loads(STORE.read_text(SIG_INFO.format(key=key)) or "{}") if b else {}
        return b, info
    except Exception:
        return None, {}


@st.cache_data(show_spinner=False, ttl=12 * 3600)
def sy_spy_yahoo() -> pd.Series | None:
    """S&P 500 (SPY, prezzi rettificati come l'archivio) da Yahoo, quando l'archivio non lo contiene ancora."""
    df = data.download_one("SPY", period="max")
    return df["Close"] if df is not None and len(df) else None


@st.cache_data(show_spinner=False, ttl=12 * 3600)
def sy_rates_online() -> pd.Series | None:
    """Rendimento dei T-bill USA a 3 mesi (% annuo): Yahoo (^IRX), altrimenti FRED (serie DTB3)."""
    try:
        df = data.download_one(history.RATE_SYMBOL, period="max")
        if df is not None and len(df):
            return df["Close"]
    except Exception:
        pass
    try:
        import io
        import requests
        r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv?id=DTB3", timeout=20)
        r.raise_for_status()
        f = pd.read_csv(io.StringIO(r.text))
        ser = pd.Series(pd.to_numeric(f.iloc[:, 1], errors="coerce").to_numpy(), index=pd.to_datetime(f.iloc[:, 0]))
        return ser.dropna() if ser.notna().any() else None
    except Exception:
        return None


@st.cache_data(show_spinner=False, max_entries=8)
def sy_backtest(dir_s: str, ver: str, rules_j: str, sample_j: str, port_j: str, one: bool, arch_stamp: str) -> dict:
    bench = None
    try:                                     # S&P 500 (SPY) per i confronti: dall'archivio, altrimenti da Yahoo
        spy = arch.load("SPY") if arch is not None else None
        bench = spy["Close"] if spy is not None and len(spy) else sy_spy_yahoo()
    except Exception:
        bench = None
    rates = None
    if json.loads(port_j).get("cash") == "hist":        # tasso USD: dall'archivio, altrimenti da Yahoo o FRED
        try:
            rates = arch.rates() if arch is not None else None
        except Exception:
            rates = None
        if rates is None:
            rates = sy_rates_online()
    return systematic.backtest(Path(dir_s), json.loads(rules_j), json.loads(sample_j), json.loads(port_j), one,
                               bench=bench, rates=rates)


@st.cache_data(show_spinner=False, max_entries=8)
def sy_optimize(dir_s: str, ver: str, rules_j: str, sample_j: str, sls: tuple, tps: tuple, tp_type: str) -> pd.DataFrame:
    return systematic.optimize(Path(dir_s), json.loads(rules_j), json.loads(sample_j), list(sls), list(tps), tp_type)


def load_systems() -> list[dict]:
    try:
        return json.loads(STORE.read_text(SYS_FILE) or "[]")
    except Exception:
        return []


def save_systems(items: list[dict], msg: str) -> None:
    STORE.write_text(SYS_FILE, json.dumps(items, indent=1, default=str), msg)


def sy_job_cfg(mode: str, key: str, setup_: dict) -> dict:
    return {"mode": mode, "key": key, "setup": setup_, "hist_dir": str(HIST_DIR), "archive": stamp_h,
            "repo": GH_REPO if CLOUD else None, "fresh": True}


def sy_start(d: Path, cfg_: dict) -> None:
    systematic.start(d, cfg_, token=GH_TOKEN if CLOUD else None, root=ROOT)


def _pct(x, digits=1, sign=True) -> str:
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return "–"
    return f"{x:+.{digits}%}" if sign else f"{x:.{digits}%}"


def _num(x, fmt="{:.2f}") -> str:
    return fmt.format(x) if x is not None and np.isfinite(x) else "–"


def _cls(x) -> str:
    return "" if x is None or not np.isfinite(x) or x == 0 else ("pos" if x > 0 else "neg")


AX = dict(labelColor="#e2e8f0", titleColor="#e2e8f0", gridColor="#152033", domainColor="#334155")
XDATE = None        # asse delle date nel formato mm/aaaa (creato quando serve: altair si importa solo qui)


def _xdate():
    import altair as alt
    return alt.Axis(format="%m/%Y", labelAngle=0, labelOverlap=True)


def _show(chart, h=260) -> None:
    st.altair_chart(chart.properties(height=h).configure_view(strokeWidth=0).configure(background="transparent")
                    .configure_axis(**AX), width="stretch")


def sy_signal_box(d: Path, key: str, setup_: dict) -> dict:
    """Stato dei segnali storici del setup: ricerca, avanzamento, ripristino dopo un riavvio, salvataggio."""
    s_ = systematic.status(d)
    running = systematic.is_running(d)
    others = [p for p in systematic.running_jobs(SYS_DIR) if p != d]
    stored, info = sy_stored(EMAIL or "", key)
    # dopo un riavvio dell'app la cartella è vuota: si ricostruisce dai segnali salvati (pochi minuti)
    if not s_ and stored and not others and not running:
        d.mkdir(parents=True, exist_ok=True)
        (d / "signals_in.csv.gz").write_bytes(stored)
        sy_start(d, {**sy_job_cfg("rebuild", key, setup_), "archive": info.get("archive", "")})
        (d / "uploaded").write_text(info.get("archive", ""))
        s_, running = systematic.status(d), True

    if running:
        @st.fragment(run_every=3)
        def progress():
            x = systematic.status(d)
            if x.get("status") != "running":
                st.rerun()
            done, total = int(x.get("done", 0)), int(x.get("total", 0)) or 1
            rate_n = done - int(x.get("done0", 0))
            el = time.time() - float(x.get("run_started", time.time()))
            eta = t("sy.eta", m=max(1, round((total - done) * el / rate_n / 60))) if rate_n > 3 and el > 5 else t("sy.eta_start")
            txt = (t("sy.rebuilding", done=f"{done:,}", total=f"{total:,}", pct=f"{done / total:.0%}") if x.get("mode") == "rebuild"
                   else t("sy.running", done=f"{done:,}", total=f"{total:,}", pct=f"{done / total:.0%}", n=f"{int(x.get('n_signals', 0)):,}"))
            st.html(ui.loading_box(txt, eta))
        progress()
        if st.button(t("sy.stop"), key="sy_stop"):
            systematic.stop(d)
            st.rerun()
        return s_

    status_ = s_.get("status")
    if status_ == "done":
        if not (d / "uploaded").exists():              # salvati nello storage: dopo un riavvio si ricostruiscono
            try:
                STORE.write_bytes(SIG_FILE.format(key=key), systematic.signals_bytes(d), f"Systematic: segnali {setup_.get('name', '')}")
                STORE.write_text(SIG_INFO.format(key=key), json.dumps({"archive": s_.get("archive", ""), "setup": setup_.get("name", ""),
                                                                        "n": s_.get("n_signals", 0), "at": s_.get("finished")}),
                                 "Systematic: segnali")
                (d / "uploaded").write_text(s_.get("archive", ""))
                sy_stored.clear()
            except Exception as e:
                st.caption(t("run.err", e=e))
        meta_ = systematic.load_meta(d)
        n_s = int((~meta_["ctrl"].astype(bool)).sum())
        c1, c2 = st.columns([5, 1], vertical_alignment="center")
        when = s_.get("finished") or s_.get("updated")
        c1.caption("✅ " + t("sy.ready", n=f"{n_s:,}", s=f"{meta_.loc[~meta_['ctrl'].astype(bool), 'symbol'].nunique():,}",
                                d=fmt_ts(pd.Timestamp(float(when), unit="s").isoformat() + "Z") if when else "–"))
        arch_at = s_.get("archive") or info.get("archive")
        if arch_at and stamp_h and arch_at != stamp_h:
            c1.caption(t("sy.stale"))
        if c2.button(t("sy.rescan"), key="sy_rescan", width="stretch", disabled=bool(others)):
            sy_start(d, sy_job_cfg("scan", key, setup_))
            (d / "uploaded").unlink(missing_ok=True)
            st.rerun()
        return s_

    if others:
        oth = systematic.read_state(others[0])
        st.info(t("sy.other_job", name=oth.get("setup_name") or "…"))
        if st.button(t("sy.stop_other"), key="sy_stop_other"):
            systematic.stop(others[0])
            st.rerun()
    if status_ in ("stopped", "error", "too_many") and int(s_.get("n_signals", 0)):
        if status_ == "too_many":
            st.warning(t("sy.too_many", n=f"{systematic.MAX_SIGNALS:,}"))
        else:
            if status_ == "error":
                st.error(t("sy.error", e=s_.get("error", "")))
            st.info(t("sy.partial", done=f"{int(s_.get('done', 0)):,}", total=f"{int(s_.get('total', 0)):,}",
                      n=f"{int(s_.get('n_signals', 0)):,}"))
        b1, b2, _ = st.columns([2, 2, 4])
        if status_ != "too_many" and b1.button(t("sy.resume"), type="primary", key="sy_resume", width="stretch",
                                                disabled=bool(others)):
            sy_start(d, {**sy_job_cfg(s_.get("mode", "scan"), key, setup_), "fresh": False})
            st.rerun()
        if b2.button(t("sy.rescan"), key="sy_rescan2", width="stretch", disabled=bool(others)):
            sy_start(d, sy_job_cfg("scan", key, setup_))
            st.rerun()
        return s_
    if status_ == "error":
        st.error(t("sy.error", e=s_.get("error", "")))
    st.caption(t("sy.scan_hint"))
    if st.button(t("sy.scan_btn"), type="primary", key="sy_scan", disabled=bool(others)):
        sy_start(d, sy_job_cfg("scan", key, setup_))
        st.rerun()
    return s_


def sy_rules_form() -> None:
    ss = st.session_state
    st.html(ui.section(t("sy.s2")))
    c1, c2, c3 = st.columns([1.2, 2.2, 1.2])
    c1.segmented_control(t("sy.direction"), ["long", "short"], format_func=lambda x: t(f"sy.{x}"), key="sy_dir",
                         help=t("sy.h_dir"))
    c2.selectbox(t("sy.entry"), ["open", "close", "stop"], format_func=lambda x: t(f"sy.e_{x}"), key="sy_entry",
                 help=t("sy.h_entry"))
    if ss["sy_entry"] == "stop":
        c3.number_input(t("sy.entry_valid"), 1, 20, step=1, key="sy_entry_valid", help=t("sy.h_entry_valid"))

    def pair(col, kind, opts, label, vlabel):
        a, b = col.columns([1.7, 1])
        typ = a.selectbox(label, opts, format_func=lambda x: t("sy.none") if x == "none" else t(f"sy.{kind}_{x}"),
                          key=f"sy_{kind if kind != 'tr' else 'trail'}_type",
                          help=t({"sl": "sy.h_sl", "tp": "sy.h_tp", "tr": "sy.h_trail"}[kind]))
        if typ != "none":
            name = kind if kind != "tr" else "trail"
            step = 1.0 if (name == "sl" and typ == "low") else 0.5
            b.number_input(vlabel(typ), min_value=0.1 if step != 1.0 else 1.0,
                           max_value=float(systematic.PRE + 1) if step == 1.0 else 500.0, step=step,
                           key=f"sy_{name}_{typ}", help=t(f"sy.h_v_{typ}"))

    vl = lambda typ: {"pct": t("sy.v_pct"), "atr": t("sy.v_atr"), "low": t("sy.v_low"), "r": t("sy.v_r")}[typ]
    c1, c2, c3 = st.columns(3)
    pair(c1, "sl", ["none", "pct", "atr", "low"], t("sy.sl"), vl)
    pair(c2, "tp", ["none", "pct", "r", "atr"], t("sy.tp"), vl)
    pair(c3, "tr", ["none", "pct", "atr"], t("sy.trail"), vl)
    c1, c2, c3 = st.columns(3)
    a, b = c1.columns([1.7, 1])
    a.selectbox(t("sy.time"), ["none", "d", "w"], format_func=lambda x: t(f"sy.t_{x}"), key="sy_time_unit",
                help=t("sy.h_time"))
    if ss["sy_time_unit"] != "none":
        b.number_input(t("sy.v_time"), 1, 250 if ss["sy_time_unit"] == "d" else 52, step=1, key=f"sy_time_{ss['sy_time_unit']}",
                       help=t("sy.h_v_time"))
    c2.number_input(t("sy.cost"), 0.0, 5.0, step=0.05, format="%.2f", key="sy_cost", help=t("sy.cost_help"))
    c3.checkbox(t("sy.one"), key="sy_one", help=t("sy.one_help"))
    c1, _, _ = st.columns(3)
    a, b = c1.columns([1.7, 1])
    a.selectbox(t("sy.ml"), ["none", "cap", "skip"], format_func=lambda x: t(f"sy.ml_{x}"), key="sy_ml_mode", help=t("sy.h_ml"))
    if ss["sy_ml_mode"] != "none":
        b.number_input(t("sy.v_pct"), 1.0, 90.0, step=1.0, key="sy_ml", help=t("sy.h_v_ml"))
    if ss["sy_tp_type"] == "r" and ss["sy_sl_type"] == "none":
        st.caption("⚠️ " + t("sy.tp_r") + ": " + t("sy.sl") + " = " + t("sy.none"))
    st.caption(t("sy.horizon_note"))


def sy_sample_form() -> dict:
    ss = st.session_state
    st.html(ui.section(t("sy.s3")))
    c1, c2, c3, c4, c5 = st.columns([1.2, 1.2, 2, 1.2, 1.2], vertical_alignment="bottom")
    lo, hi = pd.Timestamp("1999-01-01").date(), pd.Timestamp.today().date()
    c1.date_input(t("sy.from"), min_value=lo, max_value=hi, key="sy_from", format="YYYY-MM-DD", help=t("sy.h_from"))
    c2.date_input(t("sy.to"), min_value=lo, max_value=hi, key="sy_to", format="YYYY-MM-DD", help=t("sy.h_from"))
    c3.segmented_control(t("sy.mode"), ["all", "random"], format_func=lambda x: t(f"sy.m_{x}"), key="sy_mode",
                         help=t("sy.h_mode"))
    if ss["sy_mode"] == "random":
        c4.number_input(t("sy.n"), 10, 20_000, step=10, key="sy_n", help=t("sy.h_mode"))
        if c5.button("🎲 " + t("sy.redraw"), key="sy_redraw", width="stretch"):
            ss["sy_seed"] = int(ss.get("sy_seed", 0)) + 1
    return {"from": sy_day(ss["sy_from"]), "to": sy_day(ss["sy_to"]), "mode": ss["sy_mode"] or "all",
            "n": int(ss["sy_n"]), "seed": int(ss.get("sy_seed", 0))}


def sy_port_form() -> dict:
    ss = st.session_state
    st.html(ui.section(t("sy.s4")))
    c1, c2, c3 = st.columns(3)
    c1.number_input(t("sy.capital"), 1_000, 100_000_000, step=1_000, key="sy_capital", help=t("sy.h_capital"))
    c2.number_input(t("sy.maxpos"), 1, 100, step=1, key="sy_maxpos", help=t("sy.h_maxpos"))
    c3.number_input(t("sy.size"), 1.0, 100.0, step=1.0, key="sy_size", help=t("sy.h_size"))
    c1, c2, _ = st.columns(3)
    a, b = c1.columns([1.7, 1])
    a.selectbox(t("sy.cash"), ["none", "hist", "fixed"], format_func=lambda x: t(f"sy.cash_{x}"), key="sy_cash",
                help=t("sy.h_cash"))
    if ss["sy_cash"] == "fixed":
        b.number_input(t("sy.cash_rate"), 0.0, 20.0, step=0.25, key="sy_cash_rate", help=t("sy.h_cash_rate"))
    st.caption(t("sy.port_help"))
    lev = ss["sy_size"] / 100 * ss["sy_maxpos"]
    if lev > 1.0001:
        st.caption("⚠️ " + t("sy.leverage", x=lev))
    return {"capital": float(ss["sy_capital"]), "max_pos": int(ss["sy_maxpos"]), "size": float(ss["sy_size"]) / 100,
            "cash": ss["sy_cash"], "cash_rate": float(ss["sy_cash_rate"]) / 100}


def sy_kpis(b: dict) -> None:
    s_, p_ = b["stats"], b["port"]
    h = lambda k: t(f"sy.h_k_{k}")
    kp_html([(t("sy.k_trades"), f"{s_['n']:,}", "", h("trades")), (t("sy.k_win"), _pct(s_["win"], 1, False), "", h("win")),
             (t("sy.k_mean"), _pct(s_["mean"], 2), _cls(s_["mean"]), h("mean")),
             (t("sy.k_median"), _pct(s_["median"], 2), _cls(s_["median"]), h("median")),
             (t("sy.k_pf"), _num(s_["pf"]), _cls(s_["pf"] - 1 if np.isfinite(s_["pf"]) else 1), h("pf")),
             (t("sy.k_r"), _num(s_["mean_r"], "{:+.2f}"), _cls(s_["mean_r"]), h("r"))])
    kp_html([(t("sy.k_avg_win"), _pct(s_["avg_win"]), "pos", h("avg_win")), (t("sy.k_avg_loss"), _pct(s_["avg_loss"]), "neg", h("avg_loss")),
             (t("sy.k_payoff"), _num(s_["payoff"]), "", h("payoff")), (t("sy.k_days"), _num(s_["bars"], "{:.0f}"), "", h("days")),
             (t("sy.k_best"), _pct(s_["best"]), "pos", h("best")), (t("sy.k_worst"), _pct(s_["worst"]), "neg", h("worst"))])
    kp_html([(t("sy.k_final"), f"${p_['final']:,.0f}", _cls(p_["ret"]), h("final")), (t("sy.k_cagr"), _pct(p_["cagr"]), _cls(p_["cagr"]), h("cagr")),
             (t("sy.k_dd"), _pct(p_["dd"]), "neg" if p_["dd"] < 0 else "", h("dd")),
             (t("sy.k_work"), _pct(p_["exposure"], 0, False), "", t("sy.work_help")),
             (t("sy.k_taken"), f"{p_['taken']:,}", "", h("taken")), (t("sy.k_streak"), f"{s_['streak']}", "", h("streak"))])
    c = b["ctrl_stats"]
    if c.get("n", 0) >= 20:
        st.markdown(t("sy.edge", m=_pct(c["mean"], 2), w=_pct(c["win"], 1, False), e=_pct(s_["mean"] - c["mean"], 2),
                      ew=f"{(s_['win'] - c['win']) * 100:+.1f} pp"))
    if s_["n"] > 1:
        st.caption(t("sy.signif", lo=_pct(s_["ci_lo"], 2), hi=_pct(s_["ci_hi"], 2), t=_num(s_["tstat"]),
                     verdict=t("sy.sig_yes") if abs(s_["tstat"]) >= 2 else t("sy.sig_no")))
    if s_["n"] < 30:
        st.caption("⚠️ " + t("sy.few"))


def sy_charts(b: dict, d: Path, ver: str, rules: dict, sample: dict, setup_name: str) -> None:
    import altair as alt
    XDATE = _xdate()
    tr = b["trades"]
    closed = tr[tr["reason"].isin(systematic.CLOSED)]
    s_ = b["stats"]
    tabs = st.tabs([t("sy.t_dist"), t("sy.t_equity"), t("sy.t_drift"), t("sy.t_years"), t("sy.t_exits"), t("sy.t_opt"), t("sy.t_trades")])
    with tabs[0]:
        r = closed["ret"].to_numpy()
        lo, hi = np.percentile(r, 1), np.percentile(r, 99)
        df = pd.DataFrame({"ret": np.clip(r, lo, hi) * 100, "win": np.where(r > 0, "win", "loss")})
        hist = alt.Chart(df).mark_bar(opacity=.9).encode(
            x=alt.X("ret:Q", bin=alt.Bin(maxbins=60), title=t("sy.ax_ret")),
            y=alt.Y("count():Q", title=t("sy.ax_n"), stack=True),
            color=alt.Color("win:N", scale=alt.Scale(domain=["win", "loss"], range=["#22c55e", "#ef4444"]), legend=None))
        lines = pd.DataFrame({"x": [s_["mean"] * 100, s_["median"] * 100], "lab": [t("sy.mean_lbl"), t("sy.median_lbl")],
                              "c": ["#2dd4bf", "#e2e8f0"]})
        rl = alt.Chart(lines).mark_rule(strokeWidth=2, strokeDash=[5, 3]).encode(x="x:Q", color=alt.Color("c:N", scale=None))
        tx = alt.Chart(lines).mark_text(align="left", dx=4, dy=-6, fontSize=11, fontWeight="bold").encode(
            x="x:Q", y=alt.value(8), text=alt.Text("lab:N"), color=alt.Color("c:N", scale=None))
        _show(hist + rl + tx, 280)
        st.caption(t("sy.pctiles", p5=_pct(s_["p5"]), p25=_pct(s_["p25"]), p50=_pct(s_["median"]), p75=_pct(s_["p75"]),
                     p95=_pct(s_["p95"])))
    with tabs[1]:
        p_, mc = b["port"], b.get("mc") or {}
        cv = p_["curve"]
        if len(cv) > 1:
            band = mc.get("band")
            vals = [cv["equity"]] + ([band["p5"], band["p95"]] if band is not None and len(band) else [])
            if p_.get("cash_curve") is not None and len(p_["cash_curve"]):
                vals.append(p_["cash_curve"]["equity"])
            lo_, hi_ = float(min(v.min() for v in vals)), float(max(v.max() for v in vals))
            log_ = hi_ / max(lo_, 1) > 4                     # scala logaritmica solo se il capitale si moltiplica
            sc = (alt.Scale(type="log", domain=[lo_ * 0.95, hi_ * 1.05], nice=False) if log_
                  else alt.Scale(domain=[lo_ - (hi_ - lo_) * 0.08, hi_ + (hi_ - lo_) * 0.08], zero=False, nice=False))
            yax = alt.Y("equity:Q", title=t("sy.ax_equity"), scale=sc, axis=alt.Axis(format="$,.0f"))
            layers = []
            if band is not None and len(band):
                b90 = alt.Chart(band).mark_area(color="#14b8a6", opacity=.12).encode(
                    x=alt.X("date:T", title=None, axis=XDATE), y=alt.Y("p5:Q", title=t("sy.ax_equity"), scale=sc, axis=alt.Axis(format="$,.0f")),
                    y2="p95:Q")
                b50 = alt.Chart(band).mark_area(color="#14b8a6", opacity=.22).encode(x="date:T", y=alt.Y("p25:Q", scale=sc), y2="p75:Q")
                layers += [b90, b50]
            ccv = p_.get("cash_curve")
            if ccv is not None and len(ccv):
                layers.append(alt.Chart(ccv).mark_line(color="#94a3b8", strokeWidth=1.5, strokeDash=[6, 4]).encode(
                    x=alt.X("date:T", title=None, axis=XDATE), y=alt.Y("equity:Q", scale=sc),
                    tooltip=[alt.Tooltip("date:T"), alt.Tooltip("equity:Q", format="$,.0f", title=t("sy.lg_cash"))]))
            layers.append(alt.Chart(cv).mark_line(color="#2dd4bf", strokeWidth=2).encode(
                x=alt.X("date:T", title=None, axis=XDATE), y=yax,
                tooltip=[alt.Tooltip("date:T"), alt.Tooltip("equity:Q", format="$,.0f")]))
            _show(alt.layer(*layers), 280)
            lg = [("line", "#2dd4bf", t("sy.lg_port"))]
            if band is not None and len(band):
                lg += [("band", "#14b8a6", t("sy.lg_mc90")), ("band2", "#14b8a6", t("sy.lg_mc50"))]
            if p_.get("cash_curve") is not None:
                lg.append(("dash", "#94a3b8", t("sy.lg_cash")))
            st.html(ui.legend(lg))
            dd = alt.Chart(cv).mark_area(color="#ef4444", opacity=.45).encode(
                x=alt.X("date:T", title=None, axis=XDATE), y=alt.Y("dd:Q", title=t("sy.ax_dd"), axis=alt.Axis(format="%")))
            _show(dd, 100)
            tl = p_["timeline"].assign(invested=lambda d_: d_["invested"].clip(lower=0))
            if len(tl):
                work = alt.Chart(tl).mark_area(color="#38bdf8", opacity=.45, interpolate="step-after").encode(
                    x=alt.X("date:T", title=None, axis=XDATE), y=alt.Y("invested:Q", title=t("sy.ax_work"), axis=alt.Axis(format="%")),
                    tooltip=[alt.Tooltip("date:T"), alt.Tooltip("invested:Q", format=".0%", title=t("sy.ax_work")),
                             alt.Tooltip("open:Q", title=t("sy.maxpos"))])
                _show(work, 110)
            st.caption(t("sy.equity_cap", c=f"${float(st.session_state['sy_capital']):,.0f}", f=f"${p_['final']:,.0f}",
                         r=_pct(p_["ret"], 0), y=f"{p_['years']:.1f}", g=_pct(p_["cagr"]), d=_pct(p_["dd"]),
                         w=_pct(p_["exposure"], 0, False), k=f"{p_['taken']:,}", s=f"{p_['skipped']:,}"))
            if p_.get("cash_on"):
                st.caption(t("sy.cash_cap", i=f"${p_['interest']:,.0f}", c=f"${p_['cash_only']:,.0f}", g=_pct(p_["cash_only_cagr"])))
            elif b.get("cash_missing"):
                st.caption("⚠️ " + t("sy.cash_na"))
            runs = mc.get("runs")
            if runs is not None and len(runs):
                st.html(ui.section(t("sy.mc_title", n=mc["n"])))
                q = lambda c, x: float(np.percentile(runs[c], x))
                kp_html([(t("sy.mc_final"), f"${q('final', 50):,.0f}", _cls(q("final", 50) - float(st.session_state["sy_capital"])),
                          t("sy.h_mc_final")),
                         (t("sy.mc_cagr"), _pct(q("cagr", 50)), _cls(q("cagr", 50)), t("sy.h_mc_cagr")),
                         (t("sy.mc_cagr_rng"), f"{q('cagr', 5):+.1%} / {q('cagr', 95):+.1%}", "", t("sy.h_mc_rng")),
                         (t("sy.mc_dd"), _pct(q("dd", 50)), "neg", t("sy.h_mc_dd")),
                         (t("sy.mc_dd_worst"), _pct(q("dd", 5)), "neg", t("sy.h_mc_dd_worst")),
                         (t("sy.mc_work"), _pct(q("exposure", 50), 0, False), "", t("sy.h_mc_work"))])
                same = q("final", 95) - q("final", 5) < 0.005 * float(st.session_state["sy_capital"])
                st.caption(t("sy.mc_same", n=mc["n"]) if same else t("sy.mc_cap", n=mc["n"], t=_pct(mc["ties"], 0, False)))
    with tabs[2]:
        dr, cdr = b["drift"], b["ctrl_drift"]
        if dr is not None:
            band = alt.Chart(dr).mark_area(color="#14b8a6", opacity=.15).encode(
                x=alt.X("bar:Q", title=t("sy.ax_bars")), y=alt.Y("p25:Q", title=t("sy.ax_move"), axis=alt.Axis(format="%")), y2="p75:Q")
            mean = alt.Chart(dr).mark_line(color="#2dd4bf", strokeWidth=2.5).encode(x="bar:Q", y="mean:Q")
            med = alt.Chart(dr).mark_line(color="#e2e8f0", strokeDash=[5, 3]).encode(x="bar:Q", y="median:Q")
            layers = band + mean + med
            if cdr is not None:
                layers += alt.Chart(cdr).mark_line(color="#94a3b8", strokeWidth=1.5).encode(x="bar:Q", y="mean:Q")
            aft = b.get("after") or {}
            bdr = aft.get("bench_drift")
            if bdr is not None:
                layers += alt.Chart(bdr).mark_line(color="#f59e0b", strokeWidth=1.5, strokeDash=[2, 3]).encode(x="bar:Q", y="mean:Q")
            zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color="#e2e8f0", opacity=.4).encode(y="y:Q")
            _show(layers + zero, 300)
            lg = [("line", "#2dd4bf", t("sy.lg_mean")), ("dash", "#e2e8f0", t("sy.lg_median")),
                  ("band", "#14b8a6", t("sy.lg_band")), ("line", "#94a3b8", t("sy.lg_ctrl"))]
            if bdr is not None:
                lg.append(("dot", "#f59e0b", t("sy.lg_spy")))
            st.html(ui.legend(lg))
            st.caption(t("sy.drift_cap"))
            sy_after_table(aft)
    with tabs[3]:
        yr = b["years"]
        if len(yr):
            yr = yr.assign(mean_pct=yr["mean"] * 100, sign=np.where(yr["mean"] >= 0, "p", "n"),
                           lab_y=np.maximum(yr["mean"] * 100, 0))
            bars = alt.Chart(yr).mark_bar().encode(
                x=alt.X("year:O", title=t("sy.ax_year")), y=alt.Y("mean_pct:Q", title=t("sy.ax_avg") + " (%)"),
                color=alt.Color("sign:N", scale=alt.Scale(domain=["p", "n"], range=["#22c55e", "#ef4444"]), legend=None),
                tooltip=[alt.Tooltip("year:O"), alt.Tooltip("n:Q", title=t("sy.k_trades")),
                         alt.Tooltip("mean:Q", format="+.2%", title=t("sy.k_mean")), alt.Tooltip("win:Q", format=".0%", title=t("sy.k_win"))])
            txt = alt.Chart(yr).mark_text(dy=-6, fontSize=10, color="#94a3b8").encode(x="year:O", y=alt.Y("lab_y:Q"), text="n:Q")
            _show(bars + txt, 260)
            st.dataframe(yr[["year", "n", "mean", "win", "sum"]].rename(columns={
                "year": t("sy.ax_year"), "n": t("sy.k_trades"), "mean": t("sy.k_mean"), "win": t("sy.k_win"), "sum": "Σ"}),
                hide_index=True, width="stretch", column_config={
                    t("sy.k_mean"): st.column_config.NumberColumn(format="percent"),
                    t("sy.k_win"): st.column_config.NumberColumn(format="percent"),
                    "Σ": st.column_config.NumberColumn(format="percent")})
    with tabs[4]:
        c1, c2 = st.columns([1, 2])
        rs_ = pd.DataFrame([{"r": t(f"sy.r_{k}"), "v": v} for k, v in s_["reasons"].items()])
        if len(rs_):
            with c1:
                st.caption(t("sy.reasons"))
                _show(alt.Chart(rs_).mark_bar(color="#14b8a6").encode(
                    y=alt.Y("r:N", title=None, sort="-x"), x=alt.X("v:Q", title=None, axis=alt.Axis(format="%")),
                    tooltip=[alt.Tooltip("v:Q", format=".1%")]), 200)
        smp = closed.sample(n=min(2500, len(closed)), random_state=1)
        sc = pd.DataFrame({"mae": smp["mae"] * 100, "ret": smp["ret"] * 100, "win": np.where(smp["ret"] > 0, "win", "loss")})
        with c2:
            _show(alt.Chart(sc).mark_circle(size=14, opacity=.5).encode(
                x=alt.X("mae:Q", title=t("sy.ax_mae")), y=alt.Y("ret:Q", title=t("sy.ax_ret")),
                color=alt.Color("win:N", scale=alt.Scale(domain=["win", "loss"], range=["#22c55e", "#ef4444"]), legend=None)), 260)
        wins, losses = closed[closed["ret"] > 0], closed[closed["ret"] <= 0]
        if len(wins) >= 10:
            st.markdown(t("sy.mae_win", x=_pct(-np.percentile(wins["mae"], 10), 1, False)))
        if len(losses) >= 10:
            st.markdown(t("sy.mfe_loss", x=_pct(float(np.median(losses["mfe"])), 1, False)))
    with tabs[5]:
        st.caption(t("sy.opt_cap"))
        c1, c2, c3 = st.columns([1, 1, 1], vertical_alignment="bottom")
        tp_mode = c1.segmented_control(t("sy.opt_tp"), ["pct", "r"], format_func=lambda x: "%" if x == "pct" else "R",
                                       key="sy_opt_tp", default="pct") or "pct"
        metric = c2.segmented_control(t("sy.opt_metric"), ["mean", "pf", "win"], key="sy_opt_metric", default="mean",
                                      help=t("sy.h_opt_metric"),
                                      format_func=lambda x: {"mean": t("sy.k_mean"), "pf": t("sy.k_pf"), "win": t("sy.k_win")}[x]) or "mean"
        sls = (0.0, 0.03, 0.05, 0.08, 0.10, 0.15, 0.20)
        tps = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.50) if tp_mode == "pct" else (0.0, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0)
        okey = json.dumps([ver, rules, sample, tp_mode], sort_keys=True, default=str)
        if c3.button(t("sy.opt_run"), key="sy_opt_btn", type="primary", width="stretch"):
            st.session_state["sy_opt_key"] = okey
        if st.session_state.get("sy_opt_key") == okey:
            with st.spinner(""):
                g = sy_optimize(str(d), ver, json.dumps(rules, sort_keys=True), json.dumps(sample, sort_keys=True), sls, tps, tp_mode)
            fmt_tp = (lambda v: t("sy.opt_none") if v == 0 else (f"{v:.0%}" if tp_mode == "pct" else f"{v:g}R"))
            g = g.assign(sl_l=[t("sy.opt_none") if v == 0 else f"{v:.0%}" for v in g["sl"]], tp_l=[fmt_tp(v) for v in g["tp"]])
            g["val"] = g[metric].replace([np.inf], np.nan)
            g["lab"] = [("–" if not np.isfinite(v) else (f"{v:+.1%}" if metric == "mean" else f"{v:.0%}" if metric == "win" else f"{v:.2f}"))
                        for v in g["val"]]
            mid = 0.0 if metric == "mean" else (1.0 if metric == "pf" else 0.5)
            heat = alt.Chart(g).mark_rect().encode(
                x=alt.X("tp_l:N", title=t("sy.opt_tp_ax"), sort=[fmt_tp(v) for v in tps]),
                y=alt.Y("sl_l:N", title=t("sy.opt_sl_ax"), sort=[t("sy.opt_none") if v == 0 else f"{v:.0%}" for v in sls]),
                color=alt.Color("val:Q", scale=alt.Scale(scheme="redyellowgreen", domainMid=mid), legend=None),
                tooltip=[alt.Tooltip("n:Q", title=t("sy.k_trades")), alt.Tooltip("mean:Q", format="+.2%", title=t("sy.k_mean")),
                         alt.Tooltip("win:Q", format=".1%", title=t("sy.k_win")), alt.Tooltip("pf:Q", format=".2f", title=t("sy.k_pf"))])
            txt = alt.Chart(g).mark_text(fontSize=11, color="#0b1120", fontWeight="bold").encode(
                x=alt.X("tp_l:N", sort=[fmt_tp(v) for v in tps]),
                y=alt.Y("sl_l:N", sort=[t("sy.opt_none") if v == 0 else f"{v:.0%}" for v in sls]), text="lab:N")
            _show(heat + txt, 330)
    with tabs[6]:
        sy_trades(tr, setup_name)


def sy_after_table(aft: dict) -> None:
    """Confronto a 20/60/120 sedute: segnali, ingressi a caso, S&P 500 negli stessi giorni; movimenti estremi."""
    rows = [("sig", t("sy.a_sig")), ("ctrl", t("sy.a_ctrl")), ("bench_sig", t("sy.a_bench_sig")), ("bench_ctrl", t("sy.a_bench_ctrl"))]
    data_ = []
    for k, label in rows:
        hs = aft.get(k) or {}
        if not hs or not hs.get(120, {}).get("n"):
            continue
        r = {"": label}
        for h in systematic.HORIZONS:
            r[t("sy.a_mean_h", h=h)] = hs.get(h, {}).get("mean")
        r[t("sy.a_median")] = hs[120].get("median")
        r[t("sy.a_trim")] = hs[120].get("trim")
        r[t("sy.a_up")] = hs[120].get("up")
        r["N"] = hs[120].get("n")
        data_.append(r)
    if not data_:
        return
    df = pd.DataFrame(data_)
    helps = {t("sy.a_median"): t("sy.h_a_median"), t("sy.a_trim"): t("sy.h_a_trim"), t("sy.a_up"): t("sy.h_a_up")}
    pctc = {c: st.column_config.NumberColumn(format="percent", help=helps.get(c, t("sy.h_a_mean")))
            for c in df.columns if c not in ("", "N")}
    pctc["N"] = st.column_config.NumberColumn(help=t("sy.h_a_n"))
    st.dataframe(df, hide_index=True, width="stretch", column_config=pctc)
    if not (aft.get("bench_sig") or {}).get(120, {}).get("n"):
        st.caption(t("sy.a_no_bench"))
    else:
        st.caption(t("sy.a_cap"))
    with st.expander(t("sy.a_ext")):
        st.caption(t("sy.a_ext_cap"))
        c1, c2 = st.columns(2)
        for col, key, title in ((c1, "ext_ctrl", t("sy.a_ctrl")), (c2, "ext_sig", t("sy.a_sig"))):
            e = aft.get(key)
            if e is None or not len(e):
                continue
            col.caption(title)
            col.dataframe(pd.DataFrame({"Ticker": e["symbol"], t("sy.a_date"): [sy_iso(x) for x in e["sig_day"]],
                                        t("sy.a_move"): e["move"]}), hide_index=True, width="stretch",
                          column_config={t("sy.a_move"): st.column_config.NumberColumn(format="percent")})


def sy_trades(tr: pd.DataFrame, setup_name: str) -> None:
    v = tr.sort_values("entry_day", ascending=False).head(5000)
    df = pd.DataFrame({
        "Ticker": v["symbol"], t("sy.c_signal"): [sy_iso(x) for x in v["sig_day"]],
        t("sy.c_entry_date"): [sy_iso(x) for x in v["entry_day"]], t("sy.c_entry"): v["entry_px"],
        t("sy.c_exit_date"): [sy_iso(x) for x in v["exit_day"]], t("sy.c_exit"): v["exit_px"],
        t("sy.c_reason"): [t(f"sy.r_{systematic.REASONS[int(x)]}") for x in v["reason"]],
        t("sy.c_ret"): v["ret"] * 100, "R": v["r"], t("sy.c_days"): v["bars"],
        "MFE %": v["mfe"] * 100, "MAE %": v["mae"] * 100})
    cc = {t("sy.c_entry"): st.column_config.NumberColumn(format="%.2f"), t("sy.c_exit"): st.column_config.NumberColumn(format="%.2f"),
          t("sy.c_ret"): st.column_config.NumberColumn(format="%+.2f"),
          "R": st.column_config.NumberColumn(format="%+.2f", help=t("sy.h_c_r")),
          "MFE %": st.column_config.NumberColumn(format="%.1f", help=t("sy.h_c_mfe")),
          "MAE %": st.column_config.NumberColumn(format="%.1f", help=t("sy.h_c_mae")),
          t("sy.c_reason"): st.column_config.TextColumn(help=t("sy.h_c_reason")),
          t("sy.c_days"): st.column_config.NumberColumn(help=t("sy.h_c_days"))}
    i = pick_row(df, "sy_tbl_trades", cc)
    c1, c2 = st.columns([4, 1], vertical_alignment="center")
    c1.caption(t("sy.trades_hint"))
    c2.download_button(t("sy.csv"), df.to_csv(index=False).encode(), file_name="trades.csv", mime="text/csv",
                       key="sy_csv", width="stretch")
    if i is None:
        return
    row = v.iloc[i]
    sym = row["symbol"]
    daily = arch.load(sym) if arch is not None else None
    if daily is None or daily.empty:
        st.warning(t("sy.no_chart"))
        return
    days_ = daily.index.values.astype("datetime64[D]").astype(np.int64)
    end = min(len(daily), int(np.searchsorted(days_, int(row["exit_day"]))) + 60)
    i_sig = int(np.searchsorted(days_, int(row["sig_day"])))
    i_in = int(np.searchsorted(days_, int(row["entry_day"])))
    win = daily.iloc[:end]                  # tutta la storia: l'RSI del grafico è lo stesso usato dal setup
    setup_ = setups_by_name.get(setup_name)
    ov = None
    try:                                    # il setup ricalcolato al giorno del segnale: divergenza, base o canale
        ov = compute_overlay(daily.iloc[:i_sig + 1], setup_) if setup_ else None
    except Exception:
        ov = None
    view = daily.index[max(0, i_in - 120)]
    if ov is not None:
        first = getattr(ov, "t1", None) or getattr(ov, "start", None)
        if first is not None:
            view = min(view, pd.Timestamp(first) - pd.Timedelta(days=60))
    ms = lambda dd: int(pd.Timestamp(int(dd), unit="D").value // 1_000_000)
    long_ = (st.session_state["sy_dir"] or "long") == "long"
    drw = chart_widget.auto_overlays(win, ov) if ov is not None else []
    for val, color in ((row["stop0_px"], "#ef4444"), (row["tp0_px"], "#22c55e"), (row["entry_px"], "#e2e8f0")):
        if val is not None and np.isfinite(val):
            drw.append({"name": "segment", "points": [{"timestamp": ms(row["entry_day"]), "value": float(val)},
                                                      {"timestamp": ms(max(row["exit_day"], row["entry_day"] + 1)), "value": float(val)}],
                        "extendData": None, "styles": {"line": {"color": color, "size": 1.4, "style": "dashed", "dashedValue": [6, 4]}}})
    for dd, val, text, color in ((row["entry_day"], row["entry_px"], ("Long " if long_ else "Short ") + f"{row['entry_px']:.2f}",
                                  "#22c55e" if long_ else "#ef4444"),
                                 (row["exit_day"], row["exit_px"], f"{t('sy.r_' + systematic.REASONS[int(row['reason'])])} {row['ret']:+.1%}",
                                  "#4ade80" if row["ret"] >= 0 else "#f87171")):
        drw.append({"name": "simpleAnnotation", "points": [{"timestamp": ms(dd), "value": float(val)}], "extendData": text,
                    "styles": {"line": {"color": color}, "polygon": {"color": color},
                               "text": {"color": "#0b1120", "backgroundColor": color, "borderColor": color, "size": 11, "weight": 700}}})
    st.html(ui.section(t("sy.trade_title", sym=sym, side=t("sy.long") if long_ else t("sy.short"), a=sy_date(row["entry_day"]),
                         b=sy_date(row["exit_day"]), r=_pct(row["ret"]))))
    if isinstance(ov, ind.Divergence):
        wk = ov.timeframe == "W"
        gap = (pd.Timestamp(ov.t2) - pd.Timestamp(ov.t1)).days // 7 if wk else int(np.searchsorted(days_, sy_day(ov.t2)) - np.searchsorted(days_, sy_day(ov.t1)))
        st.caption(t("sy.div_info", d1=sy_iso(sy_day(ov.t1)), p1=f"{ov.p1:,.2f}", r1=f"{ov.r1:.0f}", d2=sy_iso(sy_day(ov.t2)),
                     p2=f"{ov.p2:,.2f}", chg=_pct(ov.p2 / ov.p1 - 1), r2=f"{ov.r2:.0f}",
                     gap=t("sy.div_weeks", n=gap) if wk else t("sy.div_days", n=gap)))
    note = f"Systematic · {setup_name} · {sym} {sy_date(row['entry_day'])} → {sy_date(row['exit_day'])} · {row['ret']:+.1%}"
    tf_key = "tf_sy_chart"
    if st.session_state.get("sy_chart_setup") != setup_name:        # nuovo setup: si riparte dal suo timeframe
        st.session_state["sy_chart_setup"] = setup_name
        st.session_state[tf_key] = default_tf(setup_)
    ev = chart_widget.drawing_chart(win, sym, timeframe=st.session_state.get(tf_key, default_tf(setup_)), drawings=drw,
                                    note=note, key="sy_chart", prefs=chart_prefs(), status=st.session_state.get("_save_status"),
                                    subtitle=symbol_name(sym), view_from=view)
    if ev and ev.get("action") == "save_drawings":      # qui i disegni sono il trade: vanno in Grafici salvati
        ev = {**ev, "action": "save_gallery"}
    if ev and ev.get("action") in ("save_gallery", "prefs", "watch", "tf"):
        handle_chart_event(ev, setup_name, key="sy_chart", name=symbol_name(sym))


def sy_systems(setups_list: list[dict]) -> None:
    """I sistemi salvati: un clic per caricarli (setup, regole, campione, portafoglio) o eliminarli."""
    items = load_systems()
    if not items:
        return
    with st.expander(t("sy.my_systems", n=len(items)), expanded=False):
        df = pd.DataFrame([{t("sy.c_name"): x["name"], t("sy.c_setup"): x["setup"], t("sy.k_trades"): x.get("kpi", {}).get("n"),
                            t("sy.k_win"): x.get("kpi", {}).get("win"), t("sy.k_mean"): x.get("kpi", {}).get("mean"),
                            t("sy.k_pf"): x.get("kpi", {}).get("pf"), t("sy.k_cagr"): x.get("kpi", {}).get("cagr"),
                            t("sy.k_dd"): x.get("kpi", {}).get("dd"), t("sy.k_work"): x.get("kpi", {}).get("work"),
                            t("sy.c_saved"): str(x.get("created", ""))[:10]} for x in items])
        pct = st.column_config.NumberColumn(format="percent")
        i = pick_row(df, "sy_tbl_systems", {t("sy.k_win"): pct, t("sy.k_mean"): pct, t("sy.k_cagr"): pct, t("sy.k_dd"): pct,
                                            t("sy.k_work"): pct,
                                            t("sy.k_pf"): st.column_config.NumberColumn(format="%.2f")})
        st.caption(t("sy.pick_system"))
        if i is not None:
            x = items[i]
            b1, b2, _ = st.columns([1, 1, 4])
            if b1.button(t("sy.load"), key="sy_load_btn", type="primary", width="stretch"):
                if x["setup"] not in [s_["name"] for s_ in setups_list]:
                    st.warning(t("sy.missing_setup", s=x["setup"]))
                else:
                    st.session_state["sy_pending"] = x
                    st.rerun()
            if b2.button(t("sy.delete"), key="sy_del_btn", width="stretch"):
                save_systems([y for y in items if y.get("id") != x.get("id")], f"Systematic: elimina {x['name']}")
                st.rerun()


def sy_report_button(where, setup: dict, b: dict, rules: dict, sample: dict, port: dict, one: bool, info: dict) -> None:
    """Icona per scaricare il report PDF della simulazione mostrata (creato solo al clic, in un thread a parte).
    Il report è sempre in inglese, qualunque sia la lingua dell'app."""

    def make() -> bytes:
        from scanner import report
        with i18n.forced_lang("en"):
            return report.build_pdf(setup, b, rules, sample, port, one, info)

    slug = "".join(ch if ch.isalnum() else "_" for ch in setup.get("name", "setup")).strip("_")[:50] or "setup"
    where.download_button(t("rp.button"), make, file_name=f"systematic_{slug}_{pd.Timestamp.now():%Y%m%d}.pdf",
                          mime="application/pdf", icon=":material/picture_as_pdf:", help=t("rp.button_help"),
                          on_click="ignore", key="sy_pdf", width="stretch")


def sy_save(setup_name: str, b: dict) -> None:
    ss = st.session_state
    st.html(ui.section(t("sy.save_title")))
    c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
    name = c1.text_input(t("sy.save_name"), key="sy_save_name", placeholder=f"{setup_name} · {ss['sy_dir'] or 'long'}")
    if c2.button(t("sy.save_btn"), key="sy_save_btn", type="primary", width="stretch"):
        name = name.strip() or f"{setup_name} · {ss['sy_dir'] or 'long'}"
        s_, p_ = b["stats"], b["port"]
        item = {"id": f"{int(time.time() * 1000):x}", "name": name, "setup": setup_name, "created": pd.Timestamp.now().isoformat(),
                "ui": {k: ss.get(k) for k in SY_KEYS}, "from": str(ss["sy_from"]), "to": str(ss["sy_to"]), "seed": ss.get("sy_seed", 0),
                "kpi": {"n": s_.get("n"), "win": s_.get("win"), "mean": s_.get("mean"),
                        "pf": s_.get("pf") if np.isfinite(s_.get("pf", np.nan)) else None,
                        "cagr": p_.get("cagr"), "dd": p_.get("dd"), "work": p_.get("exposure")}}
        items = [y for y in load_systems() if y.get("name") != name] + [item]
        save_systems(items, f"Systematic: salva {name}")
        st.toast(t("sy.saved_ok", n=name))


with tab_sys:
    st.html(ui.section(t("sy.section")))
    st.caption(t("sy.cap"))
    if arch is None or not arch.available():
        st.info(t("tr.no_archive"))
    else:
        sy_init()
        pend = st.session_state.pop("sy_pending", None)       # sistema salvato da caricare (prima dei widget)
        if pend:
            for k, v in (pend.get("ui") or {}).items():
                if v is not None:
                    st.session_state[k] = v
            st.session_state["sy_setup"] = pend["setup"]
            st.session_state["sy_from"] = pd.Timestamp(pend["from"]).date()
            st.session_state["sy_to"] = pd.Timestamp(pend["to"]).date()
            st.session_state["sy_seed"] = pend.get("seed", 0)
            st.toast(t("sy.loaded", n=pend["name"]))
        sy_systems(setups_now)
        st.html(ui.section(t("sy.s1")))
        if st.session_state.get("sy_setup") not in names:
            st.session_state["sy_setup"] = OPEN
        sy_name = st.selectbox(t("sy.setup"), names, key="sy_setup", help=t("sy.h_setup"))
        sy_setup = setups_by_name[sy_name]
        st.caption(t(f"sy.freq_{systematic.eval_freq(sy_setup)}") + " " + t("sy.bias"))
        sy_key = systematic.setup_key(sy_setup)
        sy_d = systematic.job_dir(SYS_DIR, sy_key)
        sy_state = sy_signal_box(sy_d, sy_key, sy_setup)
        sy_rules_form()
        sample = sy_sample_form()
        port = sy_port_form()
        have = int(sy_state.get("n_signals", 0)) > 0 and any(sy_d.glob("s[0-9][0-9]_meta.parquet"))
        if have:
            rules = sy_rules()
            ver = f"{sy_state.get('status')}-{len(sy_state.get('shards_done', []))}-{sy_state.get('n_signals')}"
            if sy_state.get("status") == "running":
                ver = f"{ver}-{len(list(sy_d.glob('s[0-9][0-9]_meta.parquet')))}"
            st.html(ui.section(t("sy.results")))
            with st.spinner(""):
                bt = sy_backtest(str(sy_d), ver, json.dumps(rules, sort_keys=True), json.dumps(sample, sort_keys=True),
                                 json.dumps(port, sort_keys=True), bool(st.session_state["sy_one"]), str(stamp_h))
            if bt["stats"].get("n", 0) == 0:
                st.info(t("sy.no_signals"))
            else:
                trd = bt["trades"]
                extra = [t("sy.summary", n=f"{bt['stats']['n']:,}", s=f"{bt['n_symbols']:,}",
                           a=sy_date(trd["entry_day"].min()), b=sy_date(trd["exit_day"].max()))]
                if bt["dropped"]:
                    extra.append(t("sy.summary_extra", d=f"{bt['dropped']:,}"))
                if bt["n_noentry"]:
                    extra.append(t("sy.summary_noentry", n=f"{bt['n_noentry']:,}"))
                if bt.get("n_wide"):
                    extra.append(t("sy.summary_wide", n=f"{bt['n_wide']:,}", x=f"{st.session_state['sy_ml']:g}%"))
                if bt["stats"].get("n_open"):
                    extra.append(t("sy.summary_open", n=bt["stats"]["n_open"]))
                partial = "" if sy_state.get("status") == "done" else t(
                    "sy.partial", done=f"{int(sy_state.get('done', 0)):,}", total=f"{int(sy_state.get('total', 0)):,}",
                    n=f"{int(sy_state.get('n_signals', 0)):,}")
                r1, r2 = st.columns([5, 1], vertical_alignment="center")
                r1.caption(" · ".join(extra))
                sy_report_button(r2, sy_setup, bt, rules, sample, port, bool(st.session_state["sy_one"]),
                                 {"n": sy_state.get("n_signals", 0), "archive": sy_state.get("archive") or str(stamp_h),
                                  "when": sy_state.get("finished"), "partial": partial})
                if partial:
                    st.caption("⚠️ " + partial)
                sy_kpis(bt)
                sy_charts(bt, sy_d, ver, rules, sample, sy_name)
                sy_save(sy_name, bt)


# --------------------------------------------------------------------------- #
# Scheda Utenti (solo amministratore, online)
# --------------------------------------------------------------------------- #
if tab_users is not None:
    with tab_users:
        st.html(ui.section(t("us.section")))
        st.caption(t("us.cap"))
        emails = access_emails(ROOT_STORE)
        u1, u2 = st.columns([4, 1], vertical_alignment="bottom")
        new_email = u1.text_input(t("us.email"), placeholder="name@gmail.com", key="new_email")
        if u2.button(t("us.authorize"), type="primary", width="stretch", key="btn_add_user"):
            e = new_email.strip().lower()
            if "@" not in e:
                st.warning(t("us.invalid"))
            elif e in emails:
                st.toast(t("us.already", e=e))
            else:
                ROOT_STORE.write_text(ACCESS_FILE, json.dumps({"emails": emails + [e]}, indent=1), "Accesso: aggiunge utente")
                st.toast(t("us.added", e=e))
                st.rerun()
        if emails:
            for e in emails:
                c1, c2 = st.columns([4, 1], vertical_alignment="center")
                c1.text(e)
                if c2.button(t("us.remove"), key=f"rm_user_{e}", width="stretch"):
                    ROOT_STORE.write_text(ACCESS_FILE, json.dumps({"emails": [x for x in emails if x != e]}, indent=1),
                                          "Accesso: rimuove utente")
                    st.rerun()
        else:
            st.info(t("us.none"))
        st.caption(t("us.admins") + ", ".join(sorted(ADMINS)))
