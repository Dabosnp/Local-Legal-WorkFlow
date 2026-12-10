# Operazioni

Guida operativa per l'installazione e la gestione del sistema. Le sezioni su aggiornamento, backup e ripristino sono da completare man mano che i relativi servizi vengono implementati.

## Prerequisiti

- Windows 11 con Docker Desktop (backend WSL2) avviato; PowerShell 5.1 (quello di Windows) o `pwsh`.
- `uv` (stessa versione della CI, 0.12.19) per i test.
- Memoria: i limiti dei container sono pensati per circa 24,5 GB (solo CPU): core 1 GB, anonymizer 3 GB (modello NER, piano 006; misurati circa 0,55 GB a riposo e 0,63 GB dopo un'analisi di 2.000 parole), litellm 1 GB, webui 2 GB, ollama 12 GB. Sono proposte da confermare.
- Spazio su disco: circa 6,5 GB per l'immagine di Open WebUI, 1,8 GB per LiteLLM, 1 GB per Ollama, circa 2,7 GB per l'immagine dell'anonymizer (PyTorch CPU e pesi del modello NER; `docker image inspect` riporta circa 4,2 GB perche' somma anche il contenuto compresso) e circa 1,4 + 1,2 GB per i due modelli di Ollama. L'anonymizer diventa healthy circa 20 s dopo l'avvio (caricamento del modello e verifica degli hash, `start_period` 120 s).

## Primo avvio

1. Copiare `.env.example` in `.env` e compilare almeno `ANTHROPIC_API_KEY` e `LITELLM_MASTER_KEY` (inizia con `sk-`, almeno 32 caratteri). I segnaposto `replace-me` e `sk-change-me` vengono rifiutati.
2. `.\run.ps1 up`: scrive i segreti in `secrets/`, costruisce le immagini, inizializza i volumi e avvia i 5 servizi. Con le immagini in cache richiede meno di 3 minuti (NF-07).
3. `.\run.ps1 models-pull`: scarica `LOCAL_MODEL` ed `EMBED_MODEL` (vedi sotto).
4. Aprire `http://127.0.0.1:3000` e creare l'utente amministratore di Open WebUI (il primo account creato e admin).

Altri comandi: `.\run.ps1 down` (non cancella mai i volumi), `.\run.ps1 logs`, `.\run.ps1 test`, `.\run.ps1 test-security`.

## Reti e servizi

| Rete | Tipo | Chi la usa |
|---|---|---|
| `internal` | interna (nessuna uscita) | webui, core, anonymizer, ollama |
| `llm` | interna | solo core e litellm |
| `edge` | normale, con la porta pubblicata | solo webui |
| `egress` | normale, con uscita verso internet | solo litellm (ollama solo durante `models-pull`) |

`webui` non raggiunge `litellm` (non e sulla rete `llm`). L'unica porta pubblicata e `BIND_ADDRESS:3000` verso la 8080 di webui. `webui` ha accesso a internet tramite `edge`: rischio accettato (ADR 004), mitigato disattivando telemetria, aggiornamenti e download.

## Segreti

- `run.ps1 up` scrive in `secrets/` (ignorata da git) `anthropic_api_key` e `litellm_master_key`, leggendo da `.env` solo le due righe corrispondenti. Genera, solo se assenti, `core_internal_key` (esadecimale, 32 byte) e `audit_db_key` (base64 di 32 byte).
- **`secrets/audit_db_key` non va mai cancellata ne rigenerata**: cifra il registro (ADR 003); senza di essa il database diventa illeggibile. Va inclusa nel backup, separata dai dati.
- `litellm` e `webui` hanno un wrapper di avvio fail-closed: se il file del segreto manca o e vuoto il container esce con errore invece di partire senza chiave. Se uno dei due non parte, controllare `secrets/` e rieseguire `.\run.ps1 up`.
- La cifratura a riposo del disco (BitLocker) e una domanda ancora aperta.
- Su Docker Desktop i permessi dei file in `secrets/` non sono applicati ai container (`uid/gid/mode` valgono solo in Swarm): la protezione e quella del profilo utente Windows.

## Download dei modelli

`.\run.ps1 models-pull` collega temporaneamente `ollama` alla rete `egress`, esegue `ollama pull` per i due modelli e lo scollega in un blocco `finally`; alla fine verifica che `ollama` non sia piu su `egress`. Se il comando viene interrotto (ad esempio con Ctrl+C o chiudendo la finestra) e `ollama` resta collegato, il successivo `.\run.ps1 up` lo scollega; in alternativa `docker network disconnect llw_egress <id>`. `test_egress.ps1` segnala una violazione se `ollama` e su `egress`.

## Archivio e indicizzazione (piano 008, ADR 012)

