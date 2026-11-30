#include "pch.h"
#include "MyPoint.h"
#include <string.h>

MyPoint::MyPoint(void)
{
}


MyPoint::MyPoint(float x, float y, float z)
{
	this->x = x;
	this->y = y;
	this->z = z;
}

//MyPoint::MyPoint(MyPoint * point)
//{
//	this->x=point->x;
//	this->y=point->y;
//	this->z=point->z;
//}

MyPoint::~MyPoint(void)
{
}

MyPoint& MyPoint::operator=(MyPoint& point)
{
	memcpy(this, &point, sizeof(point));
	return point;
}

MyPoint& MyPoint::operator=(const MyPoint& pt)
{
	this->x = pt.x;
	this->y = pt.y;
	this->z = pt.z;
	return *this;
}

MyPoint& MyPoint::operator+(MyPoint& point)
{
	this->x += point.x;
	this->y += point.y;
	this->z += point.z;

	return *this;
}