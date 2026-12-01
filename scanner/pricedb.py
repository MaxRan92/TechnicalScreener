"""Database locale dei prezzi (SQLite, file unico: data_cache/prices.db).

- Prima volta: storico completo (6 anni) per ogni titolo.
- Aggiornamenti: scarica solo le ultime sedute (con qualche giorno di sovrapposizione).
- Split e dividendi: Yahoo rettifica all'indietro tutto lo storico. Se le sedute di
  sovrapposizione non coincidono con quelle già salvate, il titolo viene riscaricato per intero.
"""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data_cache" / "prices.db"
COLS = ["Open", "High", "Low", "Close", "Volume"]
FULL_PERIOD = "6y"
OVERLAP_DAYS = 10          # giorni di calendario riscaricati per il controllo di coerenza
ADJ_TOLERANCE = 0.002      # 0,2%: oltre questa differenza lo storico è stato rettificato
KEEP_YEARS = 7             # le righe più vecchie vengono eliminate


# --------------------------------------------------------------------------- connessione
def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS prices (
            symbol TEXT NOT NULL, date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, volume REAL,
            PRIMARY KEY (symbol, date)
        ) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS symbols (
            symbol TEXT PRIMARY KEY, name TEXT, market_cap REAL, sector TEXT, industry TEXT, country TEXT,
            last_date TEXT, updated_at TEXT
        );
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        """
    )
    return con


def _set_meta(con, key: str, value: str) -> None:
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))


def _get_meta(con, key: str) -> str | None:
    r = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return r[0] if r else None


# --------------------------------------------------------------------------- lettura
def stats() -> dict:
    """Riepilogo del database (per la dashboard)."""
    if not DB_PATH.exists():
        return {"n_symbols": 0, "n_rows": 0, "last_date": None, "updated_at": None, "size_mb": 0.0}
    con = connect()
    try:
        n_sym, last = con.execute("SELECT COUNT(*), MAX(last_date) FROM symbols WHERE last_date IS NOT NULL").fetchone()
        n_rows = int(_get_meta(con, "n_rows") or 0)
        upd = _get_meta(con, "updated_at")
    finally:
        con.close()
    size = sum(p.stat().st_size for p in DB_PATH.parent.glob("prices.db*")) / 1e6
    return {"n_symbols": int(n_sym or 0), "n_rows": n_rows, "last_date": last, "updated_at": upd, "size_mb": size}


def version() -> str:
    """Cambia a ogni aggiornamento: serve alla dashboard per sapere quando ricaricare."""
    s = stats()
    return f"{s['updated_at']}|{s['n_symbols']}"


def last_dates(con) -> dict[str, str]:
    return dict(con.execute("SELECT symbol, last_date FROM symbols WHERE last_date IS NOT NULL").fetchall())


def load_all(stale_days: int = 10) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Tutti i prezzi in memoria: {ticker: DataFrame OHLCV} + anagrafica (market cap, nome…).
    Esclude i titoli non aggiornati da più di `stale_days` rispetto all'ultima seduta del database."""
    if not DB_PATH.exists():
        return {}, pd.DataFrame()
    con = connect()
    try:
        univ = pd.read_sql_query("SELECT * FROM symbols WHERE last_date IS NOT NULL", con)
        if univ.empty:
            return {}, univ
        newest = pd.Timestamp(univ["last_date"].max())
        fresh = univ[pd.to_datetime(univ["last_date"]) >= newest - pd.Timedelta(days=stale_days)]
        since = (newest - pd.DateOffset(years=6)).strftime("%Y-%m-%d")
        df = pd.read_sql_query(
            "SELECT symbol, date, open, high, low, close, volume FROM prices WHERE date >= ? ORDER BY symbol, date",
            con, params=(since,),
        )
    finally:
        con.close()
    keep = set(fresh["symbol"])
    df = df[df["symbol"].isin(keep)]
    df["date"] = pd.to_datetime(df["date"])
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    prices = {s: g.drop(columns="symbol").set_index("date") for s, g in df.groupby("symbol", sort=False)}
    return prices, fresh.reset_index(drop=True)


def load_one(symbol: str) -> pd.DataFrame | None:
    if not DB_PATH.exists():
        return None
    con = connect()
    try:
        df = pd.read_sql_query("SELECT date, open, high, low, close, volume FROM prices WHERE symbol = ? ORDER BY date",
                               con, params=(symbol,))
    finally:
        con.close()
    if df.empty:
        return None
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date").rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close",
                                                "volume": "Volume"})


# --------------------------------------------------------------------------- scrittura
def _rows(symbol: str, df: pd.DataFrame):
    d = df.dropna(subset=["Close"])
    for ts, r in zip(d.index, d[COLS].itertuples(index=False)):
        yield (symbol, ts.strftime("%Y-%m-%d"), *(None if pd.isna(v) else float(v) for v in r))


def write_prices(con, symbol: str, df: pd.DataFrame, replace: bool = False) -> int:
    if replace:
        con.execute("DELETE FROM prices WHERE symbol = ?", (symbol,))
    rows = list(_rows(symbol, df))
    con.executemany("INSERT OR REPLACE INTO prices(symbol, date, open, high, low, close, volume) VALUES (?,?,?,?,?,?,?)",
                    rows)
    return len(rows)


