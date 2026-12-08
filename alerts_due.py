"""Controllo veloce (solo libreria standard) per il workflow orario degli alert: c'è almeno un alert a orario
fisso da inviare adesso? Scrive due=true/false in $GITHUB_OUTPUT. Così, quando non c'è nulla da fare,
l'esecuzione finisce in pochi secondi senza installare pacchetti né scaricare i prezzi."""
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

GRACE_HOURS = 3


def any_due(userdata: Path) -> bool:
    now = datetime.now(ZoneInfo("Europe/Rome"))
    for f in userdata.glob("users/*/alerts.json"):
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for a in (raw.get("alerts") or []) if isinstance(raw, dict) else []:
            t = str(a.get("time", "close"))
            if not a.get("enabled", True) or not a.get("email") or t == "close" or len(t) != 5:
                continue
            start = now.replace(hour=int(t[:2]), minute=0, second=0, microsecond=0)
            if start <= now < start + timedelta(hours=GRACE_HOURS):
                return True
    return False


if __name__ == "__main__":
    due = any_due(Path(sys.argv[1] if len(sys.argv) > 1 else "userdata"))
    print("Alert da inviare ora:", due)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as fh:
            fh.write(f"due={'true' if due else 'false'}\n")
