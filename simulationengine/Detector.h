#pragma once

#include "Setting.h"
#include "Communicator.h"
#include "Structure.h"
class CVeh;
/*
	Detector指信号灯
*/
class CDetector
{
public:
	int Link_ID;				//指示的Link
	int Detector_ID;			//
	int Detector_Location;	    //Cell_ID
	int Cross_ID;						//the controller connected this detector located in this crossing
	Struct_Detector detector_info;		//信号灯的一些属性，包括统计部分
	char Detector_Type;					//'Q': queue detector; 'C': crossing detector

	int Average_Delay_Time_0;   //left turn  平均等待时间
	int Average_Delay_Time_1;   //through traffic
	int Average_Delay_Time_2;   //right turn

	int Veh_Sum_0;   //cumulative vehicle count 累计车辆数
	int Veh_Sum_1;
	int Veh_Sum_2;

public:
	//void Detect(double This_Speed, int Turn_Direction);
	CDetector(int link_id, int detector_id, int detector_location);
	//virtual ~CDetector();
	double Calculate_Mean(double Mean, int Amount, double New_Value);
	//void Detector_Run(CVeh *pVeh, int Turn_Direction);
	//void Reset_Detector_Info();
	char Get_Detector_Type(int detector_location);
	//int Get_Detector_Location_On_Link(int link_i, int lane_i);
};
