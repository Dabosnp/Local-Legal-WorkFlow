# anonymizer — Funzionalità da aggiungere

## Stato attuale

Container ufficiale di [Rizzo PII](https://github.com/Rizzo-AI-Academy/rizzo-pii) v2.0.0
(modello v1.5.0), costruito dal suo repository. Il modello è dentro l'immagine e a runtime non
serve internet. Nessuna porta esposta: si raggiunge solo dalla rete interna di Docker,
su `http://anonymizer:5005`.

- `POST /analyze` con `{"text": "..."}` restituisce `anonymized_text` con segnaposto numerati
  (`[FULLNAME_1]`, `[CF_1]`, `[IBAN_1]`...) e `mapping`, il dizionario per ricostruire gli originali.
- La risposta contiene anche il testo originale (`source_text`, `segments`, `mapping`): verso il
  cloud può uscire solo `anonymized_text`.

Test: `docker compose exec -T anonymizer python - < services/anonymizer/anonymizer_test.py`
