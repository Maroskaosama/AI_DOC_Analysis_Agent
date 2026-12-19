<#
Phase 5 gate (Windows PowerShell): does a fresh clone start with one command and answer a cited question?

  .\scripts\clean_machine_check.ps1                       # full: real models (first run downloads ~4 GB)
  .\scripts\clean_machine_check.ps1 -Fake                 # quick: fake model, no Ollama (what CI does), ~5-10 min
  .\scripts\clean_machine_check.ps1 -Ref phase-5-submission -Keep

Clones the repository into a temporary folder (default: this checkout's origin, at the current branch), copies
.env.example to .env, runs `docker compose up -d --build` under its own project name, waits for the services,
runs the cited-Q&A smoke test, lists the provisioned Grafana dashboards, runs the traffic simulator if the compose
file has it, then removes the stack and its volumes (unless -Keep).

Uses the fixed ports 8501, 3000, 4318 and 11434: stop any other AI Doc stack first, quit the native Windows Ollama
app (tray icon too), and do NOT run this while a real-model experiment is using the compose Ollama.
If scripts are blocked: Set-ExecutionPolicy -Scope Process RemoteSigned
#>
param(
    [switch]$Fake,
    [switch]$Keep,
    [string]$Ref = "",
    [string]$Repo = "",
    [int]$Sessions = 300
)
$ErrorActionPreference = "Continue"   # native tools write progress to stderr; exit codes are checked instead
$env:MSYS_NO_PATHCONV = "1"
$Here = Split-Path -Parent $PSScriptRoot
if (-not $Repo) { $Repo = (git -C $Here remote get-url origin).Trim() }
if (-not $Ref)  { $Ref  = (git -C $Here rev-parse --abbrev-ref HEAD).Trim() }
$Project = "aidoc-clean"
$Work = Join-Path ([System.IO.Path]::GetTempPath()) ("aidoc-clean-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$Start = Get-Date

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "`nCLEAN-MACHINE CHECK FAILED: $msg" -ForegroundColor Red; throw $msg }
function Test-Url($url, $cred = $null) {
    try {
        $p = @{ Uri = $url; UseBasicParsing = $true; TimeoutSec = 5 }
        if ($cred) { $p.Headers = @{ Authorization = "Basic $cred" } }
        Invoke-WebRequest @p | Out-Null; return $true
    } catch { return $false }
}

foreach ($port in 8501, 3000, 4318, 11434) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($busy) { Fail "port $port is already in use: stop the other stack (or the native Ollama app) first, never during a running experiment" }
}

try {
    Step "fresh clone of $Repo at $Ref"
    git clone --quiet $Repo "$Work\repo"
    if ($LASTEXITCODE -ne 0) { Fail "git clone failed" }
    Set-Location "$Work\repo"
    git checkout --quiet $Ref
    if ($LASTEXITCODE -ne 0) { Fail "ref $Ref not found (push it first)" }
    $Commit = (git rev-parse --short HEAD).Trim()
    Write-Host "commit $Commit"
    Copy-Item .env.example .env
    if (git ls-files .env) { Fail ".env is tracked by git" }

    Step "docker compose config"
    docker compose -p $Project config -q
    if ($LASTEXITCODE -ne 0) { Fail "docker compose config failed" }

    if ($Fake) {
        $env:LLM_MODEL = "fake"
        Step "docker compose up (fake model, no Ollama)"
        docker compose -p $Project up -d --build --no-deps otel-lgtm mcp app
    } else {
        Step "docker compose up (real models; the first run downloads them)"
        docker compose -p $Project up -d --build
    }
    if ($LASTEXITCODE -ne 0) { Fail "docker compose up failed" }

    Step "waiting for the app and Grafana"
    $ok = $false
    for ($i = 0; $i -lt 180; $i++) {
        if ((Test-Url "http://localhost:8501/_stcore/health") -and (Test-Url "http://localhost:3000/api/health")) { $ok = $true; break }
        Start-Sleep -Seconds 5
    }
    if (-not $ok) { docker compose -p $Project ps; docker compose -p $Project logs --tail 50 app mcp; Fail "services did not come up in 15 min" }
    Write-Host ("up after {0:N0} s" -f ((Get-Date) - $Start).TotalSeconds)
    docker compose -p $Project ps

    Step "smoke test: one cited answer through app -> MCP -> model"
    $passed = $false
    for ($i = 0; $i -lt 20; $i++) {
        docker compose -p $Project exec -T app python -m scripts.smoke_qa
        if ($LASTEXITCODE -eq 0) { $passed = $true; break }
        Start-Sleep -Seconds 3
    }
    if (-not $passed) { docker compose -p $Project logs --tail 80 app mcp; Fail "smoke test did not pass" }

    Step "Grafana dashboards provisioned from the repo"
    $cred = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("admin:admin"))
    $dash = Invoke-RestMethod -Uri "http://localhost:3000/api/search?type=dash-db" -Headers @{ Authorization = "Basic $cred" }
    Write-Host ("{0} dashboards: {1}" -f @($dash).Count, ((@($dash) | ForEach-Object { $_.title }) -join ", "))

    $services = docker compose -p $Project --profile sim config --services
    if ($services -contains "simulator") {
        Step "traffic simulator: $Sessions sessions with faults (fake model) into the same Grafana"
        $env:SIM_LLM_MODEL = "fake"
        docker compose -p $Project --profile sim run --rm simulator --sessions $Sessions --fault-rate 0.15 --concurrency 4 | Select-Object -Last 5
        Remove-Item Env:SIM_LLM_MODEL
    } else {
        Step "traffic simulator: not in this compose file yet (comes with the Phase 3 PR)"
    }

    Write-Host ("`nCLEAN-MACHINE CHECK PASSED ({0} mode, commit {1}, {2:N0} s)" -f ($(if ($Fake) { "fake" } else { "full" }), $Commit, ((Get-Date) - $Start).TotalSeconds)) -ForegroundColor Green
}
finally {
    Remove-Item Env:LLM_MODEL -ErrorAction SilentlyContinue
    if (-not $Keep) {
        Step "removing the stack and its volumes"
        if (Test-Path "$Work\repo") {
            Set-Location "$Work\repo"
            docker compose -p $Project --profile sim down -v --remove-orphans 2>$null | Out-Null
        }
        Set-Location $Here
        Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
    } else {
        Set-Location $Here
        Write-Host "kept: $Work\repo  (cd there and run: docker compose -p $Project down -v)"
    }
}
