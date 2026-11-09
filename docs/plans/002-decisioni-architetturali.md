# 002 — Decisioni architetturali (fase 1)

Stato: CHIUSO
Requisiti: F-11, F-12, F-13, F-20, F-22, F-47, F-48, F-50, NF-01, NF-02, NF-03, NF-10 (PRD) · Sezioni TRD: 1, 2.1, 2.4, 2.5, 2.6, 3.2, 3.3, 5, 9
Criticità: critica (tocca rete, segreti e invarianti INV-2, INV-3, INV-8)
Branch: `feat/002-decisioni`, creato da `main` dopo il merge di `feat/001-fondamenta`

## Obiettivo
Formalizzare le ADR 002, 003, 004, 005 e 009 con prove riproducibili: uno spike sui segreti, uno spike su egress ed esposizione su Docker Desktop e un prototipo di cifratura nel core. Allineare TRD e `CLAUDE.md` alle decisioni D1, D2 e D3 dell'owner e scrivere l'inventario delle licenze `docs/licenses.md`.

## Perimetro
- **Incluso:**
  - ADR 002, 003, 004, 005, 009 in `docs/adr/`, scritte con `docs/adr/_template.md`;
  - `tests/security/spike_secrets.sh` e `tests/security/spike_egress.sh`, script di misura manuali che non fanno parte dei gate;
  - prototipo `services/core/storage/field_cipher.py` con i suoi unit test, e la dipendenza `cryptography` fissata;
  - valore di default di `CLOUD_MODEL` in `.env.example`;
  - `docs/licenses.md`;
  - aggiornamenti di TRD (§1, §2.1, §2.4, §2.5, §2.6, §3.2, §3.3, §5, §9) e di `CLAUDE.md` (INV-8, decisioni, Stato, ADR).
- **Escluso:**
  - `compose.yml` e `compose.gpu.yml`;
  - `config/litellm/config.yaml`;
  - modifiche a `run.ps1`: la materializzazione dei segreti si decide qui e si implementa nel piano che introduce il compose;
  - reverse proxy o qualunque nuovo servizio;
  - test di sicurezza INV-2, INV-3 e INV-8 eseguibili: qui se ne scrive solo la specifica nelle ADR;
  - prototipo E2E dell'anteprima, rinviato alla fase cloud;
  - schema del database del core;
  - ADR 007 e 008;
  - modifiche al PRD (vedi Domande aperte).

## Contesto
- Documenti: `docs/TRD.md`, `docs/PRD.md`, `docs/WORKFLOW.md`, `CLAUDE.md`, `docs/adr/_template.md`, `docs/adr/001-*.md`, `docs/adr/006-*.md`, `docs/plans/001-fondamenta.md`.
- Codice: `services/core/pyproject.toml`, `services/core/uv.lock`, `services/core/tests/`, `tests/security/check_secrets.py`, `.env.example`, `run.ps1`.
- `.env` contiene chiavi reali (`ANTHROPIC_API_KEY`, `LITELLM_MASTER_KEY`). **Nessun passo deve leggerlo, stamparlo o passarlo agli spike.** Gli spike usano solo valori fittizi in file temporanei.
- Le ADR riportano solo fatti verificati, con la fonte (URL al tag o alla versione fissata). Ciò che non si riesce a verificare va marcato "da verificare", con la fonte da consultare.
- Ambiente di verifica:
  - Git Bash su Windows, root del repository;
  - Docker Desktop (engine 29.x, compose v5) avviato;
  - negli script `.sh` impostare `export MSYS_NO_PATHCONV=1`, altrimenti Git Bash riscrive i percorsi tipo `/bin/sh` passati a docker.

## Passi
Un commit per passo, nell'ordine indicato.

**Passo 0 (preparazione).**
- Verificare che 001 sia su `main`: `test -f CLAUDE.md && test -f docs/adr/_template.md && ls docs/adr/001-*.md docs/adr/006-*.md`.
- Creare il branch: `git checkout main && git pull && git checkout -b feat/002-decisioni`.
- Se `docs/plans/002-decisioni-architetturali.md` non è tracciato, committarlo da solo: `docs: add plan 002`.
- Verificare Docker: `docker version --format '{{.Server.Version}}'` e `docker compose version`.

