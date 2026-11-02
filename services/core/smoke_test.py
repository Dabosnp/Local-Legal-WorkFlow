"""Check core end to end: docker compose exec core python smoke_test.py"""
import json
import os
import time

import httpx

BASE = "http://localhost:8000"
QUESTION = "Rispondi in italiano in una frase: qual è la capitale d'Italia?"
BODY = {"model": "ignored", "messages": [{"role": "user", "content": QUESTION}]}

print("LOCAL_MODEL_THINK =", os.environ["LOCAL_MODEL_THINK"])

models = httpx.get(f"{BASE}/v1/models").json()["data"]
print("models:", [m["id"] for m in models])

start = time.time()
response = httpx.post(f"{BASE}/v1/chat/completions", json=BODY, timeout=None)
response.raise_for_status()
message = response.json()["choices"][0]["message"]
print(f"non-stream ({time.time() - start:.0f}s)")
print("  fields:", sorted(message))
print("  thinking in content:", "</think>" in message["content"])
print("  answer:", message["content"][-200:])

start = time.time()
chunks = 0
fields = set()
text = ""
with httpx.stream(
    "POST", f"{BASE}/v1/chat/completions", json={**BODY, "stream": True}, timeout=None
) as stream:
    stream.raise_for_status()
    for line in stream.iter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            delta = json.loads(line[6:])["choices"][0]["delta"]
            fields.update(delta)
            text += delta.get("content") or ""
            chunks += 1
print(f"stream ({time.time() - start:.0f}s, {chunks} chunks)")
print("  fields:", sorted(fields))
print("  thinking in content:", "</think>" in text)
print("  answer:", text[-200:])
