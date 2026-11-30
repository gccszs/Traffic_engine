#include "pch.h"
#include <stdio.h>
#include "MapFile.h"
#include "sigcontrl.h"



string GCross::Format()
{
	string tmpStr = "C,";

	string str;
	str = to_string(m_ullCrossID);  //unsigned long long change to string
	tmpStr += str;

	int size = m_lRoadIDs.size();
	char buffer[MAX_INT_LENGTH];
	memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
	//_itoa(size, buffer, 10);
	sprintf(buffer, "%d", size);
	tmpStr += ",";
	tmpStr += str.assign(buffer);

	list<unsigned long long>::iterator it;
	for (it = m_lRoadIDs.begin(); it != m_lRoadIDs.end(); it++)
	{
		tmpStr += ",";
		str = to_string(*it);
		tmpStr += str;
	}

	int num = m_lBorder.size();
	if (num > 0)
	{
		memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
		//_itoa(num, buffer, 10);
		sprintf(buffer, "%d", num);
		tmpStr += ",";
		tmpStr += str.assign(buffer);						// size

		list<GPoint>::iterator itPt;
		for (itPt = m_lBorder.begin(); itPt != m_lBorder.end(); itPt++)
		{
			GPoint pt;
			pt = *itPt;


			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.x, buffer, 10);
			sprintf(buffer, "%d", pt.x);
			tmpStr += ",";
			tmpStr += str.assign(buffer);

			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.y, buffer, 10);
			sprintf(buffer, "%d", pt.y);
			tmpStr += ",";
			tmpStr += str.assign(buffer);

			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.z, buffer, 10);
			sprintf(buffer, "%d", pt.z);
			tmpStr += ",";
			tmpStr += str.assign(buffer);
		}
	}

	tmpStr += "\n";

	return tmpStr;
}

GCross::GCross()
{
	Clear();
}

//GCross::GCross(GCross& cross)
//{
//	*this = cross;
//}

GCross::~GCross()
{
	m_lRoadIDs.clear();
	m_lBorder.clear();
}

void GCross::AddBorderPoint(const GPoint& pt)
{
	this->m_lBorder.push_back(GPoint(pt));
}

// 添加边框点
void GCross::AddBorderPoint(const GPoint* pt, int count)
{
	if (0 == pt || count <= 0)
		return;

	int index = count;
	while (index-- > 0)
		this->m_lBorder.push_back(GPoint(*(pt + count - index)));
}

void GCross::Clear()
{
	m_lRoadIDs.clear();
	m_lBorder.clear();
}
//
//list<char*>  GCross::GetRoadIDConj()
//{
//	list<char*> listRC;
//	for(int k = 0 ; k < MAX_ROAD_COUNT ; k++)
//	{
//		listRC.push_back(this->m_lpRoadIDs[k]);
//	}
//
//	return listRC;
//}

void GCross::Fill(char* buf)
{
	// 123456789012345,11111111111111,11111111111112,11111111111113,11111111111114,num,x,y,z
	char* in;
	char* outer_ptr = NULL;

	// 初始化
	Clear();

	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		this->m_ullCrossID = atoi(buf);
		strcpy(buf, outer_ptr);
	}

	int size = 0;
	if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
	{
		size = atoi(buf);
		strcpy(buf, outer_ptr);
	}

	unsigned long long idBuffer;
	for (int k = 0; k < size; k++)
	{
		if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
		{
			idBuffer = atoi(buf);
			AddRoadID(idBuffer);
			strcpy(buf, outer_ptr);
		}
	}

	// point
	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		int numIN = atoi(buf);							 // 保存point数组的元素的个数
		strcpy(buf, outer_ptr);

		//by weng  锚点的存储方式：一个路口，从左上角的点为第一个坐标点，依次按顺时钟方向存，故四个点分别为{左上，右上，右下，左下}

		for (int p = 0; p < numIN; p++)
		{
			GPoint pt;
			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.x = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.y = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.z = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			m_lBorder.push_back(pt);
		}
	}
}


GCross& GCross::operator=(GCross& cross)
{
	list<unsigned long long>::iterator it;
	for (it = cross.m_lRoadIDs.begin(); it != cross.m_lRoadIDs.end(); it++)
	{
		this->AddRoadID(*it);
	}

	return *this;
}

