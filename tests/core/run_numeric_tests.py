"""Compile actual model functions in an isolated harness; no Boost/Python libraries needed."""
from pathlib import Path
import re
import subprocess
import os
import json
root=Path(__file__).resolve().parents[2]
src=root/'simulationengine'
out=Path(__file__).resolve().parent/'build'
out.mkdir(exist_ok=True)
text=(src/'CarFollowingModels.cpp').read_bytes().decode('latin1')
text=re.sub(r'^#include.*$', '', text, flags=re.M)
prefix='''#include <cmath>
#include "Setting.h"
#include "CarFollowingModels.h"
double CA_P=0.01, CA_P2=0.5;
int Get_Min_Value(int a,int b) { return a < b ? a : b; }
bool True_Or_False(double,int) { return false; }
'''
(out/'models.cpp').write_text(prefix+text,encoding='utf-8')
vc=Path(os.environ.get('VCVARS64', r'D:\software_2\visual studio\VC\Auxiliary\Build\vcvars64.bat'))
if not vc.exists():
    vswhere=Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)'))/'Microsoft Visual Studio/Installer/vswhere.exe'
    if vswhere.exists():
        installs=json.loads(subprocess.check_output([str(vswhere),'-all','-products','*','-format','json'],encoding='utf-8-sig'))
        for install in installs:
            candidate=Path(install['installationPath'])/'VC/Auxiliary/Build/vcvars64.bat'
            if candidate.exists():
                vc=candidate
                break
if not vc.exists():
    raise SystemExit('Set VCVARS64 to your VS 2022 vcvars64.bat')
cmd='@echo off\ncall "'+str(vc)+'" >nul\nif errorlevel 1 exit /b 1\ncl /nologo /EHsc /std:c++17 /utf-8 /wd4828 /MD /I"'+str(src)+'" "'+str(out/'models.cpp')+'" "'+str(Path(__file__).with_name('numeric_test.cpp'))+'" /Fe:"'+str(out/'numeric_test.exe')+'"\nif errorlevel 1 exit /b 1\n"'+str(out/'numeric_test.exe')+'"\n'
(out/'run.cmd').write_text(cmd,encoding='utf-8')
subprocess.run(['cmd','/d','/c',str(out/'run.cmd')],cwd=out,check=True)
