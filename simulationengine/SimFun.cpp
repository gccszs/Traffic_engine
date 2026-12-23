#include "pch.h"
#include "SimFun.h"
#include "JunctionFlow.h"
#include <cstdlib>
#include <cmath>
#include <stdexcept>
#include <map>
#include <set>
#include <sstream>
#include <memory>
#include <charconv>
#include <limits>
#include <unordered_map>
#include <algorithm>
#include <boost/json.hpp>
#include "EngineOut.h"

// 插件相关
#include "Plugin.h"
#include "PluginTakeOver.h"

namespace {
int RequiredId(xmlNodePtr row, const char* field, int limit);
size_t remainingBytes = 0;
// Read only leaf values. Parent nodes can contain the entire OD document.
char* LeafText(xmlNodePtr node) {
    static char empty[] = "";
    auto* text = node->children;
    if (!text || (text->type != XML_TEXT_NODE && text->type != XML_CDATA_SECTION_NODE) || !text->content)
        return empty;
    return reinterpret_cast<char*>(text->content);
}
std::vector<std::shared_ptr<void>> objects;
std::vector<std::unique_ptr<CCell[]>> blocks;
constexpr size_t blockSize = 1024;
size_t used = blockSize;

template<class T, class... Args>
T* Own(Args&&... args) {
    ChargeNetwork(1, sizeof(T) + 64);
    auto owner = std::make_shared<T>(std::forward<Args>(args)...);
    auto* value = owner.get();
    objects.push_back(std::move(owner));
    return value;
}
}

void ChargeNetwork(size_t count, size_t bytes) {
    if (bytes && count > remainingBytes / bytes)
        throw std::invalid_argument("Network memory budget exceeded. Reduce the area or lane count.");
    remainingBytes -= count * bytes;
}

int CellCount(double count) {
    if (!std::isfinite(count) || count < 0 || count >= INT_MAX)
        throw std::invalid_argument("Invalid lane length");
    return (std::max)(1, int(count));
}

// Fixed-size blocks keep cell addresses stable during growth and avoid two
// heap allocations per metre. Destroying a scene releases even partial lanes.
CCell* NewCell(double x, double y, int id) {
    if (used == blockSize) {
        ChargeNetwork(blockSize, sizeof(CCell) + 16);
        blocks.push_back(std::make_unique<CCell[]>(blockSize));
        used = 0;
    }
    auto* cell = &blocks.back()[used++];
    cell->Cell_ID = id;
    cell->center.x = x;
    cell->center.y = y;
    return cell;
}

void ClearNetwork() {
    ResetRouting();
    g_all_vehs.clear();
    Fixed_OD_Map.clear();
    decltype(objects){}.swap(objects);
    decltype(blocks){}.swap(blocks);
    used = blockSize;
    decltype(BaseLine_Array){}.swap(BaseLine_Array);
    decltype(Lane_Array){}.swap(Lane_Array);
    decltype(IncomingLinks){}.swap(IncomingLinks);
    decltype(Cross_Lane_Array){}.swap(Cross_Lane_Array);
    decltype(Conflict_Area_Array){}.swap(Conflict_Area_Array);
    decltype(Link_Array){}.swap(Link_Array);
    decltype(Cross_Array){}.swap(Cross_Array);
    decltype(MarginalPoint_Array){}.swap(MarginalPoint_Array);
    G_Cross_Number = G_Link_Number = G_Lane_Number = G_MarginalPoint_Number = G_BaseLine_Number = 0;
}

void BeginNetwork() {
    ClearNetwork();
    MEMORYSTATUSEX status{sizeof(status)};
    if (!GlobalMemoryStatusEx(&status)) throw std::runtime_error("Cannot determine available memory");
    remainingBytes = (std::min)(status.ullAvailPhys, status.ullAvailPageFile) / 10 * 7;
    if (const auto* text = std::getenv("SIMENGPI_NETWORK_MIB")) {
        size_t mib = 0;
        const auto parsed = std::from_chars(text, text + std::strlen(text), mib);
        if (parsed.ec != std::errc{} || *parsed.ptr || !mib || mib > SIZE_MAX / (1ULL << 20))
            throw std::invalid_argument("Invalid SIMENGPI_NETWORK_MIB");
        remainingBytes = (std::min)(remainingBytes, mib << 20);
    }
}


using namespace std;
CSimuFun::CSimuFun()
{
	extern char Car_Moving_Model_Type;//同样声明于Global.cpp。'F'--car-following model 车辆跟驰模型, 'A'--cellular automata 元胞自动机
	/*
		//the unit is veh
		//Yellow_Intersection related variable. 
		//Before entering intersections, vehcles estimate the veh number in the Checking_Region of the target lane of next link. 
		//if veh number in this region is smaller than Entering_Boundry (veh), it enter intersections, otherwise wait in front of the intersection.
		//the value of Entering_Boundry is from ENTERING_BOUNDRY_A and ENTERING_BOUNDRY_F respectively corresponding to CA model and CF model
		//即，车辆数目，与黄色交叉点相关。在进入交叉路口之前，车辆会估算下一条目标Link车道的“检查区域”中的车辆编号。
		//如果此区域中的车辆数目小于Entering_Boundry（veh），则进入相交处，否则在相交处等待。
		//Entering_Boundry的值来自ENTERING_BOUNDRY_A和ENTERING_BOUNDRY_F，分别对应于CA模型和CF模型
	*/
	extern int Entering_Boundry;    //see above
	/*
		//检查区域中的车辆编号。if in the "CHECKING_REGION", which begin from the beginning of link 
		//如果在“检查区域”中，则从Link的开头开始
	*/
	extern int Checking_Region;//see above
	/*
		//“CRITICAL_SECTION”即“线程同步之临界区”。
		//可通过<windows.h>引入该变量，这里通过在stdafx.h中引入<windows.h>实现，之前使用的时mfc的库<afxwin.h>
		//由于<windows.h>引入以后的种种问题，暂时换回<afxwin.h>
	*/
	extern std::mutex in_vehicle_number;
	extern std::mutex out_vehicle_number;

	if (Car_Moving_Model_Type == 'A')//即元胞自动机模型 CA
	{
		/*
			注：NS即元胞自动机CA中的NaSch模型，CF即车辆跟驰模型。此处默认在Setting.h文件中使用的均为CA模型中的NS模型
		*/
		//DEFAULT_MAX_LANE_CELL_NUMBER_A等声明和初始化于Setting.h，车道内元胞的最大数目
		Max_Lane_Cell_Number = DEFAULT_MAX_LANE_CELL_NUMBER_A; //CF--5000      //NS--500
		//每个元胞的长度--米
		Meter_Per_Cell = DEFAULT_METER_PER_CELL_A;//CF--1      //NS--7          //the length of a cell in reality. one cell: 4 meters
		//每个元胞占用的像素点个数
		Pixel_Per_Cell = DEFAULT_CELL_LENGTH_A;//CF--1       //NS--8         //cell length in screen
		Entering_Boundry = ENTERING_BOUNDRY_A;//即上面所述“进入交叉口的车辆数目”，默认6
		Checking_Region = CHECKING_REGION_A;//即上面所述“目标Link车道的检查区域中的车辆数目”     默认14
	}
	else if (Car_Moving_Model_Type == 'F')//即车辆跟驰模型 CF
	{
		Max_Lane_Cell_Number = DEFAULT_MAX_LANE_CELL_NUMBER_F;//5000
		Meter_Per_Cell = DEFAULT_METER_PER_CELL_F;//1
		Pixel_Per_Cell = DEFAULT_CELL_LENGTH_F;//1
		Entering_Boundry = ENTERING_BOUNDRY_F;//6
		Checking_Region = CHECKING_REGION_F;//14*7
	}
	this->Information_Ready = false;//SimuFun.h中CSimuFun类中声明，可能指的是地图和参数信息是否已准备完成。
	int i, j;
	//MAX_MARGINALPOINT_NUMBER在Setting.h中声明，marginalpoint数目的最大值。默认50
	this->isSuspend = true;
	this->m_hHandle = NULL;
	this->m_threadID = NULL;//取消了多线程
	All_Step_Cursor = 0;
	Fixed_Step_Cursor = 0;
/*
	下面的两项为总的输入输出车辆。以临界变量的形式存在
*/
	//::InitializeCriticalSection(&in_vehicle_number);
	//::InitializeCriticalSection(&out_vehicle_number);
}

CSimuFun::~CSimuFun()
{
	extern std::mutex in_vehicle_number;
	extern std::mutex out_vehicle_number;
}

/*
读取XML配置文件，填充到各数据结构中，进行初始化工作
*/
/*int CSimuFun::Get_XML_MarginalPoint(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
{
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	int i = 0;
	CMarginalPoint** pMPA;
	pMPA = &MarginalPoint_Array[0];
	CMarginalPoint* p;
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type
	//	Object_Label
	//	x
	//	y
	/////////////////////////////////////
	MSXML2::IXMLDOMNodeListPtr pNodeList_MarginalPoint_x = NULL;
	pNodeList_MarginalPoint_x = pDOM->selectNodes("Data/MarginalPoint");
	MSXML2::IXMLDOMNodeListPtr pNodeList_MarginalPoint_y = NULL;
	pNodeList_MarginalPoint_y = pDOM->selectNodes("Data/MarginalPoint");
	MSXML2::IXMLDOMNodeListPtr pNodeList_MarginalPoint_ID = NULL;
	pNodeList_MarginalPoint_ID = pDOM->selectNodes("Data/MarginalPoint");
	MSXML2::IXMLDOMNodeListPtr pNodeList_MarginalPoint_Label = NULL;
	pNodeList_MarginalPoint_Label = pDOM->selectNodes("Data/MarginalPoint");

	if (MAX_MARGINALPOINT_NUMBER < pNodeList_MarginalPoint_ID->Getlength())
		printf("Fault, too many marginal points"));
	int Length = pNodeList_MarginalPoint_ID->Getlength();
	for (i = 0; i < Length; i++)
	{
		p = new CMarginalPoint();
		pSubNode = pNodeList_MarginalPoint_x->nextNode()->selectSingleNode("x");
		strRequestType = pSubNode->Gettext();
		p->Object_Coodinate.x = atof(strRequestType.operator char* ());

		pSubNode = pNodeList_MarginalPoint_y->nextNode()->selectSingleNode("y");
		strRequestType = pSubNode->Gettext();
		p->Object_Coodinate.y = atof(strRequestType.operator char* ());

		pSubNode = pNodeList_MarginalPoint_ID->nextNode()->selectSingleNode("Object_ID");
		strRequestType = pSubNode->Gettext();
		p->Object_ID = atoi(strRequestType.operator char* ());
		p->Object_ID = Deal_with_Deviation_XML(p->Object_ID, DEVIATION_XML);

		pSubNode = pNodeList_MarginalPoint_Label->nextNode()->selectSingleNode("Object_Label");
		strRequestType = pSubNode->Gettext();
		p->Object_Label = strRequestType.operator char* ();

		p->Object_Type = 'M';

		pMPA[i] = p;
	}
	return  pNodeList_MarginalPoint_ID->Getlength();  //return  MarginalPoint_Number
}*/

int CSimuFun::Get_XML_MarginalPoint(xmlDocPtr doc)
{
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type
	//	Object_Label
	//	x
	//	y
	/////////////////////////////////////

	auto& pMPA = MarginalPoint_Array;
	CMarginalPoint* p;
	int Length = 0; //Length of MarginalPoint
	char* content;

	//使用Xpath获取所有的MarginalPoint
	xmlChar* xpath = BAD_CAST "/Data/MarginalPoint";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_MarginalPoint() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur;

	Length = nodeSet->nodeNr;
    ChargeNetwork(Length, sizeof(void*));
    pMPA.resize(Length);
	for (int i = 0; i < Length; i++)
	{
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		p = Own<CMarginalPoint>();
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				//printf("<%s> %s </%s>\n", cur->name, content, cur->name);
				if (!xmlStrcmp(cur->name, BAD_CAST "x"))
					p->Object_Coodinate.x = atof(content);

				else if (!xmlStrcmp(cur->name, BAD_CAST "y"))
					p->Object_Coodinate.y = atof(content);

				else if (!xmlStrcmp(cur->name, BAD_CAST "Object_ID"))
				{
					p->Object_ID = atoi(content);
					p->Object_ID = Deal_with_Deviation_XML(p->Object_ID, DEVIATION_XML);
				}

				else if (!xmlStrcmp(cur->name, BAD_CAST "Object_Label"))
					p->Object_Label = (char*)content;

				p->Object_Type = 'M';
            }
            cur = cur->next;
        }
        if (RequiredId(nodeSet->nodeTab[i], "Object_ID", Length) != i) throw std::invalid_argument("Non-contiguous boundary ID");
        pMPA[i] = p;
	}
	return Length; //return  MarginalPoint_Number
}
// 处理XML产生的偏差的函数，程序中的值是从0开始的，XML不一定
//deal with the deviation between this program and XML; the sequence of this program is beginning with 0, but xml is with 1
int CSimuFun::Deal_with_Deviation_XML(int Get_Value, int Deviation)
{
	if (Get_Value == -1)
		return Get_Value;
	else
		return (Get_Value - Deviation);
}

xmlDocPtr CSimuFun::getDoc(string docname)
{
	xmlDocPtr doc;
	doc = xmlParseFile(docname.c_str());

	if (doc == NULL)
	{
		std::cout << __FUNCTION__ << ": Fault, Document not parsed successfully\n";
		throw std::runtime_error("Unable to parse XML file: " + docname);
	}

	return doc;
}

xmlXPathObjectPtr CSimuFun::getNodeset(xmlDocPtr doc, const xmlChar* xpath)
{
	xmlXPathContextPtr context;
	xmlXPathObjectPtr result;
	context = xmlXPathNewContext(doc);

	if (context == NULL)
	{
		//printf("Fault, context is NULL\n");
		return NULL;
	}

	result = xmlXPathEvalExpression(xpath, context);
	xmlXPathFreeContext(context);
	if (result == NULL)
	{
		//printf("Fault, xmlXPathEvalExpression return NULL\n");
		return NULL;
	}

	if (xmlXPathNodeSetIsEmpty(result->nodesetval))
	{
		xmlXPathFreeObject(result);
		//printf("Fault, nodeset is empty\n");
		return NULL;
	}

	return result;
}


std::vector<std::string> split(std::string str, std::string pattern)
{  //to split std::string
	std::string::size_type pos;
	std::vector<std::string> result;
	str += pattern;//扩展字符串以方便操作   
	int size = str.size();
	for (int i = 0; i < size; i++)
	{
		pos = str.find(pattern, i);
		if (pos < size)
		{
			std::string s = str.substr(i, pos - i);
			result.push_back(s);
			i = pos + pattern.size() - 1;
		}
	}
	return result;
}
/*int CSimuFun::Get_XML_BaseLine(MSXML2::IXMLDOMDocumentPtr pDOMDoc)
{//added by wayne
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	//	Struct_BaseLine* bA = &BaseLine_Array[0];

	MSXML2::IXMLDOMNodeListPtr pNodeList_BaseLine_ID = NULL;
	pNodeList_BaseLine_ID = pDOM->selectNodes("Data/Baseline");
	MSXML2::IXMLDOMNodeListPtr pNodeList_BaseLine_Point_Count = NULL;
	pNodeList_BaseLine_Point_Count = pDOM->selectNodes("Data/Baseline");
	MSXML2::IXMLDOMNodeListPtr pNodeList_BaseLine_Point_Array = NULL;
	pNodeList_BaseLine_Point_Array = pDOM->selectNodes("Data/Baseline");

	int baseline_length = pNodeList_BaseLine_ID->Getlength();
	if (MAX_LINK_NUMBER / 2 < baseline_length)
		printf("Fault, too many baselines"));

	for (int i = 0; i < baseline_length; i++)
	{
		Struct_BaseLine sb;

		pSubNode = pNodeList_BaseLine_ID->nextNode()->selectSingleNode("Path_ID");
		strRequestType = pSubNode->Gettext();
		sb.m_baseLineID = atoi(strRequestType.operator char* ());

		pSubNode = pNodeList_BaseLine_Point_Count->nextNode()->selectSingleNode("Point_Count");
		strRequestType = pSubNode->Gettext();
		sb.m_anchorCount = atoi(strRequestType.operator char* ());

		//init anchor array -- 0-x,1-y
		sb.m_anchors = new int[2 * sb.m_anchorCount];

		pSubNode = pNodeList_BaseLine_Point_Array->nextNode()->selectSingleNode("Points");
		strRequestType = pSubNode->Gettext();
		std::string pointarraystr = _com_util::ConvertBSTRToString(strRequestType);//使用_com_util::ConvertBSTRToString()转为string
		std::vector<std::string> ptsVec = split(pointarraystr, ",");
		for (int j = 0; j < ptsVec.size(); j++)
		{
			if (ptsVec[j] != "")
			{
				std::vector<std::string> pt = split(ptsVec[j], " ");
				sb.m_anchors[j * 2 + 0] = atoi(pt[0].c_str());
				sb.m_anchors[j * 2 + 1] = atoi(pt[1].c_str());
			}
		}

		sb.m_length = 0;
		double x0 = sb.m_anchors[0];
		double y0 = sb.m_anchors[1];
		for (int j = 1; j < sb.m_anchorCount; j++)
		{
			double x = sb.m_anchors[j * 2 + 0];
			double y = sb.m_anchors[j * 2 + 1];
			sb.m_length += (int)sqrt((x - x0) * (x - x0) + (y - y0) * (y - y0));
			x0 = x;
			y0 = y;
		}
		BaseLine_Array[i] = sb;
	}
	return baseline_length;
}*/

int CSimuFun::Get_XML_BaseLine(xmlDocPtr doc)
{ //added by wayne
	xmlChar* xpath = BAD_CAST "/Data/Baseline";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_BaseLine() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur;

	int baseline_length = nodeSet->nodeNr;
	char* content;

    ChargeNetwork(baseline_length, sizeof(Struct_BaseLine));
    BaseLine_Array.resize(baseline_length);
	for (int i = 0; i < baseline_length; i++)
	{
		Struct_BaseLine sb{};
		vector<string> ptsVec;
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				//printf("<%s> %s </%s>\n", cur->name, content, cur->name);
				if (!xmlStrcmp(cur->name, BAD_CAST "Path_ID"))
					sb.m_baseLineID = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Point_Count"))
					sb.m_anchorCount = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Points"))
				{
					const char* result = content;
					string pointarraystr = result;
					ptsVec = split(pointarraystr, ",");
				}
			}
			cur = cur->next;
		}
		if (!ptsVec.empty() && ptsVec.back().empty()) ptsVec.pop_back();
        if (sb.m_anchorCount < 2 || sb.m_anchorCount > INT_MAX/2 || ptsVec.size() != sb.m_anchorCount)
            throw std::invalid_argument("Invalid baseline point count");
        ChargeNetwork(sb.m_anchorCount, sizeof(int) * 2);
        sb.m_anchors.resize(2 * sb.m_anchorCount);

		for (int j = 0; j < ptsVec.size(); j++)
		{
			if (ptsVec[j] != "")
			{
				vector<string> pt = split(ptsVec[j], " ");
                if (pt.size() < 2) throw std::invalid_argument("Invalid baseline point");
				sb.m_anchors[j * 2 + 0] = atoi(pt[0].c_str());
				sb.m_anchors[j * 2 + 1] = atoi(pt[1].c_str());
			}
		}

		sb.m_length = 0;
		double x0 = sb.m_anchors[0];
		double y0 = sb.m_anchors[1];
		for (int j = 1; j < sb.m_anchorCount; j++)
		{
			double x = sb.m_anchors[j * 2 + 0];
			double y = sb.m_anchors[j * 2 + 1];
			const double segment = std::hypot(x - x0, y - y0);
            if (segment > INT_MAX - sb.m_length)
                throw std::invalid_argument("Baseline length exceeds coordinate range");
            sb.m_length += int(segment);
			x0 = x;
			y0 = y;
		}
		BaseLine_Array[i] = std::move(sb);
	}
	return baseline_length;
}