void GCross::SetCrossID(unsigned long long id)
{
	this->m_ullCrossID = id;
}

void GCross::AddRoadID(unsigned long long id)
{
	unsigned long long idArr;

	idArr = id;
	m_lRoadIDs.push_back(idArr);
}


int GCross::ChangeRoadID(unsigned long long newID, unsigned long long oldID)
{
	list<unsigned long long>::iterator it;
	for (it = m_lRoadIDs.begin(); it != m_lRoadIDs.end(); it++)
	{
		if (*it == oldID)
		{
			// 找到直接覆盖
			*it = newID;
			return 1;
		}
	}

	return -1;
}
SigPhase* CMapFile::GetHeadSigPhase()
{
	if (m_lSigPhase.size() <= 0)
		return 0;
	m_itSigPhase = m_lSigPhase.begin();
	/****test  by  weng***********************************************************************
	string str;
	str.Format(_T("调用getheadsigPhase成功，交通灯ID：%d"), (*m_itSigPhase)->sig_id);
	AfxMessageBox(str);
	//*****************************************************************************************/

	return *(m_itSigPhase++);

}

SigPhase* CMapFile::GetNextSigPhase()
{
	if (m_lSigPhase.size() <= 0)
		return 0;

	if (m_itSigPhase != m_lSigPhase.end())
		return *(m_itSigPhase++);
	else
		return 0;

}

//GCross* CMapFile::GetHeadCross()
//{
//	if (m_lCrosses.size() <= 0)
//		return 0;
//
//	m_itCross = m_lCrosses.begin();
//	return *(m_itCross++);
//}

GCross* CMapFile::GetNextCross()
{
	if (m_lCrosses.size() <= 0)
		return 0;

	if (m_itCross != m_lCrosses.end())
		return *(m_itCross++);
	else
		return 0;
}






//GRoad* CMapFile::GetHeadRoad()
//{
//	// 
//	if (m_lRoads.size() <= 0)
//		return 0;
//
//	m_itRoad = m_lRoads.begin();
//	return *(m_itRoad++);
//}

GRoad* CMapFile::GetNextRoad()
{
	if (m_lRoads.size() <= 0)
		return 0;

	if (m_itRoad != m_lRoads.end())
		return *(m_itRoad++);
	else
		return 0;
}

GRoad::GRoad() :
	m_nLeftlane(0),
	m_nRightlane(0),
	m_nWidth(0)
{
	Clear();
}

void GRoad::Clear()
{
	this->m_ullRoadID = 0;
	this->m_ullLeftCrossID = 0;
	this->m_ullRightCrossID = 0;
	this->m_lRoutes.clear();
}

GRoad::~GRoad()
{
	this->m_lRoutes.clear();
}



string GRoad::Format()
{
	string tmpStr = "R,";

	/*int maxBufferSize = ((MAX_ID_LENGTH) > (MAX_UN_LONG_LONG_LENGTH)) ? MAX_UN_LONG_LONG_LENGTH:MAX_ID_LENGTH;*/
	char* buffer = new char[MAX_INT_LENGTH];

	string str;
	str = to_string(m_ullRoadID);
	tmpStr += str;

	tmpStr += ",";
	if (0 == m_ullLeftCrossID)
	{
		tmpStr += ' ';
	}
	else
	{
		str = to_string(m_ullLeftCrossID);
		tmpStr += str;
	}

	//////!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!to here!!!!!!!!!!!!!!!

	tmpStr += ",";
	if (0 == m_ullRightCrossID)
	{
		tmpStr += ' ';
	}
	else
	{
		str = to_string(m_ullRightCrossID);
		tmpStr += str;
	}


	int size = m_lRoutes.size();
	memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
	//_itoa(size, buffer, 10);
	sprintf(buffer, "%d", size);
	tmpStr += ",";
	tmpStr += str.assign(buffer);

	// points
	if (size > 0)
	{
		list<GPoint>::iterator it;
		it = m_lRoutes.begin();
		GPoint pt;
		for (; it != m_lRoutes.end(); it++)
		{
			pt = *it;

			tmpStr += ",";
			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.x, buffer, 10);
			sprintf(buffer, "%d", pt.x);
			tmpStr += str.assign(buffer);

			tmpStr += ",";
			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.y, buffer, 10);
			sprintf(buffer, "%d", pt.y);
			tmpStr += str.assign(buffer);

			tmpStr += ",";
			memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
			//_itoa(pt.z, buffer, 10);
			sprintf(buffer, "%d", pt.z);
			tmpStr += str.assign(buffer);
		}
	}

	// lanes count
	tmpStr += ",";
	memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
	//_itoa(m_nLeftlane, buffer, 10);
	sprintf(buffer, "%d", m_nLeftlane);
	tmpStr += str.assign(buffer);

	tmpStr += ",";
	memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
	//_itoa(m_nRightlane, buffer, 10);
	sprintf(buffer, "%d", m_nRightlane);
	tmpStr += str.assign(buffer);

	// width
	tmpStr += ",";
	memset(buffer, 0, sizeof(char) * MAX_INT_LENGTH);
	//_itoa(m_nWidth, buffer, 10);
	sprintf(buffer, "%d", m_nWidth);
	tmpStr += str.assign(buffer);

	// 
	tmpStr += "\n";
	delete[]buffer;

	return tmpStr;
}

