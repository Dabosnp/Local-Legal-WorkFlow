# 009 — RAG, retrieval e citazioni verificate: ricerca ibrida con pre-filtro, soglia di pertinenza, `archivio-locale` reale, archivio in modalità cloud, metriche di retrieval e ADR 007, conferma delle cancellazioni (fase 7)

Stato: CHIUSO (prova nel browser dell'owner il 2026-12-10; problemi rinviati al piano 010)
Requisiti: F-43, F-44, F-45, F-46, F-47 (filtri cliente/fascicolo), F-49, F-50 (conferma delle cancellazioni, DEBT T-36), NF-02, NF-09, NF-11, NF-12, NF-14 (PRD) · Sezioni TRD: 1.2, 2.1, 2.5, 2.6 (Retrieval, Citazioni verificate, Modalità cloud), 3.3, 4.1b, 4.2, 5, 7, 8, 9
Criticità: **critica** (permessi del RAG INV-8, citazioni INV-9, brani verso il cloud INV-11 e fail-closed INV-1, mapping INV-4, log INV-5, nuova colonna cifrata in `llw.db` (ADR 003), migrazioni di `llw.db` e `state.db`, endpoint admin che cancella brani dall'indice, modifica di un test di sicurezza (`test_egress.ps1`, DEBT T-37))
Branch: `feat/009-rag-retrieval`, da `main` a `9fce867`
ADR di riferimento: 003, 005, 006, 009, 011, 012; **nuova ADR 013 in bozza (sotto), da accettare prima del passo 1**; **ADR 007 in bozza (sotto): struttura da approvare al passo 0, numeri da accettare al passo 16**; ADR 008 resta aperta

> **Fermo iniziale.** Il piano cambia il TRD (§2.6 punto 4 sul reranking, §2.1 con un nuovo modello virtuale e un nuovo endpoint admin, §4.1b), aggiunge una colonna cifrata a `llw.db` e implementa tre invarianti (INV-8 nel percorso della chat, INV-9, INV-11 con brani reali). Secondo WORKFLOW §1 e §7 il lavoro si ferma al passo 0 finché l'owner non ha deciso D1–D24 e accettato la bozza di ADR 013 e la struttura di ADR 007. Altri due punti di arresto: il passo 1, se la verifica di LanceDB contraddice le ipotesi, e il passo 16, perché i gate di ADR 007 si fissano sui numeri misurati.

## Decisioni dell'owner richieste (riepilogo per l'approvazione in un solo passaggio)

Il dettaglio di ogni decisione, con le alternative, è in "Domande aperte / ADR necessarie". Le righe marcate **[OWNER]** richiedono una scelta esplicita: nuovo modello o servizio, cambio visibile agli utenti, schema dei dati cifrati, metro di misura. Le altre si approvano confermando la colonna "Raccomandata".

| # | Tema | Raccomandata |
|---|---|---|
| D1 | Ricerca ibrida | RRF nostro (k=60) sulle due ricerche già pre-filtrate (`search_dense`, `search_text`), 30 candidati ciascuna |
| D2 | Reranker **[OWNER]** | **nessun modello nuovo in questo piano**: interfaccia `Reranker` con implementazione nulla, `RERANK_ENABLED` rifiutato se vero; `bge-reranker-v2-m3` in un piano successivo solo se la misura lo giustifica |
| D3 | Soglia di pertinenza | regola su similarità coseno densa più presenza di risultati full-text, tarata sul solo dev; sotto soglia risposta "non trovato" senza chiamare il modello |
| D4 | `TOP_K` e budget del contesto | `TOP_K=6`, massimo 12.000 caratteri di brani nel prompt, tarabili sul dev |
| D5 | Domanda e storico | retrieval sull'ultimo messaggio dell'utente; al modello prompt fisso + brani + ultimo messaggio, niente storico |
| D6 | Filtri cliente/fascicolo (F-47) | sintassi `[cliente=…] [fascicolo=…]` (ADR 005), confronto senza maiuscole/minuscole per sottostringa, nella stessa query pre-filtrata |
| D7 | Formato delle citazioni | marcatori `[1]`, `[2]` nel testo più sezione "Fonti" con percorso e pagina (PDF) o sezione e paragrafo (DOCX); citazioni non valide rimosse e segnalate |
| D8 | Profondità della verifica | verifica meccanica identificativo ↔ brano fornito (gate); sovrapposizione lessicale solo informativa |
| D9 | `GET /rag/source/{chunk_id}` | rinviato: nessun client lo può chiamare nell'MVP |
| D10 | Archivio in modalità cloud **[OWNER]** | nuovo modello virtuale `archivio-cloud-anonimizzato`; `studio-cloud-anonimizzato` resta senza archivio |
| D11 | Fonti della bozza cloud **[OWNER]** | nuova colonna cifrata `drafts.sources_enc` (ADR 003), migrazione di `llw.db` da v1 a v2 senza perdita di dati |
| D12 | Fonti nell'anteprima cloud | legenda locale "S1 → file, pagina" sempre mostrata, fuori dal payload e dall'impronta |
| D13 | Guasto del retrieval | errore esplicito, mai risposta a memoria né ripiego solo full-text; in cloud nessuna bozza |
| D14 | Lettura dell'indice dall'API | lettore in sola lettura nel processo dell'API (`ChunkReader`), versione più recente a ogni domanda, rifiuto se il meta dell'indice non coincide |
| D15 | Conferma delle cancellazioni (T-36) **[OWNER, dettagli]** | `POST /rag/confirm-deletions` con `expected_count` uguale al numero mostrato da `/rag/status`; valida solo con `mass_deletion_paused`; usa-e-getta; `.\run.ps1 confirm-deletions` con conferma digitata |
| D16 | Migrazioni di `state.db` | incrementali v1 → v2 in una transazione, nessuna ricostruzione dell'indice |
| D17 | `eval-rag` e generazione | metriche di retrieval a ogni esecuzione; metriche con generazione (citazioni) su richiesta (`LLW_EVAL_GENERATE=1`), sempre per la baseline; riuso dell'indice di prova su richiesta |
| D18 | Gold set **[OWNER]** | estensione v2 (parafrasi, filtri, domande "quasi pertinenti" senza risposta), solo aggiunte, v1 invariato e misurato a parte |
| D19 | ADR 007 **[OWNER]** | gate di non regressione con tolleranza di una domanda (1/n); `citation_validity` = 1,0 assoluto; obiettivi di NF-11 come target non bloccanti finché non ci sono dati reali |
| D20 | `eval-rag` rosso per T-33 **[OWNER]** | resta exit 1 (decisione del piano 008), ma stampa l'esito di ogni gate; questo piano si accetta sui gate di retrieval e sulla non regressione |
| D21 | DEBT T-37 | incluso come passo minore (selezione del container in `test_egress.ps1` e pulizia dello smoke) |
| D22 | Contesto del documento nell'embedding **[OWNER]** | non in questo piano (richiede la ricostruzione completa dell'indice); voce DEBT con i numeri misurati |
| D23 | Budget di latenza NF-12 | misura sul PC dell'owner; se oltre 8 s non blocca il merge: voce DEBT e decisione dell'owner |
| D24 | Log del retrieval | solo conteggi, durate ed esiti; mai domanda, valori dei filtri, percorsi, punteggi per documento |

Escalation WORKFLOW §7 da approvare esplicitamente: nuova colonna cifrata e migrazione di `llw.db` (D11, ADR 003); migrazione di `state.db` (D16); nuovo endpoint admin che rimuove brani dall'indice (D15); modifica di `tests/security/test_egress.ps1` (D21, senza indebolirlo); nuovo modello virtuale visibile agli utenti (D10). **Nessun** nuovo servizio, rete, porta, segreto, immagine o dipendenza Python (con D2 raccomandata).

## Obiettivo

Rendere reale il modello `archivio-locale`: la domanda dell'utente diventa una ricerca ibrida (densa con bge-m3 più full-text italiano, fuse con RRF) sull'indice LanceDB del piano 008, sempre con il pre-filtro di accesso nella query (INV-8); sotto la soglia di pertinenza il core risponde che nell'archivio non c'è nulla (F-46), altrimenti il modello locale risponde citando i brani `[S1]…[Sn]`, e il core mostra solo citazioni verificate con file e pagina, o sezione e paragrafo per i DOCX (INV-9, F-44, F-45). In modalità cloud i brani passano dalla pseudonimizzazione, dall'anteprima e dall'approvazione del piano 007 (INV-11). `eval-rag` misura il retrieval e le citazioni e l'ADR 007 fissa i gate. Infine un comando admin conferma le cancellazioni sospese da `mass_deletion_paused` (DEBT T-36).

## Perimetro

- Incluso:
  - **Conferma delle cancellazioni (T-36, obbligatorio)**: migrazione di `state.db` a v2, `pending_deletions` in `/rag/status`, `POST /rag/confirm-deletions` (solo admin), applicazione nel worker, `.\run.ps1 confirm-deletions`;
  - impostazioni del retrieval in `RagSettings` (`TOP_K`, candidati, `RRF_K`, soglie, budget del contesto, `RERANK_ENABLED`) e in `compose.yml`/`.env.example` (solo variabili, nessuna rete o porta);
  - lettore dell'indice in sola lettura per il processo dell'API (`ChunkReader` in `rag/index.py`), con controllo del meta e lettura dell'ultima versione; `search_text` con i filtri utente e la bonifica della query full-text;
  - embedding asincrono della domanda con verifica del digest di bge-m3;
  - lettura dei filtri `[cliente=…] [fascicolo=…]` dal messaggio (F-47, ADR 005);
  - retriever ibrido con RRF, soglia di pertinenza, `TOP_K`, interfaccia `Reranker` (implementazione nulla, D2);
  - citazioni: prompt di sistema fisso per l'archivio, verifica e sostituzione in streaming, sezione "Fonti", avvisi (F-44, F-45);
  - `archivio-locale` reale (TRD §4.1b) e `tests/integration/test_citations.py` (INV-9, oggi assente);
  - modalità cloud con l'archivio (D10): fornitore di contesto reale, fonti della bozza cifrate (D11), legenda delle fonti nell'anteprima (D12), citazioni risolte in locale dopo la ri-identificazione; test INV-11, INV-4 e INV-1 estesi;
  - `eval-rag` esteso: recall@k e MRR della ricerca ibrida, accuratezza del "non trovato", validità e accuratezza delle citazioni, latenza; gold set v2 (D18); baseline e bozza di ADR 007 con i numeri;
  - `benchmarks/rag_retrieval.py` (NF-12);
  - DEBT T-37 (D21);
  - smoke di runtime in un container isolato (come nel piano 008);
  - documentazione: TRD, ADR 013, ADR 007, `operations.md`, `DEBT.md`, `CLAUDE.md`, `README.md`.
- Escluso:
  - modelli nuovi: reranker (D2), modelli di chat diversi da `LOCAL_MODEL`; cambio dell'embedding o del chunker (D22): nessuna ricostruzione dell'indice dell'owner;
  - correzione del layout di Docling (DEBT T-33) e ogni altra modifica all'ingestione oltre a T-36;
  - `GET /rag/source/{chunk_id}` (D9); citazioni cliccabili; Filter Function di Open WebUI per i filtri;
  - permessi per fascicolo o per utente (F-48, ADR 009): il filtro resta `AllowAllFilter`;
  - filtri per data e tipo di atto (F-52), allegati in chat (F-05), storico della conversazione nel retrieval (D5);
  - archivi su NAS (ADR 008), backup (`.\run.ps1 backup` resta stub);
  - modifiche a `services/anonymizer/`; nuovi servizi, reti, porte, segreti, immagini, dipendenze.

## Contesto

- Esistente in `main` (piani 003–008):
  - `services/core/llw_core/rag/index.py`: `ChunkIndex` (scrittore; il costruttore crea cartelle e tabella e scrive il meta), `search_dense(vector, k, access, user, filters)` con `prefilter=True` e filtri ammessi `cliente`, `fascicolo`, `file_type`; `search_text(query, k, access, user)` con pre-filtro ma **senza filtri utente** e senza bonifica della query; colonne `chunk_id`, `doc_id`, `rel_path`, `cliente`, `fascicolo`, `file_type`, `page_start`, `page_end`, `section`, `paragraph`, `paragraph_end`, `section_title`, `text`, `vector`, `ocr`, …; FTS italiano con stemming;
  - `rag/access.py`: `AccessFilter` (protocollo `predicate(user)`), `AllowAllFilter` (`"true"`);
  - `rag/embed.py`: `EmbedClient` **sincrono** (httpx), `check_model()` su `/api/tags` a ogni chiamata;
  - `rag/state.py`: `StateDB` con `SCHEMA_VERSION = 1` e migrazione solo da 0 (una versione diversa da 1 solleva `RuntimeError`: il worker non partirebbe e `/rag/*` risponderebbe 503); `reindex_requests.scope` con `CHECK IN ('all','folder')`; `worker_status` senza conteggio delle cancellazioni sospese;
  - `rag/scanner.py`: `_handle_vanished` con `MASS_DELETION_RATIO = 0.5` e `MASS_DELETION_MIN_DOCS = 5`; in pausa non cambia stato e non riporta quanti documenti mancano;
  - `rag/worker.py`: ciclo `run_once` (recupero, scansione, ricostruzione, rinomine, cancellazioni, purge, reindex, coda);
  - `api/rag.py`: `/rag/status`, `/rag/reindex` sotto `make_admin_router("/rag")`;
  - `rag/eval_cli.py`: indicizza il corpus e misura `recall_at_5`/`mrr` densi e FTS (informativi); `eval/rag/thresholds.json` (gate di ingestione), `baseline.json` (solo dev: denso recall@5 0,0, FTS recall@5 0,44, `doc_recall_at_10` 0,78);
  - `chat/placeholder.py` (testo segnaposto di `archivio-locale`), `chat/local.py` (streaming da Ollama con primo elemento atteso prima di rispondere), `chat/cloud.py`, `api/openai_compat.py`, `models_catalog.py` (tre modelli);
  - `cloud/context.py` (`ContextProvider`, `EmptyContextProvider`, `Passage(source_id, text)`), `cloud/drafts.py` (domanda e brani in **una sola** chiamata all'anonymizer con `SEPARATOR`, brani in un messaggio `system` con `CONTEXT_HEADER`), `cloud/approve.py` (unico percorso verso litellm), `cloud/reidentify.py` (riconosce solo `[TIPO_N]`: `[S1]` non è toccato), `cloud/prompt.py`;
  - `storage/schema.py` (`SENSITIVE_COLUMNS`, `PLAIN_COLUMNS`, verificati da `test_schema_columns.py` e `test_db_file_no_plaintext.py`), `storage/db.py` (`_migrate` solo da 0 a `SCHEMA_VERSION`);
  - anonymizer: i pseudonimi riconosciuti sono `[TIPO_N]` con `TIPO` nell'elenco delle entità; `[S1]` non è un pseudonimo (da confermare con un test, passo 12);
  - test: `tests/security/test_rag_permissions.py` (pre-filtro su `search_dense` e `search_text`, AST "solo `index.py` cerca in LanceDB", endpoint admin), `test_fail_closed_core.py` (compreso `test_inv11_context_passages_reach_litellm_only_pseudonymized_after_approval` con un fornitore finto), `test_mapping_leak_core.py`, `test_logs_no_pii_rag.py`, `test_run_ps1_static.py`, `tests/integration/test_rag_ingest.py` (smoke in container isolato con etichette Compose del servizio `core`, causa di T-37), `test_cloud_flow.py` (`compose.test-cloud.yml`);
  - `run.ps1`: `Invoke-EvalRag`/`Invoke-EvalRagMeasure` (container usa-e-getta su `llw_internal`), `Invoke-Reindex` (dal namespace di `webui`, utente tecnico admin);
  - `tests/security/test_egress.ps1`: `Get-Id` prende il primo container con le etichette di progetto e servizio, anche fermo (T-37).
- Assente oggi e richiesto dalla tabella delle invarianti: `tests/integration/test_citations.py` (INV-9).
- Nuovi file (proposta; nomi adattabili, con annotazione nel Log):
  - `services/core/llw_core/rag/`: `query_embed.py` (embedding asincrono della domanda), `query_filters.py` (F-47), `retrieve.py` (ibrida, RRF, soglia, `Reranker`), `citations.py` (verifica, sostituzione, fonti), `archive_prompt.py` (prompt fisso), `deletions.py` (logica di conferma, se non sta in `worker.py`);
  - `services/core/llw_core/chat/archive.py` (`archivio-locale`), `services/core/llw_core/cloud/archive_context.py` (fornitore di contesto reale);
  - test: vedi ogni passo; `tests/integration/test_citations.py`, `tests/integration/test_rag_retrieval_smoke.py`, `benchmarks/rag_retrieval.py`.

## Passi

Regole comuni a tutti i passi (come nel piano 008):
- un commit per passo; **test scritti prima del codice** ed eseguiti rossi prima dell'implementazione (esito annotato nel Log);
- comandi da PowerShell 5.1 alla radice del repository; test del core con `uv run --directory services/core pytest …`, test di sicurezza con `uv run --project services/core pytest tests/security/…`;
- solo dati sintetici (INV-7): nomi e codici da `llw_eval_anon`/`llw_eval_rag` o marker `MARKER-PII-<uuid4>`; fallimenti con `pytest.fail("<messaggio fisso>")`, mai `assert marker not in text`; mai `--showlocals`;
- ogni nuovo campo di log va in `ALLOWED_FIELDS` e nel relativo test; mai la domanda, i valori dei filtri, percorsi, nomi di file o cartelle, `cliente`, `fascicolo`, testo dei brani, punteggi per documento, messaggi d'eccezione (D24);
- ogni nuova route riceve `require_internal_key` dal router; le route admin anche `require_admin`; `test_routes_protected.py` resta invariato e verde;
- nessuna nuova chiamata diretta a LanceDB fuori da `rag/index.py` (test AST esistente); nessun filtraggio di accesso in Python dopo la query;
- nessun modulo nuovo importa il client di `litellm` (test strutturale esistente);
- `ruff`, `ruff format --check` e `mypy --strict` verdi a ogni passo.

### 0. Decisioni dell'owner, ADR 013 e struttura di ADR 007 — **STOP**

- Azione: l'owner decide D1–D24 (in particolare le righe **[OWNER]**), accetta, modifica o respinge la bozza di ADR 013 e la struttura della bozza di ADR 007. Il planner registra le scelte con data nel Log; lo stato passa ad APPROVATO solo dopo. L'implementer archivia `docs/adr/013-retrieval-e-citazioni.md` come Accettata (primo commit del branch).
- File: questo piano; `docs/adr/013-retrieval-e-citazioni.md`.
- Verifica:
  ```powershell
  git diff --stat main -- docs/
  ```

### 1. Verifica di LanceDB, Ollama e degli artefatti (solo documentazione) — **STOP se contraddice le ipotesi**

- Azione (scratch fuori dal repository, con `lancedb==0.42.1` già nel lock del core):
  1. lettore e scrittore in **processi distinti** sulla stessa cartella: il lettore vede le nuove versioni con `checkout_latest()` (o riaprendo la tabella), nessun errore mentre lo scrittore esegue `merge_insert`, `create_index(FTS, replace=True)` e `optimize()`; cosa succede a una ricerca in corso durante `optimize` con pulizia delle versioni; costo in ms della riapertura;
  2. `search(query, query_type="fts")` con testi ostili (`art. 1453 c.c.`, `"`, `:`, `(`, `)`, `*`, `?`, `AND`, `-`, `n. 907/2026`, stringa vuota, 2.000 caratteri): quali sollevano eccezioni e se l'eccezione contiene il testo della query (rilevante per INV-5); come si tokenizza `907/2026`;
  3. `search(vec).where(pred, prefilter=True)` con predicati `lower(cliente) LIKE '%…%' ESCAPE …` e `NULL`: supporto e prestazioni sulla versione fissata;
  4. punteggi restituiti: `_distance` per la ricerca densa (coseno), `_score` per l'FTS, per la soglia di D3;
  5. ricerca ibrida nativa (`query_type="hybrid"`) con pre-filtro, solo come confronto per D1;
  6. Ollama: latenza di `/api/embed` per una domanda con `LOCAL_MODEL` caricato, con e senza worker attivo; `OLLAMA_MAX_LOADED_MODELS=2` sufficiente;
  7. solo se l'owner sceglie D2-B o D2-C: repository, revisione, file, SHA-256, licenza e dimensione del reranker; memoria e latenza su CPU per 30 coppie da 512 token; presenza di un endpoint di reranking in Ollama alla versione fissata.
- File: Log del piano. Se il punto 1 mostra che lettore e scrittore distinti non sono sicuri, o il punto 2 mostra eccezioni che contengono il testo, l'implementer **si ferma** e propone un'alternativa (D14).
- Verifica:
  ```powershell
  git diff --stat main -- docs/plans/009-rag-retrieval.md
  ```

### 2. `state.db` v2: migrazione incrementale e conteggio delle cancellazioni sospese (D15, D16, T-36)

- Test prima:
  - `services/core/tests/test_rag_state_migration.py`: un file creato con il DDL v1 del piano 008 (fixture con dati sintetici: documenti in vari stati, richieste di reindex, meta dell'indice) si apre con il nuovo `StateDB` e passa a `user_version=2` senza perdere righe; una seconda apertura non rifà nulla; due aperture concorrenti (worker e API) non corrompono lo schema (transazione `BEGIN IMMEDIATE`); versione maggiore di 2 → errore come oggi; file nuovo → v2 direttamente;
  - `services/core/tests/test_rag_state.py` esteso: tabella `deletion_confirmations(id, expected_count, requested_by, requested_at, taken_at, outcome CHECK IN ('applied','stale','not_paused'))`; `worker_status.paused_deletions` (intero o nullo); `add_deletion_confirmation`, `has_pending_deletion_confirmation`, `take_deletion_confirmation` (una sola volta), `finish_deletion_confirmation(outcome)`; `repr` senza percorsi.
- Codice: `services/core/llw_core/rag/state.py` (`SCHEMA_VERSION = 2`, migrazioni per versione).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_state.py tests/test_rag_state_migration.py -v
  ```

### 3. Conferma delle cancellazioni nel worker (D15, T-36)

- Test prima (`services/core/tests/test_rag_worker.py` e `test_rag_scanner.py` estesi, archivio su `tmp_path`):
  - in pausa (`mass_deletion_paused`) lo scanner scrive `paused_deletions` = numero di documenti spariti; fuori pausa lo azzera;
  - con una conferma in attesa e `expected_count` uguale ai documenti spariti in quel giro: tutti diventano `deleted`, i loro brani escono dall'indice nello stesso ciclo, `message_code` torna nullo, esito `applied`;
  - `expected_count` diverso (per esempio un disco staccato dopo che l'admin ha letto il numero) → nessuna cancellazione, esito `stale`;
  - archivio assente, non leggibile o vuoto (`archive_unavailable`) o nessuna pausa → nessuna cancellazione, esito `not_paused`;
  - la conferma vale un solo giro: una nuova cancellazione di massa successiva torna in pausa;
  - log `rag_deletions_confirmed` con `count`, `outcome`, `user_id` dell'autore; nessun percorso.
- Codice: `services/core/llw_core/rag/scanner.py` (parametro della conferma attesa, conteggio della pausa), `rag/worker.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_worker.py tests/test_rag_scanner.py -v
  ```

### 4. `POST /rag/confirm-deletions` e `.\run.ps1 confirm-deletions` (D15, ADR 009, INV-8, INV-5)

- Test prima:
  - `services/core/tests/test_rag_api.py`: `/rag/status` espone `worker.pending_deletions`; `POST /rag/confirm-deletions` con `{"expected_count": n}` (intero ≥ 1, `extra="forbid"`) → 202 `{request_id}`; senza pausa in corso → 409 `rag_nothing_to_confirm`; `expected_count` diverso da `pending_deletions` → 409 `rag_deletions_changed`; conferma già in attesa → 409 `rag_confirm_pending`; corpo non valido → 422 senza eco; `state.db` illeggibile → 503 `rag_unavailable`; catalogo italiano in `errors.py`;
  - `tests/security/test_rag_permissions.py` esteso: 401 senza chiave e con chiave errata più ruolo admin, 403 senza ruolo admin, anche per la nuova route;
  - `tests/security/test_run_ps1_static.py` esteso: `confirm-deletions` chiama `/rag/status`, mostra solo il numero di documenti spariti e lo stato del worker, chiede di **digitare quel numero** per confermare (nessuna opzione per saltare la domanda), poi chiama la route dal namespace di `webui` (utente tecnico `confirm-cli`, ruolo admin) e interroga lo stato fino all'esito o a un tempo massimo; stampa solo conteggi ed esito; file ASCII.
- Codice: `services/core/llw_core/api/rag.py`, `errors.py`, `run.ps1` (`Invoke-ConfirmDeletions`, `Show-Usage`).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_api.py tests/test_routes_protected.py tests/test_errors.py -v
  uv run --project services/core pytest tests/security/test_rag_permissions.py tests/security/test_run_ps1_static.py -v
  ```

### 5. Impostazioni del retrieval (D1–D4, D2)

- Test prima (`services/core/tests/test_rag_settings.py` esteso):
  - nuovi campi di `RagSettings` (nessun segreto): `top_k` (6, 1–20), `retrieval_candidates` (30, ≥ `top_k`), `rrf_k` (60), `relevance_min_similarity` (valore provvisorio, tarato al passo 15), `context_max_chars` (12.000), `query_max_chars` (2.000), `rerank_enabled` (falso; **vero → configurazione non valida** finché D2 non introduce un reranker), `query_embed_timeout_s`;
  - `compose.yml` passa `TOP_K`, `RELEVANCE_THRESHOLD` (mappato su `relevance_min_similarity`), `RERANK_ENABLED` con i default; `.env.example` commentato (nessun "DA DEFINIRE" per queste tre);
  - `tests/security/test_networks.py` e `test_secrets.py` invariati e verdi (nessuna rete, porta o segreto).
- Codice: `services/core/llw_core/rag/settings.py`, `compose.yml` (solo `environment` del `core`), `.env.example`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_settings.py -v
  uv run --project services/core pytest tests/security/test_networks.py tests/security/test_secrets.py -v
  docker compose config --quiet
  ```

### 6. Lettore dell'indice in sola lettura e ricerca full-text completa (D14, D6, INV-8)

- Test prima:
  - `services/core/tests/test_rag_reader.py` (LanceDB su `tmp_path`):
    - `ChunkReader.open(index_dir, state, spec)` non crea cartelle, tabelle né meta (spia su `mkdir` e sulle scritture di `StateDB`; directory in sola lettura con `chmod` dove il sistema lo consente); indice assente → `IndexUnavailableError`; meta diverso da `spec` o ricostruzione in corso → `IndexNotReadyError`;
    - un processo scrittore (il worker di prova) aggiunge e cancella un documento mentre il lettore cerca: il lettore vede la versione nuova alla ricerca successiva, nessuna eccezione, nessun brano duplicato o mescolato (secondo l'esito del passo 1);
  - `tests/security/test_rag_permissions.py` esteso:
    - `ChunkReader.search_dense` e `search_text` hanno `access` obbligatorio e invocano sempre il filtro (spia), con il `UserContext` ricevuto;
    - `search_text` accetta gli stessi filtri utente di `search_dense`, nel **predicato pre-filtrato** (prova con `k=1` come per il filtro di accesso: un post-filtro darebbe un risultato vuoto);
    - il controllo AST "nessun post-filtro, `prefilter=True`" copre anche le funzioni del lettore;
  - bonifica della query full-text (`test_rag_reader.py`): le stringhe ostili del passo 1 non sollevano eccezioni; un'eccezione interna di LanceDB diventa `SearchFailedError` senza testo (marker nella query, nessun marker nel messaggio né in `repr`).
- Codice: `services/core/llw_core/rag/index.py` (`ChunkReader`, filtri condivisi, bonifica), eventuali eccezioni in `rag/errors.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_reader.py tests/test_rag_index.py -v
  uv run --project services/core pytest tests/security/test_rag_permissions.py -v
  ```

### 7. Embedding asincrono della domanda

- Test prima (`services/core/tests/test_rag_query_embed.py`, `httpx.MockTransport`):
  - `QueryEmbedder.embed(text)` usa il client asincrono del core (stesso `client_factory`), un vettore di 1024 valori finiti;
  - verifica del digest di bge-m3 su `/api/tags` memorizzata per un tempo limitato (non a ogni domanda); digest diverso o modello assente → `EmbedModelNotReadyError`; Ollama irraggiungibile o timeout (`query_embed_timeout_s`) → `RetrievalUnavailableError`; nessun nuovo tentativo oltre a uno;
  - testo oltre `query_max_chars` → troncato prima dell'invio (conteggio, mai testo, nel log);
  - corpi di richiesta e risposta mai nei log né nelle eccezioni (marker).
- Codice: `services/core/llw_core/rag/query_embed.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_query_embed.py -v
  ```

### 8. Filtri cliente e fascicolo nel messaggio (F-47, D6, ADR 005)

- Test prima (`services/core/tests/test_rag_query_filters.py`):
  - `[cliente=Rossi] [fascicolo=2026-014] testo` → filtri `{cliente: "Rossi", fascicolo: "2026-014"}` e domanda `testo` senza i marcatori; marcatori in qualunque posizione; spazi intorno a `=`; maiuscole nel nome del filtro;
  - chiavi sconosciute (`[data=…]`) lasciate nel testo e segnalate con un avviso italiano fisso; valore vuoto, oltre 200 caratteri o con caratteri di controllo → avviso e filtro ignorato;
  - confronto senza maiuscole/minuscole per sottostringa (D6), con `%`, `_` e `'` resi innocui nel predicato SQL (test con valori ostili, compreso `' OR 1=1 --`);
  - domanda vuota dopo la rimozione dei filtri → messaggio "Scrivere una domanda oltre ai filtri.";
  - i valori dei filtri non compaiono mai nei log (marker).
- Codice: `services/core/llw_core/rag/query_filters.py`; predicato in `rag/index.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_query_filters.py tests/test_rag_reader.py -v
  ```

### 9. Retriever ibrido con RRF, soglia e `TOP_K` (D1–D4, D13, INV-8)

- Test prima (`services/core/tests/test_rag_retrieve.py`, indice su `tmp_path` con vettori sintetici e `QueryEmbedder` finto):
  - `Retriever.retrieve(user, question, filters) -> RetrievalResult` esegue `search_dense` e `search_text` con `retrieval_candidates` ciascuna, con lo **stesso** filtro di accesso e gli stessi filtri utente, e fonde con RRF (`1/(rrf_k + rank)`): casi a mano con ranghi noti, parità risolte per `chunk_id` (deterministico), brani presenti in una sola lista;
  - soglia (D3): nessun candidato denso sopra `relevance_min_similarity` **e** nessun risultato full-text → `not_found`; un risultato full-text con similarità densa bassa resta (numeri di RG, articoli); i casi sono documentati nel test;
  - `TOP_K` e `context_max_chars`: si prendono i primi brani nell'ordine fuso finché il budget lo consente (almeno uno); ogni brano riceve l'etichetta `S1…Sn` nell'ordine finale e porta la provenienza (`chunk_id`, `doc_id`, `rel_path`, `file_type`, `page_start`, `page_end`, `section`, `paragraph`, `paragraph_end`, `section_title`);
  - `Reranker` (protocollo) con `NoopReranker`: invocato sempre dopo la fusione, non cambia l'ordine;
  - errori: indice assente o non pronto, embedding non disponibile, ricerca fallita → eccezioni tipizzate senza testo; nessun ripiego solo full-text (D13);
  - `tests/security/test_rag_permissions.py` esteso: il filtro di accesso è invocato **una volta per ciascuna delle due ricerche** a ogni domanda, anche quando consente tutto, con l'utente della richiesta; un filtro di prova restrittivo limita sia i risultati densi sia quelli full-text.
- Codice: `services/core/llw_core/rag/retrieve.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_retrieve.py -v
  uv run --project services/core pytest tests/security/test_rag_permissions.py -v
  ```

### 10. Citazioni: prompt, verifica, sostituzione in streaming, fonti (D7, D8, INV-9, F-44, F-45)

- Test prima (`services/core/tests/test_rag_citations.py`, funzioni pure):
  - `ARCHIVE_SYSTEM_PROMPT` costante (mai interpolata): rispondere solo dai brani, citare con `[S1]…[Sn]`, dire esplicitamente quando i brani non bastano; i brani entrano in un messaggio separato con intestazione fissa `[Sn]` + testo; percorso e nome del file **non** entrano nel prompt, perché il modello non ne ha bisogno e le fonti le aggiunge il core (D7);
  - `CitationFilter` incrementale: riceve frammenti di testo in streaming e restituisce testo sicuro da emettere; un identificativo spezzato tra due frammenti (`[S`, `1]`) è ricomposto; il buffer trattenuto non supera la lunghezza massima di un identificativo; forme accettate `[S1]`, `[S1, S2]`, `[S1][S2]`; `[S99]` o `[S0]` (non forniti) rimossi e contati; forme non riconosciute (`(S1)`, `S1`) lasciate come testo e **non** trasformate in citazioni;
  - numerazione: ogni `Sn` valido diventa `[k]` nell'ordine di prima comparsa; sezione finale "Fonti" con una riga per citazione: PDF `percorso, pag. 3` o `pagg. 3-4`; DOCX `percorso, sezione «titolo», par. 12` o `parr. 12-14` (D7 del piano 008); un brano non citato non compare tra le fonti;
  - avvisi italiani fissi: "N citazioni non verificabili sono state rimosse." (F-45); "La risposta non contiene citazioni verificabili: controllarla sui documenti." quando i brani c'erano e nessuna citazione è valida;
  - proprietà (INV-9): per qualunque testo generato (casi casuali con seme fisso), ogni `[k]` emesso ha una riga "Fonti" che corrisponde a un brano dell'insieme recuperato, e nessuna riga "Fonti" senza brano;
  - sovrapposizione lessicale citazione ↔ brano calcolata ma solo restituita come numero (D8), mai usata per rimuovere.
- Codice: `services/core/llw_core/rag/citations.py`, `services/core/llw_core/rag/archive_prompt.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_rag_citations.py -v
  ```

### 11. `archivio-locale` reale e `tests/integration/test_citations.py` (TRD §4.1b, F-43–F-47, INV-9)

- Test prima:
  - `services/core/tests/test_chat_archive.py` (`FakeOllama` esistente, retriever con indice su `tmp_path`):
    - sotto soglia → testo fisso "Nell'archivio non ho trovato nulla di pertinente a questa domanda." e **nessuna** chiamata di generazione a Ollama (spia), in streaming e non;
    - sopra soglia → messaggi a Ollama = prompt fisso + brani etichettati + ultimo messaggio dell'utente (D5); i messaggi `system` del client e lo storico non entrano (test);
    - streaming: primo elemento atteso prima di rispondere come in `chat/local.py`; citazioni filtrate durante lo streaming; "Fonti" e avvisi in coda prima di `[DONE]`; disconnessione del client chiude lo stream di Ollama;
    - errori (D13): indice assente → "L'archivio non è ancora stato indicizzato."; ricostruzione in corso o modello di embedding non pronto → messaggio dedicato; Ollama irraggiungibile → errore esistente; mai una risposta senza retrieval;
    - filtri (passo 8) applicati e avvisi dei filtri mostrati in testa alla risposta;
    - log `chat_completion` con `model`, `outcome` (`ok`, `not_found`, `error`), `count` (brani), `retrieval_ms`, `citations_valid`, `citations_removed`, `filters` (numero di filtri), durate; nessun testo;
  - `tests/integration/test_citations.py` (INV-9, nuovo, in-process senza Docker): indice LanceDB reale su `tmp_path` costruito con brani sintetici e vettori deterministici, app completa con `create_app(..., start_rag_worker=False)` e Ollama finto che genera risposte con citazioni valide, inventate (`[S9]`), malformate e spezzate tra frammenti; attraverso `POST /v1/chat/completions` (`archivio-locale`, streaming e non) ogni citazione mostrata corrisponde a un brano recuperato per quella domanda con file e pagina o sezione corretti; le inventate non compaiono e sono segnalate; caso senza citazioni valide con avviso;
  - `tests/security/test_logs_no_pii_rag.py` esteso: marker nella domanda, nei valori dei filtri, nei nomi di file e cartelle e nel testo dei brani; nessun marker nei log catturati né nei corpi d'errore;
  - `services/core/tests/test_routes_protected.py` invariato e verde.
- Codice: `services/core/llw_core/chat/archive.py`, `api/openai_compat.py`, `main.py` (costruzione di `ChunkReader`, `QueryEmbedder`, `Retriever`, filtro `AllowAllFilter` in `app.state`, avvio pigro e tollerante: senza indice la chat locale funziona), `chat/placeholder.py` (rimosso se non resta alcun segnaposto, con i suoi test aggiornati senza indebolirli), `logging_json.py`, `errors.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_chat_archive.py tests/test_routes_protected.py tests/test_logging_json.py -v
  uv run --project services/core pytest tests/integration/test_citations.py tests/security/test_logs_no_pii_rag.py tests/security/test_logs_no_pii_core.py -v
  .\run.ps1 test
  ```

### 12. Archivio in modalità cloud (D10–D13, INV-1, INV-4, INV-11, F-49)

- Test prima:
  - `services/core/tests/test_db.py`, `test_schema_columns.py`, `test_db_file_no_plaintext.py` estesi (D11): `llw.db` v1 (fixture con conversazioni, mapping, bozze, turni e registro sintetici, catena HMAC valida) migra a v2 aggiungendo `drafts.sources_enc` (BLOB cifrato, AAD `drafts.sources_enc:<id>`) senza perdere righe e con la catena del registro ancora verificabile; `SENSITIVE_COLUMNS["drafts"]` contiene `sources_enc`; nessun percorso in chiaro nel file del database; `sources_enc` cancellato insieme a `payload_enc` alla scadenza dei 7 giorni;
  - `services/core/tests/test_cloud_archive.py`:
    - `archivio-cloud-anonimizzato` compare in `/v1/models`; `studio-cloud-anonimizzato` continua a **non** fare retrieval (spia sul retriever);
    - `ArchiveContextProvider.passages` restituisce `Passage(source_id="S1", text=…)`; nel payload i brani hanno solo `[Sn]` e testo, **mai** percorso, nome del file, `cliente`, `fascicolo`; prompt di sistema cloud per l'archivio costante (`CLOUD_ARCHIVE_SYSTEM_PROMPT`), coperto dall'impronta;
    - anteprima con legenda locale delle fonti (`S1 → percorso, pag. 3`) fuori dal payload (D12): l'impronta non cambia se cambia solo la legenda;
    - `not_found` → nessuna bozza e messaggio "non trovato"; errore del retrieval → nessuna bozza (D13);
    - all'approvazione: ri-identificazione, poi sostituzione delle citazioni con le fonti salvate nella bozza (stesso `CitationFilter`), citazioni inventate rimosse e segnalate; il turno dell'assistente salvato per i turni successivi non contiene `[Sn]` (rimossi, per non confonderli con le fonti della bozza seguente);
    - un brano che contiene `[S1]` o il separatore → `anon_blocked` come oggi;
  - `tests/security/test_fail_closed_core.py` esteso (INV-1, INV-11): con il fornitore reale e un indice di prova, nessuna chiamata a litellm in nessun esito di `/v1/chat/completions` con `archivio-cloud-anonimizzato`; anonymizer in errore, timeout o 5xx con brani presenti → nessuna bozza e nessun invio; dopo l'approvazione litellm riceve brani solo pseudonimizzati (marker nei brani sostituiti dai pseudonimi); il test esistente con il fornitore finto resta invariato;
  - `tests/security/test_mapping_leak_core.py` esteso (INV-4): nessun valore della tabella di corrispondenza, nessun percorso né nome di file nel payload verso litellm, nel registro e nei log, anche con brani;
  - prova con l'anonymizer reale (`@pytest.mark.docker`, stack attivo): `[S1]`, `[S12]` passano invariati da `/analyze` e non generano entità.
- Codice: `services/core/storage/schema.py`, `storage/db.py` (migrazioni per versione), `llw_core/cloud/archive_context.py`, `cloud/drafts.py` (fornitore di contesto per modalità, fonti nella bozza), `cloud/store.py`, `cloud/preview.py`, `cloud/prompt.py`, `cloud/approve.py` (solo dopo la ri-identificazione: risoluzione delle citazioni; nessun cambiamento all'ordine dei controlli né al percorso verso litellm), `chat/cloud.py`, `models_catalog.py`, `api/openai_compat.py`.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_db.py tests/test_schema_columns.py tests/test_db_file_no_plaintext.py tests/test_cloud_archive.py -v
  uv run --project services/core pytest tests/security/test_fail_closed_core.py tests/security/test_mapping_leak_core.py tests/security/test_logs_no_pii_core.py -v
  .\run.ps1 test-security
  ```

### 13. Flusso cloud con archivio end to end (provider finto)

- Test prima (`tests/integration/test_cloud_flow.py` esteso, `compose.test-cloud.yml` con `mock_response`, nessuna rete `egress`): con un indice di prova nel core di test, `archivio-cloud-anonimizzato` → anteprima con legenda delle fonti → `approva_e_invia` → risposta con nomi reali e sezione "Fonti"; il registro contiene il testo inviato con i brani pseudonimizzati e nessun percorso. L'Action `config/openwebui/functions/approva_e_invia.py` si modifica solo se non mostra già `content` per intero (annotare nel Log).
- Codice: `tests/integration/test_cloud_flow.py`, eventuale fixture dell'indice di prova; nessuna modifica a `compose.yml`.
- Verifica:
  ```powershell
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_cloud_flow.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  ```

### 14. `eval-rag` esteso: retrieval, "non trovato", citazioni (D17, D18, D20)

- Test prima (`eval/rag/tests/`):
  - `test_metrics.py`: `recall_at_k` e `mrr` (già presenti) sui risultati della ricerca ibrida; `not_found_accuracy` (domande `unanswerable` con esito `not_found`), `false_not_found_rate` (domande `answerable` con esito `not_found`), `citation_validity` (citazioni mostrate con brano recuperato corrispondente / citazioni mostrate; deve essere 1,0), `citation_accuracy` (domande `answerable` con almeno una citazione mostrata che punta al documento e alla pagina o sezione attesi), `answer_has_citation`; casi limite (nessuna citazione, nessuna domanda);
  - `test_gold_schema.py` esteso (D18): gold set v2 in `gold_questions_v2.json` e `holdout_questions_v2.json` con i campi di v1 più `filters` facoltativo e `category` (`parafrasi`, `filtro`, `numero`, `quasi_pertinente`); nessun documento atteso condiviso tra dev e holdout; v1 **invariato** (hash dei file di v1 verificato dal test); almeno il 20% `unanswerable`;
  - `test_report.py`: il report contiene solo ID, conteggi e metriche; ogni gate stampato con esito; exit code invariati (0, 1, 2, 3) e nessuna metrica nuova a gate senza riga in `thresholds.json`.
- Codice: `eval/rag/llw_eval_rag/{metrics,gold,report}.py`, `eval/rag/run_eval.py`, gold set v2, `eval/rag/LABELING.md` (categorie nuove, divieto di dati reali); `services/core/llw_core/rag/eval_cli.py` (ricerca con il `Retriever` del passo 9, latenza del retrieval, generazione con `LOCAL_MODEL` solo con `--generate`, temperatura 0 e seme fisso); `run.ps1` (`LLW_EVAL_GENERATE`, `LLW_EVAL_REUSE_INDEX`: il volume `llw_rag-eval` si riusa solo se manifest del corpus, `CHUNKER_VERSION` e digest di bge-m3 coincidono, altrimenti si ricrea; `LOCAL_MODEL` passato al container come variabile, nessun segreto).
- Verifica:
  ```powershell
  uv run --project services/core pytest eval/rag/tests -v
  uv run --project services/core pytest tests/security/test_run_ps1_static.py -v
  ```

### 15. Taratura sul dev, misura, baseline e benchmark sul PC dell'owner (D3, D4, D19, D23)

- Azione:
  - taratura sul **solo dev** (v1 e v2) di `relevance_min_similarity`, `retrieval_candidates`, `top_k`, `context_max_chars`: si sceglie la soglia che massimizza `not_found_accuracy` con `false_not_found_rate` ≤ 5%; tabella delle prove nel Log;
  - misura completa con generazione (`LLW_EVAL_GENERATE=1`) su dev; holdout **una volta**, a taratura finita;
  - `eval/rag/baseline.json` aggiornato con le metriche nuove (dev e holdout, v1 e v2); le metriche del piano 008 non cambiano definizione;
  - `benchmarks/rag_retrieval.py`: latenza di embedding della domanda, delle due ricerche, della fusione, primo token del modello locale con i brani (NF-12), con e senza worker in indicizzazione; caratteristiche della macchina nel Log.
- File: `eval/rag/baseline.json`, `benchmarks/rag_retrieval.py`, `.env.example`/`RagSettings` (solo i default tarati), Log.
- Verifica:
  ```powershell
  .\run.ps1 up
  .\run.ps1 models-pull
  $env:LLW_EVAL_GENERATE='1'; .\run.ps1 eval-rag; $LASTEXITCODE; Remove-Item Env:LLW_EVAL_GENERATE
  uv run --project services/core python benchmarks/rag_retrieval.py --report .cache/llw-rag-eval/bench-retrieval.json
  ```

### 16. Gate di ADR 007 — **STOP**

- Azione: il planner compila la bozza di ADR 007 con i numeri del passo 15 (gate, tolleranze, obiettivi, cosa resta informativo) e la sottopone all'owner. Dopo la decisione l'implementer scrive `eval/rag/thresholds.json` e `docs/adr/007-soglie-qualita-rag.md` (Accettata). Se un obiettivo di NF-11 non è raggiunto (per esempio recall@5 < 0,85), l'owner sceglie tra: accettare con voce DEBT, aprire un piano per il reranker (D2) o per il contesto nell'embedding (D22), rivedere il gold set.
- File: `eval/rag/thresholds.json`, `docs/adr/007-soglie-qualita-rag.md`, Log.
- Verifica:
  ```powershell
  .\run.ps1 eval-rag; $LASTEXITCODE   # gate di retrieval verdi; exit 1 atteso solo per page_accuracy (T-33, D20)
  ```

### 17. DEBT T-37: selezione del container in `test_egress.ps1` e pulizia dello smoke (D21)

- Test prima:
  - `tests/security/test_run_ps1_static.py` (o un nuovo `test_egress_static.py`): `Get-Id` filtra `label=com.docker.compose.oneoff=False` e fallisce con un messaggio esplicito se trova **più di un** container per servizio (nessuna scelta a caso); un container fermo del servizio resta una violazione come oggi (nessun indebolimento);
  - `tests/integration/test_rag_ingest.py` e il nuovo smoke del passo 18: i container usa-e-getta usano un'etichetta propria (`llw.test=rag-smoke`) e **non** le etichette Compose del servizio `core`; all'avvio rimuovono container e volumi `llw_rag-smoke-*` rimasti da esecuzioni interrotte.
- Codice: `tests/security/test_egress.ps1`, `tests/integration/test_rag_ingest.py`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_run_ps1_static.py -v
  powershell -ExecutionPolicy Bypass -File tests/security/test_egress.ps1
  ```

### 18. Smoke di runtime del retrieval (container isolato) e prova nel browser

- Test (`tests/integration/test_rag_retrieval_smoke.py`, `@pytest.mark.docker`): stesso schema dello smoke del piano 008 (container `llw-core` isolato su `llw_internal`, `--read-only`, `--cap-drop ALL`, utente 10001, `/archive` in `ro` dalla copia del corpus, volume di prova) che indicizza 5 documenti e poi esegue, con un comando del container che stampa solo ID, conteggi ed esiti, 3 domande con risposta, 1 senza risposta e 1 con filtro, con bge-m3 e `LOCAL_MODEL` reali: esiti attesi (`ok` con citazioni valide, `not_found`, filtro applicato); nessun nome di file o testo nei log del container (INV-5); lo stack dell'owner non viene toccato.
- Prova manuale dell'owner nel browser (come nel piano 007): una domanda su `archivio-locale` con citazioni, una senza risposta, una con `[cliente=…]`, una su `archivio-cloud-anonimizzato` con anteprima, legenda delle fonti e approvazione; esito nel Log.
- Verifica:
  ```powershell
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_rag_retrieval_smoke.py tests/integration/test_rag_ingest.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  ```

### 19. Documentazione, debito e Stato

- File:
  - `docs/adr/013-retrieval-e-citazioni.md` (già al passo 0; qui solo il riallineamento con le misure), `docs/adr/007-soglie-qualita-rag.md` (passo 16);
  - `docs/TRD.md`: §2.1 (`archivio-locale` reale, `archivio-cloud-anonimizzato` se D10-A, `/rag/confirm-deletions`, `pending_deletions` in `/rag/status`, `/rag/source` rinviato), §2.6 (Retrieval: D1–D4, reranking rinviato da D2; Citazioni: D7, D8; Modalità cloud: D10–D12), §2.1 Database (`drafts.sources_enc`), §4.1b, §5 (variabili con default tarati), §7 (eval-rag con metriche di retrieval), §9 (ADR 007 accettata, ADR 013);
  - `docs/operations.md`: domande sull'archivio, filtri, cosa significa "non trovato", come leggere le fonti e gli avvisi, modalità cloud con archivio, `confirm-deletions` (quando usarlo, cosa non fa con `archive_unavailable`), `eval-rag` con generazione, copia dei volumi prima dell'aggiornamento (R4);
  - `docs/DEBT.md`: T-36 e T-37 chiuse; voci nuove: reranker non attivo (D2), contesto del documento nell'embedding (D22), storico della conversazione non usato nel retrieval (D5, anche domanda per i clienti), citazioni non cliccabili e `/rag/source` rinviato (D9, domanda per i clienti), filtri per sottostringa (D6), latenza misurata (D23), obiettivi di NF-11 non raggiunti se è il caso, metriche di retrieval su dati sintetici (collegata a F-24 e T-31), archivio svuotato davvero (`archive_unavailable` non confermabile, D15);
  - `CLAUDE.md`: Stato (piano 009), ADR 007 e 013, tabella Comandi (`confirm-deletions`), riga INV-9 con il file di test ora esistente (testo delle invarianti invariato);
  - `README.md`: domande sull'archivio e citazioni.
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  .\run.ps1 eval-rag
  uv run --project services/core python tests/security/check_secrets.py
  uv run --project services/core python tests/security/check_image_pins.py
  git diff --stat main -- services/anonymizer
  git status
  ```

## Criteri di accettazione

- [x] Decisioni D1–D24 registrate, ADR 013 accettata prima del passo 1, struttura di ADR 007 approvata; esito del passo 1 nel Log.
- [x] `.\run.ps1 test` verde (ruff, format, `mypy --strict`, pytest di core e anonymizer); `git diff --stat main -- services/anonymizer` vuoto.
- [x] `.\run.ps1 test-security` verde con e senza stack, compreso `test_egress.ps1`, e i test dei piani 003–008 **senza modifiche** che li indeboliscano.
- [x] T-36: `POST /rag/confirm-deletions` solo admin (401/403 coperti), vincolato a `expected_count`, valido solo con `mass_deletion_paused`; `.\run.ps1 confirm-deletions` chiede di digitare il numero e stampa solo conteggi; `state.db` v1 migra a v2 senza perdita (test con fixture v1).
- [x] INV-8: il filtro di accesso è invocato in entrambe le ricerche di ogni domanda, con l'utente della richiesta, ed è nel predicato pre-filtrato insieme ai filtri cliente/fascicolo (`test_rag_permissions.py`).
- [x] INV-9: `tests/integration/test_citations.py` esiste e passa: nessuna citazione mostrata senza brano recuperato corrispondente, in streaming e non, con citazioni inventate e malformate.
- [x] F-46: sotto soglia risposta "non trovato" senza chiamata di generazione (test con spia).
- [x] INV-11 e INV-1: `test_fail_closed_core.py` esteso passa con il fornitore reale; nessun percorso o nome di file nel payload, nel registro e nei log (`test_mapping_leak_core.py`).
- [x] `llw.db` v1 migra a v2 con `drafts.sources_enc` cifrata e catena del registro ancora verificabile; registro delle colonne aggiornato e verificato.
- [x] INV-5: `test_logs_no_pii_rag.py` esteso passa (domanda, filtri, percorsi, brani mai nei log).
- [x] `eval-rag` riporta recall@5, MRR, `not_found_accuracy`, `false_not_found_rate`, `citation_validity` (= 1,0), `citation_accuracy` per dev e holdout, v1 e v2; i gate di ADR 007 sono verdi; l'unico gate rosso ammesso è `page_accuracy` (T-33, D20).
- [x] ADR 007 accettata con i numeri misurati e `thresholds.json` coerente.
- [x] Benchmark NF-12 nel Log; esito rispetto agli 8 s annotato (rispettato, oppure voce DEBT con decisione dell'owner).
- [x] T-37 chiusa senza indebolire `test_egress.ps1`.
- [x] Smoke del passo 18 verde; prova nel browser dell'owner registrata (2026-12-10; problemi emersi rinviati al piano 010: DEBT T-38, T-49, T-51, T-52).
- [x] `docker compose config --quiet` ok; nessun nuovo servizio, rete, porta, segreto, immagine o dipendenza (`test_networks.py`, `test_secrets.py`, `check_image_pins.py`, `uv lock --check`).
- [x] TRD, ADR 007 e 013, `operations.md`, `DEBT.md`, `README.md`, Stato di `CLAUDE.md` aggiornati.

## Rischi e invarianti toccate

Invarianti:
- **INV-8** (completata qui): il retrieval della chat usa le funzioni pre-filtrate del piano 008; i filtri utente entrano nello stesso predicato; il nuovo endpoint admin è sotto `make_admin_router`.
- **INV-9** (implementata qui): verifica meccanica degli identificativi, sostituzione in streaming, `test_citations.py`.
- **INV-11 e INV-1**: i brani reali entrano nel percorso cloud esistente (una sola chiamata all'anonymizer, anteprima, impronta, approvazione); nessun nuovo percorso verso litellm.
- **INV-4**: le fonti della bozza (con percorsi) sono cifrate e restano fuori dal payload.
- **INV-5**: nuovi eventi di log con soli conteggi; domanda, filtri e percorsi trattati come contenuto.
- **INV-2, INV-3, INV-6, INV-7, INV-10**: non toccate (nessuna rete, segreto, immagine o modello nuovo; `ChunkReader` non scrive; dati di prova sintetici). `test_egress.ps1` cambia solo nella selezione del container (D21).

Rischi:
- **R1. Qualità del retrieval sul corpus sintetico.** La baseline del piano 008 dà recall@5 densa 0,0 e FTS 0,44: gli atti sintetici sono quasi identici e le domande chiedono importi e numeri. La fusione può non raggiungere 0,85 (NF-11). Mitigazione: misura onesta, gold set v2 solo per aggiunta (D18), decisione dell'owner al passo 16 (reranker D2, contesto nell'embedding D22, DEBT). Nessuna soglia si abbassa per far passare il gate.
- **R2. Soglia di pertinenza poco discriminante.** Con documenti simili la similarità densa è alta anche per domande senza risposta: il "non trovato" può fallire. Mitigazione: regola mista densa + full-text (D3), taratura sul dev, prompt che chiede di dire quando i brani non bastano, avviso "nessuna citazione verificabile".
- **R3. Lettore e scrittore LanceDB in processi distinti** (R9 del piano 008). Mitigazione: passo 1 bloccante, test con due processi, lettore senza scritture.
- **R4. Migrazioni di `llw.db` e `state.db` sui dati reali dell'owner.** Un errore rende illeggibili bozze e registro o ferma il worker. Mitigazione: migrazioni incrementali in una transazione, fixture v1, verifica della catena dopo la migrazione; prima del primo avvio con il nuovo core, copia dei volumi `core-data` e `rag-index` (procedura in `operations.md`, nessun comando nuovo).
- **R5. Conferma delle cancellazioni.** Un comando che rimuove brani può essere usato con l'archivio staccato. Mitigazione: valido solo con `mass_deletion_paused`, vincolato al numero mostrato, numero da digitare, effetto annullabile con `reindex` (a costo di tempo).
- **R6. Latenza su CPU.** Embedding della domanda, due ricerche e un prompt con 6 brani (~3.000 token) su CPU possono superare gli 8 s di NF-12, peggio durante l'indicizzazione (Ollama condiviso). Mitigazione: misura (D23), budget del contesto, `TOP_K` tarabile; nessun blocco del merge.
- **R7. Il modello locale non cita o cita male.** I modelli 7–9B seguono male il formato `[Sn]`. Mitigazione: prompt fisso, filtro tollerante a `[S1, S2]`, avviso esplicito, `citation_accuracy` misurata.
- **R8. Query full-text ostili** (sintassi del parser di LanceDB) che sollevano eccezioni con il testo dentro. Mitigazione: bonifica e test (passi 1 e 6).
- **R9. Percorsi dei file nelle risposte e nell'anteprima.** I percorsi contengono nomi di clienti: sono mostrati all'utente (tutti vedono tutto, ADR 009) e restano nella cronologia di Open WebUI, come già il testo originale (T-21). Mai nel payload cloud né nei log.
- **R10. Etichette `[Sn]` e anonymizer.** Se il modello NER trattasse `[S1]` come entità, la bozza cambierebbe le etichette. Mitigazione: prova con l'anonymizer reale (passo 12); in caso contrario si cambia formato di etichetta, non l'anonymizer.

## Domande aperte / ADR necessarie

### Decisioni dell'owner (D1–D24, con raccomandazione)

- **D1. Ricerca ibrida.**
  - **A) [raccomandata]** RRF scritto da noi in `rag/retrieve.py` sopra `search_dense` e `search_text` (già pre-filtrate e coperte da test INV-8), 30 candidati per lista, `rrf_k = 60`: trasparente, deterministico, testabile a mano;
  - B) ricerca ibrida nativa di LanceDB (`query_type="hybrid"` con `RRFReranker`): meno codice, ma il comportamento del pre-filtro sulle due parti va dimostrato (passo 1) e la fusione è meno controllabile.
- **D2. Reranker — [OWNER: nuovo modello].** Il TRD §2.6 prevede `bge-reranker-v2-m3` su CPU, "default acceso sulla fascia consigliata".
  - **A) [raccomandata]** nessun modello in questo piano: protocollo `Reranker` con `NoopReranker`, `RERANK_ENABLED=true` rifiutato dalla configurazione; il TRD si aggiorna tramite ADR 013; la decisione si riprende al passo 16 con i numeri. Motivo: il modello (circa 568 milioni di parametri, alcuni GB di pesi secondo la scheda, da verificare) andrebbe caricato nel processo dell'API, che oggi condivide il `mem_limit` di 4g del core con il worker (picco misurato 3,7 GiB): servirebbe alzare il limite, includere i pesi nell'immagine con SHA-256 e misurare la latenza su CPU, che da sola può superare gli 8 s di NF-12;
  - B) `bge-reranker-v2-m3` nel core con PyTorch CPU già presente (licenza dichiarata Apache-2.0, da verificare al passo 1), pesi nell'immagine, `mem_limit` del core più alto: richiede decisione su memoria e immagine;
  - C) un cross-encoder multilingue più piccolo (licenza e qualità sull'italiano da verificare caso per caso; alcuni candidati noti hanno licenze non commerciali e sono esclusi).
- **D3. Soglia di pertinenza.** **Raccomandata:** "non trovato" se nessun candidato denso supera `relevance_min_similarity` (coseno) **e** la ricerca full-text non restituisce nulla; il valore si tara sul dev (passo 15) con il vincolo `false_not_found_rate` ≤ 5%. Alternative: soglia sul punteggio RRF (dipende solo dai ranghi, non misura la pertinenza); lasciare decidere al modello (contraddice F-46: "senza chiamare il modello").
- **D4. `TOP_K` e budget.** **Raccomandata:** `TOP_K=6` (TRD), budget di 12.000 caratteri di brani, almeno un brano; tarati sul dev. Alternativa: solo `TOP_K` (prompt di lunghezza variabile, latenza imprevedibile su CPU).
- **D5. Domanda e storico.** **Raccomandata:** retrieval sull'ultimo messaggio dell'utente; al modello il prompt fisso, i brani e l'ultimo messaggio, senza storico né messaggi `system` del client (citazioni verificabili, prompt corto su CPU). Alternative: ultimi N turni nel prompt (le citazioni dei turni precedenti non sono più verificabili); riformulazione della domanda con il modello (una chiamata in più, latenza).
- **D6. Filtri F-47.** **Raccomandata:** sintassi `[cliente=…] [fascicolo=…]` di ADR 005; confronto senza maiuscole/minuscole per sottostringa (il filtro restringe, non protegge: un risultato in più è innocuo; "Rossi" trova `Rossi Mario 12`); avviso se il filtro non trova documenti. Alternative: uguaglianza esatta (l'utente deve scrivere il nome della cartella); elenco dei clienti suggerito (richiede una Filter Function, fuori perimetro).
- **D7. Formato delle citazioni.** **Raccomandata:** nel testo `[1]`, `[2]` (numerati in ordine di comparsa); in coda "Fonti" con percorso relativo e `pag. 3` / `pagg. 3-4` per i PDF, `sezione «…», par. 12` per i DOCX; i percorsi non entrano mai nel prompt del modello. Alternativa: riferimento completo nel testo al posto di `[Sn]` (testo pesante, come scritto nel TRD: l'ADR 013 aggiorna la formulazione).
- **D8. Verifica.** **Raccomandata:** verifica meccanica (ogni `Sn` deve essere un brano fornito per quella domanda) come gate e come INV-9; sovrapposizione lessicale frase ↔ brano solo come metrica informativa. Alternativa: rimuovere anche le citazioni con poca sovrapposizione (rischio di rimuovere citazioni corrette su parafrasi).
- **D9. `GET /rag/source/{chunk_id}`.** **Raccomandata:** rinviato. Il core non ha porte, quindi il browser non lo può chiamare; servirebbe una Action. Le fonti in coda bastano per "individuabili" (F-44); domanda per i clienti in DEBT. Alternativa: implementarlo ora (route con utente e pre-filtro) senza un client che lo usi.
- **D10. Archivio in modalità cloud — [OWNER: cambio visibile agli utenti].**
  - **A) [raccomandata]** nuovo modello virtuale `archivio-cloud-anonimizzato`; `studio-cloud-anonimizzato` resta senza archivio (nessun brano esce se l'utente non lo chiede esplicitamente);
  - B) marcatore nel messaggio (`[archivio]`) con il modello cloud esistente (facile da dimenticare);
  - C) retrieval sempre in modalità cloud (più dati in uscita del necessario, anche se ogni brano passa dall'anteprima).
- **D11. Fonti della bozza cloud — [OWNER: dati cifrati e migrazione].**
  - **A) [raccomandata]** colonna `drafts.sources_enc` (AES-GCM come le altre, ADR 003) con la fotografia `Sn → chunk_id, percorso, pagina o sezione` presa alla creazione della bozza, cancellata con il payload; migrazione di `llw.db` da v1 a v2;
  - B) salvare solo i `chunk_id` in chiaro e risolvere la provenienza dall'indice all'approvazione (nessuna colonna cifrata, ma se il documento è stato reindicizzato nel frattempo la citazione non è più verificabile e viene rimossa).
