# Structured control API

Transport: existing WebSocket client connection or one JSON command per stdin line.
Envelope: {"type":"eng","ope":"getstate","data":{}}.
Responses use the existing frontend envelope; result payload is in data.

| Operation | data | Result |
|---|---|---|
| getstate | Offset (default 0), Limit (1..1000, default 100) | state: step, version, paused, at_step_boundary, moving_model, following_model, lane_change_model, units, pending_commands, active_vehicles, offset, vehicles |
| setlanechange | Model A or M, ExpectedStep | command_applied with lane_change_model at a paused step boundary |
| step | Count (positive integer) | step_ok; advances Count complete steps and pauses at the target |
| setfollowing | Model: G or D; optional ExpectedStep | command_queued then command_applied with command_id, effective_step, model, version |

For explicit road layouts, `getstate.exits_by_link` maps destination link IDs
(string keys) to cumulative vehicle departures in the current simulation.
A stopped vehicle may report `junction_wait` as `boundary_queue`,
`downstream` or `conflict`. The field is absent when there is no recorded
junction hold. Signal colors remain available through `getsignals`.

Examples:

```json
{"type":"eng","ope":"step","data":{"Count":10}}
{"type":"eng","ope":"getstate","data":{"Offset":0,"Limit":100}}
{"type":"eng","ope":"setfollowing","data":{"Model":"D","ExpectedStep":10}}
```

setfollowing rejects non-F moving mode and active following-plugin takeover, because builtin selection would otherwise not control vehicle dynamics.

G selects the repaired legacy Gipps implementation. Retired variant codes are rejected. D uses the standard IDM acceleration equation with a one-step integration and discrete cell positions. N is rejected because the old engine does not implement a complete Newell runtime path.

Model commands are serialized with vehicle updates, bounded to 128 pending commands and applied at complete step boundaries. If paused mid-interactive-step, a queued command waits until that step completes after resume. A receipt is acceptance, not execution; consumers must wait for command_applied. The reported effective_step is the simulation-step boundary at which the configuration changed. Multiple commands can apply at the same boundary; later commands override earlier ones before vehicle dynamics run, so an applied receipt does not guarantee any vehicle used that intermediate configuration. Position, velocity and route state are retained; model-specific hidden state migration for arbitrary plugins is not implemented.

version is the model configuration revision, not a per-frame state revision. ExpectedStep checks freshness at acceptance only. Model command IDs are session-local; client request deduplication and authentication are not implemented. Two separately fetched snapshot pages can refer to different running states; pause the engine to obtain a coherent paginated view. Location fields use existing internal link/lane/cell identifiers, with cross fields for vehicles in intersections; raw speed is in cells per step. When calibrated, use `speed_mps` and the per-frame `units` object. Road and intersection cells can have different lengths.

Vehicle snapshots also expose `x` and `y` when the vehicle has a valid road or
junction cell center. These are engine drawing coordinates, in the same frame as
the scenario road geometry.

`getstate` also returns `seed`, `generated_vehicles`, `exited_vehicles`, and
`editable_origins`. A road vehicle can report `remaining_cells`. The `setdemand`
operation takes `LinkID`, `VehiclesPerMinute` (integer 0–60) and `ExpectedStep`.
It acts synchronously at that paused boundary and returns `command_applied`
with `effective_step`. It resets the origin's release schedule and uses a uniform
arrival distribution for future vehicles. A rate of zero suspends that origin.

step requires a complete boundary and valid road/OD inputs. It changes execution to STEP mode and replaces the previous maximum step target. It does not reset the simulation. Existing pause/exit remain available. Unsupported commands and invalid arguments return command_err. Queue and query interfaces do not call any remote AI service; a future DecisionProvider can use these typed actions with deadlines and version constraints.

Full-step computation holds the state lock. There is no hard real-time deadline guarantee.
The [system manual](docs/rebuild/system-manual.md) covers the signal and MCP adapters,
HTTP actions, demand schedules and local replay library. Recordings are read-only.
They cannot restore a live native process.

## Signal controls

```json
{"type":"eng","ope":"getsignals","data":{}}
{"type":"eng","ope":"requestphase","data":{"CrossID":0,"PhaseID":0,"ExpectedStep":10}}
```

getsignals returns step/version and controllers with current/target phase, transition stage, minimum timing values, earliest switch time, available phase actions and actual phase colors. Empty networks return an empty list. The values refer to legacy integer simulation time, not wall-clock milliseconds.

requestphase uses a separate bounded queue (128); only complete-step boundaries apply requests. It returns command_queued then command_applied or command_rejected with the same command_id. Applied means the controller accepted the target/transition schedule; it does not mean the target already has green. Query getsignals after advancing to observe yellow, all-red and green. ExpectedStep checks acceptance freshness only. Legacy model changes and signal requests have separate queues; no cross-queue total ordering is guaranteed.

The controller enforces conservative fixed timing (minimum green 5, yellow 3, minimum all-red 2 simulation seconds) and rejects unsupported movement combinations. This is a restricted controller foundation, not a calibrated real-world signal plan or proven generic junction conflict checker. Yellow/non-green approaches are conservatively treated as stopping conditions. A future road-specific configuration must derive clearance timing and phase legality from validated geometry/movements. No real street signal actuation is performed.

If the intersection is still occupied after minimum all-red, clearing continues. earliest_switch_time=-1 means the actual clearance completion is unknown. Minimum green starts at actual clearance, not the originally planned time.

The `phases[].approaches` array gives the engine's input link and lane IDs,
stop-line drawing coordinates, and associated exit link ID when available.

