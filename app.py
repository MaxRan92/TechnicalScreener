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
                     training, ui, watchlist)
from scanner import indicators as ind
from scanner.i18n import fmt_date, fmt_ts, n_tickers, t
from scanner.scan import (add_signal_dates, load_user_config, loosest_filters, public_columns, run_setup,
                          save_user_config)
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
        st.session_state["root_store"] = GitHubStore(GH_REPO, GH_TOKEN, _secret("github", "data_branch", "userdata"))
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

_tab_keys = ["scanner", "watchlist", "chart", "saved", "training", "leaderboard", "alerts"] + (["users"] if CLOUD and IS_ADMIN else [])
_tab_labels = {k: t(f"tab.{k}") for k in _tab_keys}
_goto = st.session_state.pop("goto_tab", None)       # passaggio a un'altra scheda chiesto dal codice
if _goto in _tab_labels:
    st.session_state["main_tabs"] = _tab_labels[_goto]
_tabs = st.tabs(list(_tab_labels.values()), key="main_tabs", on_change="rerun")
tab_scan, tab_watch, tab_chart, tab_saved, tab_train, tab_board, tab_alerts = _tabs[:7]
tab_users = _tabs[7] if len(_tabs) > 7 else None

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
    st.html('<div class="tr-kpis">' + "".join(
        f'<div><span>{html.escape(a)}</span><b class="{c}">{html.escape(b)}</b></div>' for a, b, c in items) + "</div>")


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
