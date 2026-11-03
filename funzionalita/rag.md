# RAG — Funzionalità da aggiungere

## Stato attuale

`core` cerca in Qdrant i 5 estratti più vicini all'ultima domanda dell'utente e li passa al modello
con l'indicazione di file e pagina.

- I compiti automatici di Open WebUI (titoli, tag, suggerimenti), riconosciuti dal prefisso
  `### Task:`, non consultano l'archivio.
- Se la ricerca fallisce, la chat mostra un errore e il modello non risponde.
- Le fonti le aggiunge `core` in fondo alla risposta, dai dati dell'indice. Indicano i documenti
  consultati, non provano che il modello abbia usato proprio quelli.

Test: `docker compose exec core python rag_test.py`