void ODPlace::Clear()
{

}

void ODPlace::Fill(char* buf)
{
	//RoadID,id,x,y,z
	char* token = 0;
	if ((token = strtok(buf, ",")) != NULL)
	{
		this->setParentID(atol(token));
	}
	if ((token = strtok(NULL, ",")) != NULL)
	{
		this->setID(atoi(token));
	}
	if ((token = strtok(NULL, ",")) != NULL)
	{
		this->setDirection(atoi(token));
	}
	if ((token = strtok(NULL, ",")) != NULL)
	{
		this->setXPosition(atof(token));
	}
	if ((token = strtok(NULL, ",")) != NULL)
	{
		this->setYPosition(atof(token));
	}
	if ((token = strtok(NULL, ",")) != NULL)
	{
		this->setZPosition(atof(token));
	}

}

void GRoad::Fill(char* buf)
{
	// 123456789012345,123456789012345,123456789012345,4,1,1,2,2,3,3,4,4,123456789,123456789,123456789
	char* in;
	char* outer_ptr = NULL;

	// 初始化
	Clear();

	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		this->m_ullRoadID = atoi(buf);
		strcpy(buf, outer_ptr);
	}

	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		if (' ' != *buf)
		{
			this->m_ullLeftCrossID = atoi(buf);
		}
		strcpy(buf, outer_ptr);
	}

	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		if (' ' != *buf)
		{
			this->m_ullRightCrossID = atoi(buf);
		}
		strcpy(buf, outer_ptr);
	}


	// point
	if ((in = strtok_s(buf, ",", &outer_ptr)) != NULL)
	{
		int numIN = atoi(buf);    // 保存point数组的元素的个数
		strcpy(buf, outer_ptr);

		for (int p = 0; p < numIN; p++)    //开始取出point
		{
			GPoint pt;
			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.x = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.y = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
			{
				pt.z = atoi(buf);
				strcpy(buf, outer_ptr);
			}

			this->m_lRoutes.push_back(pt);
		}
	}


	if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
	{
		this->m_nLeftlane = atoi(buf);
		strcpy(buf, outer_ptr);
	}

	if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
	{
		this->m_nRightlane = atoi(buf);
		strcpy(buf, outer_ptr);
	}

	if (((in = strtok_s(buf, ",", &outer_ptr)) != NULL))
	{
		this->m_nWidth = atoi(buf);
	}

}

//////////////////////////////////////////////////////////////////////////



GRoad& GRoad::operator=(GRoad& road)
{
	this->m_ullRoadID = road.m_ullRoadID;
	this->m_ullLeftCrossID = road.m_ullLeftCrossID;
	this->m_ullRightCrossID = road.m_ullRightCrossID;

	this->m_lRoutes = road.m_lRoutes;
	this->m_nLeftlane = road.m_nLeftlane;
	this->m_nRightlane = road.m_nRightlane;
	this->m_nWidth = road.m_nWidth;

	return *this;
}

void GRoad::SetRoadID(unsigned long long id)
{
	this->m_ullRoadID = id;
}

void GRoad::SetLeftCrossID(unsigned long long id)
{
	this->m_ullLeftCrossID = id;
}

