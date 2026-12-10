# INV-2 (runtime): egress, isolation of the llm network, networks and published port.
# ASCII only (PowerShell 5.1). Needs the stack up (.\run.ps1 up). Run from any folder.
#
# Output cells: RAGGIUNTO (the probe succeeded), BLOCCATO (the probe ran and failed) or
# ERRORE (the probe could not run, or its working control failed: not a valid result).
# Exit code: 0 = conforming; 1 = at least one violation; 2 = at least one ERRORE or the
# external positive control (litellm) is not valid. An ERRORE never counts as a pass.
$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
. (Join-Path $Root 'scripts\secrets.ps1')

$Busybox = 'busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec'
$Project = 'llw'
$Services = @('core', 'anonymizer', 'ollama', 'litellm', 'webui')

$Bind = $env:BIND_ADDRESS
if (-not $Bind) {
    $envFile = Join-Path $Root '.env'
    if (Test-Path $envFile) {
        # Only the BIND_ADDRESS line is read.
        $Bind = Get-EnvValue -EnvFile $envFile -Name 'BIND_ADDRESS'
    }
}
if (-not $Bind) { $Bind = '127.0.0.1' }

$ExternalProbes = [ordered]@{
    tcp  = 'timeout 8 nc -w 5 1.1.1.1 80 </dev/null'
    dns  = 'timeout 10 nslookup example.com'
    http = 'timeout 10 wget -q -T 5 -O /dev/null http://example.com/'
}
# Working control per namespace: an internal probe that must succeed.
$Controls = @{
    core       = @('nc -w 3 anonymizer 8000 </dev/null', 'nc -w 3 litellm 4000 </dev/null')
    anonymizer = @('nc -w 3 core 8000 </dev/null')
    ollama     = @('nc -w 3 core 8000 </dev/null')
    webui      = @('nc -w 3 core 8000 </dev/null')
    litellm    = @('nc -w 3 core 8000 </dev/null')
}
$ExpectedNetworks = @{
    webui      = @('llw_edge', 'llw_internal')
    core       = @('llw_internal', 'llw_llm')
    anonymizer = @('llw_internal')
    ollama     = @('llw_internal')
    litellm    = @('llw_egress', 'llw_llm')
}

$script:Violations = New-Object System.Collections.ArrayList
$script:Errors = New-Object System.Collections.ArrayList
$script:ControlInvalid = $false

function Get-Id {
    param([string]$Service)
    # Only the containers of the stack (never one-off containers); several containers for one
    # service are an error, never a random pick (DEBT T-37). A stopped container is still found.
    $out = & docker ps -a -q --filter ("label=com.docker.compose.project={0}" -f $Project) --filter ("label=com.docker.compose.service={0}" -f $Service) --filter "label=com.docker.compose.oneoff=False" 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }
    $ids = @($out | Where-Object { $_ })
    if ($ids.Count -gt 1) {
        [void]$script:Errors.Add(("{0}: piu di un container per il servizio ({1})" -f $Service, $ids.Count))
        return $null
    }
    if ($ids.Count -eq 1) { return $ids[0] }
    return $null
}

function Test-Running {
    param([string]$Id)
    if (-not $Id) { return $false }
    $r = & docker inspect -f '{{.State.Running}}' $Id 2>$null
    return ($LASTEXITCODE -eq 0 -and (@($r) -join '') -eq 'true')
}

function Invoke-Probe {
    # Returns RAGGIUNTO, BLOCCATO or ERRORE. Runs the command in the network namespace of $Id.
    param([string]$Id, [string]$Command)
    $script = $Command + ' >/dev/null 2>&1; echo rc=$?'
    $out = & docker run --rm --network ("container:{0}" -f $Id) $Busybox sh -c $script 2>$null
    if ($LASTEXITCODE -ne 0) { return 'ERRORE' }
    $line = @($out) | Where-Object { $_ -match '^rc=\d+$' } | Select-Object -Last 1
    if (-not $line) { return 'ERRORE' }
    if ($line -eq 'rc=0') { return 'RAGGIUNTO' }
    return 'BLOCCATO'
}

