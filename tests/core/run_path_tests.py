"""Compile the actual production route functions against an isolated in-memory road fixture."""
from pathlib import Path
import json
import os
import re
import subprocess
root=Path(__file__).resolve().parents[2]
src=root/'simulationengine'
out=Path(__file__).resolve().parent/'build_path'
out.mkdir(exist_ok=True)
text=(src/'Global.cpp').read_bytes().decode('latin1')
start=text.index('// Topology is immutable')
end=text.index('bool True_Or_False',start)
path_body=text[start:end]
start=text.index('std::shared_ptr<Struct_Shortest_Path> Get_Shortest_Path(')
end=text.index('double Get_Lane_Travel_Time',start)
getter=text[start:end]
structure=(src/'Structure.h').read_bytes().decode('latin1')
route=re.search(r'struct Struct_Shortest_Path\s*\{.*?\};',structure,re.S).group(0)
prefix='''#include <vector>
#include <queue>
#include <map>
#include <unordered_map>
#include <list>
#include <limits>
#include <functional>
#include <utility>
#include <memory>
#include <stdexcept>
#include "Setting.h"
struct CMyObject { int Object_ID=0; char Object_Type='C'; };
struct CLink : CMyObject {
    CMyObject* Start_Object=nullptr; CMyObject* End_Object=nullptr;
    int Current_On_Link_Time=0, Lane_Number=1;
    bool Explicit_Layout=false, Explicit_Approach=false;
    int Next_Left_Link=-1, Next_Straight_Link=-1, Next_Right_Link=-1;
    std::map<int, char> Explicit_Movements;
};
struct CLane { int Cell_Number=0; };
int G_Link_Number=0, G_Cross_Number=MAX_CROSS_NUMBER, G_MarginalPoint_Number=MAX_MARGINALPOINT_NUMBER;
CLink* Link_Array[MAX_LINK_NUMBER]{};
CLane* Lane_Array[MAX_LINK_NUMBER][MAX_LANE_NUMBER]{};
struct CSimuFun { bool Information_Ready=false; static CSimuFun* GetCSimuFunInstance(){static CSimuFun sim; return &sim;} };
'''
common=prefix+route+'\n\n'+path_body+'\n'+getter+'\n'
vehicle=(src/'Veh.cpp').read_bytes().decode('latin1')

def vehicle_function(signature):
    start=vehicle.index(signature)
    return vehicle[start:vehicle.index('\n}',start)+2]

methods='\n'.join(vehicle_function(name) for name in (
    'static bool InstallRouteSuffix(', 'void CVeh::Dynamic_Route(',
    'bool CVeh::Change_Route('))
(out/'vehicle_routes.inc').write_text(methods.replace('\r\n','\n'),encoding='utf-8')
tests=('path','route_suffix')
for name in tests:
    fixture=Path(__file__).with_name(name+'_test.cpp').read_text(encoding='utf-8-sig')
    (out/(name+'_actual.cpp')).write_text(common.replace('\r\n','\n')+fixture,encoding='utf-8')
vc=Path(os.environ.get('VCVARS64',r'D:\software_2\visual studio\VC\Auxiliary\Build\vcvars64.bat'))
if not vc.exists():
 vswhere=Path(os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
 if vswhere.exists():
  for install in json.loads(subprocess.check_output([str(vswhere),'-all','-products','*','-format','json'],encoding='utf-8-sig')):
   candidate=Path(install['installationPath'])/'VC/Auxiliary/Build/vcvars64.bat'
   if candidate.exists(): vc=candidate;break
if not vc.exists():raise SystemExit('Set VCVARS64 to your VS 2022 vcvars64.bat')
cmd='@echo off\ncall "'+str(vc)+'" >nul\nif errorlevel 1 exit /b 1\n'
for name in tests:
    cmd+=f'cl /nologo /EHsc /std:c++17 /utf-8 /wd4828 /MD /I"..\\..\\..\\simulationengine" {name}_actual.cpp /Fe:{name}_test.exe\n'
    cmd+=f'if errorlevel 1 exit /b 1\n{name}_test.exe\nif errorlevel 1 exit /b 1\n'
(out/'run.cmd').write_text(cmd,encoding='utf-8')
subprocess.run(['cmd','/d','/c',str(out/'run.cmd')],cwd=out,check=True)