void GRoad::SetRightCrossID(unsigned long long id)
{
	this->m_ullRightCrossID = id;
}

void GRoad::AddTail(const GPoint& pt)
{
	this->m_lRoutes.push_back(pt);
}

// 添加轨迹点（可能是无序的，也有可能含有重复的点）
void GRoad::AddTail(const GPoint* pt, int count)
{
	if (0 == pt || 0 <= count)
		return;

	int index = count;

	while (index-- > 0)
		this->m_lRoutes.push_back(*(pt + count - index));
}

CMapFile::CMapFile(void)
	:m_scale(-1)
	, m_driveRule(0)
{
}


CMapFile::~CMapFile(void)
{
	this->m_lCrosses.clear();
	this->m_lRoads.clear();
}

list<SigPhase*>::iterator CMapFile::m_itSigPhase;					//added by weng
list<SigPhase*> CMapFile::m_lSigPhase;								//added by weng

ifstream CMapFile::m_ifile;
ofstream CMapFile::m_ofile;

list<GRoad*>::iterator CMapFile::m_itRoad;
list<GRoad*> CMapFile::m_lRoads;


list<GCross*>::iterator CMapFile::m_itCross;
list<GCross*> CMapFile::m_lCrosses;
map<unsigned long long, list<ODPlace*>> CMapFile::m_ODPlaces;

int CMapFile::OpenFile(const char* filename)
{
	m_ifile.open(filename, ifstream::in);
	if (filename == NULL)
	{
		//TRACE("The filename %s is wrong format", filename);
		return -1;
	}
	m_filename = filename;
	if (!m_ifile.is_open() || m_ifile.fail())
	{
		//TRACE("The file %s is opened or non-existed", filename);
		//m_ofile.open(filename);
		return -1;
	}

	ParseFile();
	m_itRoad = m_lRoads.begin();
	m_itCross = m_lCrosses.begin();
	m_itSigPhase = m_lSigPhase.begin();								//added by weng
	m_ifile.close();

	//m_ofile.open(filename, ifstream::app);

	return 1;
}

void CMapFile::AddRoad(GRoad* road)
{
	m_lRoads.push_back(new GRoad(*road));
}

void CMapFile::AddCross(GCross* cross)
{
	m_lCrosses.push_back(new GCross(*cross));
}

void CMapFile::AddODPlace(ODPlace* odplace)
{
	map<unsigned long long, list<ODPlace*>>::iterator it =
		m_ODPlaces.find(odplace->getParentRoadID());
	if (it != m_ODPlaces.end())
	{
		(*it).second.push_back(new ODPlace(*odplace));
	}
	else
	{
		list<ODPlace*> odlist;
		odlist.push_back(new ODPlace(*odplace));
		m_ODPlaces.insert(map<unsigned long long, list<ODPlace*>>::
			value_type(odplace->getParentRoadID(), odlist));
	}
}

void CMapFile::AddRoads(GRoad* road, int count)
{
	for (int i = 0; i < count; i++)
	{
		m_lRoads.push_back(new GRoad(*(road + i)));
	}
}

void CMapFile::AddCrosss(GCross* cross, int count)
{
	for (int i = 0; i < count; i++)
	{
		m_lCrosses.push_back(new  GCross(*(cross + i)));
	}
}

float CMapFile::getMapScale()
{
	return this->m_scale;
}

unsigned CMapFile::getDriveRule()
{
	return this->m_driveRule;
}

