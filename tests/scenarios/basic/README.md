# Minimal legacy engine integration scenario

One single-lane eastbound road between two marginal points, with one origin and a destination on the same road. There are no intersections and no signal controllers. The geometry and speed are expressed in the legacy pixel/cell configuration; this fixture is a lifecycle and stepping regression, not a calibrated real road.

Run after a successful build:

`python tests/scenarios/basic/run_basic.py --exe <absolute-path-to-SimulationEngine.exe>`

The runner sends raw JSON commands, waits for 80 completed steps, requests clean shutdown and saves last_run.log. No time-based sleep is used to assume that stepping succeeded. The test requires at least one identical vehicle ID to appear in generation, coordinate movement and departure events. Demand is stochastic; this test does not establish calibrated traffic behavior.

Legacy parser limitations identified while constructing the fixture: required values are not validated uniformly, node IDs are generally array indices, lane turning permissions are hard-coded, topology initialization uses a hard-coded marginal-point offset, and geometry uses pixel/cell scale. These require separate migration work.
