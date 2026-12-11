# Debito e domande aperte

Registro delle questioni aperte, funzionali e tecniche, emerse durante i piani. Serve a preparare le interview con i clienti (studi legali) e a non perdere i limiti noti.

Per ogni voce:
- **Oggi**: come si comporta il sistema adesso, cioè la scelta provvisoria.
- **Domanda**: cosa chiedere al cliente. Per le voci tecniche, invece, cosa resta da fare.
- **Origine**: il piano o la decisione in cui è nata.

Stato: `aperta`, `in corso`, `decisa` (con data e scelta). Le voci decise restano nel registro per traccia.

---

## A. Funzionali: da chiedere ai clienti

### A1. Anonimizzazione: cosa mascherare

**F-01. Numero del decreto ingiuntivo** — decisa per l'MVP (owner, 2026-12-01), da confermare con i clienti
- Oggi: "D.I. n. 2210/2026" è mascherato come numero di ruolo (RG). È una scelta prudente. L'owner l'ha confermata il 2026-12-01: le etichette di probe e probe2 sono allineate (gold RG, non più decoy).
- Domanda: il numero di un decreto ingiuntivo identifica la pratica e va mascherato, o è un numero di provvedimento che si può lasciare in chiaro?
- Origine: piano 005 D3, set sonda del piano 006 (`probe-007`).

**F-02. Numeri di sentenza, cronologico e repertorio della pratica** — aperta
- Oggi: non sono mascherati, perché senza contesto non si distinguono dalle citazioni di precedenti. È un limite noto.
- Domanda: nei vostri atti il numero della sentenza della vostra causa è un dato sensibile? Lo citate spesso insieme ai precedenti?
- Origine: piano 005 D3.

**F-03. "Classe 1990" e anno di nascita da solo** — aperta
- Oggi: non è trattato come data di nascita, quindi non è mascherato.
- Domanda: l'anno di nascita da solo va mascherato?
- Origine: piano 005 D2, set sonda del piano 006.

**F-04. Dati di enti pubblici e uffici giudiziari** — aperta
- Oggi: il codice fiscale numerico di un ente pubblico e i telefoni e fax dei tribunali non sono etichettati. I magistrati e i cancellieri invece sono mascherati come persone (piano 006 D7).
- Domanda: i recapiti e i codici di enti e uffici pubblici possono restare in chiaro? Il nome del giudice va davvero mascherato?
- Origine: piano 006 D7, set sonda.

**F-05. Telefoni di studi e aziende** — aperta
- Oggi: sono mascherati come i telefoni delle persone.
- Domanda: va bene, o i recapiti di studi e aziende si possono lasciare?
- Origine: set sonda del piano 006.

**F-06. Ditta individuale col nome del titolare** — aperta
- Oggi: "Paoloni Fabio" come ditta riceve un pseudonimo da società, non da persona. Nel piano 006 si sono aggiunte regole per le ditte del tipo "<attività> di <cognome> <nome>" e per le banche.
- Domanda: nella bozza anonimizzata conta che si capisca che è una persona fisica?
- Origine: set sonda del piano 006.

**F-07. Dati di minori** — aperta
- Oggi: la data di nascita di un figlio è mascherata come le altre. Non c'è un trattamento rafforzato.
- Domanda: nelle pratiche di famiglia servono regole più rigide, come bloccare l'invio al cloud quando compaiono dati di minori?
- Origine: set sonda del piano 006.

**F-08. Identificativi esteri** — aperta
- Oggi: partite IVA estere (per esempio belga) e codici previdenziali esteri (per esempio sammarinese) non sono riconosciuti. Gli IBAN esteri invece sì.
- Domanda: quanto spesso trattate controparti estere? Quali paesi?
- Origine: set sonda del piano 006.

**F-09. Utenze di luce, gas e acqua** — aperta
- Oggi: un numero dopo "utenza" può essere mascherato come telefono. Il falso positivo è prudente, ed è stato ridotto nel piano 006 quando c'è "elettrica", "gas", "POD" e simili.
- Domanda: codici POD, PDR e numeri di contratto delle utenze vanno mascherati?
- Origine: piano 005, piano 006 D13.

**F-10. Targhe senza la parola "targa"** — aperta
- Oggi: "DL 456 MA" e "AB 123 KM" senza contesto non sono riconosciute. È un limite accettato.
- Domanda: le targhe compaiono spesso nei vostri atti (sinistri, circolazione)?
- Origine: piano 005 B2.

**F-11. Numeri e date scritti a parole** — aperta
- Oggi: le date notarili a parole ("il giorno dodici del mese di maggio") e i numeri a parole non sono mascherati.
- Domanda: lavorate molto con atti notarili?
- Origine: piano 005.

