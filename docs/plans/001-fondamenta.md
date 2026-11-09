# 001 — Fondamenta del repository

Stato: CHIUSO
Requisiti: F-30, F-31 (PRD) · Sezioni TRD: 3.3, 5, 6, 8
Criticità: normale
Branch: `feat/001-fondamenta`

## Obiettivo
Preparare il repository vuoto per il flusso di WORKFLOW.md: igiene di git, documentazione in `docs/`, regole fisse in `CLAUDE.md`, agenti di progetto, scheletro di TRD §6, toolchain Python verificabile, `run.ps1`, CI con i controlli statici delle invarianti e le prime due ADR.

## Perimetro
- **Incluso:** `.gitignore`; spostamento di PRD/TRD/WORKFLOW in `docs/`; `CLAUDE.md`; `.claude/agents/` (5 agenti); template di piano e ADR; scheletro delle cartelle di TRD §6; `.env.example`; progetti uv per `services/core` e `services/anonymizer`, con un solo test placeholder ciascuno; `run.ps1`; workflow GitHub Actions; controllo INV-6 e secret scan come script testabili con pytest; ADR 001 e 006; README.
- **Escluso:** `compose.yml` e `compose.gpu.yml` (nessun servizio Docker in questo piano); `config/litellm/config.yaml`; codice applicativo (FastAPI, RAG, anonymizer); dipendenze di runtime; test di sicurezza diversi da INV-6 e secret scan; implementazione reale di eval-anon, eval-rag, reindex, models-pull e backup; ADR 002–005, 007, 008, 009.

## Contesto
- Stato attuale: in root ci sono `PRD.md`, `TRD.md` e `WORKFLOW.md` (non tracciati), `README.md` (tracciato) e `.env` (non tracciato, **non va mai letto né aggiunto a git**). Non esiste `.gitignore`.
- Python 3.12 è già installato tramite uv. Shell di verifica: Git Bash su Windows. `run.ps1` deve girare su PowerShell 5.1.
- **Decisioni dell'owner da riportare:**
  - Nell'MVP non ci sono permessi per fascicolo o per utente: tutti gli utenti Open WebUI vedono tutto l'archivio.
  - Gli endpoint "solo titolare" (TRD §2.1: `/rag/status`, `/rag/reindex`; PRD F-22 e F-50) diventano "solo admin Open WebUI".
  - INV-8 va annotata "rivista da ADR 009 (fase 1)".
  - Provider cloud: Anthropic tramite LiteLLM.
- I link interni dei documenti diventano relativi a `docs/`. PRD, TRD e WORKFLOW si citano a vicenda come `PRD.md`, `TRD.md` e `WORKFLOW.md`, quindi quei link restano validi dopo lo spostamento. I riferimenti a `CLAUDE.md` invece vanno corretti.

## Passi
Un commit per passo, nell'ordine indicato. Tutti i comandi si lanciano da Git Bash nella root del repository.

1. **`.gitignore`** — file: `.gitignore`.
   - Voci: `.env`, `secrets/`, `.venv/`, `__pycache__/`, `*.pyc`, `.mypy_cache/`, `.ruff_cache/`, `.pytest_cache/`, `data/`, `volumes/`.
   - Le ultime due servono per i volumi e i dati locali. Aggiungere un commento: indice RAG, database e archivio non stanno mai nel repository (INV-7).
   - **Non** ignorare `.env.example`. Fare `git add .gitignore` esplicito: **mai** `git add -A` o `git add .` in questo passo.
   - Commit: `chore: add .gitignore`.
   - Test/verifica: `git check-ignore .env` stampa `.env` con exit 0; `git check-ignore secrets/x .venv/x __pycache__/x` restituisce exit 0; `git status --porcelain | grep -E '(^| )\.env$'` non stampa nulla.

