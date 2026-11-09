# 002 — LiteLLM come gateway verso Anthropic e gestione della chiave

Stato: Accettata
Data: 2026-11-09

## Contesto

Il TRD (§2.4) lasciava aperta la scelta tra LiteLLM e la chiamata diretta dal core, e il meccanismo con cui la chiave del provider arriva al servizio che la usa. L'owner ha deciso che il provider cloud è Anthropic. Il vincolo è INV-3: le chiavi dei provider stanno solo in `litellm`. Il `.env` contiene chiavi reali e non deve essere caricato da nessuno spike.

## Decisione

1. **Si resta a 5 servizi.** LiteLLM è l'unico detentore della chiave Anthropic e fornisce budget e costo stimato per F-20. Non si passa alla chiamata diretta dal core.
2. **Meccanismo dei segreti: variante A** (secret `file:` più entrypoint wrapper).
   - `run.ps1 up` (piano futuro) legge da `.env` soltanto `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY`, senza stamparle.
   - Le scrive in `secrets/anthropic_api_key` e `secrets/litellm_master_key` con `[IO.File]::WriteAllText` e `UTF8Encoding($false)`: niente BOM e niente newline finale (`Set-Content` di PowerShell 5.1 aggiunge BOM e CRLF che corrompono la chiave).
   - Compose monta `anthropic_api_key` **solo** nel servizio `litellm`.
   - Un entrypoint wrapper esporta le variabili dai file ed è **fail-closed**: se un secret manca o è vuoto, il container non parte. Specifica (in compose ogni `$` va scritto `$$`):
     ```sh
     set -eu
     k="$(cat /run/secrets/anthropic_api_key)"
     m="$(cat /run/secrets/litellm_master_key)"
     [ -n "$k" ] && [ -n "$m" ] || exit 1
     export ANTHROPIC_API_KEY="$k" LITELLM_MASTER_KEY="$m"
     exec litellm --config ...
     ```
     Con `set -eu` un file mancante interrompe lo script (`cat` fallisce); il controllo `[ -n ... ]` copre il file vuoto. Senza questo, la variabile uscirebbe vuota e LiteLLM partirebbe senza master key (fail-open).
   - `config.yaml` usa `api_key: os.environ/ANTHROPIC_API_KEY`.
3. `LITELLM_MASTER_KEY` è una chiave interna, non del provider: si monta a `litellm` e a `core`; il core la legge con `secrets_dir=/run/secrets` di pydantic-settings.
4. Versione fissata: `ghcr.io/berriai/litellm:v1.108.3` (release LTS del 2026-11-07), digest `sha256:f14d0a035d84d1a8bc98538faf5999e456641fd4cfa191822fd4be1934c1f4f6`.
5. `CLOUD_MODEL=claude-sonnet-5-5`; nella config di LiteLLM il formato è `anthropic/claude-sonnet-5-5`.

### Risultati dello spike (`tests/security/spike_secrets.sh`)

Misura eseguita il 2026-11-09, Docker engine 29.8.0, compose 5.5.1, con un valore fittizio in una cartella temporanea (il `.env` del repository non viene caricato).

| Variante | Il processo vede la variabile | Valore in docker inspect (.Config.Env) | Valore in compose config (servizio) | Variabile disponibile dopo docker restart |
|---|---|---|---|---|
| A: secret file + entrypoint | SI | NO | NO | SI |
| B: secret da environment + entrypoint | SI | NO | NO | SI |
| C: interpolazione environment | SI | SI | SI | SI |

La sezione `secrets:` di `compose config` non contiene il valore.

