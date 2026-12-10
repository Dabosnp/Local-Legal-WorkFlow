# TRD — AI privata per lo studio legale

> Technical Requirements Document. Descrive **come** soddisfiamo il [PRD](PRD.md).
> Le regole operative per Claude Code sono in [`CLAUDE.md`](../CLAUDE.md); il processo è in [WORKFLOW](WORKFLOW.md).
> Ogni decisione che cambia questo documento passa da una ADR in `docs/adr/`.

| Campo | Valore |
|---|---|
| Versione | 0.2 (bozza) — RAG sull'archivio incluso nell'MVP |
| Target di esecuzione | Windows 10/11 + Docker Desktop (backend WSL2), PowerShell 5.1 |
| Architettura | 5 servizi Docker Compose — **decisa, non si aggiungono né accorpano servizi senza ADR**. Il RAG vive dentro `core` (indice embedded) e usa `ollama` per gli embedding: nessun servizio in più (ADR 006) |

---

## 1. Architettura

```mermaid
flowchart LR
  B[Browser avvocato] -->|localhost:3000| W
  subgraph HOST["PC dello studio — Docker Desktop"]
    subgraph INT["rete internal (internal: true, nessun internet)"]
      W[webui<br/>Open WebUI<br/>reti: internal + edge]
      C[core<br/>FastAPI<br/>reti: internal + llm]
      A[anonymizer<br/>regole + rizzo-pii]
      O[ollama<br/>modello locale]
    end
    subgraph LLMN["rete llm (internal: true) + egress"]
      L[litellm<br/>gateway<br/>reti: llm + egress]
    end
    EDG(("rete edge<br/>internet, ADR 004")) --- W
  end
  ARC[(Cartella archivio<br/>sola lettura)] -.bind mount ro.-> C
  W -->|API OpenAI-compatibile| C
  C --> A
  C -->|chat + embedding| O
  C -->|solo testo approvato| L
  L --> CLOUD[Anthropic - ADR 002]
  W -.->|egress accettato, mitigato da configurazione| NET((internet))
```

### 1.1 Principio guida

La logica sensibile (pseudonimizzazione, bozze, approvazione, ri-identificazione, registro) vive **solo nel `core`** e nell'`anonymizer`. Open WebUI è uno strato di presentazione sottile e sostituibile: punta al core come unico backend "OpenAI" e non parla mai direttamente con Ollama né con LiteLLM.

### 1.2 Confini dei dati

| Dato | Dove vive | Esce dalla macchina? |
|---|---|---|
| Testo originale, conversazioni | webui, core | Mai |
| Documenti dell'archivio | cartella dello studio, montata **read-only** nel core | Mai |
| Testo estratto, brani (chunk), vettori, metadati; stato dell'ingestione (`state.db`, percorsi relativi) | core (volume `rag-index`), **non cifrati a riposo** (stesso livello dell'archivio, DEBT T-28) | Mai |
| Brani recuperati in modalità cloud | core → anonymizer → anteprima → litellm | Solo pseudonimizzati e approvati |
| Tabella di corrispondenza pseudonimo ↔ reale | core (cifrata a riposo) | Mai |
| Testo pseudonimizzato approvato | core → litellm → provider | Sì, solo questo |
| Registro invii | core | Solo tramite export manuale dell'utente |
| Pesi dei modelli | immagini / volumi | No (scaricati solo in build o manutenzione) |

## 2. Servizi

| Servizio | Immagine | Reti | Porte esposte | Ruolo |
|---|---|---|---|---|
| `webui` | Open WebUI, versione/digest fissati | internal + edge (ADR 004) | `3000` solo su localhost/LAN | Interfaccia chat, utenti, conversazioni |
| `core` | build `services/core` | internal + llm | nessuna | API OpenAI-compatibile, routing, **ingestione e retrieval (RAG)**, bozze, approvazione, ri-identificazione, registro |
| `anonymizer` | build `services/anonymizer` | internal | nessuna | Rilevamento entità e pseudonimizzazione, stateless |
| `ollama` | Ollama, versione/digest fissati | internal | nessuna | Modello locale di chat **e modello di embedding**; GPU NVIDIA via `compose.gpu.yml` |
| `litellm` | LiteLLM proxy, versione/digest fissati | llm + egress (non su `internal`) | nessuna | Servizio con egress verso il provider (anche `webui` ha egress via `edge`, ADR 004); chiavi provider; costo per richiesta (budget non applicato senza DB, ADR 002) |

### 2.1 `core`

