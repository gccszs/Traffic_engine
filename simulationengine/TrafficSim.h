#pragma once
#include <iostream>
#include "SimFun.h"
#include "Constance.h"
#include "Simulation.h"
#include "ODTable.h"
#include "MapFile.h"
using namespace std;
/************************************************
交通仿真子节点调用的入口类，为一个单例类。
************************************************/

class TrafficSim
{
private:
	/**************************************************
	生成仿真引擎。
	**************************************************/
	void CreateSimulationEngine();
public:
	/************************************************
	获取该类实例的方法。
	************************************************/
	inline static TrafficSim* GetTrafficSimInstance()
	{
		if (s_pTrafficSimInstancePtr == 0)
		{
			s_pTrafficSimInstancePtr = new TrafficSim();
		}
		return s_pTrafficSimInstancePtr;
	}
	/************************************************************************/
	/* Prepare for new kernel -- wayne                                      */
	/************************************************************************/
	void PrepareForNewKernel();
	void finalizeLastSim();
private:

	/*************************************************
	单例实例指针。
	*************************************************/
	static TrafficSim* s_pTrafficSimInstancePtr;
	/*************************************************
	Simulation类实例指针。
	*************************************************/
	Simulation* m_pSimulation = nullptr;
	/*************************************************
	存取所有的道路的链表
	*************************************************/
	RoadBaseListType m_lRoadList;


	/*-------------------------其他属性-----------------------------------*/

	/**************************************************
	地图比例尺
	**************************************************/
	float m_mapScale;
	/***************************************************
	driving rule
	***************************************************/
	unsigned m_driveRule;

public:
	/**************************************************
	OD 表。
	**************************************************/
	ODTable m_ODTable;

	map<unsigned long long, list<ODPlace*> > m_ODPlaces;

	bool suspend;

};
