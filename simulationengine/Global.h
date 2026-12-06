#pragma once
#include "pch.h"
#include <vector>
#include <map>
#include <deque>
#include <iostream>
#include "ConflictArea.h"
#include "Structure.h"
#include "SimFun.h"
#include "MarginalPoint.h"
#include "ACross.h"
#include "Cross.h"
#include "CTCross.h"
#include "RCross.h"
#include "Link.h"
#include "Lane.h"
#include "CrossLane.h"
#include <string.h>
#include <boost/format.hpp>
#include <boost/algorithm/string.hpp>
#include <mutex>
#include "VehicleGenerating.h"
#include "Origin.h"
#include <fstream>
#include <iostream>

class CConflict_Area;

// 示例使用时请删除
// 一维数组
extern std::vector<double> myVec;
// 二维数组
extern std::vector<std::vector<StructFixedOd>> fixedOdMap;
// 示例使用时请删除
/*
	地图中的结构体
*/
struct Struct_BaseLine
{
	int m_baseLineID;
	int m_anchorCount;
	int* m_anchors; //0-x,1-y
	int m_length;
};
/*
	kafka
*/
extern std::mutex csVehicle;
extern std::mutex csPhase;
extern std::string kafBroker;
extern bool kafStop;
extern std::deque<string> vehicleBufQue;
extern std::deque<string> phaseBufQue;
//extern KafSend* mKafSend;
/*
	地图路径
*/
extern string Open_File_PathName;
#ifndef _WINDLL
// 仿真配置文件(原webparam) 2021.11
extern string Config_File_PathName;
#endif
/*
	线程标示（2020.10，9，因引擎迁移，实际没有作用）
*/
extern int blockThreadSt;
/*
	系统中的一些设定
*/
extern int Checking_Region;//检查区域中的车辆编号。if in the "CHECKING_REGION", which begin from the beginning of link //如果在“检查区域”中，则从Link的开头开始
/*
	根据模型选择，确定的地图属性
*/
extern int Max_Lane_Cell_Number;
extern int Meter_Per_Cell;
extern int Pixel_Per_Cell;
/*
	从地图中简介获取，需要处理核心的属性
*/
extern CMarginalPoint* MarginalPoint_Array[MAX_MARGINALPOINT_NUMBER];
extern ACross* Cross_Array[MAX_CROSS_NUMBER];
extern CLink* Link_Array[MAX_LINK_NUMBER];
extern CMyObject* Node_Relation[MAX_MARGINALPOINT_NUMBER + MAX_CROSS_NUMBER][MAX_MARGINALPOINT_NUMBER + MAX_CROSS_NUMBER];	// table for network data; Max_Cross_Number is for intersection, the other for marginal points; filled based on user's input
extern CLane* Lane_Array[MAX_LINK_NUMBER][MAX_LANE_NUMBER];
extern CCross_Lane* Cross_Lane_Array[MAX_CROSS_NUMBER][MAX_CROSS_LANE_NUMBER];
extern CConflict_Area* Conflict_Area_Array[MAX_CROSS_NUMBER][MAX_CONFLICT_AREA_NUMBER];
extern Struct_BaseLine BaseLine_Array[MAX_LINK_NUMBER / 2];
/*
	根据地图直接获得的属性
*/
extern int G_Link_Number;
extern int G_Cross_Number;
extern int G_MarginalPoint_Number;
extern int G_Lane_Number;
extern int G_BaseLine_Number;
extern int G_Demand_Number;
extern int G_FixedOD_Number;
extern double Demand_Array[MAX_DEMAND_NUMBER][2];
extern Struct_FixedOD FixedOD_Array[MAX_FixedOD_NUMBER];
extern Struct_New_Phase newPhaseInfo[MAX_PHASE_NUMBER];
/*
	仿真时间相关、改变信号控制方案标志
*/
extern int simu_time;
extern bool Change_Signal_Or_Not;
extern char Current_Control_Type;

