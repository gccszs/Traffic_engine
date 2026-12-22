# Windows build

Run `./build.ps1` from PowerShell. The script discovers Visual Studio 2022
through `vswhere`, builds Release/x64, and copies dependency DLLs beside the EXE.
No global vcpkg integration is required.

Prerequisites:

- Visual Studio 2022 C++ tools (v143) and a Windows SDK.
- Run `./ci/install-dependencies.ps1` to install the pinned manifest, or pass
  `-Dependencies <directory>` for an existing x64 dependency installation.
- The current bundled dependency ABI is Boost 1.88 and CPython 3.12, not the
  Boost/Python versions described by the old README.

Output: `build/x64/Release/SimulationEngine.exe`. Detailed build output is in
`build.log`. Start with `SimulationEngine.exe --help`.
For console operation without Python plugins, use `--sid <id> --noplugin`.
Road/OD examples must be supplied separately before starting a simulation.
To enable plugins, pass `--pyhome` pointing to the dependency tree's
`tools/python3` directory and `--plugin` pointing to the plugin directory.

Only Release/x64 is currently supported by this restored build script.
Debug and Win32 configurations are legacy and have not been validated.
The original sources mix UTF-8 and CP936. The project marks known UTF-8
translation units explicitly, while keeping legacy source bytes unchanged.
Encoding and numeric-conversion warnings remain and should be addressed in a
separate, reviewed migration. Successful compilation alone does not validate
traffic behavior or real-time performance.

## Local traffic sandbox

From the Windows x64 release package, use Windows with Python 3.10 or newer and
the Microsoft Visual C++ x64 runtime. Extract the package, then double-click
`open-sandbox.cmd` to open the simulation workspace in the system browser after the
engine starts. If startup fails, the command window keeps the error visible.
The basic tkinter sandbox reaches the engine without an HTTP connection and is
available as `open-sandbox.cmd --desktop`. To start the browser service from
PowerShell, use `./start-sandbox.ps1` and open `http://127.0.0.1:8765/`. Use `-Port` to change the port or `-Python`
to specify the Python executable. The standalone command is
`python tools/sandbox_server.py`. A source checkout needs `./build.ps1` first.

For the offline Berlin Mitte pilot use
`python tools/sandbox_server.py --port 8768 --demo-berlin` and open
`http://127.0.0.1:8768/#berlin-import`. Omitting `--demo-berlin` preserves the
standard startup scenario. The import panel offers quick trial and optional
three-part review. It distinguishes map tags from schematic three-lane
geometry, generated lane connections, demo flow and demo signal timing.
This is a single bundled junction, not a general OSM junction compiler.
The fixture contains a small OpenStreetMap extract (© OpenStreetMap contributors,
ODbL). All four marked left approaches are retained. For an unmarked approach,
the default routes only newly generated vehicles straight, and an opt-in
routes 25% of future departures left without restarting or rerouting vehicles
already generated. The setting is not a statement of a real traffic restriction.

The structured roadnet compiler and sandbox loader detect collapsed straight
four-arm junctions and derive approach stop-line setbacks from the adjacent
carriageway widths. They preserve existing inset endpoints and skip ambiguous,
shared-baseline, curved, or short approaches. Results are listed in
`junction_repair` and in the sandbox, and the source file is never overwritten.
This does not invent signal phases, lane connections, or missing OSM geometry.

### Neighborhood import

Open **地图 → 框选街区**. On desktop, drag the divider at the right of the
map drawer to change its width. Pan and zoom the embedded map, then move or
resize the selection and choose **先预览与审核** or **框选并试跑**. The **旧金山 · 离线样例** button
automatically previews the bundled OpenStreetMap extract. Smaller selections
within that area also work offline.

OSM XML, OSM JSON and Overpass JSON can be uploaded directly, including TXT
files containing the same data. Use the roadnet file panel for structured
roadnet JSON and legacy engine XML (including XML in a TXT file). Legacy XML
uploads preview the geometry and require matching OD data for simulation. Install the
optional dependencies with `python -m pip install osmium Pillow scikit-image` for PBF and
PNG/JPEG/WebP screenshots. An OSC update can be chosen alongside the matching
base. Where both versions are available, the importer checks each version
increment. Each file can be up to 32 MiB. The same selection and preview
apply to online and local OSM data. The trial area is limited to 3 km on each
side and to the legacy engine's road and boundary counts.