int  CMapFile::ParseFile()
{
	string buffer;
	while (!m_ifile.eof())
	{
		getline(m_ifile, buffer);
		// R
		char* cbuffer = _strdup(buffer.c_str());
		if (cbuffer[0] == 'R' || cbuffer[0] == 'r')
		{
			GRoad road;
			road.Fill(cbuffer + 2);
			this->AddRoad(&road);
		}
		else if (cbuffer[0] == 'C' || cbuffer[0] == 'c')
		{
			GCross cross;
			cross.Fill(cbuffer + 2);
			this->AddCross(&cross);
		}
		else if (cbuffer[0] == 'V' || cbuffer[0] == 'o')
		{
			ODPlace odplace;
			odplace.Fill(cbuffer + 2);
			this->AddODPlace(&odplace);
		}
		else if (cbuffer[0] == 'S' || cbuffer[0] == 's')
		{
			char* p = 0;
			p = strtok(cbuffer + 2, ",");
			if (p)
			{
				p = strtok(NULL, ",");
				this->m_scale = atof(p);
			}
			else
			{
				return -1;
			}
		}
		else if (cbuffer[0] == 'L' || cbuffer[0] == 'l')
		{
			char* p = cbuffer + 2;
			if (p)
			{
				this->m_driveRule = atoi(p);
			}
		}
		//by weng
		else if (cbuffer[0] == 'I' || cbuffer[0] == 'i')
		{
			list<GPoint>::iterator itPt;				//
			list<unsigned long long>::iterator it;		//指向路口中的四条道路
			GPoint tmp_Pt[4];							//存储路口锚点

			unsigned long long tmpRoad[4];				//存储一个路口四条道路的临时变量
			int tmp_Rt;									//存储红色交通灯时间的临时变量
			int tmp_Gt;									//    绿色
			int tmp_ID;									//存储交通灯ID的临时变量

			//SigPhase* sigphase = new SigPhase;
			char* in;
			char* buf = cbuffer + 2;
			char* out;

			int i, j;

			if ((in = strtok_s(buf, ",", &out)) != NULL)
			{
				tmp_ID = atoi(buf);
				strcpy(buf, out);
				in = strtok_s(buf, ",", &out);
				strcpy(buf, out);
			}
			//读粗交通灯所在的crossID
			if ((in = strtok_s(buf, ",", &out)) != NULL)
			{
				/****test  by  weng*********************************************************************************
				if (tmp_ID == 5)
				{
					string str;
					str.Format(_T("所在的路口ID：%d"), atoi(buf));
					AfxMessageBox(str);
				}
				*****************************************************************************************************/
				//查找该交通灯对应的cross
				for (m_itCross = m_lCrosses.begin(); m_itCross != m_lCrosses.end(); m_itCross++)
				{
					if ((*m_itCross)->m_ullCrossID == atoi(buf))
					{
						/****test  by  weng*********************************************************************************
						if (tmp_ID == 5)
						{
							string str;
							str.Format(_T("所在的路口ID：%d"), atoi(buf));
							AfxMessageBox(str);
						}

						//***************************************************************************************************/

						//存储道路
						i = 0;
						it = (*m_itCross)->m_lRoadIDs.begin();
						while (it != (*m_itCross)->m_lRoadIDs.end())
						{
							tmpRoad[i++] = (*it);  //文件中cross存储道路的顺序是按照左、右、上、下，也就是西1、东0、北3、南2
							/***test  by  weng**************************************************************
							if (tmp_ID == 5)
							{
								string str;
								str.Format(_T("道路的ID：%d"), (*it));
								AfxMessageBox(str);
							}
							//********************************************************************************/
							it++;
						}

						//存储该路口的锚点
						for (i = 0, itPt = (*m_itCross)->m_lBorder.begin(); itPt != (*m_itCross)->m_lBorder.end(); i++, itPt++)
						{
							tmp_Pt[i] = (*itPt);

							/****test  by  weng**************************************************************
							string str;
							str.Format(_T("存储的路口锚点坐标%d,%d"),tmp_Pt[i].x,tmp_Pt[i].y);
							AfxMessageBox(str);
							//********************************************************************************/
						}
						break;
					}
				}//for
				strcpy(buf, out);
			}//if


			//读粗红色信号灯时间
			if ((in = strtok_s(buf, ",", &out)) != NULL)
			{
				tmp_Rt = atoi(buf);
				/****test  by  weng**************************************************************
				string str;
				str.Format(_T("红灯%d"), tmp_Rt);
				AfxMessageBox(str);
				//********************************************************************************/
				strcpy(buf, out);
			}
			//读粗绿色信号灯时间
			if ((in = strtok_s(buf, ",", &out)) != NULL)
			{
				tmp_Gt = atoi(buf);
				/****test  by  weng**************************************************************
				string str;
				str.Format(_T("绿灯%d"), tmp_Gt);
				AfxMessageBox(str);
				//********************************************************************************/
				strcpy(buf, out);
			}
			//四条道路依次赋值给sigphase结构
			while ((--i) >= 0)
			{
				if (tmpRoad[i] == 0)
				{
					continue;
				}
				//初始化sigphase
				SigPhase* sigphase = new SigPhase;
				sigphase->road_id = tmpRoad[i];
				sigphase->sig_id = tmp_ID;
				sigphase->step = 0;
				for (j = 0; j < 4; ++j)
				{
					sigphase->sigarea[j].x = tmp_Pt[j].x;
					sigphase->sigarea[j].y = tmp_Pt[j].y;
				}
				//i = 2,3时，代表的北、南方向的
				if (i >= 2)
				{
					sigphase->rt = tmp_Rt;
					sigphase->rt_ori = tmp_Rt;
					sigphase->gt = tmp_Gt;
					sigphase->gt_ori = tmp_Gt;
					switch (i)
					{
					case 3:
						sigphase->sig_ser = SOUTH;
						break;
					case 2:
						sigphase->sig_ser = NORTH;
						break;
					}
				}
				//i = 0,1时，代表的西、东方向的
				if (i >= 0 && i < 2)
				{
					sigphase->rt = tmp_Gt;
					sigphase->rt_ori = tmp_Gt;
					sigphase->gt = tmp_Rt;
					sigphase->gt_ori = tmp_Rt;
					switch (i)
					{
					case 0:
						sigphase->sig_ser = WEST;
						break;
					case 1:
						sigphase->sig_ser = EAST;
						break;
					}
				}
				m_lSigPhase.push_back(sigphase);
				/****test  by  weng*********************************************************************************
				string str;
				str.Format(_T("结构体 方向%d,绿灯%d,交通灯ID:%d,步数:%d,道路:%d"), sigphase->sig_ser,sigphase->gt,sigphase->sig_id,sigphase->step,sigphase->road_id);
				AfxMessageBox(str);
				//***************************************************************************************************/
				//delete sigphase;
			}//while ((--i) >= 0)
		}//else if(cbuffer[0] == 'I'）
		else
		{

		}
		free(cbuffer);
	}//while()

	return 0;
}

