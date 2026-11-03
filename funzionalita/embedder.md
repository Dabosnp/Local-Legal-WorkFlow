# embedder — Funzionalità da aggiungere

## Stato attuale

Ogni 30 secondi controlla la cartella dell'archivio e aggiorna l'indice in Qdrant: file nuovi,
modificati e cancellati. `POST http://embedder:8001/sync`, solo dalla rete interna di Docker,
avvia subito lo stesso controllo e risponde a lavoro finito con l'elenco dei file indicizzati,
rimossi, senza testo e non riusciti. Il controllo automatico e quello su richiesta non lavorano
mai insieme.

- Formati: `.txt`, `.pdf` con testo, `.docx`, email `.eml` (oggetto, mittente, destinatari,
  data e testo, anche HTML; gli allegati no). Le scansioni senza testo vengono saltate e segnalate
  nel log: l'OCR non è ancora previsto.
- Fascicolo: ogni estratto registra la sottocartella di primo livello (`archivio/Rossi/perizia.pdf`
  → `Rossi`); i file nella radice non hanno fascicolo.
- Modello: `EMBEDDING_MODEL` in `compose.yml`.
- Cartella: in `compose.yml`, servizio `embedder`, la parte prima dei due punti del volume
  `/archive`.

Prima installazione: `docker compose exec ollama sh -c 'ollama pull $EMBEDDING_MODEL'`

Test: `docker compose exec embedder python search.py Quanto si paga di affitto al mese`

