# Pubblicare Setup Scanner online (gratis)

Risultato: un indirizzo tipo `https://setup-scanner-tuonome.streamlit.app`, raggiungibile da PC e telefono.
Entrano solo le persone che autorizzi tu, con il loro account Google. Ognuno ha setup, watchlist e grafici salvati propri.
I prezzi si aggiornano da soli ogni sera dopo la chiusura del mercato USA.

```
GitHub
 ├─ repository del codice (anche pubblico)
 │   ├─ branch main ........ il codice
 │   ├─ Actions ............ ogni sera aggiorna il database prezzi
 │   └─ Release "prices" ... file con i prezzi, letti dall'app
 └─ repository dei dati (privato, facoltativo: vedi "Codice pubblico, dati privati")
     └─ branch userdata .... dati degli utenti (creato in automatico) + lista accessi
        (senza repository dei dati: branch userdata nel repository del codice, che allora va tenuto privato)
Streamlit Community Cloud ... esegue l'app
Google ...................... gestisce l'accesso (login)
```

Servizi usati, tutti gratuiti: **GitHub**, **Streamlit Community Cloud**, **Google Cloud** (solo per il login, nessun costo e nessuna carta richiesta).
Tempo: circa 45 minuti, più 30–40 minuti di attesa per il primo scarico dei prezzi.

---

## 1. Repository su GitHub (10 minuti)

