"""Check the index: docker compose exec embedder python search.py "domanda"."""
import sys

from main import COLLECTION, client, embed

info = client.get(COLLECTION)
if info.status_code == 404:
    sys.exit("Nessun documento indicizzato")
info.raise_for_status()
print("chunk indicizzati:", info.json()["result"]["points_count"])

if len(sys.argv) > 1:
    response = client.post(
        f"{COLLECTION}/points/query",
        json={"query": embed([" ".join(sys.argv[1:])])[0], "limit": 3, "with_payload": True},
    )
    response.raise_for_status()
    for point in response.json()["result"]["points"]:
        payload = point["payload"]
        print(
            f"{point['score']:.3f} {payload['path']} fascicolo={payload.get('folder')} "
            f"pagina={payload['page']}: {payload['text'][:80]!r}"
        )
