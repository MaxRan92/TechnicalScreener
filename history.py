"""Archivio storico lungo (dal 1999) per l'allenamento (scheda Training).

Separato dal database dello scanner: lo scanner tiene in memoria solo gli ultimi anni di tutti i titoli,
il Training carica un titolo alla volta. File (cartella locale o release GitHub "history"):

    hist_00.parquet … hist_31.parquet   prezzi giornalieri (float32), titoli divisi in 32 gruppi
    index.parquet                       symbol, shard, first, last, n, name, sector
    rs_weekly.parquet                   rating di forza relativa 1–99 di ogni titolo, settimana per settimana
    meta.json                           data di creazione, numero di titoli e di righe
"""
from __future__ import annotations

import json
import time
import zlib
from pathlib import Path

import numpy as np
import pandas as pd

N_SHARDS = 32
START = "1999-01-01"
COLS = ["Open", "High", "Low", "Close", "Volume"]


def shard_of(symbol: str) -> int:
    return zlib.crc32(symbol.encode()) % N_SHARDS


def shard_name(i: int) -> str:
    return f"hist_{i:02d}.parquet"


def all_files() -> list[str]:
    return [shard_name(i) for i in range(N_SHARDS)] + ["index.parquet", "rs_weekly.parquet", "meta.json"]


# --------------------------------------------------------------------------- creazione
def _download(batch: list[str], start: str) -> dict[str, pd.DataFrame]:
    import yfinance as yf
    raw = yf.download(batch, start=start, interval="1d", auto_adjust=True, group_by="ticker",
                      threads=True, progress=False)
    out = {}
    for t in batch:
        try:
            df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            df = df[COLS].dropna(subset=["Close"])
            df = df[(df["High"] > 0) & (df["Close"] > 0)]
            if len(df):
                df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
                out[t] = df
        except KeyError:
            pass
    return out


RATE_SYMBOL = "^IRX"                             # rendimento dei T-bill USA a 3 mesi (%, annuo), per la liquidità
BENCHMARKS = ["SPY", "RSP", "IWM"]               # indici di confronto (S&P 500, S&P 500 equipesato, small cap):
                                                # nell'archivio solo per i confronti, mai usati come titoli
RS_MIN_PRICE, RS_MIN_DVOL = 5.0, 10_000_000      # titolo negoziabile: prezzo e controvalore medio (20 sedute)


