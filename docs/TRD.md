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
| Testo estratto, brani (chunk), vettori, metadati | core (volume `rag-index`) | Mai |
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
  - `GET /v1/models` → espone i modelli virtuali `studio-locale`, `archivio-locale` e `studio-cloud-anonimizzato`.
  - `POST /v1/chat/completions` (con streaming).
    - `studio-locale` → inoltra a Ollama, senza archivio.
    - `archivio-locale` → retrieval sull'archivio (vedi 2.6) + Ollama, risposta con citazioni verificate.
    - `studio-cloud-anonimizzato` → se la richiesta usa l'archivio, prima il retrieval; poi domanda **e brani recuperati** vanno all'anonymizer, si crea una **bozza** e si restituisce in chat l'anteprima con le entità evidenziate e un `draft_id`. **Non invia nulla.**
    - Filtri cliente/fascicolo passati come parametri del messaggio, interpretati dal core (sintassi proposta `[cliente=Rossi] [fascicolo=2026-014]`, perché `#` apre i suggerimenti di Open WebUI: ADR 005); una Filter Function è opzionale.
- **Endpoint archivio**
  - `GET /rag/status` → documenti indicizzati, in coda, falliti con codice di errore (mai contenuti). Solo admin Open WebUI (ADR 009).
  - `POST /rag/reindex` → reindicizzazione completa o di una sottocartella. Solo admin Open WebUI (ADR 009).
  - `GET /rag/source/{chunk_id}` → file, pagina ed estratto del brano citato, previa verifica della chiave interna (ADR 009).
- **Endpoint bozze**
  - `GET /drafts/current` → la bozza `pending` più recente dell'utente nella chat degli header (usata dall'Action, ADR 011). Senza bozze in attesa risponde secondo l'ultima bozza della chat: 409 `draft_already_used` se già approvata, 410 `draft_expired` se scaduta, altrimenti 404 `draft_not_found`.
  - `GET /drafts/{id}` → `{draft_id, state, expires_at, payload_sha256, preview_markdown, pseudonymized_messages, entity_counts}`; solo l'autore.
  - `PATCH /drafts/{id}` con `{expected_sha256, add:[{text,type}], remove:[pseudonimo]}` → aggiunta/rimozione mascherature (F-12); ricalcola impronta e anteprima; 409 `draft_changed` se l'impronta attesa non coincide, 422 se il valore non compare nel testo o il pseudonimo è sconosciuto.
  - `POST /drafts/{id}/approve` con `{draft_sha256}` → `{content, warnings, audit_seq}`; vedi flusso 4.2. Codici: 404 `draft_not_found`, 403 `draft_forbidden` (solo autore, stessa chat), 409 `draft_already_used` o `draft_changed`, 410 `draft_expired`, 503 `audit_unavailable`, `cloud_unavailable`, 504 `cloud_timeout`, 502 `cloud_error`, 502 `cloud_uncertain` (esito incerto dopo la scrittura nel registro).
  - Una nuova bozza nella stessa conversazione fa scadere le precedenti `pending`; scadenza `DRAFT_TTL_S` (24 ore), payload delle bozze non approvate cancellati dopo 7 giorni.
- **Database (ADR 003, 011)**: SQLite `llw.db` nel volume `core-data` (`/data/core`), WAL, un solo worker; tabelle `conversations`, `mappings`, `drafts`, `turns`, `audit_log`; ogni colonna sensibile è un BLOB cifrato AES-GCM con AAD `tabella.colonna:<id>` e il registro delle colonne è verificato da test.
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
- Modello di embedding `bge-m3` (multilingue, contesto lungo) servito da Ollama via `/api/embed`, configurato in `EMBED_MODEL`. Chat ed embedding condividono la memoria: gestire `OLLAMA_MAX_LOADED_MODELS` e `OLLAMA_KEEP_ALIVE`, e indicizzare preferibilmente fuori orario.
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

Il RAG è un modulo del core (`services/core/rag/`) con due parti: un **worker di ingestione** in background (processo separato nello stesso container, gestito dal supervisore del core) e il **retriever** usato dalle richieste di chat.

#### Ingestione

