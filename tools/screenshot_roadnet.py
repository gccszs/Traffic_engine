"""Rendered map import with automatic centerline tracing and manual edge review."""

from collections import defaultdict
from copy import deepcopy
from io import BytesIO
from itertools import combinations
import math

from neighborhood_compile import connected_center

MAX_SCREENSHOT_BYTES = 12 * 1024 * 1024


def extract_lines(image, *, include_border=False):
    from PIL import ImageFilter

    gray = image.convert('L').filter(ImageFilter.GaussianBlur(1.4 if include_border else .8))
    pixels = gray.load()
    w, h = gray.size
    bins = defaultdict(list)
    # Diagonal raster edges have staircase steps, so the local normal can drift
    # even when the overall road is straight. Let nearby angles vote in crops.
    vectors = [(math.cos(math.radians(a)), math.sin(math.radians(a))) for a in range(180)]
    offsets = range(-16, 17) if include_border else (-2, 0, 2)
    for y in range(2, h-2, 2):
        for x in range(2, w-2, 2):
            dx = pixels[x+2, y] - pixels[x-2, y]
            dy = pixels[x, y+2] - pixels[x, y-2]
            if dx*dx + dy*dy < (14 if include_border else 28)**2:
                continue
            angle = round(math.degrees(math.atan2(dy, dx))) % 180
            for offset in offsets:
                key = (angle + offset) % 180
                nx, ny = vectors[key]
                bins[key, round((x*nx + y*ny)/3)].append(-x*ny + y*nx)

    edges = []
    for (angle, rho), stations in sorted(bins.items(), key=lambda entry: -len(entry[1]))[:600]:
        if len(stations) < 12:
            break
        stations.sort()
        runs = [[stations[0]]]
        for at in stations[1:]:
            if at - runs[-1][-1] > (32 if include_border else 24):
                runs.append([at])
            else:
                runs[-1].append(at)
        for run in runs:
            if len(run) >= 12 and run[-1] - run[0] >= 35:
                edges.append((angle, rho*3, run[0], run[-1]))
        if len(edges) >= 140:
            break

    candidates = []
    for (angle, rho, start, end), (other_angle, other_rho, other_start, other_end) in combinations(edges, 2):
        if angle != other_angle or not 5 <= abs(rho - other_rho) <= 30:
            continue
        low, high = max(start, other_start), min(end, other_end)
        if high-low < 35:
            continue
        offset = (rho + other_rho) / 2
        nx, ny = vectors[angle]
        points = [(round(offset*nx - at*ny), h-1-round(offset*ny + at*nx)) for at in (low, high)]
        if include_border or all(2 <= x < w-2 and 2 <= y < h-2 for x, y in points):
            candidates.append((high-low, angle, offset, low, high, points))
    picked = []
    for candidate in sorted(candidates, key=lambda entry: -entry[0]):
        length, angle, offset, low, high, _ = candidate
        a, b = candidate[-1]
        def duplicate(kept):
            c, d = kept[-1]
            u, v = d[0] - c[0], d[1] - c[1]
            norm = math.hypot(u, v)
            if not norm:
                return False
            project = lambda p: ((p[0]-c[0])*u + (p[1]-c[1])*v) / norm
            offset_at = lambda p: abs((p[0]-c[0])*v - (p[1]-c[1])*u) / norm
            low, high = sorted((project(a), project(b)))
            return max(offset_at(a), offset_at(b)) <= 12 and min(high, norm) - max(low, 0) > length / 2
        if any(duplicate(kept) for kept in picked):
            continue
        picked.append(candidate)
        if len(picked) >= 20:
            break
    return [item[-1] for item in picked]


def crossing(first, second):
    a, b = first
    c, d = second
    x, y = b[0]-a[0], b[1]-a[1]
    u, v = d[0]-c[0], d[1]-c[1]
    determinant = x*v-y*u
    if determinant == 0:
        return None
    px, py = c[0]-a[0], c[1]-a[1]
    t, k = (px*v-py*u)/determinant, (px*y-py*x)/determinant
    if -.05 <= t <= 1.05 and -.05 <= k <= 1.05:
        return round(a[0]+t*x), round(a[1]+t*y)
    return None


