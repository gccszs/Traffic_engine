#include "pch.h"
#include "SimFun.h"
#include "TrafficSim.h"

/***************************************************
初始化静态指针。
***************************************************/

void TrafficSim::finalizeLastSim()
{
	m_pSimulation.reset();
	for (RoadBaseListType::iterator it = m_lRoadList.begin(); it != m_lRoadList.end(); it++)//调用list容器的成员函数begin()得到一个指向容器起始位置的iterator, end() 函数来得到list末端下一位置
	{
		delete* it;
		*it = 0;
	}
	m_lRoadList.clear();//清空list中的所有元素
	m_mapScale = 1;//地图比例尺为1
	m_driveRule = 0;
	m_ODTable.finalizeData();
	for (map<unsigned long long, list<ODPlace*> >::iterator it = m_ODPlaces.begin();
		it != m_ODPlaces.end(); it++)
	{
		for (list<ODPlace*>::iterator itp = (*it).second.begin();
			itp != (*it).second.end(); itp++)
		{
			delete* itp;
		}
		(*it).second.clear();
	}
	m_ODPlaces.clear();
	suspend = false;
}

void TrafficSim::CreateSimulationEngine()
{
	m_pSimulation = std::make_unique<Simulation>();
}

void TrafficSim::PrepareForNewKernel()
{
	finalizeLastSim();//在TrafficSim类中被调用，无参数，无返回值，作用为在仿真引擎启动时，清除上一次仿真留下的数据结构值等等
	BeginNetwork();
	try {
	CreateSimulationEngine();//相对与下面的StartSimulationEngine()函数“启动”之意，理解为新建
	/*
		定义并声明一个CSimuFun类指针，CSimuFun类是一个与路网初始化紧密相关的类，文件名为SimuFun.cpp
	
		之前使用extern关键字时出错2001及非法访问，后找到simuFun指针已在Global.cpp中声明。
		2001的错误往往出现于Global.h未定义，或Global.cpp中未声明。
		注：extern可置于变量或者函数前，以表示变量或者函数的定义在别的文件中。提示编译器遇到此变量或函数时，在其它模块中寻找其定义，另外，extern也可用来进行链接指定。
	*/
	//extern CSimuFun* simuFun;//仿真实例
	CSimuFun* simuFun = CSimuFun::GetCSimuFunInstance();
	//如果Config_File_PathName不为空则采用本地读取的方式
	if (!Config_File_PathName.empty())
		simuFun->Get_XML_SimConfig();

	simuFun->OnInitObject();     //Get simu information from XML file 读取地图信息进行对CSimuFun初始化赋值
	simuFun->Enlarge_Link(); //1.将baseline与link关联，建立道路
	simuFun->Set_Object_Relation();  //2.将marginalPoint与cross建立联系，存储在Node_Relation[][]二维矩阵中
	simuFun->CCwise_Sort_Link(); //3.对一个cross的多个link通过角度排序，填充到该cross的Connected_Link[]中   
	simuFun->Set_Next_Link();//4.为所有link设置nextlink属性，具体见方法文档
	simuFun->Set_Connected_Point(); //5.设置Cross内外圆连接点坐标
	simuFun->Set_Lane_Cell_Coordinate();//为lane设置起点和终点
	simuFun->Set_Cross_Lane_Cell_and_Enter_Link();//添加路口(Cross)中的车道(Cross_lane)，也就是车辆进入路口之后所行驶的车道
	BuildRoutingIndex();
	simuFun->Connect_Phase_And_Lane(); //用以建立phase和lane的关系
	simuFun->Set_Conflict_Area();//设置转弯冲突区域
	simuFun->Set_Straight_Conflict();//..设置直行冲突区域
	simuFun->Set_OD_On_Link();//初始化od矩阵
	simuFun->Set_G2Detector();
    } catch (const std::bad_alloc&) {
        ClearNetwork();
        webParmInfo = {};
        finalizeLastSim();
        throw std::invalid_argument("Insufficient memory while building network");
    } catch (...) {
        ClearNetwork();
        webParmInfo = {};
        finalizeLastSim();
        throw;
    }
	//mKafSend = new KafSend();  //为什么注释掉了
}