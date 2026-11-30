import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('roadnet',ROOT/'tools/roadnet.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
BASE=r.load(Path(__file__).with_name('basic.json'))

class RoadnetTests(unittest.TestCase):
    def test_valid_compilation(self):
        with tempfile.TemporaryDirectory() as temp:
            out=r.compile_roadnet(BASE,temp)
            road=ET.parse(out/'road.xml').getroot();od=ET.parse(out/'od.xml').getroot()
            self.assertEqual(road.findtext('Link/Limited_Speed'),'16')
            self.assertEqual(road.findtext('Link/Link_End/Object_ID'),'1')
            self.assertEqual(od.findtext('flow/demand'),'30')
            self.assertEqual(json.loads((out/'manifest.json').read_text())['edge_ids'],{'eastbound':0})
    def test_rejections(self):
        mutations=[
            lambda d:d.update(schema_version='2.0'),
            lambda d:d.update(profile='general'),
            lambda d:d['coordinates'].update(unit='pixels'),
            lambda d:d['coordinates'].update(crs='EPSG:4326'),
            lambda d:d['nodes'][1].update(id='west'),
            lambda d:d['nodes'][1].update(x=float('nan')),
            lambda d:d['nodes'][1].update(y=float('inf')),
            lambda d:d['nodes'][1].update(x=True),
            lambda d:d['nodes'][1].update(kind='signal'),
            lambda d:d['edges'][0].update(id='bad id'),
            lambda d:d['edges'][0].update(source='missing'),
            lambda d:d['edges'][0].update(target='west'),
            lambda d:d['edges'][0].update(direction='both'),
            lambda d:d['edges'][0].update(lanes=0),
            lambda d:d['edges'][0].update(lanes=6),
            lambda d:d['edges'][0].update(lanes=2),
            lambda d:d['edges'][0].update(length_m=50),
            lambda d:d['edges'][0].update(length_m=5000),
            lambda d:d['edges'][0].update(length_m=799),
            lambda d:d['edges'][0].update(speed_mps=0),
            lambda d:d['edges'][0].update(speed_mps=16.5),
            lambda d:d['nodes'][1].update(y=10),
            lambda d:d['demands'][0].update(destination_edge='missing'),
            lambda d:d['demands'][0].update(vehicles_per_minute=-1),
            lambda d:d['edges'][0].update(signals=[]),
        ]
        for mutate in mutations:
            doc=copy.deepcopy(BASE);mutate(doc)
            with self.subTest(doc=doc):
                with tempfile.TemporaryDirectory() as temp:
                    out=Path(temp)/'output'
                    with self.assertRaises(r.RoadnetError):r.compile_roadnet(doc,out)
                    self.assertFalse(out.exists())
    def test_duplicate_keys_and_nonfinite_json(self):
        for text in ['{"x":1,"x":2}','{"x":NaN}','{"x":Infinity}']:
            with tempfile.TemporaryDirectory() as temp:
                path=Path(temp)/'bad.json';path.write_text(text)
                with self.assertRaises(r.RoadnetError):r.load(path)
    def test_translation_preserves_length(self):
        doc=copy.deepcopy(BASE)
        for node in doc['nodes']:node['x']+=100;node['y']+=500
        with tempfile.TemporaryDirectory() as temp:
            out=r.compile_roadnet(doc,temp)
            manifest=json.loads((out/'manifest.json').read_text())
            self.assertEqual(manifest['coordinate_translation_m'],[100,500])
            self.assertEqual(ET.parse(out/'road.xml').findtext('MarginalPoint/x'),'0')

if __name__=='__main__':unittest.main(verbosity=2)
