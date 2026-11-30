#pragma once
#include "ACross.h"
class CCross :
	public ACross
{
public:
	CCross();
	~CCross();
	virtual int Find_Connected_Link(CLink* p);  //search link *p, if p is in Connected_Link[], return 0--false
};