"""Convert a WGS84 roadnet candidate to local east/north metres with PROJ."""

import argparse
import json
import math
from pathlib import Path

from roadnet import COORDINATES, RoadnetError, fields, load, number, require, validate


WGS84 = {'crs':'EPSG:4326', 'unit':'degree', 'x_axis':'longitude', 'y_axis':'latitude'}


def project(doc, longitude, latitude):
    from pyproj import Transformer

    number(longitude, 'anchor.longitude', -180, 180)
    number(latitude, 'anchor.latitude', -85, 85)
    fields(doc, ['schema_version', 'profile', 'coordinates', 'nodes', 'edges', 'demands'], 'roadnet')
    require(doc['coordinates'] == WGS84, 'Expected WGS84 longitude/latitude')
    require(isinstance(doc['nodes'], list) and isinstance(doc['edges'], list), 'Expected node and edge arrays')
    projection = Transformer.from_pipeline(
        '+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad +step +proj=cart +ellps=WGS84 '
        f'+step +proj=topocentric +ellps=WGS84 +lat_0={latitude} +lon_0={longitude} +h_0=0')
    points, nodes = {}, []
    for node in doc['nodes']:
        fields(node, ['id', 'kind', 'x', 'y'], 'node')
        key = node['id']
        require(isinstance(key, str) and key not in points, 'Expected unique string node IDs')
        x = number(node['x'], f'{key}.longitude', -180, 180)
        y = number(node['y'], f'{key}.latitude', -85, 85)
        east, north, up = projection.transform(x, y, 0, errcheck=True)
        require(math.hypot(east, north, up) <= 3000, f'{key}: node is more than 3 km from the anchor')
        points[key] = round(east), round(north)
        nodes.append({**node, 'x': points[key][0], 'y': points[key][1]})
    edges = []
    for edge in doc['edges']:
        fields(edge, ['id', 'source', 'target', 'direction', 'lanes', 'length_m', 'speed_mps'], 'edge')
        source, target = edge['source'], edge['target']
        require(isinstance(source, str) and isinstance(target, str) and source in points and target in points,
                'Edge references an unknown node')
        edges.append({**edge, 'length_m': round(math.dist(points[source], points[target]))})
    return {**doc, 'coordinates': COORDINATES, 'nodes': nodes, 'edges': edges}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--anchor', type=float, nargs=2, required=True, metavar=('LONGITUDE', 'LATITUDE'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        projected = project(load(args.input), *args.anchor)
        validate(projected)
        args.output.write_text(json.dumps(projected, indent=2) + '\n', encoding='utf-8')
    except ImportError:
        parser.exit(2, 'Projection requires pyproj with PROJ 8 or newer\n')
    except (RoadnetError, ValueError, OSError) as error:
        parser.exit(2, f'Projection failed: {error}\n')
