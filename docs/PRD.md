# PRD — AI privata per lo studio legale

> Product Requirements Document. Descrive **cosa** costruiamo e **perché**.
> Il **come** è nel [TRD](TRD.md), il **modo di lavorare** nel [WORKFLOW](WORKFLOW.md).
> I punti marcati `[DA CONFERMARE]` sono ipotesi da validare prima della fase in cui servono.

| Campo | Valore |
|---|---|
| Versione | 0.2 (bozza) — RAG sull'archivio incluso nell'MVP |
| Owner | Product owner / unico sviluppatore |
| Stato | In sviluppo — MVP |
| Ultimo aggiornamento | 2026-11-09 |

---

## 1. Problema

I micro-studi legali italiani (1–3 professionisti, nessun IT interno) vogliono usare i modelli linguistici per lavorare più velocemente, ma:

- non possono inviare a un servizio cloud atti che contengono dati personali e giudiziari dei clienti senza garanzie (GDPR, segreto professionale);
- i modelli che girano in locale su un PC da studio sono buoni per compiti semplici, deboli sulla redazione;
- non hanno nessuno che installi, aggiorni e mantenga uno strumento complesso;
- la L. 132/2025 (art. 13) richiede che il professionista resti responsabile del risultato e possa verificarlo.

## 2. Soluzione in una frase

Un assistente AI che gira sul PC dello studio, **risponde a partire dall'archivio documentale dello studio citando file e pagina**, usa un modello **locale** per default e, quando serve un modello cloud più capace, invia **solo testo pseudonimizzato e approvato dall'avvocato**, tenendo traccia di ogni invio.

## 3. Utenti

| Persona | Descrizione | Bisogno principale |
|---|---|---|
| **Avvocato titolare** | Usa lo strumento ogni giorno, competenze informatiche basse | Risposte utili senza rischi per i dati dei clienti |
| **Praticante / collaboratore** | Usa lo strumento per ricerche e prime bozze | Velocità, istruzioni semplici |
| **Installatore / supporto** (noi) | Installa e mantiene presso più studi | Installazione rapida, aggiornamenti senza sorprese, poco supporto |

## 4. Obiettivi e non-obiettivi

### Obiettivi (MVP)

- **O1** Chat in italiano con un modello locale, senza che nessun dato esca dal PC.
- **O2** Invio al modello cloud solo dopo pseudonimizzazione automatica, anteprima e approvazione esplicita.
- **O3** Ri-identificazione automatica della risposta cloud in locale, così l'avvocato legge nomi reali.
- **O4** Registro locale ed esportabile di ogni invio al cloud.
- **O5** Installazione su un PC Windows dello studio in meno di 2 ore.
- **O6** Domande in linguaggio naturale sull'archivio dello studio (PDF, scansioni, DOCX), con risposte che citano **sempre** file e pagina di origine, così l'avvocato può verificarle.

### Non-obiettivi (MVP)

- Indicizzazione di email, PEC, gestionali o cartelle di rete remote: solo una cartella locale (o montata sul PC) indicata in configurazione.
- Ricerca su banche dati giuridiche esterne (giurisprudenza, normativa online).
- Integrazione con email, gestionali, PEC, processo civile telematico.
- App mobile, accesso da fuori studio.
- Supporto macOS/Linux come target cliente.
- Consulenza legale automatica: lo strumento assiste, non decide.

## 5. Requisiti funzionali

Priorità: **M** = Must (MVP), **S** = Should, **C** = Could.

### 5.1 Chat

| ID | Requisito | Priorità |
|---|---|---|
| F-01 | L'utente accede da browser sul PC dello studio con un proprio account | M |
| F-02 | L'utente sceglie tra due modalità: **Locale** (default) e **Cloud anonimizzato** | M |
| F-03 | In modalità Locale nessuna richiesta esce dalla macchina | M |
| F-04 | Le conversazioni restano salvate in locale e sono visibili solo al loro autore | M |
| F-05 | L'utente può caricare un documento (PDF testuale, DOCX) nella conversazione | S |

### 5.1b Ricerca sull'archivio (RAG)

