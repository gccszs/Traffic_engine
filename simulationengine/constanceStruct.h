#pragma once
#include "pch.h"
#include "Global.h"
/**************************************************************************
每一步仿真需要存储的车辆相关的数据的结构
**************************************************************************/
typedef struct VehiclePersistantStruct
{
	unsigned  laneID;
	unsigned direction;
	unsigned correctFlag;
	unsigned inCrossFlag;
	double speed;
	double acceleration;
	double distanceOnRoad;
	double xPosition;
	double yPosition;
	double zPosition;
	unsigned long vehicleID;
	unsigned long roadID;
	unsigned long crossID;
	unsigned long stepNum;	
	string simID;
};

/************************************************************************
每一步仿真需要存储的交通灯相关的数据结构
************************************************************************/
typedef struct PhasePersistantStruct
{
	unsigned phaseId;
	unsigned color;    //0-green,1-yellow,2-red
	float xPosition;
	float yPosition;
	unsigned stepNum;
	//unsigned long simID;
	string simID;
};


/***********************************************
每一步仿真需要存储的道路相关的数据结构
***********************************************/
typedef struct RoadPersistantStruct
{
	unsigned direction;
	unsigned stepNum;
	unsigned int vehicleInSum;
	unsigned int vehicleOutSum;
	unsigned long roadID;
	unsigned long simID;
	char roadName[64];
};

/***********************************************
每一次仿真需要存储的仿真相关的结构。
***********************************************/
typedef struct SimulationPersistanceStruct
{
	//	char simStartTime[32];
	//	char simStopTime[32];
	//	unsigned long simStepSum;
	unsigned long simID;
	//	char mapFile[64];
	//	char ODFile[64];
	//	char vehicleModels[512];
	char simTitle[64];
};