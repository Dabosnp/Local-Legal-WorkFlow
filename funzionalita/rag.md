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

## Da aggiungere

- **Ricerca nel fascicolo:** se nella chat compare il nome di un fascicolo, la ricerca si limita
  ai documenti di quella cartella per tutta la chat. Esempio: con `Rossi/perizia.pdf` e
  `Bianchi/perizia.pdf`, una domanda sulla perizia di Rossi non deve restituire quella di Bianchi.
- **Ritorno all'archivio intero:** il filtro si può disattivare da Open WebUI.