/*
	关于前端地图配置参数
*/
extern webParm webParmInfo;
extern std::multimap<FixedODMapOrigin, FixedODMapDest> Fixed_OD_Map;
/*
	最短路径
*/
extern Struct_Shortest_Path* Shortest_Path_Array[MAX_LINK_NUMBER][MAX_LINK_NUMBER];
/*
	其它
*/
extern bool IS_HISTORY_MODEL; //可能是用于区分历史xml格式的, 以前的xml是路网和OD在一个文件里, 现在的是分成两个文件了
extern string m_GSimID;//设置全局变量——仿真ID
/*
	车辆
*/
extern bool Slider_Demand_or_Not;
extern int Current_Slider_Demand;   //unit is veh/min
char Explicit_Signal_Color(int link, int step);
bool Allows_Explicit_Turn(int link, int lane, int next);
bool Have_Space_In_Target_Lane(int Link_ID, int Lane_ID, int Cell_ID);

// add 2024.1.16
// 以前的逻辑车辆驶出路网后并没有从内存中删除...
// 仿真步骤多的话内存肯定会爆炸 现添加从内存中删除车辆的逻辑

struct VEHINFO
{
	int veh_id;			//车辆ID
	bool is_in_network;	//是否还在路网中
	CVeh* p_veh;		//车辆类
};

extern std::list<VEHINFO> g_all_vehs;	// 当前所有的车辆
extern int Total_Veh_Number;			// 生成的车辆总数量 TODO: 当前是通过此值来设置车辆ID的, 无法重用且 超过int上限(32767)会溢出 有安全隐患, 之后再改
extern int Out_Veh_Number;				// 驶出路网的车辆数量

extern int Current_Demand;   //unit is veh/min
extern char Car_Moving_Model_Type;
int Get_Min_Value(int a, int b);
extern double CA_P;
extern double CA_P2;
extern char Car_Following_Model_Type;
extern char Change_Lane_Model_Type;
extern int Entering_Boundry;
/*
	仿真控制标志
*/
extern bool Is_Simu_Go_A_Step;
enum winSignal { START, STOP, PAUSE, RESUME, SET2NULL };//仿真准备完成后发送仿真停止、暂停、恢复信号。SET2NULL为置位信号
extern winSignal mSignal;
extern int eachSetStep;//每次设置的仿真步数
extern bool Is_Sim_Started;
extern int Start_Simu_Time;
extern bool Yellow_Intersection;
/*
	函数
*/
void CacSignalGreen(int crossID, int cycleTime, int ewStraight, int ewLeft, int snStraight, int snLeft);		// 计算信号配时参数
double Point_Distance(Cpoint a1, Cpoint a2);
double Point_Distance(double x1, double y1, double x2, double y2);
Cpoint Get_Middle_Point(Cpoint point1, Cpoint point2);
// Returns caller-owned result, or nullptr for invalid/unreachable/oversize routes.
// D: cell count, T: current link time, R: supplied time array. Cost excludes boundary links.
// Shortest_Path_Type retains legacy encoding (R=1, D/T=0); routes always end in -1.
// Connectivity derives from typed link endpoints, independent of legacy Node_Relation offsets.
Struct_Shortest_Path* Shortest_Path(char Type, int Start_Link_ID, int End_Link_ID, int* Link_Time_Array);
int Get_Random_Number(int Min, int Max);
bool True_Or_False(double Prob, int Max_Value);
Struct_Shortest_Path* Get_Shortest_Path(int Start_Link_ID, int End_Link_ID);
double Get_Lane_Travel_Time(int Link_ID,int Lane_ID);//add 20211229 计算lane平均旅行时间
double Get_Link_Travel_Time(int Link_ID);//add 20211229 计算Link平均旅行时间
void createLogFile(string SimID);
void logOut(string logContent);
void initInfoLogOut(string MapPath, string SimID, string kafIP, webParm* web);
/*
	Kafka相关
*/
//extern KafSend* mKafSend;

