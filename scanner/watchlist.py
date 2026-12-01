"""Watchlist dell'utente: watchlist.json nello storage (locale o GitHub)."""
from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .storage import Store

ROME = ZoneInfo("Europe/Rome")

PATH = "watchlist.json"


def load(store: Store) -> list[dict]:
    t = store.read_text(PATH)
    if not t:
        return []
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return []


def _write(store: Store, items: list[dict], message: str) -> None:
    store.write_text(PATH, json.dumps(items, indent=1, ensure_ascii=False), message)


def symbols(store: Store) -> list[str]:
    return [i["symbol"] for i in load(store)]


def contains(store: Store, symbol: str) -> bool:
    return symbol in symbols(store)


def add(store: Store, symbol: str, name: str = "", price: float | None = None, note: str = "") -> None:
    items = load(store)
    if any(i["symbol"] == symbol for i in items):
        return
    items.append({"symbol": symbol, "name": name or symbol, "note": note,
                  "added_at": datetime.now(ROME).isoformat(timespec="seconds"),
                  "added_price": float(price) if price is not None else None})
    _write(store, items, f"Watchlist: aggiunge {symbol}")


def remove(store: Store, symbol: str) -> None:
    _write(store, [i for i in load(store) if i["symbol"] != symbol], f"Watchlist: rimuove {symbol}")


def set_note(store: Store, symbol: str, note: str) -> None:
    items = load(store)
    for i in items:
        if i["symbol"] == symbol:
            i["note"] = note
    _write(store, items, f"Watchlist: nota su {symbol}")