1. **ADR 002: LiteLLM come gateway verso Anthropic e gestione della chiave (D2)**
   - **File:**
     - `docs/adr/002-litellm-gateway-anthropic.md`;
     - `tests/security/spike_secrets.sh`;
     - `.env.example`, solo la riga `CLOUD_MODEL` e il suo commento;
     - `docs/TRD.md` §1 (etichetta del provider nel diagramma), §2.4 e §5.
   - **Spike `spike_secrets.sh`:**
     - crea una cartella temporanea con `mktemp -d` e ci scrive un `compose.yml` e un `spike.env` con `SPIKE_KEY=dummy-not-a-key-$$`;
     - usa busybox con digest fissato, risolto con `docker buildx imagetools inspect busybox:<tag>` e scritto come costante nello script;
     - si lancia sempre con `docker compose -p llw-spike-secrets --project-directory "$tmp" -f "$tmp/compose.yml" --env-file "$tmp/spike.env"`, così il `.env` del repository non viene mai caricato;
     - misura tre varianti:
       - **A:** secret `file:` (file nella cartella temporanea), montato in `/run/secrets/`, più un entrypoint `sh -c 'export SPIKE_KEY="$(cat /run/secrets/spike_key)"; exec ...'`;
       - **B:** secret con sorgente `environment: SPIKE_KEY`, se compose v5 lo supporta;
       - **C:** interpolazione `environment: SPIKE_KEY: ${SPIKE_KEY}`;
     - per ogni variante riporta SI/NO su quattro domande: il processo vede la variabile; il valore compare in `docker inspect` (`.Config.Env`); compare nell'output di `docker compose config`; il valore è ancora disponibile dopo `docker restart`;
     - stampa una tabella markdown, non stampa mai il valore, fa `trap` di cleanup (`compose down -v` e `rm -rf "$tmp"`).
   - **Contenuto dell'ADR:**
     - si resta a 5 servizi;
     - LiteLLM è l'unico detentore della chiave Anthropic e dà budget e costo stimato per F-20;
     - **meccanismo scelto: variante A**, già allineata a TRD §2.4 e §5. Funziona così:
       - `run.ps1 up` (in un piano futuro) legge da `.env` soltanto `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY`, senza stamparle;
       - le scrive in `secrets/anthropic_api_key` e `secrets/litellm_master_key` con `[IO.File]::WriteAllText` e `UTF8Encoding($false)`: niente BOM e niente newline finale;
       - compose monta `anthropic_api_key` **solo** nel servizio `litellm`;
       - un entrypoint wrapper esporta la variabile dal file;
       - `config.yaml` usa `api_key: os.environ/ANTHROPIC_API_KEY`;
     - si scarta C, perché lo spike mostra la chiave in `docker inspect` e `compose config`; riportare i risultati reali. B va citata con i suoi risultati;
     - `LITELLM_MASTER_KEY` è una chiave interna, non del provider: va montata a `litellm` e `core`, e il core la legge con `secrets_dir=/run/secrets` di pydantic-settings;
     - specifica di `test_secrets.py` (INV-3), da implementare con il compose:
       - nessun servizio diverso da `litellm` monta `anthropic_api_key`;
       - nessun `env_file: .env` in nessun servizio;
       - nessuna `${ANTHROPIC_API_KEY}` in `compose*.yml`;
       - `docker inspect` dei container senza la chiave;
     - versione di LiteLLM proposta (tag e digest) e funzioni verificate su quella versione: `os.environ/`, disattivazione di telemetria e logging dei payload, budget **senza database** con indicazione se è persistente o no, costo per richiesta (es. header `x-litellm-response-cost`), presenza di `sh` nell'immagine per il wrapper;
     - `CLOUD_MODEL` di default: proposto `claude-sonnet-5-5`. Va confermato sulla pagina modelli di Anthropic (docs.anthropic.com, "Models overview") e va verificato che la versione fissata di LiteLLM abbia il prezzo del modello, altrimenti si definisce un costo personalizzato in config. Formato nella config: `anthropic/<id>`.
   - **Altre modifiche:**
     - `.env.example`: `CLOUD_MODEL=<id confermato>`, con commento "vedi ADR 002";
     - TRD §2.4: sostituire "valutare via ADR la chiamata diretta" con il rimando ad ADR 002;
     - TRD §5: meccanismo dei segreti;
     - TRD §1: provider "Anthropic (ADR 002)".
   - **Commit:** `docs: add ADR 002 with secret-handling spike`.
   - **Verifica:**
     - `bash tests/security/spike_secrets.sh` (exit 0, tabella stampata);
     - `docker ps -a --filter name=llw-spike -q | wc -l` → 0;
     - `grep -q 'Accettata' docs/adr/002-*.md && grep -q 'docker inspect' docs/adr/002-*.md && grep -q '^CLOUD_MODEL=.\+' .env.example && echo OK`;
     - `uv run --project services/core python tests/security/check_secrets.py; echo "exit=$?"` → `exit=0`.

