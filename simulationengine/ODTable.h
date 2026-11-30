#pragma once
#include<map>
#include<queue>
#include"SimTime.h"
using namespace std;

/**********************************************************
定义一个车辆产生时段所包含的属性
**********************************************************/
typedef struct TimeVehicle
{
	//一个车辆产生时段的开始时间，用仿真系统的逻辑时间表示。
	SimTime beginTime;
	//一个车辆产生时段的持续时间，用仿真系统的逻辑秒表示。
	unsigned long duration;
	//一个车辆产生时段产生的车辆数目。
	unsigned long vehicleNum;

	//last vehicle number
	unsigned long lastVehicleNum;

	TimeVehicle(SimTime time, unsigned long dur, unsigned long vnum)
	{
		beginTime = time;
		duration = dur;
		vehicleNum = vnum;
		lastVehicleNum = vehicleNum;
		reIInit();
		//if (vehicleNum == 0)
		//{
		//	timesInOneInterval = 1;
		//}
		//else
		{
			timeToGInterval = duration / vehicleNum;
		}
	}
	bool isTimeToG(unsigned long time)
	{
		bool isTime = false;
		if (timesInOneInterval == timeToGInterval)
		{
			isTime = true;
			timesInOneInterval = 0;
		}
		else
		{
			timesInOneInterval++;
		}
		return isTime;
	}
	void reIInit()
	{
		timesInOneInterval = 0;
	}
private:
	int timeToGInterval;
	int timesInOneInterval;
};

/**********************************************************
定义一个表示出发点和目的地点的结构。
**********************************************************/
typedef struct AddrNode
{
	//在道路上的位置(用在道路该方向的入口/出口点表示)
	unsigned long long entryLeaveID;
	//所在道路ID
	unsigned long long roadID;
};
/**********************************************************
OD矩阵某一项的结构。
**********************************************************/
typedef struct DestinationStruct
{
	//出发地。
	AddrNode oraginNode;
	//目的地
	AddrNode destinationNode;
	//车辆产生时段表。
	queue<TimeVehicle> timeVehicleList;
};

/**********************************************************
定义一个表示交通出行顺序的表（OD）
**********************************************************/
class ODTable
{
public:
	/******************************************************
	构造析构。
	******************************************************/
	ODTable(void);
	~ODTable(void);

	//获取OD表中的某项。
	std::pair<multimap<unsigned long long, DestinationStruct>::iterator,
		multimap<unsigned long long, DestinationStruct>::iterator>
		getODValue(unsigned long long oraginKey)
	{
		return ODMap.equal_range(oraginKey);
	}

	//向OD表中添加项。
	void addODItem(unsigned long long oraginKey, DestinationStruct destinationStruct)
	{
		ODMap.insert(map<unsigned long long, DestinationStruct>::value_type(oraginKey, destinationStruct));
	}

	/*****************************************************
	释放ODTable中的数据
	*****************************************************/
	void finalizeData();
private:
	//存储OD表的map
	multimap<unsigned long long, DestinationStruct> ODMap;
};