The preview shows road direction, lane count, level, turns, signal sources,
and reasons an object or movement was excluded. Toggle the gate repair at the
same zoom to compare entry markings. New map previews allow unmarked left turns by
default, using the leftmost eligible motor vehicle lane. Clear the option to
disable inferred left turns. OSM restrictions and lane markings still apply.
Changing the option rebuilds the preview and can change the available exits.

The OSM editor defaults to **沿原路补全**. It follows a clipped way to the next
shared node or way endpoint. Beyond 150 metres or 128 outside points, the
verified entry or exit stays at the crop edge. The outside distance is excluded
from travel time. Unverified fragments cannot generate traffic. The screenshot
editor defaults to dropping fragments and keeping the central component.
Each boundary origin defaults to all reachable exits. Multiple selections
share one demand and rotate after each successful departure. Rebuild the native
engine with the importer to support multiple branches of the same turn class
and the `round_robin` allocation in `od.xml`.
**对照原图与中心线** overlays the retained centerlines and connection nodes on
the crop or original OSM geometry. Clear it to inspect the simulation lanes.
New neighborhood exports use a nominal 3.5 m lane width and preserve short
connectors. Older scenarios without a width keep their original drawing units.

For a screenshot, upload a PNG, JPEG or WebP, position the crop rectangle, and
choose **先预览与审核** or **框选并试跑**. Use a rendered street map with clearly differentiated
road fills. Automatic extraction removes small label gaps, thins the street
mask to a skeleton, walks its branches and simplifies the resulting curves.
It assumes planar, two-way traffic with one lane per direction and one metre
per preview pixel (longest side capped at 1440 pixels). This scale is an
assumption. Use OSM data for metric geometry and tagged driving restrictions.
Clear **自动连接平面路口** to review direction, levels and connections manually
for maps with bridges or ramps. Actual lane rules, traffic volumes and signal
timings need a separate data source.

`python tests/roadnet/test_neighborhood.py --native` checks three crops of a
street map rendered from the bundled Duboce extract. Precision and recall
measure centerline pixels within three pixels of the corresponding vector
geometry in both directions. The tests also compare shortest path lengths
on a curved block and run the imported scenarios with the Windows engine.
These checks do not establish accuracy on satellite imagery or other map styles.

The sandbox compiles directed links and explicit lane movements into
`road.xml` and `od.xml`. The engine routes over those movements and uses the
original lane-following logic. Imported signal approaches rotate through an
8-second green, 2-second yellow and 2-second all-red trial schedule. At each
imported junction, vehicles enter one at a time. These trial values are
documented in the import preview.

Run the fixture and provenance checks with
`python tests/roadnet/test_neighborhood.py`. With the Release/x64 engine built,
add `--native` to verify vehicle trajectories and signals across the seven
Duboce / Valencia intersections. The frozen extract is licensed under ODbL
and credited to OpenStreetMap contributors.

### Controls and observation

The straight road loads paused. The four-arm junction, two-junction corridor,
metered ramp, and connected ramp–urban network are available from the scenario picker. Advance one step to
initialize controllers and editable origins. Pause before requesting a phase or
editing demand. The interface exposes the actual engine receipt and subsequent
state. Drag or zoom inside the map to inspect vehicles and signals.

The browser reads `GET /api/state` and sends JSON actions to `POST /api/command`.
Stopping releases the engine process. Loading a scene starts it at step zero.
Seeds reproduce builtin randomness with the same executable, scene and controls.
The page renders engine cell centers and signal approach coordinates over XML
baselines. Playback rate is a target in steps per wall-clock second. Throughput
is measured over up to 60 simulation steps. Queue counts stationary vehicles in
the last 60 cells of a link. Parking delay is cumulative stopped-vehicle steps.
Offline HTML plays without an engine or network. It contains up to 180 recent
frames (241 for the coach comparison), subject to a 60,000 vehicle-sample
budget. The local replay library saves runs from the first advance, including
step zero. Export JSONL for a full recording. The default Windows directory is
`%LOCALAPPDATA%/SimEngPI/replays`. Use `--replay-dir` to change it. Delete old
runs from the library to free database space for reuse. The live service
binds to loopback by default. See the [Chinese manual](docs/rebuild/system-manual.md).

The built-in fixed, actuated and pressure strategies are local. After an
adaptive takeover, selecting fixed uses a cyclic schedule through the safety
controller at that junction. Reload the scenario for the original fixed plan.
For live Jev selection, start with `-Jev` and an authorized `TYPESAFE_API_KEY`,
then select Jev. The provider receives phase-level simulation metrics and falls
back to local pressure on late, invalid or stale replies.

