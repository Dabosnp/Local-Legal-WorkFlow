# 003 — Infrastruttura Compose (fase 2)

Stato: CHIUSO
Requisiti: NF-01, NF-02, NF-07, NF-08, F-20 (solo predisposizione dei segreti) (PRD) · Sezioni TRD: 2, 2.1, 2.2, 2.3, 2.4, 2.5, 3.1, 3.2, 3.3, 3.4, 5, 6
Criticità: critica (tocca rete, segreti, anonymizer e le invarianti INV-2, INV-3, INV-5, INV-6)
Branch: `feat/003-infrastruttura`, da `main` (dopo il merge di `feat/002-decisioni`)
ADR di riferimento: 001, 002, 003, 004, 005, 009

> **Prerequisito.** Il piano assume la correzione del piano 002 in corso: una quarta rete `llm` (`internal: true`) dedicata a core e litellm, con `litellm` su `llm` + `egress` e **non** su `internal`, e il wrapper di litellm fail-closed. Se al momento dell'esecuzione `main` non riporta questa topologia in TRD §2/§3.1 e ADR 004 (e il wrapper in ADR 002), l'implementer si ferma e lo segnala (WORKFLOW §7: reti).

## Obiettivo

Mettere in piedi lo stack Compose a 5 servizi (webui, core, anonymizer, ollama, litellm) su quattro reti (`internal`, `edge`, `llm`, `egress`), con segreti e hardening conformi alle ADR. `core` e `anonymizer` sono skeleton. I test di sicurezza INV-2, INV-3, INV-5 e INV-6 coprono sia il compose renderizzato sia lo stack in esecuzione. `.\run.ps1 up` porta tutto a healthy entro 3 minuti (NF-07).

## Perimetro

- Incluso:
  - skeleton FastAPI di `core` (settings fail-fast, `/health`, `/ready`, logger JSON) e di `anonymizer` (`/health`, `/analyze` stub);
  - Dockerfile multi-stage con uv e utente non-root;
  - `compose.yml`, `compose.gpu.yml`, `config/litellm/config.yaml`;
  - materializzazione dei segreti (ADR 002 variante A, ADR 003, ADR 009);
  - wrapper fail-closed di litellm (e, per coerenza, di webui);
  - configurazione di Open WebUI (ADR 004/005/009);
  - `run.ps1` con `up`, `down`, `logs`, `models-pull` e `test-security` con parte runtime;
  - test `test_secrets.py`, `test_networks.py`, `test_webui_config.py`, `test_litellm_config.py`, `test_logs_no_pii.py`, `test_egress.ps1`, estensione di `check_image_pins.py`;
  - `.env.example`, `docs/operations.md`, `docs/licenses.md`, Stato in `CLAUDE.md`.
- Escluso:
  - `/v1/models`, `/v1/chat/completions`, bozze, registro, RAG, autenticazione con chiave interna sugli endpoint del core;
  - pipeline di riconoscimento dell'anonymizer, PyTorch, `rizzo-pii`;
  - installazione delle Functions di Open WebUI (ADR 005);
  - `eval-anon`, `eval-rag`, `reindex`, `backup`;
  - `test_fail_closed.py`, `test_mapping_leak.py`, `test_rag_permissions.py`, `test_archive_readonly.py` (il mount ro c'è già, il test arriva con l'ingestione);
  - budget LiteLLM (ADR 002);
  - JWT firmato per gli header utente (ADR 009).

## Contesto

- Esistenti:
  - `services/core/pyproject.toml` (solo `cryptography==50.0.2`; `package = false`, pythonpath `.`);
  - `services/core/storage/field_cipher.py` (ADR 003, `load_key`);
  - `services/core/tests/`;
  - `services/anonymizer/pyproject.toml` (nessuna dipendenza);
  - `services/*/uv.lock`;
  - `run.ps1`: `up` e `down` senza segreti né `--wait`; `test-security` esegue `uv run --project services/core pytest tests/security`;
  - `tests/security/check_image_pins.py`: regex per riga, solo `compose*.yml`;
  - `tests/security/check_secrets.py`: pattern `sk-…{20,}` e `sk-ant-…`, percorsi `.env` e `secrets/` vietati;
  - `tests/security/spike_egress.sh`: busybox `busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec`, sonde TCP/DNS/HTTP;
  - `.github/workflows/ci.yml`: il job security esegue ruff e mypy con `services/core/pyproject.toml` e pytest su `tests/security`, su `ubuntu-latest`, dove la CLI Docker con compose v2 è disponibile;
  - `.env.example`, `docs/operations.md`, `docs/licenses.md`;
  - `config/litellm/`, `config/openwebui/functions/` (vuote).
- Immagini già decise:
  - Open WebUI `ghcr.io/open-webui/open-webui:v0.13.3@sha256:46b59158e6558eeb980bc828e0f1b30238ad24d82ed84d5e5eda1dab2a082f14` (ADR 005);
  - LiteLLM `ghcr.io/berriai/litellm:v1.108.3@sha256:f14d0a035d84d1a8bc98538faf5999e456641fd4cfa191822fd4be1934c1f4f6` (ADR 002).
