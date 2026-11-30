#pragma once
#include "Structure.h"
class CGuidance
{
private:
	int Guidance_ID;
	int Link_ID;
public:
	int Last_Refresh_Time;
	int Received_Gudiance_Times;
	bool Received_New_Guidance_Info;
	CGuidance(int guidance_id, int link_id);
	Struct_Guidance_Strategy Received_Guidance_Info;
	Struct_Guidance_Strategy Current_Guidance_Info;
};