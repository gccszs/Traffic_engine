"""Issue #24 P2 regressions against a real, isolated stdin engine (seed 723)."""
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import time
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient, EngineError
from neighborhood_compile import compile_neighborhood
from osm_neighborhood import neighborhood, read_extract
from roadnet import compile_roadnet, load
from traffic_metrics import TrafficMetrics

EXE = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
FIXTURES = ROOT / 'tests/roadnet'


def vehicle(state, number=0):
    return next(v for v in state['vehicles'] if v['id'] == number)


def command(engine, operation, **kwargs):
    engine._send(operation, kwargs)
    return engine._wait(lambda event: 'result' in event and 'pos' not in event, time.monotonic() + 5)


def rings(path):
    # R7 feeds R4. The destination has a long tail downstream of the exit cell.
    preview = dict(roads=[], junctions=[], movements=[], issues=[],
                   boundary_assignments=[dict(entry='R7', exit='R4', rate=6)])
    for offset, x, width in [(0, 0, 40), (4, 300, 300)]:
        points = [(x, 25), (x+width, 25), (x+width, 100), (x, 100)]
        for i, point in enumerate(points):
            n, nxt = offset+i, offset+(i+1) % 4
            preview['junctions'].append(dict(id=str(n), point=point, arms=2, signal=dict(tagged=False)))
            edge = dict(id=f'R{n}', source=str(n), target=str(nxt), speed_mps=14, lanes=1,
                        points=[point, points[(i+1) % 4]])
            preview['roads'].append(dict(name=edge['id'], edges=[edge]))
            preview['movements'].append(dict(node=str(nxt), source=edge['id'], target=f'R{nxt}',
                                             enabled=True, turn='left', lanes=[0]))
    compile_neighborhood(preview, path)


