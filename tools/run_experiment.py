"""Measure real local simulation and compare control policies with matched seeded scenarios."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
from statistics import median
from time import perf_counter

from regional_control import STRATEGIES
from sandbox_server import ROOT, Sandbox


def timings(milliseconds):
    ordered = sorted(milliseconds)
    return {'p50_ms': round(median(ordered), 3),
            'p95_ms': round(ordered[math.ceil(len(ordered) * .95) - 1], 3)}


def vehicle_cells(vehicles):
    return {(car['in_cross'], car['cross_id'], car['cross_lane_id'], car['cross_cell_id'])
            if car['in_cross'] else (False, car['link_id'], car['lane_id'], car['cell_id']) for car in vehicles}


def run(exe, data_dir, scenario, policy, seed, steps, replay=None):
    sandbox = Sandbox(exe, data_dir=data_dir)
    try:
        sandbox.command({'action': 'load', 'scenario': scenario, 'seed': seed})
        sandbox.command({'action': 'policy', 'policy': policy})
        latencies = []
        signal_requests = set()
        peak_queue = 0
        for index in range(steps):
            started = perf_counter()
            frame = sandbox.command({'action': 'step', 'count': 1})
            latencies.append((perf_counter() - started) * 1000)
            vehicles = frame['state']['vehicles']
            if frame['metrics']['conservation_gap'] or len(vehicle_cells(vehicles)) != len(vehicles):
                raise RuntimeError(f'{scenario}/{policy}: invalid occupancy at step {index + 1}')
            if any(not math.isfinite(car.get(axis, math.nan)) for car in vehicles for axis in ('x', 'y')):
                raise RuntimeError(f'{scenario}/{policy}: invalid coordinates at step {index + 1}')
            peak_queue = max(peak_queue, frame['metrics']['approach_queue'])
            signal_requests.update(event['id'] for event in frame['events'] if event['action'] == 'policy_phase')
        if replay:
            Path(replay).write_text(sandbox.replay(), encoding='utf-8')
        control = []
        for index in range(25):
            started = perf_counter()
            sandbox.command({'action': 'model', 'model': 'D' if index % 2 else 'G'})
            control.append((perf_counter() - started) * 1000)
        return {'steps': steps, 'seed': seed, 'scenario': scenario, 'policy': policy,
                'speed_factor_steps_per_second': round(steps * 1000 / sum(latencies), 2),
                'step_and_snapshot': timings(latencies), 'model_command_round_trip': timings(control),
                'signal_requests': len(signal_requests), 'peak_approach_queue': peak_queue,
                'final_metrics': frame['metrics'], 'active_vehicles': frame['state']['active_vehicles']}
    finally:
        sandbox.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=ROOT / 'build/x64/Release/SimulationEngine.exe')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/verification/experiment.json')
    parser.add_argument('--scenario', choices=('straight', 'junction', 'corridor', 'ramp', 'mixed'), default='corridor')
    parser.add_argument('--seed', type=int, default=723)
    parser.add_argument('--steps', type=int, default=600)
    parser.add_argument('--replay', type=Path)
    args = parser.parse_args()
    if not 1 <= args.steps <= 10000:
        parser.error('--steps must be 1..10000')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    strategies = STRATEGIES if args.scenario != 'straight' else ('fixed',)
    results = []
    for policy in strategies:
        replay = args.replay if policy == 'fixed' else None
        record = run(args.exe, args.output.parent / 'experiment-work', args.scenario, policy, args.seed, args.steps, replay)
        print(f'{policy}: exited={record["final_metrics"]["exited"]}, peak queue={record["peak_approach_queue"]}', flush=True)
        results.append(record)
    args.output.write_text(json.dumps({'scope': 'single-host stdio and in-process sandbox',
                                      'platform': platform.platform(),
                                      'exe_sha256': hashlib.sha256(args.exe.read_bytes()).hexdigest(),
                                      'results': results}, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
