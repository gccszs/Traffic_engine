"""Boundary OD choices for the already directed neighborhood graph."""
from collections import defaultdict, deque
from urllib.request import Request, urlopen



def fetch_boundary_extract(bounds):
    """Single small, user-selected edit area if Overpass is unavailable."""
    from osm_neighborhood import read_extract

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
    # A cut physical road may drain traffic, but neither direction can spawn
    # vehicles. Apply this before both automatic OD selection and validation.
    cut = {edge['id'] for road in preview['roads'] if road.get('truncated') for edge in road['edges']}
    adjacency = defaultdict(list)
    for move in preview['movements']:
        if move['enabled']:
            adjacency[move['source']].append(move['target'])
    max_turns = 47

    def reachable(key):
        distance = {key: 0}
        queue = deque([key])
        while queue:
            current = queue.popleft()
            if distance[current] >= max_turns:
                continue
            for nxt in adjacency[current]:
                if nxt not in distance:
                    distance[nxt] = distance[current] + 1
                    queue.append(nxt)
        return distance

    info = {key: {'id':key, 'link_id':index, 'name':names[key]} for index,key in enumerate(edges)}
    exits = [info[key] for key,e in edges.items() if e['target'] not in crosses]
    entries = []
    for key,edge in edges.items():
        if key in cut or edge['source'] in crosses:
            continue
        distance = reachable(key)
        targets = [target for target in distance if edges[target]['target'] not in crosses]
        # Prefer crossing the crop over returning to the original boundary.
        targets.sort(key=lambda t:(edges[t]['target'] != edge['source'], distance[t], t), reverse=True)
        entries.append({**info[key], 'reachable':targets})

    # Cropping off stubs may leave a closed component. Expose the same
    # inferred pair to the editor and compiler before applying user choices.
    complete = [key for key in edges if key not in cut]
    if (complete and (cut or preview.get('center_only') or not (entries or exits))
            and not any(entry['reachable'] for entry in entries)):
        # Preserve deterministic farthest-origin selection without holding an
        # all-pairs distance matrix for a closed neighborhood.
        best = None
        # Resolve ties in descending key order so the first max-depth
        # route is unbeatable, even on a large closed loop.
        for key in sorted(complete, reverse=True):
            candidate = reachable(key)
            score = (max(candidate.values()), key)
            if best is None or score > best:
                best, origin, distance = score, key, candidate
                if score[0] == max_turns:
                    break
        targets = sorted(distance, key=lambda t:(distance[t], t), reverse=True)
        if len(targets) > 1:
            targets.remove(origin)
        return {'entries':[{**info[origin], 'reachable':targets}],
                'exits':[info[t] for t in targets], 'internal':True}
    # A single street is useful for an isolated trial. In a mixed district
    # keep such trips opt-in instead of counting them as through traffic.
    if any(t != entry['id'] for entry in entries for t in entry['reachable']):
        for entry in entries:
            if entry['reachable'] == [entry['id']]:
                entry['isolated'] = True
    return {'entries':entries, 'exits':exits, 'internal':False}


def select_routes(preview, *, options=None):
    if options is None:
        options = boundary_options(preview)
    if not options['entries'] and any(road.get('truncated') for road in preview['roads']):
        raise ValueError('截断路段不能生成来车。请扩大选框，至少保留一段完整道路。')
    allowed = {e['id']:e['reachable'] for e in options['entries']}
    selected = preview.get('boundary_assignments')
    if selected is None:
        # A closed network has one inferred trial pair, not real exits.
        selected = [{'entry':e['id'], 'exits':e['reachable'][:1] if options['internal'] else e['reachable'], 'rate':6}
                    for e in options['entries'] if e['reachable'] and not e.get('isolated')]
    if not isinstance(selected,list) or len(selected)>len(allowed):
        raise ValueError('入口配置无效。')
    destinations, rates = {}, {}
    for row in selected:
        if (not isinstance(row, dict) or set(row) not in ({'entry','exit','rate'}, {'entry','exits','rate'})
                or not isinstance(row['entry'], str) or row['entry'] in destinations):
            raise ValueError('入口重复或出口不可达，请检查道路方向和转向规则。')
        targets = row['exits'] if 'exits' in row else [row['exit']]
        reachable = allowed.get(row['entry'], ())
        if (not isinstance(targets, list) or not 0 < len(targets) <= len(reachable)
                or not all(isinstance(key, str) for key in targets)
                or len(set(targets)) != len(targets) or not set(targets).issubset(reachable)):
            raise ValueError('出口重复或不可达，请检查道路方向和转向规则。')
        if type(row['rate']) is not int or not 0 <= row['rate'] <= 60:
            raise ValueError('入口流量须为 0–60 辆/分的整数。')
        destinations[row['entry']] = targets
        rates[row['entry']] = row['rate']
    if not any(rates.values()):
        raise ValueError('选区内没有可从入口抵达出口的合法路径，或所有入口流量均为零。')
    return destinations, rates
