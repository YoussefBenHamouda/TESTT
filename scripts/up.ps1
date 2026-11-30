# EnergyMind: start the whole platform in one step.
#   powershell -ExecutionPolicy Bypass -File scripts\up.ps1 [-DatasetDir C:\path\to\dtstfinal\data] [-CleanDir C:\path\to\Cleandt\_baseline_measured_with_battery]
#
# Needs Python 3.14 and Docker Desktop running. Asks for your Groq API key once (stored in .env, never printed).
# First run: installs the packages, lays the v4 dataset out in services\data\v4 and learns this site's calibration
# (about 10 minutes); later runs start in about a minute. Opens http://127.0.0.1:8000/platform when it is ready.
param([string]$DatasetDir = $env:EM_V4_DATASET, [string]$CleanDir = $env:EM_V4_CLEAN)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $py = Join-Path $root ".venv\Scripts\python.exe"
    if (-not (Test-Path $py)) {
        Write-Host "1/6 installing the packages (first run only)"
        & powershell -ExecutionPolicy Bypass -File (Join-Path $root "scripts\bootstrap.ps1")
        if ($LASTEXITCODE -ne 0) { throw "installing the packages failed (see above)" }
    } else { Write-Host "1/6 packages: installed" }

    # .env: the Groq key is asked once; local database passwords are generated once
    if (-not (Test-Path .env)) { Copy-Item .env.example .env }
    $envText = Get-Content .env -Raw
    function Set-EnvValue([string]$name, [string]$value) {
        $script:envText = [regex]::Replace($script:envText, "(?m)^$name=.*$", "$name=$value")
        Set-Content -Path .env -Value $script:envText -Encoding utf8 -NoNewline
    }
    if ($envText -match "(?m)^GROQ_API_KEY=\s*$") {
        $secure = Read-Host "2/6 your Groq API key (https://console.groq.com/keys; Enter to run without the model)" -AsSecureString
        $key = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
        if ($key) { Set-EnvValue "GROQ_API_KEY" $key } else { Write-Host "   no key: finished cases and results show, new investigations fall back safely" }
    } else { Write-Host "2/6 Groq key: set in .env" }
    foreach ($name in "NEO4J_PASSWORD", "POSTGRES_PASSWORD") {
        if ($envText -match "(?m)^$name=\s*$") {
            Set-EnvValue $name ([guid]::NewGuid().ToString("N").Substring(0, 20))
            Write-Host "   generated a local $name in .env"
        }
    }

    # the dataset (git-ignored): laid out once from the teammate's v4 folders (dtstfinal\data and Cleandt)
    if (-not (Test-Path "services\data\v4\house_inventory.csv")) {
        if (-not $DatasetDir) { $DatasetDir = Read-Host "3/6 path to the v4 data folder (dtstfinal\data)" }
        if (-not $CleanDir) { $CleanDir = Read-Host "3/6 path to the clean houses (Cleandt\_baseline_measured_with_battery)" }
        Write-Host "3/6 setting up the v4 dataset"
        Push-Location services
        try {
            & $py -m energymind_services.data.v4_setup --from $DatasetDir --clean $CleanDir
            if ($LASTEXITCODE -ne 0) { throw "setting up the v4 dataset failed (see above)" }
        } finally { Pop-Location }
    } else { Write-Host "3/6 dataset: in services\data\v4" }

    # this site's calibration (git-ignored): learned once on the clean history
    if (-not (Test-Path "services\data\work\calibration-v4\laws.json")) {
        Write-Host "4/6 learning this site's law tolerances and check thresholds on clean data (about 10 minutes, once)"
        Push-Location services
        try {
            $env:EMS_DATASET_CONFIG = "configs/dataset_v4_clean.yaml"
            & $py -m energymind_services.lawdata.calibrate --from 2018-01-01T00:00+01:00 --to 2018-08-07T00:00+01:00 `
                --out data/work/calibration-v4/laws.json
            if ($LASTEXITCODE -ne 0) { throw "learning the law tolerances failed (see above)" }
            & $py -m energymind_services.feeder.calibrate
            if ($LASTEXITCODE -ne 0) { throw "learning the check thresholds failed (see above)" }
            Remove-Item Env:EMS_DATASET_CONFIG
        } finally { Pop-Location }
    } else { Write-Host "4/6 calibration: learned" }

    Write-Host "5/6 starting Neo4j, Qdrant and PostgreSQL"
    docker compose --env-file .env up -d
    if ($LASTEXITCODE -ne 0) { throw "docker compose failed: is Docker Desktop running?" }

    Write-Host "6/6 starting the platform (Ctrl+C stops it); the browser opens when it is ready"
    Start-Job -ScriptBlock {
        for ($i = 0; $i -lt 300; $i++) {
            try { if ((Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/healthz -TimeoutSec 2).StatusCode -eq 200) { break } } catch {}
            Start-Sleep -Seconds 1
        }
        Start-Process "http://127.0.0.1:8000/platform"
    } | Out-Null
    Write-Host "   sign in with the OPERATOR_KEY line of agent\.stack.env"
    & $py (Join-Path $root "agent\scripts\run_stack.py") --platform
} finally { Pop-Location }
