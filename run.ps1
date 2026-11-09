# Punto di ingresso unico per i comandi del progetto (PowerShell 5.1).
param([Parameter(Position=0)][string]$Command)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot

function Show-Usage {
    Write-Host 'Uso: .\run.ps1 <comando>'
    Write-Host ''
    Write-Host 'Comandi:'
    Write-Host '  up | down | logs   Gestione dei servizi (docker compose)'
    Write-Host '  test               Lint, tipi e test dei servizi'
    Write-Host '  test-security      Test di sicurezza (tests/security)'
    Write-Host '  eval-anon          Valutazione anonymizer (non ancora implementato)'
    Write-Host '  eval-rag           Valutazione RAG (non ancora implementato)'
    Write-Host '  reindex            Reindicizzazione archivio (non ancora implementato)'
    Write-Host '  models-pull        Download dei modelli (non ancora implementato)'
    Write-Host '  backup             Backup (non ancora implementato)'
}

function Get-ComposeArgs {
    $composeFile = Join-Path $Root 'compose.yml'
    if (-not (Test-Path $composeFile)) {
        Write-Host 'File compose.yml non trovato: nessun servizio è ancora definito.'
        exit 1
    }
    $composeArgs = @('compose', '-f', $composeFile)
    $envFile = Join-Path $Root '.env'
    if (Test-Path $envFile) {
        # Si legge soltanto USE_GPU; il resto di .env non viene letto né stampato.
        $line = Select-String -Path $envFile -Pattern '^\s*USE_GPU\s*=\s*1\s*$' -Quiet
        if ($line) {
            $composeArgs += @('-f', (Join-Path $Root 'compose.gpu.yml'))
        }
    }
    return $composeArgs
}

function Invoke-ServiceChecks {
    foreach ($svc in @('core', 'anonymizer')) {
        Push-Location (Join-Path $Root "services\$svc")
        try {
            $steps = @(
                @('sync', '--locked'),
                @('run', 'ruff', 'check', '.'),
                @('run', 'ruff', 'format', '--check', '.'),
                @('run', 'mypy'),
                @('run', 'pytest')
            )
            foreach ($step in $steps) {
                Write-Host ("[{0}] uv {1}" -f $svc, ($step -join ' '))
                & uv @step
                if ($LASTEXITCODE -ne 0) {
                    Write-Host ("Controllo fallito in services/{0}." -f $svc)
                    exit $LASTEXITCODE
                }
            }
        }
        finally {
            Pop-Location
        }
    }
    exit 0
}

function Invoke-SecurityTests {
    $secDir = Join-Path $Root 'tests\security'
    $tests = @()
    if (Test-Path $secDir) {
        $tests = @(Get-ChildItem -Path $secDir -Filter 'test_*.py' -File)
    }
    if ($tests.Count -eq 0) {
        Write-Host 'Nessun test di sicurezza presente in tests/security.'
        exit 0
    }
    Push-Location $Root
    try {
        & uv run --project services/core pytest tests/security
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}

switch ($Command) {
    'up' {
        $a = Get-ComposeArgs
        & docker @a up -d
        exit $LASTEXITCODE
    }
    'down' {
        $a = Get-ComposeArgs
        & docker @a down
        exit $LASTEXITCODE
    }
    'logs' {
        $a = Get-ComposeArgs
        & docker @a logs -f
        exit $LASTEXITCODE
    }
    'test' { Invoke-ServiceChecks }
    'test-security' { Invoke-SecurityTests }
    { $_ -in @('eval-anon', 'eval-rag', 'reindex', 'models-pull', 'backup') } {
        Write-Host ("Comando '{0}' non ancora implementato (vedi docs/plans)." -f $Command)
        exit 1
    }
    default {
        Show-Usage
        exit 1
    }
}