def planar_network(paths, width, height, issues, center_only):
    """Build directed edges only at shared endpoints of traced polylines."""
    intersections, roads = {}, []
    for index, (points, cut) in enumerate(paths, 1):
        source, target = [intersections.setdefault(p, f'img-node-{len(intersections)}')
                          for p in (points[0], points[-1])]
        edges = [dict(id=f'img-{index}-{suffix}', source=u, target=v, sign=sign, lanes=1, points=line,
                      lane_source='试跑默认值', speed_mps=10, speed_source='试跑默认值')
                 for suffix, u, v, sign, line in (('f', source, target, 1, points),
                                                   ('b', target, source, -1, points[::-1]))]
        roads.append(dict(way_id=index, name=f'截图路段 {index}', points=points, endpoints=[source, target], truncated=cut,
                          layer='0', layer_source='平面截图假设', direction_source='试跑默认双向',
                          road_source='图像推断', edges=edges))

    if center_only:
        roads = connected_center(roads, (width/2, height/2), issues)
    at_nodes = defaultdict(list)
    for road in roads:
        for edge in road['edges']:
            at_nodes[edge['source']].append(edge)
    junctions, movements = [], []
    for point, node in intersections.items():
        outgoing = at_nodes[node]
        if len(outgoing) < 2:
            continue
        junctions.append(dict(id=node, point=point, arms=len(outgoing),
                              signal=dict(tagged=False, source='试跑默认值', policy='按等待顺序避让冲突')))
        for reverse in outgoing:
            x, y = (point[0]-reverse['points'][1][0], point[1]-reverse['points'][1][1])
            options = {}
            for edge in outgoing:
                if reverse is edge:
                    continue
                u, v = edge['points'][1][0]-point[0], edge['points'][1][1]-point[1]
                angle = math.degrees(math.atan2(x*v-y*u, x*u+y*v))
                if abs(angle) > 150:
                    continue
                turn = 'through' if abs(angle) <= 35 else 'left' if angle > 0 else 'right'
                error = abs(abs(angle) - (0 if turn == 'through' else 90))
                if turn not in options or error < options[turn][0]:
                    options[turn] = error, edge['id']
            road_id, sign = reverse['id'].rsplit('-', 1)
            source = road_id + ('-f' if sign == 'b' else '-b')
            for turn, (_, target) in options.items():
                movements.append(dict(node=node, source=source, target=target, turn=turn, lanes=[0],
                                      provenance='平面截图试跑假设', enabled=True, reason=None))
    return roads, junctions, movements, issues


