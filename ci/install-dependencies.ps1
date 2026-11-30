param([switch] $PlanOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pin = (Get-Content -LiteralPath (Join-Path $root 'vcpkg.json') -Raw | ConvertFrom-Json).'builtin-baseline'
# Keep the compatible package baseline, but use a newer tool checkout whose
# MSYS2 helper can fetch the supported bootstrap tools.
$toolPin = 'ba33ef1a2fb3c6519e819cd767bb8fd1677f1323'
$vcpkg = Join-Path $root 'build/vcpkg'
New-Item -ItemType Directory -Path $vcpkg -Force | Out-Null
function Invoke-Native([string] $Program, [string[]] $Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}
Invoke-Native git @('-C', $vcpkg, 'init', '--quiet')
Invoke-Native git @('-C', $vcpkg, 'fetch', '--depth', '1', 'https://github.com/microsoft/vcpkg.git', $pin)
Invoke-Native git @('-C', $vcpkg, 'fetch', '--depth', '1', 'https://github.com/microsoft/vcpkg.git', $toolPin)
Invoke-Native git @('-C', $vcpkg, 'checkout', '--detach', $toolPin)
Push-Location $vcpkg
try { Invoke-Native cmd.exe @('/d', '/c', 'bootstrap-vcpkg.bat', '-disableMetrics') }
finally { Pop-Location }
Push-Location $root
try {
    $installArgs = @('install', '--triplet', 'x64-windows')
    if ($PlanOnly) { $installArgs += '--dry-run' }
    Invoke-Native (Join-Path $vcpkg 'vcpkg.exe') $installArgs
}
finally { Pop-Location }
