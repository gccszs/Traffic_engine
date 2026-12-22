"""Long-run acceptance for compiled neighborhood jobs (see issue #31)."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient


def snapshot(engine, state):
    cars = list(state['vehicles'])
    while len(cars) < state['active_vehicles']:
        page = engine.get_state(offset=len(cars), limit=1000)['vehicles']
        assert page, state['step']
        cars.extend(page)
    count = state['active_vehicles']
    assert len(cars) == len({v['id'] for v in cars}) == count
    assert count + state['exited_vehicles'] == state['generated_vehicles']
    assert sum(state['exits_by_link'].values()) == state['exited_vehicles']
    cells = [(v['in_cross'], v['cross_id'], v['cross_lane_id'], v['cross_cell_id'])
             if v['in_cross'] else (False, v['link_id'], v['lane_id'], v['cell_id']) for v in cars]
    assert len(set(cells)) == count, state['step']
    return zip(cars, cells)


def check(path, args):
    manifest = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
    exits = {manifest['edge_ids'][key] for targets in manifest['destinations'].values()
             for key in (targets if isinstance(targets, list) else [targets])}
    ages = {}
    peak = 0
    with EngineClient(args.exe, path, timeout=120, seed=args.seed) as engine:
        state = engine.get_state(initialize=True)
        engine.set_following(args.models[0], 0)
        engine.set_lane_change(args.models[1], 0)
        for minute in range(1, args.hours * 60 + 1):
            state = engine.step(60)
            assert state['step'] == minute * 60
            stopped = {}
            for car, cell in snapshot(engine, state):
                if car['speed'] == 0:
                    key = car['id'], cell
                    stopped[key] = ages.get(key, -60) + 60
            ages = stopped
            peak = max(peak, max(ages.values(), default=0))

        generated, exited = state['generated_vehicles'], state['exited_vehicles']
        for origin in state['editable_origins']:
            engine.set_demand(origin['link_id'], 0, state['step'])
        for delay in range(60, args.drain_minutes * 60 + 1, 60):
            state = engine.step(60)
            snapshot(engine, state)
            assert state['generated_vehicles'] == generated
            if not state['active_vehicles']:
                break
        assert state['exited_vehicles'] == generated, (path, state['active_vehicles'])

    hits = {int(k): n for k, n in state['exits_by_link'].items() if n}
    print(json.dumps(dict(job=path.name, seed=args.seed, hours=args.hours, generated=generated,
                          exited=exited, drain_seconds=delay, max_sampled_stop_seconds=peak,
                          served_exits=len(hits), unserved_exits=sorted(exits - hits.keys()))))
    if args.require_all_exits:
        assert set(hits) == exits, (hits.keys() ^ exits)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jobs', type=Path, nargs='+')
    parser.add_argument('--exe', type=Path, default=os.environ.get(
        'SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
    parser.add_argument('--seed', type=int, default=723)
    parser.add_argument('--hours', type=int, default=6)
    parser.add_argument('--drain-minutes', type=int, default=120)
    parser.add_argument('--models', default='GA', help='following and lane-change codes, e.g. DE')
    parser.add_argument('--require-all-exits', action='store_true')
    options = parser.parse_args()
    if options.hours < 1 or options.drain_minutes < 1 or len(options.models) != 2:
        parser.error('Specify positive durations and two model codes')
    for job in options.jobs:
        check(job.resolve(), options)
