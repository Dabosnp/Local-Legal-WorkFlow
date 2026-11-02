# core — Funzionalità da aggiungere

## Stato attuale

Passaggio tra Open WebUI e Ollama, senza altra logica:

- espone solo il modello indicato da `LOCAL_MODEL`;
- invia a Ollama il ragionamento secondo `LOCAL_MODEL_THINK`.

Test: `docker compose exec core python smoke_test.py`
