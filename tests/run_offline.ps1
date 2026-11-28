param(
    [string]$PythonExe = (Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'Programs/Python/Python313/python.exe')
)

$ErrorActionPreference = 'Stop'
$studioRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $PythonExe -PathType Leaf)) {
    throw 'Provide the local Python executable with -PythonExe.'
}

function Invoke-Check([string]$Command, [string[]]$CommandArgs) {
    & $Command @CommandArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Check failed ($LASTEXITCODE) while running $Command $CommandArgs"
    }
}

Push-Location -LiteralPath $studioRoot
try {
    New-Item -ItemType Directory -Path tmp -Force | Out-Null
    Invoke-Check $PythonExe @('-B', 'tests/check_backend_architecture.py')
    Invoke-Check $PythonExe @('-B', 'tests/test_backend_architecture.py')
    Invoke-Check 'npm' @('--prefix', 'frontend', 'run', 'build', '--', '--no-emptyOutDir')

    foreach ($test in @('test_task_queue.py', 'test_api_alignment.py', 'test_four_stage_fixes.py', 'test_workflow_regressions.py')) {
        Invoke-Check $PythonExe @('-B', "tests/$test")
    }

    Invoke-Check 'node' @('--test', 'tests/test_project_merge.mjs', 'tests/test_jianying_options.mjs', 'tests/test_provider_models.mjs', 'tests/test_subtitle_timing.mjs', 'tests/test_frontend_architecture.mjs', 'tests/test_recording_alignment.mjs', 'tests/test_api_session.mjs', 'tests/test_task_status.mjs')
} finally {
    Pop-Location
}
