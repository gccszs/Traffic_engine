"""Normalize OSM extracts and derive a directed, auditable sandbox road network."""

from collections import Counter, defaultdict, deque
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from osm_roadnet import DRIVABLE, clip
from neighborhood_compile import connected_center

MAX_UPLOAD_BYTES = 32 * 1024 * 1024
MAX_ELEMENTS = 300_000
DEFAULT_ALLOW_UNMARKED_LEFT = True
HIGHWAYS = set(DRIVABLE.split('|')) | {'service', 'road'}
MAIN_ROADS = {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified'}
DENIED = {'no', 'private'}
DIRECTION = {
    'yes': (1,), 'true': (1,), '1': (1,), '-1': (-1,),
    'no': (1, -1), 'false': (1, -1), '0': (1, -1),
}
REQUIRED_TURNS = {'only_straight_on': 'through', 'only_left_turn': 'left', 'only_right_turn': 'right'}


class OsmTreeBuilder(ET.TreeBuilder):
    def doctype(self, name, public_id, system_id):
        raise ValueError('OSM XML 不支持 DTD。')


def read_extract(data, filename):
    if not 0 < len(data) <= MAX_UPLOAD_BYTES:
        raise ValueError('OSM 文件须小于或等于 32 MiB。')
    suffix = Path(filename).suffix.lower()
    if suffix in {'.osc', '.o5m', '.opl'}:
        raise ValueError('暂不支持此格式。OSC 是更新文件，需要配套底图。')
    if suffix == '.pbf':
        try:
            from osmium import FileProcessor
            from osmium.io import FileBuffer
        except ImportError as error:
            raise ValueError('读取 OSM PBF 需要安装 Python 包 osmium。') from error
        result = []
        try:
            for obj in FileProcessor(FileBuffer(data, 'pbf')):
                item = {'type': {'n': 'node', 'w': 'way', 'r': 'relation'}[obj.type_str()],
                        'id': obj.id, 'tags': dict(obj.tags)}
                if obj.version:
                    item['version'] = obj.version
                if item['type'] == 'node':
                    item.update(lon=obj.location.lon, lat=obj.location.lat)
                elif item['type'] == 'way':
                    item['nodes'] = [node.ref for node in obj.nodes]
                else:
                    item['members'] = [{'type': {'n': 'node', 'w': 'way', 'r': 'relation'}[m.type],
                                        'ref': m.ref, 'role': m.role} for m in obj.members]
                result.append(item)
        except (RuntimeError, ValueError, KeyError) as error:
            raise ValueError(f'OSM PBF 无法解析：{error}') from error
        return result
    if data.removeprefix(b'\xef\xbb\xbf').lstrip().startswith((b'{', b'[')) or suffix == '.json':
        document = json.loads(data)
        elements = document.get('elements') if isinstance(document, dict) else document
        if not isinstance(elements, list) or (isinstance(document, dict) and document.get('remark')):
            raise ValueError('需要完整的 OSM JSON 或 Overpass JSON elements。')
        return elements
    result = []
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(target=OsmTreeBuilder()))
        if root.tag != 'osm':
            raise ValueError('需要 <osm> 底图文件。')
        for obj in root:
            if obj.tag not in {'node', 'way', 'relation'}:
                continue
            result.append(from_xml(obj))
    except (ET.ParseError, KeyError) as error:
        raise ValueError('OSM XML 无法解析。') from error
    return result


def from_xml(obj, *, deleted=False):
    item = {'type': obj.tag, 'id': int(obj.attrib['id']),
            'tags': {tag.attrib['k']: tag.attrib['v'] for tag in obj.findall('tag')}}
    if 'version' in obj.attrib:
        item['version'] = int(obj.attrib['version'])
    if deleted:
        return item
    if obj.tag == 'node':
        item.update(lon=float(obj.attrib['lon']), lat=float(obj.attrib['lat']))
    elif obj.tag == 'way':
        item['nodes'] = [int(node.attrib['ref']) for node in obj.findall('nd')]
    else:
        item['members'] = [dict(member.attrib, ref=int(member.attrib['ref'])) for member in obj.findall('member')]
    return item


def apply_change(elements, data):
    """Apply an osmChange to its base without altering cached source elements."""
    if not 0 < len(data) <= MAX_UPLOAD_BYTES:
        raise ValueError('OSC 更新文件须小于或等于 32 MiB。')
    known = {}
    for item in elements:
        if not isinstance(item, dict) or type(item.get('id')) is not int or not isinstance(item.get('type'), str):
            raise ValueError('底图对象格式有误。')
        known[item['type'], item['id']] = item
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(target=OsmTreeBuilder()))
        if root.tag != 'osmChange':
            raise ValueError('更新文件须为 <osmChange>。')
        for operation in root:
            if operation.tag not in {'create', 'modify', 'delete'}:
                raise ValueError('OSC 包含未知的更新操作。')
            for obj in operation:
                if obj.tag not in {'node', 'way', 'relation'}:
                    raise ValueError('OSC 包含未知的地图对象。')
                item = from_xml(obj, deleted=operation.tag == 'delete')
                key = item['type'], item['id']
                previous = known.get(key)
                if (operation.tag == 'create') == (previous is not None):
                    raise ValueError(f'OSC 对象 {key[0]}/{key[1]} 与底图不匹配。')
                version = item.get('version')
                old_version = previous.get('version') if previous else None
                if type(version) is int and type(old_version) is int and version != old_version + 1:
                    raise ValueError(f'OSC 对象 {key[0]}/{key[1]} 版本与底图不匹配。')
                if operation.tag == 'delete':
                    del known[key]
                else:
                    known[key] = item
    except (ET.ParseError, KeyError) as error:
        raise ValueError('OSC 更新文件无法解析。') from error
    return list(known.values())


