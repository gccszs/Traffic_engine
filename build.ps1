param(
    [ValidateSet('Release')][string]$Configuration = 'Release',
    [string]$Dependencies
)
$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (!(Test-Path -LiteralPath $vswhere)) { throw 'Visual Studio Installer / vswhere was not found.' }
$msbuild = & $vswhere -latest -products '*' -requires Microsoft.Component.MSBuild -find 'MSBuild\**\Bin\MSBuild.exe' | Select-Object -First 1
if (!$msbuild) { throw 'Install the Visual Studio 2022 C++ build tools.' }
if (!$Dependencies) {
    $Dependencies = Join-Path $PSScriptRoot 'vcpkg_installed\x64-windows'
    if (!(Test-Path -LiteralPath (Join-Path $Dependencies 'include\boost\json.hpp'))) {
        $Dependencies = Join-Path $Dependencies 'x64-windows'
    }
}
$Dependencies = (Resolve-Path -LiteralPath $Dependencies).Path
foreach ($file in @('include\boost\json.hpp','include\python3.12\Python.h','lib\libxml2.lib','lib\python312.lib')) {
    if (!(Test-Path -LiteralPath (Join-Path $Dependencies $file))) { throw "Dependency missing: $file" }
}
$log = Join-Path $PSScriptRoot 'build.log'
& $msbuild (Join-Path $PSScriptRoot 'SimulationEngine.sln') '/p:Platform=x64' "/p:Configuration=$Configuration" "/p:SimDependencies=$Dependencies" /m /nologo /verbosity:minimal /fl "/flp:logfile=$log;verbosity=normal"
if ($LASTEXITCODE -ne 0) { throw "Compilation failed; see $log" }
$output = Join-Path $PSScriptRoot "build\x64\$Configuration"
Get-ChildItem -LiteralPath (Join-Path $Dependencies 'bin') -Filter '*.dll' | Copy-Item -Destination $output
Write-Output "Built: $(Join-Path $output 'SimulationEngine.exe')"
Write-Output "Python plugins: pass --pyhome `"$(Join-Path $Dependencies 'tools\python3')`" and --plugin <directory>."
