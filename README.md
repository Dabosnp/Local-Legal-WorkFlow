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
.\run.ps1 test
```

## Comandi di `run.ps1`

| Comando | Stato |
|---|---|
| `up`, `down`, `logs` | Implementati; richiedono `compose.yml`, non ancora presente |
| `test` | Implementato |
| `test-security` | Implementato |
| `eval-anon` | stub |
| `eval-rag` | stub |
| `reindex` | stub |
| `models-pull` | stub |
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
