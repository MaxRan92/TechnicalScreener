"""Aggiorna il database prezzi ed esporta i file per la dashboard online.

Usato ogni sera da GitHub Actions (.github/workflows/update-prices.yml), ma funziona anche in locale:
    python update_prices.py                       # aggiorna data_cache/prices.db
    python update_prices.py --export export/      # ... ed esporta i file compatti
    python update_prices.py --userdata userdata/  # include filtri e watchlist di tutti gli utenti
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from scanner import data, pricedb
from scanner.scan import load_config, loosest_filters


def user_files(userdata: Path | None) -> tuple[list[dict], list[str]]:
    """Setup di tutti gli utenti e titoli che seguono: watchlist, grafici salvati, disegni (branch userdata)."""
    setups, symbols = [], []
    if not userdata or not userdata.exists():
        return setups, symbols
    for cfg in userdata.glob("users/*/config/setups.yaml"):
        try:
            setups += (yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}).get("setups", [])
        except Exception:
            pass
    for wl in userdata.glob("users/*/watchlist.json"):          # watchlist
        try:
            symbols += [i["symbol"] for i in json.loads(wl.read_text(encoding="utf-8"))]
        except Exception:
            pass
    for idx in userdata.glob("users/*/saved_charts/index.json"):  # grafici salvati
        try:
            symbols += [i["symbol"] for i in json.loads(idx.read_text(encoding="utf-8"))]
        except Exception:
            pass
    for d in userdata.glob("users/*/drawings/*.json"):            # titoli con disegni salvati
        try:
            symbols.append(json.loads(d.read_text(encoding="utf-8"))["symbol"])
        except Exception:
            pass
    return setups, sorted(set(symbols))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", type=Path, default=None)
    ap.add_argument("--userdata", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=0, help="massimo titoli nuovi da aggiungere (0 = tutti)")
    args = ap.parse_args()

    cfg = load_config()
    u_setups, u_symbols = user_files(args.userdata)
    filters = loosest_filters(cfg["setups"] + u_setups)
    univ = data.prefilter_universe(data.load_universe(cfg.get("universe", {})), filters)
    tickers = univ["symbol"].tolist() + u_symbols
    print(f"Filtri usati: {filters} · titoli da seguire: {len(tickers)}")
    summary = pricedb.update(tickers, univ, new_limit=args.limit,
                             progress=lambda d, t, f: print(f"  {f}: {d}/{t}") if d % 600 == 0 or d == t else None)
    print("Riepilogo:", summary)
    if args.export:
        print("Export:", pricedb.export_parquet(args.export))


if __name__ == "__main__":
    main()