$Ids = @{}
$Running = @{}
foreach ($svc in $Services) {
    $Ids[$svc] = Get-Id $svc
    $Running[$svc] = Test-Running $Ids[$svc]
    if (-not $Running[$svc]) {
        [void]$script:Errors.Add(("{0}: container non in esecuzione" -f $svc))
    }
}

# --- External probes, with a working control per namespace --------------------------------
$Results = @{}
$ControlState = @{}
foreach ($svc in $Services) {
    $Results[$svc] = @{}
    if (-not $Running[$svc]) {
        $ControlState[$svc] = 'ERRORE'
        foreach ($p in $ExternalProbes.Keys) { $Results[$svc][$p] = 'ERRORE' }
        continue
    }
    $ok = $true
    foreach ($c in $Controls[$svc]) {
        if ((Invoke-Probe $Ids[$svc] $c) -ne 'RAGGIUNTO') { $ok = $false }
    }
    $ControlState[$svc] = $(if ($ok) { 'OK' } else { 'ERRORE' })
    if (-not $ok) {
        [void]$script:Errors.Add(("{0}: controllo di funzionamento interno fallito" -f $svc))
    }
    foreach ($p in $ExternalProbes.Keys) {
        $r = Invoke-Probe $Ids[$svc] $ExternalProbes[$p]
        if ($r -eq 'BLOCCATO' -and -not $ok) { $r = 'ERRORE' }
        $Results[$svc][$p] = $r
        if ($r -eq 'ERRORE') {
            [void]$script:Errors.Add(("{0}: sonda {1} non valida" -f $svc, $p))
        }
    }
}

# --- Expectations on egress ----------------------------------------------------------------
foreach ($svc in @('core', 'anonymizer', 'ollama')) {
    foreach ($p in $ExternalProbes.Keys) {
        if ($Results[$svc][$p] -eq 'RAGGIUNTO') {
            [void]$script:Violations.Add(("{0}: {1} verso internet RAGGIUNTO (atteso BLOCCATO)" -f $svc, $p))
        }
    }
}
foreach ($p in @('tcp', 'http')) {
    $r = $Results['litellm'][$p]
    if ($r -ne 'RAGGIUNTO') {
        $script:ControlInvalid = $true
        Write-Host ("Controllo positivo esterno non valido: litellm {0} = {1}" -f $p, $r)
    }
}

# --- Isolation of the llm network ------------------------------------------------------------
$Isolation = @{}
$LlmIp = $null
if ($Ids['litellm']) {
    $netJson = (& docker inspect -f '{{json .NetworkSettings.Networks}}' $Ids['litellm'] 2>$null) -join ''
    if ($LASTEXITCODE -eq 0 -and $netJson) {
        $llm = ($netJson | ConvertFrom-Json).PSObject.Properties['llw_llm']
        if ($llm) { $LlmIp = $llm.Value.IPAddress }
    }
}
$IpControl = 'ERRORE'
if ($LlmIp -and $Running['core']) {
    # The IP is valid only if core (on llm) reaches litellm through it.
    $IpControl = Invoke-Probe $Ids['core'] ("nc -w 3 {0} 4000 </dev/null" -f $LlmIp)
}
if ($IpControl -ne 'RAGGIUNTO') {
    [void]$script:Errors.Add('IP di litellm su llw_llm non valido (controllo da core fallito)')
}
foreach ($svc in @('webui', 'anonymizer', 'ollama')) {
    if (-not $Running[$svc] -or $ControlState[$svc] -ne 'OK') {
        $Isolation[$svc] = @{ tcp = 'ERRORE'; dns = 'ERRORE'; ip = 'ERRORE' }
        [void]$script:Errors.Add(("{0}: isolamento da litellm non verificabile" -f $svc))
        continue
    }
    $t = Invoke-Probe $Ids[$svc] 'nc -w 3 litellm 4000 </dev/null'
    $d = Invoke-Probe $Ids[$svc] 'nslookup litellm'
    $i = 'ERRORE'
    if ($IpControl -eq 'RAGGIUNTO') { $i = Invoke-Probe $Ids[$svc] ("nc -w 3 {0} 4000 </dev/null" -f $LlmIp) }
    $Isolation[$svc] = @{ tcp = $t; dns = $d; ip = $i }
    foreach ($pair in @(@('tcp', $t), @('dns', $d), @('ip', $i))) {
        if ($pair[1] -eq 'RAGGIUNTO') {
            [void]$script:Violations.Add(("{0}: litellm raggiungibile via {1} (atteso BLOCCATO)" -f $svc, $pair[0]))
        }
        elseif ($pair[1] -eq 'ERRORE') {
            [void]$script:Errors.Add(("{0}: sonda di isolamento {1} non valida" -f $svc, $pair[0]))
        }
    }
}