void CMapFile::CloseFile()
{
	m_ofile.close();
}

int CMapFile::SaveAllRoad()
{
	if (m_lRoads.size() <= 0)
		return 0;

	list<GRoad*>::iterator it;
	it = m_lRoads.begin();

	GRoad* road;
	for (; it != m_lRoads.end(); it++)
	{
		road = *it;
		// 多次仿真
		string str = road->Format();
		m_ofile.write(str.c_str(), str.size());
	}

	return 0;
}

int CMapFile::SaveAllCross()
{
	if (m_lCrosses.size() <= 0)
		return 0;

	list<GCross*>::iterator it;
	it = m_lCrosses.begin();

	GCross* cross;
	for (; it != m_lCrosses.end(); it++)
	{
		cross = *it;
		// 
		string str = cross->Format();
		m_ofile.write(str.c_str(), str.size());
	}

	return 0;
}


int CMapFile::SaveFile()
{
	m_ofile.open(m_filename, ifstream::trunc);
	if (SaveAllRoad() < 0)
	{
		return -1;
	}

	if (SaveAllCross() < 0)
	{
		return -2;
	}

	return 0;
}

void CMapFile::ClearMap()
{
	m_lRoads.clear();
	m_lCrosses.clear();
	ClearAllODPlaces();
}

void CMapFile::ClearAllRoad()
{
	m_lRoads.clear();
}

void CMapFile::ClearAllCross()
{
	m_lCrosses.clear();
}

void CMapFile::ClearAllODPlaces()
{
	/*for(map<unsigned long long, list<ODPlace *> >::iterator it = m_ODPlaces.begin();
		it != m_ODPlaces.end();it++)
	{
		for(list<ODPlace *>::iterator itp=(*it).second.begin();
			itp!=(*it).second.end();itp++)
		{
			delete *itp;
		}
		(*it).second.clear();
	}*/
	m_ODPlaces.clear();
}

map<unsigned long long, list<ODPlace*>>::iterator  CMapFile::getOdPlacesBegin()
{
	return m_ODPlaces.begin();
}

map<unsigned long long, list<ODPlace*>>::iterator  CMapFile::getOdPlacesEnd()
{
	return m_ODPlaces.end();
}
