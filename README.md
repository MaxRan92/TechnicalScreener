# Setup Scanner

Dashboard per trovare i titoli che soddisfano i tuoi setup tecnici (in primis: basi laterali lunghe pronte al breakout), con grafici disegnabili, grafici salvati e watchlist.

**Costo: zero.** Dati gratuiti; gira sul tuo PC oppure online (vedi GUIDA-ONLINE.md).

Come si usa, nella scheda **Scanner**:
1. **Database prezzi** – la prima volta "Crea database" scarica 6 anni di storico (10–20 minuti). Poi basta "Aggiorna": scarica solo le sedute mancanti (circa un minuto) e aggiunge i titoli nuovi che rientrano nei filtri.
2. **Esegui scanner** – scegli i setup salvati da eseguire; puoi rilanciarli quante volte vuoi senza riscaricare nulla.
3. **Risultati** – per ogni setup: tabella (clicca una riga) e grafico con resistenza, supporto e target. L'ultimo scan resta visibile anche al riavvio (`results/latest.json`).

## Fonti dati (gratuite)

| Cosa | Fonte | Note |
|---|---|---|
| Elenco azioni USA + market cap | Nasdaq screener (`api.nasdaq.com`) | 1 chiamata, ~7.000 titoli NYSE/NASDAQ/AMEX, nessuna API key |
| Prezzi e volumi storici daily | Yahoo Finance via `yfinance` | Prezzi aggiustati per split/dividendi. Gratuito ma non ufficiale: per uso personale va bene; ogni tanto Yahoo cambia qualcosa e serve `pip install -U yfinance` |
| Grafici nella dashboard | KLineChart (open source, Apache 2.0), incluso nel progetto | Strumenti di disegno stile TradingView |

Titoli europei: in `config/setups.yaml` usa `universe: {type: custom, tickers: [ENI.MI, ISP.MI, ...]}` (suffissi Yahoo: `.MI` Milano, `.PA` Parigi, `.DE` Xetra, `.L` Londra).

Alternative gratuite se un giorno Yahoo dovesse dare problemi: Stooq (CSV storici), Tiingo e Alpha Vantage (free tier con API key, limiti di chiamate), Polygon/Massive (free tier: 5 chiamate/min, solo daily).

## Database prezzi

- File unico SQLite: `data_cache/prices.db` (circa 300 MB per 3.000 titoli × 6 anni), più una copia pronta per l'avvio veloce (`prices_snapshot.pkl`).
- **Aggiornamento incrementale**: per ogni titolo riscarica gli ultimi ~10 giorni e aggiunge le sedute nuove. Una seduta salvata mentre il mercato era aperto viene sostituita con quella definitiva.
- **Split e dividendi**: Yahoo rettifica all'indietro tutto lo storico. Se le sedute già salvate non coincidono più (oltre lo 0,2%), quel titolo viene riscaricato per intero in automatico.
- Vengono seguiti i titoli che passano i filtri di liquidità dei setup salvati, più quelli in watchlist. I titoli non aggiornati da più di 10 giorni (es. delistati) vengono esclusi dallo scan. Le sedute più vecchie di 7 anni vengono eliminate.
- Nello scanner, in una sola riga: **Update price database** (dentro il pulsante, in piccolo, l'ora dell'ultimo aggiornamento), **Options** (titoli nuovi, limite, "Ricostruisci da zero", che di norma non serve), **Setups to run** e **Run scanner**. Sopra ogni tabella dei risultati: nome del setup e ora dello scan. Online i prezzi si aggiornano da soli ogni sera; solo l'amministratore può avviare l'aggiornamento, gli altri utenti vedono l'ora dell'ultimo.

## Setup principale: base laterale lunga pronta al breakout

*"The longer the base, the higher in space."* Lo scanner cerca titoli fermi da molto tempo in un range orizzontale e con il prezzo vicino al tetto del range, oppure appena sopra (breakout in corso).

1. **Liquidità**: volume medio 20 gg, controvalore medio, market cap e prezzo minimi.
2. **Base orizzontale** (su barre settimanali):
   - **resistenza** = 95° percentile dei massimi settimanali, **supporto** = 5° percentile dei minimi: un singolo spike non sposta i livelli;
   - la base è **valida** se: inclinazione interna entro ±10%/anno, profondità (resistenza/supporto) tra 12% e 60%, resistenza e supporto testati almeno 2 volte ciascuno, almeno 3 oscillazioni supporto↔resistenza, al massimo 3 settimane uscite dal range di oltre il 3%;
   - prova durate da 52 a 260 settimane e tiene **la base valida più lunga**;
   - l'ultima settimana è esclusa dalla definizione della base: un breakout in corso non "rompe" la base, viene misurato rispetto alla resistenza.