| Fase | Scelta | Note |
|---|---|---|
| Sorgente | Cartella in `ARCHIVE_PATH` (Windows), montata **read-only** in `/archive` | Nessuna scrittura sull'archivio, verificato da test |
| Rilevamento modifiche | Scansione periodica (`ARCHIVE_SCAN_INTERVAL_S`) con confronto di hash del contenuto, dimensione e data | Gli eventi del filesystem non attraversano in modo affidabile i bind mount Windows → WSL2, quindi niente watcher |
| Parsing | Docling per PDF e DOCX (struttura, intestazioni, numero di pagina) | Versione fissata, modelli inclusi nell'immagine in build |
| OCR | OCRmyPDF + Tesseract `ita` per PDF senza testo | Documenti con poco testo estratto marcati `low_text` nello stato |
| Chunking | Strutturale (articoli, clausole, paragrafi, sezioni di atti), 300–800 token, overlap ridotto | Ogni chunk conserva file, pagina/e, titolo di sezione |
| Metadati | `cliente`, `fascicolo` dalla struttura delle cartelle tramite regola configurabile (`ARCHIVE_PATH_PATTERN`), più hash file, data, tipo file | File fuori schema → `fascicolo = null` (nell'MVP visibile a tutti, ADR 009) |
| Embedding | `bge-m3` via Ollama, a lotti | Coda persistente su SQLite con ripresa dopo riavvio |
| Indice | **LanceDB embedded** nel volume `rag-index`: vettori densi + indice full-text (BM25) sugli stessi chunk | Backup = copia della cartella; nessun servizio aggiuntivo (ADR 006) |

Cancellazione o rinomina di un file → rimozione o aggiornamento dei relativi chunk; un file modificato viene reindicizzato per intero.

#### Retrieval

1. **Pre-filtro di accesso** configurato, sempre invocato e applicato nella query sull'indice, mai a posteriori sui risultati mostrati. Nell'MVP consente tutto (ADR 009); è il punto di estensione per F-48.
2. Filtri opzionali cliente/fascicolo richiesti dall'utente.
3. Ricerca **ibrida**: densa (bge-m3) + full-text BM25, fuse con Reciprocal Rank Fusion. Il full-text aiuta su "art. 1453 c.c.", numeri di RG, nomi.
4. Reranking con `bge-reranker-v2-m3` su CPU sui primi 30 candidati, attivabile da `RERANK_ENABLED` (default acceso sulla fascia consigliata, da misurare sulla base).
5. Primi `TOP_K` (default 6) brani nel prompt, ciascuno con un identificativo `[S1]…[Sn]`.
6. Soglia di pertinenza: se nessun brano la supera, il core risponde che nell'archivio non c'è nulla di pertinente (F-46), senza chiamare il modello per inventare.

#### Citazioni verificate

- Il prompt chiede al modello di citare con i soli identificativi `[S1]…[Sn]`.
- Dopo la generazione il core sostituisce ogni identificativo con **file + pagina** e scarta quelli che non corrispondono a un brano fornito, segnalandolo all'utente (F-45).
- Una risposta senza alcuna citazione valida, a fronte di brani forniti, riceve un avviso esplicito.
- In streaming la sostituzione avviene sul testo emesso, con buffer minimo sugli identificativi.

#### Modalità cloud

I brani recuperati sono parte del testo inviato: passano dall'anonymizer **insieme** alla domanda con lo stesso mapping di conversazione, compaiono nell'anteprima e sono coperti dall'hash di approvazione. Gli identificativi `[Sn]` non contengono dati e restano invariati; la sostituzione con file e pagina avviene in locale dopo la ri-identificazione.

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
  C->>C: ricerca ibrida con pre-filtro di accesso + reranking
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
- Variabili RAG: `ARCHIVE_PATH` (percorso Windows della cartella), `ARCHIVE_PATH_PATTERN` (es. `{cliente}/{fascicolo}/**`), `ARCHIVE_SCAN_INTERVAL_S`, `EMBED_MODEL`, `RERANK_ENABLED`, `TOP_K`, `RELEVANCE_THRESHOLD`, `INGEST_SCHEDULE` (finestra oraria per indicizzazioni pesanti).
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
│   │   └── rag/             # ingest/, retrieve/, citations/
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
| Ingestione | Parsing, OCR, chunking con numero di pagina corretto, incrementale (modifica/rinomina/cancellazione) | A ogni PR che tocca l'ingestione |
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
| 007 | Soglie di qualità RAG e tolleranza di regressione | Aperta — dopo la prima misura |
| 008 | Accesso a un archivio su NAS/cartella di rete da Docker Desktop | Aperta |
| 009 | Nessun permesso per fascicolo nell'MVP; identità dagli header di Open WebUI; INV-8 rivista | Accettata |
| 011 | Flusso cloud: bozze, approvazione vincolata all'hash, contesto, registro tamper-evident | Accettata |
