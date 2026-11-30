#include "pch.h"
#include "Cross.h"
//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////

CCross::CCross()
	:ACross()
{
	int i;
	for (i = 0; i < 2 * MAX_ENTER_LINK; i++)
	{
		Cross_Point[i].x = -1;
		Cross_Point[i].y = -1;
	}

	Conflict_Area_Number = 0;
}
CCross::~CCross()
{

}
int CCross::Find_Connected_Link(CLink* p)
{
	int i;
	for (i = 0; i < 8; i++)
	{
		if (Connected_Link[i] == p->Object_ID)
			return 1;
	}
	return 0;
}