#pragma once
#pragma warning( once : 4996 ) 
#include<list>
#include<map>
#include<string>
#include <iostream>
#include <fstream>
#include "SigContrl.h"


using namespace std;

#define MAX_UN_LONG_LONG_LENGTH							21 
#define MAX_INT_LENGTH							        12


class GPoint
{
public:
	GPoint() { x = 0; y = 0; z = 0; }
	GPoint(int x, int y, int z = 0) :x(x), y(y), z(z) {}
	~GPoint() {}

public:
	int x, y, z;
};


class GRoad
{
public:
	GRoad();
	virtual ~GRoad();
public:
	unsigned long long m_ullRoadID;
	unsigned long long m_ullLeftCrossID;
	unsigned long long m_ullRightCrossID;
	list<GPoint> m_lRoutes;

public:
	unsigned int m_nLeftlane;
	unsigned int m_nRightlane;
	unsigned int m_nWidth;

public:
	// 道路赋值
	GRoad& operator=(GRoad& road);
	// 设置道路ID
	void SetRoadID(unsigned long long id);
	// 设置左边路口ID（怎么判断左还是右:站在道路轨迹起始位置处，正向面对道路）
	void SetLeftCrossID(unsigned long long id);
	// 设置右边路口ID（怎么判断左还是右:站在道路轨迹起始位置处，正向面对道路）
	void SetRightCrossID(unsigned long long id);
	// 添加轨迹点（可能是无序的，也有可能含有重复的点）
	void AddTail(const GPoint& pt);
	// 添加轨迹点（可能是无序的，也有可能含有重复的点）
	void AddTail(const GPoint* pt, int count);
	// 清楚道路所有信息
	void Clear();

	unsigned long long GetRoadID() const { return m_ullRoadID; }
	unsigned long long GetLeftCrossID() const { return m_ullLeftCrossID; }
	unsigned long long GetRightCrossID() const { return m_ullRightCrossID; }
	list<GPoint> GetRoutes() const { return m_lRoutes; }
protected:
	string Format();
	void Fill(char* str);

	friend class CMapFile;
};


class GCross
{
public:
	unsigned long long m_ullCrossID;
	list<unsigned long long> m_lRoadIDs;
	list<GPoint> m_lBorder;

public:
	GCross();
	//GCross(GCross& cross);
	virtual ~GCross();

protected:
	string Format();
	void Fill(char* str);

public:
	// 赋值
	GCross& operator=(GCross& cross);
	// 设置路口id
	void SetCrossID(unsigned long long id);
	// 添加路口id
	void AddRoadID(unsigned long long id);
	// 替换路口oldID为路口newID
	int ChangeRoadID(unsigned long long newID, unsigned long long oldID = 0);
	// 添加边框点
	void AddBorderPoint(const GPoint& pt);
	// 添加边框点
	void AddBorderPoint(const GPoint* pt, int count);
	// 清楚路口所有信息
	void Clear();

	unsigned long long GetCrossID() { return m_ullCrossID; }
	// 获取连接道路的id,不能做长久使用
	list<unsigned long long> GetRoadIDConj() { return m_lRoadIDs; }

	int CountRoadConj() const { return m_lRoadIDs.size(); }

	list<GPoint> GetBorder() const { return m_lBorder; }
	friend class CMapFile;
};

/*************************************************************
表示道路出入口的类。
*************************************************************/
class ODPlace
{
protected:
	//出入口所属的道路ID
	unsigned int  parentRoadID;
	//该出入口的ID（指某个道路上的出入口）
	unsigned id;

	//出入口在地图的x坐标
	float xPosition;
	//出入口在地图的y坐标
	float yPosition;
	//出入口在地图的z坐标
	float zPosition;

	//方向
	unsigned int direction;

public:
	//设置所在道路ID
	void setParentID(unsigned int pid) { parentRoadID = pid; }
	//获取所在道路ID
	unsigned int getParentRoadID() { return parentRoadID; }
	//设置自己ID
	void setID(unsigned id) { this->id = id; }
	//获取ID
	unsigned getID() { return id; }
	//设置自己在地图中的坐标位置
	void setPosition(float x, float y, float z) {
		xPosition = x;
		yPosition = y; zPosition = z;
	}

	void setXPosition(float x) { xPosition = x; }

	void setYPosition(float y) { yPosition = y; }

	void setZPosition(float z) { zPosition = z; }

	//设置方向
	void setDirection(unsigned di) { direction = di; }

	//获取x坐标
	float getXPosition() { return xPosition; }
	//获取y坐标
	float getYPosition() { return yPosition; }
	//获取z坐标
	float getZPosition() { return zPosition; }

	unsigned int getDirection() { return direction; }

	void Fill(char* buf);

	// 清楚道路如口所有信息
	void Clear();
};

class CMapFile
{
public:
	CMapFile(void);
	~CMapFile(void);

protected:
	static ifstream m_ifile;
	static ofstream m_ofile;

	static list<GRoad*>::iterator m_itRoad;
	static list<GRoad*> m_lRoads;

	static list<GCross*>::iterator m_itCross;
	static list<GCross*> m_lCrosses;

	static list<SigPhase*>::iterator m_itSigPhase;			//by weng
	static list<SigPhase*> m_lSigPhase;						//by weng

	static map<unsigned long long, list<ODPlace*> > m_ODPlaces;
	string m_filename;
	float m_scale;
	unsigned int m_driveRule;

protected:
	int SaveAllRoad();
	int SaveAllCross();

	int ParseFile();

public:
	int OpenFile(const char* filename = "samplemap.dat");
	void CloseFile();

	void AddRoad(GRoad* road);
	void AddCross(GCross* cross);

	void AddRoads(GRoad* road, int count);
	void AddCrosss(GCross* cross, int count);
	void AddODPlace(ODPlace* odplace);

	int SaveFile();
	void ClearMap();
	void ClearAllRoad();
	void ClearAllCross();
	void ClearAllODPlaces();

	//获取地图比例尺
	float getMapScale();

	//get drive rule
	unsigned int getDriveRule();

	// 获取第一条道路，若无道路返回空
	GRoad* GetHeadRoad();
	// 顺序获取下一条道路，若无其他道路则返回空。注意必须先调用GetHeadRoad()
	GRoad* GetNextRoad();

	// 获取第一个路口，若无路口返回空
	GCross* GetHeadCross();
	// 顺序获取下一个路口，若无其他路口则返回空。注意必须先调用GetHeadCross()
	GCross* GetNextCross();

	//获取第一个交通灯
	SigPhase* GetHeadSigPhase();
	//顺序获取下一个交通灯，若无其他交通灯则返回空。
	SigPhase* GetNextSigPhase();

	map<unsigned long long, list<ODPlace*>>::iterator getOdPlacesBegin();
	map<unsigned long long, list<ODPlace*>>::iterator getOdPlacesEnd();
};

