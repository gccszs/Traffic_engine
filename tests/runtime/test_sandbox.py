"""Exercise HTTP handlers and the real engine. Pass --tcp to use loopback TCP."""

from http.client import HTTPResponse
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
from types import SimpleNamespace
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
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
        sandbox = Sandbox(ROOT / "build/x64/Release/SimulationEngine.exe", data_dir=temp.name, ai_lab=AiLab())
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

    def request(self, path, body=None, *, host=None, origin=None):
        headers = {}
        if host:
            headers['Host'] = host
        if origin:
            headers['Origin'] = origin
        if body:
            headers['Content-Type'] = 'application/json'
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
                 'variants': [{'id': 'idm', 'model': 'I', 'policy': 'fixed', 'demand_scale': 0.5}],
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
        self.assertEqual(prepared['state']['following_model'], 'I')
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

    def test_controls_and_real_coordinates(self):
        self.assertIn(b"/sandbox.js", self.read("/"))
        self.assertIn(b"drawMap", self.read("/sandbox.js"))
        initial = json.loads(self.read("/api/state"))
        self.assertEqual(initial["state"]["step"], 0)
        self.assertEqual(len(initial["geometry"]["links"]), 1)
        self.assertEqual(self.command("model", model="I")["state"]["following_model"], "I")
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
