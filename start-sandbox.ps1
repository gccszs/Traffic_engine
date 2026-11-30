param(
    [ValidateRange(0, 65535)][int]$Port = 8765,
    [string]$Python = 'python',
    [switch]$Jev
)
$ErrorActionPreference = 'Stop'
$arguments = @((Join-Path $PSScriptRoot 'tools\sandbox_server.py'), '--port', $Port)
if ($Jev) { $arguments += '--jev' }
& $Python @arguments
exit $LASTEXITCODE
