"""Check the case folder filter: docker compose exec core python folder_test.py"""
import asyncio
import time

import httpx

import main

CASES = [
    (
        "fascicolo citato nella domanda",
        [{"role": "user", "content": "Quanto costano i lavori della perizia di Rossi?"}],
        "Rossi/",
        "Bianchi/",
    ),
    (
        "fascicolo citato prima nella chat",
        [
            {"role": "user", "content": "Lavoriamo sulla pratica Bianchi."},
            {"role": "assistant", "content": "Va bene."},
            {"role": "user", "content": "Quanto costano i lavori indicati nella perizia?"},
        ],
        "Bianchi/",
        "Rossi/",
    ),
    (
        "nessun fascicolo: tutto l'archivio",
        [{"role": "user", "content": "Quanto costano i lavori indicati nella perizia?"}],
        None,
        None,
    ),
    (
        # What Open WebUI sends while the "Tutto l'archivio" switch is on.
        "fascicolo citato ma interruttore Tutto l'archivio acceso",
        [{"role": "user", "content": "Quanto costano i lavori della perizia di Rossi?"}],
        None,
        "all",
    ),
]

chunks = asyncio.run(main.retrieve("perizia", "Rossi"))
sent = "".join(main.format_chunk(chunk, with_path=False) for chunk in chunks)
print("[percorsi verso il cloud]", "RIMASTI IN CHIARO" if "Rossi/" in sent else "OK, assenti")

for model in (main.LOCAL_MODEL, main.CLOUD_MODEL):
    print(f"\n===== {model}")
    for name, messages, expected, excluded in CASES:
        start = time.time()
        response = httpx.post(
            "http://localhost:8000/v1/chat/completions",
            json={"model": model, "messages": messages, **({"archive_scope": "all"} if excluded == "all" else {})},
            timeout=None,
        )
        response.raise_for_status()
        answer = response.json()["choices"][0]["message"]["content"]
        sources = answer.split("**Documenti consultati**")[-1]
        if expected:
            ok = expected in sources and excluded not in sources and "Ricerca limitata" in answer
        else:
            ok = "Rossi/" in sources and "Bianchi/" in sources and "Ricerca limitata" not in answer
            if excluded == "all":
                ok = ok and "tutto l'archivio" in answer
        print(f"\n[{'OK' if ok else 'DA CONTROLLARE'}] ({time.time() - start:.0f}s) {name}\n{answer}")
