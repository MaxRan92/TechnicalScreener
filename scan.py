"""Motore dello scan: applica filtri + condizioni di un setup a un set di prezzi."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from . import indicators as ind
from . import setups as _setups
from .setups import CONDITIONS

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "setups.yaml"


USER_CONFIG = "config/setups.yaml"   # percorso nello storage dell'utente


def load_config(path: Path | str = CONFIG_PATH) -> dict:
    """Configurazione di default (quella del progetto)."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def save_config(cfg: dict, path: Path | str = CONFIG_PATH) -> None:
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False, allow_unicode=True)


def load_user_config(store) -> dict:
    """Setup dell'utente; se non ne ha ancora salvati, quelli di default del progetto."""
    t = store.read_text(USER_CONFIG)
    if t:
        try:
            cfg = yaml.safe_load(t)
            if cfg and cfg.get("setups"):
                return cfg
        except yaml.YAMLError:
            pass
    return load_config()


def save_user_config(store, cfg: dict) -> None:
    store.write_text(USER_CONFIG, yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True), "Aggiorna setup")


def loosest_filters(setups: list[dict]) -> dict:
    """Per lo scarico dei prezzi uso la soglia più permissiva tra i setup: così i dati
    scaricati vanno bene per tutti i setup salvati."""
    out = {}
    for k in ("min_market_cap", "min_price", "min_avg_volume"):
        vals = [s.get("filters", {}).get(k, 0) or 0 for s in setups]
        out[k] = min(vals) if vals else 0
    return out


def evaluate(symbol: str, daily: pd.DataFrame, setup: dict, meta: dict | None = None,
             weekly: pd.DataFrame | None = None) -> dict | None:
    """Ritorna un dict di metriche se il titolo passa il setup, altrimenti None."""
    f = setup.get("filters", {})
    if daily is None or len(daily) < f.get("min_history_days", 300):
        return None
    close = float(daily["Close"].iloc[-1])
    if close < f.get("min_price", 0):
        return None
    vol = ind.avg_volume(daily, f.get("volume_days", 20))
    if vol < f.get("min_avg_volume", 0):
        return None
    dvol = ind.avg_dollar_volume(daily, f.get("volume_days", 20))
    if dvol < f.get("min_avg_dollar_volume", 0):
        return None
    mcap = (meta or {}).get("market_cap")
    if f.get("min_market_cap") and mcap is not None and pd.notna(mcap) and mcap < f["min_market_cap"]:
        return None

    if weekly is None and needs_weekly(setup):   # il Training passa il settimanale già pronto
        weekly = ind.to_weekly(daily)
    row = {
        "symbol": symbol,
        "name": (meta or {}).get("name", ""),
        "sector": (meta or {}).get("sector", ""),
        "close": close,
        "date": str(daily.index[-1].date()),
        "avg_volume": vol,
        "avg_dollar_volume": dvol,
        "market_cap": mcap,
    }
    _setups.CURRENT["symbol"] = symbol
    for c in setup.get("conditions", []):
        fn = CONDITIONS[c["type"]]
        ok, metrics = fn(daily, weekly, c.get("params", {}))
        if c.get("negate"):          # condizione negata: il titolo NON deve rispettarla
            if ok:
                return None
            continue
        if not ok:
            return None
        row.update(metrics)
    return row


WEEKLY_TYPES = {"lateral_base", "weekly_channel"}


def needs_weekly(setup: dict) -> bool:
    """Il settimanale (costoso da ricalcolare a ogni passo della data del segnale) solo se serve."""
    return any(c["type"] in WEEKLY_TYPES or c.get("params", {}).get("timeframe") == "W"
               for c in setup.get("conditions", []))


def needs_rs(setup: dict) -> bool:
    return any(c["type"] == "relative_strength" for c in setup.get("conditions", []))


_RS_CACHE: dict = {}


