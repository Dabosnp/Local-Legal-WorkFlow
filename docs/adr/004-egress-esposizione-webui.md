# 004 — Esposizione di `webui` e isolamento dell'egress su Docker Desktop

Stato: Proposta — in attesa dell'owner
Data: 2026-11-09

## Contesto

Il TRD (§3.2) prevede che `webui` sia collegato a una rete `internal: true` e a una rete `edge`, perché i container solo su reti internal non possono pubblicare porte. L'invariante INV-2 chiede che **solo `litellm` raggiunga internet**. Il TRD lasciava da verificare se, su Docker Desktop, `webui` su `edge` abbia accesso a internet. Lo spike `tests/security/spike_egress.sh` lo misura.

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

## Decisione (proposta)

Albero di decisione del piano 002: il ramo (a) è escluso da S2/S3, il ramo (b) da S4 e S5. Si applica il **ramo (c)**: `webui` resta **solo** sulla rete `internal`, e un **reverse proxy minimale** sulla rete `edge` pubblica la porta su `127.0.0.1:3000` (`BIND_ADDRESS` per la LAN) e inoltra a `webui` sulla rete internal. Il proxy non ha accesso a nient'altro che a `webui`.

Questo richiede un **sesto servizio**, che il TRD vieta senza ADR: la decisione spetta all'owner. **Questa ADR resta "Proposta" e non va implementata** finché l'owner non la approva (WORKFLOW §7). Il proxy raggiungerebbe comunque internet dalla rete `edge` (come `webui` in S2): va quindi scelto con superficie minima e va valutato come limitare il suo egress (da definire nel piano del compose, con una nuova misura). Il rischio residuo non è eliminato da questa ADR.

## Alternative considerate

- **Regole iptables o `DOCKER-USER` nella VM di Docker Desktop**: non persistenti né supportate; scartate.
- **Sole impostazioni di Open WebUI** (disattivare web search, ecc.): non sono un isolamento di rete (NF-01); scartate come garanzia di INV-2.
- **Opzioni della rete `edge`** (masquerade, `gateway_mode_ipv4`): misurate, non isolano (S4, S5).
- **Pubblicare la porta da un servizio già esistente** (per esempio il `core`): sposta il problema sul servizio con i dati sensibili; scartata.

## Conseguenze

- Fino all'approvazione dell'owner il piano del compose non può definire la rete `edge` per `webui`.
- Il proxy sarebbe il sesto servizio: TRD §1/§2 e l'intestazione "5 servizi" vanno aggiornati se approvato.
- Lo spike va rieseguito a ogni aggiornamento di Docker Desktop.

### Specifica di `tests/security/test_egress.ps1` (INV-2), da implementare con il compose

Riusare le sonde dello spike (TCP verso 1.1.1.1:80, DNS di `example.com`, HTTP per nome) contro i container reali: devono essere **RAGGIUNTO** solo da `litellm` e **BLOCCATO** da `webui`, `core`, `anonymizer`, `ollama` e dal proxy se approvato; la porta deve risultare pubblicata solo su `127.0.0.1` (o su `BIND_ADDRESS`).

## Invarianti/requisiti toccati

INV-2, NF-01; TRD §1, §2, §3.1, §3.2.
