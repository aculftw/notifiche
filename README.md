# Bot notifiche

Bot personale che controlla le novità di un negozio online e manda avvisi su Telegram:
- **subito**, se un prodotto nuovo corrisponde ai filtri (con foto e pulsante);
- **ogni sera dopo le 19**, con il riepilogo di tutte le novità del giorno.

Lavora **dalle 8 alle 20**, un controllo **ogni 5 minuti circa**.
I prodotti usciti di notte arrivano alle 8.

## Dove sono le impostazioni (visibili solo al proprietario)
Settings → Secrets and variables → Actions
- scheda **Secrets**: `TELEGRAM_TOKEN` (codice del bot da @BotFather) e `TELEGRAM_CHAT_ID`
- scheda **Variables**: `FILTRI` (i filtri degli avvisi; la guida per scriverli è in `filtri.txt`)

Per cambiare i filtri: scheda Variables → `FILTRI` → matita ✏️ → modifica → **Update variable**.

## Sveglia esterna (cron-job.org)
Le partenze automatiche di GitHub a volte arrivano in ritardo di ore,
quindi il bot viene "svegliato" ogni 5 minuti da **cron-job.org**:
- URL: `https://api.github.com/repos/<utente>/<spazio>/dispatches`
- Metodo **POST**, corpo `{"event_type":"controllo"}`
- Intestazioni: `Authorization: Bearer <token GitHub>`, `Accept: application/vnd.github+json`, `Content-Type: application/json`
- Ogni 5 minuti, dalle 8 alle 19:55, fuso Europe/Rome

Il token GitHub è di tipo "fine-grained", vale solo per questo spazio, con il permesso
**Contents: Read and write**. Quando scade, creane uno nuovo e sostituiscilo su cron-job.org.
Le partenze di GitHub restano attive come riserva.

## Altro
- Ora del riepilogo: `ORA_RIEPILOGO = 19` in `bot.py`
- Orari di lavoro: `ORA_INIZIO` e `ORA_FINE` in `.github/workflows/bot.yml`
- Prova: scheda **Actions** → **Bot notifiche** → **Run workflow** (manda un messaggio di prova)
- Pausa: scheda **Actions** → **Bot notifiche** → **···** → **Disable workflow**

`stato.json` contiene solo impronte cifrate dei prodotti già visti: non rivela niente.
