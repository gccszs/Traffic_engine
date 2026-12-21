"""Real executable and MCP stdio integration; no external APIs or sockets."""
import importlib.util
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from engine_client import EngineClient,EngineError
EXE=Path(os.environ.get('SIMENGPI_TEST_EXE',ROOT/'build/x64/Release/SimulationEngine.exe'))
SCENARIO=ROOT/'tests/roadnet/generated'

class Integration(unittest.TestCase):
    def test_client(self):
        with EngineClient(EXE,SCENARIO) as client:
            self.assertEqual(client.get_state()['step'],0)
            self.assertEqual(client.step(3)['step'],3)
            self.assertEqual(client.set_following('D',3)['model'],'D')
            self.assertEqual(client.get_state()['following_model'],'D')
            with self.assertRaises(EngineError):client.set_following('G',0)
            self.assertEqual(client.step(2)['step'],5)
            self.assertEqual(client.get_signals()['signals'],[])
            with self.assertRaises(EngineError):client.request_phase(0,0,5)
            self.assertEqual(client.get_state()['step'],5)
        self.assertEqual(client.proc.returncode,0)
    def test_expired_command_closes_session(self):
        with EngineClient(EXE,SCENARIO) as client:
            with self.assertRaises(EngineError):client._wait(lambda x:False,time.monotonic()-1)
            self.assertTrue(client.closed)
            self.assertIsNotNone(client.proc.poll())
    def test_mcp_stdio(self):
        p=subprocess.Popen([sys.executable,'-u',str(ROOT/'tools/mcp_server.py'),'--exe',str(EXE),'--scenario',str(SCENARIO)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        responses=queue.Queue()
        reader=threading.Thread(target=lambda:[responses.put(line) for line in p.stdout],daemon=True);reader.start()
        def send(method,params=None,notify=False):
            obj={'jsonrpc':'2.0','method':method,'params':params or {}}
            if not notify:obj['id']=method
            p.stdin.write((json.dumps(obj)+'\n').encode());p.stdin.flush()
            if not notify:return json.loads(responses.get(timeout=20))
        try:
            self.assertEqual(send('tools/list')['error']['code'],-32000)
            init=send('initialize',{'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'test','version':'1'}})
            self.assertEqual(init['result']['protocolVersion'],'2025-11-25')
            send('notifications/initialized',notify=True)
            self.assertEqual(send('ping')['result'],{})
            self.assertEqual(len(send('tools/list')['result']['tools']),6)
            def call(name,args):return send('tools/call',{'name':name,'arguments':args})
            self.assertEqual(call('engine_step',{'count':3})['result']['structuredContent']['step'],3)
            self.assertEqual(call('engine_set_following',{'model':'D','expected_step':3})['result']['structuredContent']['model'],'D')
            self.assertEqual(call('engine_get_state',{})['result']['structuredContent']['following_model'],'D')
            self.assertEqual(call('engine_set_demand',{'link_id':0,'vehicles_per_minute':0,'expected_step':3})['result']['structuredContent']['effective_step'],3)
            self.assertEqual(call('engine_step',{'count':True})['error']['code'],-32602)
            self.assertTrue(call('engine_set_following',{'model':'G','expected_step':0})['result']['isError'])
            self.assertEqual(call('engine_get_state',{})['result']['structuredContent']['step'],3)
            self.assertEqual(call('engine_get_signals',{})['result']['structuredContent']['signals'],[])
            self.assertTrue(call('engine_request_phase',{'cross_id':0,'phase_id':0})['result']['isError'])
            p.stdin.close();self.assertEqual(p.wait(timeout=10),0)
            reader.join(timeout=2)
            self.assertTrue(responses.empty(),'Unexpected stdout: engine logs must not leak into MCP')
        finally:
            if p.poll() is None:p.kill();p.wait()
            if not p.stdin.closed:p.stdin.close()
            p.stdout.close();p.stderr.close()
if __name__=='__main__':unittest.main(verbosity=2)
