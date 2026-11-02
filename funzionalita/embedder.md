# embedder — Funzionalità da aggiungere

## Stato attuale

Ogni 30 secondi controlla la cartella dell'archivio e aggiorna l'indice in Qdrant: file nuovi,
modificati e cancellati.

- Formati: `.txt`, `.pdf` con testo, `.docx`. Le scansioni senza testo vengono saltate e segnalate
  nel log: l'OCR non è ancora previsto.
- Modello: `EMBEDDING_MODEL` in `compose.yml`.
- Cartella: in `compose.yml`, servizio `embedder`, la parte prima dei due punti del volume
  `/archive`.

Prima installazione: `docker compose exec ollama sh -c 'ollama pull $EMBEDDING_MODEL'`

Test: `docker compose exec embedder python search.py Quanto si paga di affitto al mese`
