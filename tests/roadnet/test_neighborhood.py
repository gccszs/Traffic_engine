"""Regression and native acceptance checks for directed neighborhood import."""

from base64 import b64encode
from collections import defaultdict
from contextlib import closing
from io import BytesIO
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient
from boundary_routes import boundary_options, select_routes
from neighborhood_compile import compile_neighborhood, forward_lane_path, prepare_gates, repair_cached_lanes
from osm_neighborhood import HIGHWAYS, apply_change, neighborhood, read_extract
from osm_roadnet import windows_https_proxy
from sandbox_server import Sandbox, load_geometry
from screenshot_roadnet import review_screenshot, screenshot_preview

FIXTURE = Path(__file__).with_name('duboce.osm.json')
BOUNDS = (-122.4238, 37.7675, -122.421, 37.7704)
CROSSINGS = {'65292028', '65307645', '65309825', '65309827', '65309828', '65314345', '65314348', '65314351'}
RUN_NATIVE = '--native' in sys.argv
if RUN_NATIVE:
    sys.argv.remove('--native')


def to_osm_xml(elements):
    root = ET.Element('osm', version='0.6')
    for element in elements:
        obj = ET.SubElement(root, element['type'], id=str(element['id']))
        if element['type'] == 'node':
            for attr in ('lon', 'lat'):
                obj.set(attr, str(element[attr]))
        elif element['type'] == 'way':
            for ref in element['nodes']:
                ET.SubElement(obj, 'nd', ref=str(ref))
        else:
            for member in element['members']:
                ET.SubElement(obj, 'member', {key: str(member[key]) for key in ('type', 'role', 'ref')})
        for key, val in element.get('tags', {}).items():
            ET.SubElement(obj, 'tag', k=key, v=val)
    return ET.tostring(root, encoding='utf-8')


def grid_image(angle, image_format):
    from PIL import Image, ImageDraw

    image = Image.new('RGB', (560, 560), '#e9e7df')
    draw = ImageDraw.Draw(image)
    cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))

    def rotate(x, y):
        return round(280 + cosine*x - sine*y), round(280 + sine*x + cosine*y)

    for offset in (-68, 68):
        draw.line([rotate(-335, offset), rotate(335, offset)], fill='white', width=14)
        draw.line([rotate(offset, -335), rotate(offset, 335)], fill='white', width=14)
    output = BytesIO()
    image.save(output, format=image_format)
    return output.getvalue()


def png(image):
    buf = BytesIO()
    image.save(buf, 'PNG')
    return buf.getvalue()


def render_duboce(elements):
    """Rasterize the original OSM coordinates independently of the importer."""
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (590, 670), '#e9e7df')
    draw = ImageDraw.Draw(image)
    nodes = {a['id']: ((a['lon'] + 122.424) * 590 / .0032, (37.7706 - a['lat']) * 670 / .0033)
             for a in elements if a['type'] == 'node'}
    ways = []
    for item in elements:
        tags = item.get('tags', {})
        if item['type'] != 'way' or tags.get('highway') not in HIGHWAYS or tags.get('access') == 'private':
            continue
        line = [nodes[i] for i in item['nodes'] if i in nodes]
        if len(line) > 1:
            ways.append((tags['highway'] in {'primary', 'secondary', 'tertiary'}, line))
    for main, line in ways:
        draw.line(line, '#aaa79e', 15 if main else 11)
    for main, line in ways:
        draw.line(line, '#fff5d4' if main else 'white', 13 if main else 9)
    return png(image)


def centerline_scores(size, expected, actual):
    """Fraction of predicted / reference centerline pixels within three pixels of the other."""
    from PIL import Image, ImageDraw
    import numpy as np
    from scipy.ndimage import distance_transform_edt

    def raster(paths):
        image = Image.new('1', size)
        draw = ImageDraw.Draw(image)
        for points in paths:
            draw.line(points, 1)
        return np.asarray(image)

    reference, prediction = raster(expected), raster(actual)
    if not reference.any() or not prediction.any():
        return 0, 0
    return ((distance_transform_edt(~reference)[prediction] <= 3).mean(),
            (distance_transform_edt(~prediction)[reference] <= 3).mean())


def curved_block(background, ink, labels=False):
    from PIL import Image, ImageDraw
    image = Image.new('RGB', (540, 480), background)
    draw = ImageDraw.Draw(image)
    paths = []
    for y in (125, 335):
        # Retain analytical coordinates for the route-length reference. Adding
        # a stair-step at every raster pixel would overstate the arc length.
        line = [(x, y + 45*math.sin((x-90)/360*math.pi)) for x in range(540)]
        draw.line([(x, round(v)) for x, v in line], ink, 11)
        paths.append(line[90:451])
    for x in (90, 450):
        draw.line([(x, 0), (x, 479)], ink, 11)
        paths.append([(x, 125), (x, 335)])
    if labels:
        draw.text((240, 164), 'Market Street', fill='#676767')
        draw.text((200, 375), '14th Street', fill='#666666')
        draw.rectangle((155, 226, 290, 250), fill='#cec5ba')
        draw.rectangle((155, 260, 270, 280), fill='#cec5ba')
    return png(image), [[(x, 479-y) for x, y in line] for line in paths]