| ID | Requisito | Priorità |
|---|---|---|
| F-40 | Il sistema indicizza una cartella di archivio indicata in configurazione: PDF testuali, PDF scansionati (con OCR in italiano), DOCX | M |
| F-41 | L'indicizzazione è **incrementale**: file nuovi, modificati, rinominati o cancellati vengono rilevati senza ricostruire tutto l'indice | M |
| F-42 | L'archivio viene letto in **sola lettura**: il sistema non modifica, sposta né cancella mai i file dello studio | M |
| F-43 | L'utente può porre domande sull'archivio in entrambe le modalità (Locale e Cloud anonimizzato) | M |
| F-44 | Ogni risposta basata sull'archivio cita **file e pagina** di ogni affermazione; le citazioni sono cliccabili o comunque individuabili | M |
| F-45 | Il sistema **non mostra citazioni inventate**: ogni citazione deve corrispondere a un brano effettivamente recuperato; quelle non verificabili vengono rimosse e segnalate | M |
| F-46 | Se nell'archivio non c'è nulla di pertinente, il sistema lo dice invece di rispondere a memoria | M |
| F-47 | L'utente può restringere la ricerca a un **cliente** o a un **fascicolo** | M |
| F-48 | Separazione per utente: un praticante vede solo i fascicoli a cui è abilitato; il filtro vale anche sui risultati della ricerca, non solo nell'interfaccia — **rinviato oltre l'MVP (ADR 009)** | M |
| F-49 | In modalità Cloud, anche i brani recuperati dall'archivio passano dalla pseudonimizzazione e compaiono nell'**anteprima** prima dell'invio | M |
| F-50 | Il titolare (nell'MVP: admin Open WebUI, ADR 009) vede lo stato dell'indicizzazione: documenti indicizzati, in coda, falliti (con motivo, senza contenuti) | M |
| F-51 | I metadati cliente/fascicolo vengono ricavati dalla struttura delle cartelle (es. `Archivio\<Cliente>\<Fascicolo>\…`) | M |
| F-52 | Filtri aggiuntivi per data e tipo di atto | C |

### 5.2 Pseudonimizzazione e anteprima

| ID | Requisito | Priorità |
|---|---|---|
| F-10 | In modalità Cloud, il testo viene pseudonimizzato automaticamente (persone, società, CF, P.IVA, IBAN, indirizzi, telefoni, email, numeri di RG, targhe, date di nascita) | M |
| F-11 | Prima dell'invio l'utente vede un'**anteprima** del testo esatto che verrà inviato, con le parti mascherate evidenziate | M |
| F-12 | L'utente può aggiungere o togliere mascherature dall'anteprima | S |
| F-13 | L'invio avviene solo dopo che l'utente preme **Approva e invia** | M |
| F-14 | Gli stessi soggetti hanno lo stesso pseudonimo per tutta la conversazione | M |
| F-15 | La risposta del modello cloud viene mostrata con i nomi reali ripristinati | M |
| F-16 | Se un pseudonimo nella risposta non è riconducibile a un soggetto, l'utente viene avvisato | M |
| F-17 | Se qualcosa va storto (anonimizzatore non disponibile, timeout, errore) **non viene inviato nulla** e l'utente riceve un messaggio chiaro | M |

### 5.3 Registro invii

| ID | Requisito | Priorità |
|---|---|---|
| F-20 | Ogni invio al cloud viene registrato: data/ora, utente, provider, modello, testo inviato (pseudonimizzato), numero e tipo di entità mascherate, correzioni manuali, costo stimato | M |
| F-21 | Il registro non contiene mai i dati reali né la tabella di corrispondenza | M |
| F-22 | Il titolare (nell'MVP: admin Open WebUI, ADR 009) può esportare il registro in CSV | M |
| F-23 | Export in PDF leggibile | S |

### 5.4 Installazione e manutenzione

| ID | Requisito | Priorità |
|---|---|---|
| F-30 | Avvio, arresto, log e test con un unico script (`run.ps1`) | M |
| F-31 | Configurazione tramite un solo file `.env` con valori di esempio commentati | M |
| F-32 | Uso della GPU NVIDIA se presente, CPU altrimenti, scelto da configurazione | M |
| F-33 | Aggiornamento con possibilità di tornare alla versione precedente | S |
| F-34 | Backup e ripristino di conversazioni, registro, indice dell'archivio e configurazione | S |

## 6. Requisiti non funzionali

| ID | Area | Requisito |
|---|---|---|
| NF-01 | Privacy | Solo il servizio gateway può raggiungere internet; tutti gli altri sono isolati a livello di rete (rivisto da ADR 004: anche `webui` ha accesso, rischio accettato e mitigato da configurazione) |
| NF-02 | Privacy | Nessun testo in chiaro (prompt, risposte, nomi) nei log applicativi |
| NF-03 | Privacy | Nessuna telemetria verso terzi da nessun componente |
| NF-04 | Qualità anonimizzazione | Recall ≥ 99% su CF, P.IVA, IBAN; ≥ 97% su nomi di persona; precisione ≥ 85% (sul gold set) |
| NF-05 | Prestazioni | Anteprima pseudonimizzata pronta in < 5 s per 2.000 parole su hardware di riferimento `[DA CONFERMARE]` |
| NF-06 | Prestazioni | Primo token del modello locale in < 3 s su hardware di riferimento `[DA CONFERMARE]` |
| NF-07 | Operatività | Installazione da zero < 2 ore; tutti i servizi healthy in < 3 minuti dall'avvio |
| NF-08 | Affidabilità | Riavvio del PC → servizi di nuovo disponibili senza intervento |
| NF-09 | Lingua | Interfaccia e messaggi d'errore in italiano |
| NF-10 | Licenze | Solo componenti con licenza compatibile con uso commerciale; branding di Open WebUI lasciato intatto |
| NF-11 | Qualità RAG | Sul set di domande di valutazione: brano corretto tra i primi 5 risultati in ≥ 85% dei casi; 100% delle citazioni mostrate riconducibili a un brano recuperato `[soglie da confermare dopo la prima misura]` |
| NF-12 | Prestazioni RAG | Risposta dall'archivio (recupero + primo token) in < 8 s su hardware di riferimento `[DA CONFERMARE]` |
| NF-13 | Indicizzazione | Indicizzazione iniziale di 5.000 pagine in una notte (≤ 8 ore) sulla fascia base; un file modificato è ricercabile entro 5 minuti `[DA CONFERMARE]` |
| NF-14 | Privacy RAG | Testo estratto, brani e vettori restano sul PC e sono inclusi nel perimetro "mai fuori dalla macchina" |

## 7. Hardware di riferimento `[DA CONFERMARE]`

| Fascia | Configurazione | Modello locale atteso |
|---|---|---|
| Base | Windows 11, 32 GB RAM, nessuna GPU dedicata | 7–9B quantizzato, solo compiti leggeri |
| Consigliata | Windows 11, 32–64 GB RAM, GPU NVIDIA ≥ 12 GB VRAM | 12–14B quantizzato |

## 8. Metriche di successo (pilota)

- ≥ 2 studi pilota usano lo strumento almeno 3 giorni a settimana per 4 settimane.
- 0 fughe di dati identificativi rilevate nei controlli a campione del registro.
- ≥ 70% delle richieste servite dal modello locale.
- ≥ 50% delle conversazioni usa la ricerca sull'archivio.
- Nei controlli a campione, ≥ 90% delle citazioni giudicate pertinenti dall'avvocato.
- Tempo medio di installazione presso il cliente < 2 ore.
- ≤ 1 intervento di supporto al mese per studio dopo il primo mese.

## 9. Rischi e mitigazioni

| Rischio | Impatto | Mitigazione |
|---|---|---|
| Falsi negativi dell'anonimizzatore | Alto (dato personale inviato) | Cascata regole + modello PII + anteprima obbligatoria; gold set in CI |
| Quasi-identificatori (es. "il sindaco di un comune di 800 abitanti") | Alto | Anteprima con conferma umana; comunicarlo come rischio residuo |
| È pseudonimizzazione, non anonimizzazione | Medio (legale) | DPA con il provider cloud comunque necessario; dirlo chiaramente nel materiale commerciale |
| Docker Desktop su Windows instabile o lento | Medio | Script di diagnosi, limiti di memoria WSL2 documentati, hardware di riferimento |
| Modello locale insufficiente | Medio | Set di compiti di valutazione in italiano giuridico; cloud come opzione |
| Citazioni sbagliate o inventate | Alto (fiducia, responsabilità art. 13) | Verifica meccanica citazione ↔ brano recuperato; risposta "non trovato" se manca contesto |
| Praticante vede fascicoli non autorizzati tramite la ricerca | Alto | Filtro permessi applicato nel core durante il recupero, coperto da test — **rinviato oltre l'MVP (ADR 009)**: nell'MVP tutti gli utenti vedono tutto, rischio accettato dall'owner |
| Scansioni di bassa qualità (OCR scarso) | Medio | OCR italiano, segnalazione dei documenti con testo estratto scarso nello stato indicizzazione |
| Indicizzazione lenta sulla fascia base | Medio | Indicizzazione notturna, incrementale; misura in fase di pilota |
| Archivi disordinati (nessuna struttura cliente/fascicolo) | Medio | Regola di mappatura cartelle configurabile; fallback "senza fascicolo" (nell'MVP visibile a tutti, ADR 009) |
| Licenze dei componenti | Medio | Verifica licenza prima di ogni nuova dipendenza (vedi WORKFLOW) |
| Supply chain (es. pacchetti PyPI compromessi) | Alto | Versioni e digest fissati, lockfile con hash, aggiornamenti solo dopo test |

## 10. Domande aperte

1. Dove si trova l'archivio nei primi studi pilota (disco locale, NAS, cartella sincronizzata) e com'è organizzato?
2. Quale provider cloud per il pilota (con zero data retention e hosting UE)?
3. L'anteprima/approvazione si fa con una Action di Open WebUI o con una pagina dedicata servita dal core?
4. Account utente: gestiti da Open WebUI o da un sistema esterno?
5. Hardware di riferimento definitivo per le due fasce.
