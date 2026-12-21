"""Native capacity checks. No external map service or interactive server needed."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from boundary_routes import boundary_options
from engine_client import EngineClient, EngineError
from neighborhood_compile import compile_neighborhood

EXE = Path(os.environ.get("SIMENGPI_TEST_EXE", ROOT / "build/x64/Release/SimulationEngine.exe"))


def corridor(count, wide=True):
    """Connected spine with one side exit at each junction, incl. a wide terminal."""
    roads, junctions, movements = [], [], []

    def edge(key, source, target, start, end, width):
        roads.append(dict(name=key, edges=[dict(id=key, source=source, target=target,
            points=[start, end], lanes=width, speed_mps=14)]))

    for i in range(count):
        key, incoming = str(i), f"r{i}"
        x = 80 * i
        width = 32 if wide and i == count - 1 else 6 if wide and i == 0 else 1
        junctions.append(dict(id=key, arms=3, point=(x, 0), signal=dict(tagged=True)))
        edge(incoming, str(i - 1), key, (x - 80, 0), (x, 0), width)
        edge(f"out{i}", key, f"exit{i}", (x, 0), (x, 80), width)
        moves = [("right", f"out{i}")]
        if i + 1 < count:
            moves.append(("through", f"r{i+1}"))
        for turn, target in moves:
            movements.append(dict(enabled=True, source=incoming, node=key, target=target,
                                  turn=turn, lanes=list(range(width))))
    return dict(roads=roads, junctions=junctions, movements=movements, issues=[],
                boundary_assignments=[dict(entry="r0", exit="out2", rate=12)])


class BoundaryRouting(unittest.TestCase):
    def test_closed_loop_preserves_farthest_pair(self):
        keys = [f"r{i:04}" for i in range(1000)]
        pairs = list(zip(keys, keys[1:] + keys[:1]))
        preview = dict(
            roads=[dict(name="ring", edges=[dict(id=a, source=a, target=b) for a, b in pairs])],
            junctions=[dict(id=a) for a in keys],
            movements=[dict(enabled=True, source=a, target=b) for a, b in pairs],
        )
        options = boundary_options(preview)
        self.assertTrue(options["internal"])
        self.assertEqual(options["entries"][0]["id"], keys[-1])
        self.assertEqual(options["entries"][0]["reachable"], keys[:47][::-1])


class LegacyJunctions(unittest.TestCase):
    def test_missing_arm_count_uses_geometry_for_t_junctions(self):
        scene = ROOT / "tools/legacy_presets/nine-intersection-mixed-lane-v1"
        with EngineClient(EXE, scene, seed=723) as engine:
            engine.step()
            signals = {s["cross_id"]: s for s in engine.get_signals()["signals"]}
        # At C2, roads 38 and 27 face one another. Road 16 faces the missing arm.
        def exits(cross):
            return {a["link_id"]: a["exit_link_id"]
                    for phase in signals[cross]["phases"] if phase["id"] in (0, 3)
                    for a in phase["approaches"]}

        self.assertEqual(exits(2), {38: 26, 27: 39, 16: -1})
        self.assertEqual(exits(4)[26], -1)
        self.assertEqual(exits(6)[7], -1)
        self.assertEqual(signals[2]["actions"], [0, 1, 2, 4, 5])


class NetworkCapacity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.scene = compile_neighborhood(corridor(1000), Path(temp.name))

    def test_sparse_wide_network(self):
        rows = ET.parse(self.scene / "od.xml").findall("OD/orgin")
        self.assertEqual(len(rows), 2000)
        self.assertTrue(all(len(row.findall("dist")) == 1 for row in rows))
        with EngineClient(EXE, self.scene, seed=723) as engine:
            engine.get_state(initialize=True)
            signals = engine.get_signals()["signals"]
            self.assertEqual(len(signals), 1000)
            self.assertEqual(len(signals[-1]["phases"][0]["approaches"]), 32)
            self.assertGreater(engine.step(150)["exited_vehicles"], 0)

    def test_failed_load_releases_scene(self):
        with patch.dict(os.environ, SIMENGPI_NETWORK_MIB="1"):
            with EngineClient(EXE, self.scene, seed=723) as engine:
                for _ in range(3):
                    with self.assertRaisesRegex(EngineError, "memory budget exceeded"):
                        engine.get_state(initialize=True)
                compile_neighborhood(corridor(4, wide=False), self.scene)
                self.assertEqual(engine.get_state(initialize=True)["step"], 0)


if __name__ == "__main__":
    unittest.main()
