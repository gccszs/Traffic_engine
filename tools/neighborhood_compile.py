"""Compile explicit directed movements for the native sandbox."""

from collections import defaultdict, deque
from boundary_routes import boundary_options, select_routes
import math
import xml.etree.ElementTree as ET

from roadnet import NATIVE_LANE_WIDTH, RUNTIME, child, row, write_compiled

TURNS = {'left': 'L', 'through': 'S', 'right': 'R'}
LANE_WIDTH_M = 3.5


def initialize_signals(preview):
    """Simulation estimates for one phase per controlled incoming road."""
    edges = {e['id']: e for road in preview['roads'] for e in road['edges']}
    active = defaultdict(set)
    for move in preview['movements']:
        if move['enabled']:
            active[move['node']].add(move['source'])
    for junction in preview['junctions']:
        signal = junction['signal']
        incoming = active[junction['id']]
        if 'approaches' in signal:
            incoming.intersection_update(signal['approaches'])
        if signal.get('source') == '手动配置':
            continue
        count = len(incoming)
        width = max((edges[k]['lanes'] for k in incoming), default=1) * LANE_WIDTH_M
        speed = max((edges[k].get('speed_mps', 14) for k in incoming), default=14)
        yellow = 4 if speed >= 16 else 3
        if count == 1:
            # With just one slot the all-red interval is the entire stop phase.
            green, all_red = 35, min(25, max(12, math.ceil(width / 1.2) + 3))
        else:
            all_red = min(4, max(2, math.ceil(width / 6)))
            cycle = {2: 70, 3: 90}.get(count, 100)
            green = max(15, cycle // max(count, 2) - yellow - all_red)
        signal.update(green=green, yellow=yellow, all_red=all_red)
        if signal['tagged']:
            signal.update(policy=f'入口轮换（绿 {green} 秒、黄 {yellow} 秒、全红 {all_red} 秒）',
                          reason='现场配时未知，按可通行入口数、车道宽度与限速初始化仿真配时。')


def configure_signals(preview, overrides):
    """Keep OSM tags as provenance even when a user changes the simulation."""
    junctions = {j['id']: j for j in preview['junctions']}
    if not isinstance(overrides, list) or len(overrides) > len(junctions):
        raise ValueError('路口配时列表无效。')
    seen = set()
    active = defaultdict(set)
    for move in preview['movements']:
        if move['enabled']:
            active[move['node']].add(move['source'])
    for row in overrides:
        if not isinstance(row, dict) or set(row) - {'greens'} != {'id', 'enabled', 'green', 'yellow', 'all_red'}:
            raise ValueError('路口配时字段不完整。')
        key = row['id']
        if not isinstance(key, str) or key not in junctions or key in seen or type(row['enabled']) is not bool:
            raise ValueError('信号路口不存在、重复或开关无效。')
        signal = junctions[key]['signal']
        incoming = active[key].intersection(signal.get('approaches', active[key]))
        if row['enabled'] and not incoming:
            raise ValueError(f'路口 {key} 没有可通行的入口，无法设灯。')
        seen.add(key)
        for field, low, high in [('green', 5, 300), ('yellow', 1, 30), ('all_red', 1, 30)]:
            if type(row[field]) is not int or not low <= row[field] <= high:
                raise ValueError('绿灯须为 5–300 秒，黄灯与全红须为 1–30 秒的整数。')
        signal.pop('greens', None)
        if 'greens' in row:
            greens = row['greens']
            if (not row['enabled'] or not isinstance(greens, dict) or set(greens) != incoming
                    or any(type(g) is not int or not 5 <= g <= 300 for g in greens.values())):
                raise ValueError('请为每个受控进口设置 5–300 秒的整数绿灯时间。')
            signal['greens'] = dict(greens)
        signal.update(enabled=row['enabled'], green=row['green'], yellow=row['yellow'],
                      all_red=row['all_red'], source='手动配置', reason=None,
                      policy='入口轮换' if row['enabled'] else '按等待顺序避让冲突')


def connected_center(roads, center, issues):
    """Keep one drivable component, weighting street length near the crop center."""
    incident = defaultdict(list)
    for index, road in enumerate(roads):
        if road['edges']:
            for node in road['endpoints']:
                incident[node].append(index)
    # Score physical segments once, regardless of direction and lane count.
    radius = max(1, min(center))
    visited, best = set(), set()
    best_score = 0
    for index, road in enumerate(roads):
        if not road['edges'] or index in visited:
            continue
        component = {index}
        queue = deque([index])
        score = 0
        while queue:
            current = roads[queue.popleft()]
            for a, b in zip(current['points'], current['points'][1:]):
                midpoint = ((a[0]+b[0])/2, (a[1]+b[1])/2)
                score += math.dist(a, b) / (1 + (math.dist(midpoint, center) / radius)**2)
            for node in current['endpoints']:
                for other in incident.pop(node, ()):
                    if other not in component:
                        component.add(other)
                        queue.append(other)
        visited.update(component)
        if score > best_score:
            best, best_score = component, score
    for index in sorted(visited - best):
        road = roads[index]
        issues.append(dict(kind='road', id=str(road['way_id']), point=road['points'][0],
                           reason='此路段与选区中心路网断开，已排除。'))
    return [roads[index] for index in sorted(best)]


def trim(points, start, end):
    def cut(line, distance):
        for i, (a, b) in enumerate(zip(line, line[1:])):
            length = math.dist(a, b)
            if distance < length:
                ratio = distance / length
                point = tuple(round(x + (y-x)*ratio) for x, y in zip(a, b))
                return [point, *line[i+1:]] if point != tuple(b) else line[i+1:]
            distance -= length
        return line[-1:]
    return cut(cut(points, start)[::-1], end)[::-1]


def forward_lane_path(points, lanes, lane_width):
    """Remove small kinks that make a directed lane run backwards."""
    if len(points) < 3:
        return points

    def normal(i, j):
        x, y = points[i]
        u, v = points[j]
        length = math.hypot(u-x, v-y)
        return (v-y)/length, (x-u)/length

    def join(a, b):
        # Same right-hand offset as CLane::Set_Directed_Value and roadStripe.
        divisor = 1 + a[0]*b[0] + a[1]*b[1]
        return ((a[0]+b[0])/divisor, (a[1]+b[1])/divisor) if divisor > .25 else b

    def advance(before, i, j, after, offset):
        n = normal(i, j)
        a = join(normal(before, i), n) if before is not None else n
        b = join(n, normal(j, after)) if after is not None else n
        # Project the offset segment onto the forward tangent (-ny, nx).
        return math.dist(points[i], points[j]) + offset * (
            (b[1]-a[1])*n[0] - (b[0]-a[0])*n[1])

    # Advance is linear in the offset. If the outermost lane centre is
    # forward throughout, keep the original cell counts on every lane.
    last = len(points) - 1
    if all(advance(i-1 if i else None, i, i+1, i+2 if i+2 <= last else None,
                   (lanes-.5)*lane_width) > 1e-6 for i in range(last)):
        return points

    def deviation(i, j, k):
        # Bound the accumulated displacement of every bypassed vertex.
        x, y = points[i]
        dx, dy = points[k][0]-x, points[k][1]-y
        u, v = points[j][0]-x, points[j][1]-y
        if not 0 < u*dx + v*dy < dx*dx + dy*dy:
            return math.inf
        return max(error[i], error[j]) + abs(u*dy-v*dx)/math.hypot(dx, dy)

    # On an affected link, fit the full pavement (including the outer
    # kerb) between the two fixed gates, rechecking adjacent bends.
    error = [0.] * len(points)
    kept, pending = [0], list(range(last, 0, -1))
    while pending:
        i, j = kept[-1], pending[-1]
        before = kept[-2] if len(kept) > 1 else None
        after = pending[-2] if len(pending) > 1 else None
        if advance(before, i, j, after, lanes*lane_width) <= 1e-6:
            left = deviation(before, i, j) if before is not None else math.inf
            right = deviation(i, j, after) if after is not None else math.inf
            if min(left, right) <= lane_width/2:
                if left <= right:
                    kept.pop()
                    error[kept[-1]] = left
                else:
                    pending.pop()
                    error[i] = right
                # Removing a vertex changes the previous join as well.
                if len(kept) > 1:
                    pending.append(kept.pop())
                continue
        kept.append(pending.pop())
    return [points[i] for i in kept]


def repair_cached_lanes(road, manifest):
    """Apply the same correction to a previously compiled neighborhood in memory."""
    if (manifest.get('profile') != 'osm-neighborhood-v1'
            or manifest['provenance'].get('lane_offsets_checked')):
        return False
    paths = {p.findtext('Path_ID'): p for p in road.findall('Baseline')}
    changed = False
    for link in road.findall('Link'):
        if link.findtext('Explicit_Layout') != '1' or link.findtext('Is_Curve') != '1':
            continue
        path = paths[link.findtext('Path_ID')]
        points = [tuple(map(int, pair.split())) for pair in path.findtext('Points').strip().rstrip(',').split(',')]
        # The first neighborhood exports predate the metric Lane_Width field.
        width = float(link.findtext('Lane_Width', NATIVE_LANE_WIDTH))
        fitted = forward_lane_path(points, int(link.findtext('Lane_Number')), width)
        if len(fitted) != len(points):
            path.find('Points').text = ','.join(f'{x} {y}' for x, y in fitted)
            path.find('Point_Count').text = str(len(fitted))
            link.find('Is_Curve').text = str(int(len(fitted) > 2))
            changed = True
    return changed


def prepare_gates(preview):
    initialize_signals(preview)
    preview['lane_width'] = LANE_WIDTH_M
    crosses = {junction['id']: junction for junction in preview['junctions']}
    widest = defaultdict(int)
    edges = [edge for road in preview['roads'] for edge in road['edges']]
    for edge in edges:
        for key in (edge['source'], edge['target']):
            widest[key] = max(widest[key], edge['lanes'])
    for edge in edges:
        line = edge['points']
        length = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
        nodes = edge['source'], edge['target']
        desired = [LANE_WIDTH_M * (widest[node] + .5) if node in crosses else 0 for node in nodes]
        # Keep short connectors intact. A negative trim would extrapolate past both junctions.
        ratio = max(0, min(1, (length - 10) / sum(desired))) if any(desired) else 1
        trimmed = trim(line, *(distance * ratio for distance in desired))
        edge['gates'] = forward_lane_path(trimmed, edge['lanes'], LANE_WIDTH_M)
        edge['short_gates'] = [node for node, distance in zip(nodes, desired) if distance and ratio < 1]
        for node in edge['short_gates']:
            preview['issues'].append(dict(
                kind='geometry', id=edge['id'], point=crosses[node]['point'],
                reason=f'路口 {node} 的路段长度不足，保留车道单元并缩短接缝退距。'))
    # Reapplying the simplification would reset the displacement budget.
    preview['lane_offsets_checked'] = True
    return preview


def signal_slots(crosses, moves_at, edges, edge_ids):
    """Coordinate equal fixed cycles across short, low-storage links."""
    slots, periods = {}, {}
    for key, junction in crosses.items():
        signal = junction['signal']
        if not signal.get('enabled', signal['tagged']):
            continue
        incoming = {move['source'] for move in moves_at[key]}
        if 'approaches' in signal:
            incoming.intersection_update(signal['approaches'])
        slots[key] = {source: i for i, source in enumerate(sorted(incoming, key=edge_ids.get))}
        if signal.get('source') != '手动配置' and len(incoming) > 1:
            periods[key] = (len(incoming), signal['green'], signal['yellow'], signal['all_red'])

    # Prefer feeds from wider roads, then through movements. Do not undo a
    # previously coordinated pair while following a chain in either direction.
    pairs = []
    for node in periods:
        for move in moves_at[node]:
            source, target = move['source'], move['target']
            other = edges[target]['target']
            if (periods[node] != periods.get(other) or other == node or
                    source not in slots[node] or target not in slots[other]):
                continue
            line = edges[target]['gates']
            length = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
            if length <= 25:
                pairs.append((-edges[source]['lanes'], move['turn'] != 'through', length, source, target))

    locked = set()
    for _, _, _, source, target in sorted(pairs):
        a, b = edges[source]['target'], edges[target]['target']
        if slots[a][source] != slots[b][target]:
            for node, edge, wanted in ((b, target, slots[a][source]), (a, source, slots[b][target])):
                plan = slots[node]
                displaced = next(k for k in plan if plan[k] == wanted)
                if edge not in locked and displaced not in locked:
                    plan[displaced], plan[edge] = plan[edge], wanted
                    break
            else:
                continue
        locked.update((source, target))
    return slots


def signal_offsets(crosses, moves_at, edges, slots):
    """Share the green of a short receiving link among competing feeders.

    Offsets are elapsed cycle seconds at t=0. Keep manual plans untouched.
    Score the whole incident group on each update so a second short link
    cannot silently undo the first pair's coordination.
    """
    groups = defaultdict(list)
    for node, plan in slots.items():
        signal = crosses[node]['signal']
        if len(plan) < 2 or signal.get('source') == '手动配置':
            continue
        green = signal['green']
        phase = green + signal['yellow'] + signal['all_red']
        period = len(plan) * phase
        for move in moves_at[node]:
            src, dst = move['source'], move['target']
            edge = edges[dst]
            other = edge['target']
            if src not in plan or dst not in slots.get(other, {}) or other == node:
                continue
            nxt = crosses[other]['signal']
            if (nxt.get('source') == '手动配置' or nxt['green'] != green or
                    (green + nxt['yellow'] + nxt['all_red']) * len(slots[other]) != period):
                continue
            path = edge['gates']
            length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
            if length > 25:
                continue
            travel = max(1, round(length / min(8, edge['speed_mps'])))
            delay = plan[src]*phase + travel - slots[other][dst]*(period//len(slots[other]))
            weight = len(move['lanes']) / max(1, length * edge['lanes'] / 8)
            group = (node, other, period, green, delay, weight)
            groups[node].append(group)
            groups[other].append(group)

    offsets = dict.fromkeys(slots, 0)
    for _ in range(4):
        changed = False
        for node, incident in groups.items():
            period = incident[0][2]
            def score(value):
                benefit = 0.
                for a, b, _, green, delay, weight in incident:
                    lag = (delay + (value if b == node else offsets[b])
                           - (value if a == node else offsets[a])) % period
                    overlap = max(0, green - min(lag, period-lag))
                    # The first seconds of green prevent spillback even for
                    # a lightly used turn. Longer windows have diminishing value.
                    benefit += weight * math.log1p(overlap)
                return benefit
            best = max(range(period), key=score)
            if score(best) > score(offsets[node]) + 1e-8:
                offsets[node] = best
                changed = True
        if not changed:
            break
    return offsets


def compile_neighborhood(preview, output):
    if not preview.get('lane_offsets_checked') or any(
            'gates' not in edge for road in preview['roads'] for edge in road['edges']):
        prepare_gates(preview)
    elif any('green' not in j['signal'] for j in preview['junctions']):
        initialize_signals(preview)
    edges = {edge['id']: edge for road in preview['roads'] for edge in road['edges']}
    crosses = {j['id']: j for j in preview['junctions']}
    positions = {key: point for edge in edges.values()
                 for key, point in zip((edge['source'], edge['target']), (edge['points'][0], edge['points'][-1]))}
    if not edges:
        raise ValueError('选区没有可编译的机动车道路。')
    boundaries = {key: i for i, key in enumerate(sorted(positions.keys() - crosses.keys()))}
    junction_ids = {key: i for i, key in enumerate(crosses)}
    edge_ids = {key: i for i, key in enumerate(edges)}

    moves_at = defaultdict(list)
    for move in preview['movements']:
        if move['enabled']:
            moves_at[move['node']].append(move)

    slots = signal_slots(crosses, moves_at, edges, edge_ids)
    offsets = signal_offsets(crosses, moves_at, edges, slots)
    options = boundary_options(preview)
    destinations, rates = select_routes(preview, options=options)
    trial_internal = options['internal']
    trial_exits = {target for targets in destinations.values() for target in targets}

    road, od = ET.Element('Data'), ET.Element('Data')
    for key, index in boundaries.items():
        x, y = positions[key]
        row(road, 'MarginalPoint', Object_ID=index, Object_Label=key, x=x, y=y)
    for key, junction in crosses.items():
        index = junction_ids[key]
        x, y = junction['point']
        cross = row(road, 'Cross', Cross_Type=4, Object_ID=index, Object_Label=key, Cross_Id=index,
                    Cross_Radius=0, Connected_Segment_Number=junction['arms'], x=x, y=y)
        signal = junction['signal']
        if signal.get('enabled', signal['tagged']):
            for field in ('green', 'yellow', 'all_red'):
                cross.set(field, str(signal[field]))
            if offsets[key]:
                cross.set('cycle_offset', str(offsets[key]))
            for source, slot in sorted(slots[key].items(), key=lambda pair: pair[1]):
                approach = ET.SubElement(cross, 'SignalApproach', source=str(edge_ids[source]), slot=str(slot))
                if 'greens' in signal:
                    approach.set('green', str(signal['greens'][source]))
        for move in moves_at[key]:
            ET.SubElement(cross, 'Movement', source=str(edge_ids[move['source']]),
                          target=str(edge_ids[move['target']]), turn=TURNS[move['turn']],
                          **({'lanes': str(sum(1 << i for i in move['lanes']))}
                             if edges[move['source']]['lanes'] < 31 else
                             {'lane_ids': ','.join(map(str, move['lanes']))}))
    for name, value in [('roadNum', len(edges)), ('laneNum', sum(e['lanes'] for e in edges.values())),
                        ('controllerNum', 0), ('vehicleFollowModelNum', 1), ('vehicleChangeLaneModelNum', 0)]:
        child(od, name, value)
    repair = {'modified': [], 'skipped': [], 'preserved': []}
    for key, edge in edges.items():
        index = edge_ids[key]
        start, end = edge['source'], edge['target']
        line = edge['points']
        length = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
        fitted = edge['gates']
        for i, node in enumerate((start, end)):
            if node not in crosses:
                continue
            repair['modified'].append({'junction_id': junction_ids[node], 'path_id': index,
                                       'point': fitted[0 if i == 0 else -1], 'before': line[0 if i == 0 else -1],
                                       'incoming': bool(i)})
            if node in edge['short_gates']:
                issue = {'junction_id': junction_ids[node], 'path_id': index, 'reason': 'insufficient_approach_length'}
                repair['skipped'].append(issue)
        row(road, 'Baseline', Path_ID=index, Point_Count=len(fitted), Points=','.join(f'{x} {y}' for x, y in fitted))
        link = row(road, 'Link', Object_ID=index, Object_Label=key, Road_ID=index, Path_ID=index,
                   Lane_Number=edge['lanes'], Lane_Width=LANE_WIDTH_M, Explicit_Layout=1,
                   Guidance_or_Not=0, Is_Origin=int(key in destinations),
                   Is_Dest=int(end in boundaries or key in trial_exits), Is_Curve=int(len(fitted) > 2),
                   Limited_Speed=edge['speed_mps'])
        for name, node in [('Link_Start', start), ('Link_End', end)]:
            row(link, name, Object_Type='C' if node in crosses else 'M',
                Object_ID=junction_ids[node] if node in crosses else boundaries[node])
        row(link, 'Detector_Location', One=-1, Two=-1, Three=-1)
        row(link, 'Time_Distribution', Type=1, P1=30, P2=1)
        row(od, 'flow', roadID=index, policy=0, demand=rates.get(key,0), extra=0)

    matrix = ET.SubElement(od, 'OD')
    for key, index in edge_ids.items():
        origin = row(matrix, 'orgin', orginID=index)
        targets = destinations.get(key, [key])
        if len(targets) > 1:
            origin.set('allocation', 'round_robin')
        for target in targets:
            row(origin, 'dist', dest=edge_ids[target], percent=1 / len(targets))

    manifest = {'profile': 'osm-neighborhood-v1', 'runtime_requirements': RUNTIME,
                'junction_ids': junction_ids, 'edge_ids': edge_ids,
                'junction_repair': repair,
                # Preserve the original manifest format for single-exit routes.
                'destinations': {key: targets[0] if len(targets) == 1 else targets
                                 for key, targets in destinations.items()},
                'trial_internal_od': bool(trial_internal),
                'provenance': preview}
    return write_compiled(output, road, od, manifest)
