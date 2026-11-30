#include "pch.h"
#include "RoadBase.h"

RoadBase::~RoadBase(void)
{
}

RoadBase::RoadBase(unsigned long long ID, unsigned int roadType)
	: roadPosition(0, 0)
	, roadID(0)
{
	roadID = ID;
	this->roadType = roadType;
}

MyPointListType::iterator RoadBase::GetAnchorListHeadPosition()
{
	return this->anchorpoints.begin();
}

MyPointListType::iterator RoadBase::GetAnchorListEndPosition()
{
	return this->anchorpoints.end();
}

unsigned int RoadBase::GetAnchorListCount()
{
	return this->anchorpoints.size();
}

void RoadBase::SetAnchorList(const MyPointListType& pointlist)
{
	this->anchorpoints = pointlist;
}

void RoadBase::Push_backToAnchorList(const MyPoint& point)
{
	this->anchorpoints.push_back(point);
}

unsigned long long RoadBase::GetRoadID()
{
	return this->roadID;
}

void RoadBase::SetRoadID(unsigned long long id)
{
	roadID = id;
}

unsigned int RoadBase::GetRoadType()
{
	return this->roadType;
}

