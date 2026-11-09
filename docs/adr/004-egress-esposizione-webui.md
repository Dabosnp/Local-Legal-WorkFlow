# 004 — Esposizione di `webui` e isolamento dell'egress su Docker Desktop

Stato: Accettata
Data: 2026-11-09

## Contesto

Il TRD (§3.2) prevede che `webui` sia collegato a una rete `internal: true` e a una rete `edge`, perché i container solo su reti internal non possono pubblicare porte. L'invariante INV-2, nella sua formulazione originale, chiede che **solo `litellm` raggiunga internet**. Il TRD lasciava da verificare se, su Docker Desktop, `webui` su `edge` abbia accesso a internet. Lo spike `tests/security/spike_egress.sh` lo misura.

## Risultati dello spike

Docker engine 29.8.0, compose 5.5.1, Docker Desktop 4.92.0 (240144), 2026-11-09. Solo IPv4. `host.docker.internal` non è misurato (limite).

| Scenario | TCP 1.1.1.1:80 | DNS esterno | HTTP per nome | Porta da host (127.0.0.1:38080) | docker port |
|---|---|---|---|---|---|
| S-ctrl (bridge di default) | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO | - | - |
| S0 (solo internal, con `-p`) | BLOCCATO | BLOCCATO | BLOCCATO | BLOCCATO | (vuoto) |
| S1 (solo internal) | BLOCCATO | BLOCCATO | BLOCCATO | - | - |
| S2 (internal + edge normale) | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO | - | - |
| S3 (S2 con `-p 127.0.0.1:38080:8080`) | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO (HTTP 404 di busybox httpd) | 127.0.0.1:38080 |
| S4 (S3, edge con `enable_ip_masquerade=false`) | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO | RAGGIUNTO (404) | 127.0.0.1:38080 |
| S5 (`gateway_mode_ipv4=isolated` su edge) | n/d | n/d | n/d | n/d | n/d |

- S-ctrl valida la misura: il controllo positivo raggiunge internet.
- S0 conferma l'affermazione del TRD §3.2: senza `edge` la porta non è raggiungibile dall'host.
- S2, S3: un container su `edge` raggiunge internet (TCP, DNS e HTTP). Il design del TRD, così com'è, **viola INV-2** per `webui`.
- S4: disattivare il masquerading sulla rete `edge` **non** blocca nulla su Docker Desktop 4.92.0.
- S5: `gateway_mode_ipv4=isolated` non è utilizzabile. Secondo https://docs.docker.com/engine/network/port-publishing/ il modo `isolated` si può usare solo con una rete creata con `--internal`, e le reti internal non pubblicano porte (S0); la creazione senza `--internal` è fallita nello spike.

## Decisione

Decisione dell'owner (2026-11-09): si **accetta l'egress di `webui`** e si **resta a 5 servizi**, senza proxy. L'albero di decisione del piano 002 portava al ramo (c) (proxy, sesto servizio), che l'owner ha scartato.

