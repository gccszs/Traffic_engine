#pragma once
#include "Setting.h"
#include "Point.h"
#include <string>
#include <vector>
#include <set>
// 示例使用时请删除
struct StructFixedOd
{
	int origin;
	int dest;
	int demand;
};
// 示例使用时请删除

/*----------------------------------------------------------------*/
/*
	信号灯
*/
struct Struct_Detector
{
	int Link_ID;
	int Detector_ID;
	//以下六项为一些为统计的属性
	int Left_Veh_Number;
	int Straight_Veh_Number;
	int Right_Veh_Number;
	double Left_Speed_Mean;
	double Straight_Speed_Mean;
	double Right_Speed_Mean;
};
struct Struct_CrossPoint
{
	Cpoint FarPoint;
	Cpoint NearPoint;
	int PathId;
	int LinkId;
};
/*-----------------------------------------------------------------*/
/*
	目前？
*/
struct Struct_Control_Received
{
	unsigned char MessageHead;
	int Blank;
	int Cross_ID;
	int Something;
	int Cycle_Time;

	int Blank_1;        //just for occupancy
	int Blank_2;
	int Blank_3;
	int Blank_4;
	int Something_1;
	int Phase_Length_1;
	int Something_2;
	int Phase_Length_2;
	int Something_3;
	int Phase_Length_3;
	int Something_4;
	int Phase_Length_4;
};
/*----------------------------------------------------------------*/
/*
	关于路口信号灯控制系统Controller的关联结构
*/
struct Struct_Phase
{
	int Phase_ID;
	int Green_Percent;
	int Green_Start_Time_Percent;
	int Green_Duration_Steps = -1;
	int Green_Start_Step = 0;
};
struct Struct_Control
{
	int Cross_ID;
	int Cycle_Time;
	Struct_Phase Phase_Info_Array[MAX_PHASE_NUMBER];//宏定义为6，可能指共有6个指示灯周期的相位，即十字路口，对向的相位相同
};
/*-----------------------------------------------------------------*/
/*
	关于Controller和车道及其通知数据的更新
*/
struct Struct_Lane_Update
{
	unsigned char Data_Flag;
	int Lane_ID;
	char Arrived_Veh_Sum;
	char Passed_Veh_Sum;
	int Current_Veh_Sum;
	char Long_Veh_Sum;
	char Mean_Speed;
	char Occupancy;
	char Queue_Length;
	char Queue_Delay_Time;
};
struct Struct_Controllor_Update
{
	int Current_Time[6];
	int Simu_Time;
	int Cycle_Number;
	unsigned char Phase_ID;
	unsigned char Phase_Time;
	unsigned char Effective_Green_Time;
	unsigned char Control_Type;
	unsigned char Is_Control_Good;
	unsigned char Is_Detector_Good;
	unsigned char Is_Loop_Good;
};
struct Struct_Update_Data
{
	int Area_ID;
	int Cross_ID;
	Struct_Controllor_Update controllor_update_info;
	Struct_Lane_Update lane_update_info_array[MAX_LANE_INFO];
};
struct TranStruct_MBC_Detector
{
	unsigned char MessageHead;
	unsigned char SystemMark;
	int DataLength;
	Struct_Update_Data update_data_info;
	unsigned char MessageEnd;
};
/*-----------------------------------------------------------------*/
/*
	关于Guidance数据
*/
struct Struct_Guidance_Strategy
{
	int This_Times;
	int Link_ID;
	int Guidance_Dest_Size;
	int Guidance_Dest[MAX_GUIDANCE_DESTINATION];
	int Turn_Rate[MAX_GUIDANCE_DESTINATION][MAX_TURNING_DIRECTION];
};


/*-----------------------------------------------------------------*/
/*
	最短路径
*/
struct Struct_Shortest_Path
{
	int End_Link_ID;
	int Shortest_Path_Dist;//经过的距离(Cell数量) 起始和终点Link不算
	int Shortest_Path_Type;//add 2022 0-cellnumber 1-traveltime
	int Shortest_Path[MAX_ROUTE_LENGTH];
};
/*-----------------------------------------------------------------*/
/*
	关于od参数
*/
struct FixedODMapOrigin {
	int Origin;
	int Demand;
	bool online;
	std::string input;

	bool operator <(const FixedODMapOrigin& origin) const
	{
		return this->Origin < origin.Origin;
	}
};
struct FixedODMapDest {
	int Dest;
	float Prob;
};
struct Struct_FixedOD
{
	int Origin;
	int Dest;
	int Demand;
};
struct Struct_New_Phase
{
	int greenPercent;
	int greenStartPercent;
	int greenDurationSteps;
	int greenStartStep;
};
/*-----------------------------------------------------------------*/
/*
	关于前端输入配置的地图参数
*/
struct distributionParm
{
	int dest;
	float percent;
};
struct trafficFlowParm
{
	int roadID;	// 需要转换为对应的车辆产生点linkID
	int policy; // 车辆生成模型（当前有0-Uniform（均匀分布），1-Exponential（指数分布），2-Gamma（伽马分布），3-Normal（正态分布））
	double demand; // 车辆生成需求
	double extra; // 额外参数
};
struct ODParm
{
	int orgin;
	std::string inputPath = "";
	distributionParm dist[MAX_ROAD_NUMBER];
};

struct signalParm
{
	int crossID;
	int cycleTime;
	int ewStraight;
	int ewLeft;
	int snStraight;
	int snLeft;
};
struct webParm
{
	int roadNum;
	int laneNum;
	int controllerNum;
	int vehicleFollowModelNum; // 1 - Gipps;2 - IDM; 3 - Newell;
	int vehicleChangeLaneModelNum;	// 1 - 匀加速换道模型； 2 - 自适应加速度换道模型 

	trafficFlowParm flow[MAX_ROAD_NUMBER];
	ODParm od[MAX_ROAD_NUMBER];
	signalParm signal[MAX_SIGNAL_NUMBER];
};
// Keep the exported webParm layout intact for legacy DLL callers.
struct NetworkOD {
    bool roundRobin = false;
    int orgin = -1;
    std::string inputPath;
    std::vector<distributionParm> dist;
};
struct NetworkParameters {
    int roadNum = 0, laneNum = 0, controllerNum = 0;
    int vehicleFollowModelNum = 0, vehicleChangeLaneModelNum = 0;
    std::vector<trafficFlowParm> flow;
    std::vector<NetworkOD> od;
    std::set<int> zeroWeightDestinations;
    std::vector<signalParm> signal;
};
