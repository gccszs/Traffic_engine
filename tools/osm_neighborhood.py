"""Normalize OSM extracts and derive a directed, auditable sandbox road network."""

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from osm_roadnet import DRIVABLE, clip
from neighborhood_compile import connected_center

MAX_UPLOAD_BYTES = 32 * 1024 * 1024
MAX_ELEMENTS = 300_000
HIGHWAYS = set(DRIVABLE.split('|')) | {'service', 'road'}
DENIED = {'no', 'private'}
DIRECTION = {
    'yes': (1,), 'true': (1,), '1': (1,), '-1': (-1,),
    'no': (1, -1), 'false': (1, -1), '0': (1, -1),
}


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


def lane_info(tags, sign, directed):
    suffix = 'forward' if sign == 1 else 'backward'
    value = tags.get(f'lanes:{suffix}')
    if value is None and directed:
        value = tags.get('lanes')
    raw_turns = tags.get(f'turn:lanes:{suffix}', tags.get('turn:lanes') if directed else None)
    turns = [item.split(';') for item in raw_turns.split('|')] if raw_turns else []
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


# Only the part of an existing OSM way between the crop and the next
# known terminal may be added. Do not create intersections outside the box.
MAX_EXTENSION_M = 150
MAX_SIGNAL_DISTANCE_M = 40
SIGNAL_AMBIGUITY_M = 5


def signal_faces(tags, edge):
    direction = tags.get('traffic_signals:direction', tags.get('direction', 'both'))
    return direction in ('both', 'forward' if edge['sign'] == 1 else 'backward')


def match_approach_signals(roads, junctions, movements, near_node, points, note):
    """Follow a stop-line node along drivable geometry to its first intersection."""
    crosses = {j['id']: j for j in junctions}
    edges = {edge['id']: edge for road in roads for edge in road['edges']}
    enabled = defaultdict(list)
    sources = defaultdict(set)
    for move in movements:
        if move['enabled']:
            enabled[move['source']].append(move)
            sources[move['node']].add(move['source'])

    def destination(edge, distance):
        # OSM ways may end at a lane-count or speed change before the junction.
        # Only cross such seams along a unique legal, same-level continuation.
        while distance <= MAX_SIGNAL_DISTANCE_M:
            junction = crosses.get(edge['target'])
            moves = enabled[edge['id']]
            if not junction or not moves:
                break
            if junction['arms'] >= 3:
                return distance, edge['target'], edge['id']
            if (near_node(edge['target']).get('highway') == 'traffic_signals'
                    or junction['stop'] or len(moves) != 1
                    or moves[0]['turn'] != 'through'):
                break
            following = edges[moves[0]['target']]
            if following['layer'] != edge['layer']:
                break
            edge = following
            distance += sum(math.dist(a, b) for a, b in zip(edge['points'], edge['points'][1:]))

    matches = defaultdict(list)
    for road in roads:
        refs = road.pop('_signal_path', None)
        if not refs or not road['edges']:
            continue
        offsets = [0.]
        for a, b in zip(refs, refs[1:]):
            offsets.append(offsets[-1] + math.dist(points[a], points[b]))
        for key, offset in zip(refs[1:-1], offsets[1:-1]):
            tags = near_node(key)
            if tags.get('highway') != 'traffic_signals':
                continue
            candidates = []
            for edge in road['edges']:
                if not signal_faces(tags, edge):
                    continue
                candidate = destination(edge, offsets[-1] - offset if edge['sign'] == 1 else offset)
                if candidate:
                    candidates.append(candidate)
            candidates.sort()
            if not candidates:
                note('signal', key, f'信号灯未接入：沿可通行方向 {MAX_SIGNAL_DISTANCE_M} 米内无明确对应路口。', points[key])
                continue
            if len(candidates) > 1 and candidates[1][0] - candidates[0][0] <= SIGNAL_AMBIGUITY_M:
                note('signal', key, '信号灯未接入：两侧路口距离接近，无法确定控制方向。', points[key])
                continue
            distance, target, source = candidates[0]
            matches[target].append(dict(node=key, source=source, distance_m=round(distance, 1)))

    for key, junction in crosses.items():
        tags = near_node(key)
        direct = tags.get('highway') == 'traffic_signals'
        related = matches[key]
        # A center tag controls all usable approaches. Stop-line tags only control their own.
        approaches = sources[key] if direct else {m['source'] for m in related}
        if direct and junction['arms'] == 2:
            # A stop line at a way split is already an engine node. Do not add a second lamp.
            approaches = {src for src in approaches if signal_faces(tags, edges[src])}
        junction['signal'] = dict(
            tagged=direct or bool(related), approaches=sorted(approaches), matches=related,
            source='原始数据' if direct else '进口道信号关联' if related else '试跑默认值',
            policy='入口轮换（绿 8 秒、黄 2 秒、全红 2 秒）' if approaches else '单车依次通过',
            reason='现场配时未知，使用试跑配时。' if approaches else None)
        if direct and not approaches:
            note('signal', key, '信号灯未接入：此节点没有允许通行的进口道。', points[key])


