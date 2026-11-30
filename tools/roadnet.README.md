# Roadnet 1.0: deterministic compiler foundation

This is a restricted, executable specification, not a general map importer. An AI can propose JSON; this tool validates the proposal and emits the legacy XML format. No network/model calls are made.

## Junction and ramp profiles

`legacy-f-cardinal-v1` accepts a single four-arm junction or two directly connected
four-arm junctions. Each physical road has one directed edge in each direction,
with three lanes and cardinal axes. `legacy-f-metered-ramp-v1` accepts a T node
with east, west, and southwest approaches. Its positive demand uses the shared
eastbound exit. The ramp profile uses intersection cells and signal timing for
metered merging. It does not have a calibrated gap-acceptance or weaving model.
`legacy-f-mixed-v1` connects one such ramp to a four-arm urban junction directly east of it.

Coordinates are integer local metres. Directed edges are 200–2,000 m, rates are
0–60 vehicles/min, and every boundary entrance supplies one exit and demand rate.
The compiler rejects U-turn demand, overlapping or unconnected crossing links,
unsupported junctions, and missing reverse directions. It derives lane movement
availability from the legacy topology, emits a fixed phase plan, and records
incoming edge IDs and movement labels for phase slots in the manifest.

Run `python tools/roadnet.py tests/roadnet/corridor.json --output build/scenarios/corridor`
or substitute `junction.json` or `ramp.json`. To convert a supplied WGS84 candidate
with pyproj/PROJ, use `python tools/project_roadnet.py INPUT --anchor LONGITUDE LATITUDE --output LOCAL.json`.
Set its input `coordinates` to `crs=EPSG:4326`, `unit=degree`, `x_axis=longitude`,
`y_axis=latitude`, and supply node `x` and `y` values in that order. The utility
projects points within 3 km of the anchor, rounds to engine metres and validates
the resulting geometry. Arbitrary geographic road features can fail these profiles.

## Supported profile

`legacy-f-straight-v1` supports exactly two boundary nodes and one eastbound, horizontal, single-lane directed road. No curves, intersections, signal controllers, reverse direction, lane changes, geographic projection or real-world road inference is implemented. Unsupported features fail explicitly; unknown fields fail rather than being silently ignored.

The runtime must use the current F model configuration: Meter_Per_Cell=1, Pixel_Per_Cell=1, and integer simulation steps interpreted as seconds. The tool does not inspect an arbitrary executable to verify that configuration. This is a coordinate/unit mapping contract, not proof of calibrated physical accuracy.

## Required JSON fields

|Field|Contract|
|---|---|
|schema_version|String `1.0`|
|profile|String `legacy-f-straight-v1`|
|coordinates|Exactly crs=`local_cartesian`, unit=`m`, x_axis=`east`, y_axis=`north`|
|nodes|Two objects: id, kind=`boundary`, x, y. IDs match `[A-Za-z][A-Za-z0-9_-]{0,63}`; unique in node namespace. Finite coordinates between -100000 and 100000 metres.|
|edges|One object: id, source, target, direction=`source_to_target`, lanes=1, length_m, speed_mps. References must resolve to distinct nodes. Target must be east of source at the same y.|
|length_m|Integer 200..4000, equal to endpoint distance within 1e-6 metres; below legacy 5000-cell allocation.|
|speed_mps|Integer 1..40; encoded as legacy Limited_Speed under the F configuration.|
|demands|One object: origin_edge, destination_edge, vehicles_per_minute. Both references identify the supported edge. Integer rate 1..120. This is a stochastic uniform arrival distribution, not deterministic exact counts.|

Booleans are rejected as numbers. Duplicate keys, NaN and Infinity in JSON fail. Length and speed are intentionally restricted to values the legacy integer parser represents without silent rounding.

## Output

- `road.xml`: boundary nodes, baseline and one directed Link.
- `od.xml`: uniform arrivals and destination at the end of the same Link; no controllers.
- `manifest.json`: ID mapping, source coordinate translation, runtime requirements and limitations.

Legacy IDs are generated as contiguous array indices. Input coordinates are translated so the source is `(0,0)`; adding the manifest translation recovers the local source frame. No rotation, scaling or CRS transformation occurs. Validation completes before an output directory is created; filesystem I/O failure is still possible and multi-file output is not an atomic transaction.

## Commands (from project root)

```powershell
python tools/roadnet.py tests/roadnet/basic.json
python tools/roadnet.py tests/roadnet/basic.json --output tests/roadnet/generated
python tests/roadnet/test_roadnet.py
python tests/roadnet/run_engine.py --exe D:\engine_repair\SimEngPI\build\x64\Release\SimulationEngine.exe
```

The engine integration check verifies 200 contiguous completed steps, at least one identical vehicle ID generated/moving/exiting, and clean process shutdown. It does not test generic junctions, traffic calibration or the correctness of map facts inferred by an AI.

## Observed validation

2026-11-20: four unittest groups (including 25 invalid-structure/value subcases) passed. Generated XML ran in the real Release/x64 executable for 200 contiguous steps: generated 97, moved 97, exited 74, exit 0. Vehicle counts vary with stochastic arrivals.
