# WORKFLOW — Come lavoriamo con Claude Code

> Il processo per portare una modifica da idea a merge usando tre agenti:
> **planner** (pianifica), **implementer** (scrive codice), **reviewer** (controlla).
> Riferimenti: [PRD](PRD.md) per il cosa, [TRD](TRD.md) per il come, [`CLAUDE.md`](../CLAUDE.md) per le regole fisse.

---

## 1. I ruoli

| Ruolo | Chi | Modello | Può scrivere codice? | Responsabilità |
|---|---|---|---|---|
| **Tu (owner)** | Persona | — | Sì | Decidi cosa fare, approvi il piano, fai il merge |
| **planner** | `.claude/agents/planner.md` | Opus | No (scrive solo il file del piano) | Trasforma una richiesta in un piano verificabile |
| **implementer** | `.claude/agents/implementer.md` | Sonnet | Sì | Esegue il piano, un passo alla volta, con test |
| **reviewer** | `.claude/agents/reviewer.md` | Sonnet (Opus per modifiche critiche) | No | Controlla il diff contro piano, invarianti e test |
| python-optimizer / docker-optimizer | agenti già presenti | inherit | Sì | Solo per lavori di prestazioni (vedi §6) |

I subagent non condividono la memoria della conversazione: **il passaggio di consegne avviene tramite file** in `docs/plans/`. È la ragione per cui ogni piano è un documento autosufficiente.

## 2. Il flusso

```mermaid
flowchart TD
  R[Richiesta / issue] --> P[1 · planner<br/>scrive docs/plans/NNN-titolo.md]
  P --> G1{2 · Tu approvi<br/>il piano?}
  G1 -- modifiche --> P
  G1 -- sì --> I[3 · implementer<br/>branch, passo per passo, test]
  I --> T{4 · Gate automatici<br/>test + sicurezza + eval}
  T -- falliscono --> I
  T -- passano --> V[5 · reviewer<br/>verdetto sul diff]
  V -- CHANGES REQUESTED --> I
  V -- APPROVED --> G2{6 · Tu fai il merge?}
  G2 -- sì --> M[Merge + aggiorna Stato in CLAUDE.md]
  V -- BLOCKED / 2° giro fallito --> E[Escalation a te]
```

### Passo 1 — Pianificazione (planner)

Prompt tipo in Claude Code:

```
Usa il planner per: <descrizione della richiesta, con riferimento ai requisiti PRD, es. F-12>
```

Il planner legge [`CLAUDE.md`](../CLAUDE.md), PRD, TRD e il codice interessato (solo lettura) e produce `docs/plans/NNN-titolo.md` con il formato del §4. Se la richiesta tocca un'invariante o richiede una decisione architetturale, il piano include una **bozza di ADR** e si ferma lì.

### Passo 2 — Approvazione del piano (tu)

Leggi il piano. Controlla soprattutto: perimetro, cosa è escluso, criteri di accettazione, rischi. Se va bene, cambia lo stato del piano in `APPROVATO`. **L'implementer non parte su piani non approvati.**

### Passo 3 — Implementazione (implementer)

```
Usa l'implementer sul piano docs/plans/NNN-titolo.md
```

- Lavora su un branch `feat/NNN-titolo` (o `fix/…`).
- Esegue i passi **nell'ordine del piano**, un commit per passo, con il test prima o insieme al codice.
- Dopo ogni passo esegue i test pertinenti.
- Se il piano si rivela sbagliato o incompleto, **si ferma e lo segnala**: non improvvisa fuori perimetro.
- A fine lavoro aggiorna la sezione "Log di implementazione" del piano.

### Passo 4 — Gate automatici

Devono passare tutti prima della review:

```powershell
.\run.ps1 test            # unit + integrazione
.\run.ps1 test-security   # invarianti INV-1..INV-11
.\run.ps1 eval-anon       # solo se toccato l'anonymizer: la recall non può scendere
.\run.ps1 eval-rag        # solo se toccato core/rag: recall@5 e citazioni valide non possono scendere
```

### Passo 5 — Review (reviewer)

```
Usa il reviewer sul branch feat/NNN-titolo rispetto a main, piano docs/plans/NNN-titolo.md
```

Il reviewer produce un verdetto con uno di tre esiti:

