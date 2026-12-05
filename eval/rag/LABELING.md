# Come si scrivono le domande del gold set RAG

- Le domande sono in italiano e nascono dal generatore (`llw_eval_rag/generator.py`): ogni documento sintetico contiene due frasi "fatto" (importo, termine) che sono i brani attesi.
- Una voce `answerable` ha `expected` con `path` (relativo, presente nel manifest), `snippet` (frase esatta del testo sorgente) e `page` (PDF) oppure `section` + `paragraph` (DOCX, il numero conta i paragrafi del corpo del documento, titoli e tabelle esclusi).
- Una voce `unanswerable` non ha `expected`: chiede qualcosa che nel corpus non c'e.
- Dev e holdout non condividono documenti (split per hash del percorso, 70/30). L'holdout si misura una sola volta, a taratura finita.
- **Mai dati reali** (INV-7): nomi, codici fiscali, partite IVA e IBAN vengono da `llw_eval_anon` (valori inventati con checksum validi). Non incollare mai testi di clienti.
- Si modificano il generatore e il seme, mai i file JSON a mano: `uv run --project services/core python eval/rag/generate.py` li rigenera, con `--check` si verifica che siano coerenti.
