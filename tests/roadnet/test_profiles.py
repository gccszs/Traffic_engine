"""Compile and stress native junction and ramp scenarios using seeded engines."""

import math
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient
from roadnet import RoadnetError, compile_roadnet, load, repair_junction_gates
from run_experiment import vehicle_cells


class GeneratedScenarios(unittest.TestCase):
    def test_native_profiles_and_reproducibility(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        for scenario, junctions in [('junction', 1), ('corridor', 2), ('ramp', 1), ('mixed', 2)]:
            document = load(Path(__file__).with_name(f'{scenario}.json'))
            with self.subTest(scenario=scenario), TemporaryDirectory(dir=ROOT / 'build') as temp:
                output = compile_roadnet(document, temp)
                saved = {}
                for seed in (723, 17, 723):
                    with EngineClient(exe, output, seed=seed) as engine:
                        previous_exits = 0
                        for expected_step in range(100, 1201, 100):
                            engine.step(100)
                            state = engine.get_state(limit=1000)
                            self.assertEqual(state['step'], expected_step)
                            self.assertGreaterEqual(state['exited_vehicles'], previous_exits)
                            previous_exits = state['exited_vehicles']
                            self.assertEqual(state['generated_vehicles'], state['active_vehicles'] + previous_exits)
                            self.assertEqual(len(vehicle_cells(state['vehicles'])), state['active_vehicles'])
                            self.assertTrue(all(math.isfinite(vehicle[axis]) for vehicle in state['vehicles'] for axis in ('x', 'y')))
                        self.assertGreater(previous_exits, 0)
                        actual_signals = engine.get_signals()['signals']
                        self.assertEqual(len(actual_signals), junctions)
                        if seed in saved:
                            self.assertEqual(saved[seed], (state, actual_signals))
                        saved[seed] = state, actual_signals
                self.assertNotEqual(saved[723][0]['vehicles'], saved[17][0]['vehicles'])

    def test_rejects_invalid_topology_before_output(self):
        for scenario in ('corridor', 'ramp', 'mixed'):
            doc = load(Path(__file__).with_name(f'{scenario}.json'))
            doc['edges'][0]['target'] = doc['edges'][0]['source']
            with self.subTest(scenario=scenario), TemporaryDirectory(dir=ROOT / 'build') as temp:
                destination = Path(temp) / 'unexpected'
                with self.assertRaises(RoadnetError):
                    compile_roadnet(doc, destination)
                self.assertFalse(destination.exists())

    def test_repair_is_selective_and_idempotent(self):
        for scenario, repaired, skipped in [('junction', 1, 0), ('corridor', 2, 0),
                                             ('ramp', 0, 1), ('mixed', 1, 1)]:
            with self.subTest(scenario=scenario), TemporaryDirectory() as temp:
                output = compile_roadnet(load(Path(__file__).with_name(f'{scenario}.json')), temp)
                report = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))['junction_repair']
                self.assertEqual(len(report['modified']), repaired * 8)
                self.assertEqual(len(report['skipped']), skipped)
                tree = ET.parse(output / 'road.xml').getroot()
                before = ET.tostring(tree)
                repeat = repair_junction_gates(tree)
                self.assertEqual(repeat['modified'], [])
                self.assertEqual(len(repeat['preserved']), repaired)
                self.assertEqual(ET.tostring(tree), before)

    def test_existing_inset_is_preserved_when_other_arms_are_repaired(self):
        with TemporaryDirectory() as temp:
            output = compile_roadnet(load(Path(__file__).with_name('junction.json')), temp)
            tree = ET.parse(output / 'road.xml').getroot()
            baselines = {int(b.findtext('Path_ID')): b.find('Points') for b in tree.findall('Baseline')}
            inbound = next(link for link in tree.findall('Link') if link.findtext('Link_End/Object_Type') == 'C')
            path_id = int(inbound.findtext('Path_ID'))
            old = baselines[path_id].text
            start = old.split(',')[0]
            baselines[path_id].text = start + ',0 0'
            untouched = {i:b.text for i,b in baselines.items() if i != path_id}
            report = repair_junction_gates(tree)
            self.assertEqual([row['path_id'] for row in report['modified']], [path_id])
            self.assertEqual(baselines[path_id].text, old)
            self.assertEqual({i:b.text for i,b in baselines.items() if i != path_id}, untouched)


if __name__ == '__main__':
    unittest.main()
