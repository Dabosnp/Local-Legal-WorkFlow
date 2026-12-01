# 006 — Anonymizer: modello NER per persone, società e indirizzi, unione con le regole, `/analyze` operativo (fase 4b)

Stato: CHIUSO
Requisiti: F-10 (persone, società, indirizzi), F-14 (coerenza nella conversazione tramite `known_entities`), F-17, NF-02, NF-03, NF-04, NF-05, NF-07 (PRD) · Sezioni TRD: 2.2, 3.3, 3.4, 5, 7, 8
Criticità: critica (anonymizer; INV-1 per il passaggio di `/analyze` a 200, INV-2 per i pesi scaricati in build e il runtime senza egress, INV-4, INV-5, INV-6, INV-7; nuove dipendenze pesanti)
Branch: `feat/006-anonymizer-modello`, da `main` (merge del piano 005, `53dc1d8`)
ADR di riferimento: 002 (nessuna chiamata a litellm), 004 (reti invariate); **ADR 010 da scrivere** (bozza in fondo al piano)

> **Il piano si ferma dopo il Passo 1.** La scelta del modello (identità del repository, licenza, revisione, runtime) è una decisione architetturale: va presa dall'owner accettando l'ADR 010, insieme alle domande aperte D1–D17. I passi 2–17 sono scritti nell'ipotesi, da confermare al Passo 1, di un modello di *token classification* caricabile con `transformers` senza codice remoto. Se il Passo 1 porta a un modello diverso (per esempio GLiNER o un runtime ONNX), il planner riscrive i passi 5–7 prima dell'approvazione.

> **Prerequisito.** In `main` ci sono, dai piani 003–005:
> - `services/anonymizer/llw_anonymizer/`: `main.py` (`create_app()`, `/health`, `/analyze` sempre 501 `{"error":"not_implemented","stub":true}`), `models.py` (`AnalyzeRequest` con `known_entities`, `AnalyzeResponse`, `DetectedEntity.source: Literal["rule","model"]`, `MappingEntry`, `ErrorResponse(error, stub)`), `entities.py` (`EntityType` con `PERSONA`, `SOCIETA`, `INDIRIZZO` già presenti; `Span` senza `source`), `rules/` (`detect`, `RulesError`, `overlap.resolve` con unione su sovrapposizione parziale), `pseudonymize.py` (`normalize`, `pseudonymize`, `PseudonymizationError`);
> - `eval/anonymization/`: gold set generato (123 documenti) con PERSONA (varianti `plain`, `title`, `inverted`, `uppercase`), SOCIETA e INDIRIZZO etichettati e **non** soggetti a gate; `cli.py` con `RULE_TYPES`; `run_eval.py` con `predict` e `stability` sui soli tipi delle regole; `thresholds.json` con 8 tipi in gate; `baseline.json` (`schema_version` 1, `plan` "005");
> - `tests/security/test_fail_closed.py` (parte anonymizer: 501 sempre, nessun interruttore, `main.py` non importa regole né pseudonimizzatore, route `{"/health","/analyze"}`), `test_mapping_leak.py`, `test_logs_no_pii.py` (con i casi `analyze_rejected` e il test runtime che usa la 501);
> - `services/anonymizer/tests/test_analyze_contract.py` (asserisce la 501);
> - `compose.yml`: `anonymizer` solo su `internal`, `read_only`, `tmpfs: [/tmp]`, `mem_limit: 512m`, healthcheck su `/health` con `start_period: 15s`; `core` dipende da `anonymizer` `service_healthy`; `services/core/llw_core/health.py` interroga `anonymizer:/health`;
> - job CI `checks`, `security`, `eval-anon`; `run.ps1 eval-anon` che esegue `run_eval.py` in-process con `uv run --project services/anonymizer`.
>
> Se una di queste parti manca o ha un nome diverso, l'implementer si ferma e lo segnala; per sole differenze di nome si adegua e lo annota nel Log.

## Decisioni dell'owner (2026-11-10)