/*int CSimuFun::Get_XML_Cross(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
{
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	ACross** pCA;                        //pointer which points to the address of a pointer array   //* is pointer which points to structure .
	pCA = &Cross_Array[0];           //give the address of pointer array to MPA
	ACross* p;
	int cross_type = 0;
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type
	//	Object_Label
	//	Connected_Segment_Number
	//	x
	//	y
	/////////////////////////////////////
	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_Type = NULL;     ///search Object_ID in Data/Cross
	pNodeList_Cross_Type = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_ID = NULL;     ///search Object_ID in Data/Cross
	pNodeList_Cross_ID = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_Id = NULL;
	pNodeList_Cross_Id = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_Label = NULL;   ///search Cross_Label
	pNodeList_Cross_Label = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_LSN = NULL;   ///search Cross_Linking_Segment_Number
	pNodeList_Cross_LSN = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_x = NULL;      ///search Cross_x
	pNodeList_Cross_x = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_y = NULL;      ///search Cross_y 
	pNodeList_Cross_y = pDOM->selectNodes("Data/Cross");

	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_Radius = NULL;   ///search Cross_Radius
	pNodeList_Cross_Radius = pDOM->selectNodes("Data/Cross");

	if (MAX_CROSS_NUMBER < pNodeList_Cross_ID->Getlength())
		printf("Fault, too many intersections"));

	for (int i = 0; i < pNodeList_Cross_ID->Getlength(); i++)
	{
		pSubNode = pNodeList_Cross_Type->nextNode()->selectSingleNode("Cross_Type");
		strRequestType = pSubNode->Gettext();
		cross_type = atoi(strRequestType.operator char* ());
		if (0 == cross_type) {
			p = new CCross();
		}
		else if (1 == cross_type) {
			p = new CTCross();
		}
		else
		{
			p = new CRCross();
		}
		p->Cross_type = cross_type;

		pSubNode = pNodeList_Cross_ID->nextNode()->selectSingleNode("Object_ID");
		strRequestType = pSubNode->Gettext();
		p->Object_ID = atoi(strRequestType.operator char* ());   //atoi, string to int
		p->Object_ID = Deal_with_Deviation_XML(p->Object_ID, DEVIATION_XML);

		pSubNode = pNodeList_Cross_Label->nextNode()->selectSingleNode("Object_Label");
		strRequestType = pSubNode->Gettext();
		p->Object_Label = strRequestType.operator char* ();

		pSubNode = pNodeList_Cross_Id->nextNode()->selectSingleNode("Cross_Id");
		strRequestType = pSubNode->Gettext();
		p->Cross_id = atoi(strRequestType.operator char* ());

		pSubNode = pNodeList_Cross_Radius->nextNode()->selectSingleNode("Cross_Radius");
		strRequestType = pSubNode->Gettext();
		p->Radius = atoi(strRequestType.operator char* ());

		pSubNode = pNodeList_Cross_LSN->nextNode()->selectSingleNode("Connected_Segment_Number");
		strRequestType = pSubNode->Gettext();
		p->Connected_Segment_Number = atoi(strRequestType.operator char* ());

		pSubNode = pNodeList_Cross_x->nextNode()->selectSingleNode("x");
		strRequestType = pSubNode->Gettext();
		p->Object_Coodinate.x = atof(strRequestType.operator char* ());   //atof: string to float

		pSubNode = pNodeList_Cross_y->nextNode()->selectSingleNode("y");
		strRequestType = pSubNode->Gettext();
		p->Object_Coodinate.y = atof(strRequestType.operator char* ());

		p->Object_Type = 'C';

		pCA[i] = p;
	}
	return  pNodeList_Cross_ID->Getlength();  //return  Cross_Number
}*/

string strJoint(string a, int b, string c)
{
	string temp = to_string(b);
	string result = "";
	result += a;
	result += temp;
	result += c;
	return result;
}

int CSimuFun::Get_XML_Cross(xmlDocPtr doc)
{
	auto& pCA = Cross_Array;
	ACross* p;
	int cross_type = 0;
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type
	//	Object_Label
	//	Connected_Segment_Number
	//	x
	//	y
	/////////////////////////////////////

	xmlChar* xpath1 = BAD_CAST "/Data/Cross";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath1), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_Cross() is NULL\n");
		return 0; // A network may contain roads without intersections.
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur;

	int Length = nodeSet->nodeNr;
	char* content;

    ChargeNetwork(Length, 128);
    pCA.resize(Length);
    Cross_Lane_Array.resize(Length);
    IncomingLinks.resize(Length);
    Conflict_Area_Array.resize(Length);
    for (int i = 1; i <= Length; ++i) {
        cur = nodeSet->nodeTab[i - 1];
        if (RequiredId(cur, "Object_ID", Length) != i - 1)
            throw std::invalid_argument("Non-contiguous Cross ID");
        cross_type = RequiredId(cur, "Cross_Type", EXPLICIT_MOVEMENT_CROSS + 1);
		if (cross_type == 0 || cross_type == EXPLICIT_MOVEMENT_CROSS)
			p = Own<CCross>();
		else if (cross_type == 1)
			p = Own<CTCross>();
		else
			p = Own<CRCross>();
		p->Cross_type = cross_type;
        p->Connected_Segment_Number = 0;
		//printf("Cross_Type = %d\n", cross_type);

		// Parent of Cross_Type is Cross
		// Jump to Cross
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				//printf("<%s> %s </%s>\n", cur->name, content, cur->name);
				if (!xmlStrcmp(cur->name, BAD_CAST "Object_ID"))
				{
					p->Object_ID = atoi(content);
					p->Object_ID = Deal_with_Deviation_XML(p->Object_ID, DEVIATION_XML);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST "Object_Label"))
					p->Object_Label = (char*)content;
				else if (!xmlStrcmp(cur->name, BAD_CAST "Cross_Id"))
					p->Cross_id = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Cross_Radius"))
					p->Radius = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Connected_Segment_Number"))
					p->Connected_Segment_Number = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "x"))
					p->Object_Coodinate.x = atof(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "y"))
					p->Object_Coodinate.y = atof(content);
			}
			cur = cur->next;
		}
		p->Object_Type = 'C';
        pCA[i - 1] = p;
	}
	return Length;
}

int Guidance_Number = 0;
/*int CSimuFun::Get_XML_Link(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
{
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	int Guidance_or_Not = 0;
	int Detector_Location = -1;
	CLink** pRA;
	pRA = &Link_Array[0];
	CLink* p;
	CMarginalPoint** pMPA;
	pMPA = &MarginalPoint_Array[0];
	ACross** pCA;
	pCA = &Cross_Array[0];
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type R
	//	Object_Label
	//  Lane_Number
	//	<Link_Start>
	//		<Object_Type>
	//		<Object_ID>
	//	<Link_End>
	//		<Object_Type>
	//		<Object_ID>
	/////////////////////////////////////
	MSXML2::IXMLDOMNodeListPtr pNodeList_Object_ID = NULL;
	pNodeList_Object_ID = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Object_Label = NULL;
	pNodeList_Object_Label = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Lane_Number = NULL;
	pNodeList_Lane_Number = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Is_Origin = NULL;
	pNodeList_Is_Origin = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Is_Dest = NULL;
	pNodeList_Is_Dest = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Is_Curve = NULL; //added by wayne
	pNodeList_Is_Curve = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Road_Id = NULL; //added by wayne
	pNodeList_Road_Id = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Path_Id = NULL; //added by wayne
	pNodeList_Path_Id = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Limited_Speed = NULL;
	pNodeList_Limited_Speed = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Time_Distribution_T = NULL;//add 2022.1.4 by afh 路径旅行时间分布-类型
	pNodeList_Time_Distribution_T = pDOM->selectNodes("Data/Link/Time_Distribution");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Time_Distribution_P1 = NULL;//add 2022.1.4 by afh 路径旅行时间分布-参数1
	pNodeList_Time_Distribution_P1 = pDOM->selectNodes("Data/Link/Time_Distribution");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Time_Distribution_P2 = NULL;//add 2022.1.4 by afh 路径旅行时间分布-参数2
	pNodeList_Time_Distribution_P2 = pDOM->selectNodes("Data/Link/Time_Distribution");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Start_Object_Type = NULL;
	pNodeList_Link_Start_Object_Type = pDOM->selectNodes("Data/Link/Link_Start");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Start_Object_ID = NULL;
	pNodeList_Link_Start_Object_ID = pDOM->selectNodes("Data/Link/Link_Start");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_End_Object_Type = NULL;
	pNodeList_Link_End_Object_Type = pDOM->selectNodes("Data/Link/Link_End");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_End_Object_ID = NULL;
	pNodeList_Link_End_Object_ID = pDOM->selectNodes("Data/Link/Link_End");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Guidance_or_Not = NULL;
	pNodeList_Link_Guidance_or_Not = pDOM->selectNodes("Data/Link");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Detector_Location_one = NULL;
	pNodeList_Link_Detector_Location_one = pDOM->selectNodes("Data/Link/Detector_Location");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Detector_Location_two = NULL;
	pNodeList_Link_Detector_Location_two = pDOM->selectNodes("Data/Link/Detector_Location");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Link_Detector_Location_three = NULL;
	pNodeList_Link_Detector_Location_three = pDOM->selectNodes("Data/Link/Detector_Location");
	
	int Length = pNodeList_Object_ID->Getlength();
	if (MAX_LINK_NUMBER < Length)
		printf("Fault, too many marginal points"));
	int Link_End_ID;
	char Link_End_Type;
	int Link_Start_ID;
	char Link_Start_Type;
	int Lane_Number;
	bool Is_Origin;
	bool Is_Dest;
	bool Is_Curve;
	int Limited_Speed;
	int Time_Distribution_Type;
	double Time_Distribution_P1;
	double Time_Distribution_P2;
	int Road_Id;
	int Path_Id;
	for (int i = 0; i < Length; i++)
	{
		//Link_Start_Object
		pSubNode = pNodeList_Link_Start_Object_ID->nextNode()->selectSingleNode("Object_ID");
		strRequestType = pSubNode->Gettext();
		Link_Start_ID = atoi(strRequestType.operator char* ());
		Link_Start_ID = Deal_with_Deviation_XML(Link_Start_ID, DEVIATION_XML);
		pSubNode = pNodeList_Link_Start_Object_Type->nextNode()->selectSingleNode("Object_Type");
		strRequestType = pSubNode->Gettext();
		Link_Start_Type = *(strRequestType.operator char* () + 0);   // get the first of char*, and transfer into char
		//Link_End_Object
		pSubNode = pNodeList_Link_End_Object_ID->nextNode()->selectSingleNode("Object_ID");
		strRequestType = pSubNode->Gettext();
		Link_End_ID = atoi(strRequestType.operator char* ());
		Link_End_ID = Deal_with_Deviation_XML(Link_End_ID, DEVIATION_XML);
		//Lane_Number
		pSubNode = pNodeList_Lane_Number->nextNode()->selectSingleNode("Lane_Number");
		strRequestType = pSubNode->Gettext();
		Lane_Number = atoi(strRequestType.operator char* ());
		//Is_Origin
		pSubNode = pNodeList_Is_Origin->nextNode()->selectSingleNode("Is_Origin");
		strRequestType = pSubNode->Gettext();
		int Is_Origin_or_Not = atoi(strRequestType.operator char* ());
		if (Is_Origin_or_Not == 1)
			Is_Origin = true;
		else
			Is_Origin = false;
		//Is_Dest
		pSubNode = pNodeList_Is_Dest->nextNode()->selectSingleNode("Is_Dest");
		strRequestType = pSubNode->Gettext();
		int Is_Dest_or_Not = atoi(strRequestType.operator char* ());
		if (Is_Dest_or_Not == 1)
			Is_Dest = true;
		else
			Is_Dest = false;
		//Is_Curve
		pSubNode = pNodeList_Is_Curve->nextNode()->selectSingleNode("Is_Curve"); // added by wayne
		strRequestType = pSubNode->Gettext();
		int Is_Curve_or_Not = atoi(strRequestType.operator char* ());
		if (Is_Curve_or_Not == 1)
			Is_Curve = true;
		else
			Is_Curve = false;
		//Limited_Speed
		pSubNode = pNodeList_Limited_Speed->nextNode()->selectSingleNode("Limited_Speed");
		strRequestType = pSubNode->Gettext();
		Limited_Speed = atoi(strRequestType.operator char* ());
		Limited_Speed = (int)(Limited_Speed / Pixel_Per_Cell);

		//Time_Distribution add 2022
		pSubNode = pNodeList_Time_Distribution_T->nextNode()->selectSingleNode("Type");
		strRequestType = pSubNode->Gettext();
		Time_Distribution_Type = atoi(strRequestType.operator char* ());
		pSubNode = pNodeList_Time_Distribution_P1->nextNode()->selectSingleNode("P1");
		strRequestType = pSubNode->Gettext();
		Time_Distribution_P1 = atof(strRequestType.operator char* ());
		pSubNode = pNodeList_Time_Distribution_P2->nextNode()->selectSingleNode("P2");
		strRequestType = pSubNode->Gettext();
		Time_Distribution_P2 = atof(strRequestType.operator char* ());

		//RoadId
		pSubNode = pNodeList_Road_Id->nextNode()->selectSingleNode("Road_ID");
		strRequestType = pSubNode->Gettext();
		Road_Id = atoi(strRequestType.operator char* ());
		//PathId
		pSubNode = pNodeList_Path_Id->nextNode()->selectSingleNode("Path_ID");
		strRequestType = pSubNode->Gettext();
		Path_Id = atoi(strRequestType.operator char* ());
		//Object_Type
		pSubNode = pNodeList_Link_End_Object_Type->nextNode()->selectSingleNode("Object_Type");
		strRequestType = pSubNode->Gettext();
		Link_End_Type = *(strRequestType.operator char* () + 0);
		if (Link_Start_Type == 'M')
		{
			if (Link_End_Type == 'M')  //MM
				p = new CLink(pMPA[Link_Start_ID], pMPA[Link_End_ID]);
			else  //MC
				p = new CLink(pMPA[Link_Start_ID], pCA[Link_End_ID]);
		}
		else
		{
			if (Link_End_Type == 'C') //CC
				p = new CLink(pCA[Link_Start_ID], pCA[Link_End_ID]);
			else  //CM
				p = new CLink(pCA[Link_Start_ID], pMPA[Link_End_ID]);
		}
		pSubNode = pNodeList_Object_ID->nextNode()->selectSingleNode("Object_ID");
		strRequestType = pSubNode->Gettext();
		p->Object_ID = atoi(strRequestType.operator char* ());
		p->Object_ID = Deal_with_Deviation_XML(p->Object_ID, DEVIATION_XML);
		p->Object_Type = 'R';
		p->Is_Origin = Is_Origin;
		p->Is_Dest = Is_Dest;
		p->Is_Curve = Is_Curve;
		p->Limited_Speed = Limited_Speed;
		p->Time_Distribution_Type = Time_Distribution_Type;
		p->Time_Distribution_P1 = Time_Distribution_P1;
		p->Time_Distribution_P2 = Time_Distribution_P2;
		p->Road_Id = Road_Id;
		p->Path_Id = Path_Id;
		pSubNode = pNodeList_Object_Label->nextNode()->selectSingleNode("Object_Label");
		strRequestType = pSubNode->Gettext();
		p->Object_Label = strRequestType.operator char* ();
		p->Lane_Number = Lane_Number;//2021.11 修改以适配同路网下不同link的lane数量不一样的情况
		//p->Lane_Number = webParmInfo.laneNum;	// add 19.06.06 //手动输入

		pSubNode = pNodeList_Link_Guidance_or_Not->nextNode()->selectSingleNode("Guidance_or_Not");
		strRequestType = pSubNode->Gettext();
		Guidance_or_Not = atoi(strRequestType.operator char* ());
		if (Guidance_or_Not == 1)
		{
			p->guidance = new CGuidance(Guidance_Number, p->Object_ID);
			Guidance_Number++;
		}
		else
			p->guidance = NULL;

		///////////////////////////////
		//Note: there is no detector on the link which one of its end is marginal point.
		if (p->End_Object->Object_Type == 'C')
		{
			pSubNode = pNodeList_Link_Detector_Location_one->nextNode()->selectSingleNode("One");
			strRequestType = pSubNode->Gettext();
			Detector_Location = atoi(strRequestType.operator char* ());
			if (Detector_Location >= 0 || Detector_Location == DETECTOR_IN_BEGINNING)
				p->Detector_Array[0] = new CDetector(p->Object_ID, 0, Detector_Location);

			pSubNode = pNodeList_Link_Detector_Location_two->nextNode()->selectSingleNode("Two");
			strRequestType = pSubNode->Gettext();
			Detector_Location = atoi(strRequestType.operator char* ());
			if (Detector_Location >= 0 || Detector_Location == DETECTOR_IN_BEGINNING)
				p->Detector_Array[1] = new CDetector(p->Object_ID, 1, Detector_Location);

			pSubNode = pNodeList_Link_Detector_Location_three->nextNode()->selectSingleNode("Three");
			strRequestType = pSubNode->Gettext();
			Detector_Location = atoi(strRequestType.operator char* ());
			if (Detector_Location >= 0 || Detector_Location == DETECTOR_IN_BEGINNING)
				p->Detector_Array[2] = new CDetector(p->Object_ID, 2, Detector_Location);
		}
		else
		{
			for (int j = 0; j < MAX_DETECTOR_NUMBER; j++)
				p->Detector_Array[j] = NULL;
		}

		pRA[i] = p;
	}
	return  pNodeList_Object_ID->Getlength();   //return  Link_Number
}*/

