"""Versioned roadnet validator/compiler for straight roads and cardinal junctions.
No API calls, network access or model-generated executable code are involved.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

STRAIGHT_PROFILE = 'legacy-f-straight-v1'
JUNCTION_PROFILE = 'legacy-f-cardinal-v1'
RAMP_PROFILE = 'legacy-f-metered-ramp-v1'
MIXED_PROFILE = 'legacy-f-mixed-v1'
NETWORK_PROFILES = (JUNCTION_PROFILE, RAMP_PROFILE, MIXED_PROFILE)
COORDINATES = {'crs':'local_cartesian','unit':'m','x_axis':'east','y_axis':'north'}
RUNTIME = {'Car_Moving_Model_Type':'F','Meter_Per_Cell':1,'Pixel_Per_Cell':1,'step_seconds':1}
NATIVE_LANE_WIDTH = 10

class RoadnetError(ValueError):
    pass

def require(ok, message):
    if not ok:
        raise RoadnetError(message)

def fields(obj, expected, where):
    require(isinstance(obj, dict), f'{where}: expected object')
    require(set(obj) == set(expected), f'{where}: expected fields {sorted(expected)}, got {sorted(obj)}')

def number(value, where, low, high, integer=False):
    require(type(value) in (int, float), f'{where}: finite number required')
    require(not isinstance(value, float) or math.isfinite(value), f'{where}: finite number required')
    require(low <= value <= high, f'{where}: outside [{low}, {high}]')
    if integer:
        require(int(value) == value, f'{where}: integer required')
    return value

def identifier(value, where):
    require(isinstance(value,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',value), f'{where}: invalid id')

def load(path):
    def pairs(items):
        obj = {}
        for key, value in items:
            require(key not in obj, f'duplicate JSON key: {key}')
            obj[key] = value
        return obj
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(RoadnetError(f'non-finite number: {value}')))

def validate(doc):
    if isinstance(doc, dict) and doc.get('profile') in NETWORK_PROFILES:
        cardinal_layout(doc)
        return doc
    fields(doc, ['schema_version','profile','coordinates','nodes','edges','demands'], 'roadnet')
    require(doc['schema_version'] == '1.0', 'unsupported schema_version')
    require(doc['profile'] == STRAIGHT_PROFILE, 'unsupported compile profile')
    fields(doc['coordinates'], ['crs','unit','x_axis','y_axis'], 'coordinates')
    require(doc['coordinates'] == COORDINATES,
            'coordinates: use local_cartesian, metres, east/north axes; geographic coordinates require explicit projection')
    require(isinstance(doc['nodes'],list) and len(doc['nodes']) == 2, 'profile supports exactly two boundary nodes')
    ids = set()
    for node in doc['nodes']:
        fields(node,['id','kind','x','y'],'node')
        identifier(node['id'],'node.id'); require(node['id'] not in ids,'duplicate node id'); ids.add(node['id'])
        require(node['kind'] == 'boundary','junctions/signals are not supported by this profile')
        number(node['x'],'node.x',-100000,100000); number(node['y'],'node.y',-100000,100000)
    require(isinstance(doc['edges'],list) and len(doc['edges']) == 1,'profile supports exactly one directed straight edge')
    edge = doc['edges'][0]
    fields(edge,['id','source','target','direction','lanes','length_m','speed_mps'],'edge')
    identifier(edge['id'],'edge.id')
    identifier(edge['source'], 'edge.source'); identifier(edge['target'], 'edge.target')
    require(edge['source'] in ids and edge['target'] in ids, 'edge: unknown node reference')
    require(edge['source'] != edge['target'],'edge: self-loop is not supported')
    require(edge['direction'] == 'source_to_target','edge: direction must be source_to_target')
    number(edge['lanes'],'edge.lanes',1,5,integer=True)
    require(edge['lanes'] == 1,'multi-lane roads are not validated by this profile')
    length = number(edge['length_m'],'edge.length_m',200,4000,integer=True)
    number(edge['speed_mps'],'edge.speed_mps',1,40,integer=True)
    nodes = {node['id']:node for node in doc['nodes']}
    a,b = nodes[edge['source']], nodes[edge['target']]
    require(a['y'] == b['y'] and b['x'] > a['x'],'profile supports eastbound horizontal geometry only')
    require(math.isclose(b['x']-a['x'],length,abs_tol=1e-6,rel_tol=0), 'edge length differs from endpoint geometry')
    require(isinstance(doc['demands'],list) and len(doc['demands']) == 1,'one demand entry required')
    demand = doc['demands'][0]
    fields(demand,['origin_edge','destination_edge','vehicles_per_minute'],'demand')
    require(demand['origin_edge'] == edge['id'] and demand['destination_edge'] == edge['id'],'demand: unknown or unsupported edge reference')
    number(demand['vehicles_per_minute'],'demand.vehicles_per_minute',1,120,integer=True)
    return doc

def child(parent, tag, value):
    ET.SubElement(parent, tag).text = str(value)

def row(parent, tag, **values):
    node = ET.SubElement(parent, tag)
    for key, value in values.items():
        child(node, key, value)
    return node


def repair_junction_gates(road):
    """Repair only unambiguous collapsed approaches; never infer connectivity."""
    nodes, junctions, usage, incident = {}, {}, Counter(), defaultdict(list)
    for tag, kind in (('MarginalPoint', 'M'), ('Cross', 'C')):
        for element in road.findall(tag):
            key = (kind, int(element.findtext('Object_ID')))
            nodes[key] = (int(element.findtext('x')), int(element.findtext('y')))
            if kind == 'C':
                junctions[key] = element
    baselines = {int(e.findtext('Path_ID')): e for e in road.findall('Baseline')}
    for link in road.findall('Link'):
        ends = tuple((link.findtext(f'{tag}/Object_Type'), int(link.findtext(f'{tag}/Object_ID')))
                     for tag in ('Link_Start', 'Link_End'))
        path_id = int(link.findtext('Path_ID'))
        usage[path_id] += 1
        for index, key in enumerate(ends):
            if key in junctions:
                incident[key].append((path_id, ends[1-index], index,
                                      int(link.findtext('Lane_Number')), link.findtext('Is_Curve')))
    repaired, skipped, preserved, updates = [], [], [], {}
    for key, junction in junctions.items():
        links = incident[key]
        if junction.findtext('Cross_Type') == '4':
            continue  # Directed neighborhood gates are prepared by their compiler.
        if junction.findtext('Cross_Type') != '0' or len(links) != 8:
            skipped.append({'junction_id': key[1], 'reason':'unsupported_topology'})
            continue
        cx, cy = nodes[key]
        arms, edits, valid = defaultdict(list), [], True
        for path_id, other, end, lanes, curve in links:
            if usage[path_id] != 1 or curve != '0' or other not in nodes or path_id not in baselines:
                valid = False
                break
            ox, oy = nodes[other]
            dx, dy = ox-cx, oy-cy
            if (dx == 0) == (dy == 0):
                valid = False
                break
            direction = ((dx > 0)-(dx < 0), (dy > 0)-(dy < 0))
            arms[direction].append((end, lanes))
            baseline = baselines[path_id]
            if baseline.findtext('Point_Count') != '2':
                valid = False
                break
            points = [tuple(map(int, value.split())) for value in baseline.findtext('Points').strip().rstrip(',').split(',')]
            if len(points) != 2 or any(len(p) != 2 for p in points):
                valid = False
                break
            u, v = direction
            distances = [(x-cx)*u + (y-cy)*v for x,y in points]
            if (min(distances) < 0 or max(distances) > abs(dx)+abs(dy) or distances[0] == distances[1]
                    or any((x-cx)*v != (y-cy)*u for x,y in points)):
                valid = False
                break
            index = 0 if distances[0] < distances[1] else 1
            edits.append((path_id, index, distances[index], direction, points))
        if not valid or len(arms) != 4 or any(sorted(end for end, _ in arm) != [0, 1] for arm in arms.values()):
            skipped.append({'junction_id':key[1], 'reason':'unsupported_geometry'})
            continue
        if all(distance > 0 for _, _, distance, _, _ in edits):
            preserved.append(key[1])
            continue
        widths = {arm:max(lanes for _, lanes in members) * NATIVE_LANE_WIDTH for arm,members in arms.items()}
        for path_id, index, distance, (u,v), points in edits:
            if distance:
                continue
            setback = max(widths[v,u], widths[-v,-u]) + 5
            gate = (cx+u*setback, cy+v*setback)
            edits_key = path_id, index
            updates[edits_key] = (key[1], gate, points)
    # Check both ends together. Skip an entire junction if one of its repaired
    # arms would become too short, including back-to-back short junctions.
    rejected = set()
    for path_id, index in updates:
        entries = [updates.get((path_id, i)) for i in (0, 1)]
        original = updates[path_id,index][2]
        points = [entry[1] if entry else original[i] for i,entry in enumerate(entries)]
        delta = tuple(b-a for a,b in zip(*points))
        original_delta = tuple(b-a for a,b in zip(*original))
        if math.hypot(*delta) < 2*NATIVE_LANE_WIDTH or sum(a*b for a,b in zip(delta, original_delta)) <= 0:
            rejected.update(entry[0] for entry in entries if entry)
    for key in sorted(rejected):
        skipped.append({'junction_id':key, 'reason':'insufficient_approach_length'})
    for path_id in sorted({path_id for path_id, _ in updates}):
        entries = [updates.get((path_id, index)) for index in (0, 1)]
        original = next(entry[2] for entry in entries if entry)
        points = original.copy()
        for i,entry in enumerate(entries):
            if entry and entry[0] not in rejected:
                points[i] = entry[1]
                repaired.append({'junction_id':entry[0], 'path_id':path_id, 'point':entry[1]})
        if points != original:
            baselines[path_id].find('Points').text = ','.join(f'{x} {y}' for x,y in points)
    return {'modified': repaired, 'preserved': preserved, 'skipped': skipped}


def cardinal_layout(doc):
    fields(doc, ['schema_version', 'profile', 'coordinates', 'nodes', 'edges', 'demands'], 'roadnet')
    require(doc['schema_version'] == '1.0', 'unsupported schema_version')
    require(doc['coordinates'] == COORDINATES, 'coordinates: local Cartesian metres required')
    ramp = doc['profile'] == RAMP_PROFILE
    mixed = doc['profile'] == MIXED_PROFILE
    node_count = (4,) if ramp else ((7,) if mixed else (5, 8))
    require(isinstance(doc['nodes'], list) and len(doc['nodes']) in node_count, f'nodes: expected count in {node_count}')
    nodes, positions = {}, set()
    for index, node in enumerate(doc['nodes']):
        name = f'nodes[{index}]'
        fields(node, ['id', 'kind', 'x', 'y'], name)
        key = node['id']
        identifier(key, f'{name}.id')
        require(key not in nodes and node['kind'] in ('boundary', 'junction'), f'{name}: duplicate ID or invalid kind')
        xy = tuple(int(number(node[axis], f'{name}.{axis}', -100000, 100000, integer=True)) for axis in ('x', 'y'))
        require(xy not in positions, f'{name}: duplicate position')
        nodes[key] = (node['kind'], xy)
        positions.add(xy)
    centers = sorted(key for key, (kind, _) in nodes.items() if kind == 'junction')
    require(len(centers) in ((1,) if ramp else ((2,) if mixed else (1, 2))), 'nodes: expected one or two junctions for this profile')
    edge_count = (6,) if ramp else ((12,) if mixed else (8, 14))
    require(isinstance(doc['edges'], list) and len(doc['edges']) in edge_count, f'edges: expected count in {edge_count}')
    edges, pairs, neighbors = {}, {}, {key: {} for key in nodes}
    sloped_junctions = set()
    for index, edge in enumerate(doc['edges']):
        name = f'edges[{index}]'
        fields(edge, ['id', 'source', 'target', 'direction', 'lanes', 'length_m', 'speed_mps'], name)
        key, source, target = edge['id'], edge['source'], edge['target']
        for value in (key, source, target):
            identifier(value, name)
        require(key not in edges and source in nodes and target in nodes, f'{name}: duplicate ID or unknown node')
        require((source, target) not in pairs, f'{name}: parallel duplicate link')
        require('junction' in (nodes[source][0], nodes[target][0]), f'{name}: link must touch a junction')
        require(edge['direction'] == 'source_to_target', f'{name}: expected source_to_target')
        require(type(edge['lanes']) is int and edge['lanes'] == 3, f'{name}: exactly three lanes required')
        length = number(edge['length_m'], f'{name}.length_m', 200, 2000, integer=True)
        number(edge['speed_mps'], f'{name}.speed_mps', 1, 40, integer=True)
        (ax, ay), (bx, by) = nodes[source][1], nodes[target][1]
        dx, dy = bx - ax, by - ay
        if (ramp or mixed) and dx and dy:
            require(dx * dy > 0 and abs(dx) <= abs(dy) and abs(math.hypot(dx, dy) - length) < 1e-6,
                    f'{name}: expected southwest ramp geometry matching length')
            require(nodes[source][0] != nodes[target][0], f'{name}: ramp must connect a boundary to a junction')
            sloped_junctions.add(source if nodes[source][0] == 'junction' else target)
            direction = (0, (dy > 0) - (dy < 0))
        else:
            require((dx == 0) != (dy == 0) and abs(dx) + abs(dy) == length,
                    f'{name}: expected cardinal geometry matching length')
            direction = ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))
        require(direction not in neighbors[source], f'{name}: links overlap along the same approach')
        neighbors[source][direction] = target
        edges[key], pairs[source, target] = edge, key
    require(all((target, source) in pairs for source, target in pairs), 'edges: every road needs both directions')
    ramps = [key for key in centers if len(neighbors[key]) == 3]
    require(len(ramps) == int(ramp or mixed) and sloped_junctions.issubset(ramps), 'Invalid count or location of ramp junctions')
    for key, (kind, _) in nodes.items():
        require(len(neighbors[key]) == ((3 if key in ramps else 4) if kind == 'junction' else 1), f'node {key}: invalid degree')
    if ramps:
        merge = ramps[0]
        require(set(neighbors[merge]) == {(-1, 0), (1, 0), (0, -1)}, 'ramp: expected west, east and southwest arms')
        if mixed:
            require(neighbors[merge][1, 0] in centers, 'mixed: urban junction must be east of the merge')
    if len(centers) == 2:
        require(tuple(centers) in pairs, 'junctions must be directly connected')

    # Reject crossings and overlaps that the engine cannot see in the topology.
    spans = [(source, target) for source, target in pairs if source < target]
    for index, (left, right) in enumerate(spans):
        a, b = nodes[left][1], nodes[right][1]
        for other_left, other_right in spans[index + 1:]:
            if {left, right} & {other_left, other_right}:
                continue
            c, d = nodes[other_left][1], nodes[other_right][1]
            intersects = all(max(min(a[i], b[i]), min(c[i], d[i])) <= min(max(a[i], b[i]), max(c[i], d[i]))
                             for i in (0, 1))
            require(not intersects, f'edges {left}-{right} and {other_left}-{other_right}: unconnected intersection')

    incoming = {key for key, edge in edges.items() if nodes[edge['source']][0] == 'boundary'}
    outgoing = {key for key, edge in edges.items() if nodes[edge['target']][0] == 'boundary'}
    require(isinstance(doc['demands'], list) and len(doc['demands']) == len(incoming), 'demands: one entry per boundary entrance')
    demands = {}
    for index, demand in enumerate(doc['demands']):
        name = f'demands[{index}]'
        fields(demand, ['origin_edge', 'destination_edge', 'vehicles_per_minute'], name)
        origin, destination = demand['origin_edge'], demand['destination_edge']
        identifier(origin, name)
        identifier(destination, name)
        require(origin in incoming and origin not in demands and destination in outgoing,
                f'{name}: expected unique entrance and a boundary exit')
        require(edges[origin]['source'] != edges[destination]['target'], f'{name}: U-turn demand is unsupported')
        rate = number(demand['vehicles_per_minute'], f'{name}.vehicles_per_minute', 0, 60, integer=True)
        if ramp and rate:
            east = neighbors[centers[0]][1, 0]
            require(edges[destination]['target'] == east, f'{name}: only eastbound ramp and mainline demand is supported')
        demands[origin] = demand
    require(any(demand['vehicles_per_minute'] for demand in demands.values()), 'demands: at least one positive demand required')
    return nodes, centers, edges, pairs, neighbors, demands, ramps


def compile_cardinal(doc, output):
    nodes, centers, edges, pairs, neighbors, demands, ramps = cardinal_layout(doc)
    origin = nodes[centers[0]][1]
    points = {key: (xy[0] - origin[0], xy[1] - origin[1]) for key, (_, xy) in nodes.items()}
    boundary_ids = {key: index for index, key in enumerate(sorted(set(nodes) - set(centers)))}
    cross_ids = {key: index for index, key in enumerate(centers)}
    edge_ids = {key: index for index, key in enumerate(sorted(edges))}
    road, od = ET.Element('Data'), ET.Element('Data')
    for key, index in boundary_ids.items():
        x, y = points[key]
        row(road, 'MarginalPoint', Object_ID=index, Object_Label=key, x=x, y=y)
    for key, index in cross_ids.items():
        x, y = points[key]
        row(road, 'Cross', Cross_Type=int(key in ramps), Object_ID=index, Object_Label=key, Cross_Id=index,
            Cross_Radius=35, Connected_Segment_Number=len(neighbors[key]), x=x, y=y)
    for index, key in enumerate(['roadNum', 'laneNum', 'controllerNum', 'vehicleFollowModelNum', 'vehicleChangeLaneModelNum']):
        child(od, key, (len(edges), 3, len(centers), 1, 0)[index])
    for key, index in edge_ids.items():
        edge = edges[key]
        source, target = edge['source'], edge['target']
        (ax, ay), (bx, by) = points[source], points[target]
        row(road, 'Baseline', Path_ID=index, Point_Count=2, Points=f'{ax} {ay},{bx} {by}')
        link = row(road, 'Link', Object_ID=index, Object_Label=key, Road_ID=index, Path_ID=index,
                   Lane_Number=3, Guidance_or_Not=0, Is_Origin=int(source in boundary_ids),
                   Is_Dest=int(target in boundary_ids), Is_Curve=0, Limited_Speed=int(edge['speed_mps']))
        for tag, endpoint in (('Link_Start', source), ('Link_End', target)):
            if endpoint in boundary_ids:
                row(link, tag, Object_Type='M', Object_ID=boundary_ids[endpoint])
            else:
                row(link, tag, Object_Type='C', Object_ID=cross_ids[endpoint])
        row(link, 'Detector_Location', One=-1, Two=-1, Three=-1)
        row(link, 'Time_Distribution', Type=1, P1=30, P2=1)
        row(od, 'flow', roadID=index, policy=0, demand=int(demands.get(key, {}).get('vehicles_per_minute', 0)), extra=0)

    direction_codes = (1, 0, 2)
    phase_maps = {}
    signals = ET.Element('SG')
    for key, index in cross_ids.items():
        controller = row(road, 'Controller', Phase_Number=6)
        phase_maps[key] = {}
        for axis, approaches in enumerate((((0, 1), (0, -1)), ((-1, 0), (1, 0)))):
            incoming = [pairs[neighbors[key][direction], key] for direction in approaches if direction in neighbors[key]]
            for slot, turn in enumerate(direction_codes):
                phase_id = 3 * axis + slot
                phase = row(controller, 'Phase', Phase_ID=phase_id, Direction=turn)
                row(phase, 'Connect_Link_ID', A=edge_ids[incoming[0]], B=edge_ids[incoming[1]] if len(incoming) == 2 else -2)
                phase_maps[key][phase_id] = {'incoming_edges': incoming, 'movement': ('straight', 'left', 'right')[slot]}
        row(signals, 'signal', crossID=index, cycleTime=60, ewStraight=20, ewLeft=10, snStraight=20, snLeft=10)
    od_matrix = ET.SubElement(od, 'OD')
    default_dest = next(iter(demands.values()))['destination_edge']
    for key, index in edge_ids.items():
        entry = row(od_matrix, 'orgin', orginID=index)
        dest = demands.get(key, {}).get('destination_edge', default_dest)
        for candidate, dest_id in edge_ids.items():
            row(entry, 'dist', dest=dest_id, percent=int(candidate == dest))
    od.append(signals)
    manifest = {'schema_version':'1.0', 'profile':doc['profile'], 'boundary_ids':boundary_ids,
                'junction_ids':cross_ids, 'edge_ids':edge_ids, 'coordinate_translation_m':origin,
                'signal_phases':phase_maps, 'runtime_requirements':RUNTIME,
                'warnings':['Metered T-node merge with legacy intersection cells and fixed timing. No calibrated gap-acceptance model.' if ramps else
                            'Cardinal, bidirectional, three-lane links with legacy signal timing. No geographic projection.']}
    manifest['junction_repair'] = repair_junction_gates(road)
    return write_compiled(output, road, od, manifest)


def write_compiled(output, road, od, manifest):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    for name, root in [('road.xml', road), ('od.xml', od)]:
        ET.indent(root)
        ET.ElementTree(root).write(output / name, encoding='utf-8', xml_declaration=True)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return output


def compile_roadnet(doc, output):
    if isinstance(doc, dict) and doc.get('profile') in NETWORK_PROFILES:
        return compile_cardinal(doc, output)
    validate(doc)  # All validation precedes creation of output files.
    edge,demand = doc['edges'][0],doc['demands'][0]
    nodes={node['id']:node for node in doc['nodes']}
    road=ET.Element('Data')
    for index,key in enumerate([edge['source'],edge['target']]):
        node=ET.SubElement(road,'MarginalPoint')
        for tag,value in [('Object_ID',index),('Object_Label',key),('x',0 if index==0 else int(edge['length_m'])),('y',0)]: child(node,tag,value)
    baseline=ET.SubElement(road,'Baseline')
    for tag,value in [('Path_ID',0),('Point_Count',2),('Points',f"0 0,{edge['length_m']:g} 0")]:child(baseline,tag,value)
    link=ET.SubElement(road,'Link')
    for tag,value in [('Object_ID',0),('Object_Label',edge['id']),('Road_ID',0),('Path_ID',0),('Lane_Number',1),('Guidance_or_Not',0),('Is_Origin',1),('Is_Dest',1),('Is_Curve',0),('Limited_Speed',int(edge['speed_mps']))]:child(link,tag,value)
    for tag,index in [('Link_Start',0),('Link_End',1)]:
        endpoint=ET.SubElement(link,tag);child(endpoint,'Object_Type','M');child(endpoint,'Object_ID',index)
    detector=ET.SubElement(link,'Detector_Location')
    for tag in ['One','Two','Three']:child(detector,tag,-1)
    distribution=ET.SubElement(link,'Time_Distribution')
    for tag,value in [('Type',1),('P1',30),('P2',1)]:child(distribution,tag,value)
    od=ET.Element('Data')
    for tag,value in [('roadNum',1),('laneNum',1),('controllerNum',0),('vehicleFollowModelNum',0),('vehicleChangeLaneModelNum',0)]:child(od,tag,value)
    flow=ET.SubElement(od,'flow')
    for tag,value in [('roadID',0),('policy',0),('demand',int(demand['vehicles_per_minute'])),('extra',0)]:child(flow,tag,value)
    origin=ET.SubElement(ET.SubElement(od,'OD'),'orgin');child(origin,'orginID',0)
    dist=ET.SubElement(origin,'dist');child(dist,'dest',0);child(dist,'percent',1)
    manifest={'schema_version':'1.0','profile':doc['profile'],'node_ids':{edge['source']:0,edge['target']:1},'edge_ids':{edge['id']:0},'coordinate_translation_m':[nodes[edge['source']]['x'],nodes[edge['source']]['y']], 'runtime_requirements':RUNTIME,'warnings':['No junctions, signals, bidirectional traffic, curves, lane changes, GIS projection or calibrated behavior are supported by this profile.']}
    return write_compiled(output, road, od, manifest)

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('input',type=Path);parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    try:
        doc=validate(load(args.input))
        if args.output:compile_roadnet(doc,args.output)
        print(f"Validated roadnet schema 1.0 / {doc['profile']}")
    except (ValueError,OSError) as error:
        parser.exit(2,f'roadnet error: {error}\n')
