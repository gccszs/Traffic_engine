// Phase.cpp: implementation of the CPhase class.
//
//////////////////////////////////////////////////////////////////////

#include "pch.h"
#include "Phase.h"
#include "Global.h"

//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////

CPhase::CPhase()
{
    Green_Percent = 0;
    Cycle_Time = 0;
    Green_Start_Time = 0;
    Phase_ID = -1;
    Phase_Last_Refresh_Time = 0;
    Direction = -1;
    Last_Color = 'R';
    for (int i = 0; i < LINK_IN_ONE_PHASE; ++i) Connect_Link_Array[i] = -1;
}

CPhase::~CPhase()
{

}

CPhase::CPhase(int phase_id, int green_percent, int direction, int cycle_time, int green_start_time_percent, int connect_link_array[])
{
	Phase_ID = phase_id;
	Green_Percent = green_percent;
	Cycle_Time = cycle_time;
	Green_Start_Time = int(cycle_time * green_start_time_percent / 100);
	Direction = direction;
	Last_Color = 'N'; //上次颜色，没有颜色，初始
	Phase_Last_Refresh_Time = 0;
	for (int i = 0; i < LINK_IN_ONE_PHASE; i++)
		Connect_Link_Array[i] = connect_link_array[i];
}

void CPhase::Set_Green_Percent(int New_Green_Percent)
{
	Green_Percent = New_Green_Percent;
}


void CPhase::Set_Cycle_Time(int New_Cycle_Time)
{
	Cycle_Time = New_Cycle_Time;
}


void CPhase::Set_Green_Start_Time(char New_Green_Start_Time_Percent)
{
	Green_Start_Time = int(Cycle_Time * New_Green_Start_Time_Percent / 100);
}


char CPhase::Get_Current_Color()
{
	if (external_signal_ && external_signal_->enabled()) return external_signal_->color(external_phase_slot_, simu_time);
	if (Cycle_Time <= 0) return 'R';
	char Current_Color = '0';
	int Green_Time;
	int Time_in_Phase;

	Time_in_Phase = (simu_time - Phase_Last_Refresh_Time) % Cycle_Time;
	Green_Time = int(Green_Percent * Cycle_Time / 100);


	if (Time_in_Phase < Green_Start_Time)    //绿灯开始之前是红灯
	{
		Current_Color = 'R';
	}
	if (Green_Start_Time <= Time_in_Phase && Time_in_Phase < Green_Start_Time + Green_Time)
	{
		Current_Color = 'G';
	}
	if (Green_Start_Time + Green_Time <= Time_in_Phase)
	{
		Current_Color = 'R';
	}

	return Current_Color;
}

int CPhase::Get_Left_Time()
{
	if (external_signal_ && external_signal_->enabled()) {
		auto state = external_signal_->state(simu_time);
		if (state.earliest_switch_time < 0) return 0; // Occupancy-dependent clearance has no known end yet.
		if (state.stage == "green") return state.earliest_switch_time > simu_time ? state.earliest_switch_time - simu_time : 0;
        const int green_start = state.earliest_switch_time - SafeSignalControl::kMinGreen;
        if (state.stage == "initial_hold") return green_start - SafeSignalControl::kYellow - SafeSignalControl::kAllRed - simu_time;
        if (state.stage == "yellow") return green_start - SafeSignalControl::kAllRed - simu_time;
        return green_start - simu_time;
	}
	if (Cycle_Time <= 0) return 0;
	int Left_Time = -1;
	int Green_Time;
	int Current_Color;
	int Time_in_Phase;

	Time_in_Phase = (simu_time - Phase_Last_Refresh_Time) % Cycle_Time;
	Green_Time = int(Green_Percent * Cycle_Time / 100);
	Current_Color = Get_Current_Color();

	if (Time_in_Phase < Green_Start_Time)    //绿灯开始之前是红灯
	{
		Left_Time = Green_Start_Time - Time_in_Phase;
	}
	if (Green_Start_Time <= Time_in_Phase && Time_in_Phase < Green_Start_Time + Green_Time)
	{
		Left_Time = Green_Start_Time + Green_Time - Time_in_Phase;
	}
	if (Green_Start_Time + Green_Time <= Time_in_Phase && Time_in_Phase < Cycle_Time)   //Time_in_Phase 属于[0, Cycle_Time-1]
	{
		Left_Time = Cycle_Time - Time_in_Phase;
	}

	return Left_Time;
}


Info_Light_Color_and_Time CPhase::Get_Phase_LCT()  //Phase_ID 相位在Contoller中的序号
{
	extern char Current_Control_Type;
	Info_Light_Color_and_Time LCT;

	if (external_signal_ && external_signal_->enabled()) {
		LCT.Light_Color = Get_Current_Color();
		LCT.Left_Time = Get_Left_Time();
		return LCT;
	}
	if (Cycle_Time <= 0) { LCT.Light_Color = 'R'; LCT.Left_Time = 0; return LCT; }
	if (Current_Control_Type == 'N')
	{
		LCT.Left_Time = 1000;
		LCT.Light_Color = 'G';
		return LCT;
	}

	int Time_in_Phase;     //相位中的时间
	Time_in_Phase = (simu_time - Phase_Last_Refresh_Time) % Cycle_Time;        //0---Cycle_Time-1

	LCT.Light_Color = Get_Current_Color();
	LCT.Left_Time = Get_Left_Time();

	return LCT;
}

void CPhase::Set_Phase_Last_Refresh_Time()
{
	Phase_Last_Refresh_Time = simu_time;
}

int CPhase::Get_Phase_ID()
{
	return Phase_ID;
}