**Configurare.** `ARCHIVE_PATH` in `.env` indica la cartella dell'archivio (percorso Windows, anche con spazi); viene montata in sola lettura in `/archive` nel core. Se vuoto si usa `./archive-default` (cartella vuota). Un percorso inesistente fa fallire `up` (voluto: nessuna cartella viene creata). La struttura attesa e `Cliente/Fascicolo/...` (`ARCHIVE_PATH_PATTERN`); i file fuori schema vengono indicizzati con `fascicolo` vuoto. Si indicizzano solo `.pdf` e `.docx` (100 MB, 2.000 pagine, 15 minuti per documento); gli altri formati risultano `skipped`. Prima di indicizzare servono i modelli: `.\run.ps1 models-pull` (include `bge-m3:567m` al digest fissato in `config/ollama/models.lock.json`). Se nel `.env` c'e `EMBED_MODEL=bge-m3`, portarlo a `bge-m3:567m` o toglierlo (il core non lo legge piu, DEBT T-12).

**Primo avvio.** All'avvio del core il worker parte da solo, in background e a priorita bassa (`RAG_NUM_THREADS`, default 4): la chat resta utilizzabile ma e piu lenta finche l'indicizzazione e in corso. Misura sul PC di sviluppo (16 CPU logiche, 4 thread, solo CPU, dati sintetici): testo ~1,4 s/pagina, scansioni con OCR ~3,9 s/pagina, DOCX ~3 s a documento; 5.000 pagine (70 % testo, 30 % scansioni) circa 3 ore, budget 8 ore. Picco di memoria osservato 3,7 GiB nel container (la cache dei file e inclusa; il `mem_limit` del core e 4g). Per lasciare lavorare il worker fuori orario conviene avviare lo stack e lasciarlo acceso la notte del primo caricamento; la pianificazione automatica non esiste (DEBT T-29). Lo stato e l'indice stanno nel volume `rag-index` e non sono cifrati a riposo (DEBT T-28).

**Leggere lo stato.** `GET /rag/status` (solo admin Open WebUI) riporta stato e battito del worker, conteggi per stato (`indexed`, `queued`, `processing`, `failed`, `skipped`, `deleted`, `low_text`) e, paginati, i documenti con percorso relativo e codice di errore. Da riga di comando: `.\run.ps1 reindex` stampa soli conteggi e stato del worker (e avvia una reindicizzazione completa); `-Path Cliente/Fascicolo` limita la richiesta a una sottocartella (richiesta accettata, gia in attesa o percorso non valido).

**Cosa fare con gli stati e i codici.**
- `failed` con `encrypted`: il PDF e protetto da password; rimuovere la protezione e il file sara ripreso. `corrupted`: file illeggibile; sostituirlo. Dopo 3 tentativi falliti il documento resta `failed` finche il file non cambia o non si chiede un `reindex`.
- `skipped`: formato non supportato (`.doc`, `.odt`, email, `.p7m`) o file temporaneo: nessuna azione; il formato va segnalato per le interview con i clienti (DEBT F-25).
- `low_text`: la scansione ha prodotto poco testo (qualita bassa o pagine quasi vuote): il documento e indicizzato ma il suo contenuto e probabilmente incompleto; rifare la scansione a risoluzione maggiore.
- `mass_deletion_paused`: nell'ultimo giro risultavano cancellati oltre il 50 % dei documenti (o l'archivio era vuoto o smontato, ad esempio un disco di rete scollegato). Il worker non cancella nulla dall'indice finche l'archivio non e di nuovo plausibile; ricollegare l'archivio e attendere un giro di scansione (60 s) e controllare lo stato. Se i documenti sono stati cancellati davvero (oltre il 50 %), si esce dalla pausa con `.\run.ps1 confirm-deletions` (vedi "Domande sull'archivio"). `archive_unavailable`: la cartella non e raggiungibile.
- `embed_model_missing` / `embed_model_mismatch`: il modello di embedding non e presente o non coincide con il digest fissato; eseguire `.\run.ps1 models-pull`. Un cambio di modello, digest o chunker impone la ricostruzione completa dell'indice (automatica). `ollama_unavailable`: i documenti restano in coda senza consumare tentativi.

**Valutazione (`eval-rag`).** `.\run.ps1 eval-rag` genera il corpus sintetico in `.cache/llw-rag-eval/corpus` (circa un minuto), esegue i test, indicizza il corpus in un container usa-e-getta sulla rete interna (volume `llw_rag-eval`, ricreato a ogni esecuzione salvo `LLW_EVAL_REUSE_INDEX=1`, nessun segreto) e confronta le metriche con `eval/rag/thresholds.json`; richiede lo stack attivo e `models-pull`. Dura circa 25 minuti sul PC di sviluppo. Stato attuale: **esce con codice 1** perche `page_accuracy` sul dev e 0,9615 contro il gate 1,0 (DEBT T-33, accettato dall'owner); le altre metriche con gate sono rispettate. La baseline (dev e holdout, gold v1 e v2) e in `eval/rag/baseline.json`; i gate di non regressione (ADR 007) sono in `eval/rag/thresholds.json`. Con `LLW_EVAL_GENERATE=1` si misurano anche le citazioni, generando le risposte con `LOCAL_MODEL` (solo il nome del modello viene passato al container); con `LLW_EVAL_SPLITS=dev` si misura solo il dev (la taratura si fa sul dev; l'holdout si misura una volta per taratura). `benchmarks/rag_ingest.py` riassume i tempi misurati (`--report`).

