"""Protocol validation checks; engine creation must remain lazy."""
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'tools'))
from mcp_server import Server

class Protocol(unittest.TestCase):
    def test_validation_and_lifecycle(self):
        s=Server('missing.exe','missing-scenario')
        def req(method,params=None):return s.dispatch({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
        self.assertEqual(s.dispatch([])['error']['code'],-32600)
        self.assertEqual(req('ping')['result'],{})
        self.assertEqual(req('tools/list')['error']['code'],-32000)
        self.assertEqual(req('initialize',{'protocolVersion':'2026-07-28','capabilities':{},'clientInfo':{}})['result']['protocolVersion'],'2025-11-25')
        self.assertIsNone(s.dispatch({'jsonrpc':'2.0','method':'notifications/initialized'}))
        self.assertEqual(req('missing')['error']['code'],-32601)
        self.assertEqual(len(req('tools/list')['result']['tools']),6)
        for name,args in [('unknown',{}),('engine_step',{'count':True}),('engine_step',{}),('engine_step',{'count':0}),('engine_step',{'count':1,'extra':3}),('engine_get_signals',{'x':1}),('engine_request_phase',{'cross_id':-1,'phase_id':0})]:
            with self.subTest(name=name,args=args):self.assertEqual(req('tools/call',{'name':name,'arguments':args})['error']['code'],-32602)
        self.assertIsNone(s.engine,'Invalid requests must not launch an executable')
        self.assertIsNone(s.dispatch({'jsonrpc':'2.0','method':'tools/call','params':{'name':'engine_step','arguments':{'count':1}}}))
        self.assertIsNone(s.engine,'Tool calls sent as notifications are not executed')
        s.close()
if __name__=='__main__':unittest.main(verbosity=2)
