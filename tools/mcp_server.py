"""Minimal tools-only MCP stdio server, pinned to the 2025-11-25 lifecycle.
No SDK is installed in this environment. Implements only initialize,
notifications/initialized, ping, tools/list and tools/call; no HTTP or tasks.
stdout is exclusively newline-delimited UTF-8 JSON-RPC. Engine output is captured.
"""
import argparse
import json
from pathlib import Path
import sys
from engine_client import EngineClient, EngineError

VERSION='2025-11-25'

def schema(properties,required=()):
    return {'type':'object','properties':properties,'required':list(required),'additionalProperties':False}
TOOLS=[
 {'name':'engine_get_state','description':'Read a paginated engine snapshot. Version denotes configuration, not frame revision.',
  'inputSchema':schema({'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':1000}})},
 {'name':'engine_step','description':'Advance 1..10000 complete steps from a paused boundary; wait for completion and return state.',
  'inputSchema':schema({'count':{'type':'integer','minimum':1,'maximum':10000}},['count'])},
 {'name':'engine_set_following','description':'At a paused boundary select G (Gipps), D (IDM) or I (legacy custom IDM); wait for applied receipt.',
  'inputSchema':schema({'model':{'type':'string','enum':['G','I','D']},'expected_step':{'type':'integer','minimum':0}},['model'])},
 {'name':'engine_set_demand','description':'Set the arrival rate at an editable boundary origin at a specified paused step.',
  'inputSchema':schema({'link_id':{'type':'integer','minimum':0},'vehicles_per_minute':{'type':'integer','minimum':0,'maximum':60},'expected_step':{'type':'integer','minimum':0}},['link_id','vehicles_per_minute','expected_step'])},
]
TOOLS.extend([
 {'name':'engine_get_signals','description':'Read controller states and currently available phase actions.', 'inputSchema':schema({})},
 {'name':'engine_request_phase','description':'Request a signal target at a paused boundary. Applied acknowledges the transition request, not immediate green.',
 'inputSchema':schema({'cross_id':{'type':'integer','minimum':0},'phase_id':{'type':'integer','minimum':0},'expected_step':{'type':'integer','minimum':0}},['cross_id','phase_id'])},
])
class RpcError(Exception):
    def __init__(self,code,message):self.code,self.message=code,message

class Server:
    def __init__(self,exe,scenario,timeout=15):
        self.exe,self.scenario,self.timeout=exe,scenario,timeout
        self.initialized=False;self.ready=False;self.engine=None
    def close(self):
        if self.engine:self.engine.close()
    def dispatch(self,request):
        request_id=None
        try:
            if not isinstance(request,dict) or request.get('jsonrpc')!='2.0' or not isinstance(request.get('method'),str):
                raise RpcError(-32600,'Invalid JSON-RPC request')
            if 'id' not in request:
                if request['method']=='notifications/initialized' and self.initialized:self.ready=True
                return None
            request_id=request['id']
            if type(request_id) not in (int,str):request_id=None;raise RpcError(-32600,'Invalid request id')
            params=request.get('params',{})
            if not isinstance(params,dict):raise RpcError(-32602,'params must be an object')
            method=request['method']
            if method=='ping':result={}
            elif method=='initialize':
                if self.initialized:raise RpcError(-32600,'Already initialized')
                if not isinstance(params.get('protocolVersion'),str) or not isinstance(params.get('capabilities'),dict) or not isinstance(params.get('clientInfo'),dict):raise RpcError(-32602,'initialize requires protocolVersion, capabilities and clientInfo')
                self.initialized=True
                result={'protocolVersion':VERSION,'capabilities':{'tools':{'listChanged':False}},'serverInfo':{'name':'simeng-local','version':'0.1.0'}}
            else:
                if not self.ready:raise RpcError(-32000,'Initialize and send notifications/initialized first')
                if method=='tools/list':
                    if params.get('cursor') is not None:raise RpcError(-32602,'No pagination cursor is supported')
                    result={'tools':TOOLS}
                elif method=='tools/call':result=self.call(params)
                else:raise RpcError(-32601,'Method not found')
            return {'jsonrpc':'2.0','id':request_id,'result':result}
        except RpcError as error:
            return {'jsonrpc':'2.0','id':request_id,'error':{'code':error.code,'message':error.message}}

    def call(self,params):
        name=params.get('name');args=params.get('arguments',{})
        tool=next((t for t in TOOLS if t['name']==name),None)
        if tool is None:raise RpcError(-32602,'Unknown tool')
        spec=tool['inputSchema']
        if not isinstance(args,dict) or set(args)-set(spec['properties']) or set(spec['required'])-set(args):raise RpcError(-32602,'Invalid tool argument fields')
        for key,value in args.items():
            prop=spec['properties'][key]
            if prop['type']=='integer':
                if type(value) is not int or value<prop.get('minimum',value) or value>prop.get('maximum',value):raise RpcError(-32602,f'Invalid {key}')
            elif not isinstance(value,str) or value not in prop['enum']:raise RpcError(-32602,f'Invalid {key}')
        try:
            if self.engine is None:self.engine=EngineClient(self.exe,self.scenario,self.timeout)
            if name=='engine_get_state':value=self.engine.get_state(**args)
            elif name=='engine_step':value=self.engine.step(**args)
            elif name=='engine_set_following':value=self.engine.set_following(**args)
            elif name=='engine_set_demand':value=self.engine.set_demand(**args)
            elif name=='engine_get_signals':value=self.engine.get_signals()
            else:value=self.engine.request_phase(**args)
            return {'content':[{'type':'text','text':json.dumps(value,ensure_ascii=False,allow_nan=False)}],'structuredContent':value,'isError':False}
        except (EngineError,OSError,ValueError) as error:
            return {'content':[{'type':'text','text':str(error)}],'isError':True}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',required=True,type=Path);parser.add_argument('--scenario',required=True,type=Path);parser.add_argument('--timeout',type=float,default=15)
    args=parser.parse_args()
    if not 0<args.timeout<=300:parser.error('timeout must be >0 and <=300 seconds')
    sys.stdin.reconfigure(encoding='utf8');sys.stdout.reconfigure(encoding='utf8')
    server=Server(args.exe,args.scenario,args.timeout)
    try:
        while True:
            line=sys.stdin.readline(1024*1024+1)
            if not line:break
            if len(line)>1024*1024:
                while line and not line.endswith('\n'):line=sys.stdin.readline(1024*1024+1)
                response={'jsonrpc':'2.0','id':None,'error':{'code':-32600,'message':'Message too large'}}
            else:
                try:
                    request=json.loads(line,parse_constant=lambda x:(_ for _ in ()).throw(ValueError(x)))
                    response=server.dispatch(request)
                except (json.JSONDecodeError,ValueError):response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
            if response is not None:
                print(json.dumps(response,ensure_ascii=False,allow_nan=False),flush=True)
    finally:server.close()

if __name__=='__main__':main()
