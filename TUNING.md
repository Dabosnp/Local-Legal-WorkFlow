# Tuning

Considerazioni da valutare durante i test veri. Qui non si applica nulla: quando una scelta è
decisa, va nella configurazione e nel file del servizio.

Misure del 2026-11-02, su PC di sviluppo: solo CPU, 8 core, 25,8 GB di RAM.

## Ollama e modello

### Quanto a lungo tenere il modello in RAM

- **Oggi:** valore predefinito di Ollama, circa 5 minuti dopo l'ultima richiesta.
- **Leva:** `OLLAMA_KEEP_ALIVE` in `compose.yml` (es. `1h`; `-1` = sempre caricato).
- **Compromesso:** evita circa 42 s di caricamento dopo una pausa, ma tiene occupati circa 9 GiB.
- **Da capire nei test:** ogni quanto gli utenti fanno pause lunghe e se la macchina dello studio
  è dedicata.

### Contesto

- **Oggi:** `OLLAMA_CONTEXT_LENGTH: 32768`.
- **Misura:** da 4096 a 32768 token il modello passa da 8,4 a 8,6 GB.
- **Da capire nei test:** quanti estratti servono al RAG e quanto si allungano i tempi con
  contesti pieni.

### Ragionamento

- **Oggi:** `LOCAL_MODEL_THINK: "false"`.
- **Misura:** con la stessa domanda, 9 s da spento e 50 s da acceso.
- **Da capire nei test:** se con il contesto del RAG le risposte da spento sono affidabili. In una
  prova sul contratto sintetico erano corrette 1 su 3 da spento e 3 su 3 da acceso.

### Peso del modello

- **Oggi:** versione piena BF16, 8,6 GB in memoria a circa 6 token/s.
- **Alternativa misurata:** conversione di terzi a 4 bit, 3,0 GB a circa 16,6 token/s.
- **Da capire nei test:** se la velocità è accettabile e che qualità offre la versione a 4 bit
  con il RAG.

## Embedder

### Frequenza e costo del controllo

- **Oggi:** ogni 30 secondi rilegge tutti i file e ne calcola l'impronta (hash).
- **Da capire nei test:** se su un archivio grande e su una cartella di rete questo pesa troppo.
  In quel caso si possono confrontare prima data e dimensione del file, o allungare l'intervallo.

### Dimensione degli estratti

- **Oggi:** 1000 caratteri con 150 di sovrapposizione.
- **Da capire nei test:** se gli estratti tagliano articoli e clausole in modo da peggiorare le
  risposte del RAG.

## RAG

### Quanti estratti usare

- **Oggi:** i 5 più vicini, senza soglia minima di pertinenza.
- **Misura:** nelle prime ricerche, punteggi da 0,57 a 0,74 per gli estratti giusti, ma fino a 0,56
  per quelli sbagliati: una soglia va scelta con cautela.
- **Da capire nei test:** se tanti estratti non pertinenti peggiorano le risposte o i tempi.

## anonymizer

### Dimensione e memoria

- **Oggi:** immagine da 6,83 GB (l'autore ne dichiara 2,65), circa 770 MB di RAM a riposo dopo
  il caricamento del modello; 0,1 s per un testo di 240 caratteri.
- **Da capire nei test:** tempi e memoria su documenti lunghi; se valga la pena alleggerire
  l'immagine.

## Memoria di WSL

### Cache della macchina virtuale

- **Oggi:** nessuna impostazione. Con il modello caricato, la cache vale circa 6,8 GiB su circa
  15 GiB mostrati da Docker. È recuperabile, ma Windows la vede come occupata.
- **Leva:** recupero automatico della memoria in `.wslconfig` (`autoMemoryReclaim`, nome da
  verificare sulla versione installata).
- **Da capire nei test:** se Windows resta davvero a corto di memoria durante l'uso normale.

### Limite di RAM

- **Oggi:** `memory=22GB` in `.wslconfig`, impostato per il progetto `studio-ai`; Docker vede
  21,5 GiB.
- **Leva:** `memory` in `.wslconfig`. Una soglia troppo bassa può mandare in errore i servizi.
- **Da capire nei test:** quanta RAM usano tutti i servizi insieme. Il dato da guardare è `anon`
  in `/sys/fs/cgroup/memory.stat`, non `vmmemWSL`.

Entrambe le impostazioni valgono per tutto WSL sul PC, non solo per questo progetto.
