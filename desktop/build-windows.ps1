# Run in a Developer PowerShell with the MSVC build tools, Rust and Python installed.
$ErrorActionPreference = "Stop"
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $venv = Join-Path $PWD "build\desktop\venv"
    $python = Join-Path $venv "Scripts\python.exe"
    if (-not (Test-Path $python)) {
        py -3 -m venv $venv
        if ($LASTEXITCODE) { throw "Could not create the Python environment." }
    }
    & $python -m pip install -r desktop\requirements.txt
    if ($LASTEXITCODE) { throw "Could not install the build dependencies." }
    & $python desktop\build.py
    if ($LASTEXITCODE) { throw "Desktop build failed." }
} finally {
    Pop-Location
}