def extract_extent(elements):
    if len(elements) > MAX_ELEMENTS:
        raise ValueError('文件元素超过 30 万，请先裁剪到城区范围。')
    west, south, east, north = 180.0, 90.0, -180.0, -90.0
    for item in elements:
        if not isinstance(item, dict):
            continue
        geometry = item.get('geometry', [])
        points = [item] if item.get('type') == 'node' else geometry if isinstance(geometry, list) else []
        for point in points:
            position = coordinate(point)
            if position:
                lon, lat = position
                west, south, east, north = min(west, lon), min(south, lat), max(east, lon), max(north, lat)
    if east < west or south < -80 or north > 80 or east-west > 180:
        raise ValueError('文件没有可定位的坐标，或超出支持的纬度和经度范围。')
    lon, lat = (west+east)/2, (south+north)/2
    dx = min(.012 / math.cos(math.radians(lat)), max(.0002, (east-west)/2 + .00005))
    dy = min(.012, max(.0002, (north-south)/2 + .00005))
    return (west, south, east, north), (max(-180, lon-dx), max(-80, lat-dy),
                                        min(180, lon+dx), min(80, lat+dy))


def extract_overview(elements):
    nodes = {item['id']: coordinate(item) for item in elements
             if isinstance(item, dict) and item.get('type') == 'node' and type(item.get('id')) is int}
    overview = []
    for item in elements:
        if not isinstance(item, dict) or item.get('type') != 'way' or not isinstance(item.get('tags'), dict):
            continue
        highway = item['tags'].get('highway')
        if not isinstance(highway, str) or highway not in HIGHWAYS:
            continue
        refs = item.get('nodes', [])
        geometry = item.get('geometry', [])
        if isinstance(refs, list) and refs and all(type(ref) is int for ref in refs):
            points = [nodes.get(ref) for ref in refs]
        elif isinstance(geometry, list):
            points = [coordinate(p) for p in geometry]
        else:
            continue
        if not all(points):
            continue
        stride = max(1, (len(points)-1) // 30)
        if len(points) >= 2:
            overview.append([*points[:-1:stride], points[-1]])
        if len(overview) >= 1000:
            break
    return overview


def coordinate(obj):
    try:
        lon, lat = float(obj['lon']), float(obj['lat'])
    except (TypeError, ValueError, KeyError):
        return None
    return (lon, lat) if -180 <= lon <= 180 and -90 <= lat <= 90 else None


def inside(point, bounds):
    w, s, e, n = bounds
    return w <= point[0] <= e and s <= point[1] <= n


def direction(tags):
    for mode in ('motorcar', 'motor_vehicle', 'vehicle'):
        value = tags.get(f'oneway:{mode}')
        if value is not None:
            return DIRECTION.get(value, ())
    if 'oneway' in tags:
        return DIRECTION.get(tags['oneway'], ())
    if tags.get('junction') in {'roundabout', 'circular'} or tags.get('highway') == 'motorway':
        return (1,)
    return (1, -1)


def access(tags, suffix=''):
    for mode in ('motorcar', 'motor_vehicle', 'vehicle', 'access'):
        value = tags.get(mode + suffix)
        if value is not None:
            return value
    return None


def direction_tag(tags, key, sign, directed):
    suffix = 'forward' if sign == 1 else 'backward'
    return tags.get(f'{key}:{suffix}', tags.get(key) if directed else None)


def lane_info(tags, sign, directed):
    suffix = 'forward' if sign == 1 else 'backward'
    value = direction_tag(tags, 'lanes', sign, directed)
    raw_turns = direction_tag(tags, 'turn:lanes', sign, directed)
    # Both directions are listed left to right as seen by the driver.
    # Keep empty lanes in place, including a trailing empty field.
    turns = [[part.strip() for part in item.split(';')] for item in raw_turns.split('|')] if raw_turns else []
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 2 and int(value) >= 1:
        return int(value), '原始数据', turns
    if turns:
        return len(turns), '推断', turns
    total = tags.get('lanes', '')
    other = tags.get('lanes:backward' if suffix == 'forward' else 'lanes:forward', '')
    if not directed and re.fullmatch(r'[1-9][0-9]?', total):
        if re.fullmatch(r'[1-9][0-9]?', other) and int(other) < int(total):
            return int(total) - int(other), '推断', turns
        if int(total) % 2 == 0 and 'lanes:both_ways' not in tags:
            return int(total) // 2, '推断', turns
    return 1, '试跑默认值', turns


def motorcar_lanes(tags, sign, directed, count):
    """Resolve per-lane access from the most specific applicable vehicle class."""
    allowed = [None] * count
    for mode in ('motorcar', 'motor_vehicle', 'vehicle', 'access'):
        raw = direction_tag(tags, mode + ':lanes', sign, directed)
        if not raw:
            continue
        fields = raw.split('|')
        if len(fields) != count:
            return None
        for i, value in enumerate(fields):
            if value.strip() and allowed[i] is None:
                allowed[i] = value.strip() not in DENIED
    return [i for i, ok in enumerate(allowed) if ok is not False]


def movement_lanes(edge, turn):
    """Return driver-relative lane IDs and whether OSM marked that movement."""
    allowed = edge['motorcar_lanes']
    turns = edge['lane_turns']
    if turns and len(turns) != edge['lanes']:
        return [], False
    marked = [i for i in allowed if turns and
              any(value in (turn, 'slight_' + turn, 'sharp_' + turn) for value in turns[i])]
    if marked:
        return marked, True
    # Right-hand traffic fallback applies only to unmarked lanes. Never
    # move a turn inwards past a lane explicitly reserved for another turn.
    candidates = allowed[:1] if turn == 'left' else allowed[-1:] if turn == 'right' else allowed
    return [i for i in candidates if not turns or not set(turns[i]) - {'', 'none'}], False


# Limit the geometry added to the scene, independently of how far the
# original way must be followed to verify an entry or exit.
MAX_EXTENSION_M = 150
MAX_EXTENSION_POINTS = 128


def extend_way(index, step, previous, refs, coords, nodes, references, bounds, project, lon_scale):
    """Trace from the exact frame crossing out to the first verified terminal."""
    added, distance = [], 0.
    first = index
    crossing = previous
    while 0 <= index < len(refs):
        ref, point = refs[index], coords[index]
        if type(ref) is not int or point is None:
            return None, '缺少框外 OSM 节点或坐标'
        tags = nodes.get(ref, {}).get('tags', {})
        if tags_forbidden(tags) or tags.get('barrier'):
            return None, '框外存在通行限制'
        # A verified excursion has two distinct frame crossings. Keep each
        # local, even when the way returns via the same exterior vertex.
        # A backtrack to the exact same gate is not an independent boundary.
        reentry = clip(previous, point, bounds) if index != first else None
        if reentry and project(reentry[0]) != project(crossing):
            return dict(points=None, node=refs[index-step], length_m=round(distance, 1),
                        reentry=True), None
        if inside(point, bounds) or reentry:
            return None, '原路在同一边界点折返，无法核实独立出入口'
        distance += math.hypot((point[0]-previous[0])*lon_scale, (point[1]-previous[1])*111195)
        if added is not None:
            if distance > MAX_EXTENSION_M or len(added) >= MAX_EXTENSION_POINTS:
                # Discard the entire tail. Vehicles cross at the crop, never
                # at an arbitrary intermediate bend on the way to the node.
                added = None
            else:
                added.append(project(point))
        if index in (0, len(refs)-1) or references[ref] > 1:
            return dict(points=added, node=ref, length_m=round(distance, 1)), None
        previous = point
        index += step
    return None, '未找到原始端点'


def marked_crossings(nodes, ways, bounds, lon_scale):
    """Index explicit road markings by the shared OSM node, not by proximity."""
    def unmarked(tags):
        return tags.get('crossing') in ('unmarked', 'no', 'informal') or tags.get('crossing:markings') == 'no'

    def marked(tags):
        if 'crossing:markings' in tags:
            return tags['crossing:markings'] in ('zebra', 'yes')
        return tags.get('crossing') in ('marked', 'zebra')

    def position(ref):
        point = coordinate(nodes.get(ref, {}))
        if point:
            return ((point[0] - bounds[0]) * lon_scale, (point[1] - bounds[1]) * 111195)

    # A crossing way can be split into two halves at the very same node.
    # Keep one source axis there, regardless of the order of the extract.
    paths = {}
    for way in sorted(ways, key=lambda obj: obj['id']):
        tags = way.get('tags', {})
        if tags.get('footway') != 'crossing' and tags.get('path') != 'crossing':
            continue
        refs = way.get('nodes', [])
        if not isinstance(refs, list) or not all(type(ref) is int for ref in refs):
            continue
        for i, ref in enumerate(refs):
            if ref in paths:
                previous = paths[ref][1]
                if unmarked(previous) or (not unmarked(tags) and (marked(previous) or not marked(tags))):
                    continue
            a, b = position(refs[max(i-1, 0)]), position(refs[min(i+1, len(refs)-1)])
            axis = (b[0]-a[0], b[1]-a[1]) if a and b and a != b else None
            paths[ref] = (way['id'], tags, axis)

    result = {}
    for ref, node in nodes.items():
        tags = node.get('tags', {})
        way, path, axis = paths.get(ref, (None, {}, None))
        if (way is None and tags.get('highway') != 'crossing'
                and 'crossing' not in tags and 'crossing:markings' not in tags):
            continue
        if unmarked(path) or unmarked(tags) or not marked({**path, **tags}):
            continue
        point = coordinate(node)
        if not point or not inside(point, bounds):
            continue
        layer = tags.get('layer', path.get('layer'))
        if layer is None and path.get('bridge') not in (None, 'no'):
            layer = '1'
        if layer is None and path.get('tunnel') not in (None, 'no'):
            layer = '-1'
        result[str(ref)] = dict(node=ref, point=position(ref), way=way, axis=axis, layer=layer)
    return result


def connected_ramps(roads, issues, ways, nodes, bounds, selected):
    """Flood from retained carriageways along real, in-frame shared nodes."""
    incident = defaultdict(list)
    keep = set()
    for i, road in enumerate(roads):
        if not road['edges']:
            continue
        if road['tags']['highway'] in MAIN_ROADS:
            keep.add(i)
        for endpoint in road['endpoints']:
            incident[endpoint].append(i)
    queue = deque(keep)
    while queue:
        for endpoint in roads[queue.popleft()]['endpoints']:
            for i in incident.pop(endpoint, ()):
                if i not in keep:
                    keep.add(i)
                    queue.append(i)
    # Classify excluded chains using the original node IDs. An external
    # attachment is useful for diagnosis, never a turn in the cropped graph.
    excluded = {r['way_id'] for i, r in enumerate(roads)
                if i not in keep and r['tags']['highway'].endswith('_link')}
    if not excluded:
        return roads
    ramps, external = {}, set()
    for way in ways:
        kind = way.get('tags', {}).get('highway')
        refs = way.get('nodes')
        if kind not in selected or not isinstance(refs, list):
            continue
        if kind in MAIN_ROADS:
            for ref in refs:
                point = coordinate(nodes.get(ref, {})) if type(ref) is int else None
                if point and not inside(point, bounds):
                    external.add(ref)
        elif way['id'] in excluded:
            ramps[way['id']] = [ref for ref in refs if type(ref) is int]
    by_node = defaultdict(list)
    for way, refs in ramps.items():
        for ref in refs:
            by_node[ref].append(way)
    queue = deque(external.intersection(by_node))
    outside = set()
    while queue:
        for way in by_node.pop(queue.popleft(), ()):
            if way not in outside:
                outside.add(way)
                queue.extend(ramps[way])
    result = []
    for i, road in enumerate(roads):
        if i in keep or not road['tags']['highway'].endswith('_link'):
            result.append(road)
        else:
            reason = ('匝道链仅在框外与所选道路共享节点，已排除。' if road['way_id'] in outside else
                      '匝道链在数据范围内未接入所选道路，已排除。')
            issues.append(dict(kind='ramp', id=str(road['way_id']), point=road['points'][0],
                               reason=reason))
    return result


def neighborhood(elements, bounds, *, allow_left=DEFAULT_ALLOW_UNMARKED_LEFT, source='OpenStreetMap',
                 center_only=False, complete_edges=False, road_types=None):
    selected = HIGHWAYS if road_types is None else set(road_types)
    if not selected or not selected <= HIGHWAYS:
        raise ValueError('请至少选择一种支持的道路等级。')
    type_counts = Counter()
    if len(elements) > MAX_ELEMENTS:
        raise ValueError('文件元素超过 30 万，请先裁剪到城区范围。')
    w, s, e, n = bounds
    lon_scale = 111195 * math.cos(math.radians((s+n)/2))
    nodes, ways, relations = {}, [], []
    for item in elements:
        if not isinstance(item, dict) or type(item.get('id')) is not int:
            raise ValueError('OSM 元素需要整数 id。')
        if not isinstance(item.get('tags', {}), dict) or any(not isinstance(value, str) for value in item.get('tags', {}).values()):
            raise ValueError('OSM 标签须为对象。')
        if item.get('type') == 'node':
            nodes[item['id']] = item
        elif item.get('type') == 'way':
            ways.append(item)
        elif item.get('type') == 'relation' and item.get('tags', {}).get('type', '').startswith('restriction'):
            members = item.get('members', [])
            if not isinstance(members, list) or any(not isinstance(member, dict) or type(member.get('ref')) is not int
                                                    for member in members):
                raise ValueError(f'转向关系 {item["id"]} 的成员无效。')
            relations.append(item)

    markings = marked_crossings(nodes, ways, bounds, lon_scale)
    issues, roads, junctions, pieces = [], [], [], []
    points = {}
    truncated = set()
    extensions, failures = {}, {}
    references = Counter()
    if complete_edges:
        for way in ways:
            refs = way.get('nodes', [])
            if isinstance(refs, list) and way.get('tags', {}).get('highway') in selected:
                references.update({ref for ref in refs if type(ref) is int})
    touches = Counter()
    seen_ways = set()
    way_ends = {}

    def note(kind, identifier, reason, point=None):
        issues.append(dict(kind=kind, id=str(identifier), reason=reason, point=point))

    def project(point):
        return round((point[0]-w)*lon_scale), round((point[1]-s)*111195)

    for way in sorted(ways, key=lambda item: item['id']):
        tags, way_id = way.get('tags', {}), way['id']
        if 'highway' not in tags or way_id in seen_ways:
            continue
        seen_ways.add(way_id)
        refs = way.get('nodes', [])
        if not isinstance(refs, list) or any(type(ref) is not int for ref in refs):
            raise ValueError(f'道路 {way_id} 的节点引用无效。')
        geometry = way.get('geometry', [])
        if not isinstance(geometry, list):
            raise ValueError(f'道路 {way_id} 的 geometry 无效。')
        coords = [coordinate(nodes.get(ref, {})) for ref in refs]
        if geometry and (not refs or len(geometry) == len(refs)):
            coords = [point or coordinate(raw) for point, raw in zip(coords or [None]*len(geometry), geometry)]
        if not refs:
            refs = [f'{way_id}:{i}' for i in range(len(coords))]
        pairs = [(i, clip(a, b, bounds)) for i, (a, b) in enumerate(zip(coords, coords[1:])) if a and b]
        pairs = [(i, pair) for i, pair in pairs if pair]
        if not pairs:
            if not coords or any(point is None for point in coords):
                note('road', way_id, '道路节点坐标不完整，无法判断是否在选区。')
            continue
        start_point = project(pairs[0][1][0])
        if tags['highway'] not in HIGHWAYS or tags.get('area') == 'yes' or access(tags) in DENIED:
            note('road', way_id, '道路类型或通行标签不允许纳入机动车试跑。', start_point)
            continue
        signs = direction(tags)
        if not signs or any(('oneway' in key or 'access' in key or 'motorcar' in key or 'vehicle' in key)
                            and key.endswith(':conditional') for key in tags):
            note('road', way_id, '可变或有条件通行方向需要人工确认。', start_point)
            continue
        # Count each eligible OSM way once, before splitting it into directed segments.
        # Excluded ways must not create junctions or affect the connected component.
        type_counts[tags['highway']] += 1
        if tags['highway'] not in selected:
            continue
        # A bridge or tunnel is often a separately named way. Only its real
        # endpoints can continue onto a surface way, never a crossing mid-span.
        for ref in (refs[0], refs[-1]):
            if type(ref) is int:
                way_ends[way_id, str(ref)] = tags
        if any(point is None for point in coords):
            note('road', way_id, '部分节点缺少坐标，缺口两侧保持断开。', start_point)
        if any(isinstance(ref, str) for ref in refs):
            note('road', way_id, '仅有线形，缺少共享节点 ID，无法确认与其他道路相连。', start_point)

        def endpoint(index, step, point, cut_key):
            ref = refs[index]
            if inside(coords[index], bounds):
                key = str(ref)
                adjacent = index + step
                has_next = 0 <= adjacent < len(coords)
                on_frame = not (w < coords[index][0] < e and s < coords[index][1] < n)
                if has_next and coords[adjacent] is None:
                    truncated.add((way_id, key))
                    return key
                if not on_frame:
                    return key
                # The clipper omits zero-length contacts. A real node exactly
                # on the frame can be a terminal or have a further outside leg.
                node_tags = nodes.get(ref, {}).get('tags', {})
                if not complete_edges or type(ref) is not int or tags_forbidden(node_tags) or node_tags.get('barrier'):
                    truncated.add((way_id, key))
                    return key
                if not has_next or references[ref] > 1 or inside(coords[adjacent], bounds):
                    return key
                index = adjacent
            truncated.add((way_id, cut_key))
            if complete_edges:
                extra, reason = extend_way(index, step, point, refs, coords, nodes, references, bounds, project, lon_scale)
                if extra:
                    extensions[cut_key] = extra
                else:
                    failures[cut_key] = reason
            return cut_key

        runs = []
        previous = -2
        for i, (a, b) in pairs:
            u = endpoint(i, -1, a, f'cut:{way_id}:{i}:a')
            v = endpoint(i+1, 1, b, f'cut:{way_id}:{i}:b')
            points[u], points[v] = project(a), project(b)
            if runs and previous + 1 == i and runs[-1][-1] == u:
                runs[-1].append(v)
            else:
                runs.append([u, v])
            previous = i
        for run in runs:
            touches.update(run)
            touches[run[0]] += 1
            touches[run[-1]] += 1
            pieces.append((way_id, tags, signs, run))

    via_nodes = {str(member.get('ref')) for relation in relations
                 for member in relation.get('members', [])
                 if member.get('role') == 'via' and member.get('type') == 'node'}

    def near_node(key):
        return nodes.get(int(key), {}).get('tags', {}) if key.lstrip('-').isdigit() else {}

    # Match by distance along the incoming way. A wide, divided junction
    # can have a tagged stop more than 25 m from its shared OSM node.
    # Keep separate mid-block signals at their own node; never move one to
    # the next intersection just because the intervening road is long.
    occurrences = Counter(key for _, _, _, run in pieces for key in run)
    midblock = {}

    def signal_splits(run, cuts, signs):
        split, approaches = set(), {}
        for first, last in zip(cuts, cuts[1:]):
            candidates = []
            length = 0
            for i in range(first + 1, last + 1):
                length += math.dist(points[run[i-1]], points[run[i]])
                tag = near_node(run[i])
                if (i == last or tag.get('highway') != 'traffic_signals' or 'crossing' in tag
                        or tag.get('traffic_signals') in ('crossing', 'pedestrian_crossing')):
                    continue
                direction = tag.get('traffic_signals:direction')
                allowed = [s for s in signs if not direction or direction == ('forward' if s == 1 else 'backward')]
                if allowed:
                    candidates.append((i, length, allowed))
            for index, (i, offset, allowed) in enumerate(candidates):
                for sign in allowed:
                    endpoint = last if sign == 1 else first
                    distance = length-offset if sign == 1 else offset
                    nearest = index == (len(candidates)-1 if sign == 1 else 0)
                    # Without direction on a two-way road only a short,
                    # unambiguous approach can be assigned to either end.
                    close = distance <= 60 if len(allowed) == 1 else distance <= 25 and distance < length/2
                    if nearest and close and occurrences[run[endpoint]] > 1:
                        approaches[endpoint, sign] = run[i]
                        break
                else:
                    split.add(i)
                    midblock[run[i]] = allowed
        return split, approaches

    for way_id, tags, signs, run in pieces:
        # A standalone ring (or a ring with only one access) would otherwise
        # become a self-link. Use existing OSM nodes to keep the loop routable.
        ring_splits = set()
        if run[0] == run[-1] and len(run) >= 4:
            ring_splits = {(len(run)-1)//3, 2*(len(run)-1)//3}
        cuts = [0, *(i for i in range(1, len(run)-1) if i in ring_splits or touches[run[i]] > 1
                      or run[i] in via_nodes or near_node(run[i]).get('barrier')), len(run)-1]
        extra_cuts, approaches = signal_splits(run, cuts, signs)
        cuts = sorted(set(cuts) | extra_cuts)
        for start, i in zip(cuts, cuts[1:]):
            ends = run[start], run[i]
            segment_nodes = run[start:i+1]
            shape = [points[key] for key in run[start:i+1]]
            shape = [point for j, point in enumerate(shape) if j == 0 or point != shape[j-1]]
            cut = any((way_id, node) in truncated for node in ends)
            if center_only and cut:
                note('road', way_id, '裁剪边界或数据缺口截断了路段，已丢弃。', shape[0])
                continue
            completed = []
            cut_reason = '裁剪边界或数据缺口截断了路段' if cut else ''
            if complete_edges and cut:
                if all(node.startswith('cut:') for node in ends):
                    note('road', way_id, '两端均在框外且框内没有连接，已排除孤立穿越段。', shape[0])
                    continue
                failed = [node for node in ends if (way_id, node) in truncated and node not in extensions]
                if failed:
                    cut_reason = failures.get(failed[0], '节点在边线上或原始坐标缺失')
                    note('road', way_id, cut_reason + '，保留截断路段，禁止发车。', points[failed[0]])
                else:
                    # Boundary keys stay local to each way. Sharing an external
                    # node does not imply permission to turn outside the crop.
                    for side, node in enumerate(ends):
                        if node not in extensions:
                            continue
                        extra = extensions[node]
                        added = extra['points']
                        if added is not None:
                            shape = shape + added if side else added[::-1] + shape
                        completed.append(dict(node=extra['node'], length_m=extra['length_m'],
                                              side=side, at_crop=added is None))
                        if extra.get('reentry'):
                            completed[-1]['reentry'] = True
                    shape = [pt for j, pt in enumerate(shape) if not j or pt != shape[j-1]]
                    ends = tuple(f"outer:{extensions[node]['node']}:{node[4:]}" if node in extensions else node
                                 for node in ends)
                    points[ends[0]], points[ends[1]] = shape[0], shape[-1]
                    cut = False
            label = tags.get('name') or tags['highway']
            if ends[0] == ends[1] or len(shape) < 2:
                note('road', way_id, '路段闭合或投影后长度为零，无法布置引擎单元。', shape[0])
                continue
            lanes = []
            for sign in signs:
                suffix = ':forward' if sign == 1 else ':backward'
                if access(tags, suffix) in DENIED:
                    note('road', way_id, f'{suffix[1:]} 有机动车通行限制。', shape[0])
                    continue
                count, provenance, turns = lane_info(tags, sign, len(signs) == 1)
                if not 1 <= count <= 99:
                    note('lane', way_id, f'{suffix[1:]} 车道数超出可用范围。', shape[0])
                    continue
                if not turns:
                    whole = direction_tag(tags, 'turn', sign, len(signs) == 1)
                    if whole:
                        turns = [[part.strip() for part in whole.split(';')] for _ in range(count)]
                usable = motorcar_lanes(tags, sign, len(signs) == 1, count)
                if not usable:
                    note('lane', way_id, '逐车道通行标注不匹配或无可通行机动车道。', shape[0])
                    continue
                if turns and len(turns) != count:
                    note('lane', way_id, '转向标注与车道数不匹配，暂停该方向的路口通行。', shape[0])
                speed_tag = tags.get('maxspeed' + suffix, tags.get('maxspeed', ''))
                speed_match = re.fullmatch(r'(\d{1,3})(?:\s*(mph|km/h))?', speed_tag)
                speed = round(int(speed_match[1]) * (.44704 if speed_match[2] == 'mph' else 1/3.6)) if speed_match else 14
                u, v = ends if sign == 1 else ends[::-1]
                edge_id = f'osm-{way_id}-{len(roads)}-{"f" if sign == 1 else "b"}'
                approach_signal = approaches.get((i if sign == 1 else start, sign))
                if v in midblock:
                    # Turn markings refer to the actual junction downstream.
                    turns = []
                lanes.append(dict(id=edge_id, source=u, target=v, sign=sign, lanes=count, lane_source=provenance,
                                  lane_turns=turns, motorcar_lanes=usable, speed_mps=max(1, min(40, speed)),
                                  speed_source='原始数据' if speed_match and 1 <= speed <= 40 else '试跑默认值'))
                if approach_signal:
                    lanes[-1]['signal_node'] = approach_signal
            roads.append(dict(way_id=way_id, name=label, points=shape, endpoints=ends, truncated=cut,
                              completed=completed, cut_reason=cut_reason if cut else None,
                              layer=tags.get('layer', '1' if tags.get('bridge') not in {None, 'no'} else
                                             '-1' if tags.get('tunnel') not in {None, 'no'} else '0'),
                              layer_source='原始数据' if {'layer', 'bridge', 'tunnel'} & tags.keys() else '推断',
                              direction_source='原始数据' if any(k.startswith('oneway') for k in tags) else '推断',
                              edges=lanes, tags=tags))
            # A ground crossing at a common approach node must not be
            # duplicated on a flyover or in the tunnel beneath it.
            level = roads[-1]['layer']
            is_structure = any(tags.get(key) not in (None, 'no') for key in ('bridge', 'tunnel'))
            crossings = {}
            for index, key in enumerate(segment_nodes):
                mark = markings.get(key)
                if not mark or mark['layer'] not in (None, level):
                    continue
                if level != '0' or is_structure:
                    if mark['layer'] is None or tags.get('foot') in DENIED:
                        continue
                # Access along a carriageway and the separately mapped
                # footway crossing it are two different OSM features.
                elif tags.get('foot') in DENIED and not mark['axis']:
                    continue
                if tags.get('motorroad') == 'yes' or tags['highway'] in ('motorway', 'motorway_link'):
                    continue
                if mark['axis']:
                    # At a shared node the footway can run parallel to one
                    # arm. Only the transverse carriageway gets the stripes.
                    a = points[segment_nodes[max(0, index-1)]]
                    b = points[segment_nodes[min(index+1, len(segment_nodes)-1)]]
                    dx, dy = mark['axis']
                    if abs(dx*(b[1]-a[1]) - dy*(b[0]-a[0])) <= .45*math.hypot(dx, dy)*math.dist(a, b):
                        continue
                crossings[key] = mark
            if crossings:
                roads[-1]['crossings'] = list(crossings.values())

    related = bool(selected & MAIN_ROADS) and all(
        kind in MAIN_ROADS or kind.endswith('_link') for kind in selected)
    if related:
        roads = connected_ramps(roads, issues, ways, nodes, bounds, selected)
    if center_only and truncated:
        roads = connected_center(roads, project(((w+e)/2, (s+n)/2)), issues)
    incoming, outgoing, neighbors = defaultdict(list), defaultdict(list), defaultdict(set)
    for road in roads:
        a, b = road['endpoints']
        if road['edges']:
            neighbors[a].add(b)
            neighbors[b].add(a)
        for edge in road['edges']:
            edge['way_id'] = road['way_id']
            edge['layer'] = road['layer']
            edge['ramp'] = road['tags']['highway'].endswith('_link')
            edge['roundabout'] = road['tags'].get('junction') in {'roundabout', 'circular'}
            edge['road_name'] = road['tags'].get('name')
            edge['points'] = road['points'] if edge['sign'] == 1 else road['points'][::-1]
            incoming[edge['target']].append(edge)
            outgoing[edge['source']].append(edge)

    rules, blocked = defaultdict(list), set()
    active_ways = {road['way_id'] for road in roads}
    for relation in sorted(relations, key=lambda item: item['id']):
        rid, tags = relation['id'], relation.get('tags', {})
        members = relation.get('members', [])
        if not any(m.get('type') == 'way' and m.get('ref') in active_ways for m in members):
            continue
        modes = set(re.split(r'[;,\s]+', tags.get('except', '')))
        if modes & {'motorcar', 'motor_vehicle', 'vehicle'}:
            continue
        rule = next((tags[key] for key in ('restriction:motorcar', 'restriction:motor_vehicle',
                                          'restriction:vehicle', 'restriction') if key in tags), '')
        approaches = [m.get('ref') for m in members if m.get('role') == 'from' and m.get('type') == 'way']
        exits = [m.get('ref') for m in members if m.get('role') == 'to' and m.get('type') == 'way']
        vias = [str(m.get('ref')) for m in members if m.get('role') == 'via' and m.get('type') == 'node']
        conditional = any(key.endswith(':conditional') for key in tags if key.startswith('restriction'))
        if len(vias) == 1 and approaches and exits and rule.startswith(('no_', 'only_')) and not conditional:
            for approach in approaches:
                rules[vias[0], approach].append((rid, rule, exits))
        elif approaches:
            via_ways = {m.get('ref') for m in members if m.get('role') == 'via' and m.get('type') == 'way'}
            for key, edges in incoming.items():
                if vias and key not in vias:
                    continue
                if via_ways and not any(edge['way_id'] in via_ways for edge in outgoing[key]):
                    continue
                for edge in edges:
                    if edge['way_id'] in approaches:
                        blocked.add(edge['id'])
            note('turn', rid, '条件或多段转向限制需要人工确认，受影响入口暂不放行。')
        else:
            note('turn', rid, '转向关系缺少来源道路，无法确认适用入口。')

    for key in sorted(neighbors):
        tags = near_node(key)
        if len(neighbors[key]) < 2:
            continue
        direct = tags.get('highway') == 'traffic_signals'
        nearby = sorted({edge['signal_node'] for edge in incoming[key] if 'signal_node' in edge})
        signals = direct or bool(nearby)
        junctions.append(dict(id=key, point=points[key], arms=len(neighbors[key]),
                              named_crossing=len({road['tags']['name'] for road in roads
                                                  if key in road['endpoints'] and 'name' in road['tags']}) > 1,
                              signal=dict(source='原始数据' if signals else '试跑默认值',
                                          tagged_nodes=([key] if direct else []) + nearby,
                                          tagged=signals, policy='入口轮换' if signals else '按等待顺序避让冲突',
                                          reason='现场配时未知，使用试跑配时。' if signals else None), stop=tags.get('highway') == 'stop'))

        if key in midblock:
            junctions[-1]['signal']['approaches'] = [
                edge['id'] for edge in incoming[key] if edge['sign'] in midblock[key]]

    def structure(tags):
        return any(tags.get(tag) not in {None, 'no'} for tag in ('bridge', 'tunnel'))

    def layer_continuation(junction, start, end, angle):
        if abs(angle) > 35:
            return False
        key = junction['id']
        a, b = way_ends.get((start['way_id'], key)), way_ends.get((end['way_id'], key))
        if not a or not b:
            return False
        if a.get('name') and a['name'] == b.get('name'):
            return True
        if junction['arms'] != 2 or a['highway'] != b['highway']:
            return False
        return ((structure(a) and end['layer'] == '0' and not structure(b)) or
                (structure(b) and start['layer'] == '0' and not structure(a)))

    movements = []
    for junction in junctions:
        key = junction['id']
        for start in incoming[key]:
            a, b = start['points'][-2:]
            for end in outgoing[key]:
                if end['target'] == start['source']:
                    continue
                c, d = end['points'][:2]
                x, y, u, v = b[0]-a[0], b[1]-a[1], d[0]-c[0], d[1]-c[1]
                angle = math.degrees(math.atan2(x*v-y*u, x*u+y*v))
                continuation = start['way_id'] == end['way_id'] and (abs(angle) <= 70 or start['roundabout'])
                turn = 'through' if abs(angle) <= 35 or continuation else (
                    'left' if angle > 0 else 'right')
                from_rules = rules[key, start['way_id']]
                prohibited = [rid for rid, rule, exits in from_rules if
                              (rule.startswith('no_') and end['way_id'] in exits and
                               (end['way_id'] != start['way_id'] or rule != 'no_u_turn')) or
                              (rule.startswith('only_') and end['way_id'] not in exits)]
                required = {REQUIRED_TURNS[rule] for _, rule, exits in from_rules
                            if rule in REQUIRED_TURNS and end['way_id'] in exits}
                if len(required) == 1:
                    turn = next(iter(required))
                eligible, marked = movement_lanes(start, turn)
                explicit = marked or bool(required)
                reason = None
                if prohibited:
                    reason = 'OSM 转向限制：' + ', '.join(map(str, prohibited))
                elif start['id'] in blocked or tags_forbidden(near_node(key)):
                    reason = '入口限制需要人工确认。'
                elif (start['layer'] != end['layer'] and not (start['ramp'] or end['ramp'])
                      and not layer_continuation(junction, start, end, angle)):
                    reason = '道路层级不同，缺少可确认的匝道或道路延续，保持断开。'
                elif len(required) > 1:
                    reason = 'OSM 唯一转向限制相互冲突。'
                elif not eligible:
                    reason = '原始车道转向标签未开放此转向。'
                elif turn == 'left' and not explicit and not allow_left:
                    reason = '本次选区已关闭缺标左转。'
                movement = dict(node=key, source=start['id'], target=end['id'], turn=turn, lanes=eligible,
                                lane_rule='osm' if marked else 'keep_right' if eligible else None,
                                provenance='原始数据' if prohibited or explicit else
                                '试跑默认值' if turn == 'left' else '推断',
                                enabled=reason is None, reason=reason)
                movements.append(movement)

    return dict(source=source, bounds=bounds, roads=roads, junctions=junctions, movements=movements,
                excluded_ramps=sorted({i['id'] for i in issues if i['kind'] == 'ramp'}),
                road_types=sorted(selected), road_type_counts=dict(type_counts),
                reference_size=project((e, n)),
                reference_paths=([r['points'] for r in roads] if related else
                                 [[points[node] for node in run] for _, _, _, run in pieces]),
                issues=issues, attribution='© OpenStreetMap contributors', center_only=center_only,
                complete_edges=complete_edges)


def tags_forbidden(tags):
    return access(tags) in DENIED or tags.get('barrier') in {'bollard', 'block', 'gate', 'lift_gate'}
