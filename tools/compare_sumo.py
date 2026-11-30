"""Compare the one-link fixture with SUMO using matched vehicle entry times."""

import argparse
import json
from pathlib import Path
import shutil
from statistics import mean
import subprocess
import xml.etree.ElementTree as ET

from engine_client import EngineClient
from roadnet import compile_roadnet, load
from sandbox_server import ROOT


def write_xml(path, root):
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)


def compare(exe, sumo, netconvert, directory, seed, steps):
    reference = load(ROOT / 'tests/roadnet/basic.json')
    scenario = compile_roadnet(reference, directory / 'engine')
    departures, durations = {}, {}
    active = set()
    with EngineClient(exe, scenario, seed=seed) as engine:
        for tick in range(1, steps + 1):
            engine.step()
            state = engine.get_state(limit=1000)
            current = {car['id'] for car in state['vehicles']}
            departures.update((vehicle, tick - 1) for vehicle in current - active)
            durations.update((str(vehicle), tick - departures[vehicle]) for vehicle in active - current)
            active = current
        if len(departures) != state['generated_vehicles'] or len(durations) != state['exited_vehicles']:
            raise RuntimeError('Engine counts do not match per-step travel observations')
    distance = reference['edges'][0]['length_m']
    speed = reference['edges'][0]['speed_mps']
    nodes, edges, routes = ET.Element('nodes'), ET.Element('edges'), ET.Element('routes')
    ET.SubElement(nodes, 'node', id='west', x='0', y='0')
    ET.SubElement(nodes, 'node', id='east', x=str(distance), y='0')
    ET.SubElement(edges, 'edge', {'id':'eastbound', 'from':'west', 'to':'east', 'numLanes':'1', 'speed':str(speed)})
    ET.SubElement(routes, 'vType', id='benchmark', accel='1.7', decel='3', length='7', minGap='2', sigma='0', speedFactor='1')
    ET.SubElement(routes, 'route', id='straight', edges='eastbound')
    for vehicle, tick in sorted(departures.items(), key=lambda item:(item[1], item[0])):
        ET.SubElement(routes, 'vehicle', id=str(vehicle), route='straight', depart=str(tick), type='benchmark', departSpeed='max')
    for name, tree in [('nodes.xml', nodes), ('edges.xml', edges), ('routes.xml', routes)]:
        write_xml(directory / name, tree)
    subprocess.run([netconvert, '--node-files', 'nodes.xml', '--edge-files', 'edges.xml', '--output-file', 'net.xml'],
                   cwd=directory, check=True, timeout=60)
    subprocess.run([sumo, '--net-file', 'net.xml', '--route-files', 'routes.xml', '--seed', str(seed), '--end', str(steps),
                    '--time-to-teleport', '-1', '--tripinfo-output', 'trips.xml'], cwd=directory, check=True, timeout=120)
    trips = {trip.attrib['id']: float(trip.attrib['duration']) for trip in ET.parse(directory / 'trips.xml').findall('tripinfo')}
    common = sorted(durations.keys() & trips.keys())
    return {'status':'measured', 'steps':steps, 'seed':seed,
            'sumo_version':subprocess.check_output([sumo, '--version'], text=True, timeout=10).splitlines()[0],
            'engine_generated_and_planned_sumo_entries':len(departures), 'engine_arrivals':len(durations),
            'sumo_arrivals':len(trips), 'matched_arrivals':len(common),
            'matched_duration_mae_steps': mean(abs(durations[vehicle] - trips[vehicle]) for vehicle in common) if common else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=ROOT / 'build/x64/Release/SimulationEngine.exe')
    parser.add_argument('--sumo-bin', type=Path)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/verification/sumo-comparison.json')
    parser.add_argument('--seed', type=int, default=723)
    parser.add_argument('--steps', type=int, default=300)
    args = parser.parse_args()
    if not 1 <= args.seed <= 0x7fffffff or not 60 <= args.steps <= 10000:
        parser.error('Use a positive signed 32-bit seed and 60..10000 steps')
    folder = args.sumo_bin.resolve() if args.sumo_bin else None
    tools = {name: shutil.which(str(folder / f'{name}.exe') if folder else name) for name in ('sumo', 'netconvert')}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if all(tools.values()):
        work = args.output.parent / 'sumo-work'
        work.mkdir(exist_ok=True)
        result = compare(args.exe, tools['sumo'], tools['netconvert'], work, args.seed, args.steps)
    else:
        result = {'status':'unavailable', 'missing':[name for name, location in tools.items() if not location]}
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result))
    return 0 if result['status'] == 'measured' else 2


if __name__ == '__main__':
    raise SystemExit(main())
