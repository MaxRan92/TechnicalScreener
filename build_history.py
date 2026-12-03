"""Crea l'archivio storico lungo (dal 1999) per la scheda Training.

GitHub Actions (.github/workflows/build-history.yml) lo esegue a richiesta e una volta al mese:
    python build_history.py --userdata userdata --out history_export
In locale:
    python build_history.py                 # scrive in data_cache/history
"""
from __future__ import annotations

import argparse
from pathlib import Path

from scanner import history
from update_prices import select_tickers


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("data_cache/history"))
    ap.add_argument("--userdata", type=Path, default=None)
    ap.add_argument("--start", default=history.START)
    ap.add_argument("--limit", type=int, default=0, help="solo i primi N titoli (prove)")
    args = ap.parse_args()
    tickers, univ = select_tickers(args.userdata)
    if args.limit:
        tickers = tickers[:args.limit]
    history.build(tickers, args.out, univ, start=args.start,
                  progress=lambda d, t: print(f"  {d}/{t}") if d % 500 == 0 or d == t else None)


if __name__ == "__main__":
    main()
