"""Matched single-coach comparisons in the native metered ramp fixture."""

import argparse
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path

from engine_client import EngineClient
from roadnet import compile_roadnet, load


ROOT = Path(__file__).resolve().parents[1]


def snapshot(engine):
    state = engine.get_state(limit=1000)
    assert len(state['vehicles']) == state['active_vehicles']
    return state


def run_case(exe, scenario, ids, origin, ordinal, coach, seed, steps, *, probe=False, historical=False):
    main, ramp, outlet = (ids[key] for key in ('west_to_merge','ramp_to_merge','merge_to_east'))
    keys = {main:'main', ramp:'ramp'}
    frames, arrivals, tail_events, overlaps = [], {}, set(), []
    with EngineClient(exe, scenario, seed=seed) as engine:
        receipt = engine.configure_coach_trial(main=main, ramp=ramp, outlet=outlet, target=origin,
                                               ordinal=ordinal, coach=coach, probe=probe)
        engine.set_following('G', 0)
        cross = receipt['cross_id']
        for step in range(1,steps+1):
            engine.step(1)
            state = snapshot(engine)
            if not state.get('units') or state['seed'] != seed or state['step'] != step:
                raise RuntimeError('Trial unit calibration, seed or step mismatch')
            cars = state['vehicles']
            if state['generated_vehicles'] - state['exited_vehicles'] != len(cars):
                raise RuntimeError('Vehicle conservation changed')
            road_pitch, cross_pitch = state['units']['road_cell_m'],state['units']['cross_cell_m']
            lanes = defaultdict(list)
            for v in cars:
                v['key'] = (keys[v['origin_link_id']],v['origin_ordinal'])
                arrivals.setdefault(v['key'], step)
                if v['last_tail_block_step'] >= 0:
                    tail_events.add((v['id'], v['last_tail_block_step'],v['last_tail_leader']))
                key = ('cross',v['cross_lane_id']) if v['in_cross'] else (v['link_id'],v['lane_id'])
                pitch = cross_pitch if v['in_cross'] else road_pitch
                position = (v['cross_cell_id'] if v['in_cross'] else v['cell_id'])*pitch
                lanes[key].append((position,v))
            for lane_key, entries in lanes.items():
                entries.sort(key=lambda entry: entry[0])
                for (rear, follower),(front,leader) in zip(entries,entries[1:]):
                    gap = front-rear-leader['body_length_m']
                    if gap < 2.5-1e-9:
                        raise RuntimeError(f'Body separation at step {step}, lane {lane_key}: {gap}')
                    follower['gap_m'] = gap
                    follower['leader_key'] = leader['key']
                    if lane_key == (outlet,receipt['outlane']) and rear == 0 and leader['tail_in_merge']:
                        raise RuntimeError(f'Premature admission at step {step}')
            # Both connector paths serve one receiving lane. Check entry,
            # not just the final transfer to outlet cell zero.
            if any(v['tail_in_merge'] for v in cars) and any(v['in_cross'] for v in cars):
                overlaps.append(step)
                if not historical:
                    raise RuntimeError(f'Connector occupied during tail clearance at step {step}')
            frames.append({v['key']:v for v in cars})
    subject = (keys[origin],ordinal)
    path = [(step,v[subject]) for step,v in enumerate(frames,1) if subject in v]
    if not path or not any(v['link_id']==outlet for _,v in path):
        raise RuntimeError(f'Selected vehicle never merged: {subject}')
    if any(v['vehicle_type'] != ('coach' if coach else 'car') for _,v in path):
        raise RuntimeError('Native did not apply selected type')
    coach_keys = {key for frame in frames for key,v in frame.items() if v['vehicle_type']=='coach'}
    if coach_keys != ({subject} if coach else set()):
        raise RuntimeError('More than the selected vehicle changed type')
    subject_id = path[0][1]['id']
    admitted = next(step for step,v in path if v['link_id']==outlet)
    first_other = next(((key,step) for step,vehicles in enumerate(frames,1) if step >= admitted
                        for key,v in vehicles.items() if key[0]!=subject[0] and v['link_id']==outlet
                        and (key not in frames[step-2] or frames[step-2][key]['link_id']!=outlet)),None)
    tail_rows = [step for step,v in path if v['tail_in_merge']]
    arrivals_by_origin = {group:[step for key,step in arrivals.items() if key[0]==group]
                          for group in ('main','ramp')}
    blockers = {(v,at) for v,at,leader in tail_events if leader==subject_id}
    id_to_key = {v['id']:key for frame in frames for key,v in frame.items()}
    relevant = {id_to_key[v] for v,_ in blockers}
    relevant.update(key for frame in frames for key,v in frame.items() if v.get('leader_key')==subject)
    opposite_blocks = [
        {'stream':id_to_key[v][0], 'ordinal':id_to_key[v][1], 'vehicle_id':v, 'from_step':at, 'to_step':at+1}
        for v,at in sorted(blockers) if id_to_key[v][0] != subject[0]]
    return {'frames':frames,'arrivals':arrivals_by_origin,'subject':subject,'subject_id':subject_id,
            'overlaps':overlaps,
            'receipt':receipt,'admitted_step':admitted,'tail_window':tail_rows,
            'blocks':sorted(blockers),'opposite_blocks':opposite_blocks,
            'first_other':first_other,'relevant':relevant}


