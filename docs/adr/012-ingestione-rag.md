# 012 — Ingestione dell'archivio: OCR, worker, stato e indice

Stato: Accettata (owner, 2026-12-05; D1-D21 come raccomandate)
Data: 2026-12-05

## Contesto

La fase 6 realizza l'ingestione del RAG decisa in ADR 006 (modulo del core, LanceDB embedded,
bge-m3 via Ollama). Il TRD §2.6 prevedeva OCRmyPDF + Tesseract per le scansioni: OCRmyPDF
richiede Ghostscript (AGPL-3.0), che finirebbe nell'immagine del core distribuita agli studi.
Restavano da decidere: come gira il worker dentro il container `core`, dove si tiene lo stato
dell'ingestione, se cifrare indice e stato, come citare i DOCX che non hanno pagine, come fissare
il modello di embedding (oggi `latest`, DEBT T-12) e come proteggere l'indice da un archivio
non montato.

## Decisione

1. Conversione con Docling (versione e modelli fissati, inclusi nell'immagine in build con
   SHA-256, modalità offline). OCR con il motore Tesseract CLI integrato in Docling, lingua `ita`,
   solo sulle pagine senza testo; nessun OCRmyPDF né Ghostscript (D1).
2. Worker in un sottoprocesso del core, avviato e sorvegliato dal `lifespan`, unico scrittore di
   indice e stato; una sua morte non cambia `/health` né `/ready` (D3, D19).
3. Stato dell'ingestione in `state.db` (SQLite) nel volume `rag-index`, insieme all'indice (D4).
   Indice e stato non sono cifrati a livello applicativo: stesso livello di protezione
   dell'archivio; non escono mai dalla macchina (NF-14) (D5).
4. Scansione periodica con dimensione e `mtime`, hash SHA-256 solo se cambiano, rinomine
   riconosciute dall'hash; nessuna cancellazione se l'archivio è assente, vuoto o se sparisce
   più della metà dei documenti in un giro (D10).
5. Brani dal chunker strutturale di Docling con il tokenizer di bge-m3; provenienza obbligatoria:
   pagine per i PDF, sezione e paragrafo per i DOCX (D7, D8).
6. `bge-m3` fissato per tag e digest del manifest; digest diverso → nessun embedding; cambio di
   modello o di chunker → reindicizzazione completa (D9).
7. La ricerca sull'indice richiede sempre un filtro di accesso, applicato nella query con
   pre-filtro; nell'MVP consente tutto (ADR 009, INV-8).
8. `/rag/status` e `/rag/reindex` solo admin (ADR 009); i percorsi dei file compaiono solo nella
   risposta admin, mai nei log (D6).

## Alternative considerate

- OCRmyPDF + Ghostscript: obblighi AGPL alla distribuzione e PDF intermedio inutile.
- RapidOCR (ONNX): niente pacchetti di sistema, qualità sull'italiano da dimostrare.
- Worker in un thread di uvicorn: contesa di GIL e memoria con l'API.
- Stato in `llw.db` con percorsi cifrati: decifratura a ogni confronto della scansione.
- Cifratura del testo nell'indice: impedisce l'indice full-text.
- DOCX convertiti in PDF con LibreOffice per avere pagine: dipendenza pesante.

## Conseguenze

- L'immagine del core cresce di alcuni GB (PyTorch CPU, Docling, modelli) e il core richiede più
  memoria (`mem_limit` 4g; budget del worker 4 GB, alzato dall'owner il 2026-12-05 dopo il picco misurato di 3,7 GiB).
- Il backup del volume `rag-index` contiene testo e percorsi in chiaro: va protetto come
  l'archivio.
- Le citazioni dei DOCX indicano sezione e paragrafo, non la pagina.
- Il TRD §2.6 cambia (OCR, worker, stato): questa ADR lo motiva.

## Invarianti/requisiti toccati

INV-2, INV-5, INV-6, INV-8, INV-10; F-40, F-41, F-42, F-44, F-50, F-51, NF-13, NF-14;
TRD §1.2, §2.1, §2.6, §5; ADR 003, 006, 009.
