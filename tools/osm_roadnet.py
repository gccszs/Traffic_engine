"""Clip OpenStreetMap driving ways to a small WGS84 selection."""
import json
import math
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from functools import lru_cache
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, getproxies, proxy_bypass, urlopen
import xml.etree.ElementTree as ET

from roadnet import COORDINATES, compile_roadnet

OVERPASS = 'https://overpass.private.coffee/api/interpreter'
REGIONAL = 'https://ovp.dresel.systems'
MAX_BYTES = 2 * 1024 * 1024
DRIVABLE = 'motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|motorway_link|trunk_link|primary_link|secondary_link|tertiary_link'


_place_lock = threading.Lock()
_next_search = 0.0


def search_places(request):
    if not isinstance(request, dict) or set(request) != {'query'} or not isinstance(request['query'], str):
        raise ValueError('请输入地名。')
    query = ' '.join(request['query'].split())
    if not 1 <= len(query) <= 100:
        raise ValueError('请输入 1–100 个字符的地名。')
    # Explicit submits only. Serialize cache misses across all sandbox tabs.
    with _place_lock:
        return {'places': _lookup_places(query)}


@lru_cache(maxsize=128)
def _lookup_places(query):
    global _next_search
    if time.monotonic() < _next_search:
        raise ValueError('搜索过于频繁，请稍等一秒再试。')
    endpoint = os.environ.get('SIMENGPI_NOMINATIM_URL', 'https://nominatim.openstreetmap.org/search')
    url = endpoint + '?' + urlencode({'q': query, 'format': 'jsonv2', 'limit': 6,
                                      'accept-language': 'zh-CN,zh,en'})
    req = Request(url, headers={'User-Agent': 'SimEngPI/1.0 (github.com/gccszs/Traffic_engine)',
                                'Accept': 'application/json'})
    _next_search = time.monotonic() + 1.1
    try:
        with urlopen(req, timeout=7) as response:
            data = json.loads(response.read(128 * 1024))
        if not isinstance(data, list):
            raise ValueError()
    except (OSError, ValueError) as error:
        raise OSError('地点搜索暂不可用，请稍后重试，或拖动地图、输入坐标定位。') from error
    places = []
    for item in data[:6]:
        if not isinstance(item, dict):
            continue
        try:
            lon, lat = float(item['lon']), float(item['lat'])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        name = item.get('display_name')
        if isinstance(name, str) and name and -179.95 <= lon <= 179.95 and -85 <= lat <= 85:
            places.append(dict(label=name[:320], lon=lon, lat=lat, kind=str(item.get('type', ''))[:60]))
    return places