def approach_metrics(run):
    # Follow the next vehicle from the same origin, even after the subject
    # changes link. A missing same-lane leader is not a missing brake sample.
    stream, ordinal = run['subject']
    key = (stream, ordinal + 1)
    approach = []
    for step, vehicles in enumerate(run['frames'], 1):
        v = vehicles.get(key)
        if not v:
            continue
        if v['in_cross'] or v['link_id'] != v['origin_link_id']:
            break
        approach.append((step, v))
    if not approach:
        return None
    brakes = [(a['speed_mps'] - b['speed_mps'], step) for (prev, a), (step, b)
              in zip(approach, approach[1:]) if prev + 1 == step]
    peak, at = max([(0, 0), *brakes], key=lambda sample:sample[0])
    return {'vehicle_id':approach[0][1]['id'], 'ordinal':key[1],
            'last_approach_step':approach[-1][0],
            'merge_wait_s':approach[-1][1]['merge_wait_steps'],
            'stopped_s':sum(v['speed_mps'] == 0 for _,v in approach),
            'min_net_gap_m':min((v['gap_m'] for _,v in approach if 'gap_m' in v), default=None),
            'max_braking_mps2':peak, 'peak_step':at or None}


def summarize(run, compared):
    subject, frames = run['subject'], run['frames']
    passage = [v for frame in frames if (v:=frame.get(subject)) is not None]
    samples, previous = [], {}
    seen = set()
    for step,vehicles in enumerate(frames,1):
        for key in sorted(compared | {subject, (subject[0], subject[1] + 1)}):
            car = vehicles.get(key)
            if not car:
                continue
            old = previous.get(key)
            # Transition speed changes are not road braking observations.
            braking = None
            if old and old[0]==step-1 and not car['in_cross'] and not old[1]['in_cross'] and old[1]['link_id']==car['link_id']:
                braking = max(0,old[1]['speed_mps']-car['speed_mps'])
            previous[key] = step,car
            row = {'step':step,'stream':key[0],'ordinal':key[1],'id':car['id'],'type':car['vehicle_type'],
                   'link':car['link_id'],'cell':car['cell_id'],'in_cross':car['in_cross'],'speed_mps':car['speed_mps'],
                   'braking_mps2':braking,'net_gap_m':car.get('gap_m'),
                   'following_subject':car.get('leader_key')==subject,
                   'tail_in_merge':car['tail_in_merge'],'merge_wait_steps':car['merge_wait_steps']}
            if run['admitted_step']-15 <= step <= run['admitted_step']+25:
                samples.append(row)
                seen.add(key)
    followers = [row for row in samples if row['following_subject']]
    # Both runs use the same identified vehicles, but only evaluate braking
    # when that vehicle is actually following the selected subject.
    follower_braking = [row['braking_mps2'] for row in followers if row['braking_mps2'] is not None]
    follower_gaps = [row['net_gap_m'] for row in followers if row['net_gap_m'] is not None]
    first_other = None
    if run['first_other']:
        key,step = run['first_other']
        first_other = {'stream':key[0], 'ordinal':key[1], 'admitted_step':step,
                       'merge_wait_s':frames[step-1][key]['merge_wait_steps']}
    return {'subject_id':run['subject_id'],'subject_admitted_step':run['admitted_step'],
            'direct_follower_approach':approach_metrics(run),
            'connector_tail_overlap_steps':run['overlaps'],
            'exited_vehicles':sum(map(len,run['arrivals'].values())) - len(frames[-1]),
            'fleet_min_net_gap_m':min((v['gap_m'] for f in frames for v in f.values() if 'gap_m' in v), default=None),
            'fleet_max_road_braking_mps2':max((max(0, a['speed_mps'] - b['speed_mps'])
                for left,right in zip(frames, frames[1:]) for k,a in left.items()
                if (b:=right.get(k)) and not a['in_cross'] and not b['in_cross']
                and a['link_id']==b['link_id']), default=None),
            'subject_merge_wait_s':max(v['merge_wait_steps'] for v in passage),
            'tail_window_steps':run['tail_window'],'tail_blocks_by_subject':len(run['blocks']),
            'blocked_vehicle_steps':run['blocks'],
            'cross_stream_tail_blocks':run['opposite_blocks'],
            'first_opposite_merge_after_subject':first_other,
            'follower_min_net_gap_m':min(follower_gaps,default=None),
            'follower_max_braking_mps2':max(follower_braking,default=None),
            'ramp_merge_wait_s':{f'ramp {key[1]}':max(v['merge_wait_steps'] for frame in frames if (v:=frame.get(key)))
                                 for key in sorted(seen) if key[0]=='ramp'}},samples


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', required=True,type=Path)
    parser.add_argument('--output', required=True,type=Path)
    parser.add_argument('--baseline-exe',type=Path,
                        help='Run the same metered trials on an earlier binary and report historical conflicts')
    parser.add_argument('--seed',default=723,type=int)
    parser.add_argument('--steps',default=240,type=int)
    parser.add_argument('--ramp-ordinal',default=1,type=int)
    parser.add_argument('--main-ordinal',default=1,type=int)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    fixture=ROOT/'tests/roadnet/ramp.json'
    scenario=compile_roadnet(load(fixture),args.output/'scenario')
    ids=json.loads((scenario/'manifest.json').read_text())['edge_ids']
    report={'seed':args.seed,'steps':args.steps,'demand_vpm':{'main':16,'ramp':8},
            'fixture_sha256':hashlib.sha256(fixture.read_bytes()).hexdigest(),
            'engine_sha256':hashlib.sha256(args.exe.read_bytes()).hexdigest(),'cases':{}}
    rows, history = [], []
    if args.baseline_exe:
        report['baseline_sha256'] = hashlib.sha256(args.baseline_exe.read_bytes()).hexdigest()
    for name,key,ordinal in (('ramp','ramp_to_merge',args.ramp_ordinal),('main','west_to_merge',args.main_ordinal)):
        base=run_case(args.exe,scenario,ids,ids[key],ordinal,False,args.seed,args.steps)
        coach=run_case(args.exe,scenario,ids,ids[key],ordinal,True,args.seed,args.steps)
        matching=base['relevant'] | coach['relevant']
        grp={'selected_ordinal':ordinal,'outlet_lane':base['receipt']['outlane'],
             'identical_admission_schedule':base['arrivals']==coach['arrivals'],
             'admission_steps':base['arrivals'],
             'actual_admission_counts':{label:{k:len(v) for k,v in run['arrivals'].items()}
                                        for label,run in (('car',base),('coach',coach))}}
        for label,run in (('car',base),('coach',coach)):
            grp[label], samples=summarize(run,matching)
            if args.baseline_exe:
                old = run_case(args.baseline_exe, scenario, ids, ids[key], ordinal, label=='coach',
                               args.seed, args.steps, historical=True)
                if old['arrivals'] != run['arrivals']:
                    raise RuntimeError(f'Admission schedules differ for {name} {label}')
                summary, trace = summarize(old, matching | old['relevant'])
                grp.setdefault('baseline', {})[label] = summary
                history.extend({'case':name,'variant':label,**row} for row in trace)
            rows.extend({'case':name,'variant':label,**row} for row in samples)
        report['cases'][name]=grp
    probes = {}
    for name,key in (('ramp','ramp_to_merge'),('main','west_to_merge')):
        origin = ids[key]
        for ordinal in range(1,13):
            candidate=run_case(args.exe,scenario,ids,origin,ordinal,True,args.seed,args.steps,probe=True)
            if candidate['opposite_blocks']:
                baseline=run_case(args.exe,scenario,ids,origin,ordinal,False,args.seed,args.steps,probe=True)
                matched=baseline['relevant'] | candidate['relevant']
                probes[name]={'selected_ordinal':ordinal}
                for label,run in (('car',baseline),('coach',candidate)):
                    probes[name][label],samples=summarize(run,matched)
                    rows.extend({'case':f'{name}_contention_probe','variant':label,**row} for row in samples)
                break
        if name not in probes:
            raise RuntimeError(f'No observed cross-stream tail contention for {name}')
    report['contention_probes'] = {'signals':'test-only approach greens; not used in the formal metered A/B',
                                   'cases':probes}
    (args.output/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    with (args.output/'trace.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.DictWriter(stream,fieldnames=rows[0]);writer.writeheader();writer.writerows(rows)
    if history:
        with (args.output/'baseline-trace.csv').open('w',newline='',encoding='utf-8-sig') as stream:
            writer=csv.DictWriter(stream,fieldnames=history[0]);writer.writeheader();writer.writerows(history)
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
