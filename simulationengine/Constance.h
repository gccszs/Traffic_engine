#pragma once
#include <list>
#include "MyPoint.h"

using namespace std;

class RoadBase;

typedef list<MyPoint> MyPointListType;

typedef list<RoadBase*> RoadBaseListType;


/********************************************************
道路行驶方向规则。
********************************************************/
const unsigned int RIGHT_RULE = 0;
const unsigned int LEFT_RULE = 1;