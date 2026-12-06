"""A bounded, offline OSM intersection fixture for the legacy cardinal engine."""
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from roadnet import COORDINATES, JUNCTION_PROFILE, compile_roadnet

FIXTURE = Path(__file__).with_suffix('.json')
ARMS = {'north': (0, 1), 'east': (1, 0), 'south': (0, -1), 'west': (-1, 0)}
STRAIGHT = dict(zip(ARMS, ('south', 'west', 'north', 'east')))
LEFT = dict(zip(ARMS, ('east', 'south', 'west', 'north')))
REVIEW_ITEMS = ('lanes', 'turns', 'signals')
LEFT_WEIGHT = 25


def describe(fixture=None):
    if fixture is None:
        fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))
    rows = []
    for entry in fixture['approaches']:
        tags = entry['tags']
        turn_tag = tags.get('turn:lanes')
        turns = [t for lane in (turn_tag or '').split('|') for t in lane.split(';')]
        # A mapped lane tag with no positive left information isn't proof of a legal restriction.
        source = 'mapped' if 'left' in turns else ('not_mapped' if '' in turns or 'none' in turns else 'not_listed')
        rows.append({**entry, 'left_source': source})
    return dict(name=fixture['name'], center=fixture['center'], approaches=rows,
                geometry='cardinal_schematic', model_lanes=3,
                signal_seconds=dict(cycle=60, straight_each_axis=20, left_each_axis=10),
                flow_per_minute=12, left_weight_percent=LEFT_WEIGHT)


def compile_berlin(output, allow_unmarked_left=False, fixture=None):
    provenance = describe(fixture)
    nodes, edges, demands = [dict(id='center', kind='junction', x=0, y=0)], [], []
    for item in provenance['approaches']:
        key = item['axis']
        coords = item['geometry']
        lon, lat = provenance['center']
        length = max(200, round(max(math.hypot((x-lon)*111195*math.cos(math.radians(lat)),
                                                (y-lat)*111195) for x, y in coords)))
        # Native angular ordering uses screen coordinates (positive Y is south).
        x, y = ARMS[key][0] * length, -ARMS[key][1] * length
        nodes.append(dict(id=key, kind='boundary', x=x, y=y))
        speed = round(int(item['tags']['maxspeed']) / 3.6)
        for label, source, target in ((f'in_{key}', key, 'center'), (f'out_{key}', 'center', key)):
            edges.append(dict(id=label, source=source, target=target, direction='source_to_target',
                              lanes=3, length_m=length, speed_mps=speed))
        demands.append(dict(origin_edge=f'in_{key}', destination_edge=f'out_{STRAIGHT[key]}',
                            vehicles_per_minute=provenance['flow_per_minute']))
    compile_roadnet(dict(schema_version='1.0', profile=JUNCTION_PROFILE, coordinates=COORDINATES,
                         nodes=nodes, edges=edges, demands=demands), output)
    path = output / 'manifest.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    edge_ids = manifest['edge_ids']
    od = ET.parse(output / 'od.xml')
    origins = {int(e.findtext('orginID')): e for e in od.findall('./OD/orgin')}
    for item in provenance['approaches']:
        key = item['axis']
        source, straight, left = (edge_ids[e] for e in (f'in_{key}', f'out_{STRAIGHT[key]}', f'out_{LEFT[key]}'))
        item.update(origin_link=source, straight_link=straight, left_link=left)
        weight = LEFT_WEIGHT if (item['left_source'] == 'mapped' or
                                 (item['left_source'] == 'not_mapped' and allow_unmarked_left)) else 0
        for dest in origins[source].findall('dist'):
            index = int(dest.findtext('dest'))
            dest.find('percent').text = str((100-weight)/100 if index == straight else weight/100 if index == left else 0)
    od.write(output / 'od.xml', encoding='utf-8')
    provenance.update(source='OpenStreetMap', license='ODbL', allow_unmarked_left=allow_unmarked_left)
    manifest['berlin_trial'] = provenance
    manifest['native_y_axis'] = 'south'
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return provenance
