#pragma once
#include "ACross.h"
class CRCross :
	public ACross
{
public:
	CRCross(void);
	~CRCross(void);
	virtual int Find_Connected_Link(CLink* p);  //search link *p, if p is in Connected_Link[], return 0--false
};
