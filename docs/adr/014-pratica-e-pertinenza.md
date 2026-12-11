# 014 — Pratica dal nome delle cartelle, pertinenza indipendente dalla dimensione dell'archivio, risposta cloud separata dall'anteprima

Stato: Accettata (owner, delega 2026-12-10; D1-D20 come raccomandate)
Data: 2026-12-10

## Contesto

La prova nel browser dell'owner su documenti reali (piano 009, 2026-12-10) ha mostrato che: la
domanda "pratica <cliente>" dà "non trovato" perché la soglia BM25 assoluta (7,0, tarata su
1.484 brani sintetici) non è raggiungibile su 93 brani reali (massimo 3,44) e la similarità densa
resta sotto 0,54; il nome del cliente sta nel nome delle cartelle, non sempre nel testo; la
risposta cloud con l'archivio, aggiunta in coda a un'anteprima di circa 7.000 caratteri, non è
visibile; il modello locale non segue sempre il formato `[Sn]`. Il POC su documenti reali con il
cloud attivo richiede di risolvere questi punti e di misurare senza esportare dati (INV-7).

## Decisione

1. Pratica: il core riconosce la pratica confrontando la domanda con i nomi delle cartelle a
   ogni livello dell'archivio indicizzato (normalizzazione, parole generiche, tolleranza ai
   refusi), oppure dalla forma `[pratica=…]`; più candidati → elenco e domanda all'utente, senza
   modello né bozza; nessun candidato → tutto l'archivio. La ricerca è ristretta al sotto-albero
   con un predicato nella query pre-filtrata (INV-8). La pratica non è un permesso (ADR 009).
2. Persistenza: la prima riga di ogni risposta del core dichiara la pratica in uso; il core la
   rilegge dall'ultima risposta che la contiene (modifica di ADR 013 D5: dallo storico si legge
   solo la pratica, la domanda resta l'ultimo messaggio). Nessuno stato nuovo nel core.
3. Filtri: `[cliente=…]`/`[fascicolo=…]` restano (ADR 013 D6) e si combinano in AND con la
   pratica; la pratica è riconosciuta anche senza sintassi (modifica di D6).
4. Pertinenza (modifica di ADR 013 D3 e ADR 007 punto 6): un risultato è pertinente se la
   copertura dei termini di contenuto della domanda in un brano candidato raggiunge
   `RELEVANCE_MIN_COVERAGE`, oppure la similarità densa raggiunge `RELEVANCE_THRESHOLD`, oppure
   il nome di un file corrisponde alla domanda; la soglia BM25 assoluta è tolta. Con la pratica
   stabilita e nessun altro termine, nessuna soglia (panoramica della pratica).
5. Nomi di file: corrispondenza nel catalogo dei nomi e terza lista nella fusione RRF, con
   ricerca densa pre-filtrata sui documenti corrispondenti; nessuna colonna nuova nell'indice.
6. Risposta cloud: all'approvazione il core restituisce anche una resa completa del messaggio
   (risposta in testa, anteprima approvata in un solo blocco richiudibile); l'Action la sostituisce
   al messaggio (ADR 005: l'Action resta solo collegamento).
7. Guardia cloud per pratica (se approvata): in `archivio-cloud-anonimizzato` il retrieval è
   ristretto, nel pre-filtro, alle pratiche di un elenco locale fuori dal repository; elenco
   vuoto = archivio cloud disattivato.
   **Revocato il 2026-12-11 dall'owner** (durante il passo 14 del piano 010): nessuna guardia per
   pratica; tutto l'archivio puo' essere cercato in modalita' cloud e l'utente decide a ogni invio
   con anteprima e approvazione (INV-1, INV-4, INV-11 invariate).
8. Misura su dati reali: gold set privato fuori dal repository, comandi che stampano solo
   aggregati; taratura e verifica separate; i gate per il via libera al POC sono decisi
   dall'owner con i numeri (emendamento di ADR 007).

## Alternative considerate

- Pratica solo con sintassi esplicita: nessun falso positivo, poco usabile.
- Pratica in una colonna cifrata di `llw.db`: sbaglia dopo modifiche o rigenerazioni dei messaggi.
- Colonna full-text sui percorsi o percorso nel testo dei brani: ricostruzione o punteggi uguali
  per tutti i brani di un documento; nomi dei clienti negli embedding.
- BM25 normalizzato o soglia autotarata: frequenze non esposte da LanceDB; comportamento opaco.
- Soglie assolute ritarate per ogni studio: da rifare quando l'archivio cresce.
- Nuovo messaggio creato dall'Action: dipende da API interne di Open WebUI.

## Conseguenze

- Le risposte dall'archivio iniziano sempre con la riga della pratica; i percorsi delle cartelle
  (nomi di clienti) compaiono nella chat come già nelle fonti, mai nei log né nel payload.
- Un falso positivo restringe la ricerca alla pratica sbagliata: è visibile e si annulla con
  «tutto l'archivio»; la frequenza si misura sui dati reali.
- `RELEVANCE_TEXT_MIN_SCORE` diventa inefficace (accettata e ignorata, con avviso nel log).
- L'Action "Approva e invia" va reinstallata (versione 1.1.0).
- La baseline sintetica di ADR 007 si aggiorna solo con l'OK dell'owner; gli obiettivi NF-11 si
  misurano sui dati reali dello studio prima del POC.

## Invarianti/requisiti toccati

INV-1, INV-4, INV-5, INV-7, INV-8, INV-9, INV-10, INV-11; F-11, F-13, F-15, F-43–F-47, F-49,
F-51, NF-02, NF-04, NF-11, NF-12; TRD §2.1, §2.5, §2.6, §4.1b, §4.2, §5, §7; ADR 005, 007, 009,
011, 013.
