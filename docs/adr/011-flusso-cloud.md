# 011 — Flusso cloud: bozze, approvazione vincolata all'hash, contesto della conversazione e registro tamper-evident

Stato: Accettata
Data: 2026-12-01

## Contesto

La fase 5 rende reale `studio-cloud-anonimizzato` (TRD §4.2). L'owner ha accettato i limiti di recall dell'anonymizer (DEBT T-15, T-16) a condizione che l'anteprima con approvazione esplicita sia obbligatoria e non aggirabile (PRD F-11, F-13, INV-1). Restavano aperti: quale contesto si invia nei turni successivi, come legare l'approvazione a ciò che l'utente ha visto, chi approva (ADR 009), come rendere il registro tamper-evident senza nuovi servizi né segreti, come provare il flusso senza chiamate reali ad Anthropic. Il prototipo dell'Action su Open WebUI v0.13.3 (ADR 005, esito) ha mostrato che il testo del messaggio ricevuto dall'Action in `body.messages` non coincide con quello emesso dal core.

## Decisione

1. Unico percorso verso `litellm`: `POST /drafts/{id}/approve` (modulo `cloud/approve.py`, l'unico che importa il client di `litellm`). `/v1/chat/completions` in modalità cloud crea solo bozze. Verificato da un test strutturale (`tests/security/test_fail_closed_core.py`).
2. Bozza = byte JSON canonici del corpo inviato a `litellm`, cifrati (ADR 003); impronta SHA-256 di quei byte. L'approvazione richiede impronta coerente con quella salvata e con quella ricalcolata sui byte decifrati; controllo difensivo anti-fuga sui byte (nessun valore della tabella di corrispondenza, salvo quelli tolti dall'autore con F-12).
3. Il vincolo D4 (confronto del testo dell'anteprima) è ridotto al solo hash, perché l'Action non riceve il contenuto affidabile del messaggio. L'Action non legge il testo: chiede al core la bozza `pending` più recente dell'utente nella chat (`GET /drafts/current`, utente e chat dagli header), mostra una conferma con identificativo breve e impronta (da confrontare con l'ultima riga dell'anteprima) e chiama `approve` con l'impronta ricevuta. Una nuova bozza nella stessa conversazione fa scadere le precedenti `pending`: se ne approva una sola, la più recente.
4. Approva solo l'autore della bozza nella stessa chat (D2).
5. Contesto cloud: storico pseudonimizzato tenuto dal core per `chat_id` (turni cifrati salvati dopo l'invio); la cronologia di Open WebUI non è mai inviata (D1). Messaggi `system` del client e allegati esclusi (D6).
6. Registro append-only in SQLite: record `send` scritto nella stessa transazione della transizione `pending → approved` e prima della chiamata; record `result` dopo. Catena HMAC-SHA256 con chiave derivata da `audit_db_key` (HKDF, `info=llw/audit-chain/v1`, nessun nuovo segreto); trigger contro UPDATE e DELETE; verifica nell'export CSV (solo admin, ADR 009).
7. Nessun retry automatico (core e LiteLLM, `num_retries: 0`); un timeout dopo l'invio è registrato come esito `uncertain`.
8. Test E2E con `litellm` in `mock_response`, chiave sintetica fuori da `secrets/` e senza rete `egress` (`tests/integration/compose.test-cloud.yml`), mai usato in esercizio e mai citato da `compose.yml`.
9. LiteLLM espone l'alias stabile `studio-cloud` (D20); il modello reale (`CLOUD_MODEL`) è registrato nel registro.

## Alternative considerate

- Pagina di anteprima servita dal core: scartata in ADR 005 (porta esposta o proxy).
- Cronologia di Open WebUI pseudonimizzata a ogni turno: anteprime lunghe, testi già ri-identificati da ri-pseudonimizzare, rischio di includere legende e anteprime.
- Vincolo del testo dell'anteprima (D4) letto dall'Action: non fattibile dopo il prototipo.
- Catena SHA-256 semplice: ricalcolabile da chiunque abbia accesso al file del DB.
- Nuovo segreto dedicato alla catena: un file in più da gestire e salvare, senza beneficio rispetto alla derivazione con etichetta separata.
- Solo test con `MockTransport`: non provano configurazione e autenticazione reali del gateway (restano come test unit, affiancati dallo smoke E2E).

## Conseguenze

- L'impronta garantisce i byte che escono dal core; LiteLLM li riserializza verso il provider con lo stesso contenuto.
- L'utente potrebbe approvare un'anteprima più vecchia di quella corrente: la conferma mostra identificativo e impronta e le bozze precedenti scadono. Il rischio residuo è in DEBT.
- Il testo inviato è conservato cifrato nel registro e può contenere residui non mascherati: l'export CSV è riservato agli admin.
- La perdita di `audit_db_key` rende illeggibili mapping, bozze e testi del registro e inverificabile la catena: va inclusa nel backup (F-34) insieme al volume `core-data`. La catena non rileva il troncamento della coda del registro.
- Un admin Open WebUI può approvare a nome di altri tramite una Function (ADR 009, T-13).
- La cronologia locale di Open WebUI e quella cloud del core possono divergere: va spiegato agli utenti.
- Un solo worker uvicorn e una sola connessione SQLite (R8): aumentare i worker richiede una revisione.

## Invarianti/requisiti toccati

INV-1, INV-4, INV-5, INV-8 (primo endpoint admin reale), INV-11; F-11, F-12, F-13, F-14, F-15, F-16, F-17, F-20, F-21, F-22, F-49; TRD §2.1, §2.4, §2.5, §4.2, §5; ADR 002, 003, 005, 009.
