# 004 — Chat locale e identità (fase 3)

Stato: CHIUSO
Requisiti: F-01, F-02 (solo la scelta del modello; la modalità cloud resta un segnaposto), F-03, F-04 (garantito da Open WebUI, verificato a mano), NF-02, NF-09, F-20 (solo predisposizione: identità disponibile al core) (PRD) · Sezioni TRD: 2.1, 2.5, 3.3, 4.1, 5, 8
Criticità: critica (autenticazione con la chiave interna, identità dagli header, INV-5, INV-8 nella parte "endpoint amministrativi")
Branch: `feat/004-chat-locale`, da `main` dopo il merge di `feat/003-infrastruttura`
ADR di riferimento: 002, 004, 005, 009

> **Prerequisito.** In `main` devono esserci, dal piano 003: `llw_core` con `create_app()`, `Settings` (`core_internal_key: SecretStr` da `/run/secrets`), il logger JSON con whitelist, `/health`, `/ready`, `tests/security/conftest.py` (marker `docker`, `LLW_RUNTIME_TESTS`), `tests/security/_compose.py`, `tests/security/test_logs_no_pii.py` e il servizio `webui` configurato con `OPENAI_API_BASE_URLS=http://core:8000/v1`, `OPENAI_API_KEYS` dal secret `core_internal_key` ed `ENABLE_FORWARD_USER_INFO_HEADERS=true`. Se il piano 003 non è chiuso o una di queste parti manca o ha un nome diverso, l'implementer si ferma e lo segnala. Se ci sono solo differenze di nome (per esempio la firma di `create_app`), si adegua ai nomi reali e lo annota nel Log.

## Obiettivo

Il core diventa il backend OpenAI-compatibile di Open WebUI per la sola modalità locale:
- autentica `webui` con la chiave interna e ricava l'identità dagli header di Open WebUI (ADR 009);
- espone i tre modelli virtuali;
- inoltra `studio-locale` a Ollama, in streaming e senza;
- per gli altri due modelli risponde in italiano che non sono ancora disponibili;
- non chiama mai litellm né anonymizer;
- non scrive mai contenuti nei log.

## Perimetro

- Incluso:
  - dipendenze FastAPI `require_internal_key`, `get_user_context`, `require_user`, `require_admin`; modello `UserContext`;
  - catalogo degli errori in italiano in formato compatibile OpenAI; gli handler di 003 (422, 500, 404, 405) passano al catalogo;
  - `GET /v1/models`, `POST /v1/chat/completions` (`studio-locale` reale, gli altri due modelli come segnaposto);
  - client Ollama con timeout ed errori mappati;
  - variabile `LOCAL_MODEL` passata al core in `compose.yml`;
  - test unit, test di sicurezza (`test_core_auth.py`, estensione di `test_logs_no_pii.py`) e smoke di integrazione su compose reale;
  - procedura di test manuale nel browser;
  - `docs/operations.md`, `README.md`, Stato in `CLAUDE.md`.
- Escluso:
  - retrieval e RAG (`archivio-locale` reale);
  - anonymizer, bozze, approvazione, litellm (`studio-cloud-anonimizzato` reale);
  - registro (F-20);
  - endpoint admin reali (`/rag/status`, `/rag/reindex`, `/audit/export`);
  - JWT firmato `FORWARD_USER_INFO_HEADER_JWT_SECRET` (vedi Domande aperte);
  - filtri `[cliente=…]` (ADR 005);
  - Functions di Open WebUI;
  - F-05 (il caricamento dei documenti è gestito da Open WebUI con `BYPASS_EMBEDDING_AND_RETRIEVAL=true`; il core inoltra il testo che riceve, nessun lavoro dedicato).

## Contesto

- Esistenti (da 003, con i nomi del piano 003):
  - `services/core/llw_core/settings.py`, `logging_json.py`, `main.py` (`create_app()`, middleware `request_id`, handler 422/500), `health.py`;
  - `services/core/tests/`;
  - `tests/security/conftest.py`, `_compose.py`, `test_logs_no_pii.py`;
  - `compose.yml`, `run.ps1`.
- Header di Open WebUI v0.13.3, verificati su sorgente in ADR 009:
  - `X-OpenWebUI-User-Id`, `X-OpenWebUI-User-Name` (URL-encoded), `X-OpenWebUI-User-Email`, `X-OpenWebUI-User-Role`, `X-OpenWebUI-Chat-Id`;
  - `Authorization: Bearer <OPENAI_API_KEYS>`.
  - ADR 009 indica che `get_headers_and_cookies` aggiunge gli header utente anche nella richiesta dell'elenco modelli, ma solo "quando l'utente è noto".
- Nuovi file (proposta del planner):
  - `services/core/llw_core/errors.py`: catalogo, `CoreError`, handler;
  - `services/core/llw_core/auth.py`: chiave interna, `UserContext`, dipendenze;
  - `services/core/llw_core/api/__init__.py`, `api/openai_compat.py` (router `/v1`), `api/admin.py` (factory del router admin, oggi senza route);
  - `services/core/llw_core/models_catalog.py`: modelli virtuali;
  - `services/core/llw_core/chat/schemas.py`, `chat/sse.py`, `chat/local.py`, `chat/placeholder.py`;
  - `services/core/llw_core/llm/ollama.py`;
  - `services/core/tests/test_errors.py`, `test_auth.py`, `test_models.py`, `test_ollama_client.py`, `test_chat_completions.py`, `test_chat_streaming.py`, `test_routes_protected.py`;
  - `tests/security/test_core_auth.py`, `tests/security/_webui_probe.py`;
  - `tests/integration/conftest.py`, `tests/integration/test_chat_local_smoke.py`.
- Convenzioni (le stesse di 003):
  - codice in inglese, testi per l'utente in italiano;
  - `.ps1` e script inviati via stdin in ASCII puro;
  - nessun segreto o contenuto in stdout, nei log o negli assert: si usa `pytest.fail("<messaggio fisso>")` e mai `assert marker not in text`;
  - mai `--showlocals` né `-l`;
  - `mypy --strict`, `ruff`;
  - ogni nuova dipendenza va in `docs/licenses.md` (nessuna è prevista: bastano `fastapi`, `httpx` e `pydantic` già presenti).

### Decisione: endpoint nativo di Ollama `/api/chat` (non `/v1/chat/completions` di Ollama)

Motivi:
1. Il core deve comunque **produrre** il proprio SSE: il nome del modello virtuale, i codici d'errore italiani e, in futuro, la riscrittura delle citazioni in streaming (TRD §2.6, `archivio-locale`). Con l'endpoint compatibile di Ollama dovremmo comunque analizzare e rigenerare i chunk, ereditandone le differenze di formato tra versioni.
2. `/api/chat` restituisce `prompt_eval_count`, `eval_count` e `done_reason` nell'ultimo oggetto, cioè i conteggi di token da loggare.
3. Permette `think` (rilevante per la famiglia qwen3), `keep_alive` e `options` (`num_predict`, `num_ctx`) senza estensioni non standard.
4. Lo streaming NDJSON (un oggetto JSON per riga) è più semplice e robusto da analizzare dell'SSE.

Costo: una traduzione esplicita, coperta da test, dei parametri OpenAI (`temperature`, `top_p`, `max_tokens`→`num_predict`, `stop`, `seed`) e del formato di risposta. Gli altri parametri vengono ignorati senza errore.

## Passi

Ogni passo è un commit. Comandi da eseguire dalla radice del repository in PowerShell 5.1 (salvo diversa indicazione). I test mirati usano `uv run --directory services/core pytest …`, in modo che valga la configurazione pytest del core.

