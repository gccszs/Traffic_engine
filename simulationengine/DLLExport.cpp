#include "stdafx.h"
#include "pch.h"
#include "DllExport.h"
#include "Global.h"
#include "VehicleGenerating.h"
#include "Origin.h"


void NewSignalPlan(int crossID, int cycleTime, int ewStraight, int ewLeft, int snStraight, int snLeft)
{
	CacSignalGreen(crossID, cycleTime, ewStraight, ewLeft, snStraight, snLeft);

	// 写入新的信号周期
	Cross_Array[crossID]->Controller->Init_Control_Info.Cycle_Time = cycleTime;

	// 写入每个相位的持续和开始时间
	for (int j = 0; j < MAX_PHASE_NUMBER; j++)
	{
		Cross_Array[crossID]->Controller->Init_Control_Info.Phase_Info_Array[j].Green_Percent = newPhaseInfo[j].greenPercent;
		Cross_Array[crossID]->Controller->Init_Control_Info.Phase_Info_Array[j].Green_Start_Time_Percent = newPhaseInfo[j].greenStartPercent;
		Cross_Array[crossID]->Controller->Init_Control_Info.Phase_Info_Array[j].Green_Duration_Steps = newPhaseInfo[j].greenDurationSteps;
		Cross_Array[crossID]->Controller->Init_Control_Info.Phase_Info_Array[j].Green_Start_Step = newPhaseInfo[j].greenStartStep;
	}

	//改变信号控制方案标志为：true
	Change_Signal_Or_Not = true;
}

bool SetVehicleGeneratingModel(int LinkID, int model, int demand, double extraParams) {
	std::unique_ptr<VehGeneratingInterval> interval = VehicleGenModel::from(model, demand, extraParams);

	if (!interval || !Link_Array[LinkID]->Origin_Array[0]) {
		return false;
	}

	Link_Array[LinkID]->Origin_Array[0]->Set_Vihecle_Gen_Model(std::move(interval));

	return true;
}

void SetVehicleFollowingModel(int modelID)
{

	switch (modelID)
	{
	case 1:
		Car_Following_Model_Type = 'G';
		break;
	case 2:
		Car_Following_Model_Type = 'D';
		break;
	default:
		Car_Following_Model_Type = 'G';
		break;
	}
}

void SetVehicleRoute(int roadNum, ODParm* od)
{
	for (int i = 0; i < roadNum; ++i)
	{
		int Origin = od[i].orgin;
		int Demand = webParmInfo.flow.at(i).demand;
		FixedODMapOrigin fo{ Origin, Demand };
		for (int j = 0; j < roadNum; ++j)
		{
			int Dest = od[i].dist[j].dest;
			float Prob = od[i].dist[j].percent;
			Fixed_OD_Map.emplace(fo, FixedODMapDest{ Dest, Prob });
		}
	}
}

void SetChangeLaneModel(int modelID)
{
	switch (modelID)
	{
	case 1:
		Change_Lane_Model_Type = 'U';
		break;
	case 2:
		Change_Lane_Model_Type = 'A';
		break;
	default:
		Change_Lane_Model_Type = 'U';
		break;
	}
}