The experiment assistant accepts an OpenAI-compatible Chat Completions endpoint,
model name and key. Configuration entered in the workspace lasts until restart.
The assistant produces an editable experiment and roadnet draft. Preparing a
confirmed variant and seed starts a paused engine. Run or step advances it up to
the configured duration. The observations endpoint exports available metrics,
vehicle trajectories or signal states by step range and object. See
`docs/rebuild/release-goal.md` for the full first-release acceptance criteria.

## Docker Desktop preview

From a command prompt where `docker version` lists the server, run
`deploy-docker.cmd` with Docker Desktop set to Linux x64 containers. The script
stages the x64 VC143 redistributable libraries from the local Visual Studio installation.
The image runs the existing Windows x64 executable through Wine. The Docker build
loads the straight-road scenario and advances it by one step before exporting the image.
Docker publishes the web port at `http://127.0.0.1:8766/`.
The script checks the page and advances the real engine by one step before
reporting startup success. Inspect runtime output with
`docker logs simengpi-sandbox-wine-8766`. This container path is experimental.

## Experiments and release

```powershell
python tools/run_experiment.py --scenario corridor --steps 600 --replay build/verification/corridor-replay.html
python tools/run_experiment.py --scenario ramp --steps 600 --output build/verification/ramp-experiment.json
python tools/run_experiment.py --scenario mixed --steps 600 --output build/verification/mixed-experiment.json
python tools/compare_sumo.py
```

Run `compare_sumo.py --sumo-bin <bin-directory>` if SUMO tools are outside PATH.
The comparison uses the same one-link geometry and planned entry times and
reports matched trip durations. Missing `sumo` or `netconvert` gives a distinct
`unavailable` report and exit code 2. Run `./ci/verify-release.ps1 -Dependencies ./vcpkg_installed/x64-windows` to produce a verified ZIP. The package includes test and experiment
evidence and per-file SHA-256 checksums. Experiment latencies include local
process and adapter work, with browser refresh and external network time outside
the measurement.

## Verification

After a build, run `./verify.ps1`. It compiles and runs the isolated numeric and routing
regressions, executes runtime boundary and structured control tests, and runs the actual engine through
the basic road scenario. It discovers the C++ toolchain using `vswhere` and
accepts `-Python <python-executable>` when a specific Python installation is needed.
The script does not rebuild the engine; run `build.ps1` after source changes.
It also validates the roadnet compiler, compiles the checked-in JSON fixture,
and exercises that generated road/OD XML in the real engine.
Decision-provider unit tests use mocked HTTP responses; passing these tests does
not establish that a cloud provider was called or met any latency/accuracy target.
The MCP checks exercise the local stdio server and actual engine without paid APIs.
Signal-controller regressions compile actual controller/phase function bodies
against an isolated fixture, including clearance and minimum-green behavior.
The real-engine signal integration additionally runs a four-arm intersection,
checks yellow/all-red/green transitions, and rejects premature phase changes.
The sandbox HTTP handler regression uses both shipped scenarios and the real
executable. To exercise the socket as well, run
`./verify.ps1 -SandboxTcp` on a host that allows loopback TCP. The native-profile
regression covers compiled junction, corridor, ramp, and mixed fixtures, including
same-seed reproducibility and vehicle counts over 1,200 steps.

Use `./verify.ps1 -WebSocket` to additionally run localhost WebSocket integration.
This requires the selected Python environment to have `websockets >= 12` and to
permit binding a localhost socket. The default marks this check SKIPPED. If
explicitly enabled, missing dependencies or network restrictions fail the check;
they are never reported as a pass.

Per-check logs and a JSON report (including executable SHA-256) are written under
`build/verification/`. Debug/Win32 and real-time performance remain outside these
regressions. Release builds retain object debug information using `/Z7`, disable
linker PDB generation to avoid a local PDB server failure, and emit a linker map
alongside the executable.
## 车辆摆放与现实路段

仿真暂停时，拖动道路上的车辆至空闲车道。引擎使用实际车道元胞匹配落点，
保持原目的地，在跨路段时重新计算路线。车辆从静止开始继续运动。
路外、路口内部、占用位置和无法继续到原目的地的落点会被拒绝。离线回放为只读。

在“导入路网”中粘贴 OpenStreetMap 链接或西、南、东、北四边的经纬度，
截取并预览后选择一条路段，并点击“载入沙盘”。现阶段仅用真实线形建立
一个单向单车道场景，不重建整个选区的路口、车道数量和信号。
导入记录保存选区、OSM 道路 ID、方向、限速和仿真假设。