class Issue24(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'scenario'

    def scene(self, name):
        if name == 'duboce':
            p = FIXTURES / 'duboce.osm.json'
            preview = neighborhood(read_extract(p.read_bytes(), p.name),
                                   (-122.4238, 37.7675, -122.421, 37.7704), complete_edges=True)
            compile_neighborhood(preview, self.path)
        elif name == 'six':
            shutil.copytree(ROOT / 'tools/legacy_presets/six-intersection-two-lane-v1', self.path)
        elif name == 'rings':
            rings(self.path)
        else:
            compile_roadnet(load(FIXTURES / f'{name}.json'), self.path)

    def engine(self):
        return EngineClient(EXE, self.path, seed=723)

    def test_11_flow_identity(self):
        self.scene('junction')

        def run():
            with self.engine() as e:
                origins = e.get_state(initialize=True)['editable_origins']
                first = vehicle(e.step())
                return origins, first['link_id'], first['destination_link_id'], e.step(29)['vehicles']

        baseline = run()
        self.assertEqual(baseline[1:3], (7, 3))
        path = self.path / 'od.xml'
        doc = ET.parse(path)
        root = doc.getroot()
        a, b = (list(root).index(n) for n in (doc.findall('flow')[0], doc.findall('flow')[7]))
        root[a], root[b] = root[b], root[a]
        doc.write(path, encoding='utf-8')
        self.assertEqual(run(), baseline)

    def test_11_bad_ids(self):
        self.scene('junction')
        path = self.path / 'od.xml'
        original = path.read_bytes()
        for field in ['flow/roadID', 'OD/orgin/orginID']:
            for value in ('1', 'bad', '150', None):
                with self.subTest(field=field, value=value):
                    root = ET.fromstring(original)
                    if value is None:
                        root.find(field.rsplit('/', 1)[0]).remove(root.find(field))
                    else:
                        root.find(field).text = value
                    ET.ElementTree(root).write(path, encoding='utf-8')
                    with self.engine() as e, self.assertRaisesRegex(EngineError, 'roadID|orginID'):
                        e.get_state(initialize=True)

    def test_12_validate_slots_per_cross(self):
        self.scene('duboce')
        path = self.path / 'road.xml'
        original = path.read_bytes()
        for key, value, detail in [('slot', '0', 'slot 0'), ('slot', '3', 'slot 1'),
                                   ('source', '25', 'source 25'), ('source', '76', 'source 76')]:
            with self.subTest(key=key, value=value):
                root = ET.fromstring(original)
                cross = root.find('Cross[Object_ID="17"]')
                cross.findall('SignalApproach')[1].set(key, value)
                ET.ElementTree(root).write(path, encoding='utf-8')
                with self.engine() as e, self.assertRaisesRegex(EngineError, 'Cross 17.*' + detail):
                    e.get_state(initialize=True)

    def test_13_red_approach(self):
        self.scene('duboce')
        # Keep the original timing fixture for the step-specific braking checks.
        road = ET.parse(self.path/'road.xml')
        road.find('Cross[Object_ID="20"]').attrib.update(green='8',yellow='2',all_red='2')
        road.write(self.path/'road.xml', encoding='utf-8')
        with self.engine() as e:
            e.get_state(initialize=True)
            # The importer distributes cars across compatible lanes. Follow
            # the lane reached by this car rather than assuming lane zero.
            approach_lane = vehicle(e.step(25), 1)['lane_id']
            self.assertGreaterEqual(approach_lane, 0)
            speeds = []
            for _ in range(10):
                v = vehicle(e.step(), 1)
                self.assertEqual((v['link_id'], v['lane_id']), (76, approach_lane))
                colors = [p['color'] for c in e.get_signals()['signals'] for p in c['phases']
                          if any((a['link_id'], a['lane_id']) == (76, approach_lane) for a in p['approaches'])]
                self.assertEqual(colors, ['R'])
                speeds.append(v['speed'])
            self.assertLess(max(a-b for a, b in zip(speeds, speeds[1:])), 6, speeds)
            self.assertLessEqual(speeds[-1], 1, speeds)
            self.assertTrue(all(a >= b for a, b in zip(speeds[4:], speeds[5:])), speeds)
            # Step 36 is the green boundary. Check immediate release of the
            # queue head and allow a reaction step per preceding vehicle.
            state = e.step()
            queue = sorted((v for v in state['vehicles']
                            if (v['link_id'], v['lane_id']) == (76, approach_lane)),
                           key=lambda v: v['remaining_cells'])
            self.assertEqual(queue[0]['remaining_cells'], 0)
            position = [v['id'] for v in queue].index(1)
            for tick in range(1 + position):
                state = e.step()
                if tick == 0:
                    self.assertEqual(vehicle(state, queue[0]['id'])['cross_id'], 20)
                moving = vehicle(state, 1)
                if moving['speed'] > speeds[-1]:
                    break
            self.assertGreater(moving['speed'], speeds[-1])
            self.assertEqual([p['color'] for c in e.get_signals()['signals'] for p in c['phases']
                              if any(a['link_id'] == 76 for a in p['approaches'])], ['G'])

        # The normal green starts after braking to a stop.
        # Extend the other phases to verify a sustained stop without repeated starts.
        with self.engine() as e:
            e.get_state(initialize=True)
            e.set_cycle(20, [15, 15, 15, 8], 0)
            e.step(36)
            waiting = []
            for _ in range(15):
                state = e.step()
                v = vehicle(state, 1)
                self.assertEqual((v['link_id'], v['lane_id'], v['speed']), (76, approach_lane, 0))
                self.assertEqual(min(car['remaining_cells'] for car in state['vehicles']
                                     if (car['link_id'], car['lane_id']) == (76, approach_lane)), 0)
                waiting.append(v['cell_id'])
            self.assertEqual(len(set(waiting)), 1)

        # Isolate the same approach from vehicles already occupying the connector.
        with self.engine() as e:
            state = e.get_state(initialize=True)
            for origin in state['editable_origins']:
                if origin['link_id'] not in (2, 4):
                    e.set_demand(origin['link_id'], 0, 0)
            e.step()
            for link in (2, 4):
                e.set_demand(link, 0, 1)
            self.assertEqual(vehicle(e.step(34), 1)['link_id'], 76)
            # The 8-second green starts at step 36. The turn may still have
            # to yield until the preceding vehicle clears its connector.
            for _ in range(9):
                signal = next(p for c in e.get_signals()['signals'] for p in c['phases']
                              if any(a['link_id'] == 76 for a in p['approaches']))
                if vehicle(e.step(), 1)['in_cross']:
                    self.assertEqual(signal['color'], 'G')
                    break
            else:
                self.fail('missed the first green on the isolated approach')

    def test_14_missed_lane_change(self):
        self.scene('junction')
        with self.engine() as e:
            e.get_state(initialize=True)
            e.set_lane_change('M', 0)
            state = e.step()
            with self.assertRaisesRegex(EngineError, '换道'):
                e.move_vehicle(0, -40, 5, 1)
            self.assertEqual(e.get_state(), state)
            placed = e.move_vehicle(0, -100, 5, 1)
            self.assertEqual(placed['link_id'], 7)
            last = vehicle(e.get_state())
            for _ in range(20):
                now = vehicle(e.step())
                if now['link_id'] != 7:
                    break
                if now['lane_id'] == last['lane_id']:
                    self.assertGreaterEqual(now['cell_id'], last['cell_id'])
                last = now

    def test_15_past_exit(self):
        self.scene('rings')
        with self.engine() as e:
            e.get_state(initialize=True)
            state = e.step(14)
            self.assertEqual(vehicle(state)['link_id'], 4)
            with self.assertRaisesRegex(EngineError, '离网'):
                e.move_vehicle(0, 485, 23.25, 14)
            self.assertEqual(e.get_state(), state)
            for count in [25, 35, 35]:
                state = e.step(count)
                self.assertNotIn(0, [v['id'] for v in state['vehicles']])
                self.assertEqual(state['exited_vehicles'] + len(state['vehicles']), state['generated_vehicles'])

    def test_16_fractional_motion(self):
        self.scene('basic')
        with self.engine() as e:
            e.get_state(initialize=True)
            e.set_formula('following', 0.5, 0)
            metrics = TrafficMetrics()
            for step in range(1, 21):
                state = e.step()
                if step == 1:
                    e.set_demand(0, 0, 1)  # Isolate the moving vehicle from new queued arrivals.
                metrics.read(state, [], advance=True)
                v = vehicle(state)
                self.assertEqual((v['speed'], v['cell_id']), (0.5, step // 2))
            self.assertEqual(metrics.stopped_steps, 0)
            v = vehicle(e.step())
            moved = e.move_vehicle(0, v['x'] + 20, v['y'], 21)
            self.assertEqual(vehicle(e.step())['cell_id'], moved['cell_id'])
            self.assertEqual(vehicle(e.step())['cell_id'], moved['cell_id'] + 1)

    def test_17_native_trial_lock(self):
        self.scene('ramp')
        ids = json.loads((self.path / 'manifest.json').read_text())['edge_ids']
        main, ramp, outlet = [ids[k] for k in ('west_to_merge', 'ramp_to_merge', 'merge_to_east')]
        with self.engine() as e:
            e.configure_coach_trial(main=main, ramp=ramp, outlet=outlet, target=main, ordinal=1, coach=True)
            state = e.step(12)
            coach = vehicle(state, state['trial_vehicle_id'])
            self.assertEqual(coach['body_length_m'], 14)
            for operation in [lambda: e.move_vehicle(1, coach['x']-6, coach['y'], 12),
                              lambda: e.set_following('D', 12), lambda: e.set_lane_change('M', 12),
                              lambda: e.set_formula('following', 0.5, 12)]:
                with self.subTest(operation=operation), self.assertRaisesRegex(EngineError, 'coach_trial_locked'):
                    operation()
                self.assertEqual(e.get_state(), state)

    def test_18_step_limit(self):
        self.scene('basic')
        with self.engine() as e:
            e.get_state(initialize=True)
            command(e, 'setmaxstep', Step=3)
            self.assertEqual(e.step()['step'], 1)
            with self.assertRaisesRegex(EngineError, 'step_limit'):
                e.step(3)
            self.assertEqual(e.get_state()['step'], 1)
            command(e, 'start')
            deadline = time.monotonic() + 3
            while not e.get_state()['paused'] and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(e.get_state()['step'], 3)
            with self.assertRaisesRegex(EngineError, 'step_limit'):
                e.step(2)
            with self.assertRaisesRegex(EngineError, 'step_limit'):
                command(e, 'start')
            command(e, 'setmaxstep', Step=0)
            self.assertEqual(e.step(2)['step'], 5)

    def test_19_event_precision_and_step(self):
        self.scene('basic')
        with self.engine() as e:
            e.get_state(initialize=True)
            speed = 0.5123456789012345
            e.set_formula('following', speed, 0)
            command(e, 'changesimmode', Mode='INTEROPE')
            command(e, 'setmaxstep', Step=3)
            command(e, 'start')
            for step in range(1, 4):
                deadline = time.monotonic() + 5
                event = e._wait(lambda x: x.get('pos') == 'veh_run' and x['result']['id'] == 0, deadline)
                done = e._wait(lambda x: x.get('pos') == 'sim_one_step', deadline)
                self.assertEqual(event['result']['cur_spd'], speed)
                if step > 1:
                    self.assertEqual(event['result']['last_spd'], speed)
                self.assertEqual(event['step_num'], step)
                self.assertEqual(done['over_step:'], step-1)
                self.assertEqual(done['over_step'], step)
                self.assertEqual(done['next_step'], step)
            state = e.get_state()
            self.assertEqual((state['step'], vehicle(state)['speed']), (done['over_step'], event['result']['cur_spd']))

    def test_20_empty_phase(self):
        self.scene('six')
        with self.engine() as e:
            e.get_state(initialize=True)
            e.step()
            cross = e.get_signals()['signals'][0]
            self.assertEqual(cross['actions'], [1, 2, 4, 5])
            self.assertEqual(cross['configurable_phases'], cross['actions'])
            for phase in [0, 3]:
                with self.assertRaisesRegex(EngineError, 'empty_phase'):
                    e.request_phase(0, phase, 1)
            self.assertEqual(e.request_phase(0, 4, 1)['result'], 'command_applied')


if __name__ == '__main__':
    unittest.main()
