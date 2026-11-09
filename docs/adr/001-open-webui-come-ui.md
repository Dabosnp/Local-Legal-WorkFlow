# 001 — Open WebUI come interfaccia

Stato: Accettata
Data: 2026-11-09

## Contesto

Serve un'interfaccia di chat per gli utenti dello studio. Il TRD (§9) prevedeva la scelta di Open WebUI rispetto a LibreChat, da formalizzare. La logica sensibile (pseudonimizzazione, bozze, approvazione, ri-identificazione, registro) vive solo nel `core` e nell'`anonymizer` (TRD §1.1).

## Decisione

Si usa Open WebUI come interfaccia, come strato di presentazione sottile e sostituibile. Vincoli (TRD §1.1 e §2.5):

- unica connessione: il `core` come backend OpenAI; Open WebUI non parla mai direttamente con Ollama né con LiteLLM;
- disattivati: RAG interno, web search, connessioni dirette ad altri provider, telemetria, controllo aggiornamenti; il retrieval è solo nel core;
- branding non modificato (vincolo di licenza);
- l'Action "Approva e invia" chiama `POST /drafts/{id}/approve` e contiene solo codice di collegamento, nessuna logica di sicurezza.

## Alternative considerate

- LibreChat (TRD §9).

## Conseguenze

- L'interfaccia è sostituibile senza toccare le regole di sicurezza, che stanno nel core.
- I nomi esatti delle variabili di configurazione vanno verificati sulla versione fissata e coperti da test (TRD §2.5).
- Per decisione dell'owner, gli "admin Open WebUI" sostituiscono il ruolo "titolare" per gli endpoint amministrativi (`/rag/status`, `/rag/reindex`, `/audit/export`; ADR 009).

## Invarianti/requisiti toccati

INV-2, INV-3 (nessuna connessione diretta della UI a provider o internet); TRD §1.1, §2.1, §2.5.
