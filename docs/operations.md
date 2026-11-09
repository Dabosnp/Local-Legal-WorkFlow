# Operazioni

Guida operativa per l'installazione e la gestione del sistema. Le sezioni su aggiornamento, backup e ripristino sono da completare man mano che i relativi servizi vengono implementati.

## Prerequisiti

- Windows 11 con Docker Desktop (backend WSL2) avviato; PowerShell 5.1 (quello di Windows) o `pwsh`.
- `uv` (stessa versione della CI, 0.12.19) per i test.
- Memoria: i limiti dei container sono pensati per circa 22 GB (solo CPU): core 1 GB, anonymizer 512 MB, litellm 1 GB, webui 2 GB, ollama 12 GB. Sono proposte da confermare.
- Spazio su disco: circa 6,5 GB per l'immagine di Open WebUI, 1,8 GB per LiteLLM, 1 GB per Ollama e circa 1,4 + 1,2 GB per i due modelli.

## Primo avvio

1. Copiare `.env.example` in `.env` e compilare almeno `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY` (inizia con `sk-`, almeno 32 caratteri). I segnaposto `replace-me` e `sk-change-me` vengono rifiutati.
2. `.\run.ps1 up`: scrive i segreti in `secrets/`, costruisce le immagini, inizializza i volumi e avvia i 5 servizi. Con le immagini in cache richiede meno di 3 minuti (NF-07).
3. `.\run.ps1 models-pull`: scarica `LOCAL_MODEL` ed `EMBED_MODEL` (vedi sotto).
4. Aprire `http://127.0.0.1:3000` e creare l'utente amministratore di Open WebUI (il primo account creato e admin).

Altri comandi: `.\run.ps1 down` (non cancella mai i volumi), `.\run.ps1 logs`, `.\run.ps1 test`, `.\run.ps1 test-security`.

## Reti e servizi

| Rete | Tipo | Chi la usa |
|---|---|---|
| `internal` | interna (nessuna uscita) | webui, core, anonymizer, ollama |
| `llm` | interna | solo core e litellm |
| `edge` | normale, con la porta pubblicata | solo webui |
| `egress` | normale, con uscita verso internet | solo litellm (ollama solo durante `models-pull`) |

`webui` non raggiunge `litellm` (non e sulla rete `llm`). L'unica porta pubblicata e `BIND_ADDRESS:3000` verso la 8080 di webui. `webui` ha accesso a internet tramite `edge`: rischio accettato (ADR 004), mitigato disattivando telemetria, aggiornamenti e download.

## Segreti

- `run.ps1 up` scrive in `secrets/` (ignorata da git) `anthropic_api_key` e `litellm_master_key`, leggendo da `.env` solo le due righe corrispondenti. Genera, solo se assenti, `core_internal_key` (esadecimale, 32 byte) e `audit_db_key` (base64 di 32 byte).
- **`secrets/audit_db_key` non va mai cancellata ne rigenerata**: cifra il registro (ADR 003); senza di essa il database diventa illeggibile. Va inclusa nel backup, separata dai dati.
- `litellm` e `webui` hanno un wrapper di avvio fail-closed: se il file del segreto manca o e vuoto il container esce con errore invece di partire senza chiave. Se uno dei due non parte, controllare `secrets/` e rieseguire `.\run.ps1 up`.
- La cifratura a riposo del disco (BitLocker) e una domanda ancora aperta.
- Su Docker Desktop i permessi dei file in `secrets/` non sono applicati ai container (`uid/gid/mode` valgono solo in Swarm): la protezione e quella del profilo utente Windows.

## Download dei modelli

`.\run.ps1 models-pull` collega temporaneamente `ollama` alla rete `egress`, esegue `ollama pull` per i due modelli e lo scollega in un blocco `finally`; alla fine verifica che `ollama` non sia piu su `egress`. Se il comando viene interrotto (ad esempio con Ctrl+C o chiudendo la finestra) e `ollama` resta collegato, il successivo `.\run.ps1 up` lo scollega; in alternativa `docker network disconnect llw_egress <id>`. `test_egress.ps1` segnala una violazione se `ollama` e su `egress`.

## Archivio

`ARCHIVE_PATH` in `.env` indica la cartella dell'archivio (percorso Windows, anche con spazi); viene montata in sola lettura in `/archive` nel core. Se vuoto si usa `./archive-default` (cartella vuota). Un percorso inesistente fa fallire `up` (voluto: nessuna cartella viene creata).

## GPU

`USE_GPU=1` in `.env` aggiunge `compose.gpu.yml` (riserva delle GPU NVIDIA per ollama). Con la CPU non cambia nulla. Il file e verificato solo con `docker compose -f compose.yml -f compose.gpu.yml config -q`.

## Test di sicurezza

- `.\run.ps1 test-security` esegue sempre i test statici e unit; se i 5 container sono attivi esegue anche i test runtime (`pytest -m docker`) e `tests\security\test_egress.ps1`. Se lo stack e spento, stampa che la parte runtime e stata saltata.
- `test_egress.ps1`, per ogni cella: `RAGGIUNTO` (la sonda e riuscita), `BLOCCATO` (la sonda e stata eseguita ed e fallita; vale solo se il controllo interno dello stesso namespace e riuscito), `ERRORE` (la sonda non ha potuto girare o il suo controllo e fallito: risultato non valido, mai conteggiato come superato). Exit code: 0 conforme, 1 violazione, 2 almeno un ERRORE.
- Dopo ogni aggiornamento di Docker Desktop rieseguire `bash tests/security/spike_egress.sh` (ADR 004).

## Aggiornamento e rollback

Da completare.

## Backup e ripristino

Da completare (includere `secrets/audit_db_key` e i volumi `core-data`, `rag-index`, `webui-data`).

## Risoluzione problemi

- `Variabile ... mancante o vuota in .env`: compilare `.env`.
- `up` fallisce su `ARCHIVE_PATH`: la cartella non esiste.
- Nei log di `webui` compaiono righe `Read-only file system` su `open_webui/static`: sono tentativi di copiare gli asset statici, innocui con `read_only: true`.
- `litellm` unhealthy: controllare che `secrets/anthropic_api_key` e `secrets/litellm_master_key` non siano vuoti.
