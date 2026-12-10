# Come si scrivono le domande del gold set RAG

- Le domande sono in italiano e nascono dal generatore (`llw_eval_rag/generator.py`): ogni documento sintetico contiene due frasi "fatto" (importo, termine) che sono i brani attesi.
- Una voce `answerable` ha `expected` con `path` (relativo, presente nel manifest), `snippet` (frase esatta del testo sorgente) e `page` (PDF) oppure `section` + `paragraph` (DOCX, il numero conta i paragrafi del corpo del documento, titoli e tabelle esclusi).
- Una voce `unanswerable` non ha `expected`: chiede qualcosa che nel corpus non c'e.
- Dev e holdout non condividono documenti (split per hash del percorso, 70/30). L'holdout si misura una sola volta, a taratura finita.
- **Mai dati reali** (INV-7): nomi, codici fiscali, partite IVA e IBAN vengono da `llw_eval_anon` (valori inventati con checksum validi). Non incollare mai testi di clienti.
- Si modificano il generatore e il seme, mai i file JSON a mano: `uv run --project services/core python eval/rag/generate.py` li rigenera, con `--check` si verifica che siano coerenti.

## Gold set v2 (piano 009)

- `gold_questions_v2.json` e `holdout_questions_v2.json` stanno accanto ai file v1, che non cambiano (un test ne verifica l'hash). Si rigenerano con lo stesso `generate.py`.
- Ogni voce ha `category`: `parafrasi` (domanda riformulata), `numero` (solo il numero della fattura), `filtro` (con `filters` `cliente` o `fascicolo`, che devono selezionare il documento atteso) e `quasi_pertinente` (cita persona e tipo di atto ma un numero inesistente: `unanswerable`).
- Almeno il 20% delle voci e `unanswerable`. Dev e holdout non condividono documenti attesi.
- Metriche v2: `not_found_accuracy`, `false_not_found_rate` (tetto), `hybrid_recall_at_5`, `hybrid_mrr` e, con `LLW_EVAL_GENERATE=1`, `citation_validity`, `answer_has_citation`, `citation_accuracy`.
