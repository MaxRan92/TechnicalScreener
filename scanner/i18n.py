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
    "tf.5m": ("5 min", "5 min"),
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

    # ---------------------------------------------------------------- testata
    "hdr.prices_at": ("Prices as of", "Prezzi al"),
    "hdr.tagline": ("Lateral bases and breakouts · Yahoo Finance data", "Basi laterali e breakout · dati Yahoo Finance"),
    "hdr.alt": ("Chart falling below resistance", "Grafico in calo sotto la resistenza"),
    "hdr.scan_at": ("scan of {ts}", "scan delle {ts}"),

    # ---------------------------------------------------------------- schede
    "tab.scanner": ("Scanner", "Scanner"),
    "tab.watchlist": ("Watchlist", "Watchlist"),
    "tab.chart": ("Search", "Cerca"),
    "tab.saved": ("Saved charts", "Grafici salvati"),
    "tab.users": ("Users", "Utenti"),
    "tab.alerts": ("Alerts", "Alert"),
    "tab.training": ("Training", "Training"),
    "ch.div_bullish": ("Bullish RSI divergence: low {p1} on {d1} (RSI {r1}) → lower low {p2} on {d2} (RSI {r2}, higher).",
                       "Divergenza RSI rialzista: minimo {p1} il {d1} (RSI {r1}) → minimo più basso {p2} il {d2} (RSI {r2}, più alto)."),
    "ch.div_bearish": ("Bearish RSI divergence: high {p1} on {d1} (RSI {r1}) → higher high {p2} on {d2} (RSI {r2}, lower).",
                       "Divergenza RSI ribassista: massimo {p1} il {d1} (RSI {r1}) → massimo più alto {p2} il {d2} (RSI {r2}, più basso)."),
    "tab.leaderboard": ("Leaderboard", "Classifica"),
    "tab.systematic": ("Systematic", "Systematic"),
    "tr.resume": ("Resume session", "Riprendi sessione"),
    "tr.resume_title": ("…or resume a session", "…oppure riprendi una sessione"),
    "tr.resume_pick": ("Ended sessions", "Sessioni concluse"),
    "tr.resume_help": ("Reopens the session with its balance and trades: continue it in the Training tab.",
                       "Riapre la sessione con il suo saldo e i suoi trade: la continui nella scheda Training."),
    "tr.resume_busy": ("End the session in progress (“{n}”) first.", "Prima termina la sessione in corso («{n}»)."),
    "tr.resumed_msg": ("Session “{n}” resumed: you continue from its balance.",
                       "Sessione «{n}» ripresa: riparti dal suo saldo."),
    "tr.resumed_board": ("Session “{n}” resumed: continue it in the Training tab.",
                          "Sessione «{n}» ripresa: continuala nella scheda Training."),
    "tr.session_perf": ("Session performance", "Rendimento della sessione"),
    "tr.curves": ("Account curves", "Curve del conto"),
    "tr.k_avg_win": ("Avg win", "Vincita media"),
    "tr.k_avg_loss": ("Avg loss", "Perdita media"),
    "tr.k_best_tr": ("Best trade", "Trade migliore"),
    "tr.k_avg_size": ("Avg size", "Dimensione media"),
    "tr.ended_msg": ("Session “{n}” ended: you'll find it in the Leaderboard tab.",
                     "Sessione «{n}» conclusa: la trovi nella scheda Leaderboard."),
    "tr.section": ("Training", "Training"),
    "tr.no_archive": ("The training archive (daily prices since 1999) hasn't been built yet.",
                      "L'archivio per il training (prezzi giornalieri dal 1999) non è ancora stato creato."),
    "tr.build_remote": ("Build the archive on GitHub", "Crea l'archivio su GitHub"),
    "tr.build_started": ("Archive build started on GitHub: it takes 30–90 minutes the first time.",
                         "Creazione dell'archivio avviata su GitHub: la prima volta richiede 30–90 minuti."),
    "tr.building_remote": ("Building the training archive on GitHub…", "Creazione dell'archivio per il training su GitHub…"),
    "tr.remote_since": ("started {ts} · it runs on GitHub: you can close the page, then reload the app when it's done",
                        "avviato {ts} · gira su GitHub: puoi chiudere la pagina e ricaricare l'app quando ha finito"),
    "tr.ask_admin": ("Ask the administrator to build it.", "Chiedi all'amministratore di crearlo."),
    "tr.build_limit": ("Only the first N tickers (0 = all, for a quick test)", "Solo i primi N titoli (0 = tutti, per una prova veloce)"),
    "tr.build_local": ("Build the archive", "Crea l'archivio"),
    "tr.building": ("Downloading daily prices since 1999…", "Scarico dei prezzi giornalieri dal 1999…"),
    "tr.built": ("Archive ready", "Archivio pronto"),
    "tr.mode": ("Charts from", "Grafici da"),
    "tr.any": ("Any chart (few filters)", "Grafico qualsiasi (pochi filtri)"),
    "tr.years": ("Years", "Anni"),
    "tr.new": ("New chart", "Nuovo grafico"),
    "tr.min_price": ("Minimum price ($)", "Prezzo minimo ($)"),
    "tr.min_dvol": ("Min. average traded value ($M/day)", "Controvalore medio minimo ($M/giorno)"),
    "tr.searching": ("Looking for a chart…", "Cerco un grafico…"),
    "tr.not_found": ("No case found in the time available: try again, widen the years or relax the setup.",
                     "Nessun caso trovato nel tempo disponibile: riprova, allarga gli anni o allenta il setup."),
    "tr.start_hint": ("Press “New chart” to get the first chart of the session.",
                      "Premi «Nuovo grafico» per il primo grafico della sessione."),
    "tr.chart_n": ("Chart #{n}", "Grafico n. {n}"),
    "tr.journal": ("Trade journal", "Diario dei trade"),
    "tr.journal_empty": ("Your closed trades will appear here.", "Qui compariranno i trade chiusi."),
    "tr.filter": ("Setup", "Setup"),
    "tr.all": ("All", "Tutti"),
    "tr.k_n": ("Trades", "Trade"),
    "tr.k_win": ("Win rate", "Vincenti"),
    "tr.k_avg": ("Average R", "R medio"),
    "tr.k_tot": ("Total R", "R totale"),
    "tr.k_wl": ("Avg win / loss", "Media vinc. / perd."),
    "tr.k_days": ("Avg days held", "Giorni medi"),
    "tr.curve": ("Cumulative R", "R cumulato"),
    "tr.c_exit_date": ("Exit date", "Data uscita"),
    "tr.c_side": ("Side", "Lato"),
    "tr.c_type": ("Order", "Ordine"),
    "tr.c_entry": ("Entry", "Ingresso"),
    "tr.c_exit": ("Exit", "Uscita"),
    "tr.c_days": ("Days", "Giorni"),
    "tr.c_reason": ("Exit reason", "Motivo uscita"),
    "tr.c_case": ("Case date", "Data del caso"),
    "tr.prices_note": ("Entry and exit are in rescaled prices (close on the case date = 100). Results in R are "
                       "multiples of the initial risk (entry − initial stop).",
                       "Ingresso e uscita sono in prezzi riscalati (chiusura del giorno del caso = 100). I risultati in R "
                       "sono multipli del rischio iniziale (ingresso − stop iniziale)."),
    "tr.reset": ("Reset journal", "Azzera diario"),
    "tr.view": ("View", "Vista"),
    "tr.v_session": ("Session", "Sessione"),
    "tr.v_board": ("Leaderboard", "Classifica"),
    "tr.new_session": ("New training session", "Nuova sessione di training"),
    "tr.session_name": ("Session name", "Nome della sessione"),
    "tr.session_name_ph": ("optional, e.g. “Long base – patience on entries”", "facoltativo, es. «Long base – pazienza sugli ingressi»"),
    "tr.start_session": ("Start session", "Inizia sessione"),
    "tr.session_help": ("A session uses one setup (or any chart) and a $10,000 account. Each trade uses 10–100% of the "
                        "current balance. End the session when you want: it goes to the leaderboard.",
                        "Una sessione usa un solo setup (o grafici qualsiasi) e un conto da $10.000. Ogni trade usa dal 10% "
                        "al 100% del saldo del momento. Termina la sessione quando vuoi: finisce in classifica."),
    "tr.session": ("Session in progress", "Sessione in corso"),
    "tr.k_balance": ("Balance", "Saldo"),
    "tr.k_return": ("Return", "Rendimento"),
    "tr.k_dd": ("Max drawdown", "Drawdown max"),
    "tr.k_pf": ("Profit factor", "Profit factor"),
    "tr.end_session": ("End session", "Termina sessione"),
    "tr.session_note": ("Notes (what worked, what to improve)", "Note (cosa ha funzionato, cosa migliorare)"),
    "tr.end_confirm": ("End and add to the leaderboard", "Termina e metti in classifica"),
    "tr.session_trades": ("Trades in this session", "Trade di questa sessione"),
    "tr.c_size": ("Size", "Dimensione"),
    "tr.c_pnl": ("P&L ($)", "P&L ($)"),
    "tr.c_balance": ("Balance after", "Saldo dopo"),
    "tr.c_session": ("Session", "Sessione"),
    "tr.c_date": ("Started", "Inizio"),
    "tr.board_empty": ("No sessions yet: start one from the Session view.", "Ancora nessuna sessione: iniziane una dalla vista Sessione."),
    "tr.setup_stats": ("Statistics · {s}", "Statistiche · {s}"),
    "tr.k_sessions": ("Sessions ended", "Sessioni concluse"),
    "tr.k_avg_ret": ("Avg session return", "Rendimento medio"),
    "tr.k_best_ret": ("Best session", "Sessione migliore"),
    "tr.k_worst_ret": ("Worst session", "Sessione peggiore"),
    "tr.k_pos": ("Sessions in profit", "Sessioni in utile"),
    "tr.k_avg_trade": ("Avg trade", "Trade medio"),
    "tr.no_ended": ("No ended sessions for this selection yet.", "Ancora nessuna sessione conclusa per questa selezione."),
    "tr.leaderboard": ("Leaderboard", "Classifica"),
    "tr.in_progress": ("in progress", "in corso"),
    "tr.board_hint": ("Click a session to see its trades.", "Clicca una sessione per vederne i trade."),
    "tr.best_trades": ("Best trades (by % return)", "Migliori trade (per rendimento %)"),
    "tr.detail": ("Session · {n}", "Sessione · {n}"),
    "tr.delete_session": ("Delete session", "Elimina sessione"),
    "tr.delete_session_q": ("Delete this session and its trades?", "Eliminare questa sessione e i suoi trade?"),
    "tr.review": ("Review", "Revisione"),
    "tr.review_title": ("Review · {sym} · case of {d}", "Revisione · {sym} · caso del {d}"),
    "tr.review_missing": ("This ticker is no longer in the archive.", "Questo titolo non è più nell'archivio."),
    "tr.journal_hint": ("Click a row to review the trade on its chart (real prices).",
                        "Clicca una riga per rivedere il trade sul suo grafico (prezzi veri)."),
    "tr.reset_q": ("Delete all trades in the journal?", "Eliminare tutti i trade del diario?"),
    "tr.reset_ok": ("Delete", "Elimina"),
    "tr.archive_info": ("Archive: {n} tickers, daily prices since 1999 · built {ts}.",
                        "Archivio: {n} titoli, prezzi giornalieri dal 1999 · creato {ts}."),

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
    "sb.unsaved": ("Unsaved changes: the Scanner uses them, the email alert uses the saved version.",
                   "Modifiche non salvate: lo Scanner le usa, la mail di alert usa la versione salvata."),
    "sb.duplicate": ("Duplicate", "Duplica"),
    "sb.copy": (" (copy)", " (copia)"),
    "sb.download": ("Download setups.yaml", "Scarica setups.yaml"),

    "sb.signed_in_plain": ("Signed in as {email}", "Accesso come {email}"),

    # ---------------------------------------------------------------- setup library (Scanner)
    "lib.bar": ("Setup library  ·  {n} setups  ·  open: {name}", "Setup library  ·  {n} setup  ·  aperto: {name}"),
    "lib.run_all": ("Run all", "Esegui tutti"),
    "lib.run_all_help": ("Runs every saved setup on the current prices", "Esegue tutti i setup salvati sui prezzi attuali"),
    "lib.new": ("New setup", "Nuovo setup"),
    "lib.new_sub": ("Start from scratch or duplicate the open setup", "Parti da zero o duplica il setup aperto"),
    "lib.blank": ("Blank", "Vuoto"),
    "lib.new_name": ("New setup", "Nuovo setup"),
    "lib.stats": ("Last run {ts} · {n} tickers", "Ultima esecuzione {ts} · {n} titoli"),
    "lib.new_n": ("{n} new", "{n} nuovi"),
    "lib.not_run": ("Not run yet", "Non ancora eseguito"),
    "lib.open": ("Open", "Apri"),
    "lib.opened": ("Open now", "Aperto"),
    "lib.edit": ("Edit parameters", "Modifica parametri"),
    "lib.delete": ("Delete", "Elimina"),
    "lib.delete_q": ("Delete the setup “{name}”?", "Eliminare il setup «{name}»?"),
    "lib.delete_ok": ("Confirm deletion", "Conferma eliminazione"),
    "lib.run": ("Run on current data", "Esegui sui dati attuali"),
    "lib.in_run_all": ("Include in Run all", "Includi in Esegui tutti"),
    "lib.description": ("Description", "Descrizione"),
    "lib.need_name": ("Give the setup a name.", "Dai un nome al setup."),
    "lib.name_taken": ("A setup called “{name}” already exists.", "Esiste già un setup chiamato «{name}»."),
    "lib.cancel": ("Cancel", "Annulla"),
    "lib.negate": ("NOT – exclude stocks that meet this condition", "NON – escludi i titoli che rispettano questa condizione"),
    "lib.negate_help": ("Turns the condition around: e.g. “Fast above slow” with NOT keeps only stocks whose fast average is not above the slow one.",
                        "Rovescia la condizione: es. «Veloce sopra la lenta» con NON tiene solo i titoli la cui media veloce non è sopra la lenta."),
    "lib.from_template": ("From a template", "Da un modello"),
    "lib.illustration": ("Illustration of the pattern, not a real chart.", "Illustrazione del pattern, non un grafico reale."),
    "lib.press_run": ("Press “Run on current data” to run this setup on the latest prices.",
                      "Premi «Esegui sui dati attuali» per eseguire questo setup sugli ultimi prezzi."),

    # ---------------------------------------------------------------- grafico (dashboard)
    "chart.prefs_err": ("Indicator settings not saved: {e}", "Preferenze indicatori non salvate: {e}"),
    "chart.updated": ("Saved chart updated", "Grafico salvato aggiornato"),
    "chart.drawings_saved": ("{sym} drawings saved", "Disegni di {sym} salvati"),
    "chart.added_gallery": ("Added to Saved charts", "Aggiunto a Grafici salvati"),
    "chart.save_err": ("Save failed: {e}", "Errore nel salvataggio: {e}"),
    "chart.sub": ("{tf} · {d} · close {c}", "{tf} · {d} · chiusura {c}"),
    "chart.sub_live": ("{tf} · {ts} · {c}", "{tf} · {ts} · {c}"),
    "chart.no_intraday": ("Intraday data not available right now: showing daily",
                          "Dati intraday non disponibili ora: mostro il giornaliero"),
    "ov.res": ("Resistance", "Resistenza"),
    "ov.sup": ("Support", "Supporto"),
    "ov.target": ("Target", "Target"),

    # ---------------------------------------------------------------- watchlist
    "wl.added": ("{sym} added to the watchlist", "{sym} aggiunto alla watchlist"),
    "wl.removed": ("{sym} removed from the watchlist", "{sym} rimosso dalla watchlist"),
    "wl.already": ("{sym} is already in the watchlist", "{sym} è già in watchlist"),
    "wl.search_ph": ("Search by name or ticker to add", "Cerca per nome o ticker da aggiungere"),
    "wl.search_label": ("Add a ticker", "Aggiungi un titolo"),
    "wl.text_label": ("Add a ticker (symbol)", "Aggiungi un titolo (ticker)"),
    "wl.add_btn": ("Add", "Aggiungi"),
    "wl.empty": ("The watchlist is empty. Add tickers here, from the results or from the “Search” tab.",
                 "La watchlist è vuota. Aggiungi titoli da qui, dai risultati o dalla scheda «Cerca»."),
    "wl.section": ("Watchlist  ·  {n}", "Watchlist  ·  {n}"),

    # ---------------------------------------------------------------- scanner: riga dei comandi
    "ctl.update_db": ("Update price database", "Aggiorna database prezzi"),
    "ctl.create_db": ("Create price database", "Crea database prezzi"),
    "ctl.options": ("Options", "Opzioni"),
    "ctl.db": ("Price database", "Database prezzi"),
    "ctl.last_update": ("Last update {ts}", "Ultimo aggiornamento {ts}"),
    "ctl.auto_help": ("Prices update automatically every evening (Mon–Fri) after the US close",
                      "I prezzi si aggiornano da soli ogni sera (lun–ven) dopo la chiusura USA"),
    "ctl.db_empty": ("Empty: first download 10–20 min", "Vuoto: primo scarico 10–20 min"),
    "ctl.db_not_ready": ("Not available yet", "Non ancora disponibile"),
    "ctl.stats": ("{n}  ·  {rows}  ·  {mb} MB", "{n}  ·  {rows}  ·  {mb} MB"),
    "ctl.rebuild_sure": ("Yes, delete the database and download everything again",
                         "Sì, cancella il database e riscarica tutto"),
    "ctl.run_info": ("Last automatic run: {state}, started {ts} · [details on GitHub]({url})",
                     "Ultimo aggiornamento automatico: {state}, avviato il {ts} · [dettagli su GitHub]({url})"),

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
    "run.completed": ("completed", "completato"),
    "run.failed": ("failed", "fallito"),
    "run.cancelled": ("cancelled", "annullato"),
    "run.finished": ("finished", "terminato"),
    "run.in_progress": ("in progress", "in corso"),
    "db.remote_running": ("Updating the price database on GitHub…", "Aggiornamento del database prezzi su GitHub…"),
    "db.remote_since": ("started {ts} · the page refreshes by itself when it's done",
                        "avviato {ts} · la pagina si aggiorna da sola a fine lavoro"),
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
    "res.none": ("No ticker meets the criteria of this setup.", "Nessun titolo soddisfa i criteri di questo setup."),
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
    "sv.empty": ("No saved charts yet. Open a chart, draw on it and press “Save to gallery” at the top right of the chart.",
                 "Nessun grafico salvato. Apri un grafico, disegna e premi «Salva in galleria» in alto a destra del grafico."),
    "sv.filter": ("Filter by ticker or note", "Filtra per ticker o nota"),
    "sv.section": ("Saved charts  ·  {n}", "Grafici salvati  ·  {n}"),
    "sv.open": ("Open", "Apri"),
    "sv.delete": ("Delete", "Elimina"),
    "sv.delete_q": ("Delete the {sym} chart?", "Eliminare il grafico di {sym}?"),
    "sv.delete_ok": ("Confirm deletion", "Conferma eliminazione"),

    # ---------------------------------------------------------------- alert via email
    "al.send_empty10": ('Send the email even when none of the 10 is new', 'Invia la mail anche se nessuno dei 10 è nuovo'),
    "al.active": ('Active', 'Attivo'),
    "al.alert_n": ('Alert {n}', 'Alert {n}'),
    "al.untitled": ('no setup', 'nessun setup'),
    "al.mode": ('Content', 'Contenuto'),
    "al.m_new": ('Only the new tickers of the day', 'Solo i nuovi titoli del giorno'),
    "al.m_last10": ('Latest 10 signals (new ones marked NEW)', 'Ultimi 10 segnali (i nuovi con NEW)'),
    "al.time": ('Send at', 'Invia alle'),
    "al.t_close": ('After the US close (~22:05)', 'Dopo la chiusura USA (~22:05)'),
    "al.t_hour": ('{h} (Italian time)', '{h} (ora italiana)'),
    "al.delete": ('Delete', 'Elimina'),
    "al.add": ('＋ Add alert', '＋ Aggiungi alert'),
    "al.none": ('No alerts yet: press “Add alert”.', 'Ancora nessun alert: premi «Aggiungi alert».'),
    "al.unsaved_list": ('You have unsaved changes: press “Save alerts”.', 'Ci sono modifiche non salvate: premi «Salva alert».'),
    "al.summary": ('{n} active alert(s).', '{n} alert attivi.'),
    "al.bad_email_n": ("Alert {n}: enter at least one valid email address (or switch the alert off).",
                       "Alert {n}: inserisci almeno un indirizzo email valido (o disattiva l'alert)."),
    "al.section": ('Email alerts', 'Alert via email'),
    "al.enabled": ("Send me the daily email", "Inviami la mail ogni giorno"),
    "al.email": ("Email addresses (separate them with commas)", "Indirizzi email (separati da virgola)"),
    "al.setup": ("Screener (saved setup)", "Screener (setup salvato)"),
    "al.send_empty": ('Send the email also when there are no new tickers', 'Invia la mail anche quando non ci sono titoli nuovi'),
    "al.save": ('Save alerts', 'Salva alert'),
    "al.saved": ('Alerts saved', 'Alert salvati'),
    "al.preview": ('Preview', 'Anteprima'),
    "al.test": ('Send test', 'Invia prova'),
    "al.test_sent": ("Test email sent to {email}", "Mail di prova inviata a {email}"),
    "al.bad_some": ("Not valid: {bad}", "Non validi: {bad}"),
    "al.test_err": ("Email not sent: {e}", "Mail non inviata: {e}"),
    "al.bad_email": ("Enter a valid email address.", "Inserisci un indirizzo email valido."),
    "al.no_prices": ("The price database is not available yet.", "Il database prezzi non è ancora disponibile."),
    "al.computing": ("Running the screener…", "Eseguo lo screener…"),
    "al.how": ('Set up as many alerts as you like. Each one uses a saved setup, sends either only the tickers that entered the screener in the last session or the latest 10 signals (new ones marked NEW in green), and goes out right after the US close (~22:05 Italian time) or at a time of your choice, on trading days. Alerts use the setups as saved in the Setup library.', "Puoi impostare quanti alert vuoi. Ognuno usa un setup salvato, invia solo i titoli entrati nello screener nell'ultima seduta oppure gli ultimi 10 segnali (quelli nuovi con l'etichetta verde NEW), e parte subito dopo la chiusura USA (~22:05 ora italiana) o all'ora che scegli, nei giorni di borsa. Gli alert usano i setup come sono salvati nella Setup library."),
    "al.uses_saved": ("The alert uses the setup as saved in the left panel (press Save there after changing it).",
                      "L'alert usa il setup così come è salvato nel pannello a sinistra (premi Save lì dopo averlo modificato)."),
    "al.status_on": ("Active: next email after the next US close, to {email}.",
                     "Attivo: prossima mail dopo la prossima chiusura USA, a {email}."),
    "al.status_off": ("Not active.", "Non attivo."),
    "al.local": ("Local version: the automatic evening email is sent by the online version (GitHub Actions). "
                 "Here you can preview it and send a test.",
                 "Versione locale: la mail automatica della sera la invia la versione online (GitHub Actions). "
                 "Qui puoi vederne l'anteprima e mandare una prova."),
    "al.no_smtp": ("Test emails need the [smtp] section in the app secrets.",
                   "Per le mail di prova serve la sezione [smtp] nei secrets dell'app."),
    "al.preview_of": ("Preview · prices as of {d}", "Anteprima · prezzi al {d}"),
    "al.unsaved": ("This setup has unsaved changes in the left panel: the Scanner uses them, the email uses the "
                   "saved version, so the two lists can differ. Press Save in the left panel to align them.",
                   "Questo setup ha modifiche non salvate nel pannello a sinistra: lo Scanner le usa, la mail usa la "
                   "versione salvata, quindi le due liste possono differire. Premi Save nel pannello per allinearle."),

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
    # ---------------------------------------------------------------- systematic
    "sy.section": ("Systematic · backtest a trading system", "Systematic · backtest di un trading system"),
    "sy.cap": ("Pick a setup, define entry and exit rules: every time the setup fired in the history archive (since 1999) "
               "a trade is simulated, as if you had run the scanner every evening and followed the rules.",
               "Scegli un setup e le regole di ingresso e uscita: ogni volta che il setup si è acceso nell'archivio storico "
               "(dal 1999) viene simulato un trade, come se avessi eseguito lo scanner ogni sera seguendo le regole."),
    "sy.s1": ("1 · Setup and historical signals", "1 · Setup e segnali storici"),
    "sy.s2": ("2 · Trade rules", "2 · Regole del trade"),
    "sy.s3": ("3 · Sample", "3 · Campione"),
    "sy.s4": ("4 · Portfolio (equity curve)", "4 · Portafoglio (curva del capitale)"),
    "sy.setup": ("Setup", "Setup"),
    "sy.freq_D": ("Signal checked at every daily close (the day the setup switches on).",
                  "Segnale controllato a ogni chiusura giornaliera (il giorno in cui il setup si accende)."),
    "sy.freq_W": ("Weekly setup: signal checked at every weekly close (the week the setup switches on).",
                  "Setup settimanale: segnale controllato a ogni chiusura settimanale (la settimana in cui si accende)."),
    "sy.bias": ("The archive holds all the US stocks listed today, of any size: companies delisted in the past "
                "(bankruptcies, takeovers) are missing, so long systems still look somewhat better than reality "
                "(survivorship bias). Market cap filters are ignored: there is no market cap history.",
                "L'archivio contiene tutte le azioni USA quotate oggi, di qualsiasi dimensione: mancano le società uscite "
                "dal listino in passato (fallimenti, acquisizioni), quindi i sistemi long sembrano ancora un po' migliori "
                "della realtà (survivorship bias). I filtri di capitalizzazione sono ignorati: non c'è lo storico della "
                "capitalizzazione."),
    "sy.scan_btn": ("Scan the whole archive for this setup", "Cerca i segnali di questo setup in tutto l'archivio"),
    "sy.scan_hint": ("The setup is evaluated on every stock, day by day, since 1999. It runs in the background "
                     "(usually 10–60 minutes): you can keep using the app, and partial results appear as it goes. "
                     "It is done once per setup: if you change its conditions, the signals have to be searched again.",
                     "Il setup viene valutato su ogni titolo, giorno per giorno, dal 1999. Gira in background (di solito "
                     "10–60 minuti): puoi continuare a usare l'app e i risultati parziali compaiono man mano. Si fa una "
                     "volta per setup: se ne cambi le condizioni, i segnali vanno cercati di nuovo."),
    "sy.running": ("Searching the signals in the history · {done} of {total} stocks ({pct}) · {n} signals",
                   "Ricerca dei segnali nello storico · {done} di {total} titoli ({pct}) · {n} segnali"),
    "sy.rebuilding": ("Restoring the saved signals · {done} of {total} stocks ({pct})",
                      "Ripristino dei segnali salvati · {done} di {total} titoli ({pct})"),
    "sy.eta": ("about {m} min left · you can keep using the app", "circa {m} min alla fine · puoi continuare a usare l'app"),
    "sy.eta_start": ("starting… · you can keep using the app", "avvio… · puoi continuare a usare l'app"),
    "sy.stop": ("Stop", "Ferma"),
    "sy.resume": ("Resume the search", "Riprendi la ricerca"),
    "sy.rescan": ("Search again", "Cerca di nuovo"),
    "sy.partial": ("Partial results: {done} of {total} stocks searched, in random order (a random subset of the archive), "
                   "{n} signals so far.", "Risultati parziali: {done} di {total} titoli esaminati, in ordine casuale "
                   "(un sottoinsieme casuale dell'archivio), {n} segnali finora."),
    "sy.ready": ("{n} signals on {s} stocks · searched on {d}", "{n} segnali su {s} titoli · cercati il {d}"),
    "sy.stale": ("The history archive has been updated since: search again to include the latest weeks.",
                 "L'archivio storico è stato aggiornato da allora: cerca di nuovo per includere le ultime settimane."),
    "sy.too_many": ("More than {n} signals: the setup fires too often to be a trading signal. Add conditions or tighten them.",
                    "Più di {n} segnali: il setup si accende troppo spesso per essere un segnale di trading. Aggiungi "
                    "condizioni o rendile più strette."),
    "sy.error": ("The search stopped with an error: {e}", "La ricerca si è fermata per un errore: {e}"),
    "sy.other_job": ("Another search is running ({name}). One at a time: wait for it to finish or stop it.",
                     "È in corso un'altra ricerca ({name}). Una alla volta: aspetta che finisca o fermala."),
    "sy.stop_other": ("Stop the other search", "Ferma l'altra ricerca"),
    "sy.direction": ("Direction", "Direzione"),
    "sy.long": ("Long", "Long"),
    "sy.short": ("Short", "Short"),
    "sy.entry": ("Entry", "Ingresso"),
    "sy.e_open": ("Next day's open", "Apertura del giorno dopo"),
    "sy.e_close": ("Signal day's close", "Chiusura del giorno del segnale"),
    "sy.e_stop": ("Break of the signal bar (stop order)", "Rottura della barra del segnale (ordine stop)"),
    "sy.entry_valid": ("Order valid for (days)", "Ordine valido per (giorni)"),
    "sy.sl": ("Stop loss", "Stop loss"),
    "sy.tp": ("Take profit", "Take profit"),
    "sy.trail": ("Trailing stop", "Trailing stop"),
    "sy.time": ("Close after", "Chiudi dopo"),
    "sy.none": ("None", "Nessuno"),
    "sy.sl_pct": ("% from entry", "% dall'ingresso"),
    "sy.sl_atr": ("ATR multiple (14 days)", "Multiplo di ATR (14 giorni)"),
    "sy.sl_low": ("Beyond the low/high of the last N days", "Oltre il minimo/massimo degli ultimi N giorni"),
    "sy.tp_pct": ("% from entry", "% dall'ingresso"),
    "sy.tp_r": ("Multiple of the risk (R)", "Multiplo del rischio (R)"),
    "sy.tp_atr": ("ATR multiple (14 days)", "Multiplo di ATR (14 giorni)"),
    "sy.tr_pct": ("% from the best price", "% dal prezzo migliore"),
    "sy.tr_atr": ("ATR multiple from the best price", "Multiplo di ATR dal prezzo migliore"),
    "sy.t_none": ("No time limit", "Nessun limite"),
    "sy.t_d": ("Days", "Giorni"),
    "sy.t_w": ("Weeks", "Settimane"),
    "sy.v_pct": ("%", "%"),
    "sy.v_atr": ("× ATR", "× ATR"),
    "sy.v_low": ("Days", "Giorni"),
    "sy.v_r": ("R", "R"),
    "sy.v_time": ("How many", "Quanti"),
    "sy.cost": ("Costs per side (%)", "Costi per lato (%)"),
    "sy.cost_help": ("Commission and slippage, paid on entry and on exit.", "Commissioni e slippage, pagati in ingresso e in uscita."),
    "sy.one": ("One position per stock at a time", "Una posizione per titolo alla volta"),
    "sy.one_help": ("A new signal on a stock already in a trade is ignored.", "Un nuovo segnale su un titolo già in posizione viene ignorato."),
    "sy.horizon_note": ("Trades still open after one year (260 sessions) are closed at that close.",
                        "I trade ancora aperti dopo un anno (260 sedute) vengono chiusi a quella chiusura."),
    "sy.from": ("From", "Dal"),
    "sy.to": ("To", "Al"),
    "sy.mode": ("Trades", "Trade"),
    "sy.m_all": ("All signals in the period", "Tutti i segnali del periodo"),
    "sy.m_random": ("N random signals", "N segnali a caso"),
    "sy.n": ("Number of trades (N)", "Numero di trade (N)"),
    "sy.redraw": ("New random draw", "Nuova estrazione"),
    "sy.capital": ("Starting capital ($)", "Capitale iniziale ($)"),
    "sy.maxpos": ("Max open positions", "Posizioni aperte al massimo"),
    "sy.size": ("Size per trade (% of capital)", "Dimensione per trade (% del capitale)"),
    "sy.leverage": ("Size × max positions = {x:.0%} of the capital: leverage.", "Dimensione × posizioni = {x:.0%} del capitale: leva."),
    "sy.port_help": ("Trades are taken in date order (signals of the same day in random order), each with that share "
                     "of the capital at the time; when the positions are all in use the new signals are skipped. Compounding.",
                     "I trade vengono presi in ordine di data (i segnali dello stesso giorno in ordine casuale), ciascuno con "
                     "quella quota del capitale del momento; quando le posizioni sono tutte occupate i nuovi segnali vengono "
                     "saltati. Interesse composto."),
    "sy.no_signals": ("No signals in this period.", "Nessun segnale in questo periodo."),
    "sy.results": ("Results", "Risultati"),
    "sy.summary": ("{n} trades on {s} stocks · {a} → {b}", "{n} trade su {s} titoli · {a} → {b}"),
    "sy.summary_extra": ("{d} signals ignored because the stock was already in a trade", "{d} segnali ignorati perché il titolo era già in posizione"),
    "sy.summary_noentry": ("{n} orders not filled", "{n} ordini non eseguiti"),
    "sy.summary_open": ("{n} trades still open (not in the statistics)", "{n} trade ancora aperti (esclusi dalle statistiche)"),
    "sy.k_trades": ("Trades", "Trade"),
    "sy.k_win": ("Win rate", "Vincenti"),
    "sy.k_mean": ("Avg return", "Rendimento medio"),
    "sy.k_median": ("Median return", "Rendimento mediano"),
    "sy.k_pf": ("Profit factor", "Profit factor"),
    "sy.k_r": ("Avg R", "R medio"),
    "sy.k_avg_win": ("Avg win", "Vincita media"),
    "sy.k_avg_loss": ("Avg loss", "Perdita media"),
    "sy.k_payoff": ("Win / loss ratio", "Rapporto vinc./perd."),
    "sy.k_days": ("Avg days held", "Giorni medi"),
    "sy.k_best": ("Best trade", "Trade migliore"),
    "sy.k_worst": ("Worst trade", "Trade peggiore"),
    "sy.k_final": ("Final capital", "Capitale finale"),
    "sy.k_cagr": ("CAGR", "CAGR"),
    "sy.k_dd": ("Max drawdown", "Drawdown max"),
    "sy.k_taken": ("Trades taken", "Trade presi"),
    "sy.k_streak": ("Max losing streak", "Perdite consecutive max"),
    "sy.k_t": ("t-stat", "t-stat"),
    "sy.k_work": ("Capital at work (avg)", "Capitale al lavoro (media)"),
    "sy.work_help": ("Average share of the capital invested in open positions, weighted by time, from the first entry "
                     "to the last exit. The rest sits in cash.",
                     "Quota media del capitale investita in posizioni aperte, pesata sul tempo, dal primo ingresso "
                     "all'ultima uscita. Il resto resta in liquidità."),
    "sy.ax_work": ("At work", "Al lavoro"),
    "sy.mc_same": ("All the {n} portfolios came out identical: there were always enough free positions for the signals "
                   "of the same day, so the order never mattered.",
                   "I {n} portafogli sono venuti tutti identici: le posizioni libere sono sempre bastate per i segnali "
                   "dello stesso giorno, quindi l'ordine non ha mai contato."),
    "sy.mc_title": ("Monte Carlo · {n} portfolios", "Monte Carlo · {n} portafogli"),
    "sy.mc_cap": ("When more signals arrive the same day than there are free positions, which ones get in is chance. "
                  "The portfolio is rebuilt {n} times with a different random order of those signals "
                  "({t} of the trades share their entry day with others). Teal line: one of them; light band: 90% of the "
                  "portfolios; darker band: the middle 50%. A wide band means the result depends a lot on luck: "
                  "more positions, smaller, make it narrower.",
                  "Quando lo stesso giorno arrivano più segnali delle posizioni libere, quali entrano è un caso. Il "
                  "portafoglio viene rifatto {n} volte con un ordine casuale diverso di quei segnali ({t} dei trade "
                  "hanno lo stesso giorno di ingresso di altri). Linea verde: uno di questi; fascia chiara: il 90% dei "
                  "portafogli; fascia scura: il 50% centrale. Una fascia larga vuol dire che il risultato dipende molto "
                  "dalla fortuna: più posizioni, più piccole, la restringono."),
    "sy.band_legend": ("Line: the portfolio · shaded area: Monte Carlo, {n} portfolios with a different random order of the "
                       "signals of the same day (light = 90% of them, dark = the middle 50%).",
                       "Linea: il portafoglio · area ombreggiata: Monte Carlo, {n} portafogli con un ordine casuale diverso dei "
                       "segnali dello stesso giorno (chiara = il 90%, scura = il 50% centrale)."),
    "sy.mc_final": ("Final capital · median", "Capitale finale · mediana"),
    "sy.mc_cagr": ("CAGR · median", "CAGR · mediana"),
    "sy.mc_cagr_rng": ("CAGR · 5th–95th pct", "CAGR · 5°–95° pct"),
    "sy.mc_dd": ("Max drawdown · median", "Drawdown max · mediana"),
    "sy.mc_dd_worst": ("Max drawdown · worst 5%", "Drawdown max · peggior 5%"),
    "sy.mc_work": ("Capital at work · median", "Capitale al lavoro · mediana"),
    "sy.edge": ("**Random entries, same rules and period:** avg {m}, win rate {w} → the setup adds **{e}** per trade "
                "and **{ew}** of win rate.",
                "**Ingressi a caso, stesse regole e periodo:** media {m}, vincenti {w} → il setup aggiunge **{e}** per "
                "trade e **{ew}** di vincenti."),
    "sy.signif": ("95% confidence interval of the average return: {lo} to {hi} · t-stat {t} · {verdict}",
                  "Intervallo di confidenza al 95% del rendimento medio: da {lo} a {hi} · t-stat {t} · {verdict}"),
    "sy.sig_yes": ("the average is significantly different from zero", "la media è significativamente diversa da zero"),
    "sy.sig_no": ("not significant: it could be chance", "non significativa: potrebbe essere un caso"),
    "sy.few": ("Few trades: statistics are unreliable below ~30 trades.", "Pochi trade: sotto i ~30 trade le statistiche non sono affidabili."),
    "sy.t_dist": ("Distribution", "Distribuzione"),
    "sy.t_equity": ("Equity curve", "Curva del capitale"),
    "sy.t_drift": ("After the signal", "Dopo il segnale"),
    "sy.t_years": ("By year", "Per anno"),
    "sy.t_exits": ("Exits and excursions", "Uscite ed escursioni"),
    "sy.t_opt": ("Optimizer", "Ottimizzatore"),
    "sy.t_trades": ("Trades", "Trade"),
    "sy.ax_ret": ("Return per trade (%)", "Rendimento per trade (%)"),
    "sy.ax_n": ("Trades", "Trade"),
    "sy.ax_equity": ("Capital ($)", "Capitale ($)"),
    "sy.ax_dd": ("Drawdown", "Drawdown"),
    "sy.ax_bars": ("Sessions after the signal", "Sedute dopo il segnale"),
    "sy.ax_move": ("Price change from the signal close", "Variazione dalla chiusura del segnale"),
    "sy.ax_year": ("Year", "Anno"),
    "sy.ax_avg": ("Avg return", "Rendimento medio"),
    "sy.ax_mae": ("Worst move against the trade (MAE, %)", "Movimento peggiore contro il trade (MAE, %)"),
    "sy.pctiles": ("Percentiles: 5th {p5} · 25th {p25} · median {p50} · 75th {p75} · 95th {p95}",
                   "Percentili: 5° {p5} · 25° {p25} · mediana {p50} · 75° {p75} · 95° {p95}"),
    "sy.mean_lbl": ("mean", "media"),
    "sy.median_lbl": ("median", "mediana"),
    "sy.drift_cap": ("Average path of the price after the signal, whatever the exit rules (event study): teal = mean, "
                     "white = median, band = 25th–75th percentile, grey = random entries. A line above the grey one is the "
                     "edge of the setup; where it flattens is a natural holding period.",
                     "Andamento medio del prezzo dopo il segnale, a prescindere dalle regole di uscita (event study): verde "
                     "= media, bianco = mediana, fascia = 25°–75° percentile, grigio = ingressi a caso. Una linea sopra quella "
                     "grigia è il vantaggio del setup; dove si appiattisce è una durata naturale del trade."),
    "sy.drift_cap_bench": ("Amber dotted line: the S&P 500 (SPY) on the same days as the signals.",
                           "Linea arancione tratteggiata: l'S&P 500 (SPY) negli stessi giorni dei segnali."),
    "sy.a_sig": ("Setup signals", "Segnali del setup"),
    "sy.a_ctrl": ("Random entries", "Ingressi a caso"),
    "sy.a_bench_sig": ("S&P 500 · same days as the signals", "S&P 500 · stessi giorni dei segnali"),
    "sy.a_bench_ctrl": ("S&P 500 · same days as the random entries", "S&P 500 · stessi giorni degli ingressi a caso"),
    "sy.a_mean_h": ("Mean {h}", "Media {h}"),
    "sy.a_median": ("Median 120", "Mediana 120"),
    "sy.a_trim": ("Mean 120 without extremes", "Media 120 senza estremi"),
    "sy.a_up": ("% up at 120", "% in rialzo a 120"),
    "sy.a_move": ("Move at 120", "Variazione a 120"),
    "sy.a_date": ("Date", "Data"),
    "sy.a_cap": ("Price change after 20, 60 and 120 sessions, without exit rules. \"Without extremes\" leaves out the 1% "
                 "most extreme moves on each side. Reading it: random entries vs the S&P 500 on the same days shows how much "
                 "the archive itself adds (if they are far apart, the archive favours the stocks that went up, or a few extreme "
                 "moves weigh a lot); signals vs the S&P 500 on the same days separates the choice of the stock from the "
                 "moment of the market.",
                 "Variazione del prezzo dopo 20, 60 e 120 sedute, senza regole di uscita. «Senza estremi» esclude l'1% dei "
                 "movimenti più estremi per lato. Come leggerla: ingressi a caso contro S&P 500 negli stessi giorni mostra "
                 "quanto aggiunge l'archivio da solo (se sono molto distanti, l'archivio favorisce i titoli saliti, oppure "
                 "pochi movimenti estremi pesano molto); segnali contro S&P 500 negli stessi giorni separa la scelta del "
                 "titolo dal momento del mercato."),
    "sy.a_no_bench": ("S&P 500 comparison not available: SPY is not in the archive and Yahoo did not answer. Try again later.",
                      "Confronto con l'S&P 500 non disponibile: SPY non è nell'archivio e Yahoo non ha risposto. Riprova più tardi."),
    "sy.a_ext": ("Largest moves at 120 sessions (check for data errors)", "Movimenti più grandi a 120 sedute (controllo errori nei dati)"),
    "sy.a_ext_cap": ("The 6 largest rises and falls. A move of several hundred % can be real (a takeover, a biotech) or a "
                     "data error (a split not adjusted by Yahoo): open the chart of the stock to check.",
                     "I 6 rialzi e i 6 ribassi più grandi. Un movimento di alcune centinaia di % può essere vero (un'acquisizione, "
                     "una biotech) o un errore nei dati (uno split non rettificato da Yahoo): apri il grafico del titolo per "
                     "controllare."),
    "sy.equity_cap": ("Capital {c} → {f} ({r}) in {y} years · CAGR {g} · max drawdown {d} · capital at work {w} on average · "
                      "{k} trades taken, {s} skipped (positions full)",
                      "Capitale {c} → {f} ({r}) in {y} anni · CAGR {g} · drawdown max {d} · capitale al lavoro in media {w} · "
                      "{k} trade presi, {s} saltati (posizioni piene)"),
    "sy.mae_win": ("90% of the winning trades never went more than **{x}** against the entry: a tighter stop would cut winners.",
                   "Il 90% dei trade vincenti non è mai andato più del **{x}** contro l'ingresso: uno stop più stretto taglierebbe i vincenti."),
    "sy.mfe_loss": ("Half of the losing trades were up at least **{x}** at some point: a target or a trailing stop could save some of them.",
                    "Metà dei trade perdenti è stata in guadagno di almeno **{x}** a un certo punto: un target o un trailing stop potrebbe salvarne una parte."),
    "sy.reasons": ("Exits", "Uscite"),
    "sy.r_SL": ("Stop loss", "Stop loss"),
    "sy.r_TP": ("Take profit", "Take profit"),
    "sy.r_Trail": ("Trailing stop", "Trailing stop"),
    "sy.r_Time": ("Time", "Tempo"),
    "sy.r_Horizon": ("1 year", "1 anno"),
    "sy.r_Open": ("Still open", "Ancora aperto"),
    "sy.opt_cap": ("Same setup and rules, many stop loss × take profit pairs (on up to 4,000 trades of the sample). "
                   "Useful to see how robust the result is: an isolated hot cell is usually luck (overfitting), "
                   "a wide area of similar values is more trustworthy.",
                   "Stesso setup e stesse regole, tante coppie stop loss × take profit (su al massimo 4.000 trade del "
                   "campione). Serve a vedere quanto è robusto il risultato: una cella isolata molto buona di solito è "
                   "fortuna (overfitting), un'ampia zona di valori simili è più affidabile."),
    "sy.opt_tp": ("Take profit in", "Take profit in"),
    "sy.opt_metric": ("Measure", "Misura"),
    "sy.opt_run": ("Run the optimizer", "Esegui l'ottimizzatore"),
    "sy.opt_sl_ax": ("Stop loss (%)", "Stop loss (%)"),
    "sy.opt_tp_ax": ("Take profit", "Take profit"),
    "sy.opt_none": ("none", "nessuno"),
    "sy.c_signal": ("Signal", "Segnale"),
    "sy.c_entry_date": ("Entry date", "Data ingresso"),
    "sy.c_entry": ("Entry", "Ingresso"),
    "sy.c_exit_date": ("Exit date", "Data uscita"),
    "sy.c_exit": ("Exit", "Uscita"),
    "sy.c_reason": ("Exit reason", "Motivo uscita"),
    "sy.c_ret": ("Return %", "Rendimento %"),
    "sy.c_days": ("Days", "Giorni"),
    "sy.trades_hint": ("Click a trade to see it on the chart (entry, exit, stop and target).",
                       "Clicca un trade per vederlo sul grafico (ingresso, uscita, stop e target)."),
    "sy.csv": ("Download trades (CSV)", "Scarica i trade (CSV)"),
    "sy.trade_title": ("{sym} · {side} {a} → {b} · {r}", "{sym} · {side} {a} → {b} · {r}"),
    "sy.no_chart": ("No price history for this stock.", "Nessuno storico prezzi per questo titolo."),
    "sy.div_info": ("Divergence found by the setup at the signal: 1st low {d1} at {p1} (RSI {r1}) → 2nd low {d2} at {p2} "
                    "({chg}, RSI {r2}), {gap} apart. Yellow lines on the price and on the RSI.",
                    "Divergenza trovata dal setup al segnale: 1° minimo {d1} a {p1} (RSI {r1}) → 2° minimo {d2} a {p2} "
                    "({chg}, RSI {r2}), a {gap} di distanza. Linee gialle sul prezzo e sull'RSI."),
    "sy.div_weeks": ("{n} weeks", "{n} settimane"),
    "sy.div_days": ("{n} sessions", "{n} sedute"),
    "sy.save_title": ("Save this system", "Salva questo sistema"),
    "sy.save_name": ("Name", "Nome"),
    "sy.save_btn": ("Save system", "Salva sistema"),
    "sy.saved_ok": ("System “{n}” saved", "Sistema «{n}» salvato"),
    "sy.my_systems": ("My systems ({n})", "I miei sistemi ({n})"),
    "sy.load": ("Load", "Carica"),
    "sy.delete": ("Delete", "Elimina"),
    "sy.loaded": ("System “{n}” loaded", "Sistema «{n}» caricato"),
    "sy.missing_setup": ("The setup “{s}” of this system no longer exists.", "Il setup «{s}» di questo sistema non esiste più."),
    "sy.pick_system": ("Click a system to load or delete it.", "Clicca un sistema per caricarlo o eliminarlo."),
    "sy.c_name": ("System", "Sistema"),
    "sy.c_setup": ("Setup", "Setup"),
    "sy.c_saved": ("Saved", "Salvato"),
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
