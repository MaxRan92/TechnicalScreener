"""Aggiorna il database prezzi ed esporta i file per la dashboard online.

Usato ogni sera da GitHub Actions (.github/workflows/update-prices.yml), ma funziona anche in locale:
    python update_prices.py                       # aggiorna data_cache/prices.db
    python update_prices.py --export export/      # ... ed esporta i file compatti
    python update_prices.py --userdata userdata/  # include filtri e watchlist di tutti gli utenti
    python update_prices.py ... --alerts --after-close   # poi invia le email di alert (GitHub Actions)

Email: credenziali SMTP nelle variabili d'ambiente SMTP_USER, SMTP_PASSWORD (Gmail: "password per
le app"), facoltative SMTP_HOST (smtp.gmail.com), SMTP_PORT (465), SMTP_SENDER, APP_URL.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd

import yaml

from scanner import alerts, data, pricedb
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


def select_tickers(userdata: Path | None, cfg: dict | None = None) -> tuple[list[str], pd.DataFrame]:
    """Titoli da seguire: azioni USA che passano i filtri più larghi tra i setup di tutti gli utenti,
    più quelli in watchlist, grafici salvati e disegni. Usato anche da build_history.py."""
    cfg = cfg or load_config()
    u_setups, u_symbols = user_files(userdata)
    filters = loosest_filters(cfg["setups"] + u_setups)
    univ = data.prefilter_universe(data.load_universe(cfg.get("universe", {})), filters)
    tickers = list(dict.fromkeys(univ["symbol"].tolist() + u_symbols))
    print(f"Filtri usati: {filters} · titoli da seguire: {len(tickers)}")
    return tickers, univ


def us_market_closed_today() -> bool:
    """Giorno feriale e dopo le 16:00 di New York (chiusura del mercato USA)."""
    now = pd.Timestamp.now(tz="America/New_York")
    return now.weekday() < 5 and now.hour >= 16


def send_alerts(userdata: Path | None, default_cfg: dict) -> None:
    """Email ai utenti con alert attivi: i titoli entrati oggi nello screener scelto."""
    smtp = {"host": os.environ.get("SMTP_HOST", ""), "port": os.environ.get("SMTP_PORT", ""),
            "user": os.environ.get("SMTP_USER", ""), "password": os.environ.get("SMTP_PASSWORD", ""),
            "sender": os.environ.get("SMTP_SENDER", "")}
    if not (smtp["user"] and smtp["password"]):
        print("Alert: credenziali SMTP mancanti (SMTP_USER / SMTP_PASSWORD), nessuna email inviata.")
        return
    if not userdata or not userdata.exists():
        print("Alert: nessun dato utenti.")
        return
    prices, univ = pricedb.load_all()
    day = alerts.last_session(prices)
    today = str(pd.Timestamp.now(tz="America/New_York").date())
    if day != today:
        print(f"Alert: l'ultima seduta nel database è {day}, non oggi ({today}): mercato chiuso, nessuna email.")
        return
    # una sola volta per seduta (il workflow parte due volte per seguire l'ora legale)
    log = None
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("ALERTS_TOKEN")
    if repo and token:
        from scanner.storage import GitHubStore
        log = GitHubStore(repo, token, "userdata")
        try:
            if json.loads(log.read_text("alerts/sent.json") or "{}").get("day") == day:
                print(f"Alert: email del {day} già inviate.")
                return
        except Exception:
            pass
    app_url = os.environ.get("APP_URL", "")
    cache, sent = {}, 0
    for f in sorted(userdata.glob("users/*/alerts.json")):
        try:
            st = {**alerts.DEFAULT, **json.loads(f.read_text(encoding="utf-8"))}
            if not (st["enabled"] and st["email"]):
                continue
            cfg_file = f.parent / "config" / "setups.yaml"
            setups = (yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}).get("setups") if cfg_file.exists() else None
            setup = alerts.resolve_setup(st, setups or default_cfg["setups"])
            if not setup:
                continue
            k = json.dumps(setup, sort_keys=True, default=str)
            if k not in cache:
                cache[k] = alerts.find_new(setup, prices, univ, day)
            new = cache[k]
            if new.empty and not st["send_empty"]:
                continue
            subject, page, images = alerts.build_email(setup["name"], day, new, prices, app_url)
            for to in alerts.recipients(st["email"]):     # una copia per indirizzo
                if not alerts.valid(to):
                    continue
                try:
                    alerts.send_email(smtp, to, subject, page, images)
                    sent += 1
                    print(f"Alert: inviata a {to[:3]}… ({len(new)} titoli)")
                except Exception as e:
                    print(f"Alert: invio a {to[:3]}… non riuscito: {e}")
        except Exception as e:
            print(f"Alert: errore per {f.parent.name}: {e}")
    print(f"Alert: {sent} email inviate per la seduta del {day}.")
    if log is not None:
        try:
            log.write_text("alerts/sent.json", json.dumps({"day": day, "sent": sent}), f"Alert del {day}")
        except Exception as e:
            print(f"Alert: registro non aggiornato: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--export", type=Path, default=None)
    ap.add_argument("--userdata", type=Path, default=None)
    ap.add_argument("--limit", type=int, default=0, help="massimo titoli nuovi da aggiungere (0 = tutti)")
    ap.add_argument("--alerts", action="store_true", help="dopo l'aggiornamento invia le email di alert")
    ap.add_argument("--after-close", action="store_true",
                    help="esegue solo dopo la chiusura USA di oggi (per le esecuzioni programmate)")
    args = ap.parse_args()
    if args.after_close and not us_market_closed_today():
        print("Mercato USA non ancora chiuso: questa esecuzione non fa nulla (c'è quella dell'ora dopo).")
        return

    cfg = load_config()
    tickers, univ = select_tickers(args.userdata, cfg)
    summary = pricedb.update(tickers, univ, new_limit=args.limit,
                             progress=lambda d, t, f: print(f"  {f}: {d}/{t}") if d % 600 == 0 or d == t else None)
    print("Riepilogo:", summary)
    if args.export:
        print("Export:", pricedb.export_parquet(args.export))
    if args.alerts:
        send_alerts(args.userdata, cfg)


if __name__ == "__main__":
    main()
