$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pin = (Get-Content -LiteralPath (Join-Path $root 'vcpkg.json') -Raw | ConvertFrom-Json).'builtin-baseline'
$vcpkg = Join-Path $root 'build/vcpkg'
New-Item -ItemType Directory -Path $vcpkg -Force | Out-Null
function Invoke-Native([string] $Program, [string[]] $Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed with exit code $LASTEXITCODE" }
}
Invoke-Native git @('-C', $vcpkg, 'init', '--quiet')
Invoke-Native git @('-C', $vcpkg, 'fetch', '--depth', '1', 'https://github.com/microsoft/vcpkg.git', $pin)
Invoke-Native git @('-C', $vcpkg, 'checkout', '--detach', 'FETCH_HEAD')
Push-Location $vcpkg
try { Invoke-Native cmd.exe @('/d', '/c', 'bootstrap-vcpkg.bat', '-disableMetrics') }
finally { Pop-Location }
Push-Location $root
try { Invoke-Native (Join-Path $vcpkg 'vcpkg.exe') @('install', '--triplet', 'x64-windows') }
finally { Pop-Location }