## Local sandbox and map API

The local service exposes `GET /api/state`, `GET /api/events?after=ID`,
`GET /api/replay.html` and `POST /api/command`. The event feed keeps the most
recent 128 events and reports `reset` when it can no longer fulfill the cursor.
New neighborhood previews and automatically connected screenshot imports default
to `allow_left: true`. This permits inferred left turns from the leftmost
eligible motor vehicle lane. Explicit OSM restrictions and lane markings
take precedence. Pass `false` to disable inferred left turns. Updating a preview
by ID without this field retains its previous setting.

`load` accepts a `scenario` (`straight`, `junction`, `corridor`, `ramp` or `mixed`) and
optional `seed`. Examples of other actions include `run`, `pause`, `stop`, `step` (`count`),
`rate` (`rate`), `model` (`model`), `lane_model` (`model`, `run_id`), `policy` (`policy`), `phase` (`cross_id`,
`phase_id`, `expected_step`) and `demand` (`link_id`, `vehicles_per_minute`,
`expected_step`).

`POST /api/v1/map-jobs` accepts an object with at least one of `region`, `source`,
`prompt`, or `candidate`. The first three preserve submitted text. The compiler
validates an explicit roadnet JSON `candidate`. The response includes `job_id`,
`status`, `candidate`, `provenance`, `issues`, and artifact URLs. Jobs are durable
under `build/map-jobs` and can be read through `GET /api/v1/map-jobs/{job_id}`.
Statuses are `compiled`, `invalid`, and `not_configured`. The last applies to
generation-only requests. A compiled job can be run using `POST /api/command`
with `{"action":"load_job","job_id":"…","seed":723}`.

## Lane changing

Send `setlanechange` with `{"Model":"M","ExpectedStep":10}` at a paused complete boundary.
The receipt includes `lane_change_model`, `effective_step` and `version`. Model A uses
the existing route-driven rule. M evaluates the [MOBIL safety and incentive criteria](https://traffic-simulation.de/info/info_MOBIL.html)
using the selected following model. The sandbox serializes changes between steps.
Longitudinal and lateral selections are independent. The fixed coach comparison locks both.

This discrete adaptation uses one-second updates, a 2 m clearance, a 4 m/s² braking threshold,
politeness 0.3 and an incentive threshold of 0.2 m/s². Route-required changes add urgency
but retain gap and braking checks. Voluntary changes require a route-compatible adjacent
lane and a four-step cooldown. These parameters are simulation defaults without field calibration.

The selector names A **加速度自适应换道**. E uses the MOBIL safety checks with zero politeness.
H requires at least one second of front and rear clearance. For voluntary changes H also
requires over 5 m more space ahead, with the comparison capped at 250 m.

## Local formulas in the sandbox

Pause the run and open **设置 → 上传本地算法与参数**. Each row offers a UTF-8 Python
example. The local HTTP endpoint `POST /api/command` accepts `action="formula"`,
`kind`, `source`, `run_id` and `expected_step`. Selecting a built-in restores it.
Loading another scenario resets all three selections.

The source limit is 4096 bytes. Define up to 16 numeric constants, then a function
with exactly one return expression. Allowed expressions include arithmetic with
`+ - * /`, single comparisons, conditional expressions, binary `min` and `max`,
and unary `abs`. The parser limits depth to 12 and expression nodes to 64.
Imports, loops, attribute access, indexing and other calls are rejected. The
source is never executed as a Python script. Invalid arithmetic falls back to
the default green time, Gipps speed or MOBIL score for that decision.

| Function signature | Result |
| --- | --- |
| `signal(phase, green, approaches, cross_id, step, queue)` | Green time in seconds, rounded and clamped to 5–300. Imported signals sample queues once per cycle. Other controllable signals check the active phase at eligible steps. |
| `following(speed, gap, leader_speed, limit)` | Speed in engine cells per step, bounded by zero, the speed limit and free space in cells. |
| `lane_change(gain, old_gain, rear_gain, gap, rear_gap, speed, urgency)` | Positive scores allow a change among safe candidates. Gains are acceleration differences in m/s² for the driver and the two followers. Gaps use metres and speed uses m/s. |

## Imported junctions

The neighborhood compile request accepts a `signals` array of overrides, for example
`[{"id":"123","enabled":true,"green":12,"yellow":2,"all_red":2}]`. Use the
preview's junction ID. The compiled manifest retains the original OSM tag status.
Each controlled inbound approach gets one slot. The importer estimates timing
from the number of controlled approaches, road width and speed. Yellow and
all-red must each be 1–30 seconds.
The total is the sum of all green and clearance intervals. Imported junctions
apply changes only at a new cycle. Fixed timing preserves the configured plan.
Actuated timing adds two seconds per stopped vehicle near the stop line. Pressure
uses the larger of the current queue and its recent median, minus vehicles near
the start of the reachable downstream roads. Neither policy shortens the base
green or extends it beyond twice its base or 300 seconds. A custom signal formula
can supply its own durations.

Imported junctions allow simultaneous movements on separated paths. The engine
reserves each connector until its vehicle exits. Intersecting paths, shared
entries or exits and centre lines less than 2.4 metres apart conflict. The
oldest eligible request has priority. Compatible lanes can join its batch
during the same step. Through, left and right movements target 10, 6 and
4 m/s respectively, subject to acceleration, road limits and whole-cell
resolution.

The live display uses the bounding-box centre of the full road surface as its
local origin. Native coordinates used by `move_vehicle` and stored snapshots are unchanged.
