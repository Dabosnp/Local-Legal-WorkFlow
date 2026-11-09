# 006 — RAG nel core con LanceDB embedded

Stato: Accettata
Data: 2026-11-09

## Contesto

Il RAG sull'archivio dello studio richiede ingestione, indice e retrieval. Il TRD (§2.6) lo colloca nel `core`, dove valgono verifica delle citazioni e controlli di sicurezza. Il TRD (§9) lo indicava come proposta.

## Decisione

- Il RAG è un modulo del core, in `services/core/rag/`, con un worker di ingestione in background e il retriever.
- Indice: LanceDB embedded nel volume `rag-index`, con vettori densi e indice full-text (BM25) sugli stessi chunk.
- Embedding: `bge-m3` tramite Ollama.

## Alternative considerate

- Servizi separati: Qdrant più un servizio di ingestione. Scartata.

## Conseguenze

- Nessun servizio aggiuntivo.
- Il backup dell'indice è la copia della cartella del volume `rag-index`, incluso nel backup (F-34); la cartella dell'archivio no, è dello studio.
- Chat ed embedding contendono la memoria di Ollama (TRD §2.6 e §5).

## Invarianti/requisiti toccati

INV-8 (rivista da ADR 009, fase 1), INV-9, INV-10, INV-11; TRD §2.6 e §5.
