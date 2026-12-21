"""Run matched-seed traffic experiments through the sandbox's native stdio engine."""

import argparse
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from run_experiment import vehicle_cells
from sandbox_server import ROOT, Sandbox


EXPERIMENTS = {
    'corridor': ('corridor', ({'policy': 'fixed'}, {'policy': 'pressure'})),
    'lane-change': ('corridor', ({'lane_model':'A'}, {'lane_model':'M'})),
    'following': ('straight', ({'model': 'G'}, {'model': 'D'})),
    'following-constrained': ('corridor', ({'model': 'G'}, {'model': 'D'})),
    'ramp': ('ramp', ({'policy': 'fixed'}, {'policy': 'pressure'})),
    'mixed': ('mixed', ({'policy': 'fixed'}, {'policy': 'pressure'})),
    'entrance-demand': ('straight', ({'demand': (0, 12)}, {'demand': (0, 36)})),
}


def input_hashes(exe, experiments):
    paths = {str(exe.resolve()): exe}
    for name in experiments:
        scenario, _ = EXPERIMENTS[name]
        if scenario == 'straight':
            names = ('tests/scenarios/basic/road.xml', 'tests/scenarios/basic/od.xml')
        else:
            names = (f'tests/roadnet/{scenario}.json',)
        paths.update({name: ROOT / name for name in names})
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}


def validate_frame(frame, step, seed, model, previous):
    state = frame['state']
    vehicles = state['vehicles']
    metrics = frame['metrics']
    if (state['step'], state['seed'], state['following_model']) != (step, seed, model):
        raise RuntimeError('Engine step, seed, or effective following model differs from experiment plan')
    if not state['paused'] or not state['at_step_boundary']:
        raise RuntimeError('Engine snapshot is outside a paused step boundary')
    if (metrics['conservation_gap'] or len(vehicles) != state['active_vehicles']
            or len(vehicle_cells(vehicles)) != len(vehicles)
            or len({car['id'] for car in vehicles}) != len(vehicles)):
        raise RuntimeError('Vehicle conservation, occupancy or identity check failed')
    if any(not math.isfinite(car[field]) for car in vehicles for field in ('x', 'y', 'speed')):
        raise RuntimeError('Non-finite vehicle position or speed')
    if any(metrics[field] < previous[field] for field in ('generated', 'exited', 'stopped_vehicle_steps')):
        raise RuntimeError('A cumulative traffic counter decreased')


