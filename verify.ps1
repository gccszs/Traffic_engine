param(
    [string]$Python,
    [string]$Dependencies,
    [switch]$WebSocket,
    [switch]$SandboxTcp
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
if (!$Dependencies) {
    $Dependencies = Join-Path $root 'vcpkg_installed\x64-windows'
    if (!(Test-Path -LiteralPath (Join-Path $Dependencies 'tools\python3\Lib\encodings'))) {
        $Dependencies = Join-Path $Dependencies 'x64-windows'
    }
}
$pyHome = (Resolve-Path -LiteralPath (Join-Path $Dependencies 'tools\python3')).Path
$exe = Join-Path $root 'build\x64\Release\SimulationEngine.exe'
if (!(Test-Path -LiteralPath $exe)) { throw 'Build the engine with ./build.ps1 first.' }
if (!$Python) {
    $command = Get-Command python -ErrorAction SilentlyContinue
    if ($command) { $Python = $command.Source }
    else { $Python = Join-Path $pyHome 'python.exe' }
}
$Python = (Get-Command $Python -ErrorAction Stop).Source
$previousVcvars = $env:VCVARS64
$previousPyHome = $env:SIMENGPI_TEST_PYHOME
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (!(Test-Path -LiteralPath $vswhere)) { throw 'Visual Studio Installer / vswhere was not found.' }
$vcvars = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -find 'VC\Auxiliary\Build\vcvars64.bat' | Select-Object -First 1
if (!$vcvars) { throw 'Visual Studio C++ x64 tools were not found.' }
$env:VCVARS64 = $vcvars
$env:SIMENGPI_TEST_PYHOME = $pyHome
$results = [System.Collections.Generic.List[object]]::new()
$logs = Join-Path $root 'build\verification'
New-Item -ItemType Directory -Path $logs -Force | Out-Null
function Invoke-Check([string]$Name, [string[]]$Arguments) {
    Write-Host "Running $Name"
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $log = Join-Path $logs "$Name.log"
    try {
        & $Python @Arguments *> $log
        $code = $LASTEXITCODE
        $status = if ($code -eq 0) { 'PASS' } else { 'FAIL' }
        $results.Add([pscustomobject]@{Name=$Name; Status=$status; ExitCode=$code; Seconds=$timer.Elapsed.TotalSeconds; Log=$log})
    } catch {
        $_ | Out-String | Add-Content -LiteralPath $log
        $results.Add([pscustomobject]@{Name=$Name; Status='FAIL'; ExitCode=$null; Seconds=$timer.Elapsed.TotalSeconds; Log=$log})
    }
    Get-Content -LiteralPath $log -Tail 8 | Write-Host
}
Push-Location $root
try {
    Invoke-Check 'numeric' @((Join-Path $root 'tests\core\run_numeric_tests.py'))
    Invoke-Check 'paths' @((Join-Path $root 'tests\core\run_path_tests.py'))
    Invoke-Check 'signals' @((Join-Path $root 'tests\signals\run_signal_tests.py'))
    Invoke-Check 'signal-integration' @((Join-Path $root 'tests\signals\run_signal_integration.py'), '--exe', $exe)
    Invoke-Check 'runtime' @((Join-Path $root 'tests\runtime\test_runtime.py'))
    Invoke-Check 'plugin-spawn' @((Join-Path $root 'tests\runtime\test_plugin_spawn.py'))
    Invoke-Check 'plugin-following' @((Join-Path $root 'tests\runtime\test_plugin_following.py'))
    Invoke-Check 'plugin-lane-change' @((Join-Path $root 'tests\runtime\test_plugin_lane_change.py'))
    Invoke-Check 'controls' @((Join-Path $root 'tests\runtime\test_controls.py'))
    Invoke-Check 'decision-provider' @('-m', 'unittest', 'discover', '-s', (Join-Path $root 'tests\decision'), '-p', 'test_*.py')
    Invoke-Check 'roadnet-compile' @((Join-Path $root 'tools\roadnet.py'), (Join-Path $root 'tests\roadnet\basic.json'), '--output', (Join-Path $root 'tests\roadnet\generated'))
    Invoke-Check 'mcp' @((Join-Path $root 'tests\ai\test_mcp.py'))
    Invoke-Check 'mcp-protocol' @((Join-Path $root 'tests\ai\test_protocol.py'))
    Invoke-Check 'ai-lab' @((Join-Path $root 'tests\ai\test_ai_lab.py'))
    Invoke-Check 'basic-road' @((Join-Path $root 'tests\scenarios\basic\run_basic.py'), '--exe', $exe)
    Invoke-Check 'roadnet-unit' @((Join-Path $root 'tests\roadnet\test_roadnet.py'))
    Invoke-Check 'neighborhood-import' @((Join-Path $root 'tests\roadnet\test_neighborhood.py'), '--native')
    Invoke-Check 'legacy-roadnet' @((Join-Path $root 'tests\roadnet\test_legacy_roadnet.py'))
    Invoke-Check 'native-profiles' @((Join-Path $root 'tests\roadnet\test_profiles.py'))
    Invoke-Check 'roadnet-engine' @((Join-Path $root 'tests\roadnet\run_engine.py'), '--exe', $exe)
    Invoke-Check 'network-capacity' @((Join-Path $root 'tests\runtime\test_network_capacity.py'))
    Invoke-Check 'issue-24-p1' @((Join-Path $root 'tests\runtime\test_issue24_p1.py'))
    Invoke-Check 'issue-24-p2' @((Join-Path $root 'tests\runtime\test_issue24_p2.py'))
    Invoke-Check 'sandbox-http-handler' @((Join-Path $root 'tests\runtime\test_sandbox.py'))
    if ($SandboxTcp) {
        Invoke-Check 'sandbox-tcp' @((Join-Path $root 'tests\runtime\test_sandbox.py'), '--tcp')
    } else {
        $results.Add([pscustomobject]@{Name='sandbox-tcp'; Status='SKIPPED'; ExitCode=$null; Seconds=0; Log=$null})
    }
    if ($WebSocket) {
        # Requires websockets >= 12 and permission to bind a localhost socket.
        # Network restrictions remain failures, never converted into a passing check.
        Invoke-Check 'websocket' @((Join-Path $root 'tests\runtime\test_websocket.py'), $exe)
    } else {
        $results.Add([pscustomobject]@{Name='websocket'; Status='SKIPPED'; ExitCode=$null; Seconds=0; Log=$null})
    }
} finally {
    Pop-Location
    $env:VCVARS64 = $previousVcvars
    $env:SIMENGPI_TEST_PYHOME = $previousPyHome
    $report = [ordered]@{
        TimestampUtc=[DateTime]::UtcNow.ToString('o')
        Executable=$exe
        ExecutableSha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
        Python=$Python
        Checks=@($results.ToArray())
    }
    $report | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 (Join-Path $logs 'results.json')
    $results | Format-Table Name,Status,ExitCode,Seconds -AutoSize | Out-Host
}
if (@($results | Where-Object Status -eq 'FAIL').Count) { throw "Verification failed; inspect $logs" }
Write-Output "Required checks passed. Results: $(Join-Path $logs 'results.json')"
