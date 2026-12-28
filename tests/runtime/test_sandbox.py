"""Exercise HTTP handlers and the real engine. Pass --tcp to use loopback TCP."""

from base64 import b64decode, b64encode
from http.client import HTTPResponse
from http.server import ThreadingHTTPServer
from io import BytesIO, StringIO
import csv
import json
import math
import os
import shutil
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from engine_client import EngineClient
from sandbox_server import Handler, Sandbox
from ai_lab import AiLab

USE_TCP = "--tcp" in sys.argv
if USE_TCP:
    sys.argv.remove("--tcp")


class MemoryConnection:
    def __init__(self, data):
        self.input = BytesIO(data)
        self.output = BytesIO()

    def settimeout(self, timeout):
        pass

    def makefile(self, mode, *args):
        return self.input

    def sendall(self, data):
        self.output.write(data)


class SandboxIntegration(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(dir=ROOT / 'build')
        self.addCleanup(temp.cleanup)
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / "build/x64/Release/SimulationEngine.exe"))
        sandbox = Sandbox(exe, data_dir=temp.name, ai_lab=AiLab())
        self.addCleanup(sandbox.close)
        sandbox.command({"action": "load", "scenario": "straight"})
        if not USE_TCP:
            self.server = SimpleNamespace(server_port=8765, sandbox=sandbox)
            return
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server = server
        self.addCleanup(server.server_close)
        server.sandbox = sandbox
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"
        self.opener = build_opener(ProxyHandler({}))

    def request(self, path, body=None, *, host=None, origin=None, content_type='application/json'):
        headers = {}
        if host:
            headers['Host'] = host
        if origin:
            headers['Origin'] = origin
        if body:
            headers['Content-Type'] = content_type
        if USE_TCP:
            try:
                with self.opener.open(Request(self.url + path, body, headers), timeout=10) as response:
                    return response.status, response.read()
            except HTTPError as error:
                with error:
                    return error.code, error.read()
        method = "POST" if body else "GET"
        headers.setdefault('Host', f'127.0.0.1:{self.server.server_port}')
        if body:
            headers['Content-Length'] = str(len(body))
        header_lines = ''.join(f'{key}: {value}\r\n' for key, value in headers.items())
        request = f"{method} {path} HTTP/1.1\r\n{header_lines}\r\n".encode() + (body or b"")
        connection = MemoryConnection(request)
        Handler(connection, ("127.0.0.1", 0), self.server)
        connection.input = BytesIO(connection.output.getvalue())
        with HTTPResponse(connection) as response:
            response.begin()
            return response.status, response.read()

    def read(self, path):
        status, data = self.request(path)
        self.assertEqual(status, 200, data)
        return data

    def command(self, action, status=200, **data):
        code, result = self.request("/api/command", json.dumps({"action": action, **data}).encode())
        self.assertEqual(code, status, result)
        return json.loads(result)

    def test_cancelled_preview_does_not_send_a_second_response(self):
        request = (f"GET /api/scenario-preview?scenario=straight HTTP/1.1\r\n"
                   f"Host: 127.0.0.1:{self.server.server_port}\r\n\r\n").encode()
        for error in (ConnectionAbortedError, BrokenPipeError, ConnectionResetError):
            connection = MemoryConnection(request)
            with patch.object(connection, 'sendall', side_effect=[None, error()]) as send:
                Handler(connection, ("127.0.0.1", 0), self.server)
            self.assertEqual(send.call_count, 2)
            self.assertIn(b'200 OK', send.call_args_list[0].args[0])
        self.assertEqual(json.loads(self.read('/api/state'))['state']['step'], 0)

    def test_docker_public_port(self):
        self.server.public_port = 8766
        host = '127.0.0.1:8766'
        self.assertEqual(self.request('/', host=host)[0], 200)
        payload = b'{"action":"step","count":1}'
        code, body = self.request('/api/command', payload, host=host, origin=f'http://{host}')
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)['state']['step'], 1)
        self.assertEqual(self.request('/api/command', payload, host=host, origin='http://localhost:8766')[0], 403)
        self.assertEqual(self.request('/', host='127.0.0.1:8767')[0], 403)

    def test_ai_preparation_and_observations(self):
        candidate = json.loads((ROOT / 'tests/roadnet/basic.json').read_text(encoding='utf-8'))
        draft = {'schema_version': '1', 'title': 'Following model check', 'experiment_kind': 'car_following',
                 'roadnet': candidate, 'duration_steps': 40, 'seeds': [5], 'metrics': ['mean_speed'],
                 'variants': [{'id': 'idm', 'model': 'D', 'policy': 'fixed', 'demand_scale': 0.5}],
                 'assumptions': []}
        payload = {'draft': draft, 'variant_id': 'idm', 'seed': 5, 'confirmed': False}
        self.assertEqual(self.request('/api/ai/prepare', json.dumps(payload).encode())[0], 400)
        payload['confirmed'] = True
        code, body = self.request('/api/ai/prepare', json.dumps(payload).encode())
        self.assertEqual(code, 200, body)
        prepared = json.loads(body)
        self.assertEqual(prepared['mode'], 'paused')
        self.assertEqual(prepared['state']['step'], 0)
        self.assertEqual(prepared['state']['seed'], 5)
        self.assertEqual(prepared['state']['following_model'], 'D')
        self.assertEqual(prepared['experiment']['variant']['id'], 'idm')
        expected_demand = round(candidate['demands'][0]['vehicles_per_minute'] * 0.5)
        job_id = prepared['scenario'].removeprefix('job-')
        compiled_od = ET.fromstring(self.read(f'/api/v1/map-jobs/{job_id}/artifacts/od.xml'))
        self.assertEqual(compiled_od.findtext('flow/demand'), str(expected_demand))
        finished = self.command('step', count=50)
        self.assertEqual(finished['state']['step'], 40)
        self.command('run', status=409)
        self.assertEqual(finished['mode'], 'paused')
        report = json.loads(self.read('/api/observations?from_step=39&to_step=40&fields=mean_speed,generated'))
        self.assertEqual(report['available_steps'], [0, 40])
        self.assertEqual([row['step'] for row in report['rows']], [39, 40])
        self.assertEqual(report['seed'], 5)
        self.assertEqual(self.request('/api/observations?kind=vehicles&fields=absent')[0], 400)
        vehicle = finished['state']['vehicles'][0]
        csv_data = self.read(f'/api/observations.csv?from_step=40&kind=vehicles&fields=id,speed&id={vehicle["id"]}')
        self.assertEqual(csv_data.decode().splitlines(),
                         ['step,revision,id,speed', f'40,{finished["revision"]},{vehicle["id"]},{vehicle["speed"]}'])

    def test_model_configuration_and_map_inspection(self):
        self.assertFalse(json.loads(self.read('/api/ai/status'))['configured'])
        credentials = {'endpoint': 'https://example.invalid/v1/chat/completions', 'model': 'demo', 'api_key': 'test-key'}
        code, result = self.request('/api/ai/config', json.dumps(credentials).encode())
        self.assertEqual(code, 200, result)
        self.assertNotIn(b'test-key', result)
        self.assertTrue(json.loads(self.read('/api/ai/status'))['configured'])
        credentials['endpoint'] = 'http://example.invalid'
        self.assertEqual(self.request('/api/ai/config', json.dumps(credentials).encode())[0], 400)
        self.assertTrue(json.loads(self.read('/api/ai/status'))['configured'])
        road = (ROOT / 'tests/scenarios/basic/road.xml').read_text(encoding='utf-8')
        code, result = self.request('/api/roadnet/inspect', json.dumps({'text': road}).encode())
        self.assertEqual(code, 200, result)
        report = json.loads(result)
        self.assertEqual(report['status'], 'preview')
        self.assertEqual(len(report['map']['links']), 1)
        self.assertTrue(report['issues'])
        candidate = (ROOT / 'tests/roadnet/basic.json').read_text(encoding='utf-8')
        code, result = self.request('/api/roadnet/inspect', json.dumps({'text': candidate}).encode())
        self.assertEqual(code, 200, result)
        self.assertEqual(json.loads(result)['job']['status'], 'compiled')

    def test_bundled_legacy_scenarios(self):
        entries = json.loads(self.read('/api/scenarios'))['legacy']
        self.assertEqual(len(entries), 6)
        for entry in entries:
            with self.subTest(scenario=entry['id']):
                frame = self.command('load', scenario='legacy-' + entry['id'], seed=13)
                self.assertTrue(frame['geometry']['links'])
                self.assertEqual(frame['state']['step'], 0)
                self.assertEqual(self.command('step', count=2)['state']['step'], 2)

    def test_uploaded_txt_roadnet(self):
        road = ET.parse(ROOT / 'tests/scenarios/basic/road.xml').getroot()
        road.find('Link/Object_Label').text = '主路'
        for encoding in ('utf-8', 'utf-16', 'gb18030'):
            with self.subTest(encoding=encoding):
                txt = ET.tostring(road, encoding=encoding, xml_declaration=True)
                status, body = self.request('/api/roadnet/inspect', json.dumps({'data_base64': b64encode(txt).decode()}).encode())
                self.assertEqual(status, 200, body)
                result = json.loads(body)
                self.assertEqual(result['status'], 'preview')
                self.assertEqual(result['map']['links'][0]['label'], '主路')
        candidate = (ROOT / 'tests/roadnet/basic.json').read_bytes()
        status, body = self.request('/api/roadnet/inspect', json.dumps({'data_base64': b64encode(candidate).decode()}).encode())
        self.assertEqual(status, 200, body)
        self.command('load_job', job_id=json.loads(body)['job']['job_id'], seed=723)
        self.assertGreater(self.command('step', count=60)['state']['generated_vehicles'], 0)
        status, _ = self.request('/api/roadnet/inspect', b'{"data_base64":"cGxhaW4gdGV4dA=="}')
        self.assertEqual(status, 400)

    def test_drag_moves_real_vehicle_and_rejects_invalid_state(self):
        self.command('load', scenario='straight', seed=723)
        frame = self.command('step', count=3)
        car = frame['state']['vehicles'][0]
        target = dict(vehicle_id=car['id'], x=150, y=car['y'], expected_step=frame['state']['step'],
                      expected_revision=frame['revision'])
        self.command('move_vehicle', status=409, **{**target, 'y': car['y'] + 150})
        before = json.loads(self.read('/api/state'))
        self.assertEqual(before['state']['vehicles'], frame['state']['vehicles'])
        moved = self.command('move_vehicle', **target)
        self.assertEqual(moved['state']['step'], frame['state']['step'])
        self.assertEqual(moved['state']['active_vehicles'], frame['state']['active_vehicles'])
        placed = next(v for v in moved['state']['vehicles'] if v['id'] == car['id'])
        self.assertAlmostEqual(placed['x'], 150, delta=1)
        self.assertEqual(placed['speed'], 0)
        self.command('move_vehicle', status=409, **target)
        final = self.command('step', count=3)
        advanced = next(v for v in final['state']['vehicles'] if v['id'] == car['id'])
        self.assertGreater(advanced['x'], placed['x'])
        locations = [(v['link_id'], v['lane_id'], v['cell_id']) for v in final['state']['vehicles']]
        self.assertEqual(len(locations), len(set(locations)))

    def test_osm_crop_prepare_and_load_real_engine(self):
        way = dict(type='way', id=123, tags=dict(highway='residential', name='Example Road', maxspeed='50'),
                   geometry=[dict(lon=13.39, lat=52.516), dict(lon=13.40, lat=52.517),
                             dict(lon=13.407, lat=52.518), dict(lon=13.42, lat=52.519)])
        # Only the network fetch is mocked. Preview clipping, XML generation,
        # the native engine probe and the sandbox run use production paths.
        with patch('sandbox_server.fetch_ways', return_value=[way]):
            code, raw = self.request('/api/roadnet/osm/preview',
                                     json.dumps({'selection':'13.395,52.513,13.412,52.523'}).encode())
        self.assertEqual(code, 200, raw)
        preview = json.loads(raw)
        road, = preview['segments']
        self.assertEqual(road['points'][0][0], 0)
        self.assertGreater(len(road['points']), 2)
        code, raw = self.request('/api/roadnet/osm/compile', json.dumps(dict(
            preview_id=preview['preview_id'], segment_id=road['id'], reverse=False)).encode())
        self.assertEqual(code, 200, raw)
        job = json.loads(raw)
        self.assertEqual(job['provenance']['way_id'], 123)
        loaded = self.command('load_job', job_id=job['job_id'], seed=723)
        self.assertEqual(loaded['geometry']['links'][0]['points'], road['points'])
        self.assertEqual(self.command('step', count=30)['state']['step'], 30)

    def test_berlin_junction_gates_and_drag_from_intersection(self):
        self.command('run_berlin', flow='quick', reviewed=[], allow_unmarked_left=False)
        self.command('pause')
        for _ in range(70):
            frame = self.command('step', count=1)
            cars = [v for v in frame['state']['vehicles'] if v['in_cross']]
            if cars:
                break
        self.assertTrue(cars)
        links = {link['id']: link for link in frame['geometry']['links']}
        by_link = {}
        for phase in frame['signals'][0]['phases']:
            for light in phase['approaches']:
                by_link.setdefault(light['link_id'], []).append(light)
        self.assertEqual(sorted(map(len, by_link.values())), [3, 3, 3, 3])
        for link_id, lights in by_link.items():
            (ax, ay), (ex, ey) = links[link_id]['points']
            length = math.hypot(ex - ax, ey - ay)
            self.assertAlmostEqual(math.hypot(ex, ey), 35)
            for light in lights:
                px, py = light['x'] - ex, light['y'] - ey
                self.assertAlmostEqual((px * (ex - ax) + py * (ey - ay)) / length, 0, delta=2)
                self.assertAlmostEqual((-px * (ey - ay) + py * (ex - ax)) / length,
                                       (light['lane_id'] + .5) * 10, delta=1)
        car = cars[0]
        target = links[car['destination_link_id']]
        (ax, ay), (bx, by) = target['points']
        length = math.hypot(bx-ax, by-ay)
        x = (ax+bx)/2 - 25*(by-ay)/length
        y = (ay+by)/2 + 25*(bx-ax)/length
        args = dict(vehicle_id=car['id'], expected_step=frame['state']['step'], expected_revision=frame['revision'])
        self.command('move_vehicle', status=409, x=0, y=0, **args)
        unchanged = json.loads(self.read('/api/state'))
        self.assertEqual(unchanged['state']['vehicles'], frame['state']['vehicles'])
        placed = self.command('move_vehicle', x=x, y=y, **args)
        vehicle = next(v for v in placed['state']['vehicles'] if v['id'] == car['id'])
        self.assertFalse(vehicle['in_cross'])
        self.assertEqual(vehicle['link_id'], target['id'])
        self.assertEqual(vehicle['destination_link_id'], car['destination_link_id'])
        self.assertEqual(placed['state']['active_vehicles'], frame['state']['active_vehicles'])
        final = self.command('step', count=15)
        self.assertGreater(final['state']['step'], placed['state']['step'])
        self.assertEqual(final['metrics']['conservation_gap'], 0)
        live = final['state']['vehicles']
        cells = [(v['cross_id'], v['cross_lane_id'], v['cross_cell_id']) if v['in_cross']
                 else (v['link_id'], v['lane_id'], v['cell_id']) for v in live]
        self.assertEqual(len(live), len({(v['in_cross'], *cell) for v, cell in zip(live, cells)}))

    def test_loader_repairs_existing_unmodified_xml_in_a_staged_copy(self):
        from roadnet import compile_roadnet, load
        with TemporaryDirectory(dir=ROOT / 'build') as tmp:
            source = compile_roadnet(load(ROOT / 'tests/roadnet/junction.json'), Path(tmp))
            road_path = source / 'road.xml'
            tree = ET.parse(road_path)
            paths = {int(b.findtext('Path_ID')):b.find('Points') for b in tree.findall('Baseline')}
            for link in tree.findall('Link'):
                ends_at_center = link.findtext('Link_End/Object_Type') == 'C'
                baseline = paths[int(link.findtext('Path_ID'))]
                points = baseline.text.split(',')
                points[1 if ends_at_center else 0] = '0 0'
                baseline.text = ','.join(points)
            tree.write(road_path, encoding='utf-8')
            original = road_path.read_bytes()
            (source / 'manifest.json').unlink()
            with patch.dict('sandbox_server.SCENARIOS', {'repair-fixture':source}):
                result = self.command('load', scenario='repair-fixture', seed=723)
            self.assertEqual(len(result['geometry']['junction_repair']['modified']), 8)
            state = self.command('step', count=45)
            self.assertEqual(len(state['signals']), 1)
            self.assertEqual(state['metrics']['conservation_gap'], 0)
            self.assertEqual(road_path.read_bytes(), original)
            self.command('stop')

    def test_berlin_reports_physical_speed_for_road_and_crossing_cells(self):
        self.command('run_berlin', flow='quick', reviewed=[], allow_unmarked_left=False)
        self.command('pause')
        road_seen = cross_seen = False
        for _ in range(50):
            frame = self.command('step', count=1)
            state = frame['state']
            self.assertEqual(state['units'], {'step_seconds':1, 'road_cell_m':1,
                                              'cross_cell_m':8, 'meters_per_coordinate':1})
            for vehicle in state['vehicles']:
                scale = 8 if vehicle['in_cross'] else 1
                self.assertAlmostEqual(vehicle['speed_mps'], vehicle['speed'] * scale)
                road_seen |= not vehicle['in_cross'] and vehicle['speed'] > 0
                cross_seen |= vehicle['in_cross'] and vehicle['speed'] > 0
            if road_seen and cross_seen:
                self.assertAlmostEqual(frame['metrics']['mean_speed_mps'],
                                       sum(v['speed_mps'] for v in state['vehicles']) / len(state['vehicles']))
                break
        self.assertTrue(road_seen and cross_seen)
        self.assertIn(b'speed_mps', self.read('/api/observations.csv?kind=vehicles'))
        self.assertIn(b'mean_speed_mps', self.read('/api/observations.csv?kind=metrics'))

    def test_full_run_trace_survives_rolling_replay_and_vehicle_exit(self):
        self.command('load', scenario='straight', seed=723)
        early = self.command('step', count=10)
        first_id = early['state']['vehicles'][0]['id']
        self.command('step', count=100)
        late = self.command('step', count=100)
        run = late['run_id']
        self.assertFalse(any(v['id']==first_id for v in late['state']['vehicles']))
        self.command('stop')
        def trace(kind, limit, item=None):
            url = f'/api/trace.csv?run={run}&kind={kind}&to_step={limit}'
            if item is not None:
                url += f'&id={item}'
            return list(csv.DictReader(StringIO(self.read(url).decode())))
        network = trace('network', 200)
        self.assertEqual((network[0]['step'], network[-1]['step'], len(network)), ('0','200',201))
        road = trace('road', 210, 0)
        self.assertEqual((road[0]['step'], road[-1]['step']), ('0','210'))
        vehicle = trace('vehicle', 210, first_id)
        self.assertTrue(vehicle)
        self.assertLessEqual(int(vehicle[0]['step']), 10)
        self.assertTrue(all(int(row['id'])==first_id for row in vehicle))
        self.assertLess(int(vehicle[-1]['step']),210)
        self.assertIn('speed_mps',vehicle[0])
        self.assertEqual((vehicle[0]['lifecycle'],vehicle[-1]['lifecycle']), ('entered','exited'))

    def test_demo_fleet_is_stable_in_snapshots_replay_and_trace(self):
        self.command("load", scenario="junction", seed=42)
        seen = {}
        for _ in range(8):
            frame = self.command("step", count=10)
            for vehicle in frame["state"]["vehicles"]:
                ident, kind = vehicle["id"], vehicle["display_vehicle_type"]
                self.assertEqual(seen.setdefault(ident, kind), kind)
        self.assertEqual(set(seen.values()), {"car", "bus", "truck"})
        replay = self.read("/api/replay.html")
        encoded = replay.split(b'id="replay-data">', 1)[1].split(b'</script>', 1)[0]
        replay_data = json.loads(encoded)
        replay_types = {vehicle["display_vehicle_type"] for entry in replay_data["frames"]
                        for vehicle in entry["state"]["vehicles"]}
        self.assertEqual(replay_types, {"car", "bus", "truck"})
        for kind in ("bus", "truck"):
            sprite = self.read(f"/assets/{kind}.webp")
            self.assertEqual(sprite[:4], b"RIFF")
            self.assertEqual(sprite, b64decode(replay_data["asset_urls"][kind].split(",", 1)[1]))
        truck = next(ident for ident, kind in seen.items() if kind == "truck")
        path = f'/api/trace.csv?run={frame["run_id"]}&kind=vehicle&to_step=80&id={truck}'
        trace = list(csv.DictReader(StringIO(self.read(path).decode('utf-8-sig'))))
        self.assertEqual(trace[0]["display_vehicle_type"], "truck")
        self.assertTrue(all(row["display_vehicle_type"] == "truck"
                            for row in trace if row["lifecycle"] != "exited"))

    def test_native_downstream_occupancy_uses_real_entry_lanes(self):
        self.command('run_berlin', flow='quick', reviewed=[], allow_unmarked_left=False)
        self.command('pause')
        known = blocked = 0
        for _ in range(60):
            frame = self.command('step',count=1)
            occupied = {(v['link_id'],v['lane_id']) for v in frame['state']['vehicles']
                        if not v['in_cross'] and v['cell_id']==0}
            for controller in frame['signals']:
                for phase in controller['phases']:
                    for approach in phase['approaches']:
                        if 'exit_lanes' not in approach:
                            continue
                        known += 1
                        lanes = approach['exit_lanes']
                        self.assertTrue(lanes)
                        for lane in lanes:
                            self.assertEqual(lane['entry_occupied'],
                                (approach['exit_link_id'],lane['lane_id']) in occupied)
                        self.assertEqual(approach['downstream_entry_blocked'], all(lane['entry_occupied'] for lane in lanes))
                        blocked += approach['downstream_entry_blocked']
            if blocked:
                break
        self.assertGreater(known,0)
        self.assertGreater(blocked,0)

    def test_berlin_trial_quick_and_optional_review(self):
        status, preview = self.request('/api/roadnet/berlin')
        self.assertEqual(status, 200)
        preview = json.loads(preview)
        self.assertEqual({a['way_id'] for a in preview['approaches']}, {202157002, 171826985, 284493291, 202156994})
        self.assertTrue(all(a['left_source'] == 'mapped' for a in preview['approaches']))
        def cmd(**kw):
            status, body = self.request('/api/command', json.dumps(kw).encode())
            return status, json.loads(body)
        trial = dict(action='run_berlin', flow='review', allow_unmarked_left=False)
        self.assertEqual(cmd(**trial, reviewed=['lanes'])[0], 400)
        status, state = cmd(**{**trial, 'flow':'quick'}, reviewed=[])
        self.assertEqual(status, 200, state)
        self.assertEqual(state['mode'], 'running')
        self.assertEqual(len(state['geometry']['links']), 8)
        cmd(action='pause')
        status, state = cmd(action='step', count=100)
        self.assertEqual(status, 200, state)
        self.assertEqual(len(state['signals']), 1)
        native_left = {a['link_id']: a['exit_link_id'] for phase in state['signals'][0]['phases']
                       for a in phase['approaches'] if a['lane_id'] == 0}
        self.assertEqual(native_left, {a['origin_link']:a['left_link'] for a in state['berlin_trial']['approaches']})
        self.assertGreater(state['state']['generated_vehicles'], 0)
        self.assertGreater(state['state']['exited_vehicles'], 0)
        status, state = cmd(action='berlin_left_policy', allow_unmarked_left=True)
        self.assertEqual(status, 200, state)
        self.assertEqual(state['state']['step'], 100)
        self.assertEqual(state['events'][-1]['receipt']['affected_approaches'], 0)
        status, state = cmd(**trial, reviewed=['lanes', 'turns', 'signals'])
        self.assertEqual(status, 200, state)
        self.assertEqual(state['berlin_trial']['flow'], 'review')
        self.assertEqual(state['mode'], 'running')

    def test_unmarked_left_changes_only_new_routes_without_restart(self):
        from berlin_junction import FIXTURE, describe
        fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))
        fixture['approaches'][0]['tags'].pop('turn:lanes')
        def cmd(**kw):
            status, body = self.request('/api/command', json.dumps(kw).encode())
            return status, json.loads(body)
        with patch('berlin_junction.describe', return_value=describe(fixture)):
            status, state = cmd(action='run_berlin', flow='quick', reviewed=[], allow_unmarked_left=False)
        self.assertEqual(status, 200, state)
        origin = state['berlin_trial']['approaches'][0]
        sandbox = self.server.sandbox
        cmd(action='pause')
        status, before = cmd(action='step', count=35)
        self.assertEqual(status, 200, before)
        def by_origin(frame):
            return {v['id']: v['destination_link_id'] for v in frame['state']['vehicles']
                    if v['link_id'] == origin['origin_link'] and not v['in_cross']}
        initial = by_origin(before)
        self.assertEqual(set(initial.values()), {origin['straight_link']})
        engine = sandbox.engine
        cmd(action='run')
        status, updated = cmd(action='berlin_left_policy', allow_unmarked_left=True)
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated['mode'], 'running')
        self.assertIs(engine, sandbox.engine)
        self.assertGreaterEqual(updated['state']['step'], before['state']['step'])
        self.assertEqual(updated['events'][-1]['receipt']['affected_approaches'], 1)
        self.assertEqual(updated['events'][-1]['receipt']['left_percent'], 25)
        self.assertTrue(all(initial[v] == dest for v, dest in by_origin(updated).items() if v in initial))
        cmd(action='pause')
        seen = {}
        for _ in range(6):
            status, state = cmd(action='step', count=10)
            self.assertEqual(status, 200, state)
            seen.update(by_origin(state))
        self.assertIn(origin['left_link'], seen.values())
        status, updated = cmd(action='berlin_left_policy', allow_unmarked_left=False)
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated['events'][-1]['receipt']['left_percent'], 0)
        self.assertIs(engine, sandbox.engine)

    def test_legacy_signal_stops_align_with_directed_lanes(self):
        self.command('load', scenario='legacy-three-intersection-corridor-four-lane-v1', seed=723)
        frame = self.command('step', count=61)
        geometry = frame['geometry']
        links = {link['id']: link for link in geometry['links']}
        self.assertEqual(links[0]['points'], list(reversed(links[1]['points'])))
        self.assertEqual(links[0]['end_junction'], 0)
        self.assertEqual(links[1]['start_junction'], 0)
        self.assertEqual(geometry['lane_width'], 10)
        seen = set()
        for junction in frame['signals']:
            for phase in junction['phases']:
                for stop in phase['approaches']:
                    link = links[stop['link_id']]
                    self.assertEqual(link['end_junction'], junction['cross_id'])
                    (x0, y0), (x1, y1) = link['points'][-2:]
                    dx, dy = x1 - x0, y1 - y0
                    length = math.hypot(dx, dy)
                    px, py = stop['x'] - x1, stop['y'] - y1
                    lateral = (-dy * px + dx * py) / length
                    longitudinal = (dx * px + dy * py) / length
                    self.assertAlmostEqual(lateral, (stop['lane_id'] + .5) * geometry['lane_width'], delta=1)
                    self.assertAlmostEqual(longitudinal, 0, delta=2)
                    seen.add((stop['link_id'], stop['lane_id']))
        self.assertEqual(len(seen), 48)

    def test_live_client_stays_paired_with_server_after_checkout_changes(self):
        self.assertEqual(json.loads(self.read('/api/state'))['map_api_version'], 2)
        paths = ['/', '/sandbox.js', '/scene3d.js', '/road_paint.js', '/spatial.js',
                 '/signal_timing.js', '/neighborhood.js', '/sandbox.css']
        original = {path:self.read(path) for path in paths}
        with patch('sandbox_server.ROOT', ROOT / 'missing-checkout'):
            for path in paths:
                self.assertEqual(self.read(path), original[path])
        self.assertIn(b'complete_edges', original['/neighborhood.js'])

    def test_controls_and_real_coordinates(self):
        self.assertIn(b"/sandbox.js", self.read("/"))
        self.assertIn(b"drawMap", self.read("/sandbox.js"))
        initial = json.loads(self.read("/api/state"))
        self.assertEqual(initial["state"]["step"], 0)
        self.assertEqual(len(initial["geometry"]["links"]), 1)
        self.command("model", status=400, model="I")
        self.assertEqual(self.command("model", model="D")["state"]["following_model"], "D")
        self.command("step", status=400, count=True)
        self.command("rate", rate=8)
        self.command("run")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if json.loads(self.read("/api/state"))["state"]["step"] >= 2:
                break
            time.sleep(.05)
        paused = self.command("pause")
        self.assertEqual(paused["mode"], "paused")
        self.assertGreaterEqual(paused["state"]["step"], 2)
        time.sleep(.25)
        self.assertEqual(json.loads(self.read("/api/state"))["state"]["step"], paused["state"]["step"])

        junction = self.command("load", scenario="junction")
        self.assertEqual(junction["state"]["step"], 0)
        self.assertEqual(len(junction["geometry"]["links"]), 8)
        self.command("step", count=1)
        request = self.command("phase", cross_id=0, phase_id=3, expected_step=1)
        self.assertEqual(request["events"][-1]["receipt"]["result"], "command_applied")
        self.assertEqual(request["signals"][0]["target_phase"], 3)
        self.command("phase", status=409, cross_id=0, phase_id=0, expected_step=0)
        advanced = self.command("step", count=30)
        self.assertEqual(advanced["state"]["step"], 31)
        vehicles = advanced["state"]["vehicles"]
        self.assertTrue(vehicles)
        self.assertEqual(len(vehicles), advanced["state"]["active_vehicles"])
        self.assertTrue(all(isinstance(car[key], (int, float)) for car in vehicles for key in ("x", "y")))
        self.assertEqual(advanced["signals"][0]["current_phase"], 3)
        stopped = self.command("stop")
        self.assertEqual(stopped["mode"], "stopped")
        self.assertIsNone(stopped["state"])

    def test_coach_trial_live_and_replay_observations(self):
        self.command('load_coach_trial', stream='ramp', vehicle='truck', seed=723, status=400)
        timelines = {}
        for stream in ('ramp','main'):
            for kind in ('car','coach'):
                loaded = self.command('load_coach_trial', stream=stream, vehicle=kind, seed=723)
                run = loaded['run_id']
                self.assertEqual((loaded['scenario'], loaded['mode'], loaded['state']['step']), ('ramp','paused',0))
                self.assertEqual((loaded['coach_trial']['stream'],loaded['coach_trial']['vehicle']), (stream,kind))
                self.command('policy', status=400, policy='pressure')
                self.command('model', status=400, model='D')
                self.command('move_vehicle', status=400, vehicle_id=1, x=0, y=0, expected_step=0,
                             expected_revision=loaded['revision'])
                self.assertEqual(json.loads(self.read('/api/state'))['state'], loaded['state'])
                final = self.command('step',count=80)
                replay = self.read('/api/replay.html').split(b'id="replay-data">',1)[1].split(b'</script>',1)[0]
                frames = json.loads(replay)['frames']
                subject = final['state']['trial_vehicle_id']
                cars = [v for row in frames for v in row['state']['vehicles'] if v['id']==subject]
                self.assertTrue(cars)
                self.assertTrue(all(v['vehicle_type']==kind and v['body_length_m']==(14 if kind=='coach' else 5) for v in cars))
                self.assertEqual(max(sum(v['vehicle_type']=='coach' for v in row['state']['vehicles']) for row in frames),
                                 1 if kind=='coach' else 0)
                live = final['state']['coach_merge']
                self.assertIsNotNone(live['tail_clear_step'])
                before = frames[live['tail_clear_step']-1]['state']['coach_merge']
                self.assertEqual(before['tail_state'],'tail_occupies')
                clear = frames[live['tail_clear_step']]['state']['coach_merge']
                self.assertEqual(clear['tail_state'],'cleared')
                # Identify the same follower after the leader leaves its road.
                # A successful rolling approach must not fabricate a refusal.
                follower = [(row['state']['step'], v) for row in frames for v in row['state']['vehicles']
                            if v['origin_link_id'] == loaded['coach_trial'][stream] and v['origin_ordinal'] == 2]
                entered = next(step for step,v in follower if v['in_cross'])
                self.assertGreaterEqual(entered, live['tail_clear_step'])
                self.assertLess(entered, live['tail_clear_step'] + 5)
                approach = [v for step,v in follower if step < entered]
                self.assertLessEqual(max(v['braking_mps2'] or 0 for v in approach), 3)
                self.assertEqual(approach[-1]['merge_wait_steps'], 0)
                for a,b in zip(approach,approach[1:]):
                    self.assertEqual(b['cell_id'] - a['cell_id'], b['speed_mps'])
                    self.assertEqual(b['braking_mps2'], max(0, a['speed_mps'] - b['speed_mps']))
                if kind=='coach' and stream=='main':
                    self.assertGreater(min(v['speed_mps'] for v in approach[-10:]), 0)
                self.assertTrue(any(v['net_gap_m'] is not None and v['braking_mps2'] is not None
                                    for row in frames for v in row['state']['vehicles']))
                timelines[stream,kind]=[(row['state']['step'], row['state']['generated_vehicles']) for row in frames]
                path = f'/api/trace.csv?run={run}&kind=vehicle&to_step=80&id={subject}'
                trace = self.read(path).decode('utf-8-sig')
                self.assertIn('body_length_m',trace)
                self.assertIn('braking_mps2',trace)
            self.assertEqual(timelines[stream,'car'],timelines[stream,'coach'])
        for count in [100,100]:
            final=self.command('step',count=count)
        self.assertEqual((final['mode'],final['state']['step']),('paused',240))
        replay = self.read('/api/replay.html').split(b'id="replay-data">',1)[1].split(b'</script>',1)[0]
        self.assertEqual([f['state']['step'] for f in json.loads(replay)['frames']], list(range(241)))
        self.command('run',status=409)
        normal=self.command('load',scenario='ramp',seed=723)
        self.assertIsNone(normal['coach_trial'])

    def test_cross_stream_coach_tail_reserves_shared_outlet(self):
        from run_coach_merge import compile_roadnet, load, run_case
        sandbox = self.server.sandbox
        scenario = compile_roadnet(load(ROOT/'tests/roadnet/ramp.json'), sandbox.data_dir/'contention')
        ids = json.loads((scenario/'manifest.json').read_text())['edge_ids']
        for origin,ordinal in [('west_to_merge',2), ('ramp_to_merge',1)]:
            # Simultaneous greens are a test-only contention probe.
            run = run_case(sandbox.exe, scenario, ids, ids[origin], ordinal, True, 723, 100, probe=True)
            self.assertTrue(run['opposite_blocks'])
            for event in run['opposite_blocks']:
                frame = run['frames'][event['to_step']-1]
                # Link traversal order can clear the tail later in this tick.
                self.assertTrue(any(run['frames'][i-1][run['subject']]['tail_in_merge']
                                    for i in (event['from_step'],event['to_step'])))
                other = frame[event['stream'],event['ordinal']]
                self.assertFalse(other['in_cross'])
                self.assertEqual(other['last_tail_leader'], run['subject_id'])
                self.assertGreater(other['merge_wait_steps'], 0)
                self.assertTrue(any(f.get(other['key'],{}).get('link_id') == ids['merge_to_east']
                                    for f in run['frames'][max(run['tail_window']):]))

    def test_pressure_takeover_skips_missing_arm_of_t_junction(self):
        for scenario in ('ramp', 'mixed'):
            with self.subTest(scenario=scenario):
                loaded = self.command('load', scenario=scenario, seed=723)
                merge = next(c for c in loaded['signals'] if c['cross_id'] == 0)
                straight = next(p for p in merge['phases'] if p['id'] == 0)
                self.assertEqual({a['exit_link_id'] for a in straight['approaches']}, {-1})
                self.assertNotIn(0, merge['configurable_phases'])
                self.assertNotIn(0, merge['actions'])
                self.assertEqual(self.command('policy', policy='pressure')['policy'], 'pressure')
                after = self.command('step', count=80)
                controlled = next(c for c in after['signals'] if c['cross_id'] == 0)
                self.assertTrue(controlled['enabled'])
                self.assertNotIn(0, controlled['actions'])
                self.assertEqual(after['metrics']['conservation_gap'], 0)

    def test_takeover_still_requires_every_served_group_and_a_rotation(self):
        sandbox = self.server.sandbox
        phases = [{'id': i, 'approaches': [{'exit_link_id': i}]} for i in (1, 2)]
        for other in ([{'exit_link_id': -1}, {'exit_link_id': 0}], [{}]):
            with self.subTest(other=other):
                controller = dict(cross_id=0, configurable_phases=[1, 2],
                                  phases=[*phases, {'id': 3, 'approaches': other}])
                with patch.object(sandbox, 'signals', [controller]), self.assertRaisesRegex(ValueError, '相位 3'):
                    sandbox._validate_signal_takeover()
        single = dict(cross_id=0, configurable_phases=[1],
                      phases=[phases[0], {'id': 0, 'approaches': [{'exit_link_id': -1}]}])
        with patch.object(sandbox, 'signals', [single]), self.assertRaisesRegex(ValueError, '相位 1'):
            sandbox._validate_signal_takeover()

    def test_empty_phases_excluded_from_preview_and_startup(self):
        scenario = 'legacy-six-intersection-two-lane-v1'
        draft = json.loads(self.read('/api/scenario-preview?scenario=' + scenario))
        phases = draft['signals'][0]['configurable_phases']
        self.assertEqual(phases, [1, 2, 4, 5])
        self.command('load', status=400, scenario=scenario, phase_plans=[[0, [[i, 10] for i in range(6)]]])
        loaded = self.command('load', scenario=scenario, phase_plans=[[0, [[i, 10] for i in phases]]])
        self.assertEqual(loaded['startup_signals'][0]['configurable_phases'], phases)
        first = self.command('step', count=1)
        self.assertEqual(first['signals'][0]['fixed_order'], phases)

    def test_preset_preview_and_pre_run_plan(self):
        before = json.loads(self.read('/api/state'))
        junction = json.loads(self.read('/api/scenario-preview?scenario=junction'))
        legacy = json.loads(self.read('/api/scenario-preview?scenario=legacy-nine-intersection-mixed-lane-v1'))
        ramp = json.loads(self.read('/api/scenario-preview?scenario=ramp'))
        self.assertEqual(len(junction['geometry']['links']), 8)
        self.assertEqual(len(legacy['geometry']['junctions']), 9)
        self.assertTrue(ramp['geometry']['links'])
        self.assertEqual(before, json.loads(self.read('/api/state')))
        ids = junction['signals'][0]['configurable_phases']
        order = list(reversed(ids))
        plan = [[phase, 19] for phase in order]
        self.command('load', status=400, scenario='junction', phase_plans=[[0,[[ids[0],2]]]])
        loaded = self.command('load', scenario='junction', phase_plans=[[0,plan]])
        self.assertEqual(loaded['state']['step'], 0)
        self.assertEqual(loaded['startup_signals'][0]['fixed_order'], order)
        newer = [[phase, 22] for phase in order]
        staged = self.command('phase_plan', cross_id=0, run_id=loaded['run_id'], plan=newer)
        self.assertEqual(staged['state']['step'], 0)
        self.assertEqual(staged['startup_signals'][0]['fixed_plan'][str(order[0])], 22)
        first = self.command('step', count=1)
        self.assertEqual(first['signals'][0]['fixed_plan'][str(order[0])], 22)
        self.assertEqual(first['signals'][0]['fixed_order'], order)

    def test_state_polling_skips_unchanged_data_and_replay_budget_preserves_trace(self):
        initial = json.loads(self.read('/api/state'))
        session, rev, run = initial['session_id'], initial['revision'], initial['run_id']
        url = f'/api/state?session={session}&after={rev}&geometry_run={run}'
        code, payload = self.request(url)
        self.assertEqual((code,payload), (204,b''))
        finished = []
        reader = threading.Thread(target=lambda: finished.append(self.request(url)), daemon=True)
        with self.server.sandbox.changed:
            reader.start()
            reader.join(timeout=2)
            self.assertEqual(finished, [(204,b'')], 'live readers must not wait on the engine lock')
        with patch('sandbox_server.MAX_REPLAY_VEHICLE_SAMPLES', 5):
            self.command('step', count=70)
        updates = json.loads(self.read(url))
        self.assertEqual(updates['state']['step'], 70)
        self.assertNotIn('geometry', updates)
        self.assertIn('geometry', json.loads(self.read(url.replace(session, 'other-session'))))
        replay = self.read('/api/replay.html').split(b'id="replay-data">',1)[1].split(b'</script>',1)[0]
        frames = json.loads(replay)['frames']
        self.assertLess(len(frames), 70)
        trace = self.read(f'/api/trace.csv?kind=network&run={run}&to_step=70')
        self.assertEqual(len(trace.splitlines()),72)

    def test_custom_fixed_plan_and_live_signal_intervention(self):
        initial = self.command("load", scenario="junction")
        run = initial["run_id"]
        initial = self.command("step", count=1)
        ids = initial["signals"][0]["configurable_phases"]
        self.assertGreater(len(ids), 1)
        target, next_phase, *remaining = list(reversed(ids))
        plan = [[phase, 11] for phase in (target, next_phase, *remaining)]
        self.command("phase_plan", status=400, run_id=run, cross_id=0, plan=[[target, 1]])
        configured = self.command("phase_plan", run_id=run, cross_id=0, plan=plan)
        self.assertEqual(configured["signals"][0]["fixed_order"], [row[0] for row in plan])
        self.command("run")
        live = self.command("phase_intervene", run_id=run, cross_id=0, phase_id=target, hold_steps=17)
        self.assertEqual(live["mode"], "running")
        self.assertEqual(live["signals"][0]["manual_override"]["phase_id"], target)
        self.assertEqual(live["events"][-1]["receipt"]["result"], "command_applied")
        self.command("pause")
        stages = set()
        target_green = first_resume = after = None
        for _ in range(90):
            step = self.command("step", count=1)
            controller = step["signals"][0]
            now = step["state"]["step"]
            stages.add(controller["stage"])
            if controller["current_phase"] == target and target_green is None:
                target_green = now
            if not controller["manual_override"] and first_resume is None:
                first_resume = now
            if controller["current_phase"] == next_phase:
                after = now
                break
        self.assertTrue({"yellow", "all_red", "green"}.issubset(stages))
        self.assertIsNotNone(target_green)
        self.assertIsNotNone(after)
        self.assertGreaterEqual(first_resume - target_green, 17)
        self.assertGreater(after, first_resume)
        self.command("phase_intervene", status=409, run_id=run-1, cross_id=0, phase_id=target, hold_steps=17)

    def test_recordings_survive_restart_seek_archive_and_roundtrip(self):
        from replay_library import ReplayLibrary
        self.command('load',scenario='ramp',seed=723)
        self.command('step',count=100)
        before=self.command('step',count=100)
        auto=before['recording_id']
        def change(action,key,name='归档'):
            return self.request('/api/replays',json.dumps(dict(id=key,action=action,name=name)).encode())
        self.assertEqual(change('delete',auto)[0],400)
        status,body=change('archive',auto)
        self.assertEqual(status,200)
        copy=json.loads(body)['id']
        self.command('step',count=40)
        data=self.read('/api/replays/export?id='+copy)
        self.assertEqual(len(data.splitlines()),202)
        self.assertEqual(json.loads(data.splitlines()[-1])['state'],before['state'])
        status,body=self.request('/api/replays/import',data,content_type='application/x-ndjson')
        self.assertEqual(status,200)
        uploaded=json.loads(body)['id']
        self.assertEqual(self.request('/api/replays/import',data[:-200],content_type='application/x-ndjson')[0],400)
        self.assertEqual(len(json.loads(self.read('/api/replays'))['records']),3)
        self.assertEqual(change('rename',uploaded,'导入样本')[0],200)
        page=json.loads(self.read('/api/replays/window?id='+uploaded+'&step=91'))
        self.assertLess(len(page['frames']),130)
        self.assertIn(91,[f['state']['step'] for f in page['frames']])
        self.assertEqual(change('delete',copy)[0],200)
        self.assertEqual(self.request('/api/replays/window?id='+copy)[0],400)
        replay = self.read('/api/replay.html')
        self.assertNotIn(b'src="/neighborhood.js"', replay)
        self.assertNotIn(b'src="/scene3d.js"', replay)
        self.assertNotIn(b'src="/road_paint.js"', replay)
        self.assertNotIn(b'src="/spatial.js"', replay)
        self.assertNotIn(b'src="/signal_timing.js"', replay)
        self.assertIn(b'function bridgeScene(', replay)
        self.command('stop')
        root=self.server.sandbox.replay_root
        reopened=ReplayLibrary(root)
        try:
            self.assertEqual(reopened.metadata(auto)['last_step'],240)
            self.assertEqual(reopened.metadata(uploaded)['name'],'导入样本')
            self.assertEqual(reopened.window(uploaded,200)['frames'][-1]['state'],before['state'])
            self.assertEqual(reopened.window(auto,0)['frames'][0]['state']['seed'],723)
        finally:
            reopened.close()

    def test_recording_failure_does_not_stop_live_engine(self):
        with patch('replay_library.ReplayLibrary.reserve',side_effect=OSError('full')):
            data=self.command('step',count=3)
            self.assertTrue(data['recording_error'])
            self.assertEqual(data['state']['step'],3)
            self.assertIn(b'replay-data',self.read('/api/replay.html'))

    def test_boundary_assignments_reach_native_od(self):
        from osm_neighborhood import read_extract
        fixture=ROOT/'tests/roadnet/duboce.osm.json'
        raw=read_extract(fixture.read_bytes(),fixture.name)
        with patch('sandbox_server.fetch_ways',side_effect=OSError()), patch('sandbox_server.fetch_boundary_extract',return_value=raw):
            status,body=self.request('/api/roadnet/neighborhood/preview',
                json.dumps({'selection':'-122.4238,37.7675,-122.421,37.7704'}).encode())
        self.assertEqual(status,200,body[:200])
        preview=json.loads(body)
        entries=preview['boundaries']['entries']
        self.assertTrue(any(not e['reachable'] for e in entries))
        entry=max(entries,key=lambda e:len(e['reachable']))
        self.assertGreater(len(entry['reachable']),1)
        def compile_to(target):
            payload={'preview_id':preview['preview_id'],
                     'assignments':[{'entry':entry['id'],'exit':target,'rate':11}]}
            return self.request('/api/roadnet/neighborhood/compile',json.dumps(payload).encode())
        self.assertEqual(compile_to('unknown')[0],400)
        target=entry['reachable'][-1]
        status,body=compile_to(target)
        self.assertEqual(status,200,body[:200])
        job=json.loads(body)
        self.assertEqual(job['provenance']['destinations'],{entry['id']:target})
        frame=self.command('load_job',job_id=job['job_id'],seed=723)
        self.assertEqual(frame['state']['editable_origins'],[{'link_id':entry['link_id'],'vehicles_per_minute':11}])
        state=self.command('step',count=30)['state']
        self.assertGreater(state['generated_vehicles'],0)
        self.assertTrue(all(v['destination_link_id']==job['provenance']['edge_ids'][target] for v in state['vehicles']))

    def test_shahe_offline_roundtrip_preserves_transit_and_signal_timing(self):
        def post(path, payload):
            status, body = self.request('/api/roadnet/' + path, json.dumps(payload).encode())
            self.assertEqual(status, 200, body[:300])
            return json.loads(body)

        with patch('sandbox_server.fetch_ways', side_effect=AssertionError('offline only')):
            preview = post('neighborhood/preview', dict(
                selection='104.092,30.6732,104.104,30.6819', preset='shahe',
                allow_left=False, complete_edges=True))
            self.assertIn('沙河校区', preview['source'])
            self.assertTrue(preview['overview'])
            entries = {row['link_id']: row for row in preview['boundaries']['entries']}
            # R317 and R318 share the same physical street, in opposite directions.
            target = next(row['id'] for row in preview['boundaries']['exits'] if row['link_id'] == 317)
            assignments = [dict(entry=entries[4]['id'], exits=[target], rate=15),
                           dict(entry=entries[318]['id'], exits=entries[318]['reachable'][:1], rate=0)]
            signal = dict(id='1159228699', enabled=True, green=17, yellow=3, all_red=2)
            config = dict(preview_id=preview['preview_id'], assignments=assignments, signals=[signal], seed=723)
            document = post('neighborhood/export', config)
            self.server.sandbox.neighborhood_previews.clear()
            self.assertNotIn('preview_id', document)
            result = post('inspect', {'data_base64': b64encode(json.dumps(document).encode()).decode()})
            self.assertEqual(result['status'], 'compiled')
            job = result['job']
            saved = job['provenance']['provenance']
            self.assertEqual(saved['boundary_assignments'], assignments)
            self.assertEqual(next(j for j in saved['junctions'] if j['id'] == signal['id'])['signal']['green'], 17)
            self.assertEqual(saved['roads'], preview['roads'])
            frame = self.command('load_job', job_id=job['job_id'], seed=result['seed'])
            self.assertEqual({o['link_id']:o['vehicles_per_minute'] for o in frame['state']['editable_origins']},
                             {4:15, 318:0})
            self.assertEqual(frame['geometry']['boundary_routes']['4'], 317)
            self.assertIn(318, {link['id'] for link in frame['geometry']['links']})
            state = self.command('step', count=80)['state']
            self.assertGreater(state['exited_vehicles'], 0)
            self.assertTrue(all(v['destination_link_id'] == 317 for v in state['vehicles']))
            document['options']['preview_id'] = 'stale'
            self.assertEqual(self.request('/api/roadnet/inspect', json.dumps(
                {'text': json.dumps(document)}).encode())[0], 400)

    def test_multiple_exits_survive_neighborhood_load_and_demand_change(self):
        sandbox = self.server.sandbox
        preview = sandbox.preview_neighborhood(dict(selection='-122.4238,37.7675,-122.421,37.7704',
                                                     preset='duboce', complete_edges=True))
        entry = next(e for e in preview['boundaries']['entries'] if len(e['reachable']) >= 3)
        exits = entry['reachable'][::2]
        payload = dict(preview_id=preview['preview_id'], seed=723,
                       assignments=[dict(entry=entry['id'], exits=exits, rate=11)])
        status,body = self.request('/api/roadnet/neighborhood/compile',json.dumps(payload).encode())
        self.assertEqual(status,200,body[:200])
        job = json.loads(body)
        frame = self.command('load_job', job_id=job['job_id'], seed=723)
        targets = [job['provenance']['edge_ids'][key] for key in exits]
        self.assertEqual(frame['geometry']['boundary_routes'], {str(entry['link_id']):targets})
        self.assertEqual(frame['geometry']['district']['truncated_roads'], 0)
        self.assertTrue(any(end['at_crop'] for link in frame['geometry']['links'] for end in link.get('completed', [])))
        self.command('demand', link_id=entry['link_id'], vehicles_per_minute=15, expected_step=0)
        observed = {}
        for _ in range(30):
            state = self.command('step', count=1)['state']
            for vehicle in state['vehicles']:
                observed[vehicle['id']] = vehicle['destination_link_id']
        self.assertGreaterEqual(len(observed), len(targets))
        self.assertEqual([observed[k] for k in sorted(observed)],
                         [targets[i % len(targets)] for i in range(len(observed))])

    def test_place_lookup_validates_limits_and_caches(self):
        import osm_roadnet as osm
        osm._lookup_places.cache_clear()
        self.addCleanup(osm._lookup_places.cache_clear)
        def search(name):
            return self.request('/api/roadnet/places', json.dumps({'query': name}).encode())
        sample = [{'lon':'104.098', 'lat':'30.678', 'display_name':'沙河校区, 成都', 'type':'university'},
                  {'lon':'NaN', 'lat':0, 'display_name':'invalid'}]
        with patch.object(osm, '_next_search', 0), patch.object(osm, 'urlopen') as lookup:
            lookup.return_value = BytesIO(json.dumps(sample).encode())
            for invalid in ('  ', 'x'*101, 1):
                self.assertEqual(search(invalid)[0], 400)
            lookup.assert_not_called()
            status, body = search('沙河校区')
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)['places'], [
                dict(lon=104.098, lat=30.678, label='沙河校区, 成都', kind='university')])
            self.assertEqual(search(' 沙河校区 ')[0], 200)
            with patch.object(osm, '_next_search', float('inf')):
                self.assertEqual(search('成都')[0], 400)
            lookup.assert_called_once()
        with patch.object(osm, '_next_search', 0), patch.object(osm, 'urlopen', side_effect=TimeoutError()):
            self.assertEqual(search('成都')[0], 503)

    def test_quick_neighborhood_verifies_and_starts_once(self):
        from osm_neighborhood import read_extract
        fixture = ROOT / 'tests/roadnet/duboce.osm.json'
        raw = read_extract(fixture.read_bytes(), fixture.name)
        active = self.command('load', scenario='ramp', seed=123)
        with patch('sandbox_server.fetch_ways', return_value=raw):
            preview = self.server.sandbox.preview_neighborhood({
                'selection':'-122.4238,37.7675,-122.421,37.7704', 'center_only':False})
        payload = {'preview_id':preview['preview_id'], 'seed':934}
        with self.assertRaises(ValueError):
            self.server.sandbox.compile_neighborhood(dict(payload, assignments=[]))
        self.assertEqual(json.loads(self.read('/api/state'))['run_id'], active['run_id'])
        job = self.server.sandbox.compile_neighborhood(payload)
        guard = dict(job_id=job['job_id'], session_id=active['session_id'],
                     expected_revision=active['revision'], seed=934)
        for bad in ({'session_id':'expired'}, {'expected_revision':active['revision']-1}, {'seed':-1}, {'seed':935}):
            self.command('run_neighborhood', status=400, **{**guard, **bad})
        self.assertEqual(json.loads(self.read('/api/state'))['run_id'], active['run_id'])
        started = self.command('run_neighborhood', **guard)
        self.assertEqual((started['mode'], started['state']['step'], started['state']['seed']), ('running',0,934))
        self.assertTrue(started['geometry']['boundary_routes'])
        # Short segments now retain Duboce Ave / Stevenson St as well.
        self.assertEqual(started['geometry']['district']['named'], 8)
        self.assertIn('65314345', job['provenance']['junction_ids'])
        self.assertFalse(started['geometry']['district']['center_only'])
        self.assertEqual(started['geometry']['lane_width'], 3.5)
        self.command('run_neighborhood', status=400, **{**guard, 'expected_revision':started['revision']})
        paused = self.command('pause')
        self.assertEqual(paused['run_id'],started['run_id'])
        blocked = {link['id'] for link in started['geometry']['links'] if link['truncated']}
        self.assertIn(24, blocked)
        self.assertTrue(blocked.isdisjoint(row['link_id'] for row in paused['state']['editable_origins']))
        self.command('demand', status=409, link_id=24, vehicles_per_minute=6, expected_step=paused['state']['step'])
        self.command('flow_import', status=400, run_id=paused['run_id'], expected_step=paused['state']['step'],
                     source='[{"link_id":24,"vehicles_per_minute":10}]')
        self.assertGreater(self.command('step',count=60)['state']['generated_vehicles'], 0)

    def test_restricted_formulas_and_model_switch(self):
        frame = self.command('load', scenario='corridor', seed=723)
        run = frame['run_id']
        def upload(kind, source, step=0, status=200):
            return self.command('formula', kind=kind, source=source, run_id=run,
                                expected_step=step, status=status)
        following = 'def following(speed, gap, leader_speed, limit):\n    return '
        for unsafe in ['import os\n' + following + '1', following + 'open("test")',
                       following + 'speed.real', following + '2 ** 400', following + '1e999',
                       following + 'max([1, 2])', 'def bad(): return 1', following + 'x'*4100]:
            upload('following', unsafe, status=400)
        selected = upload('following', 'cap = 2\n' + following + 'min(cap, gap) if speed < limit else 0')
        self.assertEqual(selected['model_params']['following'], {'cap': 2})
        self.assertEqual(selected['state']['following_model'], 'X')
        selected = upload('lane_change', 'def lane_change(gain, old_gain, rear_gain, gap, rear_gap, speed, urgency):\n    return gain + urgency - 0.5')
        self.assertEqual(selected['state']['lane_change_model'], 'X')
        selected = upload('signal', 'def signal(phase, green, approaches, cross_id, step, queue):\n    return 6 + min(10, queue)')
        self.assertEqual(selected['policy'], 'custom')
        frame = self.command('step', count=55)
        self.assertGreater(frame['state']['active_vehicles'], 0)
        self.assertTrue(all(v['speed'] <= 2 for v in frame['state']['vehicles'] if not v['in_cross']))
        self.assertEqual(frame['metrics']['conservation_gap'], 0)
        self.assertTrue(any(c['enabled'] for c in frame['signals']))
        upload('following', following + '1', step=54, status=409)
        self.assertEqual(json.loads(self.read('/api/state'))['model_params']['following'], {'cap': 2})
        self.command('model', model='G')
        self.command('lane_model', model='H', run_id=run)
        self.assertFalse(self.command('policy', policy='fixed')['model_params'])

    def test_batch_signal_programs_roundtrip(self):
        from signal_programs import FIELDS
        def post(path, payload, status=200):
            code, body = self.request('/api/'+path, json.dumps(payload).encode())
            self.assertEqual(code,status,body[:300])
            return json.loads(body)
        preview = post('roadnet/neighborhood/preview', dict(
            selection='104.092,30.6732,104.104,30.6819', preset='shahe', complete_edges=True))
        job = post('roadnet/neighborhood/compile', dict(preview_id=preview['preview_id'],seed=723))
        frame = self.command('load_job', job_id=job['job_id'], seed=723)
        args = dict(action='signal_import',run_id=frame['run_id'],expected_step=0)
        def apply(source,status=200,**changes):
            return post('signals/import',dict(args,source=source,**changes),status)
        rows = [dict(cross_id=c['cross_id'],start_step=start,offset=i*3,
                     phase=p['id']+1,green=10+start//10,yellow=1+p['id'],all_red=2,
                     from_link=a,to_link=b,turn=t)
                for i,c in enumerate(frame['signals'][:2]) for start in (0,100)
                for p in c['phases'] for a,b,t in p['movements']]
        self.assertEqual(len({r['cross_id'] for r in rows}),2)
        text = StringIO()
        writer = csv.DictWriter(text, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(reversed(rows))
        current = apply('\ufeff'+text.getvalue())['signals']
        self.assertEqual([c['program']['offset'] for c in current[:2]], [0,3])
        self.assertEqual(current[1]['cycle_start'],3-current[1]['cycle_seconds'])
        self.assertEqual(current[2:],frame['signals'][2:])
        self.assertEqual(current,apply(json.dumps(rows))['signals'])
        apply(None,409,run_id=frame['run_id']+1)
        apply(None,409,expected_step=False)
        for bad in [rows[1:],rows+rows[:1],[],[dict(rows[0],phase=True)]+rows[1:],
                    [dict(rows[0],green=4)]+rows[1:],rows[:-1]+[dict(rows[-1],turn='X')],
                    rows[:-1]+[dict(rows[-1],offset=9999)]]:
            apply(json.dumps(bad),400)
        self.assertEqual(json.loads(self.read('/api/state'))['signals'],current)
        self.command('policy',policy='actuated',status=400)
        self.command('phase_plan',cross_id=current[0]['cross_id'],run_id=frame['run_id'],plan=None,status=409)
        self.assertEqual(apply(None)['signals'],frame['signals'])
        apply(text.getvalue())
        self.command('step',count=1)
        apply(None,409)

    def test_added_signal_and_cycle_boundaries(self):
        from osm_neighborhood import read_extract
        fixture = ROOT/'tests/roadnet/duboce.osm.json'
        raw = read_extract(fixture.read_bytes(), fixture.name)
        with patch('sandbox_server.fetch_ways', side_effect=OSError()), patch('sandbox_server.fetch_boundary_extract', return_value=raw):
            status, body = self.request('/api/roadnet/neighborhood/preview',
                json.dumps({'selection':'-122.4238,37.7675,-122.421,37.7704'}).encode())
        self.assertEqual(status, 200, body[:200])
        preview = json.loads(body)
        def inputs(j):
            return {m['source'] for m in preview['movements'] if m['node']==j['id'] and m['enabled']}
        index, j = next((i,j) for i,j in enumerate(preview['junctions']) if not j['signal']['tagged'] and len(inputs(j)) >= 2)
        def compile_plan(rows):
            payload = dict(preview_id=preview['preview_id'], signals=rows)
            return self.request('/api/roadnet/neighborhood/compile', json.dumps(payload).encode())
        row = dict(id=j['id'], enabled=True, green=9, yellow=3, all_red=2)
        for invalid in [[dict(row,green=False)], [dict(row,yellow=0)], [dict(row,id='missing')], [row,row],
                        [dict(row, greens={})], [dict(row, greens=dict.fromkeys(inputs(j), 301))]]:
            self.assertEqual(compile_plan(invalid)[0], 400)
        status, body = compile_plan([row])
        self.assertEqual(status, 200, body[:300])
        job = json.loads(body)
        frame = self.command('load_job', job_id=job['job_id'], seed=723)
        def signal(f):
            return next(c for c in f['signals'] if c['cross_id']==index)
        def first(f):
            return next(p['color'] for p in signal(f)['phases'] if p['id']==0)
        self.assertEqual(signal(frame)['cycle_seconds'], len(inputs(j))*14)
        self.assertEqual(first(frame), 'G')
        self.assertEqual(first(self.command('step',count=9)), 'Y')
        self.assertEqual(first(self.command('step',count=3)), 'R')
        frame = self.command('formula', kind='signal', run_id=frame['run_id'], expected_step=12,
            source='def signal(phase, green, approaches, cross_id, step, queue): return green + 3')
        self.assertEqual(first(frame), 'R')
        frame = self.command('step', count=len(inputs(j))*14 - 12)
        self.assertEqual(signal(frame)['cycle_seconds'], len(inputs(j))*17)
        self.assertEqual(first(frame), 'G')
        self.assertEqual(signal(self.command('policy', policy='fixed'))['cycle_seconds'],len(inputs(j))*14)

        # Compile an asymmetric split and check the native state, not just the saved plan.
        sources = [e['id'] for r in preview['roads'] for e in r['edges'] if e['id'] in inputs(j)]
        initial = [9+i for i in range(len(sources))]
        status, body = compile_plan([dict(row, greens=dict(zip(sources, initial)))])
        self.assertEqual(status, 200, body[:300])
        frame = self.command('load_job', job_id=json.loads(body)['job_id'], seed=723)
        def greens(f):
            return [p['green'] for p in sorted(signal(f)['phases'], key=lambda p:p['id'])]
        self.assertEqual(greens(frame), initial)
        args = dict(run_id=frame['run_id'], cross_id=index)
        split = [[i, 6+i] for i in range(len(sources))]
        self.command('phase_plan', **args, plan=split[::-1], status=400)
        self.command('phase_plan', **args, plan=split, all_red=0, status=400)
        self.command('phase_plan', **args, plan=split, yellow=True, status=400)
        frame = self.command('phase_plan', **args, plan=split, yellow=4, all_red=1)
        cycle = sum(g+5 for _,g in split)
        self.assertEqual(signal(frame)['cycle_seconds'], cycle)
        self.assertEqual(first(self.command('step', count=6)), 'Y')
        split[0][1], split[1][1] = 7, 6
        frame = self.command('phase_plan', **args, plan=split)
        self.assertEqual(first(frame), 'Y')
        self.assertEqual(greens(frame)[0], 6)
        self.assertEqual(first(self.command('step', count=4)), 'R')
        frame = self.command('step', count=cycle-10)
        self.assertEqual(greens(frame), [g for _,g in split])
        self.assertEqual(first(frame), 'G')
        self.command('step', count=1)
        frame = self.command('phase_intervene', **args, phase_id=0, hold_steps=13)
        self.assertEqual(signal(frame)['cycle_once']['effective_step'], cycle*2)
        self.assertEqual(greens(self.command('step', count=cycle-1))[0], 13)
        self.assertEqual(greens(self.command('step', count=cycle+6))[0], 7)
        self.command('policy', policy='pressure')
        self.command('phase_plan', **args, plan=split, status=409)
        self.assertEqual(greens(self.command('policy', policy='fixed')), [g for _,g in split])
        frame = self.command('phase_plan', **args, plan=None)
        self.assertEqual(greens(frame), initial)
        self.assertEqual((signal(frame)['yellow'],signal(frame)['all_red']), (3,2))
        # The original cached preview must stay unmodified when compiling a second variation.
        status, body = compile_plan([])
        self.assertEqual(status, 200, body[:300])
        original = self.command('load_job', job_id=json.loads(body)['job_id'], seed=723)
        self.assertNotIn(index, {c['cross_id'] for c in original['signals']})
        self.command('phase_plan', **args, plan=split, status=409)
        self.assertEqual(original['model_params'], {})

    def test_lane_model_changes_trajectory_without_reset(self):
        traces = []
        for model in ('A','M','E','H'):
            initial = self.command('load',scenario='corridor',seed=723)
            run = initial['run_id']
            for origin in initial['state']['editable_origins']:
                self.command('demand',link_id=origin['link_id'],vehicles_per_minute=45,expected_step=0)
            self.command('lane_model',model='X',run_id=run,status=400)
            selected = self.command('lane_model',model=model,run_id=run)
            self.assertEqual(selected['state']['lane_change_model'],model)
            self.assertEqual(initial['state']['vehicles'],selected['state']['vehicles'])
            frame = self.command('step',count=60)
            self.assertEqual(frame['metrics']['conservation_gap'],0)
            history=json.loads(self.read('/api/replay.html').split(b'id="replay-data">',1)[1].split(b'</script>',1)[0])
            trace=[]
            for record in history['frames']:
                cars=[v for v in record['state']['vehicles'] if not v['in_cross']]
                cells={(v['link_id'],v['lane_id'],v['cell_id']) for v in cars}
                self.assertEqual(len(cars),len(cells))
                trace.append(sorted((v['id'],v['lane_id']) for v in cars))
            traces.append(trace)
            switched = self.command('model',model='D')
            self.assertEqual(switched['state']['lane_change_model'],model)
            self.assertEqual(switched['state']['step'],60)
            self.assertEqual(switched['state']['vehicles'],frame['state']['vehicles'])
        self.assertNotEqual(traces[0], traces[1])
        self.assertNotEqual(traces[1], traces[2])
        self.assertNotEqual(traces[1], traces[3])

    def test_road_comparison_samples_survive_poll_gaps(self):
        frame=self.command('load',scenario='ramp',seed=123)
        frame=self.command('step',count=28)
        url=f"/api/road-means?run={frame['run_id']}&links=4,5&end=28"
        rows=json.loads(self.read(url))['rows']
        self.assertEqual([row['step'] for row in rows],list(range(29)))
        self.assertEqual(rows[0]['means'],{})
        for link in (4,5):
            speeds=[v['speed_mps'] for v in frame['state']['vehicles'] if not v['in_cross'] and v['link_id']==link]
            self.assertAlmostEqual(rows[-1]['means'][str(link)],sum(speeds)/len(speeds))
        self.command('load',scenario='ramp')
        self.assertEqual(self.request(url)[0],400)

    def test_connection_probe_is_ephemeral(self):
        config = dict(endpoint='https://example.test/v1/chat/completions', model='mock', api_key='dummy-probe-key')
        with patch('ai_lab._open_request',return_value=BytesIO(b'{"choices":[{"message":{"content":"OK"}}]}')):
            status, body = self.request('/api/ai/test',json.dumps(config).encode())
            self.assertEqual((status,json.loads(body)),(200,{'connected':True}))
        with patch('ai_lab._open_request',side_effect=OSError('dummy-probe-key')):
            _, body = self.request('/api/ai/test',json.dumps(config).encode())
            self.assertEqual(json.loads(body),{'connected':False})
        self.assertFalse(self.server.sandbox.ai_lab.status()['configured'])

    def test_uturn_keeps_destination_and_returns_on_median_side(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        with TemporaryDirectory(dir=ROOT / 'build') as folder:
            scenario = Path(folder) / 'uturn'
            shutil.copytree(ROOT / 'tests/signals/scenario', scenario)
            od = ET.parse(scenario / 'od.xml')
            for entry in od.find('.//orgin').findall('dist'):
                entry.find('percent').text = '1' if entry.findtext('dest') == '1' else '0'
            od.write(scenario / 'od.xml')
            crossed, returned = set(), set()
            with EngineClient(exe, scenario, seed=723) as engine:
                waited_on_red = False
                for step in range(1400):
                    if step == 400:
                        engine.set_demand(0, 0, step)
                    state = engine.step()
                    for vehicle in state['vehicles']:
                        self.assertEqual(vehicle['destination_link_id'], 1)
                        if vehicle['id'] == 0 and 0 not in crossed:
                            phases = engine.get_signals()['signals'][0]['phases']
                            color = next(p['color'] for p in phases if p['id'] == 4)
                            if color == 'R' and vehicle['lane_id'] == 0 and vehicle['speed'] == 0:
                                waited_on_red = True
                            if vehicle['in_cross']:
                                self.assertTrue(waited_on_red)
                                self.assertEqual(color, 'G')
                        if vehicle['in_cross']:
                            crossed.add(vehicle['id'])
                        elif vehicle['link_id'] == 1 and vehicle['id'] not in returned:
                            self.assertIn(vehicle['id'], crossed)
                            self.assertEqual(vehicle['lane_id'], 0)
                            returned.add(vehicle['id'])
                    if step >= 400 and not state['active_vehicles']:
                        break
                self.assertIn(0, returned)
                self.assertGreater(len(returned), 20)
                self.assertEqual(len(returned), state['generated_vehicles'])
                self.assertEqual(len(returned), state['exited_vehicles'])

    def test_import_flow_boundaries_and_validation(self):
        frame = self.command('load', scenario='straight', seed=42)
        data = dict(run_id=frame['run_id'], expected_step=0,
                    source='link_id,start_step,end_step,vehicles_per_minute\n0,1,3,0\n0,4,6,60')
        for invalid in ['0,3,7,2','0,7,8,61','999,9,10,5','0,0,2,3']:
            self.command('flow_import', status=400, **{**data,'source':data['source']+'\n'+invalid})
        self.assertEqual(self.request('/api/flow/preview', json.dumps(data).encode())[0], 200)
        self.assertEqual(self.request('/api/flow/apply', json.dumps(data).encode())[0], 200)
        self.assertEqual(self.command('step',count=3)['state']['active_vehicles'], 0)
        self.command('flow_clear', status=400, run_id=frame['run_id'], expected_step=3)
        frame = self.command('step',count=1)
        self.assertEqual(frame['state']['editable_origins'][0]['vehicles_per_minute'],60)
        self.assertGreater(frame['state']['active_vehicles'],0)
        frame = self.command('step',count=3)
        self.assertEqual(frame['state']['editable_origins'][0]['vehicles_per_minute'],30)
        late = dict(run_id=frame['run_id'], expected_step=7,
                    source='[{"link_id":0,"start_step":8,"vehicles_per_minute":20}]')
        self.command('flow_import', status=400, **late)
        self.assertEqual(self.request('/api/flow/preview', json.dumps(late).encode())[0], 400)
        self.command('flow_import',run_id=frame['run_id'],expected_step=7,
                     source='[{"link_id":0,"vehicles_per_minute":10}]')
        self.assertEqual(self.command('step',count=1)['state']['editable_origins'][0]['vehicles_per_minute'],10)
        frame=self.command('flow_clear',run_id=frame['run_id'],expected_step=8)
        self.assertEqual(frame['state']['editable_origins'][0]['vehicles_per_minute'],30)

    def test_map_jobs_runtime_demand_events_and_replay(self):
        endpoint = '/api/v1/map-jobs'
        status, body = self.request(endpoint, b'{"prompt":"A signalized intersection"}')
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)['status'], 'not_configured')
        status, body = self.request(endpoint, b'{"candidate":{}}')
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)['status'], 'invalid')
        candidate = json.loads((ROOT / 'tests/roadnet/junction.json').read_text(encoding='utf-8'))
        status, body = self.request(endpoint, json.dumps({'candidate':candidate}).encode())
        self.assertEqual(status, 201)
        job = json.loads(body)
        self.assertEqual(job['status'], 'compiled')
        self.assertEqual(json.loads(self.read(f'{endpoint}/{job["job_id"]}')), job)
        self.assertIn(b'<Cross>', self.read(job['artifacts']['road.xml']))
        self.command('load_job', job_id=job['job_id'], seed=723)
        before = self.command('step', count=30)
        origins = before['state']['editable_origins']
        (origin,) = [item for item in origins if item['vehicles_per_minute'] > 0]
        self.command('demand', status=409, link_id=origin['link_id'], vehicles_per_minute=0, expected_step=29)
        edited = self.command('demand', link_id=origin['link_id'], vehicles_per_minute=0, expected_step=30)
        receipt = edited['events'][-1]['receipt']
        self.assertEqual(receipt['effective_step'], 30)
        self.assertEqual(receipt['vehicles_per_minute'], 0)
        after = self.command('step', count=100)
        self.assertEqual(after['metrics']['generated'], before['metrics']['generated'])
        self.assertEqual(after['metrics']['conservation_gap'], 0)
        self.assertEqual(after['state']['seed'], 723)
        events = json.loads(self.read(f'/api/events?after={edited["events"][-1]["id"]}'))['events']
        self.assertEqual([event['action'] for event in events], ['step'])
        self.assertIn(b'id="replay-data"', self.read('/api/replay.html'))


if __name__ == "__main__":
    unittest.main()
