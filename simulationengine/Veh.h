#pragma once

#include "Link.h"
#include "Setting.h"
#include "Lane.h"
#include "CrossLane.h"
#include "ConflictArea.h"
#include "Structure.h"
#include "constanceStruct.h"
extern int Re_Route_Number;

struct VEHINFO;
class CVeh
{
public:
	VEHINFO* registration = nullptr; // stable list node, owned by the current simulation
	int Veh_Type;
    static constexpr double CoachLengthM = 14.0;
    double BodyLengthM() const { return Veh_Type == 3 ? CoachLengthM : VEHICLE_LENGTH; }
    int merge_tail_cross = -1;
    const char* junction_wait = nullptr;
    int blocking_vehicle = -1;
    int metered_since = -1;
    int junction_arrival = -1;
    bool junction_requested = false;
    int last_lane_change = -100;
    bool TryMobil(int link, int lane, int cell, int next, double speed, bool required);
    int trial_origin_ordinal = 0;
    int merge_wait_steps = 0;
    int tail_block_steps = 0;
    int last_tail_leader = -1;
    int last_tail_block_step = -1;
    bool MergeTailInCross(int cross) const;
    bool MergeConnectorOccupied() const;
    double MergeApproachSpeed(int link, int lane, int cell, double proposed) const;
    bool MergeOutletRoom(int link, int lane, int from_cross);
    bool RoadFootprintRoom(int link, int lane, int cell, double clearance = 2.5) const;
    int ExitCell(int link, int lane) const;
    bool ApproachIsGreen(int link) const;
    // Fractional progress in road cells. Intersection cells use a different pitch.
    double road_remainder = 0.0;
    int RoadAdvance(double speed) const;
	int Driver_Type;
	double Rely_param;
	int Current_Route_Array[MAX_ROUTE_LENGTH];	//route composed of link id, -1 means no link.
	int Current_Route_Dist;//add 2022 目前路径的总长度
	std::vector<int> Link_Travel_Time_Array;//add 2022 车辆预估旅行时间数组
	int Current_Link_Index;                                        //index corresponding to the element in Current_Route_Array[], Current_Route_Array[Current_Link_Index] indicates current Link ID
	std::vector<int> Dest_Lane;                    //the lane that driver intend to change to
	int Veh_State;                                                      //the type of the lane vehicle is on. C: crossing; R: link
	int Return_Lane_ID;                                             //the lane id marked for coming back when passing another car.        the function of passing is not realized.
	int Start_Link_ID;
	int End_Link_ID;
	int Receive_Guidance;                                     //-1: don't receive guidance info; 0: received but don't follow; 1: received and follow
	int Detected_Flag;
	int Cross_Move_Check_Time;                          //used for checking if the vehicles in this crossing have been processed in this simulation step
	int Waiting_Time;
	int Veh_ID;
	char Veh_Color;
	int Dest_Lane_Number;
	int Simutime_Passing_Detector_Middle;
	double Max_Speed_Percent;
	int Max_Speed;

	int Link_Loc;               //vehicle's current location and speed
	int Lane_Loc;
	double Cur_Spd;
	int Cell_Loc;
	double Last_Spd;
	int Last_Cell_Loc;
	bool Freshman;    //symbol for if it has been recorded by trajectory.
	bool Re_Route_Flag;//是否重新进行了路径选择