int CSimuFun::Get_XML_Link(xmlDocPtr doc)
{
	auto& pRA = Link_Array;
	CLink* p;
	auto& pMPA = MarginalPoint_Array;
	auto& pCA = Cross_Array;
	/////////////////////////////////////
	//	Object_ID
	//	Object_Type R
	//	Object_Label
	//  Lane_Number
	//	<Link_Start>
	//		<Object_Type>
	//		<Object_ID>
	//	<Link_End>
	//		<Object_Type>
	//		<Object_ID>
	/////////////////////////////////////
	int Link_End_ID;
	char Link_End_Type;
	int Link_Start_ID;
	char Link_Start_Type;
	bool Is_Origin;
	bool Is_Dest;
	bool Is_Curve;
	int Limited_Speed;
	int Road_Id;
	int Lane_Number;
	int Path_Id;
	int Object_Id;
	string Object_Label;
	int Detector_Location[MAX_DETECTOR_NUMBER] = { -1, -1, -1 };
	int Guidance_or_Not = 0;
	int Time_Distribution_Type = 0;	//可能是师兄师姐在2022年新加的属性 用于时间旅行算法
	double Time_Distribution_P1 = 0;
	double Time_Distribution_P2 = 0;

	//使用Xpath获取所有的Link
	xmlChar* xpath = BAD_CAST "/Data/Link";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_Link() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur, child;

	int Length = nodeSet->nodeNr;
	char* content;

	ChargeNetwork(Length, 128);
    pRA.resize(Length);
    Lane_Array.resize(Length);

	for (int i = 0; i < Length; i++)
	{
        Link_Start_ID = Link_End_ID = Path_Id = Object_Id = -1;
        Guidance_or_Not = Time_Distribution_Type = 0;
        Time_Distribution_P1 = Time_Distribution_P2 = 0;
        std::fill_n(Detector_Location, MAX_DETECTOR_NUMBER, -1);
        Link_Start_Type = Link_End_Type = 0;
        Lane_Number = Limited_Speed = Road_Id = 0;
        Is_Origin = Is_Dest = Is_Curve = false;
        bool explicit_layout = false;
        const int declaredLanes = RequiredId(nodeSet->nodeTab[i], "Lane_Number", INT_MAX);
		double lane_width = LANE_WIDTH;
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);

				// 叶子节点
				if (!xmlStrcmp(cur->name, BAD_CAST "Object_ID"))
				{
					Object_Id = atoi(content);
					Object_Id = Deal_with_Deviation_XML(Object_Id, DEVIATION_XML);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST "Object_Label"))
					Object_Label = content;
				else if (!xmlStrcmp(cur->name, BAD_CAST "Road_ID"))
					Road_Id = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Lane_Number"))
					Lane_Number = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Explicit_Layout"))
					explicit_layout = atoi(content) == 1;
				else if (!xmlStrcmp(cur->name, BAD_CAST "Lane_Width"))
					lane_width = atof(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Guidance_or_Not"))
					Guidance_or_Not = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Is_Origin"))
					Is_Origin = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Is_Dest"))
					Is_Dest = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Is_Curve"))
					Is_Curve = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Limited_Speed"))
				{
					Limited_Speed = atoi(content);
					Limited_Speed = (int)(Limited_Speed / Pixel_Per_Cell);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST "Path_ID"))
					Path_Id = atoi(content);

				// 非叶子节点
				// Link_End
				else if (!xmlStrcmp(cur->name, BAD_CAST "Link_End"))
				{
					child = cur->xmlChildrenNode;
					while (child)
					{
						if (child->type == XML_ELEMENT_NODE)
						{
							content = LeafText(child);
							// Link_End/Object_ID
							if (!xmlStrcmp(child->name, BAD_CAST "Object_ID"))
							{
								Link_End_ID = atoi(content);
								Link_End_ID = Deal_with_Deviation_XML(Link_End_ID, DEVIATION_XML);
							}

							// Link_End/Object_Type
							else if (!xmlStrcmp(child->name, BAD_CAST "Object_Type"))
								Link_End_Type = content[0];
						}
						child = child->next;
					}
				}

				// Link_Start
				else if (!xmlStrcmp(cur->name, BAD_CAST "Link_Start"))
				{
					child = cur->xmlChildrenNode;
					while (child)
					{
						if (child->type == XML_ELEMENT_NODE)
						{
							content = LeafText(child);

							// Link_Start/Object_ID
							if (!xmlStrcmp(child->name, BAD_CAST "Object_ID"))
							{
								Link_Start_ID = atoi(content);
								Link_Start_ID = Deal_with_Deviation_XML(Link_Start_ID, DEVIATION_XML);
							}

							// Link_Start/Object_Type
							else if (!xmlStrcmp(child->name, BAD_CAST "Object_Type"))
								Link_Start_Type = content[0];
						}
						child = child->next;
					}
				}

				// Detector_Location
				else if (!xmlStrcmp(cur->name, BAD_CAST "Detector_Location"))
				{
					child = cur->xmlChildrenNode;
					while (child)
					{
						if (child->type == XML_ELEMENT_NODE)
						{
							content = LeafText(child);

							// Detector_Location/One
							if (!xmlStrcmp(child->name, BAD_CAST "One"))
								Detector_Location[0] = atoi(content);

							// Detector_Location/Two
							else if (!xmlStrcmp(child->name, BAD_CAST "Two"))
								Detector_Location[1] = atoi(content);

							// Detector_Location/Three
							else if (!xmlStrcmp(child->name, BAD_CAST "Three"))
								Detector_Location[2] = atoi(content);
						}
						child = child->next;
					}
				}

				// Time_Distribution
				else if (!xmlStrcmp(cur->name, BAD_CAST "Time_Distribution"))
				{
					child = cur->xmlChildrenNode;
					while (child)
					{
						if (child->type == XML_ELEMENT_NODE)
						{
							content = LeafText(child);

							// Time_Distribution/Type
							if (!xmlStrcmp(child->name, BAD_CAST "Type")) {
								Time_Distribution_Type = atoi(content);
								//printf("Time_Distribution Type = %d\n", Time_Distribution_Type);
							}

							// Time_Distribution/P1
							else if (!xmlStrcmp(child->name, BAD_CAST "P1")) {
								Time_Distribution_P1 = atof(content);
								//printf("Time_Distribution P1 = %f\n", Time_Distribution_P1);
							}
							// Time_Distribution/P2
							else if (!xmlStrcmp(child->name, BAD_CAST "P2")) {
								Time_Distribution_P2 = atof(content);
								//printf("Time_Distribution P2 = %f\n", Time_Distribution_P2);
							}

						}
						child = child->next;
					}
				}

			}
			cur = cur->next;
		}
        auto valid = [](char type, int id) {
            return id >= 0 && ((type == 'M' && id < G_MarginalPoint_Number) ||
                               (type == 'C' && id < G_Cross_Number));
        };
        if (Object_Id != i || Path_Id < 0 || Path_Id >= G_BaseLine_Number ||
            !valid(Link_Start_Type, Link_Start_ID) || !valid(Link_End_Type, Link_End_ID) ||
            Lane_Number <= 0 || Lane_Number != declaredLanes)
            throw std::invalid_argument("Invalid road ID, endpoint, path or lane count");
        ChargeNetwork(Lane_Number, 4 * sizeof(Cpoint) + sizeof(void*));
		// Link_Start_Type 和 Link_End_Type 共同决定了p的类型
		if (Link_Start_Type == 'M')
		{
			if (Link_End_Type == 'M') // MM
				p = Own<CLink>(pMPA[Link_Start_ID], pMPA[Link_End_ID]);
			else // MC
				p = Own<CLink>(pMPA[Link_Start_ID], pCA[Link_End_ID]);
		}
		else
		{
			if (Link_End_Type == 'C') // CC
				p = Own<CLink>(pCA[Link_Start_ID], pCA[Link_End_ID]);
			else// CM
				p = Own<CLink>(pCA[Link_Start_ID], pMPA[Link_End_ID]);
		}
		//p = Own<CLink>(pMPA[Link_Start_ID], pMPA[Link_End_ID]);


		p->Explicit_Layout = p->Explicit_Layout || explicit_layout;
		if (p->Explicit_Layout && lane_width >= 2 && lane_width <= LANE_WIDTH)
			p->Lane_Width = lane_width;
		p->Object_ID = Object_Id;
		//printf("p->Object_ID = %d\n", p->Object_ID);
		p->Object_Type = 'R';
		p->Object_Label = Object_Label;
		//printf("p->Object_Label = %d\n", p->Object_Label);
		p->Road_Id = Road_Id;
		//printf("p->Road_Id = %d\n", p->Road_Id);
        p->Lane_Number = Lane_Number;
        p->Lane_Start_Point.resize(Lane_Number);
        p->Lane_End_Point.resize(Lane_Number);
        p->Lane_Middle_Start_Point.resize(Lane_Number);
        p->Lane_Middle_End_Point.resize(Lane_Number);
		//p->Lane_Number = webParmInfo.laneNum;
		//printf("SimFun.cpp 651\n");
		if (Guidance_or_Not == 1)
		{
			p->guidance = Own<CGuidance>(Guidance_Number, p->Object_ID);
			Guidance_Number++;
		}
		else
			p->guidance = NULL;

		//printf("SimFun.cpp 660\n");

		p->Is_Origin = Is_Origin;
		p->Is_Dest = Is_Dest;
		p->Is_Curve = Is_Curve;
		p->Limited_Speed = Limited_Speed;
		p->Path_Id = Path_Id;
		p->Time_Distribution_Type = Time_Distribution_Type;
		p->Time_Distribution_P1 = Time_Distribution_P1;
		p->Time_Distribution_P2 = Time_Distribution_P2;

		//printf("SimFun.cpp 672\n");

		//Detector_Array初始化为NULL，如Link_End/Object_Type为C再进行赋值

		for (int k = 0; k < MAX_DETECTOR_NUMBER; k++)
			p->Detector_Array[k] = NULL;

		// Detector_Location
		if (Link_End_Type == 'C')
		{
			for (int j = 0; j < 3; j++)
			{
				if (Detector_Location[j] >= 0 || Detector_Location[j] == DETECTOR_IN_BEGINNING)
					p->Detector_Array[j] = Own<CDetector>(p->Object_ID, j, Detector_Location[j]);
			}
		}

		pRA[i] = p;
	}
	return Length; //return  Link_Number
}

//2021.11 为适配地图上有不同车道数的道路进行修改
int CSimuFun::Get_XML_Lane(int linkNum)
{
	int laneNumPerLink = 0;
	int totalLaneNum = 0;
	for (int linkID = 0; linkID < linkNum; ++linkID)
	{
		laneNumPerLink = Link_Array[linkID]->Lane_Number;
        if (laneNumPerLink > INT_MAX - totalLaneNum) throw std::overflow_error("Lane index overflow");
        Lane_Array[linkID].reserve(laneNumPerLink);
        for (int lane = 0; lane < laneNumPerLink; ++lane) Lane_Array[linkID].push_back(Own<CLane>());
        totalLaneNum += laneNumPerLink;
		Lane_Array[linkID][0]->Lane_ID = 0;
		Lane_Array[linkID][0]->Left_Turn = true;
		Lane_Array[linkID][0]->Straight_Turn = false;
		Lane_Array[linkID][0]->Right_Turn = false;

		for (int laneID = 1; laneID < laneNumPerLink - 1; ++laneID)
		{
			Lane_Array[linkID][laneID]->Lane_ID = laneID;
			Lane_Array[linkID][laneID]->Left_Turn = false;
			Lane_Array[linkID][laneID]->Straight_Turn = true;
			Lane_Array[linkID][laneID]->Right_Turn = false;
		}
		if (laneNumPerLink >= 2)
		{
			Lane_Array[linkID][laneNumPerLink - 1]->Lane_ID = laneNumPerLink - 1;
			Lane_Array[linkID][laneNumPerLink - 1]->Left_Turn = false;
			Lane_Array[linkID][laneNumPerLink - 1]->Straight_Turn = false;
			Lane_Array[linkID][laneNumPerLink - 1]->Right_Turn = true;
		}
	}
	return totalLaneNum;
}
void CSimuFun::Get_XML_FixedODMap()
{
	for (int i = 0; i < webParmInfo.roadNum; ++i)
	{
		int Origin = webParmInfo.od[i].orgin;
		if (Origin < 0 || Origin >= G_Link_Number || !Link_Array[Origin])
			throw std::invalid_argument("Unknown OD orginID " + std::to_string(Origin));
		int Demand = webParmInfo.flow[i].demand;//以前是-> 写错了？
		FixedODMapOrigin fo{ Origin, Demand, 0 ,"" };
		if (webParmInfo.od[i].inputPath !=  "") {
			fo.online = 1;
			fo.input = webParmInfo.od[i].inputPath;
		}		
        for (const auto& weight : webParmInfo.od[i].dist) {
            if (weight.dest < 0 || weight.dest >= G_Link_Number)
                throw std::invalid_argument("Unknown destination road");
            Fixed_OD_Map.emplace(fo, FixedODMapDest{weight.dest, weight.percent});
        }
        if (webParmInfo.od[i].dist.empty()) {
            if (Demand > 0) throw std::invalid_argument("No positive destination for active origin");
            Fixed_OD_Map.emplace(fo, FixedODMapDest{Origin, 0});
        }
	}
}

//2021.11.23 修改为读取xml配置文件中的流量信息、OD矩阵、信号灯相位
//void CSimuFun::Get_XML_SimConfig() {
//	//初始化pdom指针打开配置文件
//	extern string Config_File_PathName;
//	MSXML2::IXMLDOMDocumentPtr ConfigPDOM;
//	CoInitialize(NULL);
//	HRESULT hr = ConfigPDOM.CreateInstance(__uuidof(MSXML2::DOMDocument60));
//	if (!SUCCEEDED(hr))
//		printf("#Failed when loading Config XML file"));
//	//Config_File_PathName = "D:\\map\\testcfg.xml";
//	std::cout << "配置路径:" << Config_File_PathName << std::endl;
//	if (!ConfigPDOM->load(_variant_t(Config_File_PathName))) {
//		printf("#Failed when loading config xml"));
//	}
//	MSXML2::IXMLDOMNodePtr pSubNode;
//	_bstr_t  strRequestType;
//	//读取xml-基本信息
//	pSubNode = ConfigPDOM->selectSingleNode("Data/roadNum");
//	strRequestType = pSubNode->Gettext();
//	webParmInfo.roadNum = atoi(strRequestType.operator char* ());
//	pSubNode = ConfigPDOM->selectSingleNode("Data/laneNum");
//	strRequestType = pSubNode->Gettext();
//	webParmInfo.laneNum = atoi(strRequestType.operator char* ());
//	pSubNode = ConfigPDOM->selectSingleNode("Data/controllerNum");
//	strRequestType = pSubNode->Gettext();
//	webParmInfo.controllerNum = atoi(strRequestType.operator char* ());
//	pSubNode = ConfigPDOM->selectSingleNode("Data/vehicleFollowModelNum");
//	strRequestType = pSubNode->Gettext();
//	webParmInfo.vehicleFollowModelNum = atoi(strRequestType.operator char* ());
//	pSubNode = ConfigPDOM->selectSingleNode("Data/vehicleChangeLaneModelNum");
//	strRequestType = pSubNode->Gettext();
//	webParmInfo.vehicleChangeLaneModelNum = atoi(strRequestType.operator char* ());
//	//读取xml-流量信息
//	MSXML2::IXMLDOMNodeListPtr pNodeFlow_roadID = ConfigPDOM->selectNodes("Data/flow");
//	MSXML2::IXMLDOMNodeListPtr pNodeFlow_policy = ConfigPDOM->selectNodes("Data/flow");
//	MSXML2::IXMLDOMNodeListPtr pNodeFlow_demand = ConfigPDOM->selectNodes("Data/flow");
//	MSXML2::IXMLDOMNodeListPtr pNodeFlow_extra = ConfigPDOM->selectNodes("Data/flow");
//	for (int i = 0; i < pNodeFlow_roadID->Getlength();i++) {
//		pSubNode = pNodeFlow_roadID->nextNode()->selectSingleNode("roadID");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.flow[i].roadID = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeFlow_policy->nextNode()->selectSingleNode("policy");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.flow[i].policy = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeFlow_demand->nextNode()->selectSingleNode("demand");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.flow[i].demand = atof(strRequestType.operator char* ());
//		pSubNode = pNodeFlow_extra->nextNode()->selectSingleNode("extra");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.flow[i].extra = atof(strRequestType.operator char* ());
//	}
//	//读取xml-OD矩阵
//	MSXML2::IXMLDOMNodeListPtr pNodeOD_orginID = ConfigPDOM->selectNodes("Data/OD/orgin");
//	MSXML2::IXMLDOMNodeListPtr pNodeOD_dist = ConfigPDOM->selectNodes("Data/OD/orgin");
//	MSXML2::IXMLDOMNodeListPtr pNodeOD_dist_2 = ConfigPDOM->selectNodes("Data/OD/orgin");
//	for (int i = 0; i < pNodeOD_orginID->Getlength(); i++) {
//		pSubNode = pNodeOD_orginID->nextNode()->selectSingleNode("orginID");
//		strRequestType = pSubNode->Gettext();
//		int oId = atoi(strRequestType.operator char* ());
//		webParmInfo.od[i].orgin = oId;
//		MSXML2::IXMLDOMNodeListPtr pNodeOD_dist_dest = pNodeOD_dist->nextNode()->selectNodes("dist");
//		MSXML2::IXMLDOMNodeListPtr pNodeOD_dist_percent = pNodeOD_dist_2->nextNode()->selectNodes("dist");
//		for (int j = 0; j < pNodeOD_dist_dest->Getlength(); j++) {
//			pSubNode = pNodeOD_dist_dest->nextNode()->selectSingleNode("dest");
//			strRequestType = pSubNode->Gettext();
//			int dId = atoi(strRequestType.operator char* ());
//			pSubNode = pNodeOD_dist_percent->nextNode()->selectSingleNode("percent");
//			strRequestType = pSubNode->Gettext();
//			float percent = atof(strRequestType.operator char* ());			
//			webParmInfo.od[i].dist[j].dest = dId;
//			webParmInfo.od[i].dist[j].percent = percent;
//		}
//	}
//	//读取xml-信号灯相位
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_crossID = ConfigPDOM->selectNodes("Data/SG/signal");
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_cycleTime = ConfigPDOM->selectNodes("Data/SG/signal");
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_ewLeft = ConfigPDOM->selectNodes("Data/SG/signal");
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_ewStraight = ConfigPDOM->selectNodes("Data/SG/signal");
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_snLeft = ConfigPDOM->selectNodes("Data/SG/signal");
//	MSXML2::IXMLDOMNodeListPtr pNodeSG_snStraight = ConfigPDOM->selectNodes("Data/SG/signal");
//	for (int i = 0; i < pNodeSG_crossID->Getlength(); i++) {
//		pSubNode = pNodeSG_crossID->nextNode()->selectSingleNode("crossID");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].crossID = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeSG_cycleTime->nextNode()->selectSingleNode("cycleTime");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].cycleTime = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeSG_ewLeft->nextNode()->selectSingleNode("ewLeft");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].ewLeft = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeSG_ewStraight->nextNode()->selectSingleNode("ewStraight");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].ewStraight = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeSG_snLeft->nextNode()->selectSingleNode("snLeft");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].snLeft = atoi(strRequestType.operator char* ());
//		pSubNode = pNodeSG_snStraight->nextNode()->selectSingleNode("snStraight");
//		strRequestType = pSubNode->Gettext();
//		webParmInfo.signal[i].snStraight = atoi(strRequestType.operator char* ());
//	}
//	
//}

namespace {
int RequiredId(xmlNodePtr row, const char* field, int limit)
{
	int id = -1;
	for (auto* child = row->children; child; child = child->next) {
		if (child->type != XML_ELEMENT_NODE || xmlStrcmp(child->name, BAD_CAST field)) continue;
		if (id >= 0) throw std::invalid_argument(std::string("Duplicate field ") + field);
		auto* content = xmlNodeGetContent(child);
		std::istringstream input(content ? reinterpret_cast<char*>(content) : "");
		xmlFree(content);
		char extra;
		if (!(input >> id) || (input >> extra) || id < 0 || id >= limit)
			throw std::invalid_argument(std::string("Invalid ") + field);
	}
	if (id < 0) throw std::invalid_argument(std::string("Missing ") + field);
	return id;
}
}

void CSimuFun::Get_XML_SimConfig() {
    webParmInfo = {};

	extern string Config_File_PathName;

	//打开xml文档
	xmlDocPtr doc = NULL;
	xmlNodePtr pRoot = NULL;
	doc = getDoc(Config_File_PathName);
    std::unique_ptr<xmlDoc, decltype(&xmlFreeDoc)> docOwner(doc, xmlFreeDoc);
	std::cout << "Config Path(WebParam): " << Config_File_PathName << std::endl;
	if (doc == NULL)
	{
		std::cout << __LINE__ << __FUNCTION__ << ": Failed when loading Config XML file\n";
		throw std::runtime_error("Invalid simulation config: missing required Data, flow, OD or signal nodes");
	}

	xmlNodeSetPtr nodeSet;

	// /Data
	xmlChar* xpath = BAD_CAST"/Data";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL) {
		std::cout << __LINE__ << __FUNCTION__ << ": Fault, result is NULL\n";
		throw std::runtime_error("Invalid simulation config: missing required Data, flow, OD or signal nodes");
	}
	nodeSet = result->nodesetval;
	xmlNodePtr cur, Phase_Child, Connect_Child, child;
	char* content;

	cur = nodeSet->nodeTab[0]->xmlChildrenNode;
	while (cur) {
		if (cur->type == XML_ELEMENT_NODE) {
			content = LeafText(cur);
			if (!xmlStrcmp(cur->name, BAD_CAST"roadNum")) {
				webParmInfo.roadNum = atoi(content);
				//printf("roadNum = %d\n", webParmInfo.roadNum);
			}
			else if (!xmlStrcmp(cur->name, BAD_CAST"laneNum")) {
				webParmInfo.laneNum = atoi(content);
				//printf("laneNum = %d\n", webParmInfo.laneNum);
			}
			else if (!xmlStrcmp(cur->name, BAD_CAST"controllerNum")) {
				webParmInfo.controllerNum = atoi(content);
				//printf("controllerNum = %d\n", webParmInfo.controllerNum);
			}
			else if (!xmlStrcmp(cur->name, BAD_CAST"vehicleFollowModelNum")) {
				webParmInfo.vehicleFollowModelNum = atoi(content);
				//printf("vehicleFollowModelNum = %d\n", webParmInfo.vehicleFollowModelNum);
			}
			else if (!xmlStrcmp(cur->name, BAD_CAST"vehicleChangeLaneModelNum")) {
				webParmInfo.vehicleChangeLaneModelNum = atoi(content);
				//printf("vehicleChangeLaneModelNum = %d\n", webParmInfo.vehicleChangeLaneModelNum);
			}
		}
		cur = cur->next;
	}

	// /Data/flow
	if (webParmInfo.roadNum < 0 || webParmInfo.controllerNum < 0)
        throw std::runtime_error("Invalid simulation config counts");
	xpath = (xmlChar*)BAD_CAST"/Data/flow";
	result.reset(getNodeset(doc, xpath));
	if (result == NULL) {
		std::cout << __LINE__ << __FUNCTION__ << ": Fault, flow result is NULL\n";
		throw std::runtime_error("Invalid simulation config: missing required Data, flow, OD or signal nodes");
	}
	nodeSet = result->nodesetval;

	int Length = nodeSet->nodeNr;
	if (Length != webParmInfo.roadNum) throw std::invalid_argument("flow roadID count must match roadNum");
	std::map<int, trafficFlowParm> flows;
	for (int i = 0; i < Length; i++) {
		auto* row = nodeSet->nodeTab[i];
		const int id = RequiredId(row, "roadID", INT_MAX);
		auto [entry, inserted] = flows.try_emplace(id);
		if (!inserted) throw std::invalid_argument("Duplicate flow roadID " + std::to_string(id));
		auto& flow = entry->second;
		flow.roadID = id;
		for (cur = row->children; cur; cur = cur->next) {
			if (cur->type != XML_ELEMENT_NODE) continue;
			content = LeafText(cur);
			if (!xmlStrcmp(cur->name, BAD_CAST"policy")) flow.policy = atoi(content);
			else if (!xmlStrcmp(cur->name, BAD_CAST"demand")) flow.demand = atof(content);
			else if (!xmlStrcmp(cur->name, BAD_CAST"extra")) flow.extra = atof(content);

		}
	}

	xpath = (xmlChar*)BAD_CAST"/Data/OD/orgin";
	result.reset(getNodeset(doc, xpath));
	if (result == NULL) {
		std::cout << __LINE__ << __FUNCTION__ << ": Fault, result is NULL\n";
		throw std::runtime_error("Invalid simulation config: missing required Data, flow, OD or signal nodes");
	}
	nodeSet = result->nodesetval;

	Length = nodeSet->nodeNr;
	if (Length != webParmInfo.roadNum) throw std::invalid_argument("OD orginID count must match roadNum");
	ChargeNetwork(Length, sizeof(NetworkOD) + sizeof(trafficFlowParm) + 192);
    webParmInfo.flow.resize(Length);
    webParmInfo.od.resize(Length);
    std::set<int> origins;
	for (int i = 0; i < Length; i++) {
		auto* row = nodeSet->nodeTab[i];
		const int id = RequiredId(row, "orginID", INT_MAX);
		if (!origins.insert(id).second)
			throw std::invalid_argument("Duplicate OD orginID " + std::to_string(id));
		const auto found = flows.find(id);
		if (found == flows.end()) throw std::invalid_argument("Missing flow roadID " + std::to_string(id));
		// Keep the complete generation policy aligned with its OD row, even for sparse road IDs.
		webParmInfo.od[i].orgin = id;
        std::unique_ptr<xmlChar, decltype(xmlFree)> allocation(xmlGetProp(row, BAD_CAST "allocation"), xmlFree);
        webParmInfo.od[i].roundRobin = allocation && xmlStrEqual(allocation.get(), BAD_CAST "round_robin");
		webParmInfo.flow[i] = found->second;
		cur = row->children;
        int count = 0;
        for (; cur; cur = cur->next) {
            if (cur->type != XML_ELEMENT_NODE || xmlStrcmp(cur->name, BAD_CAST "dist")) continue;
            if (++count > webParmInfo.roadNum) throw std::runtime_error("Too many OD destination entries");
            const int dest = RequiredId(cur, "dest", INT_MAX);
            float probability = 0;
            for (child = cur->children; child; child = child->next)
                if (child->type == XML_ELEMENT_NODE && !xmlStrcmp(child->name, BAD_CAST "percent"))
                    probability = float(atof(LeafText(child)));
            if (!std::isfinite(probability) || probability < 0)
                throw std::invalid_argument("Invalid destination probability");
            if (probability > 0) {
                ChargeNetwork(1, 192);
                webParmInfo.od[i].dist.push_back({dest, probability});
            } else if (webParmInfo.zeroWeightDestinations.insert(dest).second) {
                // A plugin can still end here. Store the road once across all OD rows.
                ChargeNetwork(1, 64);
            }
        }
    }

	// /Data/SG
	if (webParmInfo.controllerNum == 0) return; // No SG entries are needed without controllers.
	xpath = (xmlChar*)BAD_CAST"/Data/SG/signal";
	result.reset(getNodeset(doc, xpath));
	if (result == NULL) {
		std::cout << __LINE__ << __FUNCTION__ << ": Fault, result is NULL\n";
		throw std::runtime_error("Invalid simulation config: missing required Data, flow, OD or signal nodes");
	}
	nodeSet = result->nodesetval;

	Length = nodeSet->nodeNr;
	if (Length != webParmInfo.controllerNum) throw std::runtime_error("signal count must match controllerNum");
    ChargeNetwork(Length, sizeof(signalParm));
    webParmInfo.signal.resize(Length);
	for (int i = 0; i < Length; i++) {
		//rintf("Signal %d: \n", i);
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur) {
			if (cur->type == XML_ELEMENT_NODE) {
				content = LeafText(cur);
				if (!xmlStrcmp(cur->name, BAD_CAST"crossID")) {
					webParmInfo.signal[i].crossID = atoi(content);
					//printf(" crossID = %d\n", webParmInfo.signal[i].crossID);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST"cycleTime")) {
					webParmInfo.signal[i].cycleTime = atoi(content);
					//printf(" cycleTime = %d\n", webParmInfo.signal[i].cycleTime);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST"ewLeft")) {
					webParmInfo.signal[i].ewLeft = atoi(content);
					//printf(" ewLeft = %d\n", webParmInfo.signal[i].ewLeft);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST"ewStraight")) {
					webParmInfo.signal[i].ewStraight = atoi(content);
					//printf(" ewStraight = %d\n", webParmInfo.signal[i].ewStraight);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST"snLeft")) {
					webParmInfo.signal[i].snLeft = atoi(content);
					//printf(" snLeft = %d\n", webParmInfo.signal[i].snLeft);
				}
				else if (!xmlStrcmp(cur->name, BAD_CAST"snStraight")) {
					webParmInfo.signal[i].snStraight = atoi(content);
					//printf(" snStraight = %d\n", webParmInfo.signal[i].snStraight);
				}
			}
			cur = cur->next;
		}
	}
}

