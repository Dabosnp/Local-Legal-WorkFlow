# litellm — Funzionalità da aggiungere

## Stato attuale

Proxy [LiteLLM](https://github.com/BerriAI/litellm) v1.104.8 con un solo modello, `cloud`, che
corrisponde a Claude Sonnet 5.5 (Anthropic). Nessuna porta esposta: si raggiunge solo dalla rete
interna di Docker, su `http://litellm:4000`, con la chiave `LITELLM_MASTER_KEY`.

- Le chiavi stanno nel file `.env`, escluso da git. Il modello `.env.example` elenca quelle da
  inserire.
- Telemetria spenta; il listino prezzi dei modelli non viene scaricato all'avvio.
- litellm non anonimizza: chi lo chiama deve inviare solo testo già anonimizzato.

Test: `docker compose exec -T litellm python - < services/litellm/litellm_test.py`
