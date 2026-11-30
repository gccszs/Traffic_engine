#pragma once
#include "MyObject.h"

class CMarginalPoint : public CMyObject
{
public:
	CMarginalPoint();
	virtual ~CMarginalPoint();
public:
	int Connected_Segment_Number;
};