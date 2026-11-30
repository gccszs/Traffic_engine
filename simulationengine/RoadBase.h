#pragma once
#include "RoadInterface.h"
#include "IterCollect.h"
#include "Constance.h"
class RoadBase :public RoadInterface
{
public:
	virtual ~RoadBase(void);
public:
	/*初始化道路元素，需要提供ID号和类型*/
	RoadBase(unsigned long long ID, unsigned int  roadType);

	/*获取道路类型*/
	virtual unsigned int GetRoadType();
	/*获取存放锚点的链表的头结点*/
	MyPointListType::iterator GetAnchorListHeadPosition();
	/*获取存放锚点的链表的尾结点*/
	MyPointListType::iterator GetAnchorListEndPosition();

	/*****************************************************
	获取锚点的数量。
	*****************************************************/
	unsigned int GetAnchorListCount();

	/*****************************************************
	设置锚点集合。
	*****************************************************/
	void SetAnchorList(const MyPointListType& pointlist);

	/*****************************************************
	向锚点集中加入锚点。
	*****************************************************/
	void Push_backToAnchorList(const MyPoint& point);

	/*****************************************************
	获取道路ID。
	*****************************************************/
	virtual unsigned long long GetRoadID();

	/*****************************************************
	获取道路长度
	*****************************************************/
	virtual float GetRoadLength() { return 0; };

	void SetRoadID(unsigned long long id);

	/*****************************************************
	记录当前道路在道路网中的描述符，便于车辆生成时使用
	*****************************************************/
	//RoadVertex m_VertextInNet;

protected:
	MyPointListType anchorpoints;//存放锚点（实为Rect类型）链表。
	MyPoint roadPosition;//道路的位置。
	unsigned long long roadID;//道路ID。
	unsigned int roadType;//判断道路类型。
};
