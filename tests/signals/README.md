# External signal control regression

## Interface

`CController::Request_External_Phase(int phase_id, int now, std::string& reason)` accepts a target actual phase ID. Acceptance schedules a transition; it does not imply immediate green.

`Get_External_Signal_State(int now)` returns `enabled`, `current_phase`, `target_phase`, `stage`, `earliest_switch_time`, `min_green`, `yellow`, `all_red`.

`Get_External_Phase_Actions(int now)` lists currently admissible phase IDs. During a transition the list is empty; during minimum green only the current phase is included as a no-op.

All calls must occur under the engine simulation lock and use the current simulation time, not arbitrary future times. The state machine snapshots crossing clearance at most once per tick. Time is expressed in the existing engine's integer simulation-time units (currently one per completed step).

## Implemented constraints

- Minimum green: 5 time units. Repeating the active target does not reset or shorten this minimum.
- Yellow: 3 units, applied to the previously green phase(s).
- Minimum all-red: 2 units, extended while an active vehicle is marked inside this crossing.
- Once clearance actually completes, the new green starts and its minimum-green timer begins.
- While occupancy blocks clearance, `earliest_switch_time=-1` means an unknown future time, not a negative duration.
- CPhase color and left-time queries share the same state machine. The legacy `Current_Control_Type='N'` shortcut cannot bypass external colors.
- Candidate phases must reference existing incoming links to the matching crossing and use known movement directions. Supported groups are a single incoming arm or opposing arms with the same movement type; arbitrary mixed-arm groups are rejected.
- Initial takeover preserves any remaining legacy minimum green, then clears old greens through yellow and all-red. The legacy timing plan itself still requires validation; this interface does not retroactively establish that a legacy plan was conflict-free before takeover.

This is a conservative simulator control interface, not a certified real-world signal controller. The 5/3/2 defaults are not field-calibrated. It does not yet validate every lane-level movement conflict in an arbitrary imported junction, provide a maximum-green policy, or release external control back to a legacy timing plan. Occupancy detection relies on the engine's vehicle crossing-state bookkeeping.

## Tests

`python tests/signals/run_signal_tests.py`

Compiles the actual production Controller class definition and selected Controller functions together with actual Phase functions and the actual SignalControl header. Tests use a minimal in-memory road fixture; no replacement safety-controller implementation is tested. Covers minimum green, exact yellow/all-red intervals, actual phase-ID mapping, invalid mixed-arm candidates, overflow handling, no-control-mode bypass prevention, occupied-crossing clearance extension, and a consistent clearance snapshot within one tick.

`python tests/signals/run_signal_integration.py --exe build/x64/Release/SimulationEngine.exe`

Runs the actual executable with a four-arm, three-lane signalized junction and real vehicle demand. Validates query/control receipts, yellow, all-red, green, rejected early switching, subsequent accepted switching, and clean exit. The current integration scenario demonstrates active traffic but does not guarantee that a vehicle is in the junction during clearance; that branch is explicitly exercised by the actual-function test above.

`last_signal_run.log` records the latest executable integration output. Counts of generated vehicles vary with stochastic demand.
