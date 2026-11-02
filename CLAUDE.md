# CLAUDE.md — Local Legal WorkFlow

## Il prodotto

Set di tool open source containerizzati, usati in locale, per un workflow collaborativo
basato su AI per studi legali. L'utente lavora in chat su Open WebUI; il servizio `core`
cerca nell'archivio dello studio, interroga il modello locale e, quando serve, anonimizza
il testo e lo invia al cloud.

## Architettura

| Pezzo | Ruolo |
|---|---|
| `open-webui` | Interfaccia, raggiungibile su `http://localhost:3000`. Riceverà funzionalità aggiuntive. |
| `core` | Servizio nostro. Riceve le richieste da Open WebUI e gestisce il flusso: recupero RAG, chiamata al modello locale, eventuale anonimizzazione e invio al cloud. |
| RAG | Ricerca locale nell'archivio, una cartella locale e condivisa in rete locale. |
| `embedder` | Avvia l'embedding dei nuovi documenti dell'archivio. |
| `anonymizer` | Gestisce l'anonimizzazione dei PII con il modello Rizzo PII. |
| `litellm` | Invia i dati ai provider cloud. |
| `ollama` | Ospita i modelli locali. |

```
Open WebUI -> core -> RAG (archivio) <- embedder
                   -> ollama
                   -> anonymizer -> litellm -> provider cloud
```

Le funzionalità da aggiungere a ogni servizio sono in `funzionalita/`, un file per servizio.
Leggi il file del servizio prima di lavorarci.

## Come lavoriamo: un pezzo alla volta

L'architettura è questa. Il progetto precedente si è complicato per il modo in cui è stato
sviluppato, non per i suoi componenti. Si costruisce quindi in modo lineare, a microservizi:

1. **Un solo pezzo alla volta.** Introduci un servizio, o una sua singola funzione, per volta.
2. **Ogni pezzo funziona da solo.** Si avvia e si prova da solo, con un test semplice che
   l'utente può ripetere.
3. **Il pezzo successivo aspetta.** Si passa avanti solo quando il pezzo corrente funziona e
   l'utente ha dato conferma.
4. **Niente anticipazioni.** Nel repository entra solo ciò che serve al pezzo corrente: niente
   servizi vuoti, configurazioni o astrazioni per i pezzi futuri.
5. **La versione più semplice che funziona.** Sicurezza e robustezza si aggiungono quando
   servono, come passi distinti. Se un passo si allarga, fermati e proponi di dividerlo.

## Dove si tiene traccia

- `TASKS.md`: ordine di costruzione e stato dei task. Aggiornalo a ogni passo.
- `funzionalita/<servizio>.md`: cosa vogliamo dal servizio. Le funzionalità elencate qui
  diventano task in `TASKS.md` quando si arriva a quel servizio.
- `TUNING.md`: considerazioni su prestazioni e memoria da valutare durante i test veri. Non
  applicarle senza conferma.

## Regole fisse

- Nessun testo verso il cloud senza anonimizzazione: se l'anonimizzazione fallisce, non si invia.
- Le chiamate ai provider cloud passano solo da `litellm`.
- Nessun dato reale di clienti e nessun segreto nel repository.

## Convenzioni

- Documentazione e testi per l'utente in italiano; codice e commit in inglese.
- Un argomento per commit, su un branch; niente push diretti su `main`.
