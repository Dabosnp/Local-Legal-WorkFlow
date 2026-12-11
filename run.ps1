# Punto di ingresso unico per i comandi del progetto (PowerShell 5.1).
# File ASCII puro: PowerShell 5.1 legge come ANSI i file senza BOM.
param([Parameter(Position=0)][string]$Command, [string]$Path)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\secrets.ps1')

# Busybox (strumento di test e di inizializzazione dei volumi, mai incluso nelle immagini).
$Busybox = 'busybox:1.37@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec'
$Project = 'llw'

function Show-Usage {
    Write-Host 'Uso: .\run.ps1 <comando>'
    Write-Host ''
    Write-Host 'Comandi:'
    Write-Host '  up | down | logs   Gestione dei servizi (docker compose)'
    Write-Host '  test               Lint, tipi e test dei servizi'
    Write-Host '  test-security      Test di sicurezza (statici sempre, runtime se lo stack e attivo)'
    Write-Host '  models-pull        Scarica i modelli (LOCAL_MODEL, EMBED_MODEL) in Ollama'
    Write-Host '  eval-anon          Valutazione anonymizer: precision e recall sul gold set sintetico'
    Write-Host '  audit-export       Esporta il registro degli invii cloud in exports/registro-<data>.csv'
    Write-Host '  eval-rag           Valutazione RAG (corpus sintetico, test, misura)'
    Write-Host '  eval-private       Misura su documenti reali (cartella privata fuori dal repository; -Path)'
    Write-Host '  eval-private-anon  Recall dell''anonymizer su estratti reali (cartella privata; -Path)'
    Write-Host '  reindex            Reindicizza l''archivio (opzionale: -Path Cliente/Fascicolo)'
    Write-Host '  confirm-deletions  Conferma le cancellazioni sospese dalla guardia (si digita il numero)'
    Write-Host '  backup             Backup (non ancora implementato)'
}

function Get-ComposeArgs {
    $composeFile = Join-Path $Root 'compose.yml'
    if (-not (Test-Path $composeFile)) {
        Write-Host 'File compose.yml non trovato.'
        exit 1
    }
    # Output is piped to Out-Host, so stdout is not a console: the TTY progress UI fails on
    # Windows with "failed to get console: The handle is invalid". Force plain progress.
    $composeArgs = @('compose', '--progress', 'plain', '-f', $composeFile)
    $envFile = Join-Path $Root '.env'
    if (Test-Path $envFile) {
        # Si legge soltanto USE_GPU; il resto di .env non viene letto ne stampato.
        $line = Select-String -Path $envFile -Pattern '^\s*USE_GPU\s*=\s*1\s*$' -Quiet
        if ($line) {
            $composeArgs += @('-f', (Join-Path $Root 'compose.gpu.yml'))
        }
    }
    return $composeArgs
}