2. **ADR 003: cifratura SQLite e prototipo**
   - **File:**
     - `docs/adr/003-cifratura-sqlite.md`;
     - `services/core/storage/__init__.py`, `services/core/storage/field_cipher.py`;
     - `services/core/tests/test_field_cipher.py`;
     - `services/core/pyproject.toml`, `services/core/uv.lock`.
   - **Confronto da riportare nell'ADR, con fonti:**
     - **SQLCipher** tramite `sqlcipher3-binary`, da PyPI JSON (`https://pypi.org/pypi/sqlcipher3-binary/json`):
       - ultima versione e data;
       - presenza di wheel `cp312` manylinux x86_64 e aarch64;
       - licenza del binding e di SQLCipher Community;
       - OpenSSL incluso;
       - numero di maintainer;
       - stub di tipo per `mypy --strict`;
     - **cifratura applicativa** con `cryptography` (PyCA, Apache-2.0 OR BSD-3, wheel manylinux, tipizzata).
   - **Raccomandazione: cifratura applicativa.** Motivi:
     - catena di fornitura più piccola e mantenuta (rischio "supply chain" del PRD §9);
     - `sqlite3` standard e tipizzato;
     - nessun binario con OpenSSL incorporato da aggiornare;
     - il testo in chiaro non arriva mai a SQLite, quindi non può finire in WAL, journal o file temporanei.
   - **Costi accettati:**
     - metadati e colonne non sensibili restano in chiaro;
     - le ricerche per uguaglianza richiedono un blind index;
     - serve disciplina sulle colonne, da coprire con test nello schema futuro.
   - **Regola da scrivere nell'ADR:** ogni colonna che può contenere valori reali o testo originale dell'utente è cifrata. Ad esempio i valori reali della tabella di corrispondenza e le entità delle bozze. L'elenco definitivo arriva nel piano dello schema.
   - **Escalation:** se la verifica mostra fatti che ribaltano la motivazione, fermarsi e chiedere all'owner.
   - **Prototipo (`field_cipher.py`):**
     - `load_key(path: Path) -> bytes`: il file contiene la codifica base64 di 32 byte; rimuove BOM, spazi e CR/LF; con una lunghezza errata solleva un errore che non contiene il valore;
     - `FieldCipher(master_key: bytes)`:
       - deriva con HKDF-SHA256 due chiavi separate, `info=b"llw/field-enc/v1"` e `b"llw/blind-index/v1"`;
       - `encrypt(plaintext: str, *, aad: str) -> bytes`, formato `b"\x01" + nonce(12) + ciphertext||tag`, AES-256-GCM;
       - `decrypt(blob: bytes, *, aad: str) -> str`;
       - `blind_index(value: str, *, context: str) -> bytes` (HMAC-SHA256);
       - `__repr__` oscurato;
     - `DecryptionError` con messaggio generico.
   - **Dipendenza:** `cd services/core && uv add 'cryptography==<ultima>'`; licenza verificata con `importlib.metadata`. Se serve, aggiungere `pythonpath = ["."]` a `[tool.pytest.ini_options]`.
   - **Test:**
     - andata e ritorno;
     - due cifrature dello stesso testo danno risultati diversi;
     - byte alterato → `DecryptionError`;
     - AAD errata → errore;
     - chiave errata → errore;
     - versione sconosciuta → errore;
     - blind index deterministico e diverso per contesto e per chiave;
     - `load_key` con CRLF o BOM funziona e con lunghezza errata fallisce;
     - i messaggi di errore e `repr` non contengono né chiave né testo;
     - con un DB SQLite su `tmp_path`: inserire il blob, chiudere e leggere i byte del file, il marcatore in chiaro non deve comparire.
   - **Nell'ADR:**
     - formato del file chiave e comando per generarlo: `python -c "import secrets,base64;print(base64.b64encode(secrets.token_bytes(32)).decode())"`, da scrivere in `secrets/audit_db_key` e puntare con `AUDIT_DB_KEY_FILE`;
     - la rotazione è fuori perimetro, ma il byte di versione la rende possibile;
     - l'indice LanceDB e il volume non sono cifrati da questa ADR (vedi Rischi).
   - Aggiornare TRD §2.1 (prima riga) con il rimando ad ADR 003.
   - **Commit:** `feat(core): add field cipher prototype and ADR 003`.
   - **Verifica:**
     - `cd services/core && uv sync --locked && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest -q; cd ../..`;
     - `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 test; echo "exit=$?"` → `exit=0`;
     - `grep -q 'Accettata' docs/adr/003-*.md && echo OK`.

