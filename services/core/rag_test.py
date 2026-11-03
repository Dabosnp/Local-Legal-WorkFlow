"""Ask questions about archivio-prova: docker compose exec core python rag_test.py"""
import json
import os
import time

import httpx

QUESTIONS = [
    ("Qual è il canone mensile e entro quando va pagato?", "1.200"),
    ("Con quale preavviso può recedere la conduttrice?", "sei mesi"),
    ("Qual è il compenso annuo dell'amministratore?", "30.000"),
    ("Entro quanto tempo va consegnata la merce?", "quindici"),
    ("Chi paga le spese condominiali?", None),
]

print("LOCAL_MODEL_THINK =", os.environ["LOCAL_MODEL_THINK"])
for question, expected in QUESTIONS:
    start = time.time()
    response = httpx.post(
        "http://localhost:8000/v1/chat/completions",
        json={"model": "ignored", "messages": [{"role": "user", "content": question}]},
        timeout=None,
    )
    response.raise_for_status()
    answer = response.json()["choices"][0]["message"]["content"]
    check = "non presente: controlla a mano" if expected is None else ("OK" if expected in answer else "DA CONTROLLARE")
    print(f"\n[{check}] ({time.time() - start:.0f}s) {question}\n{answer}")

text = ""
finished = False
with httpx.stream(
    "POST",
    "http://localhost:8000/v1/chat/completions",
    json={"model": "ignored", "stream": True, "messages": [{"role": "user", "content": QUESTIONS[0][0]}]},
    timeout=None,
) as stream:
    stream.raise_for_status()
    for line in stream.iter_lines():
        if line == "data: [DONE]":
            finished = True
        elif line.startswith("data: "):
            text += json.loads(line[6:])["choices"][0]["delta"].get("content") or ""
print("\n[stream] fonti:", "Documenti consultati" in text, "| chiuso:", finished)
print(text)
