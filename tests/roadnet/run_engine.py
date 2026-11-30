"""Run generated roadnet XML in the real engine; first run tools/roadnet.py."""
from pathlib import Path
import argparse
import json
import queue
import re
import subprocess
import threading
import time

parser=argparse.ArgumentParser()
parser.add_argument('--exe',required=True,type=Path)
parser.add_argument('--timeout',type=float,default=20)
args=parser.parse_args()
exe=args.exe.resolve()
scenario=Path(__file__).resolve().parent / 'generated'
proc=subprocess.Popen([str(exe),'--sid','basic-regression','--noplugin','--sfile',str(scenario),'--road','road.xml','--od','od.xml'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,cwd=exe.parent)
lines=[]
received=queue.Queue()
def drain():
    for line in proc.stdout:
        lines.append(line)
        received.put(line)
reader=threading.Thread(target=drain,daemon=True)
reader.start()
def send(ope,data=None):
    payload={'type':'eng','ope':ope}
    if data is not None: payload['data']=data
    proc.stdin.write(json.dumps(payload)+'\n')
    proc.stdin.flush()
try:
    send('changesimmode',{'Mode':'INTEROPE'})
    send('setdelay',{'Delay':0})
    send('setmaxstep',{'Step':200})
    send('start')
    deadline=time.monotonic()+args.timeout
    found=False
    generated=set()
    moved=set()
    exited=set()
    first_position={}
    steps=[]
    while time.monotonic()<deadline:
        if proc.poll() is not None: break
        try: line=received.get(timeout=0.1)
        except queue.Empty: continue
        if 'Send:' in line:
            try:
                event=json.loads(re.sub(r'\x1b\[[0-9;]*m','',line.split('Send:',1)[1]).strip()).get('data',{})
                if event.get('pos')=='sim_one_step': steps.append(event['next_step'])
                if event.get('pos')=='produce_veh':
                    for car in event['result']:
                        generated.add(car['id'])
                        first_position[car['id']]=(car['x'],car['y'])
                if event.get('pos')=='veh_run':
                    car=event['result']
                    if not car.get('in_network',True): exited.add(car['id'])
                    elif car['id'] in first_position and (car['x'],car['y'])!=first_position[car['id']]: moved.add(car['id'])
            except (ValueError,KeyError,TypeError):
                raise RuntimeError('Malformed simulation event: '+line)
        if 'sim_one_step' in line and '"next_step":200' in line.replace(' ',''):
            found=True
            break
    if not found: raise RuntimeError('Engine did not report next_step=200; exit='+str(proc.poll()))
    proc.stdin.write('q\n');proc.stdin.flush()
    code=proc.wait(timeout=5)
    if code!=0: raise RuntimeError(f'Engine exit code {code}')
    if steps != list(range(1,201)): raise RuntimeError(f'Non-contiguous simulation time: {steps}')
    if not (generated & moved & exited): raise RuntimeError(f'No vehicle completed lifecycle: generated={len(generated)}, moved={len(moved)}, exited={len(exited)}')
    print(f'Compiled JSON road integration passed: 200 steps, generated={len(generated)}, moved={len(moved)}, exited={len(exited)}, clean shutdown')
finally:
    if proc.poll() is None:
        proc.kill();proc.wait()
    reader.join(timeout=2)
    (scenario/'last_run.log').write_text(''.join(lines),encoding='utf-8')
