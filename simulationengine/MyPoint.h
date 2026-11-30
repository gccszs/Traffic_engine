#pragma once
class MyPoint
{
public:
	MyPoint(void);
	MyPoint(float x, float y, float z = 0);
	~MyPoint(void);
	float x;
	float y;
	float z;
	MyPoint& operator=(MyPoint&);
	MyPoint& operator+(MyPoint&);
	MyPoint& operator=(const MyPoint&);
};