3. **Trigger**: prezzo tra −3% e +3% rispetto alla resistenza.
4. **Classifica**: prima i segnali più recenti (vedi sotto); a parità di data, le basi più lunghe.

**Data segnale** (prima colonna dei risultati): la seduta in cui il titolo è entrato nello screener, cioè la prima della serie ininterrotta, fino all'ultima, in cui il titolo passa il setup. Si ricava rieseguendo il setup sulle sedute precedenti, all'indietro, fino a un anno. I titoli entrati nell'ultima seduta sono evidenziati in **giallo scuro**.

Nei risultati trovi anche, per ogni titolo: durata della base e data d'inizio, profondità, resistenza con la distanza percentuale, e il **target "measured move"** (resistenza + altezza della base) con il potenziale %.

Filtri opzionali, disattivati di default:
- `max_vol_dryup`: per esempio 0.8 = negli ultimi 4 weekly i volumi devono essere scesi sotto l'80% della media della base (i volumi che si prosciugano prima del breakout);
- `min_prior_advance`: per esempio 0.30 = base preceduta da un rialzo di almeno il 30% (basi di continuazione alla O'Neil, invece che basi di "stage 1" dopo un ribasso).

Test su dati simulati: le basi vere vengono trovate, mentre trend rialzisti, basi troppo corte e prezzo a metà range vengono scartati. Meno dell'1% dei random walk viene scambiato per una base.

Il setup precedente "canale weekly vicino ai massimi 52w" è ancora nel config, disattivato (`enabled: false`): puoi riattivarlo dalla dashboard.

## Installazione (10 minuti)

Serve Python 3.12 (python.org, spuntando "Add python.exe to PATH"; oppure `winget install -e --id Python.Python.3.12 --scope user`).

```bash
python -m venv .venv
.venv\Scripts\activate            # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m tests.test_offline       # test della logica, senza internet
streamlit run app.py               # dashboard su http://localhost:8501
```

Su Windows, le volte successive basta un doppio clic su `avvia.bat` (per chiudere la dashboard chiudi la finestra).

## Versione online (facoltativa)

L'app può essere pubblicata gratis su Streamlit Community Cloud, con accesso tramite Google riservato alle persone che autorizzi e dati separati per ogni utente. I prezzi vengono aggiornati ogni sera da GitHub Actions. Istruzioni passo passo in **[GUIDA-ONLINE.md](GUIDA-ONLINE.md)**.

## Grafici, indicatori e disegni

- **Timeframe** nella barra in alto del grafico, a sinistra di Indicators: **5m** (ultimi 60 giorni), **1H** (ultimi 2 anni), **1D**, **1W**, **1M**. Per 5m e 1H sono i massimi che Yahoo dà gratis. Cambiando timeframe i disegni non ancora salvati restano.
- **Tempo reale**: aprendo un grafico l'app scarica da Yahoo le barre orarie degli ultimi giorni, solo per quel titolo, e aggiunge la seduta in corso. A mercato aperto compare **LIVE** e il grafico si aggiorna da solo ogni 30 secondi (ultima candela, prezzo e variazione), senza perdere zoom e disegni. Azioni USA (NYSE, NASDAQ): tempo reale; Borsa Italiana (.MI): 20 minuti di ritardo. Se Yahoo non risponde, il grafico usa i dati del database. Lo scanner resta sui dati di chiusura.
- Nelle tabelle **clicca una riga**: il grafico sotto mostra quel titolo, con resistenza, supporto e target già tracciati (sono disegni normali: puoi spostarli o cancellarli).
- **Indicatori** (pulsante in alto nel grafico): RSI attivo di default, poi SMA (fino a 3, periodi a scelta), EMA, Bande di Bollinger, MACD e Volume, ognuno con i suoi periodi. Le scelte valgono per tutti i grafici e restano salvate.
- **Strumenti di disegno** a sinistra: linee orizzontali, trendline, raggi, canali paralleli, rettangoli, Fibonacci, linee di prezzo e verticali, testo; magnete, blocca, mostra/nascondi, elimina (anche con Canc), cancella tutto.
- **Nota / tesi**: cliccando il campo nota nella barra del grafico si apre una finestra grande per scrivere la tesi; "Save note" la salva con i disegni del titolo. È una sola nota per titolo: la stessa compare nella colonna Note della watchlist (nei grafici della galleria, la nota è quella del grafico salvato).
- **Add to watchlist** è nella barra del grafico, accanto a Save drawings e Save to gallery (se il titolo è già in watchlist diventa "Remove from watchlist").
- **A tutta finestra**: pulsante in alto a destra nella barra del grafico; il grafico riempie la finestra del browser (Esc o lo stesso pulsante per tornare indietro); disegni, timeframe, indicatori e nota funzionano anche lì.
- **RSI** con le soglie di ipercomprato (70) e ipervenduto (30) in giallo.
- **Salva disegni**: salva i disegni associati al titolo; ricompaiono in ogni suo grafico (scanner, watchlist, grafico singolo). Un pallino arancio sul pulsante indica modifiche non ancora salvate.
- **Salva in galleria**: aggiunge un'istantanea (disegni, nota e immagine) alla scheda **Grafici salvati**. Riaprendola, «Salva modifiche» la aggiorna e «Salva come nuovo» ne crea un'altra.
- **Prezzi sempre aggiornati**: i disegni sono agganciati alle date, i prezzi arrivano dal database. I titoli in watchlist, nei grafici salvati e con disegni salvati vengono aggiornati con le nuove sedute anche se non rientrano nei filtri dei setup.

## Alert via email

Scheda **Alerts**: ogni utente sceglie se ricevere la mail, uno o più indirizzi (separati da virgola, ognuno riceve la sua copia) e lo screener (uno dei setup salvati). Ogni giorno di borsa alle **22:05** (5 minuti dopo la chiusura USA) GitHub Actions aggiorna i prezzi e manda a ciascuno i titoli **entrati quel giorno** nello screener scelto (le righe gialle dello Scanner): tabella sopra, grafici settimanali sotto. Facoltativo: la mail anche senza titoli nuovi. Dalla scheda si vede l'anteprima e si manda una mail di prova.

Configurazione (una volta, gratis con Gmail):
1. Account Google → Sicurezza → verifica in due passaggi attiva → **Password per le app** → crea una password di 16 lettere.
2. GitHub → repository → Settings → **Secrets and variables → Actions** → *New repository secret*: `SMTP_USER` (il tuo indirizzo Gmail) e `SMTP_PASSWORD` (la password per le app). Nella scheda *Variables* aggiungi `APP_URL` = indirizzo dell'app (per il link nella mail).
3. Streamlit → Secrets: sezione `[smtp]` con `user` e `password` (servono solo per la mail di prova) e, in `[cloud]`, `app_url`.

Il workflow parte alle 20:05 e alle 21:05 UTC per seguire l'ora legale americana: l'esecuzione che cade prima della chiusura non fa nulla, e le mail partono una sola volta per seduta (registro in `alerts/sent.json` nel branch `userdata` del repository dei dati). Nei giorni di borsa chiusa non parte nessuna mail.

## Lingua

- L'app è in **inglese**. I testi sono tutti in `scanner/i18n.py`, con anche la traduzione italiana: per rimettere l'italiano basta cambiare la riga `st.session_state["lang"] = "en"` in `app.py`.

## Watchlist

- In ogni grafico (scanner, Search, grafici salvati) c'è **Add to watchlist** nella barra in alto.
- La scheda **Watchlist** ha la ricerca per nome per aggiungere titoli e una tabella con: ultimo prezzo, variazione del giorno, variazione da quando l'hai aggiunto, distanza dal massimo a 52 settimane, durata della base e distanza dalla resistenza (con i parametri del setup aperto a sinistra). Clicca una riga per il grafico; la nota si scrive dal campo nota del grafico.
- È salvata in `watchlist.json` (e su GitHub, se configurato).

## Aggiungere nuovi setup

- **Dalla dashboard**: "Duplica" un setup, cambia nome e parametri, aggiungi/rimuovi condizioni.
- **Nuove condizioni** (es. RSI, breakout di volume, pattern): in `scanner/setups.py` scrivi una funzione e decorala con `@condition("nome", {...parametri...})`; le etichette si scrivono nelle due lingue con `_l("English", "Italiano")`. La dashboard genera automaticamente i controlli. Già presenti: `lateral_base`, `near_52w_high`, `weekly_channel`, `above_sma`, `volume_surge`.

## Struttura

```
app.py                  dashboard Streamlit
avvia.bat               avvio con doppio clic (Windows)
config/setups.yaml      parametri dei setup (li modifica la dashboard)
scanner/data.py         universo titoli, download singolo, ricerca ticker
scanner/pricedb.py      database prezzi SQLite (data_cache/prices.db)
scanner/indicators.py   weekly, base laterale, canale, massimi 52w, liquidità
scanner/setups.py       condizioni combinabili (registro)
scanner/scan.py         motore dello scan
scanner/chart_widget.py grafico interattivo con disegni (componente in scanner/chart_component/)
scanner/saved.py        grafici salvati (saved_charts/)
scanner/watchlist.py    watchlist (watchlist.json)
scanner/ui.py           stile della dashboard
scanner/i18n.py         testi dell'interfaccia in inglese e italiano
scanner/alerts.py       alert via email (nuovi segnali del giorno, grafici, invio SMTP)
scanner/storage.py      dove si salvano i dati utente (cartella locale o GitHub)
scanner/remote.py       prezzi online (release GitHub) e avvio dell'aggiornamento
update_prices.py        aggiornamento prezzi da riga di comando (usato da GitHub Actions)
.github/workflows/      aggiornamento serale automatico (versione online)
GUIDA-ONLINE.md         come pubblicare l'app
.streamlit/config.toml  tema scuro
```

> Strumento di screening tecnico, non costituisce raccomandazione d'investimento.


## Setup library (Scanner)

The left panel is gone: setups live in the **Setup library** bar in the Scanner tab.

- Click the bar to open/close the tiles: each setup has a stylized pattern drawing, a description, tags and the last-run stats.
- **Open** shows the setup sheet below: illustration and all parameters.
- **Edit parameters** → change name, description, filters and conditions → **Save** (Cancel discards).
- **Run on current data** runs only the open setup; **Run all** runs every setup with "Include in Run all" on.
- **New setup** tile: blank or duplicate of the open one; **Download setups.yaml** for a backup.
- The results shown below are those of the open setup. Email alerts always use the saved setups.

### Building blocks for setups

Besides lateral base, weekly channel, 52-week high, moving average and volume surge, a setup can combine:

| Block | What it checks |
|---|---|
| Price vs moving average | above / below / near (pullback) a SMA or EMA, daily or weekly, with optional minimum slope |
| Moving average cross | fast above/below slow, or crossed in the last N bars |
| Performance over a period | return over N bars between a min and a max |
| Relative strength rating | 1–99 rank against all stocks in the database (3/6/9/12-month returns, double weight on the last 3) |
| RSI range | RSI between two values, daily or weekly |
| Volatility contraction | short ATR / long ATR, and/or a tight range over the last N days |
| New high / low | new N-bar high or low made in the last few bars |
| Gap | up/down gap in the last N days, with volume, still open |
| Flag after a strong advance | pole of at least X% followed by a short, shallow flag near the peak |
| RSI divergence | bullish: price lower low with RSI higher low (bearish: higher high with lower RSI high). Swing points N bars each side, a minimum distance between them, clean trendlines (price and RSI don't cross their line in between), no new extreme after the second point, minimum RSI rise and slope, optional oversold zone and confirmation. Daily or weekly |

Every condition has a **NOT** switch to exclude the stocks that meet it.
Six ready-made examples are added once to each library (and are always available from **New setup → From a template**):
pullback to the 50-day, volatility contraction (VCP), relative strength leaders, bull flag, RSI bullish divergence (daily and weekly). They start with “Include in Run all” off.


## Training

The **Training** tab shows random historical charts and lets you trade them day by day.

- **Charts from**: a saved setup (only the weeks in which the setup switched on, with its levels drawn) or
  **Any chart** with a few filters (minimum price, minimum average traded value). You can limit the years.
- Dates and ticker are hidden and prices are rescaled (close on the case date = 100).
- **Order**: Buy or Sell, at market (next day's open), stop or limit; stop loss required, take profit optional.
  Drag the lines on the chart to move entry, stop and target.
- **Next day** (or →), **+5 days** (Shift+→), **Fast-forward to exit**. After closing you can keep going and
  re-enter on the same chart; **New chart** only when you want.
- Fills are realistic: gaps through the stop or target fill at the open; inside a bar the price is assumed to go
  open → low → high → close on up days and open → high → low → close on down days.
- Stop and target can be changed at any time (fields, sliders or dragging the lines; the cursor turns into a hand).
- **Close & reveal** closes any open position at the last close, shows ticker, company, real dates and real prices,
  and ends trading on that chart (you can still look at the following days and save it to Saved charts).
- Full-window button at the top right (Esc to exit).
- **Sessions**: each session uses one setup (or any chart) and a **$10,000 account**. Each trade uses 10–100% of the
  current balance (compounding); P&L is shown in dollars, with R alongside. **End session** (name + notes) puts it in the
  **Leaderboard**: KPIs per setup (sessions, average/best/worst session return, sessions in profit, win rate, profit
  factor, average R and trade), ranking by return, best trades, and a click on a session shows its account curve and
  trades; a click on a trade opens its chart (real prices), which can be saved to Saved charts.

### Training archive

Daily prices since 1999 are kept in a separate archive (release **history**), loaded one ticker at a time.
It is built by the **Archivio storico (Training)** workflow: run it once from *Actions* (or from the button in the
Training tab, admin only); it then refreshes on the 2nd of every month. The first build takes 30–90 minutes.
Locally: `python build_history.py` (writes `data_cache/history`).



## Full price history in every chart

All charts (Scanner, Search, Watchlist, Saved charts) load the full daily history of the ticker being viewed,
back to 1999 or the listing date: from the training archive if the ticker is in it, otherwise from Yahoo (cached
for 6 hours). They open on the last ~3 years (daily), ~5 years (weekly) or everything (monthly); scroll left or
zoom out to see the rest. The scanner keeps using the last 6 years only, so memory use doesn't change.


## Multiple email alerts

In the **Alerts** tab you can set up as many alerts as you like. For each one: the saved setup, the content
(only the tickers that entered the screener in the last session, or the latest 10 signals with a green NEW label on
the new ones), the recipients and the time: right after the US close (sent by "Aggiorna prezzi") or at a fixed
Italian-time hour (sent by the **Alert a orario** workflow, which runs every hour on weekdays and stops within a few
seconds when no alert is due; it uses the latest prices of the "prices" release). Each alert is sent once per session
(log in alerts/sent.json on the userdata branch of the data repository). The old single-alert settings are converted automatically.

## Systematic (backtest of a trading system)

Tab **Systematic**, next to Leaderboard. Pick a setup, define the rules, read the statistics.

1. **Historical signals.** The setup is evaluated on every stock of the history archive (since 1999), every day
   (every week for weekly setups), exactly as the scanner would have done that evening: the signal is the session
   when the setup switches on. A vectorized prefilter skips the sessions where the setup cannot be true and the exact
   evaluation runs only on the candidates (test: `tests/test_systematic.py`, same signals as the full evaluation).
   The search runs in a separate process (`python -m scanner.systematic <folder>`), one group of stocks at a time in
   random order: partial results are already a random sample, the app stays usable, it can be stopped and resumed.
   Results in `data_cache/systematic/<setup key>/`; the signal list is also saved in the user storage
   (`systematic/signals/`), so after a reboot of the online app the price paths are rebuilt in a few minutes.
2. **Rules.** Long or short; entry at the next open, at the signal close or on the break of the signal bar (stop order
   valid N days); stop loss (% / ATR / beyond the N-day low), take profit (% / R multiple / ATR), trailing stop
   (% / ATR), time exit (days or weeks), costs per side, one position per stock. Intrabar path O→L→H→C (up bar) or
   O→H→L→C (down bar); gaps beyond stop or target fill at the open. Max holding period: one year.
3. **Sample.** Date range; all signals or N random signals (new draw on request).
4. **Results.** KPIs (win rate, average and median return, profit factor, R, payoff, best/worst, losing streak,
   t-stat and 95% confidence interval), comparison with random entries under the same rules, return distribution,
   portfolio equity curve with drawdown (max positions, size per trade, compounding), average price path after the
   signal (event study), returns by year, exit reasons and MAE/MFE, stop × target optimizer (heatmap), trade list
   with chart and CSV. Systems can be saved and reloaded (`systematic/systems.json`).
   The **PDF report** icon next to the results downloads a report (`scanner/report.py`, reportlab) with the setup
   and its parameters, trade rules, sample, portfolio settings, all KPIs, Monte Carlo, the charts, the 150 most
   recent trades and the notes on the limits. It is built only when clicked, always in English.

Archive universe: `build_history.py` takes **all US stocks listed today, of any size** (warrants, units, rights,
notes and preferreds excluded), plus the tickers followed by the users. No filter on today's values (market cap,
price, volume): picking stocks with today's data would favour the ones that went up in the past (look-ahead bias).
Setup filters (price, volume) are applied at the date of each signal. The weekly RS rating of the archive ranks each
week only the stocks tradable that week (price ≥ $5, 20-day average turnover ≥ $10M).
`python build_history.py --scanner-universe` builds the old, smaller archive (stocks passing the scanner filters today).

Interest on cash: in the portfolio simulation the capital not invested earns interest day by day, compounding, at the
USD base rate (yield of 3-month Treasury bills, historical: `rates.parquet` in the archive from Yahoo `^IRX`; if missing,
Yahoo or FRED `DTB3` at runtime) or at a fixed rate. The equity curve also shows "all in cash at the same rate", the
minimum the system has to beat.

Limits: companies delisted in the past are still missing (survivorship bias); market cap filters are ignored (no history).