def run_case(exe, data_dir, *, scenario, seed, steps, model='G', lane_model='A', policy='fixed', demand=None):
    if type(steps) is not int or not 1 <= steps <= 10000:
        raise ValueError('steps must be an integer from 1 to 10000')

    Path(data_dir).mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='case-', dir=data_dir) as work, closing(Sandbox(exe, data_dir=work)) as sandbox:
        sandbox.command({'action': 'load', 'scenario': scenario, 'seed': seed})
        frame = sandbox.command({'action': 'policy', 'policy': policy})
        if frame['policy'] != policy:
            raise RuntimeError('Sandbox policy differs from experiment plan')
        frame = sandbox.command({'action': 'model', 'model': model})
        receipt = frame['events'][-1]['receipt']
        if (receipt['model'], receipt['effective_step']) != (model, 0):
            raise RuntimeError('Engine model receipt differs from experiment plan')
        receipts = [receipt]
        frame = sandbox.command({'action':'lane_model','model':lane_model,'run_id':frame['run_id']})
        if frame['state']['lane_change_model']!=lane_model:
            raise RuntimeError('Engine lane change model differs from experiment plan')
        receipts.append(frame['events'][-1]['receipt'])

        validate_frame(frame, 0, seed, model, frame['metrics'])
        trace = hashlib.sha256()
        peak_queue = 0
        peak_active = 0
        speed_sum = 0.0
        vehicle_steps = 0
        phase_requests = 0
        phase_holds = 0
        last_event_id = frame['events'][-1]['id']
        for step in range(1, steps + 1):
            previous = frame['metrics']
            frame = sandbox.command({'action': 'step', 'count': 1})
            try:
                validate_frame(frame, step, seed, model, previous)
            except RuntimeError as error:
                raise RuntimeError(f'{scenario}: seed={seed}, model={model}, policy={policy}, step={step}: {error}') from error
            # Change demand at step 1 to exercise an in-run edit.
            if step == 1 and demand is not None:
                link_id, rate = demand
                frame = sandbox.command({'action': 'demand', 'link_id': link_id,
                                         'vehicles_per_minute': rate, 'expected_step': step})
                receipt = frame['events'][-1]['receipt']
                if (receipt['link_id'], receipt['vehicles_per_minute'], receipt['effective_step']) != (link_id, rate, step):
                    raise RuntimeError('Engine demand receipt differs from experiment plan')
                receipts.append(receipt)
            state = frame['state']
            vehicles = sorted(state['vehicles'], key=lambda car: car['id'])
            trace.update(json.dumps([step, vehicles, frame['signals']], sort_keys=True, allow_nan=False).encode('utf-8'))
            peak_queue = max(peak_queue, frame['metrics']['approach_queue'])
            peak_active = max(peak_active, state['active_vehicles'])
            vehicle_steps += state['active_vehicles']
            speed_sum += sum(car['speed'] for car in vehicles)
            delta = sandbox.event_delta(last_event_id)
            if delta['reset']:
                raise RuntimeError(f'{scenario}: event history overrun at step {step}')
            phase_requests += sum(event['action'] == 'policy_phase' for event in delta['events'])
            phase_holds += sum(event['action'] == 'policy_hold' for event in delta['events'])
            last_event_id = delta['events'][-1]['id']

        return {'scenario': scenario, 'seed': seed, 'steps': steps, 'model': model,
                'lane_model':lane_model, 'policy': policy, 'configuration_receipts': receipts, 'trajectory_sha256': trace.hexdigest(),
                'vehicle_steps': vehicle_steps, 'peak_active_vehicles': peak_active,
                'peak_approach_queue': peak_queue, 'phase_requests': phase_requests, 'phase_holds': phase_holds,
                'mean_speed_vehicle_step_weighted': speed_sum / vehicle_steps if vehicle_steps else None,
                'final_metrics': frame['metrics']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=ROOT / 'build/x64/Release/SimulationEngine.exe')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/verification/rebuild-experiments.json')
    parser.add_argument('--experiments', choices=EXPERIMENTS, nargs='+', default=list(EXPERIMENTS))
    parser.add_argument('--seeds', type=int, nargs='+', default=[723, 17])
    parser.add_argument('--steps', type=int, default=200)
    args = parser.parse_args()
    if not 1 <= args.steps <= 10000:
        parser.error('--steps must be 1..10000')
    if not args.exe.is_file():
        parser.error(f'Engine executable not found: {args.exe}')
    if any(not 0 <= seed <= 0xffffffff for seed in args.seeds):
        parser.error('--seeds must be unsigned 32-bit integers')
    if len(set(args.experiments)) != len(args.experiments) or len(set(args.seeds)) != len(args.seeds):
        parser.error('--experiments and --seeds cannot contain duplicate entries')

    args.output.parent.mkdir(parents=True, exist_ok=True)
    hashes = input_hashes(args.exe, args.experiments)
    results = []
    with TemporaryDirectory(prefix='rebuild-experiments-', dir=args.output.parent) as work:
        for key in args.experiments:
            scenario, variants = EXPERIMENTS[key]
            for seed in args.seeds:
                for variant in variants:
                    record = run_case(args.exe, Path(work), scenario=scenario, seed=seed, steps=args.steps, **variant)
                    results.append({'experiment': key, 'variant': variant, **record})
                    print(f'{key} seed={seed} {variant}: exited={record["final_metrics"]["exited"]}, '
                          f'peak queue={record["peak_approach_queue"]}', flush=True)
        if input_hashes(args.exe, args.experiments) != hashes:
            raise RuntimeError('Engine executable or scenario inputs changed during the experiments')
        report = {'scope': 'native stdio smoke tests with bundled synthetic networks',
                  'engine_sha256': hashes.pop(str(args.exe.resolve())), 'scenario_input_sha256': hashes,
                  'results': results}
        staged_report = Path(work) / 'report.json'
        staged_report.write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf-8')
        staged_report.replace(args.output)


if __name__ == '__main__':
    main()
