#pragma once
#include "pch.h"
#include "Point.h"
#include <string>
using namespace std;
class CMyObject //: public CObject
{
public:
	CMyObject();
	virtual ~CMyObject();
	int Object_ID;
	char Object_Type;            //M: marginal link;  C: crossing/intersection;   R: Link
	Cpoint Object_Coodinate;
	string Object_Label;
};