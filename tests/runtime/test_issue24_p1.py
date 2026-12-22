"""Issue #24 P1 regressions using a seeded native engine."""
import json
import math
import os
import shutil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient
from roadnet import compile_roadnet, load, child, row
from sandbox_server import Sandbox
from model_formula import compile_formula


EXE = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe')).resolve()


class P1Regression(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def scene(self, name, edit=lambda _: None):
        doc = load(ROOT / 'tests/roadnet' / (name + '.json'))
        edit(doc)
        result = self.folder / name
        compile_roadnet(doc, result)
        return result

    def check_road_gaps(self, state):
        self.assertEqual(len(state['vehicles']), state['active_vehicles'])
        lanes = {}
        for vehicle in state['vehicles']:
            if not vehicle['in_cross']:
                lanes.setdefault((vehicle['link_id'], vehicle['lane_id']), []).append(vehicle)
        for key, vehicles in lanes.items():
            ordered = sorted(vehicles, key=lambda v: v['cell_id'])
            for follower, leader in zip(ordered, ordered[1:]):
                gap = (leader['cell_id'] - follower['cell_id']) * state['units']['road_cell_m']
                self.assertGreaterEqual(gap, leader.get('body_length_m', 5),
                                        (state['step'], key, follower['id'], leader['id']))

    def test_01_corridor_lane_change_preserves_clearance(self):
        with EngineClient(EXE, self.scene('corridor'), seed=723) as engine:
            previous = {}
            changed = 0
            for _ in range(350):
                state = engine.step()
                if len(state['vehicles']) < state['active_vehicles']:
                    state = engine.get_state(limit=1000)
                self.check_road_gaps(state)
                for vehicle in state['vehicles']:
                    old = previous.get(vehicle['id'])
                    if (old and not (old['in_cross'] or vehicle['in_cross'])
                            and old['link_id'] == vehicle['link_id'] and old['lane_id'] != vehicle['lane_id']):
                        changed += 1
                        self.assertAlmostEqual(vehicle['speed_mps'], vehicle['cell_id'] - old['cell_id'])
                previous = {v['id']: v for v in state['vehicles']}
            self.assertGreater(changed, 0)

    def test_02_slow_exit_preserves_clearance_and_vehicles(self):
        def edit(doc):
            for edge in doc['edges']:
                if edge['id'] == 'west_junction_to_east':
                    edge['speed_mps'] = 1
            doc['demands'][0]['vehicles_per_minute'] = 60

        entered = 0
        with EngineClient(EXE, self.scene('junction', edit), seed=723) as engine:
            for _ in range(130):
                state = engine.step()
                if len(state['vehicles']) < state['active_vehicles']:
                    state = engine.get_state(limit=1000)
                self.check_road_gaps(state)
                self.assertEqual(state['generated_vehicles'], state['active_vehicles'] + state['exited_vehicles'])
                for v in state['vehicles']:
                    if not v['in_cross'] and v['link_id'] == 3:
                        entered += 1
                        self.assertLessEqual(v['speed_mps'], 1.0)
            self.assertGreater(entered, 0)

    def test_03_downstream_threshold_and_short_lane(self):
        for count, short in [(5,False),(6,False),(6,True)]:
            def edit(doc):
                doc['demands'][0]['vehicles_per_minute'] = 60
            scene = self.scene('junction',edit)
            if short:
                road = ET.parse(scene/'road.xml')
                baseline = next(entry for entry in road.findall('Baseline') if entry.findtext('Path_ID')=='3')
                baseline.find('Points').text = '0 0,108 0'
                exit_link = next(link for link in road.findall('Link') if link.findtext('Road_ID')=='3')
                endpoint = exit_link.findtext('Link_End/Object_ID')
                terminal = next(node for node in road.findall('MarginalPoint') if node.findtext('Object_ID')==endpoint)
                terminal.find('x').text = '108'
                road.write(scene/'road.xml')
            with self.subTest(count=count,short=short), EngineClient(EXE,scene,seed=723) as engine:
                engine.step(7)
                formula, _ = compile_formula('following',
                    'def following(speed, gap, leader_speed, limit): return 0 if limit == 16 else min(gap,20)')
                engine.set_formula('following',formula,7)
                for i in range(count):
                    if short:
                        fraction = (i*10 + .5)/94
                        x,y = 15 + 93*fraction, 15*fraction
                    else:
                        x,y = 35 + i*10, 15
                    placed = engine.move_vehicle(i,x,y,7)
                    self.assertEqual((placed['link_id'],placed['lane_id'],placed['cell_id']),(3,1,i*10))
                passed = False
                for _ in range(50):
                    state = engine.step()
                    passed |= any(v['id']==count and (v['in_cross'] or v['link_id']==3)
                                  for v in state['vehicles'])
                self.assertEqual(passed,count<6)

    def test_04_equivalent_flow_profiles_and_repeated_commands(self):
        def run(rows, resend=False):
            sandbox = Sandbox(EXE, data_dir=self.folder, replay_dir=self.folder/'replays')
            try:
                sandbox.command(dict(action='load', scenario='straight', seed=723))
                sandbox.command(dict(action='flow_import', source=json.dumps(rows),
                                     run_id=sandbox.run_id, expected_step=0))
                result = []
                for step in range(12):
                    if resend and step:
                        sandbox.engine.set_demand(0, 1, step)
                    frame = sandbox.command(dict(action='step', count=1))
                    state = frame['state']
                    result.append((state['generated_vehicles'], tuple(v['id'] for v in state['vehicles'])))
                return result
            finally:
                sandbox.close()

        def row(start, end):
            return dict(link_id=0, start_step=start, end_step=end, vehicles_per_minute=1)

        whole = run([row(1, 12)])
        self.assertEqual(whole, run([row(i, i) for i in range(1, 13)]))
        self.assertEqual(whole, run([row(1, 12)], resend=True))
        self.assertEqual(whole[-1][0], 1)

    def ring_scene(self, first_length, reverse_zero_weight=False, gate=5):
        road, od = ET.Element('Data'), ET.Element('Data')
        corners = [(0,0),(300,0),(300,300),(0,300)]
        points = corners + [(x+650,y) for x,y in corners]
        for i,(x,y) in enumerate(points):
            cross = row(road,'Cross', Cross_Type=4, Object_ID=i, Object_Label=f'J{i}', Cross_Id=i,
                        Cross_Radius=0, Connected_Segment_Number=2, x=x,y=y)
            previous = (i//4)*4 + (i-1)%4
            ET.SubElement(cross,'Movement', source=str(previous), target=str(i), turn='L', lanes='1')
        for key,value in dict(roadNum=8,laneNum=8,controllerNum=0,vehicleFollowModelNum=1,
                              vehicleChangeLaneModelNum=0).items():
            child(od,key,value)
        for i,(x,y) in enumerate(points):
            j = (i//4)*4 + (i+1)%4
            nx,ny = points[j]
            dx,dy = (nx-x)*gate//300, (ny-y)*gate//300
            end_x = x+first_length if i==0 else nx-dx
            end_y = ny-dy
            row(road,'Baseline',Path_ID=i,Point_Count=2,
                Points=f'{x+dx} {y+dy},{end_x} {end_y}')
            link = row(road,'Link', Object_ID=i,Object_Label=f'R{i}',Road_ID=i,Path_ID=i,
                       Lane_Number=1,Lane_Width=3,Explicit_Layout=1,Guidance_or_Not=0,
                       Is_Origin=int(i==7),Is_Dest=int(i==4),Is_Curve=0,Limited_Speed=16)
            row(link,'Link_Start',Object_Type='C',Object_ID=i)
            row(link,'Link_End',Object_Type='C',Object_ID=j)
            row(link,'Detector_Location',One=-1,Two=-1,Three=-1)
            row(link,'Time_Distribution',Type=1,P1=30,P2=1)
            row(od,'flow',roadID=i,policy=0,demand=1 if i==7 else 0,extra=0)
        matrix = ET.SubElement(od,'OD')
        for i in range(8):
            entry = row(matrix,'orgin',orginID=i)
            for j in (reversed(range(8)) if reverse_zero_weight else range(8)):
                row(entry,'dist',dest=j,percent=int(j==4))
        scene = self.folder / f'loops-{first_length}-{reverse_zero_weight}'
        scene.mkdir()
        ET.ElementTree(road).write(scene/'road.xml')
        ET.ElementTree(od).write(scene/'od.xml')
        return scene

    def test_05_internal_destination_uses_receiving_road_geometry(self):
        runs = []
        for length,reverse in [(35,False),(195,False),(195,True)]:
            with EngineClient(EXE,self.ring_scene(length,reverse),seed=723) as engine:
                arrival, last = None, None
                for _ in range(90):
                    state = engine.step()
                    for v in state['vehicles']:
                        if v['id']==0 and v['link_id']==4:
                            arrival = state['step'] if arrival is None else arrival
                            last = v['cell_id']
                    if state['exited_vehicles']:
                        runs.append((arrival,last,state['step']))
                        break
                else:
                    self.fail('Vehicle did not reach its internal destination')
        self.assertIsNotNone(runs[0][0])
        self.assertGreater(runs[0][1], 100)
        self.assertEqual(runs, [runs[0]]*3)

    def test_06_connector_speed_matches_native_displacement(self):
        # The former 5 m gates can now clear in a single tick. Use a longer
        # connector to observe actual displacements over successive frames.
        with EngineClient(EXE,self.ring_scene(35,gate=20),seed=723) as engine:
            previous = None
            measured = 0
            for _ in range(45):
                state = engine.step()
                current = next((v for v in state['vehicles'] if v['id']==0 and v['in_cross']),None)
                if previous and current and previous['cross_lane_id']==current['cross_lane_id']:
                    distance = math.hypot(current['x']-previous['x'],current['y']-previous['y'])
                    self.assertAlmostEqual(current['speed_mps'],distance, places=6)
                    measured += 1
                previous = current
            self.assertGreaterEqual(measured, 2)

    def test_07_configured_green_lengths_wrap_at_cycle_boundary(self):
        variants = [('junction', self.scene('junction'), 0)]
        variants.append(('six', ROOT/'tools/legacy_presets/six-intersection-four-lane-v2', 3))
        for name, scene, cross in variants:
            if name == 'six':
                destination = self.folder / 'six'
                shutil.copytree(scene, destination)
                scene = destination
                od = ET.parse(scene / 'od.xml')
                for signal in od.findall('.//signal'):
                    for key,value in dict(cycleTime=60, ewStraight=20, ewLeft=10, snStraight=20, snLeft=10).items():
                        if signal.find(key) is not None:
                            signal.find(key).text = str(value)
                od.write(scene / 'od.xml')
            with self.subTest(name=name), EngineClient(EXE, scene, seed=723) as engine:
                engine.get_state(initialize=True)
                for _ in range(2):
                    durations = [0]*6
                    for _ in range(60):
                        signal = next(c for c in engine.get_signals()['signals'] if c['cross_id']==cross)
                        greens = {p['id'] for p in signal['phases'] if p['color']=='G'}
                        self.assertIn(greens, ({0,2}, {1}, {3,5}, {4}))
                        for i in greens:
                            durations[i] += 1
                        engine.step()
                    self.assertEqual(durations, [20,10,20,20,10,20])

    def test_08_first_frame_and_takeover_no_conflicting_green(self):
        with EngineClient(EXE, self.scene('junction'), seed=723) as engine:
            engine.get_state(initialize=True)
            engine.request_phase(0, 3, 0)
            colors = []
            for _ in range(12):
                signal = engine.get_signals()['signals'][0]
                green = {p['id'] for p in signal['phases'] if p['color']=='G'}
                self.assertIn(green, ({0,2}, set(), {3}))
                colors.append(signal['stage'])
                engine.step()
            self.assertEqual(colors.count('yellow'), 3)
            self.assertEqual(colors.count('all_red'), 2)

    def sandbox(self):
        sandbox = Sandbox(EXE, data_dir=self.folder, replay_dir=self.folder/'replays')
        self.addCleanup(sandbox.close)
        return sandbox

    def test_09_partial_signal_takeover_rejected_without_losing_native_plan(self):
        sandbox = self.sandbox()
        sandbox.command(dict(action='load', scenario='legacy-six-intersection-four-lane-v2', seed=723))
        with self.assertRaisesRegex(ValueError, '不可轮转'):
            sandbox.command(dict(action='formula', kind='signal', run_id=sandbox.run_id, expected_step=0,
                                 source='def signal(phase, green, approaches, cross_id, step, queue): return 5'))
        self.assertEqual(sandbox.policy, 'fixed')
        greens = set()
        for _ in range(80):
            frame = sandbox.command(dict(action='step', count=1))
            controller = next(c for c in frame['signals'] if c['cross_id']==2)
            greens.update(p['id'] for p in controller['phases'] if p['color']=='G')
        self.assertTrue({3,4,5} <= greens)

    def test_10_accepted_direct_phase_clears_superseded_hold(self):
        sandbox = self.sandbox()
        sandbox.command(dict(action='load', scenario='junction', seed=723))
        sandbox.command(dict(action='step', count=1))
        sandbox.command(dict(action='phase_intervene', cross_id=0, phase_id=3, hold_steps=25, run_id=sandbox.run_id))
        for _ in range(40):
            frame = sandbox.command(dict(action='step', count=1))
            signal = frame['signals'][0]
            if signal['current_phase']==3 and 0 in signal['actions']:
                break
        else:
            self.fail('First intervention never opened')
        frame = sandbox.command(dict(action='phase', cross_id=0, phase_id=0, expected_step=frame['state']['step']))
        self.assertIsNone(frame['signals'][0]['manual_override'])
        sandbox.command(dict(action='policy', policy='actuated'))
        for _ in range(100):
            frame = sandbox.command(dict(action='step', count=1))
            if frame['signals'][0]['current_phase'] not in (-1,0):
                break
        else:
            self.fail('Automatic policy did not resume')


if __name__ == '__main__':
    unittest.main()