- Da fissare (con `docker buildx imagetools inspect <tag>`, digest dell'indice):
  - `python:3.12.<patch>-slim-bookworm`;
  - `ghcr.io/astral-sh/uv:0.12.19` (stessa versione della CI);
  - `ollama/ollama:<ultima stabile>`.
- Topologia di rete (vincolante, aggiornata dalla review del piano 002):

  | Servizio | Reti |
  |---|---|
  | `webui` | `internal`, `edge` |
  | `core` | `internal`, `llm` |
  | `anonymizer` | `internal` |
  | `ollama` | `internal` (più `egress` solo durante `models-pull`) |
  | `litellm` | `llm`, `egress` |

  Le reti `internal` e `llm` hanno `internal: true`; `edge` ed `egress` sono normali. Ne segue che `webui` non raggiunge `litellm`.
- Nuovi percorsi (proposta del planner; i nomi dei package sono distinti per importare entrambi i servizi in `tests/security`):
  - `services/core/llw_core/`, `services/anonymizer/llw_anonymizer/`;
  - `services/*/Dockerfile`, `services/*/.dockerignore`;
  - `compose.yml`, `compose.gpu.yml`;
  - `config/litellm/config.yaml`;
  - `scripts/secrets.ps1`;
  - `archive-default/.gitkeep`;
  - `tests/security/conftest.py`, `tests/security/_compose.py` e i nuovi test.

Convenzioni valide per tutti i passi:
- Codice in inglese, messaggi all'utente in italiano.
- I `.ps1` restano **ASCII puro**: PowerShell 5.1 legge come ANSI i file senza BOM.
- Nessun valore di segreto in stdout, nei log o nei messaggi di assert. I valori dei segreti si confrontano **solo tramite hash SHA-256** e i test falliscono con `pytest.fail("<messaggio fisso>")`, mai con `assert a not in b` (la riscrittura degli assert di pytest stamperebbe gli operandi).
- `run.ps1` non passa mai a pytest `-l` né `--showlocals`.
- Ogni nuova dipendenza o immagine va aggiunta a `docs/licenses.md` nello stesso commit.

## Passi

### 1. Skeleton del `core`

- File:
  - `services/core/pyproject.toml`: dipendenze fissate `fastapi`, `uvicorn` (senza extra), `pydantic-settings`, `httpx`; dev `pyyaml`, `types-PyYAML`. Versioni esatte con `==`, dall'ultima stabile su PyPI; licenze MIT/BSD/Apache verificate.
  - `services/core/uv.lock`, rigenerato.
  - `services/core/llw_core/__init__.py`, `settings.py`, `logging_json.py`, `main.py` (con factory `create_app()`), `health.py`.
  - `services/core/Dockerfile`, `services/core/.dockerignore` (`.venv`, `tests`, `__pycache__`, `.mypy_cache`).
  - `services/core/tests/test_settings.py`, `test_health.py`, `test_logging_json.py`.
  - `docs/licenses.md`.
- `settings.py`:
  - `Settings(BaseSettings)` con `SettingsConfigDict(secrets_dir="/run/secrets", extra="forbid")`.
  - Campi:
    - `litellm_master_key: SecretStr` e `core_internal_key: SecretStr`: i nomi coincidono con i file in `/run/secrets`; obbligatori, lunghezza minima 32 come proposta del planner.
    - `audit_db_key_file: Path = Path("/run/secrets/audit_db_key")`: validato con `storage.field_cipher.load_key`; il fallimento è fatale e non mostra il valore.
    - `anonymizer_url = "http://anonymizer:8000"`, `ollama_url = "http://ollama:11434"`, `litellm_url = "http://litellm:4000"` (raggiunto sulla rete `llm`), `ready_timeout_s: float = 2.0`.
  - `load_settings()`: intercetta `ValidationError` e logga solo nomi dei campi e tipi di errore (`e.errors(include_input=False, include_url=False)`), poi `sys.exit(1)`. Il messaggio standard di pydantic include `input_value`.
  - Nei test si usa `Settings(_secrets_dir=tmp_path)`.
- `logging_json.py`:
  - formatter JSON su stdlib con whitelist di campi: `ts`, `level`, `service`, `event`, `request_id`, `status_code`, `duration_ms`, `count`, `outcome`, `check`, `error_type`;
  - `record.msg` deve essere un nome di evento costante; `args` mai interpolati; `extra` fuori whitelist scartati;
  - eccezioni registrate solo come `error_type`, senza traceback né messaggio.
- `main.py`:
  - middleware che genera `request_id` (uuid4), lo restituisce in `X-Request-ID` e logga `event="request"` con template della route (non il path grezzo), status e durata;
  - handler per `RequestValidationError` che risponde 422 **senza** il campo `input`;
  - handler generico 500 senza dettagli;
  - uvicorn con `--no-access-log` e i suoi logger ricondotti al formatter.
- `health.py`:
  - `GET /health` → `{"status":"ok"}`.
  - `GET /ready` → `{"status":"ready"|"not_ready","checks":{"anonymizer":"ok"|"fail","ollama":"ok"|"fail","litellm":"ok"|"fail"}}`, HTTP 200 o 503. Interroga:
    - anonymizer: `GET /health`;
    - ollama: `GET /api/version`;
    - litellm: `GET /health/liveliness`.
  - **Non** usare `/health` di LiteLLM: autenticato, chiama il provider.
  - Nessun corpo delle risposte propagato o loggato.
- Dockerfile:
  - builder `FROM python:3.12.<patch>-slim-bookworm@sha256:<digest>`;
  - `COPY --from=ghcr.io/astral-sh/uv:0.12.19@sha256:<digest> /uv /bin/uv`;
  - `UV_COMPILE_BYTECODE=1`, `UV_LINK_MODE=copy`;
  - `uv sync --locked --no-dev`;
  - runtime sulla stessa base: copia `.venv`, `llw_core/`, `storage/`;
  - `useradd -u 10001 -r app`, `mkdir -p /data/core /data/rag-index && chown 10001:10001` (i volumi named ereditano l'owner), `USER 10001:10001`, `EXPOSE 8000`;
  - `CMD ["/app/.venv/bin/uvicorn","llw_core.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]`.
- Test: settings validi da `tmp_path`; segreto mancante o vuoto → errore; messaggio senza il valore (valore sintetico generato a runtime, non `sk-…` lungo, per `check_secrets.py`); `/health` 200; `/ready` con `httpx.MockTransport` (tutti ok → 200; uno giù → 503 e `fail`; timeout → `fail`); il formatter scarta i campi fuori whitelist e non interpola args.
- Verifica:
  ```powershell
  .\run.ps1 test
  docker build -t llw-core:dev services/core
  docker run --rm --entrypoint id llw-core:dev   # atteso uid=10001
  ```

### 2. Skeleton dell'`anonymizer` (senza PyTorch)

- File:
  - `services/anonymizer/pyproject.toml`: `fastapi`, `uvicorn`, `pydantic`, con le stesse versioni del core; pytest con `pythonpath = ["."]`; `uv.lock`;
  - `services/anonymizer/llw_anonymizer/__init__.py`, `models.py`, `main.py` (`create_app()`), `logging_json.py` (duplicato minimo del formatter);
  - `Dockerfile`, `.dockerignore`;
  - `tests/test_analyze_contract.py`, `tests/test_health.py`.
- `models.py`: contratto TRD §2.2. I nomi dei campi sono una proposta del planner.
  - `AnalyzeRequest { text: str (repr=False, min_length=1), conversation_id: str, known_entities: list[KnownEntity] = [] }`
  - `KnownEntity { type, value (repr=False), pseudonym }`
  - `AnalyzeResponse { entities: list[DetectedEntity], pseudonymized_text (repr=False), proposed_mapping: list[MappingEntry] }`
  - `DetectedEntity { type, start: int, end: int, score: float, source: Literal["rule","model"] }`
  - `MappingEntry { pseudonym, type, value (repr=False) }`
  - `ErrorResponse { error: str, stub: bool }`
- **Decisione: `POST /analyze` risponde 501** con `{"error":"not_implemented","stub":true}`, dopo aver validato il corpo (422 senza `input` se non valido). Motivo:
  - TRD §2.2: un errore è esplicito e il core lo tratta come blocco, quindi 501 fa fallire in modo sicuro qualunque chiamante;
  - un 200 con lista vuota dovrebbe valorizzare `pseudonymized_text` con il testo originale (pericoloso) o con una stringa vuota (falso);
  - un 200 "vuoto" sarebbe indistinguibile da un legittimo "nessuna entità trovata".
- Log: `event="analyze_rejected"`, `outcome="not_implemented"`, `count=len(text)`, `request_id`. Mai il testo.
- Dockerfile come al passo 1, con `CMD` su `llw_anonymizer.main:app`.
- Test:
  - `/health` 200;
  - `/analyze` valido → 501 con `stub: true`, senza il testo inviato nel corpo;
  - corpo non valido → 422 senza eco dell'input;
  - `repr(AnalyzeRequest(...))` non contiene il testo;
  - lo schema OpenAPI espone `AnalyzeResponse` come modello di risposta 200.
- Verifica:
  ```powershell
  .\run.ps1 test
  docker build -t llw-anon:dev services/anonymizer
  docker image ls llw-anon:dev
  ```

### 3. Infrastruttura dei test di sicurezza e `check_image_pins` (INV-6)

- File: `tests/security/conftest.py`, `tests/security/_compose.py`, `tests/security/check_image_pins.py`, `tests/security/test_check_image_pins.py`, `services/core/pyproject.toml` (mypy).
- `conftest.py`:
  - inserisce `services/core` e `services/anonymizer` in `sys.path`;
  - registra il marker `docker`;
  - salta i test `docker` a meno che `LLW_RUNTIME_TESTS=1`, con motivo "stack non attivo".
- `services/core/pyproject.toml`: `[tool.mypy] mypy_path = "$MYPY_CONFIG_FILE_DIR:$MYPY_CONFIG_FILE_DIR/../anonymizer"`, così la CI risolve `llw_anonymizer`.
- `_compose.py`:
  - `compose_files(root)`: tutti i `compose*.yml` e `compose*.yaml`, con `compose.yml` per primo.
  - `render_compose(root, tmp_dir) -> tuple[dict, dict[str, str]]`:
    - genera valori sentinella casuali (`secrets.token_hex(24)`) per `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY`;
    - li scrive in un env-file temporaneo insieme ai default non segreti (`BIND_ADDRESS`, `CLOUD_MODEL`, `ARCHIVE_PATH`, …);
    - esegue `docker compose --project-directory <root> --env-file <tmp> -f <f1> -f <f2> … config --format json`. Non richiede il daemon e **non** carica il `.env` reale; i sentinella fanno emergere qualunque interpolazione o pass-through;
    - restituisce il config renderizzato e gli hash SHA-256 dei sentinella;
    - non stampa mai l'output.
  - Se la CLI `docker compose` non è disponibile, il test **fallisce** con un messaggio esplicito: è un gate INV-3, non si salta.
  - `load_raw(path)`: `yaml.safe_load`, per i controlli testuali complementari.
- `check_image_pins.py`:
  - glob `compose*.yml` e `compose*.yaml`;
  - parsing YAML per servizio: `image` con digest e senza `:latest`; `build` senza `image` va bene; `build` con `image` locale senza `/` (es. `llw-core:local`) va bene; un servizio senza `image` né `build` è una violazione, tranne nei file override;
  - controllo di `FROM` e `COPY --from=` con immagine esterna in `services/*/Dockerfile`: digest obbligatorio; uno stage interno è ammesso;
  - fallback per riga se il YAML non è analizzabile;
  - docstring aggiornata.
- Test: `build` senza image, image senza digest, `:latest`, `.yaml`, override, `FROM` senza digest, `FROM builder`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security
  uv run --project services/core mypy --config-file services/core/pyproject.toml tests/security
  uv run --project services/core ruff check --config services/core/pyproject.toml tests/security
  uv run --project services/core python tests/security/check_image_pins.py
  ```

### 4. Materializzazione dei segreti (ADR 002 variante A, ADR 003, ADR 009)

- File: `scripts/secrets.ps1` (dot-sourced da `run.ps1`), `tests/security/test_secrets_materialization.py`, `.gitignore` (verificare `secrets/` e `archive-default/*` tranne `.gitkeep`).
- Funzione `Sync-Secrets -EnvFile <path> -SecretsDir <path>`, compatibile con PowerShell 5.1 e `pwsh`:
  - legge da `.env` solo le righe `^\s*ANTHROPIC_API_KEY\s*=` e `^\s*LITELLM_MASTER_KEY\s*=`, toglie spazi e virgolette esterne;
  - valore vuoto o mancante → "Variabile <NOME> mancante o vuota in .env", exit 1;
  - `LITELLM_MASTER_KEY` deve iniziare con `sk-` (da verificare sull'immagine);
  - segnaposto (`replace-me`, `sk-change-me`) → avviso senza valore. [SUGGERIMENTO: rifiutare `sk-change-me`];
  - scrive `secrets/anthropic_api_key` e `secrets/litellm_master_key` a ogni `up` con `[IO.File]::WriteAllText($p, $v, (New-Object Text.UTF8Encoding($false)))`;
  - genera **solo se assenti**:
    - `secrets/core_internal_key`: 32 byte da `[Security.Cryptography.RandomNumberGenerator]`, in esadecimale;
    - `secrets/audit_db_key`: base64 di 32 byte, formato ADR 003; **mai** rigenerata, altrimenti il DB cifrato diventa illeggibile;
  - stampa solo "segreto <nome>: scritto/esistente".
  - [SUGGERIMENTO] ACL ristretta con `icacls`.
- Test (salta solo se mancano sia `powershell` sia `pwsh`; non è il gate INV-3):
  - `.env` sintetico in `tmp_path` con valori generati a runtime;
  - i file non hanno BOM né `\r`/`\n` finali;
  - stdout e stderr non contengono i valori (confronto per hash sulle sottostringhe candidate, o `in` con `pytest.fail` fisso);
  - `audit_db_key` e `core_internal_key` stabili tra due esecuzioni;
  - variabile mancante → exit code diverso da 0.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_secrets_materialization.py -v
  git check-ignore -q secrets/core_internal_key; echo $LASTEXITCODE   # atteso 0
  ```

### 5. `compose.yml` (core, anonymizer, ollama, litellm), reti, `config/litellm/config.yaml`, `compose.gpu.yml`; INV-3 e reti statiche

- File: `compose.yml`, `compose.gpu.yml`, `config/litellm/config.yaml`, `archive-default/.gitkeep`, `tests/security/test_secrets.py`, `tests/security/test_networks.py`, `tests/security/test_litellm_config.py`, `docs/licenses.md` (Ollama MIT, base Python PSF/Debian, uv MIT/Apache-2.0, busybox, vedi R13).
- Struttura generale:
  - `name: llw`, quindi reti `llw_internal`, `llw_edge`, `llw_llm`, `llw_egress`;
  - `networks: internal: {internal: true}`, `llm: {internal: true}`, `edge: {}`, `egress: {}`;
  - `volumes: webui-data, core-data, rag-index, ollama-models`;
  - `secrets:` di primo livello, tutti `file: ./secrets/<nome>`: `anthropic_api_key`, `litellm_master_key`, `core_internal_key`, `audit_db_key`.
- Ancora `x-hardening` (`cap_drop: [ALL]`, `security_opt: ["no-new-privileges:true"]`, `restart: unless-stopped`). Nessun `env_file`.
- `core`:
  - `build: services/core`, `image: llw-core:local`, `user: "10001:10001"`, `read_only: true`, `tmpfs: [/tmp]`;
  - reti `internal` + `llm`;
  - secrets `litellm_master_key`, `core_internal_key`, `audit_db_key`;
  - volumi `core-data:/data/core`, `rag-index:/data/rag-index`;
  - archivio con sintassi lunga `type: bind`, `source: ${ARCHIVE_PATH:-./archive-default}`, `target: /archive`, `read_only: true`, `bind: {create_host_path: false}`;
  - healthcheck `["CMD","python","-c","import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"]`;
  - `depends_on` con `service_healthy` su anonymizer, ollama, litellm;
  - `mem_limit: 1g`.
- `anonymizer`: analogo, solo `internal`, nessun secret né volume, `mem_limit: 512m`.
- `ollama`:
  - `image` con digest, solo `internal`;
  - `user: "10001:10001"`, `read_only: true`, `tmpfs: [/tmp]`;
  - `environment`: `OLLAMA_MODELS=/models`, `HOME=/tmp`, `OLLAMA_MAX_LOADED_MODELS=${OLLAMA_MAX_LOADED_MODELS:-2}`, `OLLAMA_KEEP_ALIVE=${OLLAMA_KEEP_ALIVE:-5m}`;
  - volume `ollama-models:/models`;
  - healthcheck `["CMD","ollama","list"]`;
  - `mem_limit: 12g` `[DA CONFERMARE]`.
- `litellm`:
  - `image` di ADR 002, **reti `llm` + `egress`** (non `internal`);
  - `user: "10001:10001"`, `read_only: true`, `tmpfs: [/tmp]`;
  - secrets `anthropic_api_key`, `litellm_master_key`;
  - wrapper **fail-closed** inline (niente `.sh` montato, per evitare il CRLF di Windows):
    ```yaml
    entrypoint:
      - /bin/sh
      - -c
      - >-
        set -eu;
        k="$$(cat /run/secrets/anthropic_api_key)";
        m="$$(cat /run/secrets/litellm_master_key)";
        [ -n "$$k" ] && [ -n "$$m" ] || exit 1;
        export ANTHROPIC_API_KEY="$$k" LITELLM_MASTER_KEY="$$m";
        exec litellm --config /etc/litellm/config.yaml --port 4000
    ```
    L'assegnazione è separata da `export`: `export X="$(cat …)"` maschera l'exit code di `cat` e `set -e` non scatterebbe. Il file mancante fa fallire `cat` (`set -e`); il file vuoto fa fallire il controllo `-n`.
  - `environment`: `HOME=/tmp`, `LITELLM_LOCAL_MODEL_COST_MAP=True`, `LITELLM_TELEMETRY_DISABLED=true` (valore accettato da verificare in v1.108.3), `LITELLM_CLOUD_MODEL=anthropic/${CLOUD_MODEL:-claude-sonnet-5-5}`;
  - mount `./config/litellm/config.yaml:/etc/litellm/config.yaml:ro`;
  - healthcheck python su `http://127.0.0.1:4000/health/liveliness`;
  - `mem_limit: 1g`.
- `config/litellm/config.yaml`:
  - `model_list`: `model_name: claude-sonnet-5-5`, `litellm_params: {model: os.environ/LITELLM_CLOUD_MODEL, api_key: os.environ/ANTHROPIC_API_KEY}`. Se `os.environ/` non funziona sul campo `model`, si scrive per esteso `anthropic/claude-sonnet-5-5` e lo si annota;
  - `general_settings: {master_key: os.environ/LITELLM_MASTER_KEY}`;
  - `litellm_settings: {turn_off_message_logging: true}`, nessuna callback.
- `compose.gpu.yml`: solo `services.ollama.deploy.resources.reservations.devices: [{driver: nvidia, count: all, capabilities: [gpu]}]`.
- `test_secrets.py` (INV-3), parte statica sul **config renderizzato** con tutti i file compose (`render_compose`):
  - nessun servizio ha `env_file`, in nessuna forma;
  - nessun servizio ha `ANTHROPIC_API_KEY` tra le chiavi di `environment`, nemmeno senza valore: nel renderizzato il pass-through prende il sentinella o `null`, e la chiave è comunque vietata;
  - gli hash dei sentinella `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY` non corrispondono a nessuna stringa del config renderizzato. Si visita ricorsivamente il JSON e si confronta l'hash di ogni stringa e di ogni token separato da `=`, spazio o `"`: rileva interpolazioni ovunque (environment, command, labels, entrypoint);
  - il secret di primo livello `anthropic_api_key` ha **solo** sorgente `file:` (nessun `environment:`), sotto `secrets/`;
  - `anthropic_api_key` montato solo da `litellm`; `litellm_master_key` solo da `litellm` e `core`; `core_internal_key` solo da `core` e `webui`; `audit_db_key` solo da `core`;
  - complemento testuale sui file grezzi: nessuna `ANTHROPIC_API_KEY` né `LITELLM_MASTER_KEY` in forma di interpolazione `${…}` o `$…` (escluse le forme `$$` del wrapper).
- `test_secrets.py`, parte runtime (`@pytest.mark.docker`):
  - legge `secrets/anthropic_api_key` e `secrets/litellm_master_key` in memoria e ne calcola subito gli hash (le stringhe originali non vengono conservate);
  - per **ogni container diverso da `litellm`** (core, anonymizer, ollama, webui): `docker compose exec -T <svc> cat /proc/1/environ` (fallback `python -c` se manca `cat`), output catturato e mai stampato, diviso su `\0` e su `=`; nessun valore ha l'hash di uno dei due segreti e nessuna variabile si chiama `ANTHROPIC_API_KEY` o `LITELLM_MASTER_KEY`;
  - per **tutti** i container, litellm incluso: `docker inspect` (`Config.Env`, `Args`, `Config.Entrypoint`, `Config.Cmd`, `Config.Labels`) senza valori con quegli hash;
  - `docker compose exec -T <svc> test ! -e /run/secrets/anthropic_api_key` per core, anonymizer, ollama, webui;
  - fallimenti solo con `pytest.fail("segreto trovato in <svc>: <campo>")`.
- Test del wrapper fail-closed in `test_litellm_config.py`:
  - statico: l'entrypoint renderizzato di `litellm` contiene `set -eu`, le due letture da `/run/secrets/…`, il controllo `[ -n "$k" ] && [ -n "$m" ] || exit 1` **prima** di `exec`, e nessun `export X="$(…)"` in una sola istruzione;
  - runtime (`docker`, richiede solo l'immagine di litellm, non lo stack; abilitato da `LLW_RUNTIME_TESTS=1`): estrae l'entrypoint dal config renderizzato, sostituisce `exec litellm …` con `exec true` e lo esegue con `docker run --rm --entrypoint /bin/sh <image@digest> -c "<script>"` in tre casi:
    - (a) `anthropic_api_key` vuoto (file vuoto in `tmp_path` montato ro) → exit code diverso da 0;
    - (b) `litellm_master_key` mancante (non montato) → exit code diverso da 0;
    - (c) entrambi presenti con valori fittizi → exit 0, come controllo positivo che dimostra che il fallimento dipende dal segreto.
  - Statico: `turn_off_message_logging: true`; `api_key` e `master_key` con `os.environ/`; env `LITELLM_TELEMETRY_DISABLED` e `LITELLM_LOCAL_MODEL_COST_MAP` presenti.
- `test_networks.py` (INV-2, statico sul renderizzato):
  - le reti `internal` e `llm` hanno `internal: true`; `edge` ed `egress` esistono;
  - appartenenza esatta per servizio come da tabella del Contesto; in particolare `webui ∉ llm`, `litellm ∉ internal`, `egress` usata solo da `litellm`, `edge` solo da `webui`;
  - solo `webui` ha `ports`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security -v
  . .\scripts\secrets.ps1; Sync-Secrets -EnvFile .env -SecretsDir secrets
  docker compose up -d --build --wait --wait-timeout 180 core anonymizer ollama litellm
  docker compose exec core python -c "import urllib.request,json;print(json.load(urllib.request.urlopen('http://127.0.0.1:8000/ready'))['status'])"
  # atteso: ready, con litellm raggiunto via llm
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/security/test_litellm_config.py tests/security/test_secrets.py -v
  docker compose down
  ```

### 6. Servizio `webui` e configurazione di Open WebUI (ADR 001, 004, 005, 009)

- File: `compose.yml`, `tests/security/test_webui_config.py`.
- `webui`:
  - `image` di ADR 005, **reti `internal` + `edge`** (non `llm`);
  - `ports: ["${BIND_ADDRESS:-127.0.0.1}:3000:8080"]`;
  - `user: "10001:10001"`;
  - `read_only` da provare; se non regge, `read_only: false` documentato (TRD §3.4 "dove possibile");
  - `tmpfs: [/tmp]`, `webui-data:/app/backend/data`, secret `core_internal_key`;
  - `depends_on: core: service_healthy`;
  - healthcheck `curl -fsS http://127.0.0.1:8080/health` (curl da verificare nell'immagine), `start_period: 120s`;
  - `mem_limit: 2g`.
- Chiave verso il core, **decisione**: entrypoint wrapper inline, fail-closed come litellm (estensione del planner per coerenza con il punto 2 della review). Comando e WORKDIR originali da verificare con `docker image inspect`.
  ```
  set -eu; c="$$(cat /run/secrets/core_internal_key)"; [ -n "$$c" ] || exit 1; export OPENAI_API_KEYS="$$c"; cd /app/backend; exec bash start.sh
  ```
  Il valore non compare in `docker inspect` né in `compose config`. La leggibilità da parte degli admin di Open WebUI è accettata in ADR 009.
- `environment` (nomi verificati in v0.13.3, ADR 004/009):
  - `ENABLE_OPENAI_API=true`, `OPENAI_API_BASE_URLS=http://core:8000/v1`;
  - `ENABLE_OLLAMA_API=false`;
  - `ENABLE_WEB_SEARCH=false`, `BYPASS_EMBEDDING_AND_RETRIEVAL=true`;
  - `ENABLE_DIRECT_CONNECTIONS=false`, `ENABLE_COMMUNITY_SHARING=false`;
  - `ENABLE_VERSION_UPDATE_CHECK=false`, `OFFLINE_MODE=true`;
  - `ENABLE_OTEL=false`, `SCARF_NO_ANALYTICS=true`, `DO_NOT_TRACK=true`, `ANONYMIZED_TELEMETRY=false`;
  - `ENABLE_FORWARD_USER_INFO_HEADERS=true`;
  - `WEBUI_SECRET_KEY_FILE=/app/backend/data/.webui_secret_key` (da verificare);
  - `HOME=/tmp`.
  - [PROPOSTA, da verificare] `ENABLE_PERSISTENT_CONFIG=false`, altrimenti dopo il primo avvio le variabili sono lette dal DB e il test di configurazione perde significato (R4).
  - [SUGGERIMENTO] disattivare altre funzioni con uscita (generazione immagini, code interpreter, import dalla community), dopo averne verificato i nomi.
- `test_webui_config.py`, parte statica sul renderizzato:
  - valori attesi esatti (normalizzazione `true`/`True`);
  - `OPENAI_API_BASE_URLS` esattamente `http://core:8000/v1`, un solo elemento;
  - nessuna `OLLAMA_BASE_URL(S)`, nessuna `OPENAI_API_KEY(S)` in environment;
  - reti esattamente `{internal, edge}`, in particolare **non `llm`**;
  - unica porta su `BIND_ADDRESS:3000` verso 8080;
  - secret `core_internal_key` presente;
  - wrapper con `set -eu` e controllo `-n` prima di `exec`.
- `test_webui_config.py`, parte runtime (`docker`):
  - `docker inspect` di webui: `Config.Env` contiene i valori attesi e nessun valore con l'hash di `secrets/core_internal_key`;
  - le reti del container (`NetworkSettings.Networks`) sono esattamente `llw_internal` e `llw_edge`;
  - `docker port` restituisce solo `BIND_ADDRESS:3000`;
  - `GET http://127.0.0.1:3000/health` → 200;
  - euristica sui log, di efficacia limitata e dichiarata nel test: `docker compose logs webui` non contiene `huggingface.co`, `api.openai.com`, `pypi.org`, `github.com`, `api.scarf.sh`.
- Verifica:
  ```powershell
  docker compose up -d --build --wait --wait-timeout 180
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/security/test_webui_config.py tests/security/test_networks.py -v
  ```
  Più `http://127.0.0.1:3000` nel browser.

### 7. `run.ps1`: `up`, `down`, `logs`, `models-pull`; inizializzazione dei volumi; `.env.example`

- File: `run.ps1`, `.env.example`, `tests/security/test_run_ps1_static.py`.
- `up`:
  1. `Sync-Secrets`;
  2. `docker compose … build`;
  3. `docker compose … up --no-start`;
  4. `Initialize-Volumes`: `docker run --rm -v <vol>:/v <busybox@digest> chown 10001:10001 /v` per `llw_webui-data` e `llw_ollama-models`. Idempotente; evita un servizio di init, che sarebbe un sesto servizio;
  5. se `ollama` risulta collegato a `llw_egress` (residuo di un `models-pull` interrotto), `docker network disconnect`;
  6. `docker compose … up -d --wait --wait-timeout 180`.
- `down`: `docker compose … down`, **senza** `-v`.
- `logs`: invariato.
- `models-pull`:
  - legge da `.env` solo le righe `LOCAL_MODEL` ed `EMBED_MODEL`, oppure usa i default;
  - `$id = docker compose ps -q ollama` (vuoto → "Avviare prima lo stack con .\run.ps1 up");
  - `docker network connect llw_egress $id`;
  - `try { docker compose exec ollama ollama pull <m> } finally { docker network disconnect llw_egress $id }`;
  - dopo il `finally` verifica con `docker inspect` che `llw_egress` non ci sia più, altrimenti exit 1.
- `.env.example`:
  - `LOCAL_MODEL=qwen3:1.7b` (tag e licenza Apache-2.0 da verificare su ollama.com; in alternativa il modello più piccolo ≤ 2B con licenza permissiva, annotato);
  - `EMBED_MODEL=bge-m3` (MIT, da verificare);
  - `OLLAMA_MAX_LOADED_MODELS=2`, `OLLAMA_KEEP_ALIVE=5m` (suggerimenti);
  - `ARCHIVE_PATH=` (vuoto → `./archive-default`);
  - `AUDIT_DB_KEY_FILE=/run/secrets/audit_db_key`;
  - commento sui segreti aggiornato.
- `test_run_ps1_static.py`: nessun `down -v`; `models-pull` con `finally` e `network disconnect`; nessuna lettura integrale di `.env` né stampa di variabili di segreto; nessun `--showlocals`/`-l` passato a pytest.
- Verifica:
  ```powershell
  .\run.ps1 up
  docker compose ps
  .\run.ps1 models-pull
  docker compose exec ollama ollama list
  docker network inspect llw_egress     # ollama assente
  .\run.ps1 down
  ```

### 8. `tests/security/test_logs_no_pii.py` (INV-5)

- File: `tests/security/test_logs_no_pii.py`.
- Modalità unit:
  - per ogni servizio, handler con il formatter del servizio su `io.StringIO`, più `capsys`;
  - `marker = f"MARKER-PII-{uuid4()}"` in: corpo valido (`/analyze`: `text`, `known_entities[].value`), corpo non valido (422), query string, header `X-Test`, path inesistente (404), route di test che solleva un'eccezione (aggiunta con `app.add_api_route` su un'istanza di `create_app()`);
  - core: `/health` e `/ready` con dipendenze finte;
  - verifica: il marker non compare nei log né in stdout/stderr; per 501 e 422 di `/analyze` nemmeno nel corpo della risposta.
- Modalità runtime (`docker`):
  - `docker run --rm --network container:<id_core> <busybox@digest> wget -q -O- --post-data '{"text":"MARKER-PII-…","conversation_id":"c"}' --header 'Content-Type: application/json' http://anonymizer:8000/analyze`, con 501 atteso e ignorato;
  - `GET http://127.0.0.1:8000/health?q=MARKER-…` dal namespace del core;
  - `docker compose logs --no-color --since <t0>` di tutti i servizi: marker assente.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_logs_no_pii.py -v
  ```
  Con lo stack attivo, anche con `LLW_RUNTIME_TESTS=1`.

### 9. `tests/security/test_egress.ps1` (INV-2 riformulata) e `test-security` con la parte runtime

- File: `tests/security/test_egress.ps1` (ASCII, PowerShell 5.1), `run.ps1`.
- `test_egress.ps1`:
  - `$Busybox = 'busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec'`.
  - **Stato del container**: per ogni servizio `$id = docker compose ps -q <svc>`; `docker inspect -f '{{.State.Running}}' $id` deve essere `true`, altrimenti ERRORE per quel servizio.
  - **Sonda con esito esplicito**, che distingue BLOCCATO da sonda fallita:
    ```
    docker run --rm --network "container:$id" $Busybox sh -c '<cmd> >/dev/null 2>&1; echo "rc=$?"'
    ```
    Sonde:
    - TCP: `timeout 8 nc -w 5 1.1.1.1 80`;
    - DNS: `timeout 10 nslookup example.com`;
    - HTTP: `timeout 10 wget -q -T 5 -O /dev/null http://example.com/`.

    Classificazione:
    - `docker run` con exit code diverso da 0, oppure stdout senza una riga `rc=N` → **ERRORE**: sonda non eseguita, per immagine assente, namespace inesistente o errore Docker;
    - `rc=0` → RAGGIUNTO;
    - `rc≠0` → BLOCCATO.
  - **Controllo di funzionamento per namespace**, prima delle sonde esterne: una sonda interna che deve riuscire, per dimostrare che un BLOCCATO non dipende da una sonda rotta. Se fallisce, ERRORE.
    - core: `nc -w 3 anonymizer 8000` e `nc -w 3 litellm 4000` (via `llm`);
    - anonymizer e ollama: `nc -w 3 core 8000`;
    - webui: `nc -w 3 core 8000`;
    - litellm: `nc -w 3 core 8000` via `llm`.
  - Attesi:
    - `core`, `anonymizer`, `ollama`: TCP, DNS e HTTP BLOCCATO;
    - `litellm`: TCP e HTTP RAGGIUNTO (controllo positivo esterno; se non raggiunge, risultato non valido);
    - `webui`: misurato e stampato come "RAGGIUNTO - rischio accettato (ADR 004)", senza far fallire il test;
    - **isolamento di `llm`**: da `webui`, `nc -w 3 litellm 4000` e `nslookup litellm` BLOCCATO; anche da `anonymizer` e `ollama`;
    - reti dei container via `docker inspect -f '{{json .NetworkSettings.Networks}}'`: esattamente come da tabella (webui senza `llw_llm`, litellm senza `llw_internal`, ollama senza `llw_egress`);
    - porta: `docker port <id_webui> 8080` contiene solo `${BIND_ADDRESS}:3000` (dalla sola riga `BIND_ADDRESS` di `.env`, default `127.0.0.1`).
  - Output: tabella per servizio e sonda con RAGGIUNTO, BLOCCATO o ERRORE.
  - Exit code: 0 se tutto conforme; 1 se c'è una violazione; **2 se c'è almeno un ERRORE** o il controllo positivo non è valido. Un ERRORE non conta mai come superato.
- `run.ps1 test-security`:
  1. `uv run --project services/core pytest tests/security` (statico e unit, sempre);
  2. `Test-StackRunning`: 5 container `running` per il progetto `llw`, gestendo Docker non avviato senza eccezioni;
  3. se lo stack è attivo: `$env:LLW_RUNTIME_TESTS='1'`, `pytest -m docker tests/security`, `powershell -NoProfile -ExecutionPolicy Bypass -File tests\security\test_egress.ps1`;
  4. altrimenti: "Stack non attivo: test runtime (egress, docker inspect, /proc/1/environ, log dei container) saltati. Avviare con .\run.ps1 up per eseguirli.";
  5. exit code diverso da 0 se una qualunque parte fallisce.
- Verifica:
  ```powershell
  .\run.ps1 up; .\run.ps1 test-security; .\run.ps1 down; .\run.ps1 test-security
  ```
  Per provare la classificazione ERRORE, una volta e a mano: con lo stack attivo, `docker compose stop anonymizer` e poi `.\tests\security\test_egress.ps1` deve restituire exit 2 con ERRORE su anonymizer (e su core per il controllo interno verso anonymizer), non BLOCCATO.

### 10. Smoke test finale e documentazione

- File: `docs/operations.md`, `CLAUDE.md` (Stato e tabella Comandi), `docs/licenses.md`, `docs/plans/003-infrastruttura-compose.md` (Log).
- Smoke, con immagini in cache:
  ```powershell
  .\run.ps1 down
  Measure-Command { .\run.ps1 up }   # < 180 s, exit 0
  docker compose ps                  # 5 healthy
  .\run.ps1 test-security            # verde, nessun ERRORE
  .\run.ps1 test
  uv run --project services/core python tests/security/check_image_pins.py
  uv run --project services/core python tests/security/check_secrets.py
  .\run.ps1 down
  ```
  Nel log del piano si registrano tempi, dimensioni delle immagini e digest.
- `docs/operations.md`: prerequisiti; primo avvio (`.env`, `up`, admin Open WebUI); le quattro reti e chi sta dove; segreti (file, generazione, `audit_db_key` da non cancellare e da includere nel backup, wrapper fail-closed: se litellm o webui non partono, controllare `secrets/`; BitLocker come domanda aperta); `models-pull` e cosa fare se interrotto; `ARCHIVE_PATH`; `USE_GPU`; rieseguire `spike_egress.sh` dopo ogni aggiornamento di Docker Desktop; significato di BLOCCATO, RAGGIUNTO ed ERRORE in `test_egress.ps1`.
- `CLAUDE.md`, sezione Stato: "Piano 003: completato, in attesa di review"; "Servizi implementati: skeleton di core e anonymizer; stack Compose a 5 servizi e 4 reti". Tabella Comandi aggiornata.

## Criteri di accettazione

- [x] `.\run.ps1 test` verde su core e anonymizer.
- [x] `uv run --project services/core pytest tests/security` verde senza stack (statico sul config renderizzato e unit); mypy e ruff su `tests/security` verdi come in CI.
- [x] `check_image_pins.py` restituisce 0 (compose e Dockerfile); `check_secrets.py` restituisce 0; `secrets/` e `.env` non tracciati.
- [x] `test_secrets.py` statico: nessun `env_file`, nessuna `ANTHROPIC_API_KEY` in environment, sentinella assenti dal renderizzato, `anthropic_api_key` solo `file:` e solo in litellm, `litellm_master_key` solo in litellm e core.
- [x] `test_secrets.py` runtime: nessun hash dei segreti in `/proc/1/environ` dei container diversi da litellm né in `docker inspect`.
- [x] Wrapper di litellm: con un secret vuoto o mancante il container esce con codice diverso da 0; con entrambi presenti parte (test a tre casi).
- [x] `test_networks.py` e `test_egress.ps1`: webui non è su `llm` e non raggiunge `litellm:4000`; litellm non è su `internal`; `internal` e `llm` sono `internal: true`.
- [x] `test_egress.ps1`: core, anonymizer, ollama BLOCCATO; litellm RAGGIUNTO; porta di webui solo su `BIND_ADDRESS:3000`; nessun ERRORE; un container fermo produce ERRORE ed exit 2.
- [x] `Measure-Command { .\run.ps1 up }` < 180 s con immagini in cache; 5 servizi healthy; `/ready` del core `ready`, e `not_ready` (503) dopo `docker compose stop litellm`.
- [x] `models-pull` scarica i due modelli e lascia ollama fuori da `llw_egress`; dopo un'interruzione, il successivo `up` lo scollega.
- [x] `test_webui_config.py` e `test_logs_no_pii.py`, statici e runtime, verdi; `/analyze` risponde 501 con `stub: true`.
- [x] Tutti i container girano con uid diverso da 0, oppure la deroga è approvata dall'owner.
- [x] `docs/licenses.md`, `docs/operations.md` e lo Stato di `CLAUDE.md` aggiornati.

## Rischi e invarianti toccate

Invarianti: INV-2 (quattro reti, `models-pull`, `test_egress`), INV-3 (segreti, wrapper fail-closed), INV-5, INV-6, INV-7 (fixture). INV-10 è solo predisposta.

- **R1. Non-root sulle immagini a monte.** Open WebUI, LiteLLM e Ollama girano come root per default. Mitigazioni: `HOME=/tmp`, tmpfs, `Initialize-Volumes`, `WEBUI_SECRET_KEY_FILE`. Se un servizio non parte da non-root, l'implementer si ferma e chiede all'owner; per `read_only` la deroga documentata è ammessa.
- **R2. Healthcheck senza curl.** Python `urllib` per core, anonymizer e litellm; `ollama list`; curl in Open WebUI da verificare. `/health` di LiteLLM chiama il provider: usare `/health/liveliness`.
- **R3. Dimensioni e tempi di download.** Più GB per Open WebUI, Ollama e LiteLLM, più circa 1-1,5 GB per modello. NF-07 si misura con le immagini in cache.
- **R4. PersistentConfig di Open WebUI.** Senza `ENABLE_PERSISTENT_CONFIG=false` la configurazione effettiva può divergere dal compose testato.
- **R5. Egress di webui** (rischio accettato, ADR 004). Con la rete `llm` webui non raggiunge litellm, ma resta su `edge` con accesso a internet; l'euristica sui log è debole.
- **R6. Stampa accidentale dei segreti.** `ValidationError` di pydantic, la riscrittura degli assert e `--showlocals` di pytest possono stampare valori. Mitigazioni: hash, `pytest.fail` con messaggi fissi, `include_input=False`, liberare presto le stringhe lette.
- **R7. Eco dell'input nel 422 di FastAPI.** Va eliminato con l'handler.
- **R8. Secret file su Docker Desktop.** `uid/gid/mode` non sono applicati fuori da Swarm; la leggibilità da non-root va verificata senza stampare.
- **R9. `docker compose config` nel gate statico.** Richiede la CLI Docker (non il daemon), presente su `ubuntu-latest`. Se manca, il test fallisce, non si salta. L'env-file temporaneo con i sentinella evita di caricare il `.env` reale; serve `--project-directory` per risolvere i percorsi relativi.
- **R10. Pattern di `check_secrets.py`.** Fixture con stringhe `sk-…` di almeno 20 caratteri lo fanno fallire: generare i valori a runtime.
- **R11. Codifica dei `.ps1`.** PowerShell 5.1 legge male i file senza BOM: tenere i `.ps1` ASCII e usare `UTF8Encoding($false)` per i segreti.
- **R12. `models-pull` interrotto.** Mitigazioni: `finally`, controllo successivo, disconnessione all'`up`, controllo delle reti in `test_egress.ps1`.
- **R13. busybox (GPL-2.0).** Usato solo come strumento di test, non incluso nelle immagini. Se `docs/licenses.md` non lo copre, chiedere all'owner.
- **R14. Memoria.** I `mem_limit` sono proposte per circa 22 GB CPU only `[DA CONFERMARE]`.
- **R15. `ARCHIVE_PATH` Windows.** Backslash e spazi; con `create_host_path: false` un percorso inesistente fa fallire `up` (fail-fast voluto).
- **R16. GPU.** Si verifica solo `docker compose -f compose.yml -f compose.gpu.yml config -q`.
- **R17. Escape `$$` e quoting del wrapper.** Un `$` non raddoppiato viene interpolato da compose: con `.env` caricato diventerebbe un valore reale nel config. Il test statico sui sentinella lo intercetta. `set -u` con variabili non definite fa fallire il wrapper come previsto.
- **R18. Dipendenza dalla correzione del piano 002.** La rete `llm` deve essere in TRD e ADR prima dell'esecuzione (vedi Prerequisito).
- **R19. `loc` nei 422.** Le risposte 422 di core e anonymizer restituiscono `loc` (senza `input`). Oggi `loc` contiene solo nomi di campo del contratto; in futuro, con campi di tipo dict o `extra=forbid`, potrebbe contenere chiavi scelte dall'utente. Da riesaminare nei piani che aggiungono modelli con dict o campi extra vietati (INV-5).

## Domande aperte / ADR necessarie

- Nessuna nuova ADR: il piano applica ADR 002, 003, 004, 005, 009, nella versione corretta dalla review del piano 002 (rete `llm`, wrapper fail-closed).
- Decisioni dell'owner solo se si verificano:
  - (a) deroghe al non-root (R1);
  - (b) assenza di `ENABLE_PERSISTENT_CONFIG` in v0.13.3 (R4);
  - (c) rifiuto, invece del solo avviso, di `sk-change-me`;
  - (d) licenza di busybox (R13).
- Proposte del planner da confermare in review: nomi dei package; campi del contratto `/analyze`; punti di mount `/data/core` e `/data/rag-index`; `mem_limit`; default `OLLAMA_*`; `LOCAL_MODEL=qwen3:1.7b`; lunghezza minima 32 delle chiavi; `restart: unless-stopped`; wrapper fail-closed anche per webui; controlli interni di funzionamento nelle sonde.
- `FORWARD_USER_INFO_HEADER_JWT_SECRET` (ADR 009): rinviato al piano dell'autenticazione del core.

## Log di implementazione

Eseguito dall'implementer il 2026-11-09 sul branch `feat/003-infrastruttura`, un commit per passo. Prerequisito (rete `llm` e wrapper fail-closed in TRD/ADR 002/004) verificato in `main`.

### Passi e verifiche

| Passo | Esito |
|---|---|
| 1. Skeleton core | `.\run.ps1 test` verde (35 test core); build `llw-core` 237 MB, `id` = uid 10001 |
| 2. Skeleton anonymizer | 7 test; build `llw-anonymizer` 210 MB; `/analyze` risponde 501 con `stub: true` |
| 3. Infrastruttura test e `check_image_pins` | ruff, format, mypy e pytest su `tests/security` verdi; `check_image_pins.py` = 0 (compose e Dockerfile) |
| 4. Segreti | 8 test di `Sync-Secrets` verdi (PowerShell 5.1); `git check-ignore secrets/...` = 0 |
| 5. Compose, litellm, test INV-3 e reti | `up` dei 4 servizi in 22 s, tutti healthy, uid 10001, `/ready` = `ready`; test del wrapper a tre casi verde (a: vuoto, b: mancante, c: positivo) |
| 6. webui | healthy, `read_only: true` regge, uid 10001, `GET /health` 200; test statici e runtime verdi |
| 7. `run.ps1` | `up`, `down`, `models-pull`, scollegamento di egress residuo (prova manuale: ollama collegato a mano a `llw_egress`, il successivo `up` lo ha scollegato) |
| 8. INV-5 | marker assente da log, stdout, stderr e corpi 422/501 (unit e runtime) |
| 9. `test_egress.ps1` | vedi tabella; `docker compose stop anonymizer` produce exit 2 con ERRORE su anonymizer e su core (controllo interno), non BLOCCATO |
| 10. Smoke e documentazione | vedi sotto |

Smoke finale (immagini in cache, dopo `down`): `.\run.ps1 up` exit 0 in 41,6 s (due misure: 43 e 41,6 s; limite NF-07 180 s). `docker compose ps`: 5 servizi healthy. `.\run.ps1 test-security`: 74 passati e 10 saltati nella parte statica, 10 runtime passati, `test_egress.ps1` conforme, nessun ERRORE. `.\run.ps1 test` verde. `check_image_pins.py` = 0, `check_secrets.py` = 0, ruff, format e mypy su `tests/security` verdi. `secrets/` e `.env` non tracciati. Con `docker compose stop litellm` il `/ready` del core risponde 503 con `{"status":"not_ready","checks":{"anonymizer":"ok","ollama":"ok","litellm":"fail"}}`. `docker compose -f compose.yml -f compose.gpu.yml config -q` = 0. Stack lasciato spento (`run.ps1 down`, senza `-v`).

### `test_egress.ps1` (stack attivo)

| Servizio | Controllo | TCP | DNS | HTTP |
|---|---|---|---|---|
| core | OK | BLOCCATO | BLOCCATO | BLOCCATO |
| anonymizer | OK | BLOCCATO | BLOCCATO | BLOCCATO |
| ollama | OK | BLOCCATO | BLOCCATO | BLOCCATO |
| litellm | OK | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO |
| webui | OK | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO (rischio accettato, ADR 004) |

Isolamento della rete `llm` verso `litellm:4000`: webui, anonymizer e ollama BLOCCATO sia in TCP sia in DNS. Reti dei container come da tabella del piano; porta di webui solo `127.0.0.1:3000`.

### Tempi

- `up` con immagini in cache: 41,6 s e 43 s (esito 0).
- `up` dei 4 servizi senza webui (immagini upstream già presenti, build di core e anonymizer): 22 s; build singola di `llw-core`: circa 13 s.
- `models-pull` di `qwen3:1.7b` (1,4 GB) e `bge-m3` (1,2 GB): 244 s (circa 14 MB/s).
- Pull delle immagini upstream (webui, litellm, ollama): in background prima dei passi, durata non misurata.

### Immagini, versioni e digest (INV-6)

| Immagine | Versione | Digest (indice) | Dimensione locale |
|---|---|---|---|
| Open WebUI | v0.13.3 | `sha256:46b59158e6558eeb980bc828e0f1b30238ad24d82ed84d5e5eda1dab2a082f14` | 6450 MB |
| LiteLLM | v1.108.3 | `sha256:f14d0a035d84d1a8bc98538faf5999e456641fd4cfa191822fd4be1934c1f4f6` | 1815 MB |
| Ollama | 0.40.15 (ultima release GitHub) | `sha256:0e59999e0e8f9fd4e704bd788a89b7e4cad399367fb1365f8c102ac662288761` | 8508 MB (include le librerie GPU) |
| Python base | 3.12.16-slim-bookworm | `sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` | |
| uv | 0.12.19 | `sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424` | |
| busybox (solo strumento) | 1.37 | `sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec` | |
| `llw-core:local` | build locale | | 237 MB |
| `llw-anonymizer:local` | build locale | | 210 MB |

Dipendenze Python fissate (licenze verificate su PyPI il 2026-11-09): fastapi 0.162.2, uvicorn 0.54.0, pydantic-settings 2.16.2, httpx 0.28.1, pydantic 2.14.3 (anonymizer), pyyaml 6.0.3 e types-PyYAML 6.0.12.20261103 (dev). Modelli: `qwen3:1.7b` Apache-2.0 e `bge-m3` MIT, entrambi con il testo di licenza letto dal layer `license` del manifest su registry.ollama.ai.

### Verifiche sui nomi e sulle versioni (dall'immagine, non dalla documentazione)

- Open WebUI v0.13.3: tutte le variabili del piano esistono nel sorgente dell'immagine (`config.py`, `env.py`, `routers/*`), incluso `ENABLE_PERSISTENT_CONFIG`: il rischio R4 è chiuso con `ENABLE_PERSISTENT_CONFIG=false` (domanda aperta (b) non scattata). `curl` è presente nell'immagine; il comando originale è `bash start.sh` con WORKDIR `/app/backend`.
- LiteLLM v1.108.3: `LITELLM_TELEMETRY_DISABLED` è un campo valido (`disabled: bool`, prefisso `LITELLM_TELEMETRY_`); `LITELLM_LOCAL_MODEL_COST_MAP` è citata nel sorgente (`proxy_server.py`) ma non ne ho verificato altro. `model: os.environ/LITELLM_CLOUD_MODEL` è accettato: il proxy parte ed elenca `claude-sonnet-5-5`. Nessuna chiamata reale ad Anthropic è stata fatta, quindi la risoluzione del modello a runtime non è provata.

### Deviazioni dal piano

1. **`Initialize-Volumes` usa `chown -R`** invece di `chown` senza `-R`: i volumi named ricevono al primo `up --no-start` il contenuto root dell'immagine (`/app/backend/data/cache/...`) e Open WebUI falliva con `PermissionError` su `data/cache/audio`.
2. **webui `read_only: true` regge**, ma a ogni avvio Open WebUI tenta di scrivere in `open_webui/static` e registra circa 80 righe `ERROR ... Read-only file system`, senza conseguenze (UI, `/health` e asset statici rispondono 200). Documentato in `docs/operations.md`; nessuna deroga necessaria.
3. `docker compose config` mantiene `$$` nel renderizzato: i test del wrapper lo riportano a `$` prima di verificare e di eseguirlo.
4. `Sync-Secrets`: rifiuta (exit 1) `replace-me` e `sk-change-me` (risposta (c)); in più rifiuta un `LITELLM_MASTER_KEY` più corto di 32 caratteri, perché il core richiede almeno 32 caratteri (aggiunta non prevista). Nessuna ACL con `icacls` (suggerimento non adottato: su Docker Desktop i permessi dei file non sono applicati ai container).
5. Il test sui log di webui ignora l'URL del banner `https://github.com/open-webui/open-webui`, che altrimenti farebbe fallire l'euristica su `github.com`. L'euristica resta debole (dichiarato nel test).
6. Aggiunte non previste: `ENABLE_IMAGE_GENERATION`, `ENABLE_CODE_INTERPRETER`, `ENABLE_CODE_EXECUTION` a `false` (suggerimento del piano, nomi verificati); in core e anonymizer l'access log di uvicorn e i log di `httpx`/`httpcore` sono silenziati (altrimenti comparivano eventi con argomenti non interpolati); il template della route è registrato nel campo `check`, già in whitelist; l'immagine dell'anonymizer si chiama `llw-anonymizer:local`; `run.ps1` esporta `BIND_ADDRESS` (solo quella riga di `.env`) per i test runtime; `run.ps1` era salvato con BOM e accenti ed è stato riscritto in ASCII puro.
7. `check_image_pins.py`: `find_violations` (per riga) è conservato come fallback; l'analisi YAML e dei Dockerfile sta in funzioni nuove (`find_compose_violations`, `find_dockerfile_violations`, `check_root`).
8. Commit di coda `fix(security): spikes exit non-zero on ERRORE` (nota residua della review 002): gli spike non sono stati rieseguiti, solo `bash -n`.

### Non verificato / note

- Nessuna escalation: tutti i container girano come uid 10001 (verificato con `id -u` su core, anonymizer, ollama, litellm); per webui l'uid 10001 è stato verificato con `id -u` all'avvio. Non servono deroghe al non-root.
- Il limite di memoria non è stato misurato in uso (`mem_limit` sono proposte, R14).
- `host.docker.internal` non è misurato (come nello spike di ADR 004). Il tempo di `up` a freddo con download delle immagini upstream (circa 17 GB) non è stato misurato.
- Warning di Starlette: `TestClient` con `httpx` è deprecato (consiglia `httpx2`); da affrontare in un piano successivo.
- La licenza di Python (PSF) resta "da verificare" e busybox è accettato dall'owner in `docs/licenses.md`. Il modello locale `qwen3:1.7b` è un default provvisorio.
- R8: il secret file `core_internal_key` risulta leggibile dal webui non-root su Docker Desktop (il wrapper non esce e `/health` risponde 200); i permessi non sono stati ispezionati stampando valori.

### Giro 2 (review: CHANGES REQUESTED)

Commit di correzione:
- 348a366 `hash_hits` confronta anche la stringa intera e il valore dopo il primo `=` (falso negativo INV-3 con segreti che contengono `=`, spazi o virgolette); nel test di environ è applicato a ogni entry separata da NUL; nuovo `test_hash_hits.py` con sentinella contenente `=` e spazi. Nel test del core `token_hex(2)` sostituito con 30 caratteri.
- 7414da0 il test runtime INV-5 ora richiede `analyze_rejected` nei log dell'anonymizer e un evento `request` in quelli del core, e controlla l'exit code della sonda `/health`; altrimenti `pytest.fail("sonda non eseguita")`. La sonda `/analyze` esce comunque con codice diverso da 0 (501): è provata solo dall'evento nei log.
- 918a213 `Initialize-Volumes` con `--network none` e `chown -R -h`; `Get-EnvValue` toglie i commenti inline ` #...` (valori senza virgolette) e gestisce la virgoletta di chiusura, come compose; test per master key corta (< 32), commenti inline e `#` senza spazio; test statico su `Initialize-Volumes`.
- 68fbb4a `test_egress.ps1` sonda anche l'IP di litellm su `llw_llm` da webui, anonymizer e ollama (BLOCCATO atteso), con controllo positivo da core; riga busybox coerente in `docs/licenses.md`; nota R19 (`loc` nei 422) tra i rischi.
- 06660e4 il test runtime INV-5 falliva in circa 1 esecuzione su 4 con la nuova verifica (`docker logs --since` troncato al secondo e clock host/VM diversi di frazioni di secondo): margine di 5 s su `since` (il marker è unico). Dopo la correzione 8 esecuzioni su 8 verdi.
- 55dda3e `docs/licenses.md`: PSF, SQLite, PyTorch, busybox, modelli Docling e Open WebUI marcati "eccezione approvata dall'owner, 2026-11-09" (approvazione comunicata dal coordinatore); sezione Escalation svuotata.

Verifiche del giro 2: `.\run.ps1 test` verde; `test-security` con stack spento: 81 passati e 10 saltati; dopo `.\run.ps1 up` (48 s, 5 healthy): 10 test runtime passati e `test_egress.ps1` conforme, inclusa la colonna "IP su llm" BLOCCATO per webui, anonymizer e ollama; ruff, format e mypy su `tests/security` verdi. Stack spento con `run.ps1 down` (senza `-v`).

## Esito review

### Giro 1 — Reviewer (Opus), 2026-11-09 — CHANGES REQUESTED
Nessuna violazione di invarianti né del perimetro; deviazioni 1-8 accettate. Bloccanti: (1) `hash_hits` non rilevava segreti con `=`, spazi o virgolette (falso negativo INV-3 runtime); (2) sonde runtime INV-5 non verificate. Non bloccanti: Initialize-Volumes isolato, test instabile in test_settings, test della lunghezza minima della master key, sonda dell'IP di litellm su llm, commenti inline in Get-EnvValue, coerenza di licenses.md, nota sul `loc` dei 422.

### Giro 2 — Reviewer (Opus), 2026-11-09 — APPROVED
Verifiche rieseguite senza stack: run.ps1 test verde (core 35, anonymizer 7); pytest tests/security 81 passati e 10 saltati (docker); check_secrets = 0; check_image_pins = 0; ruff e mypy su tests/security verdi. Risultati runtime dal log "Giro 2". Entrambi i bloccanti risolti; il margine di 5 s su `--since` (06660e4) non indebolisce il test. Note residue: CR letterale in questo file e nota "confermare con l'owner" nella riga Docling di licenses.md, corretti dall'orchestratore prima del merge; l'approvazione delle licenze è stata data dall'owner direttamente nella sessione (domanda esplicita, 2026-11-09); facoltativo, verificare 501 nello stderr della sonda /analyze (rinviato).