### 1. Catalogo degli errori in italiano e formato compatibile OpenAI (NF-09)

- File:
  - `services/core/llw_core/errors.py` (nuovo);
  - `services/core/llw_core/main.py`: registrazione degli handler;
  - `services/core/tests/test_errors.py` (nuovo);
  - test di 003 sul 422 e sul 500, da adeguare al nuovo formato senza indebolirli.
- `errors.py`:
  - `class ErrorCode(StrEnum)` con i codici: `auth_invalid`, `user_identity_missing`, `forbidden_admin`, `model_not_found`, `invalid_request`, `not_found`, `method_not_allowed`, `local_model_unavailable`, `local_model_missing`, `local_model_timeout`, `local_model_error`, `internal_error`.
  - Per ogni codice, una voce `ErrorSpec(status: int, type: str, message: str)` in un dizionario `CATALOG: Final[Mapping[ErrorCode, ErrorSpec]]`. Il `type` segue OpenAI: `authentication_error`, `permission_error`, `invalid_request_error`, `not_found_error`, `api_error`.
  - Testi proposti (da rivedere in review; tutti costanti, **senza interpolazione di input**):

    | Codice | Status | Messaggio |
    |---|---|---|
    | `auth_invalid` | 401 | "Accesso non autorizzato: chiave interna mancante o non valida." |
    | `user_identity_missing` | 400 | "Richiesta rifiutata: Open WebUI non ha inviato l'identità dell'utente. Contattare l'amministratore." |
    | `forbidden_admin` | 403 | "Operazione riservata agli amministratori." |
    | `model_not_found` | 404 | "Modello non disponibile. Modelli disponibili: studio-locale, archivio-locale, studio-cloud-anonimizzato." |
    | `invalid_request` | 422 | "Richiesta non valida." |
    | `not_found` | 404 | "Risorsa non trovata." |
    | `method_not_allowed` | 405 | "Metodo non consentito." |
    | `local_model_unavailable` | 503 | "Il modello locale non è raggiungibile. Riprovare tra qualche istante; se il problema persiste, verificare che il servizio ollama sia attivo." |
    | `local_model_missing` | 503 | "Il modello locale non è installato. L'amministratore deve eseguire .\run.ps1 models-pull." |
    | `local_model_timeout` | 504 | "Il modello locale non ha risposto in tempo. Riprovare con una richiesta più breve." |
    | `local_model_error` | 502 | "Errore del modello locale. Riprovare." |
    | `internal_error` | 500 | "Errore interno del servizio." |

  - `class CoreError(Exception)`: costruttore `(code: ErrorCode)`; `__str__` restituisce solo il codice.
  - `def error_body(code) -> dict`: restituisce `{"error":{"message":…, "type":…, "code":…}}`.
  - `def error_response(code) -> JSONResponse`: per `auth_invalid` aggiunge `WWW-Authenticate: Bearer`.
