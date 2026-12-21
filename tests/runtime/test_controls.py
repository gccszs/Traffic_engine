"""Exercise structured controls over stdin, without localhost networking."""
import json
import os
import queue
import subprocess
import threading
import time
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
EXE = Path(os.environ.get('SIMENGPI_TEST_EXE',ROOT/'build/x64/Release/SimulationEngine.exe'))

class Controls(unittest.TestCase):
    def test_step_snapshot_and_model_switch(self):
        p = subprocess.Popen([str(EXE), '--sid', 'control-test', '--noplugin', '--seed', '723',
                              '--sfile', str(ROOT/'tests/scenarios/basic'), '--road', 'road.xml'],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        lines = queue.Queue()
        def read():
            for line in p.stdout:
                text = line.decode('utf8', 'replace')
                if 'Send: ' in text:
                    payload = text.split('Send: ', 1)[1]
                    payload = payload[:payload.rfind('}')+1]
                    try: lines.put(json.loads(payload)['data'])
                    except (ValueError, KeyError): pass
            lines.put(None)
        t = threading.Thread(target=read, daemon=True); t.start()
        def send(ope, data=None):
            p.stdin.write((json.dumps({'type':'eng','ope':ope,'data': data or {}})+'\n').encode());p.stdin.flush()
        def wait(predicate):
            deadline = time.monotonic()+15
            while True:
                item = lines.get(timeout=max(.01, deadline-time.monotonic()))
                self.assertIsNotNone(item, 'Engine exited before response')
                if predicate(item): return item
        try:
            send('getsignals')
            empty_signals=wait(lambda x:x.get('result')=='signals')
            self.assertEqual(empty_signals['signals'],[])
            send('requestphase', {'CrossID':0,'PhaseID':0})
            wait(lambda x:x.get('result')=='command_err')
            send('step', {'Count':2})
            wait(lambda x:x.get('next_step')==2)
            send('getstate')
            before=wait(lambda x:x.get('result')=='state')
            self.assertEqual(before['step'],2); self.assertTrue(before['paused'])
            send('setfollowing', {'Model':'I','ExpectedStep':2})
            wait(lambda x:x.get('result')=='command_err')
            send('setfollowing', {'Model':'D','ExpectedStep':2})
            applied=wait(lambda x:x.get('result')=='command_applied')
            self.assertEqual(applied['effective_step'],2)
            send('getstate')
            after=wait(lambda x:x.get('result')=='state')
            self.assertEqual(after['following_model'],'D')
            self.assertEqual(after['vehicles'],before['vehicles'])
            self.assertEqual(after['version'],before['version']+1)
            send('setfollowing', {'Model':'G','ExpectedStep':0})
            wait(lambda x:x.get('result')=='command_err')
            send('step', {'Count':2});wait(lambda x:x.get('next_step')==4)
            send('getstate', {'Limit':1001});wait(lambda x:x.get('result')=='command_err')
            # Each snapshot owns its JSON until serialization completes. Changing the
            # page size must not retain vehicles or mutate the state at this boundary.
            send('step', {'Count': 40})
            wait(lambda x: x.get('next_step') == 44)
            send('getstate', {'Limit': 1000})
            full = wait(lambda x: x.get('result') == 'state')
            vehicles = full['vehicles']
            self.assertGreater(len(vehicles), 1)
            self.assertEqual(len(vehicles), full['active_vehicles'])
            for offset, limit in ((1, 1), (len(vehicles), 1000), (0, 1), (0, 1000)):
                send('getstate', {'Offset': offset, 'Limit': limit})
                page = wait(lambda x: x.get('result') == 'state')
                self.assertEqual(page, dict(full, offset=offset, vehicles=vehicles[offset:offset + limit]))
            send('exit');p.wait(timeout=10);self.assertEqual(p.returncode,0)
        finally:
            if p.poll() is None: p.kill();p.wait()
            p.stdin.close();t.join(timeout=2);p.stdout.close()
if __name__=='__main__': unittest.main()
