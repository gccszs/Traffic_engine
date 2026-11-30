"""Validate and inspect legacy teaching and RoadMakerGraph road-network XML."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from roadnet import RoadnetError, require


MAX_MAP_BYTES = 4 * 1024 * 1024
INTEGER = re.compile(r"[+-]?[0-9]{1,10}")
POINT = re.compile(r"([+-]?[0-9]{1,10}) ([+-]?[0-9]{1,10})")
DECLARED_ENCODING = re.compile(rb"^<\?xml\s+[^?]*?\sencoding\s*=\s*(['\"])([a-zA-Z0-9_.-]+)\1")
LEGACY_CHINESE_ENCODINGS = {"gb2312", "gbk", "gb18030", "cp936"}


class MapTreeBuilder(ET.TreeBuilder):
    def doctype(self, name, public_id, system_id):
        raise RoadnetError("Map XML must not contain a document type declaration")


def field(element, name, where, *, optional=False):
    children = element.findall(name)
    if optional and not children:
        return None
    require(len(children) == 1, f"{where}/{name}: expected one field")
    require(not len(children[0]), f"{where}/{name}: expected text")
    return (children[0].text or "").strip()


def integer(value, where, low=-(2**31), high=2**31 - 1):
    require(value is not None and INTEGER.fullmatch(value), f"{where}: expected an integer")
    result = int(value)
    require(low <= result <= high, f"{where}: outside [{low}, {high}]")
    return result


def integer_field(element, name, where, *bounds):
    return integer(field(element, name, where), f"{where}/{name}", *bounds)


def family(root, tag, id_field, limit):
    rows = root.findall(tag)
    require(len(rows) <= limit, f"{tag}: at most {limit} records")
    for index, row in enumerate(rows):
        object_id = integer_field(row, id_field, f"{tag}[{index}]")
        require(object_id == index, f"{tag}[{index}]/{id_field}: expected array index {index}, got {object_id}")
    return rows


def endpoint(link, name, where, nodes):
    elements = link.findall(name)
    require(len(elements) == 1, f"{where}/{name}: expected one endpoint")
    value = elements[0]
    where = f"{where}/{name}"
    kind = field(value, "Object_Type", where)
    object_id = integer_field(value, "Object_ID", where)
    require((kind, object_id) in nodes, f"{where}: unknown endpoint {kind}:{object_id}")
    return {"kind": kind, "id": object_id}


def baseline_points(element, where):
    expected_count = integer_field(element, "Point_Count", where, 2, 2**31 - 1)
    text = field(element, "Points", where)
    coordinates = text.removesuffix(",").split(",")
    require(len(coordinates) == expected_count, f"{where}: Point_Count does not match Points")
    points = []
    for index, position in enumerate(coordinates):
        match = POINT.fullmatch(position)
        require(match, f"{where}/Points[{index}]: expected integer x and y separated by one space")
        points.append([integer(component, f"{where}/Points[{index}]") for component in match.groups()])
    require(any(point != points[0] for point in points[1:]), f"{where}: baseline has zero length")
    return points


def validate_lanes(rows, links):
    seen = set()
    for index, row in enumerate(rows):
        where = f"Lane[{index}]"
        link_id = integer_field(row, "Link_ID", where, 0, len(links) - 1)
        lane_id = integer_field(row, "Lane_ID", where, 0, links[link_id]["lane_count"] - 1)
        require((link_id, lane_id) not in seen, f"{where}: duplicate lane {link_id}:{lane_id}")
        seen.add((link_id, lane_id))
        for turn in ("Left_Turn", "Straight_Turn", "Right_Turn"):
            integer_field(row, turn, where, 0, 1)


def validate_controllers(rows, cross_count, link_count):
    require(len(rows) <= cross_count, "Controller: more controllers than intersections")
    seen_crosses = set()
    for index, controller in enumerate(rows):
        where = f"Controller[{index}]"
        cross_id = field(controller, "Cross_ID", where, optional=True)
        if cross_id is not None:
            cross_id = integer(cross_id, f"{where}/Cross_ID", 0, cross_count - 1)
            require(cross_id not in seen_crosses, f"{where}: duplicate controller for intersection {cross_id}")
            seen_crosses.add(cross_id)
        phases = family(controller, "Phase", "Phase_ID", 6)
        require(len(phases) == integer_field(controller, "Phase_Number", where, 1, 6),
                f"{where}: Phase_Number does not match Phase records")
        for phase_id, phase in enumerate(phases):
            phase_where = f"{where}/Phase[{phase_id}]"
            integer_field(phase, "Direction", phase_where, 0, 2)
            approaches = phase.findall("Connect_Link_ID")
            require(len(approaches) == 1, f"{phase_where}/Connect_Link_ID: expected one link pair")
            for tag in ("A", "B"):
                integer_field(approaches[0], tag, f"{phase_where}/Connect_Link_ID", -4, link_count - 1)


def inspect_legacy_roadnet(data):
    """Return JSON-ready geometry and counts without changing the XML document."""
    require(0 < len(data) <= MAX_MAP_BYTES, f"Map XML must be between 1 and {MAX_MAP_BYTES} bytes")
    try:
        # Expat handles Unicode XML directly but cannot decode these legacy multibyte encodings.
        declaration = DECLARED_ENCODING.match(data)
        encoding = declaration[2].decode("ascii").lower() if declaration else None
        source = data.decode(encoding) if encoding in LEGACY_CHINESE_ENCODINGS else data
        root = ET.fromstring(source, parser=ET.XMLParser(target=MapTreeBuilder()))
    except RoadnetError:
        raise
    except (ET.ParseError, LookupError, ValueError) as error:
        raise RoadnetError(f"Invalid map XML: {error}") from error
    require(root.tag == "Data", "Legacy map root must be <Data>")

    nodes = {}
    for kind, tag, limit in (("M", "MarginalPoint", 50), ("C", "Cross", 200)):
        for object_id, element in enumerate(family(root, tag, "Object_ID", limit)):
            where = f"{tag}[{object_id}]"
            nodes[kind, object_id] = {
                "kind": kind, "id": object_id,
                "label": field(element, "Object_Label", where, optional=True),
                "x": integer_field(element, "x", where), "y": integer_field(element, "y", where),
            }
    baselines = [{"id": path_id, "points": baseline_points(element, f"Baseline[{path_id}]")}
                 for path_id, element in enumerate(family(root, "Baseline", "Path_ID", 200))]
    links = []
    for link_id, element in enumerate(family(root, "Link", "Object_ID", 400)):
        where = f"Link[{link_id}]"
        links.append({
            "id": link_id,
            "label": field(element, "Object_Label", where, optional=True),
            "road_id": integer_field(element, "Road_ID", where, 0, 2**31 - 1),
            "path_id": integer_field(element, "Path_ID", where, 0, len(baselines) - 1),
            "start": endpoint(element, "Link_Start", where, nodes),
            "end": endpoint(element, "Link_End", where, nodes),
            "lane_count": integer_field(element, "Lane_Number", where, 1, 5),
            "is_curve": bool(integer_field(element, "Is_Curve", where, 0, 1)),
            "limited_speed": integer_field(element, "Limited_Speed", where, 1, 2**31 - 1),
        })
    require(links, "No Link records in legacy map")
    validate_lanes(root.findall("Lane"), links)
    validate_controllers(root.findall("Controller"), sum(kind == "C" for kind, _ in nodes), len(links))
    counts = Counter(element.tag for element in root)
    return {"format": "legacy-road-xml", "counts": dict(sorted(counts.items())),
            "nodes": list(nodes.values()), "baselines": baselines, "links": links}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Legacy map XML, including .txt files containing legacy XML")
    args = parser.parse_args()
    try:
        with args.input.open("rb") as source:
            report = inspect_legacy_roadnet(source.read(MAX_MAP_BYTES + 1))
    except (OSError, RoadnetError) as error:
        parser.exit(2, f"legacy roadnet error: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