- **D12. Fonti nell'anteprima.** **Raccomandata:** legenda locale "S1 → percorso, pag. 3" sempre mostrata (l'avvocato vede quali documenti stanno uscendo), fuori dal payload e dall'impronta, come la legenda dei pseudonimi. Alternativa: legenda governata da `PREVIEW_LEGEND`.
- **D13. Guasti del retrieval.** **Raccomandata:** errore esplicito in italiano, nessuna risposta a memoria, nessun ripiego solo full-text quando l'embedding non è disponibile; in cloud nessuna bozza. Alternativa: ripiego full-text con avviso (risposte meno pertinenti, comportamento meno prevedibile).
- **D14. Lettura dell'indice.** **Raccomandata:** `ChunkReader` in sola lettura nel processo dell'API, ultima versione a ogni domanda (o con un intervallo minimo, secondo il costo misurato al passo 1), rifiuto se il meta dell'indice non coincide con modello, digest e chunker attesi. Alternativa: chiedere al worker via `state.db` (IPC, latenza).
- **D15. Conferma delle cancellazioni (T-36; il principio è già deciso dall'owner, qui i dettagli).** **Raccomandata:** `POST /rag/confirm-deletions` con `{"expected_count": n}` uguale a `pending_deletions` di `/rag/status`; valido solo con `mass_deletion_paused` (con `archive_unavailable` mai: un disco staccato non si conferma); la conferma vale per un solo giro e il worker la applica solo se il numero dei documenti spariti in quel giro coincide; `.\run.ps1 confirm-deletions` mostra il numero e chiede di digitarlo. Alternative: conferma senza numero (rischio di confermare una situazione diversa da quella vista); opzione per saltare la domanda (comoda negli script, più rischiosa).
- **D16. Migrazioni di `state.db`.** **Raccomandata:** v1 → v2 incrementale in una transazione (`ALTER TABLE`, nuova tabella), nessuna ricostruzione. Alternativa: ricostruire lo stato e l'indice (ore di indicizzazione presso lo studio).
- **D17. `eval-rag` e generazione.** **Raccomandata:** retrieval, "non trovato" e latenza a ogni esecuzione; citazioni con il modello locale solo con `LLW_EVAL_GENERATE=1` (decine di minuti su CPU), obbligatorie per la baseline e quando cambiano prompt, `LOCAL_MODEL` o parametri del retrieval; riuso del volume di prova con `LLW_EVAL_REUSE_INDEX=1` se manifest, chunker e digest coincidono. Alternativa: generazione sempre (eval-rag oltre un'ora).
- **D18. Gold set — [OWNER: cambia il metro di misura].** **Raccomandata:** v2 come aggiunta (parafrasi, domande con filtro, numeri, domande senza risposta "quasi pertinenti"), stessa regola dev/holdout, v1 invariato e misurato a parte. Alternativa: solo v1 (le domande sono quasi tutte "quale somma per la fattura n. …": misura un caso solo).
- **D19. ADR 007 — [OWNER].** **Raccomandata:** struttura nella bozza sotto: gate di non regressione rispetto alla baseline con tolleranza di **una domanda** (1/n per split, per non bloccare su un singolo caso instabile) per recall@5, MRR, `not_found_accuracy`, `false_not_found_rate`, `citation_accuracy`; `citation_validity` = 1,0 assoluto; i gate di ingestione del piano 008 restano; gli obiettivi di NF-11 (0,85, 100%) restano obiettivi non bloccanti finché non c'è una misura su dati reali (DEBT T-31); l'holdout si misura una volta per taratura. Alternative: tolleranza 0 (fallisce per un caso singolo su 36 domande); gate assoluti a 0,85 (`eval-rag` rosso finché il corpus sintetico non lo permette).
- **D20. `eval-rag` rosso per T-33 — [OWNER].** **Raccomandata:** nessun cambiamento alla decisione del piano 008 (exit 1 finché `page_accuracy` < 1); il report stampa l'esito di ogni gate, e questo piano si accetta sui gate di retrieval verdi e sulla non regressione degli altri. Alternative: correggere T-33 qui (`create_orphan_clusters=False`, cambia i brani e ricostruisce l'indice: fuori perimetro); separare `eval-rag` in due comandi.
- **D21. DEBT T-37.** **Raccomandata:** incluso (passo 17): filtro `oneoff=False` ed errore esplicito con più container, etichetta propria per i container di prova e pulizia all'avvio. Alternativa: lasciarlo in DEBT.
- **D22. Contesto del documento nell'embedding — [OWNER].** Premettere al testo da indicizzare tipo di atto, cliente e fascicolo potrebbe aiutare molto la ricerca densa sul corpus sintetico, ma cambia il chunker (`CHUNKER_VERSION`) e ricostruisce tutto l'indice dell'owner, e i nomi dei clienti finirebbero nel testo indicizzato. **Raccomandata:** non in questo piano; esperimento solo se al passo 16 la recall è lontana dall'obiettivo, con un piano dedicato.
- **D23. NF-12.** **Raccomandata:** misura al passo 15; se oltre 8 s non blocca il merge: voce DEBT e decisione dell'owner (meno brani, modello più piccolo, GPU).
- **D24. Log.** **Raccomandata:** nuovi campi `retrieval_ms`, `passages`, `citations_valid`, `citations_removed`, `filters` (numero), esito `not_found`; mai domanda, valori dei filtri, percorsi, punteggi per documento.

### ADR aperte (007 e 008)

- **ADR 007** (soglie di qualità RAG e tolleranza di regressione): si chiude in questo piano in due tempi. Al passo 0 l'owner approva la struttura (bozza sotto); al passo 16 il planner la completa con i numeri del passo 15 e l'owner la accetta.
- **ADR 008** (archivio su NAS): resta aperta, nessun cambiamento.

### Escalation (WORKFLOW §7)

- Nuovo servizio, rete, porta, segreto, immagine, dipendenza: **nessuno** (con D2-A).
- Dati e schema: nuova colonna cifrata e migrazione di `llw.db` (D11); migrazione di `state.db` (D16).
- Nuovo endpoint admin che rimuove brani (D15); nuovo modello virtuale (D10).
- Test di sicurezza modificato: `test_egress.ps1` (D21), solo selezione del container, nessun controllo tolto.
- Invarianti: implementate INV-8 (percorso della chat), INV-9, INV-11 (brani reali); nessuna modifica al testo delle invarianti.

### Bozza ADR 013 (da `docs/adr/_template.md`)

```markdown
# 013 — Retrieval, citazioni verificate e archivio in modalità cloud

Stato: Proposta
Data: 2026-12-09

## Contesto

La fase 7 rende reale `archivio-locale` sull'indice del piano 008 (ADR 006, 012). Il TRD §2.6
prevedeva ricerca ibrida, reranking con `bge-reranker-v2-m3`, soglia di pertinenza e citazioni
`[Sn]` sostituite con file e pagina. Restavano da decidere: come fondere le due ricerche, se
introdurre il reranker (nuovo modello, memoria del core già vicina ai 4 GB), come dire "non
trovato", come mostrare le citazioni, come attivare l'archivio in modalità cloud e dove tenere le
fonti di una bozza, come leggere l'indice dal processo dell'API mentre il worker scrive, e come
confermare le cancellazioni sospese dalla guardia (DEBT T-36).

## Decisione

1. Ricerca ibrida: ricerca densa (bge-m3) e full-text italiana, ciascuna con il pre-filtro di
   accesso e i filtri cliente/fascicolo nella query (INV-8), fuse con Reciprocal Rank Fusion
   (k = 60) nel core (D1). Nessun ripiego se una delle due non è disponibile (D13).
2. Nessun reranker in questa fase: interfaccia predisposta, `RERANK_ENABLED` non attivabile;
   il TRD §2.6 punto 4 è sospeso fino a una nuova decisione con le misure (D2).
3. "Non trovato" senza chiamare il modello se nessun brano denso supera la soglia di similarità
   e la ricerca full-text non trova nulla; soglia tarata sul dev (D3). `TOP_K` 6 e budget del
   contesto in caratteri (D4). Al modello: prompt fisso, brani, ultimo messaggio (D5).
4. Filtri `[cliente=…] [fascicolo=…]` nel messaggio, per sottostringa senza maiuscole (D6).
5. Citazioni: il modello cita `[Sn]`; il core accetta solo identificativi di brani forniti per
   quella domanda, li numera `[1]…[n]` e aggiunge le "Fonti" (percorso e pagina per i PDF,
   sezione e paragrafo per i DOCX); le altre sono rimosse e segnalate; senza citazioni valide
   la risposta riceve un avviso (D7, D8, INV-9). I percorsi non entrano mai nel prompt né nel
   payload cloud. `GET /rag/source` è rinviato (D9).
6. Modalità cloud con archivio tramite il modello `archivio-cloud-anonimizzato` (D10): brani
   etichettati `[Sn]` pseudonimizzati con la domanda in una sola chiamata, anteprima con legenda
   locale delle fonti fuori dall'impronta (D12), fonti della bozza cifrate in
   `drafts.sources_enc` (ADR 003, D11), citazioni risolte in locale dopo la ri-identificazione.
7. L'API legge l'indice con un lettore che non scrive e rifiuta un indice costruito con un altro
   modello, digest o chunker (D14).
8. Conferma delle cancellazioni: endpoint admin vincolato al numero di documenti spariti
   mostrato in `/rag/status`, valido solo con `mass_deletion_paused`, una sola volta (D15).

## Alternative considerate

- Ricerca ibrida nativa di LanceDB: fusione meno controllabile, pre-filtro da dimostrare.
- `bge-reranker-v2-m3` subito: memoria e latenza su CPU non compatibili con il limite attuale del
  core senza misure.
- Soglia sul punteggio RRF: non misura la pertinenza.
- Storico della conversazione nel prompt: citazioni dei turni precedenti non verificabili.
- Archivio sempre attivo in modalità cloud: più dati in uscita del necessario.
- Solo `chunk_id` nella bozza: citazioni perse se il documento cambia prima dell'approvazione.
- Conferma delle cancellazioni senza numero atteso: si potrebbe confermare un disco staccato.

## Conseguenze

- `llw.db` passa alla versione 2 (`drafts.sources_enc`) e `state.db` alla versione 2
  (`deletion_confirmations`, `pending_deletions`): migrazioni incrementali, backup consigliato
  prima dell'aggiornamento.
- Gli utenti vedono un quarto modello. Le risposte dall'archivio mostrano percorsi che possono
  contenere nomi di clienti (tutti vedono tutto, ADR 009); mai nei log né nel payload cloud.
- La qualità del retrieval senza reranker dipende dalla fusione; i gate sono in ADR 007.

## Invarianti/requisiti toccati

INV-1, INV-4, INV-5, INV-8, INV-9, INV-11; F-43, F-44, F-45, F-46, F-47, F-49, F-50, NF-11,
NF-12; TRD §2.1, §2.6, §4.1b, §4.2, §5, §7; ADR 003, 005, 006, 007, 009, 011, 012.
```

### Bozza ADR 007 (struttura da approvare al passo 0; numeri al passo 16)

```markdown
# 007 — Soglie di qualità del RAG e tolleranza di regressione

Stato: Proposta
Data: 2026-12-09 (numeri: <data del passo 16>)

## Contesto

NF-11 chiede il brano corretto tra i primi 5 nell'85% dei casi e il 100% delle citazioni
mostrate riconducibili a un brano recuperato, "soglie da confermare dopo la prima misura". Il
piano 008 ha misurato l'ingestione (gate di copertura, pagina, `low_text`) e un retrieval solo
denso informativo; il piano 009 misura ricerca ibrida, "non trovato" e citazioni sul corpus
sintetico (204 file, gold set v1 e v2, dev e holdout). Il corpus sintetico sovrastima alcune
metriche e ne sottostima altre (atti molto simili tra loro).

## Decisione

1. Gate assoluti: `citation_validity` = 1,0 (INV-9); gate di ingestione del piano 008 invariati
   (`page_accuracy` 1,0, `chunk_coverage` 0,95, `low_text_flagged` 1,0).
2. Gate di non regressione rispetto a `eval/rag/baseline.json`, per split e versione del gold
   set, con tolleranza di una domanda (1/n): recall@5 = <dev>, MRR = <dev>,
   `not_found_accuracy` = <dev>, `false_not_found_rate` = <dev> (non può salire),
   `citation_accuracy` = <dev, con generazione>.
3. Obiettivi non bloccanti: recall@5 ≥ 0,85 (NF-11), `not_found_accuracy` ≥ <x>; diventano gate
   dopo una misura su dati reali presso uno studio (DEBT T-31).
4. Informative: recall@5 e MRR solo densi e solo full-text, `doc_recall_at_10`,
   sovrapposizione lessicale delle citazioni, latenze.
5. L'holdout si misura una volta per ogni taratura; la baseline si aggiorna solo con un piano
   approvato e mai al ribasso senza decisione dell'owner.

## Alternative considerate

- Tolleranza 0: un caso instabile su 36 domande blocca ogni modifica.
- Gate assoluti a 0,85 subito: `eval-rag` rosso per un limite del corpus, non del codice.

## Conseguenze

- `eval/rag/thresholds.json` riflette questa ADR; WORKFLOW §5 ("non peggiora oltre la tolleranza
  dell'ADR 007") diventa verificabile.

## Invarianti/requisiti toccati

INV-9; NF-11, NF-12; TRD §7; WORKFLOW §4, §5.
```

### Domande aperte (non bloccanti per l'approvazione)

1. Il `LOCAL_MODEL` attuale dell'owner (non letto dal `.env`) segue il formato `[Sn]`? Lo dirà la misura del passo 15; se no, D23 e un cambio di modello sono decisioni separate.
2. Le citazioni per sezione e paragrafo dei DOCX bastano agli avvocati (DEBT F-26)? Da chiedere ai clienti; il formato di D7 è facile da cambiare.
3. Servono citazioni cliccabili (D9)? Da chiedere ai clienti.
4. Un archivio svuotato davvero (zero file) resta `archive_unavailable` e non si conferma (D15): basta documentarlo, o serve un secondo comando?

## Log di implementazione

### Approvazione (2026-12-09)

L'owner ha approvato tutte le opzioni raccomandate D1–D24, la bozza di ADR 013 (accettata) e la struttura della bozza di ADR 007 (i numeri si accettano al passo 16). Scelte confermate esplicitamente: D2-A (nessun reranker in questo piano, decisione ripresa al passo 16 con le misure) e D10-A (nuovo modello `archivio-cloud-anonimizzato`; `studio-cloud-anonimizzato` resta senza archivio). Restano i punti di STOP dei passi 1 e 16.

### Passo 0 (implementer, 2026-12-09)

ADR 013 archiviata come `docs/adr/013-retrieval-e-citazioni.md` (Accettata, commit 1c842d8). ADR 007 non esiste come file: resta in bozza in questo piano (struttura approvata), il file nasce al passo 16.

### Passo 1: verifica di LanceDB, Ollama e artefatti (2026-12-09)

Scratch fuori dal repository, `lancedb==0.42.1`, indice di prova da 1.200 brani (vettori casuali a 1024 dimensioni, FTS italiano). **Esito: le ipotesi reggono, si prosegue.**

1. **Lettore e scrittore in processi distinti.** Il lettore (due modalità: `db.open_table` a ogni ricerca e `table.checkout_latest()`) ha eseguito 422 coppie di ricerche (densa + FTS, pre-filtro `(true)`) mentre lo scrittore faceva 12 cicli di `merge_insert` (con `when_not_matched_by_source_delete`), 4 `create_index(FTS, replace=True)`, 3 `optimize(cleanup_older_than=0)` (il caso peggiore, con avviso della libreria sui lettori concorrenti) e una `delete`. Zero eccezioni, zero brani duplicati nei risultati. Costo della riapertura: mediana 0,8 ms (max 6 ms); `checkout_latest` mediana 0,5 ms. Decisione di implementazione: il `ChunkReader` riapre la tabella (o fa `checkout_latest`) a ogni domanda, senza intervallo minimo; una ricerca che fallisce diventa `SearchFailedError` e l'utente può riprovare.
2. **Query FTS ostili.** `art. 1453 c.c.`, `"`, `:`, `(`, `)`, `*`, `?`, `AND`, `-`, `n. 907/2026`, stringa vuota, 2.000 caratteri, `fattura AND`, `"fattura`, `a:b`, `title:foo`, `[`, `{`, `\`, NUL, `MARKER-ZZ9 (`: **nessuna solleva eccezioni** (0 risultati per i soli simboli e le stop word). Quindi nessuna eccezione con il testo della query in questa versione; la bonifica resta comunque (rimozione dei caratteri di controllo e dei simboli di sintassi, limite di lunghezza, `SearchFailedError` senza testo come difesa per versioni future). Tokenizzazione: `907/2026` si spezza in `907` e `2026` (la ricerca per `907` da sola non trova nulla nell'indice di prova perché il testo ha `n. <doc>/2026` con altri numeri; `2026` e `1453` trovano); l'operatore predefinito è OR, quindi `n. 907/2026` trova anche brani con il solo `2026`.
3. **LIKE nel pre-filtro.** `lower(cliente) LIKE '%rossi%'` funziona in `search(vec).where(..., prefilter=True)` e in `search(q, query_type="fts").where(..., prefilter=True)` (densa 15 ms a freddo, 3-4 ms poi; FTS 1-2,5 ms su 1.200 righe). `ESCAPE` è supportato **solo con il carattere barra rovesciata** (`ESCAPE '!'` solleva errore): `%rossi\_%` non trova "Rossi Mario" (il `_` è letterale), `\%` e `\_` funzionano. Decisione: predicato `lower(col) LIKE '%<valore>%' ESCAPE '\'` con `\`, `%`, `_` del valore resi letterali, `'` raddoppiato; i caratteri di controllo e le barre rovesciate si scartano dal valore a monte (un `\\` non è affidabile). `' OR 1=1 --` come valore non cambia il predicato (nessun risultato extra). `NULL` ha la semantica SQL attesa (`lower(NULL)` non corrisponde).
4. **Punteggi.** Ricerca densa con `metric("cosine")`: campo `_distance` (0 = identico; il vettore di un brano contro sé stesso dà 1,2e-7); similarità = `1 - _distance`. FTS: campo `_score` (BM25, più alto = migliore; 0,3-4,3 sull'indice di prova). Su vettori casuali la similarità è ~0,78: la soglia va tarata sul corpus reale (passo 15).
5. **Ricerca ibrida nativa** (`query_type="hybrid"` + `RRFReranker(K=60)` + `where(..., prefilter=True)` con LIKE): funziona e restituisce `_relevance_score`, ma la fusione è opaca; si resta su D1-A (RRF nostro) come deciso.
6. **Ollama sul PC dell'owner** (stack attivo, nessun volume toccato; misura con un client httpx lanciato in `docker exec` nel container `core`): `/api/embed` di una domanda con `bge-m3:567m`: 2,85 s a freddo (modello da caricare), poi 35-38 ms a caldo; con `qwen3:1.7b` (LOCAL_MODEL dell'owner) **e** bge-m3 caricati insieme (`OLLAMA_MAX_LOADED_MODELS=2`) l'embedding resta a 36-48 ms. `/api/tags` 1 ms. Misura con il worker in indicizzazione: rinviata al benchmark del passo 15.
7. Non applicabile (D2-A, nessun reranker).

### Passi 2-14 (implementer, 2026-12-10)

Un commit per passo (passo 9: 2c49fe9, 10: 6da6fd8, 11: c073f50, 12: d8d215d, 13: b9b48d4, 14: 3155254; passi 2-8 gia nel log di git). Verifiche dopo ogni passo: `ruff format/check`, `mypy --strict`, `pytest` del core. Alla chiusura del passo 12: core 730 passati e 2 saltati; `tests/security` + `test_citations`: 342 passati, 29 saltati (marcatori docker/runtime). Passo 14: `eval/rag/tests` + test del core, 135 passati; `tests/security/test_run_ps1_static.py` ok.

Deviazioni e dettagli non previsti dal piano:

- `StateDB.get_index_meta` apre una connessione sqlite propria e breve (il lettore gira in thread di `asyncio.to_thread`).
- `chat/placeholder.py` rimosso; i test segnaposto di `test_chat_completions.py` riscritti sul comportamento reale (503 `rag_index_missing`, nessuna chiamata a Ollama).
- Nuovi codici di errore: `rag_index_missing`, `rag_index_busy`, `rag_embed_not_ready`, `rag_search_failed`; nuovi campi di log `retrieval_ms`, `citations_valid`, `citations_removed`, `filters`.
- `LazyRetrieval` (service.py) apre `StateDB` e `ChunkReader` in modo pigro e non crea nulla se l'indice manca; `ChunkReader.exists` aggiunto perche solo `index.py` puo nominare LanceDB (test AST).
- Avviso singolare/plurale per le citazioni rimosse (`removed_warning`); `strip_labels` aggiunto al passo 12 per il turno assistente salvato.
- Helper di test aggiunti: `make_passage` e `FakeRetrieval` in `tests/fakes.py`, `retrieval=` in `helpers_cloud.make_app`, `Env(retrieval=)` nell'harness di sicurezza.
- Passo 13: lo scenario e2e in `tests/integration/test_cloud_flow.py` e scritto e compila, **ma non e stato eseguito**: richiede di ricostruire e ricreare il container `core` con lo stack di prova e il corpus sintetico indicizzato (serve l'ok dell'owner).
- Passo 14: `CitationFilter.shown_labels` aggiunto (etichette valide in ordine, ripetizioni incluse); nel gold v2 `parafrasi` 6/3, `numero` 3/2, `filtro` 4/2, `quasi_pertinente` 5/3 (dev/holdout), unanswerable 5 su 18 (dev) e 3 su 10 (holdout); soglie provvisorie in `thresholds.json` (`gates_v2`, `ceilings_v2`, `gates_v2_generated`) da confermare al passo 15; i baseline v2 non esistono ancora.
- Passo 15 e 16 **non eseguiti**: `eval-rag` usa l'immagine `llw-core:local` (da ricostruire con il nuovo `eval_cli`), richiede lo stack attivo con bge-m3 e `LOCAL_MODEL`, e tocca lo stack dell'owner.

### Passi 12-15: esecuzione sul PC dell'owner (2026-12-10)

Autorizzazione dell'owner (via coordinatore): backup dei volumi, ricostruzione e ricreazione del solo `core`, passo 15. Backup in `exports/` (ignorata da git): `backup-llw_core-data-20261210-1316.tar` (122.880 byte) e `backup-llw_rag-index-20261210-1316.tar` (1.136.640 byte). Volume webui non toccato, nessun `down -v`.

- **Migrazione llw.db v1 -> v2**: riuscita (`user_version` 2, colonna `drafts.sources_enc` presente, tabelle intatte). Il core e healthy.
- **Problema trovato sullo stack dell'owner**: il `.env` dell'owner imposta `RERANK_ENABLED` a un valore vero (il container lo riceveva come `1`), che la nuova validazione rifiuta (D2): il worker di indicizzazione moriva in ciclo (`rag_settings_invalid`, check `rerank_enabled`). Non ho letto ne modificato `.env`: ho ricreato il core con `RERANK_ENABLED=0` nell'ambiente della shell (la variabile di shell ha la precedenza). **Finche l'owner non mette `RERANK_ENABLED=0` in `.env`, `.\run.ps1 up` senza quell'override fallisce.** Nello stesso `.env` `RELEVANCE_THRESHOLD=0.45` sovrascrive il default tarato (0.54).
- **Gate**: `.\run.ps1 test` 731 passati e 2 saltati (core), 325 (anonymizer), ruff e mypy puliti; `.\run.ps1 test-security` con lo stack attivo: 24 test di runtime passati, `test_egress` conforme. Lo scenario e2e del passo 13 NON e stato eseguito: richiede l'override di litellm con `config.test.yaml` e senza egress (`compose.test-cloud.yml`), che ricrea litellm e ferma l'anonymizer sullo stack dell'owner.
- **Dense recall@5 = 0,0 non e un bug.** Verifiche nel volume di prova: autorecupero dei brani (coseno 1,0, primo risultato = il brano stesso), modello e digest coincidono, la ricerca densa trova il documento giusto in 77% dei casi entro 10, il campo `_distance` e corretto. Causa: il corpus sintetico e fatto di documenti quasi identici dallo stesso modello; la domanda si distingue solo per numero di fattura e cognome, e bge-m3 non separa i numeri (similarita 0,53-0,65 per qualsiasi coppia). Inoltre RRF premia i brani presenti in entrambe le liste (rumore denso) sopra un primo risultato testuale isolato: con 30 candidati il rango 1 testuale finiva all'11 posto.
- **Deviazione da D3** (decisione dell'owner da confermare al passo 16): "qualsiasi risultato testuale" rendeva impossibile "non trovato" (la ricerca testuale con OR restituisce sempre qualcosa; `not_found_accuracy` = 0,0). Nuova variabile `RELEVANCE_TEXT_MIN_SCORE` (0 = regola D3). Taratura solo sul dev (griglia: candidati 6/10/15/20/30, TOP_K 4/6/8, similarita 0,45-0,56, punteggio testuale 0/6/8/9; vincolo `false_not_found_rate` <= 5%): candidati 6, TOP_K 6, similarita 0,54, punteggio BM25 7,0. Sul dev le domande senza risposta semplici hanno similarita <= 0,526 e BM25 massimo 4,57; le domande con risposta BM25 >= 9,87. Il punteggio BM25 dipende dalla dimensione del corpus: va riverificato su archivi molto diversi. Le domande "quasi pertinenti" (stessa parte e stesso tipo di atto, numero inesistente, BM25 12-20) **non** si possono respingere con soglie: tocca al modello dire "non risulta" (prompt fisso); per questo `not_found_accuracy` v2 e solo informativa e il gate e sul gold v1.
- `LLW_EVAL_REUSE_INDEX=1` aggiunto a `run.ps1` (non cancella il volume `rag-eval`); `LLW_EVAL_GENERATE=1` passa `LOCAL_MODEL` (solo il nome) al contenitore di misura.
- Holdout misurato **una sola volta**, dopo la taratura, senza aprirne i contenuti e senza ritarare; baseline v1 e v2 di dev e holdout in `eval/rag/baseline.json`.
- Benchmark NF-12: la latenza di recupero (embedding della domanda + ricerche + fusione, 1.484 brani) e misurata da `eval_cli` e vale p50 62-71 ms e p95 77-94 ms su dev e holdout (v1 e v2). Scheda macchina: AMD Ryzen 7 H 255 (16 thread), 26 GB RAM, Radeon 780M (senza GPU per Ollama), Windows 11, Docker Desktop. Lo script autonomo `benchmarks/rag_retrieval.py` non e stato scritto: la misura sta in `eval_cli`.

### Passo 16: decisioni dell'owner (2026-12-10)

1. **Deviazione da D3 accettata**: `RELEVANCE_TEXT_MIN_SCORE` = 7,0, `retrieval_candidates` 6, `TOP_K` 6, `RELEVANCE_THRESHOLD` 0,54. I numeri del passo 15 sono la baseline di ADR 007 per l'MVP. **D2-A confermata**: nessun reranker. ADR 007 scritta come file (`docs/adr/007-soglie-qualita-rag.md`, Accettata); `thresholds.json` allineato (non regressione con tolleranza di una domanda su recall, MRR, `not_found_accuracy`, `false_not_found_rate`, `citation_accuracy`).
2. **Nuove voci DEBT**: rimisura su documenti reali (T-38), domande "quasi pertinenti" senza "non trovato" (T-39), estensione di T-33 ai rossi dell'holdout v1 (`chunk_coverage` e `page_accuracy` 0,9167).
3. **`.env`**: l'owner ha dichiarato di averlo corretto (`RERANK_ENABLED=0`, `RELEVANCE_THRESHOLD=0.54`, `RELEVANCE_TEXT_MIN_SCORE=7.0`). Ricreato il core senza override: `RELEVANCE_THRESHOLD` e `RELEVANCE_TEXT_MIN_SCORE` arrivano ai nuovi valori, ma `docker compose config` risolve ancora `RERANK_ENABLED=1` (la variabile non e nell'ambiente della shell; l'`mtime` di `.env` e 2026-11-10): il worker moriva in ciclo (`rag_settings_invalid`). Ripristinato lo stato sano ricreando il core con `RERANK_ENABLED=0` nella shell. Da verificare dall'owner (righe duplicate o file non salvato).
4. **Scenario e2e del passo 13** con l'override di test (litellm solo sulla rete `llw_llm`, verificato; chiave sintetica in un file fuori da `secrets/`): `test_cloud_flow_with_mock_provider` **passa** sullo stack reale con `llw.db` v2. `test_archive_cloud_flow_with_mock_provider` **fallisce con 503** (indice dell'archivio dell'owner assente/non pronto): richiede lo stack che indicizza il corpus sintetico (`ARCHIVE_PATH` sul corpus), cosa che inquinerebbe l'indice reale dell'owner. Non eseguito per questo motivo; resta da fare in un progetto Compose isolato (DEBT). Dopo la prova: `.\run.ps1 up`, stack sano, litellm di nuovo su `llw_egress` e `llw_llm`.

### Passi 17-19 e gate finali (2026-12-10)

- **Passo 17 (T-37)**: `Get-Id` di `test_egress.ps1` filtra `oneoff=False` e segnala come errore piu di un container per servizio (nessuna scelta a caso; un container fermo resta una violazione); gli smoke RAG usano l'etichetta `llw.test=rag-smoke` e rimuovono i residui all'avvio (`remove_smoke_leftovers`). Commit ccb8500. `test_egress.ps1`: conforme.
- **Passo 18**: `tests/integration/test_rag_retrieval_smoke.py` (container isolato, cinque documenti del dev, bge-m3 e `LOCAL_MODEL` reali): tre domande con risposta, una con filtro, una senza risposta (`not_found`); le etichette della risposta generata sono tutte tra i brani recuperati; nessun percorso o testo nei log. Insieme a `test_rag_ingest.py`: 3 passati in 235 s. Commit 222228c. **La prova manuale nel browser resta all'owner** (domanda con citazioni, senza risposta, con `[cliente=...]`, e una su `archivio-cloud-anonimizzato`).
- **Passo 19**: TRD (2.1, 2.6, 4.1b, 5, 7, 9), `operations.md` (sezione "Domande sull'archivio"), `DEBT.md` (T-36 e T-37 chiuse, T-33 esteso all'holdout, nuove T-38..T-47), `CLAUDE.md`, `README.md`. Commit 338cdcc. `check_secrets.py` e `check_image_pins.py` senza segnalazioni; nessuna modifica a `services/anonymizer`.
- **Gate finali** (stack attivo, core ricreato con `RERANK_ENABLED=0` nella shell finche il `.env` dell'owner non e corretto): `.\run.ps1 test` core 735 passati e 2 saltati, anonymizer 325 passati, ruff e mypy puliti; `.\run.ps1 test-security` 336 passati e 29 saltati (statici e unit), 24 di runtime passati, `test_egress.ps1` conforme.
- **Non eseguito**: `test_archive_cloud_flow_with_mock_provider` (T-47); `eval-rag` completo dopo la taratura (la baseline viene dalle esecuzioni del passo 15, che escono con 1 per `page_accuracy` e `chunk_coverage`, T-33).
- Il `.env` dell'owner e stato corretto (`RERANK_ENABLED=0`) il 2026-12-10: non serve piu l'override nella shell.

## Esito review

### Round 1 (reviewer, 2026-12-10): CHANGES REQUESTED

Core: 735 passati, 2 saltati; test di sicurezza mirati 94 passati. Input ostili propri su CitationFilter e su LanceDB.

1. ALTA, INV-9, rag/citations.py:23: forme numeriche diverse da [n] singolo ([1, 1], [2-3], [1,2], [ 3 ], [^3], ［3］) passano come testo e sembrano citazioni verificate, anche nel cloud (approve.py:136-139). Rimuoverle e contarle; test in test_rag_citations.py e test_citations.py, in streaming e non.
2. MEDIA, INV-9 in streaming, citations.py:93 e 153-162: un gruppo di etichette oltre MAX_HELD (32) esce grezzo ([S7, ..., S14]) senza rimozione né avviso; diverge dal non streaming. Scartarlo e contarlo; test di equivalenza tra blocco unico e streaming.
3. BASSA, approve.py:136: con lo snapshot delle fonti vuoto o illeggibile il filtro non viene applicato (contro il docstring di archive_context.py:81). Filtrare sempre le bozze d'archivio.
4. BASSA, cloud/drafts.py:35: _LABEL_IN_TEXT non blocca [S1, S3]; in archivio-locale nessun controllo sui marcatori dentro i brani. Allineare a _CITATION e neutralizzare in locale.
5. BASSA, rag/index.py:105 e query_filters.py:43: [cliente=\] diventa LIKE '%%' e non filtra niente, senza avviso. Rifiutare il valore.
6. INFORMATIVO: un brano può far scrivere al modello una falsa sezione "Fonti:" con un file inventato; intestazione non imitabile oppure voce DEBT.

Verificati senza rilievi: escape dei filtri LIKE e FTS, pre-filtro INV-8, percorso INV-1/INV-11 (con copertura con fornitori finti adeguata nonostante T-47), cifratura e purge di sources_enc, migrazioni llw.db e state.db, confirm-deletions solo admin.
Aperti per la DoD: prova nel browser dell'owner.

#### Risposta dell'implementer al round 1 (2026-12-10)

Test scritti prima delle correzioni (51 rossi, poi verdi). Commit 11dceb7 (punto 5) e 561e660 (punti 1-4 e 6).

1. **Fatto.** Una sola grammatica in `rag/citations.py` (`MARKER_GROUP`, `contains_marker`, `neutralize_markers`): ogni gruppo tra parentesi quadre, ASCII o a larghezza piena, di cifre, `S`, `^`, spazi e `, ; - –` con almeno una cifra; i gruppi di sole etichette valide si rinumerano, gli altri si rimuovono e si contano. Vale per streaming, blocco unico, approvazione cloud e controllo dei brani. Test: equivalenza parametrizzata blocco unico/un carattere alla volta su `[1, 1]`, `[2-3]`, `[1,2]`, `[ 3 ]`, `[3 ]`, `[^3]`, `［3］`, `[S7, ..., S14]`, gruppi lunghi di etichette valide (fino a 400); `test_citations.py` in streaming e non. Effetto collaterale voluto: `[ S1 ]` e ora un marcatore rimosso, e `[2020]` o `[3]` in una domanda/brano in modalita cloud con archivio bloccano la bozza.
2. **Fatto.** Nessuna emissione grezza di un gruppo valido ancora aperto: `MAX_HELD` e ora 4096 (oltre, il gruppo non e un marcatore in tutte le modalita).
3. **Fatto.** Le bozze d'archivio (`sources_enc` non NULL) sono sempre filtrate, anche con snapshot vuoto o illeggibile (test con `[]` e testo non JSON).
4. **Fatto.** Cloud: `contains_marker` blocca ogni forma (`ANON_BLOCKED`); locale: `build_context_message` neutralizza i marcatori dentro i brani (parentesi tonde).
5. **Fatto.** `[cliente=\]` e rifiutato con `WARNING_BAD_VALUE`; l'indice solleva `ValueError` invece di costruire `LIKE '%%'` (il caso del test del lettore che documentava il match-all e stato sostituito dal test del rifiuto).
6. **Fatto.** L'intestazione diventa `Fonti verificate dal sistema:`; test, TRD, operations e ADR 013 aggiornati; nuova voce DEBT T-48 sul rischio residuo.

### Round 2 (reviewer, 2026-12-10): CHANGES REQUESTED

Core: 776 passati, 2 saltati; ruff e mypy --strict puliti. Input ostili propri (circa 35, blocco unico e streaming carattere per carattere) su CitationFilter, contains_marker, neutralize_markers e parse_question.

Punti del round 1: tutti corretti, senza regressioni. 1) grammatica unica: [1, 1], [2-3], [1,2], [ 3 ], [^3], ［3］, [S１], [3]], [[3] rimossi e contati, equivalenza blocco/streaming verificata; 2) hold limitato a 4096 (massimo misurato 4001), oltre è testo in entrambe le modalità; 3) bozze d'archivio sempre filtrate (anche "[]" e non JSON); 4) cloud bloccato, locale neutralizzato; 5) [cliente=\] e varianti con spazi o caratteri di controllo rifiutati; 6) intestazione "Fonti verificate dal sistema:" e T-48 (nota: l'intestazione è una stringa pubblica, "più difficile da imitare" più che "non imitabile"). Nessun test indebolito: il caso match-all di test_rag_reader è sostituito correttamente dal test del rifiuto.

1. MEDIA, bloccante, rag/citations.py:35-37: MARKER_GROUP ha costo quadratico (lookahead [^\]］]*\d per ogni "["). "["*40000 circa 8,5 s per chiamata; "[1 "*30000 (90 kB) 5,9 s in contains_marker. In archivio-cloud drafts.py:95 la esegue in modo sincrono sulla domanda prima del limite 413 dell'anonymizer: una richiesta autenticata blocca il loop del core per tutti. Implementare contains_marker/neutralize_markers/strip_labels con lo stesso scanner (_next_open/_scan_group, lineare e limitato da MAX_GROUP) e aggiungere un test di regressione con limite di tempo (200k caratteri sotto 1 s).
2. BASSA, citations.py:30 e 42-43: restano visibili come citazioni [​3], [3­], [⁠3], [1﻿], [2‐3], [2—3], [2−3], \[3\], [**3**], &#91;3&#93;, [1 e 2], [3, p. 4], [S1, pag. 3], "[1"+4100 spazi+"]". Servono un output insolito o un brano ostile. Trattare i caratteri Cf e U+00AD come caratteri del gruppo, tutti i trattini Pd e U+2212 come separatori, e "\" prima della parentesi come parte del marcatore; il resto in DEBT.
3. BASSA, citations.py:36 contro 43: \d contro isdigit() e MAX_GROUP solo nello scanner; [³], [¹], [①] sono rimossi in uscita ma non neutralizzati né bloccati. Direzione sicura; si risolve con il punto 1.
4. BASSA/INFORMATIVO, citations.py:184-200: [S1](http://x) diventa [1](http://x), cioè un numero di citazione verificata che punta a un URL scelto dal modello. Separare il "(" che segue oppure voce DEBT.
5. INFORMATIVO, citations.py:135-136: ogni feed riscansiona l'hold (fino a 4096 caratteri); 20k caratteri patologici un carattere alla volta in 3,1 s. Limitato, nessuna azione.

Effetto collaterale (non bloccante): in archivio-cloud un [3] o [2020] nella domanda o in un brano blocca tutta la bozza (ANON_BLOCKED, messaggio generico), mentre in locale viene neutralizzato. La neutralizzazione di domanda e brani prima di SEPARATOR.join (drafts.py:93-96) è sicura: l'anonymizer gira comunque su tutto (INV-1, INV-11); anteprima, payload e payload_sha256 sono calcolati dopo sullo stesso testo, quindi l'hash approvato resta coerente; la tabella non è coinvolta (INV-4); [] diventa () solo su gruppi senza lettere, quindi non nascono pseudonimi né si toccano le etichette [Sn] aggiunte dopo. Raccomandata, con contains_marker come asserzione successiva; altrimenti voce DEBT.

Secondo CHANGES REQUESTED consecutivo: escalation all'owner (WORKFLOW §7). Unico punto bloccante: il punto 1.
Aperti per la DoD: prova nel browser dell'owner.

#### Decisione dell'owner (2026-12-10): round 3 limitato

L'owner ha autorizzato un round 3 limitato a: (a) punti 1 e 3 (scanner lineare ovunque, test di regressione temporale, limite alla lunghezza della domanda in archivio-cloud); (b) parte economica del punto 2 (caratteri Cf e U+00AD nel gruppo, trattini Pd e U+2212 come separatori, `\` prima della parentesi; il resto in DEBT); (c) punto 4 (separatore prima di `(` dopo una citazione); (d) neutralizzazione di domanda e brani prima di `SEPARATOR.join` in archivio-cloud, con `contains_marker` come asserzione successiva; (e) correzione di T-48 ("più difficile da imitare"). Nient'altro.

#### Risposta dell'implementer al round 2 / round 3 (2026-12-10)

Test scritti prima (25 rossi, poi verdi). Commit e6876f1 (a, b, c) e f5a1e5e (d).

- **a. Fatto.** `contains_marker`, `neutralize_markers` e `strip_labels` usano lo stesso scanner del filtro (`_OPENER`, `_scan_group`, `_groups`): lineare e limitato da `MAX_GROUP` (4096) ovunque; tolta la regex quadratica. Test di regressione temporale (sotto 1 s) su `"["*200_000`, `"[1 "*70_000`, `"["+"1 "*100_000`, `"\\["*100_000` e un gruppo con 4100 spazi, per le tre funzioni e per il filtro in blocco unico. In archivio-cloud la domanda e limitata a 20.000 caratteri (`ARCHIVE_QUESTION_MAX_CHARS`, sotto i 60.000 dell'anonymizer che contiene anche i brani) con `anon_text_too_large` (413) prima di qualunque scansione o ricerca; due controlli: `chat/cloud.py` e `DraftService.create`.
- **b. Fatto.** Cf e U+00AD nel gruppo, tutti i trattini Pd e U+2212 come separatori, `\\` davanti a `[` o `]` parte del marcatore (anche un `\\` finale tenuto in streaming); `isdigit()` ovunque (`[³]`, `[①]` rimossi, neutralizzati e rilevati). Test di equivalenza blocco/un carattere alla volta su 14 casi. Le forme residue (Markdown, entita HTML, parole italiane dentro le parentesi, spazi oltre 4096) sono in DEBT T-48, che dice ora "più difficile da imitare".
- **c. Fatto.** Dopo una citazione verificata, un `(` immediato riceve uno spazio (anche tra chunk e dopo gruppi rimossi): niente link Markdown su un numero verificato.
- **d. Fatto.** In archivio-cloud i marcatori di domanda e brani sono neutralizzati prima di `SEPARATOR.join`; `contains_marker` resta come asserzione a valle (fail-closed, test con la neutralizzazione disattivata). Una bozza con `[3]` e `[2020]` nella domanda e in un brano ora si crea: l'anteprima mostra `(3)` e `(2020)`, il payload non ha `[3]`, le etichette `[S1]`/`[S2]` sono intatte, `[PERSONA_1]` non e alterato, l'approvazione con l'hash passa (200).
- **e. Fatto** (T-48).
- **Gate round 3** (core ricreato senza override, `.env` corretto: `RELEVANCE_TEXT_MIN_SCORE` 7.0, `RELEVANCE_THRESHOLD` 0.54, `RERANK_ENABLED` 0; worker senza cicli): `.\run.ps1 test` core 808 passati e 2 saltati, anonymizer 325 passati, ruff e mypy --strict puliti; `.\run.ps1 test-security` 336 passati e 29 saltati (statici), 24 passati (runtime), `test_egress.ps1` OK. Aperto per la DoD: solo la prova nel browser dell'owner.

### Round 3 (reviewer, limitato, 2026-12-10): APPROVED

Perimetro: solo il diff 7e78617..HEAD (e6876f1, f5a1e5e, 0e09260, 49fada2), punti a–e della decisione dell'owner. Core: 808 passati, 2 saltati (pytest rieseguito dal reviewer).

Verifiche con input propri:
- a) Scanner lineare ovunque, regex quadratica rimossa. Circa 210.000 caratteri patologici (aperture ripetute, normali e a larghezza piena, `\[`, `[1 `, gruppi da 4094 cifre o da 4094 caratteri Cf, `[S1](` ripetuto, input misti): al massimo 0,12 s per funzione e 0,22 s per il filtro in blocco. Test temporali presenti.
- b) Cf, U+00AD, trattini Pd, U+2212, `\` davanti alla parentesi e isdigit sono gestiti in un solo punto. Le forme residue sono in DEBT T-48.
- Equivalenza blocco/streaming: fuzz di 60.000 stringhe (blocco, un carattere alla volta, pezzi casuali), 0 differenze. Dopo neutralize_markers non resta alcun marcatore.
- c) "(" dopo una citazione verificata separato, anche tra chunk e dopo gruppi rimossi.
- d) Neutralizzazione prima di SEPARATOR.join e dell'anonymizer. Pseudonimi `[TIPO_n]`, etichette `[Sn]` (aggiunte dopo) e SEPARATOR non vengono alterati. Anteprima, payload e hash calcolati sullo stesso testo, approvazione a 200. INV-1, INV-4 e INV-11 rispettate. contains_marker resta come asserzione fail-closed ed è testato (neutralizzazione disattivata: 503 anon_blocked, nessuna richiesta all'anonymizer né a litellm). Il 413 arriva prima di ogni scansione e ricerca (retrieval.calls == []).
- e) T-48 corretta.
- Nessun test indebolito: i vecchi test di blocco sono diventati test di neutralizzazione con asserzioni più forti; il blocco sul separatore resta.

Note non bloccanti:
1. BASSA, citations.py:219-222: la correzione (c) si aggira con una definizione di riferimento Markdown. `[S1]: http://x` a inizio riga diventa `[1]: http://x` e rende `[1]` un link all'URL del modello. Trattare ":" come "(" oppure aggiungere una voce in DEBT T-48.
2. BASSA, già presente prima del round 3, citations.py:252-254 e 107-115: un gruppo rimosso dentro un altro lascia una citazione falsa visibile (`[7[S9]]` diventa `[7]`, senza fonte ma con avvisi). Anche strip_labels può generare marcatori (`[[3]3]` diventa `[3]`). Aggiungere la forma annidata in DEBT T-48.
3. INFORMATIVO (punto 5 del round 2): l'hold in streaming ha costo quadratico entro 4096 caratteri. Caso peggiore circa 0,2 s ogni 4 kB con chunk da 4 caratteri, 0,85 s un carattere alla volta. Limitato, nessuna azione.