def upsert_universe(con, univ: pd.DataFrame) -> None:
    if univ is None or univ.empty:
        return
    cols = ["symbol", "name", "market_cap", "sector", "industry", "country"]
    u = univ.reindex(columns=cols)
    con.executemany(
        """INSERT INTO symbols(symbol, name, market_cap, sector, industry, country) VALUES (?,?,?,?,?,?)
           ON CONFLICT(symbol) DO UPDATE SET name=excluded.name, market_cap=excluded.market_cap,
           sector=excluded.sector, industry=excluded.industry, country=excluded.country""",
        [tuple(None if (isinstance(v, float) and pd.isna(v)) else v for v in r) for r in u.itertuples(index=False)],
    )


def _refresh_symbol_dates(con, symbols: list[str]) -> None:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for i in range(0, len(symbols), 500):
        part = symbols[i : i + 500]
        q = ",".join("?" * len(part))
        for sym, last in con.execute(f"SELECT symbol, MAX(date) FROM prices WHERE symbol IN ({q}) GROUP BY symbol", part):
            con.execute("""INSERT INTO symbols(symbol, last_date, updated_at) VALUES (?,?,?)
                           ON CONFLICT(symbol) DO UPDATE SET last_date=excluded.last_date, updated_at=excluded.updated_at""",
                        (sym, last, now))


# --------------------------------------------------------------------------- download (Yahoo)
def _fetch(batch: list[str], start: str | None = None, period: str | None = None) -> dict[str, pd.DataFrame]:
    """Scarica un blocco di ticker da Yahoo. Ritorna {ticker: DataFrame OHLCV}."""
    import yfinance as yf

    kw = {"start": start} if start else {"period": period or FULL_PERIOD}
    raw = yf.download(batch, interval="1d", auto_adjust=True, group_by="ticker", threads=True, progress=False, **kw)
    out = {}
    if raw is None or raw.empty:
        return out
    for t in batch:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
        except KeyError:
            continue
        df = df.reindex(columns=COLS).dropna(subset=["Close"])
        if len(df):
            df.index = pd.to_datetime(df.index).tz_localize(None) if getattr(df.index, "tz", None) else pd.to_datetime(df.index)
            out[t] = df
    return out


def _fetch_retry(batch, **kw) -> dict[str, pd.DataFrame]:
    for attempt in range(3):
        try:
            return _fetch(batch, **kw)
        except Exception as e:  # rete / limiti di Yahoo
            print(f"[warn] download {batch[:3]}…: {e}")
            time.sleep(3 * (attempt + 1))
    return {}


# --------------------------------------------------------------------------- aggiornamento
def update(tickers: list[str], universe: pd.DataFrame | None = None, *, add_new: bool = True,
           new_limit: int = 0, chunk: int = 150, pause: float = 0.5, progress=None, log=print) -> dict:
    """Aggiorna il database per `tickers`.

    - titoli già presenti: scarica dall'ultima data meno OVERLAP_DAYS e aggiunge le sedute nuove;
    - titoli nuovi (se add_new): storico completo; new_limit > 0 limita quanti aggiungerne;
    - titoli con storico rettificato (split/dividendi): riscaricati per intero.
    progress(fatti, totale, fase) per la barra di avanzamento.
    """
    t0 = time.time()
    con = connect()
    summary = {"updated": 0, "new": 0, "refreshed": 0, "rows": 0, "failed": 0}
    try:
        upsert_universe(con, universe)
        known = last_dates(con)
        tickers = list(dict.fromkeys(tickers))  # senza duplicati, ordine mantenuto
        existing = [t for t in tickers if t in known]
        new = [t for t in tickers if t not in known] if add_new else []
        if new_limit:
            new = new[:new_limit]
        total = len(existing) + len(new)
        done = 0

        # ---- 1. aggiornamento incrementale, a blocchi di titoli con la stessa ultima data
        to_refresh: list[str] = []
        existing.sort(key=lambda t: known[t])
        for i in range(0, len(existing), chunk):
            batch = existing[i : i + chunk]
            oldest = min(known[t] for t in batch)
            start = (pd.Timestamp(oldest) - timedelta(days=OVERLAP_DAYS)).strftime("%Y-%m-%d")
            fetched = _fetch_retry(batch, start=start)
            q = ",".join("?" * len(batch))
            stored = pd.read_sql_query(f"SELECT symbol, date, close FROM prices WHERE symbol IN ({q}) AND date >= ?",
                                       con, params=(*batch, start))
            stored["date"] = pd.to_datetime(stored["date"])
            for t in batch:
                df = fetched.get(t)
                if df is None or df.empty:
                    summary["failed"] += 1
                    continue
                s = stored[stored["symbol"] == t].set_index("date")["close"]
                # confronto le sedute in comune, esclusa l'ultima salvata (poteva essere una seduta in corso)
                common = s.index.intersection(df.index)
                common = common[common < pd.Timestamp(known[t])]
                if len(common):
                    ratio = (df.loc[common, "Close"] / s.loc[common]).abs()
                    if ((ratio - 1).abs() > ADJ_TOLERANCE).any():
                        to_refresh.append(t)
                        continue
                summary["rows"] += write_prices(con, t, df)
                summary["updated"] += 1
            con.commit()
            done += len(batch)
            if progress:
                progress(done, total, "Aggiorno le ultime sedute")
            time.sleep(pause)
        if to_refresh:
            log(f"{len(to_refresh)} titoli con storico rettificato (split/dividendi): li riscarico per intero.")

        # ---- 2. storico completo per titoli nuovi e rettificati
        full = new + to_refresh
        total += len(to_refresh)
        for i in range(0, len(full), chunk):
            batch = full[i : i + chunk]
            fetched = _fetch_retry(batch, period=FULL_PERIOD)
            for t in batch:
                df = fetched.get(t)
                if df is None or df.empty:
                    summary["failed"] += 1
                    continue
                summary["rows"] += write_prices(con, t, df, replace=True)
                summary["refreshed" if t in to_refresh else "new"] += 1
            con.commit()
            done += len(batch)
            if progress:
                progress(done, total, "Scarico lo storico completo")
            time.sleep(pause)

        # ---- 3. pulizia e riepilogo
        _refresh_symbol_dates(con, tickers)
        cutoff = (pd.Timestamp.now() - pd.DateOffset(years=KEEP_YEARS)).strftime("%Y-%m-%d")
        con.execute("DELETE FROM prices WHERE date < ?", (cutoff,))
        n_rows = con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
        _set_meta(con, "n_rows", str(n_rows))
        _set_meta(con, "updated_at", datetime.now().astimezone().isoformat(timespec="seconds"))
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # tutto nel file principale prices.db
    finally:
        con.close()
    summary["seconds"] = round(time.time() - t0, 1)
    return summary


