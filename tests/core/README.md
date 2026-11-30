# Core regression

Run `python tests/core/run_numeric_tests.py` from the project directory with VS 2022 C++ tools installed. Set `VCVARS64` if discovery cannot locate the compiler.

The harness compiles the **actual CarFollowingModels.cpp function bodies**, replacing only their heavyweight include dependencies with minimal deterministic helpers. It also includes the actual VehicleGenerating.h. The randomization helper is deterministic here; this suite does not validate the production RNG distribution.

Coverage: Gipps half-reaction-time arithmetic, finite bounded speed outputs across overlap/zero-gap/zero-limit cases, Newell configured speed limit, VDR nonnegative speeds, distribution configuration rejection, and positive truncated-normal departure intervals. This is numerical regression, not empirical validation of the traffic models or proof of collision freedom.

Changes in VehicleGenerating.h: disabled (zero) demand returns no interval model; malformed distributions throw invalid_argument; normal samples are conditioned to be positive. Conditioning changes the actual mean when standard deviation is large relative to the configured mean; calibrated demand generation should subsequently use an explicitly chosen positive-support model.

MSVC C4828 is suppressed in the isolated runner because legacy Setting.h comments contain mixed encodings; production source encoding cleanup remains separate.

## Shortest-path regression

Run `python tests/core/run_path_tests.py`. It compiles the actual production `Shortest_Path` and `Get_Shortest_Path` bodies with the actual serialized route structure and minimal in-memory road types. Coverage includes sparse/high intersection IDs, distinct intersection/marginal-point namespaces, parallel roads, distance/current-time/custom-time objectives, same-road trips, adjacent roads, disconnected graphs, invalid IDs and weights, output termination, maximum route capacity, and distance overflow.

The production search is sparse Dijkstra over typed directed endpoints, independent of the legacy `Node_Relation` offset of 100. Cost continues to exclude origin and destination roads. Legacy field encoding is preserved: `R=1`, `D/T=0`. Unreachable, malformed, overflowing, or over-capacity results return `nullptr`; routes are never silently truncated. A shortest route requiring 50 or more roads cannot be serialized with its mandatory sentinel and is rejected. This solver does not search for a more expensive alternative solely to fit the legacy route cap.

This is a topological routing regression. Legal lane movements, turn restrictions, forbidden U-turns and model calibration require separate validation. `Shortest_Path` returns a newly allocated result; the legacy static/dynamic ownership split of `Get_Shortest_Path` is unchanged and needs a subsequent API lifecycle cleanup.