function Invoke-Docker {
    # Esegue docker senza che lo stderr nativo diventi un errore terminante (PowerShell 5.1).
    param([string[]]$DockerArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker @DockerArgs | Out-Host
        return $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
}

function Get-DockerOutput {
    # Come Invoke-Docker, ma restituisce lo stdout (righe) e scarta lo stderr.
    param([string[]]$DockerArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & docker @DockerArgs 2>$null
        if ($LASTEXITCODE -ne 0) { return @() }
        return @($out)
    }
    finally {
        $ErrorActionPreference = $prev
    }
}

function Initialize-Volumes {
    # I volumi named nascono root: i servizi girano come uid 10001 e devono poterli scrivere.
    # Idempotente. Evita un servizio di init, che sarebbe un sesto servizio.
    foreach ($vol in @('webui-data', 'ollama-models')) {
        $rc = Invoke-Docker @('run', '--rm', '--network', 'none', '-v', ("{0}_{1}:/v" -f $Project, $vol), $Busybox, 'chown', '-R', '-h', '10001:10001', '/v')
        if ($rc -ne 0) {
            Write-Host ("Inizializzazione del volume {0} non riuscita." -f $vol)
            exit 1
        }
    }
}

function Disconnect-OllamaEgress {
    # Residuo di un models-pull interrotto: ollama non deve restare sulla rete egress.
    $a = Get-ComposeArgs
    $id = (Get-DockerOutput ($a + @('ps', '-aq', 'ollama')) | Select-Object -First 1)
    if (-not $id) { return }
    $nets = (Get-DockerOutput @('inspect', '-f', '{{json .NetworkSettings.Networks}}', $id)) -join ''
    if ($nets -match ('"{0}_egress"' -f $Project)) {
        Write-Host 'ollama risulta collegato a egress (models-pull interrotto): lo scollego.'
        $rc = Invoke-Docker @('network', 'disconnect', ('{0}_egress' -f $Project), $id)
        if ($rc -ne 0) {
            Write-Host 'Scollegamento di ollama da egress non riuscito.'
            exit 1
        }
    }
}

function Invoke-Up {
    $a = Get-ComposeArgs
    Sync-Secrets -EnvFile (Join-Path $Root '.env') -SecretsDir (Join-Path $Root 'secrets')
    $rc = Invoke-Docker ($a + @('build'))
    if ($rc -ne 0) { exit $rc }
    $rc = Invoke-Docker ($a + @('up', '--no-start'))
    if ($rc -ne 0) { exit $rc }
    Initialize-Volumes
    Disconnect-OllamaEgress
    $rc = Invoke-Docker ($a + @('up', '-d', '--wait', '--wait-timeout', '180'))
    exit $rc
}

function Invoke-ModelsPull {
    $a = Get-ComposeArgs
    $envFile = Join-Path $Root '.env'
    $local = 'qwen3:1.7b'
    # Embedding model: tag and digest are fixed in config/ollama/models.lock.json (INV-6, ADR 012).
    $lockFile = Join-Path $Root 'config\ollama\models.lock.json'
    $embed = (Select-String -Path $lockFile -Pattern '^\s*"([a-z0-9._/-]+:[A-Za-z0-9._-]+)": \{' | Select-Object -First 1).Matches[0].Groups[1].Value
    $expectedDigest = (Select-String -Path $lockFile -Pattern '^\s*"digest": "(sha256:[0-9a-f]{64})"' | Select-Object -First 1).Matches[0].Groups[1].Value
    if (Test-Path $envFile) {
        # Si leggono soltanto le righe LOCAL_MODEL ed EMBED_MODEL.
        $v = Get-EnvValue -EnvFile $envFile -Name 'LOCAL_MODEL'
        if ($v) { $local = $v }
        $v = Get-EnvValue -EnvFile $envFile -Name 'EMBED_MODEL'
        if ($v -and $v -ne $embed) {
            Write-Host ("EMBED_MODEL in .env non coincide con il modello fissato ({0}): si usa quello fissato." -f $embed)
        }
    }
    $id = (Get-DockerOutput ($a + @('ps', '-q', 'ollama')) | Select-Object -First 1)
    if (-not $id) {
        Write-Host 'Avviare prima lo stack con .\run.ps1 up'
        exit 1
    }
    $egress = '{0}_egress' -f $Project
    $failed = $false
    $rc = Invoke-Docker @('network', 'connect', $egress, $id)
    if ($rc -ne 0) {
        Write-Host 'Collegamento di ollama alla rete egress non riuscito.'
        exit 1
    }
    try {
        foreach ($model in @($local, $embed)) {
            Write-Host ("Download del modello {0}" -f $model)
            $rc = Invoke-Docker ($a + @('exec', '-T', 'ollama', 'ollama', 'pull', $model))
            if ($rc -ne 0) {
                Write-Host ("Download del modello {0} non riuscito." -f $model)
                $failed = $true
                break
            }
        }
    }
    finally {
        Invoke-Docker @('network', 'disconnect', $egress, $id) | Out-Null
    }
    $nets = (Get-DockerOutput @('inspect', '-f', '{{json .NetworkSettings.Networks}}', $id)) -join ''
    if ($nets -match ('"{0}"' -f $egress)) {
        Write-Host 'ERRORE: ollama risulta ancora collegato a egress.'
        exit 1
    }
    if ($failed) { exit 1 }
    # The pulled embedding model must be the locked one (tag and manifest digest, /api/tags).
    $webui = (Get-DockerOutput ($a + @('ps', '-q', 'webui')) | Select-Object -First 1)
    $py = @'
import json, sys, urllib.request
d = json.load(urllib.request.urlopen("http://ollama:11434/api/tags", timeout=20))
for m in d["models"]:
    if m["name"] == sys.argv[1]:
        print(m["digest"])
'@
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $digest = ($py | & docker exec -i $webui python - $embed 2>$null | Select-Object -First 1)
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $want = $expectedDigest -replace '^sha256:', ''
    if (-not $webui -or ([string]$digest).Trim() -ne $want) {
        Write-Host ("Modello {0}: esito verifica digest negativo." -f $embed)
        Write-Host 'Il modello scaricato non corrisponde alla versione fissata'
        exit 1
    }
    Write-Host ("Modello {0}: digest verificato." -f $embed)
    Write-Host 'Modelli scaricati; ollama non e collegato a egress.'
    exit 0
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

function Test-StackRunning {
    # 5 container running per il progetto llw; gestisce Docker non avviato senza eccezioni.
    try {
        $ids = Get-DockerOutput @('ps', '--filter', ('label=com.docker.compose.project={0}' -f $Project), '--filter', 'status=running', '-q')
        return (@($ids | Where-Object { $_ }).Count -eq 5)
    }
    catch {
        return $false
    }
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
        $final = 0
        # Mai -l ne --showlocals: stamperebbero i valori delle variabili locali.
        & uv run --project services/core pytest tests/security
        if ($LASTEXITCODE -ne 0) { $final = $LASTEXITCODE }
        if (Test-StackRunning) {
            $env:LLW_RUNTIME_TESTS = '1'
            $envFile = Join-Path $Root '.env'
            if ((Test-Path $envFile) -and -not $env:BIND_ADDRESS) {
                # Si legge soltanto la riga BIND_ADDRESS.
                $b = Get-EnvValue -EnvFile $envFile -Name 'BIND_ADDRESS'
                if ($b) { $env:BIND_ADDRESS = $b }
            }
            & uv run --project services/core pytest -m docker tests/security
            if ($LASTEXITCODE -ne 0) { $final = $LASTEXITCODE }
            & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $secDir 'test_egress.ps1')
            if ($LASTEXITCODE -ne 0) { $final = $LASTEXITCODE }
        }
        else {
            Write-Host 'Stack non attivo: test runtime (egress, docker inspect, /proc/1/environ, log dei container) saltati. Avviare con .\run.ps1 up per eseguirli.'
        }
        exit $final
    }
    finally {
        Pop-Location
    }
}

