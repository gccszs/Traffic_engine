#pragma once

struct Info_Light_Color_and_Time
{
	char Light_Color;
	int Left_Time;
};

#include "Setting.h"
#include "SignalControl.h"

class CPhase
{
	friend class CController;
private:
	SafeSignalControl* external_signal_ = nullptr;
	int external_phase_slot_ = -1;
	int Green_Percent;        // green time/cycle
	int Cycle_Time;
	int Green_Duration_Steps = -1;
	int Green_Start_Time;   //start time of green light
	int Phase_ID;                //ID in a controller
	int Phase_Last_Refresh_Time;
	void Set_Green_Percent(int New_Green_Percent);
	void Set_Cycle_Time(int New_Cycle_Time);
	void Set_Green_Start_Time(char New_Start_Color);
	void Set_Phase_Last_Refresh_Time();

public:
	int Connect_Link_Array[LINK_IN_ONE_PHASE];
	int Direction;
	CPhase();
	CPhase(int phase_id, int green_percent, int direction, int cycle_time, int green_start_Time, int connect_link_array[]);
	virtual ~CPhase();
	void Set_Fixed_Window(int cycle, int start, int duration);
	int Green_Window_Elapsed() const;
	char Get_Current_Color();
	int Get_Left_Time();
	Info_Light_Color_and_Time Get_Phase_LCT();
	int Get_Phase_ID();
	char Last_Color;
};

