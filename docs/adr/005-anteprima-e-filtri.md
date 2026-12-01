# 005 — Anteprima delle bozze e filtri dell'archivio in Open WebUI

Stato: Accettata
Data: 2026-11-09

## Contesto

Il flusso cloud (TRD §4.2) richiede un'anteprima con le entità evidenziate, la modifica delle mascherature (F-12), l'approvazione (F-13) e filtri cliente/fascicolo (F-47). Il TRD proponeva Action/Function di Open WebUI oppure una pagina servita dal core. Il `core` non ha porte esposte (TRD §2).

Versione di Open WebUI fissata: **v0.13.3** (ultima release stabile al 2026-11-09, pubblicata il 2026-11-08; fonte: https://github.com/open-webui/open-webui/releases). Immagine `ghcr.io/open-webui/open-webui:v0.13.3`, digest `sha256:46b59158e6558eeb980bc828e0f1b30238ad24d82ed84d5e5eda1dab2a082f14` (indice multi-piattaforma, da `docker buildx imagetools inspect`). Licenza: BSD a 3 clausole più una clausola di branding (vedi `docs/licenses.md`).

## Fatti verificati sul sorgente del tag v0.13.3

Fonte: `https://github.com/open-webui/open-webui/blob/v0.13.3/backend/open_webui/...` e `.../src/lib/components/chat/MessageInput.svelte`.

| Tema | Esito |
|---|---|
| Action Function | `utils/actions.py`: la funzione `action` riceve `body` e, se presenti nella firma, `__user__`, `__event_emitter__`, `__event_call__` (e altri parametri extra). Se il modulo definisce `UserValves`, `__user__['valves']` è popolato |
| Dialog di input | `socket/main.py` (`get_event_call`): `__event_call__` accetta eventi di tipo `confirmation`, `input`, `request:user_input`, `request:elicitation`; l'evento arriva solo alla sessione dell'utente richiedente |
| Filter Function | `utils/filter.py`: chiama `inlet` (e `outlet`) del modulo; supporta `Valves` e `UserValves` |
| Installazione delle Functions | Non dichiarativa: via UI o via API `routers/functions.py` (`POST /api/v1/functions/create`, `/load/url`, `/sync`, `/id/{id}/toggle`). Non esiste un caricamento da cartella: `config/openwebui/functions/` conterrà i sorgenti, ma l'installazione richiede un passo esplicito (script con l'API, da definire nel piano del compose) |
| Carattere `#` | `MessageInput.svelte`: `#` è un carattere di innesco per la lista di suggerimenti (`char: '#'` con `CommandSuggestionList`; esiste anche l'escape `\#`). Il comportamento esatto con `#cliente:Rossi` va **verificato a runtime** (da verificare nel prototipo); il conflitto è probabile |

## Decisione

1. **Anteprima** resa dal core come messaggio markdown nello stream, con le entità evidenziate e il `draft_id`.
2. **"Approva e invia" (F-13) e modifica delle mascherature (F-12)** tramite Action Function: solo codice di collegamento che chiama il core sulla rete internal con la chiave interna (ADR 009). Stato, hash e utente li verifica il core; la Function non contiene logica di sicurezza.
3. **Filtri F-47**: parametri nel messaggio, interpretati dal core, come via primaria. Dato il probabile conflitto con `#`, non si usa `#cliente:`: sintassi proposta `[cliente=Rossi] [fascicolo=2026-014]`, da confermare sul prototipo. Una Filter Function (`inlet`) o `UserValves` è opzionale, per comodità, non per sicurezza.
4. **Pagina servita dal core: scartata.** Il core non ha porte esposte (TRD §2): servirebbe aprirne una (escalation WORKFLOW §7) oppure un proxy (scartato in ADR 004).
5. **Il prototipo E2E è rinviato alla fase cloud.** Questa ADR si basa sulla lettura del sorgente e potrà essere rivista dopo il prototipo.

## Alternative considerate

- Pagina HTML servita dal core: vedi sopra.
- Filter Function come via primaria per i filtri: dipende dall'installazione manuale e dal codice dentro Open WebUI; scartata come via primaria.

## Conseguenze

- Le Functions vanno installate a mano o con uno script sull'API; i loro sorgenti sono versionati in `config/openwebui/functions/`.
- Gli admin di Open WebUI possono modificare le Functions: sono fiducia per costruzione nell'MVP (ADR 009).
- La sintassi dei filtri è provvisoria fino al prototipo.

## Invarianti/requisiti toccati

INV-1 (l'approvazione è verificata dal core), F-11, F-12, F-13, F-47; TRD §2.1, §2.5.

## Esito del prototipo (piano 007, passo 1)

Data: 2026-12-01, Open WebUI v0.13.3, eseguito dall'owner nel browser.

- Funzionano: `input` e `confirmation` (`__event_call__`), `replace` e `message` (`__event_emitter__`, persistiti dopo il ricaricamento), attesa di 130 s senza interruzione, lettura di `/run/secrets/core_internal_key` e `GET http://core:8000/health` da `webui`.
- **Non affidabile: il contenuto del messaggio in `body.messages`.** Hash diverso dal testo emesso (lunghezza 121 contro 267). Quindi l'Action non può né verificare l'anteprima (D4 ridotto al solo hash) né leggere da essa `draft_id` e impronta.
- Decisione di progetto: l'Action identifica la bozza dallo stato del core (`GET /drafts/current` per utente e chat), chiede conferma con identificativo breve e impronta e chiama `POST /drafts/{id}/approve`; una nuova bozza fa scadere le precedenti della stessa conversazione. Verifiche e hash restano nel core. Stato dell'ADR invariato (Accettata).
