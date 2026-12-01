"""Testi dell'interfaccia in inglese e italiano.

    from scanner.i18n import t
    t("tab.chart")                    -> "Chart" / "Grafico"
    t("wl.added", sym="AAPL")         -> "AAPL added to the watchlist" / ...

La lingua scelta sta in st.session_state["lang"] (default inglese) ed è salvata per utente in
settings.json. Fuori da Streamlit (script, GitHub Actions) i testi sono in inglese.
Per aggiungere una lingua: aggiungila a LANGS e metti il testo come terzo elemento di ogni voce.
"""
from __future__ import annotations

import json

import pandas as pd

LANGS = {"en": "English", "it": "Italiano"}
DEFAULT = "en"
_IDX = {code: i for i, code in enumerate(LANGS)}
SETTINGS_PATH = "settings.json"

MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "it": ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"],
}

# chiave -> (inglese, italiano)
S: dict[str, tuple[str, str]] = {
    # ---------------------------------------------------------------- generale
    "tf.H": ("Hourly", "Orario"),
    "tf.D": ("Daily", "Giornaliero"),
    "tf.W": ("Weekly", "Settimanale"),
    "tf.M": ("Monthly", "Mensile"),
    "err.config": ("Incomplete configuration: the [github] section with repo and token is missing from the secrets.",
                   "Configurazione incompleta: nei secrets manca la sezione [github] con repo e token."),
    "spin.universe": ("Loading the stock universe…", "Carico l'universo titoli…"),
    "spin.prices": ("Downloading historical prices (this may take a few minutes)…",
                    "Scarico i prezzi storici (può richiedere qualche minuto)…"),
    "spin.db": ("Loading the price database…", "Carico il database prezzi…"),
    "spin.cloud": ("Loading prices…", "Carico i prezzi…"),
    "spin.import": ("Importing previously downloaded prices into the database…",
                    "Importo nel database i prezzi già scaricati…"),
    "search.use_ticker": ("Use “{q}” as ticker", "Usa «{q}» come ticker"),

    "n.ticker": ("{n} ticker", "{n} titolo"),
    "n.tickers": ("{n} tickers", "{n} titoli"),

    # ---------------------------------------------------------------- accesso
    "login.title": ("Restricted access", "Accesso riservato"),
    "login.text": ("The screener is available to authorized users only. Sign in with your Google account.",
                   "Lo scanner è disponibile solo agli utenti autorizzati. Accedi con il tuo account Google."),
    "login.google": ("Sign in with Google", "Accedi con Google"),
    "login.logout": ("Sign out", "Esci"),
    "login.denied": ("The account {email} is not authorized. Ask the administrator for access.",
                     "L'account {email} non è autorizzato. Chiedi l'accesso all'amministratore."),

    # ---------------------------------------------------------------- testata e KPI
    "hdr.prices_at": ("Prices as of", "Prezzi al"),
    "hdr.tagline": ("Lateral bases and breakouts · Yahoo Finance data", "Basi laterali e breakout · dati Yahoo Finance"),
    "hdr.alt": ("Chart falling below resistance", "Grafico in calo sotto la resistenza"),
    "hdr.scan_at": ("scan of {ts}", "scan delle {ts}"),
    "kpi.prices": ("Prices", "Prezzi"),
    "kpi.prices_sub": ("{n} · updated {ts}", "{n} · aggiornati {ts}"),
    "kpi.db_empty": ("empty database", "database vuoto"),
    "kpi.signals": ("Signals", "Segnali"),
    "kpi.no_scan": ("no scan run yet", "nessuno scan eseguito"),
    "kpi.breakouts": ("Breakouts in progress", "Breakout in corso"),
    "kpi.breakouts_sub": ("above resistance", "sopra la resistenza"),
    "kpi.near": ("Near resistance", "Vicini alla resistenza"),
    "kpi.near_sub": ("within 3% below", "entro il 3% sotto"),
    "kpi.watch": ("Watchlist", "Watchlist"),
    "kpi.watch_sub": ("tickers followed", "titoli seguiti"),

    # ---------------------------------------------------------------- schede
    "tab.scanner": ("Scanner", "Scanner"),
    "tab.watchlist": ("Watchlist", "Watchlist"),
    "tab.chart": ("Chart", "Grafico"),
    "tab.saved": ("Saved charts", "Grafici salvati"),
    "tab.users": ("Users", "Utenti"),

    # ---------------------------------------------------------------- sidebar (setup)
    "sb.signed_in": ("Signed in as **{email}**", "Accesso come **{email}**"),
    "sb.admin": ("  ·  administrator", "  ·  amministratore"),
    "sb.setup": ("Setup", "Setup"),
    "sb.editing": ("Setup being edited", "Setup in modifica"),
    "sb.name": ("Name", "Nome"),
    "sb.preselected": ("Preselected in the scanner", "Preselezionato nello scanner"),
    "sb.liquidity": ("Liquidity filters", "Filtri di liquidità"),
    "sb.mcap": ("Minimum market cap ($)", "Market cap minima ($)"),
    "sb.vol": ("Minimum average volume (shares/day)", "Volume medio minimo (azioni/giorno)"),
    "sb.dvol": ("Minimum average dollar volume ($/day)", "Controvalore medio minimo ($/giorno)"),
    "sb.price": ("Minimum price ($)", "Prezzo minimo ($)"),
    "sb.conditions": ("Conditions", "Condizioni"),
    "sb.remove_cond": ("Remove condition", "Rimuovi condizione"),
    "sb.add_cond": ("Add condition", "Aggiungi condizione"),
    "sb.select": ("Select…", "Seleziona…"),
    "sb.save": ("Save", "Salva"),
    "sb.saved": ("Setup saved.", "Setup salvato."),
    "sb.duplicate": ("Duplicate", "Duplica"),
    "sb.copy": (" (copy)", " (copia)"),
    "sb.download": ("Download setups.yaml", "Scarica setups.yaml"),

    # ---------------------------------------------------------------- grafico (dashboard)
    "chart.prefs_err": ("Indicator settings not saved: {e}", "Preferenze indicatori non salvate: {e}"),
    "chart.updated": ("Saved chart updated", "Grafico salvato aggiornato"),
    "chart.drawings_saved": ("{sym} drawings saved", "Disegni di {sym} salvati"),
    "chart.added_gallery": ("Added to Saved charts", "Aggiunto a Grafici salvati"),
    "chart.save_err": ("Save failed: {e}", "Errore nel salvataggio: {e}"),
    "chart.cap_layer": ("{sym} drawings saved on {ts}. Prices still update with every new session.",
                        "Disegni di {sym} salvati il {ts}. I prezzi si aggiornano comunque con le nuove sedute."),
    "chart.cap_gallery": ("Drawings from the latest {sym} chart in the gallery ({d}). “Save drawings” links them to the ticker.",
                          "Disegni dall'ultimo grafico di {sym} in galleria ({d}). «Salva disegni» li associa al titolo."),
    "chart.cap_hint": ("Draw with the tools on the left; “Save drawings” links them to the ticker, "
                       "“Indicators” adds SMA, EMA, Bollinger, MACD.",
                       "Disegna con gli strumenti a sinistra; «Salva disegni» li associa al titolo, "
                       "«Indicatori» aggiunge SMA, EMA, Bollinger, MACD."),
    "chart.sub": ("{tf} · {d} · close {c}", "{tf} · {d} · chiusura {c}"),
    "chart.sub_live": ("{tf} · updated {ts} · {c}", "{tf} · aggiornato alle {ts} · {c}"),
    "chart.no_hourly": ("Hourly data not available right now: showing daily",
                        "Dati orari non disponibili ora: mostro il giornaliero"),
    "ov.res": ("Resistance", "Resistenza"),
    "ov.sup": ("Support", "Supporto"),
    "ov.target": ("Target", "Target"),

    # ---------------------------------------------------------------- watchlist
    "wl.in_remove": ("In watchlist  ·  Remove", "In watchlist  ·  Rimuovi"),
    "wl.add": ("Add to watchlist", "Aggiungi alla watchlist"),
    "wl.added": ("{sym} added to the watchlist", "{sym} aggiunto alla watchlist"),
    "wl.removed": ("{sym} removed from the watchlist", "{sym} rimosso dalla watchlist"),
    "wl.already": ("{sym} is already in the watchlist", "{sym} è già in watchlist"),
    "wl.search_ph": ("Search by name or ticker to add", "Cerca per nome o ticker da aggiungere"),
    "wl.search_label": ("Add a ticker", "Aggiungi un titolo"),
    "wl.text_label": ("Add a ticker (symbol)", "Aggiungi un titolo (ticker)"),
    "wl.add_btn": ("Add", "Aggiungi"),
    "wl.empty": ("The watchlist is empty. Add tickers here, from the results or from the “Chart” tab.",
                 "La watchlist è vuota. Aggiungi titoli da qui, dai risultati o dalla scheda «Grafico»."),
    "wl.section": ("Watchlist  ·  {n}", "Watchlist  ·  {n}"),
    "wl.click": ("Click a row to open its chart. Base and distance from resistance use the parameters "
                 "of the selected setup.",
                 "Clicca su una riga per aprirne il grafico. Base e distanza dalla resistenza usano i parametri "
                 "del setup selezionato."),
    "wl.note": ("Note", "Nota"),
    "wl.note_ph": ("Note on this ticker (Enter to save)", "Nota su questo titolo (Invio per salvare)"),

    # ---------------------------------------------------------------- scanner: riga dei comandi
    "ctl.update_db": ("Update price database", "Aggiorna database prezzi"),
    "ctl.create_db": ("Create price database", "Crea database prezzi"),
    "ctl.options": ("Options", "Opzioni"),
    "ctl.db": ("Price database", "Database prezzi"),
    "ctl.last_update": ("Last update {ts} · prices to {last}", "Ultimo aggiornamento {ts} · prezzi al {last}"),
    "ctl.auto": ("auto-updated every evening after the US close", "aggiornato in automatico ogni sera"),
    "ctl.db_empty": ("Database empty: the first download takes 10–20 minutes",
                     "Database vuoto: il primo scarico richiede 10–20 minuti"),
    "ctl.stats": ("{n}  ·  {rows}  ·  {mb} MB", "{n}  ·  {rows}  ·  {mb} MB"),
    "ctl.rebuild_sure": ("Yes, delete the database and download everything again",
                         "Sì, cancella il database e riscarica tutto"),
    "ctl.run_info": ('Last automatic run: {state}, started {ts} · <a href="{url}" target="_blank">details on GitHub</a>',
                     'Ultimo aggiornamento automatico: {state}, avviato il {ts} · <a href="{url}" target="_blank">dettagli su GitHub</a>'),

    # ---------------------------------------------------------------- scanner: database
    "db.updating": ("Updating the price database…", "Aggiorno il database prezzi…"),
    "db.universe": ("Ticker list and market caps…", "Elenco titoli e market cap…"),
    "db.followed": ("{n} tickers to track (setup liquidity filters + watchlist, saved charts and drawings).",
                    "{n} titoli da seguire (filtri di liquidità dei setup + watchlist, grafici salvati e disegni)."),
    "db.updated_n": ("{n} updated", "{n} aggiornati"),
    "db.new_n": ("{n} new", "{n} nuovi"),
    "db.refreshed_n": ("{n} re-downloaded for splits/dividends", "{n} riscaricati per split/dividendi"),
    "db.failed_n": ("{n} unavailable", "{n} non disponibili"),
    "db.done": ("Database updated in {s} s: {parts}", "Database aggiornato in {s} s: {parts}"),
    "db.phase_recent": ("Updating the latest sessions", "Aggiorno le ultime sedute"),
    "db.phase_full": ("Downloading the full history", "Scarico lo storico completo"),
    "db.refresh_log": ("{n} tickers with adjusted history (splits/dividends): downloading them again in full.",
                       "{n} titoli con storico rettificato (split/dividendi): li riscarico per intero."),
    "db.rows_m": ("{n}M daily bars", "{n} mln di sedute"),
    "db.rows": ("{n} daily bars", "{n} sedute"),
    "db.cloud_missing": ("The online price database is not available yet: it is created by the first run of the "
                         "“Aggiorna prezzi” (update prices) workflow on GitHub (20–30 minutes).",
                         "Il database prezzi online non è ancora disponibile: viene creato dal primo avvio del workflow "
                         "«Aggiorna prezzi» su GitHub (20–30 minuti)."),
    "run.completed": ("completed", "completato"),
    "run.failed": ("failed", "fallito"),
    "run.cancelled": ("cancelled", "annullato"),
    "run.finished": ("finished", "terminato"),
    "run.in_progress": ("in progress", "in corso"),
    "run.queued": ("queued", "in coda"),
    "run.now_help": ("Starts the update on GitHub right away (visible to the administrator only)",
                     "Avvia subito l'aggiornamento su GitHub (visibile solo all'amministratore)"),
    "run.started": ("Update started on GitHub: the new prices arrive in a few minutes.",
                    "Aggiornamento avviato su GitHub: i nuovi prezzi arrivano in qualche minuto."),
    "run.err": ("Could not start the update: {e}", "Non riesco ad avviare l'aggiornamento: {e}"),
    "db.empty": ("The database is empty. The first download fetches 6 years of history for every ticker that "
                 "passes the liquidity filters of your setups (10–20 minutes). After that, updating downloads "
                 "only the new sessions.",
                 "Il database è vuoto. Il primo scarico prende 6 anni di storico per tutti i titoli che passano "
                 "i filtri di liquidità dei tuoi setup (10–20 minuti). Dopo basterà aggiornarlo: solo le sedute nuove."),
    "db.limit": ("Maximum number of tickers (0 = all; for a quick test try 300)",
                 "Numero massimo di titoli (0 = tutti; per una prova veloce prova 300)"),
    "db.update_help": ("Downloads only the missing sessions and adds new tickers that meet the filters",
                       "Scarica solo le sedute mancanti e aggiunge i titoli nuovi che rientrano nei filtri"),
    "db.add_new": ("Add new tickers that meet the filters", "Aggiungi i titoli nuovi che rientrano nei filtri"),
    "db.new_limit": ("Maximum new tickers per update (0 = all)",
                     "Numero massimo di titoli nuovi per aggiornamento (0 = tutti)"),
    "db.update_opts": ("Update with these options", "Aggiorna con queste opzioni"),
    "db.rebuild_note": ("Rebuilding deletes the database and downloads the full history again (10–20 minutes). "
                        "Usually not needed: splits and dividends are handled automatically.",
                        "Ricostruire cancella il database e riscarica tutto lo storico (10–20 minuti). "
                        "Di norma non serve: split e dividendi vengono gestiti in automatico."),
    "db.rebuild": ("Rebuild from scratch", "Ricostruisci da zero"),

    # ---------------------------------------------------------------- scanner: esecuzione e risultati
    "run.setups": ("Setups to run", "Setup da eseguire"),
    "run.btn": ("Run scanner", "Esegui scanner"),
    "run.note": ("Runs the selected setups. For the setup open in the left panel, the parameters shown are used, "
                 "even if not saved yet.",
                 "Esegue i setup scelti. Per il setup aperto nel pannello a sinistra vengono usati i parametri mostrati, "
                 "anche se non ancora salvati."),
    "run.spinner": ("Running setups…", "Eseguo i setup…"),
    "run.not_saved": ("Results not saved: {e}", "Risultati non salvati: {e}"),
    "sec.results": ("Results  ·  scan of {ts}  ·  prices as of {d}",
                    "Risultati  ·  scan delle {ts}  ·  prezzi al {d}"),
    "sec.setup_n": ("{name}  ·  {n}", "{name}  ·  {n}"),
    "res.none": ("No ticker meets the criteria of this setup.", "Nessun titolo soddisfa i criteri di questo setup."),
    "res.click": ("Click a row to open its chart. Signal date = the session the ticker entered the screener; "
                  "highlighted rows entered on the latest session.",
                  "Clicca su una riga per aprirne il grafico. Data segnale = la seduta in cui il titolo è entrato "
                  "nello screener; evidenziati quelli entrati nell'ultima seduta."),
    "res.new_today": ("{n} new on the latest session", "{n} nuovi nell'ultima seduta"),
    "res.new_today_1": ("1 new on the latest session", "1 nuovo nell'ultima seduta"),
    "res.signals_spinner": ("Calculating signal dates…", "Calcolo le date dei segnali…"),
    "res.no_data": ("No data for {sym}.", "Nessun dato per {sym}."),

    # ---------------------------------------------------------------- scheda grafico
    "ch.search_ph": ("Search by name or ticker (e.g. Racing Force, Ferrari, AAPL)",
                     "Cerca per nome o ticker (es. Racing Force, Ferrari, AAPL)"),
    "ch.search_label": ("Search ticker", "Cerca titolo"),
    "ch.search_simple": ("Search by name or ticker", "Cerca per nome o ticker"),
    "ch.results": ("Results", "Risultati"),
    "ch.no_data": ("No data for this ticker.", "Nessun dato per questo ticker."),
    "ch.base": ("Lateral base of {w} weeks (since {since})  ·  resistance {res} ({dist})  ·  support {sup}  ·  "
                "depth {depth}  ·  res./sup. tests {rt}/{stt}  ·  target {tgt}",
                "Base laterale da {w} settimane (dal {since})  ·  resistenza {res} ({dist})  ·  supporto {sup}  ·  "
                "profondità {depth}  ·  test res./sup. {rt}/{stt}  ·  target {tgt}"),
    "ch.channel": ("Channel of {w} weeks  ·  slope {slope}/year  ·  width {width}  ·  position {pos}",
                   "Canale da {w} settimane  ·  pendenza {slope}/anno  ·  ampiezza {width}  ·  posizione {pos}"),
    "ch.none": ("No valid base or channel with the parameters of the selected setup.",
                "Nessuna base o canale valido con i parametri del setup selezionato."),

    # ---------------------------------------------------------------- grafici salvati
    "sv.back": ("Back to gallery", "Torna alla galleria"),
    "sv.cap": ("Drawings saved on {ts}  ·  prices updated to the latest session  ·  “Save changes” updates this "
               "chart, “Save as new” creates another one",
               "Disegni salvati il {ts}  ·  prezzi aggiornati all'ultima seduta  ·  «Salva modifiche» aggiorna "
               "questo grafico, «Salva come nuovo» ne crea un altro"),
    "sv.empty": ("No saved charts yet. Open a chart, draw on it and press “Save to gallery” at the top right of the chart.",
                 "Nessun grafico salvato. Apri un grafico, disegna e premi «Salva in galleria» in alto a destra del grafico."),
    "sv.filter": ("Filter by ticker or note", "Filtra per ticker o nota"),
    "sv.section": ("Saved charts  ·  {n}", "Grafici salvati  ·  {n}"),
    "sv.open": ("Open", "Apri"),
    "sv.delete": ("Delete", "Elimina"),
    "sv.delete_q": ("Delete the {sym} chart?", "Eliminare il grafico di {sym}?"),
    "sv.delete_ok": ("Confirm deletion", "Conferma eliminazione"),

    # ---------------------------------------------------------------- utenti (amministratore)
    "us.section": ("Authorized users", "Utenti autorizzati"),
    "us.cap": ("Anyone on this list can sign in with their Google account. After adding someone, send them the "
               "app link. Each user has their own setups, watchlist and saved charts.",
               "Chi è in questa lista può entrare con il proprio account Google. Dopo averlo aggiunto, "
               "mandagli il link dell'app. Ogni utente ha setup, watchlist e grafici salvati propri."),
    "us.email": ("Email to authorize", "Email da autorizzare"),
    "us.authorize": ("Authorize", "Autorizza"),
    "us.invalid": ("Enter a valid email address.", "Inserisci un indirizzo email valido."),
    "us.already": ("{e} is already authorized", "{e} è già autorizzato"),
    "us.added": ("{e} authorized", "{e} autorizzato"),
    "us.remove": ("Remove", "Rimuovi"),
    "us.none": ("No authorized users besides the administrators.", "Nessun utente autorizzato oltre agli amministratori."),
    "us.admins": ("Administrators (set in the app secrets): ", "Amministratori (impostati nei secrets dell'app): "),
}


