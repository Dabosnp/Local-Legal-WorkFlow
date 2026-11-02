# ollama — Funzionalità da aggiungere

## Modello attivo

Il nome del modello sta in un solo punto: la variabile `LOCAL_MODEL` in `compose.yml`.

| Modello | ID Ollama | Parametri | Quantizzazione | Download | Ragionamento | Data |
|---|---|---|---|---|---|---|
| `SparkLLM/Spark-X2.5-4B:latest` | `2d6194f978ca` | 4,1B | BF16 | 8,2 GB | Spento | 2026-11-02 |

- Immagine: `ollama/ollama:0.40.13`.
- Licenza: Apache 2.0 secondo fonti secondarie, da confermare sulla scheda ufficiale.

## Ragionamento

`LOCAL_MODEL_THINK` in `compose.yml` vale `"true"` (acceso) o `"false"` (spento). Dopo una
modifica: `docker compose up -d`.

Ollama non legge questa variabile da solo: va passata a ogni richiesta. Oggi la usa il comando di
prova; `core` dovrà leggerla e inviarla a Ollama.

```
docker compose exec ollama sh -c 'ollama run --think=$LOCAL_MODEL_THINK $LOCAL_MODEL "Perché il cielo è azzurro?"'
```

## Contesto

`OLLAMA_CONTEXT_LENGTH` in `compose.yml` imposta il contesto: ora 32768 token (il modello ne
supporta fino a 1.048.576). Più contesto richiede più memoria e documenti più lunghi richiedono
più tempo. Dopo una modifica, `ollama ps` mostra il valore applicato nella colonna `CONTEXT`.

## Gestione dei modelli

- Un cambio di modello è una riga in `compose.yml`, seguita da:
  `docker compose up -d --wait`, poi
  `docker compose exec ollama sh -c 'ollama pull $LOCAL_MODEL'`.
- Nessun aggiornamento automatico.
- Un nuovo modello deve superare lo stesso test del modello attivo, che resta installato finché
  l'utente non conferma il cambio.
- Immagine e modello non si aggiornano mai insieme.

## Misure del 2026-11-02 (PC di sviluppo, solo CPU, 8 core)

Domanda generica in italiano, contesto 32768, modello già caricato:

| Ragionamento | Token generati | Generazione |
|---|---|---|
| Spento | 60 | 9 s |
| Acceso | 315 | 50 s |

- Velocità: circa 6,4 token/s.
- Primo caricamento del modello in memoria: circa 42 s.
- Memoria del modello secondo `ollama ps`: 8,6 GB.

La qualità con il contesto verrà valutata insieme al RAG.

## Da gestire quando si costruisce `core`

- Leggere `LOCAL_MODEL_THINK` e inviarla a Ollama a ogni richiesta.
- Con il ragionamento acceso, il testo arriva nella risposta chiuso da `</think>`: va tolto prima
  di mostrarla all'utente.