def extend_way(cut, refs, coords, nodes, references, bounds, project, lon_scale):
    _, _, offset, side = cut.split(':')
    step = -1 if side == 'a' else 1
    index = int(offset) + int(step == 1)
    # Measure from the actual frame crossing, not the last interior sample.
    segment = clip(coords[int(offset)], coords[int(offset)+1], bounds)
    previous = segment[0 if side == 'a' else 1]
    added, distance = [], 0.
    while 0 <= index < len(refs):
        ref, point = refs[index], coords[index]
        if type(ref) is not int or point is None:
            return None, '缺少框外 OSM 节点或坐标'
        if inside(point, bounds) or (added and clip(previous, point, bounds)):
            return None, '道路重新进入选框，无法确定独立端点'
        tags = nodes.get(ref, {}).get('tags', {})
        if tags_forbidden(tags) or tags.get('barrier'):
            return None, '框外存在通行限制'
        distance += math.hypot((point[0]-previous[0])*lon_scale, (point[1]-previous[1])*111195)
        if distance > MAX_EXTENSION_M or len(added) >= 128:
            return None, f'原始端点超过 {MAX_EXTENSION_M} m 或折点过多'
        added.append(project(point))
        if index in (0, len(refs)-1) or references[ref] > 1:
            return dict(points=added, node=ref, length_m=round(distance, 1)), None
        previous = point
        index += step
    return None, '未找到原始端点'


