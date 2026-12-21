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
from neighborhood_compile import compile_neighborhood, prepare_gates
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


def signal_crossing(lights=(2, 4)):
    """Stop lines 11 m west and east of the shared node, in OSM way order."""
    positions = [(-.001, 0), (-.0001, 0), (0, 0), (.0001, 0), (.001, 0), (0, -.001), (0, .001)]
    elements = [dict(type='node', id=i, lon=x, lat=y,
                     tags={'highway': 'traffic_signals'} if i in lights else {})
                for i, (x, y) in enumerate(positions, 1)]
    for i, refs in enumerate(([1, 2, 3, 4, 5], [6, 3, 7]), 10):
        elements.append(dict(type='way', id=i, nodes=refs, tags={'highway': 'residential'}))
    return elements


SIGNAL_BOUNDS = (-.002, -.002, .002, .002)


class NeighborhoodTests(unittest.TestCase):
    def setUp(self):
        self.elements = read_extract(FIXTURE.read_bytes(), FIXTURE.name)

    def preview(self, **kwargs):
        return prepare_gates(neighborhood(self.elements, BOUNDS, **kwargs))

    def test_stop_line_signals_are_directional_and_compiled_once(self):
        elements = signal_crossing()
        elements[1]['tags']['traffic_signals:direction'] = 'forward'
        elements[3]['tags']['direction'] = 'backward'
        elements[7]['nodes'].insert(1, 8)
        elements.append(dict(type='node', id=8, lon=-.0002, lat=0, tags={'highway':'traffic_signals'}))
        for options in ({}, {'complete_edges': True}, {'center_only': True}):
            preview = neighborhood(elements, SIGNAL_BOUNDS, **options)
            self.assertEqual(len(preview['junctions']), 1)
            signal = preview['junctions'][0]['signal']
            self.assertEqual({m['node'] for m in signal['matches']}, {'2', '4', '8'})
            self.assertEqual(len(signal['approaches']), 2)
            with TemporaryDirectory() as temp:
                compile_neighborhood(preview, temp)
                manifest = json.loads((Path(temp) / 'manifest.json').read_text(encoding='utf-8'))
                expected = {manifest['edge_ids'][edge['id']] for road in preview['roads']
                            for edge in road['edges'] if edge['target'] == '3' and road['way_id'] == 10}
                actual = ET.parse(Path(temp) / 'road.xml').findall('Cross/SignalApproach')
                self.assertEqual([int(a.get('source')) for a in actual], sorted(expected))
        elements[2]['tags']['highway'] = 'traffic_signals'
        center = neighborhood(elements, SIGNAL_BOUNDS)['junctions'][0]['signal']
        self.assertEqual(len(center['approaches']), 4)

    def test_unrelated_signals_do_not_control_the_crossing(self):
        for case in ('reverse', 'too_far', 'footway', 'barrier', 'oneway', 'outside', 'crossing'):
            with self.subTest(case=case):
                elements = signal_crossing((2,))
                bounds = SIGNAL_BOUNDS
                if case == 'reverse':
                    elements[1]['tags']['direction'] = 'backward'
                elif case == 'too_far':
                    elements[1]['lon'] = -.0006
                elif case == 'footway':
                    elements[7]['nodes'].remove(2)
                    elements.append(dict(type='way', id=12, nodes=[1, 2, 6], tags={'highway':'footway'}))
                elif case == 'barrier':
                    elements[2]['tags']['barrier'] = 'gate'
                elif case == 'oneway':
                    elements[7]['tags']['oneway'] = '-1'
                elif case == 'outside':
                    bounds = (-.00005, -.002, .002, .002)
                else:
                    elements[1]['tags'] = {'highway':'crossing', 'crossing:signals':'yes'}
                preview = neighborhood(elements, bounds, complete_edges=True)
                self.assertTrue(preview['junctions'])
                self.assertFalse(any(j['signal']['tagged'] for j in preview['junctions']))

    def test_signal_follows_only_a_legal_same_layer_continuation(self):
        elements = signal_crossing((2,))
        elements[7]['nodes'] = [1, 2, 8]
        elements.extend([dict(type='node', id=8, lon=-.00005, lat=0),
                         dict(type='way', id=12, nodes=[8, 3, 4, 5], tags={'highway':'residential'})])
        preview = neighborhood(elements, SIGNAL_BOUNDS)
        self.assertEqual([j['id'] for j in preview['junctions'] if j['signal']['tagged']], ['3'])
        elements[-1]['tags']['layer'] = '1'
        preview = neighborhood(elements, SIGNAL_BOUNDS)
        self.assertFalse(any(j['signal']['tagged'] for j in preview['junctions']))

    def test_directional_signal_at_way_split_is_not_counted_twice(self):
        elements = signal_crossing((2,))
        elements[1]['tags']['traffic_signals:direction'] = 'forward'
        elements[7]['nodes'] = [1, 2]
        elements.append(dict(type='way', id=12, nodes=[2, 3, 4, 5], tags={'highway':'residential'}))
        preview = neighborhood(elements, SIGNAL_BOUNDS)
        controlled = {j['id']: j['signal']['approaches'] for j in preview['junctions'] if j['signal']['tagged']}
        expected = [e['id'] for road in preview['roads'] for e in road['edges']
                    if e['source'] == '1' and e['target'] == '2']
        self.assertEqual(controlled, {'2': expected})

    def test_signal_between_two_junctions_needs_a_clear_destination(self):
        elements = signal_crossing((2,))
        elements[7]['nodes'].insert(1, 8)
        elements.extend([dict(type='node', id=8, lon=-.0002, lat=0),
                         dict(type='node', id=9, lon=-.0002, lat=.001),
                         dict(type='way', id=12, nodes=[8, 9], tags={'highway':'residential'})])
        for direction, expected in [('both', []), ('forward', ['3']), ('backward', ['8'])]:
            elements[1]['tags']['traffic_signals:direction'] = direction
            preview = neighborhood(elements, SIGNAL_BOUNDS)
            self.assertEqual([j['id'] for j in preview['junctions'] if j['signal']['tagged']], expected)
            self.assertEqual(any(i['kind'] == 'signal' for i in preview['issues']), not expected)

    @unittest.skipUnless(RUN_NATIVE, 'run with --native to exercise Windows engine')
    def test_stop_line_signals_change_in_native_engine(self):
        exe = Path(os.environ.get('SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
        preview = neighborhood(signal_crossing(), SIGNAL_BOUNDS, complete_edges=True)
        with TemporaryDirectory() as temp:
            compile_neighborhood(preview, temp)
            with EngineClient(exe, Path(temp), seed=723) as engine:
                for steps, expected in [(1, 'GR'), (7, 'YR'), (2, 'RR'), (2, 'RG')]:
                    engine.step(steps)
                    signals = engine.get_signals()['signals']
                    self.assertEqual(len(signals), 1)
                    self.assertEqual(''.join(p['color'] for p in signals[0]['phases']), expected)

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
            updated = sandbox.preview_neighborhood({'preview_id': full['preview_id'], 'allow_left': True})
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

    def test_boundary_completion_uses_real_nodes_and_refuses_partial_or_missing_sources(self):
        with TemporaryDirectory() as temp, closing(Sandbox(Path('engine.exe'), data_dir=temp)) as sandbox:
            request = {'selection': ','.join(map(str, BOUNDS)), 'preset': 'duboce', 'complete_edges': True}
            preview = sandbox.preview_neighborhood(request)
            self.assertTrue(preview['complete_edges'])
            self.assertFalse(preview['center_only'])
            restored = [road for road in preview['roads'] if road.get('completed')]
            self.assertEqual(len(restored), 12)
            west = next(r for r in restored if r['way_id'] == 341016811)
            self.assertEqual(west['completed'][0]['node'], 65292403)
            self.assertFalse(any(n.startswith('cut:') for r in restored for n in r['endpoints']))
            self.assertLess(west['points'][-1][0], 0)
            self.assertLess(west['completed'][0]['length_m'], 3)
            cut, = [r for r in preview['roads'] if r['truncated']]
            self.assertEqual(cut['name'], 'Julian Avenue')
            self.assertIn('150 m', cut['cut_reason'])
            blocked = {edge['id'] for edge in cut['edges']}
            self.assertTrue(blocked.isdisjoint(e['id'] for e in preview['boundaries']['entries']))
            updated = sandbox.preview_neighborhood({'preview_id':preview['preview_id'], 'allow_left':True})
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

    def test_cut_directions_cannot_spawn_but_may_remain_destinations(self):
        preview = self.preview()
        cut = {e['id'] for r in preview['roads'] if r['truncated'] for e in r['edges']}
        self.assertEqual(len(cut), 22)
        options = boundary_options(preview)
        self.assertTrue(cut.isdisjoint(e['id'] for e in options['entries']))
        destinations, _ = select_routes(preview)
        self.assertTrue(cut.intersection(destinations.values()))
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
            self.assertTrue(left and all(not m['enabled'] for m in left))
            allowed = sandbox.screenshot_neighborhood(dict(request,allow_left=True))
            self.assertTrue(any(m['enabled'] and m['turn']=='left' for m in allowed['movements']))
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
