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

**F-01. Numero del decreto ingiuntivo** — aperta
- Oggi: "D.I. n. 2210/2026" è mascherato come numero di ruolo (RG). È una scelta prudente.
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
- Oggi: "Paoloni Fabio" come ditta riceve un pseudonimo da società, non da persona.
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

**F-23. Messaggio di sistema della chat locale** — aperta
- Oggi: il prompt fisso dice che nessun dato è inviato a servizi esterni.
- Domanda: quando arriva la modalità cloud (fase 5), come va comunicato agli utenti cosa esce dallo studio e cosa no?
- Origine: piano 004.

**F-24. Affidabilità misurata su dati sintetici** — aperta
- Oggi: le metriche vengono da testi inventati e sovrastimano quelle reali (piano 005, R1).
- Domanda: lo studio è disposto a eseguire una valutazione locale su documenti propri? Si fa sulla macchina dello studio, i dati non escono e non entrano nel repository (INV-7).
- Origine: piano 005 R1.

---

## B. Tecniche: debito da ripagare

### B1. Anonymizer

**T-01. IBAN sull'holdout sotto 0,99** — in corso
- Oggi: 0,957, cioè 22 IBAN riconosciuti su 23.
- Da fare: verifica al passo 14 del piano 006. Se resta sotto, decide l'owner. Il minimo non si abbassa.
- Origine: piano 006 D4.

**T-02. Telefoni e date di nascita sull'holdout** — aperta
- Oggi: telefoni 0,90, date di nascita 0,94. Non c'è un target del PRD.
- Da fare: decidere se fissare un minimo.
- Origine: piano 006 passo 5.

**T-03. Licenza del modello rizzo-pii** — decisa (rischio accettato, piano 006 D1)
- Oggi: è MIT solo nei metadati e nel README. Manca il file LICENSE.
- Da fare: ricontrollare a ogni cambio di revisione.
- Origine: ADR 010.

**T-04. Offset in code point Python** — aperta
- Oggi: gli offset non sono convertiti per i client UTF-16 e per i byte.
- Da fare: gestirli nella fase 5 (anteprima).
- Origine: piano 005.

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

**T-12. `bge-m3` con tag `latest`** — aperta
- Oggi: il modello di embedding è scaricato col tag `latest`.
- Da fare: fissare la versione nel piano RAG (fase 6), per INV-6.
- Origine: piano 004.

**T-13. Header d'identità non firmati** — aperta
- Oggi: gli header utente non hanno una firma (JWT). Questa protezione è fuori dall'MVP per decisione dell'owner.
- Da fare: aggiungerla in un piano di hardening.
- Origine: piano 004.

**T-14. CI su GitHub mai eseguita** — aperta
- Oggi: il repository non è mai stato pubblicato, quindi i job (compreso `eval-anon`) non sono mai stati visti verdi.
- Da fare: controllarli al primo push.
- Origine: piani 005 e 006.
