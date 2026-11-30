#pragma once
#include "BoostgraphDef.h"
#include "Constance.h"
#include <list>
class Vehicle;

class IterCollect
{
public:
	IterCollect() {}
	IterCollect(RoadVertex rv, PathVertex pv, std::list<Vehicle*>::iterator carit,
		std::list<Vehicle*>::iterator caritb, std::list<Vehicle*>::iterator carite)
		:m_RoadVertex(rv)
		, m_PathVertex(pv)
		, m_CarIter(carit)
		, m_CarIterBegin(caritb)
		, m_CarIterEnd(carite)
	{

	}

	IterCollect(RoadVertex rv, PathVertex pv)
		:m_RoadVertex(rv)
		, m_PathVertex(pv)
	{

	}
	/*************************************************
	存放某条道路的描述符。
	*************************************************/
	RoadVertex m_RoadVertex;

	/*************************************************
	存放道路中某个车道的描述符。
	*************************************************/
	PathVertex m_PathVertex;

	/*************************************************
	存放某个道路的某条车道上存放的车辆的迭代器。
	*************************************************/
	std::list<Vehicle*>::iterator m_CarIter;

	/*************************************************
	存放某个道路的某条车道上存放的车辆的迭代器头。
	*************************************************/
	std::list<Vehicle*>::iterator m_CarIterBegin;

	/*************************************************
	存放某个道路的某条车道上存放的车辆的迭代器尾。
	*************************************************/
	std::list<Vehicle*>::iterator m_CarIterEnd;

	/*************************************************
	存放某车辆刚走过的车辆路径坐标的迭代器。
	*************************************************/
	MyPointListType::iterator m_pathPointIter;
};