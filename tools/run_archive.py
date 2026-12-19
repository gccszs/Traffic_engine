"""Disk-backed snapshots for the current sandbox session, separate from replay."""

import json
import sqlite3
from tempfile import TemporaryDirectory
import zlib
from traffic_metrics import QUEUE_CELLS


TRACE_FIELDS = {
    'vehicle': ('step', 'id', 'lifecycle', 'link_id', 'lane_id', 'cell_id', 'in_cross', 'cross_id',
                'cross_lane_id', 'cross_cell_id', 'x', 'y', 'speed', 'speed_mps', 'destination_link_id',
                'display_vehicle_type', 'vehicle_type', 'body_length_m', 'origin_link_id', 'origin_ordinal',
                'tail_in_merge', 'merge_wait_steps', 'merge_wait_now', 'merge_blocking_vehicle_id',
                'leader_id', 'net_gap_m', 'braking_mps2'),
    'road': ('step', 'link_id', 'active_vehicles', 'stationary', 'approach_queue', 'mean_speed_mps'),
    'network': ('step', 'active_vehicles', 'generated', 'exited', 'stationary', 'approach_queue',
                'mean_speed_mps', 'exit_rate_per_minute', 'stopped_vehicle_steps', 'conservation_gap'),
}


class RunArchive:
    def __init__(self, parent):
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = TemporaryDirectory(dir=parent, prefix='observation-trace-')
        self.path = self.temp.name + '/frames.sqlite3'
        self.writer = sqlite3.connect(self.path, check_same_thread=False)
        self.writer.executescript('PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;'
                                  'CREATE TABLE frames(run INTEGER, step INTEGER, data BLOB, PRIMARY KEY(run,step));')

    def begin(self):
        with self.writer:
            self.writer.execute('DELETE FROM frames')

    def put(self, run, state, metrics):
        data = zlib.compress(json.dumps({
            'vehicles': state['vehicles'], 'metrics': metrics, 'active_vehicles': state['active_vehicles'],
        }, separators=(',', ':'), allow_nan=False).encode(), level=1)
        with self.writer:
            self.writer.execute('INSERT OR REPLACE INTO frames VALUES(?,?,?)', (run,state['step'],data))

    def rows(self, run, to_step, kind, object_id):
        # The read transaction is a snapshot. A concurrent simulation step
        # or new scene cannot change an export midway through the response.
        reader = sqlite3.connect(self.path, timeout=3)
        try:
            seen = False
            for step, blob in reader.execute(
                    'SELECT step,data FROM frames WHERE run=? AND step<=? ORDER BY step', (run,to_step)):
                frame = json.loads(zlib.decompress(blob))
                if kind == 'vehicle':
                    vehicle = next((v for v in frame['vehicles'] if v['id'] == object_id),None)
                    if vehicle:
                        yield {'step':step, 'lifecycle':'in_network' if seen else 'entered', **vehicle}
                        seen = True
                    elif seen:
                        yield {'step':step, 'id':object_id, 'lifecycle':'exited'}
                        break
                elif kind == 'road':
                    cars = [v for v in frame['vehicles'] if not v['in_cross'] and v['link_id'] == object_id]
                    stopped = [v for v in cars if v['speed'] == 0]
                    yield {'step':step, 'link_id':object_id, 'active_vehicles':len(cars), 'stationary':len(stopped),
                           'approach_queue':sum(0 <= v.get('remaining_cells', -1) < QUEUE_CELLS for v in stopped),
                           'mean_speed_mps':(sum(v['speed_mps'] for v in cars)/len(cars)
                                             if cars and all('speed_mps' in v for v in cars) else None)}
                else:
                    yield {'step':step, 'active_vehicles':frame['active_vehicles'], **frame['metrics']}
        finally:
            reader.close()

    def close(self):
        self.writer.close()
        self.temp.cleanup()