# --------------------------------------------------------------------------- lingua corrente
def get_lang() -> str:
    """Lingua della sessione Streamlit in corso; inglese fuori da Streamlit."""
    try:
        from streamlit import runtime

        if runtime.exists():
            import streamlit as st

            lang = st.session_state.get("lang")
            if lang in LANGS:
                return lang
    except Exception:
        pass
    return DEFAULT


def t(key: str, **kw) -> str:
    """Testo nella lingua corrente (la chiave stessa se manca)."""
    entry = S.get(key)
    if entry is None:
        return key
    text = entry[_IDX[get_lang()]] if _IDX[get_lang()] < len(entry) else entry[0]
    return text.format(**kw) if kw else text


def n_tickers(n: int) -> str:
    """'1 ticker' / '3 tickers' ('1 titolo' / '3 titoli')."""
    return t("n.ticker" if n == 1 else "n.tickers", n=f"{n:,}")


def pick(value) -> str:
    """Per le etichette scritte come {"en": ..., "it": ...} (es. condizioni e parametri dei setup)."""
    if isinstance(value, dict):
        return value.get(get_lang()) or value.get(DEFAULT) or next(iter(value.values()), "")
    return value


# --------------------------------------------------------------------------- date
def fmt_date(iso) -> str:
    """'Dec 1, 2026' / '1 dic 2026'."""
    try:
        d = pd.Timestamp(iso)
        m = MONTHS[get_lang()][d.month - 1]
        return f"{m} {d.day}, {d.year}" if get_lang() == "en" else f"{d.day} {m} {d.year}"
    except Exception:
        return str(iso or "")


def fmt_ts(iso) -> str:
    """Data e ora brevi nel fuso italiano: 'Dec 1, 20:05' / '01/12 20:05'."""
    try:
        ts = pd.Timestamp(iso)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("Europe/Rome")
        if get_lang() == "en":
            return f"{MONTHS['en'][ts.month - 1]} {ts.day}, {ts:%H:%M}"
        return ts.strftime("%d/%m %H:%M")
    except Exception:
        return str(iso or "")[:16].replace("T", " ")


# --------------------------------------------------------------------------- preferenza salvata per utente
def load_lang(store) -> str | None:
    try:
        lang = json.loads(store.read_text(SETTINGS_PATH) or "{}").get("lang")
        return lang if lang in LANGS else None
    except Exception:
        return None


def save_lang(store, lang: str) -> None:
    try:
        cur = json.loads(store.read_text(SETTINGS_PATH) or "{}")
    except Exception:
        cur = {}
    cur["lang"] = lang
    store.write_text(SETTINGS_PATH, json.dumps(cur), "Lingua")
