$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendScript = Join-Path $ProjectRoot "backend\start_backend.py"
$PreferredPython = "C:\Users\m1368\AppData\Local\Programs\Python\Python313\python.exe"
$BaseUrl = "http://127.0.0.1:8765"
$HealthUrl = "$BaseUrl/api/health"
$LogDir = Join-Path $ProjectRoot "tmp"
$OutLog = Join-Path $LogDir "backend_stdout.log"
$ErrLog = Join-Path $LogDir "backend_stderr.log"

function Test-BackendHealth {
    try {
        $resp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 2
        $health = $resp.Content | ConvertFrom-Json
        return ($resp.StatusCode -eq 200 -and $health.ok -is [bool] -and $health.ok -and $health.application -eq 'bingvbox-studio')
    } catch {
        return $false
    }
}

function Resolve-PythonExe {
    if ($env:BINGVBOX_PYTHON -and (Test-Path $env:BINGVBOX_PYTHON)) {
        return $env:BINGVBOX_PYTHON
    }
    $projectPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $projectPython -PathType Leaf) {
        return $projectPython
    }
    if (Test-Path $PreferredPython) {
        return $PreferredPython
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    throw "Python executable not found. Expected: $PreferredPython or 'python' in PATH."
}

function Resolve-EdgeExe {
    $candidates = @(
        "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
    )
    foreach ($path in $candidates) {
        if (Test-Path $path) {
            return $path
        }
    }
    $cmd = Get-Command msedge -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    return $null
}

# 1. Start Python FastAPI backend if not already running
if (-not (Test-BackendHealth)) {
    if (-not (Test-Path $BackendScript)) {
        throw "Backend entry script not found: $BackendScript"
    }

    $PythonExe = Resolve-PythonExe
    if (-not (Test-Path $LogDir)) {
        New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
    }

    Write-Host "[BingVBox Studio] Starting FastAPI backend on $BaseUrl ..."
    $proc = Start-Process -FilePath $PythonExe `
        -ArgumentList @("`"$BackendScript`"") `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $OutLog `
        -RedirectStandardError $ErrLog `
        -PassThru

    $ready = $false
    for ($i = 0; $i -lt 50; $i++) {
        if ($proc.HasExited) {
            Write-Host "[BingVBox Studio] Backend process exited early (exit code: $($proc.ExitCode))." -ForegroundColor Red
            if (Test-Path $ErrLog) {
                Get-Content $ErrLog -Tail 30 | Write-Host
            }
            exit 1
        }
        if (Test-BackendHealth) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 300
    }

    if (-not $ready) {
        Write-Host "[BingVBox Studio] Timed out waiting for $HealthUrl" -ForegroundColor Red
        if (Test-Path $ErrLog) {
            Get-Content $ErrLog -Tail 30 | Write-Host
        }
        exit 1
    }
    Write-Host "[BingVBox Studio] Backend ready (PID: $($proc.Id))."
} else {
    Write-Host "[BingVBox Studio] Backend already running at $BaseUrl."
}

# 2. Open in Microsoft Edge App Mode for a native desktop window experience
$EdgeExe = Resolve-EdgeExe
if ($EdgeExe) {
    Write-Host "[BingVBox Studio] Opening desktop window via Edge App Mode..."
    Add-Type -AssemblyName System.Windows.Forms
    $screen = [System.Windows.Forms.Screen]::PrimaryScreen
    $area = $screen.WorkingArea
    $width = [Math]::Min(2166, $area.Width)
    $height = $screen.Bounds.Height
    $left = $area.Left + [int][Math]::Floor(($area.Width - $width) / 2)
    $top = $screen.Bounds.Top
    Start-Process -FilePath $EdgeExe -ArgumentList @(
        "--app=$BaseUrl",
        "--window-size=$width,$height",
        "--window-position=$left,$top"
    )
} else {
    Write-Host "[BingVBox Studio] Microsoft Edge not found, opening in default browser..."
    Start-Process $BaseUrl
}