# --- Networks of the containers -------------------------------------------------------------
foreach ($svc in $Services) {
    if (-not $Ids[$svc]) { continue }
    $json = (& docker inspect -f '{{json .NetworkSettings.Networks}}' $Ids[$svc] 2>$null) -join ''
    if ($LASTEXITCODE -ne 0 -or -not $json) {
        [void]$script:Errors.Add(("{0}: docker inspect delle reti non riuscito" -f $svc))
        continue
    }
    $actual = @(($json | ConvertFrom-Json).PSObject.Properties.Name | Sort-Object)
    $expected = @($ExpectedNetworks[$svc] | Sort-Object)
    if (($actual -join ',') -ne ($expected -join ',')) {
        [void]$script:Violations.Add(("{0}: reti {1} (attese {2})" -f $svc, ($actual -join '+'), ($expected -join '+')))
    }
}

# --- Published port -------------------------------------------------------------------------
$portState = 'ERRORE'
if ($Ids['webui']) {
    $lines = @(& docker port $Ids['webui'] 2>$null)
    if ($LASTEXITCODE -eq 0) {
        $bindings = @($lines | Where-Object { $_ } | ForEach-Object { ($_ -split '\s*->\s*')[1] } | Sort-Object -Unique)
        $wanted = ('{0}:3000' -f $Bind)
        if ($bindings.Count -eq 1 -and $bindings[0] -eq $wanted) { $portState = 'OK' }
        else {
            $portState = 'VIOLAZIONE'
            [void]$script:Violations.Add(("webui: porte pubblicate {0} (attesa solo {1})" -f ($bindings -join ' '), $wanted))
        }
    }
    else {
        [void]$script:Errors.Add('webui: docker port non riuscito')
    }
}
else {
    [void]$script:Errors.Add('webui: container assente, porta non verificabile')
}

# --- Report ---------------------------------------------------------------------------------
Write-Host ''
Write-Host ('{0,-11} {1,-10} {2,-10} {3,-10} {4,-10}' -f 'Servizio', 'Controllo', 'TCP', 'DNS', 'HTTP')
foreach ($svc in $Services) {
    $note = ''
    if ($svc -eq 'webui') { $note = '  (RAGGIUNTO = rischio accettato, ADR 004)' }
    Write-Host ('{0,-11} {1,-10} {2,-10} {3,-10} {4,-10}{5}' -f $svc, $ControlState[$svc], $Results[$svc]['tcp'], $Results[$svc]['dns'], $Results[$svc]['http'], $note)
}
Write-Host ''
Write-Host ('{0,-11} {1,-12} {2,-12} {3,-12}' -f 'Isolamento', 'TCP litellm', 'DNS litellm', 'IP su llm')
foreach ($svc in @('webui', 'anonymizer', 'ollama')) {
    if ($Isolation.ContainsKey($svc)) {
        Write-Host ('{0,-11} {1,-12} {2,-12} {3,-12}' -f $svc, $Isolation[$svc]['tcp'], $Isolation[$svc]['dns'], $Isolation[$svc]['ip'])
    }
}
Write-Host ''
Write-Host ('Porta webui (attesa solo {0}:3000): {1}' -f $Bind, $portState)

foreach ($e in $script:Errors) { Write-Host ("ERRORE: {0}" -f $e) }
foreach ($v in $script:Violations) { Write-Host ("VIOLAZIONE: {0}" -f $v) }

if ($script:Errors.Count -gt 0 -or $script:ControlInvalid) {
    Write-Host 'Esito: ERRORE (risultato non valido).'
    exit 2
}
if ($script:Violations.Count -gt 0) {
    Write-Host 'Esito: VIOLAZIONI.'
    exit 1
}
Write-Host 'Esito: conforme.'
exit 0
