# Build the standalone XDF Viewer app.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1            # dist\XDF Viewer\XDF Viewer.exe
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -OneFile   # dist\XDF Viewer.exe
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -Python C:\path\to\python.exe

param(
    [string]$Python = $env:XDF_VIEWER_PYTHON,
    [switch]$OneFile
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

if (-not $Python) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $Python -or -not (Test-Path $Python)) {
    Write-Error "No Python interpreter found. Pass -Python <path> or set XDF_VIEWER_PYTHON."
}

$env:XDF_VIEWER_ONEFILE = if ($OneFile) { "1" } else { "0" }

Push-Location $root
try {
    & $Python -m PyInstaller xdf_viewer.spec --noconfirm --clean
    if ($LASTEXITCODE -ne 0) { Write-Error "PyInstaller failed with exit code $LASTEXITCODE." }
}
finally {
    Pop-Location
}

$output = if ($OneFile) { "$root\dist\XDF Viewer.exe" } else { "$root\dist\XDF Viewer\XDF Viewer.exe" }
Write-Host ""
Write-Host "Built: $output" -ForegroundColor Green
