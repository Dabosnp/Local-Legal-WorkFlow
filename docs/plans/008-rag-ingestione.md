# 008 — RAG, ingestione dell'archivio: corpus e gold set sintetici, scanner incrementale, conversione e OCR, chunking con provenienza, embedding, indice LanceDB, worker e endpoint admin (fase 6)

Stato: CHIUSO (2026-12-09; approvato dall'owner il 2026-12-05)
Requisiti: F-40, F-41, F-42, F-44 (solo provenienza per le citazioni), F-47 (solo metadati), F-50, F-51, NF-02, NF-09, NF-11 (prima misura), NF-13, NF-14 (PRD) · Sezioni TRD: 1.2, 2.1, 2.3, 2.6 (Ingestione; dal Retrieval solo il pre-filtro), 3.3, 3.4, 5, 6, 7, 8
Criticità: **critica** (permessi del RAG INV-8, archivio in sola lettura INV-10, log INV-5, pin dei modelli INV-6, nuove dipendenze pesanti con licenze da verificare, nuovo processo nel container `core`, limiti di memoria del compose)
Branch: `feat/008-rag-ingestione`, da `main` a `72202c0`
ADR di riferimento: 003, 004, 006, 009, 011; **nuova ADR 012 in bozza (sotto), da accettare prima del passo 1**; ADR 007 e 008 restano aperte (vedi "ADR aperte")

> **Fermo iniziale.** Il piano richiede decisioni architetturali (motore OCR e relative licenze, modello di processo del worker, dove vive lo stato dell'ingestione, cifratura dell'indice, citazione dei DOCX senza pagine) e tocca le invarianti INV-5, INV-6, INV-8, INV-10. Secondo WORKFLOW §1 e §7 il lavoro si ferma al passo 0 finché l'owner non ha deciso D1–D21 e accettato la bozza di ADR 012. Anche il passo 1 (verifica di versioni e licenze) è un punto di arresto se emerge una licenza non approvata.

## Decisioni dell'owner richieste (riepilogo per l'approvazione in un solo passaggio)

Il dettaglio di ogni decisione, con alternative, è in "Domande aperte / ADR necessarie". Per approvare tutto il piano basta confermare la colonna "Raccomandata".

| # | Tema | Raccomandata |
|---|---|---|
| D1 | Motore OCR (licenze) | **B**: OCR integrato di Docling con Tesseract CLI `ita`; niente OCRmyPDF né Ghostscript nell'immagine |
| D2 | Ampiezza di Docling | pipeline standard con modello di layout; struttura delle tabelle spenta di default, accesa solo se la misura del passo 16 lo giustifica |
| D3 | Processo del worker | sottoprocesso avviato e sorvegliato dal `lifespan` del core, riavvio con backoff |
| D4 | Stato dell'ingestione | SQLite separato `state.db` nel volume `rag-index`, unico scrittore il worker |
| D5 | Cifratura a riposo di indice e stato | nessuna cifratura applicativa (stesso livello dell'archivio); limite documentato, voce DEBT |
| D6 | Percorsi dei file in `/rag/status` | percorso relativo restituito solo nella risposta admin, mai nei log |
| D7 | Citazione dei DOCX (senza pagine) | file + titolo di sezione + numero di paragrafo; `page` nullo |
| D8 | Chunking | `HybridChunker` di Docling con tokenizer di bge-m3 incluso nell'immagine, massimo 512 token (tarabile 300–800 sul dev) |
| D9 | Pin di `bge-m3` (INV-6, DEBT T-12) | tag esplicito `bge-m3:567m` più digest del manifest verificato da `models-pull` e dal worker |
| D10 | Rilevamento modifiche e cancellazioni | dimensione + `mtime_ns`, SHA-256 se cambiano; rinomina per hash; finestra di stabilità 30 s; scansione ogni 60 s; guardia contro cancellazioni di massa |
| D11 | Formati e limiti | solo `.pdf` e `.docx`; 100 MB, 2.000 pagine, 15 minuti per documento; PDF cifrati → `encrypted` |
| D12 | Pianificazione | worker sempre attivo con thread limitati; `INGEST_SCHEDULE` rinviato (DEBT) |
| D13 | Dove gira `eval-rag` | container usa-e-getta dall'immagine `llw-core:local` sulla rete `internal` esistente, corpus in sola lettura, volume dedicato |
| D14 | Corpus sintetico | generatore deterministico versionato, artefatti in `.cache/` con manifest SHA-256 versionato; split dev/holdout 70/30 |
| D15 | Metriche e gate (ADR 007 ancora aperta) | gate di ingestione (pagina corretta 100% sui PDF testuali, copertura ≥ 95% sul dev); recall@5 densa solo informativa; tolleranza 0 provvisoria |
| D16 | Budget di prestazioni | misura sul PC dell'owner; 5.000 pagine (70% testo, 30% scansioni) estrapolate ≤ 8 h; file modificato ricercabile ≤ 5 min; worker ≤ 4 GB (budget alzato dall'owner il 2026-12-05, uguale al `mem_limit` del core); `mem_limit` del core da 1g a 4g |
| D17 | Semantica di `reindex` | `POST /rag/reindex` asincrono (202), `all` o sottocartella; reindicizzazione documento per documento |
| D18 | Indice full-text | creato già in questa fase (LanceDB FTS, italiano se supportato dalla versione fissata) |
| D19 | Readiness | un worker fermo non rende `core` unhealthy; si vede in `/rag/status` |
| D20 | ADR 008 (NAS) | resta aperta; solo cartelle locali o già visibili a Docker Desktop |
| D21 | Collegamento alla chat | nessuno in questa fase: `archivio-locale` resta segnaposto, `EmptyContextProvider` invariato |

Escalation WORKFLOW §7 da approvare esplicitamente: nuove dipendenze (Docling e transitive, tra cui PyTorch CPU nel core; LanceDB, pylance, pyarrow; pacchetti Debian di Tesseract); probabili eccezioni di licenza (`certifi` MPL-2.0, eventuali altre trovate al passo 1); nuovo processo dentro `core`; `mem_limit` del core aumentato; container usa-e-getta per `eval-rag` sulla rete `internal`. **Nessun** nuovo servizio, rete, porta o segreto.

## Obiettivo

Indicizzare in modo incrementale la cartella dell'archivio, montata in sola lettura, in un indice LanceDB nel volume `rag-index`: PDF testuali, PDF scansionati (OCR italiano) e DOCX, in brani con provenienza (file, pagina o sezione) pronta per le citazioni verificate della fase 7. Prima della pipeline si costruiscono un corpus sintetico e un gold set con `.\run.ps1 eval-rag`, così ogni passo successivo è misurabile; il pre-filtro di accesso (INV-8) è già nel percorso di query dell'indice, lo stato è visibile agli admin con `/rag/status` e la reindicizzazione si comanda con `/rag/reindex` e `.\run.ps1 reindex`.

## Perimetro

- Incluso:
  - corpus sintetico di atti italiani (citazioni, decreti ingiuntivi, contratti, diffide, sentenze) in PDF testuale, PDF scansionato e DOCX, in struttura `Cliente/Fascicolo/…` più file fuori schema; gold set di domande con brano atteso (file, pagina o sezione, frammento), split dev/holdout; metriche e `.\run.ps1 eval-rag` (oggi stub);
  - impostazioni RAG del core (`RagSettings`, senza segreti) e stato dell'ingestione in SQLite (D4);
  - scanner incrementale: nuovi, modificati, rinominati, cancellati; guardia contro l'archivio non montato o vuoto; metadati `cliente`/`fascicolo` da `ARCHIVE_PATH_PATTERN` (F-51);
  - `tests/security/test_archive_readonly.py` (INV-10, oggi assente);
  - conversione con Docling (versione e modelli fissati, inclusi nell'immagine), OCR secondo D1, marcatura `low_text`;
  - chunking con provenienza e identificativi stabili;
  - embedding con `bge-m3` tramite `ollama`, tag e digest fissati (DEBT T-12, seguito del piano 004);
  - indice LanceDB (vettori + full-text), con il punto di estensione del pre-filtro di accesso nel percorso di query e una ricerca densa minima usata solo da `eval-rag`;
  - `tests/security/test_rag_permissions.py` (INV-8, specifica in ADR 009, oggi assente);
  - worker in background nel container `core` (D3), `GET /rag/status`, `POST /rag/reindex` (solo admin), `.\run.ps1 reindex` (oggi stub);
  - log JSON con soli ID, conteggi, durate, esiti; silenziamento dei logger di terze parti (Docling, Tesseract);
  - prima misura (baseline) di qualità e prestazioni sul PC dell'owner, budget di indicizzazione;
  - documentazione: TRD §2.6 e §5, ADR 012, `operations.md`, `DEBT.md`, `licenses.md`, `CLAUDE.md`, `README.md`.
- Escluso:
  - retrieval per la chat, ricerca ibrida con RRF, reranking, soglia di pertinenza, citazioni verificate, `GET /rag/source/{chunk_id}`, modello `archivio-locale` reale e brani in modalità cloud (fase 7, piano 009); il `ContextProvider` del cloud resta `EmptyContextProvider` (D21, INV-11 invariata);
  - filtri cliente/fascicolo nella query (F-47) e per data/tipo (F-52): qui solo i metadati nell'indice;
  - permessi per fascicolo (F-48, ADR 009);
  - archivi su NAS o cartelle di rete (ADR 008, D20);
  - allegati in chat (F-05), formati diversi da PDF e DOCX (D11), finestra oraria `INGEST_SCHEDULE` (D12);
  - backup e ripristino dell'indice (`.\run.ps1 backup` resta stub, F-34);
  - nuovi servizi, reti, porte, segreti; modifiche a `services/anonymizer/`, al flusso cloud, al registro.

## Contesto

- Esistente in `main` (piani 003–007):
  - `compose.yml`: `core` su `internal` + `llm`, `read_only: true`, `tmpfs: [/tmp]`, `mem_limit: 1g`; volumi `core-data:/data/core`, `rag-index:/data/rag-index`; bind `${ARCHIVE_PATH:-./archive-default}` → `/archive` con `read_only: true` e `create_host_path: false`; `ollama` con `OLLAMA_MAX_LOADED_MODELS=2`, `mem_limit: 12g`;
  - `services/core/Dockerfile`: crea `/data/core` e `/data/rag-index` di proprietà 10001; nessun pacchetto Debian aggiuntivo; nessun modello;
  - `services/core/pyproject.toml`: dipendenze `cryptography`, `fastapi`, `uvicorn`, `pydantic-settings`, `httpx`; nessun indice PyTorch;
  - `services/core/llw_core/main.py` (`create_app(settings, client_factory, context_provider)`, `lifespan`), `settings.py` (`Settings` con `extra="forbid"` e segreti obbligatori), `auth.py` (`require_internal_key`, `require_user`, `require_admin`, `UserContext`), `api/admin.py` (`make_admin_router`, oggi solo `/audit/export`), `errors.py` (catalogo italiano), `logging_json.py` (whitelist `ALLOWED_FIELDS`), `llm/ollama.py` (client chat), `cloud/context.py` (`ContextProvider`, `EmptyContextProvider`, `Passage`);
  - `services/core/tests/test_routes_protected.py` (ogni route tranne `/health` e `/ready` dipende da `require_internal_key`);
  - `run.ps1`: `models-pull` scarica `LOCAL_MODEL` ed `EMBED_MODEL` (default `bge-m3`, cioè `latest`); `eval-rag`, `reindex`, `backup` sono stub; `audit-export` mostra lo schema "chiamata dal namespace di `webui` con la chiave interna";
  - `.env.example`: `ARCHIVE_PATH`, `ARCHIVE_PATH_PATTERN={cliente}/{fascicolo}/**`, `ARCHIVE_SCAN_INTERVAL_S` (da definire), `EMBED_MODEL=bge-m3`, `RERANK_ENABLED`, `TOP_K`, `RELEVANCE_THRESHOLD`, `INGEST_SCHEDULE`;
  - `services/anonymizer/Dockerfile` e `model.lock.json`: modello scaricato solo in build con revisione e SHA-256 per file, `HF_HUB_OFFLINE=1`; `tests/security/test_dependency_pins.py` lo verifica (schema da riusare per Docling);
  - `eval/anonymization/`: generatore, `llw_eval_anon.synth_codes` e vocabolario sintetico (riusabili), `baseline.json`, `thresholds.json`, `run_eval.py`;
  - `eval/rag/.gitkeep`, `tests/security/check_image_pins.py`, `check_secrets.py`, `test_run_ps1_static.py`, `_webui_probe.py`;
  - `docs/licenses.md`: Docling 2.149.0 (MIT, da fissare), modelli Docling (CDLA-Permissive-2.0, eccezione approvata), OCRmyPDF (MPL-2.0, approvato), Ghostscript (AGPL-3.0, approvato ma con obblighi di distribuzione **non risolti**), Tesseract e `tessdata_fast` (Apache-2.0), LanceDB 0.41.0, pylance 14.0.2, pyarrow 26.0.1 (Apache-2.0), bge-m3 (MIT, layer `sha256:daec91ffb5dd`).
- Assenti oggi e richiesti dalla tabella delle invarianti: `tests/security/test_archive_readonly.py` (INV-10), `tests/security/test_rag_permissions.py` (INV-8).
- Nuovi file (proposta; nomi adattabili, con annotazione nel Log):
  - `eval/rag/`: `llw_eval_rag/__init__.py`, `vocab.py` (riuso di `llw_eval_anon`), `templates.py`, `render.py` (PDF, DOCX, scansioni), `generator.py`, `gold.py` (schema), `metrics.py`, `report.py`; `generate.py`, `run_eval.py`, `gold_questions.json` (dev), `holdout_questions.json`, `corpus.manifest.json`, `thresholds.json`, `baseline.json` (al passo 16), `LABELING.md`, `tests/`;
  - `services/core/llw_core/rag/`: `__init__.py`, `settings.py` (`RagSettings`), `state.py` (SQLite dello stato), `scanner.py`, `paths.py` (pattern cliente/fascicolo, normalizzazione), `convert.py` (Docling + OCR), `chunking.py`, `embed.py` (client `/api/embed`), `index.py` (LanceDB), `access.py` (pre-filtro), `worker.py`, `supervisor.py`, `errors.py` (codici d'errore dei documenti), `quiet_logs.py`, `eval_cli.py`;
  - `services/core/llw_core/api/rag.py`; `services/core/docling.lock.json` e `scripts/fetch_docling_models.py`; `config/ollama/models.lock.json`;
  - `tests/security/test_archive_readonly.py`, `tests/security/test_rag_permissions.py`, `tests/security/test_logs_no_pii_rag.py`, `tests/integration/test_rag_ingest.py`; `benchmarks/rag_ingest.py`.

## Passi

Regole comuni a tutti i passi:
- un commit per passo; **test scritti prima del codice** (eseguiti rossi prima dell'implementazione, esito annotato nel Log);
- comandi da PowerShell 5.1 alla radice del repository; test del core con `uv run --directory services/core pytest …`, test di sicurezza con `uv run --project services/core pytest tests/security/…`;
- solo dati sintetici (INV-7): nomi e codici da `llw_eval_anon` o marker `MARKER-PII-<uuid4>`; fallimenti con `pytest.fail("<messaggio fisso>")`, mai `assert marker not in text`; mai `--showlocals`;
- ogni nuovo campo di log va in `ALLOWED_FIELDS` e nel relativo test; mai percorsi, nomi di file o cartelle, `cliente`, `fascicolo`, testo estratto o messaggi d'eccezione nei log (i percorsi dell'archivio contengono nomi di clienti);
- ogni nuova route riceve `require_internal_key` dal router; le route admin anche `require_admin`;
- nessuna funzione apre file sotto `/archive` se non in lettura binaria (verificato al passo 6);
- `ruff`, `ruff format --check` e `mypy --strict` verdi a ogni passo; eventuali `ignore_missing_imports` solo per modulo (`[[tool.mypy.overrides]]`) e annotati nel Log, mai globali.

### 0. Decisioni dell'owner e ADR 012 — **STOP**

- Azione: l'owner decide D1–D21 e accetta, modifica o respinge la bozza di ADR 012 e le escalation elencate in alto. Il planner registra le scelte nella sezione "Decisioni dell'owner" (da aggiungere) con data; lo stato passa ad APPROVATO solo dopo.
- File: solo questo piano.
- Verifica: `git diff --stat main -- docs/plans/008-rag-ingestione.md` mostra solo questo file.

### 1. Verifica di versioni, licenze e artefatti (solo documentazione) — **STOP se emerge una licenza non approvata**

- Azione (in una cartella di scratch, nulla nel repository oltre ai documenti):
  1. risolvere con `uv lock` (indice PyTorch CPU come nell'anonymizer) un progetto di prova con `docling==<ultima stabile>`, `lancedb`, `pyarrow`, `pylance` e annotare **l'albero completo** delle dipendenze con licenza per pacchetto (PyPI JSON, `license_expression`/classifier); segnalare in particolare: `PyMuPDF`/`fitz` (AGPL, vietato), `easyocr` e `python-bidi` (LGPL nelle versioni recenti), `certifi` (MPL-2.0), `opencv-python(-headless)` (Apache-2.0 con FFmpeg LGPL incluso nelle ruote), `rtree`, `shapely`, `scipy`, `pandas`, `lxml`, `Pillow` (MIT-CMU), `pypdfium2` (Apache-2.0/BSD-3 con PDFium), `docling-parse`, `docling-ibm-models`, `torchvision`; verificare se Docling si installa senza motori OCR non usati (extra) e quali modelli scarica la pipeline scelta in D2;
  2. per D1-B: versioni Debian bookworm di `tesseract-ocr`, `tesseract-ocr-ita`, `liblept5` e dipendenze (licenze dai file `copyright` dei pacchetti); per D1-A anche `ocrmypdf`, `pikepdf`, `ghostscript`, `qpdf`;
  3. modelli di Docling per la pipeline scelta (layout; TableFormer solo se D2 lo prevede): repository Hugging Face, revisione a 40 caratteri, file, SHA-256, dimensioni, licenza del singolo repository;
  4. tokenizer di `BAAI/bge-m3` per il chunker (D8): revisione, file `tokenizer.json` e simili, SHA-256, licenza;
  5. `bge-m3` su Ollama: tag disponibili (`567m`), digest del manifest di `bge-m3:567m` e di `latest` (devono coincidere con il layer già annotato `sha256:daec91ffb5dd…`), licenza;
  6. LanceDB alla versione fissata: supporto di FTS con tokenizer/stemming italiano (D18), `prefilter` nelle query vettoriali, compatibilità con processi lettori e scrittore distinti.
- File: `docs/licenses.md` (righe nuove o aggiornate, con fonte e data), Log del piano (versioni e decisioni d'escalation). Se una dipendenza ha licenza fuori da Apache/MIT/BSD e non è già approvata, l'implementer **si ferma** e chiede all'owner (eccezione o alternativa).
- Verifica:
  ```powershell
  git diff --stat main -- docs/
  ```

### 2. Corpus sintetico e generatore deterministico (prima della pipeline)

- Test prima (`eval/rag/tests/`):
  - `test_generator.py`: due esecuzioni con lo stesso seme producono file con lo stesso SHA-256 (PDF con metadati e date fisse, DOCX con `core.xml` fisso, scansioni con rumore da seme); il manifest `corpus.manifest.json` elenca percorso relativo, tipo, numero di pagine, SHA-256 di ogni file;
  - composizione: circa 200 documenti (D14), tutti e cinque i tipi di atto, almeno il 25% di PDF scansionati (rasterizzati a 200–300 dpi con leggera rotazione e rumore), almeno il 20% DOCX, almeno 10 file fuori dallo schema `Cliente/Fascicolo/…`, sezioni che attraversano il cambio pagina, intestazioni e piè di pagina ripetuti, numeri di pagina stampati, una tabella in almeno 10 documenti, un PDF cifrato, un PDF corrotto, un file non supportato (`.doc`), un file nascosto/temporaneo (`~$x.docx`), un nome con caratteri accentati e spazi;
  - INV-7: ogni nome, CF, P.IVA, IBAN viene da `llw_eval_anon` (codici sintetici con checksum validi ma generati); `tests/security/check_secrets.py` sulla cartella generata → 0;
  - nessun file generato è versionato (`.gitignore` copre `.cache/`).
- Codice: `eval/rag/llw_eval_rag/{vocab,templates,render,generator}.py`, `eval/rag/generate.py` (scrive in `.cache/llw-rag-eval/corpus/`), `eval/rag/corpus.manifest.json`; dipendenze **solo dev** del core secondo il passo 1 (proposta: `reportlab`, `python-docx`, `pypdfium2`, `Pillow`), versioni fissate e licenze in `docs/licenses.md`.
- Verifica:
  ```powershell
  uv run --project services/core python eval/rag/generate.py --check
  uv run --project services/core pytest eval/rag/tests -v
  uv run --project services/core python tests/security/check_secrets.py
  ```

### 3. Gold set, metriche e `.\run.ps1 eval-rag` (cornice)

- Test prima (`eval/rag/tests/`):
  - `test_gold_schema.py`: ogni voce di `gold_questions.json` (dev) e `holdout_questions.json` ha `id`, `question` (italiano), `kind` (`answerable` | `unanswerable`), per le `answerable` almeno un `expected` con `path` relativo esistente nel manifest, `page` (PDF) o `section` + `paragraph` (DOCX, D7), `snippet` (frammento esatto presente nel testo sorgente generato); 50–100 domande totali, almeno il 15% `unanswerable` (servono alla fase 7); nessuna domanda dell'holdout condivide il documento atteso con il dev;
  - `test_metrics.py` (funzioni pure, dati finti): `page_accuracy` (il frammento atteso è in un brano la cui provenienza include la pagina o sezione attesa), `chunk_coverage` (il frammento sta per intero in un solo brano, dopo normalizzazione di spazi e trattini di a capo), `ocr_snippet_recall` (similarità ≥ soglia sui soli documenti scansionati), `recall_at_k` e `mrr` (densa, informative), `low_text_flagged`; casi limite (nessun brano, frammento a cavallo di due brani);
  - `test_report.py`: il report JSON contiene solo ID, conteggi e metriche (nessun testo, nessuna domanda, nessun frammento); confronto con `baseline.json` e `thresholds.json` con tolleranza (D15): metrica sotto soglia → exit code 1; baseline assente → exit code 3 "misura senza baseline", mai 0.
- Codice: `eval/rag/llw_eval_rag/{gold,metrics,report}.py`, `eval/rag/run_eval.py`, `eval/rag/thresholds.json`, `eval/rag/LABELING.md` (come si scrivono le domande, divieto di dati reali); `run.ps1` (`Invoke-EvalRag`: genera e verifica il corpus, esegue i test di `eval/rag`, poi la misura; finché la pipeline non esiste, cioè fino al passo 16, la misura termina con exit code 2 e il messaggio "Misura della pipeline non ancora disponibile", **mai** 0); `tests/security/test_run_ps1_static.py` esteso (ASCII, nessuna stampa di contenuti).
- Verifica:
  ```powershell
  uv run --project services/core pytest eval/rag/tests -v
  uv run --project services/core pytest tests/security/test_run_ps1_static.py -v
  .\run.ps1 eval-rag; $LASTEXITCODE   # atteso 2 fino al passo 16
  ```

### 4. Impostazioni RAG e stato dell'ingestione in SQLite (D4)

- Test prima:
  - `services/core/tests/test_rag_settings.py`: `RagSettings` (pydantic-settings, `extra="forbid"`, **nessun segreto**, così il worker e `eval_cli` non leggono `/run/secrets`): `archive_root=/archive`, `index_dir=/data/rag-index`, `archive_path_pattern`, `archive_scan_interval_s` (default D10), `stability_window_s`, `embed_model` (default `bge-m3:567m`), `embed_model_digest` (da `config/ollama/models.lock.json`, D9), `embed_batch_size`, `rag_num_threads`, `max_file_mb`, `max_pages`, `doc_timeout_s`, `low_text_chars_per_page`, `chunk_max_tokens`, `table_structure` (D2); valori non validi → il processo non parte (log con soli nomi di campo);
  - `services/core/tests/test_rag_state.py`: apertura di `state.db` su `tmp_path` con WAL, `foreign_keys`, migrazioni con `user_version`; tabelle `documents(doc_id, rel_path UNIQUE, cliente, fascicolo, size, mtime_ns, sha256, file_type, state CHECK IN ('queued','processing','indexed','failed','skipped','deleted'), error_code, attempts, pages, chunks, ocr, low_text, chunker_version, embed_digest, first_seen, updated_at)`, `reindex_requests(id, scope, rel_prefix, requested_by, requested_at, taken_at, done_at)`, `worker_status(singola riga: pid, state, heartbeat_at, last_scan_at, last_scan_ms, archive_available, message_code)`, `index_meta(schema_version, embed_model, embed_digest, dim, chunker_version)`; transizioni ammesse (`queued→processing→indexed|failed`, `processing→queued` al riavvio), `attempts` massimo 3 poi `failed`; `repr` dei record senza percorso.
- Codice: `services/core/llw_core/rag/{__init__,settings,state,errors}.py`; `errors.py` del RAG con i codici dei documenti (`unsupported`, `too_large`, `too_many_pages`, `encrypted`, `corrupted`, `timeout`, `ocr_failed`, `conversion_failed`, `embed_failed`, `index_failed`), mai messaggi liberi.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_settings.py tests/test_rag_state.py -v
  ```

### 5. Scanner incrementale (D10, F-41, F-51)

- Test prima (`services/core/tests/test_rag_scanner.py`, archivio su `tmp_path`):
  - primo giro: tutti i `.pdf`/`.docx` in `queued`; non supportati in `skipped` con `unsupported`; file nascosti, temporanei (`~$*`, `.~lock*`, `Thumbs.db`, `desktop.ini`) ignorati e non contati come documenti;
  - nessuna modifica → nessun hash ricalcolato (spia sulla funzione di hash); `mtime` cambiato con contenuto uguale → solo aggiornamento di `mtime_ns`, nessuna reindicizzazione;
  - contenuto cambiato → `queued`; file in scrittura (dimensione o `mtime` cambiati entro `stability_window_s`) → rimandato al giro successivo;
  - rinomina o spostamento (stesso SHA-256, percorso nuovo, vecchio percorso sparito) → aggiornamento di `rel_path`, `cliente`, `fascicolo`, nessun nuovo embedding; due copie identiche in cartelle diverse → due documenti distinti;
  - cancellazione → `deleted` e richiesta di rimozione dei brani;
  - **guardia**: radice assente, non leggibile o vuota mentre lo stato ha documenti indicizzati, oppure più del 50% dei documenti spariti in un solo giro → nessuna cancellazione, `archive_available=false` o `message_code=mass_deletion_paused`, evento di log `rag_scan` con `outcome` dedicato;
  - collegamenti simbolici non seguiti (nessun file fuori dalla radice); percorsi normalizzati NFC in forma POSIX relativa; confronto senza distinzione maiuscole/minuscole per le rinomine su NTFS;
  - `ARCHIVE_PATH_PATTERN` `{cliente}/{fascicolo}/**` → metadati; file fuori schema → `fascicolo = null` (e `cliente` se mancante); pattern non valido → errore di configurazione;
  - lo scanner apre i file solo con `open(path, "rb")` (spia su `builtins.open`); su una radice in sola lettura (`chmod`, solo dove il sistema lo consente) il giro completo riesce.
- Codice: `services/core/llw_core/rag/{scanner,paths}.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_scanner.py -v
  ```

### 6. `tests/security/test_archive_readonly.py` (INV-10)

- Test (contenuto del passo):
  - statico, su `compose.yml` renderizzato (`_compose.py`): `core` monta `/archive` come bind con `read_only: true` e `create_host_path: false`; nessun altro servizio monta `ARCHIVE_PATH`; nessun override in `compose*.yml` cambia il mount;
  - statico (AST) su `services/core/llw_core/rag/*.py`: nessuna chiamata a `open` con modalità diversa da `"rb"`/`"r"`, nessun `os.remove`, `unlink`, `rename`, `replace`, `rmdir`, `shutil.*`, `write_*`, `touch`, `chmod`, `utime` su percorsi; tutte le scritture passano da `rag/state.py` e `rag/index.py`, che accettano solo percorsi sotto `index_dir` (verifica runtime con un percorso sotto `/archive` → eccezione);
  - runtime (`@pytest.mark.docker`, con stack attivo): `docker exec core` → `/proc/mounts` riporta `/archive` con `ro`; tentativo di creare un file in `/archive` fallisce; alla fine di `tests/integration/test_rag_ingest.py` (passo 17) gli SHA-256 e gli `mtime` di tutti i file del corpus sono invariati.
- File: `tests/security/test_archive_readonly.py`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_archive_readonly.py -v
  ```

### 7. Dipendenze, immagine del core e modelli inclusi in build (INV-2, INV-6)

- Test prima:
  - `tests/security/test_dependency_pins.py` esteso al core (senza indebolire la parte anonymizer): `docling`, `lancedb`, `pyarrow`, `torch`, `torchvision` fissati con `==`; torch e torchvision solo dall'indice CPU; nessun pacchetto CUDA; ogni pacchetto del lock con hash; pacchetti vietati assenti dal lock (almeno `pymupdf`, `pymupdfb`, `fitz`, più quelli individuati al passo 1, per esempio `easyocr` con D1-B);
  - `docling.lock.json`: revisione a 40 caratteri, SHA-256 per file, estensioni ammesse, nessun pickle (`.bin`, `.pt`, `.pkl` vietati se esiste l'alternativa safetensors/onnx, altrimenti eccezione annotata dall'owner); stesso controllo per i file del tokenizer di bge-m3;
  - Dockerfile del core: stage `weights` che scarica dal lock con verifica SHA-256; nell'immagine finale `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `HF_HOME=/tmp/hf`, `DOCLING_ARTIFACTS_PATH` (o equivalente della versione fissata); pacchetti Debian con versione esplicita (`apt-get install tesseract-ocr=<ver> tesseract-ocr-ita=<ver>`, D1-B) e `--no-install-recommends`; nessuna stringa `latest`;
  - `check_image_pins.py` → 0 (nessuna nuova immagine esterna; le basi restano quelle fissate);
  - runtime (`@pytest.mark.docker`): `docker run --rm --network none llw-core:local tesseract --list-langs` contiene `ita`; `python -c "import docling, lancedb"` riesce senza rete; l'utente è 10001 e i modelli sono di root in sola lettura.
- Codice: `services/core/pyproject.toml` e `uv.lock` (indice `pytorch-cpu` esplicito come nell'anonymizer), `services/core/docling.lock.json`, `services/core/scripts/fetch_docling_models.py`, `services/core/Dockerfile`, `compose.yml` (`mem_limit` del core secondo D16, variabili RAG con default: `ARCHIVE_SCAN_INTERVAL_S`, `EMBED_MODEL`, `RAG_NUM_THREADS`; nessuna modifica a reti, porte, segreti), `.env.example` (valori al posto di "DA DEFINIRE" dove decisi), `docs/licenses.md`.
- Verifica:
  ```powershell
  cd services/core; uv lock --check; uv sync --locked; cd ../..
  uv run --project services/core pytest tests/security/test_dependency_pins.py tests/security/test_networks.py tests/security/test_secrets.py -v
  uv run --project services/core python tests/security/check_image_pins.py
  docker compose config --quiet
  docker compose build core
  ```

### 8. Conversione con Docling e OCR (D1, D2, D11)

- Test prima (`services/core/tests/test_rag_convert.py`; i casi con Docling reale usano i modelli scaricati in `.cache/llw-docling-models/` dallo stesso script del passo 7, come fa `eval-anon`; i casi con Tesseract sono `@pytest.mark.docker` ed eseguiti nell'immagine dal passo 16):
  - interfaccia `convert(path) -> ParsedDocument` con pagine (`page_no` a partire da 1), blocchi con tipo (titolo, paragrafo, voce di elenco, tabella), testo, pagina; DOCX con `section` e `paragraph` progressivo (D7), `page=None`;
  - PDF testuale del corpus: il numero di pagine coincide col manifest; ogni frammento atteso del gold set (dev) dei PDF testuali compare nel blocco della pagina attesa;
  - OCR: pagine con meno di `low_text_chars_per_page` caratteri estratti → OCR della sola pagina in italiano; documento con poco testo anche dopo l'OCR → `low_text=true` (stato, non errore);
  - limiti D11: file oltre `max_file_mb` o `max_pages` → `too_large`/`too_many_pages` senza aprire il contenuto oltre l'intestazione; PDF cifrato → `encrypted`; file corrotto → `corrupted`; conversione oltre `doc_timeout_s` → il processo figlio di conversione viene terminato e il documento va in `timeout` (il worker continua);
  - nessuna rete: la conversione funziona con `HF_HUB_OFFLINE=1` e `socket` bloccato (monkeypatch che fa fallire ogni `connect`);
  - nessun file scritto fuori da `/tmp` (il processo gira con `read_only: true`; i temporanei di OCR vanno in una cartella di `tempfile` rimossa a fine documento);
  - `quiet_logs.py`: i logger `docling*`, `docling_core*`, `docling_parse*`, `PIL`, `pypdfium2`, `lancedb`, `torch`, `transformers` sono portati a `CRITICAL` o filtrati; stdout e stderr di `tesseract` catturati e mai inoltrati; con un PDF il cui **nome** e **contenuto** contengono marker e che fallisce di proposito, nessun marker compare nei log catturati (`caplog`, `capfd`).
- Codice: `services/core/llw_core/rag/{convert,quiet_logs}.py`.
- Verifica:
  ```powershell
  uv run --directory services/core python scripts/fetch_docling_models.py --dest ../../.cache/llw-docling-models
  uv run --directory services/core pytest tests/test_rag_convert.py -v
  ```

### 9. Chunking con provenienza (D8, preparazione di INV-9)

- Test prima (`services/core/tests/test_rag_chunking.py`):
  - ogni brano ha `chunk_id` stabile = SHA-256 di (`sha256` del file, `chunker_version`, indice del brano), `doc_id`, testo, `page_start`, `page_end` (PDF) o `section`/`paragraph` (DOCX), `section_title` (può essere vuoto), `token_count`;
  - nessun brano senza provenienza (test su tutto il corpus dev);
  - limite massimo di token rispettato con il tokenizer di bge-m3 (file inclusi in build, passo 7); brani troppo piccoli fusi con i vicini della stessa sezione; il titolo di sezione è premesso al testo da indicizzare ma la provenienza resta quella del corpo;
  - una sezione a cavallo di due pagine produce `page_start < page_end`; le intestazioni e i piè di pagina ripetuti non producono brani propri (se Docling li classifica come tali);
  - stessa entrata → stessi `chunk_id` (deterministico); cambio di `chunker_version` → identificativi diversi (innesca la reindicizzazione, passo 12).
- Codice: `services/core/llw_core/rag/chunking.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_chunking.py -v
  ```

### 10. Pin di `bge-m3` (D9, INV-6, DEBT T-12)

- Test prima:
  - `tests/security/test_model_pins.py` (nuovo): `config/ollama/models.lock.json` contiene `bge-m3` con tag diverso da `latest`, digest del manifest (`sha256:` + 64 esadecimali), licenza; `EMBED_MODEL` in `.env.example`, `compose.yml` e default di `RagSettings` coincide col tag del lock; `run.ps1` non contiene `bge-m3'` senza tag;
  - `test_run_ps1_static.py` esteso: `models-pull` legge il digest atteso dal lock e lo confronta con quello restituito da `ollama` dopo il download (`/api/tags`, campo `digest`), stampando solo nome e esito; digest diverso → exit code 1 e messaggio "Il modello scaricato non corrisponde alla versione fissata";
  - runtime (`@pytest.mark.docker`): dopo `models-pull`, `/api/tags` di `ollama` riporta il digest del lock.
- Codice: `config/ollama/models.lock.json`, `run.ps1` (`Invoke-ModelsPull`), `.env.example`, `compose.yml`, `docs/licenses.md` (riga bge-m3 con tag e digest).
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_model_pins.py tests/security/test_run_ps1_static.py -v
  .\run.ps1 models-pull
  ```

### 11. Client di embedding (`/api/embed` di Ollama)

- Test prima (`services/core/tests/test_rag_embed.py`, `httpx.MockTransport`):
  - all'avvio il client verifica con `/api/tags` che `embed_model` sia presente col digest del lock: assente → stato `embed_model_missing`, digest diverso → `embed_model_mismatch`; in entrambi i casi nessun embedding e nessuna scrittura nell'indice;
  - richieste a lotti di `embed_batch_size`; ogni vettore ha dimensione 1024 ed è finito (nessun NaN); dimensione diversa → errore `embed_failed`;
  - timeout e 5xx → al massimo 3 tentativi con backoff, poi documento in `failed` con `embed_failed` (il worker passa al successivo); `ConnectError` prolungato → il worker si mette in attesa (`message_code=ollama_unavailable`) senza consumare i tentativi dei documenti;
  - i corpi di richiesta e risposta non compaiono mai nei log né nelle eccezioni (marker nel testo e nel corpo d'errore).
- Codice: `services/core/llw_core/rag/embed.py` (client separato da `llm/ollama.py`, stesso `client_factory`).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_embed.py -v
  ```

### 12. Indice LanceDB e pre-filtro di accesso (INV-8, D17, D18)

- Test prima:
  - `services/core/tests/test_rag_index.py` (LanceDB su `tmp_path`):
    - schema della tabella `chunks`: `chunk_id`, `doc_id`, `rel_path`, `cliente`, `fascicolo`, `file_type`, `page_start`, `page_end`, `section`, `paragraph`, `section_title`, `text`, `vector` (1024 float32), `ocr`, `chunker_version`, `embed_digest`, `indexed_at`;
    - `replace_document(doc_id, chunks)` sostituisce tutti i brani di un documento in un'unica operazione (nessuno stato intermedio visibile con brani vecchi e nuovi mescolati); `delete_document`; `update_document_metadata` per le rinomine (nessun nuovo vettore);
    - `index_meta` incoerente (digest del modello, dimensione, `chunker_version`) → l'indice rifiuta le scritture finché non parte la reindicizzazione completa (il worker la accoda da solo);
    - indice full-text creato sui testi (D18), con tokenizer italiano se disponibile nella versione fissata (annotato nel Log); `optimize` e pulizia delle versioni vecchie periodiche, senza perdere dati;
    - le scritture accettano solo percorsi sotto `index_dir` (collegato al passo 6).
  - `tests/security/test_rag_permissions.py` (parte indice, specifica ADR 009):
    - `search_dense(vector, k, access, filters=None)` ha `access: AccessFilter` **obbligatorio** (nessun default); `AllowAllFilter` è l'unico filtro nell'MVP; uno spy registra che il filtro è **sempre** invocato, anche quando consente tutto;
    - il predicato di accesso entra nella query LanceDB con `prefilter=True`: con un filtro di prova che ammette solo un documento poco somigliante alla query e `k=5`, il risultato contiene quel documento (con un filtro a posteriori sarebbe vuoto); nessun filtraggio in Python dopo la query (test strutturale AST su `rag/index.py`);
    - AST: nessun modulo fuori da `rag/index.py` chiama direttamente `search` di LanceDB.
- Codice: `services/core/llw_core/rag/{index,access}.py` (`AccessFilter` protocollo con `predicate(user) -> AccessPredicate`, `AllowAllFilter`); la ricerca densa minima serve solo a `eval-rag` e ai test, non è esposta da nessuna route (D21).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_index.py -v
  uv run --project services/core pytest tests/security/test_rag_permissions.py -v
  ```

### 13. Worker di ingestione e supervisione (D3, D12, D19)

- Test prima (`services/core/tests/test_rag_worker.py`, `test_rag_supervisor.py`; dipendenze finte per conversione, embedding e indice):
  - ciclo: scansione ogni `archive_scan_interval_s` → elaborazione della coda in ordine (prima modifiche e nuovi, poi reindicizzazioni) → aggiornamento di `worker_status` (`heartbeat_at` a ogni documento e almeno ogni 30 s);
  - un solo scrittore: lock di file in `index_dir`; un secondo worker non parte (`message_code=already_running`);
  - riavvio: documenti rimasti in `processing` tornano `queued` con `attempts+1`; oltre 3 tentativi → `failed`;
  - richieste di `reindex_requests` prese in carico una volta sola; `scope=all` rimette in coda tutti i documenti; `scope=folder` solo quelli con `rel_path` che inizia col prefisso; cambio di `chunker_version` o digest del modello → reindicizzazione completa automatica;
  - thread limitati (`rag_num_threads` per torch e per Tesseract tramite `OMP_THREAD_LIMIT`), priorità bassa (`os.nice`);
  - supervisore nel `lifespan` di `create_app`: avvia `python -m llw_core.rag.worker` come sottoprocesso, lo riavvia con backoff esponenziale (massimo 5 minuti) se termina, lo ferma con `SIGTERM` e attesa limitata alla chiusura; stdout/stderr del figlio passano solo dal formatter JSON (il figlio chiama `configure_logging` e `quiet_logs`); una morte del worker non cambia `/health` né `/ready` (D19);
  - log: `rag_scan` (`count` per categoria tramite campi dedicati, `duration_ms`, `outcome`), `rag_doc` (`doc_id`, `outcome`, `error_type`, `pages`, `chunks`, `duration_ms`), `rag_worker` (`outcome`: `started`, `restarted`, `stopped`); nuovi campi in `ALLOWED_FIELDS` (`doc_id`, `pages`, `chunks`, `queued`, `indexed`, `failed`, `deleted`) e in `test_logging_json.py`.
- Codice: `services/core/llw_core/rag/{worker,supervisor}.py`, `main.py` (avvio del supervisore nel `lifespan`, disattivabile solo nei test tramite parametro di `create_app`, **non** tramite variabile d'ambiente), `logging_json.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_worker.py tests/test_rag_supervisor.py tests/test_logging_json.py -v
  .\run.ps1 test
  ```

### 14. `GET /rag/status` e `POST /rag/reindex`, solo admin (F-50, ADR 009, INV-8)

- Test prima:
  - `services/core/tests/test_rag_api.py`:
    - `GET /rag/status` → `{worker: {state, heartbeat_at, last_scan_at, archive_available, message_code}, counts: {indexed, queued, processing, failed, skipped, deleted, low_text}, embed_model: {name, digest_ok}, failed: [{doc_id, rel_path, error_code, attempts, updated_at}], low_text: [{doc_id, rel_path}]}` con elenchi paginati (`limit`, `offset`); `rel_path` presente secondo D6; nessun testo estratto, nessun brano;
    - `POST /rag/reindex` con `{"scope": "all"}` o `{"scope": "folder", "path": "Cliente/Fascicolo"}` → 202 `{request_id}`; `path` assoluto, con `..`, `\`, caratteri di controllo o fuori dall'archivio → 422 senza eco; richiesta già pendente con lo stesso ambito → 409 `rag_reindex_pending`;
    - catalogo italiano in `errors.py` (`rag_reindex_pending`, `rag_unavailable` se `state.db` non è leggibile);
    - log `rag_status`, `rag_reindex_requested` con `user_id`, `count`, `outcome`, senza percorso.
  - `tests/security/test_rag_permissions.py` (parte endpoint): senza chiave interna valida → 401; ruolo non `admin` → 403; chiave errata con ruolo admin → 401; vale per entrambe le route;
  - `services/core/tests/test_routes_protected.py` invariato e verde (copre le nuove route).
- Codice: `services/core/llw_core/api/rag.py` (router da `make_admin_router("/rag")`), `api/admin.py` (docstring), `main.py`, `errors.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_api.py tests/test_routes_protected.py tests/test_errors.py -v
  uv run --project services/core pytest tests/security/test_rag_permissions.py tests/security/test_core_auth.py -v
  ```

### 15. `.\run.ps1 reindex` e test INV-5 del RAG

- Test prima:
  - `tests/security/test_run_ps1_static.py` esteso: `reindex` (opzionale `-Path <sottocartella>`) chiama `POST /rag/reindex` dal namespace di `webui` come `audit-export` (utente tecnico `reindex-cli`, ruolo `admin`), poi `GET /rag/status` e stampa **solo** conteggi e stato del worker, mai percorsi; il file resta ASCII; nessun `eval-rag`/`reindex` nel ramo degli stub;
  - `tests/security/test_logs_no_pii_rag.py` (nuovo; i file esistenti restano invariati): archivio temporaneo con marker nel **nome della cartella cliente**, nel **nome del file**, nel **contenuto** (testo e OCR) e in un file che fallisce di proposito; worker completo in-process con Docling reale (PDF testuale e DOCX) e dipendenze finte per l'embedding; nessun marker in log, stdout, stderr, corpi d'errore delle route; controllo positivo sugli eventi `rag_scan`, `rag_doc` e sui campi ammessi.
- Codice: `run.ps1` (`Invoke-Reindex`, `Show-Usage`), test.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_run_ps1_static.py tests/security/test_logs_no_pii_rag.py tests/security/test_logs_no_pii_core.py -v
  .\run.ps1 test-security
  ```

### 16. `eval-rag` completo, prima baseline e benchmark sul PC dell'owner (D13, D15, D16)

- Azione:
  - `llw_core/rag/eval_cli.py`: indicizza il corpus montato in sola lettura in un indice temporaneo, poi calcola le metriche del passo 3 con la ricerca densa del passo 12 (filtro `AllowAllFilter`); scrive solo il report JSON (ID e metriche) in una cartella montata;
  - `run.ps1` `Invoke-EvalRag`: genera il corpus in `.cache/llw-rag-eval/corpus`, esegue `docker run --rm --network llw_internal --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges --user 10001:10001 -v <corpus>:/archive:ro -v llw_rag-eval:/data/rag-index -v <report>:/out llw-core:local python -m llw_core.rag.eval_cli` (nessuna rete con egress, nessun segreto; volume `llw_rag-eval` ricreato a ogni esecuzione); richiede `ollama` attivo con `bge-m3` al digest fissato, altrimenti exit code 1 con istruzione `models-pull`;
  - prima misura su dev e holdout → `eval/rag/baseline.json`; `thresholds.json` con i gate di D15; esecuzione dei casi `@pytest.mark.docker` dei passi 7 e 8 (OCR reale) nell'immagine;
  - `benchmarks/rag_ingest.py`: pagine/minuto per PDF testuali, scansioni e DOCX, brani/secondo di embedding, memoria massima del worker, tempo "file modificato → indicizzato"; estrapolazione a 5.000 pagine con il mix di D16; risultati (tabella e caratteristiche della macchina: CPU, thread, RAM, Docker Desktop) nel Log;
  - taratura sul **solo dev** di `chunk_max_tokens` (300–800) e di D2 (tabelle); l'holdout si misura una volta, a taratura finita.
- File: `services/core/llw_core/rag/eval_cli.py`, `run.ps1`, `eval/rag/baseline.json`, `eval/rag/thresholds.json`, `benchmarks/rag_ingest.py`, Log del piano.
- Verifica:
  ```powershell
  .\run.ps1 up
  .\run.ps1 models-pull
  .\run.ps1 eval-rag; $LASTEXITCODE   # atteso 0 con i gate di D15
  uv run --project services/core python benchmarks/rag_ingest.py --report .cache/llw-rag-eval/bench.json
  ```

### 17. Smoke di integrazione con lo stack (incrementale e sola lettura)

- Test (`tests/integration/test_rag_ingest.py`, `@pytest.mark.docker`):
  - precondizione: stack avviato con `ARCHIVE_PATH` puntato a una **copia** del corpus in `.cache/llw-rag-eval/archive-smoke/` (impostata nell'ambiente del processo di test, non in `.env`); `bge-m3` al digest fissato;
  - tramite `_webui_probe` (soli metadati): `/rag/status` raggiunge `queued=0` entro un tempo massimo derivato dal benchmark; conteggi coerenti col manifest (indicizzati, `skipped`, `failed` attesi per il PDF cifrato e quello corrotto, `low_text` atteso);
  - sull'host: aggiunta di un file, modifica di un altro, rinomina di un terzo, cancellazione di un quarto → entro 5 minuti (NF-13) lo stato riflette le quattro operazioni, la rinomina senza nuovo embedding (conteggio `rag_doc` invariato per quel `doc_id`);
  - `.\run.ps1 reindex -Path <cartella>` → 202 e reindicizzazione della sola cartella;
  - INV-10: SHA-256 e `mtime` dei file non toccati dal test invariati; `/proc/mounts` `ro`;
  - INV-5: `docker compose logs core --since <t0>` senza nomi di file, cartelle, marker, CF o nomi sintetici del corpus;
  - riavvio di `core` a metà indicizzazione → ripresa senza duplicati (conteggio dei brani per documento invariato);
  - alla fine lo stack torna alla configurazione normale (`.\run.ps1 up`), annotato nel Log.
- Verifica:
  ```powershell
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_rag_ingest.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  .\run.ps1 up
  .\run.ps1 test-security
  ```

### 18. Documentazione, debito e Stato

- File:
  - `docs/adr/012-ingestione-rag.md` (dalla bozza sotto, stato Accettata con le decisioni dell'owner);
  - `docs/TRD.md`: §2.6 Ingestione (OCR secondo D1, worker D3, stato D4, citazione dei DOCX D7, chunking D8, pin di bge-m3 D9, guardia sulle cancellazioni D10, limiti D11), §2.1 (`/rag/status`, `/rag/reindex` con corpo e codici), §1.2 (stato dell'ingestione nel volume `rag-index`, non cifrato, D5), §5 (variabili RAG con default), §7 (eval-rag reale), §9 (ADR 012; ADR 007 e 008 ancora aperte, con la baseline misurata);
  - `docs/operations.md`: configurare `ARCHIVE_PATH`, primo avvio dell'indicizzazione, lettura di `/rag/status` (tramite `reindex` o dal pannello), `reindex`, cosa fare con `failed`/`low_text`/`mass_deletion_paused`/`embed_model_mismatch`, `eval-rag`, consumo di memoria e indicizzazione fuori orario;
  - `docs/DEBT.md`: T-12 chiusa; nuove voci: indice e stato non cifrati a riposo (D5), DOCX senza pagine (D7, domanda per i clienti), formati non supportati (D11, domanda per i clienti: `.doc`, `.odt`, email, `.p7m`), `INGEST_SCHEDULE` rinviato (D12), budget misurato su dati sintetici (D16), NAS e cartelle di rete (ADR 008), obblighi AGPL se D1-A, metriche sintetiche che sovrastimano quelle reali (come F-24);
  - `docs/licenses.md`: tutte le righe nuove con versione fissata (già al passo 1/7: qui solo il riallineamento finale);
  - `CLAUDE.md`: Stato (piano 008), ADR 012, tabella Comandi (`eval-rag`, `reindex` implementati), invarianti INV-8 e INV-10 con i file di test ora esistenti (testo delle invarianti invariato);
  - `README.md`: archivio e indicizzazione.
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  .\run.ps1 eval-rag
  uv run --project services/core python tests/security/check_secrets.py
  uv run --project services/core python tests/security/check_image_pins.py
  git status
  ```

## Criteri di accettazione

- [x] Decisioni D1–D21 registrate e ADR 012 accettata prima del passo 1; esito della verifica delle licenze (passo 1) registrato in `docs/licenses.md` e nel Log, nessuna licenza non approvata nell'immagine.
- [x] `.\run.ps1 test` verde (ruff, format, `mypy --strict`, pytest di core e anonymizer); `git diff --stat main -- services/anonymizer` vuoto.
- [x] `.\run.ps1 test-security` verde con e senza stack, compresi `test_egress.ps1` e i test dei piani 003–007 **senza modifiche** che li indeboliscano.
- [x] `tests/security/test_archive_readonly.py` esiste e passa (statico, AST, runtime): `/archive` `ro`, nessuna scrittura possibile, corpus invariato dopo lo smoke.
- [x] `tests/security/test_rag_permissions.py` esiste e passa: pre-filtro sempre invocato e applicato nella query (`prefilter=True`, prova con `k=5`), 401 senza chiave, 403 senza ruolo admin su `/rag/status` e `/rag/reindex`.
- [x] `tests/security/test_logs_no_pii_rag.py` passa: nessun nome di file, cartella, contenuto o marker nei log, anche con Docling e Tesseract reali e con documenti che falliscono.
- [x] `bge-m3` fissato per tag e digest (`config/ollama/models.lock.json`), verificato da `models-pull` e dal worker; nessun `latest` nel repository (`test_model_pins.py`); DEBT T-12 chiusa.
- [x] Docling, LanceDB, pyarrow, torch CPU e pacchetti Debian fissati per versione; modelli Docling e tokenizer inclusi in build con SHA-256 (`docling.lock.json`); `check_image_pins.py` → 0.
- [x] Scanner: nuovi, modificati, rinominati (senza nuovo embedding), cancellati gestiti; guardia contro archivio assente o cancellazioni di massa (test unit e smoke).
- [x] Ogni brano ha provenienza (pagina per i PDF, sezione e paragrafo per i DOCX, D7) e `chunk_id` stabile.
- [ ] **NON RISPETTATO, accettato dall'owner (2026-12-05):** `.\run.ps1 eval-rag` misura davvero (exit 0 solo con baseline e gate di D15 rispettati; 2 o 3 negli altri casi). `eval-rag` misura e resta rosso (exit 1) perché `page_accuracy` = 0,9615 < 1,0 sul dev (limite noto, DEBT T-33); `eval/rag/baseline.json` contiene solo il dev (holdout non misurato: la misura completa è stata interrotta).
- [x] `.\run.ps1 reindex` funziona (tutto e sottocartella) e stampa solo conteggi.
- [x] Benchmark sul PC dell'owner registrato nel Log con estrapolazione a 5.000 pagine e tempo di aggiornamento di un file modificato; esito rispetto a D16 annotato (rispettato, oppure voce DEBT con decisione dell'owner).
- [x] Smoke `tests/integration/test_rag_ingest.py` verde; stack riportato alla configurazione normale.
- [x] `docker compose config --quiet` ok; nessun nuovo servizio, rete, porta o segreto (`test_networks.py`, `test_secrets.py` invariati e verdi).
- [x] TRD, ADR 012, `operations.md`, `DEBT.md`, `licenses.md`, `README.md`, Stato di `CLAUDE.md` aggiornati.

## Rischi e invarianti toccate

Invarianti:
- **INV-10** (implementata qui): mount già `ro`; si aggiungono test statici, AST e runtime e la regola "solo `rb`" nel codice del RAG.
- **INV-8** (implementata qui per la parte di ingestione): pre-filtro obbligatorio nella firma della ricerca e applicato con `prefilter=True`; endpoint admin con chiave interna e ruolo admin. Il retrieval della chat arriva nella fase 7 e userà la stessa funzione.
- **INV-5**: nuovi eventi di log con soli ID e conteggi; logger di terze parti silenziati; i percorsi dell'archivio sono trattati come contenuto (contengono nomi di clienti).
- **INV-6**: `bge-m3` esce da `latest`; pacchetti Debian, modelli Docling e tokenizer fissati; nessuna nuova immagine esterna.
- **INV-2**: nessuna modifica alle reti; Docling e Hugging Face in modalità offline, modelli solo in build; `eval-rag` su `internal` senza egress.
- **INV-7**: corpus e gold set solo sintetici, generati da codice versionato; artefatti fuori dal repository.
- **INV-9**: non implementata qui, ma la provenienza dei brani ne è il presupposto (nessun brano senza provenienza).
- **INV-11**: invariata; il `ContextProvider` del cloud resta vuoto (D21).
- **INV-1, INV-3, INV-4**: non toccate.

Rischi:
- **R1. Licenze delle dipendenze di Docling.** L'albero di Docling è ampio (PyTorch, OpenCV, eventuali motori OCR con dipendenze LGPL, `certifi` MPL-2.0). Mitigazione: passo 1 bloccante, pacchetti vietati verificati da test, eccezioni solo dall'owner.
- **R2. Ghostscript AGPL (solo con D1-A).** Distribuire l'immagine del core agli studi con Ghostscript incluso obbliga a fornire il sorgente corrispondente (e le modifiche, che non faremmo); la clausola di rete dell'AGPL riguarda versioni modificate. `docs/licenses.md` lo segna come approvato ma con obblighi "da risolvere prima di distribuire". D1-B evita il problema.
- **R3. Dimensione e memoria dell'immagine del core.** PyTorch CPU, Docling e i modelli aggiungono alcuni GB all'immagine e 1–3 GB di memoria al worker. Mitigazione: `mem_limit` (D16), thread limitati, misura al passo 16; alternativa più leggera (solo `pypdfium2` + `python-docx`, senza layout) se la misura fallisce, da decidere con l'owner.
- **R4. Parsing di file non fidati.** PDF e DOCX dell'archivio sono input esterni. Mitigazione: conversione in un processo figlio con timeout e limiti (D11), container `read_only`, senza rete, utente non root, `cap_drop: ALL`.
- **R5. Cancellazioni di massa da archivio non montato** (disco esterno staccato, cartella rinominata, futuro NAS di ADR 008). Mitigazione: guardia di D10 e stato `mass_deletion_paused`.
- **R6. Contesa di memoria e CPU con chat e anonymizer.** Ollama serve chat ed embedding; l'anonymizer usa 12 thread. Mitigazione: priorità bassa, `RAG_NUM_THREADS`, `OLLAMA_MAX_LOADED_MODELS=2`; la finestra oraria è rinviata (D12) e il benchmark misura l'impatto.
- **R7. Bind mount Windows → WSL2.** Scansioni lente su archivi grandi, `mtime` con granularità diversa, nomi con maiuscole/minuscole e Unicode normalizzati diversamente. Mitigazione: test sullo smoke e misura della durata della scansione nel benchmark.
- **R8. OCR italiano su scansioni reali.** Le metriche su scansioni sintetiche sovrastimano la qualità reale. Mitigazione: marcatura `low_text`, voce DEBT, valutazione locale presso lo studio (come F-24).
- **R9. LanceDB con processi lettore e scrittore distinti** (fase 7: l'API legge mentre il worker scrive). Da verificare al passo 1 e da coprire nel piano 009; qui c'è un solo scrittore e nessun lettore in produzione.
- **R10. Stato e indice in chiaro** (D5). Contengono testo e percorsi dei documenti: il backup del volume `rag-index` va protetto come l'archivio stesso.

## Domande aperte / ADR necessarie

### Decisioni dell'owner (D1–D21, con raccomandazione)

- **D1. Motore OCR per i PDF scansionati (escalation di licenza).**
  - A) OCRmyPDF + Tesseract `ita` + Ghostscript (scelta del TRD): Ghostscript (AGPL-3.0) e OCRmyPDF (MPL-2.0), con `pikepdf` (MPL-2.0) e `qpdf`, finirebbero **nell'immagine del core**. Uso come programmi separati e non modificati; obblighi AGPL alla distribuzione delle immagini agli studi (sorgente corrispondente). Produce un PDF intermedio che non ci serve (lo scriverebbe in `/tmp`, mai nell'archivio);
  - **B) [raccomandata]** OCR integrato di Docling con il motore Tesseract a riga di comando (`ita`), pacchetti Debian `tesseract-ocr` e `tesseract-ocr-ita` (Apache-2.0; Leptonica con licenza in stile BSD): niente Ghostscript né OCRmyPDF, la provenienza di pagina resta nella stessa pipeline, OCR solo sulle pagine senza testo. Richiede di aggiornare TRD §2.6 tramite ADR 012;
  - C) RapidOCR con modelli ONNX (Apache-2.0) e `onnxruntime` (MIT): nessun pacchetto Debian, ma qualità sull'italiano da dimostrare e modelli in più da fissare;
  - D) nessun OCR nell'MVP (scansioni marcate `low_text`): viola F-40 (Must).
- **D2. Ampiezza della pipeline Docling.** **Raccomandata:** pipeline PDF standard con il modello di layout (licenza già approvata), struttura delle tabelle (TableFormer) spenta di default e accesa solo se al passo 16 migliora la copertura sul dev senza sforare il budget; DOCX con la pipeline semplice. Alternativa: estrazione leggera senza modelli (`pypdfium2` + `python-docx` + chunker proprio), più veloce ma senza struttura.
- **D3. Modello di processo del worker.** **Raccomandata:** sottoprocesso `python -m llw_core.rag.worker` avviato e sorvegliato dal `lifespan` del core (riavvio con backoff; una sua morte non abbatte l'API; nessuna IPC oltre a `state.db`). Alternative: supervisore all'avvio del container che lancia `uvicorn` e worker (cambia il `CMD`, un processo che muore abbatte il container); thread nel processo di `uvicorn` (Docling e torch contendono GIL e memoria con l'API).
- **D4. Dove vive lo stato dell'ingestione.** **Raccomandata:** `state.db` (SQLite) nel volume `rag-index`, separato da `llw.db`: stesso ciclo di vita e backup dell'indice, un solo scrittore (il worker; l'API scrive solo `reindex_requests`). Alternativa: tabelle in `llw.db` con le colonne dei percorsi cifrate (ADR 003), che obbligherebbe a decifrare per ogni confronto della scansione.
- **D5. Cifratura a riposo di indice e stato.** **Raccomandata:** nessuna cifratura applicativa; testo estratto, brani e percorsi sono in chiaro nel volume `rag-index`, come i documenti originali nell'archivio; NF-14 è rispettato (nulla esce dalla macchina); voce DEBT e nota sul backup. Alternativa: cifrare la colonna `text` dell'indice (rende impossibile l'indice full-text di D18) o cifrare il volume a livello di sistema (fuori dal perimetro di Docker Desktop).
- **D6. Percorsi in `/rag/status`.** **Raccomandata:** il percorso relativo dei documenti falliti o `low_text` compare nella risposta per gli admin (che vedono già tutto l'archivio, ADR 009), mai nei log né nei messaggi d'errore. Alternativa: solo `doc_id` (l'admin non sa quale file correggere).
- **D7. Citazione dei DOCX.** Un DOCX non ha pagine fisse. **Raccomandata:** provenienza "file + titolo di sezione + numero di paragrafo", `page` nullo; F-44 ("file e pagina") va letto come "file e posizione"; domanda per i clienti in DEBT. Alternativa: conversione DOCX → PDF con LibreOffice (MPL-2.0, alcune centinaia di MB in più) per avere pagine stimate.
- **D8. Chunking.** **Raccomandata:** `HybridChunker` di Docling (strutturale, rispetta titoli e voci di elenco), tokenizer di `bge-m3` incluso nell'immagine, massimo 512 token di partenza tarato sul dev tra 300 e 800 (TRD §2.6), titolo di sezione premesso come contesto, nessun overlap ulteriore. Alternativa: chunker proprio per articoli e clausole con overlap fisso.
- **D9. Pin di `bge-m3`.** **Raccomandata:** `EMBED_MODEL=bge-m3:567m` più digest del manifest in `config/ollama/models.lock.json`, verificato da `models-pull` e dal worker (digest diverso → nessun embedding; cambio di modello → reindicizzazione completa). Alternativa: solo il tag (un tag di Ollama può essere ripubblicato).
- **D10. Rilevamento delle modifiche.** **Raccomandata:** confronto di dimensione e `mtime_ns`, SHA-256 solo se cambiano; rinomina riconosciuta dall'hash; finestra di stabilità 30 s; `ARCHIVE_SCAN_INTERVAL_S=60` (compatibile con i 5 minuti di NF-13); guardia: archivio assente o vuoto, o più del 50% dei documenti spariti in un giro → cancellazioni sospese e segnalate. Alternativa: hash di ogni file a ogni giro (lento sui bind mount Windows).
- **D11. Formati e limiti.** **Raccomandata:** solo `.pdf` e `.docx` (F-40); altri formati contati come `skipped`/`unsupported`; limiti 100 MB, 2.000 pagine, 15 minuti per documento; PDF protetti da password → `encrypted`. Domanda per i clienti: `.doc`, `.odt`, `.rtf`, `.eml`/`.msg`, `.p7m` firmati.
- **D12. Pianificazione.** **Raccomandata:** worker sempre attivo con `RAG_NUM_THREADS=4` e priorità bassa; `INGEST_SCHEDULE` rinviato (voce DEBT) finché la misura non mostra un impatto sulla chat. Alternativa: finestra oraria per le reindicizzazioni complete già ora.
- **D13. Dove gira `eval-rag` (escalation: container usa-e-getta).** **Raccomandata:** `docker run --rm` dell'immagine `llw-core:local` sulla rete esistente `llw_internal` (serve `ollama` per gli embedding), corpus montato in sola lettura, volume dedicato `llw_rag-eval`, stesso hardening del compose, nessun segreto, nessun servizio nuovo in `compose.yml`. Alternativa: esecuzione sull'host (richiede Tesseract installato su Windows, ambiente diverso da quello di esercizio).
- **D14. Corpus sintetico.** **Raccomandata:** circa 200 documenti generati da codice deterministico versionato in `eval/rag/`; i file (PDF, DOCX, scansioni) si generano in `.cache/llw-rag-eval/` e si confrontano con `corpus.manifest.json` versionato; gold set versionato; split dev/holdout 70/30 per documento; librerie di generazione solo dev (licenze al passo 1, `Pillow` è MIT-CMU). Alternativa: versionare i file binari (repository più pesante, nessun beneficio).
- **D15. Metriche e gate mentre ADR 007 è aperta.** **Raccomandata:** in questa fase i gate riguardano l'ingestione: pagina o sezione corretta per il 100% dei frammenti attesi nei PDF testuali e DOCX, copertura in un solo brano ≥ 95% sul dev, `low_text` segnalato su tutti i documenti costruiti per esserlo; per le scansioni recupero del frammento con similarità ≥ 0,9 riportato come informativo; recall@5 e MRR con ricerca solo densa riportati come informativi (la ricerca ibrida e il reranking arrivano nella fase 7). Tolleranza provvisoria: nessuna metrica di gate può scendere rispetto alla baseline finché ADR 007 non la fissa. ADR 007 si decide nel piano 009, dopo la prima misura del retrieval completo.
- **D16. Budget di prestazioni (NF-13 è "DA CONFERMARE").** **Raccomandata:** baseline misurata sul PC dell'owner al passo 16; budget provvisorio: 5.000 pagine con mix 70% testo / 30% scansioni estrapolate in ≤ 8 ore; file modificato ricercabile in ≤ 5 minuti; memoria massima del worker ≤ 4 GB (alzato dall'owner il 2026-12-05 da 3 GB); `mem_limit` del core da 1g a 4g. Se il budget non è rispettato non si blocca il merge: voce DEBT e decisione dell'owner (spegnere il layout, ridurre i thread di OCR, finestra oraria).
- **D17. Reindicizzazione.** **Raccomandata:** `POST /rag/reindex` asincrono (202) con ambito `all` o sottocartella; reindicizzazione documento per documento sostituendo i brani di ciascuno in un'unica operazione (l'indice resta utilizzabile). Alternativa: costruire una tabella nuova e scambiarla alla fine (spazio doppio, ma nessuno stato misto).
- **D18. Indice full-text.** **Raccomandata:** crearlo già ora sugli stessi brani (TRD §2.6), con tokenizer o stemming italiano se la versione fissata lo supporta (verificato al passo 1); la ricerca ibrida lo userà nella fase 7. Alternativa: rinviarlo al piano 009.
- **D19. Readiness.** **Raccomandata:** `/health` e `/ready` non dipendono dal worker né dall'archivio (un archivio vuoto o un worker fermo non devono impedire la chat locale); lo stato si legge in `/rag/status`.
- **D20. ADR 008 (archivio su NAS o cartella di rete).** **Raccomandata:** resta aperta; questo piano supporta solo cartelle locali o unità già visibili a Docker Desktop, con la guardia di D10 per i casi di scollegamento; domanda per i clienti già in PRD §10.1.
- **D21. Collegamento alla chat.** **Raccomandata:** nessuno in questa fase: `archivio-locale` resta segnaposto, `EmptyContextProvider` invariato, nessuna route espone la ricerca. Tutto ciò che riguarda la risposta va nel piano 009.

### ADR aperte (007 e 008)

- **ADR 007** (soglie di qualità RAG e tolleranza di regressione): **non si decide qui**. Il TRD la colloca "dopo la prima misura" e le metriche principali (recall@5 con ricerca ibrida e reranking, citazioni valide) dipendono dalla fase 7. Questo piano produce la baseline di ingestione e una recall@5 densa informativa, e usa la tolleranza provvisoria di D15; il piano 009 proporrà ADR 007 con i numeri misurati.
- **ADR 008** (archivio su NAS/cartella di rete da Docker Desktop): **resta aperta** (D20). Serve sapere dove stanno gli archivi dei primi studi pilota (PRD §10.1); da decidere prima del pilota.

### Escalation (WORKFLOW §7)

- Nuovo servizio, rete, porta, segreto: **nessuno**. Nuovo processo (worker) dentro il container `core`, previsto dal TRD §2.6 (D3).
- Container usa-e-getta per `eval-rag` sulla rete `internal` esistente (D13): stesso schema del job `models-pull` e di `busybox` in `Initialize-Volumes`, ma con l'immagine del prodotto.
- Risorse: `mem_limit` del core da 1g a 4g (D16).
- Licenze: nuove dipendenze di produzione (Docling e transitive, PyTorch e torchvision CPU nel core, LanceDB, pylance, pyarrow, pacchetti Debian di Tesseract) e di sviluppo (generazione del corpus); probabili eccezioni da approvare dopo il passo 1 (`certifi` MPL-2.0, `Pillow` MIT-CMU, eventuali altre); con D1-A anche Ghostscript (AGPL-3.0) **nell'immagine distribuita**, con obblighi di distribuzione del sorgente da risolvere prima del pilota.
- Invarianti: il piano **implementa** INV-8 (parte di ingestione) e INV-10 e ne crea i file di test; nessuna modifica al testo delle invarianti.

### Bozza ADR 012 (da `docs/adr/_template.md`)

```markdown
# 012 — Ingestione dell'archivio: OCR, worker, stato e indice

Stato: Proposta
Data: 2026-12-05

## Contesto

La fase 6 realizza l'ingestione del RAG decisa in ADR 006 (modulo del core, LanceDB embedded,
bge-m3 via Ollama). Il TRD §2.6 prevedeva OCRmyPDF + Tesseract per le scansioni: OCRmyPDF
richiede Ghostscript (AGPL-3.0), che finirebbe nell'immagine del core distribuita agli studi.
Restavano da decidere: come gira il worker dentro il container `core`, dove si tiene lo stato
dell'ingestione, se cifrare indice e stato, come citare i DOCX che non hanno pagine, come fissare
il modello di embedding (oggi `latest`, DEBT T-12) e come proteggere l'indice da un archivio
non montato.

## Decisione

1. Conversione con Docling (versione e modelli fissati, inclusi nell'immagine in build con
   SHA-256, modalità offline). OCR con il motore Tesseract CLI integrato in Docling, lingua `ita`,
   solo sulle pagine senza testo; nessun OCRmyPDF né Ghostscript (D1).
2. Worker in un sottoprocesso del core, avviato e sorvegliato dal `lifespan`, unico scrittore di
   indice e stato; una sua morte non cambia `/health` né `/ready` (D3, D19).
3. Stato dell'ingestione in `state.db` (SQLite) nel volume `rag-index`, insieme all'indice (D4).
   Indice e stato non sono cifrati a livello applicativo: stesso livello di protezione
   dell'archivio; non escono mai dalla macchina (NF-14) (D5).
4. Scansione periodica con dimensione e `mtime`, hash SHA-256 solo se cambiano, rinomine
   riconosciute dall'hash; nessuna cancellazione se l'archivio è assente, vuoto o se sparisce
   più della metà dei documenti in un giro (D10).
5. Brani dal chunker strutturale di Docling con il tokenizer di bge-m3; provenienza obbligatoria:
   pagine per i PDF, sezione e paragrafo per i DOCX (D7, D8).
6. `bge-m3` fissato per tag e digest del manifest; digest diverso → nessun embedding; cambio di
   modello o di chunker → reindicizzazione completa (D9).
7. La ricerca sull'indice richiede sempre un filtro di accesso, applicato nella query con
   pre-filtro; nell'MVP consente tutto (ADR 009, INV-8).
8. `/rag/status` e `/rag/reindex` solo admin (ADR 009); i percorsi dei file compaiono solo nella
   risposta admin, mai nei log (D6).

## Alternative considerate

- OCRmyPDF + Ghostscript: obblighi AGPL alla distribuzione e PDF intermedio inutile.
- RapidOCR (ONNX): niente pacchetti di sistema, qualità sull'italiano da dimostrare.
- Worker in un thread di uvicorn: contesa di GIL e memoria con l'API.
- Stato in `llw.db` con percorsi cifrati: decifratura a ogni confronto della scansione.
- Cifratura del testo nell'indice: impedisce l'indice full-text.
- DOCX convertiti in PDF con LibreOffice per avere pagine: dipendenza pesante.

## Conseguenze

- L'immagine del core cresce di alcuni GB (PyTorch CPU, Docling, modelli) e il core richiede più
  memoria (`mem_limit` 4g).
- Il backup del volume `rag-index` contiene testo e percorsi in chiaro: va protetto come
  l'archivio.
- Le citazioni dei DOCX indicano sezione e paragrafo, non la pagina.
- Il TRD §2.6 cambia (OCR, worker, stato): questa ADR lo motiva.

## Invarianti/requisiti toccati

INV-2, INV-5, INV-6, INV-8, INV-10; F-40, F-41, F-42, F-44, F-50, F-51, NF-13, NF-14;
TRD §1.2, §2.1, §2.6, §5; ADR 003, 006, 009.
```

## Log di implementazione

### Decisione dell'owner (2026-12-05)

L'owner approva tutte le opzioni raccomandate D1–D21, le escalation elencate in cima (nuove dipendenze Docling/PyTorch CPU/LanceDB/pyarrow/pylance/Tesseract, eccezioni di licenza `certifi` e `Pillow`, nuovo processo worker nel `core`, `mem_limit` del core a 4g, container usa-e-getta per `eval-rag` sulla rete `internal`) e la bozza di ADR 012, da archiviare come Accettata. Licenze diverse da quelle elencate trovate al passo 1 restano un punto di arresto.

### Passo 0 (2026-12-05)

ADR 012 archiviata come Accettata (`docs/adr/012-ingestione-rag.md`, commit `d3d591e`).

### Passo 1 - verifica di versioni, licenze e artefatti (2026-12-05)

Scratch fuori dal repository; nulla di versionato oltre a `docs/licenses.md` e a questo Log.

- **Docling.** `docling==2.156.0` con l'extra predefinito `standard` tira dentro `rapidocr` e quindi `opencv-python-headless` (ruote Linux con FFmpeg LGPL), `accelerate`, `pandas`, ecc. (120 pacchetti). Si installa invece `docling-slim==2.156.0` con gli extra `format-pdf`, `format-docx`, `models-local`, `feat-chunking`, `convert-core`: 96 pacchetti, con `uv lock` su indice PyTorch CPU (torch 2.15.0+cpu come nell'anonymizer, torchvision 0.29.2+cpu), nessun PyMuPDF, easyocr, python-bidi, opencv, rapidocr, onnxruntime, shapely, lxml. Licenze di tutto l'albero da PyPI JSON: solo MIT/BSD/Apache/ISC/Zlib/PSF, più `certifi` (MPL-2.0, approvata), `tqdm` (già approvata), `regex` (già approvata), `Pillow` MIT-CMU (approvata), `defusedxml` PSFL (famiglia PSF già approvata: da riconfermare), `pywin32` (PSF, solo marker Windows, non finisce nell'immagine Linux). Differenza dal piano: si usa `docling-slim` con extra, non `docling`.
- **Pipeline D2.** Con TableFormer spento serve solo `docling-project/docling-layout-heron` (revisione `8f39ad3c0b4c58e9c2d2c84a38465abf757272d8`, `model.safetensors` + `config.json` + `preprocessor_config.json`, Apache-2.0). OCR predefinito `auto`, da forzare a Tesseract CLI al passo 8.
- **Tokenizer bge-m3 (D8).** `BAAI/bge-m3` revisione `5617a9f61b028005a4858fdac845db406aefb181`, file JSON (`tokenizer.json` 17 MB, `tokenizer_config.json`, `special_tokens_map.json`, `config.json`), MIT. SHA-256 completi nel lock del passo 7.
- **bge-m3 su Ollama (D9).** Tag disponibili: `latest`, `567m`, `567m-fp16`. Manifest di `latest` e di `567m` identico: `sha256:7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab`; layer modello `sha256:daec91ffb5dd` (coincide), licenza MIT. Da verificare al passo 10 che `/api/tags` riporti proprio questo digest.
- **LanceDB.** `lancedb==0.42.1`, `pylance==15.0.0`, `pyarrow==26.0.1` (rispetto a 0.41.0/14.0.2 di `licenses.md`: aggiornato). Provato in scratch: `create_fts_index(..., language="Italian", stem=True, remove_stop_words=True, ascii_folding=True)` funziona (API segnata deprecata a favore di `create_index(config=FTS())`: da usare al passo 12) e `search(vec).where(pred, prefilter=True)` applica il predicato prima del top-k.
- **Tesseract (D1-B), Debian bookworm.** `tesseract-ocr=5.3.0-2`, `tesseract-ocr-ita=1:4.1.0-2` (più `-eng` e `-osd` 1:4.1.0-2, dipendenze), `liblept5` 1.82.0-3+b3; `tesseract --list-langs` mostra `eng ita osd`; `/usr/share/tesseract-ocr` 17 MB. Licenze dei pacchetti diretti: Apache-2.0 (Leptonica in stile BSD).

**Fermo chiuso (2026-12-05).** L'owner ha scelto l'opzione A: le librerie Debian transitive di `tesseract-ocr`/`tesseract-ocr-ita` (LGPL, GPL-2+ per libjbig0, MPL/curl/Hylafax) sono accettate come eccezione, a condizione che `docs/licenses.md` registri i sorgenti Debian corrispondenti (fatto: 57 pacchetti binari, 44 pacchetti sorgente con versione). `defusedxml` (PSFL) è coperto dalla famiglia PSF già approvata (l'owner può obiettare). Altre licenze nuove restano un punto di arresto.

### Passi 2-15 (2026-12-05)

Un commit per passo sul branch `feat/008-rag-ingestione`; `ruff`, `ruff format`, `mypy --strict` e `pytest` di `services/core` verdi a ogni commit.

- **2 - corpus sintetico.** `eval/rag/generate.py` e `llw_eval_rag/{vocab,templates,render,generator}.py`: 204 file in `.cache/llw-rag-eval/corpus` (104 PDF testuali, 52 scansioni di cui 4 a poco testo, 44 DOCX, più un PDF cifrato, uno corrotto, un `.doc` e un `~$` temporaneo), ~109 MB, riproducibile da un seme (`--check` confronta con `corpus.manifest.json`). Il DOCX viene ricompresso per determinismo. Il generatore è lento (~50 s il corpus, ~70 s i test). Il codice esplorativo ha preceduto alcuni test (ordine non rigoroso rosso-prima su questo passo).
- **3 - gold set, metriche, cornice di `eval-rag`.** 64 domande (44 dev, 20 holdout; 8 e 4 senza risposta), `metrics.py`, `report.py` (il report ammette solo numeri), `run_eval.py` con codici 0/1/2/3 (2 se la misura non c'è: mai 0 senza misura), `thresholds.json` (gate D15: `chunk_coverage` 0,95, `low_text_flagged` 1,0, `page_accuracy` 1,0; informative: MRR, `ocr_snippet_recall`, `recall_at_5`), `LABELING.md`. `.gitattributes` fissa LF per `eval/rag/*.json`.
- **4 - impostazioni e stato.** `RagSettings` (digest dal lock, tag esplicito non `latest`), `state.py` (SQLite WAL, scrittore unico, transizioni, `MAX_ATTEMPTS=3`). Aggiunti rispetto al piano `ocr_enabled` e `docling_artifacts_path`; `DocRecord` non mostra i percorsi nel `repr`.
- **5 - scanner.** Dimensione+mtime, SHA-256 solo se cambia, rinominati per hash, finestra di stabilità, guardia contro le cancellazioni di massa (> 50 % dei documenti, **con un minimo di 5 documenti tracciati**: deviazione dal piano, serve a non bloccare archivi piccoli). I nomi su disco NFD si aprono tramite una mappa percorso normalizzato → percorso reale. A finestra 0 il controllo di stabilità è disattivato (un mtime di pochi ms nel futuro rispetto al clock faceva fallire a caso un test).
- **6 - INV-10.** `tests/security/test_archive_readonly.py`: compose statico, AST del codice RAG (solo `open` in lettura, nessuna chiamata che muta fuori dai moduli scrittori `state`, `index`, `fsguard`) e prova runtime (mount `ro`, scrittura impossibile).
- **7 - dipendenze e immagine.** `uv.lock` con `docling-slim` e indice PyTorch CPU; `docling.lock.json` (layout-heron e tokenizer bge-m3, revisioni e SHA-256) e `scripts/fetch_docling_models.py`; `Dockerfile` a 3 stadi, Tesseract con versioni esatte, modelli root-owned in `/app/models`, utente 10001; `test_core_image.py` (Tesseract con `ita`, import offline, non-root, OCR reale su una scansione sintetica: passato nell'immagine, sola lettura, senza rete); `test_dependency_pins.py` esteso. `mypy`: `ignore_missing_imports` solo per modulo (`pypdfium2`, `pyarrow`).
- **8 - conversione.** `convert.py`/`convert_child.py`: processo figlio persistente con timeout (R4), OCR con Tesseract CLI (`TesseractCliOcrOptions(lang=["ita"])`), solo il layout model, `low_text`, limiti di dimensione/pagine/cifrati/corrotti con `DocError`; `fsguard.py` e `quiet_logs.py` aggiunti. DOCX: sezione + numero di paragrafo progressivo (D7), `page=None`. 12 test.
- **9 - chunking.** `HybridChunker` col tokenizer bge-m3, id del brano = SHA-256 di `file_sha256:chunker_version:ordinal`; `Chunk` ha in più `paragraph_end` (deviazione). Il test di provenienza campiona 8 documenti: la verifica sull'intero corpus è in `eval-rag`. 9 test.
- **10 - pin di bge-m3.** `config/ollama/models.lock.json` (tag `bge-m3:567m`, digest del manifest), `models-pull` verifica il digest tramite `/api/tags` e fallisce con «Il modello scaricato non corrisponde alla versione fissata»; `test_model_pins.py`. Eseguito una volta con successo. `EMBED_MODEL` non è più passato al core: se nel `.env` dell'owner c'è `EMBED_MODEL=bge-m3` va portato a `bge-m3:567m` o tolto.
- **11 - embedding.** `embed.py`: controllo di modello e digest (`embed_model_missing`, `embed_model_mismatch`), batch, 3 tentativi con backoff, `OllamaUnavailableError`; 11 test.
- **12 - indice LanceDB e pre-filtro.** `index.py` e `access.py`: tabella `chunks` (tutte le colonne di D18), sostituzione atomica per documento con `merge_insert` (una sola versione della tabella), meta dell'indice con ricostruzione obbligatoria se cambiano modello, digest, dimensione o chunker, FTS italiano (`create_index(config=FTS(...))`), `search_dense` con filtro **obbligatorio** e `prefilter=True` (prova con `k=5`: un filtro che ammette solo il documento lontano lo restituisce comunque), nessun filtraggio in Python. `tests/security/test_rag_permissions.py` (parte indice).
- **13 - worker e supervisore.** `worker.py` (ciclo: recupero dei `processing`, scansione, rinomine, cancellazioni, ricostruzione, richieste di reindex, coda; battito per documento; `nice` e thread limitati; guasto di Ollama non consuma tentativi), `WorkerLock` (transazione esclusiva SQLite), `supervisor.py` nel `lifespan` con backoff esponenziale; `/health` e `/ready` non dipendono dal worker (D19). Il worker si disattiva solo col parametro `start_rag_worker=False` di `create_app`, non con una variabile d'ambiente. `rag_scan`, `rag_doc`, `rag_worker` con soli ID, conteggi, durate ed esiti.
- **14 - API.** `api/rag.py`: `GET /rag/status` (elenchi paginati, `rel_path` solo qui, D6) e `POST /rag/reindex` (202; 422 senza eco per percorsi assoluti, con `..`, `\`, controlli o unità; 409 `rag_reindex_pending`; 503 `rag_unavailable`), solo chiave interna + ruolo admin; `test_routes_protected.py` invariato e verde; `test_rag_permissions.py` esteso (401, 403, chiave errata con ruolo admin).
- **15 - `run.ps1 reindex` e INV-5.** `Invoke-Reindex` (`-Path` opzionale, utente tecnico `reindex-cli`, stampa solo conteggi e stato); `test_logs_no_pii_rag.py` con Docling reale (PDF e DOCX, un file che fallisce) e variante con OCR nell'immagine. Scoperto e corretto: il processo figlio di conversione non trovava `llw_core` se il cwd non era `services/core` (ora `PYTHONPATH` derivato dalla posizione del pacchetto).

### Passo 16 - parziale e Fermo (2026-12-05)

Fatto e committato (`e911583`): `llw_core/rag/eval_cli.py` (indicizza il corpus montato in sola lettura in un volume di prova, scrive solo report numerici; le sue scritture passano da `fsguard`), `Invoke-EvalRag` (container usa-e-getta sulla rete `internal`, `--read-only`, `--cap-drop ALL`, senza segreti, `llw_rag-eval` ricreato a ogni esecuzione), `benchmarks/rag_ingest.py`, `models.lock.json` montato nel core (`compose.yml`), metriche informative aggiuntive (`doc_recall_at_10`, `fts_recall_at_5`, `fts_mrr`). Non scritto: `eval/rag/baseline.json` (la misura completa di dev+holdout è stata interrotta su richiesta dell'owner).

**Macchina.** 16 CPU logiche, Docker Desktop (WSL2); `RAG_NUM_THREADS=4`, `torch` a 4 thread, `OMP_*` impostati dal worker; Ollama su CPU.

**Misura 1 (solo dev, corpus completo, immagine `llw-core:rag-dev`).** 204 file in 1375 s (22,9 min); picco di memoria del container 3,71 GiB (cgroup, include la cache dei file; limite 4g); embedding 2,71 brani/s; «file modificato → indicizzato» 6,2 s. Metriche dev: `chunk_coverage` 0,9615, `page_accuracy` 0,9615, `ocr_snippet_recall` 1,0, `low_text_flagged` 1,0; recupero denso `recall@5` 0,0 e `mrr` 0,0 (il corpus sintetico è fatto di atti quasi identici e le domande chiedono importi e numeri: il vettore trova il documento giusto nei primi 10 in 28 casi su 36, mai il brano giusto), FTS italiano `recall@5` 0,44 e `mrr` 0,23. Informative, nessun gate.

**Misura 2 (dev+holdout, interrotta).** Dopo ~79 min: 66 indicizzati (169 pagine, 19 con OCR), 2 `failed` (`encrypted` e `corrupted`: i due attesi), 1 `skipped` (`unsupported`, il `.doc`), 133 in coda. Il ritmo medio sembra 30 s/pagina, ma l'analisi di `updated_at` mostra **un solo vuoto di 4347 s** (nessun tentativo consumato, quindi non è un timeout di conversione né di embedding: compatibile con sospensione del PC o della VM di Docker); fuori da quel vuoto 65 documenti in ~370 s, cioè ~2,2 s/pagina.

**Profilo breve (10 documenti, container come sopra, 4 thread).** Per documento (secondi): PDF testuale (3-4 pagine) conversione 1,7-2,6 (primo 5,4: caricamento modelli; di cui layout ~2,4), chunking ~0, embedding 2,4-3,0 (7-8 brani), scrittura LanceDB 0,01-0,02; scansione (3-4 pagine) conversione 9,6-11,2 (di cui OCR Tesseract ~8,5 e layout ~1,9), embedding 2,3-2,8; DOCX conversione 0-0,2, embedding 2,5-3,0. Stima: testo ~1,4 s/pagina, scansione ~3,9 s/pagina; 5.000 pagine (70 % testo, 30 % scansioni) ≈ 3,0 ore (budget D16: ≤ 8 ore).

**Fermo chiuso (2026-12-05).** Decisioni dell'owner: (1) il gate `page_accuracy` resta a 1,0 senza cambiare definizione né toccare Docling in questo piano; `eval-rag` resta rosso (exit 1) finché il layout non è stabile; misurato 0,9615 (dev-013 spezzato in due blocchi Docling nel container, dipende dalla piattaforma): limite noto, DEBT T-33, criterio di accettazione segnato non rispettato e accettato. (2) Budget di memoria del worker alzato da 3 GB a 4 GB (= `mem_limit` del core già approvato); nessun meccanismo di riavvio del processo figlio. (3) Ottimizzazioni (Ollama `num_thread`/lotti, percorso rapido `pypdfium2`, OCR solo sulle pagine senza testo) e watchdog sul battito per il vuoto di 4347 s: fuori da questo piano, DEBT T-34 e T-35 con i numeri misurati. (4) `.env` non letto: la nota su `EMBED_MODEL` resta in DEBT T-12 e in `docs/operations.md`.

Elenco originale delle domande (superato dalle decisioni sopra):
Non ho stabilito il baseline né chiuso il passo 16. Domande e opzioni:
1. *Gate `page_accuracy` 1,0 (D15).* In container 1 snippet su 26 non sta in un solo brano perché il layout model di Docling spezza il paragrafo (`dev-013`; sull'host lo stesso file si converte intero: dipende dalla piattaforma). Il gate non è rispettato (0,9615) e `eval-rag` esce con 1. Opzioni: (a) tenere il gate e accettare che fallisca finché il layout non è stabile; (b) misurare `page_accuracy` solo sugli snippet trovati (la copertura resta gate al 95 %): cambio di definizione, serve l'owner; (c) provare `create_orphan_clusters=False` (sull'host non peggiora; da misurare in container).
2. *Memoria del worker (D16: ≤ 3 GB).* Picco 3,71 GiB nel container (cache inclusa). Opzioni: riavviare il processo di conversione ogni N documenti, meno thread, oppure alzare il budget a 4 GB (cambio di budget: owner).
3. *Velocità.* Con il budget D16 rispettato (3,0 h contro 8 h) non servono ottimizzazioni; se l'owner le vuole: l'embedding è ~55 % del tempo sui PDF testuali (2,7 brani/s: provare `num_thread` di Ollama o lotti più grandi, guadagno stimato 20-30 %), il layout ~0,6 s/pagina sui PDF testuali (percorso rapido con `pypdfium2` senza layout: -40 % ma perdita di struttura, cambio di piano), OCR solo sulle pagine senza testo (utile solo per PDF misti).
4. *Vuoto di 4347 s.* Causa non dimostrata (probabile sospensione dell'host). Se si vuole una difesa, un watchdog sul battito del worker; non lo aggiungo senza indicazione.
5. Resta da fare dopo la decisione: baseline dev e holdout, passo 17 (smoke con ricostruzione di `core`), passo 18 (operations.md, gate finali, Stato IN REVIEW).

**Prova minima end to end (decisione dell'owner, 2026-12-05).** Sottoinsieme del corpus dev in un archivio temporaneo dentro il container (3 PDF testuali di 3-4 pagine, 1 scansione di 3 pagine, 1 DOCX, più il PDF cifrato e quello corrotto), worker reale con Docling, Tesseract, bge-m3 via Ollama e LanceDB. **Funziona end to end.** Totale 35,6 s; conteggi `indexed 5, failed 2, queued 0`. I due `failed` sono `encrypted` (1,3 s) e `corrupted` (0,0 s), codici e nient'altro. Metriche sui soli documenti scelti: `chunk_coverage` 1,0, `page_accuracy` 1,0, `ocr_snippet_recall` 1,0 (4 domande sul testo, 1 sulla scansione). Provenienza: PDF con pagina (1-1), DOCX con sezione e paragrafo (`page` nullo). Ricerca densa 3 risultati (embedding della domanda 0,07 s, ricerca 5 ms); con un filtro d'accesso restrittivo (`file_type = 'docx'`) risultano solo brani DOCX (pre-filtro nella query); FTS italiano 3 risultati.

Tempi per documento (s, worker completo): testo 3-4 pagine 4,4-10,0 (il primo include il caricamento dei modelli); scansione 3 pagine 11,5; DOCX 3,2. Per fase (profilo precedente): conversione testo 1,7-2,6 (layout ~2,4), OCR scansione ~8,5 (+ layout ~1,9), chunking ~0, embedding 2,3-3,0 per documento (2,7 brani/s), scrittura LanceDB 0,01-0,02.

Miglioramenti di prestazioni, in ordine di guadagno atteso: (1) embedding ~55 % del tempo sui PDF testuali: `num_thread` di Ollama / lotti più grandi, -20-30 % totale, nessuna decisione necessaria (solo parametri); (2) OCR ~65 % del tempo delle scansioni: più thread a Tesseract o pagine in parallelo (RAM +), -30-40 % sulle scansioni, nessuna decisione ma più memoria; (3) layout senza modello per PDF con testo nativo (percorso `pypdfium2`), -40 % sui PDF testuali ma si perde la struttura (titoli, ordine di lettura): cambio di piano, serve l'owner; (4) OCR solo sulle pagine senza testo: utile solo per PDF misti, nessun guadagno sul corpus; (5) più `RAG_NUM_THREADS` (oggi 4 su 16 CPU): guadagno quasi lineare ma la chat rallenta durante l'indicizzazione: decisione dell'owner sul compromesso. Il budget D16 (≤ 8 h per 5.000 pagine) è già rispettato (~3 h stimate).

### Passo 17 - smoke di integrazione (2026-12-06)

`tests/integration/test_rag_ingest.py` (2 test `@pytest.mark.docker`): **2 passati** in 155 s, contro l'immagine `llw-core:local` già aggiornata al codice attuale (costruita dopo l'ultimo commit su `services/core`: nessuna ricostruzione necessaria, lo stack dell'owner non è stato toccato).

**Deviazione dal piano (voluta, per non inquinare l'indice reale dell'owner).** Il piano prevede di puntare `ARCHIVE_PATH` dello stack a una copia del corpus. Si è invece usato un container `llw-core` isolato (stessa immagine, rete `llw_internal` per raggiungere `ollama`, `--read-only`, `--cap-drop ALL`, utente 10001, `/archive` montato `ro` da `.cache/llw-rag-eval/archive-smoke/`, volume di prova creato e rimosso a fine test) con il worker reale; lo stack reale mantiene archivio e volume `rag-index` normali e non viene fermato né ricreato. `/rag/status` è sondato sullo stack reale tramite `_webui_probe` (solo metadati: 200 admin, 403 utente, 401 senza chiave). Il test legge dal container solo ID, conteggi, stati e codici di errore (INV-5).

Verificato: 5 documenti indicizzati e 2 `failed` (`encrypted`, `corrupted`), brani unici e in numero pari a quello dichiarato; `/archive` in `ro` e SHA-256/mtime dei file invariati (INV-10); aggiunta, modifica, rinomina (senza nuovo `rag_doc` per quel `doc_id`) e cancellazione riflesse nello stato; reindex di una cartella tramite la stessa riga scritta dall'API (la verifica via `run.ps1 reindex` sullo stack reale è stata esclusa per non toccare l'indice dell'owner; la route è coperta dai test del passo 14/15); riavvio a metà indicizzazione senza brani duplicati; nei log del worker nessun nome di file o cartella del corpus (INV-5). Lo stack è rimasto in configurazione normale (5 servizi sani). Formattazione del test con la configurazione di `services/core` (ruff).

### Passo 18 - documentazione, gate finali, Stato (2026-12-06)

Documentazione: `docs/operations.md` (sezione «Archivio e indicizzazione»: configurazione, primo avvio e tempi misurati, lettura di `/rag/status`, `reindex`, cosa fare con `failed`, `skipped`, `low_text`, `mass_deletion_paused`, `embed_model_*`, `eval-rag` rosso e perché, memoria); `CLAUDE.md` (Stato e nota su `eval-rag`). ADR 012, TRD (§1.2, §2.1, §2.6, §5, §7, §9), README, `docs/licenses.md` e le voci DEBT (T-12 chiusa; T-28, T-29, T-30, T-31, T-32, F-25, F-26, F-27; T-33, T-34, T-35 dal passo 16) erano già allineati nei passi precedenti. Nessuna voce sugli obblighi AGPL: l'opzione D1-A (Docling con OCR AGPL) non è stata scelta, l'OCR è Tesseract.

Correzione di un test (nessun indebolimento): `tests/security/test_logs_no_pii_rag.py::test_ocr_content_never_reaches_the_logs_in_the_image` importava `llw_eval_rag` senza averlo nel percorso (il ramo con Docker non era mai stato eseguito); ora aggiunge `eval/rag` a `sys.path` prima dell'import. Il test passa e verifica lo stesso contenuto di prima.

Gate (stack attivo, 5 servizi sani):
- `.\run.ps1 test`: ruff, format e `mypy --strict` puliti; core 402 passati, 2 saltati (marcatori Docker/runtime), anonymizer 325 passati.
- `check_secrets.py`: 0. `check_image_pins.py`: 0.
- `.\run.ps1 test-security`: statici e unit 227 passati, 26 saltati, 1 fallito (il test dell'OCR sopra, ora corretto: 3 passati nel file); runtime 22 passati, 1 fallito; `test_egress.ps1`: Esito conforme (core, anonymizer, ollama bloccati; litellm e webui raggiungono internet come da ADR 004; webui non raggiunge litellm; porta 127.0.0.1:3000).
- **Aperto, non risolto:** `test_logs_no_pii.py::test_runtime_logs_contain_no_marker` fallisce con «sonda non eseguita». Causa diagnosticata, non è il codice del piano: `docker logs --since ...` restituisce 0 righe per i container `anonymizer` e `webui` (con `--tail` e `--since` di una data lontana i log ci sono), perché il file di log json-file di quei container si legge solo fino alle 18:23 del 2026-12-05 (988 righe) — probabile corruzione del file dopo la chiusura brusca di Docker Desktop. Il test usa `--since` e non vede l'`analyze_done` che il servizio ha invece scritto (la sonda funziona: risposta 200, `analyze_done` presente con `--tail`). Rimedio atteso: ricreare i container `anonymizer` (e `webui`) senza toccare i volumi, per esempio `docker compose -f compose.yml up -d --no-deps --force-recreate --wait anonymizer`; il classifier dell'ambiente ha negato il comando all'implementer, quindi non è stato eseguito. Dopo il rimedio rieseguire `.\run.ps1 test-security`.
- `eval-rag`: non rieseguito (25 minuti; per decisione dell'owner resta rosso con `page_accuracy` 0,9615, DEBT T-33; baseline dev in `eval/rag/baseline.json`; gate, metriche e test non toccati).
- `git diff --stat main -- services/anonymizer`: vuoto.


### Correzioni dopo la review, round 1 (2026-12-06)

Test prima (rosso verificato ripristinando il codice di produzione), poi correzione; un commit per gruppo logico (`94a1128`, `e90badd`, `a2f75d0`, `296b5e7`, `ba39653`, più i documenti). Il test di battito di `ConverterProcess` è stato scritto dopo il codice (rosso non verificato).

- **Cambio di `CHUNKER_VERSION` (`hybrid-1` a `hybrid-2`).** Provoca la ricostruzione completa dell'indice all'avvio del core (comportamento previsto: meta dell'indice diverso, `reset` e riaccodamento di tutti i documenti). Il core dell'owner è stato ricostruito e riavviato (solo `core`, `--no-deps`, nessun volume toccato): l'indice reale si ricostruisce in background da solo. Di conseguenza anche i brani già indicizzati cambiano id.
- **`.\run.ps1 test-security`.** Un primo giro ha avuto un timeout di `docker exec` sull'anonymizer in `test_runtime_proc_environ_clean_outside_litellm` (120 s, mentre il core ricostruiva l'indice); il test da solo passa (9 su 9 nel file) e un secondo giro completo è verde: ambientale.

Gate (stack attivo, core ricostruito con il codice corretto):
- `.\run.ps1 test`: ruff, ruff format e `mypy --strict` puliti; core 411 passati, 2 saltati; anonymizer 325 passati.
- `.\run.ps1 test-security`: statici e unit 282 passati, 28 saltati; runtime 23 passati; `test_egress.ps1` Esito conforme.
- `check_secrets.py`: 0. `check_image_pins.py`: 0.
- Smoke `tests/integration/test_rag_ingest.py` (`LLW_RUNTIME_TESTS=1`): 2 passati in 157 s, con la nuova prova sul reindex di cartella.
- `eval-rag`: non toccato (resta rosso per decisione dell'owner, DEBT T-33).

### Correzioni dopo la review, round 3 limitato (2026-12-06, registrate il 2026-12-09)

Round 3 limitato ai finding del round 2, autorizzato dall'owner. Test prima, poi correzione; un commit per gruppo (`c855756`, `d301237`, `b6b9af6`).

- **Battito che solleva un'eccezione** (`convert.py`). Il battito ora è best effort: un'eccezione si registra con solo `error_type` e la conversione continua. Inoltre qualsiasi eccezione durante l'attesa della risposta chiude il processo figlio, così una risposta non resta mai in sospeso per il documento successivo. Test per entrambi i casi.
- **Finestra di crash nella ricostruzione completa** (`worker.py`). I documenti si riaccodano prima di `reset()`: un crash in mezzo lascia il meta dell'indice diverso e la ricostruzione riparte al riavvio, invece di lasciare documenti `indexed` senza righe. Test.
- **Test.** Controllo AST di `fsguard` più stretto in `tests/security/test_archive_readonly.py`; asserzione esplicita su `TIMEOUT` in `services/core/tests/test_rag_convert.py`.

Gate (2026-12-09, Docker spento all'inizio): `.\run.ps1 test` pulito (core 415 passati e 2 saltati, anonymizer 325 passati); `.\run.ps1 test-security` statici e unit 288 passati e 29 saltati. Con lo stack attivo (core già ricostruito con il codice del round 3): runtime 23 passati, `test_egress.ps1` Esito conforme dopo aver rimosso un container dello smoke rimasto da una esecuzione interrotta (falso positivo, DEBT T-37).

## Esito review

### Round 1 - CHANGES REQUESTED (2026-12-06)

Dopo che l'owner ha ricreato i container `anonymizer` e `webui` (2026-12-06), `.\run.ps1 test-security` è risultato verde (statici 228 passati e 26 saltati, runtime 23 passati, egress conforme): il fallimento di `test_runtime_logs_contain_no_marker` del passo 18 era ambientale (log json-file corrotto), non del codice del piano.

Finding e azioni:

1. **HIGH - livelock se un file in coda scompare** (`worker.py`). Corretto: `claim_next(exclude=...)` e un insieme di documenti `file_missing` per il resto del ciclo; il giro successivo li segna `deleted`. Test: file cancellato tra scansione e conversione, il ciclo termina.
2. **HIGH - id dei brani senza `doc_id`** (copie identiche in cartelle diverse si sovrascrivevano nell'indice). Corretto: `chunk_id(doc_id, sha, versione, ordinale)` e `CHUNKER_VERSION` a `hybrid-2` (ricostruzione completa dell'indice, documentata nel Log). Test: id diversi per documenti diversi e, a livello indice, due copie con le loro righe.
3. **MEDIUM - blocco permanente con `rebuild_required`** (rinomine, cancellazioni e purge sollevavano `IndexMetaMismatchError`). Corretto: la ricostruzione ora precede rinomine e cancellazioni. Test con `rebuild_required` e un documento cancellato con brani.
4. **MEDIUM - `OSError` nell'hash di un file fa fallire tutto lo scan.** Corretto: il file è trattato come `pending` e riprovato al giro successivo (nuovo e modificato); nel log nessun dettaglio. Test per entrambi i casi.
5. **LOW - battito ogni 30 s non implementato.** Corretto: `ConverterProcess` batte durante l'attesa della conversione (`heartbeat_every_s`, 30 s dal worker); il timeout resta quello di prima. Due test. Il watchdog resta DEBT T-35.
6. **LOW - INV-10, funzioni vietate.** Corretto: aggiunti a `FORBIDDEN_OS` `utime`, `truncate`, `symlink`, `link`, `chown`, `removedirs`, `renames` (e altri) e ai metodi `chown`, `link_to`, `renames`.
7. **LOW - scritture di `fsguard` accettano qualsiasi base.** Corretto con test AST: `write_text_under`, `copy_under`, `append_under`, `remove_tree_under` si chiamano solo da `eval_cli.py` (e `fsguard.py`) in tutto `llw_core`.
8. **LOW - INV-8, `search_text`.** Corretto: il controllo AST (nessun post-filtro, `prefilter=True`) copre `search_dense` e `search_text`; test comportamentale del pre-filtro sull'FTS (con `k=1` un post-filtro darebbe un risultato vuoto).
9. **LOW - smoke, reindex di cartella.** Corretto: conteggio degli eventi `rag_doc` per `doc_id` prima e dopo (+1 esatto per i documenti della cartella, +0 per gli altri). Smoke rieseguito: 2 passati.
10. **LOW - `test_logs_no_pii_rag.py`.** Corretto: `if marker in ...: pytest.fail("messaggio fisso")`; tolti l'import di `build_corpus` e l'inserimento in `sys.path` (e `import sys`, ora inutile).
11. **LOW - README, frase su `reindex`.** Corretto: lo stato si legge con `GET /rag/status`; `reindex` accoda una reindicizzazione completa.
12. **INFO - nessuna uscita da `mass_deletion_paused`.** Non esiste una procedura: registrata come DEBT T-36 con la domanda per l'owner e richiamata in `docs/operations.md`.
13. **INFO - `mark_reindex_done` codice morto.** Rimosso (con la riga nel test); `take_reindex_requests` documenta che `done_at` è impostato alla presa in carico.
14. **INFO - `OSError` da `Popen` uccide il thread del supervisore.** Corretto: `try`, log con solo `error_type`, backoff esponenziale come per la morte del worker. Test.

### Round 2 - CHANGES REQUESTED (2026-12-06)

1. **HIGH - battito che solleva un'eccezione** lasciava il processo figlio di conversione con una risposta in sospeso: il documento successivo poteva ricevere il contenuto di quello precedente. Corretto nel round 3 (`c855756`).
2. **MEDIUM - finestra di crash in `_rebuild_all`**: `reset()` prima del riaccodamento lasciava, dopo un crash, documenti `indexed` senza righe nell'indice. Corretto nel round 3 (`d301237`).
3. **LOW - due test troppo larghi** (controllo AST di `fsguard`, asserzione su `TIMEOUT`). Corretti nel round 3 (`b6b9af6`).

L'owner ha scelto un round 3 limitato a questi finding.

### Round 3 - APPROVED (2026-12-09)

Review limitata ai tre finding del round 2 (diff `1a25dc1..HEAD`), con il modello Opus.

1. **HIGH, battito che solleva un'eccezione: risolto** (`c855756`). Il battito è best effort e registra solo `error_type` (INV-5 rispettata). Qualsiasi eccezione durante l'attesa della risposta, anche `KeyboardInterrupt`, chiude il processo figlio. `close()` è idempotente e la conversione successiva avvia un figlio nuovo con una coda nuova, quindi una risposta tardiva non può raggiungere il documento successivo. I due test nuovi falliscono sul codice precedente e passano su quello corretto.
2. **MEDIUM, finestra di crash in `_rebuild_all`: risolto** (`d301237`). Lo stato SQLite è in autocommit e il meta dell'indice si scrive solo alla fine di `reset()`. Un crash durante i riaccodamenti o dentro `reset()` lascia il meta diverso, `_check_meta` rimette `rebuild_required` all'avvio e la ricostruzione riparte. Nessun documento resta `indexed` senza righe. Il test parametrico `[requeue]` fallisce sul codice precedente; la variante `[reset]` fa da guardia di non regressione.
3. **LOW, test troppo larghi: risolto** (`b6b9af6`). Il controllo AST di `fsguard` copre alias, import, attributi e stringhe passate a `getattr`, con casi positivi e negativi. `test_rag_convert.py` verifica esplicitamente `DocError.TIMEOUT`.
4. **LOW, documentazione:** nella sezione "Correzioni dopo la review, round 3 limitato" `.\run.ps1` conteneva un carattere CR, e l'asserzione su `TIMEOUT` era attribuita al file sbagliato. Corretti alla registrazione di questo esito.

Test eseguiti dal reviewer: `test_rag_convert.py` e `test_rag_worker.py` 37 passati; `tests/security/test_archive_readonly.py` 93 passati e 6 saltati (motivi legittimi). Nessuna invariante toccata, perimetro rispettato.

Chiusura (2026-12-09): `check_secrets.py` 0, `check_image_pins.py` 0, `docker compose config --quiet` ok, nessuna modifica a `services/anonymizer` rispetto a `main`. Criteri di accettazione spuntati tranne `eval-rag` (non rispettato, accettato dall'owner, DEBT T-33).

(i round successivi sono compilati dal reviewer)