**F-12. 11 cifre con checksum valido** — aperta
- Oggi: sono sempre trattate come partita IVA, anche quando sono un codice interno.
- Domanda: il falso positivo è accettabile, visto che resta l'anteprima prima dell'invio?
- Origine: piano 005, piano 006.

### A2. Uso e flusso di lavoro

**F-20. Nessun permesso per fascicolo o per utente** — decisa (ADR 009, MVP)
- Oggi: tutti gli utenti vedono tutto l'archivio.
- Domanda: va bene in studi con più soci? Ci sono pratiche riservate anche all'interno dello studio?
- Origine: ADR 009.

**F-21. Tempo di anonimizzazione dei documenti lunghi** — in corso
- Oggi: circa 5 s per un documento di 2000 parole, su un PC a 4 thread. L'obiettivo è 4 s.
- Domanda: che PC usa lo studio (CPU, RAM)? Un'attesa di 5–10 s prima dell'anteprima è accettabile?
- Origine: piano 006 D12, passo 15.

**F-22. Funzioni di Open WebUI disattivate** — aperta
- Oggi: la generazione di titoli, tag, domande di seguito e completamento automatico è spenta.
- Domanda: queste funzioni mancano agli utenti?
- Origine: piano 004.

**F-23. Messaggio di sistema della chat locale** — decisa (piano 007, D14)
- Oggi: il prompt locale dice che "in questa modalità le richieste sono elaborate solo sul computer dello studio e non vengono inviate a servizi esterni"; cosa esce in modalità cloud lo mostra l'anteprima e lo spiega `docs/operations.md`.
- Domanda residua: servono istruzioni scritte per gli utenti dello studio? Da chiedere ai clienti.
- Origine: piano 004.

**F-24. Affidabilità misurata su dati sintetici** — aperta
- Oggi: le metriche vengono da testi inventati e sovrastimano quelle reali (piano 005, R1).
- Domanda: lo studio è disposto a eseguire una valutazione locale su documenti propri? Si fa sulla macchina dello studio, i dati non escono e non entrano nel repository (INV-7).
- Origine: piano 005 R1.

**F-25. Formati dell'archivio non supportati** — aperta
- Oggi: si indicizzano solo PDF (testuali e scansioni con OCR) e DOCX; `.doc`, `.odt`, `.rtf`, email (`.eml`, `.msg`), `.p7m` e altro sono ignorati e contati come `skipped`.
- Domanda: quali formati usa davvero lo studio? Quanti file ricadono fuori da PDF e DOCX (soprattutto `.doc`, email e firmati `.p7m`)?
- Origine: piano 008 (D11).

**F-26. I DOCX non hanno pagine** — aperta
- Oggi: un DOCX si cita per sezione e numero di paragrafo (solo corpo del testo, numerazione progressiva nel documento), non per pagina: la paginazione dipende dal programma che lo apre.
- Domanda: la citazione per sezione e paragrafo è sufficiente per gli atti in Word, o servono le pagine (e quindi la conversione in PDF)?
- Origine: piano 008 (D7).

**F-27. Archivio su NAS o cartella di rete** — aperta
- Oggi: l'archivio è una cartella locale montata in sola lettura (`ARCHIVE_PATH`); cartelle di rete, NAS e sincronizzazioni non sono verificati (notifiche, blocchi, percorsi lunghi, nomi con caratteri non supportati).
- Domanda: dove sta l'archivio dello studio (disco locale, NAS, server, cloud sincronizzato)? Quanti documenti e quante pagine?
- Origine: piano 008, ADR 008 (ancora aperta).

---

## B. Tecniche: debito da ripagare

### B1. Anonymizer

