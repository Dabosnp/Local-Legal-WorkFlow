# CLAUDE.md — Regole fisse per Claude Code

Regole operative del progetto "AI privata per lo studio legale". Il cosa è in [docs/PRD.md](docs/PRD.md), il come in [docs/TRD.md](docs/TRD.md), il processo in [docs/WORKFLOW.md](docs/WORKFLOW.md).

## Regole fisse

- Non leggere né stampare `.env` o `secrets/`: contengono chiavi reali.
- Nessun dato reale di clienti nel repository (INV-7).
- Mai disattivare, saltare o indebolire un test per far passare i gate (WORKFLOW §7).
- L'implementer non parte su piani che non siano in stato APPROVATO.
- Si lavora su branch `feat/NNN-…` o `fix/…`, con un commit per passo del piano.
- Regole di escalation: vale WORKFLOW §7 (invarianti, licenze, porte/reti/segreti, test di sicurezza poco chiari, doppio `CHANGES REQUESTED`).
- Nessun servizio si aggiunge o si accorpa senza ADR (intestazione del TRD).
- La chiave Anthropic sta solo nel container `litellm`, tramite secret file (ADR 002). Mai `env_file: .env`.
- Dopo ogni aggiornamento di Docker Desktop rieseguire `bash tests/security/spike_egress.sh` (ADR 004).
- Niente `git add -A` o `git add .` alla cieca: aggiungere i file per nome e controllare `git status`.

## Convenzioni (TRD §8)

- Codice, identificatori e commenti in inglese; testi per l'utente in italiano.
- `uv` con lockfile e hash; `ruff`, `mypy --strict`, `pytest`.
- Log JSON strutturati: solo ID, conteggi, durate ed esiti. Mai contenuti.
- Nuova dipendenza o immagine: licenza verificata (Apache 2.0, MIT o BSD; altrimenti chiedere) e versione fissata.

## Invarianti tecniche (TRD §3.3)

| ID | Invariante | Test |
|---|---|---|
| INV-1 | Nessun invio al cloud senza: pseudonimizzazione riuscita, bozza, approvazione, hash coerente | `tests/security/test_fail_closed.py`, `tests/security/test_fail_closed_core.py` |
| INV-2 | Solo `litellm` e `webui` hanno una rete con accesso a internet; `core`, `anonymizer` e `ollama` non lo hanno (tranne `models-pull`). `webui` ha telemetria, aggiornamenti e download disattivati, verificati da test (ADR 004). `webui` non raggiunge `litellm` (rete `llm`) | `tests/security/test_egress.ps1` |
| INV-3 | Chiavi provider solo in `litellm` | `tests/security/test_secrets.py` |
| INV-4 | Tabella di corrispondenza mai nei log, nel registro, nel payload verso litellm | `tests/security/test_mapping_leak.py`, `tests/security/test_mapping_leak_core.py` |
| INV-5 | Nessun testo in chiaro nei log | `tests/security/test_logs_no_pii.py`, `tests/security/test_logs_no_pii_core.py` |
| INV-6 | Immagini fissate per versione/digest, mai `latest` | check in CI (`tests/security/check_image_pins.py`) |
| INV-7 | Nessun dato reale di clienti nel repository | review + scan (`tests/security/check_secrets.py`) |
| INV-8 | Il retrieval applica sempre il pre-filtro di accesso configurato nella query sull'indice, mai a posteriori; nell'MVP il filtro consente tutto (ADR 009). Gli endpoint amministrativi rispondono solo con chiave interna valida e ruolo admin Open WebUI | `tests/security/test_rag_permissions.py` (specifica in ADR 009) |
| INV-9 | Nessuna citazione mostrata senza brano recuperato corrispondente | `tests/integration/test_citations.py` (più `tests/test_rag_citations.py` del core) |
| INV-10 | L'archivio è montato read-only e il core non vi scrive | `tests/security/test_archive_readonly.py` |
| INV-11 | In modalità cloud nessun brano dell'archivio raggiunge litellm senza pseudonimizzazione e approvazione | `tests/security/test_fail_closed.py`, `tests/security/test_fail_closed_core.py` |

## Decisioni dell'owner per l'MVP

- Nessun permesso per fascicolo o per utente.
- Tutti gli utenti Open WebUI vedono tutto l'archivio.
- Gli endpoint amministrativi (`/rag/status`, `/rag/reindex`, `/audit/export`) sono "solo admin Open WebUI" (ADR 009).
- Provider cloud: Anthropic tramite LiteLLM.

## Comandi (`run.ps1`)