def review_screenshot(base, reviews, connections):
    if not isinstance(reviews, list) or not isinstance(connections, list) or len(reviews) > 20 or len(connections) > 30:
        raise ValueError('截图审核数据无效。')
    preview = deepcopy(base)
    roads = {road['way_id']: road for road in preview['roads']}
    edges = {road_id: road['edges'][0] for road_id, road in roads.items()}
    levels = {'ground': '0', 'elevated': '1', 'ramp': '匝道', 'unknown': '未知'}
    seen = set()
    for item in reviews:
        if (not isinstance(item, dict) or set(item) != {'id', 'level', 'reverse'} or type(item['id']) is not int
                or item['id'] not in roads or item['id'] in seen or type(item['reverse']) is not bool
                or not isinstance(item['level'], str) or item['level'] not in levels):
            raise ValueError('截图道路的审核项无效。')
        road_id = item['id']
        seen.add(road_id)
        road, edge = roads[road_id], edges[road_id]
        road['layer'] = levels[item['level']]
        if item['level'] != 'unknown':
            road['layer_source'] = '人工确认'
        if item['reverse']:
            edge['source'], edge['target'] = edge['target'], edge['source']
            edge['points'] = edge['points'][::-1]
            edge['sign'] = -1

    groups = {}
    confirmed = set()
    movements = []
    for item in connections:
        if (not isinstance(item, dict) or set(item) != {'from', 'to'} or
                any(type(item[key]) is not int or item[key] not in roads for key in ('from', 'to'))):
            raise ValueError('截图连接的审核项无效。')
        a, b = item['from'], item['to']
        if a == b or (a, b) in confirmed:
            raise ValueError('截图连接不能重复或接回自身。')
        first, second = edges[a], edges[b]
        last, start = first['points'][-1], second['points'][0]
        outgoing, incoming = ('end', a), ('start', b)
        if math.dist(last, start) > 36:
            raise ValueError(f'路段 {a} 的出口与路段 {b} 的入口距离过大。')
        layers = {roads[a]['layer'], roads[b]['layer']}
        if '未知' in layers or (len(layers) > 1 and '匝道' not in layers):
            raise ValueError(f'请先确认路段 {a} 和 {b} 的层级。不同层级只能通过确认的匝道衔接。')
        group = groups.get(outgoing, {outgoing}) | groups.get(incoming, {incoming})
        for end in group:
            groups[end] = group
        confirmed.add((a, b))
        movements.append((a, b))

    junctions, node_for = [], {}
    processed = set()
    for endpoint, group in groups.items():
        if endpoint in processed:
            continue
        processed.update(group)
        if len({road_id for side, road_id in group}) != len(group):
            raise ValueError('同一路段的两端不能位于同一个截图连接节点。')
        coords = [edges[road_id]['points'][0 if side == 'start' else -1] for side, road_id in group]
        point = tuple(round(sum(axis) / len(coords)) for axis in zip(*coords))
        if any(math.dist(p, point) > 24 for p in coords):
            raise ValueError('多个连接无法收敛到同一位置，请检查截图端点。')
        node_id = f'img-node-{len(junctions) + 1}'
        junctions.append(dict(id=node_id, point=point, arms=len(group),
                              signal=dict(tagged=False, source='试跑默认值', policy='按等待顺序避让冲突')))
        for side, road_id in group:
            edge = edges[road_id]
            road = roads[road_id]
            shift = 0 if side == 'start' else -1
            if math.dist(edge['points'][1 if side == 'start' else 0], point) < 12:
                raise ValueError(f'连接会使路段 {road_id} 过短。')
            edge['points'][shift] = point
            edge['source' if side == 'start' else 'target'] = node_id
            road['endpoints'] = [edge['source'], edge['target']]
            node_for[side, road_id] = node_id

    used = defaultdict(set)
    for a, b in movements:
        first, second = edges[a], edges[b]
        p, q = first['points'][-2:]
        r, s = second['points'][:2]
        u, v, x, y = q[0]-p[0], q[1]-p[1], s[0]-r[0], s[1]-r[1]
        angle = math.degrees(math.atan2(u*y-v*x, u*x+v*y))
        turn = 'through' if abs(angle) <= 35 else 'left' if angle > 0 else 'right'
        if turn in used[a]:
            raise ValueError(f'路段 {a} 有多个同类方向连接，请保留一个。')
        used[a].add(turn)
        preview['movements'].append(dict(
            node=node_for['end', a], source=first['id'], target=second['id'], turn=turn,
            lanes=[0], provenance='人工确认', enabled=True, reason=None))
    for road in roads.values():
        road['points'] = road['edges'][0]['points']
    for issue in preview['issues']:
        if issue['kind'] != 'connection':
            continue
        first, second = issue.get('road_ids', (None, None))
        if (first, second) in confirmed or (second, first) in confirmed:
            issue['reason'] = '此处已审核。仅放行用户确认的方向。'
    preview.update(junctions=junctions, reviews=reviews, connections=connections)
    return preview


