"""Grafici salvati dell'utente: saved_charts/index.json + un PNG per grafico, nello storage."""
from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from .storage import Store

ROME = ZoneInfo("Europe/Rome")

INDEX = "saved_charts/index.json"


def _load(store: Store) -> list[dict]:
    t = store.read_text(INDEX)
    if not t:
        return []
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return []


def _write(store: Store, items: list[dict], message: str) -> None:
    store.write_text(INDEX, json.dumps(items, indent=1, ensure_ascii=False), message)


def list_saved(store: Store, symbol: str | None = None) -> list[dict]:
    items = sorted(_load(store), key=lambda x: x.get("updated_at", ""), reverse=True)
    if symbol:
        items = [i for i in items if i["symbol"] == symbol]
    return items


def get(store: Store, chart_id: str) -> dict | None:
    return next((i for i in _load(store) if i["id"] == chart_id), None)


def png_path(chart_id: str) -> str:
    return f"saved_charts/{chart_id}.png"


def png_bytes(store: Store, chart_id: str) -> bytes | None:
    return store.read_bytes(png_path(chart_id))


def save(store: Store, payload: dict, *, setup: str = "", chart_id: str | None = None) -> str:
    """Crea (o aggiorna, se chart_id esiste) un grafico salvato. Ritorna l'id."""
    items = _load(store)
    now = datetime.now(ROME).isoformat(timespec="seconds")
    existing = next((i for i in items if i["id"] == chart_id), None) if chart_id else None
    cid = existing["id"] if existing else uuid.uuid4().hex[:10]
    entry = {
        "id": cid,
        "symbol": payload["symbol"],
        "timeframe": payload.get("timeframe", "W"),
        "note": payload.get("note", ""),
        "setup": setup or (existing or {}).get("setup", ""),
        "drawings": payload.get("drawings", []),
        "created_at": (existing or {}).get("created_at", now),
        "updated_at": now,
    }
    items = [entry if i["id"] == cid else i for i in items] if existing else items + [entry]
    png = payload.get("png") or ""
    if png.startswith("data:image/png;base64,"):
        store.write_bytes(png_path(cid), base64.b64decode(png.split(",", 1)[1]), f"Grafico {entry['symbol']}")
    _write(store, items, f"Grafici salvati: {entry['symbol']}")
    return cid


def delete(store: Store, chart_id: str) -> None:
    _write(store, [i for i in _load(store) if i["id"] != chart_id], "Grafici salvati: elimina")
    store.delete(png_path(chart_id), "Elimina immagine grafico")
