"""Small, auditable OSM -> SUMO integration probe. No training or test data."""
import argparse
from collections import deque
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import traceback
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from osm_neighborhood import read_extract, neighborhood, MAX_UPLOAD_BYTES
from osm_roadnet import selection

URL = 'https://api.openstreetmap.org/api/0.6/map?bbox=-122.426,37.765,-122.405,37.774'
RATES = [900, 1200, 1650, 2200, 2750, 3200, 3400, 3300, 2900, 2000, 1100, 750]
TRIGGER = 42  # engineering fixture in vehicles per 60 s, not an estimated capacity


def dump(file, data):
    file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def fingerprint(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def acquire(path, out):
    if path:
        payload = path.read_bytes()
    else:
        req = Request(URL, headers={'User-Agent': 'Traffic_engine/1.0 (github.com/gccszs/Traffic_engine)'})
        with urlopen(req, timeout=60) as res:
            payload = res.read(MAX_UPLOAD_BYTES + 1)
    (out / 'source.osm').write_bytes(payload)
    return read_extract(payload, path.name if path else 'source.osm')


def select_path(net, first, last):
    """Require an unambiguous directed motorway section and enabled through turns."""
    edges = {e['id']: e for road in net['roads'] if road['tags']['highway'] == 'motorway'
             for e in road['edges']}
    def pick(way):
        matches = [key for key, edge in edges.items() if edge['way_id'] == way]
        if len(matches) != 1:
            raise ValueError(f'Expected one motorway edge for way {way}, found {matches}')
        return matches[0]
    start, end = pick(first), pick(last)
    links = {}
    for m in net['movements']:
        if m['enabled'] and m['turn'] == 'through' and m['target'] in edges:
            links.setdefault(m['source'], []).append(m['target'])
    q = deque([[start]])
    seen = {start}
    while q:
        route = q.popleft()
        if route[-1] == end:
            return [edges[key] for key in route]
        for k in links.get(route[-1], []):
            if k not in seen:
                q.append(route + [k])
                seen.add(k)
    raise ValueError('No enabled through path. Check clipping, direction and turn restrictions.')


def lane_pairs(a, b):
    # OSM turn:lanes is left-to-right, SUMO lane 0 is rightmost.
    # Keep through and unmarked lanes. Monotone interpolation at a widening.
    markings = a['lane_turns']
    if markings and len(markings) != a['lanes']:
        raise ValueError('Inconsistent turn:lanes count')
    sources = [a['lanes'] - 1 - i for i, marks in enumerate(markings)
               if 'through' in marks or not set(marks) - {'', 'none'}]
    sources = sorted(sources) if markings else list(range(a['lanes']))
    if not sources:
        raise ValueError('All lanes forbid through movement')
    n = max(len(sources), b['lanes'])
    return [(sources[round(i*(len(sources)-1)/max(1,n-1))],
             round(i*(b['lanes']-1)/max(1,n-1))) for i in range(n)]


def write_xml(folder, name, doc):
    ET.indent(doc)
    ET.ElementTree(doc).write(folder/name, encoding='utf-8', xml_declaration=True)


def executable(name):
    home = os.getenv('SUMO_HOME')
    exe = shutil.which(name, path=str(Path(home)/'bin') if home else None)
    if not exe:
        raise RuntimeError(f'Set SUMO_HOME or provide {name} on PATH')
    return exe


def compile_net(out, edges):
    nodes, roads, cons = ET.Element('nodes'), ET.Element('edges'), ET.Element('connections')
    coords = {}
    for edge in edges:
        if edge['lane_source'] != '原始数据' or edge['speed_source'] != '原始数据':
            raise ValueError('Real corridor requires tagged lanes and speeds')
        a, b = edge['source'], edge['target']
        coords[a], coords[b] = edge['points'][0], edge['points'][-1]
        ET.SubElement(roads, 'edge', id=edge['id'], numLanes=str(edge['lanes']),
                      speed=str(edge['speed_mps']), shape=' '.join(f'{x},{y}' for x,y in edge['points']),
                      spreadType='center', **{'from': a, 'to': b})
    for k, (x, y) in coords.items():
        ET.SubElement(nodes, 'node', id=k, x=str(x), y=str(y), type='priority')
    for a, b in zip(edges, edges[1:]):
        if a['target'] != b['source']:
            raise ValueError('Disconnected source nodes')
        for i,j in lane_pairs(a,b):
            ET.SubElement(cons, 'connection', fromLane=str(i), toLane=str(j),
                          **{'from': a['id'], 'to': b['id']})
    for name, obj in [('nodes.xml', nodes), ('edges.xml', roads), ('connections.xml', cons)]:
        write_xml(out,name,obj)
    cmd = [executable('netconvert'), '-n','nodes.xml','-e','edges.xml','-x','connections.xml',
           '--offset.disable-normalization', 'true', '--no-turnarounds','true','-o','corridor.net.xml']
    dump(out/'compile-command.json', cmd)
    with (out/'compile.log').open('wb') as f:
        subprocess.run(cmd, cwd=out, stdout=f, stderr=subprocess.STDOUT, check=True)
    tree = ET.parse(out/'corridor.net.xml')
    for edge in edges:
        lanes = tree.findall(f'edge[@id="{edge["id"]}"]/lane')
        if len(lanes) != edge['lanes']:
            raise ValueError('Lane count changed during compilation')
        edge['length'] = float(lanes[0].get('length'))
    for a,b in zip(edges,edges[1:]):
        links = {(int(x.get('fromLane')), int(x.get('toLane'))) for x in tree.findall('connection')
                 if x.get('from') == a['id'] and x.get('to') == b['id']}
        if links != set(lane_pairs(a,b)):
            raise ValueError('Lane connection mismatch')
    dump(out/'path.json', edges)


def demand(out, edges, seed):
    rng = random.Random(seed)
    doc = ET.Element('routes')
    ET.SubElement(doc,'vType',id='car',speedFactor='1',speedDev='0',sigma='0.5')
    ET.SubElement(doc,'route',id='main',edges=' '.join(e['id'] for e in edges))
    times = []
    for minute, rate in enumerate(RATES):
        # Nearly periodic platoons with small jitter, sorted, identical in all runs.
        amount = round(rate/60)
        for k in range(amount):
            t = minute*60 + math.floor((k+rng.uniform(0.1,0.9))*60/amount)
            ET.SubElement(doc,'vehicle',id=f'v{len(times)}',type='car',route='main',
                          depart=str(t),departLane='free',departSpeed='max')
            times.append(t)
    write_xml(out,'traffic.rou.xml',doc)
    cfg = ET.Element('configuration')
    inputs = ET.SubElement(cfg,'input')
    ET.SubElement(inputs,'net-file',value='corridor.net.xml')
    ET.SubElement(inputs,'route-files',value='traffic.rou.xml')
    ET.SubElement(ET.SubElement(cfg,'random_number'),'seed',value=str(seed))
    write_xml(out,'base.sumocfg',cfg)
    return len(times)


def forecast(history):
    if len(history) < 2:
        return None
    now, old = history[-1], history[-2]
    return max(0, now + max(-8, min(8, now-old)))


def decide(mode, current, prediction, nominal):
    alarm = current >= TRIGGER
    if mode == 'forecast' and prediction is not None:
        alarm |= prediction >= TRIGGER
    return min(nominal, 60/3.6) if alarm else nominal


def simulate(out, mode, edge, seed, total, capture=False):
    import traci
    from sumolib.miscutils import getFreeSocketPort
    d = out/mode
    d.mkdir()
    port = getFreeSocketPort()
    cmd = [executable('sumo-gui' if capture else 'sumo'), '-c','base.sumocfg',
           '--seed',str(seed),'--remote-port',str(port),'--no-step-log','true',
           '--time-to-teleport','-1','--collision.action','warn',
           '--tripinfo-output',f'{mode}/trips.xml','--fcd-output',f'{mode}/fcd.xml',
           '--error-log',f'{mode}/warnings.log']
    if capture:
        cmd += ['--start','--quit-on-end','--window-size','1400,700','--delay','0']
    dump(d/'command.json', cmd)
    hist, decisions, timeline = [], [], []
    entered = arrived = collisions = teleports = count = 0
    e = edge['id']
    lanes = [f'{e}_{k}' for k in range(edge['lanes'])]
    base = edge['speed_mps']
    with (d/'process.log').open('wb') as log, (d/'seconds.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['s','departed','arrived','active','on_edge','halting','mean_mps','interval_cap_mps'])
        options = {}
        if os.name == 'nt':
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0
            options['startupinfo'] = si
        proc = subprocess.Popen(cmd,cwd=out,stdout=log,stderr=subprocess.STDOUT,**options)
        c = None
        try:
            c = traci.connect(port,proc=proc,numRetries=60,waitBetweenRetries=.2)
            dump(d/'version.json', c.getVersion())
            if capture:
                view = c.gui.getIDList()[0]
                x,y = edge['points'][-1]
                c.gui.setBoundary(view,x-100,y-28,x+180,y+28)
            for t in range(1, 1801):
                active_cap = c.lane.getMaxSpeed(lanes[0])
                c.simulationStep()
                sim = c.simulation
                if sim.getTime() != t:
                    raise RuntimeError('Unexpected step length')
                entered += sim.getDepartedNumber()
                count += sim.getDepartedNumber()
                arrived += sim.getArrivedNumber()
                collisions += sim.getCollidingVehiclesNumber()
                teleports += sim.getStartingTeleportNumber()
                row = [t,entered,arrived,c.vehicle.getIDCount(),c.edge.getLastStepVehicleNumber(e),
                       c.edge.getLastStepHaltingNumber(e), c.edge.getLastStepMeanSpeed(e), active_cap]
                timeline.append(row)
                writer.writerow(row)
                if t%60 == 0:
                    hist.append(count)
                    count = 0
                    pred = forecast(hist) if mode != 'realtime' else None
                    cap = decide(mode,hist[-1],pred,base)
                    vehicles = list(c.edge.getLastStepVehicleIDs(e))
                    prior = {v:c.vehicle.getAllowedSpeed(v) for v in vehicles}
                    c.edge.setMaxSpeed(e,cap)
                    samples = [dict(id=v,lane=c.vehicle.getLaneID(v),speed=c.vehicle.getSpeed(v),
                                    before=prior[v],after=c.vehicle.getAllowedSpeed(v)) for v in vehicles]
                    dump(d/f'vehicles_{t}.json', samples)
                    readback = [c.lane.getMaxSpeed(lane) for lane in lanes]
                    if any(abs(v-cap)>1e-6 for v in readback):
                        raise ValueError('Rejected lane command')
                    decisions.append(dict(t=t,observed=hist[-1],previous=hist[-2] if len(hist)>1 else None,
                                          forecast=pred,valid_until=t+60,request_mps=cap,
                                          actual_mps=readback,edge=e,vehicles=row[4],halted=row[5]))
                    dump(d/'decisions.json',decisions)
                    if capture and pred is not None and hist[-1] < TRIGGER <= pred:
                        c.gui.screenshot(view, f'{mode}/gui_{t}.png', 3600,900)
                if not sim.getMinExpectedNumber():
                    break
        finally:
            try:
                if c is not None:
                    c.close(False)
            finally:
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait()
    report = dict(entered=entered,arrived=arrived,planned=total,collisions=collisions,
                  teleports=teleports,end=t,exit_code=proc.returncode)
    dump(d/'counts.json',report)
    if entered != total or arrived != total or collisions or teleports or proc.returncode:
        raise RuntimeError(f'{mode} incomplete or invalid: {report}')
    return timeline, decisions, report


def fcd_steps(path):
    """Compare actual timesteps; SUMO adds time, port and file paths to its header."""
    for _, element in ET.iterparse(path, events=('end',)):
        if element.tag == 'timestep':
            yield (element.get('time'), sorted(tuple(sorted(x.items())) for x in element))
            element.clear()


def run(args,out):
    elements = acquire(args.osm,out)
    box = selection(args.bbox)
    net = neighborhood(elements,box)
    dump(out/'neighborhood.json', net)
    path = select_path(net,args.start,args.end)
    drops = [a for a,b in zip(path,path[1:]) if a['lanes']>b['lanes']]
    if len(drops)!=1 or drops[0]['speed_mps'] <= 60/3.6:
        raise ValueError('Need a unique lane drop with upstream speed above 60 km/h')
    compile_net(out,path)
    total = demand(out,path,args.seed)
    runs = {}
    for mode in ('realtime','shadow','forecast'):
        runs[mode] = simulate(out,mode,drops[0],args.seed,total,args.gui and mode=='forecast')
    a,b,c = runs.values()
    if a[0]!=b[0] or list(fcd_steps(out/'realtime/fcd.xml')) != list(fcd_steps(out/'shadow/fcd.xml')):
        raise RuntimeError('Shadow run changed vehicle history')
    first = next((i['t'] for i,j in zip(a[1],c[1]) if i['actual_mps']!=j['actual_mps']),None)
    if first and a[0][:first] != c[0][:first]:
        raise RuntimeError('Different states before first action')
    if first:
        from itertools import islice
        if list(islice(fcd_steps(out/'realtime/fcd.xml'), first)) != list(islice(fcd_steps(out/'forecast/fcd.xml'), first)):
            raise RuntimeError('Vehicle histories differ before first action')
        if args.gui and not (out/f'forecast/gui_{first}.png').is_file():
            raise RuntimeError('Missing SUMO-GUI capture')
    dump(out/'summary.json',dict(first_difference=first,edge=drops[0]['id'],shadow_equal=True,
                                 source_sha256=fingerprint(out/'source.osm'),
                                 length_m=sum(e['length'] for e in path),
                                 results={m:r[2] for m,r in runs.items()}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--osm',type=Path,help='Local OSM XML. Default: download the SF example.')
    parser.add_argument('--bbox',default='-122.421,37.767,-122.4074,37.771')
    parser.add_argument('--start',type=int,default=27167768)
    parser.add_argument('--end',type=int,default=1520221792)
    parser.add_argument('--seed',type=int,default=723)
    parser.add_argument('--gui',action='store_true',help='Capture live SUMO-GUI frames in forecast arm')
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    dump(out/'protocol.json',dict(argv=sys.argv,cwd=str(Path.cwd()),url=None if args.osm else URL,
                                  seed=args.seed, trigger=TRIGGER, rates=RATES,
                                  purpose='integration demonstration; synthetic demand',
                                  box=selection(args.bbox),entry=args.start,exit=args.end,
                                  source='© OpenStreetMap contributors, https://openstreetmap.org/copyright'))
    for file in [Path(__file__),HERE.parent/'osm_neighborhood.py',HERE.parent/'osm_roadnet.py']:
        shutil.copyfile(file,out/file.name)
    try:
        run(args,out)
        print((out/'summary.json').read_text())
    except Exception:
        (out/'failure.txt').write_text(traceback.format_exc(),encoding='utf-8')
        raise
    finally:
        dump(out/'sha256.json',{p.relative_to(out).as_posix():fingerprint(p)
                                for p in out.rglob('*') if p.is_file() and p.name!='sha256.json'})


if __name__ == '__main__':
    main()