| Verdetto | Significato | Cosa succede |
|---|---|---|
| `APPROVED` | Nessun problema bloccante | Passo 6 |
| `CHANGES REQUESTED` | Problemi correggibili, elencati con file e riga | Torna all'implementer (max **2 giri**) |
| `BLOCKED` | Violazione di un'invariante o del perimetro | Escalation a te, sempre |

### Passo 6 — Merge (tu)

Fai il merge, chiedi a Claude Code di aggiornare la sezione **Stato** di [`CLAUDE.md`](../CLAUDE.md) e di spostare il piano in stato `CHIUSO`.

### Scorciatoia: un solo prompt

Per modifiche ordinarie puoi concatenare tutto, mantenendo il tuo controllo sul piano:

```
Usa il planner per <richiesta>. Mostrami il piano e aspetta la mia approvazione.
Dopo l'approvazione usa l'implementer, poi esegui i gate e infine il reviewer.
Se il reviewer chiede modifiche, fai al massimo due giri, poi fermati e riassumi.
```

## 3. Quando usare quale percorso

| Tipo di modifica | Percorso |
|---|---|
| Typo, testo UI, commento | Diretto, senza agenti; i gate restano obbligatori |
| Bug piccolo e localizzato | Plan mode di Claude Code (`Shift+Tab`) → implementazione → reviewer |
| Nuova funzionalità, refactoring | Flusso completo §2 |
| Tocca anonymizer, fail-closed, reti, segreti, registro, permessi del RAG | Flusso completo + **reviewer con Opus** + ADR se cambia un'invariante |
| Prestazioni | python-optimizer / docker-optimizer (§6) + reviewer |

## 4. Formato del piano (`docs/plans/NNN-titolo.md`)

```markdown
# NNN — Titolo

Stato: BOZZA | APPROVATO | IN CORSO | IN REVIEW | CHIUSO
Requisiti: F-xx, NF-xx (PRD) · Sezioni TRD: x.y
Criticità: normale | critica (tocca invarianti/anonymizer/rete/segreti)

## Obiettivo
Una o due frasi.

## Perimetro
- Incluso: …
- Escluso: …

## Contesto
File e componenti coinvolti, con percorsi.

## Passi
1. <azione> — file: … — test: …
2. …

## Criteri di accettazione
- [ ] verificabile con un comando o un test

## Rischi e invarianti toccate
…

## Domande aperte / ADR necessarie
…

## Log di implementazione
(compilato dall'implementer)

## Esito review
(compilato dal reviewer)
```

## 5. Definition of Done

Una modifica è finita quando:

- [ ] tutti i criteri di accettazione del piano sono spuntati;
- [ ] `.\run.ps1 test` e `.\run.ps1 test-security` passano;
- [ ] se toccato l'anonymizer, `eval-anon` mostra recall non inferiore alla baseline;
- [ ] se toccato `core/rag`, `eval-rag` non peggiora oltre la tolleranza dell'ADR 007;
- [ ] nessuna nuova dipendenza senza licenza verificata e versione fissata;
- [ ] nessun testo in chiaro nei log aggiunti;
- [ ] reviewer `APPROVED`;
- [ ] ADR scritta se è cambiata una decisione del TRD;
- [ ] Stato in [`CLAUDE.md`](../CLAUDE.md) aggiornato.

## 6. Agenti di ottimizzazione

`python-optimizer` e `docker-optimizer` restano attivi per lavori di prestazioni. Seguono lo stesso flusso, con due differenze: il piano deve contenere una **misura di partenza**, e il reviewer controlla la tabella prima/dopo oltre al diff. Non si usano per nuove funzionalità.

## 7. Regole di escalation

L'agente si ferma e chiede a te quando:

- una richiesta contraddice un'invariante di [`CLAUDE.md`](../CLAUDE.md) o del TRD §3.3;
- serve una nuova dipendenza con licenza diversa da Apache 2.0 / MIT / BSD;
- serve aprire una porta, aggiungere una rete con egress, gestire un segreto in modo nuovo;
- un test di sicurezza fallisce e non è chiaro perché;
- il reviewer ha dato `CHANGES REQUESTED` due volte sullo stesso piano.

**Mai** disattivare, saltare o indebolire un test per far passare i gate.
