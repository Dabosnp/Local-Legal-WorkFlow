# 010 — Modello NER dell'anonymizer: identità, revisione, runtime e distribuzione dei pesi

Stato: Accettata (con rischio di licenza accettato dall'owner)
Data: 2026-11-10

## Contesto

Il TRD §2.2 prevede un "modello PII `rizzo-pii`" con revisione fissata e pesi nell'immagine verificati con hash, su PyTorch solo CPU. Servono persone, società e indirizzi in italiano (PRD F-10) con recall persone >= 97% (NF-04) e anteprima < 5 s per 2.000 parole su CPU (NF-05). L'anonymizer non ha egress a runtime (INV-2).

Fatti verificati il 2026-11-10 (API pubblica di huggingface.co, senza autenticazione e senza inviare dati del progetto):

| Voce | Esito |
|---|---|
| Repository | `rizzoaiacademy/rizzo-pii-0.3B` (https://huggingface.co/rizzoaiacademy/rizzo-pii-0.3B), autore indicato nel README: Simone Rizzo, Rizzo AI Academy |
| Revisione | `d4f989333bcda1fcb188785a12937b0f52b52580` (commit "main = v1.5.0", ultima modifica 2026-08-09; 7 commit) |
| Licenza | `mit` nei metadati (`license:mit`) e nel footer del README ("MIT © 2026 Simone Rizzo — Rizzo AI Academy"). **Nessun file `LICENSE` nel repository.** |
| Base | `jhu-clsp/mmBERT-base` (MIT), architettura ModernBERT (`ModernBertForTokenClassification`), circa 0,3 miliardi di parametri, 22 livelli, `hidden_size` 768, `vocab_size` 256000 |
| Contesto | `max_position_embeddings` 8192 |
| Codice remoto | nessuno: nessun `auto_map` in `config.json` e `tokenizer_config.json`, nessun `.py` nel repository |
| Etichette (45, schema BIO su 22 tipi) | FULLNAME, GENDER, AGE, EMAIL, TELEPHONENUM, STREET, BUILDINGNUM, CITY, ZIPCODE, PROVINCE, IBAN, CREDITCARDNUMBER, AMOUNT, CF, PIVA, CATASTO, DOCID, ID_DOC, ORG, DATE, TIME, TARGA (+ `O`) |
| Metriche dichiarate dall'autore | italiano, 7.000 frasi: P 0,988, R 0,990; `metrics.json` (validazione, 36.297 righe): P 0,9996, R 0,9997 |
| Dati di addestramento | circa 745.000 righe dichiarate nel README (`metrics.json` riporta 1.094.912 righe di training), da 4 fonti: `rizzoaiacademy/rizzo-pii-it-dataset`, Ai4Privacy (8 lingue) e altre. Il README non dice quale versione di Ai4Privacy sia stata usata |

File alla revisione (dimensioni e SHA-256; per i file LFS il valore e' `lfs.oid` dell'API, per gli altri e' calcolato sul file scaricato dalla stessa revisione):

| File | Byte | SHA-256 |
|---|---|---|
| `model.safetensors` (F32) | 1.230.273.700 | `b1e046e3aec52c3cd74eaf166b034644a4dac0c91128bf06803e1478657fcd9f` |
| `tokenizer.json` | 34.363.286 | `a0ab5772a8c5450f45a66c95985d6df2205bf09449ba7ff7bb46de034eaa118a` |
| `config.json` | 3.137 | `6b9d5bdd4a194d40fb40c53fdc302e225514cd7940d97f657c4082454ee7e91b` |
| `tokenizer_config.json` | 46.469 | `3b66ca84514d9aacf4b90c65a61e561127c6c21d81bbf4e8ba9d46a4c15ac82d` |
| `special_tokens_map.json` | 1.051 | `6e3204c5a4004719c185007a745d1940471a6fb02521cfa0a00306dbb6bc5903` |

Non vanno scaricati: `training_args.bin` (pickle di Python, 5.905 byte, SHA-256 `2aa63a392512bde45025d664e6cf575b1047cfbd4e3b046ec654c88662c3d69c`), `README.md`, `metrics.json`, `EVAL_v1.5.0_vs_main.md`, `assets/`. I cinque file elencati sopra bastano a `AutoTokenizer` e `AutoModelForTokenClassification` con `local_files_only=True`.

Spike su CPU (host di sviluppo: Windows 11, 16 thread logici; torch 2.15.0+cpu, transformers 5.22.2; pesi dalla revisione sopra con hash verificati; finestre di 1.024 token con sovrapposizione 128; solo corpus dev di `eval/anonymization`, mai il set tenuto da parte; nessun tuning, nessuna regola, nessuna soglia: sono i risultati grezzi del modello):

| Misura | Esito |
|---|---|
| Caricamento (cold cache / warm) | 30,6 s / 2,7 s |
| `bench-2000` (2.022 parole, 14.276 caratteri, 4.676 token), 4 thread | mediana 5,0 s (tre esecuzioni), RAM di picco (working set) circa 2,0 GB |
| stesso, 8 thread / 16 thread | 4,0 s / 3,4 s |
| Documenti dev (123, medi) | mediana 0,38 s, p95 0,68 s |
| PERSONA, recall (copertura >= 99,9% dei caratteri alfanumerici), 435 occorrenze | 0,931 (variante `plain` 0,90, `inverted` 0,89, `title` 1,00, `uppercase` 0,98); precision 0,998 |
| SOCIETA, recall, 205 occorrenze | 1,000; precision 0,72 (10 falsi positivi su citazioni di giurisprudenza; gli altri sono presumibilmente enti non etichettati nel dev) |
| INDIRIZZO, recall, 173 occorrenze (con CAP e citta' uniti nello span) | 1,000; precision 0,57 (le citta' da sole non sono etichettate nel dev: i decoy `place` arrivano al passo 4 del piano) |

Tutte le mancate rilevazioni di PERSONA (30 documenti su 30 della classe `email`, praticamente nessuna fuori da essa) riguardano i documenti di tipo email: da analizzare al passo 14 con le regole di supporto (D17). Le misure sono sul corpus dev sintetico: sovrastimano quelle reali.

Note sul confronto con il budget D12 (p95 <= 4 s per `bench-2000` nel container con 4 thread): sull'host a 4 thread la mediana e' 5,0 s, quindi il budget **non e' rispettato** senza intervento (piu' thread, finestre diverse o D2: ONNX/int8). Il piano gia' prevede questa sequenza al passo 15.

Dipendenze installate dal solo indice CPU (`uv lock` su un progetto di prova, 41 pacchetti): vedi `docs/licenses.md`. Le versioni fissate saranno quelle del lockfile del passo 6: torch 2.15.0 (+cpu), transformers 5.22.2, tokenizers 0.23.3, safetensors 0.8.0, huggingface-hub 2.4.0.

## Decisione

1. Modello: `rizzoaiacademy/rizzo-pii-0.3B` alla revisione `d4f989333bcda1fcb188785a12937b0f52b52580`, licenza MIT come dichiarata nei metadati e nel README. Mappa delle etichette: FULLNAME -> PERSONA; ORG -> SOCIETA; STREET, BUILDINGNUM, ZIPCODE, CITY e PROVINCE, solo se contigui a uno STREET, -> INDIRIZZO; una CITY da sola non e' mascherata (D7); le altre etichette non sono usate dal modello (i tipi strutturali restano alle regole, D6).
2. Runtime: PyTorch 2.15.0 solo CPU dall'indice `download.pytorch.org/whl/cpu` e transformers 5.22.2; `trust_remote_code=False`, solo safetensors, `local_files_only=True`.
3. Distribuzione: `services/anonymizer/model.lock.json` con revisione e SHA-256 per file (i cinque file sopra), download solo nello stage di build (`fetch_model.py`), sull'host per `eval-anon` (cache `.cache/llw-models/`, ignorata da git) e in CI; a runtime `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1`. `training_args.bin` (pickle) non viene mai scaricato.
4. Pipeline: regole (comprese quelle di supporto per titoli, forme giuridiche e indirizzi, D17) + modello, unione con priorita' agli span delle regole (D6), propagazione, normalizzazione delle varianti; `/analyze` risponde 200 solo con entrambe le parti riuscite.
5. Readiness: `/health` risponde 200 solo con il modello caricato (D10).

### Rischio di licenza accettato dall'owner (2026-11-10)

L'owner ha scelto questo modello **accettando un rischio di licenza** noto:

- il repository non contiene un file `LICENSE`: la licenza MIT risulta solo dal campo di metadati e dal footer del README, quindi non c'e' un testo di licenza vincolante allegato ai pesi;
- i dati di addestramento comprendono Ai4Privacy, e il README non indica la versione usata. Le versioni grandi di Ai4Privacy (300k, 400k) sono **solo per uso non commerciale**; le versioni 43k, 65k e 200k sono gratuite per realta' di 2-3 persone. Se fosse stata usata una versione non commerciale, la licenza MIT dichiarata potrebbe non coprire un uso commerciale dei pesi;
- il modello e' di un autore individuale senza storia pubblica lunga (7 commit).

Il rischio e' accettato per l'MVP. **Consiglio: chiedere all'autore (Simone Rizzo, Rizzo AI Academy) una conferma scritta** (1) della licenza MIT dei pesi con un file `LICENSE` nel repository, (2) della versione esatta di Ai4Privacy usata e della sua compatibilita' con l'uso commerciale in uno studio legale, (3) del mantenimento della revisione fissata. Finche' la conferma non arriva, la revisione resta fissata nel lock e il modello e' sostituibile cambiando `model.lock.json` e la mappa delle etichette (le alternative B e C del piano 006 restano disponibili).

Per la ragione sopra l'uso e' coerente con NF-10 solo **dopo** la conferma scritta o una decisione dell'owner di proseguire comunque: la questione resta aperta nel file `docs/licenses.md`.

## Alternative considerate

- Altri modelli NER italiani (`DeepMount00/Italian_NER_XXL`, `osiria/*`): non verificati in dettaglio, perche' l'owner ha scelto il candidato A; restano la via di ripiego se la conferma scritta non arrivasse.
- GLiNER (`urchade/gliner_multi_pii-v1`): dipendenza in piu' (`gliner`) e ADR dedicata; non necessaria.
- ONNX Runtime o quantizzazione int8: immagine piu' piccola e inferenza piu' veloce, ma si discosta dal TRD; da riconsiderare al passo 15 se NF-05 non e' rispettato (lo spike a 4 thread da' 5,0 s sull'host).
- Pesi scaricati a runtime o con `models-pull`: scartato, l'anonymizer non deve avere egress (INV-2) e i pesi devono essere verificati in build.
- Modelli con licenza non commerciale o share-alike: esclusi (NF-10).

## Conseguenze

- Immagine dell'anonymizer attesa di circa 2,5-3,5 GB (pesi 1,23 GB F32 piu' torch CPU); `mem_limit` previsto 3 GB (RAM di picco misurata sull'host circa 2,0 GB); avvio fino a healthy da misurare al passo 13.
- Nuove dipendenze e licenze in `docs/licenses.md`; eccezioni: `tqdm` (MPL-2.0 AND MIT) e `typing-extensions` (PSF-2.0) approvate dall'owner come librerie non modificate; `regex` (Apache-2.0 AND CNRI-Python) **da approvare**.
- Aggiornare il modello significa cambiare `model.lock.json`, rifare la build e rieseguire `eval-anon` (dev e holdout) senza cali di recall.
- TRD §2.2 aggiornato con il nome esatto del modello, `/health` come readiness e i codici d'errore di `/analyze` (passo 17 del piano 006).
- Il budget di latenza D12 non e' garantito con 4 thread: da riesaminare al passo 15.

## Invarianti/requisiti toccati

INV-1 (200 solo con pipeline completa), INV-2 (nessun download a runtime), INV-4, INV-5, INV-6 (pesi fissati per revisione e hash); F-10, F-14, F-17, NF-04, NF-05, NF-07, NF-10; TRD §2.2.
