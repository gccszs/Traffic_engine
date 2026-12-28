"""Serialized stdin client for the legacy engine. No remote API or sockets."""
from collections import deque
import json
import math
import os
from pathlib import Path, PureWindowsPath
import queue
import re
import subprocess
import threading
import time

class EngineError(RuntimeError):
    pass

def engine_command(exe, scenario, *, seed=None, wine=None):
    exe, scenario = Path(exe).resolve(), Path(scenario).resolve()
    if wine:
        # The standard Wine prefix maps its Z: drive to the container filesystem.
        exe = PureWindowsPath('Z:/', *exe.parts[1:])
        scenario = PureWindowsPath('Z:/', *scenario.parts[1:])
    command = [str(exe), '--sid', 'mcp-local', '--noplugin',
               '--sfile', str(scenario), '--road', 'road.xml', '--od', 'od.xml']
    if seed is not None:
        command.extend(['--seed', str(seed)])
    return [wine, *command] if wine else command


class EngineClient:
    def __init__(self, exe, scenario, timeout=15, *, seed=None):
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 300:
            raise ValueError('timeout must be finite, >0 and <=300 seconds')
        self.timeout = timeout
        self.lock = threading.RLock()
        self.events = queue.Queue(maxsize=10000)
        self.logs = deque(maxlen=20)
        self.fault = None
        self.closed = False
        if seed is not None and (type(seed) is not int or not 0 <= seed <= 0xffffffff):
            raise ValueError('seed must be an unsigned 32-bit integer')
        wine = os.environ.get('SIMENGPI_WINE') if os.name == 'posix' else None
        command = engine_command(exe, scenario, seed=seed, wine=wine)
        # Native snapshot replies can be hundreds of KiB in a single line.
        # Buffered reads avoid a byte-at-a-time FileIO.readline on Windows.
        # Commands still flush immediately in _send.
        self.proc = subprocess.Popen(command, bufsize=64*1024,
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        self.reader = threading.Thread(target=self._read,daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for raw in self.proc.stdout:
                line = raw.decode('utf8','replace').strip()
                if '\x1b' in line:
                    line = re.sub(r'\x1b\[[0-9;]*m','',line)
                self.logs.append(line[:2048] + (' …' if len(line) > 2048 else ''))
                _, separator, payload = line.partition('Send:')
                if not separator:
                    continue
                event = json.loads(payload)['data']
                if not isinstance(event,dict):raise EngineError('Expected an object event from engine')
                self.events.put_nowait(event)
        except Exception as error:
            self.fault = EngineError(f'Engine output failure: {error}')
            if self.proc.poll() is None:
                self.proc.kill()
        finally:
            try:self.events.put_nowait(None)
            except queue.Full:pass

    def _send(self, ope, data):
        if self.closed or self.proc.poll() is not None:
            raise EngineError('Engine is not running')
        if self.fault:
            raise self.fault
        # Only one request is outstanding; discard unsolicited older events.
        while True:
            try:self.events.get_nowait()
            except queue.Empty:break
        try:
            self.proc.stdin.write((json.dumps({'type':'eng','ope':ope,'data':data},allow_nan=False)+'\n').encode('utf8'))
            self.proc.stdin.flush()
        except (OSError,ValueError) as error:
            raise EngineError(f'Engine input failed: {error}') from error

    def _wait(self, predicate, deadline, *, waiting_for='reply'):
        while True:
            remaining = deadline-time.monotonic()
            if remaining <= 0:
                recent_output = '\n'.join(self.logs.copy())
                self.close()
                raise EngineError(f'Engine command timed out waiting for {waiting_for}; session closed. '
                                  f'Last engine output:\n{recent_output or "(none)"}')
            try:event=self.events.get(timeout=remaining)
            except queue.Empty:continue
            if self.fault:raise self.fault
            if event is None:raise EngineError(f'Engine exited ({self.proc.poll()}): '+ '\n'.join(self.logs))
            if event.get('result') == 'command_err':
                detail = event.get('reason')
                raise EngineError('Engine rejected command' + (f': {detail}' if detail else ''))
            if predicate(event):return event

    def get_state(self, offset=0, limit=100, *, initialize=False):
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=1000:
            raise ValueError('offset >= 0 and limit 1..1000 must be integers')
        with self.lock:
            self._send('getstate',{'Offset':offset,'Limit':limit, **({'Initialize':True} if initialize else {})})
            return self._wait(lambda x:x.get('result')=='state',time.monotonic()+self.timeout,
                              waiting_for='getstate')

    def configure_coach_trial(self, *, main, ramp, outlet, target, ordinal, coach, probe=False):
        """Configure the opt-in metric merge fixture before its first step."""
        with self.lock:
            self._send('setcoachtrial', {'Main':main, 'Ramp':ramp, 'Outlet':outlet,
                'Target':target, 'Ordinal':ordinal, 'Coach':coach, 'Probe':probe})
            return self._wait(lambda x:x.get('result')=='coach_trial',
                              time.monotonic()+self.timeout, waiting_for='coach trial')

    def step(self, count=1):
        if type(count) is not int or not 1<=count<=10000:raise ValueError('count must be integer 1..10000')
        with self.lock:
            state=self.get_state()
            if not state['paused'] or not state['at_step_boundary']:
                raise EngineError('step requires paused engine at a complete boundary')
            target=state['step']+count
            self._send('step',{'Count':count})
            deadline=time.monotonic()+self.timeout
            self._wait(lambda x:x.get('result')=='step_ok',deadline)
            self._wait(lambda x:x.get('pos')=='sim_one_step' and x.get('next_step')==target,deadline)
            return self.get_state()

    def _apply_at_boundary(self, operation, step, **fields):
        with self.lock:
            self._send(operation, dict(ExpectedStep=step, **fields))
            return self._wait(lambda x: x.get('result') == 'command_applied' and x.get('effective_step') == step,
                              time.monotonic() + self.timeout)

    def set_formula(self, kind, expression, step):
        return self._apply_at_boundary('setformula', step, Kind=kind, Expression=expression)

    def set_programs(self, programs):
        return self._apply_at_boundary('setprograms', 0, Programs=programs)

    def set_cycle(self, cross, green, step, *, yellow=None, all_red=None):
        clearance = {}
        if yellow is not None:
            clearance['Yellow'] = yellow
        if all_red is not None:
            clearance['AllRed'] = all_red
        return self._apply_at_boundary('setcycle', step, Cross=cross, Green=green, **clearance)

    def set_lane_change(self, model, expected_step):
        if model not in ('A','M','E','H') or type(expected_step) is not int or expected_step < 0:
            raise ValueError('请选择有效换道模型并提供当前仿真步。')
        with self.lock:
            self._send('setlanechange', {'Model':model, 'ExpectedStep':expected_step})
            return self._wait(lambda x:x.get('result')=='command_applied' and x.get('lane_change_model')==model,
                              time.monotonic()+self.timeout)

    def set_following(self, model, expected_step=None):
        if model not in ('G','D'):raise ValueError('请选择 Gipps (G) 或标准 IDM (D)。')
        if expected_step is not None and (type(expected_step) is not int or expected_step<0):raise ValueError('expected_step must be nonnegative integer')
        with self.lock:
            state=self.get_state()
            if not state['paused'] or not state['at_step_boundary']:
                raise EngineError('adapter requires paused complete boundary for acknowledged model switching')
            data={'Model':model}
            if expected_step is not None:data['ExpectedStep']=expected_step
            self._send('setfollowing',data)
            deadline=time.monotonic()+self.timeout
            receipt=self._wait(lambda x:x.get('result')=='command_queued',deadline)
            return self._wait(lambda x:x.get('result')=='command_applied' and x.get('command_id')==receipt['command_id'],deadline)

    def move_vehicle(self, vehicle_id, x, y, expected_step):
        if any(type(value) is not int or value < 0 for value in (vehicle_id, expected_step)):
            raise ValueError('vehicle_id and expected_step must be nonnegative integers')
        if any(type(value) not in (int, float) or abs(value) > 1e9 or not math.isfinite(value)
               for value in (x, y)):
            raise ValueError('Invalid map coordinates')
        reasons = {
            'stale': '仿真状态已变化，请暂停后重新拖动车辆。',
            'invalid': '车辆或地图坐标无效。',
            'not_on_road': '车辆已离开当前路网，请选择另一辆。',
            'plugin': '车辆由插件接管，不能手动拖动。',
            'off_road': '请将车辆放到道路车道上，不能放在路口内部或路外。',
            'missed_lane_change': '此车道已错过安全换道区，请选择可通往下一路段的车道或向上游移动。',
            'past_destination': '目标位置已超过车辆的离网点，请向上游移动。',
            'occupied': '目标车道位置已有车辆，或与其他车辆距离太近。',
            'no_route': '从这个路段无法到达车辆的原目的地，请换一个位置。',
        }
        with self.lock:
            self._send('movevehicle', {'VehicleID':vehicle_id, 'X':x, 'Y':y, 'ExpectedStep':expected_step})
            receipt = self._wait(lambda e: e.get('result') in ('vehicle_moved', 'vehicle_move_rejected'),
                                 time.monotonic() + self.timeout, waiting_for='movevehicle')
            if receipt['result'] == 'vehicle_move_rejected':
                raise EngineError(reasons.get(receipt.get('reason'), '引擎拒绝了这次车辆摆放。'))
            return receipt

    def set_demand(self, link_id, vehicles_per_minute, expected_step):
        if type(link_id) is not int or link_id < 0 or type(expected_step) is not int or expected_step < 0:
            raise ValueError('link_id and expected_step must be nonnegative integers')
        if type(vehicles_per_minute) is not int or not 0 <= vehicles_per_minute <= 60:
            raise ValueError('vehicles_per_minute must be an integer from 0 to 60')
        with self.lock:
            self._send('setdemand', {'LinkID':link_id, 'VehiclesPerMinute':vehicles_per_minute,
                                     'ExpectedStep':expected_step})
            return self._wait(lambda x:x.get('result')=='command_applied',time.monotonic()+self.timeout)

    def set_trial_left(self, link_ids, left_percent, expected_step):
        with self.lock:
            self._send('settrialleft', {'LinkIDs': link_ids, 'LeftPercent': left_percent,
                                        'ExpectedStep': expected_step})
            return self._wait(lambda x: x.get('result') == 'command_applied',
                              time.monotonic() + self.timeout, waiting_for='settrialleft')

    def get_signals(self):
        with self.lock:
            self._send('getsignals',{})
            return self._wait(lambda x:x.get('result')=='signals',time.monotonic()+self.timeout)

    def request_phase(self, cross_id, phase_id, expected_step=None):
        if type(cross_id) is not int or cross_id<0 or type(phase_id) is not int or phase_id<0:
            raise ValueError('cross_id and phase_id must be nonnegative integers')
        if expected_step is not None and (type(expected_step) is not int or expected_step<0):
            raise ValueError('expected_step must be nonnegative integer')
        with self.lock:
            state=self.get_state()
            if not state['paused'] or not state['at_step_boundary']:
                raise EngineError('adapter requires paused complete boundary for signal requests')
            data={'CrossID':cross_id,'PhaseID':phase_id}
            if expected_step is not None:data['ExpectedStep']=expected_step
            self._send('requestphase',data)
            deadline=time.monotonic()+self.timeout
            receipt=self._wait(lambda x:x.get('result')=='command_queued',deadline)
            result=self._wait(lambda x:x.get('result') in ('command_applied','command_rejected') and x.get('command_id')==receipt['command_id'],deadline)
            if result['result']=='command_rejected':raise EngineError('Signal request rejected: '+result.get('reason',''))
            return result

    def close(self):
        with self.lock:
            if self.closed:return
            self.closed=True
            if self.proc.poll() is None:
                try:
                    self.proc.stdin.write(b'{"type":"eng","ope":"exit"}\n');self.proc.stdin.flush()
                    self.proc.wait(timeout=3)
                except (OSError,ValueError,subprocess.TimeoutExpired):
                    self.proc.kill();self.proc.wait(timeout=3)
            self.proc.stdin.close()
            self.reader.join(timeout=2)
            if not self.reader.is_alive():self.proc.stdout.close()

    def __enter__(self):return self
    def __exit__(self,*args):self.close()
