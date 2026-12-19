"""Boundary OD choices for the already directed neighborhood graph."""
from collections import defaultdict, deque
from urllib.request import Request, urlopen

from osm_neighborhood import read_extract


def fetch_boundary_extract(bounds):
    """Single small, user-selected edit area if Overpass is unavailable."""
    west,south,east,north = bounds
    if (east-west)*(north-south)>0.0004:
        raise OSError('在线服务繁忙，请缩小选区后重试。')
    bbox = ','.join(map(str,bounds))
    request = Request('https://api.openstreetmap.org/api/0.6/map?bbox='+bbox,
                      headers={'User-Agent':'SimEngPI/1.0 (github.com/gccszs/Traffic_engine)'})
    maximum = 4 * 1024 * 1024
    with urlopen(request, timeout=8) as response:
        data = response.read(maximum+1)
    if len(data)>maximum:
        raise OSError('街区数据过大，请缩小选区。')
    return read_extract(data,'bounds.osm')


def boundary_options(preview):
    edges = {e['id']:e for road in preview['roads'] for e in road['edges']}
    names = {e['id']:road['name'] for road in preview['roads'] for e in road['edges']}
    crosses = {j['id'] for j in preview['junctions']}
    adjacency = defaultdict(list)
    for move in preview['movements']:
        if move['enabled']:
            adjacency[move['source']].append(move['target'])
    entries, exits = [], []
    for index,(key,edge) in enumerate(edges.items()):
        info = {'id':key,'link_id':index,'name':names[key]}
        if edge['target'] not in crosses:
            exits.append(info)
        if edge['source'] in crosses:
            continue
        distance = {key:0}
        queue = deque([key])
        while queue:
            current = queue.popleft()
            if distance[current] >= 47:
                continue
            for nxt in adjacency[current]:
                if nxt not in distance:
                    distance[nxt] = distance[current]+1
                    queue.append(nxt)
        targets = [target for target in distance if edges[target]['target'] not in crosses]
        targets.sort(key=lambda target:(distance[target],target), reverse=True)
        entries.append({**info,'reachable':targets})
    return {'entries':entries,'exits':exits}


def select_routes(preview):
    options = boundary_options(preview)
    allowed = {e['id']:e['reachable'] for e in options['entries']}
    selected = preview.get('boundary_assignments')
    if selected is None:
        selected = [{'entry':key,'exit':targets[0],'rate':6}
                    for key,targets in allowed.items() if targets]
    if not isinstance(selected,list) or len(selected)>len(allowed):
        raise ValueError('入口配置无效。')
    destinations, rates = {}, {}
    for row in selected:
        if (not isinstance(row,dict) or set(row)!={'entry','exit','rate'}
                or not isinstance(row['entry'],str) or row['entry'] in destinations
                or row['exit'] not in allowed.get(row['entry'],())):
            raise ValueError('入口重复或出口不可达，请检查道路方向和转向规则。')
        if type(row['rate']) is not int or not 0 <= row['rate'] <= 60:
            raise ValueError('入口流量须为 0–60 辆/分的整数。')
        destinations[row['entry']] = row['exit']
        rates[row['entry']] = row['rate']
    if not any(rates.values()):
        raise ValueError('选区内没有可从入口抵达出口的合法路径，或所有入口流量均为零。')
    return destinations, rates
