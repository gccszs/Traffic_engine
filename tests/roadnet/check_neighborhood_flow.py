"""Long-run acceptance for compiled neighborhood jobs (see issue #31)."""

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
from engine_client import EngineClient
from signal_programs import parse_programs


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


def initialize(engine, args):
    state = engine.get_state(initialize=True)
    if state['following_model'] != args.models[0]:
        engine.set_following(args.models[0], 0)
    if state['lane_change_model'] != args.models[1]:
        engine.set_lane_change(args.models[1], 0)
    # The second-by-second replay must use exactly the original timing plan.
    if getattr(args, 'signal_program', None) is not None:
        engine.set_programs(parse_programs(args.signal_program, engine.get_signals()['signals']))


def close_entries(engine, state):
    for origin in state['editable_origins']:
        engine.set_demand(origin['link_id'], 0, state['step'])


def observe(engine, state, ages, interval):
    stopped = {}
    longest = None
    for car, cell in snapshot(engine, state):
        if car['speed'] != 0:
            continue
        key = car['id'], cell
        age = stopped[key] = ages.get(key, -interval) + interval
        if longest is None or age > longest['seconds']:
            longest = {k: car[k] for k in ('id', 'destination_link_id', 'junction_wait',
                       'receiving_link_id', 'blocking_vehicle_id') if k in car}
            longest.update(cell=cell, seconds=age, since=state['step']-age, step=state['step'])
    return stopped, longest


def replay_stops(path, args, windows, end):
    """Replay suspect intervals at one-second resolution with the same demand cutoff."""
    cutoff = args.hours * 3600
    with EngineClient(args.exe, path, timeout=120, seed=args.seed) as engine:
        initialize(engine, args)
        step = 0
        for start, stop in windows:
            ages = {}
            while step < min(stop, end):
                count = min(10000, start-step) if step < start else 1
                if step < cutoff:
                    count = min(count, cutoff-step)
                state = engine.step(count)
                step += count
                if step == cutoff:
                    close_entries(engine, state)
                if step >= start:
                    ages, peak = observe(engine, state, ages, 1)
                    if peak and peak['seconds'] > args.max_stop_seconds:
                        return peak


def check(path, args):
    manifest = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
    exits = {manifest['edge_ids'][key] for targets in manifest['destinations'].values()
             for key in (targets if isinstance(targets, list) else [targets])}
    same = {manifest['edge_ids'][src] for src, dst in manifest['destinations'].items()
            if dst == src or dst == [src]}
    ages, windows = {}, []
    peak = None
    cutoff = args.hours * 3600
    with EngineClient(args.exe, path, timeout=120, seed=args.seed) as engine:
        initialize(engine, args)
        for step in range(60, cutoff + args.drain_minutes * 60 + 1, 60):
            state = engine.step(60)
            assert state['step'] == step
            ages, sample = observe(engine, state, ages, 60)
            if sample and (not peak or sample['seconds'] > peak['seconds']):
                peak = sample
            # A stop can start and end between samples. Include both margins
            # and combine overlapping windows before the deterministic replay.
            if sample and args.max_stop_seconds and sample['seconds'] + 120 > args.max_stop_seconds:
                start = max(1, sample['since'] - 60)
                if windows and windows[-1][1] >= start:
                    windows[-1][0] = min(windows[-1][0], start)
                    windows[-1][1] = step + 60
                else:
                    windows.append([start, step+60])
            if step == cutoff:
                generated, exited = state['generated_vehicles'], state['exited_vehicles']
                origins = state.get('generated_by_link', {})
                close_entries(engine, state)
            if step >= cutoff:
                assert state['generated_vehicles'] == generated
                if not state['active_vehicles']:
                    break
        remaining = [dict(id=v['id'], cell=c) for v, c in snapshot(engine, state)][:10]

    hits = {int(k): n for k, n in state['exits_by_link'].items() if n}
    isolated = sum(hits.get(k, 0) for k in same)
    report = dict(job=path.name, seed=args.seed, models=args.models, hours=args.hours,
                  generated=generated, exited=exited, final_exited=state['exited_vehicles'],
                  generated_by_link=origins, exits_by_link=hits,
                  same_link_exits=isolated, through_exits=state['exited_vehicles']-isolated,
                  drain_seconds=step-cutoff, residual=state['active_vehicles'], remaining=remaining,
                  max_sampled_stop_seconds=peak['seconds'] if peak else 0, slowest=peak,
                  served_exits=len(hits), unserved_exits=sorted(exits - hits.keys()),
                  unexpected_exits=sorted(hits.keys() - exits), failures=[])
    if remaining:
        report['failures'].append('drain_timeout')
    if set(hits) - exits or (args.require_all_exits and set(hits) != exits):
        report['failures'].append('exit_coverage')
    if windows:
        report['confirmed_stop'] = replay_stops(path, args, windows, step)
        if report['confirmed_stop']:
            report['failures'].append('stationary_vehicle')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jobs', type=Path, nargs='+')
    parser.add_argument('--exe', type=Path, default=os.environ.get(
        'SIMENGPI_TEST_EXE', ROOT / 'build/x64/Release/SimulationEngine.exe'))
    parser.add_argument('--seed', type=int, default=723)
    parser.add_argument('--hours', type=int, default=6)
    parser.add_argument('--drain-minutes', type=int, default=120)
    parser.add_argument('--models', default='GA', help='following and lane-change codes, e.g. DE')
    parser.add_argument('--signal-program', type=Path, help='CSV or JSON movement plan for this network')
    parser.add_argument('--require-all-exits', action='store_true')
    parser.add_argument('--max-stop-seconds', type=int, default=600,
                        help='fail after a confirmed continuous stop (>=60, or 0 to disable)')
    options = parser.parse_args()
    if options.signal_program is not None:
        if len(options.jobs) != 1:
            parser.error('Signal program road IDs belong to a single job')
        options.signal_program = options.signal_program.read_text(encoding='utf-8-sig')
    if options.max_stop_seconds and options.max_stop_seconds < 60:
        parser.error('Stop limit must be zero or at least 60 seconds')
    if options.hours < 1 or options.drain_minutes < 1 or len(options.models) != 2:
        parser.error('Specify positive durations and two model codes')
    failed = False
    for job in options.jobs:
        try:
            report = check(job.resolve(), options)
        except Exception as error:
            report = dict(job=job.name, failures=[repr(error)])
        print(json.dumps(report), flush=True)
        failed |= bool(report['failures'])
    sys.exit(int(failed))
