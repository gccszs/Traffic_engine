// Cross.cpp: implementation of the CCross class.
//
//////////////////////////////////////////////////////////////////////

#include "pch.h"
#include "CTCross.h"
//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////

CTCross::CTCross()
	:ACross()
{
}

CTCross::~CTCross()
{

}

int CTCross::Find_Connected_Link(CLink* p)
{
	int i;
	for (i = 0; i < 6; i++)
	{
		if (Connected_Link[i] == p->Object_ID)
			return 1;
	}
	return 0;
}