- **D1**: modello `rizzoaiacademy/rizzo-pii-0.3B`, con **rischio di licenza accettato** dall'owner: licenza MIT dichiarata nei metadati e nel footer del README, ma nessun file `LICENSE` nel repository e dati di addestramento che includono Ai4Privacy senza indicare la versione (le versioni 300k e 400k sono solo per uso non commerciale). Dettagli e consiglio di chiedere conferma scritta all'autore nell'ADR 010.
- **D3**: licenze transitive approvate (`tqdm` MPL-2.0 AND MIT, `typing-extensions` PSF-2.0, e le altre voci elencate al Passo 1), purche' usate senza modifiche. Gli esiti del Passo 1 differiscono dall'atteso (vedi Log): `certifi` non e' tra le dipendenze, `filelock` e' MIT; `regex` (Apache-2.0 AND CNRI-Python) e' nuova ed e' stata **approvata dall'owner il 2026-11-10** (uso non modificato).
- **D7**: come da proposta (persone, compresi avvocati e giudici, ed enti privati mascherati; enti pubblici, uffici giudiziari e citta' da sole in chiaro; titoli fuori dallo span).
- **D2, D4, D5, D6, D8-D17**: approvate come da proposta.

## Obiettivo

Completare la pipeline dell'anonymizer del TRD §2.2 (punti 2 e 3): un modello NER italiano per persone, società e indirizzi, unito alle regole deterministiche e normalizzato sulle varianti dei nomi, e `/analyze` che risponde 200 **solo** quando modello e regole hanno funzionato, con errore esplicito in ogni altro caso (INV-1, F-17). La qualità si misura con gate in `eval-anon` (target NF-04) anche su un set tenuto da parte, scritto indipendentemente dal lavoro di tuning.

## Perimetro

- Incluso:
  - verifica e scelta del modello (Passo 1, ADR 010), con licenza, identità del repository, revisione fissata con hash, dimensione e prestazioni su CPU;
  - set di valutazione **tenuto da parte** (`eval/anonymization/holdout/`) con guida di etichettatura, scritto prima dell'integrazione del modello da chi non fa il tuning (D5);
  - estensione dell'eval: valutazione separata dev/holdout, recall per variante, baseline v2, stabilità dei pseudonimi anche per PERSONA, SOCIETA e INDIRIZZO;
  - estensione del corpus dev generato: nomi abbreviati ("M. Rossi"), solo cognome, titoli, particelle ("De Luca", "Dell'Acqua"), decoy per enti pubblici e città, frasi dei seguiti del piano 005;
  - seguiti economici del piano 005 (D13);
  - dipendenze `torch` (solo CPU) e `transformers`, con licenze verificate e hash in `uv.lock`;
  - pesi del modello nell'immagine, scaricati in build da un file di lock (`model.lock.json`) con revisione e SHA-256 per file; host e CI usano lo stesso script e lo stesso lock;
  - backend NER con finestre scorrevoli, mappatura delle etichette, soglie e post-elaborazione; import pigro di `torch`;
  - regole di supporto per PERSONA (titoli), SOCIETA (forma giuridica) e INDIRIZZO (toponimo + civico) (D17);
  - unione modello + regole con `overlap` (D6), propagazione dei valori trovati a tutte le occorrenze, normalizzazione delle varianti dei nomi, `known_entities` (D8, D9);
  - `/analyze` → 200 con fail-closed (modello non caricato, errore, timeout, testo troppo lungo, controllo finale anti-fuga), `/health` che riflette il caricamento del modello (D10, D11);
  - estensione dei test di sicurezza INV-1, INV-4, INV-5 e dei test runtime;
  - `compose.yml`: solo `mem_limit`, `start_period` e variabili d'ambiente dell'anonymizer (nessuna rete, porta o servizio);
  - gate PERSONA, SOCIETA, INDIRIZZO in `eval-anon` e nel job CI; benchmark NF-05 completo;
  - documentazione: `docs/operations.md`, `docs/licenses.md`, `CLAUDE.md`, TRD §2.2 e ADR 010 secondo le decisioni.
- Escluso:
  - qualunque chiamata dal core all'anonymizer, bozze, anteprima, approvazione, ri-identificazione, registro e litellm (fase 5); il core continua solo a interrogare `/health`;
  - conversione degli offset in UTF-16 o byte (fase 5, R8 del piano 005);
  - variante GPU di PyTorch (TRD §2.2: solo se misurata e motivata);
  - fine-tuning del modello su dati propri;
  - nuovi servizi, reti, porte, segreti o comandi di `run.ps1`;
  - valutazione su documenti reali dello studio (fuori dal repository, INV-7);
  - seguiti del piano 005 non economici (D13): B2, CF e IBAN spezzati da spazi o trattini.

## Contesto

- Esistenti (vedi Prerequisito): `services/anonymizer/llw_anonymizer/{main,models,entities,pseudonymize,logging_json}.py`, `rules/*.py`; `services/anonymizer/{Dockerfile,pyproject.toml,uv.lock,.dockerignore}`; `eval/anonymization/**`; `benchmarks/anonymizer_rules.py`; `tests/security/{test_fail_closed,test_mapping_leak,test_logs_no_pii,conftest}.py`; `compose.yml`; `run.ps1`; `.github/workflows/ci.yml`; `docs/operations.md` (sezioni "Valutazione dell'anonymizer" e "Limiti noti delle regole"), `docs/licenses.md` (riga `rizzo-pii` "da verificare").
- Vincoli dai documenti:
  - TRD §2.2: modello PII "`rizzo-pii`" con revisione fissata e pesi nell'immagine verificati con hash; PyTorch solo CPU; errore o timeout → errore esplicito trattato dal core come blocco; `POST /analyze` riceve testo, `conversation_id` ed entità già note e restituisce entità (tipo, span, score, sorgente), testo pseudonimizzato e mapping proposto; stateless.
  - TRD §1.2: i pesi si scaricano solo in build o manutenzione. INV-2: l'anonymizer non ha egress a runtime.
  - PRD NF-04: recall ≥ 99% su CF, P.IVA, IBAN; ≥ 97% sui nomi di persona; precisione ≥ 85%. **Nessun target per società e indirizzi** (D4).
  - PRD NF-05: anteprima < 5 s per 2.000 parole sull'hardware di riferimento `[DA CONFERMARE]`; PRD §7, fascia base: Windows 11, 32 GB RAM, senza GPU. Il piano 005 ha riservato 500 ms alle regole (misurati 3 ms).
  - `docs/licenses.md`: `rizzoaiacademy/rizzo-pii-0.3B` indicato come MIT dalla model card, identità "da verificare"; torch 2.15.0 (eccezione approvata, licenze miste permissive) e transformers 5.22.2 (Apache-2.0) già inventariati come ultime versioni, non ancora fissati.
- Vincolo tecnico importante: i test di sicurezza girano con l'ambiente di `services/core`, che **non** ha `torch`, e importano `llw_anonymizer.main`. Quindi `main.py` e i moduli che importa non devono importare `torch` né `transformers` a livello di modulo, e `mypy` (configurazione del core) non deve seguirli: il backend reale si carica con `importlib.import_module("llw_anonymizer.ner.hf_backend")` (passi 7 e 11).
- Nuovi file (proposta del planner):
  - `services/anonymizer/model.lock.json`, `services/anonymizer/scripts/fetch_model.py` (solo stdlib);
  - `services/anonymizer/llw_anonymizer/ner/__init__.py` (`NerBackend`, `NerError`), `ner/labels.py`, `ner/windows.py`, `ner/postprocess.py`, `ner/hf_backend.py`;
  - `services/anonymizer/llw_anonymizer/rules/names.py` (titoli), `rules/companies.py`, `rules/addresses.py`;
  - `services/anonymizer/llw_anonymizer/names.py` (chiavi e collegamento delle varianti), `pipeline.py`, `settings.py`;
  - `services/anonymizer/tests/test_fetch_model.py`, `test_ner_windows.py`, `test_ner_postprocess.py`, `test_rules_names_companies_addresses.py`, `test_pipeline.py`, `test_names.py`, `test_known_entities.py`, `test_analyze_endpoint.py`, `test_settings.py`;
  - `services/anonymizer/tests_model/` (test con i pesi reali, eseguiti da `eval-anon`, mai saltati);
  - `eval/anonymization/LABELING.md`, `eval/anonymization/holdout/*.txt`, `eval/anonymization/holdout_entities.json`;
  - `benchmarks/anonymizer_full.py`;
  - `tests/security/test_anonymizer_image.py` (runtime, marker `docker`);
  - `docs/adr/010-modello-ner-anonymizer.md` (dopo la decisione dell'owner).
- Convenzioni: le stesse del piano 005 (codice in inglese, messaggi in italiano, `.ps1` ASCII, nessun contenuto in log, stdout, eccezioni o assert: i test che cercano un valore usano `pytest.fail("<messaggio fisso>")`; mai `--showlocals` né `-l`; `ruff`, `ruff format --check`, `mypy --strict`).

### Decisione: nessuna risposta parziale

`/analyze` restituisce 200 solo se, nella stessa richiesta, il modello è caricato e ha risposto, le regole hanno risposto, l'unione e la pseudonimizzazione sono riuscite e il controllo finale anti-fuga (passo 11) è superato. Ogni altro esito è un errore con corpo fisso e senza contenuti. Non esiste un percorso "solo regole" né un interruttore d'ambiente, come nel piano 005.

### Decisione: un solo lock per i pesi

`services/anonymizer/model.lock.json` è l'unica fonte di verità per repository, revisione (SHA di commit a 40 caratteri), licenza, file con dimensione e SHA-256, mappa delle etichette e lunghezza massima. Lo stesso `fetch_model.py` lo usano il Dockerfile (stage di build), `eval-anon` sull'host (cache in `.cache/llw-models/`, ignorata da git) e la CI. Sono accettati solo file `.safetensors`, `.json`, `.txt` e `.model` (tokenizer sentencepiece): niente pickle (`.bin`, `.pt`, `.pkl`, `.ckpt`) e niente codice (`.py`).

## Passi

Ogni passo è un commit. Comandi da eseguire dalla radice in PowerShell 5.1. Test dell'anonymizer: `uv run --directory services/anonymizer pytest …`; eval: `uv run --project services/anonymizer pytest eval/anonymization/tests …`; sicurezza: `uv run --project services/core pytest tests/security …`.

### 1. Ricognizione del modello e delle dipendenze; ADR 010 (nessun codice nel repository) — **STOP per la decisione dell'owner**

- File: `docs/plans/006-anonymizer-modello.md` (sezione "Esito del Passo 1" nel Log), `docs/licenses.md` (righe del modello e delle dipendenze, con fonti e date). Lo spike si esegue in un ambiente temporaneo fuori dal repository e non si committa.
- Candidati da verificare (nessuno è verificato: non c'è stata navigazione in rete durante la pianificazione):

  | # | Repository Hugging Face | Perché è candidato | Da verificare |
  |---|---|---|---|
  | A | `rizzoaiacademy/rizzo-pii-0.3B` | È il "`rizzo-pii`" del TRD §2.2 secondo `docs/licenses.md` (MIT nella model card) | Che sia davvero il modello inteso dal progetto; testo della licenza nel repository, non solo il campo della card; varianti ONNX di terzi da escludere |
  | B | `DeepMount00/Italian_NER_XXL` (o versione successiva dello stesso autore) | NER italiano con molte categorie PII | Licenza, dati di addestramento, categorie disponibili |
  | C | `osiria/bert-italian-cased-ner` o `osiria/deberta-italian-ner` | NER italiano PER/ORG/LOC su base BERT/DeBERTa | Licenza, qualità su testi giuridici, granularità degli indirizzi |
  | D | `urchade/gliner_multi_pii-v1` (GLiNER) | Etichette PII a zero-shot, multilingue | Licenza; richiede il pacchetto `gliner` (dipendenza in più, ADR) |
  | — | `Babelscape/wikineural-multilingual-ner`, `iiiorg/piiranha-v1-detect-personal-information`, `spacy/it_core_news_*` | Noti | Licenze non commerciali o share-alike secondo le rispettive card (da riconfermare): esclusi se confermato; spaCy inoltre non usa PyTorch |

- Verifiche per ogni candidato (esito in una tabella nel Log, con URL e data):
  1. identità: organizzazione o autore, model card, data dell'ultima revisione, dati di addestramento dichiarati, lingua italiana;
  2. licenza: campo `license` della card **e** file `LICENSE` del repository alla revisione scelta; ammessi Apache-2.0, MIT, BSD (altrimenti D1);
  3. revisione: SHA di commit a 40 caratteri (`https://huggingface.co/api/models/<repo>/revision/main`, campo `sha`);
  4. file e hash: elenco dei file alla revisione con dimensione e SHA-256 LFS (`https://huggingface.co/api/models/<repo>/tree/<sha>`); presenza di `model.safetensors` (obbligatoria); nessun `auto_map` in `config.json` (cioè nessun bisogno di `trust_remote_code`);
  5. etichette: `id2label` di `config.json` e mappatura proposta verso `PERSONA`, `SOCIETA`, `INDIRIZZO`; granularità degli indirizzi (via + civico, oppure solo città);
  6. dimensione: parametri, MB dei pesi, `max_position_embeddings`;
  7. prestazioni su CPU (spike, solo candidati con licenza ammessa): tempo di caricamento, mediana e p95 su `eval/anonymization/corpus/bench-2000.txt` con 4 thread, RAM di picco; recall e precision di PERSONA, SOCIETA, INDIRIZZO **sul solo corpus dev** (mai sul set tenuto da parte, che a questo punto non esiste ancora);
  8. dipendenze: elenco completo dei pacchetti transitivi che `torch` (indice CPU) e `transformers` aggiungono, con licenza da PyPI; quelli non Apache/MIT/BSD vanno in D3 (attesi, da verificare: `certifi` MPL-2.0, `tqdm` MPL-2.0 AND MIT, `filelock` Unlicense, `typing-extensions` PSF).
- Esito atteso: la bozza dell'ADR 010 (in fondo al piano) completata con i fatti; l'owner decide D1–D4 e accetta l'ADR. Solo dopo l'implementer crea `docs/adr/010-modello-ner-anonymizer.md` (stato Accettata) nello stesso commit del Passo 1 o in un commit dedicato.
- Verifica:
  ```powershell
  git diff --stat main -- services eval tests compose.yml run.ps1   # vuoto: nessun codice in questo passo
  uv run --project services/core python tests/security/check_secrets.py
  ```

### 2. Set tenuto da parte e guida di etichettatura (prima di qualunque integrazione del modello)

- Autore: **non** l'implementer che farà il tuning (D5). Proposta: un'invocazione separata dell'agente reviewer (o l'owner), con la sola guida `LABELING.md` e la richiesta di stili diversi dal generatore. L'implementer committa i file così come consegnati e annota nel Log chi li ha scritti.
- File:
  - `eval/anonymization/LABELING.md`: convenzioni di etichettatura (vedi sotto);
  - `eval/anonymization/holdout/*.txt`, `eval/anonymization/holdout_entities.json` (stesso schema del gold, `generator: "manual"`, `synthetic: true`, offset calcolati da uno script di supporto del writer o con segmenti come in `edge_cases.py`, mai a mano);
  - `eval/anonymization/tests/test_holdout.py`;
  - `.gitattributes` (fine riga LF anche per `holdout/**` e `holdout_entities.json`).
- Convenzioni (`LABELING.md`, proposta, D7):
  - PERSONA: ogni persona fisica nominata (parti, avvocati, giudici, notai, testimoni, consulenti), anche solo cognome ("il Rossi"), forme abbreviate ("M. Rossi", "Rossi M."), doppi cognomi, particelle ("De Luca", "Dell'Acqua", "Di Stefano"), nomi stranieri. Titoli (Avv., Dott., Dott.ssa, Sig., Sig.ra, Prof., Ing., Geom., Rag., Arch., Notaio) **fuori** dallo span. Le sole iniziali ("M.R.") sono PERSONA con variante `initials`;
  - SOCIETA: ogni ente privato con la sua forma giuridica nello span (S.r.l., S.p.A., S.a.s., S.n.c., S.r.l.s., soc. coop., consorzi, ditte individuali, studi professionali, banche e assicurazioni). Enti pubblici, uffici giudiziari, ordini professionali e autorità (Tribunale di …, Corte di Cassazione, INPS, Agenzia delle Entrate, Comune di …) sono **decoy** `institution`;
  - INDIRIZZO: toponimo con civico, più CAP, città e provincia se contigui ("Via Garibaldi 12, 00100 Roma (RM)"); località e frazioni con civico o "snc". Una città da sola ("nato a Roma", "Tribunale di Milano") è decoy `place`;
  - gli altri tipi seguono le decisioni del piano 005 (D1–D5).
- Stili richiesti (diversi da `templates.py`): intestazioni tutte maiuscole; testo da OCR con a capo nel mezzo di nomi e indirizzi e qualche refuso; email informali senza maiuscole; verbali con discorso diretto; elenchi puntati e tabelle in testo; firme e carta intestata; nomi con apostrofi e accenti ("D'Angelo", "Nicolò", "Nicolo'"); cognomi che sono anche parole comuni ("Ferro", "Mancini", "Bianco", "Fabbri"); società con nomi di persona ("Rossi Mario & C. S.n.c.", "Studio Legale Verdi"); indirizzi abbreviati ("V.le", "P.zza", "C.so") e indirizzi esteri.
- Quantità minime (proposta): 40 documenti; PERSONA ≥ 200, SOCIETA ≥ 80, INDIRIZZO ≥ 80; ciascun tipo delle regole ≥ 20; decoy ≥ 80, di cui almeno 20 `institution` e 20 `place`. Nessun nome o cognome presente in `llw_eval_anon/vocab.py`.
- Regola di indipendenza: dopo questo commit i file del set non si modificano (correzioni di etichetta solo con motivazione nel Log, viste in review); `thresholds.json` registra il `holdout_digest` (passo 3) e un test lo verifica. L'implementer non apre i testi del set: legge solo i numeri e le posizioni stampati da `eval-anon`.
- Test (`test_holdout.py`): `load_gold` accetta il set; quantità minime; domini email riservati; nessun nome o cognome di `vocab.py`; nessun valore PERSONA, SOCIETA o INDIRIZZO del set compare nel corpus dev (controlli con `pytest.fail` fisso).
- Verifica:
  ```powershell
  uv run --project services/anonymizer pytest eval/anonymization/tests/test_holdout.py -v
  uv run --project services/core python tests/security/check_secrets.py
  git status
  ```

### 3. Eval: set dev e holdout, recall per variante, baseline v2, stabilità per i tipi del modello

- File: `eval/anonymization/llw_eval_anon/{baseline,cli,metrics}.py`, `eval/anonymization/run_eval.py`, `thresholds.json`, `baseline.json`, `eval/anonymization/tests/{test_baseline,test_metrics}.py`.
- `metrics.Report`: aggiunge `per_variant` (support, TP, recall per coppia tipo/variante; nessun valore).
- `cli.run`: valuta **due** set, `dev` (`gold_entities.json`) e `holdout` (`holdout_entities.json`), con tabelle separate; `--set dev|holdout|all` (default `all`). `RULE_TYPES` diventa `EVAL_TYPES` e include PERSONA, SOCIETA e INDIRIZZO.
- `thresholds.json` (schema 2, valori proposti in D4): per ogni set `gated_types`, `recall_floor`, `precision_floor`, `recall_tolerance`; `holdout_digest`. In questo passo PERSONA, SOCIETA e INDIRIZZO **non** sono ancora in gate.
- `baseline.json` (schema 2): sezioni `dev` e `holdout`, ciascuna con `corpus_digest` e metriche per tipo. Migrazione: la sezione `dev` riprende i valori dello schema 1 (stesso digest); `--update-baseline` continua a rifiutare i cali di recall dei tipi in gate, per set.
- Gate aggiuntivo: `holdout_digest` diverso da quello di `thresholds.json` → exit 1 ("set tenuto da parte modificato").
- `run_eval.stability`: chiave indipendente anche per PERSONA (casefold, senza titoli e punteggiatura, token ordinati), SOCIETA (casefold, forma giuridica normalizzata) e INDIRIZZO (casefold, spazi compattati); le forme abbreviate e il solo cognome non entrano nel controllo di stabilità (dipendono dal collegamento, D8, e sono misurate dai test del passo 10).
- Test: gate per set; `holdout_digest` alterato → exit 1; migrazione dello schema; `per_variant` senza valori nell'output (`pytest.fail` fisso).
- Verifica:
  ```powershell
  uv run --project services/anonymizer pytest eval/anonymization/tests -v
  .\run.ps1 eval-anon        # exit 0: le regole non scendono; i tipi del modello sono riportati e non in gate
  ```

### 4. Corpus dev esteso (varianti di nome, decoy, frasi dei seguiti del piano 005)

- File: `eval/anonymization/llw_eval_anon/{vocab,templates,edge_cases,generator}.py`, `corpus/*.txt`, `gold_entities.json`, `baseline.json`, `eval/anonymization/tests/test_generator.py`.
- Aggiunte (con le convenzioni di `LABELING.md`): nomi abbreviati ("M. Rossi", "Rossi M."), solo cognome, titoli femminili e composti ("Dott.ssa", "Sig.ra", "Avv. Prof."), particelle e apostrofi, ditte individuali e studi professionali, indirizzi abbreviati e con "snc"; decoy `institution` e `place`; frasi dei seguiti del piano 005 in `edge_cases.py` ("numero 1234/2025 del ruolo generale", "AB-123-CD", "nato a Monte S. Savino (Mte.) il …", "12 (dodici) maggio 1968", "utenza elettrica POD n. …" come decoy).
- Quantità minime aggiuntive verificate da `test_generator.py`: per PERSONA almeno il 10% di forme abbreviate e il 10% di solo cognome; almeno 40 decoy `institution` e 40 `place`.
- Baseline: corpus cambiato, quindi `--update-baseline` riscrive la sezione `dev` con l'avviso. La recall dei tipi delle regole sui documenti esistenti non deve scendere; le nuove frasi dei seguiti possono abbassarla fino al passo 5, e il calo va annotato nel Log con i numeri.
- Verifica:
  ```powershell
  uv run --project services/anonymizer python eval/anonymization/generate.py --check
  uv run --project services/anonymizer pytest eval/anonymization/tests -v
  .\run.ps1 eval-anon
  ```

### 5. Seguiti economici del piano 005 (solo regole)

- File: `services/anonymizer/llw_anonymizer/rules/{proceedings,plates,dates,contact}.py`, test corrispondenti in `services/anonymizer/tests/`, `baseline.json`, `docs/operations.md` (limiti noti).
- In perimetro (D13): "numero X del ruolo generale" e "n. X del ruolo generale"; targhe con trattini `AB-123-CD` (non dentro codici prodotto: confine `(?![-A-Za-z0-9])`); abbreviazioni di tre lettere nei luoghi di nascita ("Mte.", "Sta.") che non chiudono il contesto; data con numero a parole tra parentesi "12 (dodici) maggio 1968"; "utenza" seguita entro 20 caratteri da `elettrica`, `gas`, `luce`, `POD`, `PDR`, `acqua` non è una parola chiave telefonica.
- Tracciati e non inclusi: B2 (targhe maiuscole con spazi e coppie di lettere comuni senza "targa"), CF e IBAN spezzati da spazi o trattini fuori dai gruppi di quattro, offset in code point (fase 5).
- Test: ogni seguito con casi positivi e negativi; `test_redos.py` invariato e verde.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest -v
  .\run.ps1 eval-anon        # recall dei tipi delle regole tornata ai valori del piano 005
  ```

### 6. Dipendenze: PyTorch solo CPU e transformers

- File: `services/anonymizer/pyproject.toml`, `services/anonymizer/uv.lock`, `docs/licenses.md`, `tests/security/test_dependency_pins.py` (nuovo, statico).
- `pyproject.toml`:
  - `dependencies`: `torch==<versione del Passo 1>`, `transformers==<versione del Passo 1>` (le versioni di `docs/licenses.md`, 2.15.0 e 5.22.2, salvo diversa indicazione del Passo 1); `tokenizers` e `safetensors` arrivano come transitive e restano fissate da `uv.lock`;
  - indice esplicito per la CPU:
    ```toml
    [[tool.uv.index]]
    name = "pytorch-cpu"
    url = "https://download.pytorch.org/whl/cpu"
    explicit = true

    [tool.uv.sources]
    torch = { index = "pytorch-cpu" }
    ```
  - `[[tool.mypy.overrides]]` con `ignore_missing_imports` **solo** per `transformers.*` se non ha tipi completi, e solo se serve (annotarlo nel Log).
- `uv lock` con hash; il lock deve risolvere per Linux x86_64 (immagine e CI) e Windows x86_64 (host per `eval-anon`).
- `test_dependency_pins.py` (eseguito con l'ambiente del core, legge i file come testo/TOML): in `services/anonymizer/uv.lock` `torch` proviene dall'indice `download.pytorch.org/whl/cpu`; nessun pacchetto `nvidia-*`, `triton` o `cuda*`; ogni pacchetto ha almeno un hash; `torch` e `transformers` hanno versioni esatte in `pyproject.toml`.
- `docs/licenses.md`: una riga per **ogni** nuovo pacchetto del `uv tree --no-dev`, con versione, licenza e fonte. Un pacchetto con licenza fuori da Apache/MIT/BSD e non già approvata → l'implementer si ferma (WORKFLOW §7), salvo che l'owner l'abbia già approvato in D3.
- Verifica:
  ```powershell
  cd services/anonymizer; uv lock --check; uv sync --locked; uv tree --no-dev; cd ../..
  uv run --directory services/anonymizer python -c "import sys, torch; sys.exit(0 if torch.version.cuda is None else 1)"
  uv run --project services/core pytest tests/security/test_dependency_pins.py -v
  .\run.ps1 test
  ```

### 7. Lock dei pesi, `fetch_model.py`, stage di build nel Dockerfile

- File: `services/anonymizer/model.lock.json`, `services/anonymizer/scripts/fetch_model.py`, `services/anonymizer/tests/test_fetch_model.py`, `services/anonymizer/Dockerfile`, `services/anonymizer/.dockerignore`, `.gitignore` (`.cache/`), `tests/security/test_dependency_pins.py` (estensione).
- `model.lock.json`: `repo_id`, `revision` (40 esadecimali), `license`, `files` (`path`, `size`, `sha256`), `labels` (mappa etichetta del modello → `EntityType` o `null`), `max_length`, `stride`.
- `fetch_model.py` (solo stdlib, nessun log di contenuti):
  - scarica `https://huggingface.co/{repo_id}/resolve/{revision}/{path}` per ogni file in un file temporaneo nella cartella di destinazione, verifica dimensione e SHA-256, poi rinomina; in caso di errore cancella i temporanei ed esce con 1;
  - rifiuta estensioni diverse da `.safetensors`, `.json`, `.txt`, `.model`, revisioni non a 40 caratteri e percorsi con `..` o assoluti;
  - `--dest <dir>` (obbligatorio); `--verify-only` (solo controllo degli hash di una cartella esistente); `--base-url` solo per i test (URL `file://`);
  - se la cartella contiene già file con hash corretti non riscarica (cache dell'host e della CI).
- Dockerfile: nuovo stage `weights` dalla stessa immagine base fissata, che copia `model.lock.json` e `scripts/fetch_model.py` ed esegue `python scripts/fetch_model.py --dest /model`; lo stage finale copia `/model` in `/app/model` (proprietario root, sola lettura per l'utente 10001) e imposta `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `HF_HOME=/tmp/hf`, `TOKENIZERS_PARALLELISM=false`, `ANON_MODEL_DIR=/app/model`. Nessuna immagine nuova (INV-6): stessa base già fissata.
- Test (`test_fetch_model.py`, con un server `file://` in `tmp_path`): hash giusto → file presente; hash errato → exit 1 e nessun file residuo; estensione `.bin` o `.py` nel lock → exit 1; revisione corta → exit 1; percorso con `..` → exit 1; `--verify-only` su un file alterato → exit 1. Estensione di `test_dependency_pins.py`: il lock ha revisione a 40 caratteri, ogni file ha `sha256` a 64 caratteri e un'estensione ammessa, il Dockerfile usa `model.lock.json` e non contiene `latest`.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_fetch_model.py -v
  uv run --directory services/anonymizer python scripts/fetch_model.py --dest ../../.cache/llw-models/current
  docker compose build anonymizer
  docker image inspect llw-anonymizer:local --format "{{.Size}}"     # valore nel Log (D12)
  uv run --project services/core python tests/security/check_image_pins.py
  ```

### 8. Backend NER (senza endpoint)

- File: `services/anonymizer/llw_anonymizer/ner/{__init__,labels,windows,postprocess,hf_backend}.py`, `services/anonymizer/tests/{test_ner_windows,test_ner_postprocess}.py`, `services/anonymizer/tests_model/{conftest,test_hf_backend}.py`.
- `ner/__init__.py`: `class NerError(Exception)` (senza messaggio né causa, come `RulesError`); `class NerBackend(Protocol)` con `predict(text: str) -> list[Span]`.
- `windows.py` (puro, testabile senza torch): divide il testo in finestre di `max_length` token con sovrapposizione `stride` usando gli offset del tokenizer (indici di carattere sulla `str` Python, cioè code point, coerenti con `Span`); riporta gli span agli offset del testo; nelle zone di sovrapposizione tiene la predizione della finestra in cui il token è più lontano dal bordo.
- `postprocess.py` (puro): aggregazione B-/I- in entità; soglia di `score` per tipo (proposta iniziale 0.5, da fissare al passo 14 sul solo corpus dev); taglio dei titoli iniziali dagli span PERSONA (D7); taglio di spazi e punteggiatura ai bordi; scarto delle entità `LOC` che non sono indirizzi secondo la mappa del lock (D7); scarto degli enti pubblici dall'elenco `institution` (stesse voci di `LABELING.md`).
- `hf_backend.py`: unico modulo che importa `torch` e `transformers`, dentro `load(model_dir)`:
  - prima del caricamento verifica gli SHA-256 dei file con la stessa funzione di `fetch_model.py` (D15);
  - `AutoTokenizer.from_pretrained(model_dir, local_files_only=True)`, `AutoModelForTokenClassification.from_pretrained(model_dir, local_files_only=True, use_safetensors=True, trust_remote_code=False)`, `model.eval()`, `torch.set_num_threads(ANON_NUM_THREADS)`, inferenza sotto `torch.inference_mode()`;
  - ogni eccezione interna diventa `NerError()` senza messaggio (`from None`); nessun `logging` e nessun `print` nel package `ner`.
- `tests_model/` (pesi reali; fallisce, non salta, se la cartella del modello manca, con il messaggio "eseguire fetch_model.py"): caricamento con i socket bloccati da una fixture (nessuna connessione di rete); predizione su frasi sintetiche con nomi, società e indirizzi; hash alterato in una copia temporanea → `NerError`; determinismo (due esecuzioni → stessi span).
- Test unit: finestre su testi più lunghi di `max_length`, entità a cavallo di due finestre, testi con emoji e caratteri fuori dal BMP (offset in code point), post-elaborazione dei titoli e delle istituzioni.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_ner_windows.py tests/test_ner_postprocess.py -v
  $env:ANON_MODEL_DIR = (Resolve-Path .cache/llw-models/current); uv run --directory services/anonymizer pytest tests_model -v
  .\run.ps1 test
  ```

### 9. Regole di supporto per PERSONA, SOCIETA e INDIRIZZO (D17)

- File: `services/anonymizer/llw_anonymizer/rules/{names,companies,addresses,overlap,__init__}.py`, `services/anonymizer/tests/test_rules_names_companies_addresses.py`, `test_redos.py` (nuovi input patologici), `baseline.json`.
- `names.py`: titolo (elenco di `LABELING.md`, con e senza punto, senza distinzione di maiuscole) seguito da 1–4 parole con iniziale maiuscola o tutte maiuscole, particelle comprese → PERSONA, titolo fuori dallo span, `score` 0.8.
- `companies.py`: 1–6 parole seguite da una forma giuridica (S.r.l., S.p.A., S.a.s., S.n.c., S.r.l.s., s.s., soc. coop., S.c.a.r.l., "& C.") → SOCIETA con la forma nello span, `score` 0.85.
- `addresses.py`: toponimo (via, viale, v.le, piazza, p.zza, piazzale, p.le, corso, c.so, largo, vicolo, vico, strada, str., località, loc., frazione, fraz., contrada, c.da, borgo, lungomare, salita) + nome di 1–6 parole (compresi numeri ordinali e date come "XX Settembre", "4 Novembre") + civico (`n.`, `nr.`, cifre con lettera o barra, `snc`) + facoltativi CAP a 5 cifre, città e "(XX)" → INDIRIZZO, `score` 0.9.
- `overlap.PRIORITY`: aggiunge PERSONA, SOCIETA, INDIRIZZO dopo i tipi delle regole esistenti.
- Regex senza quantificatori annidati; `test_redos.py` con titoli ripetuti, "via " ripetuto e forme giuridiche ripetute (< 2 s ciascuno).
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_rules_names_companies_addresses.py tests/test_redos.py -v
  .\run.ps1 eval-anon        # nessun calo dei tipi in gate; PERSONA, SOCIETA e INDIRIZZO riportati
  ```

### 10. Unione modello + regole, propagazione, varianti dei nomi e `known_entities`

- File: `services/anonymizer/llw_anonymizer/entities.py` (`Span.source`), `rules/overlap.py`, `names.py`, `pipeline.py`, `pseudonymize.py`, `models.py`, test `test_overlap.py` (estensione), `test_pipeline.py`, `test_names.py`, `test_known_entities.py`, `test_pseudonymize.py` (estensione).
- `Span`: nuovo campo `source: Literal["rule", "model"] = "rule"` (default compatibile con le regole esistenti).
- `overlap.resolve` (D6, proposta A):
  - regola contro regola: comportamento del piano 005 invariato (unione con il tipo del vincitore);
  - modello contro regola: lo span della regola resta intero con il suo tipo; lo span del modello si riduce alle parti fuori dalla regola; le parti senza caratteri alfanumerici si scartano;
  - modello contro modello: unione;
  - proprietà (test su almeno 2.000 combinazioni casuali): ogni carattere **alfanumerico** coperto in ingresso resta coperto; nessuna sovrapposizione; idempotenza; indipendenza dall'ordine. La proprietà del piano 005 (ogni carattere coperto) resta verificata identica per i soli span delle regole.
- `pipeline.analyze(text, known, backend) -> AnalysisResult`:
  1. `rules.detect(text)`; 2. `backend.predict(text)`; 3. occorrenze letterali delle `known_entities` (senza distinzione di maiuscole, spazi flessibili, confini di parola) come span `rule` con `score` 1.0; 4. `overlap.resolve`; 5. **propagazione**: ogni valore PERSONA, SOCIETA o INDIRIZZO trovato (almeno 4 caratteri) viene cercato in tutto il testo e le occorrenze non coperte diventano span dello stesso tipo; 6. `pseudonymize`.
  - Le eccezioni di regole, backend e pseudonimizzatore diventano `AnalysisError()` senza messaggio né causa.
- `names.py` (D8):
  - `person_key(value)`: NFC, rimozione dei titoli, apostrofo finale come accento ("Nicolo'" = "Nicolò"), rimozione degli accenti per il confronto, casefold, token ordinati (ordine nome/cognome indifferente);
  - `company_key(value)`: casefold, forma giuridica normalizzata ("srl" = "S.r.l." = "S.R.L."), punteggiatura rimossa; il nome senza forma si collega alla stessa società se è l'unica con quel nome;
  - `address_key(value)`: casefold, abbreviazioni espanse ("v.le" → "viale"), spazi compattati;
  - collegamento delle forme ridotte: "M. Rossi", "Rossi M." e "Rossi" da solo si collegano a una persona completa (nel testo o nelle `known_entities`) **solo se è l'unica compatibile** (stesso cognome e, se c'è, stessa iniziale); se ambigua, la forma ridotta riceve un pseudonimo proprio.
- `pseudonymize(text, spans, known=())`: chiavi del passo precedente per PERSONA, SOCIETA e INDIRIZZO (le altre invariate); i pseudonimi delle `known_entities` si riusano; la numerazione riparte dal massimo tra i token già nel testo e quelli delle `known_entities`; `proposed_mapping` contiene ogni pseudonimo usato nel testo, con il valore della prima forma completa (per le note, il valore noto).
- `models.KnownEntity`: `type` deve essere un `EntityType`; `pseudonym` deve avere la forma `[<type>_<n>]` con lo stesso tipo; al massimo 1.000 voci e 300 caratteri per valore; altrimenti 422 senza eco.
- Test: le varianti del gold dev ("Mario Rossi", "ROSSI MARIO", "Avv. Mario Rossi", "Rossi Mario", "M. Rossi" unico) → stesso pseudonimo; "M. Rossi" con "Mario Rossi" e "Marco Rossi" → pseudonimo proprio; una `known_entity` `[PERSONA_3]` riusata e il nuovo nome diventa `[PERSONA_4]`; CF dentro uno span del modello resta `CF` (recall per tipo invariata); propagazione: il secondo "Bianchi Luca" non visto dal modello viene mascherato; nessun valore nel `repr`.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_overlap.py tests/test_pipeline.py tests/test_names.py tests/test_known_entities.py tests/test_pseudonymize.py -v
  .\run.ps1 eval-anon
  ```

### 11. `/analyze` operativo, fail-closed e readiness

- File: `services/anonymizer/llw_anonymizer/{main,settings,models}.py`, `services/anonymizer/tests/{test_analyze_endpoint,test_settings,test_analyze_contract,test_health}.py`, `tests/security/test_fail_closed.py`.
- `settings.py` (stdlib, validato all'avvio; valore non valido → il servizio non parte): `ANON_MODEL_DIR`, `ANON_NUM_THREADS` (default 4), `ANON_ANALYZE_TIMEOUT_S` (default 20), `ANON_MAX_CHARS` (default 60.000), `ANON_CONCURRENCY` (default 1). Nessuna variabile che disattivi il modello.
- `create_app(settings=None, backend_loader=None, load_in_background=True)`:
  - di default il loader è `importlib.import_module("llw_anonymizer.ner.hf_backend").load`, così né l'import di `main` né `mypy` del core toccano `torch`;
  - stato del modello: `loading` → `ready` oppure `failed`; il caricamento avviene nel lifespan, in un thread;
  - `GET /health`: 200 `{"status":"ok"}` solo con modello `ready`; altrimenti 503 `{"status":"starting"}` o `{"status":"unavailable"}` (D10). Il core (`/ready`) e `depends_on: service_healthy` lo riflettono senza modifiche;
  - `POST /analyze` (D11):
    - testo oltre `ANON_MAX_CHARS` → 413 `{"error":"text_too_large"}`;
    - modello non `ready` → 503 `{"error":"model_unavailable"}`;
    - nessuno slot libero entro il timeout → 503 `{"error":"busy"}`;
    - `pipeline.analyze` in thread con `asyncio.wait_for(ANON_ANALYZE_TIMEOUT_S)`; timeout → 504 `{"error":"timeout"}` (il thread in corso tiene lo slot finché non termina, così le richieste non si accumulano);
    - `AnalysisError` o qualunque altra eccezione → 500 `{"error":"analysis_failed"}`;
    - **controllo finale anti-fuga** prima del 200: span ordinati, non sovrapposti e dentro il testo; nessun valore di `proposed_mapping` di almeno 4 caratteri compare nel `pseudonymized_text` (confronto senza distinzione di maiuscole); fallito → 500 `{"error":"analysis_failed"}`;
    - 200 → `AnalyzeResponse` con `entities` (tipo, `start`, `end`, `score`, `source`), `pseudonymized_text`, `proposed_mapping`.
  - `ErrorResponse` diventa `{"error": str}`: il campo `stub` sparisce (il core non lo usa ancora).
  - Log: `analyze_done` (request_id, conteggi per tipo, `count` dei caratteri, `duration_ms`, `model_ms`), `analyze_failed` (request_id, codice d'errore, nome della classe d'eccezione), `model_loaded` / `model_load_failed` (durata, nome della classe). Mai testo, valori o pseudonimi.
- `tests/security/test_fail_closed.py`: i test della 501 vengono **sostituiti**, non tolti. Corrispondenza vecchio → nuovo (da riportare nel Log):
  - "`/analyze` con entità valide → 501" → "con backend non caricato (default nell'ambiente del core, senza `torch`) → 503 `model_unavailable`", "backend che solleva → 500", "backend lento → 504", "backend che restituisce span fuori dal testo → 500", "regole che sollevano (monkeypatch) → 500", "controllo anti-fuga violato (backend finto che non copre una seconda occorrenza e propagazione disattivata con monkeypatch) → 500"; in ogni caso nessun valore nel corpo;
  - "nessuna variabile d'ambiente abilita `/analyze`" → resta, con `ANON_RULES_ONLY`, `ANONYMIZER_MODE`, `ENABLE_ANALYZE`, `ANON_DISABLE_MODEL` e backend in errore: sempre ≠ 200;
  - "`main.py` non importa regole e pseudonimizzatore" → "200 solo se, nella stessa richiesta, sono stati chiamati sia `rules.detect` sia `backend.predict`" (spie), più "`import llw_anonymizer.main` non carica `torch`" (`"torch" not in sys.modules`);
  - "route `{"/health","/analyze"}`" → invariato.
- `test_analyze_contract.py` e `test_health.py`: i casi che asserivano la 501 diventano casi con backend finto (200 con il contratto completo) e senza backend (503); il caso 422 senza eco resta; `known_entities` con tipo non valido → 422 senza eco.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest -v
  uv run --project services/core pytest tests/security/test_fail_closed.py -v
  uv run --project services/core mypy --config-file services/core/pyproject.toml tests/security
  .\run.ps1 test
  ```

### 12. INV-4 e INV-5 con il modello; test runtime aggiornati

- File: `tests/security/test_mapping_leak.py`, `tests/security/test_logs_no_pii.py`, `services/anonymizer/tests_model/test_leaks.py`.
- `test_mapping_leak.py`: `repr`, `str` e `format` di `AnalysisResult`, `KnownEntity`, `Span` con `source` senza valori; `AnalysisError` e `NerError` con `str()` vuoto, `__cause__` nullo e `__suppress_context__` vero; controllo AST esteso: `ner/*.py`, `names.py`, `pipeline.py` e le nuove regole non importano `logging` né chiamano `print`.
- `test_logs_no_pii.py`: i casi `analyze_rejected` diventano `analyze_done` (backend finto, 200) e `analyze_failed` (backend in errore); marker e valori assenti da log, stdout, stderr e corpi d'errore; il corpo del 200 contiene i valori solo in `proposed_mapping` (è il contratto verso il core) e mai nel `pseudonymized_text`.
- Test runtime (`-m docker`): la sonda POST verso `anonymizer:8000/analyze` ora riceve 200; si cerca `analyze_done` nei log al posto di `analyze_rejected`; il marker non compare nei log di nessun container.
- `tests_model/test_leaks.py`: pipeline con il modello reale su tutto il corpus dev, logger root a `DEBUG`, cattura di stdout/stderr: nessun valore del gold compare.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_mapping_leak.py tests/security/test_logs_no_pii.py -v
  .\run.ps1 test-security
  ```

### 13. Compose e immagine: memoria, avvio, runtime senza rete

- File: `compose.yml` (solo il servizio `anonymizer`), `tests/security/test_anonymizer_image.py` (nuovo, marker `docker`), `docs/operations.md` (prerequisiti di memoria e disco).
- `compose.yml`: `mem_limit` proposto `3g` (D12); `healthcheck.start_period` proposto `120s`; `environment`: `ANON_NUM_THREADS`, `ANON_ANALYZE_TIMEOUT_S`, `ANON_MAX_CHARS` con default da `.env`; reti, porte, `read_only`, `tmpfs` e `user` invariati. Se `.env.example` va esteso con queste variabili, si aggiunge con commento (nessun segreto).
- `test_anonymizer_image.py` (stack attivo): nel container `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1`; `fetch_model.py --verify-only --dest /app/model` → 0; nessun file con estensione vietata in `/app/model`; l'utente 10001 non può scrivere in `/app/model`; `/health` → 200 entro `start_period`; `torch.version.cuda is None`.
- `test_networks.py`, `test_secrets.py`, `test_egress.ps1`: invariati e verdi (l'anonymizer resta solo su `internal`).
- Verifica:
  ```powershell
  .\run.ps1 up
  docker stats --no-stream llw-anonymizer-1      # RAM a riposo e dopo una richiesta, nel Log
  .\run.ps1 test-security                         # comprende test_egress.ps1 e i test docker
  ```

### 14. Gate in `eval-anon` con il modello e job CI

- File: `eval/anonymization/run_eval.py`, `eval/anonymization/thresholds.json`, `baseline.json`, `run.ps1` (`Invoke-EvalAnon`), `.github/workflows/ci.yml` (job `eval-anon`), `services/anonymizer/llw_anonymizer/ner/postprocess.py` (soglie).
- `run_eval.predict` usa `pipeline.analyze` con il backend reale caricato da `ANON_MODEL_DIR` (default `.cache/llw-models/current`); se la cartella manca o gli hash non tornano → exit 1 con il messaggio di eseguire `fetch_model.py`.
- `Invoke-EvalAnon`: `fetch_model.py --dest .cache/llw-models/current` (scarica solo se mancano file o gli hash non tornano; rete dell'host, D14), poi i test dell'eval, poi `tests_model`, poi `run_eval.py`. Nessun nuovo parametro.
- Soglie del modello: si fissano **solo sul corpus dev**; il set tenuto da parte si guarda alla fine, una volta. Le soglie scelte vanno nel Log con la curva recall/precision del dev.
- `thresholds.json` (valori di D4): `gated_types` di entrambi i set comprendono PERSONA, SOCIETA e INDIRIZZO; floor PERSONA 0.97; floor SOCIETA e INDIRIZZO secondo D4; `precision_floor` 0.85 per tipo; i tipi delle regole restano in gate con i loro floor e tolleranza 0. Se il set tenuto da parte non raggiunge i floor, **non** si abbassano: l'implementer si ferma e porta i numeri all'owner.
- CI, job `eval-anon`: `actions/cache@v4` (nuova action, da approvare in D14) per `.cache/llw-models` con chiave lo SHA-256 di `model.lock.json`; poi `fetch_model.py`, `pytest services/anonymizer/tests_model`, il resto invariato. Permessi invariati.
- Verifica:
  ```powershell
  .\run.ps1 eval-anon        # exit 0; tabelle dev e holdout; PERSONA >= 0.97 su entrambi
  uv run --project services/anonymizer python eval/anonymization/run_eval.py --json $env:TEMP\eval006.json
  ```

### 15. Benchmark NF-05 completo

- File: `benchmarks/anonymizer_full.py`, `docs/operations.md` (sezione benchmark).
- Misura su `bench-2000`: caricamento del modello, poi 3 esecuzioni di riscaldamento e 20 misurate di `pipeline.analyze`; JSON con `words`, `chars`, `entities`, `load_s`, `median_ms`, `p95_ms`, `model_ms_p95`, `threads`, `python`, `platform`; nessun contenuto.
- Due misure nel Log: sull'host e nel container (`docker compose exec anonymizer /app/.venv/bin/python …` con il benchmark copiato in `/tmp`, oppure una richiesta HTTP cronometrata dal container `core`), con `mem_limit` e `ANON_NUM_THREADS` del passo 13.
- Budget proposto (D12): `p95_ms` ≤ 4.000 nel container sulla macchina di sviluppo con 4 thread (resta 1 s per core e anteprima entro i 5 s di NF-05). Non è un gate di CI. Se il budget non è rispettato: prima `ANON_NUM_THREADS`, poi `max_length`/`stride`; se non basta, l'implementer si ferma (ONNX o quantizzazione richiedono una decisione, D2).
- Verifica:
  ```powershell
  uv run --project services/anonymizer python benchmarks/anonymizer_full.py
  uv run --project services/anonymizer ruff check --config services/anonymizer/pyproject.toml benchmarks
  uv run --project services/anonymizer mypy --config-file services/anonymizer/pyproject.toml benchmarks
  ```

### 16. Verifica indipendente prima della review

- File: `docs/plans/006-anonymizer-modello.md` (Log).
- `eval-anon` completo con i numeri di dev e holdout per tipo e per variante (solo numeri e posizioni).
- Controllo a campione di 10 risposte di `/analyze` sul corpus dev nel container: l'implementer verifica a vista che nomi, società e indirizzi non restino in chiaro nel `pseudonymized_text` (senza copiare i testi nel Log).
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  .\run.ps1 eval-anon
  ```

### 17. Documentazione e Stato

- File: `docs/operations.md`, `docs/licenses.md`, `docs/TRD.md` §2.2 (nome esatto del modello, runtime, `/health` come readiness, codici d'errore) secondo l'ADR 010, `CLAUDE.md` (Stato e ADR), `docs/plans/006-anonymizer-modello.md` (Log).
- `docs/operations.md`: modello, revisione e dimensione; memoria (anonymizer 3 GB, totale aggiornato) e disco (immagine); `fetch_model.py` e cache dell'host; `eval-anon` con il modello e con il set tenuto da parte (regole d'indipendenza); codici d'errore di `/analyze`; limiti noti aggiornati (quasi-identificatori, città non mascherate, forme ridotte ambigue, enti pubblici in chiaro, B2, CF e IBAN spezzati); avvertenza che le metriche sul sintetico sovrastimano quelle reali.
- `CLAUDE.md`: Stato "Piano 006 (anonymizer, modello NER, fase 4b): completato, in attesa di review"; ADR 010 tra le accettate; "Servizi implementati: … anonymizer con regole, modello NER e `/analyze` operativo".
- Verifica:
  ```powershell
  .\run.ps1 test
  .\run.ps1 test-security
  .\run.ps1 eval-anon
  uv run --project services/core python tests/security/check_secrets.py
  uv run --project services/core python tests/security/check_image_pins.py
  git status
  ```

## Criteri di accettazione

- [x] ADR 010 accettata dall'owner prima del primo commit di codice; il modello ha licenza Apache/MIT/BSD (o eccezione approvata), revisione a 40 caratteri e SHA-256 per file in `model.lock.json`.
- [x] Il set tenuto da parte è nella storia prima di qualunque codice del modello (`git log --oneline --reverse main..feat/006-anonymizer-modello`: passo 2 prima dei passi 7–11); il suo autore è annotato nel Log; `holdout_digest` invariato dal passo 2 in poi, oppure ogni modifica è motivata nel Log.
- [x] `uv lock --check` verde; `torch` dall'indice CPU, nessun pacchetto `nvidia-*`/`triton`; `torch.version.cuda is None`; ogni nuovo pacchetto in `docs/licenses.md` con licenza verificata (`test_dependency_pins.py`).
- [x] `fetch_model.py` rifiuta hash errati, pickle e codice (`test_fetch_model.py`); il Dockerfile scarica i pesi solo in build dal lock; nel container `fetch_model.py --verify-only` → 0 e la cartella del modello non è scrivibile (`test_anonymizer_image.py`).
- [x] L'anonymizer resta solo su `internal`, senza porte; `test_egress.ps1`, `test_networks.py`, `test_secrets.py` verdi senza modifiche; il caricamento del modello funziona con i socket bloccati (`tests_model`).
- [x] `/analyze` → 200 solo con modello e regole eseguiti nella stessa richiesta; 503/504/500/413 negli altri casi, corpi senza valori; nessuna variabile d'ambiente lo rende operativo senza modello (`test_fail_closed.py`).
- [x] `/health` → 503 durante il caricamento e dopo un errore, 200 solo con modello pronto (`test_health.py`); `import llw_anonymizer.main` non carica `torch`.
- [x] `test_mapping_leak.py` e `test_logs_no_pii.py` estesi e verdi, compresi i test runtime con lo stack attivo.
- [x] `.\run.ps1 eval-anon` → exit 0 con PERSONA, SOCIETA e INDIRIZZO in gate su dev **e** holdout: recall PERSONA ≥ 0.97 su entrambi; SOCIETA e INDIRIZZO ≥ i floor di D4; precision ≥ 0.85 per tipo; i tipi delle regole senza cali (CF, PIVA, IBAN ≥ 0.99). **Deroga dell'owner del 2026-12-01:** sugli holdout PERSONA (v1 0,9530, v2 0,9535) e PIVA v2 (0,9688) restano sotto NF-04. Gli holdout sono set di non-regressione e la mitigazione è l'anteprima obbligatoria (F-11, DEBT T-15).
- [x] Varianti di nome (titolo, ordine invertito, maiuscolo, abbreviazione univoca) → stesso pseudonimo; `known_entities` riusate senza collisioni (`test_names.py`, `test_known_entities.py`, stabilità in `eval-anon`).
- [x] Seguiti del piano 005 inclusi in D13 coperti da test; quelli esclusi elencati in `docs/operations.md`.
- [x] Benchmark NF-05 eseguito su host e container, valori nel Log, budget D12 rispettato oppure decisione dell'owner registrata.
- [x] Nessun test di sicurezza tolto: ogni test della 501 ha un sostituto più stringente elencato nel Log.
- [x] `.\run.ps1 test`, `.\run.ps1 test-security`, `check_secrets.py`, `check_image_pins.py` verdi; comandi del job CI `eval-anon` eseguiti in locale; `docs/operations.md`, `docs/licenses.md`, `CLAUDE.md` e TRD §2.2 aggiornati.

## Rischi e invarianti toccate

Invarianti:
- **INV-1**: `/analyze` passa da 501 a 200. È il punto più delicato del piano: 200 solo dopo modello + regole + controllo anti-fuga; errore esplicito in ogni altro caso; test sostituiti con casi più stringenti (passo 11).
- **INV-2**: pesi scaricati solo nella build (rete della build Docker, non del container) e sull'host per l'eval; nel container `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, nessuna rete con egress; test con socket bloccati.
- **INV-4**: `proposed_mapping` esce dall'anonymizer solo nella risposta 200 verso il core (contratto del TRD §2.2); mai nei log, nei corpi d'errore o nei `repr`.
- **INV-5**: nuovi eventi di log solo con conteggi, durate, codici e nomi di classe.
- **INV-6**: nessuna immagine nuova; lo stage `weights` usa la base già fissata; i pesi sono fissati per revisione e hash.
- **INV-7**: set tenuto da parte sintetico, domini riservati, nessun nome del vocabolario; `check_secrets.py`.
- INV-3, INV-8–INV-11: non toccate.

Rischi:
- **R1. Metriche fittizie (lezione del piano 005).** Il corpus dev nasce dallo stesso lavoro del tuning. Mitigazioni: set tenuto da parte scritto da altri prima dell'integrazione, digest fissato, soglie fissate solo sul dev, gate anche sull'holdout, nuovo set indipendente scritto dal reviewer a ogni giro (D5). Rischio residuo: anche l'holdout è sintetico; le metriche reali vanno misurate presso lo studio, fuori dal repository.
- **R2. Licenza o identità del modello.** "rizzo-pii" non è verificato. Se la verifica fallisce si cambia candidato con ADR; nessun modello con licenza non commerciale.
- **R3. Supply chain dei pesi.** Pickle e codice remoto sono vettori di esecuzione di codice. Mitigazioni: solo safetensors, `trust_remote_code=False`, revisione a 40 caratteri, SHA-256 per file in build, all'avvio e in CI.
- **R4. Dimensione dell'immagine e RAM.** Stima da verificare: torch CPU circa 0,7–0,9 GB installato, transformers e tokenizers circa 0,1 GB, pesi di un modello da 0,3 B circa 1,2 GB in fp32: immagine attorno a 2,5–3 GB; RAM 1,5–2,5 GB. Sulla fascia base (32 GB, WSL2) il totale dei limiti passa da circa 22 a circa 24,5 GB. Misure nei passi 7, 13 e 15.
- **R5. Latenza NF-05.** Su CPU un modello da 0,3 B su circa 3.000–4.000 token può richiedere più secondi. Mitigazioni: thread configurabili, finestre, benchmark; ONNX o quantizzazione solo con decisione (D2). La concorrenza è 1: due anteprime simultanee si accodano.
- **R6. Unione che cambia il tipo delle entità delle regole.** Uno span del modello lungo che copre un CF ne cambierebbe il tipo e abbasserebbe la recall per tipo del CF. Mitigazione: D6, proposta A (lo span della regola resta intero).
- **R7. Falsi positivi del modello** su enti pubblici, città e parole comuni (cognomi come "Ferro", "Bianco"). Mitigazioni: decoy nel dev e nell'holdout, elenco `institution`, scarto delle città sole, floor di precision.
- **R8. Propagazione troppo larga.** Un cognome che è anche una parola comune ("Fabbri", "Ferro") propagato a tutte le occorrenze maschera parole comuni. Mitigazioni: minimo 4 caratteri, confini di parola, solo valori trovati con `score` sopra soglia; misurato dalla precision. Errore in favore della privacy.
- **R9. Collegamento sbagliato delle forme ridotte.** "Rossi" collegato alla persona sbagliata ripristinerebbe il nome sbagliato nella fase 5. Mitigazione: collegamento solo se l'abbinamento è unico, altrimenti pseudonimo proprio.
- **R10. Timeout e thread non interrompibili.** Un'inferenza oltre il timeout continua nel thread. Mitigazione: lo slot resta occupato fino alla fine, quindi le richieste successive ricevono `busy`, non si accumulano; il core (fase 5) avrà `ANON_TIMEOUT_S` maggiore di `ANON_ANALYZE_TIMEOUT_S`.
- **R11. Test di sicurezza nell'ambiente del core senza `torch`.** Se `main` importasse `torch`, il job `security` fallirebbe. Mitigazione: import tramite `importlib`, test dedicato; mai escludere file da `mypy` per aggirarlo.
- **R12. Avvio più lento.** Caricamento del modello e verifica degli hash all'avvio allungano il tempo fino a healthy (NF-07: 3 minuti). Misurato al passo 13; D15.
- **R13. Non determinismo tra macchine.** Piccole differenze numeriche tra host Windows, CI Linux e container possono spostare punteggi vicini alla soglia. Mitigazione: tolleranza di recall proposta in D4 per i soli tipi del modello; set fissi.

## Domande aperte / ADR necessarie

**ADR necessaria: 010 (bozza qui sotto).** Il piano non procede oltre il Passo 1 senza la sua accettazione e senza le decisioni D1–D4. Le altre domande vanno decise prima dell'approvazione dei passi 2–17.

- **D1. Modello (ADR 010).** Proposta: `rizzoaiacademy/rizzo-pii-0.3B` se il Passo 1 conferma che è il "rizzo-pii" del TRD, che la licenza MIT è nel repository alla revisione scelta, che ha `model.safetensors` e non richiede codice remoto, e che lo spike rispetta il budget D12. Altrimenti il miglior candidato B o C con licenza ammessa. GLiNER (D) solo con un'ulteriore decisione per il pacchetto `gliner`. L'owner conferma quale repository intendeva con "rizzo-pii".
- **D2. Runtime.** Proposta: PyTorch solo CPU come da TRD §2.2. ONNX Runtime (immagine più piccola, spesso più veloce su CPU) o la quantizzazione dinamica int8 solo se il passo 15 non rispetta il budget; in quel caso serve un'integrazione dell'ADR 010 e del TRD.
- **D3. Licenze transitive.** Se il Passo 1 conferma pacchetti come `certifi` (MPL-2.0), `tqdm` (MPL-2.0 AND MIT), `filelock` (Unlicense), `typing-extensions` (PSF), proposta: approvarli come librerie non modificate, come già fatto per OCRmyPDF; l'elenco esatto lo porta il Passo 1.
- **D4. Target e regole del gate.** NF-04 fissa solo le persone (≥ 97%) e la precisione (≥ 85%). Proposta:
  - PERSONA: recall ≥ 0.97 su dev e holdout;
  - SOCIETA e INDIRIZZO: recall ≥ 0.95 su dev e ≥ 0.90 su holdout (proposta del planner, non scritta nel PRD; da confermare dopo la prima misura, eventualmente aggiornando NF-04);
  - precision ≥ 0.85 per tipo su entrambi i set;
  - tolleranza di recall 0 per i tipi delle regole, 0.01 per i tipi del modello (R13);
  - se l'holdout resta sotto i floor, nessun abbassamento: decisione dell'owner con i numeri.
- **D5. Chi scrive il set tenuto da parte.** Proposta: un'invocazione separata dell'agente reviewer al passo 2, con la sola `LABELING.md`; l'implementer non apre i testi; in più il reviewer scrive un set nuovo a ogni giro di review, che dopo il giro entra nel corpus dev come regressione (come `review_cases.py` nel piano 005). Alternativa: l'owner scrive almeno una parte dell'holdout.
- **D6. Sovrapposizione modello/regole.** Proposta A: lo span della regola resta intero col suo tipo e lo span del modello si riduce alle parti esterne (proprietà: ogni carattere alfanumerico resta coperto); regola/regola invariata (unione); modello/modello unione. Alternativa B: unione pura per tutti (più semplice, ma può far scendere la recall per tipo di CF, P.IVA e IBAN e bloccare il gate).
- **D7. Cosa mascherare.** Proposta: tutte le persone fisiche (anche avvocati e giudici); tutti gli enti privati (anche banche, assicurazioni, studi); **non** enti pubblici, uffici giudiziari e città da sole; titoli fuori dallo span. Le città restano un quasi-identificatore coperto solo dall'anteprima (limite noto).
- **D8. Varianti e propagazione.** Proposta: chiavi normalizzate del passo 10; forme ridotte collegate solo se l'abbinamento è unico; nel mapping il valore della prima forma completa; propagazione dei valori trovati (almeno 4 caratteri) a tutte le occorrenze.
- **D9. `known_entities` già in questo piano.** Proposta: sì (validazione, riuso dei pseudonimi, numerazione senza collisioni, ricerca letterale nel testo), così la fase 5 trova F-14 già pronto lato anonymizer. `proposed_mapping` contiene tutti i pseudonimi usati nel testo, compresi quelli riusati.
- **D10. Readiness.** Proposta: `/health` diventa readiness (503 finché il modello non è pronto), senza nuove route; `depends_on: service_healthy` del core attende il modello. Alternativa: nuova route `/ready` e `/health` di sola liveness (cambia l'insieme delle route verificato dai test).
- **D11. Contratto d'errore e limiti.** Proposta: 413 `text_too_large` (60.000 caratteri: circa 2.000 parole di domanda più 6 brani da 800 token), 503 `model_unavailable` e `busy`, 504 `timeout` (20 s), 500 `analysis_failed`; campo `stub` rimosso; concorrenza 1.
- **D12. Budget e risorse.** Proposta: `p95` ≤ 4 s per `bench-2000` nel container con 4 thread sulla macchina di sviluppo; `mem_limit` 3 GB; `start_period` 120 s; immagine accettata fino a circa 3,5 GB. L'hardware di riferimento resta `[DA CONFERMARE]` (PRD §7): la misura sulla fascia base andrebbe fatta prima del pilota.
- **D13. Seguiti del piano 005.** Proposta: inclusi "ruolo generale", targhe con trattini, "Mte." e abbreviazioni di tre lettere, date notarili con numero a parole tra parentesi, "utenza" su luce, gas e acqua; tracciati e non inclusi B2, CF e IBAN spezzati, offset in code point (fase 5).
- **D14. Pesi sull'host e in CI.** Proposta: `eval-anon` scarica i pesi in `.cache/llw-models/` (ignorata da git) con `fetch_model.py` e gli stessi hash della build, usando la rete dell'host (non dei container); in CI si aggiunge `actions/cache@v4` (nuova action, da approvare) con chiave l'hash del lock. Alternativa: eseguire `eval-anon` dentro l'immagine con `eval/` montato in sola lettura (nessun download sull'host, ma serve Docker anche per l'eval e cambia il job CI).
- **D15. Verifica degli hash all'avvio.** Proposta: sì, se costa meno di 10 s (misura al passo 7); altrimenti solo in build e in `test_anonymizer_image.py`, visto che l'immagine è in sola lettura.
- **D16. Test con i pesi reali.** Proposta: cartella `services/anonymizer/tests_model/`, eseguita da `eval-anon` e dal job CI `eval-anon`, mai saltata (fallisce se i pesi mancano); `.\run.ps1 test` resta veloce e senza pesi.
- **D17. Regole di supporto per PERSONA, SOCIETA e INDIRIZZO.** Il TRD §2.2 elenca per le regole solo i tipi strutturati. Proposta: aggiungere regole con contesto forte (titoli, forme giuridiche, toponimo + civico) come rete di sicurezza del modello e per l'intero indirizzo con CAP e città, che i modelli spesso spezzano. È un chiarimento del punto 1 del TRD §2.2 da riportare nell'ADR 010, non una nuova architettura.

### Bozza ADR 010 (da `docs/adr/_template.md`)

```markdown
# 010 — Modello NER dell'anonymizer: identità, revisione, runtime e distribuzione dei pesi

Stato: Proposta
Data: AAAA-MM-GG

## Contesto

Il TRD §2.2 prevede un "modello PII `rizzo-pii`" con revisione fissata e pesi nell'immagine verificati con hash, su PyTorch solo CPU. `docs/licenses.md` indica `rizzoaiacademy/rizzo-pii-0.3B` (MIT nella model card) ma l'identità non è verificata. Servono persone, società e indirizzi in italiano (PRD F-10) con recall persone ≥ 97% (NF-04) e anteprima < 5 s per 2.000 parole su CPU (NF-05). L'anonymizer non ha egress a runtime (INV-2).

Fatti verificati al Passo 1 del piano 006: <tabella dei candidati: repository, licenza (card e LICENSE), revisione, file e SHA-256, etichette, parametri, MB, tempi su CPU, RAM, recall/precision sul corpus dev>.

## Decisione

1. Modello: `<repo>` alla revisione `<sha a 40 caratteri>`, licenza `<licenza>`; mappa delle etichette `<…>`.
2. Runtime: PyTorch `<versione>` solo CPU dall'indice `download.pytorch.org/whl/cpu`, transformers `<versione>`; `trust_remote_code=False`, solo safetensors.
3. Distribuzione: `services/anonymizer/model.lock.json` con revisione e SHA-256 per file; download solo nello stage di build (`fetch_model.py`), sull'host per `eval-anon` e in CI; a runtime `HF_HUB_OFFLINE=1` e `TRANSFORMERS_OFFLINE=1`.
4. Pipeline: regole (comprese quelle di supporto per titoli, forme giuridiche e indirizzi) + modello, unione con priorità degli span delle regole, propagazione, normalizzazione delle varianti; `/analyze` 200 solo con entrambe le parti riuscite.
5. Readiness: `/health` risponde 200 solo con il modello caricato.

## Alternative considerate

- Altri modelli NER italiani (`<candidati B/C>`): <motivo>.
- GLiNER: dipendenza in più (`gliner`), <motivo>.
- ONNX Runtime o quantizzazione int8: immagine più piccola e inferenza più veloce, ma si discosta dal TRD; da riconsiderare se NF-05 non è rispettato.
- Pesi scaricati a runtime o con `models-pull`: scartato, l'anonymizer non deve avere egress (INV-2) e i pesi devono essere verificati in build.
- Modelli con licenza non commerciale o share-alike: esclusi (NF-10).

## Conseguenze

- Immagine dell'anonymizer di circa <X> GB; `mem_limit` <Y>; avvio fino a healthy <Z> s.
- Nuove dipendenze e licenze in `docs/licenses.md`; eventuali eccezioni approvate: <…>.
- Aggiornare il modello significa cambiare `model.lock.json`, rifare la build e rieseguire `eval-anon` (dev e holdout) senza cali di recall.
- TRD §2.2 aggiornato con il nome esatto del modello, `/health` come readiness e i codici d'errore di `/analyze`.

## Invarianti/requisiti toccati

INV-1 (200 solo con pipeline completa), INV-2 (nessun download a runtime), INV-4, INV-5, INV-6 (pesi fissati per revisione e hash); F-10, F-14, F-17, NF-04, NF-05, NF-07, NF-10; TRD §2.2.
```

## Log di implementazione

(compilato dall'implementer)

### Esito del Passo 1 (2026-11-10)

- Decisioni dell'owner registrate e piano APPROVATO (commit 53a8698). Il candidato A e' stato verificato sull'API pubblica di Hugging Face: revisione `d4f989333bcda1fcb188785a12937b0f52b52580`, MIT solo da metadati e README (nessun LICENSE), 5 file utili con SHA-256 (vedi ADR 010), `max_position_embeddings` 8192, 45 etichette BIO, nessun `auto_map`.
- Spike su CPU (venv fuori dal repository, pesi in `.cache/llw-models/`, ignorata da git; `.gitignore` aggiornato nel passo 1, in anticipo sul passo 7): PERSONA recall 0,931 (precision 0,998), SOCIETA 1,000, INDIRIZZO 1,000 sul solo corpus dev, senza tuning; mancati PERSONA concentrati nei documenti email; `bench-2000` mediana 5,0 s a 4 thread (4,0 s a 8, 3,4 s a 16), RAM di picco circa 2,0 GB, caricamento 2,7 s (30,6 s a freddo).
- Deviazioni dall'atteso: (1) `certifi` non e' tra le dipendenze; (2) `filelock` e' MIT; (3) `regex` (Apache-2.0 AND CNRI-Python) e' nuova e va approvata; (4) il budget D12 (p95 <= 4 s a 4 thread) non e' rispettato sull'host: riesaminare al passo 15.
- Nessun codice di servizio toccato.
- `regex` approvata dall'owner il 2026-11-10 (D3 esteso); `docs/licenses.md` aggiornato.

### Passo 2 (commit 118dc45)

- Autore: agente indipendente, separato dall'implementer. 47 documenti; PERSONA 234, SOCIETA 86, INDIRIZZO 87; tipi delle regole tra 21 e 36 ciascuno; 213 decoy (31 institution, 40 place). Digest `3d2a21dd65bd78fe19ba96cfd4fa09c5e8c558d4a091c4906f4b099deeb84f9a`. Varianti nuove: SOCIETA `uppercase`; INDIRIZZO `uppercase`, `abbreviated`, `rural`, `foreign`; PERSONA senza `initials` (non misurabile sul set tenuto da parte).
- L'implementer non ha aperto i testi ne' i valori del set; usa solo le metriche aggregate di eval-anon.


### Passo 3 (eval: dev e holdout, per variante, baseline v2)

- `cli.run` valuta dev e holdout con tabelle separate (`--set dev|holdout|all`), `EVAL_TYPES` include PERSONA, SOCIETA e INDIRIZZO (non in gate), `per_variant` in `metrics.Report`, baseline schema 2 con sezioni `dev` e `holdout` (migrazione dello schema 1 a sezione `dev`), `thresholds.json` schema 2 con `holdout_digest` (la costante di `test_holdout.py` e' stata tolta: il test legge il digest da `thresholds.json`), controllo `holdout_digest` con exit 1 "set tenuto da parte modificato". Per l'holdout non si stampano ne' si scrivono posizioni di mancati o falsi positivi, solo aggregati. Stabilita dei pseudonimi con chiavi per PERSONA, SOCIETA e INDIRIZZO.
- Verifiche: `pytest eval/anonymization/tests` 59 passati; ruff e mypy puliti sui file toccati; `run_eval.py` exit 0.
- **Esito da portare all'owner (D4):** sull'holdout le regole hanno recall IBAN 0,913 e PIVA 0,952 (sotto il minimo 0,99 di NF-04); CF 1,000. Non si interviene sulle regole a partire dall'holdout (regola di indipendenza). Per non bloccare il lavoro il minimo 0,99 e' attivo sul dev (CF, PIVA, IBAN) e sull'holdout solo per CF; PIVA e IBAN sull'holdout restano in gate come non-regressione (baseline) in attesa della decisione dell'owner.
- Nota: un `ruff format` lanciato senza la configurazione del progetto aveva riformattato file non toccati; ripristinati da HEAD prima del commit.

### Pausa 2026-11-10: completato fino al passo 3; prossimo passo 4 (corpus dev esteso)

Richiesta dall'owner. Passi 4-17 non iniziati. Stack non toccato.

### Decisione dell'owner su D4 (2026-11-13)

Scelta: proseguire **e** correggere le regole. Il gate provvisorio resta finché lavorano i passi 4–17 (PIVA e IBAN sull'holdout solo come non-regressione; minimo 0,99 sul dev e su CF dell'holdout). In parallelo:

- **Set sonda (probe)** in `eval/anonymization/probe/` (`corpus/*.txt` + `probe_entities.json`, stesso schema e stesse convenzioni di `LABELING.md`). Lo scrive un agente indipendente che non vede il codice delle regole né l'holdout. Contiene IBAN, PIVA, telefoni e date di nascita numeriche in formati vari, più decoy. Il set sonda **fa parte del dev**: l'implementer lo può aprire e usare per correggere le regole.
- **Passo 5 esteso**: oltre ai seguiti del piano 005, l'implementer corregge le regole di IBAN, PIVA, TELEFONO e DATA_NASCITA (numerica) a partire dagli errori sul set sonda. `eval-anon` valuta il set sonda (aggregato con il dev o in una tabella a parte) e applica i floor del dev.
- **Passo 14**: il minimo 0,99 torna attivo su PIVA e IBAN anche sull'holdout. Se l'holdout resta sotto, i floor **non** si abbassano: l'implementer si ferma e porta all'owner le metriche aggregate.
- Regola di indipendenza invariata: mai aprire `eval/anonymization/holdout/` né leggerne i valori; dall'holdout solo metriche aggregate.

### Passo 4 (corpus dev esteso)

- Nuovo tipo di documento `varianti` (30 documenti, `build_variante` in `templates.py`): persone in forma completa (titoli maschili, femminili e composti "Avv. Prof.", ordine invertito, cognome maiuscolo) e ridotta ("M. Rossi", "Rossi M.", cognome da solo, titolo + cognome); cognomi con particelle e apostrofi, cognomi e nomi accentati; ditte individuali, studi legali e associati, "& C. S.n.c.", S.r.l.s., soc. coop., S.c.a.r.l., S.s.; indirizzi abbreviati (V.le, P.zza, C.so, P.le, Str.), rurali (Loc., Fraz., Contrada, C.da) e con "snc"; decoy `institution` e `place`. I nuovi vocaboli stanno in tuple separate di `vocab.py`, cosi i 123 documenti esistenti non cambiano (solo `edge-cases` riceve la sezione 10).
- Etichette secondo `LABELING.md`: "M. Rossi" e il cognome da solo sono `plain`, "Rossi M." e' `inverted`, titolo + cognome e' `title`; le quote del 10% su forme abbreviate e cognome da solo sono verificate dalla forma del valore (`test_generator.py`). Misure: PERSONA 827 (prima 435), SOCIETA 235, INDIRIZZO 248; decoy `institution` e `place` >= 40 ciascuno.
- `edge_cases.py`: frasi dei seguiti del piano 005 ("numero X del ruolo generale", "n. X del ruolo generale", targhe con trattini e un codice prodotto con trattini come decoy, "Mte." e "Sta." nel luogo di nascita, "12 (dodici) maggio 1968", "utenza elettrica POD n." e "utenza gas PDR n." come decoy, un telefono con "tel." subito dopo).
- `test_holdout.py`: il controllo "nessun nome del generatore nell'holdout" comprende anche le nuove tuple (rafforzamento). Una prima scelta di cognomi con particella e accentati falliva quel controllo: sostituita con cognomi diversi senza guardare quale collidesse (nessun valore dell'holdout letto).
- Baseline dev riscritta (corpus cambiato). Cali sui tipi delle regole dovuti **solo** alle nuove frasi della sezione 10 di `edge-cases` (i documenti esistenti non cambiano): DATA_NASCITA 109/112 (0,9732), RG 109/111 (0,9820), TARGA 98/100 (0,98); TELEFONO 2 FP sui decoy "utenza ... n." (precision 0,9898). CF, PIVA, IBAN, EMAIL 1,000. Da recuperare al passo 5.
- Verifiche: `generate.py --check` ok (154 file); `pytest eval/anonymization/tests` 62 passati; ruff, format e mypy puliti su `eval/anonymization` e `benchmarks`; `.\run.ps1 eval-anon` exit 0.

### Passo 5 (seguiti del piano 005 e correzioni dal set sonda, D4)

- `eval-anon` valuta il set sonda come terzo set `probe` (tabella a parte, lato dev: posizioni dei mancati stampate, stabilita verificata, sezione propria in `baseline.json` e in `thresholds.json` con gli stessi floor, precision e tolleranza del dev). Tipi in gate sul probe: CF, PIVA, IBAN, EMAIL, TELEFONO, DATA_NASCITA. RG e TARGA non sono in gate sul probe: TARGA ha support 0 e RG support 1 con un'etichetta discutibile (sotto).
- Recall sul probe prima/dopo (solo regole): IBAN 0,9623 -> 1,0000 (53); PIVA 0,8039 -> 1,0000 (51); TELEFONO 0,8354 -> 1,0000 (79), precision 0,9296 -> 1,0000; DATA_NASCITA 0,6512 -> 1,0000 (43). Nessun decoy del probe mascherato dai quattro tipi (FP 0). CF ed EMAIL 1,0000 invariati.
- Correzioni (nessun dato del probe modificato):
  - PIVA: prefisso "IT" o parola chiave attaccati ("VAT IT…", "P.IVA7800…"); parola chiave "I.V.A." e "VAT"; 11 cifre a gruppi separati da spazi o spezzate da un a capo (anche con trattino), con checksum valido: con parola chiave (anche intestazione di colonna) sempre, senza parola chiave solo su una riga e se non iniziano con 0 o 3; si prendono i primi gruppi che fanno 11 cifre ("… 02\n10) Fornitore").
  - IBAN: a capo (anche con trattino) in qualunque posizione; IBAN esteri con checksum errato mascherati vicino a una parola bancaria (D1 = A, punteggio 0,6). Restano esclusi gli spazi fuori dai gruppi di quattro (D13).
  - TELEFONO: a capo dentro il numero solo con parola chiave; parole chiave `telefonato`, `abit.`, `phone`, `office`, `portable`, "al/dal numero", "risponde al"; intestazione di colonna "Telefono"; un numero subito dopo un telefono accettato (entro 30 caratteri, stessa frase) eredita la parola chiave; finestra di 40 caratteri per i numeri esteri; etichette `matricola`, `protocollo`, `POD`, `PDR`, `contatore`, `codice`, `IMEI`, `seriale` escludono il numero se stanno dopo l'ultima parola chiave; date ("30/10/2026 17") e numeri con anno ("0033/2026") non sono telefoni; "utenza" seguita entro 20 caratteri da elettrica, gas, luce, acqua, POD, PDR non e' parola chiave (D13).
  - DATA_NASCITA: a capo con trattino non chiude la frase; `born`, `compleanno`; "n." subito prima della data salvo numeri di documento ("fattura n.", "prot. n.", …); colonna di tabella o CSV con intestazione di nascita (nuovo modulo `rules/tables.py`, scansione lineare con limiti di righe e lunghezza); "Mte.", "Sta.", "Sto.", "Bgo." non chiudono il contesto; "12 (dodici) maggio 1968".
  - RG: "numero X del ruolo generale" e "n. X del ruolo generale" (sigla dopo il numero preceduta da "del", finestra 24). TARGA: "AB-123-CD", mai dentro codici con altri trattini.
- **Etichetta del probe da confermare (non modificata):** in `probe-007` "DECRETO INGIUNTIVO N. 2210/2026" e' un decoy `sentence_number`, mentre la regola RG del piano 005 (D3) e il corpus dev (`edge-cases`, "D.I. n. 567/2025") trattano il numero del decreto ingiuntivo come RG. La regola resta com'e' (falso positivo prudente). Domanda per l'owner: il numero di un decreto ingiuntivo e' un RG da mascherare o un numero di provvedimento da lasciare in chiaro?
- Dev dopo le correzioni: tutti i tipi delle regole 1,0000 di recall e precision (DATA_NASCITA 112, RG 111, TARGA 100, TELEFONO 195 senza FP). Holdout (solo aggregati, nessuna correzione basata sull'holdout): PIVA 0,9524 -> 1,0000; IBAN 0,9130 -> 0,9565 (22/23, ancora sotto 0,99); DATA_NASCITA 0,8333 -> 0,9444; TELEFONO 0,7742 -> 0,9032; CF, EMAIL 1,0000; RG 0,9524; TARGA 0,9524 invariati.
- `test_redos.py` invariato e verde; i nuovi contesti hanno un test di velocita a parte (`test_rules_followups.py`, input patologici di 100.000 caratteri < 2 s). Benchmark regole: mediana 3,47 ms, p95 3,61 ms (prima 2,71/2,91).
- Verifiche: `pytest` anonymizer 126 passati; `pytest eval/anonymization/tests` 63 passati; ruff, format, mypy puliti; `run_eval.py` exit 0 (baseline aggiornata con la sezione `probe`; la sezione dev ha lo stesso digest e nessun calo).

### Passo 6 (PyTorch solo CPU e transformers)

- `pyproject.toml`: `torch==2.15.0`, `transformers==5.22.2`; indice esplicito `pytorch-cpu` e `tool.uv.sources`. `uv lock` risolve 58 pacchetti; nessun `nvidia-*`, `triton` o `cuda*`; `torch` ha due voci nel lock dallo stesso indice CPU (`2.15.0` per macOS, `2.15.0+cpu` per Linux e Windows). Nessun override mypy necessario in questo passo (transformers non e' ancora importato).
- Deviazioni dall'inventario del Passo 1: `typer` 0.29.1 (era 0.29.0, MIT) e `markdown-it-py` 4.3.0 (gia' presente); nuovo `httpx2-jsfetch` 1.0 (BSD-3-Clause, solo `sys_platform == emscripten`, mai installato): aggiunto a `docs/licenses.md`. Nessuna licenza fuori elenco.
- `tests/security/test_dependency_pins.py` (nuovo, statico): torch solo dall'indice CPU; le wheel sono servite da `download-r2.pytorch.org/whl/cpu/` (CDN dello stesso indice), accettato insieme a `download.pytorch.org/whl/cpu/`, e nessuna wheel `+cu`; nessun pacchetto GPU; ogni artefatto con hash sha256; torch e transformers fissati con `==`.
- Verifiche: `uv lock --check` ok; `uv sync --locked` ok; `torch.version.cuda is None` (exit 0, `2.15.0+cpu`); `test_dependency_pins.py` 4 passati; `.\run.ps1 test` verde (core 114, anonymizer 126).

### Passo 7 (lock dei pesi, `fetch_model.py`, stage di build)

- `services/anonymizer/model.lock.json`: repository, revisione a 40 caratteri, licenza, 5 file con dimensione e SHA-256 (gli stessi dell'ADR 010), mappa delle etichette (FULLNAME -> PERSONA, ORG -> SOCIETA, STREET e BUILDINGNUM -> INDIRIZZO, tutto il resto `null`), `address_context` (ZIPCODE, CITY, PROVINCE: uniti a un indirizzo contiguo, altrimenti scartati, D7), `max_length` 1024, `stride` 128 (i valori dello spike).
- Deviazione di struttura: la logica stdlib (validazione del lock, hash, download con file `.partial` e rinomina) sta in `llw_anonymizer/weights.py`, cosi il backend NER verifica gli hash con la stessa funzione (D15); `scripts/fetch_model.py` e' la riga di comando (solo stdlib) che la importa. Lo stage `weights` copia `model.lock.json`, `scripts/fetch_model.py`, `llw_anonymizer/__init__.py` e `llw_anonymizer/weights.py`.
- Dockerfile: stage `weights` dalla stessa base fissata; lo stage finale copia `/model` in `/app/model` (root, file 0644, cartella 0755), `model.lock.json` e `scripts/fetch_model.py`, e imposta `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, `HF_HOME=/tmp/hf`, `TOKENIZERS_PARALLELISM=false`, `ANON_MODEL_DIR=/app/model`. `.dockerignore`: `tests_model`, `.cache`.
- `.cache/llw-models/rizzo-pii-0.3B-d4f9893` (cartella dello spike) rinominata in `.cache/llw-models/current`: `fetch_model.py --dest ../../.cache/llw-models/current` -> "Pesi pronti (5 file, scaricati 0)" in 1,9 s, verifica degli hash compresa (D15: < 10 s, quindi verifica anche all'avvio).
- Docker Desktop era spento: avviato dall'implementer (lo stack dell'owner e' ripartito da solo, nessun container fermato o volume toccato). `docker compose build anonymizer`: 2 min 40 s. `docker image inspect llw-anonymizer:local --format "{{.Size}}"` = 4.174.604.206 byte, ma con lo store containerd il valore somma contenuto compresso (1,52 GB) e scompattato: il contenuto reale e' circa 2,65 GB (venv 1,2 GB di cui torch 809 MB, pesi 1,2 GB, base circa 0,15 GB), entro i 3,5 GB di D12. Nel container, senza rete: `fetch_model.py --verify-only --dest /app/model` -> 0; `torch.version.cuda` None; l'utente 10001 non puo scrivere in `/app/model`.
- Test: `test_fetch_model.py` (17: hash giusto, hash errato e file piu grande senza residui, `.bin`/`.pt`/`.pkl`/`.py` rifiutati, revisione corta, percorsi `..`/assoluti/`C:`/backslash, `--verify-only` su file alterato e senza download, `--dest` obbligatorio, lock del repository valido); `test_dependency_pins.py` esteso (lock con revisione a 40 e sha256 a 64 caratteri, estensioni ammesse, Dockerfile con `model.lock.json`, `fetch_model.py --dest /model`, variabili offline, senza `latest`). `check_image_pins.py` exit 0.

### Passo 8 (backend NER, senza endpoint)

- `ner/__init__.py` (`NerError` senza messaggio, `NerBackend` Protocol), `ner/labels.py` (`LabelMap` dal lock: solo PERSONA, SOCIETA, INDIRIZZO ammessi; `split_label`), `ner/windows.py` (`plan_windows`, `merge`: il token prende la predizione della finestra in cui e' piu' lontano dal bordo; i bordi del testo non contano come bordi), `ner/postprocess.py` (aggregazione BIO, taglio di spazi e punteggiatura esterna, estensione alle parole intere, punto delle abbreviazioni incluso quando l'ultima parola e' di 1-2 caratteri o contiene un punto ("S.r.l.", "Rossi M."), unione dei pezzi adiacenti dello stesso tipo, indirizzi uniti a CAP/citta'/provincia contigui e citta' da sole scartate, titoli tolti dalle persone, enti pubblici e uffici giudiziari tolti dalle societa', soglia per tipo 0,5 provvisoria), `ner/hf_backend.py` (unico modulo con `torch` e `transformers`, importati dentro `load`; verifica degli hash con `weights.verify_dir` prima del caricamento; `local_files_only`, `use_safetensors=True`, `trust_remote_code=False`, `model.eval()`, `torch.set_num_threads`, `torch.inference_mode()`; ogni eccezione -> `NerError()` `from None`; log di transformers a livello error, nessun `logging` o `print` nel package).
- Deviazione: `mypy --strict` richiede due `# type: ignore[no-untyped-call]` sulle funzioni di configurazione del logging di transformers (non tipizzate); nessun override `ignore_missing_imports` necessario.
- `tests_model/` (con `__init__.py` per evitare il nome duplicato `conftest` in mypy): caricamento con `socket.connect`, `connect_ex` e `create_connection` bloccati per tutta la sessione; persone, societa' e indirizzo su una frase sintetica; solo tipi del modello; testo lungo (finestre) con offset validi ed emoji; determinismo; testo vuoto; `config.json` alterato in una copia (hard link per gli altri file, mai scrittura nella cache condivisa) -> `NerError` con `str()` vuoto e `__cause__` nullo; cartella mancante -> `NerError`. 8 passati in 16 s; caricamento del modello circa 11 s a freddo.
- Test unit: `test_ner_windows.py` (11) e `test_ner_postprocess.py` (13), compresi entita' a cavallo di due finestre e offset fuori dal BMP.
- Verifiche: `pytest` anonymizer 167 passati; `pytest tests_model` 8 passati; ruff, format, mypy (43 file) puliti; `.\run.ps1 test` verde; test di sicurezza statici 109 passati.

### Passo 9 (regole di supporto per PERSONA, SOCIETA e INDIRIZZO, D17)

- `rules/names.py` (titolo + 1-4 parole maiuscole o iniziali, particelle e apostrofi; secondo titolo facoltativo "Avv. Prof."; il nome si ferma su articoli e parole d'ufficio come "Stato", "Pace", "Presidente"; titolo fuori dallo span; 0,8), `rules/companies.py` (1-6 parole + forma giuridica nello span, comprese S.r.l.s., soc. coop., S.c.a.r.l., S.s., "& C."; "Vega S.p.A. e Nova S.a.s." diventa due societa'; parole iniziali di frase tolte; 0,85), `rules/addresses.py` (toponimo + nome + civico obbligatorio, con "n.", barra, lettera, "snc", "km"; scala/interno/piano; CAP, citta' e "(XX)" contigui; mai una citta' da sola; 0,9). `overlap.PRIORITY` con PERSONA, SOCIETA, INDIRIZZO in coda.
- Deviazione 1 (perimetro): `companies.py` riconosce anche "Ditta individuale ..." e "Studio Legale/Associato/... <nomi>", che `LABELING.md` conta come SOCIETA ma non hanno forma giuridica.
- Deviazione 2 (ordine dei passi): aggiungere PERSONA alle regole faceva fallire il controllo di stabilita' di `eval-anon` ("Rinaldi Paola" e "Paola Rinaldi" con due pseudonimi). Per non lasciare il passo rosso, le sole chiavi di normalizzazione del passo 10 (`names.person_key`, `company_key`, `address_key`, piu' `is_reduced_person` e `link_reduced` non ancora usate) e il loro uso in `pseudonymize.normalize` sono anticipati qui; il collegamento delle forme ridotte, `known_entities` e la pipeline restano al passo 10.
- Deviazione 3 (eval): `run_eval.stability` ora esclude le forme ridotte di PERSONA (cognome da solo o con iniziale), come prescritto dal passo 3 ma non ancora implementato; la chiave indipendente di INDIRIZZO espande i toponimi abbreviati ("C.da" = "Contrada", D8), altrimenti due grafie dello stesso indirizzo risultavano "valori diversi con lo stesso pseudonimo".
- Correzioni di etichette del dev (testi invariati, `generate.py --check` verde): le firme "Studio Legale <nome>" delle email del piano 005 erano etichettate PERSONA sul solo nome; secondo `LABELING.md` (D7) sono SOCIETA con tutto lo span (nuovo `Writer.law_firm`, stesse estrazioni casuali). In `review_cases.py` etichettate la persona, la societa' e l'indirizzo che il piano 005 lasciava senza etichetta. Effetto: PERSONA dev 827 -> 798, SOCIETA 235 -> 266, INDIRIZZO 248 -> 249.
- `test_rules_contact.py`: l'asserzione `_found("via Roma 12, 00100 Roma") == []` (intento: "non e' un telefono") ora vale `[("INDIRIZZO", "via Roma 12, 00100 Roma", 0.9)]`: piu' stringente (uscita esatta), non indebolita. `test_redos.py`: 7 nuovi input patologici (titoli, "Avv. Mario", "via ", "Via Roma", forme giuridiche, "Alfa Beta & C.", parole maiuscole), tutti sotto 0,15 s.
- Misure (solo regole, nessun modello): dev PERSONA 0,4599 (precision 1,0), SOCIETA 1,0, INDIRIZZO 1,0 (il dev nasce dallo stesso lavoro delle regole: sovrastima); probe PERSONA 0,1951, SOCIETA 0,6786, INDIRIZZO 0,76; holdout (aggregati) PERSONA 0,3077 (precision 0,9747), SOCIETA 0,5581 (0,9683), INDIRIZZO 0,7241 (1,0). Tipi delle regole invariati su tutti i set.
- Verifiche: `pytest` anonymizer 192 passati; ruff, format, mypy puliti; `.\run.ps1 eval-anon` exit 0 (baseline dev riscritta per il cambio di etichette, nessun calo dei tipi in gate); test di sicurezza statici 109 passati; `.\run.ps1 test` verde.

### Passo 10 (unione modello + regole, propagazione, varianti, `known_entities`)

- `Span.source` (`"rule"` di default, `"model"` dal backend). `overlap.resolve(spans, text=None)`: regola/regola e modello/modello unione con il tipo del vincitore (piano 005 invariato per le sole regole); modello/regola: la regola resta intera, il modello tiene solo le parti esterne, scartate quelle senza lettere o cifre (D6, proposta A).
- `pipeline.analyze(text, known, backend)`: regole, modello (span fuori dal testo -> errore), occorrenze letterali delle `known_entities` (maiuscole, spazi flessibili, confini di parola; span `rule` con score 1,0), `resolve`, propagazione dei valori PERSONA/SOCIETA/INDIRIZZO di almeno 4 caratteri, `resolve`, `pseudonymize`; ogni eccezione -> `AnalysisError()` senza messaggio ne' causa. `AnalysisResult` con `repr` senza valori e `model_ms`.
- `names.py`: collegamento delle forme ridotte solo se compatibile con un'unica persona completa (nel testo o nelle note), altrimenti pseudonimo proprio; una forma ridotta che e' essa stessa una `known_entity` riusa il suo pseudonimo; societa' senza forma giuridica collegata solo se unica. `pseudonymize(text, spans, known=())`: pseudonimi noti riusati, numerazione dal massimo tra testo e note, `proposed_mapping` con ogni pseudonimo una volta e il valore della prima forma completa (per le note il valore noto).
- `models.KnownEntity`: `type` e' `EntityType`, `pseudonym` `[<TIPO>_<n>]` dello stesso tipo, valore 1-300 caratteri, al massimo 1.000 voci; altrimenti 422 (il gestore 422 esistente non fa eco).
- Test adeguati al nuovo contratto (nessun indebolimento): in `test_analyze_contract.py::test_repr_does_not_contain_text` e in `tests/security/test_logs_no_pii.py::test_anonymizer_logs_contain_no_marker` la `known_entity` "valida" usava `type="PERSON"` e `pseudonym="P1"`, ora rifiutati: sostituiti con `PERSONA` e `[PERSONA_1]`, stesso scopo (richiesta valida; nessun marker nei log e nel repr).
- Test nuovi: `test_pipeline.py` (11: varianti "Mario Rossi", "ROSSI MARIO", "Avv. Mario Rossi", "Rossi Mario", "M. Rossi" -> un solo pseudonimo con valore "Mario Rossi"; "M. Rossi" con "Mario Rossi" e "Marco Rossi" -> pseudonimo proprio; CF dentro uno span del modello resta CF; propagazione del secondo "Bianchi Luca"; valori corti non propagati; regole e modello chiamati; errori del backend, delle regole e span fuori dal testo -> `AnalysisError` vuota; `repr` senza valori), `test_known_entities.py` (9: `[PERSONA_3]` riusato e nuovo nome `[PERSONA_4]`, ricerca senza maiuscole e con spazi, confini di parola, forma ridotta collegata a una nota, numerazione, validazione, limite di 1.000, pseudonimo incoerente), `test_overlap.py` (+4, proprieta' su 2.000 combinazioni miste: ogni carattere alfanumerico resta coperto, nessuna sovrapposizione, idempotenza, indipendenza dall'ordine, copertura delle regole identica), `test_names.py` (+3 sul collegamento), `test_pseudonymize.py` (+3).
- Verifiche: `pytest` anonymizer 222 passati; ruff, format, mypy (52 file) puliti; `.\run.ps1 eval-anon` exit 0 (stabilita' compresa); test di sicurezza statici 109 passati; mypy del core su `tests/security` pulito; `.\run.ps1 test` verde.

### Passo 11 (`/analyze` operativo, fail-closed e readiness)

- `settings.py` (stdlib): `ANON_MODEL_DIR` (default `/app/model`), `ANON_NUM_THREADS` (4, 1-64), `ANON_ANALYZE_TIMEOUT_S` (20, 1-600), `ANON_MAX_CHARS` (60.000, 100-1.000.000), `ANON_CONCURRENCY` (1, 1-8); valore non valido -> `SettingsError` (messaggio con il solo nome della variabile) e `create_app()` non parte. Nessuna variabile che disattivi il modello.
- `main.create_app(settings=None, backend_loader=None, load_in_background=True)`: loader di default `importlib.import_module("llw_anonymizer.ner.hf_backend").load`; stato `loading` -> `ready` | `failed`, caricamento nel lifespan in un thread; `/health` 200 `{"status":"ok"}` solo con modello pronto, altrimenti 503 `starting`/`unavailable` (il core interroga gia' `/health` e accetta solo 200: nessuna modifica). `/analyze`: 413 `text_too_large`, 503 `model_unavailable`, 503 `busy` (slot non ottenuto entro il timeout), 504 `timeout` (il thread tiene lo slot fino alla fine: semaforo di thread rilasciato da una callback del future), 500 `analysis_failed` (qualunque eccezione), controllo finale anti-fuga, 200 con `AnalyzeResponse`. `ErrorResponse` = `{"error": str}` (campo `stub` tolto).
- Deviazione: il controllo anti-fuga cerca ogni valore del mapping (almeno 4 caratteri, senza maiuscole, spazi flessibili) come **parola intera** nel testo pseudonimizzato, non come sottostringa: con la sottostringa "Rossi" farebbe fallire ogni testo che contiene "Rossini".
- Log: `analyze_done` (request_id, `counts` per tipo, `count` dei caratteri, `duration_ms`, `model_ms`), `analyze_failed` (request_id, codice in `outcome`, `error_type` col nome della classe), `model_loaded` / `model_load_failed` (durata, nome della classe). `logging_json.ALLOWED_FIELDS` + `counts`, `model_ms` (solo numeri).
- Sostituzione dei test della 501 in `tests/security/test_fail_closed.py` (nessuno tolto):
  - "`/analyze` con entita' valide -> 501" -> "backend di default senza torch/pesi -> 503 `model_unavailable`", "backend che solleva -> 500", "backend lento -> 504", "span fuori dal testo -> 500", "regole che sollevano (monkeypatch) -> 500", "controllo anti-fuga violato (backend che copre solo la prima occorrenza e propagazione disattivata) -> 500"; in ogni caso nessun valore nel corpo;
  - "nessuna variabile d'ambiente abilita `/analyze`" -> resta, con `ANON_RULES_ONLY`, `ANONYMIZER_MODE`, `ENABLE_ANALYZE`, `ANON_DISABLE_MODEL` e tre app (backend in errore, nessun backend, loader di default): sempre != 200;
  - "`main.py` non importa regole e pseudonimizzatore" -> "200 solo se nella stessa richiesta sono stati chiamati sia `rules.detect` sia `backend.predict`" (spie) e "`import llw_anonymizer.main` non carica `torch` ne' `transformers`" (sottoprocesso; ripetuto nell'ambiente dell'anonymizer, dove torch e' installato);
  - "route `{"/health","/analyze"}`" invariato.
- `services/anonymizer/tests`: `fakes.py` (backend finti e `make_app`), `test_analyze_endpoint.py` (10: contratto completo, `known_entities`, 413, 503, 500 senza valori, span fuori dal testo, 504 e poi `busy` finche' il thread non finisce, due richieste in coda su uno slot, anti-fuga, import senza torch), `test_settings.py` (12), `test_health.py` (4: 200 pronto, 503 `unavailable`, 503 `starting` e `/analyze` 503 durante il caricamento, 503 senza lifespan), `test_analyze_contract.py` ("501 stub" -> 200 col contratto completo con backend finto; "testo pieno di entita' -> 501" -> 503 senza modello; 422 senza eco invariato; nuovo 422 senza eco per `known_entities` con tipo non valido; OpenAPI con 413/500/503/504).
- `tests/security/test_logs_no_pii.py` asserisce ancora la 501 e `analyze_rejected` (2 test rossi): il passo 12 del piano li sostituisce; qui non vengono toccati.
- Verifiche: `pytest` anonymizer 247 passati; `test_fail_closed.py` 13 passati; mypy del core su `tests/security` pulito; ruff, format, mypy anonymizer (56 file) puliti; `.\run.ps1 test` verde.

### Passo 12 (INV-4 e INV-5 con il modello)

- Ripresa dopo un'interruzione (errore di autenticazione dell'API): verificato che la riscrittura di `test_analyze_contract.py` (casi 501 -> backend finto/nessun backend) e' gia' nel commit del passo 11 (`c9930ef`); nessun commit di seguito necessario.
- `test_mapping_leak.py`: `repr`/`str`/`format` senza valori anche per `KnownEntity`, `Span` con `source="model"`, `AnalysisResult` e il suo mapping; `AnalysisError` (backend che solleva un'eccezione con un valore nel messaggio) e `NerError` (caricamento da cartella mancante, importato con `importlib` come fa `main.py`, perche' l'ambiente del core non ha torch e mypy non deve seguirlo) con `str()` vuoto, `__cause__` nullo e `__suppress_context__` vero; controllo AST esteso a `ner/*.py`, `names.py`, `pipeline.py`, `weights.py` (oltre a `rules/*.py` e `pseudonymize.py`, 22 moduli).
- `test_logs_no_pii.py`: i casi `analyze_rejected` (501) diventano `analyze_done` (backend finto, 200) e `analyze_failed` (backend in errore, 500); `_drive` puo' usare il lifespan (il modello finto si carica li'); `_check` controlla anche i corpi 413/503/504; nel 200 i valori compaiono solo in `proposed_mapping`, mai nel `pseudonymized_text` ne' in `entities`. Nota tecnica: `create_app` reimposta gli handler del logger root, quindi l'handler di cattura si aggancia dopo ogni `create_app`. Test runtime: si cerca `analyze_done` al posto di `analyze_rejected`; il commento sulla 501 di wget e' aggiornato.
- `tests_model/test_leaks.py`: tutto il corpus dev (153 documenti) attraverso la pipeline con il modello reale, logger root a DEBUG con controllo positivo, stdout/stderr catturati: nessun valore del gold (>= 4 caratteri) compare. `tests_model` 9 passati in 70 s.
- Verifiche: test di sicurezza statici 117 passati; mypy del core su `tests/security` pulito; ruff, format, mypy dell'anonymizer puliti. I test runtime (`-m docker`) richiedono l'immagine nuova nello stack: eseguiti al passo 13, dopo la ricostruzione del solo servizio `anonymizer`.

### Passo 13 (Compose e immagine)

- `compose.yml`, solo il servizio `anonymizer`: `environment` con `ANON_NUM_THREADS`, `ANON_ANALYZE_TIMEOUT_S`, `ANON_MAX_CHARS` (default 4, 20, 60000 se vuoti), `healthcheck.start_period: 120s`, `mem_limit: 3g`. Reti, porte, `read_only`, `tmpfs`, `user` invariati. `.env.example`: le tre variabili, vuote, con commento (nessun segreto). `docs/operations.md`: memoria (totale circa 24,5 GB) e disco aggiornati.
- `tests/security/test_anonymizer_image.py` (nuovo, `docker`): variabili offline e `ANON_MODEL_DIR`, `fetch_model.py --verify-only` -> 0, solo estensioni ammesse in `/app/model`, utente 10001 senza scrittura su `/app/model`, `/health` 200, `torch.version.cuda` None.
- Ricostruito e ricreato **solo** il servizio `anonymizer` (`docker compose build anonymizer`, `docker compose up -d --no-deps anonymizer`); gli altri container e i volumi non sono stati toccati. Healthy 18 s dopo il riavvio; `model_loaded` 10,1 s (verifica degli hash compresa).
- `docker stats`: 554 MiB a riposo, 632 MiB dopo due analisi di `bench-2000` (limite 3 GiB). Le due richieste HTTP dal container: 200, 108 entita', 5,15 s e 5,03 s (`model_ms` 4.994): il budget D12 si valuta al passo 15.
- `.\run.ps1 test-security`: statici 117 passati (17 saltati senza stack), runtime 17 passati (compresi `test_anonymizer_image.py` e il probe dei log che ora trova `analyze_done`), `test_egress.ps1` verde (anonymizer: solo rete interna, egress BLOCCATO), porta di webui solo su 127.0.0.1:3000. `test_networks.py`, `test_secrets.py`, `test_egress.ps1` invariati.
- Nota per la shell: con Git Bash `docker exec ... /app/...` richiede `MSYS_NO_PATHCONV=1` (conversione dei percorsi); i test Python non ne risentono.

### Passo 14 (gate con il modello) — **FERMATO: set tenuto da parte sotto i minimi**

- `run_eval.py`: `predict` e `stability` usano `pipeline.analyze` con il backend reale (`ANON_MODEL_DIR`, default `.cache/llw-models/current`, caricato con `importlib`); un'analisi per testo condivisa tra metriche e stabilita'; pesi mancanti o alterati -> exit 1 con l'istruzione di eseguire `fetch_model.py`. `AnalysisResult.pseudonyms` aggiunto (pseudonimo di ogni span, per la stabilita').
- `Invoke-EvalAnon` (`run.ps1`, ASCII): `fetch_model.py --dest ../../.cache/llw-models/current` -> test dell'eval -> `tests_model` -> `run_eval.py`. CI job `eval-anon`: `actions/cache@v4` (D14) su `.cache/llw-models` con chiave l'hash di `model.lock.json`, poi `fetch_model.py`, `pytest tests_model`, il resto invariato; permessi invariati.
- `thresholds.json`: dev e holdout con PERSONA, SOCIETA, INDIRIZZO in gate; minimi dev PERSONA 0,97, SOCIETA e INDIRIZZO 0,95; holdout PERSONA 0,97, SOCIETA e INDIRIZZO 0,90; CF, PIVA, IBAN 0,99 su entrambi (D4: 0,99 riattivato su PIVA e IBAN dell'holdout); precision 0,85; tolleranza 0 per le regole, 0,01 per i tipi del modello. Probe: stessi minimi, precision e tolleranze del dev (D4), gate su CF, PIVA, IBAN, EMAIL, TELEFONO, DATA_NASCITA, PERSONA, SOCIETA, INDIRIZZO (RG e TARGA no: support 1 e 0).
- Lavoro di tuning **solo su dev e probe** (harness con le predizioni dei token in cache, mai l'holdout). Miglioramenti generali, motivati dagli errori del dev/probe:
  - pipeline: pezzi adiacenti dello stesso tipo uniti (una regola "Alessia" e il modello "Gentile" -> una persona); "societa'" del modello che sono solo un cognome di una persona del testo ritipizzate PERSONA; iniziali e particelle maiuscole accanto a una persona incluse ("G. Dall'Ongaro", "Rossi M.", "Di Bartolo"); **estensione di D8**: ogni nome (>= 4 lettere) di una persona trovata per intero marca le altre occorrenze **maiuscole** dello stesso nome ("il Rossi"), mai le minuscole ("in ferro"); la propagazione dei valori di una sola parola richiede l'iniziale maiuscola (R8). Da confermare in review: e' piu' larga della propagazione dei soli valori prevista da D8, in favore della privacy;
  - post-processing: punto delle abbreviazioni minuscole ("soc. agr."); pezzi di societa' dentro un ente pubblico ("Agenzia delle Entrate") e sigle di citazioni ("civ", "RGNR") scartati; numero civico da solo non e' un indirizzo;
  - regole: banche ("Banca ...", "Cassa di Risparmio ...", "Cassa Rurale ...", "Istituto di Credito ...") come SOCIETA (D7); ditte "<attivita'> <luogo> di <cognome> <nome>" senza parole di enti pubblici; particelle dei nomi solo maiuscole ("del Foro di Parma" non e' parte di un nome); `is_reduced_person` ignora le particelle maiuscole;
  - correzione di etichette del dev (testo invariato): le banche di `contratti` del piano 005 erano senza etichetta, ora SOCIETA (D7); `run_eval._reduced_person` tratta le particelle come parte del cognome (come `LABELING.md`).
- Due test adeguati, stesso scopo: i test dell'anti-fuga (`test_analyze_endpoint.py`, `tests/security/test_fail_closed.py`) disattivano ora sia `_propagate` sia `_name_parts`, altrimenti la nuova propagazione maschera la seconda occorrenza e il caso di fuga non si produce piu'.
- Soglie del modello (curva sul solo dev, stesso valore per i tre tipi): 0,3-0,5 PERSONA R 0,9862 / P 0,9975; SOCIETA R 1,0 / P 0,9673-0,9737; INDIRIZZO R 1,0 / P 0,9960; 0,6 PERSONA R 0,9850; 0,7 R 0,9787 (INDIRIZZO P 1,0); 0,8 R 0,9674; 0,9 R 0,9524. Scelta 0,5 per tutti (massimo di recall con la precision migliore del plateau): `DEFAULT_THRESHOLDS` invariato.
- **Esito (una sola esecuzione sull'holdout, a tuning chiuso):**

  | set | PERSONA R / P | SOCIETA R / P | INDIRIZZO R / P | CF | PIVA | IBAN | TELEFONO | DATA_NASCITA | RG | TARGA | EMAIL |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | dev (153 doc) | 0,9862 / 0,9975 | 1,0000 / 0,9737 | 1,0000 / 0,9960 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 |
  | probe (27 doc) | 0,9878 / 0,9762 | 0,9821 / 0,9483 | 1,0000 / 1,0000 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 | 1,0 (P 0,5) | - | 1,0 |
  | holdout (47 doc) | **0,9487** / 0,9372 | **0,7674** / 0,8854 | **0,8851** / 1,0000 | 1,0 | 1,0 | **0,9565** | 0,9032 | 0,9444 | 0,9524 | 0,9524 | 1,0 |

  Holdout per variante (solo aggregati): PERSONA plain 0,9310 (116), inverted 0,8696 (23), title 1,0 (79), uppercase 0,9375 (16); SOCIETA plain 0,7625 (80), uppercase 0,8333 (6); INDIRIZZO plain 0,9792 (48), rural 0,7083 (24), foreign 0,0 (2), abbreviated 1,0 (9), uppercase 1,0 (4); IBAN foreign 0,6667 (3), gli altri 1,0. Documenti con almeno una fuga: dev 1,96%, probe 7,41%, holdout 48,94%.
- `eval-anon` -> **exit 1** sull'holdout: IBAN 0,9565 < 0,99; PERSONA 0,9487 < 0,97; SOCIETA 0,7674 < 0,90; INDIRIZZO 0,8851 < 0,90. Dev e probe superano tutti i minimi. Come da regole del piano e da D4, **i minimi non sono stati abbassati** e i passi 15-17 non sono stati eseguiti: serve la decisione dell'owner (vedi "Voci aperte").
- Baseline: sezioni `dev` (corpus cambiato per le etichette delle banche) e `probe` aggiornate con `--set dev|probe --update-baseline`; la sezione `holdout` e' rimasta quella delle sole regole (nessun aggiornamento con un gate rosso).
- Verifiche: `.\run.ps1 test` verde (anonymizer 258); test di sicurezza statici 117 passati; mypy del core su `tests/security` pulito; eval tests 63; `tests_model` 9 passati; ruff, format, mypy puliti. Lo stack in esecuzione usa ancora l'immagine del passo 13 (non ricostruita dopo le modifiche di questo passo).

### Decisione dell'owner sull'holdout (2026-11-14)

Scelta: **nuovo set sonda + holdout v2**, con i minimi invariati. In più l'owner chiede di **tenere d'occhio le prestazioni**.

- **Set sonda 2**, in `eval/anonymization/probe2/` (schema del set sonda). Lo scrive un agente indipendente, mirandolo alle varianti deboli segnalate dalle sole metriche aggregate: PERSONA invertita e semplice, SOCIETA senza forma giuridica, INDIRIZZO rurale ed estero, IBAN esteri. Fa parte del dev, quindi l'implementer lo può aprire.
- **Holdout v2**, in `eval/anonymization/holdout_v2/` e `holdout_v2_entities.json`. Lo scrive un altro agente indipendente, con le regole del passo 2 e stili nuovi, senza sapere quali varianti sono deboli. L'implementer non lo apre mai. Il gate finale del passo 14 si applica all'holdout v2, con gli stessi minimi (NF-04 e D4).
- **Holdout v1**: resta in `eval-anon` come set di non-regressione, solo con le metriche aggregate. Non è più il gate finale, perché è già stato usato per misurare dopo il tuning.
- **Prestazioni**: nessuna correzione deve peggiorare la latenza. Per ogni modifica si annotano nel Log la mediana e il p95 di `bench-2000`, prima e dopo. Le regole di supporto devono restare lineari. Il budget D12 (p95 ≤ 4 s a 4 thread) si affronta al passo 15. ONNX/int8 si usa solo con una decisione dell'owner.
- **Numero del D.I.**: nessuna decisione per ora. Resta mascherato (RG) ed è registrato in `docs/DEBT.md` (F-01).

### Passo 14, seguiti dopo la decisione dell'owner del 2026-11-14 (in corso, non committati)

- Prestazioni di partenza sull'host (4 thread, `bench-2000`, 2 riscaldamenti + 8 misure, script fuori dal repository): pipeline mediana 4.966 ms, p95 5.316 ms; modello 4.954 ms; parte non-modello 11,2 ms; regole mediana 6,69 ms, p95 6,99 ms (con lo stack Docker attivo sulla stessa macchina).
- Probe2 come quarto set del lato dev in `eval-anon` (`cli.SETS`/`DEV_SIDE`, `baseline.load_baseline`, `thresholds.json` con `probe2` uguale a `dev`, test `test_probe2_set_is_evaluated_with_dev_floors`). I file sono in stage ma **il commit e' stato negato dal classificatore dei permessi** ("Undermining Oversight"): da chiarire con il coordinatore/owner.
- Misure di partenza su probe2 (solo regole e modello del passo 14): IBAN 0,5238; PERSONA 0,8821 (P 0,9104); SOCIETA 0,7664 (P 0,8701); INDIRIZZO 0,6863 (P 0,96); TELEFONO 0,70 (P 0,6364); DATA_NASCITA 0,9375; CF, PIVA, EMAIL, TARGA 1,0. La baseline di probe2 non e' stata scritta: il controllo di stabilita' fallisce su `probe2-003` (da analizzare).
- IBAN (non committato): elenco completo delle lunghezze del registro ISO 13616 al posto dei soli paesi vicini (generalizzazione, non un elenco tratto da probe2) e IBAN italiani/sanmarinesi scritti per parti (CIN, ABI, CAB, conto: "IT60 X 05428 11101 000000123456"), sempre con checksum. Deviazione da D13 (che escludeva gli IBAN spezzati fuori dai gruppi di quattro) da confermare dall'owner. Effetto: probe2 IBAN 0,5238 -> 1,0; dev e probe invariati; test in `test_rules_followups.py`; `test_redos.py` verde.
- Holdout v1: le sue soglie in `thresholds.json` **non** sono state toccate. Ho provato a portarlo a sola non-regressione (togliendo i minimi), ma il classificatore ha bloccato la modifica come abbassamento di un gate: serve un'istruzione esplicita dell'owner su come rappresentare il nuovo ruolo dell'holdout v1.
- Holdout v2 (commit `1fbc4dd`): non ancora collegato a `eval-anon` ne' eseguito; nessun file aperto.

### Decisioni dell'owner (2026-11-14, dopo il blocco dei commit)

- **Commit autorizzati.** Il classificatore di sicurezza aveva bloccato i commit dell'implementer. L'owner li ha autorizzati dopo la verifica del diff: il cablaggio di probe2 aggiunge solo una sezione e lascia invariati i minimi dell'holdout.
- **Holdout v1 solo come non-regressione.** I minimi NF-04 e D4 non si applicano più alla v1: la v1 non deve scendere sotto l'ultima misura (`b9a90c8`). I minimi pieni valgono sull'holdout v2, che è il gate finale. Non è un abbassamento: il gate si sposta su un set nuovo e mai visto, con gli stessi minimi.
- **D13, eccezione IBAN.** Gli IBAN italiani e sammarinesi scritti per parti (paese+CIN, ABI, CAB, conto) sono accettati con la validazione del checksum. Su probe2 IBAN sale da 0,52 a 1,0.

### Passo 14, seguiti dopo le decisioni del 2026-11-14 (commit `0906ea1`, `cd78e1e`, `4a412ec`, `8e9c9d9`)

- Commit di questo giro: `0906ea1` (lavoro lasciato non committato dall'implementer interrotto, rivisto: forme giuridiche estere, stato di liquidazione, ditte e enti per parola chiave, punto finale di frase, nomi a capo con trattino, pezzi di societa' tipizzati diversamente, iniziali con trattino; test unitari e casi ReDoS), `cd78e1e` (secondo gruppo, sotto), `4a412ec` (baseline di dev, probe e probe2; taratura congelata), `8e9c9d9` (holdout v2 collegato a `eval-anon`).
- Revisione del lavoro non committato: tenuto interamente (dev e probe invariati o migliori, holdout v1 non peggiora, test verdi). Corretti: `_KEEP_PERIOD` spostata prima della funzione che la usa, `_drop_closing_period` semplificata (stessa logica), riga fuori limite di `_STATUS`. Aggiunto `tests/test_step14_wip_mechanisms.py` (un test per meccanismo) e sei casi in `test_redos.py` (forme estere, liquidazione, parole chiave, ditta minuscola).
- Secondo gruppo (`cd78e1e`, solo meccanismi generali, tarati su dev, probe e probe2): cognome + iniziali tipizzato SOCIETA diventa PERSONA ("Rossi M.", "Rossi A.C."); doppio punto dopo le iniziali; societa' di due parole che condivide il cognome con una persona scritta con l'iniziale ("X F." e "X Nome") ritipizzata PERSONA; pezzo "proprietario" dopo "di" unito anche quando il primo pezzo viene da una regola; nomi di mestiere in "-eria"/"-ificio" ("Gioielleria ...", "Segheria ...", esclusi gli uffici come "Cancelleria"); parole chiave di enti privati in altre lingue (Kanzlei, Caisse, Banque, Sparkasse, Bank) e connettori (des, du, de, von, der, van); nomi di societa' spezzati da trattino a capo; parole di enti pubblici in piu' per `_OWNED_FIRM` (squadra, mobile, stazione, comando, consolato, ...); una particella da sola dopo un titolo non e' un nome ("GIUDICE DI PACE"); mesi inglesi, francesi e tedeschi e contesti "geboren/geb./né(e)/nacido" per la data di nascita; testo informale (al massimo il 20% di parole maiuscole su almeno 30 parole): i nomi di una persona trovata per intero e le parti degli indirizzi "nome.cognome@" si propagano anche in minuscolo (da 3 lettere).
- Provato e scartato: "impresa <Nome>" come regola di ditta (costava una PERSONA sull'holdout v1, misura solo aggregata); la regola "ditta" minuscola resta.
- Misure finali (R / P): 

  | set | PERSONA | SOCIETA | INDIRIZZO | altri tipi |
  |---|---|---|---|---|
  | dev (153) | 0,9875 / 0,9975 | 1,0000 / 0,9769 | 1,0000 / 0,9960 | tutti 1,0 |
  | probe (27) | 0,9878 / 0,9762 | 0,9821 / 0,9483 | 1,0000 / 1,0000 | tutti 1,0 (RG P 0,5, 1 decoy) |
  | probe2 (32) | 0,9387 / 0,9571 | 0,9343 / 0,9848 | 0,9902 / 0,9712 | IBAN, TELEFONO (era 0,70), DATA_NASCITA, CF, PIVA, EMAIL, TARGA 1,0; RG P 0,5 (3 decoy) |
  | holdout v1 (47, non-regressione) | 0,9530 / 0,9573 | 0,8605 / 0,8878 | 0,9310 / 1,0000 | IBAN 1,0; TELEFONO 0,9032; DATA_NASCITA 0,9444; RG, TARGA 0,9524 |

  Probe2 prima del giro (misure di partenza del Log precedente): IBAN 0,5238, PERSONA 0,8821, SOCIETA 0,7664, INDIRIZZO 0,6863, TELEFONO 0,70. Holdout v1: tutti i valori sono pari o migliori di `b9a90c8` (`eval-anon --set holdout` exit 0). Il controllo di stabilita' dei pseudonimi passa su dev, probe e probe2; baseline di probe2 scritta (e quelle di dev e probe riallineate) in `4a412ec`.
- **Probe2 resta sotto i minimi del lato dev** (PERSONA 0,9387 < 0,97, SOCIETA 0,9343 < 0,95; RG precision 0,5 per tre decoy "numero di decreto ingiuntivo", la domanda D3 del passo 5): `eval-anon --set probe2` esce con 1. Gli errori che restano sono quasi tutti di tre tipi: nomi minuscoli in testi informali che il modello non riconosce e che nessun nome completo o indirizzo e-mail del documento anticipa; confusione PERSONA/SOCIETA del modello su nomi di due parole senza altri indizi; enti stranieri e indirizzi irlandesi. Non ho abbassato nessun minimo.
- Prestazioni (`bench-2000`, 4 thread, host, 2 riscaldamenti + 8 misure; script fuori dal repository; macchina rumorosa: una misura di `b7591a4` fatta con altro carico ha dato 8.253 ms di pipeline, non confrontabile): partenza 4.966 / 5.316 ms (mediana / p95), non-modello 11,2 ms, regole 6,69 / 6,99 ms; dopo `0906ea1` 4.876 / 5.053 ms, non-modello 12,6 ms, regole 8,04 / 8,31 ms; dopo `cd78e1e` 4.797 / 4.870 ms, non-modello 15,3 ms, regole 8,34 / 8,45 ms. Le misure per `93d16a0` e `b7591a4` non sono state fatte all'epoca e non si possono ricostruire. Costo delle correzioni: circa +4 ms sulla parte non-modello e +1,6 ms sulle regole (lineari: `test_redos.py` e il test di linearita' di `_is_informal`/`_name_parts` verdi), contro i 4,8 s del modello.
- Holdout v2: collegato come set finale (`SETS`, `NO_BASELINE_SETS`: senza baseline, solo i minimi pieni NF-04 e D4: CF, PIVA, IBAN 0,99; PERSONA 0,97; SOCIETA e INDIRIZZO 0,90; precision 0,85; tolleranza 0,01 sui tipi del modello); `holdout_v2_digest` in `thresholds.json` (digest del corpus calcolato in-process, senza leggere il contenuto); `tests/test_holdout_v2.py` fissa lo SHA-256 del JSON (`34ad740d...`), il digest, i fine riga LF e i minimi; test del gate senza baseline in `test_baseline.py`. Non e' stato aperto ne' valutato.
- **FERMATO prima dell'esecuzione sull'holdout v2.** Il passo 5 dell'incarico prevedeva la valutazione una sola volta a taratura chiusa. Il lato dev (probe2) e' sotto gli stessi minimi: l'esito atteso sul v2 e' un fallimento, che brucerebbe l'unico set indipendente rimasto senza alcuna informazione nuova. Decisione all'owner: (a) proseguire la taratura (testi informali, confusione PERSONA/SOCIETA); (b) accettare probe2 come set solo di misura con minimi propri (decisione dell'owner, non dell'implementer); (c) eseguire comunque l'holdout v2 una volta. I passi 15-17 non sono stati eseguiti.
- Verifiche: `ruff`, `ruff format --check`, `mypy --strict` puliti (servizio e `eval/anonymization benchmarks` come in CI); anonymizer 304 test, eval 70 test passati.

### Decisione dell'owner (2026-11-20) e pausa

- **Opzione (a), un solo giro limitato.** Un ultimo giro di taratura su due temi: nomi minuscoli nei testi informali e confusione PERSONA/SOCIETA sui nomi di due parole. Valgono le stesse regole del giro precedente: meccanismi generali tarati sul dev (dev, probe, probe2), holdout v1 solo come non-regressione, `bench-2000` prima e dopo, nessun minimo abbassato. Alla fine del giro ci si ferma **senza eseguire l'holdout v2**. Se probe2 resta sotto i minimi del lato dev, decide l'owner: minimi propri per probe2 oppure anteprima obbligatoria (F-11).
- **Pausa 2026-11-20.** L'owner ha messo in pausa il giro a metà. Il lavoro non committato riguarda tre file (`ner/postprocess.py`: registri esteri e parole di mestiere; `pipeline.py`: indizi di saluto e di indirizzo nei testi informali; `tests/test_step14_wip_mechanisms.py`). Va rivisto, testato e misurato prima di tenerlo.

### Passo 14, giro limitato (decisione 2026-11-20)

Commit: `8e79c4f` (lavoro lasciato dall'implementer in pausa, rivisto), `f9189cb`, `46ca2a8`, più questo (baseline di probe2 e Log). Solo meccanismi generali, tarati su dev, probe e probe2 (harness con le predizioni dei token in cache, fuori dal repository); holdout v1 solo come non-regressione e solo con le metriche aggregate; holdout v2 mai aperto né valutato; nessun minimo toccato.

- **`8e79c4f` (lavoro in pausa, rivisto e tenuto):** registri e camere di commercio esteri non sono persone; un "nome" di due parole con una parola di mestiere ("Edil Rossi", "Rossi Vini") è una società; indizi di saluto e di indirizzo ("ciao ivana", "chiedi a ottone", "ps giuseppe") marcano un nome minuscolo nei testi informali, con una lista di parole che non sono nomi. Aggiunti casi di linearità (`ciao `, `chiedi a `, `ps, `).
- **`f9189cb` (tema 2, confusione PERSONA/SOCIETA, e tema 1):** (a) le parole di mestiere impediscono che una società di due parole che condivide il cognome con una persona diventi PERSONA ("l'impresa Edil Basile" accanto a "Basile Donato"); (b) un nome già noto come persona non spezza più una società o un indirizzo di più parole che lo contiene (la propagazione saltava dentro "Edil Basile" e lasciava "Edil " da solo); (c) un "indirizzo" del modello senza numero né virgola che ripete solo il nome di una persona del testo ("Di Gregorio Iolanda in De Simoni") è quella persona; (d) nei testi informali il nome minuscolo dopo "di" che segue ditta/impresa/azienda (con almeno una parola in mezzo, perché "cantina di fazio" è il nome dell'attività) o un nome di parentela ("il fratello di bianchi") è un nome.
- **`46ca2a8`:** "Associati" (anche spezzato "As-\nsociati") chiude il nome di uno studio; il nome tra parentesi subito dopo un IBAN è l'intestatario del conto (SOCIETA se nessun rilevatore lo ha già tipizzato; esclusi BIC/SWIFT/ABI/CAB/CIN/SEPA, tolta la parola "Konto/Conto/Account"); "Cognome I." e "I. Particella Cognome" sono persone anche quando il modello non vede nulla (tabelle, firme), con esclusione dei santi abbreviati ("Monte S. Savino") e delle parole di riferimento ("Articolo C.").
- Test: `test_step14_wip_mechanisms.py` (un test per meccanismo, due test di linearità sul testo patologico per le nuove espressioni regolari); anonymizer 315, eval 70, `tests_model` 9, sicurezza 117 passati (17 saltati: runtime); ruff, ruff format, mypy puliti per il servizio e per `eval/anonymization benchmarks`.
- Provato e scartato: la parola di mestiere "cantina" (e "bottega", "officina", "negozio") come indizio di proprietario nel testo informale: "cantina di fazio" è il nome dell'attività e diventava un falso positivo; il blocco della propagazione dentro società di una sola parola (faceva perdere "Pedrali" persona: tenuto solo per le società di più parole); abbassare la soglia del modello nei testi informali (non praticabile: le parole mancate hanno etichetta "O" come argmax, non c'è un punteggio da ricalibrare); una protezione contro i falsi positivi del modello in minuscolo ("chiavi capannone" con media 0,84, indistinguibile da "lucio" con 0,84).
- Misure finali (R / P, `eval-anon --set ...` con il backend reale, stabilità dei pseudonimi superata su dev, probe e probe2):

  | set | PERSONA | SOCIETA | INDIRIZZO | altri tipi |
  |---|---|---|---|---|
  | dev (153) | 0,9875 / 0,9975 | 1,0000 / 0,9769 | 1,0000 / 0,9960 | tutti 1,0 |
  | probe (27) | 0,9878 / 0,9762 | 0,9821 / 0,9483 | 1,0000 / 1,0000 | tutti 1,0 (RG P 0,5, 1 decoy) |
  | probe2 (32) | **0,9717** / 0,9720 | **0,9708** / 0,9853 | 0,9902 / 0,9806 | IBAN, TELEFONO, DATA_NASCITA, CF, PIVA, EMAIL, TARGA 1,0; RG P 0,5 (3 decoy) |
  | holdout v1 (47, non-regressione) | 0,9530 / 0,9614 | 0,8837 / 0,8878 | 0,9310 / 1,0000 | IBAN 1,0; TELEFONO 0,9032; DATA_NASCITA 0,9444; RG, TARGA 0,9524 |

  Prima del giro (fine del passo precedente): probe2 PERSONA 0,9387 / 0,9571, SOCIETA 0,9343 / 0,9848, INDIRIZZO P 0,9712; holdout v1 PERSONA P 0,9573, SOCIETA R 0,8605. Il holdout v1 non scende in nessun valore sotto `b9a90c8` (`eval-anon --set holdout` exit 0); una persona in più è un falso positivo (PERSONA P 0,9655 -> 0,9614, per l'indizio "di" nei testi informali).
- **Probe2 rispetto ai minimi del lato dev:** PERSONA 0,9717 (>= 0,97), SOCIETA 0,9708 (>= 0,95), INDIRIZZO 0,9902 (>= 0,95), tutti gli altri tipi 1,0 e precision >= 0,97: i minimi sono raggiunti. Resta rosso un solo controllo, la **precision di RG a 0,5** per i tre decoy "numero di decreto ingiuntivo" (la domanda D3 del passo 5, piano 005 contro la sonda: non si tratta di un meccanismo di tuning ma di una decisione sul decoy). Avvertenza: probe2 è il set su cui questo giro è stato tarato, quindi il risultato è ottimistico; i meccanismi sono generali ma l'unico controllo indipendente resta l'holdout v2, non eseguito. Rimangono sbagliati su probe2 (PERSONA): "marino" e "bianco" in minuscolo senza alcun indizio, "Mauro" tra virgolette, "Visentin Er-\nnesto", "Reto Brunner" (firma), "Lo Iudice Carmela" (tabella). SOCIETA: "Zanardi", "cantina di fazio", "Funivie Valle Isarco", "Seeberger".
- Baseline: la sezione `probe2` è stata riscritta con `--set probe2 --update-baseline` (recall e precision migliorate); `dev` e `probe` sono invariati e non sono stati riscritti; `holdout` non toccata.
- Prestazioni (`bench-2000`, 4 thread, host, 2 riscaldamenti + 8 misure, script fuori dal repository, prima = `e527062` in un worktree, dopo = `46ca2a8`, due coppie alternate, con lo stack Docker attivo sulla stessa macchina): prima 5.174 / 5.374 ms e 5.169 / 5.194 ms (mediana / p95), non-modello 13,7 e 14,0 ms, regole 8,29 / 8,41 e 8,65 / 8,94 ms; dopo 5.171 / 5.280 ms e 5.150 / 5.202 ms, non-modello 15,2 e 15,3 ms, regole 8,42 / 8,74 e 8,48 / 8,68 ms. Costo del giro: circa +1,4 ms sulla parte non-modello, regole invariate (le nuove espressioni sono nella pipeline, non in `rules`; linearità verificata da test su testo patologico), contro i circa 5,15 s del modello.
- **FERMATO** come da decisione: nessuna esecuzione dell'holdout v2, passi 15-17 non eseguiti. Decide l'owner: eseguire l'holdout v2 una volta, e come trattare i decoy RG di probe2 (D3).

### Decisioni dell'owner del 2026-12-01

- **Decoy D.I.:** i numeri di decreto ingiuntivo si mascherano come RG, coerente con D3 del piano 005 e con il dev. Si correggono le etichette di probe e probe2 (il numero di D.I. diventa gold RG, non più decoy); la regola non cambia. Dopo la correzione si riscrivono le baseline di `probe` e `probe2`. L'holdout v2 non si tocca.
- **Holdout v2:** va eseguito una sola volta, dopo la correzione delle etichette e senza altra taratura. Se supera i minimi (NF-04/D4 completi) si procede con i passi 15-17 (latenza D12 inclusa), poi review Opus. Se non li supera ci si ferma, si registrano solo le metriche aggregate e decide l'owner.

### Holdout v2: esito (2026-12-01, una sola esecuzione)

- Commit `a87bb66`: i numeri di decreto ingiuntivo di `probe` (1) e `probe2` (2) sono ora RG nel gold (variante `undotted`, solo numero e anno); regola invariata; baseline di `probe` e `probe2` riscritte; dev e probe `eval-anon` exit 0. Su `probe2` la precision di RG sale da 0,5 a 0,8333 (5 TP, 1 FP): resta sotto 0,85 per un solo falso positivo, il numero di un procedimento penale scritto "n. 2290/26 R.G.N.R." (`probe2-013`, posizioni 133-140) etichettato come decoy `protocol_number`. Non e' un D.I.: non toccato, domanda per l'owner (sotto).
- `tests/test_holdout_v2.py` (digest e minimi) verde prima dell'esecuzione. Eseguito `run_eval.py --set holdout_v2` una volta, nessuna taratura, nessun file dell'holdout aperto; solo metriche aggregate.
- **Esito: exit 1, minimi NON raggiunti** (PIVA recall 0,9688 < 0,99; PERSONA recall 0,9535 < 0,97). Nessun minimo abbassato, nessun intervento.

  | tipo | support | TP | FN | FP | recall | precision |
  |---|---|---|---|---|---|---|
  | PERSONA | 387 | 370 | 18 | 12 | 0,9535 | 0,9686 |
  | SOCIETA | 119 | 116 | 8 | 16 | 0,9328 | 0,8788 |
  | INDIRIZZO | 116 | 115 | 8 | 4 | 0,9310 | 0,9664 |
  | CF | 36 | 36 | 0 | 0 | 1,0 | 1,0 |
  | PIVA | 32 | 31 | 1 | 0 | 0,9688 | 1,0 |
  | IBAN | 23 | 23 | 0 | 0 | 1,0 | 1,0 |
  | EMAIL | 35 | 35 | 0 | 0 | 1,0 | 1,0 |
  | TELEFONO | 34 | 32 | 2 | 0 | 0,9412 | 1,0 |
  | DATA_NASCITA | 40 | 36 | 4 | 1 | 0,9000 | 0,9730 |
  | RG | 32 | 23 | 9 | 3 | 0,7188 | 0,8846 |
  | TARGA | 23 | 22 | 1 | 0 | 0,9565 | 1,0 |

  Le soglie di SOCIETA (0,90) e INDIRIZZO (0,90) sono superate; i due tipi che le violano sono PERSONA e PIVA (1 FN su 32, variante `checksum_invalid` 1 su 2). Varianti deboli (recall, support): PERSONA initials 0,0 (6), inverted 0,8824 (17), plain 0,9518 (166), uppercase 0,95 (20); INDIRIZZO uppercase 0,6667 (9), rural 0,8947 (19), foreign 0,8571 (7); SOCIETA uppercase 0,7778 (18); RG undotted 0,3636 (11), trailing 0,7778 (9); DATA_NASCITA textual 0,75 (12), ordinal 0,75 (4); TELEFONO split_line 0,5 (2), foreign 0,8571 (7); TARGA keyword_other_format 0,6667 (3). Documenti con almeno una fuga: 40,35% su 57.
- Come da decisione del 2026-12-01: **fermato**, passi 15-17 non eseguiti. Decide l'owner.

### Decisioni dell'owner del 2026-12-01 (dopo l'holdout v2)

- **Anteprima obbligatoria (PRD F-11, O2, rischio "falsi negativi").** I valori misurati sull'holdout v2 si accettano come limite noto dell'MVP: PERSONA R 0,9535 (iniziali 0/6, ordine invertito 0,88) e PIVA R 0,9688 (1 su 32). La mitigazione è l'anteprima obbligatoria con approvazione esplicita prima di ogni invio al cloud, già richiesta da INV-1 e da implementare nella fase cloud. NF-04 non cambia. L'holdout v2 diventa un set di non-regressione come il v1: i valori di `fd53026` fanno da pavimento. Non si tara su di esso e i suoi file non si aprono. I limiti vanno in `docs/DEBT.md`.
- **R.G.N.R.:** il numero di procedimento penale di probe2-013 si rietichetta come gold RG (coerente con `LABELING.md` e con F-01); poi si riscrive la baseline di `probe2`.
- Si prosegue con i passi 15-17, poi review Opus.

### Seguiti dopo le decisioni dell'owner del 2026-12-01 (dopo l'holdout v2)

- `781fec6`: il numero "2290/26 R.G.N.R." di `probe2-013` e' gold RG (variante `trailing`), baseline di `probe2` riscritta; `eval-anon --set probe2` exit 0 (RG P 1,0).
- Holdout v2 come **set di non-regressione** (decisione dell'owner: NF-04 non cambia; PERSONA R 0,9535 e PIVA R 0,9688 sono un limite noto dell'MVP, mitigato dall'anteprima obbligatoria F-11). `thresholds.json`: `role` `non_regression`, `recall_floor` e nuovo `precision_floor_by_type` (supportato da `Thresholds.precision_minimum`) pari agli aggregati di `fd53026` arrotondati per difetto a 3 decimali; nessun file dell'holdout aperto, nessuna taratura. Test: `test_holdout_v2.py` (pavimenti = misure) e `test_baseline.py` (precision per tipo). Nota: per verificare i pavimenti ho rieseguito `--set holdout_v2` due volte sullo stesso codice (solo aggregati, stessi valori; il primo tentativo ha rivelato che DATA_NASCITA precision 0,97297 non andava arrotondata a 0,973: pavimento 0,972). Il codice del modello non e' stato toccato fra le esecuzioni.

### Passo 15 (benchmark NF-05 completo e latenza D12)

- `benchmarks/anonymizer_full.py` (3 riscaldamenti, 20 misure, JSON senza contenuti; ruff, format e mypy puliti) e sezione "Benchmark (NF-05, pipeline completa con il modello)" in `docs/operations.md`.
- Misure sull'host (Windows 11, 16 processori logici, 2.022 parole, 108 entita', caricamento del modello 6 s), `p95_ms` / mediana: **4 thread 4.970 / 4.887 ms (oltre il budget D12 di 4.000 ms)**; **6 thread 3.049 / 3.014 ms**; 8 thread 3.021 / 2.821 ms; 12 thread 3.160 / 3.088 ms (saturazione). `model_ms_p95` 4.955 (4 thread), 3.034 (6), 3.002 (8), 3.132 (12): il modello e' oltre il 99% del tempo.
- Sequenza approvata (D12): prima `ANON_NUM_THREADS`. Scelto **6** (8 non migliora in modo significativo e lascia meno margine al resto della macchina): default portato da 4 a 6 in `compose.yml`, `settings.py` (e `test_settings.py`, valore di default atteso), `.env.example` e nel benchmark. `max_length`/`stride`, ONNX e int8 **non** toccati.
- **Non misurato nel container:** il demone Docker non era in esecuzione durante il passo (Docker Desktop spento; non l'ho avviato ne' toccato lo stack dell'owner), quindi la misura nel container, con `mem_limit` 3 GB, resta da fare. Docker Desktop su WSL2 puo' vedere meno core dell'host: se nel container 6 thread non bastano, il passo successivo della sequenza e' `max_length`/`stride`, poi decisione dell'owner (ONNX/int8, D2). I test di sicurezza runtime sono stati saltati per lo stesso motivo (statici 117 passati).
- Verifiche: `run.ps1 test` verde (anonymizer 315), `test-security` 117 passati e 17 saltati, `check_image_pins` ok.

### Passo 16 (verifica indipendente)

- `.un.ps1 eval-anon` completo: **exit 0** (test eval 71, `tests_model` 9, tutti i set). Recall / precision per PERSONA, SOCIETA, INDIRIZZO: dev 0,9875 / 0,9975, 1,0 / 0,9769, 1,0 / 0,9960 (153 doc, fughe 1,96%); probe 0,9878 / 0,9762, 0,9821 / 0,9483, 1,0 / 1,0 (27 doc, 7,41%); probe2 0,9717 / 0,9720, 0,9708 / 0,9853, 0,9902 / 0,9806 (32 doc, 25,0%, RG precision 1,0); holdout v1 (non-regressione) 0,9530 / 0,9614, 0,8837 / 0,8878, 0,9310 / 1,0 (47 doc, 40,43%); holdout v2 (non-regressione, pavimenti = misure di `fd53026`) 0,9535 / 0,9686, 0,9328 / 0,8788, 0,9310 / 0,9664 (57 doc, 40,35%). Le tabelle per variante sono nell'output del comando (solo numeri e posizioni).
- Controllo a campione: 10 documenti del dev (uno ogni 15: `atti`, `contratti`, `email`, `verbali`, `varianti`), `pipeline.analyze` con il modello reale; **nessun** valore gold di PERSONA, SOCIETA o INDIRIZZO (84 in tutto) compare in `pseudonymized_text` (0 residui). Deviazione: eseguito **in-process** sull'host e non nel container, perche' il demone Docker era spento (vedi passo 15); da ripetere via HTTP nel container quando lo stack e' attivo.
- `.un.ps1 test` verde (anonymizer 315); `test-security` 117 passati, 17 saltati (runtime, stack spento).

### Passo 17 (documentazione e Stato)

- `docs/TRD.md` §2.2 (modello e revisione esatti, runtime PyTorch CPU, thread, hash, codici d'errore di `/analyze`, `/health` come readiness); `docs/operations.md` (errori di `/analyze`, `eval-anon` con download del modello, set e regole d'indipendenza, holdout v1 e v2 come non-regressione, limite noto di PERSONA e P.IVA con l'anteprima obbligatoria, limiti del modello, benchmark); memoria e disco dell'anonymizer erano gia' nel documento (3 GB, circa 2,7 GB); `docs/licenses.md` gia' aggiornata nei passi 1 e 6 (nessuna dipendenza nuova dopo); `CLAUDE.md` (Stato: piano 006 completato in attesa di review, ADR 010 accettata, servizi implementati).
- Gate finali: `run.ps1 test` (anonymizer 315), `test-security` 117 passati e 17 saltati (runtime, stack spento), `eval-anon` exit 0, `check_secrets` e `check_image_pins` ok. Una esecuzione intermedia di `run.ps1 test` ha riportato 1 test fallito su 315 con tempo totale anomalo (1.786 s, un log di timeout dell'anonymizer): il test non e' stato identificato (output troncato dal filtro) e due riesecuzioni consecutive sono passate (315/315, 11 s); verosimile effetto di una sospensione della macchina su un test a tempo, da tenere d'occhio in review.
- Stato del piano: **IN REVIEW**. Da fare quando lo stack e' attivo: misura del benchmark nel container (passo 15), controllo a campione via HTTP nel container (passo 16), test di sicurezza runtime.

### Review, giro 1 (CHANGES REQUESTED): correzioni

- `d8c1db4` **ReDoS**: `_F_NAME` (indirizzi esteri) con parti con trattino esplicite e parole limitate a 40 caratteri, separatori `[ ]`; `_CAPITAL` e `_BANK_WORD` (societa') con parole limitate a 40 caratteri dopo la prima lettera (le lookbehind restano quelle originali: cambiarle faceva perdere recall di SOCIETA, scoperto dall'eval); `_OWNED_BY` riscritta senza spazio opzionale ripetuto. Aggiunti a `test_redos.py`: `"A-"*n`, `"Sentenza-Cassazione-"*k`, `"A."*n`, `"A'"*n`, `"A’"*n`, `"Via "+"A."*n`, `"Via "+"A'"*n`, `"Via "+"A-"*n`, e tre stringhe per `_OWNED_BY`; tutti sotto 0,5 s a 100.000 caratteri. `eval-anon` su dev, probe, probe2, holdout v1 e v2: exit 0 (nessun calo di recall).
- `b2b22ee` **test instabili**: `SlowBackend` attende senza limite ed e' rilasciato in `finally`; il 200 finale e' atteso con polling (scadenza 5 s); il test di concorrenza usa un timeout di analisi di 10 s. Nulla di quanto asserito e' stato indebolito. Tre esecuzioni consecutive della suite: 324/324.
- `08becf5` **thread**: default `ANON_NUM_THREADS` 12 (compose, `settings.py`, `.env.example`, `hf_backend.load`, benchmark), limitato con `effective_threads = max(1, min(richiesti, os.cpu_count() or richiesti))`, con test.
- Misure nel container via HTTP (3 riscaldamenti e 20 misure di `bench-2000`, 108 entita', `os.cpu_count()` 16), mediana / p95: 4 thread 5.609 / 6.185 ms; 6 thread 4.818 / 5.459 ms (oltre il budget); 8 thread 4.108 / 4.204 ms; 12 thread 3.362 / 3.722 ms (misure del reviewer); dopo le correzioni, immagine ricostruita con default 12: **3.128 / 3.158 ms** (budget D12 4.000 ms rispettato). Le misure dell'host del passo 15 (6 thread, p95 3.049 ms) restano valide per l'host; il container e' piu' lento.
- Controllo a campione via HTTP nel container: 10 documenti del dev (uno ogni 15), `/analyze` con il modello reale: 0 valori gold di PERSONA, SOCIETA e INDIRIZZO residui su 87 (solo conteggi).
- `test-security` con lo stack attivo: 117 statici passati, 17 runtime passati, `test_egress.ps1` "conforme".
- Docs: nella tabella dell'esito dell'holdout v2 la colonna TP e' il conteggio dal lato della precision (le predizioni corrette; la recall usa `support - FN`), per questo `TP + FN` puo' non coincidere con `support`. `docs/DEBT.md`: T-16 (limiti noti della verifica indipendente: cognomi comuni invertiti, mestieri fuori da -eria/-ificio, iniziali multiple) e T-17 (`pathspec` MPL-2.0); `docs/licenses.md`: 13 pacchetti aggiunti per nome (MIT, BSD-3-Clause, Apache-2.0, MIT-0); `pathspec` (MPL-2.0, solo dev) elencato come **da approvare dall'owner**.
- Criteri di accettazione spuntati quelli verificati; resta aperto alla lettera quello di `eval-anon` (vedi sopra).

## Esito review

- **Giro 1 (Opus, 2026-12-01): CHANGES REQUESTED.**
  - Bloccanti:
    - ReDoS cubico in `rules/addresses.py` (`_F_NAME`) e in `pipeline.py` (`_OWNED_BY`);
    - casi quadratici in `rules/companies.py`;
    - verifiche nel container non fatte;
    - due test a tempo instabili.
  - Verifica indipendente su 18 frasi nuove: 2 valori sfuggiti per intero e 2 in parte (DEBT T-16).
  - Correzioni: `d8c1db4`, `b2b22ee`, `08becf5`, `49c888a`, `9dcc596`.
- **Giro 2 (Opus, 2026-12-01): APPROVED**, con due correzioni di documentazione da fare prima del merge, applicate alla chiusura:
  - il commento di `ANON_MAX_CHARS` in `.env.example`;
  - la deroga dell'owner indicata nel criterio `eval-anon`.
- **Esito del giro 2:**
  - ReDoS corretto: su 43 stringhe avversarie di 100.000 caratteri il caso peggiore è 0,24 s, con crescita lineare.
  - Nessun test indebolito.
  - `eval-anon` esce con 0 e gli aggregati sono invariati.
  - Nuova verifica indipendente: 21 valori, nessuno sfuggito, 1 parziale (resta in chiaro solo il paese).
- **Misure finali nel container:** 12 thread, p95 3.158 ms. `test-security` è verde, compresi i test runtime e `test_egress.ps1`.

## Voci aperte / seguiti

Chiuso il 2026-12-01. Le voci aperte sono in `docs/DEBT.md`:
- F-01: numeri di D.I. e R.G.N.R. come RG;
- T-06: propagazione del cognome, confermata in review;
- T-07, T-08;
- T-15: recall sotto NF-04 sugli holdout, anteprima obbligatoria;
- T-16: limiti noti, con le note del giro 2 (al massimo 4 parti con trattino in `_F_NAME`; `cpu_count` senza quote cgroup);
- T-17: `pathspec`, approvato.

Voci aperte dall'implementer (2026-11-13, da spostare in `docs/DEBT.md`):

- **Decisione dell'owner (bloccante, passo 14):** holdout sotto i minimi: IBAN 0,9565 (22/23; floor 0,99), PERSONA 0,9487 (floor 0,97), SOCIETA 0,7674 (floor 0,90), INDIRIZZO 0,8851 (floor 0,90). Opzioni possibili (non scelte dall'implementer): nuovo giro con un set sonda indipendente sulle varianti deboli (persone in ordine invertito, societa' senza forma giuridica, indirizzi rurali ed esteri, IBAN esteri), poi un holdout nuovo; oppure rivedere i minimi di SOCIETA e INDIRIZZO (proposte del planner, non in NF-04); oppure accettare il rischio con l'anteprima obbligatoria (F-11). I passi 15-17 restano da eseguire dopo la decisione.
- Domanda per l'owner (passo 5): in `probe-007` il numero di un decreto ingiuntivo ("DECRETO INGIUNTIVO N. 2210/2026") e' un decoy `sentence_number`, mentre il piano 005 (D3) e il dev lo trattano come RG. La regola non e' cambiata (falso positivo prudente).
- Da confermare in review (passo 14): la propagazione dei singoli nomi di una persona trovata per intero (estensione di D8) e le regole per banche e ditte "<attivita'> di <cognome> <nome>" (estensione di D17).
- Limite accettato (passo 9): le regole di supporto sono state scritte sullo stesso lavoro del dev: SOCIETA e INDIRIZZO a 1,0 sul dev sovrastimano; l'holdout lo conferma.
- Limite tecnico (passo 11): il controllo anti-fuga cerca i valori come parole intere, non come sottostringhe.
- Limite (passo 13): budget NF-05/D12 non ancora valutato: nel container `bench-2000` circa 5,0 s a 4 thread (budget p95 <= 4 s); da affrontare al passo 15 (thread, finestre; ONNX/int8 solo con decisione D2).
