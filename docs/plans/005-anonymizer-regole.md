# 005 — Anonymizer: gold set sintetico, eval-anon, regole deterministiche (fase 4a)

Stato: CHIUSO
Requisiti: F-10 (solo i tipi coperti da regole), F-14 (solo stabilità nel singolo testo), F-17 (`/analyze` resta in errore esplicito), NF-02, NF-04 (solo CF, P.IVA e IBAN), NF-05 (solo la parte regole) (PRD) · Sezioni TRD: 2.2, 3.3, 6, 7, 8
Criticità: critica (anonymizer; INV-1 per il fail-closed di `/analyze`, INV-4, INV-5, INV-7)
Branch: `feat/005-anonymizer-regole`, da `main` (merge del piano 004, `e4d153f`)
ADR di riferimento: 002 (nessuna chiamata a litellm), 004 (reti invariate)

> **Prerequisito.** In `main` ci sono, dai piani 003 e 004:
> - `services/anonymizer/llw_anonymizer/` con `main.py` (`create_app()`, `/health`, `/analyze` che risponde 501 `{"error":"not_implemented","stub":true}`), `models.py` (contratto `AnalyzeRequest`/`AnalyzeResponse`, valori con `repr=False`) e `logging_json.py` (whitelist);
> - `services/anonymizer/tests/` (`test_analyze_contract.py`, `test_health.py`, `test_placeholder.py`);
> - `tests/security/conftest.py`, che aggiunge `services/core` e `services/anonymizer` a `sys.path`, e `tests/security/test_logs_no_pii.py` con `test_anonymizer_logs_contain_no_marker`;
> - in `services/core/pyproject.toml`, `mypy_path` che include `../anonymizer` (usato dal job `security` della CI);
> - `run.ps1` con `eval-anon` stub (exit 1), `.github/workflows/ci.yml` con i job `checks` e `security`;
> - le cartelle vuote `eval/anonymization/` e `benchmarks/` (solo `.gitkeep`).
>
> Se una di queste parti manca o ha un nome diverso, l'implementer si ferma e lo segnala. Se ci sono solo differenze di nome, si adegua ai nomi reali e lo annota nel Log.

> **Le domande aperte D1–D5 e D9 vanno decise prima dell'approvazione:** determinano le etichette del gold set, che si scrive al passo 2, prima delle regole.

## Obiettivo

Costruire, in modo test-first, la prima metà della pipeline dell'anonymizer (TRD §2.2, punto 1):
- un corpus sintetico di documenti legali italiani con le entità attese (`gold_entities.json`);
- un comando `.\run.ps1 eval-anon` che misura precision e recall per tipo e blocca le regressioni di recall rispetto a una baseline versionata;
- le regole deterministiche con validazione (CF, P.IVA, IBAN, numeri di procedimento, targhe, telefoni, email, date);
- una pseudonimizzazione stabile nel testo (`[CF_1]`, `[IBAN_1]`, …).

`/analyze` resta 501: senza il modello NER (fase 4b, piano 006) i nomi di persona non sarebbero mascherati, e una risposta 200 violerebbe lo spirito di INV-1.

## Perimetro

- Incluso:
  - generatore deterministico (seed fisso, solo stdlib) di documenti **sintetici**: atti, contratti, email, verbali, più un documento di casi limite (segmenti scritti a mano) e un documento da circa 2.000 parole per il benchmark;
  - `eval/anonymization/gold_entities.json` con **tutti** i tipi di F-10, compresi quelli che arriveranno con il modello (PERSONA, SOCIETA, INDIRIZZO, se D9 è confermata), più i "falsi amici" (decoy) che **non** vanno mascherati;
  - metriche per tipo (support, TP, FN, FP, precision, recall), percentuale di documenti con almeno una fuga, baseline versionata, soglie, gate in `run.ps1` e in CI;
  - libreria di regole in `services/anonymizer/llw_anonymizer/rules/`: validatori (CF con carattere di controllo e omocodia, P.IVA, IBAN mod 97), rilevatori, risoluzione delle sovrapposizioni;
  - pseudonimizzatore stabile nel singolo testo, con tabella di corrispondenza (`MappingEntry`) che non compare mai in `repr`, log o messaggi d'eccezione;
  - test di sicurezza: avvio di `tests/security/test_fail_closed.py` (parte anonymizer: `/analyze` mai 200), avvio di `tests/security/test_mapping_leak.py` (parte anonymizer), estensione di `test_logs_no_pii.py` (INV-5);
  - test anti-ReDoS e benchmark NF-05 della sola parte regole (`benchmarks/`);
  - documentazione (`docs/operations.md`, `CLAUDE.md`) e `.gitattributes`.
- Escluso:
  - modello `rizzo-pii`, PyTorch e transformers, unione e normalizzazione delle varianti di nome (piano 006);
  - `known_entities` e coerenza dei pseudonimi tra messaggi della stessa conversazione (F-14 completo, piano 006/fase 5);
  - `/analyze` con risposta 200, che passa al piano 006;
  - qualunque chiamata dal core all'anonymizer, bozze, anteprima, approvazione e litellm (fase 5);
  - endpoint interni, flag o variabili d'ambiente "solo regole" (vedi la decisione più sotto);
  - nuovi servizi, reti, porte, segreti, immagini o dipendenze;
  - valutazione su documenti reali dello studio.

## Contesto

- Esistenti:
  - `services/anonymizer/llw_anonymizer/main.py`, `models.py`, `logging_json.py`;
  - `services/anonymizer/pyproject.toml`: dipendenze `fastapi`, `uvicorn`, `pydantic`; dev `ruff`, `mypy`, `pytest`, `httpx`; `mypy --strict` senza `mypy_path`; pytest con `testpaths=["tests"]` e `pythonpath=["."]`;
  - `services/anonymizer/Dockerfile`: copia solo `llw_anonymizer/`; il corpus di valutazione **non** entra nell'immagine;
  - `compose.yml`: `anonymizer` solo su `internal`, `read_only`, nessuna porta (invariato);
  - `run.ps1` (ASCII puro, PowerShell 5.1, un solo parametro posizionale `$Command`), `.github/workflows/ci.yml`;
  - `tests/security/conftest.py`, `test_logs_no_pii.py`, `test_run_ps1_static.py` (file `.ps1` ASCII senza BOM).
