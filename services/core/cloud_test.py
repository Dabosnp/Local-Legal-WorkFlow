"""Check the cloud flow: docker compose exec core python cloud_test.py"""
import asyncio
import json
import time

import httpx

import main

BASE = "http://localhost:8000/v1/chat/completions"
# Invented data only: never put real client data here.
CLIENT = "Mario Rossi, codice fiscale RSSMRA85M01H501Q, telefono 333 1234567"
SECRETS = ["Mario Rossi", "RSSMRA85M01H501Q", "333 1234567"]
MESSAGES = [
    {"role": "user", "content": f"Il nostro cliente è {CLIENT}. Ricordalo."},
    {"role": "assistant", "content": "Va bene, me lo ricordo."},
    {"role": "user", "content": "Ripeti nome e codice fiscale del cliente, in una riga."},
]


async def check_anonymization():
    messages, mapping = await main.anonymize(MESSAGES)
    sent = json.dumps(messages, ensure_ascii=False)
    print("[1] testo che andrebbe al cloud:", sent)
    for secret in SECRETS:
        print("   ", "RIMASTO IN CHIARO" if secret in sent else "OK", "-", secret)
    main.ANONYMIZER_URL = "http://anonymizer-spento:5005"
    try:
        await main.anonymize(MESSAGES)
        print("[2] anonymizer irraggiungibile: ERRORE, nessuna eccezione")
    except main.AnonymizationError:
        print("[2] anonymizer irraggiungibile: OK, invio bloccato")


def confirm(body):
    """Do what the Open WebUI filter does when the user approves the preview."""
    response = httpx.post("http://localhost:8000/v1/cloud/preview", json=body, timeout=None)
    response.raise_for_status()
    return {**body, "cloud_confirmation": response.json()["confirmation"]}


def ask(messages, stream=False):
    body = confirm({"model": main.CLOUD_MODEL, "messages": messages, "stream": stream})
    if not stream:
        response = httpx.post(BASE, json=body, timeout=None)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    text = ""
    with httpx.stream("POST", BASE, json=body, timeout=None) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("data: ") and line != "data: [DONE]":
                choices = json.loads(line[6:])["choices"]
                if choices:
                    text += choices[0]["delta"].get("content") or ""
    return text


asyncio.run(check_anonymization())

body = {"model": main.CLOUD_MODEL, "messages": MESSAGES}
preview = httpx.post("http://localhost:8000/v1/cloud/preview", json=body, timeout=None).json()
leaked = [secret for secret in SECRETS if secret in preview["preview"]]
print("\n[anteprima] dati in chiaro:", leaked or "nessuno")
for name, extra in (("senza conferma", {}), ("con conferma sbagliata", {"cloud_confirmation": "x"})):
    response = httpx.post(BASE, json={**body, **extra}, timeout=None)
    print(f"[invio {name}]", "OK, bloccato" if response.status_code == 403 else f"ERRORE {response.status_code}")
changed = {**body, "messages": MESSAGES + [{"role": "user", "content": "Aggiungo: Luigi Verdi"}]}
response = httpx.post(BASE, json={**changed, "cloud_confirmation": preview["confirmation"]}, timeout=None)
print("[testo cambiato dopo l'anteprima]", "OK, bloccato" if response.status_code == 403 else f"ERRORE {response.status_code}")
task = {"model": main.CLOUD_MODEL, "messages": [{"role": "user", "content": "### Task:\nGenera un titolo"}]}
response = httpx.post(BASE, json=task, timeout=None)
print("[compito di Open WebUI col modello cloud]", "OK, gestito in locale" if response.status_code == 200 else f"ERRORE {response.status_code}")

for stream in (False, True):
    start = time.time()
    answer = ask(MESSAGES, stream)
    ok = all(secret in answer for secret in SECRETS[:2])
    print(f"\n[3] dati ripristinati, stream={stream}: {'OK' if ok else 'DA CONTROLLARE'} ({time.time() - start:.0f}s)")
    print(answer)

start = time.time()
answer = ask([{"role": "user", "content": "Qual è il canone mensile e entro quando va pagato?"}])
ok = "1.200" in answer and "Documenti consultati" in answer
print(f"\n[4] archivio via cloud: {'OK' if ok else 'DA CONTROLLARE'} ({time.time() - start:.0f}s)")
print(answer)
