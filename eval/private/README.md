# Misura su documenti reali (piano 010, passo 12)

Questa cartella contiene solo la documentazione e gli esempi **sintetici**. I dati reali stanno in
una cartella **fuori dal repository e fuori dall'archivio** (di default `%USERPROFILE%\llw-privato`):
nessun suo file deve mai entrare nel repository (INV-7). I comandi rifiutano una cartella dentro
il repository o dentro `ARCHIVE_PATH`.

## Struttura della cartella privata

```
llw-privato\
  domande.csv         domande e risposte attese (si compila con Excel)
  anon\
    valori.csv        file;valore;tipo
    estratto-1.txt    estratti di testo con valori noti
  risultati\          unica sottocartella scrivibile: dettaglio per domanda
```

## `domande.csv`

UTF-8 (con o senza BOM), separatore `;`, prima riga con queste colonne nell'ordine:

| Colonna | Contenuto |
|---|---|
| `id` | identificativo unico (non compare mai a video) |
| `parte` | `taratura` (per scegliere le soglie) oppure `verifica` (una sola esecuzione finale) |
| `domanda` | la domanda come la scriverebbe l'utente (anche con errori di battitura) |
| `pratica_attesa` | percorso relativo della pratica attesa, vuoto se nessuna, `ambigua` se deve chiedere quale |
| `documenti_attesi` | percorsi relativi dei documenti che rispondono, separati da `\|` |
| `ha_risposta` | `si` oppure `no` (domanda senza risposta nell'archivio) |

Almeno 30 domande: 20 `taratura` e 10 `verifica`; almeno il 30 % con pratica nominata, il 20 %
senza risposta, alcune con errori di battitura e alcune ambigue. Una riga non valida dà un errore
con il **numero di riga**, mai il contenuto.

## Comandi

```powershell
.\run.ps1 eval-private                 # entrambe le parti
$env:LLW_EVAL_PARTS='taratura'; .\run.ps1 eval-private
$env:LLW_EVAL_GENERATE='1'; $env:LLW_EVAL_PARTS='verifica'; .\run.ps1 eval-private
.\run.ps1 eval-private-anon
```

Opzione `-Path <cartella>` per un'altra cartella privata. Lo stack deve essere attivo.

A video compaiono **solo** conteggi e metriche per parte: `doc_recall_at_5`, `mrr`,
`practice_accuracy`, `practice_wrong_restriction`, `not_found_accuracy`, `false_not_found_rate`,
latenza p50/p95, distribuzione di `relevance_path` e, con `LLW_EVAL_GENERATE=1`,
`citation_validity`, `answer_has_citation`, `citation_accuracy`. Il dettaglio per domanda (con
l'`id`) va solo in `risultati\risultati-<data>.json`.

Le domande con esito "scelta della pratica" (ambiguita) non fanno ricerca: contano come mancate per
le metriche sui documenti, ma non come `false_not_found`.

## Griglia di taratura

Sulla sola parte `taratura`, variando `RELEVANCE_MIN_COVERAGE` e `RELEVANCE_THRESHOLD` (variabili
d'ambiente del comando, altrimenti i valori di `.env`):

| `RELEVANCE_MIN_COVERAGE` \ `RELEVANCE_THRESHOLD` | 0,50 | 0,54 | 0,60 |
|---|---|---|---|
| 0,5 | | | |
| 0,6 | | | |
| 0,7 | | | |

Si sceglie la combinazione con `false_not_found_rate` piu basso a parita di
`not_found_accuracy` >= 0,8; poi **una sola** esecuzione sulla parte `verifica`.

## `anon\valori.csv`

Separatore `;`, colonne `file;valore;tipo`: `file` e il nome di un `.txt` in `anon\` (senza
sottocartelle), `valore` il testo sensibile presente nell'estratto, `tipo` uno tra `CF`, `PIVA`,
`IBAN`, `RG`, `TARGA`, `TELEFONO`, `EMAIL`, `DATA_NASCITA`, `PERSONA`, `SOCIETA`, `INDIRIZZO`
(altri tipi sono contati come `ALTRO`). Il comando manda ogni estratto all'anonymizer e conta i
valori ancora presenti nel testo pseudonimizzato (confronto senza maiuscole e accenti, parole
intere). Stampa solo conteggi e recall per tipo.

## Regole

- Nel repository solo esempi sintetici (`examples/`); mai nomi, percorsi o testi reali.
- Copiare nel Log del piano **solo** le righe aggregate stampate.
