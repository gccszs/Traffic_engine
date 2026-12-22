#pragma once
#include "MyObject.h"
#include "Setting.h"
#include "Guidance.h"
#include "Detector.h"
#include "Point.h"
#include "MarginalPoint.h"
#include <map>
#include <vector>

class COrigin;
class CDest;
struct Struct_BaseLine;
class CLink : public CMyObject
{
public:
	CMyObject* Start_Object;
	CMyObject* End_Object;
	CDetector* Detector_Array[MAX_DETECTOR_NUMBER];   //Detector_Array[0] intersection detector
	int Origin_Number;
	CDest* Dest;
	COrigin* Origin_Array[MAX_ORIGIN_NUMBER];
	CGuidance* guidance;
	int Limited_Speed;
	bool Is_Dest;
	bool Is_Origin;
	int Road_Id; // on this road
	int Path_Id; // curve points
	bool Is_Curve;
	bool Explicit_Layout = false;
	double Lane_Width = LANE_WIDTH;
	bool Explicit_Approach = false;
	int Explicit_Signal_Slot = -1;
    // Multiple exits may share a turn class but have different entry lanes.
    struct Movement {
        char turn;
        std::vector<int> lanes;
    };
    std::map<int, Movement> Explicit_Movements; // keyed by target link
	int Next_Left_Link;            //next link id, if turn left on this link
	int Next_Straight_Link;
	int Next_Right_Link;
	int Next_UTurn_Link;
	int Next_ROne_Link;               //for round cross
	int Next_RTwo_Link;
	int Next_RThree_Link;
	int Next_RFour_Link;
	int Queue_Length_0_for_Control;
	int Queue_Length_1_for_Control;
	int Queue_Length_2_for_Control;
	int Queue_Length_0_for_Guidance;
	int Queue_Length_1_for_Guidance;
	int Queue_Length_2_for_Guidance;
	bool isShowGuidanceBoard;
	int Lane_Number;
	int On_Link_Veh_Number;
	double Sum_Of_Speed;

	int Time_Distribution_Type; //add 2022 旅行时间概率分布类型
	double Time_Distribution_P1; //add 2022 旅行时间概率分布参数1
	double Time_Distribution_P2; //add 2022 旅行时间概率分布参数2

	int Current_On_Link_Time;          // real on-link time for guidance information
	Cpoint Leftest_Line_Start;
	Cpoint Leftest_Line_End;
	std::vector<Cpoint> Lane_Start_Point;                //coordinate of start point of every lane line
	std::vector<Cpoint> Lane_End_Point;
	Cpoint Rightest_Line_Start;                //coordinate of start point of far right line of this link
	Cpoint Rightest_Line_End;
	std::vector<Cpoint> Lane_Middle_Start_Point;   //coordinate of start points of every middle line of lane
	std::vector<Cpoint> Lane_Middle_End_Point;
private:
	void Enlarge_Element_Link(Cpoint*, Cpoint*);// add by Luo
public:
	CLink(CMyObject*, CMyObject*);
	void Enlarge_Curve_Link(Struct_BaseLine& sb);
	void Add_Origin(COrigin* An_Origin);
};