def neighborhood(elements, bounds, *, allow_left=False, source='OpenStreetMap',
                 center_only=False, complete_edges=False):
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

    issues, roads, junctions, pieces = [], [], [], []
    points = {}
    truncated = set()
    extensions, failures = {}, {}
    references = Counter()
    if complete_edges:
        for way in ways:
            refs = way.get('nodes', [])
            if isinstance(refs, list) and way.get('tags', {}).get('highway') in HIGHWAYS:
                references.update({ref for ref in refs if type(ref) is int})
    touches = Counter()
    seen_ways = set()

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
        if any(point is None for point in coords):
            note('road', way_id, '部分节点缺少坐标，缺口两侧保持断开。', start_point)
        if any(isinstance(ref, str) for ref in refs):
            note('road', way_id, '仅有线形，缺少共享节点 ID，无法确认与其他道路相连。', start_point)
        runs = []
        previous = -2
        for i, (a, b) in pairs:
            u = str(refs[i]) if inside(coords[i], bounds) else f'cut:{way_id}:{i}:a'
            v = str(refs[i+1]) if inside(coords[i+1], bounds) else f'cut:{way_id}:{i}:b'
            points[u], points[v] = project(a), project(b)
            for node, point, index in ((u, a, i-1), (v, b, i+2)):
                if (not (w < point[0] < e and s < point[1] < n)
                        or node.startswith('cut:') or (0 <= index < len(coords) and coords[index] is None)):
                    truncated.add((way_id, node))
            if runs and previous + 1 == i and runs[-1][-1] == u:
                runs[-1].append(v)
            else:
                runs.append([u, v])
            previous = i
        for run in runs:
            if complete_edges:
                for node in (run[0], run[-1]):
                    if node.startswith('cut:'):
                        extra, reason = extend_way(node, refs, coords, nodes, references, bounds, project, lon_scale)
                        if extra:
                            extensions[node] = extra
                        else:
                            failures[node] = reason
            touches.update(run)
            touches[run[0]] += 1
            touches[run[-1]] += 1
            pieces.append((way_id, tags, signs, run))

    via_nodes = {str(member.get('ref')) for relation in relations
                 for member in relation.get('members', [])
                 if member.get('role') == 'via' and member.get('type') == 'node'}

    def near_node(key):
        return nodes.get(int(key), {}).get('tags', {}) if key.lstrip('-').isdigit() else {}

    for way_id, tags, signs, run in pieces:
        # A standalone ring (or a ring with only one access) would otherwise
        # become a self-link. Use existing OSM nodes to keep the loop routable.
        ring_splits = set()
        if run[0] == run[-1] and len(run) >= 4:
            ring_splits = {(len(run)-1)//3, 2*(len(run)-1)//3}
        start = 0
        for i in range(1, len(run)):
            if (i < len(run)-1 and i not in ring_splits and touches[run[i]] == 1
                    and run[i] not in via_nodes and not near_node(run[i]).get('barrier')):
                continue
            ends = run[start], run[i]
            path = run[start:i+1]
            shape = [points[key] for key in path]
            shape = [point for j, point in enumerate(shape) if j == 0 or point != shape[j-1]]
            start = i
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
                        shape = shape + added if side else added[::-1] + shape
                        completed.append({'node':extra['node'], 'length_m':extra['length_m'], 'side':side})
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
                if not 1 <= count <= 5:
                    note('lane', way_id, f'{suffix[1:]} 有 {count} 条车道，超出试跑上限 5。', shape[0])
                    continue
                speed_tag = tags.get('maxspeed' + suffix, tags.get('maxspeed', ''))
                speed_match = re.fullmatch(r'(\d{1,3})(?:\s*(mph|km/h))?', speed_tag)
                speed = round(int(speed_match[1]) * (.44704 if speed_match[2] == 'mph' else 1/3.6)) if speed_match else 14
                u, v = ends if sign == 1 else ends[::-1]
                edge_id = f'osm-{way_id}-{len(roads)}-{"f" if sign == 1 else "b"}'
                lanes.append(dict(id=edge_id, source=u, target=v, sign=sign, lanes=count, lane_source=provenance,
                                  lane_turns=turns, speed_mps=max(1, min(40, speed)),
                                  speed_source='原始数据' if speed_match and 1 <= speed <= 40 else '试跑默认值'))
            roads.append(dict(way_id=way_id, name=label, points=shape, endpoints=ends, truncated=cut,
                              completed=completed, cut_reason=cut_reason if cut else None,
                              layer=tags.get('layer', '1' if tags.get('bridge') not in {None, 'no'} else
                                             '-1' if tags.get('tunnel') not in {None, 'no'} else '0'),
                              layer_source='原始数据' if {'layer', 'bridge', 'tunnel'} & tags.keys() else '推断',
                              direction_source='原始数据' if any(k.startswith('oneway') for k in tags) else '推断',
                              edges=lanes, tags=tags))
            if any(near_node(key).get('highway') == 'traffic_signals' for key in path[1:-1]):
                roads[-1]['_signal_path'] = path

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
        junctions.append(dict(id=key, point=points[key], arms=len(neighbors[key]),
                              named_crossing=len({road['tags']['name'] for road in roads
                                                  if key in road['endpoints'] and 'name' in road['tags']}) > 1,
                              stop=tags.get('highway') == 'stop'))

    movements = []
    for junction in junctions:
        key = junction['id']
        for start in incoming[key]:
            a, b = start['points'][-2:]
            options = defaultdict(list)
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
                marked = [i for i, lane in enumerate(start['lane_turns'][:start['lanes']])
                          if turn in lane or 'slight_' + turn in lane or 'sharp_' + turn in lane]
                explicit = bool(marked) or any(rule == 'only_' + ('straight_on' if turn == 'through' else turn + '_turn')
                                              and end['way_id'] in exits for _, rule, exits in from_rules)
                eligible = marked or [i for i in range(start['lanes']) if i >= len(start['lane_turns'])
                                      or not set(start['lane_turns'][i]) - {'', 'none'}]
                reason = None
                if prohibited:
                    reason = 'OSM 转向限制：' + ', '.join(map(str, prohibited))
                elif start['id'] in blocked or tags_forbidden(near_node(key)):
                    reason = '入口限制需要人工确认。'
                elif (start['layer'] != end['layer'] and not (start['ramp'] or end['ramp'])
                      and not (start['road_name'] and start['road_name'] == end['road_name'])):
                    reason = '道路层级不同，缺少可确认的匝道或道路延续，保持断开。'
                elif not eligible:
                    reason = '原始车道转向标签未开放此转向。'
                elif turn == 'left' and not explicit and not allow_left:
                    reason = '未标左转，试跑默认禁用。'
                movement = dict(node=key, source=start['id'], target=end['id'], turn=turn, lanes=eligible,
                                provenance='原始数据' if prohibited or explicit else
                                '试跑默认值' if turn == 'left' else '推断',
                                enabled=reason is None, reason=reason)
                movements.append(movement)
                if not reason:
                    options[turn].append((abs(angle), movement))
            for turn, candidates in options.items():
                # The native route representation has one target per turn class.
                candidates.sort(key=lambda item: (abs(item[0] - (0 if turn == 'through' else 90)), item[1]['target']))
                for _, movement in candidates[1:]:
                    movement.update(enabled=False, reason='同一入口有多个同类方向，试跑只能接入其中一个。')

    match_approach_signals(roads, junctions, movements, near_node, points, note)
    return dict(source=source, bounds=bounds, roads=roads, junctions=junctions, movements=movements,
                reference_size=project((e, n)),
                reference_paths=[[points[node] for node in run] for _, _, _, run in pieces],
                issues=issues, attribution='© OpenStreetMap contributors', center_only=center_only,
                complete_edges=complete_edges)


def tags_forbidden(tags):
    return access(tags) in DENIED or tags.get('barrier') in {'bollard', 'block', 'gate', 'lift_gate'}