- `main.py`:
  - handler per `CoreError`;
  - `RequestValidationError` → `invalid_request` (resta l'assenza di `input` voluta da 003: il corpo **non** contiene `detail` con gli input);
  - `StarletteHTTPException` 404/405 → `not_found`/`method_not_allowed`; altri status → `internal_error` con lo stesso status;
  - eccezioni generiche → `internal_error`.
  - Log: `event="request_error"`, `error_type=<code>`, mai il messaggio dell'eccezione.
- Test:
  - ogni `ErrorCode` ha una voce nel catalogo con messaggio non vuoto, status coerente e `type` in un insieme ammesso;
  - nessun messaggio contiene `{` o `%` (niente interpolazione);
  - il formato di ogni handler (`error.message`, `error.type`, `error.code`);
  - il 422 non contiene l'input inviato (marker generato a runtime, `pytest.fail` fisso);
  - 404 su un path inesistente in italiano;
  - 500 da una route di test aggiunta con `app.add_api_route` senza dettagli.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_errors.py -v
  .\run.ps1 test
  ```

### 2. Autenticazione con la chiave interna e identità (ADR 009, INV-8 per la parte admin)

- File:
  - `services/core/llw_core/auth.py` (nuovo);
  - `services/core/llw_core/api/__init__.py`, `api/admin.py` (nuovi);
  - `services/core/llw_core/main.py`;
  - `services/core/llw_core/logging_json.py`: aggiunta di `user_id` alla whitelist;
  - `services/core/tests/test_auth.py`, `test_routes_protected.py`, `test_logging_json.py` (aggiornamento);
  - `tests/security/test_core_auth.py` (nuovo).
- `auth.py`:
  - All'avvio (lifespan o `create_app`) si calcola `app.state.internal_key_digest = sha256(settings.core_internal_key.get_secret_value().encode()).digest()`. La stringa in chiaro non viene conservata in `app.state`.
  - `async def require_internal_key(request: Request) -> None`:
    - legge `Authorization`;
    - accetta solo lo schema `Bearer` (case-insensitive) seguito da un token non vuoto;
    - calcola `sha256(token.encode("utf-8"))` e lo confronta con `hmac.compare_digest(candidate, app.state.internal_key_digest)`: confronto a tempo costante su digest di lunghezza fissa, senza rivelare la lunghezza della chiave;
    - header mancante, malformato o chiave errata → `CoreError(auth_invalid)`;
    - log `event="auth_rejected"`, `outcome="missing"|"malformed"|"invalid"`. Mai il valore dell'header.
    - **Non** usare `fastapi.security.HTTPBearer`: in alcune versioni risponde 403 con un messaggio inglese.
  - `class UserContext(BaseModel)` (`frozen=True`):
    - `user_id: str`;
    - `role: str | None`;
    - `name: str | None = Field(default=None, repr=False)`, valore URL-decodificato con `urllib.parse.unquote`;
    - `email: str | None = Field(default=None, repr=False)`;
    - `chat_id: str | None`.
    - Vincolo proposto [SUGGERIMENTO]: `user_id` e `chat_id` lunghi da 1 a 128 caratteri e senza caratteri di controllo; altrimenti `user_identity_missing`.
  - `def get_user_context(request) -> UserContext | None`: legge i cinque header; se manca `X-OpenWebUI-User-Id` (o è vuoto) restituisce `None`.
  - `def require_user(ctx = Depends(get_user_context)) -> UserContext`: `None` → `CoreError(user_identity_missing)`. Imposta `request.state.user_id`, così il middleware di 003 lo include nel log `request`.
  - `def require_admin(user = Depends(require_user)) -> UserContext`: `user.role != "admin"` (anche `None`) → `CoreError(forbidden_admin)`.
  - Ordine garantito: chiave (401) → identità (400) → ruolo (403). La chiave è una dipendenza del **router**, quindi viene valutata prima delle dipendenze della route.
- Struttura dei router:
  - `api/openai_compat.py`: `router = APIRouter(prefix="/v1", dependencies=[Depends(require_internal_key)])`. Le route sono aggiunte ai passi 3 e 5.
  - `api/admin.py`: `def make_admin_router(prefix: str = "") -> APIRouter` con `dependencies=[Depends(require_internal_key), Depends(require_admin)]`. Oggi non registra route.
  - `/health` e `/ready` restano sul router di 003, senza dipendenze.
- **Decisione: nessun endpoint admin di prova in produzione.** Motivi:
  - gli endpoint admin reali (`/rag/status`, `/rag/reindex`, `/audit/export`) arrivano con i rispettivi piani;
  - un endpoint fittizio aggiungerebbe superficie senza valore;
  - i test possono verificare `require_admin` creando un'istanza di `create_app()` e montando `make_admin_router()` con una route di prova (`GET /admin-probe`), cioè esattamente il meccanismo che useranno gli endpoint futuri.
- `logging_json.py`: aggiunge `user_id` alla whitelist. Il middleware `request` lo valorizza da `request.state.user_id` se presente. `name`, `email` e `role` **non** entrano nella whitelist.
- `main.py`: `include_router(openai_compat.router)`.
  - [SUGGERIMENTO] `FastAPI(docs_url=None, redoc_url=None, openapi_url=None)` nel core, perché l'API è interna e non serve una documentazione non autenticata. Se non viene adottato, quei tre path vanno nell'allowlist del test strutturale.
- Test unit (`test_auth.py`):
  - senza `Authorization` → 401, `WWW-Authenticate: Bearer`, codice `auth_invalid`, messaggio italiano;
  - schema `Basic` → 401;
  - `Bearer` vuoto → 401;
  - chiave errata della stessa lunghezza e di lunghezza diversa → 401;
  - chiave corretta → la route di prova risponde;
  - `UserContext` da header completi, con nome URL-encoded decodificato;
  - `repr(UserContext)` senza nome ed email (marker, `pytest.fail` fisso);
  - `require_user` senza user id → 400 `user_identity_missing`;
  - `require_admin` con `role=user`, `role=pending` o senza ruolo → 403; con `admin` → 200;
  - i log di un 401 non contengono il token inviato e quelli di una richiesta autenticata contengono `user_id`, ma non nome ed email.
  - La chiave dei test è sintetica, generata con `secrets.token_hex(32)` e scritta in `tmp_path` come secret (vedi R10 di 003).
- Test strutturale (`test_routes_protected.py`): per ogni `APIRoute` di `create_app()`, tranne l'allowlist `{"/health", "/ready"}`, la funzione `require_internal_key` deve comparire nell'albero di `route.dependant.dependencies`, visitato ricorsivamente. Protegge in automatico anche gli endpoint futuri.
- `tests/security/test_core_auth.py` (parte statica e unit, sempre eseguita):
  - senza chiave → 401;
  - chiave errata → 401;
  - chiave valida senza `X-OpenWebUI-User-Id` su `/v1/chat/completions` → 400;
  - non admin su un endpoint admin (router di prova da `make_admin_router`) → 403, admin → 200;
  - chiave errata **e** ruolo admin → 401: l'header di ruolo non scavalca la chiave;
  - `/health` e `/ready` (con dipendenze finte) → 200 senza chiave;
  - nessun handler di autenticazione registra nei log il valore di `Authorization`.
  - Il test su `/v1/chat/completions` richiede il passo 5: fino ad allora, nel commit di questo passo, si usa una route di prova con `require_user`; al passo 5 il test viene riportato sull'endpoint reale.
- [SUGGERIMENTO] Parte runtime di `test_core_auth.py` (`@pytest.mark.docker`): con `_webui_probe` (passo 7), dal namespace di `webui` una richiesta senza chiave e una con chiave errata a `http://core:8000/v1/models` → 401.
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_auth.py tests/test_routes_protected.py -v
  uv run --project services/core pytest tests/security/test_core_auth.py -v
  .\run.ps1 test
  ```

### 3. `GET /v1/models` con i tre modelli virtuali

- File: `services/core/llw_core/models_catalog.py`, `services/core/llw_core/api/openai_compat.py`, `services/core/tests/test_models.py`.
- `models_catalog.py`:
  - `class VirtualModel(StrEnum)`: `STUDIO_LOCALE = "studio-locale"`, `ARCHIVIO_LOCALE = "archivio-locale"`, `STUDIO_CLOUD_ANONIMIZZATO = "studio-cloud-anonimizzato"`;
  - `def resolve(name: str) -> VirtualModel | None`.
- `GET /v1/models`: `{"object":"list","data":[{"id":…,"object":"model","created":<costante>,"owned_by":"llw"}, …]}`, nell'ordine dei tre modelli.
  - **Richiede solo la chiave interna, non l'identità.** Open WebUI aggiunge gli header utente solo se l'utente è noto e può chiedere l'elenco modelli anche senza utente (all'avvio o dalla cache): rendere l'identità obbligatoria qui rischierebbe di nascondere i modelli (R2).
  - Se gli header sono presenti, `user_id` finisce comunque nel log tramite `get_user_context`, che è opzionale.
- Test:
  - con chiave → 200, esattamente i tre id, `object == "list"`;
  - senza chiave → 401;
  - con chiave e senza header utente → 200;
  - nessuna chiamata HTTP in uscita (transport che fallisce su qualunque richiesta).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_models.py -v
  ```

### 4. Client Ollama, impostazioni e `LOCAL_MODEL` nel compose

- File:
  - `services/core/llw_core/llm/__init__.py`, `llm/ollama.py`;
  - `services/core/llw_core/settings.py`;
  - `services/core/llw_core/main.py` (client HTTP nel lifespan);
  - `compose.yml` (environment del core);
  - `services/core/tests/test_ollama_client.py`, `test_settings.py` (aggiornamento).
- `settings.py`, nuovi campi:
  - `local_model: str` **obbligatorio** (`min_length=1`, letto da `LOCAL_MODEL`): se manca, il servizio non parte (TRD §5);
  - `ollama_connect_timeout_s: float = 5.0`;
  - `ollama_read_timeout_s: float = 300.0` (attesa massima tra due chunk; in non-streaming, per l'intera risposta) [SUGGERIMENTO: valori da tarare su CPU, R3];
  - `ollama_think: bool = False` [SUGGERIMENTO: il ragionamento di qwen3 su CPU aumenta molto la latenza; in ogni caso il core inoltra solo `message.content`, mai `message.thinking`].
- `compose.yml`, servizio `core`:
  - `environment`: `LOCAL_MODEL: ${LOCAL_MODEL:-qwen3:1.7b}`, coerente con `.env.example` di 003;
  - nessun'altra modifica, né a reti né a segreti.
  - Dopo la modifica, `test_secrets.py`, `test_networks.py` e `test_webui_config.py` di 003 devono restare verdi senza toccarli.
- `main.py`:
  - un solo `httpx.AsyncClient` per l'app, creato nel lifespan e salvato in `app.state`, con `base_url=settings.ollama_url` e `httpx.Timeout(connect=…, read=…, write=10, pool=5)`;
  - `create_app(..., http_transport: httpx.AsyncBaseTransport | None = None)` (o il meccanismo equivalente già introdotto da 003 per `/ready`) inietta il transport in **tutti** i client del core, così i test vedono ogni chiamata in uscita;
  - nessun client verso litellm né anonymizer viene usato nel percorso di chat.
- `llm/ollama.py`, `class OllamaClient`:
  - `async def chat(model, messages, options, think) -> OllamaResult`: `POST /api/chat` con `stream=false`. Restituisce `content`, `done_reason`, `prompt_eval_count`, `eval_count`.
  - `def chat_stream(...) -> AsyncIterator[OllamaChunk]`: `client.stream("POST", "/api/chat", json={…, "stream": True})`.
    - Prima di restituire il primo elemento controlla lo status (così gli errori di connessione e di status arrivano **prima** dell'inizio dello stream SSE).
    - Poi itera `aiter_lines()` facendo il parsing JSON riga per riga.
    - Un oggetto con chiave `error` a metà stream → `CoreError(local_model_error)`.
    - L'ultimo oggetto (`done: true`) porta `done_reason` e i conteggi.
    - Lo stream si chiude sempre (`async with`), anche quando il client si disconnette.
  - Mappatura degli errori:
    - `httpx.ConnectError`/`ConnectTimeout` → `local_model_unavailable`;
    - `ReadTimeout`/`PoolTimeout` → `local_model_timeout`;
    - 404 da Ollama (modello non presente) → `local_model_missing`;
    - altri status 4xx/5xx o JSON non valido → `local_model_error`.
  - Il corpo delle risposte di errore di Ollama **non** viene letto nei log né propagato: può contenere il prompt.
  - Log `event="ollama_call"` con `outcome`, `duration_ms`, `error_type`; nessun contenuto.
- Test (`httpx.MockTransport`):
  - payload inviato corretto: `model == settings.local_model`, `stream`, `think`, mappatura di `temperature`, `top_p`, `max_tokens`→`options.num_predict`, `stop`, `seed`; i parametri sconosciuti non vengono inoltrati;
  - non-streaming: contenuto e conteggi;
  - streaming: NDJSON a più righe, riga vuota tollerata, ultimo oggetto con conteggi;
  - errore a metà stream;
  - `ConnectError` → `local_model_unavailable`;
  - `ReadTimeout` → `local_model_timeout`;
  - 404 → `local_model_missing`;
  - 500 con il marker nel corpo → `local_model_error`, e il marker non compare nei log;
  - `LOCAL_MODEL` mancante → `Settings` non valido (messaggio senza valori).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_ollama_client.py tests/test_settings.py -v
  uv run --project services/core pytest tests/security -v
  docker compose config --quiet
  ```

### 5. `POST /v1/chat/completions`: `studio-locale`, segnaposto, SSE

- File:
  - `services/core/llw_core/chat/__init__.py`, `chat/schemas.py`, `chat/sse.py`, `chat/local.py`, `chat/placeholder.py`;
  - `services/core/llw_core/api/openai_compat.py`;
  - `services/core/llw_core/logging_json.py` (whitelist);
  - `services/core/tests/test_chat_completions.py`, `test_chat_streaming.py`;
  - `tests/security/test_core_auth.py` (il test dell'identità passa sull'endpoint reale).
- `schemas.py`:
  - `ChatMessage`:
    - `role: Literal["system","user","assistant","tool"]`;
    - `content: str | list[ContentPart] | None = Field(repr=False)`;
    - `model_config = ConfigDict(extra="ignore")`.
  - `ContentPart`: `type`, `text: str | None` (repr=False).
    - Le parti `text` vengono concatenate.
    - Le parti non testuali (immagini) vengono ignorate e contate [SUGGERIMENTO: in alternativa un errore italiano dedicato, da decidere in review].
  - `ChatCompletionRequest`:
    - `model: str`, `messages: list[ChatMessage]` (min 1), `stream: bool = False`;
    - opzionali `temperature`, `top_p`, `max_tokens`, `stop`, `seed`, `stream_options`;
    - `extra="ignore"`: Open WebUI invia campi aggiuntivi che non devono causare errori.
  - Modelli di risposta (`chat.completion`, `chat.completion.chunk`) come `TypedDict` o `BaseModel`, serializzati con `model_dump(exclude_none=True)`.
- Route `POST /v1/chat/completions`, con dipendenze `require_internal_key` (dal router) e `require_user`:
  1. `resolve(request.model)`; `None` → `CoreError(model_not_found)` (404). Il nome richiesto **non** finisce nel messaggio né nei log: nel log va `outcome="unknown_model"`.
  2. `ARCHIVIO_LOCALE` o `STUDIO_CLOUD_ANONIMIZZATO` → `placeholder.respond(model, stream)`. **Nessuna** chiamata di rete.
     - Testi [proposta]:
       - "La modalità «Archivio locale» non è ancora disponibile. Usare «studio-locale»."
       - "La modalità «Cloud anonimizzato» non è ancora disponibile: nessun dato è stato inviato. Usare «studio-locale»."
     - In streaming: chunk con il ruolo, un chunk di contenuto, chunk finale `finish_reason:"stop"`, `[DONE]`.
     - Senza streaming: `chat.completion` con lo stesso testo e `usage` a zero.
  3. `STUDIO_LOCALE` → `local.complete(...)`, che usa `OllamaClient`.
- `sse.py`:
  - `format_event(obj) -> bytes`: `b"data: " + json.dumps(obj, ensure_ascii=False, separators=(",",":")).encode() + b"\n\n"`;
  - `DONE = b"data: [DONE]\n\n"`.
  - Sequenza di uno stream riuscito:
    1. chunk iniziale `{"id":"chatcmpl-<uuid4hex>","object":"chat.completion.chunk","created":<int>,"model":"studio-locale","choices":[{"index":0,"delta":{"role":"assistant","content":""},"finish_reason":null}]}`;
    2. un chunk `delta.content` per ogni chunk di Ollama con contenuto non vuoto;
    3. chunk finale con `delta: {}` e `finish_reason` mappato (`stop`→`stop`, `length`→`length`, altro→`stop`);
    4. se `stream_options.include_usage` è vero, un chunk con `choices: []` e `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`) [SUGGERIMENTO: valutare se inviarlo sempre: Open WebUI mostra l'uso se lo riceve];
    5. `[DONE]`.
    - Il campo `model` restituito è sempre il nome virtuale, mai il modello Ollama.
  - `StreamingResponse(media_type="text/event-stream", headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})`.
  - **Errori prima dello stream** (connessione, 404, timeout del primo byte): il generatore di Ollama viene avviato e il primo elemento viene atteso **prima** di creare la `StreamingResponse`. In caso di errore si restituisce la risposta JSON del catalogo con lo status corretto, che Open WebUI mostra come errore.
  - **Errori a metà stream**: si emette `data: {"error":{"message":…,"type":…,"code":…}}` seguito da `[DONE]`, poi lo stream si chiude. La resa in Open WebUI va verificata (R1).
- Non-streaming: `{"id","object":"chat.completion","created","model","choices":[{"index":0,"message":{"role":"assistant","content":…},"finish_reason":…}],"usage":{…}}`.
- Disconnessione del client: `asyncio.CancelledError` o `GeneratorExit` chiudono lo stream di Ollama (che smette di generare); log `outcome="client_disconnected"`.
- Log (whitelist estesa in `logging_json.py`): `event="chat_completion"` con:
  - `request_id`, `user_id`, `model` (solo il nome virtuale, un valore del `StrEnum`), `stream`, `outcome` (`ok`, `placeholder`, `unknown_model`, `error`, `client_disconnected`), `error_type`;
  - `count` (numero di messaggi), `prompt_chars`, `completion_chars`, `prompt_tokens`, `completion_tokens`;
  - `duration_ms`, `ttft_ms`.
  - `chat_id` **non** viene loggato [SUGGERIMENTO: aggiungerlo quando servirà al registro].
  - Mai contenuti, nomi, email né corpi upstream. I nuovi campi vanno aggiunti al test della whitelist.
- Test (`test_chat_completions.py`, `test_chat_streaming.py`), con un transport mock che risponde a `ollama:11434` e **fallisce con `pytest.fail("chiamata a <host>")`** per qualunque altro host (`litellm`, `anonymizer`); registra inoltre l'elenco delle richieste:
  - `studio-locale` senza streaming: 200, formato OpenAI, contenuto e `usage` dalla risposta finta, `model == "studio-locale"`; una sola richiesta, a `/api/chat`.
  - `studio-locale` in streaming:
    - `content-type: text/event-stream`;
    - parsing di tutte le righe `data:`; primo chunk con `role`; concatenazione dei `delta.content` uguale al testo finto;
    - ultimo chunk JSON con `finish_reason`; ultima riga `[DONE]`;
    - ogni chunk ha `object == "chat.completion.chunk"` e lo stesso `id`.
  - `include_usage` → chunk di uso presente.
  - Errori prima dello stream (`ConnectError`, 404, `ReadTimeout`), sia in streaming sia senza: status 503/503/504 e corpo `{"error":{…}}` italiano.
  - Errore a metà stream: evento `error` seguito da `[DONE]`.
  - `archivio-locale` e `studio-cloud-anonimizzato`, con e senza streaming: testo italiano "non ancora disponibile" e **zero richieste** nel transport.
  - Modello sconosciuto → 404 `model_not_found`, zero richieste.
  - In modalità `studio-locale` nessuna richiesta verso `litellm` né `anonymizer` (controllo esplicito sull'elenco delle richieste, oltre al `fail` del transport).
  - Senza `X-OpenWebUI-User-Id` → 400 prima di qualunque chiamata a Ollama.
  - Contenuto come lista di parti testuali → concatenato correttamente.
  - Campi extra sconosciuti nel corpo → accettati.
  - Log: un evento `chat_completion` con `user_id`, conteggi e durata, e senza testo (marker nel prompt e nella risposta finta, `pytest.fail` fisso).
- Verifica:
  ```powershell
  uv run --directory services/core pytest tests/test_chat_completions.py tests/test_chat_streaming.py -v
  uv run --project services/core pytest tests/security/test_core_auth.py -v
  .\run.ps1 test
  ```

### 6. Estensione di `tests/security/test_logs_no_pii.py` (INV-5) ai nuovi endpoint

- File: `tests/security/test_logs_no_pii.py`, `tests/security/_webui_probe.py` (nuovo, usato anche al passo 7).
- Modalità unit, con la stessa cattura di 003 (handler su `io.StringIO`, più `capsys`) e `marker = f"MARKER-PII-{uuid4()}"`:
  - `/v1/chat/completions` `studio-locale`, con e senza streaming:
    - marker nel messaggio `system`, nel messaggio `user` (stringa e lista di parti), negli header `X-OpenWebUI-User-Name` (URL-encoded) e `X-OpenWebUI-User-Email`;
    - Ollama finto che restituisce il marker nel contenuto (non-streaming e chunk NDJSON).
  - Errori:
    - Ollama 500 con il marker nel corpo dell'errore;
    - `ReadTimeout`; errore a metà stream con il marker nell'oggetto `error` di Ollama;
    - modello sconosciuto con il marker come nome;
    - corpo non valido (422) con il marker;
    - header `Authorization: Bearer <marker>` (chiave errata).
  - Segnaposto `archivio-locale` e `studio-cloud-anonimizzato` con il marker nel prompt.
  - `/v1/models` con il marker negli header utente.
- Verifiche:
  - marker assente da log, stdout e stderr;
  - nelle risposte di errore (500/503/404/401/422) il marker è assente anche dal **corpo della risposta**: il core non propaga corpi upstream né echi dell'input;
  - controllo positivo: il log `chat_completion` è presente e contiene `user_id`, per dimostrare che la cattura funziona.
  - Fallimenti solo con `pytest.fail("marker trovato in <dove>")`.
- `_webui_probe.py`, helper per i test runtime:
  - `run_in_webui(script: str) -> dict`: esegue `docker compose exec -T webui python -` passando lo script via **stdin** (`subprocess.run(..., input=script.encode("ascii"))`, così non c'è quoting di PowerShell);
  - lo script, generato dal test:
    - legge `/run/secrets/core_internal_key` senza stamparlo;
    - fa la richiesta con `urllib.request` a `http://core:8000/...` con `Authorization` e header utente sintetici (`X-OpenWebUI-User-Id: smoke-<uuid>`);
    - stampa **una sola riga JSON** con soli metadati: `status`, `content_type`, `chunks`, `chars`, `done`, `error_code`;
  - `run_in_webui` analizza quella riga, non stampa mai l'output grezzo e non lo inserisce nei messaggi d'errore.
  - Motivo della scelta rispetto a busybox con `--network container:`: busybox condivide solo la rete, non il filesystem, quindi non vede `/run/secrets/core_internal_key` di webui; altrimenti bisognerebbe leggere la chiave sull'host e passarla come argomento, visibile in `docker inspect` e negli eventi.
- Modalità runtime (`@pytest.mark.docker`):
  1. `t0` (UTC);
  2. con `_webui_probe`, una richiesta `studio-locale` in streaming con il marker nel prompt e negli header nome ed email. L'esito può essere 200 o 503 `local_model_missing` se il modello non è scaricato: il controllo dei log vale in entrambi i casi;
  3. una richiesta con chiave errata contenente il marker;
  4. `docker compose logs --no-color --since <t0>` di **tutti** i servizi: marker assente.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_logs_no_pii.py -v
  .\run.ps1 up
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/security/test_logs_no_pii.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  ```

### 7. Smoke di integrazione su compose reale e test manuale nel browser

- File:
  - `tests/integration/__init__.py` (se serve a pytest);
  - `tests/integration/conftest.py`: aggiunge `tests/security` a `sys.path` per `_webui_probe`, registra il marker `docker` e salta senza `LLW_RUNTIME_TESTS=1`, con la stessa logica di `tests/security/conftest.py`;
  - `tests/integration/test_chat_local_smoke.py`;
  - `docs/operations.md` (sezione del test manuale).
- `test_chat_local_smoke.py` (`@pytest.mark.docker`):
  1. Precondizioni:
     - i 5 container sono `running`/`healthy` (`docker compose ps --format json`);
     - il modello è presente: `docker compose exec -T ollama ollama list` contiene il valore di `LOCAL_MODEL`. Il valore si ricava da `docker compose exec -T core printenv LOCAL_MODEL`, che non è un segreto;
     - se una precondizione manca, il test **fallisce** con un messaggio italiano esplicito ("modello non scaricato: eseguire .\run.ps1 models-pull"). Non viene saltato.
  2. `t0`; tramite `_webui_probe`:
     - `GET /v1/models` con chiave → 200 e i tre id;
     - `POST /v1/chat/completions` `studio-locale`, `stream: true`, prompt sintetico ASCII con marker ("Rispondi solo con la parola OK. MARKER-PII-<uuid>"), `max_tokens` basso (per esempio 32) per limitare la latenza su CPU;
     - attesi: `status == 200`, `content_type` che inizia con `text/event-stream`, `chunks >= 1`, `chars > 0`, `done == true` (ricevuto `[DONE]`);
     - timeout della probe: 300 s [SUGGERIMENTO, R3];
     - `POST` non-streaming con lo stesso schema → 200 e `chars > 0`;
     - `archivio-locale` → 200 con risposta segnaposto (`chars > 0`).
  3. `docker compose logs --no-color --since <t0> core`, e poi tutti i servizi: marker assente (`pytest.fail` fisso);
     - controllo positivo: nei log del core c'è almeno un evento `chat_completion` con `outcome == "ok"` e `user_id` uguale all'id sintetico.
- Test manuale nel browser, da documentare in `docs/operations.md` e da registrare nel Log del piano:
  1. `.\run.ps1 up`, poi `.\run.ps1 models-pull` se il modello non c'è;
  2. aprire `http://127.0.0.1:3000` e creare il primo account, che diventa admin;
  3. Pannello di amministrazione → Impostazioni → Connessioni: un'unica connessione OpenAI verso `http://core:8000/v1`, con i tre modelli;
  4. nuova chat con `studio-locale`, scrivere "Ciao, rispondi in una frase": la risposta arriva in streaming e il pulsante di stop interrompe la generazione;
  5. scegliere `archivio-locale` e poi `studio-cloud-anonimizzato`: compare il messaggio "non ancora disponibile";
  6. `docker compose stop ollama`, inviare un messaggio con `studio-locale`: compare l'errore italiano "Il modello locale non è raggiungibile…"; poi `docker compose start ollama`;
  7. `.\run.ps1 logs` (o `docker compose logs core`): nessun testo dei messaggi; il campo `user_id` corrisponde all'id dell'utente (questo conferma a runtime l'inoltro degli header, che ADR 009 indica come verificato solo sul sorgente);
  8. [SUGGERIMENTO, F-04] creare un secondo utente non admin e verificare che non veda la chat del primo.
- Verifica:
  ```powershell
  .\run.ps1 up
  .\run.ps1 models-pull
  $env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
  .\run.ps1 test-security
  ```
  In Git Bash: `LLW_RUNTIME_TESTS=1 uv run --project services/core pytest tests/integration -m docker -v`.
- [SUGGERIMENTO] Un comando `.\run.ps1 test-integration` che esegua il blocco sopra. Non è richiesto: se viene aggiunto, `run.ps1` resta ASCII e la tabella dei comandi va aggiornata.

### 8. Documentazione e Stato

- File: `docs/operations.md`, `README.md`, `CLAUDE.md` (Stato e tabella Comandi se cambia), `docs/plans/004-chat-locale.md` (Log).
- `docs/operations.md`:
  - i tre modelli virtuali e cosa fanno oggi;
  - la chiave interna (`secrets/core_internal_key`, generata da `up`, usata da webui; rigenerarla richiede il riavvio di webui e core);
  - significato degli errori italiani più frequenti e rimedio (`local_model_missing` → `models-pull`; `local_model_unavailable` → stato di ollama; `local_model_timeout` → latenza su CPU, richieste più brevi; `user_identity_missing` → controllare `ENABLE_FORWARD_USER_INFO_HEADERS`);
  - test manuale del passo 7; smoke di integrazione;
  - latenza attesa su CPU (tempi misurati nel Log).
- `README.md`: "Avvio rapido" aggiornato (up, models-pull, login, scelta di `studio-locale`); nota sullo stato dei modelli `archivio-locale` e `studio-cloud-anonimizzato`.
- `CLAUDE.md`, Stato:
  - "Piano 004 (chat locale e identità, fase 3): completato, in attesa di review";
  - "Servizi implementati: core con autenticazione con chiave interna, identità da header, /v1/models e /v1/chat/completions per studio-locale (archivio e cloud come segnaposto); anonymizer skeleton".
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  uv run --project services/core python tests/security/check_secrets.py
  uv run --project services/core python tests/security/check_image_pins.py
  git status
  ```

### 9. Prompt di sistema fisso per `studio-locale` e correzione del log `ollama_call` (decisione owner 2026-11-10)

Aggiunto dopo il test manuale: a "Che modello sei?" qwen3:1.7b ha risposto "GPT-3.5-Turbo di OpenAI" (allucinazione: il core non inviava alcun prompt di sistema). La richiesta e rimasta in locale (litellm non ha ricevuto nulla).

- A) Prompt di sistema:
  - File: `services/core/llw_core/chat/prompt.py` (costante `SYSTEM_PROMPT`, in italiano, senza dati reali), `chat/local.py`, test.
  - Il testo dice che l'assistente e "l'assistente locale dello studio", basato su un modello open che gira sul computer dello studio, senza invii a servizi esterni; non deve attribuirsi modelli o aziende di cui non e certo; risponde in italiano salvo diversa richiesta; non presenta come certe informazioni giuridiche non verificate.
  - Il core lo antepone sempre come primo messaggio `system`; i `system` del client restano dopo, nell'ordine originale.
  - Solo `studio-locale`: i segnaposto restano invariati (zero rete).
  - Mai nei log (nessun flag aggiuntivo).
  - Test: il finto Ollama riceve il prompt come primo messaggio e i `system` del client dopo; INV-5 esteso (il testo del prompt non compare nei log, unit e runtime).
- B) Log `ollama_call`: dopo il chunk finale `done` il consumer chiude il generatore e `_logged` registrava `client_disconnected`. Ora l'esito e `ok` se `done` e stato ricevuto; `client_disconnected` solo se la chiusura avviene prima. Test di regressione sullo stream completo; `test_disconnect.py` resta verde.
- Verifica: `.\run.ps1 test`, parte statica di `test-security`, ricostruzione del solo core (`docker compose --progress plain -f compose.yml up -d --build --wait core`) e prova "Che modello sei?" via sonda.

## Criteri di accettazione

- [x] `.\run.ps1 test` verde (ruff, `mypy --strict`, pytest su core e anonymizer).
- [x] `uv run --project services/core pytest tests/security` verde senza stack; mypy e ruff su `tests/security` verdi come in CI.
- [x] `test_core_auth.py`: senza chiave → 401, chiave errata → 401, chiave valida senza `X-OpenWebUI-User-Id` su `/v1/chat/completions` → 400, non admin su un endpoint admin → 403, chiave errata con ruolo admin → 401; `/health` e `/ready` aperti.
- [x] `test_routes_protected.py`: ogni route diversa da `/health` e `/ready` dipende da `require_internal_key`.
- [x] Confronto della chiave con `hmac.compare_digest` su digest SHA-256 (verificato in review); nessun uso di `HTTPBearer`.
- [x] Tutte le risposte d'errore del core hanno la forma `{"error":{"message","type","code"}}` con messaggio italiano preso dal catalogo; nessun messaggio interpola input.
- [x] `GET /v1/models` restituisce esattamente `studio-locale`, `archivio-locale`, `studio-cloud-anonimizzato` con la sola chiave.
- [x] `/v1/chat/completions` `studio-locale`: test verdi in streaming (chunk `chat.completion.chunk`, `[DONE]`) e senza; errori di connessione, 404 del modello e timeout mappati sugli errori italiani; i segnaposto e il modello sconosciuto non fanno alcuna chiamata di rete; in modalità locale nessuna richiesta a `litellm` né ad `anonymizer`.
- [x] `test_logs_no_pii.py`, parti unit e runtime: marker (prompt, risposta finta, nome, email, chiave errata, corpo upstream) assente da log e stdout, e dai corpi delle risposte d'errore; controllo positivo su `user_id` presente.
- [x] Smoke `tests/integration/test_chat_local_smoke.py` verde con lo stack attivo e il modello scaricato: streaming non vuoto, `[DONE]` ricevuto, prompt assente da `docker compose logs`.
- [~] (parzialmente soddisfatto: vedi Log, test manuale owner 2026-11-10; R7 verificato dall'owner il 2026-11-10, R1 non verificato) Test manuale nel browser eseguito e registrato nel Log: risposta di `studio-locale`, messaggio segnaposto, errore con ollama fermo, `user_id` nei log.
- [x] `docker compose config --quiet` ok; i test di 003 (`test_secrets.py`, `test_networks.py`, `test_webui_config.py`, `test_egress.ps1`) restano verdi senza modifiche.
- [x] `check_secrets.py` e `check_image_pins.py` restituiscono 0.
- [x] `docs/operations.md`, `README.md` e lo Stato di `CLAUDE.md` aggiornati.
- [x] Passo 9: `studio-locale` antepone sempre il prompt di sistema fisso (i `system` del client restano dopo), i segnaposto non cambiano, il testo del prompt non compare nei log; `ollama_call` registra `ok` per uno stream completato e `client_disconnected` solo prima di `done`.

## Rischi e invarianti toccate

Invarianti:
- INV-5: nuovi endpoint coperti;
- INV-8: parte "endpoint amministrativi", con `require_admin` predisposto e testato; il pre-filtro arriva con il RAG;
- INV-2 e INV-3: nessuna modifica a reti o segreti, test di 003 invariati;
- F-03: in modalità locale nessuna chiamata a litellm, verificata da test.

Rischi:
- **R1. Formato SSE accettato da Open WebUI.** Open WebUI v0.13.3 analizza le righe `data:` e si aspetta `choices[0].delta.content` e `[DONE]`. Punti incerti:
  - il chunk iniziale con `content: ""`;
  - il chunk di `usage` con `choices: []`;
  - la resa di un oggetto `{"error":…}` a metà stream (potrebbe essere ignorato o mostrato in modo grezzo).

  Mitigazione: test manuale del passo 7, punto 6, anche con un errore a metà stream simulato (`docker compose stop ollama` durante una risposta lunga). Se l'evento `error` non viene mostrato, alternativa da decidere in review: emettere il messaggio italiano come ultimo `delta.content` con `finish_reason:"stop"`.
- **R2. `/v1/models` senza header utente.** Open WebUI aggiunge gli header solo con un utente noto e può interrogare i modelli all'avvio o dalla cache. Per questo `/v1/models` richiede solo la chiave. Da verificare a runtime che i modelli compaiano. Se Open WebUI chiamasse senza `Authorization` (non previsto con `OPENAI_API_KEYS` impostata), i modelli non comparirebbero: si ferma e si segnala, non si allenta l'autenticazione.
- **R3. Latenza su CPU.** Primo token lento, soprattutto al primo caricamento del modello (decine di secondi), e generazione lenta. Rischio di timeout a tre livelli: `ollama_read_timeout_s` del core, timeout del client di Open WebUI verso la connessione OpenAI (variabile `AIOHTTP_CLIENT_TIMEOUT`, da verificare su v0.13.3) e probe dello smoke.

  Mitigazioni:
  - `think=false` [SUGGERIMENTO];
  - `max_tokens` basso nello smoke;
  - tempi (TTFT, durata) misurati nel Log;
  - [SUGGERIMENTO] disattivare in Open WebUI le richieste di servizio che passano dal core e raddoppiano il carico su CPU: generazione di titoli, tag, follow-up e autocompletamento. Nomi candidati, da verificare su v0.13.3: `ENABLE_TITLE_GENERATION`, `ENABLE_TAGS_GENERATION`, `ENABLE_FOLLOW_UP_GENERATION`, `ENABLE_AUTOCOMPLETE_GENERATION`, oppure `TASK_MODEL_EXTERNAL=studio-locale`. Richiede una modifica a `compose.yml` e a `test_webui_config.py`: solo con il consenso dell'owner (vedi Domande aperte).
- **R4. Richieste di servizio di Open WebUI con modelli segnaposto.** Con `archivio-locale` selezionato, la generazione del titolo riceverà il testo segnaposto come titolo. Effetto solo estetico oggi. In futuro, con `studio-cloud-anonimizzato` reale, le richieste di servizio **non** dovranno mai passare dal flusso cloud: da tenere presente nel piano cloud.
- **R5. Falsificazione dell'identità.** Gli header sono affidabili solo perché la chiave interna è in possesso di webui e core (ADR 009). Gli admin di Open WebUI possono leggerla (rischio accettato in ADR 009). Il JWT firmato resta fuori perimetro.
- **R6. Fuga di contenuti nei log.** Rischi:
  - eccezioni di pydantic o httpx con il corpo nel messaggio;
  - `repr` dei modelli;
  - corpi d'errore di Ollama.

  Mitigazioni:
  - `repr=False` su contenuti, nome ed email;
  - eccezioni loggate solo come `error_type`;
  - corpi upstream mai letti;
  - test con marker in tutti i punti.
- **R7. Disconnessione del client.** Senza chiudere lo stream verso Ollama la generazione continua e occupa CPU. Va verificata con il pulsante di stop nel test manuale.
- **R8. Ordine delle dipendenze.** La chiave deve stare sul router, non sulla singola route, così il 401 precede il 400 e il 403. Il test "chiave errata con ruolo admin → 401" e il test strutturale lo garantiscono.
- **R9. `mypy --strict` su `StreamingResponse` e sui generatori asincroni**: tipizzare con `AsyncIterator[bytes]`.
- **R10. Fixture e `check_secrets.py`.** Le chiavi dei test vanno generate a runtime con `secrets.token_hex`; niente stringhe `sk-…` lunghe nei file.
- **R11. PowerShell 5.1 e stdin.** Lo script della probe passa via `subprocess` con `input=` in ASCII, non tramite pipe di PowerShell (che ricodifica).

## Domande aperte / ADR necessarie

- Nessuna nuova ADR: il piano applica ADR 009 (chiave interna, header, ruolo admin) e ADR 002 (in locale nessuna chiamata a litellm).
- **JWT firmato** (`FORWARD_USER_INFO_HEADER_JWT_SECRET`, rinviato da 003 "al piano dell'autenticazione del core"). Proposta: resta fuori dal 004, perché con la chiave interna gli header sono già affidabili per ADR 009. Il JWT richiederebbe un nuovo segreto condiviso e una nuova gestione dei segreti (WORKFLOW §7): eventuale piano di hardening successivo. **Conferma dell'owner richiesta.**
  - **Decisione dell'owner (2026-11-10): confermato fuori dal piano 004**, rinviato a un eventuale piano di hardening successivo. Il rischio resta quello già accettato in ADR 009.
- [SUGGERIMENTO, richiede consenso] Disattivare in Open WebUI le richieste di servizio (titoli, tag, follow-up, autocompletamento) per la latenza su CPU (R3) e in vista del flusso cloud (R4).
  - **Decisione dell'owner (2026-11-09): approvato.** Generazione di titoli, tag, follow-up e autocompletamento disattivata in Open WebUI; l'owner ha autorizzato la modifica a `compose.yml` e il rafforzamento di `test_webui_config.py` (commit 079ecbc).
- Proposte del planner da confermare in review:
  - status 400 (non 401) per l'identità mancante;
  - 404 per il modello sconosciuto;
  - testi del catalogo e dei segnaposto;
  - timeout di default (5 s di connessione, 300 s di lettura);
  - `think=false`;
  - immagini nei messaggi ignorate invece che rifiutate;
  - chunk `usage` solo con `include_usage`;
  - disattivazione di `/docs` e `/openapi.json` nel core;
  - vincolo di 128 caratteri su `user_id`.
  - **Esito:** il reviewer (giro 1) ha approvato queste proposte: 400 per identita mancante, 404 per modello sconosciuto, timeout 5/300 s, `think=false`, immagini ignorate, chunk `usage` solo con `include_usage`, niente `/docs` e `/openapi.json`, id fino a 128 caratteri.

## Log di implementazione

Implementer: Claude Sonnet 5.5. Branch `feat/004-chat-locale`. Un commit per passo.

### Passi

| Passo | Commit | Note |
|---|---|---|
| 1 Catalogo errori | bb8d8fb | |
| 2 Chiave interna, identita, admin | ac5312a, 75a1f92 | fix del test sulla whitelist di `user_id` |
| 3 `GET /v1/models` | a3e98ac | |
| 4 Client Ollama, `LOCAL_MODEL` | dd05fe4 | |
| Decisione owner: niente richieste di servizio di Open WebUI | 079ecbc | titoli, tag, follow-up, autocompletamento disattivati in `compose.yml` + `test_webui_config.py` |
| 5 `POST /v1/chat/completions` | 319178e | |
| 6 INV-5 sui nuovi endpoint, `_webui_probe` | dc1e466 | |
| 7 Smoke di integrazione | bbe8770 | |
| 8 Documentazione e Stato | f4b93f2 | |

### Verifiche (esito)

- `.\run.ps1 test` (ruff, mypy --strict, pytest core e anonymizer): verde.
- `.\run.ps1 test-security` con stack attivo: 92 passed, 12 skipped statici/unit; 12 runtime passed; `test_egress.ps1` conforme.
- Gate CI su `tests/security` (ruff check, ruff format --check, mypy con la config del core): verdi.
- Smoke `tests/integration -m docker` (stack reale, `qwen3:1.7b`): 1 passed in circa 5 s.
- `check_secrets.py` e `check_image_pins.py`: exit 0. `docker compose config --quiet`: ok.
- Verifica end-to-end via API di Open WebUI (utente temporaneo creato con `/api/v1/auths/signup`): `/api/models` restituisce i tre modelli; una chat `studio-locale` passa da Open WebUI al core; nei log del core `chat_completion` ha `user_id` uguale all'id dell'utente Open WebUI (header inoltrati confermati a runtime, ADR 009); nessun testo nei log.
- Ollama fermo (`docker compose stop ollama`), sonda dal namespace di webui: 503 `local_model_unavailable` sia in streaming sia senza.
- Latenza misurata nei log del core (`qwen3:1.7b`, CPU, `max_tokens` 32): primo token circa 3,3 s al primo caricamento, circa 0,2 s a modello caldo.

### Deviazioni e note

- Helper di test del core in `services/core/tests/fakes.py` (`FakeOllama`), fixture in `conftest.py`: non previsti dal piano, solo per evitare duplicazioni.
- Il client Ollama e creato con la stessa `client_factory` usata da `/ready` (nessun parametro `http_transport` aggiuntivo): i test vedono tutte le chiamate in uscita.
- Il test unit di INV-5 per i nuovi endpoint e parametrizzato su quattro modalita del finto Ollama (ok, 500 con marker nel corpo, timeout, errore a meta stream); il marker non compare in log, stdout/stderr e corpi di risposta d'errore.
- Il test strutturale e `test_core_auth.py` usano ora l'endpoint reale `/v1/chat/completions` (la route di prova del passo 2 e stata rimossa).
- `mypy` su `tests/integration` non e nei gate della CI (importa `_webui_probe` da `tests/security` via `sys.path`); ruff e pulito.
- Non e stato aggiunto `run.ps1 test-integration` (facoltativo).
- Commit `55d6fd0` (`fix(run)`, del coordinatore): `--progress plain` in `Get-ComposeArgs`, perche `run.ps1 up` falliva in una console interattiva con "failed to get console: The handle is invalid".
- Decisione owner 2026-11-10: aggiunto il Passo 9 prima del merge. Esito: commit 17e5121 (log `ollama_call` ok dopo `done`), e7119f2 e c7b2caf (prompt di sistema fisso e test INV-5). Dopo la ricostruzione del solo core, a "Che modello sei?" la risposta non cita OpenAI/GPT/Claude e dice di essere l'assistente dello studio (controllo su soli booleani); `ollama_call` risulta `ok` in streaming e senza; il prompt di sistema non compare nei log di core, webui, ollama e litellm. Smoke di integrazione e test runtime di sicurezza: 13 passed. Stack lasciato attivo su richiesta dell'owner.
- JWT firmato (`FORWARD_USER_INFO_HEADER_JWT_SECRET`): decisione dell'owner del 2026-11-10, fuori dal piano 004 e rinviato a un eventuale piano di hardening successivo; il rischio resta quello gia accettato in ADR 009.
- Per la verifica end-to-end e stato creato in Open WebUI un account temporaneo (`e2e-tmp@example.invalid`, password casuale non conservata) che risultava il primo utente, quindi admin. L'account NON e stato rimosso (la cancellazione del volume `llw_webui-data` e stata negata dal sistema di permessi): prima del test manuale l'owner deve o accedere con un nuovo account solo se la registrazione e aperta, oppure azzerare i dati di Open WebUI con `.\run.ps1 down` seguito da `docker volume rm llw_webui-data` (contiene solo l'utente temporaneo e una chat di prova), cosi il primo account creato dal browser diventa admin.

### Test manuale owner (2026-11-10)

L'owner ha creato il primo account (admin) su un volume webui azzerato e ha usato `studio-locale` dal browser: la chat in streaming funziona e la richiesta e rimasta locale (verificato dai log: litellm non ha ricevuto niente). Il modello si attribuiva un'identita OpenAI, corretto con il passo 9. I punti R1 (resa dell'errore a meta stream) e R7 (pulsante di stop) NON sono verificati nel browser: per decisione dell'owner restano come voci aperte, da verificare in seguito; eventuali correzioni vanno su un branch `fix/`. Criterio di accettazione segnato come parzialmente soddisfatto.

### Voci aperte / seguiti

- R1 da verificare nel browser (errore a meta stream). R7 verificato dall'owner il 2026-11-10: il pulsante di stop interrompe la generazione.
- Lo stream verso Ollama non viene chiuso se il client si disconnette prima dell'inizio dello stream.
- Frase del prompt di sistema ("nessun dato inviato a servizi esterni") da rivedere in modalita cloud.
- `bge-m3` installato con il tag `latest`: da fissare a una versione nel piano RAG (fase 6).

## Esito review

Giro 1 (Opus): CHANGES REQUESTED. Bloccanti: CR nel messaggio local_model_missing; \run.ps1 corrotto nei docs; consensi owner da registrare. Minori: CancelledError in _logged, chiusura gen, test disconnessione, mypy tests/integration, assert not in. Nessuna invariante violata.

Correzioni del giro 1: vedi i commit `fix(...)` successivi a 3fcc725.

Giro 2 (Opus, 2026-11-10): APPROVED. Rilievi del giro 1 risolti: CR nel catalogo corretto con test sui caratteri non stampabili (7dfcd26, 2d08a88); `.\run.ps1` ripristinato in operations.md, piano 004 e piano 003 (371b3a0); consensi owner registrati per richieste di servizio Open WebUI e JWT fuori perimetro (22f2e07, d0d2d70); CancelledError in `_logged`, chiusura di `gen` su eccezioni impreviste, test_disconnect.py (8cfd381); pytest.fail nei test di log (792897a); mypy su tests/integration (288a1d4). Verifiche: run.ps1 test verde (core 111, anonymizer 7); tests/security 92 passati e 12 saltati; gate CI, check_secrets e check_image_pins verdi; nessun CR nei file tracciati. Note residue non bloccanti: ramo `gen.aclose()` senza test dedicato; stream verso Ollama non chiuso se la disconnessione avviene prima dell'avvio dello stream (verificare con il pulsante di stop, R7). Nessuna invariante violata. Resta da eseguire e registrare nel Log il test manuale nel browser dell'owner (R1 errore a metà stream, R7 pulsante di stop).

Passo 9 (Opus, 2026-11-10): APPROVED. Commit 55d6fd0, 17e5121, e7119f2, c7b2caf, 7c4a436. Prompt di sistema in italiano, costante, senza dati reali né dettagli di configurazione, anteposto solo per studio-locale con i system del client conservati dopo, mai nei log (test unit e runtime). Cambio d'indice in test_content_parts_are_concatenated conseguenza del prompt, non indebolimento. Logica done/client_disconnected corretta anche con CancelledError (tre test). --progress plain senza effetti sui comandi con output strutturato. Verifiche verdi (core 114, anonymizer 7, tests/security 92). Note non bloccanti: test segnaposto ridondante; frase 'nessun dato inviato a servizi esterni' da rivedere nel piano cloud; R7 disconnessione prima dello stream.
