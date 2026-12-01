# Guida di etichettatura del corpus di valutazione dell'anonymizer

Questa guida vale per il set dev (`gold_entities.json`) e per il set tenuto da parte
(`holdout_entities.json`, piano 006, passo 2). Applica le decisioni D1–D5 del piano 005 e D7 del
piano 006. Tutti i testi sono **inventati** (INV-7): nessun dato reale di clienti.

## Regole generali

- Un'**entita** e' una sequenza che deve essere mascherata; un **decoy** e' una sequenza che deve
  restare in chiaro ma che un sistema potrebbe scambiare per un'entita.
- Gli offset sono in code point (indici di stringa Python) sul testo UTF-8 con fine riga LF.
  `start` e' incluso, `end` escluso; `value` coincide con `testo[start:end]`.
- Gli offset si calcolano con uno script (marcatori nel testo sorgente), **mai a mano**.
- Le entita non si sovrappongono. Un decoy non contiene entita e non sta dentro un'entita.
- Lo span non comprende spazi, punteggiatura finale (punto, virgola, due punti, parentesi di
  chiusura) ne' virgolette esterne. Comprende la punteggiatura interna ("S.r.l.", "D'Angelo",
  "V.le").
- Ogni occorrenza si etichetta, anche se la stessa persona o societa' ricorre nel documento.
- Una sequenza spezzata da un a capo (OCR, colonne) e' **una sola** entita: lo span comprende
  l'a capo e l'eventuale trattino di sillabazione.

## PERSONA

Ogni persona fisica nominata: parti, avvocati, giudici, cancellieri, notai, testimoni, consulenti,
agenti, dipendenti, eredi, anche se il ruolo e' pubblico (D7).

- Comprende: nome e cognome, solo cognome ("il Brambati", "Brambati ha detto"), solo nome di
  battesimo quando designa una persona del caso ("Ilde, ci sei?"), nome puntato ("G. Tarantola"),
  cognome e iniziale ("Tarantola G."), cognomi doppi e con particella ("De Bortoli", "Lo Giudice",
  "Van der Berghe", "Dell'Orto", "Scquizzato Morandin"), nomi stranieri, secondi nomi.
- Titoli e qualifiche **fuori** dallo span: Avv., Dott., Dott.ssa, Sig., Sig.ra, Prof., Ing., Geom.,
  Rag., Arch., Notaio, Giudice, Cons., Isp., Ass. Capo, Brig., Mar., Don.