def screenshot_preview(data, *, crop=None, auto_connect=None, center_only=True):
    if auto_connect is None:
        auto_connect = crop is not None
    if not 0 < len(data) <= MAX_SCREENSHOT_BYTES:
        raise ValueError('截图须小于或等于 12 MiB。')
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as error:
        raise ValueError('截图导入需要安装 Python 包 Pillow。') from error
    try:
        with Image.open(BytesIO(data), formats=('PNG', 'JPEG', 'WEBP')) as image:
            if image.width * image.height > 16_000_000:
                raise ValueError('截图像素数超过 1600 万，请先缩小图片。')
            image = ImageOps.exif_transpose(image)
            if crop is not None:
                if len(crop) != 4 or any(type(coordinate) is not int for coordinate in crop):
                    raise ValueError('截图选区的坐标无效。')
                left, top, right, bottom = crop
                if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height
                        and right-left >= 40 and bottom-top >= 40):
                    raise ValueError('截图选区须在图片内，宽和高至少 40 像素。')
                image = image.crop(crop)
            size = 1440 if auto_connect else 720
            image.thumbnail((size, size))
            if auto_connect:
                try:
                    from map_centerlines import extract_centerlines
                except ImportError as error:
                    raise ValueError('自动识别需要安装 scikit-image，请运行 python -m pip install scikit-image。') from error
                paths, clipped, reviews = extract_centerlines(image, center_only=center_only)
            else:
                lines = extract_lines(image, include_border=crop is not None)
            width, height = image.size
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as error:
        raise ValueError('无法读取 PNG、JPEG 或 WebP 截图。') from error

    if auto_connect:
        issues = [dict(kind='road', id=f'截图线 {i}', point=point, reason='裁剪边缘截断了路段，已丢弃。')
                  for i, point in enumerate(clipped, 1)]
        issues.extend(dict(kind='layer', id='疑似跨层道路', point=point,
                           reason='检测到独立描边的快速路，未自动与下方道路连通。请用 OSM 核对桥隧与匝道。')
                      for point in reviews)
        roads, junctions, movements, issues = planar_network(paths, width, height, issues, center_only)
        if not roads:
            issues.append(dict(kind='road', id='截图', point=None,
                               reason='选区内未识别到完整路段。请扩大选区，让路口或完整端点留在框内。'))
        return dict(source='本地截图（平面路网推断）', bounds=None, attribution=None, roads=roads,
                    junctions=junctions, movements=movements, issues=issues, image_size=[width, height],
                    center_only=center_only, automatic=True)

    roads, issues = [], []
    def touches_crop(points):
        return any(not (10 < x < width-11 and 10 < y < height-11) for x, y in points)

    if crop is not None and center_only:
        complete = [points for points in lines if not touches_crop(points)]
        if len(complete) < len(lines):
            issues.append(dict(kind='road', id='截图', point=None, reason='裁剪边缘截断了路段，已丢弃。'))
        lines = complete
    if not lines:
        issues.append(dict(kind='road', id='截图', point=None,
                           reason='没有找到成对且连续的道路边线，无法生成可试跑路段。'))
    for i, points in enumerate(lines, 1):
        source, target = f'img-{i}-a', f'img-{i}-b'
        edge = dict(id=f'img-{i}', source=source, target=target, sign=1, lanes=1, points=points,
                    lane_source='试跑默认值', speed_mps=10, speed_source='试跑默认值')
        roads.append(dict(way_id=i, name=f'截图路段 {i}', points=points, endpoints=[source, target],
                          truncated=touches_crop(points),
                          layer='未知', layer_source='待核对', direction_source='试跑默认值', road_source='推断',
                          edges=[edge]))
        issues.append(dict(kind='layer', id=f'截图路段 {i}', point=points[0],
                           reason='层级、方向和比例尺未确认。试跑使用独立单向单车道、每像素一米。'))
    for first, second in combinations(roads, 2):
        point = crossing(first['points'], second['points'])
        if point:
            issues.append(dict(kind='connection', id=f'截图路段 {first["way_id"]} / {second["way_id"]}',
                               point=point, road_ids=[first['way_id'], second['way_id']],
                               reason='图面相交或相邻，无法确认层级与匝道衔接，保持断开。'))
    return dict(source='本地截图', bounds=None, attribution=None, roads=roads, junctions=[],
                movements=[], issues=issues, image_size=[width, height])
