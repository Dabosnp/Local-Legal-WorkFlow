# Materialization of the secret files (ADR 002 variant A, ADR 003, ADR 009).
# Dot-sourced by run.ps1. ASCII only: PowerShell 5.1 reads BOM-less files as ANSI.
# Compatible with Windows PowerShell 5.1 and pwsh. Secret values are never printed.

function Get-EnvValue {
    # Reads ONLY the line "<Name>=..." from the env file; returns $null if absent.
    param([string]$EnvFile, [string]$Name)
    $hits = @(Select-String -Path $EnvFile -Pattern ('^\s*' + $Name + '\s*=') -ErrorAction SilentlyContinue)
    if ($hits.Count -eq 0) { return $null }
    $line = $hits[$hits.Count - 1].Line
    $value = $line.Substring($line.IndexOf('=') + 1).Trim()
    # Like compose: a quoted value ends at the closing quote; an unquoted value ends at " #".
    if ($value.Length -ge 2 -and ($value[0] -eq '"' -or $value[0] -eq "'")) {
        $close = $value.IndexOf($value[0], 1)
        if ($close -gt 0) { $value = $value.Substring(1, $close - 1) }
    }
    elseif ($value.Length -gt 0) {
        $hash = $value.IndexOf(' #')
        if ($hash -ge 0) { $value = $value.Substring(0, $hash).TrimEnd() }
    }
    return $value
}

function Write-SecretFile {
    # UTF-8 without BOM, no trailing newline.
    param([string]$Path, [string]$Value)
    [IO.File]::WriteAllText($Path, $Value, (New-Object Text.UTF8Encoding($false)))
}

function Sync-Secrets {
    param(
        [Parameter(Mandatory = $true)][string]$EnvFile,
        [Parameter(Mandatory = $true)][string]$SecretsDir
    )
    if (-not (Test-Path -LiteralPath $EnvFile)) {
        Write-Host 'File .env non trovato: copiare .env.example in .env e compilarlo.'
        exit 1
    }
    if (-not (Test-Path -LiteralPath $SecretsDir)) {
        New-Item -ItemType Directory -Path $SecretsDir | Out-Null
    }
    $placeholders = @('replace-me', 'sk-change-me')
    $fromEnv = @(
        @{ Var = 'ANTHROPIC_API_KEY'; File = 'anthropic_api_key'; Prefix = ''; MinLen = 1 },
        @{ Var = 'LITELLM_MASTER_KEY'; File = 'litellm_master_key'; Prefix = 'sk-'; MinLen = 32 }
    )
    foreach ($s in $fromEnv) {
        $v = Get-EnvValue -EnvFile $EnvFile -Name $s.Var
        if ([string]::IsNullOrEmpty($v)) {
            Write-Host ("Variabile {0} mancante o vuota in .env" -f $s.Var)
            exit 1
        }
        if ($placeholders -contains $v) {
            Write-Host ("Variabile {0} contiene ancora il segnaposto: impostare un valore reale in .env" -f $s.Var)
            exit 1
        }
        if ($s.Prefix -ne '' -and -not $v.StartsWith($s.Prefix)) {
            Write-Host ("Variabile {0} deve iniziare con '{1}'" -f $s.Var, $s.Prefix)
            exit 1
        }
        if ($v.Length -lt $s.MinLen -and $s.MinLen -gt 1) {
            Write-Host ("Variabile {0} troppo corta: servono almeno {1} caratteri" -f $s.Var, $s.MinLen)
            exit 1
        }
        Write-SecretFile -Path (Join-Path $SecretsDir $s.File) -Value $v
        $v = $null
        Write-Host ("segreto {0}: scritto" -f $s.File)
    }
    # Generated only if absent. audit_db_key must NEVER be regenerated: the encrypted DB
    # would become unreadable (ADR 003).
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $internal = Join-Path $SecretsDir 'core_internal_key'
        if (Test-Path -LiteralPath $internal) {
            Write-Host 'segreto core_internal_key: esistente'
        }
        else {
            $b = New-Object byte[] 32
            $rng.GetBytes($b)
            Write-SecretFile -Path $internal -Value (($b | ForEach-Object { $_.ToString('x2') }) -join '')
            Write-Host 'segreto core_internal_key: scritto'
        }
        $audit = Join-Path $SecretsDir 'audit_db_key'
        if (Test-Path -LiteralPath $audit) {
            Write-Host 'segreto audit_db_key: esistente'
        }
        else {
            $b = New-Object byte[] 32
            $rng.GetBytes($b)
            Write-SecretFile -Path $audit -Value ([Convert]::ToBase64String($b))
            Write-Host 'segreto audit_db_key: scritto'
        }
    }
    finally {
        $rng.Dispose()
    }
}