- Varianti (la prima che si applica, in quest'ordine):
  - `uppercase`: il valore e' tutto in maiuscolo ("OTTAVIO BRAMBATI", "BRAMBATI OTTAVIO");
  - `initials`: solo iniziali ("O.B.", "O. B.");
  - `inverted`: cognome prima del nome ("Brambati Ottavio", "BRAMBATI Ottavio", "Tarantola G.");
  - `title`: preceduta da un titolo o da una qualifica ("Avv. Ilde Scquizzato");
  - `plain`: tutti gli altri casi, compresi solo cognome, "G. Tarantola" e i nomi scritti in
    minuscolo nelle email informali.
- Nomi di persona dentro la denominazione di una societa' ("Brambati Ottavio & C. S.n.c.") fanno
  parte dello span SOCIETA, non sono PERSONA separate.
- Nomi di vie, piazze, santi, enti intitolati a persone ("Via Garibaldi", "Ospedale San Raffaele",
  "Liceo Galilei") non sono PERSONA.

## SOCIETA

Ogni ente privato (D7): societa' di capitali e di persone, S.r.l.s., cooperative, consorzi, ditte
individuali, studi professionali e associati, banche, assicurazioni, fondazioni e associazioni
private, condomini con denominazione.

- La forma giuridica sta nello span ("Ortofrutta Valdera S.r.l.", "Studio Associato Pezzali
  Cerutti", "Consorzio Irriguo Basso Lodigiano soc. coop.").
- Articolo e parole di raccordo fuori dallo span ("la ", "della ", "presso la ").
- Forme brevi, sigle e marchi usati per designare la societa' dopo la prima menzione ("la RCU",
  "la Zefiro", "Hofmeister") sono SOCIETA, come le societa' estere (GmbH, Ltd, SAS, B.V., AG, Inc.).
- Varianti: `uppercase` se tutto in maiuscolo; altrimenti `plain`.
- Enti pubblici, uffici giudiziari, ordini professionali e autorita' sono decoy `institution`
  (vedi sotto). Un marchio citato come prodotto ("una lavatrice") non e' una societa'.

## INDIRIZZO

Toponimo con civico (o "snc", "s.n.", "km"), piu' CAP, citta' e provincia se contigui.

- Comprende: "Via ...", "V.le", "P.zza", "C.so", "Loc.", "Fraz.", "Contrada", "Strada Statale n. 16
  km 412,300", scala/interno/piano se contigui ("Via Arsenale 3, scala B, int. 7"), "c/o" escluso
  (il destinatario dopo "c/o" si etichetta a parte, se persona o societa').
- Indirizzi esteri con lo stesso criterio.
- Varianti: `uppercase` (tutto maiuscolo), `abbreviated` (toponimo abbreviato: V.le, P.zza, C.so,
  P.le, Str.), `rural` (frazione, localita', contrada, strada statale o provinciale con km, podere,
  cascina), `foreign` (indirizzo fuori dall'Italia), altrimenti `plain`. Si applica la prima in
  quest'ordine. Sono `rural` anche zona industriale/artigianale/produttiva con lotto, masseria,
  baglio, maso, borgo e "Regione ..." ligure; sono `abbreviated` anche L.go e Vic.
- Un toponimo senza civico usato come riferimento ("all'altezza di via Emilia Ovest") non e'
  INDIRIZZO; si etichetta come decoy `place` quando e' plausibile che venga mascherato.
- Una citta' da sola ("nato a Cremona", "residente in Pavia", "Tribunale di Lecco") e' decoy
  `place`, non INDIRIZZO (limite noto: quasi-identificatore coperto solo dall'anteprima, D7).

## Tipi delle regole (piano 005)

- `CF`: codice fiscale di persona; varianti `plain`, `lowercase`, `omocodia`, `checksum_invalid`
  (struttura valida, carattere di controllo errato: si maschera, D1 = A). Il codice fiscale
  numerico di una societa' e' `PIVA` (D5).
- `PIVA`: 11 cifre; `plain` (checksum valido) o `checksum_invalid` (solo con parola chiave vicina,
  D1). Prefisso "IT" fuori dallo span.
  - `spaced`: cifre divise da spazi in gruppi ("012 3456 7897"); `split_line`: spezzata da un a
    capo, con l'eventuale trattino. Ordine: `checksum_invalid`, `split_line`, `spaced`, `plain`.
- `IBAN`: `plain`, `spaced`, `lowercase`, `foreign`, `split_line`, `checksum_invalid` (D1).
  ABI fittizi 99001–99005. Ordine: `checksum_invalid`, `foreign`, `split_line`, `lowercase`,
  `spaced`, `plain`. Il BIC/SWIFT e i codici ABI e CAB da soli sono decoy `bank_code`.
- `EMAIL`: `plain` o `pec`; solo domini riservati (example.com/.net/.org, .example, .test,
  .invalid). Il prefisso "mailto:" e il punto finale fuori dallo span.
- `TELEFONO`: `plain`, `intl_prefix` (prefisso +39/0039 nello span), `foreign` (altro prefisso
  internazionale, con parola chiave).
  - `split_line`: numero spezzato da un a capo. Ordine: `split_line`, `foreign`, `intl_prefix`,
    `plain`. "(+39)" tra parentesi sta nello span.
- `RG`: solo numero e anno, la sigla resta fuori (D3). `dotted` ("R.G. n. 1234/2025",
  "R.G.N.R."), `undotted` ("RG 1234/2025", "NRG"), `trailing` (sigla dopo il numero). Numeri di
  sentenza, cronologico e repertorio sono decoy `sentence_number` (D3).
- `TARGA`: `plain`, `spaced`, `lowercase`, `keyword_other_format` (moto/ciclomotore con
  "targa"/"targato", D4).
- `DATA_NASCITA`: solo date di nascita (D2 = A); `numeric`, `textual`, `ordinal` ("1° marzo").
  Le altre date sono decoy `date_non_birth`.

## Decoy

| kind | Esempi |
|---|---|
| `amount` | "€ 12.480,00", "euro 3.200" |
| `case_law` | "Cass. civ., sez. III, n. 14522/2019" |
| `date_non_birth` | date di udienza, stipula, scadenza, sinistro |
| `invoice_number` | "fattura n. 2024/0187" |
| `norm` | "art. 2043 c.c.", "D.Lgs. 81/2008" |
| `product_code` | codici articolo, matricole, codici simili a targhe |
| `prose` | parole comuni uguali a cognomi ("cancello in ferro", "vino bianco") |
| `protocol_number` | numeri di protocollo e di pratica |
| `sentence_number` | numeri di sentenza, cronologico, repertorio, raccolta |
| `institution` | enti pubblici, uffici giudiziari, ordini, autorita' (D7) |
| `place` | citta', comuni, province e stati da soli (D7) |
| `bank_code` | BIC/SWIFT, codici ABI e CAB da soli |

Un decoy si etichetta quando e' plausibile che un sistema lo mascheri; non serve etichettare ogni
parola comune.
