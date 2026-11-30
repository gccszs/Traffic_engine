#pragma once
#include "Structure.h"

/**********************************************
 * 从MFC中导出的接口函数,实现在DMTS_S.cpp中
 **********************************************/

 // 准备仿真所需要的资源:地图路径、仿真号
extern "C" __declspec(dllexport) bool SimInit(char* MapPath, char* SimID, char* kafIP, webParm * web);

// 判断SimInit线程阻塞状态：0--阻塞前，1--阻塞中,-1--仿真未进行
extern "C" __declspec(dllexport) int BlockThreadSt();

// 设置仿真步：设置每次仿真的步数(步数应大于0)
extern "C" __declspec(dllexport) bool SetSimStep(int step);

// 仿真暂停
//extern "C" __declspec(dllexport) bool SimPause();

// 仿真恢复
//extern "C" __declspec(dllexport) bool SimResume();

//停止仿真，然后释放申请的资源
extern "C" __declspec(dllexport) void SimStopRel();

/**********************************************
 * 导出的接口函数,实现在DMTS_S.cpp中
 **********************************************/

 //在仿真过程中输入新的信号控制方案
extern "C" __declspec(dllexport) void NewSignalPlan(int crossID, int cycleTime, int ewStraight, int ewLeft, int snStraight, int snLeft);
extern "C" __declspec(dllexport) bool SetVehicleGeneratingModel(int LinkID, int model, int demand, double extraParams);
extern "C" __declspec(dllexport) void SetVehicleFollowingModel(int modelID);
extern "C" __declspec(dllexport) void SetVehicleRoute(int roadNum, ODParm * od);
extern "C" __declspec(dllexport) void SetChangeLaneModel(int modelID);	// 1- 匀加速换道模型；2-加速度自适应换道模型	


#pragma once