/*int CSimuFun::Get_XML_Demand(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
{
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	int i = 0;
	MSXML2::IXMLDOMNodeListPtr pNodeList_Time = NULL;
	pNodeList_Time = pDOM->selectNodes("Data/Demand");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Value = NULL;
	pNodeList_Value = pDOM->selectNodes("Data/Demand");
	int length = pNodeList_Time->Getlength();
	for (i = 0; i < length; i++)
	{
		double Time;
		pSubNode = pNodeList_Time->nextNode()->selectSingleNode("Time");
		strRequestType = pSubNode->Gettext();
		Time = atof(strRequestType.operator char* ());
		Demand_Array[i][0] = Time;

		double Value;
		pSubNode = pNodeList_Value->nextNode()->selectSingleNode("Value");
		strRequestType = pSubNode->Gettext();
		Value = atof(strRequestType.operator char* ());
		Demand_Array[i][1] = Value;
	}
	return  length;
}*/

int CSimuFun::Get_XML_Demand(xmlDocPtr doc)
{
	//使用Xpath获取所有的Demand
	xmlChar* xpath = BAD_CAST "/Data/Demand";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_Demand() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur;

	int Length = nodeSet->nodeNr;
    if (Length > MAX_DEMAND_NUMBER) throw std::invalid_argument("Too many historical Demand entries");
	char* content;

	for (int i = 0; i < Length; i++)
	{
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				if (!xmlStrcmp(cur->name, BAD_CAST "Time"))
					Demand_Array[i][0] = atof(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Value"))
					Demand_Array[i][1] = atof(content);
			}
			cur = cur->next;
		}
	}
	return Length;
}

/*int CSimuFun::Get_XML_OD(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
{
	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
	MSXML2::IXMLDOMNodePtr pSubNode;
	_bstr_t  strRequestType;
	extern Struct_FixedOD FixedOD_Array[MAX_FixedOD_NUMBER];
	MSXML2::IXMLDOMNodeListPtr pNodeList_FixedOD = NULL;
	pNodeList_FixedOD = pDOM->selectNodes("Data/FixedOD");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Origin = NULL;
	pNodeList_Origin = pDOM->selectNodes("Data/FixedOD");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Destination = NULL;
	pNodeList_Destination = pDOM->selectNodes("Data/FixedOD");
	MSXML2::IXMLDOMNodeListPtr pNodeList_Demand = NULL;
	pNodeList_Demand = pDOM->selectNodes("Data/FixedOD");
	int length = pNodeList_FixedOD->Getlength();
	for (int i = 0; i < length; i++)
	{
		int Origin_ID;
		pSubNode = pNodeList_Origin->nextNode()->selectSingleNode("Origin");
		strRequestType = pSubNode->Gettext();
		Origin_ID = atoi(strRequestType.operator char* ());

		int Dest_ID;
		pSubNode = pNodeList_Destination->nextNode()->selectSingleNode("Destination");
		strRequestType = pSubNode->Gettext();
		Dest_ID = atoi(strRequestType.operator char* ());

		int Demand;
		pSubNode = pNodeList_Demand->nextNode()->selectSingleNode("Demand");
		strRequestType = pSubNode->Gettext();
		Demand = atoi(strRequestType.operator char* ());

		FixedOD_Array[i].Origin = Origin_ID;
		FixedOD_Array[i].Dest = Dest_ID;
		FixedOD_Array[i].Demand = Demand;
	}
	return  length;
}*/

int CSimuFun::Get_XML_OD(xmlDocPtr doc)
{
	//使用Xpath获取所有的FixedOD
	xmlChar* xpath = BAD_CAST "/Data/FixedOD";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		//printf("Fault, result in Get_XML_OD() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur;

	int Length = nodeSet->nodeNr;
    if (Length > MAX_FixedOD_NUMBER) throw std::invalid_argument("Too many historical OD entries");
	char* content;

	for (int i = 0; i < Length; i++)
	{
		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				if (!xmlStrcmp(cur->name, BAD_CAST "Origin"))
					FixedOD_Array[i].Origin = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Destination"))
					FixedOD_Array[i].Dest = atoi(content);
				else if (!xmlStrcmp(cur->name, BAD_CAST "Demand"))
					FixedOD_Array[i].Demand = atoi(content);
			}
			cur = cur->next;
		}
	}

	return Length;
}
void CSimuFun::Set_Linking_Object()
{
    for (int id = 0; id < G_Link_Number; ++id) {
        auto* end = Link_Array[id]->End_Object;
        if (end->Object_Type == 'C') IncomingLinks.at(end->Object_ID).push_back(id);
    }
}
//int CSimuFun::Get_XML_Controller(MSXML2::IXMLDOMDocumentPtr  pDOMDoc)
//{
//	MSXML2::IXMLDOMDocumentPtr  pDOM = pDOMDoc;
//	MSXML2::IXMLDOMNodePtr pSubNode;
//	_bstr_t  strRequestType;
//	int i;
//	int j;
//	int Flag;
//	int Cross_ID;
//	int Cycle_Time;
//	int Phase_Number;
//	int Direction;
//	int Phase_ID;
//	int Connect_Link_ID_1;
//	int Connect_Link_ID_2;
//	int Green_Percent;
//	int Green_Start_Time_Percent;
//	int Link_ID_Array[LINK_IN_ONE_PHASE];
//	int missing_direcction = 0;
//	CPhase* Phase_Array[MAX_PHASE_NUMBER];
//	Struct_Control Control_Info;
//
//	for (i = 0; i < MAX_PHASE_NUMBER; i++)
//		Phase_Array[i] = NULL;
//	for (i = 0; i < LINK_IN_ONE_PHASE; i++)
//		Link_ID_Array[i] = -1;
//	///////////////////////////////////////////////////////////
//	//Get data from XML file
//	///////////////////////
//	//	Cross_ID
//	//	Cycle_Time
//	//	Phase_Number
//	//  Phase
//	//	   |--Connect_Link_ID
//	//     |    |--A
//	//     |    |--B
//	//	   |--Phase_ID
//	//     |--Direction
//	//     |--Green_Percent
//	//	   |--Green_Start_Time_Percent
//	///////////////////////
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Cross_ID = NULL;
//	pNodeList_Cross_ID = pDOM->selectNodes("Data/Controller");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Cycle_Time = NULL;
//	pNodeList_Cycle_Time = pDOM->selectNodes("Data/Controller");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Phase_Amount = NULL;
//	pNodeList_Phase_Amount = pDOM->selectNodes("Data/Controller");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Connect_Link_ID_1 = NULL;
//	pNodeList_Connect_Link_ID_1 = pDOM->selectNodes("Data/Controller/Phase/Connect_Link_ID");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Connect_Link_ID_2 = NULL;
//	pNodeList_Connect_Link_ID_2 = pDOM->selectNodes("Data/Controller/Phase/Connect_Link_ID");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Phase_ID = NULL;
//	pNodeList_Phase_ID = pDOM->selectNodes("Data/Controller/Phase");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Direction = NULL;
//	pNodeList_Direction = pDOM->selectNodes("Data/Controller/Phase");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Green_Percent = NULL;
//	pNodeList_Green_Percent = pDOM->selectNodes("Data/Controller/Phase");
//	MSXML2::IXMLDOMNodeListPtr pNodeList_Green_Start_Time_Percent = NULL;
//	pNodeList_Green_Start_Time_Percent = pDOM->selectNodes("Data/Controller/Phase");
//	if (G_Cross_Number < pNodeList_Cross_ID->Getlength())
//	{
//		printf("too many controller"));
//	}
//	for (i = 0; i < webParmInfo.controllerNum; i++)
//	{
//		Cross_ID = webParmInfo.signal[i].crossID;	// add 19.06.06
//		Cycle_Time = webParmInfo.signal[i].cycleTime;	// add 19.06.06
//		//////////////////////
//		//Phase_Number
//		pSubNode = pNodeList_Phase_Amount->nextNode()->selectSingleNode("Phase_Number");
//		strRequestType = pSubNode->Gettext();
//		Phase_Number = atoi(strRequestType.operator char* ());
//		///////////////////////
//		//initial Control_Info(a part)   Cross_ID  Cycle_Time
//		Control_Info.Cross_ID = Cross_ID;
//		Control_Info.Cycle_Time = Cycle_Time;
//		CacSignalGreen(webParmInfo.signal[i].crossID, webParmInfo.signal[i].cycleTime, webParmInfo.signal[i].ewStraight,
//			webParmInfo.signal[i].ewLeft, webParmInfo.signal[i].snStraight, webParmInfo.signal[i].snLeft);
//		///////////////////////
//		//Phase
//		for (j = 0; j < Phase_Number; j++)
//		{
//			//////////////////////
//			//Connect_Link_ID_1
//			pSubNode = pNodeList_Connect_Link_ID_1->nextNode()->selectSingleNode("A");
//			strRequestType = pSubNode->Gettext();
//			Connect_Link_ID_1 = atoi(strRequestType.operator char* ());
//			Connect_Link_ID_1 = Deal_with_Deviation_XML(Connect_Link_ID_1, DEVIATION_XML);
//			if (Connect_Link_ID_1 < 0) {
//				missing_direcction = Connect_Link_ID_1;
//			}
//			//////////////////////
//			//Connect_Link_ID_2
//			pSubNode = pNodeList_Connect_Link_ID_2->nextNode()->selectSingleNode("B");
//			strRequestType = pSubNode->Gettext();
//			Connect_Link_ID_2 = atoi(strRequestType.operator char* ());
//			Connect_Link_ID_2 = Deal_with_Deviation_XML(Connect_Link_ID_2, DEVIATION_XML);
//			if (Connect_Link_ID_2 < 0) {
//				missing_direcction = Connect_Link_ID_2;
//			}
//			//////////////////////
//			//Phase_ID
//			pSubNode = pNodeList_Phase_ID->nextNode()->selectSingleNode("Phase_ID");
//			strRequestType = pSubNode->Gettext();
//			Phase_ID = atoi(strRequestType.operator char* ());
//			Phase_ID = Deal_with_Deviation_XML(Phase_ID, DEVIATION_XML);
//			//////////////////////
//			//Direction
//			pSubNode = pNodeList_Direction->nextNode()->selectSingleNode("Direction");
//			strRequestType = pSubNode->Gettext();
//			Direction = atoi(strRequestType.operator char* ());
//			//////////////////////
//			//Green_Percent
//			/*pSubNode=pNodeList_Green_Percent->nextNode()->selectSingleNode("Green_Percent");
//			strRequestType=pSubNode->Gettext();
//			Green_Percent= atoi(strRequestType.operator char*())  ;*/
//			Green_Percent = newPhaseInfo[j].greenPercent;	// add 19.06.06
//			//////////////////////
//			//Green_Start_Time
//			/*pSubNode=pNodeList_Green_Start_Time_Percent->nextNode()->selectSingleNode("Green_Start_Time_Percent");
//			strRequestType=pSubNode->Gettext();
//			Green_Start_Time_Percent= atoi(strRequestType.operator char*())  ; */
//			Green_Start_Time_Percent = newPhaseInfo[j].greenStartPercent;	// add 19.06.06
//			Link_ID_Array[0] = Connect_Link_ID_1;
//			Link_ID_Array[1] = Connect_Link_ID_2;
//			//Gen a phase based on XML data, but there is still no Green_Percent information
//			try
//			{
//				CPhase* Phase = new CPhase(Phase_ID, ALL_GREEN, Direction, INIT_CONTROL_CYCLE, START_TIME_ALL_GREEN, Link_ID_Array);   //Leaking Memory--3
//				Phase_Array[j] = Phase;
//			}
//			catch (std::bad_alloc &a)
//			{
//				string str = string(a.what());
//				AfxMessageBox(str + "\n" + "Error---CSimuFun::Get_XML_Link( )~~~4");
//				return -1;
//			}
//
//			Control_Info.Phase_Info_Array[j].Green_Percent = Green_Percent;
//			Control_Info.Phase_Info_Array[j].Green_Start_Time_Percent = Green_Start_Time_Percent;
//			Control_Info.Phase_Info_Array[j].Phase_ID = Phase_ID;
//		}
//
//		//end
//
//		/////////////////////////////////////////////////////////
//		//save it to intersection
//		CController* Controller = new CController(Cross_ID, Phase_Number);
//		Controller->Init_Control_Info = Control_Info;
//		for (j = 0; j < Phase_Number; j++)
//		{
//			Controller->Add_Phase(Phase_Array[j]);
//		}
//		Cross_Array[Cross_ID]->Controller = Controller;
//		Cross_Array[Cross_ID]->Missing_Direction = missing_direcction;
//
//		Controller = NULL;
//
//		//the results of initialization 
//		//there is phases in Phase_Array of Controller, but no data in phase or all green, so it is the state without control
//		//there is initial control information in Init_Control_Info----as initializing point control information
//	}
//
//	if (pNodeList_Cross_ID->Getlength() > 0)
//	{
//		Flag = 1;
//	}
//	else
//	{
//		Flag = 0;
//	}
//	return Flag;
//}

int CSimuFun::Get_XML_Controller(xmlDocPtr doc)
{
	int i;
	int j;
	int Flag;
	int Cross_ID;
	int Cycle_Time;
	int Phase_Number;
	int Direction;
	int Phase_ID;
	int Connect_Link_ID_1;
	int Connect_Link_ID_2;
	int Green_Percent;
	int Green_Start_Time_Percent;
	int Link_ID_Array[LINK_IN_ONE_PHASE];
	int missing_direction = 0;
	CPhase* Phase_Array[MAX_PHASE_NUMBER];
	Struct_Control Control_Info;

	for (i = 0; i < MAX_PHASE_NUMBER; i++)
		Phase_Array[i] = NULL;
	for (i = 0; i < LINK_IN_ONE_PHASE; i++)
		Link_ID_Array[i] = -1;
	///////////////////////////////////////////////////////////
	//Get data from XML file
	///////////////////////
	//	Cross_ID
	//	Cycle_Time
	//	Phase_Number
	//  Phase
	//	   |--Connect_Link_ID
	//     |    |--A
	//     |    |--B
	//	   |--Phase_ID
	//     |--Direction
	//     |--Green_Percent
	//	   |--Green_Start_Time_Percent
	///////////////////////

	//使用Xpath获取所有的Controller
	xmlChar* xpath = BAD_CAST "/Data/Controller";
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(getNodeset(doc, xpath), xmlXPathFreeObject);
	if (result == NULL)
	{
		printf("Fault, result in Get_XML_Controller() is NULL\n");
		return 0;
	}
	xmlNodeSetPtr nodeSet = result->nodesetval;
	xmlNodePtr cur, Phase_Child, Connect_Child;

	int Length = nodeSet->nodeNr;
	char* content;

	if (G_Cross_Number < Length || webParmInfo.controllerNum > Length)
        throw std::invalid_argument("Invalid controller count");
	//printf("in Get_XML_Controller start reading!\n");
	//printf("webParmInfo.controllerNum = %d\n", webParmInfo.controllerNum);

	for (int i = 0, j = 0; i < webParmInfo.controllerNum; i++)
	{
		//printf("Controller %d:\n", i);
		j = 0;
		// 对每一个Controller的处理
		// Cross_ID
        Phase_Number = 0;
        Cross_ID = webParmInfo.signal[i].crossID;
        if (Cross_ID < 0 || Cross_ID >= G_Cross_Number || Cross_Array[Cross_ID]->Controller)
            throw std::invalid_argument("Invalid or duplicate controller junction");
		// Cycle_Time
		Cycle_Time = webParmInfo.signal[i].cycleTime;

		//initial Control_Info(a part)   Cross_ID  Cycle_Time
		Control_Info.Cross_ID = Cross_ID;
		Control_Info.Cycle_Time = Cycle_Time;

		CacSignalGreen(webParmInfo.signal[i].crossID, webParmInfo.signal[i].cycleTime, webParmInfo.signal[i].ewStraight,
			webParmInfo.signal[i].ewLeft, webParmInfo.signal[i].snStraight, webParmInfo.signal[i].snLeft);

		cur = nodeSet->nodeTab[i];
		cur = cur->xmlChildrenNode;
		while (cur)
		{
			if (cur->type == XML_ELEMENT_NODE)
			{
				content = LeafText(cur);
				// 叶子节点 Phase_Number
				if (!xmlStrcmp(cur->name, BAD_CAST "Phase_Number"))
					Phase_Number = atoi(content);

				//非叶子节点 Phase
				else if (!xmlStrcmp(cur->name, BAD_CAST "Phase"))
				{
					// 对每一个Phase的处理
					if (j >= MAX_PHASE_NUMBER) throw std::invalid_argument("Invalid phase count");
                    Connect_Link_ID_1 = Connect_Link_ID_2 = -1;
                    Phase_Child = cur->xmlChildrenNode;
					while (Phase_Child)
					{

						if (Phase_Child->type == XML_ELEMENT_NODE)
						{
							// 对每一个Phase的子节点的处理
							content = LeafText(Phase_Child);

							// 直接赋值得到的值 Green_Percent Green_Start_Time_Percent
							Green_Percent = newPhaseInfo[j].greenPercent;
							Green_Start_Time_Percent = newPhaseInfo[j].greenStartPercent;

							// 叶子节点
							if (!xmlStrcmp(Phase_Child->name, BAD_CAST "Phase_ID"))
							{
								Phase_ID = atoi(content);
								Phase_ID = Deal_with_Deviation_XML(Phase_ID, DEVIATION_XML);
							}
							else if (!xmlStrcmp(Phase_Child->name, BAD_CAST "Direction"))
								Direction = atoi(content);

							// 非叶子节点
							else if (!xmlStrcmp(Phase_Child->name, BAD_CAST "Connect_Link_ID"))
							{
								Connect_Child = Phase_Child->xmlChildrenNode;
								while (Connect_Child)
								{
									if (Connect_Child->type == XML_ELEMENT_NODE)
									{
										content = LeafText(Connect_Child);
										if (!xmlStrcmp(Connect_Child->name, BAD_CAST "A"))
										{
											Connect_Link_ID_1 = atoi(content);
											Connect_Link_ID_1 = Deal_with_Deviation_XML(Connect_Link_ID_1, DEVIATION_XML);
											if (Connect_Link_ID_1 < 0)
											{
												missing_direction = Connect_Link_ID_1;
											}
										}
										else if (!xmlStrcmp(Connect_Child->name, BAD_CAST "B"))
										{
											Connect_Link_ID_2 = atoi(content);
											Connect_Link_ID_2 = Deal_with_Deviation_XML(Connect_Link_ID_2, DEVIATION_XML);
											if (Connect_Link_ID_2 < 0)
											{
												missing_direction = Connect_Link_ID_2;
											}
										}
									}
									Connect_Child = Connect_Child->next;
								}
							}
							
						}
						Phase_Child = Phase_Child->next;
					}
					Link_ID_Array[0] = Connect_Link_ID_1;
					Link_ID_Array[1] = Connect_Link_ID_2;
					//Gen a phase based on XML data, but there is still no Green_Percent information

                    CPhase* Phase = Own<CPhase>(Phase_ID, ALL_GREEN, Direction, INIT_CONTROL_CYCLE, START_TIME_ALL_GREEN, Link_ID_Array);
                    Phase->Set_Fixed_Window(Cycle_Time, newPhaseInfo[j].greenStartStep, newPhaseInfo[j].greenDurationSteps);
                    Phase_Array[j] = Phase;
                    Control_Info.Phase_Info_Array[j].Green_Percent = Green_Percent;
					Control_Info.Phase_Info_Array[j].Green_Start_Time_Percent = Green_Start_Time_Percent;
					Control_Info.Phase_Info_Array[j].Phase_ID = Phase_ID;
					Control_Info.Phase_Info_Array[j].Green_Duration_Steps = newPhaseInfo[j].greenDurationSteps;
					Control_Info.Phase_Info_Array[j].Green_Start_Step = newPhaseInfo[j].greenStartStep;
					j++;
				}
			}
			cur = cur->next;
		}
		/////////////////////////////////////////////////////////
		//save it to intersection
        if (Phase_Number != j) throw std::invalid_argument("Inconsistent phase count");
		CController* Controller = new CController(Cross_ID, Phase_Number);
		Controller->Init_Control_Info = Control_Info;
		for (int k = 0; k < Phase_Number; k++)
		{
			Controller->Add_Phase(Phase_Array[k]);
		}
		Cross_Array[Cross_ID]->Controller = Controller;
		Cross_Array[Cross_ID]->Missing_Direction = missing_direction;

		Controller = NULL;

		//the results of initialization
		//there is phases in Phase_Array of Controller, but no data in phase or all green, so it is the state without control
		//there is initial control information in Init_Control_Info----as initializing point control information
	}
	if (Length > 0)
	{
		Flag = 1;
	}
	else
	{
		Flag = 0;
	}
	return Flag;
}

