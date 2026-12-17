"""Compile explicit directed movements for the native sandbox."""

from collections import defaultdict, deque
import math
import xml.etree.ElementTree as ET

from roadnet import RUNTIME, child, row, write_compiled

TURNS = {'left': 'L', 'through': 'S', 'right': 'R'}
LANE_WIDTH_M = 3.5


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
                return [point, *line[i+1:]] if point != b else line[i+1:]
            distance -= length
        return line[-1:]
    return cut(cut(points, start)[::-1], end)[::-1]


def prepare_gates(preview):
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
        edge['gates'] = trim(line, *(distance * ratio for distance in desired))
        edge['short_gates'] = [node for node, distance in zip(nodes, desired) if distance and ratio < 1]
        for node in edge['short_gates']:
            preview['issues'].append(dict(
                kind='geometry', id=edge['id'], point=crosses[node]['point'],
                reason=f'路口 {node} 的路段长度不足，保留车道单元并缩短接缝退距。'))
    return preview


def compile_neighborhood(preview, output):
    if any('gates' not in edge for road in preview['roads'] for edge in road['edges']):
        prepare_gates(preview)
    edges = {edge['id']: edge for road in preview['roads'] for edge in road['edges']}
    crosses = {j['id']: j for j in preview['junctions']}
    positions = {key: point for edge in edges.values()
                 for key, point in zip((edge['source'], edge['target']), (edge['points'][0], edge['points'][-1]))}
    if not edges:
        raise ValueError('选区没有可编译的机动车道路。')
    boundaries = {key: i for i, key in enumerate(sorted(positions.keys() - crosses.keys()))}
    junction_ids = {key: i for i, key in enumerate(crosses)}
    edge_ids = {key: i for i, key in enumerate(edges)}
    if len(boundaries) > 50 or len(crosses) > 100 or len(edges) > 100:
        raise ValueError('选区超过引擎容量（50 个边界点、100 个路口或 100 条有向路段），请缩小选区。')

    enabled = [move for move in preview['movements'] if move['enabled']]
    adjacency, moves_at = defaultdict(list), defaultdict(list)
    for move in enabled:
        adjacency[move['source']].append(move['target'])
        moves_at[move['node']].append(move)

    def reachable(key):
        distance = {key: 0}
        queue = deque([key])
        while queue:
            current = queue.popleft()
            for nxt in adjacency[current]:
                if nxt not in distance and distance[current] < 47:
                    distance[nxt] = distance[current] + 1
                    queue.append(nxt)
        return distance

    destinations = {}
    for key, edge in edges.items():
        if edge['source'] not in boundaries:
            continue
        distance = reachable(key)
        exits = [target for target in distance if edges[target]['target'] in boundaries]
        if exits:
            # The longest route on a two-way block can make a lap and return
            # to its own entrance. Prefer an actual crossing of the network.
            other_exits = [target for target in exits if edges[target]['target'] != edge['source']]
            destinations[key] = max(other_exits or exits, key=lambda target: (distance[target], target))
    trial_internal = not destinations and (preview.get('center_only') or not boundaries)
    if trial_internal:
        # A crop can remove every entry stub. Use actual retained links as trial OD points.
        paths = {key: reachable(key) for key in edges}
        origin, exits = max(paths.items(), key=lambda item: (max(item[1].values()), item[0]))
        destinations[origin] = max(exits, key=lambda target: (exits[target], target))
    if not destinations:
        raise ValueError('选区内没有可从入口抵达出口的合法路径。')
    trial_exits = set(destinations.values())

    road, od = ET.Element('Data'), ET.Element('Data')
    for key, index in boundaries.items():
        x, y = positions[key]
        row(road, 'MarginalPoint', Object_ID=index, Object_Label=key, x=x, y=y)
    for key, junction in crosses.items():
        index = junction_ids[key]
        x, y = junction['point']
        cross = row(road, 'Cross', Cross_Type=4, Object_ID=index, Object_Label=key, Cross_Id=index,
                    Cross_Radius=0, Connected_Segment_Number=junction['arms'], x=x, y=y)
        if junction['signal']['tagged']:
            approaches = sorted({move['source'] for move in moves_at[key]}, key=edge_ids.get)
            for slot, source in enumerate(approaches):
                ET.SubElement(cross, 'SignalApproach', source=str(edge_ids[source]), slot=str(slot))
        for move in moves_at[key]:
            ET.SubElement(cross, 'Movement', source=str(edge_ids[move['source']]),
                          target=str(edge_ids[move['target']]), turn=TURNS[move['turn']],
                          lanes=str(sum(1 << i for i in move['lanes'])))
    for name, value in [('roadNum', len(edges)), ('laneNum', sum(e['lanes'] for e in edges.values())),
                        ('controllerNum', 0), ('vehicleFollowModelNum', 1), ('vehicleChangeLaneModelNum', 0)]:
        child(od, name, value)
    repair = {'modified': [], 'skipped': [], 'preserved': []}
    for key, edge in edges.items():
        index = edge_ids[key]
        start, end = edge['source'], edge['target']
        line = edge['points']
        length = sum(math.dist(a, b) for a, b in zip(line, line[1:]))
        if len(line) > 300 or length > 4000:
            raise ValueError(f'道路 {key} 的线形超出引擎长度或点数上限。')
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
        row(od, 'flow', roadID=index, policy=0, demand=6 if key in destinations else 0, extra=0)

    matrix = ET.SubElement(od, 'OD')
    for key, index in edge_ids.items():
        origin = row(matrix, 'orgin', orginID=index)
        dest = destinations.get(key, key)
        for candidate, dest_id in edge_ids.items():
            row(origin, 'dist', dest=dest_id, percent=int(candidate == dest))

    manifest = {'profile': 'osm-neighborhood-v1', 'runtime_requirements': RUNTIME,
                'junction_ids': junction_ids, 'edge_ids': edge_ids,
                'junction_repair': repair, 'destinations': destinations,
                'trial_internal_od': bool(trial_internal),
                'provenance': preview}
    return write_compiled(output, road, od, manifest)
