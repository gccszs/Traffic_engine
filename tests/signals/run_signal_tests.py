from pathlib import Path
import json,os,re,subprocess
root=Path(__file__).resolve().parents[2];src=root/'simulationengine';out=Path(__file__).resolve().parent/'build';out.mkdir(exist_ok=True)
def body(text,signature):
 a=text.index(signature);brace=text.index('{',a);i=brace+1;depth=1
 while depth:
  if text[i]=='{':depth+=1
  if text[i]=='}':depth-=1
  i+=1
 return text[a:i]
controller=(src/'Controller.cpp').read_bytes().decode('latin1')
selected=['CController::CController(int cross_id','CController::~CController()','int CController::Add_Phase','CPhase* CController::Get_Phase','void CController::Clear_Tran_MBC','bool CController::External_Phase_Is_Valid','bool CController::Request_External_Phase','ExternalSignalState CController::Get_External_Signal_State','std::vector<int> CController::Get_External_Phase_Actions']
header=(src/'Controller.h').read_bytes().decode('latin1');header=re.sub(r'^#include.*$|^#pragma once','',header,flags=re.M)
phase=(src/'Phase.cpp').read_bytes().decode('latin1');phase=re.sub(r'^#include.*$','',phase,flags=re.M)
prefix='''#include <cmath>
#include <cstring>
#include <vector>
#include <stdexcept>
#include "Setting.h"
#include "Structure.h"
#include "SignalControl.h"
#include "Phase.h"
class CDetector;
int simu_time=0;
char Current_Control_Type='P';
struct CMyObject {int Object_ID=0;char Object_Type='C';struct XY{double x,y;} Object_Coodinate;};
struct CLink:CMyObject {
 CMyObject* Start_Object=nullptr;
 CMyObject* End_Object=nullptr;
 int Lane_Number=1, Next_Left_Link=-1, Next_Straight_Link=-1, Next_Right_Link=-1;
};
struct CLane {CPhase* Phase=nullptr; int Cell_Number=1; int* Lane_Cell[1]{};};
struct CCross_Lane {int Start_Link_ID, Start_Lane_ID, End_Link_ID, End_Lane_ID, Cell_Number;};
CLane* Lane_Array[MAX_LINK_NUMBER][MAX_LANE_NUMBER]{};
CCross_Lane* Cross_Lane_Array[MAX_CROSS_NUMBER][MAX_CROSS_LANE_NUMBER]{};
struct CVeh {
 bool is_in_cross=false;
 int cross_id=-1;
 int tail_cross=-1;
 bool MergeTailInCross(int id) const {return tail_cross>=0 && tail_cross==id;}
};
struct VEHINFO {bool is_in_network=false;CVeh* p_veh=nullptr;};
std::vector<VEHINFO> g_all_vehs;
int G_Link_Number=0;
CLink* Link_Array[MAX_LINK_NUMBER]{};
'''
code=prefix+header+phase+'\n'+'\n'.join(body(controller,name) for name in selected)+'\n'+Path(__file__).with_name('signal_test.cpp').read_text(encoding='utf-8-sig')
(out/'actual_signals.cpp').write_text(code,encoding='utf-8')
vc=Path(os.environ.get('VCVARS64',r'D:\software_2\visual studio\VC\Auxiliary\Build\vcvars64.bat'))
if not vc.exists():
 vswhere=Path(os.environ.get('ProgramFiles(x86)',r'C:\Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
 if vswhere.exists():
  for install in json.loads(subprocess.check_output([str(vswhere),'-all','-products','*','-format','json'],encoding='utf-8-sig')):
   candidate=Path(install['installationPath'])/'VC/Auxiliary/Build/vcvars64.bat'
   if candidate.exists():vc=candidate;break
if not vc.exists():raise SystemExit('Set VCVARS64 to VS 2022 vcvars64.bat')
cmd='@echo off\ncall "'+str(vc)+'" >nul\nif errorlevel 1 exit /b 1\ncl /nologo /EHsc /std:c++17 /utf-8 /wd4828 /MD /I"'+str(src)+'" "'+str(out/'actual_signals.cpp')+'" /Fe:"'+str(out/'signal_test.exe')+'"\nif errorlevel 1 exit /b 1\n"'+str(out/'signal_test.exe')+'"\n'
(out/'run.cmd').write_text(cmd,encoding='utf-8');subprocess.run(['cmd','/d','/c',str(out/'run.cmd')],cwd=out,check=True)
