#pragma once
#include "Link.h"
#include <vector>
#include "MarginalPoint.h"
#include "Controller.h"
#include "MovementSignal.h"

inline constexpr int EXPLICIT_MOVEMENT_CROSS = 4;

//Cross抽象类
class ACross ://CT、C、CR均继承该类			//与CMyObject、Cpoint、CController、Struct_CrossPoint关联
	public CMyObject //CMyObject的属性字段有id、type、坐标coodinate、标签label
{
public:
	ACross(void);
	virtual ~ACross(void);
public:
	/*
		counterclockwise, the intersection and marginal points connecting this intersection
		理解为路口与道路交接的边上的中点，即marginalpoint，以逆时针排序
	*/
	CMyObject* Linking_Cross_or_Marginal[5];    // 见上面
	/*
		counterclockwise, link number corresponding to Linking_Cross_or_Marginal[]
		理解为对应Linking_Cross_or_Marginal的上的Link编号，逆时针方向
	*/
	int Connected_Link[10];       //见上面
	Cpoint Cross_Point[5];                  //points on the edge of intersection 路口边缘的点集
	int Connected_Segment_Number;			//
	int Cross_Lane_Number;                  //the lane number in this intersection路口连接的车道数
	CController* Controller;				//Controller，个人理解为信号灯控制系统
	int Conflict_Area_Number;             //the number of conflict area in this intersection
	int Cross_id;
	int Cross_type;                    //判断交叉口类型，0表示十字路口，1表示T路口，2表示环形四路口，3表示环形5路口
	int Missing_Direction;             //针对T型路口缺失的方向做标记(-1表示无S，-2表示无N，-3表示无W,-4表示无E)
	int Explicit_Signal_Approaches = 0;
    int Signal_Green = 25, Signal_Yellow = 3, Signal_All_Red = 2;
    int Signal_Epoch = 0;
    std::vector<int> Signal_Plan;
    MovementProgram movementProgram;
    int ActiveCycle(int step) const {
        const auto* p = movementProgram.at(step);
        return p ? p->cycle : CycleTime();
    }
    int GreenTime(int slot) const { return Signal_Plan.empty() ? Signal_Green : Signal_Plan.at(slot); }
    int CycleTime() const {
        int total = 0;
        for (int slot=0; slot<Explicit_Signal_Approaches; ++slot)
            total += GreenTime(slot) + Signal_Yellow + Signal_All_Red;
        return total;
    }
	int Radius;                       //针对环形路口的小圆半径
	Struct_CrossPoint CrossPoint[5];     //连接路口的道路中点
public:
	virtual int Find_Connected_Link(CLink* p) = 0;  //search link *p, if p is in Connected_Link[], return 0--false
};