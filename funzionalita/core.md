# core — Funzionalità da aggiungere

## Stato attuale

Open WebUI mostra due modelli, entrambi serviti da `core`:

- **modello locale** (`LOCAL_MODEL`): risponde Ollama, con il ragionamento secondo
  `LOCAL_MODEL_THINK`;
- **`cloud-anonimizzato`**: risponde Claude tramite `litellm`.

Per entrambi `core` aggiunge gli estratti dell'archivio (vedi `rag.md`) e le fonti in fondo.

Con il modello cloud:

1. tutta la conversazione, estratti compresi, viene anonimizzata con `anonymizer` in una sola
   chiamata, così lo stesso dato ha lo stesso segnaposto in tutti i messaggi;
2. a `litellm` va solo il testo anonimizzato;
3. `core` rimette i dati originali nella risposta, anche in streaming, prima di mostrarla;
4. i percorsi dei file non vanno mai al cloud: contengono i nomi dei fascicoli, cioè spesso dei
   clienti, e l'anonymizer non sempre li riconosce;
5. se l'anonimizzazione fallisce, la chat mostra un errore e al cloud non parte nulla.

Limiti noti:

- un cognome da solo e il nome completo ricevono segnaposto diversi (`Rossi` → `[FULLNAME_3]`,
  `Luca Rossi` → `[FULLNAME_1]`): il cloud non sa che sono la stessa persona. Con il filtro
  fascicolo attivo `core` gli dice che gli estratti riguardano la pratica nominata, ma la risposta
  può comunque contenere osservazioni superflue sulla differenza di nome;
- delle parti non testuali dei messaggi (es. immagini) al cloud va solo il testo.

Test: `docker compose exec core python smoke_test.py` (locale) e
`docker compose exec core python cloud_test.py` (cloud).

## Da aggiungere

- **Anteprima prima dell'invio al cloud:** con il modello cloud, `core` mostra il testo
  anonimizzato che sta per uscire e lo invia solo dopo la conferma dell'utente. Senza conferma
  non parte nulla.
