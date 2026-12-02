"""Dove si salvano i dati dell'utente (setup, watchlist, grafici salvati, ultimo scan).

- LocalStore: file nella cartella del progetto (uso sul proprio PC).
- GitHubStore: file in un branch dedicato ("userdata") del repository GitHub, una cartella
  per ogni utente. Serve per la versione online, dove il disco del server non è permanente.

I percorsi sono relativi, uguali nei due casi: "config/setups.yaml", "watchlist.json",
"saved_charts/index.json", "saved_charts/<id>.png", "results/latest.json".
"""
from __future__ import annotations

import base64
import hashlib
import time
from pathlib import Path

import requests


class Store:
    def read_bytes(self, path: str) -> bytes | None: ...
    def write_bytes(self, path: str, data: bytes, message: str = "") -> None: ...
    def delete(self, path: str, message: str = "") -> None: ...

    def read_text(self, path: str) -> str | None:
        b = self.read_bytes(path)
        return b.decode("utf-8") if b is not None else None

    def write_text(self, path: str, text: str, message: str = "") -> None:
        self.write_bytes(path, text.encode("utf-8"), message)

    def exists(self, path: str) -> bool:
        return self.read_bytes(path) is not None


class LocalStore(Store):
    def __init__(self, base: Path):
        self.base = Path(base)

    def _p(self, path: str) -> Path:
        return self.base / path

    def read_bytes(self, path: str) -> bytes | None:
        p = self._p(path)
        return p.read_bytes() if p.exists() else None

    def write_bytes(self, path: str, data: bytes, message: str = "") -> None:
        p = self._p(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def delete(self, path: str, message: str = "") -> None:
        self._p(path).unlink(missing_ok=True)


class GitHubStore(Store):
    """File su GitHub tramite la Contents API, in un branch separato da quello del codice
    (così ogni salvataggio non fa ripartire l'app)."""

    API = "https://api.github.com"

    def __init__(self, repo: str, token: str, branch: str = "userdata", prefix: str = ""):
        self.repo, self.branch, self.prefix = repo, branch, prefix.strip("/")
        self.h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28"}
        self._cache: dict[str, tuple[str | None, bytes | None]] = {}  # path -> (sha, contenuto)
        self._branch_ok = False

    def child(self, prefix: str) -> "GitHubStore":
        s = GitHubStore.__new__(GitHubStore)
        s.repo, s.branch, s.h = self.repo, self.branch, self.h
        s.prefix = "/".join(p for p in (self.prefix, prefix.strip("/")) if p)
        s._cache, s._branch_ok = {}, self._branch_ok
        return s

    def _full(self, path: str) -> str:
        return "/".join(p for p in (self.prefix, path) if p)

    def _url(self, path: str) -> str:
        return f"{self.API}/repos/{self.repo}/contents/{self._full(path)}"

    def _ensure_branch(self) -> None:
        """Crea il branch dei dati alla prima scrittura, se non esiste ancora."""
        if self._branch_ok:
            return
        r = requests.get(f"{self.API}/repos/{self.repo}/git/ref/heads/{self.branch}", headers=self.h, timeout=20)
        if r.status_code == 404:
            repo = requests.get(f"{self.API}/repos/{self.repo}", headers=self.h, timeout=20).json()
            base = requests.get(f"{self.API}/repos/{self.repo}/git/ref/heads/{repo['default_branch']}",
                                headers=self.h, timeout=20).json()["object"]["sha"]
            requests.post(f"{self.API}/repos/{self.repo}/git/refs", headers=self.h, timeout=20,
                          json={"ref": f"refs/heads/{self.branch}", "sha": base}).raise_for_status()
        else:
            r.raise_for_status()
        self._branch_ok = True

    def read_bytes(self, path: str) -> bytes | None:
        if path in self._cache:
            return self._cache[path][1]
        r = requests.get(self._url(path), headers=self.h, params={"ref": self.branch}, timeout=30)
        if r.status_code == 404:
            self._cache[path] = (None, None)
            return None
        r.raise_for_status()
        j = r.json()
        if j.get("content"):
            data = base64.b64decode(j["content"])
        else:  # file > 1 MB: scarico il contenuto grezzo
            raw = requests.get(self._url(path), params={"ref": self.branch}, timeout=60,
                               headers={**self.h, "Accept": "application/vnd.github.raw"})
            raw.raise_for_status()
            data = raw.content
        self._cache[path] = (j.get("sha"), data)
        return data

    def _sha(self, path: str) -> str | None:
        if path not in self._cache:
            self.read_bytes(path)
        return self._cache.get(path, (None, None))[0]

    def write_bytes(self, path: str, data: bytes, message: str = "") -> None:
        self._ensure_branch()
        for attempt in range(3):
            body = {"message": message or f"Aggiorna {path}", "branch": self.branch,
                    "content": base64.b64encode(data).decode()}
            sha = self._sha(path)
            if sha:
                body["sha"] = sha
            r = requests.put(self._url(path), headers=self.h, json=body, timeout=60)
            if r.status_code in (409, 422) and attempt < 2:  # sha cambiato nel frattempo: rileggo
                self._cache.pop(path, None)
                time.sleep(1)
                continue
            r.raise_for_status()
            self._cache[path] = (r.json()["content"]["sha"], data)
            return

    def delete(self, path: str, message: str = "") -> None:
        sha = self._sha(path)
        if not sha:
            return
        r = requests.delete(self._url(path), headers=self.h, timeout=30,
                            json={"message": message or f"Elimina {path}", "sha": sha, "branch": self.branch})
        if r.status_code not in (200, 404):
            r.raise_for_status()
        self._cache[path] = (None, None)


def user_folder(email: str) -> str:
    """Cartella dell'utente: hash dell'email (nel repository non compaiono indirizzi in chiaro)."""
    return "users/" + hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]