- Nuovi file (proposta del planner):
  - `.gitattributes`: `eval/anonymization/corpus/** text eol=lf` e `eval/anonymization/*.json text eol=lf`, così gli offset non cambiano con `core.autocrlf` su Windows;
  - `eval/anonymization/`:
    - `llw_eval_anon/__init__.py`, `gold.py` (schema e caricamento), `metrics.py`, `baseline.py`, `synth_codes.py` (calcolo indipendente dei codici sintetici), `vocab.py` (nomi, comuni, banche fittizie), `templates.py`, `edge_cases.py` (segmenti dei casi limite scritti a mano), `generator.py`, `cli.py`;
    - `generate.py` e `run_eval.py`: script sottili che aggiungono `eval/anonymization` e `services/anonymizer` a `sys.path`;
    - `corpus/*.txt` (compreso `corpus/edge-cases.txt`), `gold_entities.json`, `thresholds.json`, `baseline.json`;
    - `tests/conftest.py`, `tests/test_gold_schema.py`, `tests/test_metrics.py`, `tests/test_synth_codes.py`, `tests/test_generator.py`, `tests/test_baseline.py`;
  - `services/anonymizer/llw_anonymizer/`:
    - `entities.py`: `EntityType`, `Span`;
    - `rules/__init__.py` (`detect`, `RulesError`), `rules/checksums.py`, `rules/cf.py`, `rules/piva.py`, `rules/iban.py`, `rules/contact.py` (email, telefoni), `rules/proceedings.py` (RG), `rules/plates.py`, `rules/dates.py`, `rules/overlap.py`;
    - `pseudonymize.py`;
  - `services/anonymizer/tests/test_checksums.py`, `test_rules_cf_piva_iban.py`, `test_rules_contact.py`, `test_rules_proceedings_plates.py`, `test_rules_dates.py`, `test_overlap.py`, `test_pseudonymize.py`, `test_redos.py`;
  - `tests/security/test_fail_closed.py`, `tests/security/test_mapping_leak.py` (prima parte, quella dell'anonymizer);
  - `benchmarks/anonymizer_rules.py`.
- File di configurazione toccati (solo configurazione degli strumenti, nessuna dipendenza):
  - `services/anonymizer/pyproject.toml`, `[tool.mypy]`: `mypy_path = "$MYPY_CONFIG_FILE_DIR:$MYPY_CONFIG_FILE_DIR/../../eval/anonymization"`, così `mypy` con la configurazione dell'anonymizer risolve sia `llw_anonymizer` sia `llw_eval_anon`;
  - `services/core/pyproject.toml`, `[tool.mypy]`: aggiunta di `$MYPY_CONFIG_FILE_DIR/../../eval/anonymization` a `mypy_path`, perché i test di sicurezza importeranno `llw_eval_anon`;
  - `tests/security/conftest.py`: aggiunta di `eval/anonymization` a `sys.path`;
  - `uv.lock` dei due servizi **invariati**.
- Convenzioni (le stesse di 003/004):
  - codice in inglese, testi per l'utente e messaggi di `run.ps1` in italiano;
  - `.ps1` in ASCII puro;
  - nessun contenuto in stdout, nei log, nei messaggi d'eccezione o negli assert: i test che cercano un valore usano `pytest.fail("<messaggio fisso>")`, mai `assert value not in text`;
  - mai `--showlocals` né `-l`;
  - `mypy --strict`, `ruff check` e `ruff format --check` anche su `eval/anonymization` e `benchmarks/`;
  - **nessuna nuova dipendenza**: regole, generatore e metriche usano solo la stdlib (`re`, `random`, `json`, `hashlib`, `dataclasses`, `datetime`, `unicodedata`). Se l'implementer ritiene necessaria una dipendenza, si ferma e chiede (WORKFLOW §7).

### Decisione: nessun endpoint "solo regole"; eval in-process

`eval-anon` importa `llw_anonymizer.rules.detect` e `llw_anonymizer.pseudonymize.pseudonymize` direttamente sull'host, con `uv run --project services/anonymizer`. Motivi:
1. Un endpoint interno o una variabile d'ambiente che rende `/analyze` operativo con le sole regole è proprio la strada che non deve esistere: basterebbe un errore di configurazione perché il core, nella fase 5, ricevesse un 200 senza i nomi di persona mascherati.
2. La valutazione non ha bisogno di rete, container o stack attivo: gira in CI come i test unit.
3. Il benchmark NF-05 della parte regole è più preciso in-process, perché esclude HTTP e serializzazione.

Conseguenze:
- `main.py` non importa `rules` né `pseudonymize` in questo piano;
- un test verifica che `/analyze` risponda 501 anche con un testo pieno di entità rilevabili e qualunque sia l'ambiente (passo 10).

### Decisione: corpus generato e versionato

Il corpus (`corpus/*.txt`) e `gold_entities.json` sono prodotti dal generatore e **committati**: il gold set si può rivedere nel diff e resta stabile tra le macchine. Un test rigenera tutto con lo stesso seed e confronta i byte (passo 2).

Il generatore **non** importa `llw_anonymizer`: CF, P.IVA e IBAN sintetici sono calcolati da `synth_codes.py`, un'implementazione indipendente da quella delle regole, così un errore comune a entrambe non passa inosservato. I due lati condividono soltanto vettori di test calcolati a mano e documentati nei test.

I casi limite sono scritti a mano in `edge_cases.py` come sequenza di segmenti (testo libero oppure entità/decoy etichettati); il generatore li concatena e calcola gli offset, così non ci sono offset scritti a mano.

### Tipi di entità e pseudonimi (proposta, D5)

| Tipo (`EntityType`) | Pseudonimo | Fase | Note |
|---|---|---|---|
| `CF` | `[CF_n]` | 4a | Persona fisica, 16 caratteri |
| `PIVA` | `[PIVA_n]` | 4a | 11 cifre; comprende il codice fiscale numerico delle società, che ha lo stesso checksum |
| `IBAN` | `[IBAN_n]` | 4a | Con o senza spazi a gruppi di 4 |
| `RG` | `[RG_n]` | 4a | Numeri di ruolo e di procedimento (D3) |
| `TARGA` | `[TARGA_n]` | 4a | D4 |
| `TELEFONO` | `[TELEFONO_n]` | 4a | Fissi, mobili, fax, con prefisso internazionale facoltativo |
| `EMAIL` | `[EMAIL_n]` | 4a | Comprese le PEC |
| `DATA_NASCITA` (o `DATA`, D2) | `[DATA_NASCITA_n]` | 4a | D2 |
| `PERSONA`, `SOCIETA`, `INDIRIZZO` | `[PERSONA_n]`, … | 4b | Nel gold set già adesso (D9), non soggetti a gate fino al piano 006 |

### Punteggi delle regole (proposta)

| Esito | `score` |
|---|---|
| Struttura e checksum validi (CF, P.IVA, IBAN) | 1.0 |
| Struttura valida, checksum errato, mascherato per D1 | 0.6 |
| Riconoscimento che dipende da una parola chiave di contesto (P.IVA con checksum errato, targa non standard, telefono, RG) | 0.9 |
| Email, data valida nel calendario | 1.0 |

`source` è sempre `"rule"`.

## Passi

Ogni passo è un commit. I comandi si eseguono dalla radice del repository in PowerShell 5.1. I test dell'anonymizer usano `uv run --directory services/anonymizer pytest …`; quelli dell'eval usano `uv run --project services/anonymizer pytest eval/anonymization/tests …`; quelli di sicurezza usano `uv run --project services/core pytest tests/security …`, come in CI.

### 1. Formato del gold set e metriche (senza corpus né regole)

- File:
  - `.gitattributes` (nuovo);
  - `eval/anonymization/llw_eval_anon/__init__.py`, `gold.py`, `metrics.py`;
  - `eval/anonymization/tests/conftest.py` (aggiunge `eval/anonymization` e `services/anonymizer` a `sys.path`), `test_gold_schema.py`, `test_metrics.py`;
  - `services/anonymizer/pyproject.toml` (solo `mypy_path`);
  - rimozione di `eval/anonymization/.gitkeep`.
- `gold.py`: dataclass `frozen` con `repr=False` sui valori:
  - `GoldEntity(type: str, start: int, end: int, value: str, variant: str)`. `variant` descrive la forma: per esempio `plain`, `omocodia`, `lowercase`, `spaced`, `checksum_invalid`, `context_keyword`, `intl_prefix`, `pec`, `title`, `inverted`;
  - `Decoy(kind: str, start: int, end: int)`: sequenze che **non** vanno mascherate (riferimenti normativi, citazioni giurisprudenziali, importi, numeri di protocollo con checksum errato, articoli di codice, date non di nascita se D2 = A);
  - `GoldDocument(doc_id, kind, file, sha256, entities, decoys)`;
  - `GoldSet(schema_version: int, generator: str, seed: int, synthetic: bool, documents)`.
  - `load_gold(path) -> GoldSet` valida:
    - `synthetic is True`;
    - per ogni documento lo SHA-256 del file corrisponde: altrimenti `GoldError("corpus alterato: <doc_id>")`, senza contenuti;
    - `text[start:end] == value` per ogni entità;
    - span dentro il testo e nessuna sovrapposizione tra entità dello stesso documento;
    - tipi appartenenti all'elenco della tabella dei tipi.
  - Il file si legge con `open(..., encoding="utf-8", newline="")`: gli offset sono indici di stringa Python su testo con fine riga `\n`.
- `metrics.py`, funzioni pure:
  - `Prediction(type, start, end)`;
  - `evaluate(gold: GoldSet, predict: Callable[[str], Sequence[Prediction]], types: Collection[str]) -> Report`.
  - Regole di confronto (proposta, D6):
    - **recall per tipo**: un'entità gold di tipo T è trovata se una predizione dello **stesso tipo** la copre interamente (`p.start <= g.start and p.end >= g.end`). Una mascheratura più larga è accettabile, mentre una mascheratura parziale lascia una parte del dato: conta come FN;
    - **precision per tipo**: una predizione di tipo T è TP se si sovrappone a un'entità gold di tipo T; altrimenti è FP, e se cade su un decoy viene contata anche in `fp_on_decoys`;
    - **fuga (indipendente dal tipo)**: un'entità gold è "fuggita" se uno qualunque dei suoi caratteri non è coperto da **nessuna** predizione, di qualunque tipo. `docs_with_leak` è la percentuale di documenti con almeno una fuga, calcolata sia sui soli tipi valutati sia su tutti i tipi;
    - nessuna divisione per zero: `recall = None` se `support == 0`.
  - `Report` è serializzabile in JSON e contiene solo `doc_id`, tipi, offset e conteggi, **mai valori o testo**.
- `.gitattributes`: fine riga LF per il corpus e per i JSON dell'eval.
- Test:
  - un gold giocattolo costruito in `tmp_path`: sha errato → `GoldError`; `text[start:end]` diverso → errore; sovrapposizione → errore; `synthetic: false` → errore;
  - metriche su casi costruiti a mano: copertura esatta, predizione più larga (TP), predizione parziale (FN e fuga), tipo sbagliato che copre (FN per tipo ma niente fuga), FP su decoy, support zero;
  - `repr(GoldEntity)` non contiene il valore (marker, `pytest.fail` fisso);
  - `json.dumps(report)` non contiene i valori del gold giocattolo.
- Verifica:
  ```powershell
  uv run --project services/anonymizer pytest eval/anonymization/tests -v
  uv run --project services/anonymizer ruff check --config services/anonymizer/pyproject.toml eval/anonymization
  uv run --project services/anonymizer ruff format --check --config services/anonymizer/pyproject.toml eval/anonymization
  uv run --project services/anonymizer mypy --config-file services/anonymizer/pyproject.toml eval/anonymization
  .\run.ps1 test
  ```

### 2. Generatore sintetico, corpus e `gold_entities.json` (prima delle regole)

- File:
  - `eval/anonymization/llw_eval_anon/synth_codes.py`, `vocab.py`, `templates.py`, `edge_cases.py`, `generator.py`;
  - `eval/anonymization/generate.py`;
  - `eval/anonymization/corpus/*.txt` e `eval/anonymization/gold_entities.json` (generati e committati);
  - `eval/anonymization/tests/test_synth_codes.py`, `test_generator.py`.
- `synth_codes.py`, implementazione indipendente dalle regole:
  - CF: cognome e nome secondo le regole delle consonanti e delle vocali, anno, mese (`ABCDEHLMPRST`), giorno (+40 per il sesso femminile), codice catastale da `vocab.py`, carattere di controllo con le tabelle dei caratteri pari e dispari; variante con omocodia (sostituzione, partendo da destra, delle cifre nelle posizioni 7, 8, 10, 11, 13, 14, 15 con `LMNPQRSTUV` e ricalcolo del controllo);
  - P.IVA: 7 cifre di matricola, codice ufficio (001–100, 120, 121, 888, 999) e cifra di controllo (algoritmo di Luhn);
  - IBAN IT: CIN, ABI, CAB, conto di 12 caratteri, check digit ISO 7064 mod 97-10; ABI presi da un elenco fittizio dichiarato in `vocab.py` (D7);
  - varianti errate: un carattere modificato senza ricalcolare il controllo, per i casi `checksum_invalid` e per i decoy.
- `vocab.py`:
  - nomi e cognomi italiani comuni scritti a mano, ragioni sociali inventate (per esempio "Alfa Costruzioni S.r.l."), un piccolo elenco di codici catastali pubblici (Roma H501, Milano F205, …), vie generiche;
  - domini email **solo riservati** (RFC 2606/6761): `example.com`, `example.org`, `example.net`, `*.example`, `*.test`; le PEC usano sottodomini come `pec.example.com`;
  - nessun dato reale di clienti (INV-7).
- `templates.py`: modelli di testo con segnaposto tipizzati per quattro tipi di documento:
  - **atti** (citazione, comparsa, decreto ingiuntivo, ricorso): intestazioni con parti, CF, avvocati con PEC, "R.G. n. …", riferimenti normativi e giurisprudenziali come decoy;
  - **contratti** (locazione, compravendita, appalto): parti con CF/P.IVA, IBAN per i pagamenti, targhe (compravendita di veicoli), importi come decoy;
  - **email**: firme con telefono, cellulare, email, P.IVA dello studio, riferimenti a pratiche ("ns. rif. RG …");
  - **verbali** (udienza, assemblea, sinistro): date di nascita, luoghi, targhe dei veicoli, numeri di procedimento penale (R.G.N.R.), telefoni dei testimoni.
- `generator.py`:
  - `random.Random(seed)` con seed fisso (proposta `20261110`) scritto nel gold set;
  - il testo si costruisce concatenando pezzi e registrando gli offset **durante** la costruzione, mai cercando le stringhe a posteriori;
  - quantità minime garantite e verificate da test (proposta): 120 documenti (30 per tipo); per CF, P.IVA e IBAN almeno 150 occorrenze ciascuno; per RG, TARGA, TELEFONO, EMAIL e DATA_NASCITA almeno 80; almeno 150 decoy; almeno il 15% di varianti per i tipi che le prevedono (omocodia, minuscolo, IBAN con spazi, `+39`/`0039`, PEC, `R.G.` con e senza punti);
  - lo stesso valore ripetuto più volte nello stesso documento (in almeno 30 documenti), anche in forme diverse (CF maiuscolo e minuscolo, IBAN con e senza spazi), per verificare la stabilità del pseudonimo al passo 9;
  - entità ai bordi: inizio e fine del testo, prima di un punto o di una parentesi, dopo un a capo;
  - documento `bench-2000` di circa 2.000 parole, con densità realistica, incluso nel gold set.
- `edge_cases.py` → `corpus/edge-cases.txt`. Segmenti scritti a mano, che comprendono almeno:
  - CF con omocodia, in minuscolo, preceduto da "C.F.:" senza spazio, a fine frase;
  - CF e IBAN con checksum errato (etichetta secondo D1);
  - IBAN a gruppi di 4 separati da spazi e IBAN su una riga sola;
  - P.IVA preceduta da "P.IVA", "P. IVA", "partita IVA", "C.F./P.IVA" e un numero di 11 cifre con checksum errato in un contesto di protocollo (decoy);
  - telefoni `+39 06 1234567`, `0039 333 1234567`, `333-1234567`, `333.123.4567`; numeri lunghi che **non** sono telefoni (importi, protocolli);
  - email con sottodominio, con `+` e con trattino;
  - `R.G. n. 1234/2025`, `RG 1234/2025`, `n. 1234/2025 R.G.`, `R.G.N.R. n. 5678/2024`, `N. 12/2025 R.G.E.`, `R.G.L. n. 345/2023`, `Reg. Gen. n. 99/2025`, `proc. n. 1234/2025`, `D.I. n. 567/2025` (D3);
  - decoy: `L. 241/1990`, `D.Lgs. n. 196/2003`, `Reg. (UE) 2016/679`, `art. 1453 c.c.`, `Cass. civ., sez. III, n. 12345/2020`, `Cons. Stato n. 1234/2021`, `€ 12.345,67`;
  - targhe `AB123CD`, `AB 123 CD`, in minuscolo, e un codice prodotto simile che non è una targa (D4);
  - date di nascita "nato a Roma il 12/03/1980", "nata il 1° gennaio 1975", "data di nascita: 03.04.1990"; date di udienza, di stipula e di scadenza (decoy se D2 = A).
- `generate.py`:
  - senza argomenti rigenera corpus e gold;
  - `--check` rigenera in una cartella temporanea e confronta byte per byte (exit 1 con il solo elenco dei file diversi);
  - stampa solo conteggi.
- Test:
  - `test_synth_codes.py`: vettori calcolati a mano e commentati nel test (almeno 3 CF, di cui 2 con omocodia, 3 P.IVA e l'IBAN di esempio pubblicato per l'Italia nel registro IBAN di SWIFT); ogni codice generato ha la struttura attesa; le varianti `checksum_invalid` falliscono il proprio checksum;
  - `test_generator.py`:
    - `generate.py --check` restituisce 0 (corpus committato coerente con il generatore);
    - `load_gold` accetta il gold set (offset e SHA-256 coerenti);
    - quantità minime per tipo, per variante e per decoy;
    - ogni email usa un dominio riservato;
    - nessun dominio di posta pubblico comune (elenco breve: `gmail.`, `libero.it`, `pec.it`, `legalmail.it`, …) e nessun prefisso di chiave `sk-` compare nel corpus;
    - nessuna entità sovrapposta a un decoy;
    - nessun modulo di `llw_eval_anon` importa `llw_anonymizer` (controllo con `ast`).
- Verifica:
  ```powershell
  uv run --project services/anonymizer python eval/anonymization/generate.py --check
  uv run --project services/anonymizer pytest eval/anonymization/tests -v
  uv run --project services/core python tests/security/check_secrets.py
  git status
  ```

### 3. `run_eval.py`, baseline, soglie, `.\run.ps1 eval-anon` e job CI (rilevatore vuoto)

- File:
  - `services/anonymizer/llw_anonymizer/entities.py` (nuovo): `class EntityType(StrEnum)` con i tipi della tabella; `@dataclass(frozen=True, slots=True) class Span(type: EntityType, start: int, end: int, score: float)`. Lo `Span` **non** contiene il valore, che si ricava dal testo; il docstring precisa che gli offset sono indici di code point Python (R8);
  - `services/anonymizer/llw_anonymizer/rules/__init__.py` (nuovo): `class RulesError(Exception)` e `def detect(text: str) -> list[Span]`, che per ora restituisce `[]`;
  - `eval/anonymization/llw_eval_anon/baseline.py`, `cli.py`, `eval/anonymization/run_eval.py`;
  - `eval/anonymization/thresholds.json`, `eval/anonymization/baseline.json`;
  - `eval/anonymization/tests/test_baseline.py`;
  - `run.ps1`, `.github/workflows/ci.yml`.
- `thresholds.json` (proposta, D6):
  ```json
  {
    "gated_types": [],
    "recall_floor": {"CF": 0.99, "PIVA": 0.99, "IBAN": 0.99},
    "precision_floor": 0.85,
    "recall_tolerance": 0.0
  }
  ```
  `gated_types` cresce a ogni passo delle regole. I floor valgono solo per i tipi in `gated_types`.
- `baseline.json`: `schema_version`, `corpus_digest` (SHA-256 di `gold_entities.json` e dei file del corpus), `plan` (`"005"`), per tipo `support`, `recall`, `precision`, più `docs_with_leak`. Nessun valore delle entità.
- `run_eval.py` / `cli.py`:
  - senza argomenti: carica il gold, esegue `detect` su ogni documento, calcola il `Report`, stampa una tabella per tipo (tipo, support, TP, FN, FP, precision, recall, `gated`) e `docs_with_leak`; per i FN e gli FP stampa solo `doc_id:start-end:tipo`, **mai il testo**;
  - **gate**, exit 1 se:
    - `corpus_digest` diverso da quello della baseline ("corpus cambiato: rigenerare la baseline con --update-baseline e motivarlo nel piano");
    - per un tipo in `gated_types`, `recall < baseline.recall - recall_tolerance`;
    - per un tipo in `gated_types`, la recall è sotto `recall_floor` (se definito) o la precision è sotto `precision_floor`;
  - `--update-baseline`: riscrive `baseline.json` solo se nessuna recall dei tipi soggetti a gate scende rispetto alla baseline esistente sullo stesso corpus; se il corpus è cambiato, aggiorna e stampa un avviso. Abbassare la baseline richiede una modifica manuale del file, motivata nel piano e vista in review;
  - `--json <path>`: scrive il `Report` completo (senza valori) per il Log.
  - Messaggi all'utente in italiano.
- `run.ps1`:
  - `eval-anon` esce dall'elenco degli stub;
  - `Invoke-EvalAnon`: `uv run --project services/anonymizer pytest eval/anonymization/tests`, poi `uv run --project services/anonymizer python eval/anonymization/run_eval.py`; exit code propagato;
  - usage aggiornato ("Valutazione anonymizer: precision e recall sul gold set sintetico");
  - nessun parametro nuovo: l'aggiornamento della baseline si fa con il comando `uv` diretto, documentato in `docs/operations.md`;
  - file ASCII, verificato da `test_run_ps1_static.py`.
- `ci.yml`: nuovo job `eval-anon` (stessa versione di uv, `uv sync --locked --project services/anonymizer`):
  - `ruff check`, `ruff format --check` e `mypy` su `eval/anonymization` con la configurazione dell'anonymizer;
  - `python eval/anonymization/generate.py --check`;
  - `pytest eval/anonymization/tests`;
  - `python eval/anonymization/run_eval.py`.
  - Nessuna nuova action né permesso: restano `actions/checkout@v4`, `astral-sh/setup-uv@v6`, `permissions: contents: read`.
- Baseline iniziale: generata con `detect` vuoto (recall 0 per tutti i tipi, `gated_types` vuoto). Il commit dimostra che l'eval funziona prima di qualunque regola.
- Test (`test_baseline.py`, con gold, baseline e soglie giocattolo in `tmp_path` e un `predict` finto):
  - recall in calo su un tipo soggetto a gate → exit 1;
  - recall in calo su un tipo non soggetto a gate → exit 0 con avviso;
  - floor non rispettato → exit 1;
  - `corpus_digest` diverso → exit 1;
  - `--update-baseline` con recall in calo → rifiutato, file invariato;
  - l'output (stdout e `--json`) non contiene i valori del gold (`pytest.fail` fisso).
- Verifica:
  ```powershell
  .\run.ps1 eval-anon
  uv run --project services/core pytest tests/security/test_run_ps1_static.py -v
  .\run.ps1 test
  ```

### 4. Validatori: CF con omocodia, P.IVA, IBAN mod 97

- File: `services/anonymizer/llw_anonymizer/rules/checksums.py`, `services/anonymizer/tests/test_checksums.py`.
- Funzioni pure, che restituiscono `bool` e non sollevano eccezioni con qualunque `str`:
  - `cf_is_well_formed(s)`: 16 caratteri, struttura `[A-Z]{6}[0-9LMNPQRSTUV]{2}[ABCDEHLMPRST][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]` dopo `upper()`; giorno 1–31 o 41–71 dopo aver ricondotto le lettere di omocodia a cifre;
  - `cf_check_char(s15) -> str` e `cf_is_valid(s)` (struttura e carattere di controllo; l'omocodia è gestita perché il controllo si calcola sui caratteri così come compaiono);
  - `piva_is_valid(s)`: 11 cifre, checksum di Luhn; rifiuta `00000000000`;
  - `iban_is_valid(s)`: rimozione degli spazi, `upper()`, lunghezza per paese da una tabella (almeno IT 27, SM 27, VA 22, DE 22, FR 27, ES 24, AT 20, CH 21, GB 22, NL 18, BE 16), spostamento dei primi 4 caratteri in coda, lettere → numeri, `int(...) % 97 == 1`.
- Test:
  - vettori calcolati a mano, **diversi** da quelli di `test_synth_codes.py` dove possibile, con un commento sul calcolo;
  - tutti i CF, P.IVA e IBAN validi del gold set passano e tutti quelli `checksum_invalid` falliscono (controllo incrociato con il generatore indipendente);
  - stringhe vuote, troppo lunghe, non ASCII, con caratteri di controllo → `False` senza eccezioni.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_checksums.py -v
  ```

### 5. Rilevatori CF, P.IVA, IBAN e risoluzione delle sovrapposizioni

- File:
  - `services/anonymizer/llw_anonymizer/rules/cf.py`, `piva.py`, `iban.py`, `overlap.py`, `rules/__init__.py`;
  - `services/anonymizer/tests/test_rules_cf_piva_iban.py`, `test_overlap.py`;
  - `eval/anonymization/thresholds.json` (`gated_types`: `CF`, `PIVA`, `IBAN`), `eval/anonymization/baseline.json`.
- Regole (regex compilate a livello di modulo, con confini `(?<![A-Za-z0-9])` e `(?![A-Za-z0-9])`, **senza quantificatori annidati**):
  - CF: candidato con la struttura di `cf_is_well_formed`, senza distinzione tra maiuscole e minuscole. Checksum valido → `score 1.0`; checksum errato → secondo D1 (proposta A: `score 0.6`, mascherato);
  - P.IVA: 11 cifre isolate. Checksum valido → `1.0`. Checksum errato → mascherato con `0.9` **solo** se entro 20 caratteri prima c'è una parola chiave (`P.IVA`, `P. IVA`, `partita IVA`, `P.I.`, `C.F./P.IVA`, `codice fiscale`, senza distinzione tra maiuscole e minuscole); altrimenti ignorato (decoy di protocollo);
  - IBAN: codice paese della tabella, 2 cifre, poi il resto con spazi singoli facoltativi tra gruppi di 4. La lunghezza normalizzata deve coincidere con quella del paese. mod 97 valido → `1.0`; errato → secondo D1 (proposta A: `0.6` solo per la struttura italiana stretta `IT\d{2}[A-Z]\d{10}[0-9A-Z]{12}`, altrimenti ignorato).
- `overlap.py`, `resolve(spans) -> list[Span]`: ordina per `start`; tra due span sovrapposti vince il più lungo, a parità di lunghezza lo `score` più alto, a parità di score la priorità `IBAN > CF > PIVA > EMAIL > TELEFONO > RG > TARGA > DATA_NASCITA`. Il risultato è senza sovrapposizioni e ordinato.
- `detect(text)`: esegue tutte le regole, applica `resolve`, restituisce la lista. In caso di eccezione interna solleva `RulesError()` **senza messaggio e senza causa** (`raise RulesError() from None`).
- Test:
  - positivi e negativi per ogni regola, con le varianti del passo 2;
  - P.IVA dentro un IBAN → vince l'IBAN;
  - 11 cifre con checksum errato senza parola chiave → nessuno span;
  - CF dentro una parola più lunga → nessuno span;
  - `resolve` è idempotente e deterministico.
- Aggiornamento della baseline: `uv run --project services/anonymizer python eval/anonymization/run_eval.py --update-baseline`. Attesi (proposta, NF-04): recall di CF, P.IVA e IBAN ≥ 0.99; precision ≥ 0.85.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_rules_cf_piva_iban.py tests/test_overlap.py -v
  .\run.ps1 eval-anon
  .\run.ps1 test
  ```

### 6. Email e telefoni

- File: `services/anonymizer/llw_anonymizer/rules/contact.py`, `rules/__init__.py`, `services/anonymizer/tests/test_rules_contact.py`, `thresholds.json` (+ `EMAIL`, `TELEFONO`), `baseline.json`.
- Email: regex conservativa (parte locale `[A-Za-z0-9._%+-]{1,64}`, dominio con almeno un punto e TLD alfabetico di 2–24 caratteri), con confini; il punto finale di una frase non entra nello span.
- Telefoni (proposta, D5):
  - prefisso internazionale facoltativo (`+39`, `0039`, `(+39)`);
  - mobili: `3` seguito da 8 o 9 cifre, separatori facoltativi (spazio, `-`, `.`, `/`);
  - fissi: `0` seguito da 5–10 cifre, separatori facoltativi;
  - senza parola chiave (`tel`, `telefono`, `cell`, `cellulare`, `fax`, `mob`, `recapito`) entro 25 caratteri, il numero è accettato solo nella forma "tipica" (mobile a 10 cifre, oppure fisso con prefisso distrettuale seguito da un separatore). `score` 1.0 con parola chiave, 0.9 senza;
  - esclusi: sequenze precedute da `€`, `n.`, `prot.`, `art.`, o che fanno parte di una data o di un IBAN (gestito da `resolve`);
  - numeri esteri diversi da `+39`: solo con parola chiave [SUGGERIMENTO].
- Test: varianti del passo 2, decoy (importi, protocolli; le P.IVA valide **non** devono diventare telefoni: vince P.IVA per priorità), confini.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_rules_contact.py -v
  .\run.ps1 eval-anon
  ```

### 7. Numeri di procedimento (RG e simili) e targhe

- File: `services/anonymizer/llw_anonymizer/rules/proceedings.py`, `rules/plates.py`, `rules/__init__.py`, `services/anonymizer/tests/test_rules_proceedings_plates.py`, `thresholds.json` (+ `RG`, `TARGA`), `baseline.json`.
- RG (proposta, D3):
  - numero `\d{1,6}/\d{2}(\d{2})?` accettato **solo** con una sigla di registro entro una finestra corta (prima o dopo): `R.G.`, `RG`, `R.G.N.R.`, `RGNR`, `R.G.E.`, `R.G.L.`, `R.G.A.C.`, `N.R.G.`, `Reg. Gen.`, `ruolo generale`, `proc.`/`procedimento n.`, `D.I. n.`/`decreto ingiuntivo n.`, con o senza punti e spazi, senza distinzione tra maiuscole e minuscole;
  - lo span comprende **solo numero e anno**, non la sigla: la sigla resta leggibile per il modello cloud ("R.G. n. [RG_1]");
  - mai mascherati: citazioni giurisprudenziali (`Cass.`, `Cons. Stato`, `Corte cost.`, `C. App.` seguiti da "n."), riferimenti normativi (`L.`, `D.Lgs.`, `D.L.`, `D.P.R.`, `Reg. (UE)`, `Dir.`), articoli. Una parola chiave di esclusione **più vicina** al numero rispetto alla sigla di registro annulla il candidato;
  - `score` 0.9.
- Targhe (proposta, D4):
  - formato attuale delle autovetture `[A-HJ-NPR-TV-Z]{2}\s?\d{3}\s?[A-HJ-NPR-TV-Z]{2}` (escluse I, O, Q, U), senza distinzione tra maiuscole e minuscole, sempre;
  - altri formati (motocicli `AA 12345`, ciclomotori, vecchie targhe provinciali) solo con parola chiave `targa`, `targato`, `targata`, `tg.` entro 20 caratteri;
  - targhe estere fuori perimetro.
- Test: tutte le varianti e i decoy del passo 2 (in particolare `Reg. (UE) 2016/679` e `Cass. civ. … n. 12345/2020`, che **non** devono essere mascherati).
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_rules_proceedings_plates.py -v
  .\run.ps1 eval-anon
  ```

### 8. Date (secondo D2)

- File: `services/anonymizer/llw_anonymizer/rules/dates.py`, `rules/__init__.py`, `services/anonymizer/tests/test_rules_dates.py`, `thresholds.json` (+ `DATA_NASCITA` o `DATA`), `baseline.json`.
- Riconoscimento della data: `gg/mm/aaaa`, `gg-mm-aaaa`, `gg.mm.aaaa`, anno a 2 cifre, `12 marzo 1980`, `1° gennaio 1975`, `1 gen. 1975`; validazione di calendario con `datetime.date` (niente 31/02).
- Proposta A di D2: tipo `DATA_NASCITA`, mascherata solo se entro 60 caratteri prima c'è un contesto di nascita (`nato`, `nata`, `nati`, `data di nascita`, `d.n.`, `nato/a a … il`). "classe" (per esempio "classe 1980") **non** è un contesto: troppo ambiguo [SUGGERIMENTO]. Le altre date restano in chiaro (udienze, scadenze, stipula).
- Proposta B di D2: tipo `DATA`, tutte le date valide mascherate.
- Test: varianti e decoy del passo 2; date impossibili ignorate; una data dentro un CF o un RG non produce uno span separato (`resolve`).
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_rules_dates.py -v
  .\run.ps1 eval-anon
  ```

### 9. Pseudonimizzazione stabile e tabella di corrispondenza (INV-4, parte anonymizer)

- File:
  - `services/anonymizer/llw_anonymizer/pseudonymize.py` (nuovo);
  - `services/anonymizer/tests/test_pseudonymize.py`;
  - `tests/security/test_mapping_leak.py` (nuovo, prima parte);
  - `tests/security/conftest.py` (aggiunta di `eval/anonymization` a `sys.path`);
  - `services/core/pyproject.toml` (solo `mypy_path`, per il job `security` della CI);
  - `eval/anonymization/llw_eval_anon/cli.py`: controllo aggiuntivo di stabilità sul corpus.
- `pseudonymize.py`:
  - `normalize(type, value) -> str`:
    - CF, IBAN, TARGA: maiuscolo, senza spazi e trattini;
    - PIVA: sole cifre;
    - EMAIL: minuscolo;
    - TELEFONO: sole cifre, senza `+39`/`0039` iniziale;
    - RG: numero e anno a 4 cifre; gli anni a 2 cifre si interpretano con un pivot **fisso** (proposta: `00–69` → `20xx`, `70–99` → `19xx`), così il risultato non dipende dalla data di esecuzione;
    - date: ISO `aaaa-mm-gg`.
  - `@dataclass(frozen=True) class PseudonymizationResult`: `text: str = field(repr=False)`, `spans: tuple[Span, ...]`, `mapping: tuple[MappingEntry, ...] = field(repr=False)`. `__repr__` e `__str__` mostrano solo conteggi.
  - `def pseudonymize(text: str, spans: Sequence[Span]) -> PseudonymizationResult`:
    - pseudonimo `[<TIPO>_<n>]`, con `n` assegnato per tipo nell'ordine di prima comparsa;
    - stesso valore normalizzato → stesso pseudonimo in tutto il testo (F-14 limitato al testo);
    - se il testo contiene già token della forma `[<TIPO>_<n>]` (per esempio un testo incollato da un'altra anteprima), la numerazione riparte dal massimo `n` presente, così non nascono collisioni;
    - sostituzione da destra a sinistra; gli span si riferiscono al testo originale, come nel contratto `DetectedEntity`;
    - un `MappingEntry` (da `models.py`, `value` con `repr=False`) per ogni pseudonimo.
  - Nessun `logging`, `print` o messaggio d'eccezione con contenuto. Input non coerente (span fuori dal testo o sovrapposti) → `PseudonymizationError()` senza messaggio.
- `eval-anon`, controllo aggiuntivo (non sostituisce le metriche): per ogni documento del gold con valori ripetuti, tutte le occorrenze dello stesso valore normalizzato ricevono lo stesso pseudonimo e valori diversi ricevono pseudonimi diversi. Un fallimento produce exit 1 e stampa solo `doc_id`.
- Test (`test_pseudonymize.py`):
  - stesso CF due volte, una in minuscolo → stesso `[CF_1]`;
  - due IBAN diversi → `[IBAN_1]`, `[IBAN_2]`;
  - stesso IBAN con e senza spazi → stesso pseudonimo;
  - testo con `[CF_3]` già presente → il nuovo CF diventa `[CF_4]`;
  - output deterministico;
  - il testo pseudonimizzato non contiene alcun valore mascherato (`pytest.fail` fisso).
- `tests/security/test_mapping_leak.py` (INV-4, parte anonymizer; core e registro arrivano nella fase 5):
  - `repr()`, `str()` e `format()` di `PseudonymizationResult`, `MappingEntry`, `Span` e `GoldEntity` non contengono il valore (marker);
  - eseguendo `detect` + `pseudonymize` su tutto il corpus, con il logger root a `DEBUG` e cattura di stdout/stderr: nessun valore del gold compare;
  - `RulesError` e `PseudonymizationError` hanno `str()` vuoto e `__cause__` nullo; `__suppress_context__` è vero;
  - controllo statico (AST): i moduli `llw_anonymizer/rules/*.py` e `pseudonymize.py` non importano `logging` e non chiamano `print`;
  - fallimenti solo con `pytest.fail("<messaggio fisso>")`.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_pseudonymize.py -v
  uv run --project services/core pytest tests/security/test_mapping_leak.py -v
  uv run --project services/core mypy --config-file services/core/pyproject.toml tests/security
  .\run.ps1 eval-anon
  ```

### 10. Fail-closed di `/analyze` (INV-1, parte anonymizer) e INV-5

- File:
  - `tests/security/test_fail_closed.py` (nuovo, prima parte; la parte core arriva nella fase 5);
  - `tests/security/test_logs_no_pii.py` (estensione);
  - `services/anonymizer/tests/test_analyze_contract.py` (estensione, senza indebolire i test esistenti).
- `test_fail_closed.py`:
  - `/analyze` con un testo che contiene CF, IBAN, P.IVA, email e telefono validi (generati a runtime da `llw_eval_anon.synth_codes`) → **501**, corpo `{"error":"not_implemented","stub":true}`, nessun valore nel corpo;
  - lo stesso con variabili d'ambiente plausibili impostate con `monkeypatch` (`ANON_RULES_ONLY=1`, `ANONYMIZER_MODE=rules`, `ENABLE_ANALYZE=1`) → sempre 501: non esiste un interruttore;
  - controllo statico: `llw_anonymizer/main.py` non importa `llw_anonymizer.rules` né `llw_anonymizer.pseudonymize`. Il piano 006, che collegherà la pipeline, dovrà sostituire esplicitamente questo controllo con il proprio test di fail-closed [SUGGERIMENTO];
  - l'insieme delle route dell'app resta `{"/health", "/analyze"}`: nessun endpoint interno aggiunto.
- `test_logs_no_pii.py`, nuovo caso unit: `/analyze` con il marker accanto a entità sintetiche valide, più l'esecuzione in-process di `detect` e `pseudonymize` su un testo con il marker e con le entità → marker e valori assenti da log, stdout e stderr; controllo positivo su `analyze_rejected`.
- Verifica:
  ```powershell
  uv run --project services/core pytest tests/security/test_fail_closed.py tests/security/test_logs_no_pii.py -v
  .\run.ps1 test-security
  ```

### 11. Anti-ReDoS e benchmark NF-05 (parte regole)

- File: `services/anonymizer/tests/test_redos.py`, `benchmarks/anonymizer_rules.py`, rimozione di `benchmarks/.gitkeep`.
- `test_redos.py`: input patologici da 100.000 caratteri (sole cifre; cifre e spazi alternati; `A` ripetuta; `R.G. ` ripetuto; `@` e punti; cifre e `/` alternati) → `detect` termina in meno di 2 s per ciascun input [SUGGERIMENTO: soglia larga per non essere instabile in CI; misura con `time.perf_counter`].
- `benchmarks/anonymizer_rules.py`:
  - carica `bench-2000` dal gold, esegue `detect` + `pseudonymize` 5 volte di riscaldamento e 50 misurate;
  - stampa un JSON con `words`, `chars`, `entities`, `median_ms`, `p95_ms`, `python`, `platform`; nessun contenuto;
  - si esegue con `uv run --project services/anonymizer python benchmarks/anonymizer_rules.py`;
  - `ruff` e `mypy` con la configurazione dell'anonymizer, anche nel job CI `eval-anon` (solo lint e tipi, non l'esecuzione).
- Budget proposto (D8): `p95_ms ≤ 500` sulla macchina di sviluppo, cioè il 10% di NF-05 (< 5 s per 2.000 parole), lasciando il resto al modello del piano 006 e all'anteprima. Il valore misurato va nel Log. Non è un gate di CI.
- Verifica:
  ```powershell
  uv run --directory services/anonymizer pytest tests/test_redos.py -v
  uv run --project services/anonymizer python benchmarks/anonymizer_rules.py
  ```

### 12. Documentazione e Stato

- File: `docs/operations.md`, `CLAUDE.md` (tabella Comandi e Stato), `docs/plans/005-anonymizer-regole.md` (Log), `docs/TRD.md` §2.2 solo se D2 = A (vedi D2).
- `docs/operations.md`:
  - `.\run.ps1 eval-anon`: cosa misura, come leggere la tabella, significato di `gated` e `docs_with_leak`;
  - aggiornamento della baseline (`uv run --project services/anonymizer python eval/anonymization/run_eval.py --update-baseline`): quando è lecito, e che va motivato nel piano;
  - rigenerazione del corpus (`generate.py`, `--check`) e regola: mai dati reali nel corpus (INV-7);
  - limiti noti delle regole (R6, D3) e avvertenza: le metriche sul sintetico sovrastimano quelle reali (R1);
  - benchmark e valore misurato;
  - `/analyze` resta 501 fino al piano 006.
- `CLAUDE.md`:
  - tabella Comandi: `.\run.ps1 eval-anon` → "Implementato (gold set sintetico, gate sulla recall)";
  - Stato: "Piano 005 (anonymizer, regole deterministiche, fase 4a): completato, in attesa di review"; "Servizi implementati: … anonymizer con regole deterministiche e pseudonimizzazione come libreria; `/analyze` ancora 501 (piano 006)".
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

- [x] Il gold set e il generatore sono nella storia **prima** di qualunque regola: i commit dei passi 1–3 precedono quelli dei passi 4–8 (`git log --oneline --reverse main..feat/005-anonymizer-regole`).
- [x] `uv run --project services/anonymizer python eval/anonymization/generate.py --check` → exit 0; il gold set rispetta le quantità minime per tipo, variante e decoy (`test_generator.py`).
- [x] Il generatore non importa `llw_anonymizer` (test con `ast`); i vettori di `test_checksums.py` e `test_synth_codes.py` sono calcolati a mano e commentati.
- [x] Tutte le email del corpus usano domini riservati; `check_secrets.py` → 0.
- [x] `.\run.ps1 eval-anon` → exit 0 su `feat/005-anonymizer-regole`; stampa precision e recall per tipo senza valori né testo.
- [x] `.\run.ps1 eval-anon` → exit 1 se la recall di un tipo soggetto a gate scende sotto la baseline o sotto i floor NF-04, o se il corpus non coincide con la baseline (`test_baseline.py`).
- [~] Job CI `eval-anon` presente e verde (lint, tipi, `--check`, test, eval). Verificato con gli stessi comandi del job eseguiti in locale; non si fa push (decisione dell owner, vale per tutto il progetto): resta da vedere verde al primo push.
- [x] Recall di CF, P.IVA e IBAN ≥ 0.99 e precision ≥ 0.85 per ogni tipo soggetto a gate, registrate in `baseline.json`.
- [x] Sequenze con checksum errato trattate secondo D1, con test dedicati (CF, IBAN, 11 cifre di protocollo).
- [x] Citazioni giurisprudenziali e riferimenti normativi (`Reg. (UE) 2016/679`, `L. 241/1990`, `Cass. … n. 12345/2020`) non mascherati (test del passo 7 e `fp_on_decoys` nel report).
- [x] Pseudonimi `[TIPO_n]` stabili nel testo, deterministici e senza collisioni con token già presenti (`test_pseudonymize.py` e controllo di stabilità di `eval-anon`).
- [x] `test_mapping_leak.py` (parte anonymizer) verde: nessun valore in `repr`, log, stdout o eccezioni; i moduli di regole e pseudonimizzazione non usano `logging` né `print`.
- [x] `test_fail_closed.py` (parte anonymizer) verde: `/analyze` → 501 anche con entità valide e con variabili d'ambiente "solo regole"; route `{"/health", "/analyze"}`; `main.py` non importa le regole.
- [x] `test_logs_no_pii.py` esteso e verde.
- [x] `test_redos.py` verde; benchmark eseguito e `p95_ms` registrato nel Log (budget D8).
- [x] Nessuna nuova dipendenza: `uv.lock` dei due servizi invariati e sezioni `dependencies`/`dependency-groups` invariate (`git diff main -- services/anonymizer/uv.lock services/core/uv.lock` vuoto); nei `pyproject.toml` cambia solo `mypy_path`.
- [x] `compose.yml`, `Dockerfile` dell'anonymizer e reti invariati; `test_networks.py`, `test_secrets.py` e `test_webui_config.py` verdi senza modifiche.
- [x] Gate CI del job `security` verdi (comandi eseguiti in locale) (ruff, format, mypy e pytest su `tests/security`).
- [x] `.\run.ps1 test` e `.\run.ps1 test-security` verdi; `docs/operations.md` e `CLAUDE.md` aggiornati.

## Rischi e invarianti toccate

Invarianti:
- **INV-1**: `/analyze` resta 501, coperto da `test_fail_closed.py`. Nessun endpoint, flag o variabile che lo renda operativo con le sole regole.
- **INV-4**: la tabella di corrispondenza esiste per la prima volta come oggetto Python; `repr=False`, nessun log, test dedicato.
- **INV-5**: le regole e il pseudonimizzatore non loggano; `/analyze` continua a loggare solo conteggi; test esteso.
- **INV-7**: corpus sintetico, domini riservati, nessun dato reale; vedi R2.
- INV-2, INV-3, INV-6: nessuna modifica a reti, segreti o immagini.

Rischi:
- **R1. Gold set "facile".** Generatore e regole sono scritti dalla stessa squadra e il corpus rischia di contenere solo le forme che le regole conoscono. Mitigazioni:
  - gold scritto prima delle regole;
  - casi limite scritti a mano, con varianti e decoy espliciti;
  - generatore indipendente dalle regole;
  - in review, controllo a campione di 10 documenti del corpus.
  - Rischio residuo: le recall misurate sul sintetico sovrastimano quelle reali; va detto chiaramente in `docs/operations.md`.
- **R2. Codici sintetici validi che coincidono con codici reali.** Un CF, una P.IVA o un IBAN generati con checksum valido possono esistere davvero. Non sono dati di clienti né associati a persone reali, ma per prudenza si usano ABI fittizi, nomi generici e domini riservati (D7).
- **R3. Fine riga su Windows.** `core.autocrlf` può convertire il corpus in CRLF e spostare gli offset. Mitigazioni: `.gitattributes` con `eol=lf`, controllo SHA-256 in `load_gold` con un messaggio chiaro.
- **R4. ReDoS.** Regex con alternanze e separatori facoltativi possono degenerare su input lunghi. Mitigazioni: niente quantificatori annidati, confini espliciti, `test_redos.py`. Il limite di dimensione dell'input di `/analyze` va fissato nel piano 006.
- **R5. Falsi positivi che peggiorano la risposta cloud.** Mascherare date, numeri o riferimenti normativi rende il testo meno utile al modello. Mitigazioni: decoy nel gold, `fp_on_decoys` nel report, floor di precision. Le scelte di D2 e D3 bilanciano privacy e utilità.
- **R6. Falsi negativi su formati non previsti** (CF spezzato da un a capo o da spazi, IBAN con trattini, numeri scritti a parole). Restano fuori dalle regole e sono coperti dall'anteprima obbligatoria (F-11) e, in parte, dal modello del piano 006. Vanno elencati in `docs/operations.md` come limiti noti.
- **R7. Gate aggirabile aggiornando la baseline.** `--update-baseline` rifiuta i cali di recall; abbassare la baseline richiede una modifica manuale visibile nel diff e motivata nel piano. Il reviewer controlla ogni modifica di `baseline.json` e `thresholds.json`.
- **R8. Offset Python e anteprima futura.** Gli span sono indici di code point Python, mentre il core (fase 5) e Open WebUI potrebbero ragionare in UTF-16 o in byte. La conversione andrà gestita nella fase 5; qui lo si documenta nel docstring di `Span`.
- **R9. Numeri di procedimento ambigui.** Il numero di una sentenza del caso dello studio e quello di un precedente pubblicato hanno la stessa forma. La regola si basa sulle sigle di registro e lascia in chiaro le citazioni giurisprudenziali (D3).
- **R10. Import tra cartelle.** I test di sicurezza importano `llw_eval_anon` tramite `sys.path` e `mypy_path`. Se il job `security` della CI non trovasse il modulo, l'implementer corregge la configurazione (`mypy_path`, `conftest.py`) e non esclude i file da mypy.

## Domande aperte / ADR necessarie

Nessuna ADR necessaria: il piano non cambia invarianti, servizi, reti, porte, segreti o dipendenze. Applica il TRD §2.2 (punto 1 della pipeline) e lascia `/analyze` in errore esplicito, coerente con INV-1 e F-17. Restano queste decisioni dell'owner, **da prendere prima dell'approvazione** (D1–D5 e D9 determinano le etichette del gold set):

- **D1. CF e IBAN con checksum errato.**
  - Proposta A (privacy prima di tutto): se la struttura è stretta (CF con mese e giorno validi; IBAN italiano completo) ma il checksum è errato, la sequenza viene **mascherata** con `score` 0.6. Un CF con un errore di battitura identifica comunque la persona. Nel gold queste sequenze sono entità con `variant: checksum_invalid`.
  - Alternativa B: vengono ignorate e nel gold diventano decoy.
  - In entrambi i casi la P.IVA (11 cifre, struttura generica) con checksum errato si maschera solo con una parola chiave di contesto; altrimenti è un decoy (protocolli, numeri di pratica).
- **D2. Quali date.** TRD §2.2 dice "date", PRD F-10 dice "date di nascita".
  - Proposta A: solo le date di nascita (`DATA_NASCITA`, riconosciute dal contesto); le altre date (udienze, scadenze, stipula) restano in chiaro perché servono al modello cloud. Il passo 12 allinea la frase del TRD §2.2 a PRD F-10 ("date di nascita"): è un chiarimento senza ADR, se l'owner lo conferma.
  - Alternativa B: tutte le date valide mascherate come `DATA`.
- **D3. Numeri di procedimento.** Proposta: si mascherano i numeri con sigla di registro (`R.G.`, `R.G.N.R.`, `R.G.E.`, `R.G.L.`, `R.G.A.C.`, `N.R.G.`, `Reg. Gen.`, `proc. n.`, `D.I. n.`), solo numero e anno, non la sigla. Non si mascherano le citazioni giurisprudenziali (Cassazione, Consiglio di Stato, Corte costituzionale) né i riferimenti normativi. Da decidere: i numeri di **sentenza**, **cronologico** e **repertorio** del caso dello studio ("sent. n. 1234/2025 del Tribunale di …") vanno mascherati? Proposta: no in questa fase, perché senza contesto non si distinguono dai precedenti; vengono elencati come limite noto.
- **D4. Targhe.** Proposta: formato attuale delle autovetture sempre; motocicli, ciclomotori e targhe storiche solo con la parola "targa" vicina; targhe estere escluse.
- **D5. Nomi dei tipi e telefoni.** Proposta:
  - tipi in italiano come nella tabella (`TELEFONO`, `DATA_NASCITA`, `TARGA`, `PIVA`); il codice fiscale numerico delle società si etichetta come `PIVA`;
  - telefoni senza parola chiave mascherati solo nelle forme tipiche (passo 6); numeri esteri solo con parola chiave.
- **D6. Regole del gate.** Proposta:
  - tolleranza zero sulla recall dei tipi soggetti a gate rispetto alla baseline;
  - floor assoluti NF-04 (CF, P.IVA, IBAN ≥ 0.99) e precision ≥ 0.85 per tipo;
  - recall per tipo con copertura completa dello span; mascherature più larghe accettate;
  - baseline legata al digest del corpus; abbassamenti solo manuali e motivati.
- **D7. Codici sintetici validi** (R2). Va bene generare CF, P.IVA e IBAN con checksum valido (necessari per misurare la recall), con ABI fittizi e nomi generici? Alternativa più prudente: codici con checksum valido ma ABI e codici catastali palesemente inesistenti, a costo di un corpus meno realistico.
- **D8. Budget NF-05 della parte regole.** Proposta: `p95 ≤ 500 ms` per 2.000 parole sulla macchina di sviluppo, misurato e non bloccante in CI. L'hardware di riferimento di NF-05 è ancora `[DA CONFERMARE]` nel PRD.
- **D9. Gold set per il piano 006.** Proposta: PERSONA, SOCIETA e INDIRIZZO (con titoli "avv./dott./sig.", nome e cognome invertiti, maiuscolo) entrano già ora nel gold, non soggetti a gate, così il piano 006 parte da un riferimento già scritto. Conferma richiesta, perché aumenta il lavoro del passo 2.

### Decisioni dell'owner (2026-11-10)

- **D1 = A.** CF e IBAN con struttura corretta ma checksum errato vengono mascherati con `score` 0.6. La P.IVA con checksum errato si maschera solo se preceduta da una parola chiave.
- **D2 = A.** Si mascherano solo le date di nascita riconosciute dal contesto (`DATA_NASCITA`). Il TRD §2.2 va allineato al PRD F-10 (passo 12).
- **D3.** Come da proposta: numeri di procedimento con sigla di registro. Sentenza, cronologico e repertorio NON vengono mascherati (limite noto). Citazioni di sentenze e norme mai mascherate.
- **D4.** Come da proposta.
- **D5.** Come da proposta.
- **D6.** Come da proposta.
- **D7.** Approvato, con ABI fittizi e nomi generici.
- **D8.** `p95 <= 500 ms` per 2.000 parole, non bloccante in CI.
- **D9 = si.** PERSONA, SOCIETA e INDIRIZZO entrano gia nel gold set, senza gate.

## Log di implementazione

Branch `feat/005-anonymizer-regole`, un commit per passo (hash in `git log --oneline --reverse main..HEAD`):

| Passo | Commit | Esito |
|---|---|---|
| Approvazione e decisioni D1-D9 | `0a59ec1` | fatto |
| 1. Formato gold set e metriche | `0d6f7c3` | 16 test verdi |
| 2. Generatore, corpus, gold | `4fc3144` | 123 file, `--check` ok, 37 test eval verdi |
| 3. `eval-anon`, baseline, soglie, CI | `b1e4a4f` | baseline con rilevatore vuoto, 45 test eval |
| 4. Validatori | `f782b14` | 14 test |
| 5. CF, P.IVA, IBAN, overlap | `b5a2e44` | recall e precision 1,0 |
| 6. Email e telefoni | `8e3d44f` | recall e precision 1,0 |
| 7. RG e targhe | `b70d20a` | recall e precision 1,0 |
| 8. Date di nascita | `7b9a4b5` | recall e precision 1,0 |
| 9. Pseudonimizzazione, INV-4 | `1d9dee4` | stabilita verificata da `eval-anon` |
| 10. Fail-closed, INV-5 | `a9c6a72` | `/analyze` sempre 501 |
| 11. ReDoS e benchmark | `ee063e4` | 12 casi < 0,1 s; p95 2,91 ms |
| 12. Documentazione e Stato | (ultimo commit) | operations.md, CLAUDE.md, TRD 2.2 |

Verifiche finali (esito):
- `.\run.ps1 test`: ruff, format, mypy e pytest verdi (core 114 test, anonymizer 87 test).
- `.\run.ps1 test-security`: 103 passati, 12 saltati (runtime non richiesti nella parte statica) e 12 runtime passati con lo stack attivo (non toccato).
- `.\run.ps1 eval-anon`: exit 0. Per ciascuno degli 8 tipi coperti dalle regole: recall 1,0000 e precision 1,0000, `FPdecoy` 0, `docs_with_leak` 0,00% sui tipi valutati (CF 207, PIVA 169, IBAN 155, EMAIL 163, TELEFONO 171, RG 99, TARGA 94, DATA_NASCITA 100 entità). Su tutti i tipi la fuga e 100% perché PERSONA, SOCIETA e INDIRIZZO (D9) sono solo nel gold, per il piano 006.
- Benchmark NF-05 (regole): 2.022 parole, 14.276 caratteri, 67 entità, mediana 2,71 ms, p95 2,91 ms (budget D8: 500 ms), Windows 11, Python 3.12.14.
- `check_secrets.py` e `check_image_pins.py`: exit 0. `uv.lock`, `compose.yml` e `Dockerfile` invariati; nei `pyproject.toml` cambia solo `mypy_path`.
- `generate.py --check`: coerente (123 file). Comandi del job CI `eval-anon` eseguiti in locale; la CI su GitHub non e stata eseguita.

Deviazioni e note:
1. Le metriche perfette (1,0) dipendono dal corpus sintetico (R1): le regole sono state scritte dopo il gold, ma dallo stesso lavoro; il controllo a campione in review resta importante.
2. `generate.py --check` confronta in memoria i byte del generatore con i file committati, invece di rigenerare in una cartella temporanea: stessa garanzia, stampa solo i nomi dei file diversi.
3. `GoldDocument` ha anche il campo `text` (letto dal file di corpus, `repr=False`).
4. `cli.py` non importa `llw_anonymizer`: il rilevatore e il controllo di stabilita sono iniettati da `run_eval.py`, cosi nessun modulo di `llw_eval_anon` dipende dalle regole (verificato con `ast`). Il controllo di stabilita usa una normalizzazione indipendente da quella del pseudonimizzatore.
5. `to_iso` aggiunto a `rules/dates.py` per normalizzare le date nel pseudonimizzatore; `PseudonymizationResult` ha anche `pseudonyms` (un token per span) usato dal controllo di stabilita.
6. `services/anonymizer/tests/conftest.py` (nuovo) aggiunge `eval/anonymization` a `sys.path` per i test dei validatori sul gold set; le sezioni `pytest` dei `pyproject.toml` non sono cambiate.
7. Nel passo 8 un'asserzione di `test_rules_contact.py` ("nato il 03.04.1990" non e un telefono) e stata riscritta: la stringa ora e correttamente una `DATA_NASCITA`; l'intento (non e un telefono) e invariato, non e un test indebolito.
8. Il job CI `eval-anon` include `benchmarks` solo dal passo 11 (la cartella era vuota prima).
9. Non sono emerse decisioni nuove per l'owner.

Problemi aperti: CI GitHub non eseguita in questa sessione; limiti noti delle regole elencati in `docs/operations.md` (sentenze/cronologico/repertorio non mascherati, D3; 11 cifre valide sempre P.IVA; telefoni esteri non italiani senza parola chiave; offset in code point).

### Log giro 1 (correzioni dopo la review)

Commit `fix(...)` separati per tema, dopo `6942bc1`:
1. Telefoni esteri con parola chiave (D5) e confine di parola per `tel` ("telematico"): `contact.py`, `operations.md` corretto (il limite vale solo senza parola chiave).
2. DATA_NASCITA: il punto dopo un'abbreviazione (1-2 lettere, Prov., Sig., Dott., Avv., ...) non chiude piu il contesto ("S. Giovanni Rotondo", "Sesto S. Giovanni", "S. Maria Capua Vetere"); `;` chiude sempre il contesto; supportata la forma "n. il 03/04/90" e "n. a Roma il ...".
3. Overlap: su sovrapposizione parziale l'output e l'UNIONE con il tipo del vincitore (prima il perdente veniva scartato e i suoi caratteri restavano in chiaro). `test_overlap.py` non asseriva esplicitamente il comportamento sbagliato (solo "nessuna sovrapposizione"): e una correzione, nessun test indebolito. Aggiunti due test mirati e un test di proprieta (2.000 combinazioni casuali: ogni carattere coperto in ingresso resta coperto, nessuna sovrapposizione, idempotenza, indipendenza dall'ordine).
4. RG: `p.p. n.`, `proc. pen. n.`, `R.G. GIP`, `R.G. G.I.P.`, `RG GIP`, numero concatenato ("R.G. n. X e n. Y", "X, Y e Z").
5. TARGA: scartati i candidati minuscoli o con spazi se una coppia di lettere e una parola comune o un'unita (da, al, km, kg, ...); D4 invariata; "targa ab 123 cd" e "fk987lm" restano riconosciuti.
6. IBAN spezzato da un a capo (anche CRLF) ora supportato (`iban.py`, e `iban_is_valid` accetta ogni spazio bianco).
7. Stabilita in `run_eval.py` estesa a TELEFONO, RG e DATA_NASCITA con normalizzazione indipendente; `--update-baseline` non scrive se la stabilita fallisce (con test).
8. D7: esempi IBAN del corpus (IT, DE, GB, FR) sostituiti da IBAN sintetici con checksum valido e codici banca fittizi; corpus rigenerato. I vettori pubblicati del registro SWIFT restano solo nei test dei validatori come vettori di controllo (non sono nel corpus).
9. Nuovo documento del corpus `edge-cases-review1` (`review_cases.py`): le 60 frasi della verifica indipendente, etichettate (entita e decoy), cosi restano coperte dal gate. La riga "classe 1990" non e etichettata: e la scelta D2/passo 8 (la classe non e contesto di nascita), limite noto.
10. Job CI su GitHub: non si fa push (decisione dell owner per tutto il progetto). Il criterio e `[~]`: verificato con gli stessi comandi del job in locale, da vedere verde al primo push.

Baseline: aggiornata con `--update-baseline` dopo la rigenerazione del corpus (digest cambiato: nuovi IBAN e nuovo documento). Recall e precision dei documenti esistenti non sono scese (erano 1,0 e restano 1,0), quindi l'aggiornamento e lecito.

Metriche `eval-anon` prima (122 documenti) e dopo (123 documenti): per tutti gli 8 tipi recall 1,0000 e precision 1,0000, `FPdecoy` 0. Support dopo: CF 214, PIVA 173, IBAN 160, EMAIL 165, TELEFONO 180, RG 109, TARGA 98, DATA_NASCITA 108. `docs_with_leak` tipi valutati 0,00%.

Script indipendente del reviewer (60 frasi): prima recall 38/46 e 5 falsi positivi; dopo recall 45/46 e 0 falsi positivi (resta solo "classe 1990", D2). `gate.py`: un TARGA o un RG tolto fa uscire con exit 1; span piu larghi exit 0 (come previsto). Benchmark dopo: mediana 2,96 ms, p95 3,63 ms.

### Log giro 2 (terzo giro limitato ai telefoni, B1)

- B1: l'esclusione "n."/"n°"/"nr." in `contact.py` vale solo senza parola chiave telefonica nella finestra (le esclusioni `€`, `prot.`, `art.`, `euro` restano sempre). Aggiunta la parola chiave `utenza`. Gestito anche il prefisso con spazio interno ("00 39 06 1234567"), anche nella normalizzazione del pseudonimizzatore. Test per tutti i casi del reviewer e di non regressione ("prot. n. 0612345678", "fattura n. 3331234567" restano in chiaro).
- Documento di regressione: aggiunte le frasi dei telefoni del set del giro 2, etichettate. Il controllo di stabilita ha rivelato che la chiave indipendente in `run_eval.py` non gestiva "(+39)": corretta. Corpus rigenerato e baseline aggiornata (digest cambiato; recall e precision non scese: 1,0 su tutti i tipi, TELEFONO support 194).
- Limiti noti accettati e registrati in `docs/operations.md` (non corretti, decisione dell'owner del 2026-11-10): B2 (targhe maiuscole con spazi e coppia di lettere comune, "DL 456 MA", "AB 123 KM", senza "targa", da rivedere in un piano successivo) e i minori del giro 2 ("numero X del ruolo generale"; targhe con trattini e dentro codici prodotto; "Mte."; date notarili con numero a parole; CF e IBAN spezzati da spazi o trattini).

## Esito review

Giro 2 (2026-11-10, Opus): CHANGES REQUESTED, escalation all'owner. Bloccanti del giro 1 risolti; unione in overlap corretta (proprietà su 20.000 casi); nessun ReDoS; baseline legittima; nessun codice banca reale. Set indipendente nuovo: recall 50/61, 2 FP. Bloccanti: B1 'n.' esclude i telefoni anche con parola chiave; B2 filtro anti-prosa scarta targhe maiuscole con spazi. Decisione owner: terzo giro limitato a B1; B2 e minori come limiti noti.

Giro 3 (2026-11-10, Opus, limitato a B1 per decisione dell'owner): APPROVED. B1 risolto: 'n.', 'n°', 'nr.' escludono solo senza parola chiave telefonica; aggiunta 'utenza'; €, prot., art., euro escludono sempre. Prefisso '00 39' gestito con normalizzazione stabile (5 grafie → stesso pseudonimo); chiave '(+39)' corretta in run_eval.py. Baseline aggiornata legittimamente (recall 1,0, TELEFONO support 194). Nessun ReDoS; nessun test indebolito; verifiche locali verdi. Set indipendente di 20 frasi telefoniche: 13/13, 1 FP prudente ('utenza elettrica POD n.'). B2 e minori del giro 2: limiti noti accettati dall'owner. Job CI eval-anon da vedere verde al primo push.

## Voci aperte / seguiti

- B2: targhe maiuscole con spazi e coppie di lettere comuni ("DL 456 MA", "AB 123 KM") senza la parola "targa": limite accettato, da rivedere in un piano successivo.
- Minori del giro 2: "numero X del ruolo generale"; targhe con trattini o dentro codici prodotto; "Mte." e abbreviazioni di tre lettere nei luoghi di nascita; date notarili con il numero a parole; CF e IBAN spezzati da spazi o trattini.
- "utenza" come parola chiave scatta anche sulle utenze di luce e gas (falso positivo prudente).
- "nata la questione...; 10/10/2010": il contesto "nato/nata" fuori dal senso di nascita produce un falso positivo DATA_NASCITA.
- "classe 1990" non è contesto di nascita (D2): limite noto.
- Offset in code point Python: la conversione (UTF-16 o byte) va gestita nella fase 5.
- Job CI `eval-anon` da vedere verde al primo push.

Giro 1 (2026-11-10, Opus): CHANGES REQUESTED. Verifiche locali verdi; il gate blocca davvero i cali di recall; INV-1/4/5/7 rispettate; checksum corretti; nessun ReDoS su 23 input patologici. La verifica indipendente su 60 frasi dà recall 38/46 e 5 falsi positivi (rischio R1 confermato). Bloccanti: telefoni esteri con parola chiave (D5); confine di frase su 'S. Giovanni' che fa perdere DATA_NASCITA; overlap che scarta lo span perdente (fail-open). Minori: varianti RG, targhe 'da 100 km', 'tel' in 'telematico', contesto oltre ';', IBAN su due righe, stabilità su soli 5 tipi, ABI reali negli esempi, update-baseline con stabilità fallita, job CI non eseguito su GitHub.