3. **ADR 004: egress ed esposizione su Docker Desktop**
   - **File:**
     - `tests/security/spike_egress.sh`;
     - `docs/adr/004-egress-esposizione-webui.md`;
     - `docs/TRD.md` §3.1 e §3.2.
   - **Impostazioni dello spike:**
     - `set -u`, `export MSYS_NO_PATHCONV=1`;
     - prefisso `llw-spike-egress-$$`;
     - `trap` di cleanup su EXIT che rimuove con `docker rm -f` e `docker network rm` tutti i container e le reti con quel prefisso;
     - immagine busybox con digest fissato, la stessa del passo 1.
   - **Sonde, ognuna con timeout:**
     - TCP: `nc -w 5 1.1.1.1 80 </dev/null`;
     - DNS esterno: `nslookup example.com`;
     - HTTP per nome: `wget -q -T 5 -O /dev/null http://example.com/`.
   - **Scenari:**
     - **S-ctrl:** container sulla rete bridge di default. Controllo positivo: deve raggiungere internet, altrimenti lo spike termina con "risultati non validi" ed exit 2.
     - **S1:** solo rete `--internal`.
     - **S2:** rete internal + rete `edge` normale. Il container si crea su `edge` con `docker create`, poi `docker network connect` su internal, poi `docker start`.
     - **S3:** come S2, con `-p 127.0.0.1:38080:8080` e `busybox httpd -f -p 8080`. Dall'host, `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:38080/` deve dare una risposta HTTP; `docker port` deve mostrare solo `127.0.0.1`.
     - **S4:** come S3, ma con `edge` creata con `-o com.docker.network.bridge.enable_ip_masquerade=false`. Ripetere le sonde e la pubblicazione della porta.
     - **S5:** solo se documentato nella pagina "Bridge network driver" di docs.docker.com per l'engine 29.x, un'opzione `gateway_mode_ipv4` che isola. Stesse misure di S4.
     - **S0:** solo internal con `-p`. Conferma l'affermazione di TRD §3.2 che senza `edge` non si pubblica.
   - **Output:** tabella markdown con scenario × sonda (RAGGIUNTO / BLOCCATO), più versione di engine, compose e Docker Desktop, e data. Exit 0 se la misura è completa.
   - **Contenuto dell'ADR:**
     - risultati reali incollati;
     - albero di decisione:
       - (a) S2 senza internet: il design del TRD resta invariato;
       - (b) S4 (o S5) blocca TCP **e** DNS esterno mantenendo la porta su 127.0.0.1: si adotta l'opzione sulla rete `edge`, senza nuovi servizi, e l'ADR è `Accettata`;
       - (c) altrimenti: `webui` solo su internal e un reverse proxy minimale su `edge`. È un **sesto servizio**: ADR in stato `Proposta — in attesa dell'owner`, da segnalare nel report finale e da non implementare.
     - alternative scartate e perché:
       - regole iptables o `DOCKER-USER` nella VM di Docker Desktop: non persistenti né supportate;
       - sole impostazioni di Open WebUI: non è un isolamento di rete (NF-01);
     - specifica di `test_egress.ps1` (INV-2): riusare le sonde contro i container reali;
     - lo spike va rieseguito a ogni aggiornamento di Docker Desktop.
   - Aggiornare TRD §3.2: sostituire `[DA VERIFICARE ...]` con l'esito e il rimando ad ADR 004.
   - **Commit:** `test(security): add egress spike and ADR 004`.
   - **Verifica:**
     - `bash tests/security/spike_egress.sh; echo "exit=$?"` → `exit=0`;
     - `docker ps -a --filter name=llw-spike -q | wc -l` → 0 e `docker network ls --filter name=llw-spike -q | wc -l` → 0;
     - `grep -qE 'S-ctrl|S2|S4' docs/adr/004-*.md && grep -qE 'Stato.*(Accettata|Proposta)' docs/adr/004-*.md && echo OK`.

4. **ADR 005: anteprima e filtri dell'archivio**
   - **File:** `docs/adr/005-anteprima-e-filtri.md`, `docs/TRD.md` §2.1 (riga dei filtri) e §2.5.
   - **Versione di Open WebUI:** fissare l'ultima release stabile alla data di esecuzione, da GitHub `open-webui/open-webui`. Riportare nell'ADR il tag e il digest di `ghcr.io/open-webui/open-webui:<tag>`, ottenuto con `docker buildx imagetools inspect`.
   - **Da verificare sulla documentazione e sul sorgente di quel tag:**
     - API delle Action Function: firma di `action`, `__user__`, `__event_emitter__`, `__event_call__` con dialog di input;
     - inlet delle Filter Function e Valves/UserValves;
     - come si installano le Functions: UI/DB o API, utile per `config/openwebui/functions/`;
     - se il carattere `#` nell'input apre il selettore di knowledge/file e quindi entra in conflitto con la sintassi `#cliente:`.
   - **Decisione proposta:**
     - anteprima resa dal core come messaggio markdown nello stream, con entità evidenziate e `draft_id`;
     - "Approva e invia" (F-13) e la modifica delle mascherature (F-12) tramite Action Function: solo codice di collegamento che chiama il core sulla rete internal con la chiave interna (ADR 009); stato, hash e utente li verifica il core;
     - filtri F-47: parametri nel messaggio interpretati dal core come via primaria. Se `#` va in conflitto, scegliere un prefisso alternativo documentato. Una Filter Function o UserValves è opzionale;
     - pagina servita dal core **scartata**: il core non ha porte esposte (TRD §2), servirebbe aprirne una (escalation WORKFLOW §7) oppure un proxy;
     - dichiarare esplicitamente che il prototipo E2E è rinviato alla fase cloud e che l'ADR potrà essere rivista dopo il prototipo.
   - **Commit:** `docs: add ADR 005 (preview and archive filters)`.
   - **Verifica:** `grep -q 'sha256:' docs/adr/005-*.md && grep -qi 'rinviat' docs/adr/005-*.md && grep -q 'Accettata' docs/adr/005-*.md && echo OK`.

