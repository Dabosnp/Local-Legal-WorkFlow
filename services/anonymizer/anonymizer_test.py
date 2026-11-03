"""Anonymize a fake text: docker compose exec -T anonymizer python - < services/anonymizer/anonymizer_test.py"""
import json
import time
import urllib.request

# Invented data only: never put real client data here.
TEXT = (
    "Il sottoscritto Mario Rossi, codice fiscale RSSMRA85M01H501Q, residente in Via Roma 10, "
    "Milano, conferisce mandato all'avv. Giulia Bianchi. Pagamento sull'IBAN "
    "IT60X0542811101000000123456. Telefono 333 1234567, email mario.rossi@example.com."
)
SECRETS = ["Mario Rossi", "RSSMRA85M01H501Q", "Giulia Bianchi", "IT60X0542811101000000123456",
           "333 1234567", "mario.rossi@example.com"]

request = urllib.request.Request(
    "http://127.0.0.1:5005/analyze",
    data=json.dumps({"text": TEXT}).encode(),
    headers={"Content-Type": "application/json"},
)
start = time.time()
with urllib.request.urlopen(request, timeout=120) as response:
    body = json.load(response)
print(f"risposta in {time.time() - start:.1f}s\n")
print(body["anonymized_text"], "\n")
# Only anonymized_text may ever leave the machine: the response also carries the originals.
for secret in SECRETS:
    print("RIMASTO IN CHIARO" if secret in body["anonymized_text"] else "OK", "-", secret)