namespace {
int MovementAttribute(xmlNodePtr node, const char* name, const std::string& context = {})
{
	auto* value = xmlGetProp(node, BAD_CAST name);
	if (!value) throw std::invalid_argument(context + "missing attribute " + name);
	char* end = nullptr;
	const long number = std::strtol(reinterpret_cast<const char*>(value), &end, 10);
	const bool valid = end != reinterpret_cast<char*>(value) && *end == '\0' && number >= 0 && number < INT_MAX;
	xmlFree(value);
	if (!valid) throw std::invalid_argument(context + "invalid attribute " + name);
	return static_cast<int>(number);
}
}

void CSimuFun::Read_Explicit_Movements(xmlDocPtr doc)
{
	std::unique_ptr<xmlXPathObject, decltype(&xmlXPathFreeObject)> result(
		getNodeset(doc, BAD_CAST "/Data/Cross[Cross_Type=4]"), xmlXPathFreeObject);
	if (!result) return;
	struct SignalConfig {
		std::map<int, int> sources;
		std::map<int, int> greens;
		int green = 0, yellow = 0, allRed = 0, offset = 0;
	};
	std::map<int, SignalConfig> signals;
	std::set<int> assigned;
	for (int i = 0; i < G_Link_Number; ++i)
	{
		auto* link = Link_Array[i];
		if (!link->Explicit_Approach) continue;
		for (int lane = 0; lane < link->Lane_Number; ++lane)
		{
			auto* entry = Lane_Array[i][lane];
			entry->Left_Turn = entry->Straight_Turn = entry->Right_Turn = false;
		}
	}
	for (int i = 0; i < result->nodesetval->nodeNr; ++i)
	{
		auto* node = result->nodesetval->nodeTab[i];
		const int id = RequiredId(node, "Object_ID", G_Cross_Number);
		auto* cross = Cross_Array[id];
		const std::string label = "Cross " + std::to_string(id) + ": ";
		for (auto* move = node->children; move; move = move->next)
		{
			if (move->type != XML_ELEMENT_NODE) continue;
			if (!xmlStrcmp(move->name, BAD_CAST "SignalApproach"))
			{
				const int source = MovementAttribute(move, "source", label);
				const int slot = MovementAttribute(move, "slot", label);
				if (source >= G_Link_Number || !Link_Array[source] || !Link_Array[source]->Explicit_Approach ||
					Link_Array[source]->End_Object != cross || !assigned.insert(source).second)
					throw std::invalid_argument(label + "invalid or duplicate source " + std::to_string(source));
				auto& config = signals[id];
				if (slot >= G_Link_Number)
					throw std::invalid_argument(label + "invalid slot " + std::to_string(slot));
				if (!config.sources.emplace(slot, source).second)
					throw std::invalid_argument(label + "duplicate slot " + std::to_string(slot));
				if (xmlHasProp(move, BAD_CAST "green")) {
					const int seconds = MovementAttribute(move, "green", label);
					if (seconds < 5 || seconds > 300)
						throw std::invalid_argument(label + "invalid phase green");
					config.greens.emplace(slot, seconds);
				}
				if (config.sources.size() == 1 && xmlHasProp(node, BAD_CAST "green")) {
					config.green = MovementAttribute(node, "green", label);
                    if (xmlHasProp(node, BAD_CAST "cycle_offset"))
                        config.offset = MovementAttribute(node, "cycle_offset", label);
					config.yellow = MovementAttribute(node, "yellow", label);
					config.allRed = MovementAttribute(node, "all_red", label);
					if (config.green < 5 || config.green > 300 || config.yellow < 1 || config.yellow > 30 ||
						config.allRed < 1 || config.allRed > 30)
						throw std::invalid_argument(label + "invalid signal timing");
				}
				continue;
			}
			if (xmlStrcmp(move->name, BAD_CAST "Movement")) continue;
			const int source = MovementAttribute(move, "source");
			const int target = MovementAttribute(move, "target");
			const bool listed = xmlHasProp(move, BAD_CAST "lane_ids") != nullptr;
            const unsigned mask = listed ? 0 : MovementAttribute(move, "lanes");
			auto* value = xmlGetProp(move, BAD_CAST "turn");
			const char turn = value && xmlStrlen(value) == 1 ? value[0] : 0;
			xmlFree(value);
			if (source >= G_Link_Number || target >= G_Link_Number || !Link_Array[source]->Explicit_Approach ||
				Link_Array[source]->End_Object != Link_Array[target]->Start_Object ||
				Link_Array[source]->End_Object != cross ||
                (!listed && (!mask || (Link_Array[source]->Lane_Number < 31 &&
                                      (mask >> Link_Array[source]->Lane_Number)))) ||
				(turn != 'L' && turn != 'S' && turn != 'R'))
				throw std::runtime_error("Invalid explicit movement");
			auto* link = Link_Array[source];
			int& next = turn == 'L' ? link->Next_Left_Link : turn == 'S' ? link->Next_Straight_Link : link->Next_Right_Link;
            // Keep the legacy single-turn fields for the Berlin trial API.
            // Explicit routing and connectors use every distinct target.
            if (next < 0) next = target;
            if (link->Explicit_Movements.count(target))
                throw std::runtime_error("Duplicate explicit movement target");
            std::vector<int> selected;
            if (listed) {
                std::unique_ptr<xmlChar, decltype(xmlFree)> ids(xmlGetProp(move, BAD_CAST "lane_ids"), xmlFree);
                if (!ids || xmlHasProp(move, BAD_CAST "lanes")) throw std::invalid_argument("Invalid lane list");
                const char* p = reinterpret_cast<const char*>(ids.get());
                const char* end = p + std::strlen(p);
                for (;;) {
                    int lane;
                    const auto parsed = std::from_chars(p, end, lane);
                    if (parsed.ec != std::errc{} || lane < 0 || lane >= link->Lane_Number ||
                        (!selected.empty() && lane <= selected.back()))
                        throw std::invalid_argument("Invalid lane ID");
                    selected.push_back(lane);
                    if (parsed.ptr == end) break;
                    if (*parsed.ptr != ',') throw std::invalid_argument("Invalid lane separator");
                    p = parsed.ptr + 1;
                }
            } else {
                for (unsigned bits = mask, lane = 0; bits; bits >>= 1, ++lane)
                    if (bits & 1) selected.push_back(lane);
            }
            for (int lane : selected) {
				auto* entry = Lane_Array[source][lane];
				if (turn == 'L') entry->Left_Turn = true;
				if (turn == 'S') entry->Straight_Turn = true;
				if (turn == 'R') entry->Right_Turn = true;
			}
            ChargeNetwork(1, sizeof(CLink::Movement) + 64);
            ChargeNetwork(selected.capacity(), sizeof(int));
            link->Explicit_Movements.emplace(target, CLink::Movement{turn, std::move(selected)});
		}
	}
	// Commit only after validating every intersection, including gaps between slots.
	for (const auto& [id, config] : signals) {
		int expected = 0;
		if (!config.greens.empty() && config.greens.size() != config.sources.size())
			throw std::invalid_argument("Incomplete phase greens");
		long long cycle = 0;
		for (const auto& entry : config.sources) {
			if (entry.first != expected)
				throw std::invalid_argument("Cross " + std::to_string(id) + ": missing slot " + std::to_string(expected));
			cycle += (config.greens.empty() ? config.green : config.greens.at(expected))
				+ config.yellow + config.allRed;
			++expected;
		}
		if (config.offset && config.offset >= cycle)
			throw std::invalid_argument("Invalid signal offset");
	}
	for (const auto& [id, config] : signals) {
		auto* cross = Cross_Array[id];
		cross->Explicit_Signal_Approaches = static_cast<int>(config.sources.size());
		if (config.green) {
			cross->Signal_Epoch = -config.offset;
			cross->Signal_Green = config.green;
			cross->Signal_Yellow = config.yellow;
			cross->Signal_All_Red = config.allRed;
		}
		for (const auto& [slot, source] : config.sources) Link_Array[source]->Explicit_Signal_Slot = slot;
		cross->Signal_Plan.clear();
		for (const auto& entry : config.greens) cross->Signal_Plan.push_back(entry.second);
	}
}