- **C scartata**: la chiave compare in `docker inspect` e in `compose config`.
- **B** funziona con compose 5.5.1, ma richiede che la variabile sia nell'ambiente del processo compose a ogni `up`: la chiave dovrebbe quindi vivere nell'ambiente di `run.ps1`, e dopo un riavvio dell'host non c'è un file da cui rileggerla. Il test di riavvio (`docker restart`) l'ha superato, ma non copre un `up` senza la variabile.
- **A** tiene la chiave in un file su disco (in chiaro su NTFS, ma già l'ipotesi del TRD §5) che sopravvive ai riavvii automatici (NF-08) e non richiede variabili nell'ambiente di compose.

### Verifiche su LiteLLM v1.108.3 (eseguite sull'immagine fissata, con valori fittizi e `mock_response`)

| Funzione | Esito |
|---|---|
| `os.environ/<VAR>` in `config.yaml` | Presente nel sorgente (`proxy_server.py`) e usato nella prova; `LITELLM_MASTER_KEY` è letta anche direttamente dall'ambiente |
| `sh` nell'immagine | Presente (`/usr/bin/sh`); il container gira come uid 0 di default (hardening TRD §3.4 da valutare nel piano del compose) |
| Costo per richiesta senza database | SI: l'header `x-litellm-response-cost` è presente (0.00022 per 10 token in ingresso e 20 in uscita con `claude-sonnet-5-5`) |
| Prezzo del modello | Presente nella tabella dell'immagine: 2e-06 per token in ingresso, 1e-05 in uscita (coerente con i 2 / 10 USD per MTok della pagina Models overview di Anthropic). La chiave della tabella è `claude-sonnet-5-5`; con `anthropic/claude-sonnet-5-5` il costo viene calcolato lo stesso |
| Budget **senza database** | **NON applicato.** Con `litellm_settings.max_budget` e nessun database, all'avvio compare un avviso: il budget non viene applicato e le richieste non vengono mai bloccate. Il budget richiede `DATABASE_URL`, cioè un database: nell'MVP non è disponibile senza un servizio in più (non ammesso). Il costo per richiesta resta invece disponibile; il conteggio e il limite di spesa vanno tenuti dal core (registro, F-20), oppure si apre una nuova ADR |
| Telemetria | Il campo `litellm.telemetry` non esiste in questa versione; il modulo `proxy/telemetry` dichiara che non si registra nulla finché non si sceglie una destinazione (`LITELLM_TELEMETRY_DESTINATION`), ed esiste la variabile `LITELLM_TELEMETRY_DISABLED` (campo `disabled`) da impostare comunque nel compose. Test di conferma da scrivere nel piano del compose |
| Logging dei payload | `litellm_settings.turn_off_message_logging` presente |
| Mappa prezzi | Per default è scaricata da GitHub all'avvio; `LITELLM_LOCAL_MODEL_COST_MAP=True` usa quella inclusa nell'immagine (da impostare, vedi sorgente `get_model_cost_map.py`) |
| Licenza | MIT fuori da `enterprise/`; la cartella `enterprise/` ha una licenza propria, non va usata (vedi `docs/licenses.md`) |

Modello: la pagina "Models overview" di docs.anthropic.com elenca `claude-sonnet-5-5` come ID API (ritiro non prima del 28 settembre 2027).

### Specifica di `tests/security/test_secrets.py` (INV-3), da implementare con il compose

Tutti i controlli statici lavorano sull'output renderizzato di `docker compose config`, con **tutti** i file compose (`compose.yml`, `compose.gpu.yml`), non sul testo dei file.

- nessun servizio diverso da `litellm` monta `anthropic_api_key`;
- il secret `anthropic_api_key` ha solo sorgente `file:` (mai `environment:`);
- `ANTHROPIC_API_KEY` è vietato in `environment:` di **qualsiasi** servizio, anche nella forma senza valore (`- ANTHROPIC_API_KEY`); è ammessa solo l'esportazione dentro il wrapper di `litellm`;
- vietato qualsiasi `env_file`, non solo `.env`;
- nessuna `${ANTHROPIC_API_KEY}` nei file compose;
- `litellm_master_key` montato solo in `litellm` e `core`;
- `docker inspect` (`.Config.Env`) dei container non contiene la chiave;
- `/proc/1/environ` dei container diversi da `litellm` non contiene la chiave;
- i confronti con il valore reale avvengono tramite hash (SHA-256 del valore e confronto con gli hash dei candidati), il valore non viene mai stampato, nemmeno nei messaggi di fallimento;
- con un secret mancante o vuoto il container `litellm` non parte (exit non zero, niente servizio in ascolto).

## Alternative considerate

- **Chiamata diretta dal core** (un servizio in meno): scartata perché porterebbe la chiave e l'accesso a internet nel core, che gestisce i dati sensibili, e indebolirebbe INV-2 e INV-3.
- **Variante B** (secret da environment) e **variante C** (interpolazione): vedi i risultati sopra.
- **Postgres per i budget di LiteLLM**: richiede un servizio in più, non ammesso senza ADR.

## Conseguenze

- Il budget di LiteLLM non è utilizzabile nell'MVP; il costo per richiesta sì. Il limite di spesa va implementato nel core o con una nuova ADR.
- Il file in `secrets/` resta in chiaro su NTFS; la protezione del disco (BitLocker) è una domanda aperta in `docs/operations.md`.
- Il DPA e la zero data retention di Anthropic sono domande aperte (PRD domanda 2): non verificate qui.
- Il wrapper e `run.ps1` si implementano nel piano che introduce il compose.

## Invarianti/requisiti toccati

INV-3, INV-2 (riformulata in ADR 004), F-20, NF-01, NF-02; TRD §1, §2.4, §5.