function Invoke-EvalAnon {
    # Pesi del modello NER in .cache/llw-models/current (scaricati solo se mancano o gli hash
    # non tornano, rete dell'host, piano 006 D14), test dell'eval, test con i pesi reali, poi la
    # valutazione su dev, sonda e set tenuto da parte (in-process, senza rete).
    Push-Location $Root
    try {
        & uv run --directory services/anonymizer python scripts/fetch_model.py --dest ../../.cache/llw-models/current
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & uv run --project services/anonymizer pytest eval/anonymization/tests
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & uv run --directory services/anonymizer pytest tests_model
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & uv run --project services/anonymizer python eval/anonymization/run_eval.py
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}

function Invoke-EvalRag {
    # Corpus sintetico (solo in .cache), controllo di coerenza, test di eval/rag e poi la misura:
    # run_eval.py esce con 2 se la misura non e disponibile, 3 senza baseline (mai 0).
    Push-Location $Root
    try {
        & uv run --project services/core python eval/rag/generate.py
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & uv run --project services/core python eval/rag/generate.py --check
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        & uv run --project services/core pytest eval/rag/tests
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $rc = Invoke-EvalRagMeasure
        if ($rc -ne 0) { exit $rc }
        & uv run --project services/core python eval/rag/run_eval.py
        exit $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}

function Invoke-EvalRagMeasure {
    # Indicizza il corpus sintetico (montato in sola lettura) in un volume di prova e misura le
    # metriche. Il contenitore sta sulla rete interna (nessun egress), senza segreti.
    $a = Get-ComposeArgs
    $ollama = (Get-DockerOutput ($a + @('ps', '-q', 'ollama')) | Select-Object -First 1)
    if (-not $ollama) {
        Write-Host 'Stack non attivo: avviare con .\run.ps1 up e scaricare i modelli con .\run.ps1 models-pull.'
        return 1
    }
    $image = $env:LLW_CORE_IMAGE
    if (-not $image) { $image = 'llw-core:local' }
    $cache = Join-Path $Root '.cache\llw-rag-eval'
    $out = Join-Path $cache 'out'
    if (Test-Path $out) { Remove-Item -Recurse -Force $out }
    New-Item -ItemType Directory -Path $out | Out-Null
    $vol = ('{0}_rag-eval' -f $Project)
    # LLW_EVAL_REUSE_INDEX=1 keeps the eval volume (tuning runs): the worker only rescans the
    # corpus, and a changed chunker or embedding model is refused by the index metadata check.
    if (-not $env:LLW_EVAL_REUSE_INDEX) {
        [void](Invoke-Docker @('volume', 'rm', '-f', $vol))
    }
    [void](Invoke-Docker @('volume', 'create', $vol))
    $rc = Invoke-Docker @('run', '--rm', '--network', 'none', '-v', ('{0}:/v' -f $vol), $Busybox, 'chown', '-R', '10001:10001', '/v')
    if ($rc -ne 0) { return 1 }
    $splits = $env:LLW_EVAL_SPLITS
    if (-not $splits) { $splits = 'dev,holdout' }
    $cli = @('/app/.venv/bin/python', '-m', 'llw_core.rag.eval_cli', '--splits', $splits)
    if ($env:LLW_EVAL_BENCH) { $cli += '--bench' }
    $modelArgs = @()
    if ($env:LLW_EVAL_GENERATE) {
        $cli += '--generate'
        # Only the model name is read from .env (never keys).
        $localModel = 'qwen3:1.7b'
        $envPath = Join-Path $Root '.env'
        if (Test-Path $envPath) {
            $v = Get-EnvValue -EnvFile $envPath -Name 'LOCAL_MODEL'
            if ($v) { $localModel = $v }
        }
        $modelArgs = @('-e', ('LOCAL_MODEL={0}' -f $localModel))
    }
    if ($env:LLW_EVAL_CHUNK_TOKENS) { $cli += @('--chunk-max-tokens', $env:LLW_EVAL_CHUNK_TOKENS) }
    $run = @('run', '--rm', '--network', ('{0}_internal' -f $Project), '--read-only', '--tmpfs', '/tmp',
        '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--user', '10001:10001', '--memory', '4g') +
        $modelArgs + @(
        '-v', ('{0}:/archive:ro' -f (Join-Path $cache 'corpus')),
        '-v', ('{0}:/data/rag-index' -f $vol),
        '-v', ('{0}:/eval:ro' -f (Join-Path $Root 'eval\rag')),
        '-v', ('{0}:/app/models.lock.json:ro' -f (Join-Path $Root 'config\ollama\models.lock.json')),
        '-v', ('{0}:/out' -f $out),
        $image) + $cli
    $rc = Invoke-Docker $run
    if ($rc -ne 0) {
        Write-Host 'Misura non riuscita (controllare che ollama abbia bge-m3: .\run.ps1 models-pull).'
        return 1
    }
    return 0
}

function Test-InsideFolder {
    # True when $Child is $Parent or lies below it (case-insensitive, full paths).
    param([string]$Child, [string]$Parent)
    $c = [IO.Path]::GetFullPath($Child).TrimEnd('\') + '\'
    $p = [IO.Path]::GetFullPath($Parent).TrimEnd('\') + '\'
    return $c.StartsWith($p, [StringComparison]::OrdinalIgnoreCase)
}

function Resolve-PrivateFolder {
    # The private folder must live outside the repository and outside the archive (INV-7, INV-10).
    $dir = $Path
    if (-not $dir) { $dir = Join-Path $env:USERPROFILE 'llw-privato' }
    if (-not (Test-Path $dir -PathType Container)) {
        Write-Host 'Cartella privata non trovata: indicare -Path oppure creare %USERPROFILE%\llw-privato.'
        return $null
    }
    $full = (Resolve-Path $dir).ProviderPath
    if (Test-InsideFolder $full $Root) {
        Write-Host 'La cartella privata non puo stare dentro il repository.'
        return $null
    }
    $archive = $null
    $envFile = Join-Path $Root '.env'
    if (Test-Path $envFile) { $archive = Get-EnvValue -EnvFile $envFile -Name 'ARCHIVE_PATH' }
    if ($archive -and (Test-Path $archive) -and (Test-InsideFolder $full (Resolve-Path $archive).ProviderPath)) {
        Write-Host 'La cartella privata non puo stare dentro l''archivio.'
        return $null
    }
    return $full
}

function Invoke-EvalPrivate {
    # Misura su documenti reali (piano 010, D14-D16): container usa-e-getta sulla sola rete
    # interna, senza segreti; la cartella privata e l'indice sono in sola lettura, solo
    # "risultati" e scrivibile. Stampa solo conteggi e metriche.
    param([string]$Mode)
    if (-not (Test-StackRunning)) {
        Write-Host 'Stack non attivo: avviare con .\run.ps1 up.'
        exit 1
    }
    $private = Resolve-PrivateFolder
    if (-not $private) { exit 1 }
    $results = Join-Path $private 'risultati'
    if (-not (Test-Path $results)) { New-Item -ItemType Directory -Path $results | Out-Null }
    $image = $env:LLW_CORE_IMAGE
    if (-not $image) { $image = 'llw-core:local' }
    $cli = @('/app/.venv/bin/python', '-m', 'llw_core.rag.eval_cli')
    $extra = @()
    if ($Mode -eq 'anon') {
        $cli += 'private-anon'
    }
    else {
        $cli += 'private-retrieval'
        if ($env:LLW_EVAL_PARTS) { $cli += @('--parts', $env:LLW_EVAL_PARTS) }
        $envFile = Join-Path $Root '.env'
        foreach ($name in @('RELEVANCE_MIN_COVERAGE', 'RELEVANCE_THRESHOLD')) {
            $v = [Environment]::GetEnvironmentVariable($name)
            if (-not $v -and (Test-Path $envFile)) { $v = Get-EnvValue -EnvFile $envFile -Name $name }
            if ($v) { $extra += @('-e', ('{0}={1}' -f $name, $v)) }
        }
        if ($env:LLW_EVAL_GENERATE) {
            $cli += '--generate'
            $localModel = 'qwen3:1.7b'
            if (Test-Path $envFile) {
                $m = Get-EnvValue -EnvFile $envFile -Name 'LOCAL_MODEL'
                if ($m) { $localModel = $m }
            }
            $extra += @('-e', ('LOCAL_MODEL={0}' -f $localModel))
        }
    }
    # Leftovers of an interrupted run (only this label).
    foreach ($id in @(Get-DockerOutput @('ps', '-aq', '--filter', 'label=llw.test=private-eval'))) {
        if ($id) { [void](Invoke-Docker @('rm', '-f', $id)) }
    }
    $run = @('run', '--rm', '--label', 'llw.test=private-eval', '--network', ('{0}_internal' -f $Project),
        '--read-only', '--tmpfs', '/tmp', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
        '--user', '10001:10001', '--memory', '2g') + $extra + @(
        '-v', ('{0}:/private:ro' -f $private),
        '-v', ('{0}:/private/risultati' -f $results),
        '-v', ('{0}_rag-index:/data/rag-index:ro' -f $Project),
        '-v', ('{0}:/app/models.lock.json:ro' -f (Join-Path $Root 'config\ollama\models.lock.json')),
        $image) + $cli
    $rc = Invoke-Docker $run
    exit $rc
}

function Invoke-EvalPrivateAnon {
    Invoke-EvalPrivate -Mode 'anon'
}

function Invoke-AuditExport {
    # Esporta il registro degli invii (CSV) chiamando il core dal namespace di webui, che
    # conosce la chiave interna. Il contenuto non viene mai stampato: va solo nel file.
    $webui = (Get-DockerOutput ((Get-ComposeArgs) + @('ps', '-q', 'webui')) | Select-Object -First 1)
    if (-not $webui) {
        Write-Host 'Stack non attivo: avviare con .\run.ps1 up.'
        exit 1
    }
    $py = @'
import base64, urllib.request
key = open("/run/secrets/core_internal_key").read().strip()
req = urllib.request.Request("http://core:8000/audit/export?format=csv", headers={
    "Authorization": "Bearer " + key,
    "X-OpenWebUI-User-Id": "audit-export",
    "X-OpenWebUI-User-Role": "admin",
})
print(base64.b64encode(urllib.request.urlopen(req, timeout=60).read()).decode("ascii"))
'@
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $b64 = $py | & docker exec -i $webui python - 2>$null
        $rc = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    if ($rc -ne 0 -or -not $b64) {
        Write-Host 'Esportazione non riuscita.'
        exit 1
    }
    $dir = Join-Path $Root 'exports'
    if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
    $file = Join-Path $dir ('registro-{0}.csv' -f (Get-Date -Format 'yyyy-MM-dd'))
    [System.IO.File]::WriteAllBytes($file, [Convert]::FromBase64String(([string]$b64).Trim()))
    Write-Host ('Registro esportato in {0}' -f $file)
}

function Invoke-Reindex {
    # Chiede la reindicizzazione al core dal namespace di webui (chiave interna, utente tecnico
    # admin) e stampa solo conteggi e stato del worker: mai percorsi ne contenuti.
    $webui = (Get-DockerOutput ((Get-ComposeArgs) + @('ps', '-q', 'webui')) | Select-Object -First 1)
    if (-not $webui) {
        Write-Host 'Stack non attivo: avviare con .\run.ps1 up.'
        exit 1
    }
    $scope = 'all'
    $sub = ''
    if ($Path) { $scope = 'folder'; $sub = $Path }
    $py = @'
import json, sys, urllib.error, urllib.request
key = open("/run/secrets/core_internal_key").read().strip()
hdr = {"Authorization": "Bearer " + key, "X-OpenWebUI-User-Id": "reindex-cli",
       "X-OpenWebUI-User-Role": "admin", "Content-Type": "application/json"}
body = {"scope": sys.argv[1]}
if sys.argv[1] == "folder":
    body["path"] = sys.argv[2]
req = urllib.request.Request("http://core:8000/rag/reindex", data=json.dumps(body).encode(),
                             headers=hdr, method="POST")
try:
    urllib.request.urlopen(req, timeout=30)
    outcome = "accepted"
except urllib.error.HTTPError as err:
    outcome = {409: "pending", 422: "invalid"}.get(err.code, "error")
st = urllib.request.Request("http://core:8000/rag/status?limit=1", headers=hdr)
data = json.load(urllib.request.urlopen(st, timeout=30))
c, w = data["counts"], data["worker"]
print(outcome, w["state"], w["message_code"] or "-", *[c[k] for k in (
    "indexed", "queued", "processing", "failed", "skipped", "deleted", "low_text")])
'@
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = $py | & docker exec -i $webui python - $scope $sub 2>$null
        $rc = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $f = ([string]$out).Trim().Split(' ')
    if ($rc -ne 0 -or $f.Count -lt 10) {
        Write-Host 'Reindicizzazione non riuscita.'
        exit 1
    }
    $msg = @{ accepted = 'Richiesta accettata.'; pending = 'Richiesta gia in attesa per questo ambito.'; invalid = 'Percorso non valido.'; error = 'Richiesta non riuscita.' }[$f[0]]
    Write-Host $msg
    Write-Host ('Worker: {0} (messaggio: {1})' -f $f[1], $f[2])
    Write-Host ('Documenti: indicizzati {0}, in coda {1}, in lavorazione {2}, falliti {3}, saltati {4}, cancellati {5}, poco testo {6}' -f $f[3], $f[4], $f[5], $f[6], $f[7], $f[8], $f[9])
    if ($f[0] -in @('invalid', 'error')) { exit 1 }
}

function Invoke-ConfirmDeletions {
    # Conferma le cancellazioni sospese dalla guardia (DEBT T-36). Mostra solo il NUMERO di
    # documenti spariti e chiede di digitarlo: nessuna opzione per saltare la domanda. Chiama il
    # core dal namespace di webui (chiave interna, utente tecnico admin). Stampa solo conteggi ed
    # esiti: mai percorsi ne contenuti.
    $webui = (Get-DockerOutput ((Get-ComposeArgs) + @('ps', '-q', 'webui')) | Select-Object -First 1)
    if (-not $webui) {
        Write-Host 'Stack non attivo: avviare con .\run.ps1 up.'
        exit 1
    }
    $py = @'
import json, sys, urllib.error, urllib.request
key = open("/run/secrets/core_internal_key").read().strip()
hdr = {"Authorization": "Bearer " + key, "X-OpenWebUI-User-Id": "confirm-cli",
       "X-OpenWebUI-User-Role": "admin", "Content-Type": "application/json"}
result, rid = "ok", "-"
if sys.argv[1] == "confirm":
    body = json.dumps({"expected_count": int(sys.argv[2])}).encode()
    req = urllib.request.Request("http://core:8000/rag/confirm-deletions", data=body,
                                 headers=hdr, method="POST")
    try:
        rid = str(json.load(urllib.request.urlopen(req, timeout=30))["request_id"])
        result = "accepted"
    except urllib.error.HTTPError as err:
        try:
            result = json.load(err)["error"]["code"]
        except Exception:
            result = "error"
st = urllib.request.Request("http://core:8000/rag/status?limit=1", headers=hdr)
w = json.load(urllib.request.urlopen(st, timeout=30))["worker"]
dc = w["deletion_confirmation"] or {}
pending = w["pending_deletions"]
print(result, rid, w["state"], w["message_code"] or "-", "-" if pending is None else pending,
      dc.get("id", "-"), dc.get("outcome") or "-")
'@
    $call = {
        param($mode, $count)
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $o = $py | & docker exec -i $webui python - $mode $count 2>$null
            $rc = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $prev
        }
        $f = ([string]$o).Trim().Split(' ')
        if ($rc -ne 0 -or $f.Count -lt 7) { return $null }
        return , $f
    }
    $s = & $call 'status' '0'
    if (-not $s) {
        Write-Host 'Stato del core non leggibile.'
        exit 1
    }
    Write-Host ('Worker: {0} (messaggio: {1})' -f $s[2], $s[3])
    $pending = [string]$s[4]
    if ($pending -eq '-') {
        if ($s[3] -eq 'archive_unavailable') {
            Write-Host 'Archivio non raggiungibile: non c''e nulla da confermare. Verificare il disco o la cartella montata.'
        }
        else {
            Write-Host 'Nessuna cancellazione in attesa di conferma.'
        }
        exit 0
    }
    Write-Host ('Cancellazioni sospese: {0} documenti non si trovano piu nell''archivio.' -f $pending)
    Write-Host 'Confermando, i loro brani escono dall''indice (si recuperano con una reindicizzazione).'
    $typed = Read-Host ('Per confermare digitare il numero {0}' -f $pending)
    if ($typed.Trim() -ne $pending) {
        Write-Host 'Numero non corrispondente: nessuna conferma.'
        exit 1
    }
    $r = & $call 'confirm' $pending
    if (-not $r) {
        Write-Host 'Conferma non riuscita.'
        exit 1
    }
    if ($r[0] -ne 'accepted') {
        $why = @{ rag_deletions_changed = 'Il numero e cambiato: rileggere lo stato e riprovare.'; rag_nothing_to_confirm = 'Nessuna cancellazione in attesa.'; rag_confirm_pending = 'Una conferma e gia in attesa.' }[[string]$r[0]]
        if (-not $why) { $why = 'Conferma non riuscita.' }
        Write-Host $why
        exit 1
    }
    Write-Host ('Conferma registrata (richiesta {0}): il worker la applica al prossimo giro.' -f $r[1])
    $deadline = (Get-Date).AddSeconds(300)
    $outcome = '-'
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 5
        $p = & $call 'status' '0'
        if ($p -and $p[5] -eq $r[1] -and $p[6] -ne '-') {
            $outcome = $p[6]
            break
        }
    }
    $msg = @{ applied = 'Cancellazioni applicate: i brani sono usciti dall''indice.'; stale = 'Nessuna cancellazione: il numero di documenti spariti e cambiato. Rileggere lo stato.'; not_paused = 'Nessuna cancellazione: la guardia non era piu in pausa.' }[$outcome]
    if (-not $msg) { $msg = 'Esito non ancora noto: ripetere il comando piu tardi per leggere lo stato.' }
    Write-Host $msg
    if ($outcome -ne 'applied') { exit 1 }
}

switch ($Command) {
    'up' { Invoke-Up }
    'down' {
        # Mai -v: i volumi (registro cifrato, indice, modelli) non si cancellano.
        $a = Get-ComposeArgs
        $rc = Invoke-Docker ($a + @('down'))
        exit $rc
    }
    'logs' {
        $a = Get-ComposeArgs
        $rc = Invoke-Docker ($a + @('logs', '-f'))
        exit $rc
    }
    'test' { Invoke-ServiceChecks }
    'test-security' { Invoke-SecurityTests }
    'models-pull' { Invoke-ModelsPull }
    'eval-anon' { Invoke-EvalAnon }
    'audit-export' { Invoke-AuditExport }
    'eval-rag' { Invoke-EvalRag }
    'eval-private' { Invoke-EvalPrivate -Mode 'retrieval' }
    'eval-private-anon' { Invoke-EvalPrivateAnon }
    'reindex' { Invoke-Reindex }
    'confirm-deletions' { Invoke-ConfirmDeletions }
    { $_ -in @('backup') } {
        Write-Host ("Comando '{0}' non ancora implementato (vedi docs/plans)." -f $Command)
        exit 1
    }
    default {
        Show-Usage
        exit 1
    }
}
