FROM python:3.12-slim-bookworm

RUN pip install --no-cache-dir osmium==4.3.2 Pillow==12.2.0 scikit-image==0.25.2

RUN apt-get update \
    && apt-get install -y --no-install-recommends wine64 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 sandbox

ENV SIMENGPI_WINE=/usr/lib/wine/wine64 \
    WINEPREFIX=/home/sandbox/.wine \
    WINEARCH=win64 \
    WINEDEBUG=-all,err+module \
    WINEDLLOVERRIDES=mscoree,mshtml=d;msvcp140,msvcp140_codecvt_ids,vcruntime140,vcruntime140_1=n,b \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY --chown=sandbox:sandbox build/x64/Release/SimulationEngine.exe build/x64/Release/*.dll build/x64/Release/
COPY --chown=sandbox:sandbox build/docker-msvc/*.dll build/x64/Release/
COPY --chown=sandbox:sandbox tools/*.py tools/
COPY --chown=sandbox:sandbox tools/berlin_junction.json tools/
COPY --chown=sandbox:sandbox tools/sandbox tools/sandbox
COPY --chown=sandbox:sandbox tools/legacy_presets tools/legacy_presets
COPY --chown=sandbox:sandbox tests/scenarios/basic/road.xml tests/scenarios/basic/od.xml tests/scenarios/basic/
COPY --chown=sandbox:sandbox tests/signals/scenario/road.xml tests/signals/scenario/od.xml tests/signals/scenario/
COPY --chown=sandbox:sandbox tests/roadnet/*.json tests/roadnet/
RUN chown sandbox:sandbox /app/build

USER sandbox
RUN echo 'Checking Wine startup with Windows cmd.exe' \
    && timeout 45 "$SIMENGPI_WINE" cmd.exe /c ver </dev/null \
    && echo 'Checking simulation engine state and step over stdin/stdout' \
    && PYTHONPATH=tools python -c \
    'from engine_client import EngineClient; engine = EngineClient("build/x64/Release/SimulationEngine.exe", "tests/scenarios/basic", timeout=60, seed=1); assert engine.get_state()["step"] == 0; assert engine.step(1)["step"] == 1; engine.close(); print("Wine engine smoke test passed: step 1")' \
    && timeout 20 /usr/lib/wine/wineserver64 -w \
    && rm -rf /home/sandbox/.wine
EXPOSE 8765
HEALTHCHECK --interval=5s --timeout=3s --start-period=75s --retries=4 \
  CMD ["python", "-c", "import json, urllib.request; state = json.load(urllib.request.urlopen('http://127.0.0.1:8765/api/state', timeout=2)); assert state['state'] is not None and state['mode'] in ('paused', 'running')"]
CMD ["python", "tools/sandbox_server.py", "--container"]