def rs_weekly(prices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Rating di forza relativa (1–99) settimana per settimana. Stesso calcolo dello scanner (rendimenti a
    3/6/9/12 mesi, doppio peso sui 3), confrontando ogni settimana solo i titoli negoziabili in quella
    settimana (prezzo ≥ 5 $, controvalore medio ≥ 10 M$): i titoli piccoli e illiquidi dell'archivio non
    falsano la classifica e non ricevono un rating."""
    from .setups import rs_scores
    cols = {}
    for sym, df in prices.items():
        if sym in BENCHMARKS:
            continue
        if len(df) > 260:
            sc = rs_scores(df, last=len(df)).dropna()
            if len(sc):
                dv = (df["Close"] * df["Volume"]).rolling(20, min_periods=1).mean()
                ok = (df["Close"] >= RS_MIN_PRICE) & (dv >= RS_MIN_DVOL)
                sc = sc.where(ok.reindex(sc.index, fill_value=False))
                w = sc.resample("W-FRI").last()
                if w.notna().any():
                    cols[sym] = w
    if not cols:
        return pd.DataFrame()
    sc = pd.DataFrame(cols).sort_index()
    ranks = (sc.rank(axis=1, pct=True) * 98 + 1).round()
    return ranks.astype("float32")


def build(tickers: list[str], out_dir: Path, universe: pd.DataFrame | None = None, *, start: str = START,
          chunk: int = 100, pause: float = 1.0, progress=None, log=print) -> dict:
    """Scarica lo storico dal `start` e scrive i file dell'archivio in `out_dir`."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tickers = list(dict.fromkeys(tickers))
    prices: dict[str, pd.DataFrame] = {}
    t0 = time.time()
    for i in range(0, len(tickers), chunk):
        if progress:
            progress(i, len(tickers))
        batch = tickers[i:i + chunk]
        for attempt in range(3):
            try:
                prices.update(_download(batch, start))
                break
            except Exception as e:      # rete, limiti di Yahoo
                log(f"[warn] gruppo {i}: {e}")
                time.sleep(5 * (attempt + 1))
        time.sleep(pause)
    if progress:
        progress(len(tickers), len(tickers))
    log(f"Scaricati {len(prices)}/{len(tickers)} titoli in {time.time() - t0:,.0f}s")

    names = {}
    if universe is not None and len(universe):
        u = universe.drop_duplicates("symbol").set_index("symbol")
        names = {s: (str(u.at[s, "name"]) if "name" in u and pd.notna(u.at[s, "name"]) else "",
                     str(u.at[s, "sector"]) if "sector" in u and pd.notna(u.at[s, "sector"]) else "")
                 for s in prices if s in u.index}
    rows, groups = [], {i: [] for i in range(N_SHARDS)}
    for sym, df in prices.items():
        sh = shard_of(sym)
        d = df[COLS].astype("float32")
        d.insert(0, "symbol", sym)
        groups[sh].append(d.rename_axis("date").reset_index())
        nm, sec = names.get(sym, ("", ""))
        rows.append({"symbol": sym, "shard": sh, "first": df.index[0], "last": df.index[-1], "n": len(df),
                     "name": nm, "sector": sec})
    n_rows = 0
    for sh, frames in groups.items():
        big = (pd.concat(frames, ignore_index=True) if frames
               else pd.DataFrame({"symbol": pd.Series(dtype=str), "date": pd.Series(dtype="datetime64[ns]"),
                                  **{c: pd.Series(dtype="float32") for c in COLS}}))
        n_rows += len(big)
        big.to_parquet(out_dir / shard_name(sh), compression="zstd", index=False)
    pd.DataFrame(rows).to_parquet(out_dir / "index.parquet", index=False)
    rs = rs_weekly(prices)
    rs.to_parquet(out_dir / "rs_weekly.parquet", compression="zstd")
    try:                                             # tasso USD per gli interessi sulla liquidità (scheda Systematic)
        r = _download([RATE_SYMBOL], start).get(RATE_SYMBOL)
        if r is not None and len(r):
            r["Close"].rename("rate").to_frame().to_parquet(out_dir / "rates.parquet")
    except Exception as e:
        log(f"[warn] tassi: {e}")
    meta = {"built_at": pd.Timestamp.now(tz="Europe/Rome").isoformat(timespec="seconds"), "start": start,
            "n_symbols": len(prices), "n_rows": int(n_rows)}
    (out_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    log(f"Archivio: {meta}")
    return meta


# --------------------------------------------------------------------------- lettura
def read_shard(p: Path) -> pd.DataFrame:
    """Un gruppo dell'archivio, con il nome del titolo in forma compatta (dizionario) invece che ripetuto riga
    per riga: molta meno memoria, stessi dati."""
    return pd.read_parquet(p, read_dictionary=["symbol"])


class Archive:
    """Lettura dell'archivio da una cartella. `fetch(name)` (facoltativo) scarica un file mancante
    (versione online: dalla release GitHub) e ritorna True se ora è disponibile."""

    def __init__(self, folder: Path, fetch=None):
        self.folder = Path(folder)
        self.fetch = fetch
        self._index = None
        self._rs = None
        self._shards: dict[int, pd.DataFrame] = {}

    def _path(self, name: str) -> Path | None:
        p = self.folder / name
        if self.fetch:          # online: scarica il file se manca o se nella release ce n'è uno più nuovo
            try:
                self.fetch(name)
            except Exception:
                pass
        return p if p.exists() else None

    def available(self) -> bool:
        return self._path("index.parquet") is not None

    def meta(self) -> dict:
        p = self._path("meta.json")
        return json.loads(p.read_text(encoding="utf-8")) if p else {}

    def index(self) -> pd.DataFrame:
        if self._index is None:
            p = self._path("index.parquet")
            self._index = pd.read_parquet(p) if p else pd.DataFrame(columns=["symbol", "shard", "first", "last", "n"])
        return self._index

    def rates(self) -> pd.Series | None:
        """Rendimento dei T-bill USA a 3 mesi (% annuo, giornaliero), se l'archivio lo contiene."""
        p = self._path("rates.parquet")
        if p is None:
            return None
        r = pd.read_parquet(p)["rate"]
        r.index = pd.DatetimeIndex(r.index)
        return r if len(r) else None

    def rs(self) -> pd.DataFrame | None:
        if self._rs is None:
            p = self._path("rs_weekly.parquet")
            self._rs = pd.read_parquet(p) if p else pd.DataFrame()
        return self._rs if len(self._rs) else None

    def load(self, symbol: str) -> pd.DataFrame | None:
        idx = self.index()
        row = idx[idx["symbol"] == symbol]
        if row.empty:
            return None
        sh = int(row["shard"].iloc[0])
        if sh not in self._shards:
            p = self._path(shard_name(sh))
            if p is None:
                return None
            if len(self._shards) >= 3:                     # al massimo 3 gruppi in memoria
                self._shards.pop(next(iter(self._shards)))
            self._shards[sh] = read_shard(p)
        g = self._shards[sh]
        df = g[g["symbol"] == symbol].drop(columns="symbol").set_index("date").sort_index()
        df.index = pd.DatetimeIndex(df.index)
        return df.astype("float64")

    def shard_symbols(self) -> dict[int, list[str]]:
        """Titoli di ogni gruppo (file) dell'archivio."""
        idx = self.index()
        return {int(k): sorted(g["symbol"].tolist()) for k, g in idx.groupby("shard")}

    def iter_shard(self, i: int):
        """Tutti i titoli di un gruppo, letto una volta sola: (simbolo, prezzi giornalieri)."""
        p = self._path(shard_name(i))
        if p is None:
            return
        g = read_shard(p)
        for sym, d in g.groupby("symbol", sort=True, observed=True):
            df = d.drop(columns="symbol").set_index("date").sort_index()
            df.index = pd.DatetimeIndex(df.index)
            yield str(sym), df.astype("float64")

