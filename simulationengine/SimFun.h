#pragma once
#include "Global.h"
#include "Setting.h"
#include "Phase.h"
#include "Cell.h"
#include "Dest.h"
#include "MultiDestOrigin.h"
#include "G2Detector.h"
#include <string>
#include <iostream>
#include <libxml/parser.h>
#include <libxml/list.h>
#include <libxml/tree.h>
#include <libxml/xpath.h>
class CSimuFun
{
public:
	//仿真状态上下文 初始值必须设置为-2
	struct SimContext {
		//产生车辆的迭代信息
		int gen_veh_link_i;
		int gen_veh_origin_i;

		//车辆运行在Link/Cross的迭代信息
		int run_veh_id;		//车辆ID不可重用 所以直接通过ID

		//Phase迭代信息
		int controller_cross_i;
	};

public:
	CSimuFun();
	virtual ~CSimuFun();
	bool Information_Ready;

	//仿真所有信息都是用全局变量的形式储存的, 也没法一个进程开两个仿真实例, 这里改成单例模式
	//普通懒汉模式是有内存泄露的, 但是反正仿真跑完就关闭进程了, 无所谓了
	inline static CSimuFun* GetCSimuFunInstance()
	{
		if (m_instance == nullptr)
		{
			m_instance = new CSimuFun();
		}
		return m_instance;
	}

public:
	/*
		读取XML配置文件，填充到各数据结构中，进行路网信息初始化工作
	*/
	//int Get_XML_MarginalPoint(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_MarginalPoint(xmlDocPtr  pDOMDoc);
	int Deal_with_Deviation_XML(int Get_Value, int Deviation);
	//int Get_XML_BaseLine(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_BaseLine(xmlDocPtr  pDOMDoc);
	//int Get_XML_Cross(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_Cross(xmlDocPtr  pDOMDoc);
	//int Get_XML_Link(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_Link(xmlDocPtr  pDOMDoc);
	int Get_XML_Lane(int linkNum);	// read lane data from backend
	void Get_XML_FixedODMap();	// read FixOD data from backend
	void Get_XML_SimConfig();	// 2021.11添加 读取xml的配置文件作为后端的替代
	//int Get_XML_Demand(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_Demand(xmlDocPtr  pDOMDoc);
	//int Get_XML_OD(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_OD(xmlDocPtr  pDOMDoc);
	void Set_Linking_Object();
	//int Get_XML_Controller(MSXML2::IXMLDOMDocumentPtr  pDOMDoc);
	int Get_XML_Controller(xmlDocPtr  pDOMDoc);
	void Read_Explicit_Movements(xmlDocPtr doc);
	void OnInitObject();
	void Enlarge_Link();
	void Set_Object_Relation();
	void CCwise_Sort_Link();
	void Set_Next_Link();
	void Set_Connected_Point();
	void Set_Lane_Cell_Coordinate();
	/*
		添加路口(Cross)中的车道(Cross_lane)
	*/
	void Add_Cross_Lane(int Cross_ID, int Cross_Lane_ID, int Enter_Link_ID, int Enter_Lane_ID, int Next_Link_ID, int Next_Lane_ID, char Cross_Lane_Type);
	void Set_Cross_Lane_Cell_and_Enter_Link();
	void Set_All_Distance_Shortest_Path();
	/*
		建立phase和lane的关系
	*/
	CPhase * Get_Phase_in_Lane(int Link_ID, int Cross_ID, int Lane_ID);
	int Connect_Phase_And_Lane();
	/*
		设置转弯冲突区域
	*/
	bool Enter_Link_or_Not(int Link_ID, int Cross_ID);
	bool Straight_Route_or_Not(int Cross_ID, int Cross_Lane_ID, int Straight_Start_Link_ID, int Straight_End_Link_ID);
	bool Cross_Lane_Conflict_or_Not(char Type, int Cross_ID, int Determine_Route_ID, int Current_Straight_Route_ID);
	void Add_Conflict(int Cross_ID, CCell* Main_Cell, CCell* Conflict_Cell);
	void Set_Conflict_Area();
	void Set_Straight_Conflict();
	void Set_OD_On_Link();
	void Set_G2Detector();
	/*
		XML解析需要的函数
	*/
	xmlDocPtr getDoc(string docname);
	xmlXPathObjectPtr getNodeset(xmlDocPtr doc, const xmlChar* xpath);


	/*
		开启仿真线程	
	*/
	static unsigned int WINAPI RunRealSim();//仿真执行函数
	
	/**
	 * @brief 仿真一步(如果传入的仿真上下文信息不为空, 则仿真精度为一个操作, 否则为一整个仿真步).
	 * @param in_context 仿真上下文信息 如果不为null则从此上下文处开始仿真 并在仿真完一个操作后将仿真完的上下文信息填充 
	 * @param delay 仿真延迟
	 * @return 如果精度为一个操作 则返回操作完的信息 否则返回空
	 */
	std::string Simu_Go_A_Step(CSimuFun::SimContext* context = nullptr, int delay = 0);
	
	//void Simu_Go_A_Step();//仿真一个仿真步
	void Set_Controller_State(char Current_Control_Type, int Start_Time);
public:
	bool isSuspend; //判断仿真线程是否挂起,这里取消多线程
	//bool isSuspend[SIM_THREAD_NUMBER]; //判断仿真线程是否挂起
	int All_Step_Cursor;//全路段采集时的数据查询游标
	int Fixed_Step_Cursor;//固定路段采集时的数据查询游标
private:
	unsigned int m_threadID;
	HANDLE m_hHandle;
	//unsigned int m_threadID[SIM_THREAD_NUMBER];
	//HANDLE m_hHandle[SIM_THREAD_NUMBER];

	static CSimuFun* m_instance;
};