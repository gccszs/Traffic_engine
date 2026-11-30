#include "pch.h"
#include "RCross.h"

CRCross::CRCross(void)
	:ACross()
{
}

CRCross::~CRCross(void)
{
}

int CRCross::Find_Connected_Link(CLink* p)
{
	int i;
	for (i = 0; i < 8; i++)
	{
		if (Connected_Link[i] == p->Object_ID)
			return 1;
	}
	return 0;
}