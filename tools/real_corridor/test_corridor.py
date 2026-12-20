import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

from corridor import decide, demand, fcd_steps, forecast, lane_pairs, select_path


class CorridorTest(unittest.TestCase):
    def test_causal_forecast(self):
        self.assertIsNone(forecast([25]))
        self.assertEqual(forecast([28,37]),45)
        self.assertEqual(forecast([30,4]),0)
        self.assertEqual(forecast([55,41]),33)

    def test_control_boundary_and_fallback(self):
        for mode in ('realtime','shadow','forecast'):
            self.assertEqual(decide(mode,37,None,22),22)
            self.assertEqual(decide(mode,42,None,22),60/3.6)
        self.assertEqual(decide('shadow',37,45,22),22)
        self.assertEqual(decide('forecast',37,45,22),60/3.6)
        self.assertEqual(decide('forecast',37,45,13),13)

    def test_turn_markings(self):
        src=dict(lanes=3,lane_turns=[['none'],['through','slight_right'],['slight_right']])
        self.assertEqual(lane_pairs(src,dict(lanes=2)),[(1,0),(2,1)])
        with self.assertRaises(ValueError):
            lane_pairs(dict(lanes=1,lane_turns=[['right']]),dict(lanes=2))

    def test_no_invented_connections(self):
        edges=[dict(id='a',way_id=2),dict(id='b',way_id=3)]
        link=dict(source='a',target='b',turn='through',enabled=False)
        net=dict(roads=[dict(tags={'highway':'motorway'}, edges=edges)],movements=[link])
        with self.assertRaises(ValueError):
            select_path(net,2,3)
        link['enabled']=True
        self.assertEqual(select_path(net,2,3),edges)
        with self.assertRaises(ValueError):
            select_path(net,3,2)

    def test_same_demand(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            self.assertEqual(demand(d,[dict(id='a')],723),422)
            file=d/'traffic.rou.xml'
            xml=file.read_bytes()
            self.assertEqual(len(ET.parse(file).findall('vehicle')),422)
            demand(d,[dict(id='a')],723)
            self.assertEqual(xml,file.read_bytes())

    def test_compare_vehicle_data_excluding_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            def frames(meta,speed):
                f=Path(td)/'out.xml'
                f.write_text(f'<!--{meta}--><fcd-export><timestep time="0"><vehicle id="v0" speed="{speed}"/></timestep></fcd-export>')
                return list(fcd_steps(f))
            self.assertEqual(frames('today',8),frames('tomorrow',8))
            self.assertNotEqual(frames('today',8),frames('today',9))


if __name__ == '__main__':
    unittest.main()