1. Crea un account su **github.com** (se non ce l'hai).
2. In alto a destra **+ → New repository**: nome `setup-scanner`, visibilità **Private**, poi **Create repository**.
3. Nella pagina del repository vuoto clicca **uploading an existing file** e trascina **il contenuto della cartella estratta dallo zip** (non la cartella stessa).
   - Usa la cartella appena estratta dallo zip, non quella su cui lavori: non devono finire online `.venv`, `data_cache` (il database locale, centinaia di MB) né file personali.
   - Controlla che ci siano anche le cartelle nascoste **`.github`** e **`.streamlit`** (in Esplora risorse: Visualizza → Elementi nascosti).
4. **Commit changes**.

## 2. Primo scarico dei prezzi (5 minuti + 30–40 di attesa)

1. Nel repository apri la scheda **Actions**. Se lo chiede, conferma di voler abilitare i workflow.
2. A sinistra **Aggiorna prezzi → Run workflow → Run workflow**.
3. La prima volta scarica 6 anni di storico per tutti i titoli che passano i filtri di liquidità: 30–40 minuti. Puoi intanto andare avanti con i passi successivi.
4. Quando finisce (spunta verde), in **Releases** (colonna destra della pagina del repository) compare **Database prezzi** con i file `prices.parquet`, `universe.parquet`, `meta.json`.

Da qui in poi il workflow parte da solo **lun–ven alle 22:30 UTC** (23:30 in Italia d'inverno, 00:30 d'estate) e scarica solo le sedute nuove: pochi minuti. Il piano gratuito di GitHub per i repository privati include 2.000 minuti al mese: ne servono circa 100.

## 3. Token GitHub per l'app (3 minuti)

L'app deve poter salvare i dati degli utenti nel repository e (per te) avviare l'aggiornamento prezzi.

1. github.com → foto profilo → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Nome `setup-scanner-app`, scadenza la più lunga disponibile (annotala: alla scadenza va rigenerato e aggiornato nei secrets).
3. **Repository access → Only select repositories →** `setup-scanner`.
4. **Permissions → Repository permissions**:
   - **Contents: Read and write**
   - **Actions: Read and write** (serve al pulsante "Aggiorna ora")
5. **Generate token** e copia il valore (`github_pat_…`): non verrà più mostrato.

## 4. Login con Google (10 minuti)

1. Vai su **console.cloud.google.com** con il tuo account Google e crea un nuovo progetto (es. `setup-scanner`).
2. Menu → **API e servizi → Schermata consenso OAuth** (in alcune versioni si chiama **Google Auth Platform**):
   - nome app `Setup Scanner`, email di assistenza: la tua;
   - tipo di utenti: **Esterni**;
   - salva. Nella sezione **Pubblico/Audience** premi **Pubblica app** (passa "In produzione"): così possono entrare tutti gli account Google che autorizzi nell'app, senza il limite di 100 "utenti di test". Con i soli permessi di base (nome ed email) non serve la verifica di Google.
3. **Credenziali / Client → Crea credenziali → ID client OAuth**:
   - tipo di applicazione: **Applicazione web**;
   - **URI di reindirizzamento autorizzati**: aggiungi
     `https://NOME-APP.streamlit.app/oauth2callback`
     dove `NOME-APP` è l'indirizzo che sceglierai al passo 5 (es. `setup-scanner-massimo`). Se vuoi provare il login anche sul PC aggiungi pure `http://localhost:8501/oauth2callback`.
4. Copia **ID client** e **Client secret**.

## 5. App su Streamlit Community Cloud (10 minuti)

1. Vai su **share.streamlit.io** ed entra con **Continue with GitHub**; autorizza l'accesso ai repository privati.
2. **Create app → Deploy a public app from GitHub**:
   - Repository `tuoutente/setup-scanner`, branch `main`, file `app.py`;
   - **App URL**: scegli il nome (es. `setup-scanner-massimo`), lo stesso usato nel passo 4;
   - **Advanced settings**: Python **3.12** e, nel riquadro **Secrets**, incolla (con i tuoi valori):

```toml
[cloud]
enabled = true
admins = ["tua.email@gmail.com"]   # chi può autorizzare utenti e avviare l'aggiornamento

[github]
repo = "tuoutente/setup-scanner"
token = "github_pat_..."           # passo 3
data_branch = "userdata"
# data_repo = "tuoutente/setup-scanner-data"   # solo con i dati in un repository privato a parte

[auth]
redirect_uri = "https://setup-scanner-massimo.streamlit.app/oauth2callback"
cookie_secret = "una-frase-lunga-e-casuale-di-almeno-32-caratteri"
client_id = "....apps.googleusercontent.com"   # passo 4
client_secret = "..."                           # passo 4
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

3. **Deploy**. La prima installazione richiede qualche minuto.

> "Public" qui significa solo che la pagina è raggiungibile: senza login e senza autorizzazione si vede soltanto la schermata "Accesso riservato".

## 6. Primo accesso e invito degli utenti

1. Apri l'indirizzo dell'app → **Accedi con Google** con l'email indicata in `admins`.
2. Scheda **Utenti** → scrivi l'email Google della persona → **Autorizza**.
3. Manda alla persona il link dell'app: entra con **Accedi con Google**.
4. Per togliere l'accesso: **Rimuovi** nella stessa scheda.

Ogni utente parte con i setup di default (quelli di `config/setups.yaml`) e può modificarli e salvarli per sé.
La sera successiva, il database prezzi include anche i titoli delle loro watchlist e i titoli richiesti dai loro filtri di liquidità.

---

## Da sapere

- **Pulsante "Aggiorna ora"** (solo amministratori, scheda Scanner): avvia subito l'aggiornamento su GitHub; i prezzi nuovi arrivano nell'app dopo qualche minuto (l'app controlla ogni 15 minuti).
- **Sospensione**: se nessuno usa l'app per 12 ore, Streamlit la mette in pausa; la prima visita successiva la riavvia (circa un minuto).
- **Risorse**: il piano gratuito garantisce circa 1 GB di memoria. Con ~3.000 titoli i prezzi ne usano circa 150 MB: c'è margine per alcuni utenti contemporanei.
- **Dati Yahoo Finance**: Yahoo li concede per uso personale. Limitare l'accesso a poche persone invitate riduce l'esposizione, ma non è una licenza di redistribuzione: per un servizio aperto al pubblico o a pagamento serve un fornitore di dati con licenza.
- **Aggiornare il codice**: carica i file modificati nel repository (stesso metodo del passo 1); Streamlit ripubblica l'app da solo.
- **Uso locale**: sul PC l'app continua a funzionare come prima (senza login, database locale). La modalità online si attiva solo con la sezione `[cloud]` nei secrets.

## Se qualcosa non va

| Problema | Causa probabile |
|---|---|
| "Il database prezzi online non è ancora disponibile" | Il workflow del passo 2 non è ancora terminato, oppure è fallito (scheda Actions → apri l'esecuzione rossa). |
| Dopo "Accedi con Google" errore `redirect_uri_mismatch` | L'URI nel client Google (passo 4) non è identico a `redirect_uri` nei secrets (attenzione a `https` e a `/oauth2callback`). |
| "L'account … non è autorizzato" | Aggiungi l'email nella scheda Utenti, oppure in `admins` nei secrets. |
| Salvataggi che danno errore 401/403 | Token GitHub scaduto o senza i permessi Contents/Actions in scrittura: rigeneralo (passo 3) e aggiorna i secrets (Streamlit → app → Settings → Secrets). |
| Workflow fallito per errori di Yahoo | Capita raramente (limiti di richieste): rilancialo; i prezzi del giorno precedente restano disponibili. |


## Codice pubblico, dati privati

Se il repository del codice è **pubblico**, i dati degli utenti (lista accessi con le email, setup, watchlist,
disegni) vanno tenuti in un **secondo repository privato**. Una volta sola:

1. **Nuovo repository privato** su GitHub: **+ → New repository**, nome `setup-scanner-data` (o simile),
   visibilità **Private**, nessun README → **Create repository**.
2. **Token**: GitHub → foto in alto a destra → **Settings → Developer settings → Personal access tokens →
   Fine-grained tokens** → apri il token dell'app → **Repository access**: aggiungi il nuovo repository →
   **Repository permissions → Contents: Read and write** → **Update**. Il valore del token non cambia.
3. Nel repository del **codice** → **Settings → Secrets and variables → Actions**:
   - scheda **Secrets → New repository secret**: nome `DATA_TOKEN`, valore = il token (lo stesso di `[github] token`
     nei Secrets di Streamlit);
   - scheda **Variables → New repository variable**: nome `DATA_REPO`, valore `tuoutente/setup-scanner-data`.
4. **Actions → Sposta i dati utenti nel repo privato → Run workflow**: copia `access.json`, `alerts/` e `users/`
   nel nuovo repository (ramo `userdata`). Se qualcosa manca, il log dice cosa.
5. **Streamlit → app → Settings → Secrets**: nella sezione `[github]` aggiungi
   `data_repo = "tuoutente/setup-scanner-data"` → **Save** (l'app riparte da sola).
6. Apri l'app e controlla che setup, watchlist e utenti autorizzati ci siano.
7. Solo allora, nel repository del codice: **Branches** → cestino accanto a `userdata`.