class NeighborhoodTests(unittest.TestCase):
    def setUp(self):
        self.elements = read_extract(FIXTURE.read_bytes(), FIXTURE.name)

    def preview(self, **kwargs):
        return prepare_gates(neighborhood(self.elements, BOUNDS, **kwargs))

    def approach(self, tags, *relations, **options):
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x, y) in enumerate(
            [(-.006, 0), (0, 0), (0, .006), (.006, 0), (0, -.006)], 1)]
        ways = [dict(type='way', id=i, nodes=refs, tags={'highway': 'primary', 'oneway': 'yes'})
                for i, refs in enumerate(([1, 2], [2, 3], [2, 4], [2, 5]), 10)]
        ways[0]['tags'].update(tags)
        return neighborhood(nodes + ways + list(relations), (-.002, -.002, .002, .002),
                            complete_edges=True, **options)

    def junction_fixture(self, pairs, nodes=None, ways=None, signal=False, rate=30):
        points = nodes or [(-110,0),(0,0),(110,0),(0,-110),(0,110)]
        refs = ways or [[1,2],[2,3],[3,2],[2,1],[4,2],[2,5]]
        elements = [dict(type='node', id=i, lon=x/111195, lat=y/111195)
                    for i,(x,y) in enumerate(points,1)]
        if signal:
            elements[1]['tags'] = {'highway':'traffic_signals'}
        elements.extend(dict(type='way', id=i+100, nodes=path,
                             tags={'highway':'primary','oneway':'yes','lanes':'1'})
                        for i,path in enumerate(refs))
        data = prepare_gates(neighborhood(elements, (-.002,-.002,.002,.002),allow_left=True))
        ids = [r['edges'][0]['id'] for r in data['roads']]
        data['boundary_assignments'] = [dict(entry=ids[a],exit=ids[b],rate=rate) for a,b in pairs]
        return data

    def test_short_signal_link_is_coordinated_without_adding_lights(self):
        from neighborhood_compile import signal_offsets, signal_slots
        edges = {name: dict(target=target, lanes=lanes, gates=[(0, 0), (10, 0)])
                 for name, target, lanes in [('a', 'A', 3), ('b', 'A', 1), ('c', 'B', 1),
                                             ('d', 'B', 1), ('exit', 'C', 1)]}
        ids = {name: i for i, name in enumerate(edges)}
        moves = {'A': [dict(source='a', target='d', turn='left'),
                       dict(source='b', target='d', turn='through')],
                 'B': [dict(source=k, target='exit', turn='through') for k in ('c', 'd')]}
        crosses = {k: dict(signal=dict(tagged=k!='C', green=30, yellow=3, all_red=2))
                   for k in 'ABC'}
        plan = signal_slots(crosses, moves, edges, ids)
        self.assertEqual(plan, {'A': {'a': 0, 'b': 1}, 'B': {'c': 1, 'd': 0}})
        edges['d']['speed_mps'] = 8
        for move in moves['A']:
            move['lanes'] = [0]
        offsets = signal_offsets(crosses, moves, edges, plan)
        # The one-lane receiving link must be able to drain after either phase.
        for slot in plan['A'].values():
            lag = (slot*35+1+offsets['B']-offsets['A']) % 70
            self.assertLess(min(lag, 70-lag), 30)
        crosses['B']['signal']['source'] = '手动配置'
        self.assertFalse(any(signal_offsets(crosses, moves, edges, plan).values()))
        self.assertEqual(signal_slots(crosses, moves, edges, ids)['B']['d'], 1)
        del crosses['B']['signal']['source']
        edges['d']['gates'][1] = (120, 0)
        self.assertFalse(any(signal_offsets(crosses, moves, edges, plan).values()))
        self.assertEqual(signal_slots(crosses, moves, edges, ids)['B']['d'], 1)

    def test_signal_defaults_follow_controlled_approaches_and_manual_plan(self):
        from neighborhood_compile import configure_signals, initialize_signals
        data = self.junction_fixture([(0,1)],signal=True)
        j, = data['junctions']
        s = j['signal']
        self.assertEqual((s['green'],s['yellow'],s['all_red']), (25,3,2))
        s['approaches'] = [data['roads'][i]['edges'][0]['id'] for i in (0,2)]
        initialize_signals(data)
        self.assertEqual((s['green'],s['yellow'],s['all_red']), (30,3,2))
        s['approaches'].pop()
        initialize_signals(data)
        self.assertEqual((s['green'],s['yellow'],s['all_red']), (35,3,12))
        configure_signals(data,[dict(id=j['id'],enabled=True,green=16,yellow=4,all_red=3)])
        prepare_gates(data)
        self.assertEqual((s['green'],s['yellow'],s['all_red']), (16,4,3))

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_movement_program_gates_real_vehicles_and_aligns_periods(self):
        from engine_client import EngineError
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        data = self.junction_fixture([(0,5),(2,3),(4,5),(6,7)], signal=True,
                                     ways=[[1,2],[2,3],[3,2],[2,1],[4,2],[2,5],[5,2],[2,4]])
        with TemporaryDirectory() as temp:
            compile_neighborhood(data,temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                state = engine.get_state(initialize=True)
                def controller():
                    return engine.get_signals()['signals'][0]
                default = controller()
                movements = [m for p in default['phases'] for m in p['movements']]
                phases = [dict(green=12, yellow=2, all_red=1,
                               movements=[[a,b] for a,b,t in movements if a in arms and (t=='L') == left])
                          for arms in [(0,2),(4,6)] for left in [False,True]]
                first = dict(start_step=0, offset=0, phases=phases)
                later = dict(start_step=85, offset=3, phases=list(reversed(phases)))
                program = dict(cross_id=0, periods=[first,later])
                engine.set_programs([program])
                original = controller()
                self.assertEqual(original['program']['next_boundary'],120)
                self.assertEqual(original['program']['next_green'],123)
                self.assertEqual({a['link_id'] for a in original['phases'][0]['approaches']}, {0,2})
                self.assertEqual(original['phases'][1]['movements'], [[0,5,'L'],[2,7,'L']])
                for wrong in [phases[:-1],
                              [dict(phases[0], movements=phases[0]['movements']+[[4,5]])]+phases[1:],
                              [dict(phases[0], movements=phases[0]['movements']+[[2,7]])]+phases[1:]]:
                    with self.assertRaises(EngineError):
                        engine.set_programs([dict(cross_id=0, periods=[dict(first, phases=wrong)])])
                    self.assertEqual(controller(), original)
                engine.set_programs([])
                self.assertEqual(controller(), default)
                engine.set_programs([program])
                entered = set()
                for step in range(1,121):
                    before = {v['id']:v for v in state['vehicles']}
                    state = engine.step(1)
                    for v in state['vehicles']:
                        prior = before.get(v['id'])
                        if not v['in_cross'] or not prior or prior['in_cross']:
                            continue
                        pair = [prior['link_id'],v['destination_link_id']]
                        # Tick t uses the light at the beginning of [t-1,t).
                        self.assertLess((step-1)%15,12)
                        self.assertIn(pair, phases[(step-1)%60//15]['movements'])
                        entered.add(tuple(pair))
                self.assertEqual(entered, {(0,5),(2,3),(4,5),(6,7)})
                self.assertTrue(all(p['color']=='R' for p in controller()['phases']))
                engine.step(2)
                self.assertEqual(controller()['current_phase'],-1)
                engine.step(1)
                self.assertEqual(controller()['current_phase'],0)
                self.assertEqual(controller()['phases'][0]['movements'],original['phases'][3]['movements'])
                with self.assertRaises(EngineError):
                    engine.set_programs([])

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_split_turn_storage_limits_inbound_trips_and_resumes(self):
        from types import SimpleNamespace
        from check_neighborhood_flow import close_entries, initialize

        # A short two-lane approach connects two junctions. Both lanes go
        # straight but only the inside lane can serve the left-turn queue.
        points = [(-190,0),(-16,0),(16,0),(180,0),(16,160),(16,-160),(-16,-160)]
        ways = [(1,2),(2,3),(3,4),(3,5),(6,3),(7,2)]
        elements = [dict(type='node', id=i, lon=x/111195, lat=y/111195)
                    for i,(x,y) in enumerate(points,1)]
        elements[2]['tags'] = {'highway':'traffic_signals'}
        elements.extend(dict(type='way', id=i+100, nodes=[a,b],
                             tags={'highway':'primary','oneway':'yes','lanes':'2' if i==1 else '1'})
                        for i,(a,b) in enumerate(ways))
        data = neighborhood(elements, (-.002,-.002,.002,.002), allow_left=True)
        ids = [r['edges'][0]['id'] for r in data['roads']]
        data['boundary_assignments'] = [dict(entry=ids[0], exits=ids[2:4], rate=30)]
        phases = [[(4,2,'R'),(4,3,'S')], [(1,2,'S')], [(1,3,'L')]]
        rows = [dict(cross_id=1, start_step=0, offset=0, phase=i,
                     green=90 if i==1 else 15, yellow=3, all_red=2,
                     from_link=a, to_link=b, turn=turn)
                for i,group in enumerate(phases,1) for a,b,turn in group]
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp:
            compile_neighborhood(data, temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                initialize(engine, SimpleNamespace(models='GA', signal_program=json.dumps(rows)))
                state = engine.step(90)
                # One left-turn slot plus one inbound batch. The next
                # straight trip still enters, then rotation waits on the left.
                self.assertEqual(sorted(v['destination_link_id'] for v in state['vehicles']), [2,2,2,3,3])
                self.assertEqual(state['exited_vehicles'], 0)
                state = engine.step(500)
                self.assertGreater(state['generated_vehicles'], 5)
                close_entries(engine, state)
                drained = engine.step(1000)
                self.assertEqual(drained['exited_vehicles'], state['generated_vehicles'])
                self.assertEqual(drained['active_vehicles'], 0)
                exits = drained['exits_by_link']
                self.assertLessEqual(abs(exits['2'] - exits['3']), 1)

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_single_controlled_approach_and_disabled_signal(self):
        from neighborhood_compile import configure_signals
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        data = self.junction_fixture([(0,1)], signal=True)
        j, = data['junctions']
        src = data['roads'][0]['edges'][0]['id']
        j['signal']['approaches'] = [src]
        row = dict(id=j['id'], enabled=True, green=20, yellow=3, all_red=9)
        configure_signals(data, [dict(row, greens={src:12})])
        with TemporaryDirectory() as temp:
            compile_neighborhood(data, temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                engine.get_state(initialize=True)
                def light():
                    c, = engine.get_signals()['signals']
                    phase, = c['phases']
                    self.assertEqual(c['min_green'], 5)
                    return c['cycle_seconds'], phase['color'], phase['green']
                self.assertEqual(light(), (24, 'G', 12))
                engine.step(12)
                self.assertEqual(light(), (24, 'Y', 12))
                engine.step(3)
                self.assertEqual(light(), (24, 'R', 12))
                engine.step(9)
                engine.set_cycle(0, [8], 24, yellow=2, all_red=5)
                self.assertEqual(light(), (15, 'G', 8))
        configure_signals(data, [dict(row, enabled=False)])
        with TemporaryDirectory() as temp:
            compile_neighborhood(data, temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                engine.get_state(initialize=True)
                self.assertEqual(engine.get_signals()['signals'], [])

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_conflict_free_concurrency_and_merge_fairness(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        for pairs, signal in [([(0,1),(2,3),(4,5)],False), ([(0,1),(4,1)],False),
                              ([(0,1),(2,3),(4,5)],True)]:
            with self.subTest(pairs=pairs,signal=signal), TemporaryDirectory() as temp:
                data = self.junction_fixture(pairs,signal=signal)
                compile_neighborhood(data,temp)
                with EngineClient(exe, Path(temp), seed=723) as engine:
                    seen, passed, entered, concurrent = {}, defaultdict(int), set(), False
                    for _ in range(360):
                        lights = {a['link_id']:p['color'] for s in engine.get_signals()['signals']
                                  for p in s['phases'] for a in p['approaches']} if signal else {}
                        active = []
                        for v in engine.step()['vehicles']:
                            if not v['in_cross']:
                                seen[v['id']] = v['link_id']
                                continue
                            active.append(seen[v['id']])
                            if v['id'] not in entered:
                                if signal:
                                    self.assertEqual(lights[seen[v['id']]], 'G')
                                passed[seen[v['id']]] += 1
                                entered.add(v['id'])
                        if len(active)>1:
                            self.assertFalse(signal)
                            self.assertEqual(sorted(active), [0,2])
                            concurrent = True
                    self.assertEqual(concurrent, len(pairs)==3 and not signal)
                    self.assertTrue(all(passed[a]>=8 for a,b in pairs),passed)
                    if len(pairs)==2:
                        self.assertLessEqual(abs(passed[0]-passed[4]),3,passed)

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_congested_ring_drains_without_deleting_cars(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        ring = [(-22,-22),(22,-22),(22,22),(-22,22)]
        points = ring + [(x*5,y*5) for x,y in ring]
        ways = [[1,2],[2,3],[3,4],[4,1]]
        for i in range(1,5):
            ways.extend([[i+4,i],[i,i+4]])
        data = self.junction_fixture([(4,11),(6,5),(8,7),(10,9)],points,ways,rate=18)
        with TemporaryDirectory() as temp:
            compile_neighborhood(data,temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                for _ in range(10):
                    s = engine.step(120)
                    self.assertEqual(s['active_vehicles']+s['exited_vehicles'],s['generated_vehicles'])
                    self.assertGreater(s['exited_vehicles'],0)
                for entry in s['editable_origins']:
                    engine.set_demand(entry['link_id'],0,s['step'])
                end = engine.step(1200)
                self.assertEqual(end['active_vehicles'],0)
                self.assertEqual(end['exited_vehicles'],s['generated_vehicles'])
                self.assertEqual(sum(end['exits_by_link'].values()),end['exited_vehicles'])
                self.assertEqual(sum(end['generated_by_link'].values()),end['generated_vehicles'])
                self.assertTrue(all(end['generated_by_link'].values()))
                self.assertEqual({int(k) for k,v in end['exits_by_link'].items() if v},{5,7,9,11})

    def test_lane_rules_follow_signs_then_apply_right_hand_fallback(self):
        def turns(tags, *restrictions, **options):
            preview = self.approach(tags, *restrictions, **options)
            return {m['turn']: m['lanes'] for m in preview['movements'] if m['enabled']}

        self.assertEqual(turns({'lanes':'4'}), {'left':[0], 'through':[0,1,2,3], 'right':[3]})
        self.assertEqual(turns({'lanes':'1'}), {'left':[0], 'through':[0], 'right':[0]})
        self.assertEqual(turns({'lanes':'3', 'motor_vehicle:lanes':'no|yes|yes'})['left'], [1])
        self.assertNotIn('left', turns({'lanes':'4'}, allow_left=False))
        marked = {'lanes':'4', 'turn:lanes':'left | through | through; right | right'}
        self.assertEqual(turns(marked, allow_left=False), {'left':[0], 'through':[1,2], 'right':[2,3]})
        self.assertEqual(turns({'turn:lanes':'left||through'}), {'left':[0], 'through':[2]})
        self.assertEqual(turns({'turn:lanes':'through|'}), {'through':[0], 'right':[1]})
        self.assertEqual(turns({'lanes':'2', 'turn:lanes':'through|right|right'}), {})
        self.assertEqual(turns({'lanes':'3', 'motor_vehicle:lanes':'yes|yes|no'}),
                         {'left':[0], 'through':[0,1], 'right':[1]})
        restriction = dict(type='relation', id=101, tags={'type':'restriction', 'restriction':'no_right_turn'},
                           members=[dict(type='way', role='from', ref=10), dict(type='node', role='via', ref=2),
                                    dict(type='way', role='to', ref=13)])
        self.assertEqual(turns(marked, restriction), {'left':[0], 'through':[1,2]})
        restriction['tags']['restriction'] = 'only_right_turn'
        self.assertEqual(turns(marked, restriction), {'right':[2,3]})

    def test_driver_order_on_reverse_and_two_way_streets(self):
        preview = self.approach({'oneway':'no', 'lanes':'5', 'lanes:forward':'3', 'lanes:backward':'2',
                                 'turn:lanes:forward':'left|through|right', 'turn:lanes:backward':'through|right'})
        forward, backward = preview['roads'][0]['edges']
        self.assertEqual(forward['lane_turns'], [['left'], ['through'], ['right']])
        self.assertEqual(backward['lane_turns'], [['through'], ['right']])
        preview = self.approach({'oneway':'-1', 'lanes':'2', 'turn:lanes':'left|right',
                                 'turn:lanes:backward':'through|through;right'})
        reverse, = preview['roads'][0]['edges']
        self.assertEqual(reverse['sign'], -1)
        self.assertEqual(reverse['lane_turns'], [['through'], ['through', 'right']])

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_real_vehicles_obey_marked_and_unmarked_turn_lanes(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        for tags, expected in [({'lanes':'4'}, {1:{0}, 2:{0,1,2,3}, 3:{3}}),
                               ({'turn:lanes':'left|through|through;right'}, {1:{0}, 2:{1,2}, 3:{2}})]:
            with self.subTest(tags=tags), TemporaryDirectory() as temp:
                compile_neighborhood(self.approach(tags), temp)
                scenario = Path(temp)
                xml = ET.parse(scenario / 'road.xml')
                masks = {int(m.get('target')): int(m.get('lanes')) for m in xml.findall('Cross/Movement')}
                self.assertEqual(masks, {dest:sum(1 << i for i in lanes) for dest,lanes in expected.items()})
                with EngineClient(exe, scenario, seed=723) as engine:
                    entered, observed = {}, set()
                    for _ in range(210):
                        for v in engine.step()['vehicles']:
                            if v['in_cross']:
                                continue
                            if v['link_id'] == 0:
                                entered[v['id']] = v['lane_id']
                            elif v['id'] in entered:
                                self.assertIn(entered.pop(v['id']), expected[v['link_id']])
                                self.assertEqual(v['link_id'], v['destination_link_id'])
                                observed.add(v['link_id'])
                    self.assertEqual(observed, set(expected))

    def test_crosswalks_require_explicit_markings_on_the_selected_way(self):
        coords = [(-.001, 0), (-.00031, 0), (.0004, 0), (.001, 0),
                  (-.00031, -.001), (-.00031, .001), (-.00031, -.0009), (-.00031, .0009)]
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x, y) in enumerate(coords, 1)]
        street = dict(type='way', id=10, nodes=[1, 2, 3, 4], tags={'highway': 'primary'})
        bridge = dict(type='way', id=11, nodes=[7, 8], tags={'highway': 'primary', 'layer': '1'})
        path = dict(type='way', id=12, nodes=[5, 2, 6],
                    tags={'highway': 'footway', 'footway': 'crossing', 'crossing:markings': 'zebra'})

        def markings(*extra):
            result = neighborhood(nodes + [street, bridge, *extra], (-.002, -.002, .002, .002),
                                  road_types=['primary'])
            return [(r['way_id'], c) for r in result['roads'] for c in r.get('crossings', [])]

        nodes[2]['tags'] = {'highway': 'traffic_signals'}
        self.assertEqual(markings(), [])
        self.assertEqual(markings(dict(path, nodes=[5, 6])), [])  # XY intersection alone
        [(road, mark)] = markings(path)
        self.assertEqual((road, mark['node'], mark['way']), (10, 2, 12))
        self.assertAlmostEqual(mark['point'][0], .00169*111195)
        self.assertAlmostEqual(mark['point'][1], .002*111195)
        self.assertAlmostEqual(mark['axis'][0], 0)
        nodes[1]['tags'] = {'highway': 'crossing', 'crossing': 'marked'}
        self.assertEqual(len(markings()), 1)
        self.assertEqual(len(markings(path, dict(path, id=13))), 1)
        nodes[1]['tags']['crossing:markings'] = 'no'
        self.assertEqual(markings(path), [])
        nodes[1]['tags'] = {'highway': 'crossing', 'crossing': 'unmarked'}
        self.assertEqual(markings(path), [])
        nodes[1]['tags'] = {'highway':'crossing', 'crossing:markings':'zebra'}
        street['tags']['foot'] = 'no'
        self.assertEqual(markings(), [])
        self.assertEqual(len(markings(path)), 1)  # explicit path across the street
        del street['tags']['foot']
        for extra in ({'layer':'2', 'bridge':'yes'}, {'layer':'-1', 'tunnel':'yes'}, {'foot':'no'}):
            with self.subTest(extra=extra):
                elevated = dict(bridge, nodes=[7, 2, 8], tags={'highway':'primary', **extra})
                self.assertTrue(all(way == 10 for way, mark in markings(dict(elevated, id=15), path)))
        street['tags'].update(bridge='yes', layer='2')
        self.assertEqual(markings(path), [])
        nodes[1]['tags']['layer'] = '2'
        self.assertEqual(len(markings(path)), 1)
        street['tags']['foot'] = 'no'
        self.assertEqual(markings(path), [])

    def test_road_types_filter_before_splitting_and_boundary_completion(self):
        coords = [(-.001, 0), (0, 0), (.0006, 0), (.001, 0), (0, .001), (.0006, .001)]
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x, y) in enumerate(coords, 1)]
        ways = [dict(type='way', id=i, nodes=refs, tags={'highway': kind})
                for i, (kind, refs) in enumerate([('primary', [1, 2, 3, 4]), ('service', [2, 5]),
                                                   ('primary_link', [3, 6])], 10)]
        bounds = (-.002, -.002, .0005, .002)
        full = neighborhood(nodes + ways, bounds, complete_edges=True)
        self.assertEqual(full['road_type_counts'], {'primary': 1, 'service': 1})
        self.assertEqual(full['junctions'][0]['id'], '2')
        filtered = neighborhood(nodes + ways, bounds, complete_edges=True, road_types=['primary'])
        self.assertEqual(filtered['road_type_counts'], full['road_type_counts'])
        self.assertEqual(filtered['junctions'], [])
        self.assertEqual(len(filtered['roads']), 1)
        self.assertEqual(filtered['roads'][0]['completed'][0]['node'], 4)
        self.assertEqual(len(filtered['reference_paths']), 1)
        self.assertEqual(filtered['movements'], [])

    def test_ramp_chains_require_a_real_connection(self):
        coords = [(0, 0), (.001, 0), (.001, .001), (.002, .001),
                  (.0005, -.001), (.0005, .001), (.0005, .002)]
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x,y) in enumerate(coords)]
        ways = [dict(type='way', id=i, nodes=refs,
                     tags=dict(highway='primary' if i == 10 else 'primary_link'))
                for i, refs in enumerate([[0,1], [1,2], [2,3], [4,5], [5,6]], 10)]
        result = neighborhood(nodes+ways, (-.003,-.003,.003,.003),
                              road_types=['primary','primary_link'], complete_edges=True)
        self.assertEqual([r['way_id'] for r in result['roads']], [10, 11, 12])
        self.assertEqual(result['excluded_ramps'], ['13', '14'])
        nodes.append(dict(type='node', id=7, lon=.0005, lat=.004))
        ways[-1]['nodes'].append(7)
        ways[0]['nodes'].append(7)
        result = neighborhood(nodes+ways, (-.003,-.003,.003,.003),
                              road_types=['primary','primary_link'], complete_edges=True)
        self.assertEqual(result['excluded_ramps'], ['13', '14'])
        self.assertEqual(sum('仅在框外' in i['reason'] for i in result['issues']), 2)

    def test_same_link_trial_is_opt_in_only_when_through_routes_exist(self):
        street = dict(name='local', edges=[dict(id='only', source='a', target='b')])
        preview = dict(roads=[street], movements=[], junctions=[])
        self.assertEqual(select_routes(preview)[0], {'only':['only']})
        preview['roads'].append(dict(name='main', edges=[dict(id='in', source='c', target='j'),
                                                       dict(id='out', source='j', target='d')]))
        preview['junctions'].append(dict(id='j'))
        preview['movements'].append(dict(enabled=True, source='in', target='out'))
        self.assertTrue(boundary_options(preview)['entries'][0]['isolated'])
        self.assertEqual(select_routes(preview)[0], {'in':['out']})
        preview['boundary_assignments'] = [dict(entry='only', exits=['only'], rate=3)]
        self.assertEqual(select_routes(preview), ({'only':['only']}, {'only':3}))

    def test_road_types_reuse_original_data_and_preserve_turn_rules(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path(temp) / 'engine.exe', data_dir=temp)) as sandbox:
            with patch('sandbox_server.fetch_ways', return_value=self.elements) as fetch:
                full = sandbox.preview_neighborhood(dict(selection=','.join(map(str, BOUNDS)),
                                                          complete_edges=True))
                self.assertTrue(full['allow_unmarked_left'])
                selected = ['secondary', 'tertiary']
                filtered = sandbox.preview_neighborhood(dict(preview_id=full['preview_id'], road_types=selected))
                self.assertTrue(filtered['allow_unmarked_left'])
                self.assertEqual(filtered['road_type_counts'], full['road_type_counts'])
                self.assertEqual(len(filtered['roads']), 13)
                adjusted = sandbox.preview_neighborhood(dict(preview_id=filtered['preview_id'], allow_left=False))
                self.assertEqual(adjusted['road_types'], selected)
                self.assertEqual({r['tags']['highway'] for r in adjusted['roads']}, set(selected))
                kept = {e['id'] for r in adjusted['roads'] for e in r['edges']}
                self.assertTrue(all({m['source'], m['target']} <= kept for m in adjusted['movements']))
                self.assertTrue(all(e['id'] in kept for e in adjusted['boundaries']['entries']))
                restored = sandbox.preview_neighborhood(dict(preview_id=adjusted['preview_id'],
                                                              road_types=sorted(HIGHWAYS)))
                self.assertFalse(restored['allow_unmarked_left'])
                self.assertEqual(restored['roads'], full['roads'])
                fetch.assert_called_once()

    def test_road_type_input_validation_and_empty_result(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path(temp) / 'engine.exe', data_dir=temp)) as sandbox:
            request = dict(selection=','.join(map(str, BOUNDS)), preset='duboce', complete_edges=True)
            for invalid in (None, [], 'primary', ['cycleway'], ['primary', 'primary'], [{}], [1]):
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, '道路等级'):
                    sandbox.preview_neighborhood(dict(request, road_types=invalid))
            empty = sandbox.preview_neighborhood(dict(request, road_types=['motorway']))
            self.assertFalse(empty['roads'])
            self.assertFalse(empty['boundaries']['entries'])
            self.assertTrue(empty['road_type_counts']['residential'])
            restored = sandbox.preview_neighborhood(dict(preview_id=empty['preview_id'], road_types=['residential']))
            self.assertTrue(restored['roads'])

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_road_type_filter_applies_to_compiled_upload(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp, closing(Sandbox(exe, data_dir=temp)) as sandbox:
            upload = sandbox.upload_neighborhood(dict(filename=FIXTURE.name,
                                                      data_base64=b64encode(FIXTURE.read_bytes()).decode()))
            preview = sandbox.preview_neighborhood(dict(selection=','.join(map(str, BOUNDS)),
                                                         upload_id=upload['upload_id'], complete_edges=True,
                                                         road_types=['residential']))
            job = sandbox.compile_neighborhood({'preview_id': preview['preview_id']})
            path = sandbox.map_jobs.artifact(job['job_id'], 'road.xml')
            allowed = {w['id'] for w in self.elements if w['type'] == 'way'
                       and w.get('tags', {}).get('highway') == 'residential'}
            links = ET.parse(path).findall('Link')
            self.assertTrue(links)
            self.assertTrue(all(int(link.findtext('Object_Label').split('-')[1]) in allowed for link in links))
            with EngineClient(exe, path.parent, seed=723) as engine:
                self.assertGreater(engine.step(120)['exited_vehicles'], 0)

    def test_incoming_signal_requires_connected_approach_and_matching_direction(self):
        coords = [(-.001,0),(-.0001,0),(0,0),(.001,0),(0,-.001),(0,.001)]
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i,(x,y) in enumerate(coords,1)]
        ways = [dict(type='way',id=i,nodes=path,tags={'highway':'residential'})
                for i,path in enumerate([[1,2,3,4],[5,3,6]],10)]
        def signal(**tags):
            nodes[1]['tags'] = dict(highway='traffic_signals', **tags)
            data = neighborhood(nodes + ways, (-.002,-.002,.002,.002))
            return next(j['signal'] for j in data['junctions'] if j['id']=='3')
        self.assertEqual(signal()['tagged_nodes'], ['2'])
        self.assertFalse(signal(**{'traffic_signals:direction':'backward'})['tagged'])
        self.assertFalse(signal(crossing='traffic_signals')['tagged'])
        nodes[1]['lon'] = -.0004
        self.assertFalse(signal()['tagged'])
        self.assertEqual(signal(**{'traffic_signals:direction':'forward'})['tagged_nodes'], ['2'])
        ways[0]['tags']['oneway'] = 'yes'
        self.assertEqual(signal()['tagged_nodes'], ['2'])
        self.assertFalse(signal(**{'traffic_signals:direction':'backward'})['tagged'])

    def test_midblock_signal_keeps_its_own_position_and_travel_direction(self):
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i,(x,y) in enumerate(
            [(-.003,0),(-.0015,0),(-.0003,0),(0,0),(.001,0),(0,-.001),(0,.001)],1)]
        for i in (1,2):
            nodes[i]['tags'] = {'highway':'traffic_signals','traffic_signals:direction':'forward'}
        ways = [dict(type='way', id=i, nodes=path, tags={'highway':'primary'})
                for i,path in enumerate([[1,2,3,4,5],[6,4,7]],10)]
        data = neighborhood(nodes+ways, (-.004,-.002,.002,.002))
        signals = {j['id']:j['signal'] for j in data['junctions'] if j['signal']['tagged']}
        self.assertEqual({k:s['tagged_nodes'] for k,s in signals.items()}, {'2':['2'],'4':['3']})
        with TemporaryDirectory() as folder:
            compile_neighborhood(data, Path(folder))
            xml = ET.parse(Path(folder)/'road.xml')
            lights = xml.findall(".//Cross[Object_Label='2']/SignalApproach")
            self.assertEqual(len(lights), 1)
            source = xml.findall('Link')[int(lights[0].get('source'))]
            self.assertTrue(source.findtext('Object_Label').endswith('-f'))

    def test_duboce_crossings_and_restrictions(self):
        preview = self.preview()
        named = set()
        for junction in preview['junctions']:
            names = {road['tags']['name'] for road in preview['roads']
                     if junction['id'] in road['endpoints'] and 'name' in road['tags']}
            if junction['arms'] >= 3 and len(names) > 1:
                named.add(junction['id'])
        self.assertEqual(named, CROSSINGS)
        reordered = prepare_gates(neighborhood(list(reversed(self.elements)), BOUNDS))
        self.assertEqual(preview, reordered)
        self.assertTrue(any(j['signal']['tagged'] for j in preview['junctions']))
        original = [move for move in preview['movements'] if move['reason'] and move['reason'].startswith('OSM 转向限制')]
        self.assertTrue(original)
        for road in preview['roads']:
            for edge in road['edges']:
                if road['tags'].get('oneway') in ('yes', '-1'):
                    self.assertEqual(edge['sign'], 1 if road['tags']['oneway'] == 'yes' else -1)
                self.assertGreaterEqual(len(edge['gates']), 2)
        self.assertTrue(preview['issues'])
        self.assertEqual(preview, self.preview(allow_left=True))
        allowed = {(m['source'], m['target']) for m in preview['movements'] if m['enabled']}
        disabled = self.preview(allow_left=False)['movements']
        self.assertTrue(any((m['source'], m['target']) in allowed for m in disabled
                            if m['turn'] == 'left' and not m['enabled']))
        self.assertTrue(all((m['source'], m['target']) not in allowed for m in original))

    def test_online_and_file_share_preview(self):
        with TemporaryDirectory() as temp, patch('sandbox_server.fetch_ways', return_value=self.elements):
            sandbox = Sandbox(Path(temp) / 'engine.exe', data_dir=temp)
            self.addCleanup(sandbox.close)
            request = {'selection': ','.join(map(str, BOUNDS))}
            online = sandbox.preview_neighborhood(request)
            osm_xml = to_osm_xml(self.elements)
            for filename, data in [('district.osm', osm_xml), ('district.xml', osm_xml),
                                   ('district.json', FIXTURE.read_bytes()), ('district.txt', osm_xml),
                                   ('overpass.txt', b'\xef\xbb\xbf' + FIXTURE.read_bytes())]:
                upload = sandbox.upload_neighborhood({'filename': filename, 'data_base64': b64encode(data).decode()})
                self.assertTrue(upload['overview'])
                local = sandbox.preview_neighborhood(dict(request, upload_id=upload['upload_id']))
                self.assertEqual({k: v for k, v in online.items() if k != 'preview_id'},
                                 {k: v for k, v in local.items() if k != 'preview_id'})

    def test_duboce_crop_keeps_complete_blocks(self):
        with TemporaryDirectory() as temp, patch('sandbox_server.fetch_ways') as fetch:
            with closing(Sandbox(Path(temp) / 'engine.exe', data_dir=temp)) as sandbox:
                for bounds in (BOUNDS, (-122.4235, 37.7678, -122.4211, 37.7701)):
                    preview = sandbox.preview_neighborhood({'selection': ','.join(map(str, bounds)), 'preset': 'duboce'})
                    self.assertIn('离线样例', preview['source'])
                    self.assertTrue(preview['overview'])
                    self.assertTrue(any('截断' in issue['reason'] for issue in preview['issues']))
                    self.assertFalse(any('中心路网断开' in issue['reason'] for issue in preview['issues']))
                    self.assertEqual(len(preview['roads']), 34 if bounds == BOUNDS else 25)
                    self.assertTrue({397085179, 1300547235} <= {r['way_id'] for r in preview['roads']})
                    for road in preview['roads']:
                        for edge in road['edges']:
                            if math.dist(edge['points'][0], edge['points'][-1]) <= 10:
                                self.assertEqual(edge['gates'], edge['points'])
                    self.assert_connected(preview['roads'])
                    self.assertTrue(all(not endpoint.startswith('cut:') for r in preview['roads'] for endpoint in r['endpoints']))
                    self.assertGreaterEqual(sum(j['arms'] >= 3 and j['named_crossing'] for j in preview['junctions']), 2)
                    compile_neighborhood(preview, temp)
                    self.assertEqual(load_geometry(Path(temp))['lane_width'], 3.5)
                fetch.assert_not_called()

    def test_center_and_full_selection_expose_different_junctions(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path('engine.exe'), data_dir=temp)) as sandbox:
            request = {'selection': ','.join(map(str, BOUNDS)), 'preset':'duboce'}
            center = sandbox.preview_neighborhood(request)
            full = sandbox.preview_neighborhood(dict(request, center_only=False))
            def named(p):
                return {j['id'] for j in p['junctions'] if j['arms'] >= 3 and j.get('named_crossing')}
            self.assertEqual(named(center), CROSSINGS - {'65307645','65314345','65314351'})
            self.assertEqual(named(full), CROSSINGS)
            self.assertIn('65314345', named(full))
            self.assertFalse(full['boundaries']['internal'])

    def test_full_crop_preserves_border_when_turns_change(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path('engine.exe'), data_dir=temp)) as sandbox:
            request = {'selection': ','.join(map(str, BOUNDS)), 'preset': 'duboce', 'center_only': False}
            full = sandbox.preview_neighborhood(request)
            self.assertTrue(any(p.startswith('cut:') for r in full['roads'] for p in r['endpoints']))
            updated = sandbox.preview_neighborhood({'preview_id': full['preview_id'], 'allow_left': False})
            self.assertFalse(updated['center_only'])
            self.assertEqual(updated['roads'], full['roads'])
            with self.assertRaises(ValueError):
                sandbox.preview_neighborhood(dict(request, center_only='false'))
            with self.assertRaises(ValueError):
                sandbox.screenshot_neighborhood({'data_base64': '', 'center_only': 0})

    def assert_connected(self, roads):
        pending = [set(road['endpoints']) for road in roads]
        connected = pending.pop()
        while pending:
            adjacent = next((pair for pair in pending if pair & connected), None)
            self.assertIsNotNone(adjacent, pending)
            connected.update(adjacent)
            pending.remove(adjacent)

    def test_cropped_screenshot_keeps_connected_center(self):
        from PIL import Image, ImageDraw
        image = Image.new('RGB', (400, 400), '#e9e7df')
        draw = ImageDraw.Draw(image)
        lines = [[(0, y), (400, y)] for y in (120, 260)]
        lines.extend([[(x, 0), (x, 400)] for x in (110, 270)])
        lines.append([(300, 310), (366, 350)])
        for line in lines:
            draw.line([(x, 399-y) for x, y in line], 'white', 9)
        data = screenshot_preview(png(image), auto_connect=True)
        roads, junctions, movements, issues = (data[k] for k in ('roads', 'junctions', 'movements', 'issues'))
        self.assertEqual((len(roads), len(junctions), len(movements)), (4, 4, 8))
        self.assert_connected(roads)
        self.assertTrue(any('中心路网断开' in issue['reason'] for issue in issues))
        for point in [(110, 120), (270, 120), (110, 260), (270, 260)]:
            self.assertLess(min(math.dist(point, j['point']) for j in junctions), 2)

    def test_boundary_completion_uses_real_nodes_beyond_the_visible_extension(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path('engine.exe'), data_dir=temp)) as sandbox:
            request = {'selection': ','.join(map(str, BOUNDS)), 'preset': 'duboce', 'complete_edges': True}
            preview = sandbox.preview_neighborhood(request)
            self.assertTrue(preview['complete_edges'])
            self.assertFalse(preview['center_only'])
            restored = [road for road in preview['roads'] if road.get('completed')]
            self.assertEqual(len(restored), 13)
            west = next(r for r in restored if r['way_id'] == 341016811)
            self.assertEqual(west['completed'][0]['node'], 65292403)
            self.assertFalse(any(n.startswith('cut:') for r in restored for n in r['endpoints']))
            self.assertLess(west['points'][-1][0], 0)
            self.assertLess(west['completed'][0]['length_m'], 3)
            self.assertFalse(west['completed'][0]['at_crop'])
            self.assertFalse(any(r['truncated'] for r in preview['roads']))
            far, = [r for r in restored if r['completed'][0]['at_crop']]
            self.assertEqual(far['name'], 'Julian Avenue')
            self.assertEqual(far['completed'][0], dict(node=65345370, length_m=281.4, side=1, at_crop=True))
            self.assertEqual(far['points'][-1][1], 0)
            outbound, inbound = far['edges']
            self.assertIn(outbound['id'], {e['id'] for e in preview['boundaries']['exits']})
            self.assertIn(inbound['id'], {e['id'] for e in preview['boundaries']['entries'] if e['reachable']})
            updated = sandbox.preview_neighborhood({'preview_id':preview['preview_id'], 'allow_left':False})
            self.assertTrue(updated['complete_edges'])
            self.assertEqual(updated['roads'], preview['roads'])
            for data in (dict(request, center_only=True), dict(request, complete_edges=1)):
                with self.assertRaises(ValueError):
                    sandbox.preview_neighborhood(data)

    def test_extension_never_interpolates_missing_nodes_or_joins_roads_outside(self):
        bounds = (0, 0, .003, .003)
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x,y) in enumerate(
            [(.001,.001), (.001,.002), (-.0003,.0014), (-.0005,.0015)], 1)]
        ways = [dict(type='way', id=i, nodes=refs, tags={'highway':'residential'})
                for i, refs in enumerate(([1,3,4], [2,3]), 100)]
        network = neighborhood(nodes + ways, bounds, complete_edges=True)
        self.assertFalse(network['junctions'])
        self.assertEqual([road['completed'][0]['node'] for road in network['roads']], [3,3])
        self.assertEqual(len({road['endpoints'][1] for road in network['roads']}), 2)
        missing = neighborhood(nodes[:-1] + ways[:1], bounds, complete_edges=True)
        self.assertTrue(missing['roads'][0]['truncated'])
        self.assertFalse(boundary_options(missing)['entries'])
        self.assertIn('缺少', missing['roads'][0]['cut_reason'])

    def test_reentry_preserves_distinct_gates_without_an_exterior_turn(self):
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x,y) in enumerate(
            [(.001,.001), (-.0003,.0015), (.001,.002)])]
        way = dict(type='way', id=10, nodes=[0,1,2], tags=dict(highway='primary'))
        def read():
            return neighborhood(nodes+[way], (0,0,.003,.003), complete_edges=True)
        data = read()
        self.assertEqual(len(data['roads']), 2)
        self.assertFalse(data['junctions'])
        self.assertEqual(len(boundary_options(data)['entries']), 4)
        for r in data['roads']:
            self.assertFalse(r['truncated'])
            self.assertTrue(r['completed'][0]['reentry'])
            self.assertTrue(r['completed'][0]['at_crop'])
        nodes[1]['tags'] = dict(barrier='gate')
        self.assertFalse(boundary_options(read())['entries'])

    def test_completion_checks_the_whole_tail_after_distance_or_point_limit(self):
        bounds = (0, 0, .003, .003)
        for xs in ([.001, -.0001, -.002, -.003], [.001] + [-i/1e6 for i in range(1, 131)]):
            nodes = [dict(type='node', id=i, lon=x, lat=.001) for i, x in enumerate(xs)]
            way = dict(type='way', id=100, nodes=list(range(len(xs))), tags={'highway':'primary', 'oneway':'-1'})
            def preview(data):
                return neighborhood([way, *data], bounds, complete_edges=True)
            with self.subTest(points=len(xs)):
                road, = preview(nodes)['roads']
                self.assertTrue(road['completed'][0]['at_crop'])
                self.assertEqual(road['completed'][0]['node'], len(xs)-1)
                self.assertEqual(road['points'], [(111, 111), (0, 111)])
                self.assertEqual([e['sign'] for e in road['edges']], [-1])
                for tail in ([], [dict(nodes[-1], tags={'barrier':'gate'})],
                             [dict(nodes[-1], tags={'access':'private'})], [dict(nodes[-1], lon=.002)]):
                    rejected = preview(nodes[:-1] + tail)
                    self.assertTrue(rejected['roads'][0]['truncated'])
                    self.assertFalse(boundary_options(rejected)['entries'])

    def test_real_node_on_frame_uses_original_way_without_crossing_gaps(self):
        nodes = [dict(type='node', id=i, lon=x, lat=.001)
                 for i,x in enumerate([-.004, 0, .001], 1)]
        def read(refs):
            way = dict(type='way', id=10, nodes=refs, tags={'highway':'primary'})
            return neighborhood(nodes + [way], (0, 0, .003, .003), complete_edges=True)['roads'][0]
        self.assertFalse(read([2,3])['truncated'])
        self.assertEqual(read([1,2,3])['completed'][0]['node'], 1)
        self.assertTrue(read([3,2,1])['completed'][0]['at_crop'])
        self.assertTrue(read([3,2,99])['truncated'])

    def test_structures_join_only_at_confirmed_approaches(self):
        bounds = (-.003, -.003, .003, .003)
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x,y) in enumerate(
            [(-.002,0), (0,0), (.002,0), (0,-.002), (0,.002)], 1)]
        def way(i, refs, **tags):
            return dict(type='way', id=i, nodes=refs, tags=dict(highway='secondary', **tags))
        approach = way(10, [1,2], name='Approach')
        for tag in ('bridge', 'tunnel'):
            span = way(11, [2,3], name='Span', **{tag:'yes'})
            network = neighborhood(nodes + [approach, span], bounds)
            self.assertEqual(sum(m['enabled'] for m in network['movements']), 2)
            banned = dict(type='relation', id=12, tags=dict(type='restriction', restriction='no_straight_on'),
                          members=[dict(type='way', ref=10, role='from'), dict(type='node', ref=2, role='via'),
                                   dict(type='way', ref=11, role='to')])
            restricted = neighborhood(nodes + [approach, span, banned], bounds)
            self.assertEqual(sum(m['enabled'] for m in restricted['movements']), 1)
            crossing = neighborhood(nodes + [way(10, [4,5]), way(11, [1,3], **{tag:'yes'})], bounds)
            self.assertFalse(crossing['junctions'])
            crossing = neighborhood(nodes + [way(10, [4,2,5]), way(11, [1,2,3], **{tag:'yes'})], bounds)
            self.assertTrue(all(m['turn']=='through' for m in crossing['movements'] if m['enabled']))

    def test_boundary_exit_lists_are_validated_and_share_one_demand(self):
        preview = self.preview(complete_edges=True)
        entry = next(e for e in boundary_options(preview)['entries'] if len(e['reachable']) >= 3)
        key = entry['id']
        a, b = entry['reachable'][:2]
        def selected(exits):
            return dict(preview, boundary_assignments=[dict(entry=key, exits=exits, rate=11)])
        self.assertEqual(select_routes(preview)[0][key], entry['reachable'])
        for bad in ([], [a,a], [b,'unknown'], [a,{}], a, None):
            with self.assertRaises(ValueError):
                select_routes(selected(bad))
        with TemporaryDirectory() as temp:
            path = compile_neighborhood(selected([a,b]), temp)
            manifest = json.loads((path/'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['destinations'], {key:[a,b]})
            od = ET.parse(path/'od.xml')
            self.assertEqual(sum(int(flow.findtext('demand')) for flow in od.findall('flow')), 11)
            origin = od.find(f'OD/orgin[orginID="{entry["link_id"]}"]')
            self.assertEqual(origin.get('allocation'), 'round_robin')
            self.assertEqual([(int(d.findtext('dest')), float(d.findtext('percent'))) for d in origin.findall('dist')],
                             [(manifest['edge_ids'][t], .5) for t in (a,b)])

    def test_cut_directions_cannot_spawn_but_may_remain_destinations(self):
        preview = self.preview()
        cut = {e['id'] for r in preview['roads'] if r['truncated'] for e in r['edges']}
        self.assertEqual(len(cut), 22)
        options = boundary_options(preview)
        self.assertTrue(cut.isdisjoint(e['id'] for e in options['entries']))
        destinations, _ = select_routes(preview)
        self.assertTrue(cut.intersection(target for row in destinations.values() for target in row))
        for edge in cut:
            with self.assertRaises(ValueError):
                select_routes(dict(preview, boundary_assignments=[{'entry':edge, 'exit':edge, 'rate':20}]))
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            data = ET.parse(Path(temp)/'road.xml')
            links = [link for link in data.findall('Link') if link.findtext('Object_Label') in cut]
            self.assertEqual(len(links), len(cut))
            self.assertTrue(all(link.findtext('Is_Origin') == '0' for link in links))
            self.assertTrue(any(link.findtext('Is_Dest') == '1' for link in links))
        # Even a sole straight way with no in-frame junction cannot become
        # an internal source when both ends were cut.
        only = dict(preview, roads=[r for r in preview['roads'] if r['truncated']], movements=[])
        self.assertEqual(boundary_options(only)['entries'], [])
        with self.assertRaisesRegex(ValueError, '截断'):
            select_routes(only)

    def test_osm_discards_edges_cut_at_either_end_and_preserves_diagonal(self):
        nodes = [(0, .002), (.002, .002), (.005, .005), (.009, .009), (.012, .009),
                 (.005, .007), (.009, 0), (.009, .012), (.007, .009)]
        elements = [dict(type='node', id=i, lon=x, lat=y) for i, (x, y) in enumerate(nodes, 1)]
        for way_id, refs in enumerate(([1, 2, 3, 4, 5], [3, 6], [7, 8], [4, 9]), 100):
            elements.append(dict(type='way', id=way_id, nodes=refs, tags={'highway': 'residential'}))
        preview = neighborhood(elements, (.001, .001, .011, .011), center_only=True)
        self.assertEqual({road['way_id'] for road in preview['roads']}, {100, 101, 103})
        diagonal = next(road for road in preview['roads'] if road['way_id'] == 100)
        self.assertEqual(diagonal['endpoints'], ('3', '4'))
        self.assertEqual(diagonal['points'][0][0], diagonal['points'][0][1])
        self.assertEqual(diagonal['points'][1][0], diagonal['points'][1][1])
        self.assertEqual(sum('截断' in issue['reason'] for issue in preview['issues']), 3)

    def test_pbf_and_rejected_inputs(self):
        from osmium import SimpleWriter
        from osmium.osm import mutable
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'city.osm.pbf'
            with SimpleWriter(str(path)) as writer:
                writer.add_node(mutable.Node(id=1, location=(-122.422, 37.769)))
                writer.add_node(mutable.Node(id=2, location=(-122.4215, 37.769)))
                writer.add_way(mutable.Way(id=1, nodes=[1, 2], tags={'highway': 'residential', 'oneway': '-1'}))
            with closing(Sandbox(Path(temp) / 'engine.exe', data_dir=temp)) as sandbox:
                upload = sandbox.upload_neighborhood({'filename': path.name, 'data_base64': b64encode(path.read_bytes()).decode()})
                preview = sandbox.preview_neighborhood({'selection': ','.join(map(str, BOUNDS)), 'upload_id': upload['upload_id']})
            self.assertEqual([edge['sign'] for road in preview['roads'] for edge in road['edges']], [-1])
            compile_neighborhood(preview, temp)
        with self.assertRaisesRegex(ValueError, 'DTD'):
            read_extract(b'<!DOCTYPE osm [<!ENTITY entity "text">]><osm/>', 'a.osm')
        with self.assertRaisesRegex(ValueError, 'OSC'):
            read_extract(b'<osmChange/>', 'a.osc')

    def test_windows_connect_proxy(self):
        endpoint = 'https://overpass.example/api/interpreter'
        settings = {'http': 'http://127.0.0.1:7897', 'https': 'https://127.0.0.1:7897'}
        with patch('osm_roadnet.getproxies', return_value=settings):
            with patch('osm_roadnet.proxy_bypass', return_value=False):
                self.assertEqual(windows_https_proxy(endpoint), settings['http'])
            with patch('osm_roadnet.proxy_bypass', return_value=True):
                self.assertIsNone(windows_https_proxy(endpoint))

    def test_osc_requires_matching_base_version(self):
        base = read_extract(b'<osm><node id="1" version="2" lon="1" lat="2"/></osm>', 'base.osm')
        change = b'<osmChange><modify><node id="1" version="3" lon="2" lat="2"/></modify></osmChange>'
        self.assertEqual(apply_change(base, change)[0]['lon'], 2)
        self.assertEqual(base[0]['lon'], 1)
        with self.assertRaisesRegex(ValueError, '版本'):
            apply_change(base, change.replace(b'version="3"', b'version="5"'))
        with self.assertRaisesRegex(ValueError, '底图'):
            apply_change(base, change.replace(b'id="1"', b'id="9"'))

    def test_upload_base_with_osc_and_preview(self):
        base = (b'<osm><node id="1" version="2" lon="-122.422" lat="37.769"/>'
                b'<node id="2" lon="-122.4215" lat="37.769"/>'
                b'<way id="2"><nd ref="1"/><nd ref="2"/><tag k="highway" v="residential"/></way></osm>')
        change = b'<osmChange><modify><node id="1" version="3" lon="-122.4225" lat="37.769"/></modify></osmChange>'
        with TemporaryDirectory() as temp, closing(Sandbox(Path(temp) / 'engine.exe', data_dir=temp)) as sandbox:
            upload = sandbox.upload_neighborhood({'filename': 'base.osm', 'data_base64': b64encode(base).decode(),
                                                  'change_base64': b64encode(change).decode()})
            preview = sandbox.preview_neighborhood({'selection': ','.join(map(str, BOUNDS)), 'upload_id': upload['upload_id']})
            self.assertEqual(preview['source'], 'OpenStreetMap（底图 + OSC）')
            self.assertAlmostEqual(math.dist(*preview['roads'][0]['points']), 88, delta=1)
            compile_neighborhood(preview, temp)

    def test_screenshot_grade_separation_and_confirmed_ramp(self):
        from PIL import Image, ImageDraw
        image = Image.new('RGB', (460, 300), '#314937')
        draw = ImageDraw.Draw(image)
        draw.line([(15, 145), (445, 145)], fill='#eeeeee', width=15)
        draw.line([(205, 15), (205, 280)], fill='#ffdb93', width=17)
        draw.line([(283, 145), (355, 55)], fill='#ffdb93', width=10)
        output = BytesIO()
        image.save(output, format='PNG')
        preview = screenshot_preview(output.getvalue())
        self.assertGreaterEqual(len(preview['roads']), 3)
        self.assertTrue(any(item['kind'] == 'connection' for item in preview['issues']))
        self.assertEqual(preview['movements'], [])
        self.assertEqual(len({node for road in preview['roads'] for node in road['endpoints']}), len(preview['roads']) * 2)

        # Known endpoints exercise confirmation independently of raster detection accuracy.
        def road(i, start, end):
            source, target = f'{i}-a', f'{i}-b'
            return dict(way_id=i, name=str(i), points=[start, end], endpoints=[source, target],
                        layer='未知', layer_source='待核对',
                        edges=[dict(id=str(i), source=source, target=target, sign=1,
                                    points=[start, end], lanes=1, speed_mps=12)])
        base = dict(roads=[road(1, (20, 20), (70, 20)), road(2, (72, 21), (125, 55)),
                           road(3, (126, 57), (200, 57)), road(4, (200, 45), (200, 160))],
                    issues=[], movements=[], junctions=[])
        reviews = [dict(id=i, level=level, reverse=False)
                   for i, level in enumerate(['ground', 'ramp', 'elevated', 'ground'], 1)]
        with self.assertRaisesRegex(ValueError, '层级'):
            review_screenshot(base, reviews, [{'from': 3, 'to': 4}])
        revised = review_screenshot(base, reviews, [{'from': 1, 'to': 2}, {'from': 2, 'to': 3}])
        self.assertEqual([(m['source'], m['target']) for m in revised['movements']], [('1', '2'), ('2', '3')])
        self.assertFalse(any('4' in (m['source'], m['target']) for m in revised['movements']))
        with TemporaryDirectory() as temp:
            compile_neighborhood(dict(revised, source='本地截图'), temp)
            manifest = json.loads((Path(temp) / 'manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['destinations']['1'], '3')

    def test_cropped_screenshot_formats_and_rotated_grids(self):
        for angle, fmt in ((0, 'PNG'), (11, 'PNG'), (23, 'JPEG'), (34, 'WEBP'), (45, 'PNG')):
            with self.subTest(angle=angle, format=fmt):
                data = grid_image(angle, fmt)
                preview = screenshot_preview(data, crop=[70, 70, 490, 490], auto_connect=True)
                self.assertEqual(preview['image_size'], [420, 420])
                self.assertEqual(len(preview['roads']), 4)
                self.assertEqual(len(preview['junctions']), 4)
                self.assertEqual(len(preview['movements']), 8)
                cosine, sine = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                for x in (-68, 68):
                    for y in (-68, 68):
                        expected = (210 + cosine*x - sine*y, 209 - sine*x - cosine*y)
                        self.assertLess(min(math.dist(j['point'], expected) for j in preview['junctions']), 5)
                self.assertTrue(all(110 <= coordinate <= 310 for r in preview['roads']
                                    for point in r['points'] for coordinate in point))
                self.assertEqual(sum('截断' in issue['reason'] for issue in preview['issues']), 8)
                self.assertTrue(all(len(r['edges']) == 2 for r in preview['roads']))
                with TemporaryDirectory() as temp:
                    compile_neighborhood(preview, temp)
                    manifest = json.loads((Path(temp) / 'manifest.json').read_text(encoding='utf-8'))
                    self.assertTrue(manifest['trial_internal_od'])
                    self.assertEqual(len(manifest['destinations']), 1)
        with self.assertRaisesRegex(ValueError, '选区'):
            screenshot_preview(data, crop=[-1, 10, 200, 200], auto_connect=True)

    def test_rendered_duboce_centerlines(self):
        image = render_duboce(self.elements)
        crops = ([71, 80, 519, 590], [130, 180, 500, 550], [55, 70, 530, 620])
        for crop in crops:
            for central in (True, False):
                with self.subTest(crop=crop, center_only=central):
                    self.check_rendered_crop(image, crop, central)

    def check_rendered_crop(self, image, crop, central):
        l, t, r, b = crop
        bounds = (-122.424 + l*.0032/590, 37.7706 - b*.0033/670,
                  -122.424 + r*.0032/590, 37.7706 - t*.0033/670)
        ref = neighborhood(self.elements, bounds, center_only=central)
        sx = 590/(.0032*111195*math.cos(math.radians((bounds[1]+bounds[3])/2)))
        sy = 670/(.0033*111195)
        lines = [[(round(x*sx), round(y*sy)) for x, y in a['points']] for a in ref['roads']]
        preview = screenshot_preview(image, crop=crop, center_only=central)
        if central:
            self.assert_connected(preview['roads'])
        precision, recall = centerline_scores((r-l, b-t), lines, [a['points'] for a in preview['roads']])
        self.assertGreater(precision, .94 if central else .98)
        self.assertGreater(recall, .82 if central else .97)
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)

    def test_curved_streets_and_route_lengths(self):
        import networkx as nx
        for bg, ink, labels in (('#e9e7df', 'white', True), ('white', '#303030', False),
                                ('#243039', '#526577', False)):
            with self.subTest(style=bg):
                data, expected = curved_block(bg, ink, labels)
                preview = screenshot_preview(data, auto_connect=True)
                paths = [r['points'] for r in preview['roads']]
                self.assertEqual((len(paths), len(preview['junctions']), len(preview['movements'])), (4, 4, 8))
                self.assertGreater(min(centerline_scores((540, 480), expected, paths)), .98)
                # Compare all six shortest paths between the four known control
                # points. A matching pixel mask alone cannot catch a broken turn.
                def distances(paths):
                    graph = nx.Graph()
                    for path in paths:
                        graph.add_edge(path[0], path[-1], weight=sum(math.dist(a, b) for a, b in zip(path, path[1:])))
                    return dict(nx.all_pairs_dijkstra_path_length(graph))

                ref, found = distances(expected), distances(paths)
                match = {p: min(found, key=lambda q: math.dist(p, q)) for p in ref}
                self.assertEqual(len(set(match.values())), 4)
                for a in ref:
                    for b in ref[a]:
                        if a < b:
                            self.assertAlmostEqual(found[match[a]][match[b]] / ref[a][b], 1, delta=.03)

    def test_closed_rings_and_no_roads(self):
        from PIL import Image, ImageDraw
        image = Image.new('RGB', (540, 480), '#e9e7df')
        self.assertFalse(screenshot_preview(png(image), auto_connect=True)['roads'])
        draw = ImageDraw.Draw(image)
        draw.ellipse((80, 40, 440, 400), outline='white', width=13)
        ring = screenshot_preview(png(image), auto_connect=True)
        self.assertEqual((len(ring['roads']), len(ring['movements'])), (3, 6))
        nodes = [(0, .002), (.001, .001), (.003, .001), (.004, .002), (.003, .003), (.001, .003)]
        elements = [dict(type='node', id=i, lon=x, lat=y) for i, (x, y) in enumerate(nodes, 1)]
        elements.append(dict(type='way', id=20, nodes=[1, 2, 3, 4, 5, 6, 1],
                             tags={'highway': 'residential', 'junction': 'roundabout'}))
        vector = neighborhood(elements, (-.001, 0, .005, .004), center_only=True)
        self.assertEqual(len(vector['roads']), 3)
        self.assertEqual(sum(m['enabled'] for m in vector['movements']), 3)
        for d in (ring, vector):
            with TemporaryDirectory() as temp:
                compile_neighborhood(d, temp)

    def test_thin_service_street_and_pale_courtyards(self):
        from PIL import Image, ImageDraw
        image = Image.new('RGB', (360, 300), '#d9d0c9')
        draw = ImageDraw.Draw(image)
        for x in (20, 140, 290):
            draw.rectangle([x, 40, x+40, 75], '#f2efe9')
        draw.line([(0, 100), (359, 100)], '#f7fabf', 13)
        draw.line([(0, 230), (359, 230)], 'white', 9)
        for x in (100, 235):
            draw.line([(x, 0), (x, 299)], 'white', 11)
        draw.line([(168, 100), (168, 230)], 'white', 1)
        draw.text((145, 93), 'Duboce Avenue', fill='#252425')
        preview = screenshot_preview(png(image), auto_connect=True, center_only=False)
        self.assertEqual(len(preview['roads']), 15)
        self.assertEqual(len(preview['junctions']), 6)
        self.assert_connected(preview['roads'])
        self.assertTrue(any(math.dist(r['points'][0], (168, 199)) < 2 and
                            math.dist(r['points'][-1], (168, 69)) < 2 for r in preview['roads']))

    def test_outlined_motorway_is_not_a_ground_turn(self):
        from PIL import Image, ImageDraw
        image = Image.new('RGB', (340, 300), '#d9d0c9')
        draw = ImageDraw.Draw(image)
        draw.line([(0, 180), (339, 180)], 'white', 11)
        draw.line([(70, 0), (70, 299)], 'white', 11)
        for fill, width in [('#24141d', 25), ('#e892a2', 21)]:
            draw.line([(101, -24), (304, 323)], fill, width)
        preview = screenshot_preview(png(image), auto_connect=True, center_only=False)
        self.assertTrue(any(i['kind'] == 'layer' for i in preview['issues']))
        bridge, = [r for r in preview['roads'] if abs(r['points'][0][1]-r['points'][-1][1]) == 299]
        bridge_edges = {e['id'] for e in bridge['edges']}
        self.assertFalse(any({m['source'], m['target']} & bridge_edges for m in preview['movements']))
        self.assertEqual(sum(j['arms'] >= 3 for j in preview['junctions']), 1)

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_screenshot_quick_run_uses_reviewed_internal_pair_and_rate(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp, closing(Sandbox(exe, data_dir=temp)) as sandbox:
            request = dict(data_base64=b64encode(grid_image(34, 'PNG')).decode(),
                           crop=[70,70,490,490], auto_connect=True)
            preview = sandbox.screenshot_neighborhood(request)
            self.assertTrue(preview['boundaries']['internal'])
            left = [m for m in preview['movements'] if m['turn']=='left']
            self.assertTrue(any(m['enabled'] for m in left))
            disabled = sandbox.screenshot_neighborhood(dict(request, allow_left=False))
            self.assertFalse(any(m['enabled'] and m['turn']=='left' for m in disabled['movements']))
            entry, = preview['boundaries']['entries']
            target = entry['reachable'][0]
            payload = {'preview_id':preview['preview_id'], 'seed':723}
            with self.assertRaises(ValueError):
                sandbox.compile_neighborhood(dict(payload, assignments=[]))
            job = sandbox.compile_neighborhood(dict(payload,assignments=[
                {'entry':entry['id'], 'exit':target, 'rate':9}]))
            self.assertTrue(job['provenance']['trial_internal_od'])
            self.assertEqual(job['provenance']['destinations'], {entry['id']:target})
            result = sandbox.command(dict(action='run_neighborhood',job_id=job['job_id'],seed=723,
                                          expected_revision=sandbox.revision,session_id=sandbox.session_id))
            self.assertEqual(result['mode'],'running')
            self.assertTrue(result['geometry']['district']['internal'])
            self.assertEqual(result['state']['editable_origins'][0]['vehicles_per_minute'],9)
            sandbox.command({'action':'pause'})
            state = sandbox.command({'action':'step', 'count':100})['state']
            self.assertGreater(state['exited_vehicles'], 0)

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_cropped_duboce_and_diagonal_screenshot_load_and_run(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp, closing(Sandbox(exe, data_dir=temp)) as sandbox:
            def previews():
                yield 'preset', sandbox.preview_neighborhood({
                    'selection': ','.join(map(str, BOUNDS)), 'preset': 'duboce'})
                yield 'diagonal', sandbox.screenshot_neighborhood({
                    'data_base64': b64encode(grid_image(34, 'PNG')).decode(),
                    'crop': [70, 70, 490, 490], 'auto_connect': True})
                yield 'curved', sandbox.screenshot_neighborhood({
                    'data_base64': b64encode(curved_block('#e9e7df', 'white', True)[0]).decode(), 'auto_connect': True})
                request = {'data_base64': b64encode(render_duboce(self.elements)).decode(), 'crop': [71, 80, 519, 590]}
                district = sandbox.screenshot_neighborhood(request)
                yield 'central', district
                full = sandbox.screenshot_neighborhood(dict(request, center_only=False))
                self.assertGreater(len(full['roads']), len(district['roads']))
                self.assertTrue(any(0 in p for road in full['roads'] for p in road['points']))
                blocked = {edge['id'] for road in full['roads'] if road['truncated'] for edge in road['edges']}
                self.assertTrue(blocked)
                self.assertTrue(blocked.isdisjoint(e['id'] for e in full['boundaries']['entries']))
                yield 'full', full

            for case, preview in previews():
                with self.subTest(case=case):
                    job = sandbox.compile_neighborhood({'preview_id': preview['preview_id']})
                    loaded = sandbox.command({'action': 'load_job', 'job_id': job['job_id'], 'seed': 723})
                    self.assertEqual(loaded['state']['step'], 0)
                    scenario = sandbox.map_jobs.artifact(job['job_id'], 'road.xml').parent
                    with EngineClient(exe, scenario, seed=723) as engine:
                        state = engine.step(420)
                        self.assertGreater(state['generated_vehicles'], 0)
                        self.assertGreater(state['exited_vehicles'], 0)

    def test_forward_lane_offsets_preserve_gates_and_valid_bends(self):
        # A short final leg reverses the fourth lane but not the first.
        turn = [(0, 0), (30, 0), (31, -1)]
        self.assertEqual(forward_lane_path(turn, 4, 3.5), [turn[0], turn[-1]])
        self.assertEqual(forward_lane_path(turn, 1, 3.5), turn)
        # Reflect and reverse to put the kink at the entrance instead.
        entry = [(x, -y) for x, y in reversed(turn)]
        self.assertEqual(forward_lane_path(entry, 4, 3.5), [entry[0], entry[-1]])
        # Backtracking of the kerb alone must not change lane lengths.
        kerb = [(0, 0), (9, 16), (10, 17)]
        self.assertEqual(forward_lane_path(kerb, 3, 3.5), kerb)
        # Keep a real corner rather than cutting across the block.
        corner = [(0, 0), (40, 0), (40, -10)]
        self.assertEqual(forward_lane_path(corner, 4, 3.5), corner)
        # Repair a series of short bends across the full lane width.
        chain = [(0, 6), (156, 5), (165, 4), (171, 4), (172, 3), (183, 1), (184, 0)]
        self.assertEqual(forward_lane_path(chain, 4, 3.5), chain[:4] + [chain[-1]])

    def test_cached_lanes_before_metric_width(self):
        road = ET.fromstring("""<Road>
            <Baseline><Path_ID>7</Path_ID><Points>0 0,30 0,31 -1</Points><Point_Count>3</Point_Count></Baseline>
            <Link><Path_ID>7</Path_ID><Lane_Number>1</Lane_Number>
                <Explicit_Layout>1</Explicit_Layout><Is_Curve>1</Is_Curve></Link>
        </Road>""")
        self.assertFalse(repair_cached_lanes(road, {}))
        old = {'profile':'osm-neighborhood-v1', 'provenance':{}}
        self.assertTrue(repair_cached_lanes(road, old))
        self.assertEqual(road.findtext('Baseline/Points'), '0 0,31 -1')
        self.assertEqual(road.findtext('Baseline/Point_Count'), '2')
        self.assertEqual(road.findtext('Link/Is_Curve'), '0')

    @unittest.skipUnless(RUN_NATIVE, 'requires native engine')
    def test_old_and_new_neighborhood_use_the_same_forward_lanes(self):
        preview = self.approach({'lanes':'4'})
        edge = preview['roads'][0]['edges'][0]
        edge['points'] = [(0, 222), (210, 234), (222, 222)]
        prepare_gates(preview)
        self.assertEqual(edge['gates'], [(0, 222), (211, 233)])
        self.assertEqual(edge['points'][1], (210, 234))
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp, closing(Sandbox(exe, data_dir=temp)) as sandbox:
            job = sandbox.map_jobs.submit_neighborhood(preview, lambda path: None)
            request = dict(action='load_job', job_id=job['job_id'], seed=723)
            path = sandbox.map_jobs.artifact(job['job_id'], 'road.xml')
            fresh = sandbox.command(request)
            expected = sandbox.command(dict(action='step', count=80))['state']
            approach = [v for v in expected['vehicles'] if v['link_id'] == 0 and not v['in_cross']]
            self.assertTrue(approach)
            length = math.hypot(211, 11)
            for car in approach:
                x, y = car['x'], car['y'] - 222
                self.assertTrue(0 < (211*x + 11*y)/length < length)
                self.assertAlmostEqual((11*x - 211*y)/length, (car['lane_id']+.5)*3.5)

            # Recreate a saved job from before the offset check. Load it
            # through the normal API and leave the user's files intact.
            manifest = path.with_name('manifest.json')
            data = json.loads(manifest.read_bytes())
            del data['provenance']['lane_offsets_checked']
            manifest.write_text(json.dumps(data), encoding='utf-8')
            tree = ET.parse(path)
            tree.find('Baseline/Points').text = '0 222,210 234,211 233'
            tree.find('Baseline/Point_Count').text = '3'
            tree.find('Link/Is_Curve').text = '1'
            tree.write(path, encoding='utf-8')
            original = path.read_bytes()
            cached = sandbox.command(request)
            self.assertEqual(cached['geometry']['links'], fresh['geometry']['links'])
            self.assertEqual(sandbox.command(dict(action='step', count=80))['state'], expected)
            self.assertEqual(path.read_bytes(), original)

    def test_exact_compiled_movements_and_gates(self):
        preview = self.preview()
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            path = Path(temp)
            manifest = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
            road = ET.parse(path / 'road.xml')
            self.assertEqual(set(manifest['junction_ids']) & CROSSINGS, CROSSINGS)
            expected = {(str(manifest['edge_ids'][m['source']]), str(manifest['edge_ids'][m['target']]))
                        for m in preview['movements'] if m['enabled']}
            actual = {(m.attrib['source'], m.attrib['target']) for m in road.findall('Cross/Movement')}
            self.assertEqual(expected, actual)
            self.assertGreater(len(road.findall('Cross/SignalApproach')), 0)
            self.assertGreater(len(manifest['junction_repair']['modified']), 0)
            self.assertTrue(any(edit['before'] != edit['point'] and edit['incoming']
                                for edit in manifest['junction_repair']['modified']))

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_two_through_branches_share_demand_and_keep_their_own_lanes(self):
        nodes = [dict(type='node', id=i, lon=x, lat=y) for i, (x,y) in enumerate(
            [(-.006,0), (0,0), (.006,.001), (.006,-.001)], 1)]
        ways = [dict(type='way', id=i, nodes=refs, tags={'highway':'primary', 'oneway':'yes'})
                for i, refs in enumerate(([1,2], [2,3], [2,4]), 10)]
        ways[0]['tags']['lanes'] = '2'
        preview = neighborhood(nodes + ways, (-.002,-.002,.002,.002), complete_edges=True)
        self.assertEqual([m['turn'] for m in preview['movements'] if m['enabled']], ['through', 'through'])
        for index, move in enumerate(preview['movements']):
            move['lanes'] = [index]
        entry, = boundary_options(preview)['entries']
        self.assertEqual(len(entry['reachable']), 2)
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                first, last = {}, {}
                for _ in range(180):
                    state = engine.step()
                    for vehicle in state['vehicles']:
                        if vehicle['in_cross']:
                            continue
                        dest = vehicle['destination_link_id']
                        if vehicle['link_id'] == 0:
                            self.assertEqual(vehicle['lane_id'], dest-1)
                            first.setdefault(vehicle['id'], dest)
                        last[vehicle['id']] = vehicle['link_id']
                self.assertEqual(state['editable_origins'], [dict(link_id=0, vehicles_per_minute=6)])
                self.assertGreater(len(first), 4)
                targets = list(first.values())
                self.assertTrue(all(a != b for a,b in zip(targets, targets[1:])))
                active = {v['id'] for v in state['vehicles']}
                self.assertEqual({link for i,link in last.items() if i not in active}, {1,2})

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_parallel_straights_and_crossing_traffic(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        coords = [(0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)]
        nodes = [dict(type='node', id=i, lon=-122+x*.001, lat=37+y*.001)
                 for i, (x, y) in enumerate(coords, 1)]
        ways = [dict(type='way', id=i, nodes=refs, tags=dict(highway='primary', lanes='6'))
                for i, refs in enumerate([[2, 1, 3], [4, 1, 5]], 10)]
        preview = neighborhood(nodes+ways, (-122.002, 36.998, -121.998, 37.002), complete_edges=True)
        preview['boundary_assignments'] = [
            dict(entry=m['source'], exit=m['target'], rate=30) for m in preview['movements']
            if m['enabled'] and m['turn'] == 'through']
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            ids = json.loads((Path(temp)/'manifest.json').read_text(encoding='utf-8'))['edge_ids']
            axis = {ids[e['id']]: r['way_id'] for r in preview['roads'] for e in r['edges']}
            self.assertEqual(len(set(axis.values())), 2)
            sources, served = {}, set()
            parallel = set()
            with EngineClient(exe, Path(temp), seed=723) as engine:
                origins = engine.get_state(initialize=True)['editable_origins']
                self.assertEqual(len(origins), 4)
                for _ in range(180):
                    state = engine.step()
                    if state['active_vehicles'] > len(state['vehicles']):
                        state, _ = Sandbox._snapshot(engine)
                    approaches = []
                    for v in state['vehicles']:
                        if not v['in_cross']:
                            sources[v['id']] = (v['link_id'], v['lane_id'])
                            continue
                        entry = sources[v['id']]
                        approaches.append(entry)
                        served.add(entry)
                    self.assertLessEqual(len({axis[link] for link, _ in approaches}), 1)
                    self.assertEqual(len(approaches), len(set(approaches)))
                    if len(approaches) == 6:
                        parallel.add(axis[approaches[0][0]])
                self.assertEqual(parallel, set(axis.values()))
                self.assertEqual(len(served), 12)
                for origin in origins:
                    engine.set_demand(origin['link_id'], 0, state['step'])
                drained = engine.step(600)
                self.assertEqual(drained['generated_vehicles'], state['generated_vehicles'])
                self.assertEqual(drained['exited_vehicles'], state['generated_vehicles'])

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_duboce_native_traversal(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        self.assertTrue(exe.is_file(), str(exe))
        # The sandbox defaults to completing the OSM arms. Truncated-only
        # arms must never be enabled just to obtain junction coverage.
        preview = self.preview(complete_edges=True)
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            manifest = json.loads((Path(temp) / 'manifest.json').read_text(encoding='utf-8'))
            edge_ids = manifest['edge_ids']
            allowed = {(edge_ids[m['source']], edge_ids[m['target']]) for m in preview['movements'] if m['enabled']}
            observed, traversed = set(), defaultdict(list)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                for _ in range(480):
                    state = engine.step()
                    if state['active_vehicles'] > len(state['vehicles']):
                        state, _ = Sandbox._snapshot(engine)
                    for vehicle in state['vehicles']:
                        if vehicle['in_cross']:
                            observed.add(vehicle['cross_id'])
                            continue
                        path = traversed[vehicle['id']]
                        link = vehicle['link_id']
                        if not path or path[-1] != link:
                            path.append(link)
                signals = engine.get_signals()['signals']
                self.assertTrue(any(signal['phases'] for signal in signals))
                self.assertGreater(state['exited_vehicles'], 0)
            self.assertTrue({manifest['junction_ids'][name] for name in CROSSINGS} <= observed)
            self.assertTrue(any(len(path) >= 3 for path in traversed.values()))
            self.assertTrue(all((a, b) in allowed for path in traversed.values() for a, b in zip(path, path[1:])))


if __name__ == '__main__':
    unittest.main(verbosity=2)
