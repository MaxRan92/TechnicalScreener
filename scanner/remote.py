"""Versione online: prezzi pubblicati da GitHub Actions come asset di una release del repository."""
from __future__ import annotations

import json
from pathlib import Path

import requests

API = "https://api.github.com"
TAG = "prices"
FILES = ("prices.parquet", "universe.parquet", "meta.json")
WORKFLOW = "update-prices.yml"


def _h(token: str, accept: str = "application/vnd.github+json") -> dict:
    return {"Authorization": f"Bearer {token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28"}


def release_info(repo: str, token: str) -> dict | None:
    """Asset della release dei prezzi: {nome: {"url", "updated_at", "size"}} oppure None se non esiste ancora."""
    r = requests.get(f"{API}/repos/{repo}/releases/tags/{TAG}", headers=_h(token), timeout=20)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return {a["name"]: {"url": a["url"], "updated_at": a["updated_at"], "size": a["size"]} for a in r.json()["assets"]}


def fetch(repo: str, token: str, dest: Path) -> dict | None:
    """Scarica i file dei prezzi in `dest` (solo se cambiati). Ritorna meta.json o None."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    info = release_info(repo, token)
    if not info or not all(f in info for f in FILES):
        return None
    stamp = info["prices.parquet"]["updated_at"]
    local_stamp = dest / "stamp.txt"
    if not (local_stamp.exists() and local_stamp.read_text() == stamp and all((dest / f).exists() for f in FILES)):
        for f in FILES:
            with requests.get(info[f]["url"], headers=_h(token, "application/octet-stream"), stream=True, timeout=300) as r:
                r.raise_for_status()
                tmp = dest / (f + ".part")
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
                tmp.replace(dest / f)
        local_stamp.write_text(stamp)
    meta = json.loads((dest / "meta.json").read_text(encoding="utf-8"))
    meta["stamp"] = stamp
    return meta


def remote_stamp(repo: str, token: str) -> str | None:
    info = release_info(repo, token)
    return info["prices.parquet"]["updated_at"] if info and "prices.parquet" in info else None


def dispatch_update(repo: str, token: str, ref: str = "main") -> None:
    """Avvia subito il workflow di aggiornamento prezzi (pulsante dell'amministratore)."""
    r = requests.post(f"{API}/repos/{repo}/actions/workflows/{WORKFLOW}/dispatches", headers=_h(token),
                      json={"ref": ref}, timeout=20)
    r.raise_for_status()


def last_run(repo: str, token: str) -> dict | None:
    r = requests.get(f"{API}/repos/{repo}/actions/workflows/{WORKFLOW}/runs", headers=_h(token),
                     params={"per_page": 1}, timeout=20)
    if r.status_code != 200:
        return None
    runs = r.json().get("workflow_runs", [])
    if not runs:
        return None
    x = runs[0]
    return {"status": x["status"], "conclusion": x["conclusion"], "started": x["run_started_at"], "url": x["html_url"]}