## Domande sull'archivio (piano 009, ADR 013, ADR 007)

**Come si chiede.** Scegliere `archivio-locale` e scrivere la domanda in italiano. Per restringere la ricerca si possono anteporre filtri: `[cliente=Rossi] [fascicolo=2026-014] Qual e il termine di pagamento?` (corrispondenza per sottostringa, senza maiuscole). Conta solo l'ultimo messaggio dell'utente: la ricerca non usa lo storico della conversazione (DEBT).

**Cosa significa "non trovato".** Se nessun brano supera la soglia di pertinenza la risposta e "Nell'archivio non ho trovato nulla di pertinente", senza chiamare il modello. Non vuol dire che il fatto non esista: una domanda con parole molto diverse da quelle del documento puo non superare la soglia; riformulare o usare i filtri. Al contrario, una domanda "quasi pertinente" (stessa parte e stesso tipo di atto, ma un numero che non esiste) puo superare la soglia: in quel caso il modello deve dire che non risulta, e le citazioni vanno controllate (DEBT).

**Fonti e avvisi.** La risposta riporta `[1]`, `[2]`... e una sezione "Fonti verificate dal sistema" con percorso e pagina (`pag. 3`, `pagg. 3-4`) per i PDF, sezione e paragrafo (`sezione «Titolo», par. 12`) per i DOCX. Le citazioni che non corrispondono a un brano recuperato vengono tolte e segnalate con un avviso fisso; una risposta senza alcuna citazione valida riceve un avviso esplicito. Ogni citazione mostrata corrisponde a un brano effettivamente recuperato per quella domanda (INV-9).