**T-01. Holdout sotto i minimi con il modello attivo** — in corso
- Oggi, sull'holdout v1: IBAN 0,957, PERSONA 0,949, SOCIETA 0,767, INDIRIZZO 0,885. Un documento su due ha almeno una fuga, contro il 2% del dev.
- Da fare: nuovo set sonda sulle varianti deboli e verifica finale su un holdout v2 indipendente. I minimi non si abbassano (decisione dell'owner, 2026-11-14).
- Origine: piano 006 D4, passo 14.

**T-02. Telefoni e date di nascita sull'holdout** — aperta
- Oggi: telefoni 0,90, date di nascita 0,94. Non c'è un target del PRD.
- Da fare: decidere se fissare un minimo.
- Origine: piano 006 passo 5.

**T-03. Licenza del modello rizzo-pii** — decisa (rischio accettato, piano 006 D1)
- Oggi: è MIT solo nei metadati e nel README. Manca il file LICENSE.
- Da fare: ricontrollare a ogni cambio di revisione.
- Origine: ADR 010.

**T-04. Offset in code point Python** — chiusa per l'MVP (piano 007)
- Oggi: l'anteprima è resa nel core dal testo pseudonimizzato; nessun offset esce dal core.
- Origine: piano 005.

**T-06. Propagazione del cognome da solo ("il Rossi")** — da confermare in review
- Oggi: se una persona è stata trovata per intero, anche le sue occorrenze col solo nome o cognome con l'iniziale maiuscola sono mascherate. È un'estensione di D8, a favore della privacy.
- Da fare: confermarla in review. Va valutato il rischio di falsi positivi sui cognomi che sono anche parole comuni ("Ferro", "Bianco").
- Origine: piano 006 passo 14.

**T-07. Controllo anti-fuga a parole intere** — aperta
- Oggi: il controllo cerca i valori come parole intere, non come sottostringhe.
- Da fare: valutare se basta.
- Origine: piano 006 passo 11.

**T-08. Regole di supporto scritte sul dev** — aperta
- Oggi: SOCIETA e INDIRIZZO sono a 1,0 sul dev, ma è una sovrastima: l'holdout lo conferma.
- Da fare: il set sonda 2 e l'holdout v2 dovrebbero ridurre la distanza.
- Origine: piano 006 passo 9.

**T-15. Recall dell'anonimizzatore sotto NF-04 sull'holdout v2** — accettata per l'MVP (owner, 2026-12-01)
- Oggi: sull'holdout v2 la recall di PERSONA è 0,9535 (minimo 0,97). Le persone indicate con le sole iniziali non sono riconosciute (0 su 6), quelle con cognome e nome invertiti arrivano a 0,88. La recall di PIVA è 0,9688 (minimo 0,99, una partita IVA mancata su 32). Il 40% dei documenti ha almeno un dato non mascherato.
- Mitigazione: anteprima obbligatoria con approvazione esplicita prima di ogni invio al cloud (PRD F-11, INV-1). L'holdout v2 resta come set di non-regressione.
- Da fare: un nuovo giro sulle iniziali e sui nomi invertiti, con un holdout v3 indipendente, quando ci sarà tempo. Con i clienti: le iniziali sono frequenti nei vostri atti? L'anteprima obbligatoria è accettabile nell'uso quotidiano?
- Origine: piano 006 passo 14.

**T-16. Limiti noti del modello e delle regole (verifica indipendente della review, piano 006)** — aperta
- Oggi: (a) cognomi che sono parole comuni in ordine invertito ("Ferro Augusto", "Bianco Teresa" in parte) non sono riconosciuti come persone; (b) società con nome di mestiere fuori dalle forme "-eria"/"-ificio" ("Tipografia Moretto") non sono riconosciute; (c) più iniziali ("G.B. Lanzavecchia") non sono riconosciute come persona.
- Note del giro 2 di review:
  - (d) la regola degli indirizzi esteri accetta al massimo 4 parti unite da trattino ("rue Saint-Jean-de-la-Croix-Rousse-Haute" viene tagliata; il modello copre comunque l'indirizzo);
  - (e) il paese in fondo a un indirizzo estero può restare in chiaro;
  - (f) il tetto ai thread usa `os.cpu_count()`, che ignora le quote CPU dei cgroup: se in `compose.yml` si aggiunge un limite `cpus:` va rivisto.
- Mitigazione: anteprima obbligatoria prima di ogni invio al cloud (F-11, INV-1).
- Da fare: un nuovo giro di taratura con un holdout v3 indipendente (insieme a T-15); con i clienti: quali forme dei nomi sono frequenti negli atti?
- Origine: piano 006, review del 2026-12-01.

**T-17. Licenza di `pathspec` (MPL-2.0)** — chiusa: approvata dall'owner il 2026-12-01 (solo sviluppo, uso non modificato)
- Oggi: `pathspec` 1.1.1 (dipendenza di mypy, solo sviluppo) ha licenza MPL-2.0, fuori dall'elenco Apache/MIT/BSD; non e' nelle immagini. Il resto dei pacchetti mancanti per nome in `docs/licenses.md` e' stato aggiunto (13, tutti permissivi).
- Da fare: l'owner approva l'eccezione (come tqdm, uso non modificato) o si sostituisce lo strumento.
- Origine: piano 006, review del 2026-12-01.

**T-05. Contesto "nato/nata" fuori dal senso di nascita** — aperta
- Oggi: "nata la questione…; 10/10/2010" produce una data di nascita falsa positiva.
- Da fare: nessuna correzione prevista. È un limite noto.
- Origine: piano 005.

### B2. Chat e infrastruttura

**T-10. Errore a metà streaming** — aperta
- Oggi: la resa nel browser non è stata verificata (R1 del piano 004).
- Da fare: verificare nel browser e, se serve, correggere su un branch `fix/`.
- Origine: piano 004.

**T-11. Stream di Ollama non chiuso** — aperta
- Oggi: se il client si disconnette prima che lo streaming parta, lo stream non viene chiuso.
- Da fare: correggerlo.
- Origine: piano 004.

**T-12. `bge-m3` con tag `latest`** — decisa (piano 008, 2026-12-05)
- Oggi: il modello di embedding è fissato per tag (`bge-m3:567m`) e per digest del manifest in `config/ollama/models.lock.json`; `models-pull` e il worker verificano il digest (`embed_model_mismatch` se non coincide).
- Da fare: se l'`.env` contiene `EMBED_MODEL=bge-m3` va portato a `bge-m3:567m` o tolto (il core non lo legge più).
- Origine: piano 004; chiusa dal piano 008 (D9).

**T-13. Header d'identità non firmati** — aperta
- Oggi: gli header utente non hanno una firma (JWT). Questa protezione è fuori dall'MVP per decisione dell'owner.
- Da fare: aggiungerla in un piano di hardening.
- Origine: piano 004.

**T-14. CI su GitHub mai eseguita** — aperta
- Oggi: il repository non è mai stato pubblicato, quindi i job (compreso `eval-anon`) non sono mai stati visti verdi.
- Da fare: controllarli al primo push.
- Origine: piani 005 e 006.

### B3. Flusso cloud (piano 007)

**T-18. Limite di spesa nel core** — aperta
- Oggi: ADR 002 prevedeva un budget in LiteLLM, non applicabile senza database; il core registra solo il costo di ogni invio.
- Da fare: un limite giornaliero o mensile nel core, con soglia da chiedere ai clienti.
- Origine: piano 007 (D16).

**T-19. Conservazione di bozze, tabella di corrispondenza e registro** — aperta (anche funzionale)
- Oggi: bozza approvabile 24 ore, payload delle bozze non approvate cancellato dopo 7 giorni, mappatura e turni finché esiste la conversazione, registro senza scadenza.
- Domanda per i clienti: per quanto tempo conservare e chi può cancellare.
- Origine: piano 007 (D11).

**T-20. Allegati e messaggi di sistema esclusi in modalità cloud** — aperta
- Oggi: gli allegati (F-05) e i messaggi `system` del client non entrano nel payload cloud; solo l'ultimo messaggio dell'utente viene anonimizzato.
- Da fare: decidere se pseudonimizzare e includere gli allegati.
- Origine: piano 007 (D6).

**T-21. Legenda dell'anteprima in Open WebUI** — aperta
- Oggi: la legenda segnaposto-valore reale è nel messaggio di anteprima, quindi nella cronologia di Open WebUI (che già contiene il testo originale). Si può spegnere con `PREVIEW_LEGEND=false`.
- Origine: piano 007 (D3).

**T-22. Approvazione basata sulla bozza più recente** — aperta
- Oggi: l'Action non legge il messaggio (prototipo del passo 1): approva la bozza `pending` più recente della chat dopo una conferma con identificativo e impronta. Un utente potrebbe approvare per errore una bozza diversa da quella che ha sotto gli occhi se ne ha creata un'altra nel frattempo (le precedenti scadono).
- Da fare: verificare nel browser il comportamento con chat lunghe; valutare un identificativo del messaggio lato core.
- Origine: piano 007 (ADR 011).

**T-23. Header d'identità non firmati anche per l'approvazione** — aperta
- Oggi: come T-13; un admin di Open WebUI può approvare a nome di altri tramite una Function.
- Origine: piano 007 (R6).

**T-24. Esito `uncertain`** — aperta
- Oggi: dopo un timeout verso il cloud il testo può essere arrivato al provider; il registro lo segna `uncertain` e non c'è reinvio automatico. Manca una procedura per l'utente (verificare il registro, reinviare).
- Origine: piano 007 (R4).

**T-25. Troncamento della coda del registro** — aperta
- Oggi: la catena HMAC rileva modifiche, cancellazioni nel mezzo e riordini, ma non l'eliminazione delle ultime righe.
- Da fare: ancorare periodicamente l'ultimo MAC fuori dal database (backup).
- Origine: piano 007.

**T-26. Segnaposto scritti a mano e residui non mascherati (R3, R5)** — aperta
- Oggi: un testo che contiene già `[PERSONA_1]` scritto a mano è bloccato dall'anonimizzatore (`anon_blocked`, token sconosciuto), non ri-identificato. Il messaggio d'errore è generico: un messaggio dedicato sarebbe un miglioramento UX.
- Origine: piano 007.

**T-27. Messaggio dopo un invio fallito** — aperta
- Oggi: se l'ultima bozza della chat è in stato `failed`, un nuovo "Approva e invia" (o "Modifica mascherature") risponde "Questa bozza è già stata approvata: nessun nuovo invio." È vero, ma non dice all'utente che per riprovare deve inviare di nuovo il messaggio.
- Da fare: un messaggio dedicato per lo stato `failed`.
- Origine: piano 007, review limitata post-R3 (`4ec147e`).

### B4. Ingestione RAG (piano 008)

**T-28. Indice e stato dell'ingestione non cifrati a riposo** — aperta
- Oggi: il volume `rag-index` (indice LanceDB con il testo dei brani e `state.db` con i percorsi relativi) non è cifrato dall'applicazione, a differenza del registro (ADR 003); la protezione è quella del disco e del volume Docker (D5).
- Da fare: decidere con i clienti se serve la cifratura del disco o dell'indice (BitLocker o equivalente sul PC), da documentare in `docs/operations.md`.
- Origine: piano 008 (D5).

**T-29. `INGEST_SCHEDULE` (indicizzazione solo fuori orario) rinviata** — aperta
- Oggi: il worker gira sempre, con priorità bassa e pochi thread (`RAG_NUM_THREADS`, default 4); non c'è una fascia oraria.
- Da fare: introdurre la pianificazione se i clienti lamentano rallentamenti della chat durante l'indicizzazione.
- Origine: piano 008 (D12).

**T-30. Budget di prestazioni misurato su dati sintetici** — aperta
- Oggi: il benchmark (pagine al minuto, tempo di aggiornamento, memoria) è stato eseguito sul PC dell'owner con il corpus sintetico; le scansioni reali (risoluzione, rumore, inclinazione, timbri) rallentano l'OCR e ne abbassano la qualità, e gli atti reali sono più lunghi.
- Da fare: ripetere la misura su un archivio reale della macchina dello studio, senza esportare dati (INV-7).
- Origine: piano 008 (D16).

**T-31. Metriche dell'ingestione su dati sintetici** — aperta (collegata a F-24)
- Oggi: `eval-rag` misura copertura dei brani, pagine, OCR e recupero su un corpus inventato: sovrastima i risultati reali.
- Da fare: valutazione locale sul corpus dello studio con l'ambito e la baseline di `eval/rag/baseline.json` come riferimento.
- Origine: piano 008 (D13, D15).

**T-32. Formati e OCR non coperti** — aperta
- Oggi: le tabelle sono lette senza TableFormer (D2: solo layout), l'OCR usa Tesseract con la sola lingua italiana, nessun riconoscimento di formule o timbri; un documento a poco testo è segnalato (`low_text`) ma non reindicizzato in altro modo.
- Da fare: valutare TableFormer e altre lingue sui documenti reali, con il costo in tempo e memoria misurato.
- Origine: piano 008 (D1, D2).

**T-33. Gate `page_accuracy` non rispettato (layout di Docling instabile)** — aperta, accettata dall'owner (2026-12-05)
- Oggi: nel container `page_accuracy` sul dev è 0,9615 (25 snippet su 26) contro il gate 1,0 di D15: in `dev-013` Docling spezza un paragrafo in due blocchi; sull'host lo stesso file si converte intero (dipende dalla piattaforma). `eval-rag` resta rosso (exit 1). Gate, definizione e test non sono stati modificati.
- Da fare: stabilizzare il layout (per esempio `create_orphan_clusters=False`, da misurare in container, o un'altra versione del modello) e ripetere la baseline; solo dopo valutare se la definizione della metrica va rivista.
- Holdout v1 (piano 009, misura del 2026-12-10): `chunk_coverage` e `page_accuracy` valgono entrambe 0,9167 (11 snippet su 12) contro i gate 0,95 e 1,0: stesso difetto di ingestione (brani che spezzano la frase attesa), accettato dall'owner insieme al dev. `eval-rag` resta rosso per questi gate.
- Origine: piano 008 (D15, passo 16).

**T-34. Ottimizzazioni dell'ingestione rinviate** — aperta
- Oggi (misure sul PC dell'owner, 4 thread, CPU): PDF testuale ~1,4 s/pagina (layout ~0,6 s, embedding ~55 % a 2,7 brani/s), scansione ~3,9 s/pagina (OCR ~8,5 s su ~9,1 s di pipeline per 3 pagine), DOCX ~3 s a documento (quasi solo embedding); 5.000 pagine (70 % testo, 30 % scansioni) ≈ 3,0 h contro il budget di 8 h; picco di memoria 3,7 GiB nel container.
- Da fare (in ordine di guadagno atteso): `num_thread` di Ollama e lotti più grandi (-20-30 %); più thread o pagine in parallelo per Tesseract (-30-40 % sulle scansioni, più memoria); percorso rapido `pypdfium2` senza layout per PDF con testo nativo (-40 % sui PDF testuali, perde la struttura); OCR solo sulle pagine senza testo (solo PDF misti); più `RAG_NUM_THREADS` (la chat rallenta).
- Origine: piano 008 (D16).

**T-35. Vuoto di 4347 s nell'indicizzazione e nessun watchdog** — aperta
- Oggi: in una misura di ~79 min l'indicizzazione si è fermata per 4347 s senza consumare tentativi (probabile sospensione del PC o della VM di Docker, non dimostrato); poi è ripresa da sola. Non c'è un controllo che segnali un battito del worker troppo vecchio.
- Da fare: se serve, un watchdog sul battito (`heartbeat_at` in `/rag/status` esiste già) che avvisi l'admin.
- Origine: piano 008 (passo 16).

**T-36. Nessuna uscita da `mass_deletion_paused` dopo una cancellazione reale** — chiusa (piano 009): `POST /rag/confirm-deletions` e `.\run.ps1 confirm-deletions`
- Oggi: la guardia contro le cancellazioni di massa (più del 50 % dei documenti, con almeno 5 tracciati) sospende ogni cancellazione dall'indice a ogni giro finché la condizione dura. Se l'archivio è stato davvero svuotato o riorganizzato, i brani dei documenti spariti restano nell'indice e non c'è un comando per confermare.
- Domanda per l'owner: serve un comando admin per confermare («cancella i documenti spariti»), o basta ricostruire l'indice con `.\run.ps1 reindex`? Finché non si decide, l'unica via è un intervento manuale sul volume `rag-index`.
- Decisione dell'owner (2026-12-06): un comando admin di conferma che sblocca la pausa e rimuove i brani dei documenti spariti, da realizzare nel piano 009.
- Origine: piano 008, review round 1 (finding 12).

**T-37. `test_egress.ps1` sceglie un container a caso tra quelli con la stessa etichetta di servizio** — chiusa (piano 009, passo 17): `Get-Id` filtra `oneoff=False` e segnala più container per servizio; gli smoke usano l'etichetta `llw.test=rag-smoke` e puliscono i residui
- Oggi: lo smoke `tests/integration/test_rag_ingest.py` crea container usa-e-getta con le etichette Compose del servizio `core`; se il test viene interrotto (Docker chiuso, uscita 137) il container resta. `test_egress.ps1` prende allora il container fermo e segnala `core: container non in esecuzione` e una violazione sulle reti (falso positivo, 2026-12-09; risolto rimuovendo a mano il container e il volume `llw_rag-smoke-*`).
- Da fare: in `test_egress.ps1` filtrare per `com.docker.compose.oneoff=False` o per il container in esecuzione, e far pulire allo smoke i container rimasti da esecuzioni precedenti.
- Origine: piano 008, gate dopo il round 3.

### B5. Retrieval e citazioni (piano 009)

**T-38. Retrieval da rimisurare su documenti reali prima dell'uso in studio** — aperta (collegata a T-31, F-24)
- Oggi: la baseline di ADR 007 è sul corpus sintetico, fatto di atti quasi identici: il recupero ibrido (`hybrid_recall_at_5` 0,28 sul dev v1, 0,50 sull'holdout v1) sta sotto il solo full-text (0,54 e 0,58) perché la ricerca densa non separa i numeri di fattura e la fusione RRF premia il rumore denso. L'obiettivo NF-11 (recall@5 >= 0,85) non è raggiunto sul v1. Il punteggio BM25 minimo (`RELEVANCE_TEXT_MIN_SCORE` 7,0) dipende dalla dimensione e dal vocabolario del corpus.
- Da fare: misurare su un campione di documenti reali dello studio (senza esportare dati, INV-7), ritarare soglie e candidati, ripetere l'ADR 007; valutare allora reranker (T-40) o contesto nell'embedding (T-41).
- Origine: piano 009 (passo 15, decisione dell'owner 2026-12-10).

**T-39. Le domande "quasi pertinenti" senza risposta non producono "non trovato"** — aperta
- Oggi: se la domanda condivide parte e tipo di atto con un documento ma chiede un numero inesistente, il full-text (BM25 12-20) supera la soglia: `not_found_accuracy` sul gold v2 = 0,0 (dev e holdout). La risposta dipende dal modello, che dal prompt fisso dovrebbe dire che non risulta.
- Mitigazione: la verifica delle citazioni (INV-9) impedisce fonti inventate; `answer_has_citation` e `citation_accuracy` misurano il resto. Da fare: valutare un controllo sul numero chiave della domanda o un reranker.
- Origine: piano 009 (passo 15).

**T-40. Reranker non attivo** — aperta
- Oggi: nessun reranker (ADR 013 D2, confermata il 2026-12-10); `RERANK_ENABLED` è rifiutato. Memoria del core già vicina ai 4 GB.
- Da fare: riconsiderare con le misure su documenti reali (T-38).
- Origine: piano 009 (D2).

**T-41. Contesto del documento nell'embedding** — aperta
- Oggi: ogni brano è incorporato da solo (senza titolo del documento o delle sezioni nel testo).
- Da fare: provare il prefisso con titolo e parte sul gold set e su documenti reali (cambia il chunker: ricostruzione dell'indice).
- Origine: piano 009 (D22).

**T-42. Lo storico della conversazione non entra nel retrieval** — aperta (anche domanda per i clienti)
- Oggi: la ricerca usa solo l'ultimo messaggio dell'utente; "e quanto ai ritardi?" senza contesto non trova nulla.
- Domanda per i clienti: serve la riscrittura della domanda con lo storico?
- Origine: piano 009 (D5).

**T-43. Citazioni non cliccabili e `/rag/source` rinviato** — aperta (domanda per i clienti, F-26)
- Oggi: la sezione "Fonti" mostra percorso e pagina (o sezione e paragrafo per i DOCX) ma non apre il file né l'estratto.
- Da fare: decidere con i clienti se servono link o un endpoint che mostri l'estratto (ADR 009 per l'accesso).
- Origine: piano 009 (D9).

**T-44. Filtri cliente/fascicolo per sottostringa** — aperta
- Oggi: `[cliente=Rossi]` corrisponde per sottostringa, senza maiuscole: "Rossi" trova anche "Rossini". Nessun elenco dei valori possibili.
- Da fare: corrispondenza esatta o suggerimenti, secondo i clienti.
- Origine: piano 009 (D6).

**T-45. Latenza del retrieval misurata su dati sintetici** — aperta
- Oggi: p50 62-71 ms e p95 77-94 ms per l'intero recupero (embedding, due ricerche, fusione) su 1.484 brani, PC dell'owner (CPU); la risposta del modello locale domina. Nessun benchmark autonomo (`benchmarks/rag_retrieval.py` non scritto: la misura sta in `eval_cli`).
- Da fare: misurare con un indice reale e con il worker in indicizzazione (NF-12).
- Origine: piano 009 (D23).

**T-46. Archivio svuotato davvero non confermabile** — aperta
- Oggi: un archivio con zero file resta `archive_unavailable` e `confirm-deletions` non agisce (D15): per vuotare l'indice serve `.\run.ps1 reindex` o un intervento sul volume.
- Da fare: decidere se serve un secondo comando.
- Origine: piano 009 (D15).

**T-47. Scenario e2e `archivio-cloud-anonimizzato` non eseguito su uno stack reale** — aperta
- Oggi: `test_archive_cloud_flow_with_mock_provider` esiste ma richiede lo stack di prova con `ARCHIVE_PATH` sul corpus sintetico; sullo stack dell'owner (archivio reale) risponde 503. Il flusso senza archivio passa con l'override di test (2026-12-10) e la parte con archivio è coperta dai test di sicurezza del core con indice vero (INV-1, 4, 5, 11).
- Da fare: un progetto Compose isolato con il corpus sintetico (porte e volumi propri).
- Origine: piano 009 (passo 13).

**T-48. Un brano può far scrivere al modello una falsa sezione di fonti** — aperta (rischio residuo, review round 1 del piano 009)
- Oggi: un brano dell'archivio può contenere testo che induce il modello a scrivere una sezione che sembra l'elenco delle fonti, con un file inventato. Il core intesta la sua sezione "Fonti verificate dal sistema:" (più difficile da imitare, ma è una stringa pubblica) e neutralizza i marcatori `[Sn]` e simili dentro i brani; il testo libero del modello resta però non verificabile oltre le citazioni.
- Dalla review round 3 (basso rischio): (1) una definizione di riferimento Markdown `[S1]: http://x` a inizio riga diventa `[1]: http://x` e rende `[1]` un link all'URL scelto dal modello; (2) la forma annidata `[7[S9]]` diventa `[7]` (citazione falsa visibile, senza fonte, con avviso) e `strip_labels` può generare un marcatore (`[[3]3]` diventa `[3]`); (3) l'hold in streaming ha costo quadratico entro 4096 caratteri (circa 0,2 s ogni 4 kB con chunk da 4 caratteri, 0,85 s un carattere alla volta), limitato. Soluzione proposta: `:` trattato come `(`; separatore dopo un gruppo rimosso dentro un'apertura con cifre; `strip_labels` ripetuto fino a punto fisso; per il punto 3 memorizzare la posizione già scansionata dell'hold.
- Forme residue che restano testo normale e non sono marcatori (review round 2, punto 2): Markdown (`[**3**]`), entità HTML (`&#91;3&#93;`), parole italiane dentro le parentesi (`[1 e 2]`, `[3, p. 4]`, `[S1, pag. 3]`) e gruppi con spazi oltre 4096 caratteri. Il rischio è basso (servono un output insolito del modello o un brano ostile) e le fonti mostrate restano solo quelle verificate dal core.
- Da fare: valutare un controllo sul testo emesso dal modello prima della sezione delle fonti (per esempio rimuovere un'intestazione simile) o un contrassegno grafico delle fonti verificate.
- Origine: piano 009, review round 1 (punto 6).

**T-49. Risposta locale con `citations_valid` 0 e `citations_removed` 2** — aperta (prova nel browser del piano 009)
- Oggi: con documenti reali una risposta di `archivio-locale` ha mostrato nessuna citazione valida e due rimosse: il modello locale non ha seguito il formato `[Sn]` (o ne ha usato uno diverso).
- Da fare: indagare con soli conteggi e punteggi quale formato produce il modello locale (collegata a T-48 e al prompt del piano 009, domanda D23); decidere se adattare il prompt o il modello.
- Origine: piano 009, prova nel browser dell'owner (2026-12-10).

**T-50. `run.ps1 up` non ricrea litellm quando cambia il file della chiave** — aperta
- Oggi: dopo la correzione della chiave Anthropic non valida (401) il container `litellm` ha continuato a usare la chiave vecchia finché non è stato ricreato a mano.
- Da fare: far ricreare `litellm` a `up` quando il secret file cambia (per esempio un hash del file come etichetta o variabile, senza leggerne né stamparne il contenuto).
- Origine: piano 009, prova nel browser dell'owner (2026-12-10).

**T-51. La risposta cloud non è visibile in Open WebUI con l'archivio** — aperta, confermata dall'owner come passo del piano 010
- Oggi: la risposta è salvata nel messaggio (in coda all'anteprima, dopo "---"), ma con l'archivio l'anteprima è lunga (circa 7.000 caratteri, 3 blocchi `<details>`) e l'owner non la vede.
- Da fare: mostrare la risposta cloud come messaggio separato oppure comprimere l'anteprima.
- Origine: piano 009, prova nel browser dell'owner (2026-12-10).

**T-52. Pratica riconosciuta dal nome delle cartelle e ricerca ristretta al sotto-albero** — aperta (richiesta dell'owner per il piano 010; anche domanda per i clienti)
- Oggi: la domanda "pratica <cliente>" dà "non trovato" su un archivio reale (vedi T-38) e il filtro cliente/fascicolo è per sottostringa (T-44).
- Da fare: riconoscere la pratica dal nome delle cartelle a ogni livello dell'albero, restringere la ricerca alla sottocartella con il suo sotto-albero e mantenerla nella conversazione; soglie indipendenti dalla dimensione dell'archivio; eventuale supporto a eml e txt (T-32).
- Origine: piano 009, prova nel browser dell'owner (2026-12-10).

**T-53. Interpretazione della domanda con il modello prima della ricerca** — aperta (domanda dell'owner, prova nel browser del piano 010)
- Oggi: in `archivio-locale` la ricerca è a regole (pratica dai nomi delle cartelle, ricerca ibrida, criterio di pertinenza); il modello locale vede la domanda solo dopo, insieme ai brani. Una richiesta formulata in modo che le regole non capiscono (per esempio "fammi un resoconto dei contenuti della pratica") dà "non trovato" prima che il modello la veda. Il piano 010 copre i casi tipici con un elenco fisso di parole di richiesta per la panoramica (D11, `REQUEST_WORDS`).
- Da valutare: un passaggio del modello locale prima della ricerca che riconosca l'intento (panoramica, domanda puntuale, elenco di documenti) o riscriva la domanda in parole chiave. Il pre-filtro di accesso e la restrizione alla pratica restano nella query sull'indice (INV-8), mai decisi dal modello. Da misurare con `eval-private` (domande recuperate in più) contro la latenza aggiunta su CPU e il modello necessario.
- Decisione: dopo le misure su documenti reali del piano 010 (passo 15), come possibile piano successivo.
- Origine: piano 010, passo 14, domanda dell'owner (2026-12-11).