def prepare_rs(prices: dict[str, pd.DataFrame], last: int = 300) -> pd.DataFrame:
    """Rating di forza relativa (1–99) di ogni titolo per ciascuna delle ultime sedute, rispetto
    a tutti i titoli in `prices` (così funziona anche la ricerca della data del segnale)."""
    key = (id(prices), len(prices), max((str(d.index[-1]) for d in prices.values() if len(d)), default=""))
    if key in _RS_CACHE:
        return _RS_CACHE[key]
    cols = {}
    for sym, df in prices.items():
        if df is not None and len(df) > 260:
            cols[sym] = _setups.rs_scores(df, last)
    if not cols:
        ranks = pd.DataFrame()
    else:
        sc = pd.DataFrame(cols).sort_index().tail(last + 20)
        ranks = (sc.rank(axis=1, pct=True) * 98 + 1).round()
        ranks[sc.isna()] = float("nan")
    _RS_CACHE.clear()
    _RS_CACHE[key] = ranks
    return ranks


SIGNAL_LOOKBACK = 250   # sedute (circa un anno) entro cui cercare l'ingresso nello screener


def signal_date(symbol: str, daily: pd.DataFrame, setup: dict, meta: dict | None = None,
                max_days: int = SIGNAL_LOOKBACK) -> pd.Timestamp:
    """Data del segnale: la prima seduta della serie ininterrotta (fino all'ultima) in cui il titolo
    passa il setup, cioè il giorno in cui sarebbe entrato nello screener eseguendolo ogni sera."""
    n = len(daily)
    first = daily.index[-1]
    with ind.reuse_base_choice():
        for k in range(1, min(max_days, n - 1) + 1):
            try:
                ok = evaluate(symbol, daily.iloc[: n - k], setup, meta) is not None
            except Exception:
                ok = False
            if not ok:
                break
            first = daily.index[n - k - 1]
    return first


def add_signal_dates(res: pd.DataFrame, setup: dict, prices: dict[str, pd.DataFrame],
                     universe: pd.DataFrame | None = None) -> pd.DataFrame:
    """Aggiunge la colonna signal_date (AAAA-MM-GG) e ordina: prima i segnali più recenti."""
    if res.empty:
        return res
    if needs_rs(setup):
        _setups.RS_RANKS = prepare_rs(prices)
    meta_by_sym = universe.set_index("symbol").to_dict("index") if universe is not None and len(universe) else {}
    res = res.copy()
    res["signal_date"] = [
        str(signal_date(sym, prices[sym], setup, meta_by_sym.get(sym)).date()) if sym in prices else None
        for sym in res["symbol"]
    ]
    return sort_results(res, setup)


def sort_results(res: pd.DataFrame, setup: dict) -> pd.DataFrame:
    """Data del segnale dalla più recente; a parità, l'ordinamento del setup (es. basi più lunghe)."""
    keys, asc = [], []
    if "signal_date" in res:
        keys.append("signal_date")
        asc.append(False)
    sort = setup.get("sort_by", "dist_52w_high")
    if sort in res:
        keys.append(sort)
        asc.append(setup.get("sort_ascending", True))
    if keys:
        res = res.sort_values(keys, ascending=asc, na_position="last")
    return res.reset_index(drop=True)


def run_setup(setup: dict, prices: dict[str, pd.DataFrame], universe: pd.DataFrame | None = None,
              signal_dates: bool = True) -> pd.DataFrame:
    meta_by_sym = {}
    if universe is not None and len(universe):
        meta_by_sym = universe.set_index("symbol").to_dict("index")
    if needs_rs(setup):
        _setups.RS_RANKS = prepare_rs(prices)
    rows = []
    for sym, df in prices.items():
        try:
            r = evaluate(sym, df, setup, meta_by_sym.get(sym))
        except Exception as e:  # un titolo con dati sporchi non deve fermare lo scan
            print(f"[warn] {sym}: {e}")
            r = None
        if r:
            rows.append(r)
    res = pd.DataFrame(rows)
    if res.empty:
        return res
    if signal_dates:
        return add_signal_dates(res, setup, prices, universe)
    return sort_results(res, setup)


def public_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rimuove le colonne interne (oggetti) prima di salvare/mostrare."""
    return df[[c for c in df.columns if not c.startswith("_")]]