2. **Documentazione in `docs/`** — file: `docs/PRD.md`, `docs/TRD.md`, `docs/WORKFLOW.md`, `docs/adr/.gitkeep`, `docs/plans/.gitkeep`, `docs/operations.md`.
   - I tre file non sono tracciati, quindi `git mv` non si applica: usare `mkdir -p docs && mv PRD.md TRD.md WORKFLOW.md docs/`, poi `git add docs/`.
   - Nei tre documenti correggere i riferimenti a `CLAUDE.md` in `../CLAUDE.md`, come link Markdown dove oggi c'è solo testo in backtick.
   - Lasciare invariati i link reciproci tra i tre documenti.
   - Nella sezione corrente aggiungere il piano stesso come `docs/plans/001-fondamenta.md`.
   - Scheletro di `docs/operations.md` con queste intestazioni vuote o "da completare": Installazione, Avvio e arresto, Aggiornamento e rollback, Backup e ripristino, Download dei modelli, Risoluzione problemi.
   - Commit: `docs: move PRD/TRD/WORKFLOW to docs/ and add skeleton`.
   - Verifica: `test -f docs/PRD.md && test -f docs/TRD.md && test -f docs/WORKFLOW.md && ! test -e PRD.md && ! test -e TRD.md && ! test -e WORKFLOW.md && test -d docs/adr && test -d docs/plans && test -f docs/operations.md && echo OK`.
   - Verifica: `grep -nE '\]\((PRD|TRD|WORKFLOW)\.md\)' docs/*.md` trova solo link a file che esistono in `docs/`.
   - Verifica: `grep -n 'CLAUDE.md' docs/*.md` mostra solo riferimenti relativi `../CLAUDE.md` (o testo senza link).

3. **`CLAUDE.md`** — file: `CLAUDE.md`. Sezioni:
   - **(a) Regole fisse.**
     - Non leggere né stampare `.env` o `secrets/`.
     - Nessun dato reale di clienti nel repository.
     - Mai disattivare, saltare o indebolire test (WORKFLOW §7).
     - L'implementer non parte su piani non APPROVATI.
     - Si lavora per branch `feat/NNN-…` o `fix/…`, un commit per passo.
     - Regole di escalation di WORKFLOW §7.
     - Nessun servizio si aggiunge o si accorpa senza ADR (TRD, intestazione).
   - **(b) Convenzioni**, copiate da TRD §8:
     - codice, identificatori e commenti in inglese; testi per l'utente in italiano;
     - uv con lockfile e hash, ruff, `mypy --strict`, pytest;
     - log JSON con soli ID, conteggi, durate ed esiti, mai contenuti;
     - licenze ammesse Apache 2.0, MIT o BSD (altrimenti chiedere) e versioni fissate.
   - **(c) Invarianti INV-1..INV-11**: tabella copiata da TRD §3.3 con il test associato. INV-8 riporta l'annotazione **"rivista da ADR 009 (fase 1)"**: nell'MVP non c'è filtro per fascicolo o utente.
   - **(d) Decisioni dell'owner per l'MVP:**
     - nessun permesso per fascicolo o utente;
     - tutti gli utenti Open WebUI vedono tutto l'archivio;
     - gli endpoint "solo titolare" diventano "solo admin Open WebUI";
     - provider cloud: Anthropic tramite LiteLLM.
   - **(e) Comandi:** i comandi di `run.ps1`, marcando come "stub" quelli non ancora implementati.
   - **(f) Mappa dei documenti:** `docs/PRD.md`, `docs/TRD.md`, `docs/WORKFLOW.md`, `docs/adr/`, `docs/plans/`.
   - **(g) Stato:** piano 001 in corso; ADR accettate nessuna (001 e 006 arrivano al passo 9); ADR 009 da scrivere; nessun servizio implementato.
   - Commit: `docs: add CLAUDE.md`.
   - Verifica: `for i in $(seq 1 11); do grep -q "INV-$i\b" CLAUDE.md || echo "manca INV-$i"; done` non stampa nulla.
   - Verifica: `grep -q 'rivista da ADR 009 (fase 1)' CLAUDE.md && grep -qi 'admin Open WebUI' CLAUDE.md && grep -q 'Anthropic' CLAUDE.md && grep -q '^## Stato' CLAUDE.md && echo OK`.