	//2024.12.1 用于判断车辆是否在Cross中以及所在CrossID\CrossLaneID\CrossCellID
	bool is_in_cross;
	int cross_id;
	int cross_lane_id;
	int cross_cell_id;

public:
	CVeh(int Veh_ID, int Veh_Type, int Start_Cell_ID, int Start_Link_ID, int End_Link_ID, Struct_Shortest_Path* Shortest_Route_Path);
	virtual ~CVeh();
	void Veh_On_Link(int Cross_id, int Link_ID, int Lane_ID, int Cell_ID);
	void Drive_on_Dest_Lane(int Link_ID, int Lane_ID, int Cell_ID);
	void Drive_not_on_Dest_Lane(int Link_ID, int Lane_ID, int Cell_ID);
	void Dynamic_Route(int Link_ID, int Lane_ID, int Cell_ID);	//add 2021.12 动态路径规划
	void Set_Time_Array(int* Time_Array);//add 2021.12 设置随机时间
	double Change_Lane_Model(int Link_ID, int Lane_ID, int Cell_ID, int Cur_Location, double Cur_Speed);
	int Follow_Guidance_or_Not(int Link_ID);
	bool Change_Route(int Current_Link_ID, int Next_Link);
	bool Change_Dest(int Current_Link_ID, int Next_Link);     //after a long time waiting, change destination
	void Enter_Cross(int Link_ID, int Lane_ID, int Cell_ID, int Cross_Lane_ID);
	bool Veh_Run_on_Link(int Start_Link_ID, int Start_Lane_ID, int Start_Cell_ID, int End_Link_ID, int End_Lane_ID, int End_Cell_ID, double New_Speed, int Out_Put_Flag);
	CVeh* Get_Front_Veh_on_Link(int Link_ID, int Lane_ID, int Cell_ID, int Last_Cell_ID);
	int Distance_Between_Front_Veh(int Link_ID, int Lane_ID, int Cell_ID);
	CVeh* Delete_Current_Link_Cell_Veh(int Link_ID, int Current_Lane_ID, int Current_Cell_Position);
	CVeh* Delete_Current_Cross_Cell_Veh(int Cross_id, int Cross_Lane_ID, int Cell_ID);
	int Change_Lane(int Link_ID, int Lane_ID, int Cell_ID, int Cur_Location, double Cur_Speed);
	int Get_Lane_Number_to_Dest_Lane(int Current_Lane_ID);
	int Get_Nearest_Dest_Lane_ID(int Current_Lane_ID);
	bool Decide_Change_Lane(int Cell_ID);
	int Get_Dest_Lane(int Lane_ID);
	void Veh_in_Cross(int Cross_ID, int Cross_Lane_ID, int Cell_ID);
	void Enter_Link(int Cross_id, int Cell_ID, int Cross_Lane_ID);
	void Enter_Link(int Current_Link, int Current_Lane, int Current_Cell, int Next_Link, int Next_Lane);
	void Veh_Run_in_Cross(int Cross_ID, int Start_Cross_Lane_ID, int Start_Cell_ID, int End_Cross_Lane_ID, int End_Cell_ID);
	int Move_Veh_in_Cross(CVeh* p, int Cross_id, int Cross_Lane_ID, int Move_Cell_ID, int Out_Put_Flag);
	int Move_Veh_on_Link(CVeh* p, int Move_Link_ID, int Move_Lane_ID, int Move_Cell_ID);      //Line_Serial_Number,Cell_Serial_Number)
	int Response_to_Guidance(int Link_ID);
	void Set_Dest_Lane();            //set destination lane
	void Set_Dest_Lane(int Link_ID);	//overload, used when generating vehicle
	double Set_Max_Speed_Percent();
	int Set_Init_Speed(int Start_Cell_ID);
	void Set_Veh_Color();
	void Set_On_Link_Max_Speed(int Link_ID);
	bool Dest_Lane_or_Not(int Lane_Number, int Lane_ID);
	double Get_Cur_Speed(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed);
	int Get_Cur_Location(int Cur_Loc, double Cur_Spd, int FrontVeh_Loc, double Max_Speed); // int FrontVeh_Loc, double Max_Speed use for Newell
	bool Leave_Net_Or_Not(int Link_ID, int Lane_ID, int Start_Cell_ID, int End_Cell_ID);
	bool Able_To_Enter_Cross(int Link_ID, int Lane_ID, int Cell_ID, int Supposed_End_Cell_ID);
	int Choose_Cross_Lane(int Cross_ID, int Current_Link_ID, int Current_Lane_ID);
	bool Have_Space_Next_Link(int Front_Cross_ID, int Front_Cross_Lane_ID);
	void After_Long_Time_Waiting(int Link_ID, int Lane_ID);      //vehicle has wait for a long time in no-destination lane
	int Get_Wait_Cell_ID(int Link_ID, int Lane_ID);
	void Update_Loc_And_Spd(CVeh* p, int New_Link_ID, int New_Lane_ID, int New_Cell_ID, double New_Speed, int Out_Put_Flag);
	int Get_Turn_Direction(int Current_Link_ID, int Next_Link_ID);
	int Get_Veh_Number_In_Checking_Region(int Link_ID, int Lane_ID, int Region);
	void Clear_Dest_Lane_Array();          //before entering next link, clear Dest_Lane_Array[]
	void Update_Loc_And_Spd(CVeh* p, double New_Speed);   //used in intersection
	bool Able_To_Pass_Left_Through_Conflict(int Cross_Lane_Turn_Direction, int Cross_ID, CCell* Current_Cell, CCell* Prob_Next_Cell);
	bool Able_To_Pass_Through_Through_Conflict(int Cross_ID, CCell* Next_Cell);
	bool Enter_Conflict_Area_or_Not(int Cross_Lane_Type, int Cross_ID, CCell* Next_Cell);
	int Get_Entering_Conflict_Area_ID(int Cross_Lane_Type, int Conflict_Area_Flag, int Cross_ID, CCell* Next_Cell);
	bool Conflict_Occupied_or_Not(int Cross_Lane_Type, int Cross_ID, int Conflict_Area_ID);
	bool Priority_or_Not(int Cross_Lane_Type, int Cross_ID, CCell* Current_Cell, int Conflict_Area_ID);	//used in determining who go first in front of a conflict
	bool Platoon_or_Not(int Cross_ID, CCell* Current_Cell);
};