5. **ADR 009: nessun permesso per fascicolo nell'MVP (D1)**
   - **File:** `docs/adr/009-nessun-permesso-per-fascicolo-mvp.md`, `docs/TRD.md`, `CLAUDE.md`.
   - **Verifica preliminare, sul tag fissato al passo 4:**
     - esistenza e default di `ENABLE_FORWARD_USER_INFO_HEADERS`;
     - nomi esatti degli header (attesi `X-OpenWebUI-User-Id`, `-Name`, `-Email`, `-Role`, ed eventuale `X-OpenWebUI-Chat-Id`);
     - che vengano inviati anche verso le connessioni OpenAI (chat e models).
     - Fonte: `backend/open_webui/env.py` e il router OpenAI al tag. Se non esistono, fermarsi ed escalare.
   - **Contenuto dell'ADR:**
     - nell'MVP nessuna partizione: tutte le utenze Open WebUI vedono tutto l'archivio;
     - identità dell'utente dagli header inoltrati, usata per il registro (F-20);
     - il core accetta richieste solo con una chiave interna posseduta da `webui` (solo `webui` e `core`), così gli header sono affidabili; il meccanismo di consegna si decide nel piano del compose, con lo stesso criterio di ADR 002;
     - gli endpoint admin (`/rag/status`, `/rag/reindex`, `/audit/export`) richiedono il ruolo `admin`;
     - INV-8 riformulata: "Il retrieval applica sempre il pre-filtro di accesso configurato nella query sull'indice, mai a posteriori; nell'MVP il filtro consente tutto (ADR 009). Gli endpoint amministrativi rispondono solo con chiave interna valida e ruolo admin Open WebUI."
     - specifica di `tests/security/test_rag_permissions.py`:
       - il pre-filtro è sempre invocato;
       - richiesta senza chiave → 401;
       - ruolo non admin su un endpoint admin → 403;
     - percorso futuro: il pre-filtro resta il punto di estensione per F-48.
   - **TRD:**
     - §2.1: "Solo titolare" diventa "Solo admin Open WebUI (ADR 009)"; aggiungere la chiave interna e gli header; `/rag/source` "previa verifica della chiave interna";
     - §2.5: abilitazione dell'inoltro degli header;
     - §2.6 Metadati: rimuovere "visibili solo al titolare" e scrivere `fascicolo = null` (nell'MVP visibile a tutti, ADR 009);
     - §2.6 Retrieval, punto 1: pre-filtro configurato;
     - §4.1b: "filtro permessi" diventa "pre-filtro di accesso";
     - §3.3: nuovo testo di INV-8;
     - §9: aggiungere la riga 009.
   - **`CLAUDE.md`:** testo di INV-8 e decisioni dell'owner.
   - **Commit:** `docs: add ADR 009 and align TRD/CLAUDE.md to MVP access model`.
   - **Verifica:**
     - `! grep -n 'solo al titolare\|Solo titolare' docs/TRD.md`;
     - `grep -q 'X-OpenWebUI-User' docs/adr/009-*.md && grep -q 'ADR 009' docs/TRD.md && grep -q 'ADR 009' CLAUDE.md && grep -q '| 009' docs/TRD.md && echo OK`.

6. **`docs/licenses.md` (D3)**
   - **Formato:** tabella con colonne Componente | Tipo (immagine/pacchetto/modello) | Versione (fissata o "da fissare") | Licenza | Fonte | Stato (verificata / da verificare / eccezione approvata dall'owner) | Note.
   - **Righe:**
     - Open WebUI: licenza al tag fissato, con eventuale clausola di branding (NF-10);
     - Ollama, LiteLLM (attenzione alla cartella `enterprise/`), rizzo-pii (model card su Hugging Face);
     - bge-m3, bge-reranker-v2-m3;
     - Docling e i suoi modelli;
     - OCRmyPDF (MPL-2.0, eccezione approvata);
     - Ghostscript (AGPL-3.0, eccezione approvata; nota sugli obblighi in caso di distribuzione delle immagini);
     - Tesseract con tessdata `ita`;
     - LanceDB, con pylance e pyarrow;
     - SQLite;
     - cryptography, alla versione del passo 2;
     - SQLCipher e sqlcipher3, scartati (ADR 003) ma documentati;
     - FastAPI, Uvicorn, pydantic, pydantic-settings, httpx;
     - PyTorch CPU, transformers;
     - Python, uv, ruff, mypy, pytest;
     - busybox (GPL-2.0, solo spike di test, non distribuito);
     - modello locale `LOCAL_MODEL`: "da definire";
     - API Anthropic: termini di servizio, non una licenza.
   - **Fonti:** PyPI JSON (`license_expression`, `license`, classifier), `LICENSE` su GitHub al tag, model card su Hugging Face. Si può usare WebFetch.
   - Ciò che non si può verificare resta "da verificare", con l'URL da consultare. Nessuna licenza va indicata a memoria come verificata.
   - Una licenza fuori da Apache, MIT, BSD e dalle eccezioni approvate si segnala come escalation (WORKFLOW §7).
   - **Commit:** `docs: add licenses inventory`.
   - **Verifica:** `for c in 'Open WebUI' Ollama LiteLLM rizzo-pii bge-m3 bge-reranker-v2-m3 Docling OCRmyPDF Ghostscript Tesseract LanceDB cryptography SQLCipher FastAPI; do grep -q "$c" docs/licenses.md || echo "manca $c"; done` non stampa nulla.

7. **Stato delle ADR in `CLAUDE.md` e TRD §9**
   - **File:** `CLAUDE.md` (Stato e ADR), `docs/TRD.md` §9, `README.md` solo se elenca le ADR.
   - **TRD §9:**
     - 001, 002, 003, 005, 006, 009: Accettata;
     - 004: Accettata oppure "Proposta — in attesa dell'owner";
     - 005 con nota "prototipo E2E rinviato alla fase cloud";
     - 007 e 008: Aperta.
   - **`CLAUDE.md`:**
     - Stato: piano 002 completato, in attesa di review;
     - regole operative nuove:
       - chiave Anthropic solo nel container `litellm` tramite secret file;
       - mai `env_file: .env`;
       - riesecuzione di `spike_egress.sh` dopo ogni aggiornamento di Docker Desktop;
     - link a `docs/licenses.md`.
   - **Commit:** `docs: update ADR status in CLAUDE.md and TRD`.
   - **Verifica:**
     - `for n in 002 003 004 005 009; do ls docs/adr/$n-*.md >/dev/null || echo "manca ADR $n"; grep -q "$n" CLAUDE.md || echo "CLAUDE.md senza $n"; done` non stampa nulla;
     - `powershell -NoProfile -ExecutionPolicy Bypass -File run.ps1 test-security; echo "exit=$?"` → `exit=0`.

## Criteri di accettazione
- [x] Le ADR 002, 003, 004, 005 e 009 esistono e seguono `docs/adr/_template.md`: Stato, Data, Contesto, Decisione, Alternative considerate, Conseguenze, Invarianti/requisiti toccati. Ogni fatto esterno ha una fonte oppure è marcato "da verificare".
- [x] ADR 002 riporta la tabella reale di `spike_secrets.sh` e sceglie un meccanismo in cui la chiave Anthropic non compare in `docker inspect` né in `compose config` ed è montata solo in `litellm`. `CLOUD_MODEL` ha un default confermato in `.env.example`.
- [x] ADR 003 confronta le due opzioni con dati verificati. Il prototipo passa `ruff`, `ruff format --check`, `mypy --strict` e `pytest`. `uv sync --locked` funziona e `cryptography` è fissata con `==`.
- [x] ADR 004 riporta i risultati reali di S-ctrl e S0–S4 (S5 se applicabile) e la mitigazione scelta. Se la mitigazione richiede un servizio in più, lo stato è "Proposta" e la cosa è segnalata all'owner.
- [x] Dopo ogni spike non restano container né reti `llw-spike*`.
- [x] ADR 005 indica tag e digest di Open WebUI e dichiara il rinvio del prototipo E2E.
- [x] ADR 009 riporta i nomi degli header verificati sul tag. TRD non contiene più "solo titolare" né "visibili solo al titolare". INV-8 ha il nuovo testo in TRD e `CLAUDE.md`. TRD §9 contiene la riga 009.
- [x] `docs/licenses.md` copre tutti i componenti elencati al passo 6.
- [ ] `run.ps1 test` e `run.ps1 test-security` restituiscono 0. `check_secrets.py` restituisce 0. La CI è verde. — *aperto: nessun push (accettato dall'owner)*
- [x] `git log --oneline main..feat/002-decisioni` mostra 7 commit di passo (più l'eventuale `docs: add plan 002`). `git log -p main..HEAD -- .env secrets/` non stampa nulla.

## Rischi e invarianti toccate
- **INV-3:**
  - gli spike non devono mai caricare il `.env` reale (`--project-directory` e `--env-file` puntano alla cartella temporanea);
  - il file materializzato in `secrets/` resta su disco, in chiaro su NTFS, per permettere il riavvio automatico (NF-08);
  - PS 5.1 con `Set-Content` aggiunge BOM e CRLF che corrompono la chiave: va usato `WriteAllText` senza BOM;
  - `env_file: .env` in un piano futuro porterebbe la chiave nel core, e il test INV-3 deve vietarlo.
- **INV-2:**
  - i risultati valgono solo per la versione di Docker Desktop misurata;
  - S4 potrebbe bloccare il TCP ma non il DNS esterno tramite il resolver integrato (canale di esfiltrazione): in quel caso vale il ramo (c);
  - le sonde coprono solo IPv4;
  - `host.docker.internal` non è misurato e va segnalato come limite.
- **INV-8 e header:** gli header sono affidabili solo se la chiave interna resta tra `webui` e `core`. Gli admin di Open WebUI possono eseguire codice nelle Functions e quindi leggerla: sono fiducia per costruzione nell'MVP.
- **LiteLLM:**
  - budget e spesa persistenti potrebbero richiedere Postgres, cioè un servizio in più, non ammesso: documentare cosa offre la versione senza database;
  - il costo stimato (F-20) dipende dalla tabella prezzi del modello scelto.
- **ADR 003:**
  - il volume `rag-index` (LanceDB) e il disco WSL2 non sono cifrati; testo estratto e percorsi, che contengono nomi di clienti, restano in chiaro a riposo (NF-14 garantisce solo "mai fuori dal PC");
  - una colonna sensibile dimenticata non è cifrata: va coperta dai test dello schema.
- **Licenze:** Ghostscript AGPL comporta obblighi se le immagini vengono distribuite agli studi. Va documentato, non risolto qui.
- **ADR 005:** il conflitto del carattere `#` nell'input di Open WebUI; l'installazione delle Functions non è dichiarativa.
- **Secret scan:** nelle ADR non vanno incollati valori che assomigliano a chiavi, neanche gli output dello spike: lo spike non stampa mai valori.
- **Git Bash:** senza `MSYS_NO_PATHCONV=1` i percorsi nei comandi docker vengono riscritti. Gli spike non girano in CI e sono una verifica manuale.

## Domande aperte / ADR necessarie
- **PRD:** F-48 (Must) e le righe di rischio 167 e 170 contraddicono D1. Proposta: annotare F-48 come "rinviato oltre l'MVP (ADR 009)" in un commit separato. Serve il consenso dell'owner: questo piano non modifica il PRD.
- **PRD domanda 2** (zero data retention e hosting UE) e l'etichetta "Provider LLM UE" del TRD: con Anthropic vanno confermati con contratto e DPA. Non si verificano in questo piano.
- **Proxy davanti a `webui`:** se ADR 004 finisce nel ramo (c), l'owner deve approvare il sesto servizio prima del piano compose.
- Bozze approvabili solo dal loro autore o da chiunque? D1 non lo dice: da decidere prima del piano cloud.
- BitLocker o un'altra cifratura del disco host come requisito operativo per coprire `rag-index`: da decidere in `docs/operations.md`.

## Log di implementazione
Eseguito il 2026-11-09 su `feat/002-decisioni`.

- **Preliminare (note review 001)**: confine a sinistra `(?<![A-Za-z0-9_])` sui pattern `sk-` con test (`risk-` + 30 `a` non produce match); `check_secrets` fallisce se un path tracciato è `.env` o sta sotto `secrets/` (stampa solo il path), con test; `run.ps1 test` esegue anche `ruff format --check .`.
- **Passo 1 (ADR 002)**: spike segreti, tabella reale in ADR: A e B non espongono la chiave in `docker inspect` né in `compose config`; C sì. Scelta A. LiteLLM v1.108.3 (LTS), digest `sha256:f14d0a035d84d1a8bc98538faf5999e456641fd4cfa191822fd4be1934c1f4f6`; busybox 1.37, digest indice `sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec`. `CLOUD_MODEL=claude-sonnet-5-5` (confermato su docs.anthropic.com, prezzo presente nella tabella di LiteLLM). Il **budget di LiteLLM senza database non è applicato** (avviso esplicito all'avvio): nell'MVP resta il costo per richiesta (`x-litellm-response-cost`).
- **Passo 2 (ADR 003)**: cifratura applicativa; `cryptography==50.0.2`; `field_cipher.py` con 14 test. `sqlcipher3-binary` 0.6.0: solo wheel cp312 x86_64, un solo autore, nessun tipo. `pythonpath = ["."]` aggiunto a pytest.
- **Passo 3 (ADR 004)**: lo spike ha mostrato che `edge` normale (S2, S3) e `edge` senza masquerade (S4) raggiungono internet su Docker Desktop 4.92.0; S5 (`gateway_mode_ipv4=isolated`) non creabile senza `--internal`. Ramo (c) dell'albero (proxy, sesto servizio) proposto; **l'owner ha deciso di accettare l'egress di `webui` e restare a 5 servizi** (commit dedicato): ADR 004 Accettata, INV-2 riformulata in TRD §3.3 e `CLAUDE.md`, NF-01 del PRD annotata come rivista. Rischio residuo mitigato da configurazione e test di configurazione di `webui` (da implementare con il compose).
- **Passo 4 (ADR 005)**: Open WebUI v0.13.3, digest `sha256:46b59158e6558eeb980bc828e0f1b30238ad24d82ed84d5e5eda1dab2a082f14`. Il carattere `#` è un innesco dei suggerimenti: filtri con sintassi provvisoria `[cliente=...] [fascicolo=...]`; comportamento runtime da verificare. Functions non installabili in modo dichiarativo (UI o API).
- **Passo 5 (ADR 009)**: header verificati su v0.13.3 e inoltrati anche verso le connessioni OpenAI; `ENABLE_FORWARD_USER_INFO_HEADERS` default False. TRD e `CLAUDE.md` allineati; INV-8 riformulata. PRD: F-48 e righe di rischio annotate come rinviate (commit separato, decisione dell'owner).
- **Passo 6**: `docs/licenses.md`. Da segnalare: clausola di branding di Open WebUI; modelli Docling con CDLA-Permissive-2.0; identità di rizzo-pii da confermare.
- **Passo 7**: stato delle ADR in `CLAUDE.md` e TRD §9.
- **Verifiche**: `run.ps1 test` e `run.ps1 test-security` con exit 0; `check_secrets.py` exit 0; nessun container né rete `llw-spike*` residui; `git log -p main..HEAD -- .env secrets/` vuoto.

### Domande aperte (non bloccanti)
- Chi può approvare le bozze (solo l'autore o chiunque): da decidere prima del piano cloud.
- BitLocker o altra cifratura del disco host per coprire `rag-index`: da decidere in `docs/operations.md`.
- DPA e zero data retention di Anthropic (PRD domanda 2): non verificati.
- Budget di spesa: LiteLLM richiede un database; limite da tenere nel core o nuova ADR.

### Deviazioni dal piano
- Piano: ADR 004 sul ramo (c) "Proposta"; deciso dall'owner di accettare l'egress di `webui` (vedi sopra).
- Modifica del PRD (NF-01, F-48 e righe di rischio) autorizzata dall'owner, in commit separati.
- Modifiche a `run.ps1` (aggiunto `ruff format --check`) e a `tests/security/check_secrets.py` (confine a sinistra, path vietati): passo preliminare chiesto dall'orchestratore, fuori dal perimetro originale del piano.
- Decisione dell'ADR 004: ramo (c) dell'albero sostituito dall'accettazione dell'egress di `webui` da parte dell'owner; INV-2 riformulata.
- Nel corso delle verifiche sono stati scaricati in `%TEMP%` alcuni file sorgente di Open WebUI per la lettura; nessun dato del repository.

### Giro 2 (review: CHANGES REQUESTED)
- **B1**: TRD allineato alla nuova INV-2 (tabella servizi, costo/budget di `litellm`, diagramma con reti `edge` e `llm`); ADR 002 cita INV-2 come riformulata in ADR 004.
- **B2**: wrapper dell'ADR 002 specificato fail-closed (`set -eu`, lettura dei due file, `[ -n ... ]` prima di `exec`, escape `$$` in compose) e test del container che non parte con secret mancante o vuoto.
- **B3**: specifica di `test_secrets.py` completata (output renderizzato con tutti i file compose, `ANTHROPIC_API_KEY` vietato in `environment:`, nessun `env_file`, sorgente `file:`, master key solo in `litellm` e `core`, `/proc/1/environ`, confronti via hash).
- **Rete `llm`** (decisione dell'orchestratore): quarta rete `internal: true` per core e litellm; `litellm` su `llm` + `egress`, non su `internal`; `webui` non lo raggiunge. ADR 004, TRD §1, §2, §3.1. Nessun servizio in più.
- **field_cipher**: byte di versione nell'AAD, `TextEncodingError` senza chain per i surrogati, `blind_index` rifiuta `NUL` nel contesto; 7 nuovi test (21 totali).
- **ADR 003**: AAD con `tabella.colonna` e chiave primaria, normalizzazione del blind index, leak di uguaglianza/frequenza, limite 2^32, licenza SQLCipher allineata.
- **check_secrets**: `.env.*` (tranne `.env.example`) e `secrets/` annidate; test di `main()` con repo git temporaneo.
- **ADR 004**: test_egress.ps1 distingue BLOCCATO da ERRORE e verifica che il container giri; INV-2 originale marcata.
- **Spike**: ERRORE al posto di BLOCCATO/NO quando una sonda non gira; controllo di `run_dual` (exit 3 se incompleto); controllo di `mktemp`. Non rieseguiti, solo `bash -n`.
- **Annotazioni**: PRD F-50 e F-22, ADR 001 (`/audit/export`), escalation in `docs/licenses.md` (busybox, PyTorch, Python, SQLite).

## Esito review
### Giro 1 — Reviewer (Opus), 2026-11-09 — CHANGES REQUESTED
Bloccanti: B1 TRD/ADR 002 non allineati alla nuova INV-2 e al budget LiteLLM; B2 wrapper ADR 002 fail-open; B3 specifica INV-3 incompleta. Più non bloccanti su field_cipher, ADR 003, check_secrets, spike, annotazioni PRD/ADR, licenze. Suggerita rete dedicata core↔litellm, adottata dall'orchestratore (rete `llm`).

### Giro 2 — Reviewer (Opus), 2026-11-09 — APPROVED
Verifiche: run.ps1 test exit 0 (core 21 test, anonymizer 1); run.ps1 test-security exit 0 (19 test); check_secrets.py exit 0; nessun .env/secrets/ né valori simili a chiavi in 69a6a62..HEAD; bash -n OK sugli spike (non rieseguiti).
Bloccanti B1, B2, B3 risolti; non bloccanti del giro 1 corretti; rete llm coerente in ADR 004, TRD §1/§2/§3.1, ADR 002.
Note residue: N1 byte NUL in ADR 003 (verificato all'atto del merge: assente in HEAD); N2 diagramma TRD §1 e N3 riga duplicata in TRD §2.4, corretti dall'orchestratore prima del merge, insieme alla menzione esplicita "webui non raggiunge litellm" in INV-2; N4 (spike_egress e spike_secrets escono con 0 anche con celle ERRORE) rinviato al piano 003, dove test_egress.ps1 sostituisce lo spike come gate.