| Comando | Stato |
|---|---|
| `.\run.ps1 up` / `down` / `logs` | Implementati (`up`: segreti, build, init dei volumi, `--wait`; `down` senza `-v`) |
| `.\run.ps1 test` | Implementato (ruff, mypy, pytest sui servizi) |
| `.\run.ps1 test-security` | Implementato (statici e unit sempre; runtime e `test_egress.ps1` se lo stack è attivo) |
| `.\run.ps1 models-pull` | Implementato (scarica `LOCAL_MODEL` ed `EMBED_MODEL`; egress temporaneo per ollama) |
| `.\run.ps1 eval-anon` | Implementato (gold set sintetico, gate sulla recall) |
| `.\run.ps1 audit-export` | Implementato (CSV del registro degli invii cloud in `exports\`, solo admin) |
| `.\run.ps1 eval-rag` | Implementato (corpus sintetico, test, indicizzazione in un container usa-e-getta, metriche e gate; richiede lo stack attivo e `models-pull`; esce con 1 per decisione dell'owner finché `page_accuracy` resta sotto il gate, DEBT T-33) |
| `.\run.ps1 confirm-deletions` | Implementato (conferma le cancellazioni sospese da `mass_deletion_paused`; si digita il numero; solo admin) |
| `.\run.ps1 reindex` | Implementato (`-Path <sottocartella>` opzionale; stampa solo conteggi e stato del worker) |
| `.\run.ps1 backup` | stub |

## Mappa dei documenti

- [docs/PRD.md](docs/PRD.md): requisiti di prodotto.
- [docs/TRD.md](docs/TRD.md): requisiti tecnici.
- [docs/WORKFLOW.md](docs/WORKFLOW.md): processo di lavoro.
- [docs/adr/](docs/adr/): decisioni architetturali.
- [docs/plans/](docs/plans/): piani di lavoro.
- [docs/DEBT.md](docs/DEBT.md): debito e domande aperte, funzionali (per le interview con i clienti) e tecniche. Ogni nuova questione aperta va aggiunta qui.

## Stato

- Piano 001 (fondamenta del repository): CHIUSO (merge in main).
- Piano 002 (decisioni architetturali, fase 1): CHIUSO (merge in main).
- ADR accettate: 001 (Open WebUI come UI), 002 (LiteLLM e chiave Anthropic), 003 (cifratura applicativa), 004 (egress di webui accettato, 5 servizi), 005 (anteprima e filtri; prototipo eseguito nel piano 007), 006 (RAG nel core con LanceDB), 009 (nessun permesso per fascicolo nell'MVP), 010 (modello NER rizzo-pii, rischio di licenza accettato), 011 (flusso cloud: bozze, approvazione, registro tamper-evident), 012 (ingestione RAG: Docling, OCR Tesseract, worker supervisionato, stato SQLite, bge-m3 fissato), 007 (soglie di qualità RAG e tolleranza di regressione: baseline di `eval/rag/baseline.json`), 013 (retrieval ibrido, citazioni verificate, archivio in modalità cloud, nessun reranker).
- ADR aperte: 008.
- Licenze: [docs/licenses.md](docs/licenses.md).
- Piano 003 (infrastruttura Compose, fase 2): CHIUSO (merge in main).
- Piano 004 (chat locale e identità, fase 3): CHIUSO (merge in main).
- Piano 005 (anonymizer: gold set, eval-anon, regole deterministiche, fase 4a): CHIUSO (merge in main).
- Piano 006 (anonymizer, modello NER, fase 4b): CHIUSO (merge in main). Recall sotto NF-04 sugli holdout accettata con anteprima obbligatoria (DEBT T-15).
- Piano 007 (flusso cloud: bozze, anteprima, approvazione, registro, fase 5): CHIUSO (merge in main). Test nel browser dell'owner ok (2026-12-05).
- Piano 008 (ingestione RAG: scanner, Docling con OCR, chunking, bge-m3 fissato, indice LanceDB con pre-filtro, worker nel core, `/rag/status` e `/rag/reindex`, `eval-rag`, fase 6): CHIUSO (merge in main, round 3 APPROVED il 2026-12-09). `eval-rag` rosso per `page_accuracy` 0,9615 contro il gate 1,0 (DEBT T-33, accettato). L'indice esiste ma `archivio-locale` resta un segnaposto (il retrieval e le citazioni sono il piano successivo).
- Piano 009 (retrieval e citazioni verificate: ricerca ibrida con RRF e pre-filtro, soglia di pertinenza tarata, `archivio-locale` reale, `archivio-cloud-anonimizzato` con fonti cifrate in `llw.db` v2, `confirm-deletions`, gold set v2 ed `eval-rag` esteso, ADR 007 e 013, fase 7): CHIUSO (merge in main; prova nel browser dell'owner il 2026-12-10). `eval-rag` resta rosso per `page_accuracy`/`chunk_coverage` dell'ingestione (DEBT T-33, accettato). Le soglie di pertinenza vanno ritarate sui dati reali (DEBT T-38: con 93 brani una domanda "pratica <cliente>" dà "non trovato"); il piano 010 (POC su documenti reali: pratica dalle cartelle, ricerca ristretta al sotto-albero, risposta cloud visibile; DEBT T-49, T-50, T-51, T-52) è il prossimo passo.
- Servizi implementati: core con autenticazione con chiave interna, identità da header, /v1/models e /v1/chat/completions per studio-locale con prompt di sistema fisso e per archivio-locale con ricerca ibrida e citazioni verificate; modalità cloud reale: bozza cifrata in SQLite, anteprima, `POST /drafts/{id}/approve` come unico percorso verso litellm, registro con catena HMAC e `/audit/export` solo admin; anonymizer con regole deterministiche, modello NER (rizzo-pii, PyTorch CPU, 12 thread di default) e `/analyze` operativo (fail-closed: 503/504/500 senza modello o in errore); ingestione dell'archivio nel core (worker supervisionato, sola lettura su `/archive`, indice LanceDB nel volume `rag-index`, `/rag/status`, `/rag/reindex` e `/rag/confirm-deletions` solo admin); stack Compose a 5 servizi e 4 reti.
