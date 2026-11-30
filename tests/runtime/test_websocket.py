"""Real-engine WebSocket integration test. Requires websockets >= 12.
Run: python tests/runtime/test_websocket.py [engine-exe]
Uses localhost only and no map/plugin resources. Uses synchronous WebSockets to
avoid Windows Proactor initialization issues observed in the host Python runtime.
"""
import json
from pathlib import Path
import subprocess
import sys
import threading
from websockets.sync.server import serve

ROOT = Path(__file__).resolve().parents[2]
EXE = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / 'build/x64/Release/SimulationEngine.exe'

def scenario(disconnect=False):
    observed, errors = [], []
    completed = threading.Event()
    def handler(ws):
        try:
            hello = json.loads(ws.recv(timeout=5))
            assert hello['type'] == 'backend' and hello['ope'] == 'hello', hello
            observed.append('hello')
            if disconnect:
                ws.close()
                return
            def expect(payload, expected):
                ws.send(payload if isinstance(payload, str) else json.dumps(payload))
                reply = json.loads(ws.recv(timeout=5))
                assert reply['type'] == 'frontend' and reply['ope'] == 'handleope', reply
                assert reply['data']['result'] == expected, reply
                observed.append(expected)
            ws.send('')  # Empty frame is legal and must not be treated as disconnect.
            for malformed in ['{bad json', '[]', '{"type":"eng"}',
                              {'type':'eng','ope':'setdelay','data':{'Delay':'bad'}}]:
                expect(malformed, 'command_err')
            expect({'type':'eng','ope':'setdelay','data':{'Delay':25}}, 'setdelay_ok')
            expect({'type':'eng','ope':'pause'}, 'pause_ok')
            expect({'type':'eng','ope':'start'}, 'command_err')
            expect({'type':'eng','ope':'changesimmode','data':{'Mode':'STEP'}}, 'changesimmode_ok')
            expect({'type':'eng','ope':'setmaxstep','data':{'Step':-1}}, 'command_err')
            expect({'type':'eng','ope':'pause'}, 'pause_ok')
            ws.send(json.dumps({'type':'eng','ope':'exit'}))
            # Current protocol has no exit ack; process termination is checked below.
            observed.append('exit')
        except BaseException as error:
            errors.append(error)
        finally:
            completed.set()

    with serve(handler, '127.0.0.1', 0, close_timeout=1) as server:
        port = server.socket.getsockname()[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            proc = subprocess.Popen([str(EXE), '--sid', 'websocket-regression', '--noplugin',
                '--ip','127.0.0.1','--port',str(port),'--log','4'], cwd=ROOT,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                output, _ = proc.communicate(timeout=20)
                assert completed.wait(2), ('No completed handshake', proc.returncode, output.decode(errors='replace'))
                if errors:
                    raise errors[0]
                expected_rc = 1 if disconnect else 0
                assert proc.returncode == expected_rc, (proc.returncode, output.decode(errors='replace'))
                print(('disconnect' if disconnect else 'commands') + ': PASS ' + ', '.join(observed), flush=True)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate(timeout=5)
        finally:
            server.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive(), 'Server thread did not stop'

if __name__ == '__main__':
    if not EXE.is_file():
        raise FileNotFoundError(f'Build the engine first: {EXE}')
    scenario()
    scenario(disconnect=True)
