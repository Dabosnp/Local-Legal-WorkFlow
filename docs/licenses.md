# Inventario delle licenze

Verificato il 2026-11-09. Fonti: PyPI JSON (`https://pypi.org/pypi/<pacchetto>/json`, campi `license_expression`, `license`, classifier), `LICENSE` su GitHub al tag, API licenze di GitHub, model card su Hugging Face. Ciò che non è stato verificato è marcato "da verificare" con l'URL da consultare. Regola: Apache 2.0, MIT, BSD o eccezione approvata dall'owner (TRD §8, WORKFLOW §7).

| Componente | Tipo | Versione | Licenza | Fonte | Stato | Note |
|---|---|---|---|---|---|---|
| Open WebUI | immagine | v0.13.3, `sha256:46b59158e6558eeb980bc828e0f1b30238ad24d82ed84d5e5eda1dab2a082f14` | BSD a 3 clausole con clausola 4 sul branding | https://github.com/open-webui/open-webui/blob/v0.13.3/LICENSE | verificata (testo letto); la clausola 4 va valutata dall'owner | Vieta di alterare il branding "Open WebUI" salvo: fino a 50 utenti finali in 30 giorni, permesso scritto o licenza enterprise (NF-10). Lo studio sta sotto soglia: da riconfermare se gli utenti crescono. Non è una licenza BSD pura: segnalato come escalation (WORKFLOW §7) |
| Ollama | immagine | 0.40.15, `sha256:0e59999e0e8f9fd4e704bd788a89b7e4cad399367fb1365f8c102ac662288761` (indice) | MIT | https://github.com/ollama/ollama (API licenze GitHub) | verificata | Fissata nel piano 003; gira come uid 10001 con `HOME=/tmp` |
| LiteLLM | immagine | v1.108.3, `sha256:f14d0a035d84d1a8bc98538faf5999e456641fd4cfa191822fd4be1934c1f4f6` | MIT fuori da `enterprise/`; `enterprise/` ha una licenza propria | https://github.com/BerriAI/litellm/blob/v1.108.3/LICENSE | verificata (intestazione del file letta) | Non usare funzioni sotto `enterprise/` (licenza commerciale, `enterprise/LICENSE.md` presente nell'immagine): da non attivare |
| rizzo-pii | modello | da fissare (revisione) | MIT per `rizzoaiacademy/rizzo-pii-0.3B` (campo `license` della model card) | https://huggingface.co/rizzoaiacademy/rizzo-pii-0.3B | da verificare | Non è certo che sia il modello previsto dal progetto (esistono altre varianti ONNX di terzi): confermare l'identità e la revisione, poi rileggere la model card |
| bge-m3 | modello | `bge-m3` (Ollama, circa 1,2 GB; layer modello `sha256:daec91ffb5dd`) | MIT | https://huggingface.co/BAAI/bge-m3; layer `license` su registry.ollama.ai (testo letto) | verificata (metadati HF e testo di licenza Ollama) | Servito da Ollama |
| bge-reranker-v2-m3 | modello | da fissare | Apache-2.0 | https://huggingface.co/BAAI/bge-reranker-v2-m3 | verificata (metadati HF) | |
| Docling | pacchetto | 2.149.0 (ultima su PyPI) | MIT | https://pypi.org/pypi/docling/json | verificata | Versione da fissare nel piano dell'ingestione |
| Modelli di Docling | modello | da fissare | `docling-layout-heron`: Apache-2.0; `docling-models`: CDLA-Permissive-2.0 e Apache-2.0 | https://huggingface.co/docling-project | da verificare | CDLA-Permissive-2.0 non è in elenco Apache/MIT/BSD: confermare con l'owner; elenco completo dei modelli usati da definire |
| OCRmyPDF | pacchetto | 17.14.0 (ultima su PyPI) | MPL-2.0 | https://pypi.org/pypi/ocrmypdf/json | eccezione approvata dall'owner | Usato come strumento a riga di comando/libreria non modificata |
| Ghostscript | pacchetto di sistema | da fissare | AGPL-3.0 (`LICENSE` di ArtifexSoftware/ghostpdl: "under the AGPL") | https://github.com/ArtifexSoftware/ghostpdl/blob/master/LICENSE | eccezione approvata dall'owner | Obblighi in caso di distribuzione delle immagini agli studi: fornire il sorgente corrispondente e le modifiche; da risolvere prima di distribuire. Non risolto qui |
| Tesseract | pacchetto di sistema | da fissare | Apache-2.0 | https://github.com/tesseract-ocr/tesseract (API licenze GitHub) | verificata | |
| tessdata `ita` | dati | da fissare | Apache-2.0 (repo `tessdata_fast`) | https://github.com/tesseract-ocr/tessdata_fast | verificata (licenza del repository) | Licenza del singolo file `ita` non letta |
| LanceDB | pacchetto | 0.41.0 | Apache-2.0 (classifier PyPI "Apache Software License"; repo Apache-2.0) | https://pypi.org/pypi/lancedb/json | verificata | |
| pylance | pacchetto | 14.0.2 | Apache-2.0 (classifier PyPI) | https://pypi.org/pypi/pylance/json | verificata | |
| pyarrow | pacchetto | 26.0.1 | Apache-2.0 | https://pypi.org/pypi/pyarrow/json | verificata | |
| SQLite | libreria | quella di Python 3.12 | pubblico dominio | https://www.sqlite.org/copyright.html | da verificare | Non letto in questa sessione |
| cryptography | pacchetto | 50.0.2 (fissata in `services/core`) | Apache-2.0 OR BSD-3-Clause | https://pypi.org/pypi/cryptography/json, `importlib.metadata` | verificata | ADR 003 |
| SQLCipher | libreria | scartata | BSD-3-Clause per SQLCipher Community (API licenze GitHub di sqlcipher/sqlcipher) | https://github.com/sqlcipher/sqlcipher | verificata | Scartata (ADR 003), documentata |
| sqlcipher3 (`sqlcipher3-binary`) | pacchetto | 0.6.0 | MIT (campo `license` PyPI) | https://pypi.org/pypi/sqlcipher3-binary/json | verificata | Scartato (ADR 003); OpenSSL incorporato: da verificare |
| FastAPI | pacchetto | 0.162.2 (fissata in `services/core` e `services/anonymizer`) | MIT | https://pypi.org/pypi/fastapi/json | verificata | |
| Uvicorn | pacchetto | 0.54.0 (fissata nei due servizi; senza extra) | BSD-3-Clause | https://pypi.org/pypi/uvicorn/json | verificata | |
| pydantic | pacchetto | 2.14.3 (fissata in `services/anonymizer`; in `core` transitiva) | MIT | https://pypi.org/pypi/pydantic/json | verificata | |
| pydantic-settings | pacchetto | 2.16.2 (fissata in `services/core`) | MIT | https://pypi.org/pypi/pydantic-settings/json | verificata | |
| httpx | pacchetto | 0.28.1 (fissata in `services/core`) | BSD-3-Clause | https://pypi.org/pypi/httpx/json | verificata | |
| PyTorch (CPU) | pacchetto | 2.15.0 (ultima su PyPI) | Apache-2.0 AND BSD-2-Clause AND BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib | https://pypi.org/pypi/torch/json | verificata | Licenze miste, tutte permissive |
| transformers | pacchetto | 5.22.2 (ultima su PyPI) | Apache-2.0 | https://pypi.org/pypi/transformers/json | verificata | |
| PyYAML | pacchetto (solo dev/test) | 6.0.3 | MIT | https://pypi.org/pypi/pyyaml/json | verificata | Usato dai test di sicurezza, non nelle immagini |
| types-PyYAML | pacchetto (solo dev/test) | 6.0.12.20261103 | Apache-2.0 | https://pypi.org/pypi/types-PyYAML/json | verificata | Stub di tipo per mypy |
| Immagine base Python | immagine | `python:3.12.16-slim-bookworm`, `sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df` (indice) | PSF License (Python) e licenze Debian dei pacchetti di base | https://hub.docker.com/_/python | licenza di Python da verificare | Base delle immagini `llw-core` e `llw-anonymizer` |
| Immagine uv | immagine | `ghcr.io/astral-sh/uv:0.12.19`, `sha256:04d046b13e60d6bcec73cbc5e1cad25d680dea90c8573340950a0ac2d1aef424` (indice) | MIT OR Apache-2.0 | https://pypi.org/pypi/uv/json | verificata (come uv) | Solo stage di build (`COPY --from`), non nell'immagine finale |
| Python | runtime | 3.12 | PSF License | https://docs.python.org/3/license.html | da verificare | Non letto in questa sessione |
| uv | strumento | 0.13.7 (ultima su PyPI) | MIT OR Apache-2.0 | https://pypi.org/pypi/uv/json | verificata | |
| ruff | strumento | 0.17.4 | MIT | https://pypi.org/pypi/ruff/json | verificata | |
| mypy | strumento | 2.4.1 | MIT | https://pypi.org/pypi/mypy/json | verificata | |
| pytest | strumento | 9.2.0 | MIT | https://pypi.org/pypi/pytest/json | verificata | |
| busybox | immagine | 1.37, `sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec` | GPL-2.0 | https://busybox.net/license.html | accettato dall'owner come strumento di test | Solo come strumento di test (spike, `test_egress.ps1`, `Initialize-Volumes`), non incluso nelle immagini del prodotto; accettato dall'owner |
| Modello locale (`LOCAL_MODEL`) | modello | `qwen3:1.7b` (Ollama, circa 1,4 GB; layer modello `sha256:3d0b790534fe`) | Apache-2.0 (layer `license` del manifest su registry.ollama.ai, testo letto) | https://registry.ollama.ai/v2/library/qwen3/manifests/1.7b | verificata (testo di licenza) | Default provvisorio del piano 003 (il piu piccolo con licenza permissiva); la scelta definitiva del modello resta da fare |
| API Anthropic | servizio | `claude-sonnet-5-5` | Termini di servizio, non una licenza | https://www.anthropic.com/legal | da verificare | DPA e zero data retention: domanda aperta |

## Escalation (WORKFLOW §7)

- Open WebUI: licenza con clausola di branding; compatibile con l'uso previsto (meno di 50 utenti) ma non BSD pura.
- Modelli di Docling con CDLA-Permissive-2.0: fuori dall'elenco Apache/MIT/BSD e dalle eccezioni approvate.
- Ghostscript (AGPL-3.0) e OCRmyPDF (MPL-2.0) sono eccezioni già approvate dall'owner.
- Presa d'atto dell'owner richiesta per componenti fuori da Apache/MIT/BSD puri:
  - busybox (GPL-2.0): solo come strumento di test (spike, `test_egress.ps1`, inizializzazione dei volumi), non distribuito; accettato dall'owner;
  - PyTorch: pacchetto con licenze miste che includono BSL-1.0, ISC e Zlib, tutte permissive;
  - Python (PSF License) e SQLite (pubblico dominio): licenze standard, non lette in questa sessione.