- `webui` è collegato alla rete `internal` e alla rete `edge`; la porta è pubblicata solo su `${BIND_ADDRESS:-127.0.0.1}:3000`.
- L'accesso di `webui` a internet è un **rischio residuo accettato dall'owner (2026-11-09)**, mitigato **solo da configurazione**: telemetria, controllo aggiornamenti, web search, connessioni dirette e download di modelli disattivati; modalità offline; immagine fissata per digest (INV-6).
- Nomi delle variabili verificati nel sorgente di Open WebUI v0.13.3 (`backend/open_webui/env.py`, `config.py`, `Dockerfile`; tag e digest in ADR 005):
  - `OFFLINE_MODE=true` (imposta `HF_HUB_OFFLINE=1` e disattiva `ENABLE_VERSION_UPDATE_CHECK`);
  - `ENABLE_VERSION_UPDATE_CHECK=false`;
  - `ENABLE_WEB_SEARCH=false` (default False);
  - `ENABLE_DIRECT_CONNECTIONS=false` (default False);
  - `ENABLE_OLLAMA_API=false` (la UI parla solo con il core);
  - `ENABLE_COMMUNITY_SHARING=false` (default True);
  - `ENABLE_OTEL=false` (default False);
  - `SCARF_NO_ANALYTICS=true`, `DO_NOT_TRACK=true`, `ANONYMIZED_TELEMETRY=false` (impostate nel `Dockerfile` dell'immagine, da riaffermare nel compose);
  - il RAG interno resta disattivato (`BYPASS_EMBEDDING_AND_RETRIEVAL`, ADR 005 e piano del compose).
  I nomi `ENABLE_*` e `OFFLINE_MODE` non coprono ogni comportamento di rete a runtime: l'efficacia effettiva va confermata con un test (sotto), non con la sola lettura del sorgente.
- INV-2 è riformulata (TRD §3.3, `CLAUDE.md`): "Solo `litellm` e `webui` hanno una rete con accesso a internet; `core`, `anonymizer` e `ollama` non lo hanno (tranne il job `models-pull`). `webui` ha telemetria, aggiornamenti e download disattivati, verificati da test di configurazione." NF-01 del PRD è annotata come rivista da questa ADR.

### Topologia di rete

Quattro reti, nessun servizio in più:

| Rete | Tipo | Servizi |
|---|---|---|
| `internal` | `internal: true` | `webui`, `core`, `anonymizer`, `ollama` |
| `llm` | `internal: true` | solo `core` e `litellm` |
| `egress` | normale | `litellm` (e il job `models-pull`) |
| `edge` | normale | `webui`, per la porta pubblicata |

`litellm` sta su `llm` + `egress` e **non** su `internal`: `webui` (che ha egress e Functions eseguibili dagli admin) non raggiunge `litellm` direttamente e non può usarlo come uscita né per leggerne la chiave. `core` sta su `internal` + `llm`. Decisione dell'orchestratore su suggerimento della review; TRD §1, §2 e §3.1 aggiornati.

### Specifica dei test (INV-2), da implementare con il compose

- `tests/security/test_egress.ps1`: riusa le sonde dello spike (TCP verso 1.1.1.1:80, DNS di `example.com`, HTTP per nome) contro i container reali. Prima di ogni sonda verifica che il container sia in esecuzione e distingue **BLOCCATO** (la sonda gira e non raggiunge la destinazione) da **ERRORE** (sonda non eseguibile, container assente, comando mancante): ERRORE fa fallire il test. Attesi: **BLOCCATO** da `core`, `anonymizer` e `ollama`; **RAGGIUNTO** da `litellm`. In più `webui` non deve risolvere né raggiungere `litellm` (nessuna rotta condivisa). Verifica inoltre che la porta di `webui` sia pubblicata solo su `127.0.0.1` (o su `BIND_ADDRESS`).
- Test di configurazione di `webui`: dal compose renderizzato e da `docker inspect` risultano impostate le variabili sopra (valori attesi); nessuna connessione a provider diversi dal core; log di `webui` senza tentativi di connessione in uscita (da definire nel piano del compose).

## Alternative considerate

- **Regole iptables o `DOCKER-USER` nella VM di Docker Desktop**: non persistenti né supportate; scartate.
- **Sole impostazioni di Open WebUI** (disattivare web search, ecc.): non sono un isolamento di rete (NF-01); scartate come garanzia di INV-2.
- **Reverse proxy minimale su `edge` con `webui` solo su `internal`** (ramo (c)): scartato per scelta dell'owner: semplicità, 5 servizi. Avrebbe richiesto un sesto servizio, e il proxy stesso su `edge` avrebbe avuto egress.
- **Opzioni della rete `edge`** (masquerade, `gateway_mode_ipv4`): misurate, non isolano (S4, S5).
- **Pubblicare la porta da un servizio già esistente** (per esempio il `core`): sposta il problema sul servizio con i dati sensibili; scartata.

## Conseguenze

- `webui` può raggiungere internet: se la configurazione fallisce o un componente di Open WebUI ignora le variabili, i dati possono uscire da `webui` (che vede testo originale e conversazioni). È il rischio residuo accettato; la mitigazione è la configurazione, i test di configurazione e il digest fissato.
- TRD §3.2, §3.3 e `CLAUDE.md` riformulati; il TRD resta a 5 servizi.
- Lo spike va rieseguito a ogni aggiornamento di Docker Desktop.

## Invarianti/requisiti toccati

INV-2 (riformulata), NF-01 (rivista); TRD §2, §3.1, §3.2, §3.3.