void CSimuFun::OnInitObject()
{
	//地图文件名，Global.cpp中声明
	extern string Open_File_PathName;
	/*
		实例化DOM，载入xml文件
		msxml指微软的xml语言解析器,用来解释xml语言
	*/
	//MSXML2::IXMLDOMDocumentPtr pDOM;
	//CoInitialize(NULL);
	///*
	//	HRESULT即函数返回值。如果这个函数是执行完返回的话将包含具有实际意义的数据，
	//	如果立即返回则包含状态信息--发送成功与否，并不能说明执行的如何。HRESULT 常被用作COM调用的返回值
	//*/
	//HRESULT hr = pDOM.CreateInstance(__uuidof(MSXML2::DOMDocument60));//mod 17.7.24
	//if (!SUCCEEDED(hr))
	//	printf("#Failed when loading XML file"));
	///*参数需要修改为变量*/
	////Open_File_PathName = "D:\\map\\test.xml";
	//std::cout << "地图路径:" << Open_File_PathName << std::endl;
	//if (!pDOM->load(_variant_t(Open_File_PathName))){
	//	printf("#Failed when loading traffic network")); 
	//}

	xmlDocPtr pDOM = NULL;
	xmlNodePtr pRoot = NULL;
	pDOM = getDoc((char*)Open_File_PathName.c_str());
    std::unique_ptr<xmlDoc, decltype(&xmlFreeDoc)> docOwner(pDOM, xmlFreeDoc);
	if (pDOM == NULL)
	{
		std::cout << __LINE__ << __FUNCTION__ << ": libxml2 #Failed when loading traffic network\n";
		throw std::runtime_error("Invalid road document");
	}

	G_MarginalPoint_Number = Get_XML_MarginalPoint(pDOM);
	std::cout <<"G_MarginalPoint_Number:"<< G_MarginalPoint_Number << std::endl;
	
	G_BaseLine_Number = Get_XML_BaseLine(pDOM);//firstly,parse road network shapes
	std::cout << "G_BaseLine_Number:" << G_BaseLine_Number << std::endl;
	
	G_Cross_Number = Get_XML_Cross(pDOM);
	std::cout << "G_Cross_Number:" << G_Cross_Number << std::endl;
	
	G_Link_Number = Get_XML_Link(pDOM);
	std::cout << "G_Link_Number:" << G_Link_Number << std::endl;
	
	G_Lane_Number = Get_XML_Lane(G_Link_Number);		// add 19.06.06
	std::cout << "G_Lane_Number:" << G_Lane_Number << std::endl;
	Get_XML_FixedODMap();	// add 19.06.06
	if (IS_HISTORY_MODEL)
	{
		G_Demand_Number = Get_XML_Demand(pDOM);
		G_FixedOD_Number = Get_XML_OD(pDOM);
		std::cout << "G_FixedOD_Number:" << G_FixedOD_Number << std::endl;
	}
	Set_Linking_Object();
	Get_XML_Controller(pDOM);
	Read_Explicit_Movements(pDOM);
}
//将baseline与link关联，建立道路
void CSimuFun::Enlarge_Link()
{
	for (int i = 0; i < G_Link_Number; i++)
	{
		Link_Array[i]->Enlarge_Curve_Link(BaseLine_Array[Link_Array[i]->Path_Id]);
	}
}
//1. Linking_Cross_or_Marginal[]; 
//2. Connected_Link[]; 
void CSimuFun::Set_Object_Relation()
{
    // Legacy templates expect paired arms. Never mix boundary and junction IDs.
    std::map<std::pair<CMyObject*, CMyObject*>, int> roads;
    for (const auto* link : Link_Array)
        if (!link->Explicit_Layout) roads[{link->Start_Object, link->End_Object}] = link->Object_ID;

    for (int i = 0; i < G_Cross_Number; ++i) {
        auto* cross = Cross_Array[i];
        if (cross->Cross_type == EXPLICIT_MOVEMENT_CROSS) continue;
        int arm = 0;
        for (int id : IncomingLinks[i]) {
            const auto* link = Link_Array[id];
            if (link->Explicit_Layout) continue;
            if (arm >= 5) throw std::invalid_argument("Unsupported legacy junction geometry");
            auto* from = link->Start_Object;
            cross->Linking_Cross_or_Marginal[arm] = from;
            cross->Connected_Link[arm * 2] = id;
            const auto back = roads.find({cross, from});
            if (back == roads.end()) throw std::invalid_argument("Missing reverse road on legacy junction");
            cross->Connected_Link[arm * 2 + 1] = back->second;
            ++arm;
        }
        if ((cross->Connected_Segment_Number && arm != cross->Connected_Segment_Number) ||
            arm != (cross->Cross_type == 1 ? 3 : cross->Cross_type == 3 ? 5 : 4))
            throw std::invalid_argument("Invalid legacy junction arm count");
        // T-junction movements use angular positions, never the input road order.
        // Older templates may omit the count needed by CCwise_Sort_Link.
        if (cross->Cross_type == 1 && !cross->Connected_Segment_Number)
            cross->Connected_Segment_Number = arm;
    }
}
void CSimuFun::CCwise_Sort_Link()
{
	Cpoint p0, p[5];                   //coordinate of intersections
	double SinAlpha[5];          //sin, between p[i] and x-axis
	double CosAlpha[5];        //cos, between p[i] and x-axis
	double Alpha[5];
	double pai = 3.1415926;
	int i, j, t, w;
	int Segment_Number;
	int temp_link[10];
	int q;
	for (i = 0; i < G_Cross_Number; i++)
	{
		if (Cross_Array[i]->Cross_type == EXPLICIT_MOVEMENT_CROSS) continue;
		Segment_Number = Cross_Array[i]->Connected_Segment_Number;
		p0 = Cross_Array[i]->Object_Coodinate;
		for (t = 0; t < Segment_Number; t++)
			p[t] = Cross_Array[i]->Linking_Cross_or_Marginal[t]->Object_Coodinate;

		for (j = 0; j < Segment_Number; j++)
		{
			SinAlpha[j] = (p[j].y - p0.y) / sqrt((p[j].y - p0.y) * (p[j].y - p0.y) + (p[j].x - p0.x) * (p[j].x - p0.x));
			CosAlpha[j] = (p[j].x - p0.x) / sqrt((p[j].y - p0.y) * (p[j].y - p0.y) + (p[j].x - p0.x) * (p[j].x - p0.x));

			if (SinAlpha[j] >= 0 && CosAlpha[j] >= 0)  // [0 , pai/2]
				Alpha[j] = asin(SinAlpha[j]);
			if (SinAlpha[j] >= 0 && CosAlpha[j] < 0)   // (pai/2 , pai]
				Alpha[j] = pai - asin(SinAlpha[j]);
			if (SinAlpha[j] < 0 && CosAlpha[j] <= 0)	// (pai , 3pai/2]
				Alpha[j] = pai + asin(-SinAlpha[j]);
			if (SinAlpha[j] < 0 && CosAlpha[j]>0)	// (3pai/2 , 2pai)
				Alpha[j] = 2 * pai - asin(-SinAlpha[j]);
		}
		//sort Alpha[] by ascending order
		for (j = 0; j < Segment_Number; j++)
		{
			for (w = 0; w < Segment_Number - 1; w++)
			{
				if (Alpha[w + 1] < Alpha[w])
				{
					//exchange w and w+1
					double ex_w;
					int temp1, temp2;
					CMyObject* ex_p;

					//1st: w+1-> temp
					ex_w = Alpha[w + 1];
					if (Cross_Array[i]->Linking_Cross_or_Marginal[w + 1]->Object_Type == 'C')
						ex_p = (CCross*)Cross_Array[i]->Linking_Cross_or_Marginal[w + 1];
					else
						ex_p = (CMarginalPoint*)Cross_Array[i]->Linking_Cross_or_Marginal[w + 1];
					temp1 = Cross_Array[i]->Connected_Link[(w + 1) * 2];
					temp2 = Cross_Array[i]->Connected_Link[(w + 1) * 2 + 1];

					//2nd: w->w+1
					Alpha[w + 1] = Alpha[w];
					if (Cross_Array[i]->Linking_Cross_or_Marginal[w]->Object_Type == 'C')
						Cross_Array[i]->Linking_Cross_or_Marginal[w + 1] = (CCross*)Cross_Array[i]->Linking_Cross_or_Marginal[w];
					else
						Cross_Array[i]->Linking_Cross_or_Marginal[w + 1] = (CMarginalPoint*)Cross_Array[i]->Linking_Cross_or_Marginal[w];
					Cross_Array[i]->Connected_Link[(w + 1) * 2] = Cross_Array[i]->Connected_Link[w * 2];
					Cross_Array[i]->Connected_Link[(w + 1) * 2 + 1] = Cross_Array[i]->Connected_Link[w * 2 + 1];

					//3rd: temp->w
					Alpha[w] = ex_w;
					if (Cross_Array[i]->Linking_Cross_or_Marginal[w]->Object_Type == 'C')
						Cross_Array[i]->Linking_Cross_or_Marginal[w] = (CCross*)ex_p;
					else
						Cross_Array[i]->Linking_Cross_or_Marginal[w] = (CMarginalPoint*)ex_p;
					Cross_Array[i]->Connected_Link[w * 2] = temp1;
					Cross_Array[i]->Connected_Link[w * 2 + 1] = temp2;
				}
			}
		}
		for (q = 0; q < Segment_Number; q++)
		{
			if (Link_Array[Cross_Array[i]->Connected_Link[q * 2]]->End_Object == Cross_Array[i])
			{
				temp_link[2 * q] = Cross_Array[i]->Connected_Link[2 * q];
				temp_link[(2 * q - 1 + Segment_Number * 2) % (Segment_Number * 2)] = Cross_Array[i]->Connected_Link[2 * q + 1];
			}
			else
			{
				temp_link[2 * q] = Cross_Array[i]->Connected_Link[2 * q + 1];
				temp_link[(2 * q - 1 + Segment_Number * 2) % (Segment_Number * 2)] = Cross_Array[i]->Connected_Link[2 * q];
			}
		}
		//copy temp_link to Cross_Array[i]->Connected_Link[]
		for (q = 0; q < Segment_Number * 2; q++)
			Cross_Array[i]->Connected_Link[q] = temp_link[q];
	}
}
void CSimuFun::Set_Next_Link()
{
	int i;
	int j;
	int k;
	for (i = 0; i < G_Cross_Number; i++)
	{
		if (0 == Cross_Array[i]->Cross_type) {
			for (j = 0; j < 2 * MAX_ENTER_LINK; j++)
			{
				if (Cross_Array[i]->Connected_Link[j] != -1)
				{
					int Link_ID = Cross_Array[i]->Connected_Link[j];
					if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
						&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type)
					{
						std::map<double, int, std::less<double>> map;
						for (k = 0; k < 2 * MAX_ENTER_LINK; k++) {
							int OutLink_ID = Cross_Array[i]->Connected_Link[k];
							if (Link_Array[OutLink_ID]->Start_Object->Object_ID == Cross_Array[i]->Object_ID
								&& Link_Array[OutLink_ID]->Start_Object->Object_Type == 'C') {
								if (Link_Array[Link_ID]->Start_Object->Object_ID == Link_Array[OutLink_ID]->End_Object->Object_ID
									&& Link_Array[Link_ID]->Start_Object->Object_Type == Link_Array[OutLink_ID]->End_Object->Object_Type) {
									Link_Array[Link_ID]->Next_UTurn_Link = OutLink_ID;
									continue;
								}
								Cpoint s1, s2;
								s1.x = Link_Array[Link_ID]->Start_Object->Object_Coodinate.x - Link_Array[Link_ID]->End_Object->Object_Coodinate.x;
								s1.y = Link_Array[Link_ID]->Start_Object->Object_Coodinate.y - Link_Array[Link_ID]->End_Object->Object_Coodinate.y;
								s2.x = Link_Array[OutLink_ID]->End_Object->Object_Coodinate.x - Link_Array[OutLink_ID]->Start_Object->Object_Coodinate.x;
								s2.y = Link_Array[OutLink_ID]->End_Object->Object_Coodinate.y - Link_Array[OutLink_ID]->Start_Object->Object_Coodinate.y;
								double r1 = (s1.x * s2.x + s1.y * s2.y) / (sqrt(s1.x * s1.x + s1.y * s1.y) * sqrt(s2.x * s2.x + s2.y * s2.y));
								double r = acos(r1);
								int t = s1.x * s2.y - s2.x * s1.y;
								if (t > 0) {
									r = 2 * 3.14 - r;
								}
								map.insert(std::pair<double, int>(r, OutLink_ID));
							}
						}
						std::map<double, int>::iterator iter = map.begin();
						Link_Array[Link_ID]->Next_Right_Link = iter->second;
						iter++;
						Link_Array[Link_ID]->Next_Straight_Link = iter->second;
						iter++;
						Link_Array[Link_ID]->Next_Left_Link = iter->second;

					}
				}
			}
		}
		else if (1 == Cross_Array[i]->Cross_type) {
			if (-2 == Cross_Array[i]->Missing_Direction) {
				for (j = 0; j < 2 * MAX_ENTER_LINK_T; j++) {
					if (Cross_Array[i]->Connected_Link[j] != -1)
					{
						int Link_ID = Cross_Array[i]->Connected_Link[j];
						if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
							&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type) {
							if (0 == j) {
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (2 == j) {
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (4 == j) {
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j - 3];
							}
							if (j + 5 >= 2 * MAX_ENTER_LINK_T)
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5 - 2 * MAX_ENTER_LINK_T];
							else
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5];
						}
					}
				}
			}
			if (-1 == Cross_Array[i]->Missing_Direction || -4 == Cross_Array[i]->Missing_Direction) {
				for (j = 0; j < 2 * MAX_ENTER_LINK_T; j++) {
					if (Cross_Array[i]->Connected_Link[j] != -1)
					{
						int Link_ID = Cross_Array[i]->Connected_Link[j];
						if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
							&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type) {
							if (0 == j) {
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (2 == j) {
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (4 == j) {
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j - 3];
							}
							if (j + 5 >= 2 * MAX_ENTER_LINK_T)
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5 - 2 * MAX_ENTER_LINK_T];
							else
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5];
						}
					}
				}
			}
			if (-3 == Cross_Array[i]->Missing_Direction) {
				for (j = 0; j < 2 * MAX_ENTER_LINK_T; j++) {
					if (Cross_Array[i]->Connected_Link[j] != -1)
					{
						int Link_ID = Cross_Array[i]->Connected_Link[j];
						if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
							&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type) {
							if (0 == j) {
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (2 == j) {
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j + 1];
								Link_Array[Link_ID]->Next_Left_Link = Cross_Array[i]->Connected_Link[j + 3];
							}
							else if (4 == j) {
								Link_Array[Link_ID]->Next_Straight_Link = Cross_Array[i]->Connected_Link[j - 3];
								Link_Array[Link_ID]->Next_Right_Link = Cross_Array[i]->Connected_Link[j + 1];
							}
							if (j + 5 >= 2 * MAX_ENTER_LINK_T)
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5 - 2 * MAX_ENTER_LINK_T];
							else
								Link_Array[Link_ID]->Next_UTurn_Link = Cross_Array[i]->Connected_Link[j + 5];
						}
					}
				}
			}
		}
		else if (2 == Cross_Array[i]->Cross_type) {
			for (j = 0; j < 2 * MAX_ENTER_LINK_R4; j++) {
				if (Cross_Array[i]->Connected_Link[j] != -1) {
					int Link_ID = Cross_Array[i]->Connected_Link[j];
					if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
						&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type)
					{
						if (j + 1 >= 2 * MAX_ENTER_LINK_R4)
							Link_Array[Link_ID]->Next_ROne_Link = Cross_Array[i]->Connected_Link[j + 1 - 2 * MAX_ENTER_LINK_R4];
						else
							Link_Array[Link_ID]->Next_ROne_Link = Cross_Array[i]->Connected_Link[j + 1];
						if (j + 3 >= 2 * MAX_ENTER_LINK_R4)
							Link_Array[Link_ID]->Next_RTwo_Link = Cross_Array[i]->Connected_Link[j + 3 - 2 * MAX_ENTER_LINK_R4];
						else
							Link_Array[Link_ID]->Next_RTwo_Link = Cross_Array[i]->Connected_Link[j + 3];
						if (j + 5 >= 2 * MAX_ENTER_LINK_R4)
							Link_Array[Link_ID]->Next_RThree_Link = Cross_Array[i]->Connected_Link[j + 5 - 2 * MAX_ENTER_LINK_R4];
						else
							Link_Array[Link_ID]->Next_RThree_Link = Cross_Array[i]->Connected_Link[j + 5];
					}
				}
			}
		}
		else if (3 == Cross_Array[i]->Cross_type) {
			for (j = 0; j < 2 * MAX_ENTER_LINK_R5; j++) {
				if (Cross_Array[i]->Connected_Link[j] != -1) {
					int Link_ID = Cross_Array[i]->Connected_Link[j];
					if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
						&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type)
					{
						if (j + 1 >= 2 * MAX_ENTER_LINK_R5)
							Link_Array[Link_ID]->Next_ROne_Link = Cross_Array[i]->Connected_Link[j + 1 - 2 * MAX_ENTER_LINK_R5];
						else
							Link_Array[Link_ID]->Next_ROne_Link = Cross_Array[i]->Connected_Link[j + 1];
						if (j + 3 >= 2 * MAX_ENTER_LINK_R5)
							Link_Array[Link_ID]->Next_RTwo_Link = Cross_Array[i]->Connected_Link[j + 3 - 2 * MAX_ENTER_LINK_R5];
						else
							Link_Array[Link_ID]->Next_RTwo_Link = Cross_Array[i]->Connected_Link[j + 3];
						if (j + 5 >= 2 * MAX_ENTER_LINK_R5)
							Link_Array[Link_ID]->Next_RThree_Link = Cross_Array[i]->Connected_Link[j + 5 - 2 * MAX_ENTER_LINK_R5];
						else
							Link_Array[Link_ID]->Next_RThree_Link = Cross_Array[i]->Connected_Link[j + 5];
						if (j + 7 >= 2 * MAX_ENTER_LINK_R5)
							Link_Array[Link_ID]->Next_RFour_Link = Cross_Array[i]->Connected_Link[j + 7 - 2 * MAX_ENTER_LINK_R5];
						else
							Link_Array[Link_ID]->Next_RFour_Link = Cross_Array[i]->Connected_Link[j + 7];
					}
				}
			}
		}
	}
}
void CSimuFun::Set_Connected_Point()
{
	int i;
	int j;
	int ii;
	int k = 0;
	int max_enter_link = -1;
	for (i = 0; i < G_Cross_Number; ++i)
	{
		if (Cross_Array[i]->Cross_type == EXPLICIT_MOVEMENT_CROSS) continue;
		if (0 == Cross_Array[i]->Cross_type || 2 == Cross_Array[i]->Cross_type) {
			max_enter_link = 8;
		}
		else if (1 == Cross_Array[i]->Cross_type) {
			max_enter_link = 6;
		}
		else if (3 == Cross_Array[i]->Cross_type) {
			max_enter_link = 10;
		}
		k = 0;
		for (j = 0; j < max_enter_link; ++j)
		{
			if (Cross_Array[i]->Connected_Link[j] != -1)
			{
				int Link_ID = Cross_Array[i]->Connected_Link[j];
				if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID
					&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[i]->Object_Type)
				{
					Cross_Array[i]->CrossPoint[k].LinkId = Link_ID;
					Cross_Array[i]->CrossPoint[k].PathId = Link_Array[Link_ID]->Path_Id;

					{
                        ii = Cross_Array[i]->CrossPoint[k].PathId;
						if (BaseLine_Array[ii].m_baseLineID == Cross_Array[i]->CrossPoint[k].PathId) {
							int startx = BaseLine_Array[ii].m_anchors[0];
							int starty = BaseLine_Array[ii].m_anchors[1];
							int endx = BaseLine_Array[ii].m_anchors[2 * BaseLine_Array[ii].m_anchorCount - 2];
							int endy = BaseLine_Array[ii].m_anchors[2 * BaseLine_Array[ii].m_anchorCount - 1];
							double sdis = (Cross_Array[i]->Object_Coodinate.x - startx) * (Cross_Array[i]->Object_Coodinate.x - startx) + (Cross_Array[i]->Object_Coodinate.y - starty) * (Cross_Array[i]->Object_Coodinate.y - starty);
							double edis = (Cross_Array[i]->Object_Coodinate.x - endx) * (Cross_Array[i]->Object_Coodinate.x - endx) + (Cross_Array[i]->Object_Coodinate.y - endy) * (Cross_Array[i]->Object_Coodinate.y - endy);
							//给CrossPoint[k]的远点赋值
							if (sdis > edis) {
								Cross_Array[i]->CrossPoint[k].FarPoint.x = endx;
								Cross_Array[i]->CrossPoint[k].FarPoint.y = endy;
							}
							else {
								Cross_Array[i]->CrossPoint[k].FarPoint.x = startx;
								Cross_Array[i]->CrossPoint[k].FarPoint.y = starty;
							}
						}
					}
					//如果不是环形路口，则将近点设为路口坐标
					if (0 == Cross_Array[i]->Radius) {
						Cross_Array[i]->CrossPoint[k].NearPoint.x = Cross_Array[i]->Object_Coodinate.x;
						Cross_Array[i]->CrossPoint[k].NearPoint.y = Cross_Array[i]->Object_Coodinate.y;
					}
					//如果是，则将近点设为按比例取路口坐标与远点连线上的点
					else {
						double dis = sqrt((Cross_Array[i]->Object_Coodinate.x - Cross_Array[i]->CrossPoint[k].FarPoint.x) * (Cross_Array[i]->Object_Coodinate.x - Cross_Array[i]->CrossPoint[k].FarPoint.x)
							+ (Cross_Array[i]->Object_Coodinate.y - Cross_Array[i]->CrossPoint[k].FarPoint.y) * (Cross_Array[i]->Object_Coodinate.y - Cross_Array[i]->CrossPoint[k].FarPoint.y));
						double lamda = Cross_Array[i]->Radius / (dis - Cross_Array[i]->Radius);

						Cross_Array[i]->CrossPoint[k].NearPoint.x = (Cross_Array[i]->Object_Coodinate.x + lamda * Cross_Array[i]->CrossPoint[k].FarPoint.x) / (1 + lamda);
						Cross_Array[i]->CrossPoint[k].NearPoint.y = (Cross_Array[i]->Object_Coodinate.y + lamda * Cross_Array[i]->CrossPoint[k].FarPoint.y) / (1 + lamda);
					}
					k++;
				}
			}
		}
	}
}
void CSimuFun::Set_Lane_Cell_Coordinate()
{
	int i, j;
	for (i = 0; i < G_Link_Number; i++)
	{
		/*for(j = 0;j<Link_Array[i]->Lane_Number;j++)
		{
		if(Lane_Array[i][j] == NULL)
		AfxMessageBox("Error---CSimuFun::Set_Lane_Cell_Coordinate()");
		else
		Lane_Array[i][j]->Set_Value(Link_Array[i]->Lane_Middle_Start_Point[j], Link_Array[i]->Lane_Middle_End_Point[j]);
		}*/
		for (j = 0; j < Link_Array[i]->Lane_Number; j++)
		{
			if (Link_Array[i]->Explicit_Layout)
			{
				Lane_Array[i][j]->Set_Directed_Value(BaseLine_Array[Link_Array[i]->Path_Id], j, Link_Array[i]->Lane_Width);
			}
			else if (!Link_Array[i]->Is_Curve)//straight
			{
				if (Lane_Array[i][j] == NULL)
					std::cout << __LINE__ << __FUNCTION__ << "Err Occurred\n";
				else
					Lane_Array[i][j]->Set_Value(Link_Array[i]->Lane_Middle_Start_Point[j], Link_Array[i]->Lane_Middle_End_Point[j]);
			}
			else//curve
			{
				if (Lane_Array[i][j] == NULL)
					std::cout << __LINE__ << __FUNCTION__ << "Err Occurred\n";
				else
					Lane_Array[i][j]->Set_Curve_Value(Link_Array[i]->Lane_Middle_Start_Point[j], Link_Array[i]->Lane_Middle_End_Point[j], BaseLine_Array[Link_Array[i]->Path_Id], j);
			}
		}
	}
}
void CSimuFun::Add_Cross_Lane(int Cross_ID, int Cross_Lane_ID, int Enter_Link_ID, int Enter_Lane_ID, int Next_Link_ID, int Next_Lane_ID, char Cross_Lane_Type)
{
	Cpoint Start_Point;
	Cpoint End_Point;
    if (Next_Link_ID < 0 || Next_Link_ID >= G_Link_Number || Next_Lane_ID < 0 ||
        Next_Lane_ID >= Link_Array[Next_Link_ID]->Lane_Number)
        throw std::invalid_argument("Invalid connector target");
    if (Cross_Lane_ID != Cross_Lane_Array[Cross_ID].size() || Cross_Lane_ID == INT_MAX)
        throw std::overflow_error("Invalid connector index");
    Cross_Lane_Array[Cross_ID].push_back(Own<CCross_Lane>());
    Lane_Array[Enter_Link_ID][Enter_Lane_ID]->connectors.push_back(Cross_Lane_ID);
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cross_Lane_ID = Cross_Lane_ID;
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cross_ID = Cross_ID;
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->End_Lane_ID = Next_Lane_ID;
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->End_Link_ID = Next_Link_ID;
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Start_Link_ID = Enter_Link_ID;
	Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Start_Lane_ID = Enter_Lane_ID;
	Cross_Array[Cross_ID]->Cross_Lane_Number++;
	Start_Point = Link_Array[Enter_Link_ID]->Lane_Middle_End_Point[Enter_Lane_ID];
	End_Point = Link_Array[Next_Link_ID]->Lane_Middle_Start_Point[Next_Lane_ID];
	if (Cross_Array[Cross_ID]->Cross_type == EXPLICIT_MOVEMENT_CROSS)
	{
		auto* connector = Cross_Lane_Array[Cross_ID][Cross_Lane_ID];
		const double dx = End_Point.x - Start_Point.x, dy = End_Point.y - Start_Point.y;
        connector->Cell_Number = CellCount(std::hypot(dx, dy) / Pixel_Per_Cell);
        ChargeNetwork(connector->Cell_Number, sizeof(CCell*));
        connector->Cross_Lane_Cell.resize(connector->Cell_Number);
		connector->Cell_Length_Coordinate = std::hypot(dx, dy) / connector->Cell_Number;
		connector->Turn_Direction = Cross_Lane_Type == 'L' ? 0 : Cross_Lane_Type == 'S' ? 1 : 2;
		for (int cell = 0; cell < connector->Cell_Number; ++cell)
		{
			const double t = (cell + .5) / connector->Cell_Number;
			auto* entry = NewCell(Start_Point.x + t * dx, Start_Point.y + t * dy, cell);
			entry->Cross_Lane_ID = Cross_Lane_ID;
			connector->Cross_Lane_Cell[cell] = entry;
		}
		return;
	}
	switch (Cross_Lane_Type)
	{
	case 'L':
		Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Turn_Direction = 0;
		if (Cross_Array[Cross_ID]->Cross_type >= 2)
		{
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
				Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Cell_Coordinate_in_Round_Arc(End_Point, Start_Point, Cross_Lane_ID);
		}
		else {
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
				Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Cell_Coordinate_in_Arc(End_Point, Start_Point, Cross_Lane_ID);
		}
		break;
	case 'S':
		Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Turn_Direction = 1;
		if (Cross_Array[Cross_ID]->Cross_type >= 2)
		{
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
				Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Cell_Coordinate_in_Round_Arc(End_Point, Start_Point, Cross_Lane_ID);
		}
		else {
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
				Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Straight_and_Right_Cell_Coordinate_in_Arc(End_Point, Start_Point, Cross_Lane_ID);
		}
		break;
	case 'R':
		Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Turn_Direction = 2;
		Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Straight_and_Right_Cell_Coordinate_in_Arc(End_Point, Start_Point, Cross_Lane_ID);
		break;
	case 'A':   //Next_UTurn_Link
		Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Turn_Direction = Cross_Array[Cross_ID]->Cross_type >= 2 ? 2 : 0; // protected left-turn conflicts
		if (Cross_Array[Cross_ID]->Cross_type >= 2)
		{
			Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cell_Number =
				Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Get_Cell_Coordinate_in_Round_Arc(End_Point, Start_Point, Cross_Lane_ID);
		}
		else
		{
			// A chord can be vertical or horizontal here. Construct a half circle
			// whose initial tangent agrees with the incoming direction.
			auto* lane = Cross_Lane_Array[Cross_ID][Cross_Lane_ID];
			const auto& origin = Link_Array[Enter_Link_ID]->Lane_Middle_Start_Point[Enter_Lane_ID];
			const double rx = (Start_Point.x - End_Point.x) * .5, ry = (Start_Point.y - End_Point.y) * .5;
			const double sign = rx * (Start_Point.y - origin.y) - ry * (Start_Point.x - origin.x) >= 0 ? 1 : -1;
			const double pi = std::acos(-1.0);
            lane->Cell_Number = CellCount(std::ceil(pi * std::hypot(rx, ry) / CELL_LENGTH_IN_CROSS));
            ChargeNetwork(lane->Cell_Number, sizeof(CCell*));
            lane->Cross_Lane_Cell.resize(lane->Cell_Number);
			for (int i = 0; i < lane->Cell_Number; ++i)
			{
				const double angle = sign * pi * (i + .5) / lane->Cell_Number;
				auto* cell = NewCell(Start_Point.x + rx * (std::cos(angle) - 1) - ry * std::sin(angle),
					Start_Point.y + ry * (std::cos(angle) - 1) + rx * std::sin(angle), i);
				cell->Cross_Lane_ID = Cross_Lane_ID;
				lane->Cross_Lane_Cell[i] = cell;
			}
		}
		break;
	}
}
void CSimuFun::Set_Cross_Lane_Cell_and_Enter_Link()
{
	int cross_i;
	int connect_link_i;
	int Enter_Link_ID;
	int Next_Link_ID;
	int enter_link_lane_i;
	int next_link_lane_i;
	int cross_lane_id = 0;
	for (cross_i = 0; cross_i < G_Cross_Number; cross_i++)
	{
		if (Cross_Array[cross_i]->Cross_type == EXPLICIT_MOVEMENT_CROSS)
		{
			for (int source : IncomingLinks[cross_i])
			{
				auto* link = Link_Array[source];
				if (link->End_Object != Cross_Array[cross_i]) continue;
                for (const auto& [target, move] : link->Explicit_Movements) {
                    for (int lane : move.lanes) {
                        for (int exit = 0; exit < Link_Array[target]->Lane_Number; ++exit)
                            Add_Cross_Lane(cross_i, cross_lane_id++, source, lane, target, exit, move.turn);
                    }
                }
			}
		}
		else if (0 == Cross_Array[cross_i]->Cross_type) {
			for (connect_link_i = 0; connect_link_i < 2 * MAX_ENTER_LINK; connect_link_i++)  //iteration entering link
			{
				Enter_Link_ID = Cross_Array[cross_i]->Connected_Link[connect_link_i];
				if (Link_Array[Enter_Link_ID]->End_Object->Object_Type == 'C'
					&& Link_Array[Enter_Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //if it is entering link
				{
					for (enter_link_lane_i = 0; enter_link_lane_i < Link_Array[Enter_Link_ID]->Lane_Number; enter_link_lane_i++) //iteration each lane entering intersection.
					{
						/////////////////////////////////
						//left turn
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Left_Turn)  //left turn lane
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Left_Link;
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'L');
								cross_lane_id++;
							}
							//U turn
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_UTurn_Link;
							if (Next_Link_ID >= 0 && Next_Link_ID < G_Link_Number && Link_Array[Next_Link_ID])
							{
								// Return to the median side, without crossing the other outbound lanes.
								Add_Cross_Lane(cross_i, cross_lane_id++, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, 0, 'A');
							}

						}
						/////////////////////////////////
						//through traffic
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Straight_Turn)
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Straight_Link;
							//determine next_link_lane_i
							next_link_lane_i = enter_link_lane_i;                  //through traffic lane entering intersection  is able to correspond to exit intersection lane
							if (next_link_lane_i + 1 >= Link_Array[Next_Link_ID]->Lane_Number)                    //the exit-intersection lane corresponding to enter-intersection link is out of range.
								next_link_lane_i = Link_Array[Next_Link_ID]->Lane_Number - 1;             //choose the rightest one as the next_link_lane_i 

							Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'S');
							cross_lane_id++;
						}
						///////////////////////////////////
						//right turn
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Right_Turn)
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Right_Link;
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'R');
								cross_lane_id++;
							}
						}
					}
				}
			}
		}
		else if (1 == Cross_Array[cross_i]->Cross_type) {
			for (connect_link_i = 0; connect_link_i < 2 * MAX_ENTER_LINK_T; connect_link_i++)  //iteration entering link
			{
				Enter_Link_ID = Cross_Array[cross_i]->Connected_Link[connect_link_i];
				if (Link_Array[Enter_Link_ID]->End_Object->Object_Type == 'C'
					&& Link_Array[Enter_Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //if it is entering link
				{
					for (enter_link_lane_i = 0; enter_link_lane_i < Link_Array[Enter_Link_ID]->Lane_Number; enter_link_lane_i++) //iteration each lane entering intersection.
					{
						/////////////////////////////////
						//left turn
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Left_Turn)  //left turn lane
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Left_Link;
							if (-1 != Next_Link_ID) {
								for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
								{
									Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'L');
									cross_lane_id++;
								}
							}
							//U turn
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_UTurn_Link;
							if (Next_Link_ID >= 0 && Next_Link_ID < G_Link_Number && Link_Array[Next_Link_ID])
							{
								// Return to the median side, without crossing the other outbound lanes.
								Add_Cross_Lane(cross_i, cross_lane_id++, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, 0, 'A');
							}
						}
						/////////////////////////////////
						//through traffic
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Straight_Turn)
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Straight_Link;
							if (-1 != Next_Link_ID) {
								next_link_lane_i = enter_link_lane_i;                  //through traffic lane entering intersection  is able to correspond to exit intersection lane
								if (next_link_lane_i + 1 >= Link_Array[Next_Link_ID]->Lane_Number)                    //the exit-intersection lane corresponding to enter-intersection link is out of range.
									next_link_lane_i = Link_Array[Next_Link_ID]->Lane_Number - 1;             //choose the rightest one as the next_link_lane_i 
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'S');
								cross_lane_id++;
							}
						}
						///////////////////////////////////
						//right turn
						if (Lane_Array[Enter_Link_ID][enter_link_lane_i]->Right_Turn)
						{
							Next_Link_ID = Link_Array[Enter_Link_ID]->Next_Right_Link;
							if (-1 != Next_Link_ID) {
								for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
								{
									Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'R');
									cross_lane_id++;
								}
							}
						}
					}
				}
			}
		}
		else if (2 == Cross_Array[cross_i]->Cross_type) {
			for (connect_link_i = 0; connect_link_i < 2 * MAX_ENTER_LINK_R4; connect_link_i++)  //iteration entering link
			{
				Enter_Link_ID = Cross_Array[cross_i]->Connected_Link[connect_link_i];
				if (Link_Array[Enter_Link_ID]->End_Object->Object_Type == 'C'
					&& Link_Array[Enter_Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //if it is entering link
				{
					for (enter_link_lane_i = 0; enter_link_lane_i < Link_Array[Enter_Link_ID]->Lane_Number; enter_link_lane_i++) //iteration each lane entering intersection.
					{
						/////////////////////////////////
						//RThree turn
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_RThree_Link;
						if (-1 != Next_Link_ID) {
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'L');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
						/////////////////////////////////
						//RTwo turn
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_RTwo_Link;
						if (-1 != Next_Link_ID) {
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'S');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
						///////////////////////////////////
						//ROne Turn
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_ROne_Link;
						if (-1 != Next_Link_ID) {
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'R');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
					}
				}
			}
		}
		else if (3 == Cross_Array[cross_i]->Cross_type) {
			for (connect_link_i = 0; connect_link_i < 2 * MAX_ENTER_LINK_R5; connect_link_i++)  //iteration entering link
			{
				Enter_Link_ID = Cross_Array[cross_i]->Connected_Link[connect_link_i];
				if (Link_Array[Enter_Link_ID]->End_Object->Object_Type == 'C'
					&& Link_Array[Enter_Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //if it is entering link
				{
					for (enter_link_lane_i = 0; enter_link_lane_i < Link_Array[Enter_Link_ID]->Lane_Number; enter_link_lane_i++) //iteration each lane entering intersection.
					{
						/////////////////////////////////
						//RThree turn
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_RFour_Link;

						if (-1 != Next_Link_ID) {
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'L');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
						/////////////////////////////////
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_RTwo_Link;
						if (-1 != Next_Link_ID) {
							//next_link_lane_i= enter_link_lane_i;                  //through traffic lane entering intersection  is able to correspond to exit intersection lane
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'S');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_RThree_Link;
						if (-1 != Next_Link_ID) {
							//next_link_lane_i= enter_link_lane_i;                  //through traffic lane entering intersection  is able to correspond to exit intersection lane
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'S');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
						///////////////////////////////////
						//ROne Turn
						Next_Link_ID = Link_Array[Enter_Link_ID]->Next_ROne_Link;

						if (-1 != Next_Link_ID) {
							for (next_link_lane_i = 0; next_link_lane_i < Link_Array[Next_Link_ID]->Lane_Number; next_link_lane_i++)
							{
								Add_Cross_Lane(cross_i, cross_lane_id, Enter_Link_ID, enter_link_lane_i, Next_Link_ID, next_link_lane_i, 'R');
								cross_lane_id++;
							}
						}
						else
						{
							printf("Next_Link_ID = -1!");
						}
					}
				}
			}
		}
		//////////////////////////
		cross_lane_id = 0;
	}
}
CPhase* CSimuFun::Get_Phase_in_Lane(int Link_ID, int Cross_ID, int Lane_ID)
{
	int phase_i;
	int Direction = -1;
	CPhase* Phase;
	int Link_in_Phase_Flag = -1;
	//*********************************************
	//  limitation: a lane with two turning directions is not allowed
	//*********************************************
	//Get turning directions of the lane
	if (Lane_Array[Link_ID][Lane_ID]->Left_Turn)
	{
		Direction = 0;
	}
	if (Lane_Array[Link_ID][Lane_ID]->Straight_Turn)
	{
		Direction = 1;
	}
	if (Lane_Array[Link_ID][Lane_ID]->Right_Turn)
	{
		Direction = 2;
	}
	//iterate phase
	for (phase_i = 0; phase_i < MAX_PHASE_NUMBER; phase_i++)
	{
		Phase = Cross_Array[Cross_ID]->Controller->Get_Phase(phase_i);
		Link_in_Phase_Flag = Cross_Array[Cross_ID]->Controller->Link_in_Phase_or_Not(phase_i, Link_ID);
		if (Phase->Direction == Direction && 1 == Link_in_Phase_Flag)
		{
			return Phase;
		}
	}
	return NULL;
}

int CSimuFun::Connect_Phase_And_Lane()
{
	int cross_i;
	int link_i;
	int lane_i;
	int Link_ID;
	CPhase* Phase = NULL;
	for (cross_i = 0; cross_i < G_Cross_Number; cross_i++)
	{
		if (Cross_Array[cross_i] != NULL && Cross_Array[cross_i]->Controller != NULL)
		{
			if (0 == Cross_Array[cross_i]->Cross_type) // 十字路口
			{
				//iterate intersection lane
				for (link_i = 0; link_i < 2 * MAX_ENTER_LINK; link_i++)
				{
					Link_ID = Cross_Array[cross_i]->Connected_Link[link_i];
					if ('C' == Link_Array[Link_ID]->End_Object->Object_Type &&
						Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //means entering link 进入交叉口
					{
						for (lane_i = 0; lane_i < Link_Array[Link_ID]->Lane_Number; lane_i++)   //iterate lane
						{
							Phase = Get_Phase_in_Lane(Link_ID, cross_i, lane_i);
							if (Phase != NULL)
							{
								Lane_Array[Link_ID][lane_i]->Phase = Phase;
								Phase = NULL;
							}
						}
					}
				}
			}
			else if (1 == Cross_Array[cross_i]->Cross_type) // T字路口
			{
				//iterate intersection lane
				for (link_i = 0; link_i < 2 * MAX_ENTER_LINK_T; link_i++)
				{
					Link_ID = Cross_Array[cross_i]->Connected_Link[link_i];
					if ('C' == Link_Array[Link_ID]->End_Object->Object_Type &&
						Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[cross_i]->Object_ID)  //means entering link
					{
						for (lane_i = 0; lane_i < Link_Array[Link_ID]->Lane_Number; lane_i++)   //iterate lane
						{
							Phase = Get_Phase_in_Lane(Link_ID, cross_i, lane_i);
							if (Phase != NULL)
							{
								Lane_Array[Link_ID][lane_i]->Phase = Phase;
								Phase = NULL;
							}
						}
					}
				}
			}
		}
	}
	//check if success or not
	for (link_i = 0; link_i < G_Link_Number; link_i++)
	{
		for (lane_i = 0; lane_i < Link_Array[link_i]->Lane_Number; lane_i++)
		{
			if (Lane_Array[link_i][lane_i]->Phase != NULL)
			{
				return 1;
			}
		}
	}
	return -1;
}
bool CSimuFun::Enter_Link_or_Not(int Link_ID, int Cross_ID)
{
	if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[Cross_ID]->Object_ID
		&& Link_Array[Link_ID]->End_Object->Object_Type == Cross_Array[Cross_ID]->Object_Type)
		return true;
	else
		return false;
}
bool CSimuFun::Straight_Route_or_Not(int Cross_ID, int Cross_Lane_ID, int Straight_Start_Link_ID, int Straight_End_Link_ID)
{
	if (Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Start_Link_ID == Straight_Start_Link_ID
		&& Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->End_Link_ID == Straight_End_Link_ID)
		return true;
	else
		return false;
}
bool CSimuFun::Cross_Lane_Conflict_or_Not(char Type, int Cross_ID, int Determine_Route_ID, int Current_Straight_Route_ID)
{
	int Determine_Turn_Direction;
	Determine_Turn_Direction = Cross_Lane_Array[Cross_ID][Determine_Route_ID]->Turn_Direction;
	switch (Type)
	{
	case 'S':
		if (Determine_Turn_Direction != 1)
			return false;
		break;
	case 'L':
		if (Determine_Turn_Direction != 0)
			return false;
		break;
	}
	int Straight_Route_Start_Link_ID;
	int Straight_Route_End_Link_ID;
	int Determine_Route_Start_Link_ID;
	int Determine_Route_End_Link_ID;
	Straight_Route_Start_Link_ID = Cross_Lane_Array[Cross_ID][Current_Straight_Route_ID]->Start_Link_ID;
	Straight_Route_End_Link_ID = Cross_Lane_Array[Cross_ID][Current_Straight_Route_ID]->End_Link_ID;
	Determine_Route_Start_Link_ID = Cross_Lane_Array[Cross_ID][Determine_Route_ID]->Start_Link_ID;
	Determine_Route_End_Link_ID = Cross_Lane_Array[Cross_ID][Determine_Route_ID]->End_Link_ID;
	int a = -1;
	int b = -1;
	int Cross_Link_Amount;
	Cross_Link_Amount = 2 * Cross_Array[Cross_ID]->Connected_Segment_Number;
	// left and straight (which have the same a and b)
	for (int i = 0; i < Cross_Link_Amount; i++)
	{
		if (Cross_Array[Cross_ID]->Connected_Link[i] == Straight_Route_Start_Link_ID)
		{
			//for 1st pair
			if (i == Cross_Link_Amount - 1)
				a = Cross_Array[Cross_ID]->Connected_Link[0];   //Straight_Route_Start_Link_ID+1 on couterclockwise
			else
				a = Cross_Array[Cross_ID]->Connected_Link[i + 1];

			//for 2nd pair
			if (i == Cross_Link_Amount - 2)
				b = Cross_Array[Cross_ID]->Connected_Link[0];
			else
				b = Cross_Array[Cross_ID]->Connected_Link[i + 2];

			break;
		}
	}
	switch (Type)
	{
	case 'S':
		if (Determine_Route_End_Link_ID == a)
			return true;
		break;
	case 'L':
		if (Determine_Route_End_Link_ID == a || Determine_Route_Start_Link_ID == b)
			return true;
		break;
	}
	return false;
}
void CSimuFun::Add_Conflict(int Cross_ID, CCell* main, CCell* other)
{
    auto& conflicts = Conflict_Area_Array[Cross_ID];
    if (main->main_conflict < 0) {
        auto* area = Own<CConflict_Area>();
        area->Cross_ID = Cross_ID;
        area->Conflict_ID = int(conflicts.size());
        main->main_conflict = area->Conflict_ID;
        area->Main_Cell = main;
        conflicts.push_back(area);
        ++Cross_Array[Cross_ID]->Conflict_Area_Number;
    }
    ChargeNetwork(1, 32);
    auto* area = conflicts[main->main_conflict];
    area->Conflict_Cell_Array.push_back(other);
    ++area->Conflict_Cell_Number;
    other->Conflict_Area_ID_Array.push_back(area->Conflict_ID);
    ++other->Conflict_Area_ID_Amount;
}
void CSimuFun::Set_Conflict_Area() { IndexConflicts('L'); }
void CSimuFun::Set_Straight_Conflict() { IndexConflicts('S'); }

void CSimuFun::IndexConflicts(char type)
{
    // A conflict lies in the same or an adjacent grid square. Keep the legacy
    // lane/cell order for ties so the chosen straight crossing stays identical.
    const bool left = type == 'L';
    const int radius = left ? LEFT_CONFLICT_SCOPE : TROUGH_CONFLICT_SCOPE;
    using Tile = std::pair<long long, long long>;
    const auto tile = [radius](const CCell* cell) -> Tile {
        return {static_cast<long long>(std::floor(cell->center.x / radius)),
                static_cast<long long>(std::floor(cell->center.y / radius))};
    };
    for (int id = 0; id < G_Cross_Number; ++id) {
        const auto* cross = Cross_Array[id];
        if (cross->Cross_type == EXPLICIT_MOVEMENT_CROSS) continue;
        std::map<Tile, std::vector<CCell*>> nearby;
        std::map<int, std::vector<CCross_Lane*>> incoming;
        for (auto* lane : Cross_Lane_Array[id]) {
            incoming[lane->Start_Link_ID].push_back(lane);
            if (lane->Turn_Direction == (left ? 0 : 1))
                for (auto* cell : lane->Cross_Lane_Cell) nearby[tile(cell)].push_back(cell);
        }
        const int arms = cross->Cross_type == 1 ? 3 : cross->Cross_type == 3 ? 5 : 4;
        for (int arm = 0; arm < arms * 2; ++arm) {
            const int start = cross->Connected_Link[arm];
            if (!Enter_Link_or_Not(start, id)) continue;
            const auto* road = Link_Array[start];
            int end = road->Next_Straight_Link;
            if (left ? cross->Cross_type >= 2 : end == -1) end = road->Next_RTwo_Link;
            for (auto* lane : incoming[start]) {
                if (lane->End_Link_ID != end) continue;
                using Match = std::tuple<int, int, int>;
                std::vector<Match> matches;
                for (const auto* main : lane->Cross_Lane_Cell) {
                    auto [x, y] = tile(main);
                    for (int dx = -1; dx <= 1; ++dx) {
                        for (int dy = -1; dy <= 1; ++dy) {
                            const auto it = nearby.find({x + dx, y + dy});
                            if (it == nearby.end()) continue;
                            for (const auto* other : it->second) {
                                if (!Cross_Lane_Conflict_or_Not(type, id, other->Cross_Lane_ID, lane->Cross_Lane_ID)) continue;
                                if (Point_Distance(main->center.x, main->center.y, other->center.x, other->center.y) <= radius)
                                    matches.emplace_back(other->Cross_Lane_ID, -main->Cell_ID, other->Cell_ID);
                            }
                        }
                    }
                }
                std::sort(matches.begin(), matches.end());
                int previous = -1, previousCell = 1;
                for (auto [otherLane, cell, offset] : matches) {
                    if (!left && previous == otherLane && previousCell == cell) continue;
                    previous = otherLane;
                    previousCell = cell;
                    auto* main = lane->Cross_Lane_Cell[-cell];
                    auto* other = Cross_Lane_Array[id][otherLane]->Cross_Lane_Cell[offset];
                    if (left) Add_Conflict(id, main, other);
                    else {
                        main->Straight_Conflict_Cell = other;
                        other->Straight_Conflict_Cell = main;
                    }
                }
            }
        }
    }
}
void CSimuFun::Set_OD_On_Link()
{
    auto ensureDestination = [](int id) {
        if (id < 0 || id >= G_Link_Number) throw std::invalid_argument("Unknown destination road");
        auto* road = Link_Array[id];
        if (road->Dest) return;
        const int cell = road->End_Object->Object_Type == 'M'
            ? Lane_Array[id][0]->Cell_Number - 1
            : Lane_Array[id][road->Lane_Number - 1]->Cell_Number / 2;
        road->Dest = Own<CDest>(id, cell);
    };
    for (int id = 0; id < G_Link_Number; ++id)
        if (Link_Array[id]->End_Object->Object_Type == 'M') ensureDestination(id);
    for (int id : webParmInfo.zeroWeightDestinations) ensureDestination(id);

    std::unordered_map<int, int> rows;
    for (int i = 0; i < webParmInfo.roadNum; ++i) rows.emplace(webParmInfo.od[i].orgin, i);
	for (auto it = Fixed_OD_Map.begin(); it != Fixed_OD_Map.end();) {
		std::map<int, float> OD_Maps;
		int Link_ID = it->first.Origin;
		int Demand = it->first.Demand;
		bool Is_Online = it->first.online;
		std::string Input_Path = it->first.input;
		while (it != Fixed_OD_Map.end() && it->first.Origin == Link_ID) {
			auto Dest = it->second;
			OD_Maps.emplace(Dest.Dest, Dest.Prob);
			ensureDestination(Dest.Dest);
			++it;
		}
		// add origin
		int Right_Lane_ID = Link_Array[Link_ID]->Lane_Number - 1;
		int Cells_Num = Lane_Array[Link_ID][Right_Lane_ID]->Cell_Number;
        const int index = rows.at(Link_ID);
		trafficFlowParm& param = webParmInfo.flow[index];
		CMultiDestOrigin* origin = Own<CMultiDestOrigin>(Link_ID, 0, Demand, false, OD_Maps);
        if (webParmInfo.od[index].roundRobin) {
            ChargeNetwork(webParmInfo.od[index].dist.size(), sizeof(int));
            origin->Set_Round_Robin(webParmInfo.od[index].dist);
        }
		origin->Set_Vihecle_Gen_Model(std::move(VehicleGenModel::from(param.policy, param.demand, param.extra)));
		//online input 
		if (Is_Online) {
			origin->Set_Online_Input_Path(Input_Path);
			origin->Set_Online_Input_Flag(1);
		}
		Link_Array[Link_ID]->Add_Origin(origin);
	}
}

void CSimuFun::Set_G2Detector()
{
    if (G_Link_Number <= 47 || Link_Array[47]->Lane_Number <= 2) return;
    auto* lane = Lane_Array[47][2];
    for (int index : {95, 45})
        if (index < lane->Cell_Number)
            lane->Lane_Cell[index]->pG2Detector = Own<CG2Detector>(47, 2, index);
}

void CSimuFun::Set_Controller_State(char Current_Control_Type, int Start_Time)
{
	int i;
	for (i = 0; i < G_Cross_Number; i++)
		if (Cross_Array[i] != NULL && Cross_Array[i]->Controller != NULL && 2 > Cross_Array[i]->Cross_type)
			Cross_Array[i]->Controller->Start_Time = Start_Time;
}


unsigned int CSimuFun::RunRealSim()
{
	//extern CSimuFun* simuFun;
	CSimuFun* simuFun = CSimuFun::GetCSimuFunInstance();
	while (true)
	{
		simuFun->Simu_Go_A_Step();
	}
}

std::string CSimuFun::Simu_Go_A_Step(CSimuFun::SimContext* context, int delay)
{
	//产生车辆的迭代信息
	int gv_link_i = 0;
	int gv_origin_i = 0;

	//车辆运行在Link/Cross的迭代信息
	int run_veh_id = -2;		//车辆ID不可重用 所以直接通过ID

	//Phase迭代信息
	int controller_cross_i = 0;

	bool is_sim_step = true;	//是否以仿真步为粒度进行仿真

	if (context != nullptr) {
		gv_link_i = context->gen_veh_link_i;
		gv_origin_i = context->gen_veh_origin_i;
		run_veh_id = context->run_veh_id;
		controller_cross_i = context->controller_cross_i;
		is_sim_step = false;
	}

	if ((simu_time != 0) && is_sim_step) Sleep(delay); //延迟仿真 (按仿真一步的情况下)

	//Generate vehicle
	if (gv_link_i == -2) gv_link_i = 0;
	for (; gv_link_i < G_Link_Number; gv_link_i++)    //iterate every link
	{
		if (gv_origin_i == -2) gv_origin_i = 0;
		for (; gv_origin_i < Link_Array[gv_link_i]->Origin_Number; gv_origin_i++)
		{
			if (Link_Array[gv_link_i]->Origin_Array[gv_origin_i]->Demand != 0)
			{
				//产生车辆时 把车辆信息添加到g_all_veh 尽量不改变原代码逻辑
				size_t old_veh_num = g_all_vehs.size();	//因为新增的车辆都压入到链表末尾 所以直接通过数量就能拿到新增的车辆

				if ((SimPlugin::GetPluginTakeOverState()) && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kProduceVeh)))
				{
					COrigin* origin = Link_Array[gv_link_i]->Origin_Array[gv_origin_i];
					SimPlugin::TakeOverProduceVeh(origin->Located_Link_ID, gv_origin_i, origin->Located_Cell_ID);
				}
				else
				{
					Link_Array[gv_link_i]->Origin_Array[gv_origin_i]->Produce_Veh();
				}

				if (!is_sim_step) {	//以操作为粒度进行仿真
					size_t new_veh_num = g_all_vehs.size(), added_num = new_veh_num - old_veh_num;
					if (added_num > 0) {
						/*
						{
							"pos": "produce_veh",
							"step_num": 1,
							"result": [
								{"id": 1, "link_id":2, "lane_id":1, "cell_id":3, "x":796.01, "y":456.44, "speed":14.00, "router":"2 5 9 10"},
								.... 内部逻辑产生车辆一个源点一次只产生一个 但外部脚本可能产生多个 所以用数组
								.... 目前源点都在边缘点, 所以不能从道路中间 或者路口生成车辆 (有空再改)
							]
						}
						*/
						boost::format result_fmt("{\"pos\":\"produce_veh\", \"step_num\": %1%, \"result\":[%2%]}");
						std::string produce_veh_result;
						auto it = std::prev(g_all_vehs.end(), added_num);
						std::string added_vehs_info;
						for (; it != g_all_vehs.end(); ++it) {
							CVeh* veh = (*it).p_veh;
							int veh_id = veh->Veh_ID, veh_link_id = veh->Link_Loc, veh_lane_id = veh->Lane_Loc, veh_cell_id = veh->Cell_Loc;
							const auto veh_cur_spd = boost::json::serialize(boost::json::value(veh->Cur_Spd));
							double veh_x = (double)(Lane_Array[veh_link_id][veh_lane_id]->Lane_Cell[veh_cell_id]->Cell_Center->x);
							double veh_y = (double)(Lane_Array[veh_link_id][veh_lane_id]->Lane_Cell[veh_cell_id]->Cell_Center->y);
							std::string veh_router;
							for (size_t i = 0; i < MAX_ROUTE_LENGTH; i++)
							{
								int router_id = veh->Current_Route_Array[i];
								if (router_id < 0) {
									if (!veh_router.empty()) veh_router.pop_back(); //去除最后多余的一个空格
									break;
								}
								veh_router += (std::to_string(router_id) + " ");
							}
							//TODO: 如果由插件接管则产生的车辆不一定在link中也有可能在cross中, 这里不写了, 有空再改(前后端都要改)
							boost::format one_veh_fmt = boost::format("{\"id\":%1%, \"link_id\":%2%, \"lane_id\":%3%, \"cell_id\":%4%, \"x\":%5%, \"y\":%6%, \"speed\":%7%, \"router\":\"%8%\"},\n");
							std::string one_reuslt = boost::str(one_veh_fmt%veh_id%veh_link_id%veh_lane_id%veh_cell_id%veh_x%veh_y%veh_cur_spd%veh_router);
							added_vehs_info += one_reuslt;
						}
						if (added_vehs_info.size() >= 2) added_vehs_info.erase(added_vehs_info.size() - 2);//去除末尾多余的,\n
						produce_veh_result = boost::str(result_fmt%(simu_time + 1)%added_vehs_info);

						//更新context
						context->gen_veh_link_i = gv_link_i;
						context->gen_veh_origin_i = ++gv_origin_i;

						Sleep(delay);//延迟
						return produce_veh_result;
					}
				}
			}
		}
		gv_origin_i = 0; //重新遍历
	}
	//产生车辆逻辑完成 更新值
	if (!is_sim_step) {
		context->gen_veh_link_i = G_Link_Number;
		context->gen_veh_origin_i = -3;
	}

	//以前的逻辑是遍历元胞, 进行车辆状态更新(可能这样比较符合元胞自动机的逻辑)
	//现改为直接遍历车辆, 进行状态更新. 因g_all_vehs只能从后压入 所以直接遍历
	std::list<VEHINFO>::iterator it;
	if (run_veh_id >= 0) {
		for (it = g_all_vehs.begin(); it != g_all_vehs.end(); ++it) {
			if ((*it).veh_id == run_veh_id) break;
		}
	}

	if ((run_veh_id == -2) && (!g_all_vehs.empty())) {
		for (it = g_all_vehs.begin(); it != g_all_vehs.end(); ++it) {
			if ((*it).is_in_network) {
				run_veh_id = (*it).veh_id;
				break;
			}//找到第一个在路网内的车辆
		}
	}

	if (run_veh_id >= 0) {
		for (; it != g_all_vehs.end(); ++it) {
			if ((*it).is_in_network) {
				CVeh* p_veh = (*it).p_veh;
				if (p_veh->is_in_cross) {
					int c_id = p_veh->cross_id;
					int c_lane_id = p_veh->cross_lane_id;
					int c_cell_id = p_veh->cross_cell_id;
					p_veh->Cross_Move_Check_Time = simu_time;
					p_veh->Veh_in_Cross(c_id, c_lane_id, c_cell_id);
				}
				else {
					int l_id = p_veh->Link_Loc;
					int l_lane_id = p_veh->Lane_Loc;
					int l_cell_id = p_veh->Cell_Loc;
					int cross_id = Link_Array[l_id]->End_Object->Object_ID;//内部其实没用到
					p_veh->Veh_On_Link(cross_id, l_id, l_lane_id, l_cell_id);
				}
				if (!is_sim_step) {
					/*
					{
						"pos": "veh_run",
						"step_num": 1,
						"result": {"id": 1, "in_network": false} 或
						{"id": 1, "in_network":true, "in_cross":false, "link_id":2, "lane_id":1, "cell_id":3, "x":796.01, "y":456.44, "cur_spd":14.00, "last_spd":12.00}
						或
						{"id": 1, "in_network":true,"in_cross":true, "cross_id":2, "lane_id":1, "cell_id":3, "x":796.01, "y":456.44, "cur_spd":14.00, "last_spd":12.00}
					}
					*/
					boost::format result_fmt("{\"pos\":\"veh_run\", \"step_num\": %1%, \"result\":%2%}");
					boost::format veh_update_fmt;
					std::string veh_update_reuslt;
					if ((*it).is_in_network) {
						int veh_id = p_veh->Veh_ID, veh_cl_id = -1, veh_lane_id = -1, veh_cell_id = -1;
						const auto veh_cur_spd = boost::json::serialize(boost::json::value(p_veh->Cur_Spd));
						const auto veh_last_spd = boost::json::serialize(boost::json::value(p_veh->Last_Spd));
						double veh_x, veh_y;
						if (!(p_veh->is_in_cross))//Link 
						{
							veh_update_fmt = boost::format("{\"id\":%1%, \"in_network\":true, \"in_cross\":false, \"link_id\":%2%, \"lane_id\":%3%, \"cell_id\":%4%, \"x\":%5%, \"y\":%6%, \"cur_spd\":%7%, \"last_spd\":%8%}");
							veh_cl_id = p_veh->Link_Loc;
							veh_lane_id = p_veh->Lane_Loc;
							veh_cell_id = p_veh->Cell_Loc;
							veh_x = (double)(Lane_Array[veh_cl_id][veh_lane_id]->Lane_Cell[veh_cell_id]->Cell_Center->x);
							veh_y = (double)(Lane_Array[veh_cl_id][veh_lane_id]->Lane_Cell[veh_cell_id]->Cell_Center->y);
						}
						else
						{
							veh_update_fmt = boost::format("{\"id\":%1%, \"in_network\":true, \"in_cross\":true, \"cross_id\":%2%, \"lane_id\":%3%, \"cell_id\":%4%, \"x\":%5%, \"y\":%6%, \"cur_spd\":%7%, \"last_spd\":%8%}");
							veh_cl_id = p_veh->cross_id;
							veh_lane_id = p_veh->cross_lane_id;
							veh_cell_id = p_veh->cross_cell_id;
							veh_x = (double)(Cross_Lane_Array[veh_cl_id][veh_lane_id]->Cross_Lane_Cell[veh_cell_id]->Cell_Center->x);
							veh_y = (double)(Cross_Lane_Array[veh_cl_id][veh_lane_id]->Cross_Lane_Cell[veh_cell_id]->Cell_Center->y);
							int inCrossFlag = Cross_Lane_Array[veh_cl_id][veh_lane_id]->Turn_Direction + 1;//1 left turn; 2 through traffic; 3 right turn; 暂时不用
						}

						veh_update_reuslt = boost::str(veh_update_fmt % veh_id % veh_cl_id % veh_lane_id % veh_cell_id % veh_x % veh_y % veh_cur_spd % veh_last_spd);
					}
					else {
						veh_update_fmt = boost::format("{\"id\":%1%, \"in_network\":false}");
						int id = (*it).veh_id;
						veh_update_reuslt = boost::str(veh_update_fmt % id);
					}

					std::string result_str = boost::str(result_fmt % (simu_time + 1) % veh_update_reuslt);

					//更新context
					auto next_it = ++it;
					if (next_it == g_all_vehs.end())
						context->run_veh_id = -3;
					else
						context->run_veh_id = (*next_it).veh_id;

					Sleep(delay);//延迟
					return result_str;
				}
			}
		}
		if (!is_sim_step) context->run_veh_id = -3;
	}

    ResolveJunctionRequests();

	//iterate every controller work
	if (controller_cross_i == -2) controller_cross_i = 0;
	for (; controller_cross_i < G_Cross_Number; controller_cross_i++)
	{
		if (Cross_Array[controller_cross_i] != nullptr && Cross_Array[controller_cross_i]->Controller != NULL)  //if there exist controller
		{
			Cross_Array[controller_cross_i]->Controller->Controller_Run();
			if (!is_sim_step) {
				/*
				{
					"pos": "controller_run",
					"step_num": 1,
					"result": {
						"cross_id": 3,
						"phases": [
							{"id": 1, "color": "G", "x":1487, "y": 157},
							{"id": 2, "color": "G", "x":4578, "y": 458},
							...
						]
					}
				}
				*/
				int cross_id = Cross_Array[controller_cross_i]->Cross_id;
				std::string result_str, phase_str;
				boost::format result_fmt("{\"pos\":\"controller_run\", \"step_num\": %1%, \"result\":{ \"cross_id\":%2%, \"phases\": [%3%] }}");
				for (size_t i = 0; i < MAX_PHASE_NUMBER; i++)
				{
					CPhase* phase = Cross_Array[controller_cross_i]->Controller->Get_Phase(i);
					if (phase != NULL) {
						char phase_color = phase->Get_Current_Color();
						int phase_id = phase->Get_Phase_ID();
						int phase_link_id = -1, phase_lane_id = -1;
						for (size_t i = 0; i < LINK_IN_ONE_PHASE; i++)
						{
							int connect_link_id = phase->Connect_Link_Array[i];
							if (connect_link_id < 0 || connect_link_id >= G_Link_Number || Link_Array[connect_link_id] == nullptr) continue;
							for (size_t j = 0; j < Link_Array[connect_link_id]->Lane_Number; j++)
							{
								if (Lane_Array[connect_link_id][j]->Phase == phase) {
									phase_link_id = connect_link_id;
									phase_lane_id = j;
									break;
								}
							}
							if (phase_link_id != -1) break;
						}
						if (phase_link_id < 0 || phase_lane_id < 0 ||
							Lane_Array[phase_link_id][phase_lane_id] == nullptr ||
							Lane_Array[phase_link_id][phase_lane_id]->Cell_Number <= 0) continue;
						int Last_Cell = Lane_Array[phase_link_id][phase_lane_id]->Cell_Number - 1;
						double phase_x = Lane_Array[phase_link_id][phase_lane_id]->Lane_Cell[Last_Cell]->Cell_Center->x;
						double phase_y = Lane_Array[phase_link_id][phase_lane_id]->Lane_Cell[Last_Cell]->Cell_Center->y;

						boost::format phase_update_fmt = boost::format("{\"id\":%1%, \"color\":\"%2%\", \"x\":%3%, \"y\":%4%},\n");
						std::string phase_update_str = boost::str(phase_update_fmt % phase_id % phase_color % phase_x % phase_y);
						phase_str += phase_update_str;
					}
				}
				if (phase_str.size() >= 2) phase_str.erase(phase_str.size() - 2);//去除末尾的,\n
				result_str = boost::str(result_fmt % (simu_time + 1) % cross_id % phase_str);
				//更新context
				context->controller_cross_i = ++controller_cross_i;

				Sleep(delay);//延迟
				return result_str;
			}
		}
	}
	//相位更新逻辑完成 更新值
	if (!is_sim_step) {
		context->controller_cross_i = G_Cross_Number;
	}

	// Completed steps match getstate. Keep the legacy zero-based "over_step:" alias.
	boost::format sim_one_step_fmt = boost::format("{ \"pos\":\"sim_one_step\", \"over_step\":%2%, \"over_step:\":%1%, \"next_step\":%2% }");
	// Interactive departure events are emitted before this completed boundary.
    g_all_vehs.remove_if([](const VEHINFO& vehicle) { return !vehicle.is_in_network; });
	int over_step = simu_time++;//完成一个仿真步
	std::string sim_one_step_str = boost::str(sim_one_step_fmt%over_step%simu_time);
	return sim_one_step_str;
}



