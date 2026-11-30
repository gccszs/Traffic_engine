#pragma once
#include "ACross.h"

class CTCross :
	public ACross
{
public:
	CTCross(void);
	~CTCross(void);
public:
	virtual int Find_Connected_Link(CLink* p);  //search link *p, if p is in Connected_Link[], return 0--false
};