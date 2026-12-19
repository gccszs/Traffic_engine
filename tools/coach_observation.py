"""Derive coach trial observations at native step boundaries, before sampling."""

from collections import defaultdict


class CoachObservation:
    def __init__(self):
        self.previous_step = None
        self.previous = {}
        self.tail_clear_step = None
        self.subject_seen = False

    def update(self, state):
        step = state['step']
        cars = state['vehicles']
        consecutive = self.previous_step is not None and step == self.previous_step + 1
        units = state['units']
        lanes = defaultdict(list)
        for v in cars:
            v['net_gap_m'] = v['leader_id'] = v['braking_mps2'] = None
            v['merge_wait_now'] = False
            v['merge_blocking_vehicle_id'] = None
            if v['in_cross']:
                key = ('cross', v['cross_id'], v['cross_lane_id'])
                front = v['cross_cell_id'] * units['cross_cell_m']
            else:
                key = ('road', v['link_id'], v['lane_id'])
                front = v['cell_id'] * units['road_cell_m']
            lanes[key].append((front, v))

        for entries in lanes.values():
            entries.sort(key=lambda item:item[0])
            for (rear, follower), (front, leader) in zip(entries, entries[1:]):
                follower['leader_id'] = leader['id']
                follower['net_gap_m'] = round(front - rear - leader['body_length_m'], 3)

        waiting = []
        by_id = {}
        for v in cars:
            ident = v['id']
            by_id[ident] = v
            old = self.previous.get(ident) if consecutive else None
            if old:
                if not v['in_cross'] and not old['in_cross'] and v['link_id'] == old['link_id']:
                    v['braking_mps2'] = round(max(0.0, old['speed_mps']-v['speed_mps']) / units['step_seconds'], 3)
                v['merge_wait_now'] = v['merge_wait_steps'] > old['merge_wait_steps']
                if v['merge_wait_now']:
                    if v['tail_block_steps'] > old['tail_block_steps']:
                        v['merge_blocking_vehicle_id'] = v['last_tail_leader']
                    waiting.append({'id':ident, 'origin_link_id':v['origin_link_id'],
                                    'blocker_id':v['merge_blocking_vehicle_id'],
                                    'total_steps':v['merge_wait_steps'],
                                    'net_gap_m':v['net_gap_m'], 'braking_mps2':v['braking_mps2']})

        subject_id = state['trial_vehicle_id']
        subject = by_id.get(subject_id)
        old_subject = self.previous.get(subject_id)
        if subject:
            self.subject_seen = True
            if consecutive and old_subject and old_subject['tail_in_merge'] and not subject['tail_in_merge']:
                self.tail_clear_step = step
        phase = ('exited' if self.subject_seen else 'not_arrived') if not subject else (
            'tail_occupies' if subject['tail_in_merge'] else 'cleared' if self.tail_clear_step is not None
            else 'inside' if subject['in_cross'] else 'approach')
        state['coach_merge'] = {'subject_id':subject_id, 'tail_state':phase, 'tail_clear_step':self.tail_clear_step,
                                'waiting':waiting}
        self.previous_step = step
        self.previous = by_id