/*
void CSimuFun::Simu_Go_A_Step()
{
	//Current selector
	int cell_i;
	int lane_i;
	//int Detector_Location;
	int cross_i;
	int cross_lane_i;

	//Generate vehicle && Vehicles on link run && guidance boards work
	for (int link_i = 0; link_i < G_Link_Number; link_i++)    //iterate every link
	{

		for (int i = 0; i < Link_Array[link_i]->Origin_Number; i++)
		{
			if (Link_Array[link_i]->Origin_Array[i]->Demand != 0)
			{
				//原逻辑: Link_Array[link_i]->Origin_Array[i]->Produce_Veh();
				if ((SimPlugin::GetPluginTakeOverState()) && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kProduceVeh)))
				{
					//origin的CellID其实并没有用, 在CSimuFun::Set_OD_On_Link()解析OD配置时, 直接把Origin的Located_Cell_ID置为了0
					//并且Origin也没有自己的ID, 在xml中的originID就是LinkID
					//不是很懂目前的逻辑, 建议师弟妹修改一下, 把CellID用上, 这样就可以随意产生源点了
					COrigin* origin = Link_Array[link_i]->Origin_Array[i];
					SimPlugin::TakeOverProduceVeh(origin->Located_Link_ID, i, origin->Located_Cell_ID);
				}
				else
				{
					Link_Array[link_i]->Origin_Array[i]->Produce_Veh();
				}
			}

		}

		//vehicles run
		for (lane_i = 0; lane_i < Link_Array[link_i]->Lane_Number; lane_i++)
		{//iterate lane
			CPhase* phase = Lane_Array[link_i][lane_i]->Phase;
			if (phase != NULL)
			{
				char state = phase->Get_Current_Color();
				PhasePersistantStruct* phaseData = new PhasePersistantStruct();
				phaseData->phaseId = stoi(to_string(link_i) + to_string(lane_i));//利用link_i和lane_i生成相应的唯一pID
				if (state == 'G')
				{
					phaseData->color = 0;
				}
				else if (state == 'Y')
				{
					phaseData->color = 1;
				}
				else
				{
					phaseData->color = 2;
				}
				phaseData->simID = m_GSimID;//random
				phaseData->stepNum = simu_time;
				int Last_Cell = Lane_Array[link_i][lane_i]->Cell_Number - 1;
				phaseData->xPosition = Lane_Array[link_i][lane_i]->Lane_Cell[Last_Cell]->Cell_Center->x;
				phaseData->yPosition = Lane_Array[link_i][lane_i]->Lane_Cell[Last_Cell]->Cell_Center->y;

				phaseOutFun(phaseData);
			}

			for (cell_i = Lane_Array[link_i][lane_i]->Cell_Number - 1; cell_i >= 0; cell_i--)           //iterate cell  forward
			{
				if (Lane_Array[link_i][lane_i]->Lane_Cell[cell_i]->IsVehInCell())
				{
#ifdef OLDOUT
					printf("Link: Car %d in Link[link_i = %d, lane_i = %d, cell_i = %d]\n", Lane_Array[link_i][lane_i]->Lane_Cell[cell_i]->GetVehFromCell()->Veh_ID, link_i, lane_i, cell_i);
#endif // OLDOUT					
					Lane_Array[link_i][lane_i]->Lane_Cell[cell_i]->GetVehFromCell()->Veh_On_Link(Link_Array[link_i]->End_Object->Object_ID, link_i, lane_i, cell_i);
				}
			}
		}
	}

		//////////////////////////////////////////
	//controllers work && vehicles in intersection run
	for (cross_i = 0;cross_i < G_Cross_Number;cross_i++)
	{
		for (cross_lane_i = 0; cross_lane_i < MAX_CROSS_LANE_NUMBER; cross_lane_i++)
		{
			if (Cross_Lane_Array[cross_i][cross_lane_i] != NULL)
			{
				for (cell_i = Cross_Lane_Array[cross_i][cross_lane_i]->Cell_Number - 1; cell_i >= 0; cell_i--)
				{
					if (Cross_Lane_Array[cross_i][cross_lane_i]->Cross_Lane_Cell[cell_i]->IsVehInCell())    //iterate forward
					{
#ifdef OLDOUT
						printf("Cross: Car %d in Cross[cross_i = %d, cross_lane_i = %d, cell_i = %d]\n", Cross_Lane_Array[cross_i][cross_lane_i]->Cross_Lane_Cell[cell_i]->GetVehFromCell()->Veh_ID, cross_i, cross_lane_i, cell_i);
#endif // OLDOUT
						Cross_Lane_Array[cross_i][cross_lane_i]->Cross_Lane_Cell[cell_i]->GetVehFromCell()->Cross_Move_Check_Time = simu_time;
						Cross_Lane_Array[cross_i][cross_lane_i]->Cross_Lane_Cell[cell_i]->GetVehFromCell()->Veh_in_Cross(cross_i, cross_lane_i, cell_i);
					}
				}
			}
		}
	}

	// TODO
	//iterate every intersection and make its controller work
	for (cross_i = 0;cross_i < G_Cross_Number;cross_i++)
	{

		if (Cross_Array[cross_i]->Controller != NULL)  //if there exist controller
		{
			Cross_Array[cross_i]->Controller->Controller_Run();
		}
	}

	//原逻辑在车辆类驶出路网后也不删除, 存在大量内存泄漏, 
	//现改为每过一段时间就判断存在的CVeh类是否在路网中, 不在就从内存中删除, 暂且这么写了, 不想改动原逻辑太多
	//TODO: 正常应该车辆驶出路网后就自行释放, 之后有空再改吧
	if ((simu_time % 10) == 0)
	{
		for (auto it = g_all_vehs.begin(); it != g_all_vehs.end(); )
		{
			CVeh* pVeh = (*it);
			if (!(pVeh->Is_In_Network))
			{
				delete pVeh;
				it = g_all_vehs.erase(it);
			}
			else
			{
				++it;
			}
		}
	}

	//// add 19.6.12
	//// 每仿真完一步向队列写入当前步完成标识
	string kafMsg;
	kafMsg = str(boost::format(" {\"stepNum\":%d,\"finished\":true}") % simu_time);
	////ADO::getInstance()->vehicleInBuffer(kafMsg);
	////ADO::getInstance()->phaseInBuffer(kafMsg);

	writeDataToFile(getFormatTime() + kafMsg, getDefaultOutPath(1));
	writeDataToFile(getFormatTime() + kafMsg, getDefaultOutPath(2));



	//std::cout << "now:" << simu_time<<endl;
	//这里原先是写入数据库的，不用调用kafka输出
	//std::cout << "调用kafka输出!\n";
	
}
*/