def selection(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        raise ValueError('请输入地图范围或 OpenStreetMap 链接。')
    if value.strip().startswith(('https://', 'http://')):
        url = urlsplit(value.strip())
        if url.hostname not in ('openstreetmap.org', 'www.openstreetmap.org'):
            raise ValueError('只支持 OpenStreetMap 链接。')
        bounds = parse_qs(url.query).get('bbox')
        if bounds:
            value = bounds[0]
        else:
            center = parse_qs(url.fragment).get('map', [''])[0].split('/')
            if len(center) != 3:
                raise ValueError('链接需包含地图中心或导出范围。')
            lat, lon = map(float, center[1:])
            if not math.isfinite(lat) or not -80 <= lat <= 80 or not math.isfinite(lon):
                raise ValueError('地图中心不在支持范围内。')
            dy = .006
            dx = dy / math.cos(math.radians(lat))
            value = f'{lon-dx},{lat-dy},{lon+dx},{lat+dy}'
    try:
        w, s, e, n = map(float, value.split(','))
    except ValueError as exc:
        raise ValueError('范围格式为西经度、南纬度、东经度、北纬度，用逗号分隔。') from exc
    if not (-180 <= w < e <= 180 and -80 <= s < n <= 80):
        raise ValueError('地图范围无效或跨越了日期变更线。')
    if (n-s)*111195 > 3001 or (e-w)*111195*math.cos(math.radians((s+n)/2)) > 3001:
        raise ValueError('请缩小范围，宽和高各不超过 3 公里。')
    return w, s, e, n


def clip(a, b, bounds):
    w, s, e, n = bounds
    dx, dy = b[0]-a[0], b[1]-a[1]
    low, high = 0., 1.
    for p, q in ((-dx, a[0]-w), (dx, e-a[0]), (-dy, a[1]-s), (dy, n-a[1])):
        if not p:
            if q < 0: return None
        elif p < 0: low = max(low, q/p)
        else: high = min(high, q/p)
    if low >= high:
        return None
    return tuple((a[0]+t*dx, a[1]+t*dy) for t in (low, high))


def fetch_ways(bounds, *, topology=False):
    w, s, e, n = bounds
    query = f'[out:json][timeout:10][maxsize:4194304];way["highway"~"^({DRIVABLE})$"]({s:.7f},{w:.7f},{n:.7f},{e:.7f});out geom;'
    if topology:
        box = f'{s:.7f},{w:.7f},{n:.7f},{e:.7f}'
        query = ('[out:json][timeout:15][maxsize:16777216];'
                 f'way["highway"]({box})->.roads;'
                 '(.roads;node(w.roads);rel(bw.roads)["type"~"^restriction"];);out geom;')
    lon, lat = (w+e)/2, (s+n)/2
    regional = ('api' if -25 <= lon <= 45 and 34 <= lat <= 72 else
                'api-as' if 45 < lon <= 150 and lat >= 0 else None)
    endpoints = (f'{REGIONAL}/{regional}/interpreter', OVERPASS) if regional else (OVERPASS,)
    if topology:
        kumi = 'https://overpass.kumi.systems/api/interpreter'
        endpoints = (*endpoints[:-1], kumi, OVERPASS, 'https://overpass-api.de/api/interpreter')
    empty = None
    for endpoint in endpoints:
        url = endpoint + '?' + urlencode({'data':query})
        user_agent = 'SimEngPI/1.0 (github.com/gccszs/Traffic_engine)'
        try:
            req = Request(url, headers={'User-Agent': user_agent, 'Accept': 'application/json'})
            with urlopen(req, timeout=8 if topology else 12) as response:
                data = response.read(MAX_BYTES + 1)
            payload = decode_overpass(data)
        except (OSError, json.JSONDecodeError, UnicodeError):
            # The system HTTP client can still work with Windows TLS/proxy configuration
            # when the bundled Python TLS transport fails.
            if not topology or os.name != 'nt':
                continue
            try:
                curl = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/curl.exe'
                proxy = windows_https_proxy(endpoint)
                env = {**os.environ, 'HTTPS_PROXY': proxy} if proxy else None
                response = subprocess.run(
                    [str(curl), '--fail', '--silent', '--connect-timeout', '3', '--max-time', '8',
                     '--max-filesize', str(MAX_BYTES), '--user-agent', user_agent, '--get',
                     '--data-urlencode', 'data=' + query, endpoint],
                    capture_output=True, check=True, timeout=10, env=env,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                payload = decode_overpass(response.stdout)
            except (OSError, subprocess.SubprocessError, json.JSONDecodeError, UnicodeError):
                continue
        if isinstance(payload, dict) and isinstance(payload.get('elements'), list) and not payload.get('remark'):
            if payload['elements']:
                return payload['elements']
            empty = []
    if empty is not None:
        return empty
    raise OSError('暂时无法从 OpenStreetMap 获取道路。请稍后重试，或使用文件导入。')


def windows_https_proxy(endpoint):
    if proxy_bypass(urlsplit(endpoint).hostname):
        return None
    settings = getproxies()
    plain = urlsplit(settings.get('http', ''))
    secure = urlsplit(settings.get('https', ''))
    # Windows can label an ordinary HTTP CONNECT proxy as HTTPS in the registry.
    if (plain.scheme == 'http' and secure.scheme == 'https'
            and plain.hostname in ('localhost', '127.0.0.1', '::1')
            and plain.netloc == secure.netloc):
        return settings['http']
    return settings.get('https')


def decode_overpass(data):
    if len(data) > MAX_BYTES:
        raise ValueError('地图数据过大，请缩小范围。')
    return json.loads(data)


def segments(bounds, ways):
    w, s, e, n = bounds
    lon_scale = 111195 * math.cos(math.radians((s+n)/2))
    project = lambda p: (round((p[0]-w)*lon_scale), round((p[1]-s)*111195))
    result = []
    for way in ways:
        tags = way.get('tags', {})
        if (way.get('type') != 'way' or tags.get('highway') not in DRIVABLE.split('|')
                or tags.get('junction') in ('roundabout', 'circular')
                or tags.get('access') in ('no', 'private') or tags.get('motor_vehicle') in ('no', 'private')):
            continue
        raw = [(p['lon'], p['lat']) for p in way.get('geometry', ())]
        if tags.get('oneway') == '-1': raw.reverse()
        runs = []
        for a, b in zip(raw, raw[1:]):
            pair = clip(a, b, bounds)
            if not pair: continue
            start, end = map(project, pair)
            if start == end: continue
            if runs and runs[-1][-1] == start: runs[-1].append(end)
            else: runs.append([start, end])
        for idx, points in enumerate(runs):
            length = round(sum(math.dist(a, b) for a,b in zip(points, points[1:])))
            if not 100 <= length <= 4000 or len(points) > 300 or points[0] == points[-1]: continue
            match = re.fullmatch(r'(\d{1,3})(?:\s*(mph|km/h))?', tags.get('maxspeed',''))
            speed = round(int(match[1]) * (.44704 if match[2]=='mph' else 1/3.6)) if match else 14
            fitted = min(40, max(1, speed))
            result.append(dict(id=f"{way['id']}-{idx}", way_id=way['id'], name=tags.get('name') or tags['highway'],
                               points=points, length_m=length, speed_mps=fitted,
                               speed_assumption=not match or speed != fitted,
                               reverse_allowed=tags.get('oneway') in (None, 'no', '0', 'false')
                               and tags['highway'] not in ('motorway', 'motorway_link')))
    return sorted(result, key=lambda row: (-row['length_m'], row['id']))[:24]


def compile_segment(segment, bounds, output, reverse=False):
    points = list(segment['points'])
    if reverse:
        if not segment['reverse_allowed']:
            raise ValueError('该路段不支持逆向导入。')
        points.reverse()
    label = f"osm-{segment['way_id']}"
    length = segment['length_m']
    template_length = max(200, length)  # XML/OD scaffold; the native baseline is replaced below.
    candidate = dict(schema_version='1.0', profile='legacy-f-straight-v1', coordinates=COORDINATES,
        nodes=[dict(id='entry', kind='boundary', x=0, y=0), dict(id='exit', kind='boundary', x=template_length, y=0)],
        edges=[dict(id=label, source='entry', target='exit', direction='source_to_target',
                    lanes=1, length_m=template_length, speed_mps=segment['speed_mps'])],
        demands=[dict(origin_edge=label, destination_edge=label, vehicles_per_minute=12)])
    compile_roadnet(candidate, output)
    path = output / 'road.xml'
    root = ET.parse(path)
    for node, point in zip(root.findall('MarginalPoint'), (points[0], points[-1])):
        node.find('x').text, node.find('y').text = map(str, point)
    root.find('Baseline/Points').text = ','.join(f'{x} {y}' for x,y in points)
    root.find('Baseline/Point_Count').text = str(len(points))
    root.find('Link/Is_Curve').text = str(int(len(points) > 2))
    root.write(path, encoding='utf-8')
    manifest = {'profile':'osm-single-road-v1', 'source':'OpenStreetMap', 'license':'ODbL',
                'attribution':'© OpenStreetMap contributors', 'bounds':bounds, 'way_id':segment['way_id'],
                'points':points, 'length_m':length, 'speed_mps':segment['speed_mps'], 'reversed':reverse,
                'assumptions':{'lane_count':1, 'flow_per_minute':12, 'speed_modelled':segment['speed_assumption'],
                               'junctions':False}}
    (output / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    return manifest