4. **Agenti di progetto e template** — file: `.claude/agents/planner.md`, `implementer.md`, `reviewer.md`, `python-optimizer.md`, `docker-optimizer.md`, `docs/plans/_template.md`, `docs/adr/_template.md`.
   - Ogni agente ha un frontmatter YAML con `name`, `description`, `tools` e `model`. I modelli seguono WORKFLOW §1: planner `opus`, implementer `sonnet`, reviewer `sonnet` (la nota sull'uso di Opus per modifiche critiche va nel testo), optimizer `inherit`.
   - **planner**
     - `tools: Read, Grep, Glob, Write`.
     - Nel prompt: scrive **solo** in `docs/plans/NNN-titolo.md` con il formato di WORKFLOW §4.
     - Si ferma con una bozza di ADR se la richiesta tocca un'invariante.
     - Legge prima `CLAUDE.md`, PRD e TRD.
   - **implementer**
     - `tools: Read, Grep, Glob, Edit, Write, Bash`.
     - Rifiuta piani non APPROVATI.
     - Lavora sul branch del piano, un commit per passo, e lancia i test dopo ogni passo.
     - Se il piano è sbagliato si ferma e lo segnala.
     - A fine lavoro compila il "Log di implementazione".
     - Non usa mai `git add -A` alla cieca e non tocca `.env`.
   - **reviewer**
     - `tools: Read, Grep, Glob, Bash`, con Bash limitato da istruzione a comandi di sola lettura (`git diff`, `git log`, `git show`, `git status`); nessuna modifica di file.
     - Controlla il diff contro piano, invarianti di `CLAUDE.md`, Definition of Done (WORKFLOW §5) e test.
     - Verdetto obbligatorio, uno tra `APPROVED`, `CHANGES REQUESTED` (problemi con file e riga) e `BLOCKED` (violazione di un'invariante o del perimetro).
     - Massimo 2 giri. Compila "Esito review".
   - **python-optimizer / docker-optimizer**
     - Solo lavori di prestazioni (WORKFLOW §6), mai nuove funzionalità.
     - Il piano deve contenere una misura di partenza; consegnano una tabella prima/dopo.
     - Seguono lo stesso flusso. Se esistono nella storia git (prima di `d84ad42`) si possono recuperare con `git show 20f74b9:.claude/agents/<nome>.md` e adattare. Esistenza non verificata.
   - **`docs/plans/_template.md`**: copia esatta del formato di WORKFLOW §4.
   - **`docs/adr/_template.md`**: Titolo `NNN — …`, Stato (Proposta | Accettata | Superata da NNN), Data, Contesto, Decisione, Alternative considerate, Conseguenze, Invarianti/requisiti toccati.
   - Commit: `chore: add project agents and templates`.
   - Verifica: `ls .claude/agents/{planner,implementer,reviewer,python-optimizer,docker-optimizer}.md && head -1 .claude/agents/*.md | grep -c '^---$'` restituisce 5.
   - Verifica: `grep -q 'APPROVED' .claude/agents/reviewer.md && grep -q 'CHANGES REQUESTED' .claude/agents/reviewer.md && grep -q 'BLOCKED' .claude/agents/reviewer.md && ! grep -qE '^tools:.*(Edit|Write)' .claude/agents/reviewer.md && grep -q 'docs/plans' .claude/agents/planner.md && echo OK`.

5. **Scheletro delle cartelle ed `.env.example`**
   - File `.gitkeep` in:
     - `services/core/rag/ingest/`, `services/core/rag/retrieve/`, `services/core/rag/citations/`
     - `services/anonymizer/`
     - `config/litellm/`, `config/openwebui/functions/`
     - `eval/anonymization/`, `eval/rag/`
     - `benchmarks/`
     - `tests/unit/`, `tests/integration/`, `tests/security/`
   - **`.env.example`**: commentato in italiano, raggruppato per sezioni (Generale, Cloud, Anonymizer, Registro, RAG, Segreti), con tutte le variabili di TRD §5:
     - `LOCAL_MODEL`, `USE_GPU`, `BIND_ADDRESS`
     - `CLOUD_PROVIDER`, `CLOUD_MODEL`
     - `ANON_TIMEOUT_S`, `AUDIT_DB_KEY_FILE`
     - `ARCHIVE_PATH`, `ARCHIVE_PATH_PATTERN`, `ARCHIVE_SCAN_INTERVAL_S`
     - `EMBED_MODEL`, `RERANK_ENABLED`, `TOP_K`, `RELEVANCE_THRESHOLD`, `INGEST_SCHEDULE`
     - più `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY`.
   - **Valori**: solo quelli presenti nel TRD:
     - `USE_GPU=0`, `BIND_ADDRESS=127.0.0.1`, `CLOUD_PROVIDER=anthropic`, `EMBED_MODEL=bge-m3`, `TOP_K=6`, `RERANK_ENABLED=1`, `ARCHIVE_PATH_PATTERN={cliente}/{fascicolo}/**`.
     - Dove il TRD non dà un valore (`LOCAL_MODEL`, `CLOUD_MODEL`, `ANON_TIMEOUT_S`, `ARCHIVE_SCAN_INTERVAL_S`, `RELEVANCE_THRESHOLD`, `INGEST_SCHEDULE`, `AUDIT_DB_KEY_FILE`, `ARCHIVE_PATH`): valore vuoto o segnaposto evidente con il commento `# DA DEFINIRE`. Nessun default inventato.
     - Chiavi fittizie **corte e non realistiche**, che non attivano il secret scan del passo 8: `ANTHROPIC_API_KEY=replace-me`, `LITELLM_MASTER_KEY=sk-change-me`.
     - Commento sulle chiavi: saranno passate **solo** a `litellm` (INV-3); il TRD §5 prevede a regime i segreti come file in `secrets/`.
   - Commit: `chore: add repository skeleton and .env.example`.
   - Verifica: `for d in services/core/rag/ingest services/core/rag/retrieve services/core/rag/citations services/anonymizer config/litellm config/openwebui/functions eval/anonymization eval/rag benchmarks tests/unit tests/integration tests/security; do test -d $d || echo "manca $d"; done` non stampa nulla.
   - Verifica: `for v in LOCAL_MODEL USE_GPU BIND_ADDRESS CLOUD_PROVIDER CLOUD_MODEL ANON_TIMEOUT_S AUDIT_DB_KEY_FILE ARCHIVE_PATH ARCHIVE_PATH_PATTERN ARCHIVE_SCAN_INTERVAL_S EMBED_MODEL RERANK_ENABLED TOP_K RELEVANCE_THRESHOLD INGEST_SCHEDULE ANTHROPIC_API_KEY LITELLM_MASTER_KEY; do grep -q "^$v=" .env.example || echo "manca $v"; done` non stampa nulla.
   - Verifica: `git check-ignore .env.example` restituisce exit 1, cioè il file non è ignorato.

6. **Toolchain uv per i due servizi**
   - File per ciascun servizio (`<svc>` = `core` e `anonymizer`): `services/<svc>/pyproject.toml`, `services/<svc>/.python-version` (contenuto `3.12`), `services/<svc>/uv.lock`, `services/<svc>/tests/test_placeholder.py`.
   - **`pyproject.toml`**:
     - `requires-python = ">=3.12,<3.13"`, nessuna dipendenza di runtime, `[tool.uv] package = false`.
     - `[dependency-groups] dev` con `ruff`, `mypy` e `pytest` a versioni **fissate con `==`** (licenze MIT, conformi a TRD §8).
     - `[tool.ruff]`: `target-version = "py312"`, `line-length` a scelta, selezione regole almeno `E`, `F`, `I`, `B`, `UP`.
     - `[tool.mypy]`: `strict = true`, `python_version = "3.12"`, `files = ["."]`, esclusione di `.venv`.
     - `[tool.pytest.ini_options]`: `testpaths = ["tests"]`.
   - **Test placeholder**: `def test_python_version() -> None: assert sys.version_info[:2] == (3, 12)`. Nessun modulo applicativo inventato.
   - Il lock si genera con `uv lock` (uv.lock contiene gli hash).
   - **Nota sul layout**: i test di ciascun servizio stanno in `services/<svc>/tests/`. La root `tests/` resta per integrazione e sicurezza, trasversali ai servizi.
   - Commit: `build: add uv toolchain for core and anonymizer`.
   - Verifica: `for s in core anonymizer; do (cd services/$s && uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest) || echo "FALLITO $s"; done` non stampa "FALLITO".

7. **`run.ps1`** — file: `run.ps1` (root), `tests/security/.gitkeep` (già presente).
   - **Compatibilità PowerShell 5.1:**
     - niente `&&`/`||` tra comandi, niente operatore ternario, niente `??`;
     - `param([Parameter(Position=0)][string]$Command)`, `$ErrorActionPreference = 'Stop'`;
     - salvare il file come **UTF-8 con BOM**, altrimenti PS 5.1 rovina gli accenti dei messaggi italiani.
   - **Comandi:**
     - `up`, `down`, `logs`: `docker compose` (con `-f compose.gpu.yml` aggiunto se `USE_GPU=1` in `.env`). Se `compose.yml` manca, messaggio chiaro in italiano ed exit 1. Leggere da `.env` solo `USE_GPU`, senza stamparne il contenuto.
     - `test`: per `services/core` e `services/anonymizer` esegue `uv sync --locked`, `uv run ruff check .`, `uv run mypy`, `uv run pytest`. Controlla `$LASTEXITCODE` dopo ogni comando, si ferma al primo errore e chiude con `exit` del codice non zero. Exit 0 se tutto passa.
     - `test-security`:
       - se `tests/security` non contiene `test_*.py`, stampa "Nessun test di sicurezza presente in tests/security." ed esce con 0;
       - altrimenti esegue `uv run --project services/core pytest tests/security` e propaga l'exit code.
     - `eval-anon`, `eval-rag`, `reindex`, `models-pull`, `backup`: `Write-Error`/`Write-Host` con "Comando '<nome>' non ancora implementato (vedi docs/plans)." ed `exit 1`.
     - Comando assente o sconosciuto: stampa l'elenco dei comandi ed `exit 1`.
   - Commit: `feat: add run.ps1 entry point`.
   - Verifica: `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 test; echo "exit=$?"` stampa `exit=0`.
   - Verifica: `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 test-security; echo "exit=$?"` stampa il messaggio "nessun test" ed `exit=0`.
   - Verifica: `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 backup; echo "exit=$?"` stampa `exit=1`.
   - Verifica: rompere temporaneamente il test placeholder in locale, **senza committare**, e controllare che `run.ps1 test` restituisca exit diverso da 0. Poi ripristinare con `git checkout -- services/core/tests/test_placeholder.py`.

8. **CI e controlli statici di sicurezza** — file: `tests/security/check_image_pins.py`, `tests/security/test_check_image_pins.py`, `tests/security/check_secrets.py`, `tests/security/test_check_secrets.py`, `.github/workflows/ci.yml`.
   - **`check_image_pins.py`** (INV-6):
     - funzione pura `find_violations(text: str) -> list[str]` più `main()` che scansiona i file `compose*.yml` in root;
     - ogni riga `image:` deve contenere `@sha256:` seguito da 64 caratteri esadecimali e non deve contenere `:latest`;
     - se non ci sono file compose, stampa un messaggio ed esce con 0;
     - exit 1 con elenco di file e riga in caso di violazione;
     - nessuna dipendenza esterna: regex su riga, niente PyYAML.
   - **`check_secrets.py`**:
     - scansiona i file restituiti da `git ls-files`, quindi `.env` è escluso perché ignorato;
     - pattern: `sk-ant-[A-Za-z0-9_\-]{20,}` e `sk-[A-Za-z0-9_\-]{20,}`;
     - salta i file binari ed esce con 1 se trova corrispondenze;
     - stampa solo file e riga, **mai il valore trovato**.
   - **Test pytest** per entrambi:
     - casi validi e non validi (`image: foo:latest`, `image: foo:1.2`, `image: foo@sha256:<64 hex>`, nessun file compose; una chiave finta lunga contro `sk-change-me`);
     - le stringhe "segrete" dei test vanno **costruite a runtime** (es. `"sk-" + "ant-" + "a" * 30`), altrimenti il test stesso fa scattare lo scanner.
   - **`.github/workflows/ci.yml`**:
     - trigger `push` e `pull_request`, job su `ubuntu-latest`, `astral-sh/setup-uv` a versione fissata;
     - matrix `[core, anonymizer]`: `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest`;
     - job `security`: `uv run --project services/core python tests/security/check_image_pins.py`, `uv run --project services/core python tests/security/check_secrets.py`, `uv run --project services/core pytest tests/security`;
     - lint e mypy degli script in `tests/security`, con le regole del core.
   - Commit: `ci: add GitHub Actions with lint, types, tests, INV-6 and secret scan`.
   - Verifica: `uv run --project services/core pytest tests/security`, poi `uv run --project services/core python tests/security/check_image_pins.py; echo "exit=$?"` (exit 0), poi `uv run --project services/core python tests/security/check_secrets.py; echo "exit=$?"` (exit 0 sul repository).
   - Verifica: `uv run --project services/core mypy --strict tests/security && uv run --project services/core ruff check tests/security`.
   - Verifica: `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 test-security; echo "exit=$?"` ora esegue i test e restituisce `exit=0`.
   - Verifica: dopo il push del branch, il workflow risulta verde su GitHub.

9. **ADR 001 e ADR 006** — file: `docs/adr/001-open-webui-come-ui.md`, `docs/adr/006-rag-nel-core-con-lancedb.md`.
   - Entrambe usano il template del passo 4, con Stato `Accettata`.
   - **ADR 001**:
     - Decisione: Open WebUI come UI rispetto a LibreChat (TRD §9).
     - Vincoli da TRD §1.1 e §2.5: strato sottile e sostituibile; unica connessione verso il core; RAG interno, web search e telemetria disattivati; branding non modificato (licenza); Action "Approva e invia" senza logica di sicurezza.
     - Conseguenza: gli "admin Open WebUI" sostituiscono il ruolo "titolare" per gli endpoint amministrativi (decisione dell'owner).
   - **ADR 006**:
     - Decisione: RAG in `services/core/rag/`, LanceDB embedded nel volume `rag-index` (dense + BM25), embedding `bge-m3` tramite Ollama.
     - Alternativa scartata: servizi separati Qdrant + ingest.
     - Conseguenze da TRD §2.6 e §5: nessun servizio aggiuntivo; backup come copia della cartella; chat ed embedding contendono la memoria di Ollama.
   - Solo contenuti presenti nel TRD: nessun nuovo requisito.
   - Aggiornare la sezione Stato di `CLAUDE.md`: ADR 001 e 006 accettate.
   - Commit: `docs: add ADR 001 and ADR 006`.
   - Verifica: `grep -l 'Accettata' docs/adr/001-*.md docs/adr/006-*.md | wc -l` restituisce 2.

10. **README** — file: `README.md`. Contenuti:
    - descrizione breve;
    - prerequisiti: Windows 10/11, Docker Desktop con WSL2, PowerShell 5.1, uv, Python 3.12 tramite uv;
    - avvio rapido: `cp .env.example .env` e compilazione, `.\run.ps1 test`;
    - elenco dei comandi di `run.ps1`, con quelli stub indicati come tali;
    - link a `docs/PRD.md`, `docs/TRD.md`, `docs/WORKFLOW.md`, `CLAUDE.md`, `docs/adr/` e `docs/operations.md`;
    - avviso: mai committare `.env`, `secrets/` o dati reali di clienti.
    - Commit: `docs: update README`.
    - Verifica: `for f in docs/PRD.md docs/TRD.md docs/WORKFLOW.md CLAUDE.md docs/operations.md; do grep -q "$f" README.md || echo "manca link $f"; done` non stampa nulla.

## Criteri di accettazione
- [x] `git check-ignore .env` stampa `.env`, e `git ls-files | grep -E '(^|/)\.env$'` è vuoto in ogni commit del branch (`git log -p --all -- .env` non stampa nulla).
- [x] La root non contiene più PRD.md, TRD.md e WORKFLOW.md, che sono in `docs/` con link funzionanti; `docs/adr/`, `docs/plans/` e `docs/operations.md` esistono.
- [x] `CLAUDE.md` contiene INV-1..INV-11; INV-8 è annotata "rivista da ADR 009 (fase 1)"; ci sono la decisione "solo admin Open WebUI", il provider Anthropic tramite LiteLLM e la sezione Stato.
- [x] Esistono i 5 agenti in `.claude/agents/` con frontmatter valido; il reviewer non ha Edit/Write e prevede i tre verdetti; esistono i due template.
- [x] Le cartelle di TRD §6 esistono; `.env.example` contiene tutte le 17 variabili ed è tracciato.
- [x] Per entrambi i servizi: `uv sync --locked`, `ruff check .`, `mypy` (strict) e `pytest` passano; `uv.lock` è committato.
- [x] `run.ps1 test` restituisce 0 se tutto passa e un codice non zero se un test fallisce. `run.ps1 test-security` restituisce 0. I 5 stub restituiscono 1 con messaggio in italiano. Il tutto con `powershell` 5.1.
- [x] I test di `check_image_pins` e `check_secrets` passano; entrambi gli script restituiscono 0 sul repository.
- [ ] Il workflow CI è verde sul branch. — *aperto: nessun push, CI non eseguita (accettato dall'owner)*
- [x] ADR 001 e 006 sono presenti con stato Accettata.
- [x] Il README è aggiornato con i link a `docs/`.
- [x] 10 commit sul branch `feat/001-fondamenta`, uno per passo, nell'ordine indicato.

## Rischi e invarianti toccate
- **INV-7 e segreti.** `.env` contiene chiavi reali. Il passo 1 va committato **prima** di qualunque `git add` ampio, e da lì in poi sono vietati `git add -A` e `git add .` senza controllare `git status`. Nessun agente deve leggere `.env`.
- **INV-3 e tensione nel TRD.** TRD §2.4 e §5 prevedono le chiavi dei provider come Docker secrets in `secrets/`, mentre l'owner le tiene in `.env`. `.env.example` le include su richiesta dell'owner, con la nota "solo litellm". La scelta definitiva su come passarle va fatta nel piano che introduce `compose.yml`.
- **INV-6.** Questo controllo è solo statico, su regex per riga. Non copre `image:` costruiti con variabili, anchor YAML o file `compose*.yaml`, va esteso quando arriva il compose. Con zero file compose passa per costruzione: è voluto, ma non dimostra nulla finché il compose non esiste.
- **Falsi positivi del secret scan.** Il pattern `sk-` potrebbe colpire `LITELLM_MASTER_KEY` di esempio, documentazione o test. Per questo i valori fittizi sono corti (`sk-change-me`) e le stringhe dei test sono costruite a runtime. Lo scanner non deve mai stampare il valore trovato.
- **PowerShell 5.1.** Codifica (serve BOM per gli accenti), assenza di `&&`, `$LASTEXITCODE` da controllare dopo ogni eseguibile nativo, execution policy. Per questo i comandi di verifica usano `-ExecutionPolicy Bypass`, una piccola deviazione dal comando suggerito `powershell -NoProfile -File run.ps1 test`, che con una policy restrittiva fallirebbe.
- **Layout dei test.** I test unitari di ciascun servizio stanno in `services/<svc>/tests/`, mentre TRD §6 mostra solo `tests/unit/` in root. È una scelta interpretativa da confermare. `tests/unit/` resta vuota con `.gitkeep`.
- **Agenti.** La restrizione "Write solo su `docs/plans`" del planner e "Bash in sola lettura" del reviewer è imposta dal prompt, non dal sistema dei permessi: un errore dell'agente non è bloccato tecnicamente.
- **CI su Linux.** `run.ps1` e i comportamenti specifici di Windows non sono coperti dalla CI; restano verificati in locale.
- **INV-8.** Nell'MVP l'invariante è riformulata: il filtro di permesso per fascicolo non esiste. Il test `test_rag_permissions.py` andrà definito secondo l'ADR 009, che non esiste ancora.

## Domande aperte / ADR necessarie
- **ADR 009** ("permessi archivio, fase 1: nessun permesso per fascicolo, accesso amministrativo agli admin Open WebUI") è citata in `CLAUDE.md` ma non fa parte di questo piano e non compare in TRD §9. Va scritta in un piano successivo? Fino ad allora `CLAUDE.md` la indica come "da scrivere".
- Va aggiornato il TRD (§2.1, §2.6 Metadati, §3.3 INV-8, §9) per riflettere la decisione sui permessi e ADR 009? Qui è escluso: si propone di farlo insieme all'ADR 009.
- Va confermato il layout `services/<svc>/tests/` per i test unitari di servizio rispetto a `tests/unit/` in root.
- Valori di default per `LOCAL_MODEL`, `CLOUD_MODEL` (modello Anthropic), `ANON_TIMEOUT_S`, `ARCHIVE_SCAN_INTERVAL_S`, `RELEVANCE_THRESHOLD` e `INGEST_SCHEDULE`: il TRD non li fissa, per ora restano `# DA DEFINIRE`.

## Log di implementazione
Branch `feat/001-fondamenta`: 10 commit (uno per passo), più il commit di questo log.

Passi:
1. `.gitignore` con le voci del piano; `.env` ignorato, mai letto né aggiunto.
2. PRD/TRD/WORKFLOW spostati in `docs/` con `mv` (non tracciati); riferimenti a `CLAUDE.md` in TRD e WORKFLOW convertiti in link `../CLAUDE.md` (esclusi l'albero del TRD §6 e il diagramma mermaid); aggiunti `docs/adr/`, `docs/plans/` (con questo piano), `docs/operations.md`.
3. `CLAUDE.md` con le sezioni (a)-(g); INV-8 annotata "rivista da ADR 009 (fase 1)".
4. Cinque agenti in `.claude/agents/` e template di piano (estratto dal blocco di WORKFLOW §4) e di ADR. Gli agenti non esistono nella storia git (`20f74b9` non contiene `.claude/`), quindi sono scritti da zero.
5. Scheletro delle cartelle con `.gitkeep` e `.env.example` con le 17 variabili; i valori non definiti dal TRD sono vuoti, con `# DA DEFINIRE` sulla riga precedente.
6. Progetti uv per `core` e `anonymizer` (ruff 0.17.4, mypy 2.4.1, pytest 9.2.0 fissati con `==`), `uv.lock` con hash, test placeholder.
7. `run.ps1` (UTF-8 con BOM, compatibile con PowerShell 5.1).
8. `check_image_pins.py` e `check_secrets.py` con test, `.github/workflows/ci.yml`.
9. ADR 001 e 006 (Accettata); Stato di `CLAUDE.md` aggiornato.
10. README.

Verifiche eseguite (tutte con esito positivo):
- Passo 1: `git check-ignore .env` stampa `.env` (exit 0); `secrets/x .venv/x __pycache__/x` exit 0; `.env` assente da `git status --porcelain`.
- Passo 2: file presenti/assenti come richiesto; link reciproci verso file esistenti; riferimenti a `CLAUDE.md` relativi.
- Passo 3: INV-1..INV-11 presenti; controlli su "rivista da ADR 009 (fase 1)", "admin Open WebUI", "Anthropic", "## Stato" OK.
- Passo 4: 5 agenti con frontmatter (conteggio 5); reviewer senza Edit/Write e con i tre verdetti; planner cita `docs/plans`.
- Passo 5: tutte le cartelle e le 17 variabili presenti; `git check-ignore .env.example` exit 1 (non ignorato).
- Passo 6: per entrambi i servizi `uv sync --locked`, `ruff check`, `ruff format --check`, `mypy`, `pytest` passano.
- Passo 7 (`powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1`): `test` exit 0; `test-security` senza test stampa il messaggio, exit 0; `backup` exit 1 con messaggio in italiano; comando assente exit 1 con elenco; `up` exit 1 (manca `compose.yml`); con test placeholder rotto in locale `test` dà exit 1, poi ripristinato con `git checkout --`.
- Passo 8: `pytest tests/security` 13 passed; `check_image_pins.py` exit 0 (nessun compose); `check_secrets.py` exit 0; `mypy --strict`, `ruff check` e `ruff format --check` su `tests/security` OK (configurazione predefinita e configurazione del core); `ci.yml` è YAML valido (pyyaml); `run.ps1 test-security` ora esegue i test, exit 0.
- Passo 9: `grep -l 'Accettata'` trova 2 file.
- Passo 10: tutti i link richiesti presenti nel README.
- Finale: `git log -p --all -- .env` vuoto; `git ls-files` non contiene `.env`.

Deviazioni e note:
- CI su GitHub non verificata: per decisione dell'owner nessun push. Verificati solo la validità YAML e gli stessi comandi della CI in locale. I criteri "workflow verde su GitHub" e "CI verde sul branch" restano aperti.
- Agenti scritti da zero (non recuperabili dalla storia git).
- Il reviewer non ha strumenti di scrittura: l'"Esito review" va registrato dal chiamante (indicato nel prompt dell'agente).
- `ci.yml` usa `actions/checkout@v4` e `astral-sh/setup-uv@v6` fissati per tag maggiore (uv 0.12.19), non per digest; i tag non sono stati verificati contro il registro delle action.
- Nella CI ruff e mypy sugli script di sicurezza usano la configurazione del core (`--config`).
- Usato una volta `git commit --amend` sul commit del passo 3 per correggere la maiuscola di "rivista da ADR 009 (fase 1)" richiesta dalla verifica.
- Le caselle dei criteri di accettazione non sono state spuntate (spetta alla review).

## Esito review
Review 1 (reviewer, giro 1): APPROVED.
Verifiche rieseguite: run.ps1 test (exit 0), run.ps1 test-security (13 passed, exit 0), check_secrets.py (exit 0), git log -p --all -- .env vuoto, .env non tracciato, working tree pulito. 10 commit, uno per passo, nell'ordine del piano.
Nessun bloccante. Non bloccanti (1, 2 e 4 corretti come passo preliminare del piano 002; 3, 5 e 6 rimandati):
1) check_secrets: aggiungere confine a sinistra al pattern sk- (falsi positivi su "risk-...", "disk-...").
2) check_secrets: fallire se .env o secrets/* risultano tracciati.
3) run.ps1: regex USE_GPU che tolleri un commento a fine riga.
4) run.ps1 test: aggiungere ruff format --check, per allinearlo alla CI.
5) ci.yml: action fissate per tag, non per digest.
6) check_image_pins: estendere con il compose (build senza image, anchor, compose*.yaml).
Accettati dall'owner: CI su GitHub non verificata (nessun push); estensione INV-6 rimandata al piano del compose.
