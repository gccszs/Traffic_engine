$ErrorActionPreference = 'Stop'
$image = 'simengpi-sandbox:local'
$container = 'simengpi-sandbox-wine-8766'
$url = 'http://127.0.0.1:8766'

$daemon = docker info --format '{{.OSType}}/{{.Architecture}}'
if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop is not reachable from this PowerShell session.' }
if ($daemon -notin @('linux/x86_64', 'linux/amd64')) { throw "The image requires a Linux x64 Docker daemon. Found $daemon." }

$existing = docker container ls -aq --filter "name=^/$container$"
if ($LASTEXITCODE -ne 0) { throw 'Could not list Docker containers.' }
if ($existing) { throw "A container named $container already exists. Inspect it with docker logs $container." }
if (!(Test-Path -LiteralPath (Join-Path $PSScriptRoot 'build/x64/Release/SimulationEngine.exe'))) {
    throw 'The Windows x64 engine is missing. Run build.ps1 first or use the extracted Windows preview.'
}

& (Join-Path $PSScriptRoot 'deploy-docker.cmd') --stage-runtime
if ($LASTEXITCODE -ne 0) { throw 'Could not stage the Visual Studio VC143 x64 runtime.' }
docker build --progress=plain --platform linux/amd64 --tag $image $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'Docker image build failed. See the build output above.' }
docker run --detach --init --name $container --publish 127.0.0.1:8766:8765 $image python tools/sandbox_server.py --container --public-port 8766
if ($LASTEXITCODE -ne 0) { throw 'Container startup failed. See the Docker error above.' }

$deadline = [DateTime]::UtcNow.AddMinutes(2)
do {
    $state = docker inspect --format '{{.State.Status}}/{{.State.Health.Status}}' $container
    if ($LASTEXITCODE -ne 0 -or $state -notlike 'running/*') { break }
    if ($state -eq 'running/healthy') {
        $homePage = Invoke-WebRequest -UseBasicParsing -Uri "$url/" -TimeoutSec 8
        $before = Invoke-RestMethod -Uri "$url/api/state" -TimeoutSec 8
        if ($homePage.StatusCode -ne 200 -or $before.state.step -ne 0) { throw 'Sandbox homepage or initial engine state failed verification.' }
        $after = Invoke-RestMethod -Uri "$url/api/command" -Method Post -ContentType 'application/json' `
            -Body '{"action":"step","count":1}' -TimeoutSec 15
        if ($after.state.step -ne 1) { throw 'The engine did not advance to step 1.' }
        Write-Output "Sandbox ready at $url/ (real engine advanced to step 1)."
        return
    }
    if ($state -eq 'running/unhealthy') { break }
    Start-Sleep -Seconds 2
} while ([DateTime]::UtcNow -lt $deadline)

docker logs --tail 80 $container
throw "Sandbox failed to become healthy. Docker state: $state"
