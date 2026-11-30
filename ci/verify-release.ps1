param([Parameter(Mandatory)][string] $Dependencies)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$Dependencies = (Resolve-Path -LiteralPath $Dependencies).Path
Push-Location $root
try {
    ./build.ps1 -Dependencies $Dependencies
    ./verify.ps1 -Dependencies $Dependencies -SandboxTcp -WebSocket
    python tools/run_rebuild_validation.py
    if ($LASTEXITCODE -ne 0) { throw 'Native experiment validation failed' }
    python tests/roadnet/verify_bundled_presets.py
    if ($LASTEXITCODE -ne 0) { throw 'Bundled legacy preset verification failed' }
    python tools/package_release.py --dependencies $Dependencies
    if ($LASTEXITCODE -ne 0) { throw 'Packaging failed' }
    $package = Get-Item -LiteralPath 'dist/SimEngPI-Windows-x64.zip'
    $hash = (Get-FileHash -LiteralPath $package.FullName).Hash.ToLowerInvariant()
    "$hash  $($package.Name)" | Set-Content -LiteralPath "$($package.FullName).sha256" -Encoding ascii
} finally { Pop-Location }
