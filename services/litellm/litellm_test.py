"""Send a test text to the cloud: docker compose exec -T litellm python - < services/litellm/litellm_test.py"""
import json
import os
import time
import urllib.error
import urllib.request

# No personal or client data: this text goes to the cloud as is.
BODY = {"model": "cloud", "messages": [{"role": "user", "content": "Rispondi solo con la parola: funziona"}]}

request = urllib.request.Request(
    "http://127.0.0.1:4000/v1/chat/completions",
    data=json.dumps(BODY).encode(),
    headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}",
    },
)
start = time.time()
try:
    with urllib.request.urlopen(request, timeout=60) as response:
        body = json.load(response)
except urllib.error.HTTPError as error:
    print("ERRORE", error.code, error.read().decode()[:500])
    raise SystemExit(1)
print(f"risposta in {time.time() - start:.1f}s da {body['model']}")
print(body["choices"][0]["message"]["content"])
