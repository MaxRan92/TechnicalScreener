"""Dati gratuiti: universo titoli (Nasdaq screener) + prezzi storici (Yahoo via yfinance)."""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import requests

NASDAQ_SCREENER = "https://api.nasdaq.com/api/screener/stocks"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}
CACHE_DIR = Path(__file__).resolve().parent.parent / "data_cache"


# --------------------------------------------------------------------------- #
# Universo
# --------------------------------------------------------------------------- #
def _parse_money(x) -> float:
    if x is None:
        return float("nan")
    s = str(x).replace("$", "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return float("nan")


def load_us_universe(exchange: str | None = None) -> pd.DataFrame:
    """Tutte le azioni USA quotate (NYSE, NASDAQ, AMEX) con market cap e volume di oggi.

    Una sola chiamata, gratuita, nessuna API key.
    Colonne: symbol, name, last, volume, market_cap, sector, industry, country
    """
    params = {"tableonly": "true", "limit": "10000", "download": "true"}
    if exchange:
        params["exchange"] = exchange
    r = requests.get(NASDAQ_SCREENER, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    rows = r.json()["data"]["rows"]
    df = pd.DataFrame(rows)
    out = pd.DataFrame(
        {
            "symbol": df["symbol"].str.strip(),
            "name": df["name"],
            "last": df["lastsale"].map(_parse_money),
            "volume": df["volume"].map(_parse_money),
            "market_cap": df["marketCap"].map(_parse_money),
            "sector": df.get("sector"),
            "industry": df.get("industry"),
            "country": df.get("country"),
        }
    )
    # Esclude warrant/preferred/unit (simboli con ^ o lunghi suffissi) e converte BRK/B -> BRK-B
    out = out[~out["symbol"].str.contains(r"\^|\s", regex=True)]
    out["symbol"] = out["symbol"].str.replace("/", "-", regex=False)
    return out.reset_index(drop=True)


def load_custom_universe(tickers: list[str]) -> pd.DataFrame:
    """Lista manuale (es. titoli italiani con suffisso .MI). Market cap da yfinance."""
    import yfinance as yf

    recs = []
    for t in tickers:
        mc = float("nan")
        try:
            fi = yf.Ticker(t).fast_info
            mc = float(fi.get("market_cap") or float("nan"))
        except Exception:
            pass
        recs.append({"symbol": t, "name": t, "market_cap": mc, "volume": float("nan")})
    return pd.DataFrame(recs)


def load_universe(cfg: dict) -> pd.DataFrame:
    kind = cfg.get("type", "us_all")
    if kind == "us_all":
        return load_us_universe(cfg.get("exchange"))
    if kind == "custom":
        return load_custom_universe(cfg.get("tickers", []))
    raise ValueError(f"Universo sconosciuto: {kind}")


def prefilter_universe(univ: pd.DataFrame, filters: dict) -> pd.DataFrame:
    """Scrematura veloce PRIMA di scaricare i prezzi (riduce migliaia di download)."""
    u = univ.copy()
    if filters.get("min_market_cap"):
        u = u[u["market_cap"].fillna(0) >= filters["min_market_cap"]]
    if filters.get("max_market_cap"):
        u = u[u["market_cap"].fillna(0) <= filters["max_market_cap"]]
    if filters.get("min_price") and "last" in u:
        u = u[u["last"].fillna(0) >= filters["min_price"]]
    # Il volume del giorno è rumoroso: uso una soglia larga (30% di quella media richiesta)
    if filters.get("min_avg_volume") and u["volume"].notna().any():
        u = u[u["volume"].fillna(0) >= 0.3 * filters["min_avg_volume"]]
    return u.reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Prezzi
# --------------------------------------------------------------------------- #
def download_prices(
    tickers: list[str], period: str = "3y", chunk: int = 150, pause: float = 1.0, progress=None
) -> dict[str, pd.DataFrame]:
    """Storico daily OHLCV per molti ticker, a blocchi (Yahoo limita le richieste).
    progress(fatti, totale) viene chiamata dopo ogni blocco (per la barra di avanzamento)."""
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(tickers), chunk):
        if progress:
            progress(i, len(tickers))
        batch = tickers[i : i + chunk]
        try:
            raw = yf.download(
                batch,
                period=period,
                interval="1d",
                auto_adjust=True,
                group_by="ticker",
                threads=True,
                progress=False,
            )
        except Exception as e:  # rete, rate limit...
            print(f"[warn] batch {i}: {e}")
            time.sleep(5)
            continue
        for t in batch:
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
                df = df.dropna(how="all")
                if len(df) > 0:
                    out[t] = df[["Open", "High", "Low", "Close", "Volume"]]
            except KeyError:
                pass
        time.sleep(pause)
    if progress:
        progress(len(tickers), len(tickers))
    return out


def download_one(ticker: str, period: str = "5y") -> pd.DataFrame:
    import yfinance as yf

    try:
        df = yf.download(ticker, period=period, interval="1d", auto_adjust=True, progress=False)
    except Exception:
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df[["Open", "High", "Low", "Close", "Volume"]].dropna(how="all")


# --------------------------------------------------------------------------- #
# Ricerca ticker per nome (Yahoo Finance, gratuita): "Racing Forc" -> RFG.MI
# --------------------------------------------------------------------------- #
def search_tickers(query: str, max_results: int = 10) -> list[dict]:
    """Ritorna [{symbol, name, exchange, type}] per nome o ticker, su tutte le borse."""
    import yfinance as yf

    q = (query or "").strip()
    if len(q) < 2:
        return []
    try:
        quotes = yf.Search(q, max_results=max_results, news_count=0, lists_count=0,
                           enable_fuzzy_query=True, raise_errors=False).quotes
    except Exception:
        return []
    out = []
    for x in quotes or []:
        if x.get("quoteType") not in ("EQUITY", "ETF") or not x.get("symbol"):
            continue
        out.append({
            "symbol": x["symbol"],
            "name": x.get("longname") or x.get("shortname") or x["symbol"],
            "exchange": x.get("exchDisp") or x.get("exchange") or "",
            "type": "ETF" if x.get("quoteType") == "ETF" else "Azione",
        })
    return out
