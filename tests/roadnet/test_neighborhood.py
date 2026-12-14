"""Regression and native acceptance checks for directed neighborhood import."""

from base64 import b64encode
from collections import defaultdict
from io import BytesIO
import json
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
from neighborhood_compile import compile_neighborhood, prepare_gates
from osm_neighborhood import apply_change, neighborhood, read_extract
from osm_roadnet import windows_https_proxy
from sandbox_server import Sandbox
from screenshot_roadnet import review_screenshot, screenshot_preview

FIXTURE = Path(__file__).with_name('duboce.osm.json')
BOUNDS = (-122.4238, 37.7675, -122.421, 37.7704)
CROSSINGS = {'65292028', '65307645', '65309825', '65309827', '65309828', '65314348', '65314351'}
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


class NeighborhoodTests(unittest.TestCase):
    def setUp(self):
        self.elements = read_extract(FIXTURE.read_bytes(), FIXTURE.name)

    def preview(self, **kwargs):
        return prepare_gates(neighborhood(self.elements, BOUNDS, **kwargs))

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
        adjusted = self.preview(allow_left=True)['movements']
        allowed = {(m['source'], m['target']) for m in adjusted if m['enabled']}
        self.assertTrue(any((m['source'], m['target']) in allowed for m in preview['movements']
                            if m['reason'] == '未标左转，试跑默认禁用。'))
        self.assertTrue(all((m['source'], m['target']) not in allowed for m in original))

    def test_online_and_file_share_preview(self):
        with TemporaryDirectory() as temp, patch('sandbox_server.fetch_ways', return_value=self.elements):
            sandbox = Sandbox(Path(temp) / 'engine.exe', data_dir=temp)
            self.addCleanup(sandbox.close)
            request = {'selection': ','.join(map(str, BOUNDS))}
            online = sandbox.preview_neighborhood(request)
            for filename, data in [('district.osm', to_osm_xml(self.elements)), ('district.json', FIXTURE.read_bytes())]:
                upload = sandbox.upload_neighborhood({'filename': filename, 'data_base64': b64encode(data).decode()})
                self.assertTrue(upload['overview'])
                local = sandbox.preview_neighborhood(dict(request, upload_id=upload['upload_id']))
                self.assertEqual({k: v for k, v in online.items() if k != 'preview_id'},
                                 {k: v for k, v in local.items() if k != 'preview_id'})

    def test_pbf_and_rejected_inputs(self):
        from osmium import SimpleWriter
        from osmium.osm import mutable
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'city.osm.pbf'
            with SimpleWriter(str(path)) as writer:
                writer.add_node(mutable.Node(id=1, location=(-122.422, 37.769)))
                writer.add_node(mutable.Node(id=2, location=(-122.421, 37.769)))
                writer.add_way(mutable.Way(id=1, nodes=[1, 2], tags={'highway': 'residential', 'oneway': '-1'}))
            preview = neighborhood(read_extract(path.read_bytes(), path.name), BOUNDS)
            self.assertEqual([edge['sign'] for road in preview['roads'] for edge in road['edges']], [-1])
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
    def test_duboce_native_traversal(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        self.assertTrue(exe.is_file(), str(exe))
        preview = self.preview()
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
