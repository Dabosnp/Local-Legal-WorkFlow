# 007 — Flusso cloud anonimizzato: bozze, anteprima obbligatoria, approvazione, invio, ri-identificazione e registro (fase 5)

Stato: CHIUSO (2026-12-05; approvato dall'owner il 2026-12-01)
Requisiti: F-02 (modalità Cloud reale), F-10 (tramite anonymizer), F-11, F-12 (Should, vedi D7), F-13, F-14, F-15, F-16, F-17, F-20, F-21, F-22, F-49 (solo punto di estensione: il RAG arriva in fase 6), NF-02, NF-05, NF-09 (PRD) · Sezioni TRD: 1.2, 2.1, 2.4, 2.5, 3.3, 4.2, 5, 7, 8
Criticità: **critica** (fail-closed INV-1/INV-11, mapping INV-4, log INV-5, registro, segreti (uso nuovo di `audit_db_key`), configurazione di `litellm`, Function eseguita dentro `webui`)
Branch: `feat/007-flusso-cloud`, da `main` a `07fd263`
ADR di riferimento: 002, 003, 004, 005, 009, 010; **nuova ADR 011 in bozza (sotto), da accettare prima del passo 2**

> **Fermo iniziale.** Il piano contiene decisioni architetturali (contesto multi-turno, vincolo dell'anteprima, catena del registro, provider finto nei test) e tocca le invarianti INV-1, INV-4, INV-11. Secondo WORKFLOW §1 e §7 il lavoro si ferma dopo il passo 1 (prototipo, solo documentazione) finché l'owner non ha deciso D1–D18 e accettato l'ADR 011. Nessun codice di produzione prima di allora.

## Obiettivo

Rendere reale il modello `studio-cloud-anonimizzato`: il core pseudonimizza il messaggio con l'anonymizer, crea una bozza cifrata e restituisce un'**anteprima obbligatoria** del testo esatto che verrà inviato; solo un'approvazione esplicita dell'autore, con hash coerente, porta all'invio tramite `litellm`; la risposta viene ri-identificata in locale e ogni invio è scritto in un registro tamper-evident esportabile in CSV dagli admin. Nessun percorso del codice raggiunge `litellm` senza bozza approvata (INV-1, INV-11), e i test lo dimostrano con un provider finto.

## Perimetro

- Incluso:
  - SQLite del core con colonne sensibili cifrate (ADR 003): conversazioni cloud, tabella di corrispondenza, bozze, turni cloud, registro;
  - client dell'anonymizer nel core con fail-closed su ogni errore e validazione del contratto (`/analyze`, TRD §2.2);
  - creazione della bozza e anteprima markdown (F-11) con parti mascherate evidenziate, legenda locale, impronta SHA-256 e avvisi sui limiti noti (DEBT T-15/T-16);
  - `GET /drafts/{id}`, `PATCH /drafts/{id}` (F-12, se D7 = sì), `POST /drafts/{id}/approve`;
  - client LiteLLM sulla rete `llm` (nessuna nuova rete), ri-identificazione con avviso per pseudonimi non riconducibili (F-15, F-16);
  - registro append-only con catena HMAC, verifica di integrità, `GET /audit/export?format=csv` (solo admin, ADR 009);
  - Action di Open WebUI "Approva e invia" (ADR 005) e, se D7 = sì, "Modifica mascherature", come puro codice di collegamento;
  - prompt di sistema fisso per il cloud; revisione della frase "nessun dato viene inviato a servizi esterni" del prompt locale (seguito del piano 004, DEBT F-23);
  - test INV-1, INV-4, INV-5, INV-11 lato core con provider finto (mai chiamate reali ad Anthropic nei test); smoke E2E con `litellm` in modalità `mock_response` senza internet;
  - punto di estensione per i brani dell'archivio in modalità cloud (F-49), oggi vuoto, coperto da test con un fornitore di contesto finto;
  - documentazione: TRD, ADR 005 (esito del prototipo), ADR 011, `docs/operations.md`, `docs/DEBT.md`, `CLAUDE.md`.
- Escluso:
  - RAG e `archivio-locale` reali (fase 6); il fornitore di contesto resta vuoto;
  - modifiche all'anonymizer (nessuna riga in `services/anonymizer/`; `eval-anon` non è un gate di questo piano);
  - limite di spesa nel core (ADR 002: budget non applicabile senza DB): si registra solo il costo, voce in DEBT;
  - export PDF (F-23 del PRD, Should);
  - JWT firmato per l'identità (DEBT T-13);
  - streaming della risposta cloud (D12);
  - rotazione della chiave `audit_db_key`;
  - nuovi servizi, reti, porte, immagini o dipendenze.

## Contesto

- Esistente in `main` (piani 003–006):
  - `services/core/llw_core/main.py` (`create_app(settings, client_factory)`, middleware `request_log`, handler degli errori), `settings.py` (`litellm_master_key`, `core_internal_key`, `audit_db_key_file` validato con `load_key`, `anonymizer_url`, `litellm_url`), `auth.py` (`require_internal_key`, `UserContext` con `chat_id`, `require_user`, `require_admin`), `errors.py` (catalogo italiano), `logging_json.py` (whitelist), `api/openai_compat.py`, `api/admin.py` (`make_admin_router`, senza route), `chat/placeholder.py` (segnaposto del cloud), `chat/prompt.py` (`SYSTEM_PROMPT` locale), `chat/sse.py`, `models_catalog.py`;
  - `services/core/storage/field_cipher.py` (`load_key`, `FieldCipher.encrypt/decrypt/blind_index`, ADR 003), già copiato nell'immagine;
  - `services/core/tests/conftest.py`, `fakes.py` (`FakeOllama`), `test_routes_protected.py` (ogni route tranne `/health`, `/ready` dipende da `require_internal_key`: copre in automatico le nuove route);
  - `compose.yml`: `core` su `internal` + `llm`, segreti `litellm_master_key`, `core_internal_key`, `audit_db_key` già montati; volume `core-data:/data/core`; `litellm` su `llm` + `egress` con `config/litellm/config.yaml` (`model_name: claude-sonnet-5-5`, `turn_off_message_logging: true`);
  - `scripts/secrets.ps1`: `audit_db_key` generato una sola volta, mai rigenerato;
  - anonymizer: `POST /analyze` (`AnalyzeRequest{text, conversation_id, known_entities[{type, value, pseudonym}]}` → `AnalyzeResponse{entities[{type,start,end,score,source}], pseudonymized_text, proposed_mapping[{pseudonym,type,value}]}`; errori 413 `text_too_large`, 503 `model_unavailable`/`busy`, 504 `timeout`, 500 `analysis_failed`); pseudonimi `[TIPO_N]` con `TIPO` in `CF, PIVA, IBAN, RG, TARGA, TELEFONO, EMAIL, DATA_NASCITA, PERSONA, SOCIETA, INDIRIZZO`; offset in code point Python e riferiti al testo **originale**;
  - `tests/security/test_fail_closed.py`, `test_mapping_leak.py`, `test_logs_no_pii.py`: oggi solo parte anonymizer ("la parte core arriva con la fase 5");
  - `tests/security/_webui_probe.py` (`run_in_webui`, restituisce solo metadati), `tests/integration/test_chat_local_smoke.py`.
- Nuovi file (proposta del planner; nomi adattabili, con annotazione nel Log):
  - `services/core/storage/db.py` (connessione, PRAGMA, migrazioni con `user_version`), `storage/schema.py` (DDL e registro delle colonne sensibili);
  - `services/core/llw_core/cloud/`: `__init__.py`, `store.py` (repository conversazioni/mapping/bozze/turni), `anonymizer_client.py`, `context.py` (fornitore di contesto, vuoto), `prompt.py` (prompt di sistema cloud), `payload.py` (costruzione e hash canonico), `drafts.py` (servizio bozze), `preview.py` (render markdown), `masking.py` (F-12), `reidentify.py`, `litellm_client.py`, `approve.py`;
  - `services/core/llw_core/audit/`: `__init__.py`, `chain.py` (append e verifica), `export.py` (CSV);
  - `services/core/llw_core/api/drafts.py`; route admin `/audit/export` in `api/admin.py`;
  - `config/openwebui/functions/approva_e_invia.py`, `config/openwebui/functions/modifica_mascherature.py` (D7);
  - `config/litellm/config.test.yaml`, `compose.test-cloud.yml` (D13, solo test);
  - test: vedi ogni passo.

## Passi

Regole comuni a tutti i passi:
- un commit per passo; **test scritti prima del codice** (il commit contiene test e codice insieme, ma i test vanno eseguiti rossi prima dell'implementazione e l'esito rosso annotato nel Log);
- comandi da PowerShell 5.1 alla radice del repository; test mirati del core con `uv run --directory services/core pytest …`, test di sicurezza con `uv run --project services/core pytest tests/security/…`;
- nessun valore reale: marker sintetici `MARKER-PII-<uuid4>` e codici da `llw_eval_anon.synth_codes`; fallimenti solo con `pytest.fail("<messaggio fisso>")`, mai `assert marker not in text`; mai `--showlocals`;
- ogni nuovo campo di log va nella whitelist di `logging_json.py` e nel relativo test; mai testi, valori, pseudonimi o hash del payload nei log (l'hash del payload non è un contenuto, ma resta fuori dai log per prudenza: compare solo nel registro);
- ogni nuova route riceve `require_internal_key` dal router (il test strutturale lo verifica);
- `mypy --strict` e `ruff` verdi a ogni passo.

### 0. Decisioni dell'owner e ADR 011 — **STOP**

- Azione: l'owner decide D1–D18 (sezione "Domande aperte") e accetta, modifica o respinge la bozza di ADR 011. Il planner aggiorna il piano con le scelte; lo stato passa ad APPROVATO solo dopo.
- File: nessuno oltre a questo piano.
- Verifica: le decisioni sono registrate nella sezione "Decisioni dell'owner" del piano (da aggiungere) con data.
- **Fatto il 2026-12-01.** L'owner ha approvato tutte le opzioni raccomandate da D1 a D20. Ha approvato in modo esplicito anche i due punti di escalation:
  - D9: catena HMAC con una chiave derivata via HKDF da `audit_db_key`, senza segreti nuovi (`audit_db_key` va incluso nel backup);
  - D13: provider finto nei test con una chiave sintetica fuori da `secrets/`; durante i test `litellm` resta solo sulla rete `llm`.

  La bozza di ADR 011, che registra queste scelte, è accettata nella forma di questo piano: al passo 17 diventa `docs/adr/011-*.md` con stato Accettata. Il piano è APPROVATO. Il passo 1 (prototipo) resta un punto di arresto se un controllo critico fallisce.

### 1. Prototipo E2E dell'Action su Open WebUI v0.13.3 (rinviato da ADR 005) — **STOP se un punto critico fallisce**

- Azione: con lo stack attivo, installare **a mano** una Function di prova (non versionata, scritta nella cartella scratch dell'implementer) e verificare a runtime:
  1. l'Action riceve `body` con `messages`, `id` del messaggio, `chat_id`, e `__user__` con `id` e `role`; il contenuto del messaggio assistente arriva **identico** a quello emesso dal core (prova con un messaggio contenente escape markdown, `<details>`, codice inline, righe vuote e spazi multipli: si confronta lo SHA-256 lato Action con quello atteso, si stampano solo i due booleani);
  2. `__event_emitter__`: tipi `status`, `message` (accodamento) e `replace` funzionano sul messaggio corrente; la modifica resta salvata dopo il ricaricamento della pagina;
  3. `__event_call__` di tipo `confirmation` e `input` (per F-12) funzionano e restituiscono il valore all'Action;
  4. un'Action che attende 120 s (`asyncio.sleep`) non viene interrotta da Open WebUI (timeout del client); se lo è, si misura il limite;
  5. il processo di `webui` (utente 10001) può leggere `/run/secrets/core_internal_key` (si stampa solo `True/False`) e raggiungere `http://core:8000/health`;
  6. l'Action si può abilitare globalmente o per il solo modello `studio-cloud-anonimizzato`;
  7. la resa markdown di Open WebUI per: blocco citazione con escape CommonMark, codice inline per i pseudonimi, `<details>`/`<summary>`, tabella, righe con due spazi finali (a capo);
  8. l'header `X-OpenWebUI-Chat-Id` arriva al core per le chat con `studio-cloud-anonimizzato` (verificabile dal log `request` del core con un campo booleano temporaneo nella Function, non nel core);
  9. [opzionale, D10] un'Action può far scaricare un file (CSV) al browser.
- File: solo `docs/plans/007-flusso-cloud.md` (Log del passo 1, esiti punto per punto) e `docs/adr/005-anteprima-e-filtri.md` (sezione "Esito del prototipo", stato invariato o "Superata da 011" a seconda dell'esito). La Function di prova viene rimossa da Open WebUI alla fine.
- Esito: se i punti 1, 2, 4 o 5 falliscono, l'implementer si ferma e segnala; il piano va rivisto (alternative in R1). I punti 3 e 7 condizionano solo F-12 e la resa: si annota e si prosegue con il ripiego indicato in D4/D19.
- Verifica:
  ```powershell
  .\run.ps1 up
  git diff --stat main -- docs/   # solo piano e ADR 005
  ```

### 2. Revisione del prompt di sistema locale e prompt di sistema cloud (seguito del piano 004, DEBT F-23)

- Test prima:
  - `services/core/tests/test_prompts.py` (nuovo): il prompt locale non contiene più l'affermazione assoluta "nessun dato viene inviato a servizi esterni" ma la versione scelta in D14; il prompt cloud (`cloud/prompt.py`, `CLOUD_SYSTEM_PROMPT`) è una costante italiana che spiega i segnaposto `[TIPO_N]` e chiede di riportarli **invariati** nella risposta, non contiene `{`, `%`, nomi di aziende o dettagli di configurazione;
  - i test esistenti sul prompt locale (`test_chat_completions.py`, INV-5 in `test_logs_no_pii.py`) restano verdi senza modifiche alla loro logica.
- Codice: `services/core/llw_core/chat/prompt.py`, `services/core/llw_core/cloud/__init__.py`, `cloud/prompt.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_prompts.py tests/test_chat_completions.py -v
  uv run --project services/core pytest tests/security/test_logs_no_pii.py -v
  ```

### 3. Database SQLite, schema e registro delle colonne sensibili (ADR 003)

- Test prima:
  - `services/core/tests/test_db.py`: apertura su `tmp_path`; PRAGMA `journal_mode=WAL`, `foreign_keys=ON`, `synchronous=FULL`; migrazione idempotente (`user_version` = 1, seconda apertura senza modifiche); una versione dello schema più alta di quella nota → il servizio non parte (errore senza dettagli);
  - `services/core/tests/test_schema_columns.py`: per ogni colonna di ogni tabella (letta da `PRAGMA table_info`) vale una sola delle due: è in `SENSITIVE_COLUMNS` ed è di tipo `BLOB`, oppure è in `PLAIN_COLUMNS` (ID, stati, timestamp, conteggi, tipi di entità, pseudonimi, hash). Una colonna non classificata fa fallire il test (mitiga "colonna sensibile dimenticata", ADR 003 Conseguenze);
  - `services/core/tests/test_db_file_no_plaintext.py`: si scrivono attraverso i repository (passi 4–5) valori marker in ogni colonna sensibile, si fa checkpoint e poi si leggono i byte grezzi di `llw.db`, `llw.db-wal`, `llw.db-shm`: nessun marker (né UTF-8 né UTF-16). Nel commit di questo passo il test usa direttamente `FieldCipher` + `store`; viene esteso ai passi successivi.
- Codice:
  - `services/core/storage/db.py`: `open_db(path) -> Database` con una sola connessione `sqlite3` (`check_same_thread=False`), `asyncio.Lock`, esecuzione in `asyncio.to_thread`; migrazioni in codice;
  - `services/core/storage/schema.py`: DDL (chiavi primarie UUID generate dall'applicazione, così l'AAD `tabella.colonna:<id>` è nota prima dell'INSERT):
    - `conversations(id, chat_id UNIQUE, user_id, created_at)`;
    - `mappings(id, conversation_id, pseudonym, type, value_enc BLOB, created_at, UNIQUE(conversation_id, pseudonym))`;
    - `drafts(id, conversation_id, user_id, chat_id, state CHECK IN ('pending','approved','sent','failed','expired'), payload_enc BLOB, payload_sha256, preview_sha256, entity_counts, manual_added, manual_removed, unmasked_enc BLOB, created_at, expires_at, approved_at)`;
    - `turns(id, conversation_id, seq, role, content_enc BLOB, created_at, UNIQUE(conversation_id, seq))` (solo se D1 = B);
    - `audit_log(seq INTEGER PRIMARY KEY, ts, event, user_id, user_name_enc BLOB, chat_id, draft_id, provider, model, payload_sha256, sent_text_enc BLOB, entity_counts, manual_added, manual_removed, outcome, error_type, prompt_tokens, completion_tokens, cost_usd, prev_mac, mac)`; trigger `BEFORE UPDATE` e `BEFORE DELETE` su `audit_log` con `RAISE(ABORT, 'append-only')`;
  - `settings.py`: `core_db_path: Path = /data/core/llw.db`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_db.py tests/test_schema_columns.py tests/test_db_file_no_plaintext.py -v
  .\run.ps1 test
  ```

### 4. Repository: conversazioni, tabella di corrispondenza e bozze cifrate

- Test prima (`services/core/tests/test_store.py`):
  - una conversazione è legata a `(chat_id, user_id)`: lo stesso `chat_id` con un altro `user_id` → errore `conversation_forbidden` (nessun riuso della tabella di corrispondenza tra utenti);
  - mapping: inserimento e rilettura; AAD `mappings.value:<id>`: un blob copiato in un'altra riga o colonna non si decifra (`DecryptionError` → errore del servizio, mai il valore);
  - bozza: `payload_enc` con AAD `drafts.payload:<id>`; stato iniziale `pending`; transizione atomica `pending → approved` con `UPDATE … WHERE id=? AND state='pending' AND payload_sha256=? AND expires_at>?` (rowcount 1), seconda transizione → 0;
  - `repr` dei record senza valori (marker, `pytest.fail` fisso).
- Codice: `services/core/llw_core/cloud/store.py`; `FieldCipher` costruito una volta in `create_app` da `load_key(settings.audit_db_key_file)` e messo in `app.state` (la chiave non è conservata altrove).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_store.py tests/test_db_file_no_plaintext.py -v
  ```

### 5. Registro tamper-evident: append, catena HMAC, verifica (F-20, F-21)

- Test prima (`services/core/tests/test_audit_chain.py`):
  - `append` calcola `mac = HMAC-SHA256(k_audit, prev_mac || canonical(record))`, con `canonical` = JSON ordinato dei campi in chiaro + SHA-256 del blob cifrato `sent_text_enc` (così la verifica non richiede di decifrare) e `k_audit` derivata con HKDF da `audit_db_key` con `info=b"llw/audit-chain/v1"` (D9);
  - `verify()` → `ok` su una catena integra; dopo aver rimosso i trigger e alterato un campo, cancellato una riga o scambiato due righe con SQL grezzo → `broken_at=<seq>`;
  - `UPDATE` e `DELETE` su `audit_log` falliscono per il trigger;
  - nessun campo del registro contiene la tabella di corrispondenza: lo schema non ha colonne di valori reali oltre a `user_name_enc` (nome del collaboratore, non del cliente) e `sent_text_enc` (testo pseudonimizzato);
  - scrittura fallita (DB in sola lettura simulato) → eccezione tipizzata `AuditWriteError` senza contenuti.
- Codice: `services/core/llw_core/audit/chain.py`; estensione minima di `storage/field_cipher.py` con un metodo `derive_subkey(info: bytes) -> bytes` (o funzione equivalente), coperto da `test_field_cipher.py` (le etichette esistenti non cambiano: formato v1 congelato).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_audit_chain.py tests/test_field_cipher.py -v
  ```

### 6. Client dell'anonymizer nel core, fail-closed (INV-1, F-17)

- Test prima (`services/core/tests/test_anonymizer_client.py`, `httpx.MockTransport`):
  - payload inviato: `text`, `conversation_id` (UUID interno della conversazione, **non** il `chat_id`), `known_entities` decifrate dalla tabella di corrispondenza;
  - 200 valido → `Analysis` tipizzata;
  - ognuno di questi esiti → `CoreError(anon_blocked)` (o un codice più specifico per il testo troppo lungo) e **nessuna** chiamata successiva: 413, 503 `model_unavailable`, 503 `busy`, 504, 500, altro status, `ConnectError`, `ReadTimeout` (`ANON_TIMEOUT_S`, default 25 s, maggiore dei 20 s dell'anonymizer), JSON non valido, campi mancanti;
  - **verifiche difensive del core sul 200** (prima di creare la bozza): ogni token `[TIPO_N]` del testo pseudonimizzato è in `proposed_mapping`; ogni voce che riusa uno pseudonimo noto ha lo stesso valore; nessun valore della mappa (almeno 4 caratteri, parola intera, senza maiuscole) compare nel testo pseudonimizzato; violazione → blocco;
  - il corpo d'errore dell'anonymizer non viene mai letto nei log né propagato (marker nel corpo).
- Codice: `services/core/llw_core/cloud/anonymizer_client.py`; `errors.py` con i nuovi codici e testi italiani (tabella proposta in "Catalogo"); `settings.py` (`anon_timeout_s`).
- Catalogo proposto (testi costanti, da rivedere in review):

  | Codice | Status | Messaggio |
  |---|---|---|
  | `anon_blocked` | 503 | "Nessun invio: l'anonimizzazione non è riuscita. Nessun dato è uscito dallo studio. Riprovare; se il problema persiste usare «studio-locale»." |
  | `anon_text_too_large` | 413 | "Nessun invio: il testo è troppo lungo per l'anonimizzazione. Ridurlo o dividerlo." |
  | `chat_id_missing` | 400 | "Nessun invio: conversazione non identificata. Aprire una nuova chat e riprovare." |
  | `conversation_forbidden` | 403 | "Questa conversazione appartiene a un altro utente." |
  | `draft_not_found` | 404 | "Bozza non trovata." |
  | `draft_forbidden` | 403 | "Solo l'autore della bozza può approvarla o modificarla." |
  | `draft_expired` | 410 | "La bozza è scaduta: nessun dato è stato inviato. Inviare di nuovo il messaggio." |
  | `draft_already_used` | 409 | "Questa bozza è già stata approvata: nessun nuovo invio." |
  | `draft_changed` | 409 | "L'anteprima non corrisponde più alla bozza: nessun dato è stato inviato. Usare l'anteprima più recente." |
  | `audit_unavailable` | 503 | "Nessun invio: il registro degli invii non è scrivibile." |
  | `cloud_unavailable` | 503 | "Il servizio cloud non è raggiungibile: nessun dato è stato inviato." |
  | `cloud_timeout` | 504 | "Il servizio cloud non ha risposto in tempo. Il testo approvato potrebbe essere stato ricevuto: l'invio è annotato nel registro." |
  | `cloud_error` | 502 | "Errore del servizio cloud. L'invio è annotato nel registro." |

- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_anonymizer_client.py tests/test_errors.py -v
  ```

### 7. Costruzione del payload, hash canonico e servizio bozze (con punto di estensione F-49/INV-11)

- Test prima (`services/core/tests/test_drafts_service.py`):
  - il payload è `{"model": <alias>, "messages": [system cloud, …contesto D1…, user pseudonimizzato], "max_tokens": …, "temperature": …}` (SUPERATO: `temperature` è stato rimosso dal payload nel fix round 1, finding 10, `0f007bc`; qui resta il testo originale) serializzato in forma canonica (`json.dumps(sort_keys=True, separators=(",",":"), ensure_ascii=False).encode("utf-8")`); `payload_sha256` = SHA-256 di **quei byte**, che sono esattamente il corpo HTTP inviato al passo 11 (D17);
  - si pseudonimizza solo l'ultimo messaggio `user` del client; i `system` del client e i messaggi precedenti di Open WebUI non entrano nel payload (D1, D6); contenuto a parti → concatenazione delle parti testuali come nel locale;
  - con D1 = B: i turni precedenti (pseudonimizzati, letti da `turns`) entrano nel payload; i pseudonimi restano stabili tra i turni (F-14) tramite `known_entities`;
  - fornitore di contesto (`cloud/context.py`, `ContextProvider` con `passages(user, query) -> list[Passage]`): oggi `EmptyContextProvider`. Con un fornitore finto che restituisce un brano con marker, il brano passa dall'anonymizer **nella stessa chiamata** della domanda, compare nel payload solo pseudonimizzato e nella bozza; nessuna chiamata a `litellm` (INV-11);
  - nessun `chat_id` → `chat_id_missing`, nessuna chiamata all'anonymizer;
  - qualunque errore del passo 6 → nessuna bozza scritta, nessuna riga di mapping nuova;
  - `entity_counts` contiene solo tipi e conteggi;
  - scadenza: `expires_at = created_at + DRAFT_TTL_S` (D11).
- Codice: `cloud/payload.py`, `cloud/context.py`, `cloud/drafts.py`; `settings.py` (`cloud_model_alias`, `cloud_model_name` per il registro, `cloud_max_tokens`, `draft_ttl_s`).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_drafts_service.py -v
  ```

### 8. Anteprima markdown (F-11) e ri-identificazione (F-15, F-16), funzioni pure

- Test prima:
  - `services/core/tests/test_preview_render.py`:
    - il blocco "testo che verrà inviato" contiene **tutti** i messaggi del payload (sistema fisso e contesto in `<details>` se D5 = sì) e, tolto l'escape, riproduce **carattere per carattere** il contenuto dei messaggi del payload (test di andata e ritorno con un parser minimale dell'escape, su testi con `* _ # > | ` [ ] < >`, spazi multipli, righe vuote, CRLF, emoji, caratteri fuori dal BMP);
    - ogni token `[TIPO_N]` è evidenziato (codice inline, D19) e nient'altro lo è; un testo dell'utente che contiene già `` `x` `` o `[PERSONA_1]` scritto a mano non produce evidenziazioni false né rompe l'escape;
    - legenda `pseudonimo | tipo | valore` solo se D3 = sì, sempre in `<details>` e marcata "visibile solo su questo computer";
    - riepilogo per tipo ("2 persone, 1 codice fiscale…"), avviso fisso sui limiti noti (iniziali, nomi in ordine invertito, società senza forma giuridica: DEBT T-15/T-16) e invito a controllare prima di premere «Approva e invia»;
    - piè di pagina con `draft_id` e impronta completa in una forma che l'Action riconosce con un'espressione regolare ancorata all'ultima riga; un testo dell'utente che imita il piè di pagina non viene riconosciuto (è escapato e non è l'ultima riga);
    - `preview_sha256` = SHA-256 del markdown reso (D4);
    - offset: l'anteprima è resa nel core, nessun offset esce dal core (chiude DEBT T-04 per l'MVP, da annotare al passo 17).
  - `services/core/tests/test_reidentify.py`:
    - ogni token noto della conversazione è sostituito con il valore reale; token sconosciuti restano e producono un avviso italiano con il solo elenco dei token (F-16); forme alterate (`PERSONA_1` senza parentesi, `[Persona 1]`, `[PERSONA_01]`) producono un avviso "segnaposto non riconosciuto" senza sostituzione;
    - i valori rimossi dall'utente con F-12 non sono token e non vengono toccati;
    - la funzione non registra nulla nei log (AST: niente `logging`/`print` in `preview.py` e `reidentify.py`).
- Codice: `cloud/preview.py`, `cloud/reidentify.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_preview_render.py tests/test_reidentify.py -v
  ```

### 9. `studio-cloud-anonimizzato` in `/v1/chat/completions`: bozza e anteprima, mai invio

- Test prima (`services/core/tests/test_chat_cloud.py`; transport che risponde ad `anonymizer:8000` e **fallisce con `pytest.fail`** su `litellm`):
  - con e senza streaming: 200, una sola richiesta all'anonymizer, **zero** richieste a `litellm`, una bozza `pending` nel DB, risposta con l'anteprima del passo 8;
  - ogni errore del passo 6/7 → risposta d'errore italiana (prima dello stream: JSON con status; il testo dice che nulla è stato inviato), nessuna bozza, zero richieste a `litellm`;
  - il segnaposto `TEXTS[STUDIO_CLOUD_ANONIMIZZATO]` viene rimosso; `archivio-locale` resta segnaposto (test esistenti invariati);
  - log `chat_completion` con `outcome="draft_created"` o `"draft_blocked"`, `draft_id`, `count` delle entità; nessun testo.
- Codice: `api/openai_compat.py`, `chat/placeholder.py`, `cloud/drafts.py` (collegamento), `logging_json.py` (`draft_id`).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_chat_cloud.py tests/test_placeholder.py tests/test_chat_completions.py -v
  ```

### 10. API delle bozze: `GET /drafts/{id}` e `PATCH /drafts/{id}` (F-12, solo se D7 = sì per la PATCH)

- Test prima (`services/core/tests/test_drafts_api.py`):
  - `GET`: solo l'autore (D2) → `{draft_id, state, expires_at, payload_sha256, preview_markdown, pseudonymized_messages, entity_counts}`; altro utente → 403; inesistente → 404; nessun valore della legenda se D3 = no;
  - `PATCH` con `{"expected_sha256", "add": [{"text", "type"}], "remove": ["[PERSONA_2]"]}`:
    - `add`: tutte le occorrenze letterali (parola intera, senza maiuscole) del testo nei messaggi della bozza diventano un nuovo pseudonimo del tipo indicato (o quello già esistente per lo stesso valore), aggiunto alla mappa; il valore deve comparire nel testo, altrimenti 422 senza eco;
    - `remove`: il token torna al valore reale nei messaggi della bozza; il valore viene registrato in `unmasked_enc` (cifrato) così il controllo anti-fuga del passo 11 lo accetta solo per questa bozza;
    - `expected_sha256` diverso dall'attuale → 409 `draft_changed`;
    - ricalcolo di `payload_sha256`, `preview_sha256`, `manual_added`, `manual_removed`; risposta con la nuova anteprima;
    - bozza non `pending` o scaduta → 409/410;
  - nessun valore di `add`/`remove` nei log né nei corpi d'errore.
- Codice: `api/drafts.py` (router con `require_internal_key` e `require_user`), `cloud/masking.py`, `main.py` (`include_router`).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_drafts_api.py tests/test_routes_protected.py -v
  ```

### 11. Client LiteLLM e `POST /drafts/{id}/approve`: verifica, registro write-ahead, invio, ri-identificazione

- Test prima:
  - `services/core/tests/test_litellm_client.py` (`MockTransport`):
    - `POST {litellm_url}/v1/chat/completions` con `Authorization: Bearer <litellm_master_key>`, corpo = **byte esatti** della bozza (`content=`, non `json=`), `Content-Type: application/json`; nessun retry del core (D15);
    - lettura di `choices[0].message.content`, `usage`, header `x-litellm-response-cost`;
    - `ConnectError` → `cloud_unavailable` (esito registro `not_sent`); `ReadTimeout` → `cloud_timeout` (esito `uncertain`); 4xx/5xx → `cloud_error` (esito `provider_error`); corpo d'errore mai letto nei log.
  - `services/core/tests/test_approve.py`:
    - corpo `{"draft_sha256", "preview_markdown"}` (il secondo solo se D4 = sì e il prototipo lo consente);
    - ordine delle verifiche, ciascuna con **zero** richieste a `litellm` se fallisce: bozza esistente (404) → autore (403, D2) → stato `pending` (409) → non scaduta (410) → `draft_sha256` uguale a quello salvato (409) → SHA-256 ricalcolato sui byte decifrati uguale a quello salvato (409, rileva un DB alterato) → `preview_markdown` uguale al render attuale, a meno di fine riga normalizzati (409, D4) → controllo anti-fuga sui byte (nessun valore della mappa della conversazione, tranne quelli in `unmasked_enc`; 409/500 senza eco) → transizione atomica `pending → approved` **e** record di registro `event="send"` nella **stessa transazione** (se la scrittura fallisce: `audit_unavailable`, nessun invio);
    - solo dopo il commit: chiamata a `litellm`; poi record `event="result"` con esito, token e costo; stato `sent` o `failed`; con D1 = B salvataggio dei turni pseudonimizzati (domanda e risposta);
    - risposta `{"content": <testo ri-identificato>, "warnings": [...], "audit_seq": n}`;
    - due approvazioni concorrenti della stessa bozza (`asyncio.gather`) → una sola richiesta a `litellm`, l'altra 409;
    - un byte alterato in `payload_enc` (SQL grezzo) → `DecryptionError` → blocco, nessuna richiesta;
    - log `cloud_send` con `draft_id`, `outcome`, `duration_ms`, token, nessun testo.
- Codice: `cloud/litellm_client.py`, `cloud/approve.py`, `api/drafts.py`, `settings.py` (`cloud_timeout_s`, default 120), `logging_json.py` (`audit_seq`, `cost_usd` se ammessi in review).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_litellm_client.py tests/test_approve.py -v
  .\run.ps1 test
  ```

### 12. Export CSV del registro, solo admin (F-22, ADR 009)

- Test prima (`services/core/tests/test_audit_export.py`):
  - `GET /audit/export?format=csv`: chiave interna + ruolo `admin`; non admin → 403; chiave errata con ruolo admin → 401; `format` diverso → 422;
  - CSV UTF-8 con BOM (apertura corretta in Excel) e separatore `;` (D10), intestazioni italiane: data/ora, utente, provider, modello, evento, esito, entità mascherate per tipo, correzioni manuali, token, costo stimato, impronta, testo inviato (pseudonimizzato, se D8 lo include), `integrita` (`OK` / `ALTERATO`) calcolata con `verify()`;
  - neutralizzazione delle formule: celle che iniziano con `= + - @ \t \r` prefissate con `'`;
  - nessun valore della tabella di corrispondenza nel CSV (marker come valore reale, testo inviato pseudonimizzato);
  - log `audit_export` con conteggio righe ed esito, senza contenuti.
- Codice: `audit/export.py`, `api/admin.py` (prima route reale del router admin), `main.py`.
- [D10] Se approvato, `run.ps1 audit-export`: esegue l'export dal namespace di `webui` (come `_webui_probe`) e scrive `exports\registro-<data>.csv` sull'host (cartella esclusa da git); test statico in `tests/security/test_run_ps1_static.py` (ASCII, nessuna stampa del contenuto).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_audit_export.py tests/test_routes_protected.py -v
  uv run --project services/core pytest tests/security/test_run_ps1_static.py -v
  ```

### 13. Test di sicurezza lato core: INV-1, INV-11, INV-4, INV-5

- Test (sono il contenuto del passo; le parti già scritte ai passi 6–12 si spostano o si richiamano qui, senza indebolirle):
  - `tests/security/test_fail_closed.py`, parte core (nuova sezione; la parte anonymizer resta invariata):
    - matrice "nessun invio": per ogni esito dell'anonymizer (6 casi), per ogni verifica dell'approvazione (8 casi), per errore del registro, per bozza alterata → zero richieste a `litellm` (transport spia) e nessun record `send`;
    - `chat/completions` con `studio-cloud-anonimizzato`, in qualunque esito, non chiama mai `litellm`;
    - **unico percorso**: test strutturale AST + runtime: `LiteLLMClient` è importato solo da `cloud/approve.py`, e `approve` è chiamato solo dalla route `POST /drafts/{id}/approve`; nessun'altra route raggiunge `litellm_url` (si invocano tutte le route registrate con input validi e transport spia);
    - nessuna variabile d'ambiente o impostazione salta l'anteprima o l'approvazione (`CLOUD_AUTO_APPROVE`, `SKIP_PREVIEW`, `LLW_CLOUD_DIRECT`, `DRAFT_TTL_S=0`): sempre bozza e mai invio senza approve; `Settings` con `extra="forbid"` rifiuta chiavi sconosciute;
    - INV-11: fornitore di contesto finto con marker → il marker raggiunge `litellm` solo dopo approve e solo pseudonimizzato; senza approve, zero richieste;
    - approvazione dello stesso utente con un `chat_id` diverso → 403 (D2).
  - `tests/security/test_mapping_leak.py`, parte core:
    - marker come valore reale (persona e CF sintetici): assente dal corpo inviato a `litellm`, dalle colonne in chiaro del DB, dai byte di `llw.db*`, dal CSV, dai log, dai `repr` di `Draft`, `MappingRow`, `Analysis`, `AuditRecord`, e da `str()` delle eccezioni dei moduli `cloud/` e `audit/`;
    - AST: `cloud/*.py` e `audit/*.py` non chiamano `print` e loggano solo nomi di evento costanti.
  - `tests/security/test_logs_no_pii.py`, parte core: flusso completo (chat cloud, GET, PATCH con `add`/`remove`, approve, export) con marker nel prompt, nella risposta finta del provider, nei corpi d'errore di anonymizer e provider: nessun marker in log, stdout, stderr e nei corpi d'errore; controllo positivo sugli eventi `draft_created`, `cloud_send`, `audit_export`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_fail_closed.py tests/security/test_mapping_leak.py tests/security/test_logs_no_pii.py -v
  uv run --project services/core mypy --config-file services/core/pyproject.toml tests/security
  .\run.ps1 test-security
  ```

### 14. Action di Open WebUI "Approva e invia" e "Modifica mascherature" (ADR 005)

- Test prima (`services/core/tests/test_owui_actions.py`, carica i file per percorso con `importlib.util`):
  - statico (AST): import ammessi solo dalla libreria standard (`json`, `re`, `urllib.request`, `typing`, `asyncio`) e `pydantic`; l'unico URL è `http://core:8000/drafts/…`; nessuna stringa `litellm`, `anonymizer`, `ollama`; la chiave si legge solo da `/run/secrets/core_internal_key` e non viene mai inserita in messaggi, eventi o eccezioni;
  - funzionale con un core finto (monkeypatch di `urllib.request.urlopen`):
    - estrae `draft_id` e impronta dall'**ultima riga** del messaggio; messaggio senza piè di pagina → notifica italiana "Questo messaggio non contiene una bozza da approvare", nessuna chiamata;
    - invia gli header d'identità da `__user__` (`X-OpenWebUI-User-Id`, `-Role`, `-Chat-Id`) e il corpo `{draft_sha256, preview_markdown}`;
    - mostra lo stato "Invio in corso…" e accoda la risposta ri-identificata e gli avvisi sotto l'anteprima (D12, secondo l'esito del prototipo);
    - con errore del core mostra il messaggio italiano del catalogo, senza dettagli;
    - nessuna logica di sicurezza: nessuna decisione basata su ruolo, stato o hash (le verifiche sono del core);
  - "Modifica mascherature" (D7): finestre `input` per "testo da mascherare" + tipo e per "pseudonimo da togliere" (con conferma esplicita "il valore verrà inviato in chiaro"), `PATCH` e sostituzione del messaggio con la nuova anteprima (`replace`).
- Codice: `config/openwebui/functions/approva_e_invia.py`, `config/openwebui/functions/modifica_mascherature.py`; `docs/operations.md` (installazione manuale: Pannello di amministrazione → Funzioni → Importa; abilitazione globale o sul modello cloud; verifica con un messaggio di prova).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_owui_actions.py -v
  uv run --project services/core python tests/security/check_secrets.py
  ```

### 15. Compose, configurazione di LiteLLM e override di test con provider finto (D13, D15, D20)

- Test prima:
  - `tests/security/test_networks.py`, `test_secrets.py`, `test_webui_config.py`, `test_litellm_config.py`: **invariati** e verdi con `compose.yml` aggiornato;
  - `tests/security/test_compose_test_override.py` (nuovo): `compose.yml` e `compose.gpu.yml` non citano `config.test.yaml` né `compose.test-cloud.yml`; nell'override renderizzato `litellm` ha solo la rete `llm` (`networks: !override [llm]`, nessun egress), monta `config.test.yaml`, usa per `anthropic_api_key` un file sintetico generato in una cartella temporanea fuori da `secrets/`; `config.test.yaml` ha `mock_response` per il modello e `turn_off_message_logging: true`;
  - `test_litellm_config.py` esteso (non indebolito): `num_retries: 0` (D15) se la chiave esiste nella versione fissata (da verificare sul sorgente di v1.108.3 e annotare); alias del modello come in D20.
- Codice: `compose.yml` (environment del core: `CLOUD_MODEL`, `ANON_TIMEOUT_S`, `CLOUD_TIMEOUT_S`, `DRAFT_TTL_S`, con default; nessuna modifica a reti, porte, segreti), `.env.example` (nuove variabili commentate, nessun segreto), `config/litellm/config.yaml` (D15, D20), `config/litellm/config.test.yaml`, `compose.test-cloud.yml`, `.gitignore` (`exports/` se D10).
- Verifica:
  ```powershell
  docker compose config --quiet
  docker compose -f compose.yml -f compose.test-cloud.yml config --quiet
  uv run --project services/core pytest tests/security -v
  ```

### 16. Smoke E2E del flusso cloud con provider finto e test manuale nel browser

- Test (`tests/integration/test_cloud_flow.py`, `@pytest.mark.docker`):
  - precondizione: stack avviato con l'override (`docker compose -f compose.yml -f compose.test-cloud.yml up -d --build --wait`); il test **fallisce** (non salta) se `litellm` ha la rete `egress` (controllo con `docker inspect`), così non può mai raggiungere Anthropic;
  - via `_webui_probe` esteso con estrattori di soli metadati (`draft_id`, impronta, booleani "marker presente nell'anteprima/nella risposta", conteggio avvisi):
    1. chat `studio-cloud-anonimizzato` con un nome e un CF sintetici + marker → 200, anteprima con almeno 2 token evidenziati, valori assenti dal testo da inviare;
    2. approve con impronta errata → 409; con quella giusta → 200; la risposta finta (`mock_response` con `[PERSONA_1]` e `[PERSONA_99]`) torna con il nome sintetico al posto di `[PERSONA_1]` e un avviso per `[PERSONA_99]`;
    3. seconda approve → 409;
    4. export CSV come admin → una riga `send` e una `result`, `integrita` `OK`, nessun valore reale;
    5. `docker compose logs --since <t0>` di tutti i servizi: nessun marker, nome o CF; controllo positivo su `draft_created` e `cloud_send` nei log del core;
    6. anonymizer fermo (`docker compose stop anonymizer`) → messaggio "Nessun invio…", zero eventi `cloud_send`; poi `start`.
  - Alla fine lo stack viene riportato alla configurazione normale (`.\run.ps1 up`), annotato nel Log.
- Test manuale dell'owner nel browser (procedura in `docs/operations.md`, esito nel Log): installazione delle Action; messaggio cloud con dati sintetici; lettura dell'anteprima; modifica di una mascheratura; approvazione; risposta con nomi ripristinati; tentativo di approvare due volte; export del registro; verifica che senza premere «Approva e invia» non compaia nessun evento `cloud_send` nei log.
- Verifica:
  ```powershell
  docker compose -f compose.yml -f compose.test-cloud.yml up -d --build --wait
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_cloud_flow.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  .\run.ps1 up
  .\run.ps1 test-security
  ```

### 17. Documentazione, debito e Stato

- File:
  - `docs/TRD.md`: §2.1 (corpo e codici di `approve`, `PATCH`, registro con catena HMAC, DB), §4.2 (registro write-ahead, verifica dell'anteprima), §5 (`CLOUD_MODEL`, `ANON_TIMEOUT_S`, `CLOUD_TIMEOUT_S`, `DRAFT_TTL_S`), §9 (ADR 011);
  - `docs/adr/011-flusso-cloud.md` (dalla bozza sotto, stato Accettata con le decisioni dell'owner); `docs/adr/005-anteprima-e-filtri.md` (esito del prototipo);
  - `docs/operations.md`: modalità cloud per l'utente (cosa esce e cosa no), installazione delle Action, export del registro, codici d'errore, cosa fare con un esito `uncertain`, smoke con l'override;
  - `docs/DEBT.md`: T-04 chiusa (offset mai fuori dal core); F-23 aggiornata con la decisione D14; nuove voci: limite di spesa nel core (ADR 002), conservazione di bozze, mapping e registro (D11), allegati e messaggi di sistema esclusi in cloud (D6), legenda in Open WebUI (D3), header non firmati anche per l'approvazione (T-13), esito `uncertain`;
  - `docs/licenses.md`: nessuna nuova dipendenza (da confermare con `test_dependency_pins.py`);
  - `CLAUDE.md`: Stato (piano 007), ADR 011, tabella Comandi se D10 aggiunge `audit-export`;
  - `README.md`: modalità cloud.
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  uv run --project services/core python tests/security/check_secrets.py
  uv run --project services/core python tests/security/check_image_pins.py
  git status
  ```

## Criteri di accettazione

- [x] Decisioni D1–D18 registrate e ADR 011 accettata prima del passo 2; esito del prototipo (passo 1) registrato nel Log e in ADR 005.
- [x] `.\run.ps1 test` verde (ruff, `mypy --strict`, pytest di core e anonymizer); nessun file in `services/anonymizer/` modificato (`git diff --stat main -- services/anonymizer` vuoto).
- [x] `.\run.ps1 test-security` verde con e senza stack, compresi `test_egress.ps1` e i test di 003–006 **senza modifiche** che li indeboliscano.
- [x] `test_fail_closed.py` (parte core): in nessuno dei casi di errore, verifica fallita, registro non scrivibile o bozza alterata viene fatta una richiesta a `litellm`; `chat/completions` cloud non chiama mai `litellm`; l'unico percorso verso `litellm` è `POST /drafts/{id}/approve` (test strutturale); nessuna impostazione salta l'anteprima.
- [x] INV-11: con un fornitore di contesto finto, i brani raggiungono `litellm` solo pseudonimizzati, nell'anteprima e dopo approve.
- [x] `test_mapping_leak.py` (parte core): valori reali assenti dal payload verso `litellm`, dal DB in chiaro e dai byte dei file `llw.db*`, dal CSV, dai log e dai `repr`.
- [x] `test_schema_columns.py`: ogni colonna è classificata; quelle sensibili sono BLOB cifrati.
- [x] `test_audit_chain.py`: alterazione, cancellazione o riordino di righe rilevati da `verify()`; `UPDATE`/`DELETE` bloccati.
- [x] Doppia approvazione concorrente → un solo invio; impronta errata → 409 senza invio; bozza scaduta → 410.
- [x] L'anteprima riproduce carattere per carattere il testo del payload (test di andata e ritorno) e evidenzia tutti e soli i pseudonimi.
- [x] Ri-identificazione: token noti sostituiti, token sconosciuti o alterati segnalati (F-16).
- [x] Export CSV solo admin, con colonna di integrità e neutralizzazione delle formule.
- [x] Action: test statici e funzionali verdi; nessuna logica di sicurezza nella Function.
- [x] Smoke `tests/integration/test_cloud_flow.py` verde con l'override, con `litellm` senza egress verificato dal test.
- [x] Test manuale dell'owner nel browser eseguito e registrato nel Log.
- [x] `check_secrets.py`, `check_image_pins.py` → 0; `docker compose config --quiet` ok; nessuna nuova dipendenza, immagine, rete, porta o segreto.
- [x] TRD, ADR 005/011, `operations.md`, `DEBT.md`, `README.md`, Stato di `CLAUDE.md` aggiornati.

## Rischi e invarianti toccate

Invarianti:
- **INV-1** (cuore del piano): pseudonimizzazione riuscita → bozza → approvazione dell'autore → hash coerente, con verifica difensiva nel core oltre a quella dell'anonymizer; registro write-ahead prima dell'invio.
- **INV-11**: punto di estensione del contesto già passante per anonymizer, anteprima e hash; test con fornitore finto.
- **INV-4**: la tabella di corrispondenza vive solo cifrata nel DB del core; mai nel payload, nel registro, nei log. La legenda dell'anteprima (D3) mostra valori reali solo dentro `webui`, che conserva comunque già il testo originale.
- **INV-5**: nuovi eventi di log solo con ID, conteggi, durate, esiti.
- **INV-2, INV-3**: nessuna nuova rete né segreto in produzione; l'override di test toglie l'egress a `litellm` e usa una chiave sintetica (escalation, D13).
- **INV-6**: nessuna nuova immagine.
- **INV-8**: `/audit/export` è il primo endpoint admin reale: chiave interna + ruolo admin.

Rischi:
- **R1. Comportamento reale delle Action su v0.13.3** (passo 1). Se l'Action non riceve il contenuto esatto del messaggio, si rinuncia al vincolo dell'anteprima (D4) e resta il solo hash; se l'Action viene interrotta prima della risposta del cloud (punto 4), alternative: approvazione asincrona (l'Action approva e un secondo messaggio "Ricarica risposta" legge il risultato) o messaggio successivo dell'utente che il core riconosce come richiesta del risultato. Entrambe da decidere con l'owner: non si improvvisa.
- **R2. Anteprima modificata a mano.** In Open WebUI l'utente può modificare il testo di un messaggio dell'assistente: senza D4, vedrebbe un testo diverso da quello che parte. Mitigazione D4; in ogni caso il core invia solo i byte della bozza.
- **R3. Residui non mascherati (T-15/T-16).** L'anteprima è l'unica mitigazione: avviso fisso sui casi noti, F-12 per correggere. Il testo inviato, che può contenere residui, è cifrato nel registro.
- **R4. Esito incerto.** Un timeout dopo l'invio significa che il testo può essere arrivato al provider: il record `send` è già scritto (write-ahead) e il `result` vale `uncertain`; nessun nuovo invio automatico.
- **R5. Collisione con pseudonimi scritti dall'utente.** Un testo che contiene già `[PERSONA_1]` scritto a mano verrebbe ri-identificato. Proposta: l'anonymizer non lo tocca; il core segnala nell'anteprima i token presenti già nel testo originale (da valutare in review, voce DEBT se rinviata).
- **R6. Identità non firmata.** L'approvazione si basa sugli header di `webui` con chiave interna (ADR 009, T-13): un admin Open WebUI può approvare a nome di altri tramite una Function. Rischio già accettato; da ricordare in ADR 011.
- **R7. Crescita del DB e conservazione.** Bozze, turni e mapping crescono: D11 propone scadenza e pulizia dei payload; la conservazione del registro è una domanda per i clienti.
- **R8. Concorrenza SQLite** con un solo worker uvicorn e `asyncio.to_thread`: lock applicativo e transazioni brevi; se in futuro si aumentano i worker, serve rivedere (nota in TRD).
- **R9. Latenza.** L'anteprima richiede l'anonymizer (circa 3–5 s per 2.000 parole, DEBT F-21) più il render; il cloud fino a `CLOUD_TIMEOUT_S`.
- **R10. Byte esatti.** LiteLLM riserializza il corpo prima di inoltrarlo ad Anthropic: l'hash garantisce cosa esce dal **core**, non i byte esatti verso il provider. Il contenuto testuale è lo stesso; da dire chiaramente in ADR 011.

## Domande aperte / ADR necessarie

### Decisioni dell'owner (D1–D18, con raccomandazione)

- **D1. Contesto dei turni successivi in modalità cloud.**
  - A) solo l'ultimo messaggio dell'utente (nessuna memoria della conversazione cloud);
  - **B) [raccomandata]** storico cloud tenuto dal core: turni già approvati e risposte, entrambi pseudonimizzati e cifrati, più il nuovo messaggio; la cronologia di Open WebUI (che contiene nomi reali e anteprime) non viene mai usata;
  - C) intera cronologia di Open WebUI pseudonimizzata a ogni turno (anteprime enormi, ri-pseudonimizzazione di testi già ri-identificati).
- **D2. Chi può approvare (domanda aperta di ADR 009).** **Raccomandata:** solo l'autore della bozza, nella stessa chat (`user_id` e `chat_id` uguali). Alternative: qualunque utente; solo admin.
- **D3. Legenda pseudonimo → valore reale nell'anteprima.** **Raccomandata: sì**, in un blocco richiudibile "visibile solo su questo computer": rende verificabile la mascheratura e utile F-12. Il valore resta in `webui`, che già contiene il testo originale. Alternativa: nessuna legenda.
- **D4. Vincolo dell'anteprima.** **Raccomandata:** l'approvazione richiede sia l'impronta del payload sia che il testo del messaggio di anteprima coincida con il render attuale del core (protegge da anteprime modificate a mano, R2), se il prototipo conferma che l'Action riceve il contenuto intatto. Ripiego: solo impronta.
- **D5. Messaggio di sistema cloud nell'anteprima.** **Raccomandata:** mostrato per intero in un blocco richiudibile, perché fa parte del testo inviato. Alternativa: solo citato.
- **D6. Messaggi `system` del client e allegati (F-05) in modalità cloud.** **Raccomandata:** esclusi dal payload e l'anteprima lo dice ("eventuali allegati non vengono inviati"); voce DEBT. Alternativa: pseudonimizzarli e includerli.
- **D7. F-12 (Should) in questo piano.** **Raccomandata: sì**, con PATCH e Action "Modifica mascherature" (aggiunta e rimozione; la rimozione richiede conferma esplicita ed è conteggiata nel registro, senza valori). Se il prototipo mostra che le finestre `input` non funzionano, F-12 si rinvia senza bloccare il resto.
- **D8. Contenuto del registro.** **Raccomandata:** due record per invio (`send` write-ahead prima della chiamata, `result` dopo); testo inviato pseudonimizzato salvato **cifrato** (può contenere residui, R3) e incluso nel CSV per gli admin; utente come `user_id` più nome cifrato; nessun valore della mappa.
- **D9. Tamper-evidence.** **Raccomandata:** catena HMAC-SHA256 con chiave derivata via HKDF da `audit_db_key` (`info=b"llw/audit-chain/v1"`; nessun nuovo segreto, ma un **uso nuovo** di quello esistente: da confermare) più trigger SQLite che bloccano `UPDATE` e `DELETE`. Alternativa: catena SHA-256 semplice (ricalcolabile da chi ha accesso al file).
- **D10. Canale di export.** **Raccomandata:** endpoint admin (ADR 009) più comando `.\run.ps1 audit-export` che lo chiama dal namespace di `webui` e salva il CSV in `exports\` (esclusa da git); CSV con `;` e BOM per Excel. Un'Action di download per gli admin solo se il prototipo (punto 9) la rende semplice, come Could.
- **D11. Scadenza e conservazione.** **Raccomandata:** bozza approvabile per 24 ore (`DRAFT_TTL_S=86400`); payload delle bozze non approvate cancellato dopo 7 giorni; mapping e turni conservati finché esiste la conversazione; registro senza scadenza. Le politiche di conservazione vanno in DEBT come domanda per i clienti.
- **D12. Risposta cloud.** **Raccomandata:** non in streaming nell'MVP; l'Action accoda la risposta ri-identificata sotto l'anteprima nello stesso messaggio (l'anteprima resta come traccia), secondo l'esito del prototipo.
- **D13. Provider finto nei test E2E (escalation WORKFLOW §7: gestione di un segreto e configurazione di rete in modo nuovo, solo test).** **Raccomandata:** `compose.test-cloud.yml` con `litellm` su `config.test.yaml` (`mock_response`), chiave Anthropic sintetica fuori da `secrets/` e rete limitata a `llm` (`!override`), verificati da test. Alternative: solo test unit con `MockTransport` (nessuna prova E2E del gateway); container `litellm` separato fuori dal compose.
- **D14. Frase del prompt locale (DEBT F-23).** **Raccomandata:** "In questa modalità le richieste sono elaborate solo sul computer dello studio e non vengono inviate a servizi esterni." (vera per `studio-locale`); la comunicazione agli utenti di cosa esce in cloud sta nell'anteprima e in `operations.md`.
- **D15. Retry e timeout verso il cloud.** **Raccomandata:** nessun retry nel core né in LiteLLM (`num_retries: 0`, se supportato da v1.108.3); `CLOUD_TIMEOUT_S=120`; dopo un timeout esito `uncertain` e nessun reinvio automatico.
- **D16. Limite di spesa.** **Raccomandata:** fuori da questo piano; il costo per invio è nel registro; voce DEBT (ADR 002).
- **D17. Oggetto dell'hash.** **Raccomandata:** SHA-256 dei byte esatti del corpo JSON canonico inviato a `litellm` (modello, messaggi, parametri), non del solo testo.
- **D18. `chat_id` mancante.** **Raccomandata:** blocco con `chat_id_missing` (senza conversazione non si garantisce F-14 né l'appartenenza della mappa).

Proposte minori, da confermare in review (non bloccanti):
- **D19.** Evidenziazione dei pseudonimi come codice inline; ripiego: grassetto. Spazi multipli e a capo resi con escape e due spazi finali; ripiego: blocco di codice senza evidenziazione più elenco dei pseudonimi.
- **D20.** Alias stabile del modello in LiteLLM (`model_name: studio-cloud`) invece di `claude-sonnet-5-5`, così cambiare `CLOUD_MODEL` non rende incoerente il nome; il core registra il valore reale di `CLOUD_MODEL` nel registro. Richiede l'adeguamento di `test_litellm_config.py` (rafforzato, non indebolito).

### Escalation (WORKFLOW §7)

- Nuovo servizio, rete, porta: **nessuno**.
- Segreti: nessun nuovo segreto in produzione; **uso nuovo** di `audit_db_key` (derivazione HKDF per la catena del registro, D9); chiave Anthropic **sintetica** e rete ridotta nell'override di test (D13). Serve il consenso dell'owner.
- Licenze: nessuna nuova dipendenza (stdlib `sqlite3`, `csv`, `hmac`; `cryptography` già presente). Le Function di Open WebUI usano solo la libreria standard e `pydantic` già presenti nell'immagine.
- Invarianti: il piano **implementa** INV-1, INV-4, INV-11 senza riformularle; nessuna modifica al testo delle invarianti.
- Function eseguite dentro `webui` con la chiave interna: rischio già accettato in ADR 009 (admin Open WebUI fidati).

### Bozza ADR 011 (da `docs/adr/_template.md`)

```markdown
# 011 — Flusso cloud: bozze, anteprima vincolata, contesto della conversazione e registro tamper-evident

Stato: Proposta
Data: 2026-12-01

## Contesto

La fase 5 rende reale `studio-cloud-anonimizzato` (TRD §4.2). L'owner ha accettato i limiti di
recall dell'anonymizer (DEBT T-15, T-16) a condizione che l'anteprima con approvazione esplicita
sia obbligatoria e non aggirabile (PRD F-11, F-13, INV-1). Restavano aperti: quale contesto si invia
nei turni successivi, come legare l'approvazione a ciò che l'utente ha visto, chi approva
(ADR 009), come rendere il registro tamper-evident senza nuovi servizi né segreti, come provare
il flusso senza chiamate reali ad Anthropic.

## Decisione

1. Unico percorso verso `litellm`: `POST /drafts/{id}/approve`. `/v1/chat/completions` in modalità
   cloud crea solo bozze. Verificato da un test strutturale.
2. Bozza = byte JSON canonici del corpo inviato a `litellm`, cifrati (ADR 003); impronta SHA-256 di
   quei byte. L'approvazione richiede impronta coerente e, se l'Action lo consente, che il testo
   dell'anteprima coincida con il render del core (D4).
3. Approva solo l'autore della bozza nella stessa chat (D2).
4. Contesto cloud: storico pseudonimizzato tenuto dal core per `chat_id`; la cronologia di Open
   WebUI non è mai inviata (D1). Messaggi `system` del client e allegati esclusi (D6).
5. Registro append-only in SQLite: record `send` scritto nella stessa transazione della
   transizione `pending → approved` e prima della chiamata; record `result` dopo. Catena
   HMAC-SHA256 con chiave derivata da `audit_db_key` (HKDF, `llw/audit-chain/v1`); trigger contro
   UPDATE e DELETE; verifica nell'export CSV (solo admin, ADR 009).
6. Nessun retry automatico; un timeout dopo l'invio è registrato come esito incerto.
7. Test E2E con `litellm` in `mock_response`, chiave sintetica e senza rete `egress`
   (`compose.test-cloud.yml`), mai usato in esercizio.

## Alternative considerate

- Pagina di anteprima servita dal core: scartata in ADR 005 (porta esposta o proxy).
- Cronologia di Open WebUI pseudonimizzata a ogni turno: anteprime lunghe, testi già ri-identificati
  da ri-pseudonimizzare, rischio di includere legende e anteprime.
- Catena SHA-256 semplice: ricalcolabile da chiunque abbia accesso al file del DB.
- Nuovo segreto dedicato alla catena: un file in più da gestire e salvare, senza beneficio
  rispetto alla derivazione con etichetta separata.
- Solo test con `MockTransport`: non provano configurazione e autenticazione reali del gateway.

## Conseguenze

- L'impronta garantisce i byte che escono dal core; LiteLLM li riserializza verso il provider con
  lo stesso contenuto.
- Il testo inviato è conservato cifrato nel registro e può contenere residui non mascherati:
  l'export CSV è riservato agli admin.
- La perdita di `audit_db_key` rende illeggibili mapping, bozze e testi del registro e
  inverificabile la catena: va inclusa nel backup (F-34) insieme al volume `core-data`.
- Un admin Open WebUI può approvare a nome di altri tramite una Function (ADR 009, T-13).
- La cronologia locale di Open WebUI e quella cloud del core possono divergere (turni locali non
  entrano nel contesto cloud): va spiegato agli utenti.

## Invarianti/requisiti toccati

INV-1, INV-4, INV-5, INV-8 (primo endpoint admin reale), INV-11; F-11, F-12, F-13, F-14, F-15,
F-16, F-17, F-20, F-21, F-22, F-49; TRD §2.1, §2.4, §2.5, §4.2, §5; ADR 002, 003, 005, 009.
```

## Log di implementazione

### Passo 1 — prototipo dell'Action su Open WebUI v0.13.3 (eseguito dall'owner nel browser, 2026-12-01)

L'implementer non ha browser né credenziali admin: la Function di prova (non versionata) è stata installata ed eseguita dall'owner, che la rimuove a sua cura. Esito:

| # | Punto | Esito |
|---|---|---|
| 1 | `body` e contenuto identico | `body` ha `messages`, `id`, `chat_id`, `session_id`, `model`; `__user__` ha `id` e `role`. **Il contenuto NON è identico**: `hash identico=False`, lunghezza 121 contro 267 attesi. Probabile stato `messages` del client non aggiornato dal `replace`, o messaggio diverso scelto; non indagato oltre (non serve alla progettazione) |
| 2 | `status`, `message`, `replace` | OK; `replace` resa correttamente e persistita dopo il ricaricamento; `message` accoda |
| 3 | `input`, `confirmation` | OK (F-12 resta in piano) |
| 4 | Attesa di 130 s | OK, l'Action non è interrotta (nessuna alternativa R1 necessaria) |
| 5 | Segreto e `core:8000/health` da `webui` | OK |
| 7 | Resa markdown | `replace` della fixture resa correttamente (giudizio dell'owner) |
| 8 | `X-OpenWebUI-Chat-Id` | coerente con il sorgente (`utils/headers.py`); già usato dal piano 004 |
| 6, 9 | abilitazione per modello, download | non verificati (6: si usa l'abilitazione per modello come da `operations.md`; 9 opzionale, non fatto) |

Conseguenze sul piano (esiti previsti dal passo 1):
- **D4 ripiega sul solo hash**, ma il contenuto ricevuto dall'Action non è affidabile nemmeno per leggerne `draft_id` e impronta. Quindi l'Action **non legge il testo del messaggio**: identifica la bozza dallo stato del core. Il core espone `GET /drafts/current` (bozza `pending` più recente dell'utente nella chat degli header, `X-OpenWebUI-Chat-Id`), l'Action mostra una finestra `confirmation` con identificativo breve della bozza e impronta (da confrontare col piè di pagina dell'anteprima) e poi chiama `POST /drafts/{id}/approve` con `draft_sha256` ricevuto. Una nuova bozza nella stessa conversazione fa scadere le precedenti `pending` (una sola approvabile). `preview_markdown` esce dal corpo di `approve`.
- Il rischio residuo (l'utente approva a mano un'anteprima più vecchia di quella corrente) è ridotto dalla finestra di conferma con identificativo e dalla scadenza delle bozze precedenti; resta voce DEBT.
- Nessuna alternativa R1 necessaria (120 s superati); F-12 e D12 (risposta accodata con `message`) confermati.

### Pausa 2026-12-01: completato fino al passo 16 (parte automatica)

- Commit dei passi: 2 `89f44f3`, 3 `8414418`, 4 `a420f4b`, 5 `33c60cd`, 6 `60e896b`, 7 `cff1936`, 8 `ed6bf50`, 9 `fe010f7` (+ `d2141ae`), 10 `ff43896`, 11 `af145c4`, 12 `ae8b109`/`664850a` (export e `audit-export`), 13 `ae8b109`, 14 `f57f623`, 15 `c798479`, 16 `5b37795` (smoke E2E verde con il provider finto; stack riportato alla configurazione normale, litellm con egress).
- Passo 16, test manuale nel browser: da eseguire dall'owner (procedura in `docs/operations.md`).
- Passo 17 in corso, NON committato (lavoro in sospeso nel working tree): `docs/adr/011-flusso-cloud.md` (nuovo), `docs/TRD.md`, `docs/DEBT.md`, `docs/operations.md`, `README.md`, `CLAUDE.md`, `compose.yml` e `.env.example` (variabile `PREVIEW_LEGEND`).
- Resta da fare: verificare i diff dei file sopra (CLAUDE.md normalizzato a LF), compilare questo Log (passi, verifiche, deviazioni), Stato IN REVIEW, controllare `docs/licenses.md` (nessuna nuova dipendenza), eseguire `.un.ps1 test`, `.un.ps1 test-security`, `check_secrets.py`, `check_image_pins.py`, poi un commit unico per il passo 17.
- Deviazioni da annotare nel Log finale: D4 ridotto al solo hash e Action senza lettura del messaggio (`GET /drafts/current`); override di test in `tests/integration/compose.test-cloud.yml` invece che alla radice (altrimenti i test statici lo fonderebbero in `compose.yml`); test di sicurezza core in file nuovi `test_*_core.py`; `tests/security/test_core_auth.py` e `test_logs_no_pii.py` ricevono solo `core_db_path`; `test_chat_completions.py` non tratta più il cloud come segnaposto; `anyio` come plugin pytest (nessuna nuova dipendenza); `mock_response` usa `[CF_1]`/`[CF_99]`; `docs/adr/003-cifratura-sqlite.md` non toccato.

### Passo 17 — documentazione, debito e Stato (2026-12-04)

- File: `docs/adr/011-flusso-cloud.md` (nuovo, Accettata), `docs/TRD.md` (§2.1 bozze, DB, registro; §4.2; §5; §9), `docs/DEBT.md` (T-04 chiusa, F-23 decisa, nuove T-18…T-26), `docs/operations.md` (modalità cloud, Action, errori, registro, provider finto, test manuale), `README.md`, `CLAUDE.md` (Stato, ADR 011, comando `audit-export`), `compose.yml` e `.env.example` (`PREVIEW_LEGEND`, già letta da `settings.py`). ADR 005 con l'esito del prototipo era già nel commit del passo 1/14. `docs/licenses.md` invariato: nessuna nuova dipendenza.
- Verifiche (stack attivo in configurazione normale, `litellm` con `egress`): `.\run.ps1 test` verde (core e anonymizer: ruff, format, mypy, pytest; anonymizer 325 passati); `.\run.ps1 test-security` verde (161 statici/unit + 17 runtime, `test_egress.ps1` "Esito: conforme"); `check_secrets.py` e `check_image_pins.py` con esito 0.
- Deviazioni dal piano (riepilogo): D4 ridotto al solo hash e Action che non legge il messaggio (`GET /drafts/current`, ADR 005 e 011); override di test in `tests/integration/compose.test-cloud.yml` invece che alla radice (altrimenti i test statici lo fonderebbero in `compose.yml`); test di sicurezza core in file nuovi `test_*_core.py`; `test_core_auth.py` e `test_logs_no_pii.py` ricevono solo `core_db_path`; `test_chat_completions.py` non tratta più il cloud come segnaposto; `anyio` come plugin pytest (già dipendenza transitiva); `mock_response` usa `[CF_1]`/`[CF_99]` invece di `[PERSONA_*]`; `docs/adr/003-cifratura-sqlite.md` non toccato.
- Aperto: test manuale nel browser del passo 16, da eseguire dall'owner con lo stack in modalità di prova (`docs/operations.md`), esito da annotare qui.

### Fix round 1 (2026-12-04)

Commit e test:
- Findings 1-2 (`9f8572e`): `repseudonymize` in `cloud/masking.py`; il turno utente è salvato in `turns` pseudonimizzato, anche per i valori sbloccati nella bozza (opzione a). Nuovo `ErrorCode.CLOUD_UNCERTAIN` (502, "Esito dell'invio non noto..."); in `approve.py` ogni eccezione dopo il commit write-ahead diventa `result` `uncertain` (error_type `internal`) con log `cloud_send` uncertain; `CancelledError` scrive il record sotto `asyncio.shield` e viene rilanciata. Test: `test_turn_after_remove_does_not_carry_the_unmasked_value_into_the_next_draft` (chat, PATCH remove, approve, secondo turno, approve = 200, valore reale assente dal secondo payload; verificato che fallisce senza fix), `test_unexpected_error_after_commit_is_recorded_as_uncertain`, `test_cancellation_after_commit_writes_uncertain_and_is_not_swallowed`.
- Finding 3 (`c6f368e`): messaggio "Esito dell'invio non noto..." solo per la POST approve dell'Action (anche con corpo di errore assente). Test in `test_owui_actions.py` con `TimeoutError`.
- Finding 4 (`b277d3b`): `AuditLog._decrypt_or_placeholder`, segnaposto "[non decifrabile]" per riga; test `test_damaged_blob_does_not_break_the_export` (200, `ALTERATO`).
- Finding 5 (`31709a8`): `proposed_mapping` validata (`TOKEN.fullmatch`, tipo coerente, pseudonimi unici, altrimenti blocco `contract`); test parametrico.
- Findings 6-8 (`219f6b7`): DEBT T-26 corretta; docstring di `test_fail_closed.py` e `test_mapping_leak.py` aggiornate (tabelle invarianti di TRD §3.3 e CLAUDE.md NON toccate: serve l'owner); `assert valore not in testo` sostituiti da `pytest.fail` con messaggio fisso.
- Fix round 1, finding 10 (owner browser test; testo superato nel passo 7) (`0f007bc`): il payload cloud non contiene più `temperature` (il provider usa il default; `litellm.drop_params` non attivato, i byte inviati restano quelli approvati). Test `test_payload_has_no_temperature`; nessun altro test né la fixture di smoke facevano asserzioni su temperature. Nota: la descrizione del payload nel piano (passo 11) cita ancora `temperature`, superata da questa correzione.
- Finding 9: lavoro dell'owner, non toccato.

Gate: `.un.ps1 test` 325 passed (core 260); `.un.ps1 test-security` 161 passed, 17 skipped (statici/unit) + 17 runtime passed + `test_egress.ps1` conforme; `check_secrets.py` e `check_image_pins.py` OK; ruff e `mypy --strict` verdi.

### Fix round 2 (2026-12-04, round 3 limitato deciso dall'owner)

Commit:
- Codice (`d524f1b`): il turno `assistant` è salvato in `turns` ri-pseudonimizzato (`repseudonymize(result.content, mapping, list(draft.unmasked))`), all'utente resta `reid.text`; test `test_assistant_turn_repeating_the_unmasked_value_does_not_block_the_next_draft` (chat, PATCH remove, approve, secondo turno, approve = 200, nome assente dal secondo payload; verificato che fallisce senza fix). `repseudonymize` senza confini di parola (`check_no_leftover` invariato), test in `services/core/tests/test_repseudonymize.py`. Rimosso il ramo morto `AuditReadError` (e gli import inutilizzati) in `api/admin.py`; la classe resta in `audit/chain.py`.
- Documentazione (commit docs di questo round): nota di superamento su `temperature` nel passo 7 (storia non riscritta); `cloud_uncertain` in `docs/TRD.md` §2.1 e nella tabella errori di `docs/operations.md`; tabelle invarianti di `CLAUDE.md` e `docs/TRD.md` §3.3: aggiunti `test_fail_closed_core.py` (INV-1, INV-11), `test_mapping_leak_core.py` (INV-4), `test_logs_no_pii_core.py` (INV-5), tutti esistenti; testo delle invarianti invariato.

Gate: `.\run.ps1 test` verde (core 264 passed, anonymizer 325 passed, ruff e `mypy --strict` ok); `.\run.ps1 test-security` 161 passed, 17 skipped + 17 runtime passed + `test_egress.ps1` conforme; `check_secrets.py` e `check_image_pins.py` rc=0.

## Esito review

### Round 1 (2026-12-04, reviewer Opus): CHANGES REQUESTED

Nessuna invariante violata. Verificati: unico percorso verso litellm (`approve`), ordine dei controlli, transazione write-ahead, nessun retry, gara tra approvazioni concorrenti, AES-GCM con AAD, HKDF, trigger, export solo admin, log in whitelist, Action come solo codice di collegamento, override di test senza egress. Deviazioni dichiarate accettate (D4 solo hash con `GET /drafts/current`, override in `tests/integration/`, file `test_*_core.py`, `mock_response` con `[CF_*]`).

1. **MEDIA** — `cloud/approve.py:83-92`, `cloud/drafts.py:89`, `approve.py:121-122`: dopo una `remove` (F-12) il turno utente è salvato in `turns` con il valore reale; al turno successivo il controllo anti-fuga fallisce e ogni approvazione della chat dà 503 `anon_blocked`. Fix: (a) salvare i turni in forma pseudonimizzata (prima dello smascheramento) oppure (b) valori consentiti a livello di conversazione (cifrati), ereditati nelle nuove bozze e segnalati nell'anteprima. Test di regressione con la sequenza chat → remove → approve → secondo turno → approve.
2. **MEDIA** — `cloud/approve.py:113-118`: solo `CloudSendError` è gestita dopo il commit write-ahead; altre eccezioni (anche `CancelledError`, parsing, `reidentify`) lasciano la bozza `approved` con solo il record `send` e un 500 generico. Fix: `except Exception` → `_finish(..., "failed", "uncertain", error_type="internal")`, log `cloud_send` `uncertain`, `CoreError(CLOUD_ERROR)` o codice "esito incerto"; considerare `try/finally`/`asyncio.shield` per `CancelledError`. Test.
3. **MEDIA** — `config/openwebui/functions/approva_e_invia.py:53-57`, `:100-102`: su errore di trasporto/timeout della POST approve l'Action dice "Nessun dato è stato inviato", possibilmente falso. Fix: messaggio specifico per l'approve ("Esito dell'invio non noto: il testo potrebbe essere stato inviato. Controllare il registro prima di riprovare."). Test in `services/core/tests/test_owui_actions.py` con `urlopen` che solleva `TimeoutError`.
4. **BASSA** — `audit/chain.py:186-202`, `api/admin.py:44-48`: un blob alterato nel registro fa fallire l'export (500). Fix: per riga, su `DecryptionError` segnaposto "[non decifrabile]" e continuare; `verify()` segna già `ALTERATO`. Test: 200 e `ALTERATO`.
5. **BASSA** — `cloud/anonymizer_client.py:102-108`: `proposed_mapping` non validata (pseudonimo arbitrario, tipo incoerente col token). Fix: `TOKEN.fullmatch`, tipo coerente, pseudonimi unici, altrimenti `_block("contract")`. Test.
6. **BASSA** — `docs/DEBT.md` T-26 descrive un comportamento errato: un `[PERSONA_1]` scritto a mano è bloccato (`anon_blocked`), non ri-identificato. Correggere; facoltativo messaggio dedicato o voce di debito UX.
7. **BASSA** — `tests/security/test_fail_closed.py:12`, `test_mapping_leak.py:5-6`: docstring superate ("arriva con la fase 5"); puntare ai file `*_core.py`. (Tabella invarianti di TRD §3.3 e CLAUDE.md: solo con conferma dell'owner.)
8. **BASSA** — `tests/security/test_fail_closed_core.py:269`, `services/core/tests/test_approve.py:57`, `:147`: `assert valore not in testo`; usare `if ...: pytest.fail("<messaggio fisso>")`.
9. **DoD** (blocca la chiusura, non la review del codice): criteri di accettazione da spuntare; test nel browser del passo 16 dell'owner da annotare nel Log.

Round 2: verifica di 1–8 e dei nuovi test; un secondo CHANGES REQUESTED va all'owner (WORKFLOW §7).

### Round 2 (2026-12-04, reviewer Opus): CHANGES REQUESTED — escalation all'owner (WORKFLOW §7)

Nessuna invariante violata (INV-1, INV-4, INV-5, INV-11 verificate sul diff `a9a1538..HEAD`; nessun test indebolito; prove avversariali del round 1 rieseguite). Finding 2, 3, 4, 5, 6, 7, 8 e 10 (temperature, dal test dell'owner) risolti. Finding 9 aperto (lavoro dell'owner: criteri di accettazione, esito del test nel browser nel Log).

1. **MEDIA** — `cloud/approve.py:126-127`: `repseudonymize` è applicata solo al turno utente; il turno `assistant` è salvato grezzo. Se il cloud ripete il valore sbloccato con `remove`, il valore reale entra in `turns` e il turno successivo è bloccato (503 `anon_blocked`), lo stesso sintomo del round 1. Fail-closed, nessuna fuga. Fix: `("assistant", repseudonymize(result.content, mapping, list(draft.unmasked)))` (all'utente resta `reid.text`); test di regressione con `FakeLiteLLM` che ripete il nome.

Note non bloccanti: `cloud/masking.py:164` confini di parola in `repseudonymize` (valore attaccato a un carattere di parola non ri-mascherato; preesistente, si possono togliere i confini); documentazione superata: `temperature` nel passo 7 (riga 195), `cloud_uncertain` mancante in `docs/TRD.md:86` e nella tabella errori di `docs/operations.md`; `api/admin.py:46` ramo `AuditReadError` ora morto.

### Round 3 (2026-12-04, reviewer Opus, round limitato autorizzato dall'owner): APPROVED

Diff `cbc616d..HEAD` (`d524f1b` codice, `f629822` documentazione). Nessuna invariante violata; INV-1, INV-4, INV-5, INV-11 invariate (nessun nuovo log, nessun nuovo percorso verso litellm, `check_no_leftover` e payload approvato invariati). Nessun test rimosso, saltato o indebolito.

1. Finding 1 risolto: `cloud/approve.py:127-129` salva il turno `assistant` ri-pseudonimizzato (all'utente resta `reid.text`); il test di regressione fallisce senza il fix; la prova avversariale del round 2 ora dà 200 sulla seconda approvazione.
2. `repseudonymize` senza confini di parola (`cloud/masking.py:164-166`): sostituisce solo fuori dai token e solo i valori in `draft.unmasked`, quindi può solo aggiungere pseudonimi; `"Ottorino Bergamaschi2"` diventa `"[PERSONA_1]2"`. `test_repseudonymize.py` adeguato.
3. `api/admin.py`: il ramo `AuditReadError` era morto; rimozione senza effetti.
4. Documentazione: nota su `temperature` nel passo 7, `cloud_uncertain` in TRD §2.1 e `operations.md`; tabelle delle invarianti cambiate solo nella colonna Test, i tre file `*_core.py` esistono.

Gate rieseguiti: core 264 passati; file `*_core.py`, `test_approve.py`, `test_repseudonymize.py` 63 passati; ruff e `mypy --strict` ok; prova avversariale 2 passati.

Note non bloccanti: un valore sbloccato molto corto viene mascherato anche dentro altre parole nella storia salvata (solo funzionale). Finding 9 aperto (DoD, owner): criteri di accettazione da spuntare ed esito completo del test nel browser del passo 16 da annotare nel Log; blocca la chiusura del piano, non la review.

### Review limitata post-R3 (2026-12-05, reviewer Opus): APPROVED

Commit `4ec147e`, nato dal test nel browser del passo 16: il secondo "Approva e invia" mostrava "Bozza non trovata" invece di "già approvata", perché l'Action trova la bozza solo con `GET /drafts/current` (solo bozze `pending`). Ora `GET /drafts/current` senza bozze pending risponde 409 `draft_already_used` / 410 `draft_expired` / 404 a partire dall'ultima bozza della stessa coppia utente+chat; nessuna decifratura, nessun nuovo percorso verso litellm; le Action mostrano il messaggio del core. 266 test core verdi. Note non bloccanti: messaggio poco utile per lo stato `failed` (DEBT T-27); ramo `state='expired'` con scadenza futura non testato direttamente (raggiungibile solo dopo la purge, rischio basso).

### Passo 16 — test manuale dell'owner nel browser (2026-12-05): OK

Stack in modalità di prova (`tests/integration/compose.test-cloud.yml`, `litellm` solo sulla rete `llm`, chiave sintetica fuori da `secrets/`), dati solo sintetici. Primo giro: al passo 5 compariva "Bozza non trovata" invece di "già approvata" (nessun secondo invio) → fix `4ec147e` (review limitata APPROVED, sopra). Secondo giro dopo il fix: l'owner riporta "funziona tutto" sui passi 1–6 (attesi: anteprima con segnaposto, nessun `cloud_send` prima dell'approvazione, modifica delle mascherature, approvazione con risposta reidentificata e avviso sul segnaposto sconosciuto, seconda approvazione "già approvata", export CSV con `send`/`result` e integrità `OK`).

Verifiche finali (2026-12-05): smoke `tests/integration/test_cloud_flow.py` con l'override verde (1 passato); `.\run.ps1 up` ha riportato lo stack alla configurazione normale (`litellm` su `egress` + `llm`, `config.yaml`, segreto reale); `.\run.ps1 test` verde (core 266, anonymizer 325); `.\run.ps1 test-security` verde con stack attivo (161 passati, 17 runtime passati, `test_egress.ps1` ok); `check_secrets.py`, `check_image_pins.py`, `docker compose config --quiet` → 0; `git diff --stat main -- services/anonymizer` vuoto. Criteri di accettazione spuntati; piano CHIUSO.
