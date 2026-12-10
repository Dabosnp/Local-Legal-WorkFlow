# Local-Legal-WorkFlow

Set di tool open source containerizzati da utilizzare in locale per avere un workflow collaborativo AI BASED per studi legali.

## Prerequisiti

- Windows 10/11
- Docker Desktop con WSL2
- PowerShell 5.1
- [uv](https://docs.astral.sh/uv/) e Python 3.12 (installato tramite uv)

## Avvio rapido

```powershell
cp .env.example .env     # poi compilare .env
.\run.ps1 up            # avvia i 5 servizi
.\run.ps1 models-pull   # scarica i modelli locali
```

Aprire `http://127.0.0.1:3000`, creare il primo account (admin) e scegliere il modello `studio-locale`. `archivio-locale` risponde dall'archivio indicizzato con citazioni verificate (file e pagina); `archivio-cloud-anonimizzato` fa lo stesso passando dalla bozza e dall'approvazione. `studio-cloud-anonimizzato` crea una bozza con anteprima e invia al cloud solo dopo l'approvazione esplicita (installare le due Action: vedi `docs/operations.md`, sezione Modalita cloud anonimizzata; `.\run.ps1 audit-export` esporta il registro degli invii). Per i test: `.\run.ps1 test`.

## Archivio e indicizzazione

`ARCHIVE_PATH` in `.env` indica la cartella dell'archivio (percorso Windows): viene montata in sola lettura nel servizio `core`, che la indicizza in background (PDF testuali, scansioni con OCR e DOCX). Lo stato si legge con `GET /rag/status` (solo admin Open WebUI); `.\run.ps1 reindex` accoda una reindicizzazione completa (stampa solo conteggi e stato) e `.\run.ps1 reindex -Path Cliente/Fascicolo` rifa una sottocartella. Le domande in `archivio-locale` usano questo indice (ricerca ibrida, filtri `[cliente=...] [fascicolo=...]`, "non trovato" sotto soglia, citazioni verificate). Dettagli in [docs/operations.md](docs/operations.md).

## Comandi di `run.ps1`

| Comando | Stato |
|---|---|
| `up`, `down`, `logs` | Implementati |
| `test` | Implementato |
| `test-security` | Implementato |
| `eval-anon` | Implementato |
| `eval-rag` | Implementato |
| `reindex` | Implementato |
| `audit-export` | Implementato |
| `models-pull` | Implementato |
| `backup` | stub |

## Documentazione

- [docs/PRD.md](docs/PRD.md): requisiti di prodotto
- [docs/TRD.md](docs/TRD.md): requisiti tecnici
- [docs/WORKFLOW.md](docs/WORKFLOW.md): come si lavora con Claude Code
- [CLAUDE.md](CLAUDE.md): regole fisse e invarianti
- [docs/adr/](docs/adr/): decisioni architetturali
- [docs/operations.md](docs/operations.md): guida operativa

## Attenzione

Non committare mai `.env`, `secrets/` o dati reali di clienti.
