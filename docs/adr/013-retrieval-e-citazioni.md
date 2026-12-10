# 013 — Retrieval, citazioni verificate e archivio in modalità cloud

Stato: Accettata (owner, 2026-12-09; D1-D24 come raccomandate)
Data: 2026-12-09

## Contesto

La fase 7 rende reale `archivio-locale` sull'indice del piano 008 (ADR 006, 012). Il TRD §2.6
prevedeva ricerca ibrida, reranking con `bge-reranker-v2-m3`, soglia di pertinenza e citazioni
`[Sn]` sostituite con file e pagina. Restavano da decidere: come fondere le due ricerche, se
introdurre il reranker (nuovo modello, memoria del core già vicina ai 4 GB), come dire "non
trovato", come mostrare le citazioni, come attivare l'archivio in modalità cloud e dove tenere le
fonti di una bozza, come leggere l'indice dal processo dell'API mentre il worker scrive, e come
confermare le cancellazioni sospese dalla guardia (DEBT T-36).

## Decisione

1. Ricerca ibrida: ricerca densa (bge-m3) e full-text italiana, ciascuna con il pre-filtro di
   accesso e i filtri cliente/fascicolo nella query (INV-8), fuse con Reciprocal Rank Fusion
   (k = 60) nel core (D1). Nessun ripiego se una delle due non è disponibile (D13).
2. Nessun reranker in questa fase: interfaccia predisposta, `RERANK_ENABLED` non attivabile;
   il TRD §2.6 punto 4 è sospeso fino a una nuova decisione con le misure (D2).
3. "Non trovato" senza chiamare il modello se nessun brano denso supera la soglia di similarità
   e la ricerca full-text non trova nulla; soglia tarata sul dev (D3). `TOP_K` 6 e budget del
   contesto in caratteri (D4). Al modello: prompt fisso, brani, ultimo messaggio (D5).
4. Filtri `[cliente=…] [fascicolo=…]` nel messaggio, per sottostringa senza maiuscole (D6).
5. Citazioni: il modello cita `[Sn]`; il core accetta solo identificativi di brani forniti per
   quella domanda, li numera `[1]…[n]` e aggiunge le "Fonti verificate dal sistema" (percorso e pagina per i PDF,
   sezione e paragrafo per i DOCX); le altre sono rimosse e segnalate; senza citazioni valide
   la risposta riceve un avviso (D7, D8, INV-9). I percorsi non entrano mai nel prompt né nel
   payload cloud. `GET /rag/source` è rinviato (D9).
6. Modalità cloud con archivio tramite il modello `archivio-cloud-anonimizzato` (D10): brani
   etichettati `[Sn]` pseudonimizzati con la domanda in una sola chiamata, anteprima con legenda
   locale delle fonti fuori dall'impronta (D12), fonti della bozza cifrate in
   `drafts.sources_enc` (ADR 003, D11), citazioni risolte in locale dopo la ri-identificazione.
7. L'API legge l'indice con un lettore che non scrive e rifiuta un indice costruito con un altro
   modello, digest o chunker (D14).
8. Conferma delle cancellazioni: endpoint admin vincolato al numero di documenti spariti
   mostrato in `/rag/status`, valido solo con `mass_deletion_paused`, una sola volta (D15).

## Alternative considerate

- Ricerca ibrida nativa di LanceDB: fusione meno controllabile, pre-filtro da dimostrare.
- `bge-reranker-v2-m3` subito: memoria e latenza su CPU non compatibili con il limite attuale del
  core senza misure.
- Soglia sul punteggio RRF: non misura la pertinenza.
- Storico della conversazione nel prompt: citazioni dei turni precedenti non verificabili.
- Archivio sempre attivo in modalità cloud: più dati in uscita del necessario.
- Solo `chunk_id` nella bozza: citazioni perse se il documento cambia prima dell'approvazione.
- Conferma delle cancellazioni senza numero atteso: si potrebbe confermare un disco staccato.

## Conseguenze

- `llw.db` passa alla versione 2 (`drafts.sources_enc`) e `state.db` alla versione 2
  (`deletion_confirmations`, `pending_deletions`): migrazioni incrementali, backup consigliato
  prima dell'aggiornamento.
- Gli utenti vedono un quarto modello. Le risposte dall'archivio mostrano percorsi che possono
  contenere nomi di clienti (tutti vedono tutto, ADR 009); mai nei log né nel payload cloud.
- La qualità del retrieval senza reranker dipende dalla fusione; i gate sono in ADR 007.

## Invarianti/requisiti toccati

INV-1, INV-4, INV-5, INV-8, INV-9, INV-11; F-43, F-44, F-45, F-46, F-47, F-49, F-50, NF-11,
NF-12; TRD §2.1, §2.6, §4.1b, §4.2, §5, §7; ADR 003, 005, 006, 007, 009, 011, 012.
