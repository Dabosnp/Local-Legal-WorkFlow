# 007 — Soglie di qualità del RAG e tolleranza di regressione

Stato: Accettata (owner, 2026-12-10; numeri del passo 15 del piano 009 come baseline per l'MVP)
Data: 2026-12-10

## Contesto

NF-11 chiede il brano corretto tra i primi 5 nell'85% dei casi e il 100% delle citazioni mostrate riconducibili a un brano recuperato, "soglie da confermare dopo la prima misura". Il piano 008 ha misurato l'ingestione (gate di copertura, pagina, `low_text`); il piano 009 misura ricerca ibrida, "non trovato" e citazioni sul corpus sintetico (204 file, 1.484 brani, gold set v1 e v2, dev e holdout). Il corpus sintetico è fatto di atti quasi identici tra loro: sovrastima alcune metriche e ne sottostima altre (in particolare penalizza la ricerca densa, che non separa i numeri di fattura).

## Decisione

1. **Gate assoluti.** `citation_validity` = 1,0 (INV-9, solo con generazione); gate di ingestione del piano 008 invariati (`page_accuracy` 1,0, `chunk_coverage` 0,95, `low_text_flagged` 1,0); `not_found_accuracy` >= 0,8 sul gold v1 (domande senza risposta semplici); `false_not_found_rate` <= 0,05 sul gold v2 (tetto).
2. **Non regressione** rispetto a `eval/rag/baseline.json`, per split e versione del gold set, con tolleranza di **una domanda** (1/n, `tolerance_questions` in `thresholds.json`): `hybrid_recall_at_5`, `hybrid_mrr`, `not_found_accuracy`, `false_not_found_rate` (non può salire) e, con generazione, `citation_accuracy`.
3. **Obiettivi non bloccanti**: `hybrid_recall_at_5` >= 0,85 (NF-11) e `citation_accuracy` alta; diventano gate dopo una misura su documenti reali di uno studio (DEBT T-31, nuova voce di rimisura).
4. **Informative**: recall@5 e MRR solo densi e solo full-text, `doc_recall_at_10`, `answer_has_citation`, `not_found_accuracy` del gold v2, sovrapposizione lessicale delle citazioni, latenze.
5. L'holdout si misura una volta per ogni taratura; la baseline si aggiorna solo con un piano approvato e mai al ribasso senza decisione dell'owner.
6. **Parametri di retrieval tarati sul dev** (piano 009, passo 15): `retrieval_candidates` 6, `TOP_K` 6, `RELEVANCE_THRESHOLD` 0,54 (similarità coseno), `RELEVANCE_TEXT_MIN_SCORE` 7,0 (punteggio BM25), contesto 12.000 caratteri. La variabile `RELEVANCE_TEXT_MIN_SCORE` è una deviazione da ADR 013 D3 ("qualsiasi risultato testuale"), accettata dall'owner perché la regola D3 rendeva impossibile il "non trovato" (la ricerca testuale con OR restituisce sempre qualcosa). Il punteggio BM25 dipende dalla dimensione del corpus: va riverificato su archivi molto diversi.
7. **Reranker**: D2-A confermata, nessun reranker in questa fase (`RERANK_ENABLED` rifiutato dalla configurazione).

### Misure della baseline (corpus sintetico, generazione con `LOCAL_MODEL`, temperatura 0, seme fisso)

| Metrica | dev v1 | dev v2 | holdout v1 | holdout v2 |
|---|---|---|---|---|
| `hybrid_recall_at_5` | 0,2778 | 0,6923 | 0,5000 | 0,8571 |
| `hybrid_mrr` | 0,1120 | 0,4295 | 0,1906 | 0,5000 |
| `not_found_accuracy` | 1,0 | 0,0 | 1,0 | 0,0 |
| `false_not_found_rate` | 0,0 | 0,0 | 0,0 | 0,0 |
| `citation_validity` | 1,0 | 1,0 | 1,0 | 1,0 |
| `answer_has_citation` | 0,6111 | 0,8333 | 0,5625 | 0,5000 |
| `citation_accuracy` | 0,1667 | 0,6154 | 0,3750 | 0,5714 |

Riferimento v1: recall@5 solo full-text 0,5385 (dev) e 0,5833 (holdout); solo denso 0,0 su entrambi. Il recall ibrido v1 include 5 domande su PDF scansionati che non possono combaciare per costruzione (tetto 13/18 sul dev). Latenza di recupero (embedding della domanda, due ricerche, fusione): p50 62-71 ms, p95 77-94 ms (NF-12); macchina di misura: AMD Ryzen 7 H 255 (16 thread), 26 GB di RAM, Ollama su CPU.

**Obiettivo NF-11 (recall@5 >= 0,85) non raggiunto** sul gold v1 e sul dev v2; raggiunto sul holdout v2 (pochi casi). L'owner ha scelto di accettare con voci DEBT (rimisura su documenti reali, domande "quasi pertinenti") invece di aprire un piano per il reranker o per il contesto nell'embedding.

## Alternative considerate

- Tolleranza 0: un caso instabile su 36 domande blocca ogni modifica.
- Gate assoluti a 0,85 subito: `eval-rag` rosso per un limite del corpus, non del codice.
- Ricerca ibrida nativa di LanceDB: fusione opaca (ADR 013 D1).
- Soglia solo sulla similarità densa: sul corpus sintetico la similarità è 0,53-0,65 per qualsiasi coppia domanda-brano.

## Conseguenze

- `eval/rag/thresholds.json` riflette questa ADR; WORKFLOW §5 ("non peggiora oltre la tolleranza dell'ADR 007") è verificabile con `.\run.ps1 eval-rag`.
- Le domande "quasi pertinenti" senza risposta (stessa parte e stesso tipo di atto, numero inesistente) non producono "non trovato" dal retrieval (`not_found_accuracy` v2 = 0,0): la mitigazione è la verifica delle citazioni e il prompt fisso (DEBT).
- `eval-rag` esce comunque con 1 finché `page_accuracy` e `chunk_coverage` dell'ingestione restano sotto il gate (DEBT T-33, accettato).

## Invarianti/requisiti toccati

INV-9; NF-11, NF-12; TRD §7; WORKFLOW §4, §5; ADR 006, 012, 013.