Aperto per la DoD: prova nel browser dell'owner.

### Prova nel browser dell'owner (2026-12-10)

Documenti propri dell'owner in archive-default: 32 PDF/DOCX indicizzati; eml, txt e csv saltati perché non supportati (DEBT T-32).

- **archivio-locale**: il recupero trova i documenti giusti, ma la domanda "pratica <cliente>" dà "non trovato". Diagnosi con soli punteggi: BM25 massimo 3,44 contro la soglia 7,0, denso 0,49 contro 0,54, con 93 brani contro i 1.484 del corpus sintetico. Conferma T-38: le soglie dipendono dalla dimensione dell'archivio.
- Una risposta locale con `citations_valid` 0 e `citations_removed` 2: da indagare (formato delle citazioni del modello locale). Nuova voce DEBT T-49.
- **archivio-cloud-anonimizzato**: bozza, anteprima e approvazione OK. Primo tentativo 401 da Anthropic: chiave non valida nel `.env` dell'owner, corretta. Dopo, `cloud_send` ok e voce nel registro. `run.ps1 up` non ricrea litellm quando cambia il file della chiave: nuova voce DEBT T-50.
- La risposta del cloud è salvata nel messaggio (in coda all'anteprima, dopo "---"), ma l'owner non la vede in Open WebUI. Con l'archivio l'anteprima è lunga, circa 7.000 caratteri, con 3 blocchi `<details>`. Nuova voce DEBT T-51: mostrare la risposta cloud come messaggio separato o comprimere l'anteprima; l'owner l'ha confermata come passo del piano 010.
- Richiesta dell'owner per il piano 010 (DEBT T-52): riconoscere la pratica dal nome delle cartelle (a ogni livello dell'albero) e restringere la ricerca alla sottocartella con il suo sotto-albero, mantenendola nella conversazione. Soglie indipendenti dalla dimensione dell'archivio. Supporto eventuale a eml/txt.

Esito: accettato dall'owner, con i problemi rinviati al piano 010. Stato del piano: CHIUSO.