- Python 3.12, FastAPI, SQLite; colonne sensibili cifrate a livello applicativo con `cryptography` (ADR 003).
- **Endpoint verso la UI (OpenAI-compatibili)**
  - `GET /v1/models` → espone i modelli virtuali `studio-locale`, `archivio-locale`, `studio-cloud-anonimizzato` e `archivio-cloud-anonimizzato`.
  - `POST /v1/chat/completions` (con streaming).
    - `studio-locale` → inoltra a Ollama, senza archivio.
    - `archivio-locale` → retrieval sull'archivio (vedi 2.6) + Ollama, risposta con citazioni verificate (ADR 013). Sotto la soglia di pertinenza risponde "non trovato" senza chiamare il modello; errori espliciti `rag_index_missing`, `rag_index_busy`, `rag_embed_not_ready`, `rag_search_failed` (mai un ripiego silenzioso sul solo testo).
    - `studio-cloud-anonimizzato` → senza archivio: la domanda va all'anonymizer, si crea una **bozza** e si restituisce in chat l'anteprima con le entità evidenziate e un `draft_id`. **Non invia nulla.**
    - `archivio-cloud-anonimizzato` → prima il retrieval locale; poi domanda **e brani recuperati** (etichettati `[Sn]` dopo l'anonymizer) vanno nella bozza, con l'anteprima e la legenda locale delle fonti (fuori dal payload e dall'impronta). Nessuna bozza se non c'è nulla di pertinente o la ricerca fallisce. Le fonti sono salvate cifrate (`drafts.sources_enc`) e risolte dopo la ri-identificazione all'approvazione.
    - Filtri cliente/fascicolo passati come parametri del messaggio, interpretati dal core (sintassi proposta `[cliente=Rossi] [fascicolo=2026-014]`, perché `#` apre i suggerimenti di Open WebUI: ADR 005); una Filter Function è opzionale.
- **Endpoint archivio**
  - `GET /rag/status?limit=&offset=` → `{worker: {state, heartbeat_at, last_scan_at, archive_available, message_code}, counts: {indexed, queued, processing, failed, skipped, deleted, low_text}, embed_model: {name, digest_ok}, failed: [{doc_id, rel_path, error_code, attempts, updated_at}], low_text: [{doc_id, rel_path}]}`; elenchi paginati (`limit` 1-500, default 100). Il percorso relativo compare solo qui, per gli admin, mai nei log; nessun testo estratto né brano. Solo admin Open WebUI (ADR 009). 503 `rag_unavailable` se lo stato non è leggibile.
  - `POST /rag/reindex` con `{"scope": "all"}` o `{"scope": "folder", "path": "Cliente/Fascicolo"}` → 202 `{request_id}` (il worker lavora documento per documento e l'indice resta utilizzabile). `path` assoluto, con `..`, `\`, caratteri di controllo o unità → 422 senza eco; stessa richiesta già in attesa → 409 `rag_reindex_pending`. Solo admin Open WebUI (ADR 009). Comando `.\run.ps1 reindex [-Path <sottocartella>]`.
  - `POST /rag/confirm-deletions` → sblocca `mass_deletion_paused`: rimuove dall'indice i brani dei documenti spariti dall'archivio (solo admin; non agisce con `archive_unavailable`). `/rag/status` espone `pending_deletions`. Comando `.\run.ps1 confirm-deletions`.
  - `GET /rag/source/{chunk_id}` (file, pagina ed estratto del brano citato) è **rinviato** (citazioni non cliccabili, DEBT).
- **Endpoint bozze**
  - `GET /drafts/current` → la bozza `pending` più recente dell'utente nella chat degli header (usata dall'Action, ADR 011). Senza bozze in attesa risponde secondo l'ultima bozza della chat: 409 `draft_already_used` se già approvata, 410 `draft_expired` se scaduta, altrimenti 404 `draft_not_found`.
  - `GET /drafts/{id}` → `{draft_id, state, expires_at, payload_sha256, preview_markdown, pseudonymized_messages, entity_counts}`; solo l'autore.
  - `PATCH /drafts/{id}` con `{expected_sha256, add:[{text,type}], remove:[pseudonimo]}` → aggiunta/rimozione mascherature (F-12); ricalcola impronta e anteprima; 409 `draft_changed` se l'impronta attesa non coincide, 422 se il valore non compare nel testo o il pseudonimo è sconosciuto.
  - `POST /drafts/{id}/approve` con `{draft_sha256}` → `{content, warnings, audit_seq}`; vedi flusso 4.2. Codici: 404 `draft_not_found`, 403 `draft_forbidden` (solo autore, stessa chat), 409 `draft_already_used` o `draft_changed`, 410 `draft_expired`, 503 `audit_unavailable`, `cloud_unavailable`, 504 `cloud_timeout`, 502 `cloud_error`, 502 `cloud_uncertain` (esito incerto dopo la scrittura nel registro).
  - Una nuova bozza nella stessa conversazione fa scadere le precedenti `pending`; scadenza `DRAFT_TTL_S` (24 ore), payload delle bozze non approvate cancellati dopo 7 giorni.
- **Database (ADR 003, 011)**: SQLite `llw.db` nel volume `core-data` (`/data/core`), WAL, un solo worker; tabelle `conversations`, `mappings`, `drafts` (con `sources_enc`, schema v2, migrazione incrementale in una transazione), `turns`, `audit_log`; ogni colonna sensibile è un BLOB cifrato AES-GCM con AAD `tabella.colonna:<id>` e il registro delle colonne è verificato da test.
- **Accesso e identità (ADR 009)**: il core accetta richieste solo con una chiave interna posseduta da `webui` (solo `webui` e `core`); l'identità dell'utente viene dagli header inoltrati da Open WebUI (`X-OpenWebUI-User-Id`, `-Name`, `-Email`, `-Role`, `X-OpenWebUI-Chat-Id`) e serve al registro (F-20). Gli endpoint admin (`/rag/status`, `/rag/reindex`, `/audit/export`) richiedono il ruolo `admin`.
- **Registro**: `GET /audit/export?format=csv` (solo admin; CSV UTF-8 con BOM, separatore `;`, colonna `integrita`). Due record per invio (`send` scritto nella stessa transazione dell'approvazione e prima della chiamata, `result` dopo). Catena HMAC-SHA256 con chiave derivata da `audit_db_key` (HKDF, `llw/audit-chain/v1`) e trigger che bloccano UPDATE e DELETE; il testo inviato è pseudonimizzato e cifrato. Comando `.\run.ps1 audit-export`.
- **Salute**: `GET /health` (liveness), `GET /ready` (dipendenze raggiungibili). Nessun contenuto.

### 2.2 `anonymizer`

- API interna: `POST /analyze` → input: testo, `conversation_id`, entità già note; output: lista entità (tipo, span, score, sorgente), testo pseudonimizzato, mapping proposto. Operativo solo con modello e regole eseguiti nella stessa richiesta; errori (corpo `{"error": ...}`, mai contenuti): 413 `text_too_large` (oltre `ANON_MAX_CHARS`, 60.000 caratteri), 503 `model_unavailable` (modello non pronto) e `busy`, 504 `timeout` (`ANON_ANALYZE_TIMEOUT_S`, 20 s), 500 `analysis_failed`; il core li tratta tutti come blocco. `GET /health` è la readiness: 200 solo a modello caricato e hash verificati, 503 `starting`/`unavailable` altrimenti.
- **Stateless**: il mapping persistente lo conserva solo il core.
- **Pipeline in cascata**
  1. **Regole deterministiche con validazione**: codice fiscale (checksum), P.IVA (checksum), IBAN (mod 97), numeri di RG, targhe, telefoni, email, date di nascita (riconosciute dal contesto; le altre date restano in chiaro, coerentemente con PRD F-10).
  2. **Modello PII `rizzoaiacademy/rizzo-pii-0.3B`** (ADR 010) alla revisione `d4f989333bcda1fcb188785a12937b0f52b52580`, PyTorch CPU con transformers (`ANON_NUM_THREADS`, default 12), pesi safetensors inclusi nell'immagine in fase di build con verifica SHA-256 per file (`model.lock.json`), nessun accesso alla rete a runtime. Persone, società e indirizzi; le soglie sono fissate sul solo dev.
  3. **Unione e normalizzazione**: risoluzione delle varianti (cognome/nome invertiti, maiuscolo, titoli "avv./dott./sig.") verso un'unica entità.
- Pseudonimi nel formato `[PERSONA_1]`, `[SOCIETA_1]`, `[CF_1]`, `[IBAN_1]`, …
- Errore o timeout → risposta d'errore esplicita; il core la tratta come **blocco**.
- PyTorch solo CPU nell'immagine di default (riduzione di diversi GB); variante GPU solo se misurata e motivata.

### 2.3 `ollama`

- Modello locale di default configurato in `.env` (`LOCAL_MODEL`), scelto per fascia hardware `[DA CONFERMARE]`.
- Modello di embedding `bge-m3` (multilingue, contesto lungo) servito da Ollama via `/api/embed`, fissato per tag e digest in `config/ollama/models.lock.json` (`bge-m3:567m`, INV-6; `models-pull` e il worker verificano il digest: `embed_model_mismatch` se non coincide). Chat ed embedding condividono la memoria: gestire `OLLAMA_MAX_LOADED_MODELS` e `OLLAMA_KEEP_ALIVE`, e indicizzare preferibilmente fuori orario.
- Nessun egress in esercizio. Il download dei modelli avviene con un comando di manutenzione dedicato (`.\run.ps1 models-pull`) che usa temporaneamente la rete egress.
- GPU NVIDIA: `compose.gpu.yml` attivato da `USE_GPU=1`.

### 2.4 `litellm`

- Unico detentore delle chiavi dei provider (secret file montato solo in `litellm`, mai in `compose.yml` né in `env_file`; ADR 002).
- Accetta richieste solo con una chiave interna posseduta dal core.
- Telemetria e logging dei payload disattivati; costo per richiesta (`x-litellm-response-cost`); il budget non è applicato senza database (ADR 002).
- Si resta a LiteLLM, non alla chiamata diretta dal core: vedi ADR 002.

### 2.5 `webui` (Open WebUI)

- Unica connessione: il core come backend OpenAI.
- Disattivati: RAG interno, web search, connessioni dirette ad altri provider, telemetria, controllo aggiornamenti. **Nomi esatti delle variabili verificati sulla versione fissata e coperti da test.**
- Action "Approva e invia" che chiama `POST /drafts/{id}/approve`; contiene solo codice di collegamento, nessuna logica di sicurezza. Anteprima come messaggio markdown del core; modifica delle mascherature e approvazione tramite Action Function (ADR 005, Open WebUI v0.13.3 con digest fissato; prototipo E2E rinviato alla fase cloud).
- Branding non modificato (vincolo di licenza).
- Inoltro dell'identità: `ENABLE_FORWARD_USER_INFO_HEADERS=true` (default `False`, verificato su v0.13.3); gli header sono inviati anche verso le connessioni OpenAI (ADR 009). La chiave della connessione OpenAI verso il core è la chiave interna.
- Il RAG interno di Open WebUI resta **disattivato**: il retrieval è solo nel core, dove valgono il pre-filtro di accesso e la verifica delle citazioni.

### 2.6 RAG (dentro `core`)

Il RAG è un modulo del core (`services/core/llw_core/rag/`) con due parti: un **worker di ingestione** in background (processo `python -m llw_core.rag.worker` avviato e sorvegliato dal `lifespan` del core, riavvio con backoff esponenziale; un guasto non cambia `/health` né `/ready`) e il **retriever** usato dalle richieste di chat (`ChunkReader` in sola lettura, riapre la tabella a ogni ricerca; piano 009, ADR 013).

#### Ingestione

| Fase | Scelta | Note |
|---|---|---|
| Sorgente | Cartella in `ARCHIVE_PATH` (Windows), montata **read-only** in `/archive` | Nessuna scrittura sull'archivio, verificato da `test_archive_readonly.py` (INV-10) |
| Rilevamento modifiche | Scansione ogni `ARCHIVE_SCAN_INTERVAL_S` (60 s): dimensione + `mtime_ns`, SHA-256 solo se cambiano; rinomina riconosciuta per hash (nessun nuovo embedding); finestra di stabilità di 30 s per i file in scrittura; guardia contro le cancellazioni di massa (oltre il 50 % dei documenti tracciati, con almeno 5, o archivio non disponibile: nessuna cancellazione, `mass_deletion_paused` / `archive_unavailable`) | Gli eventi del filesystem non attraversano in modo affidabile i bind mount Windows → WSL2, quindi niente watcher |
| Formati e limiti | Solo `.pdf` e `.docx`; 100 MB, 2.000 pagine, 15 minuti per documento; PDF cifrato → `encrypted`, file illeggibile → `corrupted`; altri formati `skipped` (DEBT F-25) | Ogni documento ha uno stato (`queued`, `processing`, `indexed`, `failed`, `skipped`, `deleted`) con codice d'errore e tentativi (max 3) |
| Parsing | Docling (`docling-slim` 2.156.0) in un **processo figlio** con timeout; solo il modello di layout `docling-layout-heron` (tabelle: TableFormer spento, D2) | Versione fissata, modelli e tokenizer inclusi nell'immagine in build con SHA-256 (`docling.lock.json`); nessun download a runtime |
| OCR | Tesseract CLI `ita` integrato in Docling (pacchetti Debian di versione fissata); nessun OCRmyPDF né Ghostscript | Documenti con poco testo estratto marcati `low_text` e segnalati in `/rag/status` |
| Chunking | `HybridChunker` con il tokenizer di bge-m3, massimo 512 token | Ogni brano conserva file, pagina/e (PDF) oppure sezione e numero di paragrafo (DOCX, `page` nullo: DEBT F-26) e titolo di sezione; `chunk_id` = SHA-256 di `file_sha256:chunker_version:ordinal` |
| Metadati | `cliente`, `fascicolo` dalla struttura delle cartelle tramite `ARCHIVE_PATH_PATTERN`, più hash file, tipo file | File fuori schema → `fascicolo = null` (nell'MVP visibile a tutti, ADR 009) |
| Embedding | `bge-m3:567m` via Ollama `/api/embed`, a lotti (16), 3 tentativi con backoff | Se Ollama non risponde il documento resta in coda senza consumare tentativi |
| Indice | **LanceDB embedded** (0.42.1) nel volume `rag-index`: tabella `chunks` con vettori (1024) e indice full-text italiano (BM25) sugli stessi brani | Sostituzione dei brani di un documento in un'unica operazione (`merge_insert`); cambio di modello, digest, dimensione o chunker → ricostruzione completa. Pre-filtro di accesso obbligatorio nella query (INV-8). Nessun servizio aggiuntivo (ADR 006) |
| Stato | SQLite `state.db` (WAL) nel volume `rag-index`; unico scrittore il worker (blocco esclusivo) | Ripresa dopo riavvio: i `processing` tornano in coda contando un tentativo |
| Risorse | `RAG_NUM_THREADS` (4), priorità bassa (`nice`), `mem_limit` del core 4g (budget del worker 4 GB; picco misurato 3,7 GiB con la cache dei file) | Documenti con OCR rallentano la chat finché dura l'indicizzazione; `INGEST_SCHEDULE` rinviato (DEBT T-29) |

Cancellazione di un file → rimozione dei relativi brani; rinomina o spostamento → aggiornamento dei soli metadati; un file modificato viene reindicizzato per intero. Un blocco di `.\run.ps1 reindex` ricostruisce tutto o una sottocartella.

#### Retrieval

1. **Pre-filtro di accesso** configurato, sempre invocato e applicato nella query sull'indice, mai a posteriori sui risultati mostrati. Nell'MVP consente tutto (ADR 009); è il punto di estensione per F-48.
2. Filtri opzionali cliente/fascicolo richiesti dall'utente.
3. Ricerca **ibrida**: densa (bge-m3, coseno) + full-text BM25 italiano, fuse con Reciprocal Rank Fusion (k = 60) scritta nel core, con `retrieval_candidates` (6) risultati per lista. Il full-text aiuta su "art. 1453 c.c.", numeri di RG, nomi.
4. **Nessun reranker** (ADR 013 D2, ADR 007): `RERANK_ENABLED` è rifiutato dalla configurazione.
5. Primi `TOP_K` (6) brani, entro 12.000 caratteri di contesto, nel prompt fisso, ciascuno con un identificativo `[S1]…[Sn]`.
6. Soglia di pertinenza: un brano è pertinente se la similarità densa è almeno `RELEVANCE_THRESHOLD` (0,54) **oppure** un risultato testuale ha punteggio BM25 almeno `RELEVANCE_TEXT_MIN_SCORE` (7,0; 0 = qualsiasi risultato). Se nulla lo è, il core risponde che nell'archivio non c'è nulla di pertinente (F-46), senza chiamare il modello. Valori tarati sul gold set di sviluppo (ADR 007); il punteggio BM25 dipende dalla dimensione del corpus.

#### Citazioni verificate

- Il prompt chiede al modello di citare con i soli identificativi `[S1]…[Sn]`.
- Dopo la generazione il core sostituisce ogni identificativo con un numero progressivo `[k]` e aggiunge la sezione "Fonti verificate dal sistema" (`percorso, pag. 3` per i PDF; `sezione «titolo», par. 12` per i DOCX); scarta e conta quelli che non corrispondono a un brano fornito per quella domanda, con un avviso fisso (F-45, INV-9). Una sola grammatica decide cosa è un marcatore: ogni gruppo tra parentesi quadre (anche a larghezza piena) fatto solo di cifre, `S`, `^`, spazi e `, ; - –` con almeno una cifra; solo i gruppi di etichette valide si rinumerano, gli altri (`[3]`, `[1, 1]`, `[2-3]`, `[^3]`) sono rimossi e contati. Lo stesso vale in streaming, in blocco e all'approvazione cloud; i marcatori dentro i brani e la domanda sono neutralizzati (parentesi tonde) sia in locale sia in cloud prima dell'anonymizer, con un controllo fail-closed a valle; in cloud la domanda è limitata a 20.000 caratteri (`anon_text_too_large`). Lo scanner è lineare e limitato a 4096 caratteri per gruppo; caratteri di formato (Cf, U+00AD), trattini Unicode e `\` davanti alla parentesi fanno parte del marcatore; una citazione verificata seguita da `(` riceve uno spazio (nessun link Markdown).
- Una risposta senza alcuna citazione valida, a fronte di brani forniti, riceve un avviso esplicito.
- In streaming la sostituzione avviene sul testo emesso, con buffer minimo sugli identificativi.

#### Modalità cloud

I brani recuperati sono parte del testo inviato: passano dall'anonymizer **insieme** alla domanda con lo stesso mapping di conversazione, compaiono nell'anteprima e sono coperti dall'hash di approvazione (l'anonymizer non vede mai le etichette `[Sn]`, aggiunte dopo). Gli identificativi `[Sn]` non contengono dati e restano invariati; la sostituzione con file e pagina avviene in locale dopo la ri-identificazione.

## 3. Rete e sicurezza

### 3.1 Reti Docker

```yaml
networks:
  internal:
    internal: true   # webui, core, anonymizer, ollama: nessuna uscita verso internet
  llm:
    internal: true   # solo core e litellm: webui non raggiunge litellm (ADR 004)
  egress: {}         # litellm (e il job models-pull)
  edge: {}           # solo webui, per la porta pubblicata; ha accesso a internet (ADR 004)
```

La rete `edge` per la pubblicazione della UI è decisa da ADR 004: una rete `edge` dà accesso a internet su Docker Desktop, rischio accettato per `webui`.

### 3.2 Esposizione della UI

I container solo su rete `internal: true` non possono pubblicare porte. `webui` è quindi collegato anche a una rete `edge` dedicata, con porta pubblicata **solo su `127.0.0.1:3000`** per default (`BIND_ADDRESS` in `.env` per l'accesso dalla LAN). Lo spike di ADR 004 ha misurato che su Docker Desktop 4.92.0 un container su una rete `edge` raggiunge internet. Decisione dell'owner (ADR 004, 2026-11-09): `webui` resta su `internal` + `edge` con porta su `${BIND_ADDRESS:-127.0.0.1}:3000`, senza proxy (5 servizi); l'egress di `webui` è un rischio residuo accettato e mitigato da configurazione (telemetria, aggiornamenti, web search, connessioni dirette e download disattivati, `OFFLINE_MODE`), verificata da test.

### 3.3 Invarianti tecniche (verificate da test)

| ID | Invariante | Test |
|---|---|---|
| INV-1 | Nessun invio al cloud senza: pseudonimizzazione riuscita → bozza → approvazione → hash coerente | `tests/security/test_fail_closed.py`, `tests/security/test_fail_closed_core.py` |
| INV-2 | Solo `litellm` e `webui` hanno una rete con accesso a internet; `core`, `anonymizer` e `ollama` non lo hanno (tranne il job `models-pull`). `webui` ha telemetria, aggiornamenti e download disattivati, verificati da test di configurazione (ADR 004). `webui` non raggiunge `litellm` (rete `llm` dedicata a core↔litellm) | `tests/security/test_egress.ps1` |
| INV-3 | Chiavi provider solo in `litellm` | `tests/security/test_secrets.py` |
| INV-4 | Tabella di corrispondenza mai nei log, nel registro, nel payload verso litellm | `tests/security/test_mapping_leak.py`, `tests/security/test_mapping_leak_core.py` |
| INV-5 | Nessun testo in chiaro nei log | `tests/security/test_logs_no_pii.py`, `tests/security/test_logs_no_pii_core.py` |
| INV-6 | Immagini fissate per versione/digest, mai `latest` | check in CI |
| INV-7 | Nessun dato reale di clienti nel repository | review + scan |
| INV-8 | Il retrieval applica sempre il pre-filtro di accesso configurato nella query sull'indice, mai a posteriori; nell'MVP il filtro consente tutto (ADR 009). Gli endpoint amministrativi rispondono solo con chiave interna valida e ruolo admin Open WebUI. | `tests/security/test_rag_permissions.py` |
| INV-9 | Nessuna citazione mostrata senza brano recuperato corrispondente | `tests/integration/test_citations.py` |
| INV-10 | L'archivio è montato read-only e il core non vi scrive | `tests/security/test_archive_readonly.py` |
| INV-11 | In modalità cloud nessun brano dell'archivio raggiunge litellm senza pseudonimizzazione e approvazione | `tests/security/test_fail_closed.py`, `tests/security/test_fail_closed_core.py` |

### 3.4 Hardening container

Utente non-root, `read_only: true` dove possibile, `tmpfs` per scratch, `cap_drop: [ALL]`, `security_opt: [no-new-privileges:true]`, `healthcheck` su ogni servizio, `depends_on` con `condition: service_healthy`, `mem_limit` tarati sulla fascia hardware.

## 4. Flussi principali

### 4.1 Modalità locale

```mermaid
sequenceDiagram
  participant U as Avvocato
  participant W as webui
  participant C as core
  participant O as ollama
  U->>W: messaggio (modello studio-locale)
  W->>C: /v1/chat/completions
  C->>O: prompt
  O-->>C: stream risposta
  C-->>W: stream risposta
```

### 4.1b Domanda sull'archivio (locale)

```mermaid
sequenceDiagram
  participant U as Avvocato
  participant W as webui
  participant C as core
  participant O as ollama
  U->>W: domanda (archivio-locale, filtro fascicolo opz.)
  W->>C: /v1/chat/completions
  C->>O: embedding della domanda
  C->>C: ricerca ibrida (densa + full-text, RRF) con pre-filtro di accesso
  alt nessun brano pertinente
    C-->>W: "Nell'archivio non ho trovato nulla di pertinente"
  else brani trovati
    C->>O: prompt con brani [S1..Sn]
    O-->>C: stream risposta
    C->>C: verifica citazioni → file + pagina
    C-->>W: risposta con citazioni
  end
```

### 4.2 Modalità cloud anonimizzata

Se la richiesta usa l'archivio, prima della chiamata all'anonymizer il core esegue il retrieval come in 4.1b; domanda e brani vengono pseudonimizzati e approvati insieme.

```mermaid
sequenceDiagram
  participant U as Avvocato
  participant W as webui
  participant C as core
  participant A as anonymizer
  participant L as litellm
  U->>W: messaggio (studio-cloud-anonimizzato)
  W->>C: /v1/chat/completions
  C->>A: /analyze
  alt errore o timeout
    C-->>W: "Nessun invio: anonimizzazione non riuscita"
  else ok
    C->>C: crea bozza (testo, entità, hash)
    C-->>W: anteprima + draft_id
    U->>W: (opzionale) modifica mascherature
    U->>W: Approva e invia
    W->>C: POST /drafts/{id}/approve
    C->>C: verifica autore, stato, scadenza, hash (anche sui byte decifrati), anti-fuga
    C->>C: registro `send` (write-ahead) + stato approved, stessa transazione
    C->>L: byte esatti della bozza (nessun retry)
    L-->>C: risposta
    C->>C: ri-identifica, segnala tag non riconciliati, registro `result`, turni cifrati
    C-->>W: risposta con nomi reali
  end
```

## 5. Configurazione

- Un solo `.env` (da `.env.example` commentato), validato all'avvio con pydantic-settings: configurazione non valida → il servizio non parte.
- Variabili principali: `LOCAL_MODEL`, `USE_GPU`, `BIND_ADDRESS`, `CLOUD_PROVIDER`, `CLOUD_MODEL` (modello reale, registrato nel registro; LiteLLM espone l'alias `studio-cloud`), `ANON_TIMEOUT_S` (25 s), `CLOUD_TIMEOUT_S` (120 s), `DRAFT_TTL_S` (86400 s), `PREVIEW_LEGEND`, `AUDIT_DB_KEY_FILE`.
- Variabili RAG: `ARCHIVE_PATH` (percorso Windows della cartella; default `./archive-default`), `ARCHIVE_PATH_PATTERN` (default `{cliente}/{fascicolo}/**`), `ARCHIVE_SCAN_INTERVAL_S` (60), `RAG_NUM_THREADS` (4). `EMBED_MODEL` (`bge-m3:567m`) è fissato da `config/ollama/models.lock.json`, non dal `.env`. Retrieval (piano 009, default tarati dall'ADR 007): `TOP_K` (6), `RETRIEVAL_CANDIDATES` (6), `RELEVANCE_THRESHOLD` (0,54), `RELEVANCE_TEXT_MIN_SCORE` (7,0), `RERANK_ENABLED` (deve restare 0: un valore vero fa fallire l'avvio); rinviata: `INGEST_SCHEDULE` (DEBT T-29).
- Il volume `rag-index` è incluso nel backup (F-34); la cartella dell'archivio no, è dello studio.
- Segreti come file in `secrets/` (esclusa da git), montati come Docker secrets (ADR 002). `run.ps1 up` legge da `.env` solo `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY` e li scrive in `secrets/` senza BOM né newline finale; la chiave Anthropic è montata solo in `litellm`, che la esporta con un entrypoint wrapper e la legge con `os.environ/`. Mai `env_file: .env`.

## 6. Struttura del repository

```
.
├── CLAUDE.md
├── run.ps1                  # up | down | logs | test | eval-anon | eval-rag | reindex | models-pull | backup
├── compose.yml
├── compose.gpu.yml
├── .env.example
├── .claude/agents/          # planner, implementer, reviewer, python-optimizer, docker-optimizer
├── services/
│   ├── core/
│   │   └── llw_core/rag/    # scanner, convert, chunking, embed, index, worker, supervisor, eval_cli (retrieve e citazioni: piani successivi)
│   └── anonymizer/
├── config/
│   ├── litellm/config.yaml
│   └── openwebui/functions/
├── eval/
│   ├── anonymization/       # generatore sintetico, gold_entities.json, metriche
│   └── rag/                 # corpus sintetico, domande con brani attesi, metriche
├── benchmarks/
├── tests/
│   ├── unit/
│   ├── integration/
│   └── security/
└── docs/
    ├── PRD.md  TRD.md  WORKFLOW.md
    ├── adr/
    ├── plans/
    └── operations.md
```

## 7. Strategia di test

| Livello | Cosa | Quando |
|---|---|---|
| Unit | Ogni regola di riconoscimento, mapping, ri-identificazione, hash concatenato del registro | A ogni modifica |
| Integrazione | Compose effimero, flussi 4.1 e 4.2 end-to-end con provider finto | A ogni PR |
| Sicurezza | Invarianti 3.3 | A ogni PR, **mai disattivabili** |
| Valutazione anonimizzazione | Recall/precisione per tipo di entità + % documenti con almeno una fuga, su `gold_entities.json` | A ogni modifica dell'anonymizer; la recall non può scendere |
| Valutazione RAG | Su un corpus sintetico di ~200 atti (citazioni, decreti ingiuntivi, contratti, diffide, sentenze) e 50–100 domande con brano atteso: recall@5, MRR, % citazioni valide, % risposte "non trovato" corrette sulle domande senza risposta | A ogni modifica di `core/rag`; nessuna metrica può scendere oltre la tolleranza in ADR |
| Ingestione | `.\run.ps1 eval-rag`: corpus sintetico di 204 file (PDF testuali, scansioni, DOCX, cifrato, corrotto), 64 domande (dev/holdout); copertura dei brani, pagina corretta, OCR, `low_text`, recall@5 e MRR; gate e baseline in `eval/rag/thresholds.json` e `baseline.json`; test unitari di scanner, conversione, chunking, worker | A ogni PR che tocca l'ingestione |
| Retrieval | `.\run.ps1 eval-rag` (con `LLW_EVAL_GENERATE=1` per le citazioni, `LLW_EVAL_REUSE_INDEX=1` per riusare l'indice): gold set v1 e v2 (parafrasi, numeri, filtri, domande quasi pertinenti), `hybrid_recall_at_5`, `hybrid_mrr`, `not_found_accuracy`, `false_not_found_rate`, `citation_validity` (1,0), `citation_accuracy`, latenza; non regressione con tolleranza di una domanda (ADR 007); smoke di runtime in un container isolato (`test_rag_retrieval_smoke.py`) | A ogni PR che tocca `core/rag` |
| Prestazioni | `benchmarks/` per anonymizer, ingestione, latenza retrieval e avvio servizi | Su richiesta e prima di un rilascio |

## 8. Convenzioni

- Codice, identificatori e commenti in inglese; testi per l'utente in italiano.
- `uv` con lockfile e hash; `ruff`, `mypy --strict`, `pytest`.
- Log JSON strutturati: ID, conteggi, durate, esiti. Mai contenuti.
- Nuova dipendenza o immagine → licenza verificata (Apache 2.0, MIT, BSD o equivalente; altrimenti chiedere) e versione fissata.

## 9. ADR previste

| ADR | Tema | Stato |
|---|---|---|
| 001 | Open WebUI come interfaccia (vs LibreChat) | Accettata |
| 002 | LiteLLM vs chiamata diretta dal core; gestione della chiave Anthropic | Accettata |
| 003 | Cifratura SQLite: SQLCipher vs applicativa | Accettata |
| 004 | Esposizione `webui` e isolamento egress su Docker Desktop | Accettata (egress di `webui` accettato dall'owner, 5 servizi) |
| 005 | Anteprima e filtri archivio: Action/Function Open WebUI vs pagina servita dal core | Accettata — prototipo E2E rinviato alla fase cloud |
| 006 | RAG dentro il core con LanceDB embedded ed embedding via Ollama (vs servizi separati Qdrant + ingest) | Accettata |
| 007 | Soglie di qualità RAG e tolleranza di regressione | Accettata (piano 009, baseline in `eval/rag/baseline.json`) |
| 008 | Accesso a un archivio su NAS/cartella di rete da Docker Desktop | Aperta |
| 009 | Nessun permesso per fascicolo nell'MVP; identità dagli header di Open WebUI; INV-8 rivista | Accettata |
| 010 | Modello NER `rizzo-pii`, rischio di licenza accettato | Accettata |
| 011 | Flusso cloud: bozze, approvazione vincolata all'hash, contesto, registro tamper-evident | Accettata |
| 012 | Ingestione RAG: Docling con OCR Tesseract, worker supervisionato, stato SQLite, bge-m3 fissato, eval-rag | Accettata |
| 013 | Retrieval, citazioni verificate e archivio in modalità cloud | Accettata |
