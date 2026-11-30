// Guidance.cpp: implementation of the CGuidance class.
//
//////////////////////////////////////////////////////////////////////
#include "pch.h"
#include "Guidance.h"
#include "Global.h"

CGuidance::CGuidance(int guidance_id, int link_id)
{
	Last_Refresh_Time = INITIAL_VALUE_OF_LAST_REFRESH_TIME;
	Link_ID = link_id;
	Guidance_ID = guidance_id;
	Received_Gudiance_Times = 0;
	Received_New_Guidance_Info = false;

	memset((char*)&Current_Guidance_Info, -1, sizeof(Current_Guidance_Info));
	memset((char*)&Received_Guidance_Info, -1, sizeof(Received_Guidance_Info));
}