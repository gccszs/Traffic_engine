from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from legacy_roadnet import MAX_MAP_BYTES, inspect_legacy_roadnet
from roadnet import RoadnetError, compile_roadnet, load


BASIC = ROOT / "tests/scenarios/basic/road.xml"
SIGNALS = ROOT / "tests/signals/scenario/road.xml"


class LegacyRoadnetTests(unittest.TestCase):
    def test_native_fixtures(self):
        basic = inspect_legacy_roadnet(BASIC.read_bytes())
        self.assertEqual(basic["format"], "legacy-road-xml")
        self.assertEqual(basic["links"][0]["start"], {"kind": "M", "id": 0})
        signals = inspect_legacy_roadnet(SIGNALS.read_bytes())
        self.assertEqual(signals["counts"]["Controller"], 1)
        self.assertEqual(signals["links"][0]["end"], {"kind": "C", "id": 0})

    def test_curved_shared_path_and_export_trailing_comma(self):
        root = ET.parse(BASIC).getroot()
        root.find("Baseline/Point_Count").text = "3"
        root.find("Baseline/Points").text = "0 0,400 50,800 0,"
        first = root.find("Link")
        first.find("Is_Curve").text = "1"
        reverse = ET.fromstring(ET.tostring(first))
        reverse.find("Object_ID").text = "1"
        reverse.find("Link_Start/Object_ID").text = "1"
        reverse.find("Link_End/Object_ID").text = "0"
        root.append(reverse)
        result = inspect_legacy_roadnet(ET.tostring(root))
        self.assertEqual(result["baselines"], [{"id": 0, "points": [[0, 0], [400, 50], [800, 0]]}])
        self.assertEqual([link["path_id"] for link in result["links"]], [0, 0])
        self.assertTrue(all(link["is_curve"] for link in result["links"]))

    def test_wide_legacy_road(self):
        root = ET.parse(BASIC).getroot()
        root.find("Link/Lane_Number").text = "8"
        self.assertEqual(inspect_legacy_roadnet(ET.tostring(root))["links"][0]["lane_count"], 8)

    def test_rejects_invalid_topology_and_geometry(self):
        mutations = {
            "Link/Link_End/Object_ID": ("99", "unknown endpoint"),
            "Link/Object_ID": ("1", "expected array index"),
            "Link/Path_ID": ("1", r"Link\[0\]/Path_ID"),
            "Link/Lane_Number": ("0", r"Link\[0\]/Lane_Number"),
            "Baseline/Point_Count": ("3", "Point_Count does not match"),
            "Baseline/Points": ("0 0,0 0", "baseline has zero length"),
        }
        for path, (value, error) in mutations.items():
            with self.subTest(path=path):
                root = ET.parse(BASIC).getroot()
                root.find(path).text = value
                with self.assertRaisesRegex(RoadnetError, error):
                    inspect_legacy_roadnet(ET.tostring(root))

    def test_rejects_unsupported_payloads(self):
        for data in (b"", b"<Data>".ljust(MAX_MAP_BYTES + 1), b"<invalid>", b"<osm/>",
                     b"<Data><OD/></Data>", "<!DOCTYPE Data><Data/>".encode("utf-16"),
                     b'<?xml version="1.0" encoding="utf-7"?><Data/>'):
            with self.subTest(length=len(data), prefix=data[:24]):
                with self.assertRaises(RoadnetError):
                    inspect_legacy_roadnet(data)

    def test_supports_declared_legacy_chinese_encoding(self):
        root = ET.parse(BASIC).getroot()
        root.find("Link/Object_Label").text = "西向主路"
        for encoding in ("gb2312", "gbk", "gb18030", "cp936"):
            with self.subTest(encoding=encoding):
                data = ET.tostring(root, encoding=encoding, xml_declaration=True)
                report = inspect_legacy_roadnet(data)
                self.assertEqual(report["links"][0]["label"], "西向主路")

    def test_compiler_profiles_are_readable_by_legacy_inspector(self):
        for example in ("basic", "junction", "corridor", "ramp", "mixed"):
            with self.subTest(example=example), tempfile.TemporaryDirectory() as temporary:
                candidate = load(Path(__file__).with_name(f"{example}.json"))
                output = compile_roadnet(candidate, temporary)
                report = inspect_legacy_roadnet((output / "road.xml").read_bytes())
                self.assertEqual(len(report["links"]), len(candidate["edges"]))


if __name__ == "__main__":
    unittest.main()
