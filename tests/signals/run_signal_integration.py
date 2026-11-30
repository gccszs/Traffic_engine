"""Actual signalized junction integration: phase request -> yellow -> clearance -> green."""
from pathlib import Path
import argparse,json,queue,re,subprocess,threading,time
p=argparse.ArgumentParser();p.add_argument('--exe',required=True,type=Path);p.add_argument('--timeout',type=float,default=30);args=p.parse_args()
exe=args.exe.resolve();here=Path(__file__).resolve().parent;scenario=here/'scenario'
proc=subprocess.Popen([str(exe),'--sid','signal-regression','--noplugin','--sfile',str(scenario),'--road','road.xml','--od','od.xml'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,cwd=exe.parent)
lines=[];received=queue.Queue();step=0

def drain():
 for line in proc.stdout:
  lines.append(line)
  clean=re.sub(r'\x1b\[[0-9;]*m','',line)
  if 'Send:' in clean:
   try:received.put(json.loads(clean.split('Send:',1)[1].strip())['data'])
   except ValueError:received.put({'error':'invalid_json','line':clean})
reader=threading.Thread(target=drain,daemon=True);reader.start()
def send(ope,data=None):
 msg={'type':'eng','ope':ope}
 if data is not None:msg['data']=data
 proc.stdin.write(json.dumps(msg)+'\n');proc.stdin.flush()
def wait(predicate):
 deadline=time.monotonic()+args.timeout
 while time.monotonic()<deadline:
  try:event=received.get(timeout=.1)
  except queue.Empty:
   if proc.poll() is not None:raise RuntimeError('Engine exited '+str(proc.returncode))
   continue
  if event.get('error'):raise RuntimeError(str(event))
  if predicate(event):return event
 raise RuntimeError('Timed out waiting for signal engine event')
def signals():
 send('getsignals');event=wait(lambda e:e.get('result')=='signals')
 assert len(event['signals'])==1,event
 return event['signals'][0]
def advance(target):
 global step
 send('setmaxstep',{'Step':target});send('start');wait(lambda e:e.get('pos')=='sim_one_step' and e.get('next_step')==target);step=target
 return signals()
def request(target):
 send('requestphase',{'CrossID':0,'PhaseID':target,'ExpectedStep':step})
 receipt=wait(lambda e:e.get('result')=='command_queued')
 return wait(lambda e:e.get('command_id')==receipt['command_id'] and e.get('result') in ('command_applied','command_rejected'))
def green_ids(state):return [p['id'] for p in state['phases'] if p['color']=='G']
try:
 send('changesimmode',{'Mode':'STEP'});send('setdelay',{'Delay':0});advance(1)
 assert request(3)['result']=='command_applied'
 first=signals();assert first['enabled'] and first['target_phase']==3,first
 # First takeover may preserve the remaining minimum green of the legacy phase.
 yellow=advance(6);assert yellow['stage']=='yellow',yellow;assert not green_ids(yellow),yellow
 cleared=advance(9);assert cleared['stage']=='all_red',cleared;assert all(p['color']=='R' for p in cleared['phases']),cleared
 active=advance(10);assert active['stage']=='green' and green_ids(active)==[3],active
 rejected=request(0);assert rejected['result']=='command_rejected' and rejected['reason']=='minimum_green_not_elapsed',rejected
 active=advance(15);assert request(0)['result']=='command_applied'
 yellow=signals();assert yellow['stage']=='yellow' and not green_ids(yellow),yellow
 clearance=advance(18);assert clearance['stage']=='all_red' and not green_ids(clearance),clearance
 final=None
 for target in range(20,121,10):
  current=advance(target)
  assert len(green_ids(current))<=1,current
  if current['stage']=='green':final=current;break
 assert final and final['current_phase']==0 and green_ids(final)==[0],final
 send('getstate',{'Limit':100});snapshot=wait(lambda e:e.get('result')=='state');assert snapshot['vehicles'],snapshot
 proc.stdin.write('q\n');proc.stdin.flush();assert proc.wait(timeout=5)==0
 print(f'Signal junction integration passed: yellow/all-red/min-green/rejection/phase-switch, step={step}, active_vehicles={len(snapshot["vehicles"])}')
finally:
 if proc.poll() is None:proc.kill();proc.wait()
 reader.join(timeout=2);(here/'last_signal_run.log').write_text(''.join(lines),encoding='utf-8')
