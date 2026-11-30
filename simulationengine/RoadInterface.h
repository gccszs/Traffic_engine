#pragma once

class RoadInterface
{
public:
	virtual unsigned int GetRoadType() = 0;
	virtual unsigned long long GetRoadID() = 0;
	virtual float GetRoadLength() = 0;

	virtual ~RoadInterface() {};
};