**Errori espliciti.** `rag_index_missing` (indice non ancora creato: attendere l'indicizzazione), `rag_index_busy` (ricostruzione in corso), `rag_embed_not_ready` (`.\run.ps1 models-pull`), `rag_search_failed` (riprovare). Non c'e mai un ripiego silenzioso sul solo testo.

**Modalita cloud con archivio.** `archivio-cloud-anonimizzato` esegue la ricerca in locale, poi domanda e brani (con etichette `[Sn]` aggiunte dopo l'anonymizer) finiscono nella bozza. L'anteprima mostra anche la legenda delle fonti con i percorsi, solo in locale: nel testo inviato ci sono le etichette e non i percorsi. Dopo l'approvazione le etichette tornano percorsi e pagine nella risposta. Se non c'e nulla di pertinente o la ricerca fallisce non si crea alcuna bozza.

**Uscire da `mass_deletion_paused`.** Se i documenti sono stati cancellati davvero, `.\run.ps1 confirm-deletions` mostra quanti brani verrebbero rimossi e chiede di digitare il numero; non agisce con `archive_unavailable` (archivio non raggiungibile: ricollegarlo). Un archivio svuotato davvero (zero file) resta `archive_unavailable` (DEBT).

**Variabili (default tarati dall'ADR 007).** `TOP_K` 6, `RETRIEVAL_CANDIDATES` 6, `RELEVANCE_THRESHOLD` 0,54, `RELEVANCE_TEXT_MIN_SCORE` 7,0. `RERANK_ENABLED` deve restare 0 (nessun reranker): un valore vero fa fallire l'avvio del worker e va corretto in `.env`. La soglia BM25 dipende dalla dimensione dell'archivio: rimisurare su documenti reali prima dell'uso in studio (DEBT).

**Prima di aggiornare il core.** La nuova versione migra `llw.db` da v1 a v2 al primo avvio (colonna cifrata `drafts.sources_enc`). Copiare prima i volumi `core-data` e `rag-index` (`tar` da un container usa-e-getta che li monta in sola lettura, in `exports\`) e non usare `down -v`.

**Prova di runtime del retrieval.** `$env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_rag_retrieval_smoke.py tests/integration/test_rag_ingest.py -m docker -v` indicizza cinque documenti sintetici in un container isolato e fa cinque domande (tre con risposta, una filtrata, una senza risposta); non tocca lo stack ne i volumi. La prova nel browser (domanda con citazioni, senza risposta, con `[cliente=...]`, e una su `archivio-cloud-anonimizzato` con anteprima e approvazione) e a cura dell'owner. Lo scenario `test_archive_cloud_flow_with_mock_provider` richiede lo stack di prova con `ARCHIVE_PATH` sul corpus sintetico (altrimenti risponde 503): non va eseguito sullo stack con l'archivio reale.

## GPU

`USE_GPU=1` in `.env` aggiunge `compose.gpu.yml` (riserva delle GPU NVIDIA per ollama). Con la CPU non cambia nulla. Il file e verificato solo con `docker compose -f compose.yml -f compose.gpu.yml config -q`.

## Test di sicurezza

- `.\run.ps1 test-security` esegue sempre i test statici e unit; se i 5 container sono attivi esegue anche i test runtime (`pytest -m docker`) e `tests\security\test_egress.ps1`. Se lo stack e spento, stampa che la parte runtime e stata saltata.
- `test_egress.ps1`, per ogni cella: `RAGGIUNTO` (la sonda e riuscita), `BLOCCATO` (la sonda e stata eseguita ed e fallita; vale solo se il controllo interno dello stesso namespace e riuscito), `ERRORE` (la sonda non ha potuto girare o il suo controllo e fallito: risultato non valido, mai conteggiato come superato). Exit code: 0 conforme, 1 violazione, 2 almeno un ERRORE.
- Dopo ogni aggiornamento di Docker Desktop rieseguire `bash tests/security/spike_egress.sh` (ADR 004).

## Chat locale

### Modelli virtuali

Il core espone a Open WebUI tre modelli (`GET /v1/models`):

| Modello | Cosa fa oggi |
|---|---|
| `studio-locale` | Inoltra la chat a Ollama (`LOCAL_MODEL`), in streaming; nessuna chiamata a litellm o anonymizer (F-03). |
| `archivio-locale` | Risponde dall'archivio indicizzato con citazioni verificate (sezione "Domande sull'archivio"). |
| `studio-cloud-anonimizzato` | Crea una bozza con anteprima (senza archivio); invia solo dopo l'approvazione. |
| `archivio-cloud-anonimizzato` | Come sopra, con i brani dell'archivio nella bozza (sezione "Domande sull'archivio"). |

### Chiave interna

`secrets/core_internal_key` e generata da `up` (solo se assente) ed e usata da `webui` per autenticarsi al core. Il core accetta solo richieste con `Authorization: Bearer <chiave>`; l'identita dell'utente arriva dagli header `X-OpenWebUI-*` (ADR 009). Rigenerare la chiave richiede il riavvio di `webui` e `core`.

### Errori frequenti

| Messaggio / codice | Causa | Rimedio |
|---|---|---|
| `local_model_missing` | Il modello non e stato scaricato | `.\run.ps1 models-pull` |
| `local_model_unavailable` | Ollama non raggiungibile | `docker compose ps`, riavviare `ollama` |
| `local_model_timeout` | Latenza su CPU oltre `OLLAMA_READ_TIMEOUT_S` (300 s tra due chunk) | Richieste piu brevi; attendere il caricamento del modello |
| `user_identity_missing` | Open WebUI non ha inviato l'identita | Verificare `ENABLE_FORWARD_USER_INFO_HEADERS=true` |
| `auth_invalid` | Chiave interna errata | Rieseguire `.\run.ps1 up` e riavviare `webui` e `core` |

### Test manuale nel browser

1. `.\run.ps1 up`, poi `.\run.ps1 models-pull` se il modello non c'e.
2. Aprire `http://127.0.0.1:3000` e creare il primo account (diventa admin).
3. Pannello di amministrazione, Impostazioni, Connessioni: una sola connessione OpenAI verso `http://core:8000/v1`, con i tre modelli.
4. Nuova chat con `studio-locale`: "Ciao, rispondi in una frase". La risposta arriva in streaming e il pulsante di stop interrompe la generazione.
5. Scegliere `archivio-locale` e fare una domanda sull'archivio (vedi la sezione "Domande sull'archivio"). Per `studio-cloud-anonimizzato` vedi la sezione "Modalita cloud anonimizzata".
6. `docker compose stop ollama`, inviare un messaggio con `studio-locale`: compare l'errore italiano "Il modello locale non e raggiungibile..."; poi `docker compose start ollama`. Provare anche a fermare ollama durante una risposta lunga (errore a meta stream).
7. `.\run.ps1 logs`: nessun testo dei messaggi; `user_id` nei log del core uguale all'id dell'utente.
8. Facoltativo (F-04): creare un secondo utente non admin e verificare che non veda la chat del primo.

### Smoke di integrazione

Con lo stack attivo e il modello scaricato:

```powershell
$env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_chat_local_smoke.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
```

Il test fallisce (non viene saltato) se un container non e attivo o il modello manca. Verifica anche che il prompt non compaia in nessun log.

### Latenza su CPU

Misure sulla macchina di sviluppo con `qwen3:1.7b`, `think` disattivato, `max_tokens` 32: primo token circa 3,3 s al primo caricamento del modello, circa 0,2 s a modello caldo. Con modelli piu grandi o prompt lunghi i tempi crescono; i timeout sono `OLLAMA_CONNECT_TIMEOUT_S` (5 s) e `OLLAMA_READ_TIMEOUT_S` (300 s).

## Modalita cloud anonimizzata (`studio-cloud-anonimizzato`, piano 007, ADR 011)

### Cosa esce e cosa no

1. Scrivendo un messaggio, il core lo invia **solo all'anonymizer** (locale), che sostituisce i dati identificativi con segnaposto `[TIPO_N]` (`[PERSONA_1]`, `[CF_2]`...). Nulla va al cloud.
2. Il core crea una **bozza** e risponde con l'**anteprima**: il testo esatto che uscirebbe, con i segnaposto evidenziati, un riepilogo (per esempio "1 codice fiscale, 2 persone"), la legenda segnaposto/valore reale (visibile solo su questo computer) e l'impronta della bozza.
3. Solo l'azione **Approva e invia** spedisce la bozza, tramite `litellm`. Senza di essa non esce nulla. Gli allegati e i messaggi di sistema del client non vengono mai inviati; la cronologia di Open WebUI nemmeno (il core tiene una cronologia cloud pseudonimizzata e cifrata per ogni chat).
4. La risposta torna con i nomi ripristinati su questo computer. Segnaposto sconosciuti o alterati restano come sono e compare un avviso.
5. Ogni invio e scritto nel registro (due righe: `send` prima della chiamata, `result` dopo).

L'anonymizer puo non mascherare iniziali ("M. Rossi"), nomi in ordine inverso o societa senza forma giuridica: leggere sempre l'anteprima prima di approvare.

### Installare le Action (una tantum, serve un admin di Open WebUI)

1. Pannello di amministrazione, Funzioni, Importa (o "+" e incolla il codice): `config/openwebui/functions/approva_e_invia.py` e `config/openwebui/functions/modifica_mascherature.py`.
2. Abilitarle e associarle al modello `studio-cloud-anonimizzato` (Modelli, modifica, Azioni) oppure abilitarle globalmente.
3. Le Action contengono solo codice di collegamento: leggono la chiave interna da `/run/secrets/core_internal_key` e chiamano `http://core:8000/drafts/...`. Non leggono il testo del messaggio (prototipo del piano 007: il browser non lo passa in modo affidabile): il core sceglie la bozza piu recente dell'utente in quella chat.

### Uso

1. Nuova chat con `studio-cloud-anonimizzato`, scrivere il messaggio, leggere l'anteprima.
2. Correzione (facoltativa): azione **Modifica mascherature**: "1" per mascherare un testo non coperto (indicare testo e tipo), "2" per togliere un segnaposto (il valore verra inviato in chiaro: conferma esplicita; viene contato nel registro).
3. Azione **Approva e invia**: la finestra mostra identificativo breve e impronta della bozza (devono coincidere con l'ultima riga dell'anteprima); confermare. La risposta si aggiunge sotto l'anteprima.
4. Dopo l'invio la bozza non e piu approvabile (409). Una bozza scade dopo 24 ore (`DRAFT_TTL_S`); un nuovo messaggio nella stessa chat fa scadere le bozze precedenti.

### Errori

| Codice | Significato | Cosa fare |
|---|---|---|
| `anon_blocked` | anonimizzazione non riuscita: nessun dato e uscito | riprovare; se persiste usare `studio-locale` |
| `anon_text_too_large` | testo troppo lungo | dividerlo |
| `chat_id_missing` | conversazione non identificata | aprire una nuova chat |
| `draft_expired` / `draft_not_found` | bozza scaduta o assente | inviare di nuovo il messaggio |
| `draft_changed` | l'impronta non coincide | usare l'anteprima piu recente |
| `draft_already_used` | gia approvata | nessun nuovo invio |
| `audit_unavailable` | registro non scrivibile: nessun invio | avvisare l'amministratore |
| `cloud_unavailable` | `litellm` non raggiungibile: nessun invio | riprovare piu tardi |
| `cloud_timeout` | nessuna risposta entro 120 s: **esito incerto**, il testo puo essere arrivato; il registro ha `uncertain` | non reinviare in automatico; verificare il registro prima di riprovare |
| `cloud_error` | errore del provider; annotato nel registro | riprovare con una nuova bozza |
| `cloud_uncertain` | esito dell'invio non noto | esito incerto, controllare il registro prima di riprovare |

### Registro degli invii (solo admin)

`.\run.ps1 audit-export` chiama il core dal container `webui` e scrive `exports\registro-<data>.csv` (cartella ignorata da git; separatore `;`, UTF-8 con BOM per Excel). La colonna `integrita` dice `OK` oppure `ALTERATO` se la catena HMAC e stata manomessa. Il CSV contiene il testo inviato (pseudonimizzato) e va trattato come riservato. `secrets/audit_db_key` e il volume `core-data` vanno salvati insieme: senza la chiave bozze, mappature e registro non sono leggibili.

### Prova con il provider finto (nessuna chiamata ad Anthropic)

```powershell
$env:LLW_TEST_ANTHROPIC_KEY_FILE = '<file con una chiave sintetica, fuori da secrets/>'
docker compose -f compose.yml -f tests/integration/compose.test-cloud.yml up -d --build --wait
$env:LLW_RUNTIME_TESTS='1'; uv run --project services/core pytest tests/integration/test_cloud_flow.py -m docker -v; Remove-Item Env:LLW_RUNTIME_TESTS
Remove-Item Env:LLW_TEST_ANTHROPIC_KEY_FILE
.\run.ps1 up
```

In questa configurazione `litellm` non ha la rete `egress` e risponde con un testo fisso: il test fallisce se `litellm` e ancora collegato a `egress`. Usarla anche per il primo test manuale nel browser. Alla fine `.\run.ps1 up` riporta lo stack alla configurazione normale.

### Test manuale nel browser (piano 007, passo 16)

Con lo stack in modalita di prova (sopra) e le due Action installate, dati solo sintetici (un nome inventato e un codice fiscale inventato):

1. Chat con `studio-cloud-anonimizzato`: "Scrivi una lettera a Ottorino Bergamaschi, CF <codice sintetico>". Compare l'anteprima con i segnaposto evidenziati; verificare che il nome e il codice non siano nel testo da inviare.
2. Controllare nei log (`.\run.ps1 logs`) che **non** compaia nessun evento `cloud_send` finche non si approva.
3. Azione "Modifica mascherature": mascherare un altro testo del messaggio; l'anteprima si aggiorna.
4. Azione "Approva e invia": confermare. Arriva la risposta di prova con i nomi ripristinati e l'avviso per il segnaposto sconosciuto.
5. Premere di nuovo "Approva e invia": errore "gia approvata".
6. `.\run.ps1 audit-export`: il CSV ha una riga `send` e una `result`, integrita `OK`, nessun nome o codice reale.
7. Annotare l'esito (e qualsiasi differenza di resa) nel Log del piano 007.

## Valutazione dell'anonymizer (`eval-anon`)

Piano 005. Le regole deterministiche dell'anonymizer (codice fiscale, P.IVA, IBAN, numeri di RG, targhe, telefoni, email, date di nascita) sono una libreria Python (`services/anonymizer/llw_anonymizer/rules/`) e la pseudonimizzazione stabile nel singolo testo è in `pseudonymize.py`. `POST /analyze` e' operativo dal piano 006 (modello `rizzo-pii`, ADR 010): senza il modello pronto risponde 503 `model_unavailable`, perche' i nomi di persona non sarebbero mascherati. Errori: 413 `text_too_large` (oltre 60.000 caratteri), 503 `model_unavailable` o `busy`, 504 `timeout` (20 s), 500 `analysis_failed`; `GET /health` e' la readiness (200 solo a modello pronto).

```powershell
.\run.ps1 eval-anon
```

Il comando scarica il modello se manca (`fetch_model.py` verso `.cache/llw-models/current`, rete dell'host, verifica degli hash di `model.lock.json`), esegue i test dell'eval e `tests_model`, poi la valutazione sul gold set **sintetico** (`eval/anonymization/`), in-process, con il backend reale (`ANON_MODEL_DIR`). Stampa una tabella per tipo:

- `support`, `TP`, `FN`, `FP`, `FPdecoy` (falsi positivi caduti su sequenze che non vanno mascherate), `precision`, `recall`;
- `gated`: `si` se il tipo è soggetto a gate (`thresholds.json`, `gated_types`). Per questi tipi il comando esce con codice 1 se la recall scende sotto la baseline (`baseline.json`), sotto i minimi NF-04 (CF, P.IVA e IBAN: 0,99), se la precision è sotto 0,85 o se il corpus non coincide con la baseline;
- `docs_with_leak`: percentuale di documenti con almeno un'entità non coperta del tutto da una mascheratura (sui tipi valutati e su tutti i tipi: PERSONA, SOCIETA e INDIRIZZO sono nel gold ma coperti solo dal modello del piano 006).

Per i falsi negativi e positivi dei tipi soggetti a gate si stampano solo `doc_id:inizio-fine:tipo`, mai il testo. `--verbose` li stampa per tutti i tipi, `--json <file>` scrive il report completo (senza valori).

Il comando controlla anche la stabilità dei pseudonimi: valori uguali (anche scritti in forme diverse, per esempio CF maiuscolo e minuscolo, IBAN con e senza spazi) devono avere lo stesso `[TIPO_n]` e valori diversi pseudonimi diversi.

### Set della valutazione e regole d'indipendenza (piano 006)

- **Lato dev** (`dev`, `probe`, `probe2`): sono aperti e si possono usare per tarare; gate con baseline e minimi (PERSONA 0,97; SOCIETA e INDIRIZZO 0,95; CF, P.IVA e IBAN 0,99; precision 0,85).
- **Set tenuti da parte** (`holdout` v1 e `holdout_v2`): scritti da agenti indipendenti, **non si aprono mai** e non si tara su di essi; `eval-anon` ne stampa solo metriche aggregate e posizioni. Sono set di **non-regressione**: i pavimenti in `thresholds.json` sono le misure registrate nel piano 006 (v1 `b9a90c8`; v2 `fd53026`, con `precision_floor_by_type`) e non si abbassano. Il digest del corpus e' fissato in `thresholds.json` e da un test.
- **Limite noto, accettato dall'owner (2026-12-01):** sul holdout v2 PERSONA ha recall 0,9535 (iniziali 0/6, ordine invertito 0,88) e P.IVA 0,9688 (1 su 32), sotto i minimi NF-04. NF-04 non cambia: la mitigazione e' l'anteprima obbligatoria con approvazione esplicita prima di ogni invio al cloud (F-11, INV-1; fase cloud). Documenti con almeno una fuga: circa 40% sui set tenuti da parte.
- Le metriche del sintetico **sovrastimano** quelle reali (vedi sotto): vanno rifatte su documenti reali dello studio.

### Aggiornare la baseline

```powershell
uv run --project services/anonymizer python eval/anonymization/run_eval.py --update-baseline
```

È lecito dopo aver aggiunto una regola o un tipo (si aggiunge il tipo a `gated_types` in `thresholds.json`) o dopo aver rigenerato il corpus. Il comando rifiuta di aggiornare se la recall di un tipo soggetto a gate scende rispetto alla baseline sullo stesso corpus. Abbassare la baseline richiede una modifica manuale di `baseline.json`, motivata nel piano e vista in review.

### Rigenerare il corpus

```powershell
uv run --project services/anonymizer python eval/anonymization/generate.py          # rigenera
uv run --project services/anonymizer python eval/anonymization/generate.py --check  # verifica
```

Il corpus (`eval/anonymization/corpus/`) e `gold_entities.json` sono generati con seme fisso e committati, con fine riga LF (`.gitattributes`). Dopo una rigenerazione la baseline va aggiornata. **Mai dati reali nel corpus (INV-7):** nomi, ragioni sociali e banche sono inventati, i domini email sono riservati (RFC 2606/6761), gli ABI sono fittizi. I CF, le P.IVA e gli IBAN hanno il checksum valido (servono a misurare la recall) ma non sono associati a persone reali.

### Limiti noti delle regole

Le metriche sul sintetico **sovrastimano** quelle reali: generatore e regole nascono dallo stesso lavoro e il corpus contiene solo forme previste. Vanno rifatte su documenti reali dello studio, fuori dal repository. Limiti noti:

- numeri di sentenza, cronologico e repertorio non sono mascherati (D3), come le citazioni giurisprudenziali e i riferimenti normativi; i numeri di procedimento sono mascherati solo con una sigla di registro (`R.G.`, `R.G.N.R.`, `R.G.E.`, `R.G.L.`, `R.G.A.C.`, `N.R.G.`, `Reg. Gen.`, `proc.`, `D.I.`) e solo numero e anno, non la sigla;
- si maschera solo la data di nascita riconosciuta dal contesto (`nato`, `nata`, `data di nascita`, `d.n.`, `born`, `compleanno`, "n." subito prima della data se non è un numero di documento, entro 60 caratteri e nella stessa frase; oppure la colonna di una tabella o di un'esportazione CSV con intestazione di nascita); le altre date restano in chiaro (D2). Un a capo con trattino (parola spezzata) non chiude la frase;
- CF spezzati da a capo o spazi, numeri scritti a parole e numeri di telefono esteri (prefisso diverso da +39) **senza** parola chiave (`tel`, `cell`, `fax`, `mob`, `recapito`, `abit.`, `phone`, `office`, `portable`, "al/dal numero", "risponde al", intestazione di colonna "Telefono") non sono riconosciuti: li copre l'anteprima obbligatoria (F-11). Con la parola chiave, o subito dopo un altro numero di telefono, i numeri esteri sono mascherati. Un numero di telefono spezzato da un a capo è riconosciuto solo con la parola chiave. Le etichette di matricole, contatori e protocolli (`matricola`, `protocollo`, `POD`, `PDR`, `codice`, `IMEI`) escludono il numero se stanno dopo la parola chiave; date e numeri con anno ("0033/2026") non sono telefoni;
- CF e IBAN italiani con checksum errato sono mascherati con punteggio 0,6, gli IBAN esteri con checksum errato solo vicino a una parola bancaria (`IBAN`, `conto`, `c/c`, `bonifico`, `coordinate`); una P.IVA con checksum errato solo se preceduta da una parola chiave (`P.IVA`, `partita IVA`, `I.V.A.`, `VAT`, `codice fiscale`, o intestazione di colonna) (D1);
- una sequenza di 11 cifre con checksum valido è sempre mascherata come P.IVA, anche se è un numero di protocollo, anche dopo il prefisso "IT" o attaccata a "P.IVA"; 11 cifre a gruppi separati da spazi con checksum valido sono mascherate con la parola chiave, oppure senza se non iniziano con 0 o 3 (forma di un telefono); spezzate da un a capo solo con la parola chiave;
- le targhe sono quelle delle autovetture (sempre) e, con la parola "targa", altri formati italiani; le targhe estere sono escluse (D4);
- targhe maiuscole con spazi in cui una coppia di lettere è una parola comune o un'unità ("DL 456 MA", "AB 123 KM"), senza la parola "targa": non mascherate (B2, decisione dell'owner del 2026-11-10, limite accettato, da rivedere in un piano successivo); targhe dentro codici prodotto con spazi ("XY 999 ZZ-1", dove la parte iniziale può essere mascherata per errore). Le targhe con trattini ("AB-123-CD") sono mascherate dal piano 006, ma non dentro codici più lunghi con trattini ("BX-456-KT-9");
- il contesto "nato/nata" usato fuori dal senso di nascita ("nata la questione...; 10/10/2010") produce un falso positivo DATA_NASCITA;
- abbreviazioni di tre lettere nei luoghi di nascita diverse da "Mte.", "Sta.", "Sto.", "Bgo." chiudono il contesto della data di nascita (dal piano 006 "utenza" seguita da elettrica, gas, luce, acqua, POD o PDR non è più una parola chiave telefonica; "numero X del ruolo generale" e le date notarili "12 (dodici) maggio 1968" sono riconosciuti);
- CF spezzati e IBAN spezzati da spazi o trattini in posizioni diverse dai gruppi di quattro (R6) non sono riconosciuti; un IBAN spezzato da un a capo (anche con trattino) è riconosciuto in qualunque posizione;
- limiti del modello (piano 006): quasi-identificatori (ruolo, professione, fatti che identificano senza nome) non mascherati; citta', province e CAP da soli restano in chiaro; forme ridotte ambigue (cognome da solo, nome minuscolo in un testo informale senza indizi) possono sfuggire o produrre falsi positivi; enti pubblici (tribunali, agenzie) lasciati in chiaro; le persone con sole iniziali e l'ordine invertito sono i casi piu' deboli; i numeri di decreto ingiuntivo e di procedimento con sigla sono mascherati come RG; CF e IBAN spezzati in posizioni diverse dai gruppi di quattro non sono riconosciuti (IBAN italiani per parti con checksum si);
- gli offset sono indici di code point Python: il core e Open WebUI potrebbero usare UTF-16 o byte (conversione nella fase 5).

### Benchmark (NF-05, solo regole)

```powershell
uv run --project services/anonymizer python benchmarks/anonymizer_rules.py
```

Misura `detect` più `pseudonymize` su un documento sintetico di circa 2.000 parole (5 esecuzioni di riscaldamento, 50 misurate) e stampa un JSON senza contenuti. Budget (D8): `p95_ms` ≤ 500, cioè il 10% dei 5 s di NF-05; non è un gate di CI. Misura sulla macchina di sviluppo (Windows 11, Python 3.12.14): mediana 2,71 ms, p95 2,91 ms per 2.022 parole.

### Benchmark (NF-05, pipeline completa con il modello)

```powershell
uv run --project services/anonymizer python benchmarks/anonymizer_full.py
```

Carica il modello (`ANON_MODEL_DIR`, default `.cache/llw-models/current`), esegue 3 analisi di riscaldamento e 20 misurate di `pipeline.analyze` sul documento `bench-2000` e stampa un JSON senza contenuti (`words`, `chars`, `entities`, `load_s`, `median_ms`, `p95_ms`, `model_ms_p95`, `threads`). Budget (D12): `p95_ms` <= 4.000 con la macchina di sviluppo; non e' un gate di CI. Il numero di thread di PyTorch si regola con `ANON_NUM_THREADS` (default 12, limitato ai processori visibili nel container). Misure sull'host (Windows 11, 16 processori logici, Python 3.12.14, 2.022 parole, 108 entita', caricamento 6 s): 4 thread mediana 4.887 ms, p95 4.970 ms (oltre il budget); 6 thread mediana 3.014 ms, p95 3.049 ms; 8 thread mediana 2.821 ms, p95 3.021 ms; 12 thread mediana 3.088 ms, p95 3.160 ms (saturazione). Il modello pesa per oltre il 99% del tempo. **Nel container** (richieste HTTP a `/analyze`, 16 processori visibili, mediana / p95): 4 thread 5.609 / 6.185 ms; 6 thread 4.818 / 5.459 ms; 8 thread 4.108 / 4.204 ms; 12 thread 3.362 / 3.722 ms; con il default 12 dopo le correzioni della review 3.128 / 3.158 ms (budget 4.000 ms rispettato). Il container e' piu' lento dell'host: il budget D12 va verificato nel container, non sull'host.

## Aggiornamento e rollback

Da completare.

## Backup e ripristino

Da completare (includere `secrets/audit_db_key` e i volumi `core-data`, `rag-index`, `webui-data`).

## Risoluzione problemi

- `Variabile ... mancante o vuota in .env`: compilare `.env`.
- `up` fallisce su `ARCHIVE_PATH`: la cartella non esiste.
- Nei log di `webui` compaiono righe `Read-only file system` su `open_webui/static`: sono tentativi di copiare gli asset statici, innocui con `read_only: true`.
- `litellm` unhealthy: controllare che `secrets/anthropic_api_key` e `secrets/litellm_master_key` non siano vuoti.
