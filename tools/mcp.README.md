# Local engine client and MCP adapter

`engine_client.py` owns a real engine subprocess, writes structured commands to stdin, drains engine logs on a reader thread and parses only `Send:` events. It serializes requests because the legacy protocol has no request IDs for queries. Replies have deadlines; a timeout closes the subprocess so a late response cannot be mistaken for a later command. Queued model/signal receipts are matched by command_id. Event buffers and retained diagnostics are bounded.

The adapter requires a paused, complete boundary for stepping and mutation. This deliberately narrows the lower-level API to synchronous tool calls with definite completion. Signal command_applied means a transition target was accepted, not that its light is already green; call engine_step and query signals to observe progression. Model switching is limited to repaired builtin G and standard IDM D; arbitrary Python plugin hot swapping is not exposed.

## MCP protocol scope

The Python `mcp` SDK is not installed. `mcp_server.py` implements a minimal tools-only stdio subset of **2025-11-25**: initialize, notifications/initialized, ping, tools/list, tools/call. This is explicitly the older initialized-session lifecycle; it does not implement the newer 2026 stateless protocol, HTTP transport, resources, prompts, sampling, subscriptions, progress, tasks or cancellation. No broad MCP conformance certification is claimed.

Messages are UTF-8 JSON-RPC 2.0, one per line. Engine logs never go to MCP stdout. Unknown methods and invalid arguments produce JSON-RPC errors. Valid tool calls rejected by the engine produce isError tool results. The engine starts lazily on the first tool call and is closed when MCP stdin reaches EOF. Tools are processed sequentially, so ping during an active call waits behind that call. This is a local trusted adapter without authentication or external network listeners.

## Tools

- engine_get_state(offset=0, limit=100): snapshot page; pause for coherent multi-page reads.
- engine_step(count): wait for 1..10000 completed steps and return the resulting state.
- engine_set_following(model, expected_step?): choose G or D and wait for an applied receipt.
- engine_set_demand(link_id, vehicles_per_minute, expected_step) sets the arrival rate of an editable boundary origin to 0–60 vehicles per minute at the specified paused step.
- engine_get_signals(): current controller states and allowed phase actions.
- engine_request_phase(cross_id, phase_id, expected_step?): request a target phase and wait for applied/rejected receipt.

ExpectedStep checks freshness at engine acceptance only. Snapshot version is configuration revision, not a unique observation ID. The adapter is not an autonomous controller and does not call Jev or paid APIs.

## Launch

From the project root:

```powershell
python tools/mcp_server.py --exe D:\engine_repair\SimEngPI\build\x64\Release\SimulationEngine.exe --scenario D:\engine_repair\SimEngPI\tests\roadnet\generated --timeout 15
```

An MCP host launches that command as a child process and communicates via its stdin/stdout. Do not launch it as an ordinary interactive engine console. Set `--scenario` to a folder containing validated road.xml and od.xml. A signal-free fixture returns an empty signal list and rejects phase requests.

## Verification

```powershell
python tests/ai/test_mcp.py
```

These tests launch both the real executable directly and an actual MCP server subprocess. They cover step completion, state queries, builtin model switching, stale-state rejection, initialization, discovery, typed-argument rejection, tool errors, local signal query/rejection and EOF cleanup. Successful signal transitions require the independent signal-controller tests; the straight-road fixture cannot establish that behavior.

## Official references consulted

- https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
- https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle
- https://modelcontextprotocol.io/specification/2025-11-25/server/tools

No external API calls occur when running this adapter or its tests.
