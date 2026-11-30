@echo off
setlocal
pushd "%~dp0" || exit /b 1
if /i "%~1"=="--stage-runtime" (call :stage_runtime) else (call :deploy)
set "deploy_exit=%errorlevel%"
popd
exit /b %deploy_exit%

:deploy
set "sandbox_container=simengpi-sandbox-wine-8766"
set "sandbox_image=simengpi-sandbox:local"
set "sandbox_url=http://127.0.0.1:8766"
docker info --format "Docker server: {{.OSType}}/{{.Architecture}}" || exit /b 1
if not exist "build\x64\Release\SimulationEngine.exe" (
    echo Missing Windows x64 engine. Build the project first.
    exit /b 1
)
docker container inspect %sandbox_container% >nul 2>&1
if not errorlevel 1 (
    echo Container %sandbox_container% already exists. Inspect it with docker logs %sandbox_container%.
    exit /b 1
)
call :stage_runtime || exit /b 1
docker build --progress=plain --platform linux/amd64 --tag %sandbox_image% . || exit /b 1
docker run --detach --init --name %sandbox_container% --publish 127.0.0.1:8766:8765 %sandbox_image% python tools/sandbox_server.py --container --public-port 8766 || exit /b 1

echo Waiting for the sandbox to start...
for /l %%a in (1,1,60) do (
    for /f %%s in ('docker inspect --format "{{.State.Status}}/{{.State.Health.Status}}" %sandbox_container%') do (
        if "%%s"=="running/healthy" goto :verify
        if "%%s"=="running/unhealthy" goto :startup_failed
        if "%%s"=="exited/unhealthy" goto :startup_failed
        if "%%s"=="exited/starting" goto :startup_failed
    )
    powershell.exe -NoProfile -NonInteractive -Command "Start-Sleep -Seconds 2" || exit /b 1
)

:startup_failed
docker logs --tail 80 %sandbox_container%
echo Sandbox did not become healthy.
exit /b 1

:verify
curl.exe --noproxy "*" --fail --silent --show-error --max-time 8 --output NUL "%sandbox_url%/" || exit /b 1
curl.exe --noproxy "*" --fail --silent --show-error --max-time 15 --output NUL --header "Content-Type: application/json" --data "{\"action\":\"step\",\"count\":1}" "%sandbox_url%/api/command" || exit /b 1
docker exec %sandbox_container% python -c "import json, urllib.request; state = json.load(urllib.request.urlopen('http://127.0.0.1:8765/api/state', timeout=3)); assert state['state']['step'] == 1" || exit /b 1
echo Sandbox ready at %sandbox_url%/ ^(real engine advanced to step 1^).
exit /b 0

:stage_runtime
set "sandbox_crt="
pushd "%ProgramFiles(x86)%\Microsoft Visual Studio\Installer" || exit /b 1
for /f "delims=" %%p in ('vswhere.exe -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do (
    for /d %%r in ("%%p\VC\Redist\MSVC\14.*") do (
        if exist "%%r\x64\Microsoft.VC143.CRT\msvcp140.dll" set "sandbox_crt=%%r\x64\Microsoft.VC143.CRT"
    )
)
popd
if not defined sandbox_crt (
    echo Visual Studio VC143 x64 redistributable files were not found.
    exit /b 1
)
if not exist "build\docker-msvc\" (
    mkdir "build\docker-msvc" || exit /b 1
)
for %%d in (msvcp140.dll msvcp140_codecvt_ids.dll vcruntime140.dll vcruntime140_1.dll) do (
    copy /y "%sandbox_crt%\%%d" "build\docker-msvc\%%d" >nul || exit /b 1
)
exit /b 0