def reset() -> None:
    """Cancella il database (per ricostruirlo da zero)."""
    for p in list(DB_PATH.parent.glob("prices.db*")) + [DB_PATH.parent / "prices_snapshot.pkl"]:
        p.unlink(missing_ok=True)


def import_pickle(pkl: Path) -> int:
    """Importa i prezzi salvati dalla versione precedente (data_cache/prices.pkl), se presenti."""
    import pickle

    try:
        with open(pkl, "rb") as f:
            d = pickle.load(f)
    except Exception:
        return 0
    con = connect()
    try:
        upsert_universe(con, d.get("universe"))
        for sym, df in d.get("prices", {}).items():
            write_prices(con, sym, df, replace=True)
        _refresh_symbol_dates(con, list(d.get("prices", {})))
        _set_meta(con, "n_rows", str(con.execute("SELECT COUNT(*) FROM prices").fetchone()[0]))
        _set_meta(con, "updated_at", datetime.now().astimezone().isoformat(timespec="seconds"))
        con.commit()
    finally:
        con.close()
    return len(d.get("prices", {}))


# --------------------------------------------------------------------------- caricamento veloce
SNAPSHOT = DB_PATH.parent / "prices_snapshot.pkl"


def load_all_fast() -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """Come load_all(), ma usa una copia già pronta in memoria (0,2 s invece di ~10 s).
    La copia viene rigenerata automaticamente quando il database cambia."""
    import pickle

    v = version()
    if SNAPSHOT.exists():
        try:
            with open(SNAPSHOT, "rb") as f:
                snap = pickle.load(f)
            if snap.get("version") == v:
                return snap["prices"], snap["universe"]
        except Exception:
            pass
    prices, univ = load_all()
    if prices:
        try:
            with open(SNAPSHOT, "wb") as f:
                pickle.dump({"version": v, "prices": prices, "universe": univ}, f, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:
            pass
    return prices, univ


# --------------------------------------------------------------------------- versione online
def export_parquet(out_dir: Path) -> dict:
    """File compatti per la dashboard online: prices.parquet (float32), universe.parquet, meta.json."""
    import json

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prices, univ = load_all()
    frames = []
    for sym, df in prices.items():
        d = df[COLS].astype("float32")
        d.insert(0, "symbol", sym)
        frames.append(d.rename_axis("date").reset_index())
    big = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["symbol", "date", *COLS])
    big["symbol"] = big["symbol"].astype("category")
    big.to_parquet(out_dir / "prices.parquet", compression="zstd", index=False)
    univ.to_parquet(out_dir / "universe.parquet", index=False)
    s = stats()
    meta = {"last_date": s["last_date"], "updated_at": s["updated_at"], "n_symbols": len(prices), "n_rows": int(len(big))}
    (out_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return meta


def load_parquet(in_dir: Path) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    in_dir = Path(in_dir)
    big = pd.read_parquet(in_dir / "prices.parquet")
    univ = pd.read_parquet(in_dir / "universe.parquet")
    big["date"] = pd.to_datetime(big["date"])
    prices = {str(s): g.drop(columns="symbol").set_index("date") for s, g in big.groupby("symbol", observed=True, sort=False)}
    return prices, univ
