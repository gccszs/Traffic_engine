#include "pch.h"
#include "Global.h"
#include <limits>
#include <queue>
#include <functional>
#include <utility>

// 示例使用时请删除
// 一维数组
std::vector<double> myVec;
// 二维数组
std::vector<std::vector<StructFixedOd>> fixedOdMap;
// kafka
std::mutex csVehicle;
std::mutex csPhase;
std::string kafBroker = "localhost";
extern bool kafStop = false;
std::deque<string> vehicleBufQue;
std::deque<string> phaseBufQue;
//KafSend* mKafSend;
#ifdef _DEBUG
//DEBUG模式下路网和OD都从本地文件中读
string Open_File_PathName = "xml\\XCR.xml";
string Config_File_PathName = "xml\\XCcfg.xml";
#else
// 地图路径
string Open_File_PathName;
// 仿真配置文件(原webparam) 2021.11
string Config_File_PathName;
#endif // _DEBUG


//test
int Re_Route_Number = 0;
//end
//线程标示（2020.10，9，因引擎迁移，实际没有作用）
int blockThreadSt = -1;
//仿真实例
//CSimuFun* simuFun;
/*
	模型
*/
char Car_Moving_Model_Type = 'F';   //'F'--car-following model 车辆跟驰模型, 'A'--cellular autamata 元胞自动机
/*
	系统中的一些设定
*/
int Checking_Region;//检查区域中的车辆编号。if in the "CHECKING_REGION", which begin from the beginning of link //如果在“检查区域”中，则从Link的开头开始
std::mutex in_vehicle_number;
std::mutex out_vehicle_number;
/*
	根据模型选择，确定的地图属性
*/
int Max_Lane_Cell_Number;
int Meter_Per_Cell;
int Pixel_Per_Cell;
/*
	从地图中简介获取，需要处理核心的属性
*/
CMarginalPoint* MarginalPoint_Array[MAX_MARGINALPOINT_NUMBER];
ACross* Cross_Array[MAX_CROSS_NUMBER];
CLink* Link_Array[MAX_LINK_NUMBER];
CMyObject* Node_Relation[MAX_MARGINALPOINT_NUMBER + MAX_CROSS_NUMBER][MAX_MARGINALPOINT_NUMBER + MAX_CROSS_NUMBER];
CLane* Lane_Array[MAX_LINK_NUMBER][MAX_LANE_NUMBER];
CCross_Lane* Cross_Lane_Array[MAX_CROSS_NUMBER][MAX_CROSS_LANE_NUMBER];
CConflict_Area* Conflict_Area_Array[MAX_CROSS_NUMBER][MAX_CONFLICT_AREA_NUMBER];
Struct_BaseLine BaseLine_Array[MAX_LINK_NUMBER / 2]; 
/*
	仿真时间相关、改变信号控制方案标志
*/
int simu_time = 0;
bool Change_Signal_Or_Not = false;
char Current_Control_Type = 'P';	// 'P'- point control; 'R' - regional control

/*
	根据地图直接获得的属性
*/
int G_MarginalPoint_Number = 0;
int G_BaseLine_Number = 0;
int G_Cross_Number = 0;
int G_Link_Number = 0;
int G_Lane_Number = 0;
int G_Demand_Number = 0;
int G_FixedOD_Number = 0;
double Demand_Array[MAX_DEMAND_NUMBER][2];      //original demand which includes the lower and upper value; value in demand_array is veh #/min generated.
Struct_FixedOD FixedOD_Array[MAX_FixedOD_NUMBER];
Struct_New_Phase newPhaseInfo[MAX_PHASE_NUMBER] = { {0,0} };

/*
	关于前端地图配置参数
*/
webParm webParmInfo;
std::multimap<FixedODMapOrigin, FixedODMapDest> Fixed_OD_Map;
/*
	最短路径
*/
Struct_Shortest_Path* Shortest_Path_Array[MAX_LINK_NUMBER][MAX_LINK_NUMBER];

/*
	其它
*/
bool IS_HISTORY_MODEL = false; // !修改!
//string m_GSimID = "";//如果工程设置使用多字节字符集，是正确的；使用unicode字符集，则是错误的
string m_GSimID; //这样就初始化为空了，因为默认构造函数会被调用，默认构造函数所做的就是初始化为空串

string logFilePath;

/*
	车辆
*/
bool Slider_Demand_or_Not = false;
int Current_Slider_Demand = 15;  //mean of Binomial distribution is n*p, so 0.2 means the mean is generating 2 vehs in 10 sec

std::list<VEHINFO> g_all_vehs;
int Total_Veh_Number = 0;
int Out_Veh_Number = 0;

int Current_Demand = 0;
double CA_P = DEFAULT_P;
double CA_P2 = DEFAULT_P2;
char Car_Following_Model_Type = 'G';   //'G'-Gipps; 'N'-Newell; 'D'-IDM
char Change_Lane_Model_Type = 'A';	// 'U'- 匀加速换道模型；'A'-加速度自适应换道模型	

int Entering_Boundry;
/*
	仿真控制标志
*/
bool Is_Simu_Go_A_Step = false;
winSignal mSignal = SET2NULL;//将窗口信号设置为SET2NULL
bool Is_Sim_Started = false;//用于判断setStep的时候是不是第一次设置仿真步
int eachSetStep = 0;
int Start_Simu_Time = 0;
bool Yellow_Intersection = true;
/*
	函数
*/
void CacSignalGreen(int crossID, int cycleTime, int ewStraight, int ewLeft, int snStraight, int snLeft)
{
    if (cycleTime <= 0 || ewStraight < 0 || ewLeft < 0 || snStraight < 0 || snLeft < 0 ||
        1LL * ewStraight + ewLeft + snStraight + snLeft > cycleTime)
        throw std::invalid_argument("Configured green durations exceed the signal cycle");
    const int green[] = {snStraight, snLeft, snStraight, ewStraight, ewLeft, ewStraight};
    // Stagger adjacent intersections by one east-west left duration per slot.
    const long long offset = 1LL * ewLeft * (crossID % 4);
    const long long starts[] = {offset, offset + snStraight, offset,
        offset + snStraight + snLeft, offset + snStraight + snLeft + ewStraight,
        offset + snStraight + snLeft};
    for (int slot = 0; slot < MAX_PHASE_NUMBER; ++slot) {
        newPhaseInfo[slot].greenDurationSteps = green[slot];
        const auto start = starts[slot] % cycleTime;
        newPhaseInfo[slot].greenStartStep = int((start + cycleTime) % cycleTime);
        newPhaseInfo[slot].greenPercent = int(100LL * newPhaseInfo[slot].greenDurationSteps / cycleTime);
        newPhaseInfo[slot].greenStartPercent = int(100LL * newPhaseInfo[slot].greenStartStep / cycleTime);
    }
}

double Point_Distance(Cpoint a1, Cpoint a2)
{
	double distance = sqrt(fabs((a1.y - a2.y) * (a1.y - a2.y) + (a1.x - a2.x) * (a1.x - a2.x)));
	return distance;
}
double Point_Distance(double x1, double y1, double x2, double y2)
{
	double distance = sqrt(fabs((y1 - y2) * (y1 - y2) + (x1 - x2) * (x1 - x2)));
	return distance;
}
Cpoint Get_Middle_Point(Cpoint point1, Cpoint point2)
{
	Cpoint cp1 = point1;
	Cpoint cp2 = point2;
	Cpoint cp;
	cp.x = (cp1.x + cp2.x) / 2;
	cp.y = (cp1.y + cp2.y) / 2;
	return cp;
}
int Get_Random_Number(int Min, int Max)   //say, Min=10, Max=20
{
	int Ran = rand() % (Max - Min + 1);   //then: 0-10
	Ran = Ran + Min;
	return Ran;
}
//2022.1 增加了新的参数与权重方式
Struct_Shortest_Path* Shortest_Path(char Type, int Start_Link_ID, int End_Link_ID, int* Link_Time_Array)
{
    // Route IDs index Link_Array. Node capacity and route serialization capacity are independent.
    const int node_count = MAX_CROSS_NUMBER + MAX_MARGINALPOINT_NUMBER;
    auto valid_link = [](int id) {
        return id >= 0 && id < G_Link_Number && id < MAX_LINK_NUMBER &&
            Link_Array[id] != nullptr && Link_Array[id]->Object_ID == id;
    };
    auto node_index = [](const CMyObject* object) {
        if (!object) return -1;
        const int id = object->Object_ID;
        if (object->Object_Type == 'C' && id >= 0 && id < MAX_CROSS_NUMBER) return id;
        if (object->Object_Type == 'M' && id >= 0 && id < MAX_MARGINALPOINT_NUMBER)
            return MAX_CROSS_NUMBER + id;
        return -1;
    };
    if (Type != 'D' && Type != 'T' && Type != 'R') return nullptr;
    if (Type == 'R' && Link_Time_Array == nullptr) return nullptr;
    if (!valid_link(Start_Link_ID) || !valid_link(End_Link_ID)) return nullptr;
    CLink* start = Link_Array[Start_Link_ID];
    CLink* end = Link_Array[End_Link_ID];
    const bool explicit_routes = start->Explicit_Layout;
    const int source = explicit_routes ? Start_Link_ID : node_index(start->End_Object);
    const int target = explicit_routes ? End_Link_ID : node_index(end->Start_Object);
    const int state_count = explicit_routes ? G_Link_Number : node_count;
    if (source < 0 || target < 0 || node_index(start->Start_Object) < 0 || node_index(end->End_Object) < 0)
        return nullptr;

    std::vector<int> route;
    route.push_back(Start_Link_ID);
    long long total_cost = 0;
    if (Start_Link_ID != End_Link_ID) {
        struct Edge { int to; int link; int cost; };
        std::vector<std::vector<Edge>> adjacency(state_count);
        const auto link_cost = [&](int id) {
            if (Type == 'D') return Lane_Array[id][0] ? Lane_Array[id][0]->Cell_Number : -1;
            if (Type == 'T') return Link_Array[id]->Current_On_Link_Time;
            return Link_Time_Array[id];
        };
        for (int id = 0; id < G_Link_Number && id < MAX_LINK_NUMBER; ++id) {
            if (!valid_link(id)) continue;
            CLink* link = Link_Array[id];
            const int from = node_index(link->Start_Object);
            const int to = node_index(link->End_Object);
            if (from < 0 || to < 0) continue;
            if (!explicit_routes) {
                const int cost = link_cost(id);
                if (cost >= 0) adjacency[from].push_back(Edge{to, id, cost});
                continue;
            }
            if (!link->Explicit_Approach) continue;
            for (int next : {link->Next_Left_Link, link->Next_Straight_Link, link->Next_Right_Link}) {
                if (!valid_link(next) || Link_Array[next]->Start_Object != link->End_Object) continue;
                const int cost = next == End_Link_ID ? 0 : link_cost(next);
                if (cost >= 0) adjacency[id].push_back(Edge{next, next, cost});
            }
        }
        const long long infinity = (std::numeric_limits<long long>::max)();
        std::vector<long long> distance(state_count, infinity);
        std::vector<int> previous_node(state_count, -1), previous_link(state_count, -1);
        using Entry = std::pair<long long, int>;
        std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> pending;
        distance[source] = 0;
        pending.push(Entry{0, source});
        while (!pending.empty()) {
            const Entry entry = pending.top();
            pending.pop();
            const int from = entry.second;
            if (entry.first != distance[from]) continue;
            if (from == target) break;
            for (const Edge& edge : adjacency[from]) {
                const long long candidate = entry.first + edge.cost;
                if (candidate < distance[edge.to]) {
                    distance[edge.to] = candidate;
                    previous_node[edge.to] = from;
                    previous_link[edge.to] = edge.link;
                    pending.push(Entry{candidate, edge.to});
                }
            }
        }
        if (distance[target] == infinity || distance[target] > (std::numeric_limits<int>::max)())
            return nullptr;
        total_cost = distance[target];
        std::vector<int> reversed;
        for (int node = target; node != source; node = previous_node[node]) {
            if (node < 0 || previous_node[node] < 0 || previous_link[node] < 0) return nullptr;
            reversed.push_back(previous_link[node]);
            // Reserve start, destination and one -1 terminator in the fixed legacy output.
            if (reversed.size() > MAX_ROUTE_LENGTH - (explicit_routes ? 2 : 3)) return nullptr;
        }
        for (auto it = reversed.rbegin(); it != reversed.rend(); ++it) route.push_back(*it);
        if (!explicit_routes) route.push_back(End_Link_ID);
    }
    auto* result = new Struct_Shortest_Path{};
    result->End_Link_ID = End_Link_ID;
    result->Shortest_Path_Type = Type == 'R' ? 1 : 0; // Preserve legacy field encoding.
    result->Shortest_Path_Dist = static_cast<int>(total_cost); // Excludes both boundary roads.
    for (int i = 0; i < MAX_ROUTE_LENGTH; ++i) result->Shortest_Path[i] = -1;
    for (size_t i = 0; i < route.size(); ++i) result->Shortest_Path[i] = route[i];
    return result;
}
bool True_Or_False(double Prob, int Max_Value)
{
	int Ran_Number = Get_Random_Number(1, Max_Value);   ///get random number between 1-Max_Value

	if (Ran_Number <= int(Prob * Max_Value))
		return true;
	else
		return false;
}
//make sure there exist 7 meter space to front/back vehicle
char Explicit_Signal_Color(int link_id, int step)
{
    const auto* link = Link_Array[link_id];
    if (link->Explicit_Signal_Slot < 0) return 'G';
    const auto* cross = static_cast<const ACross*>(link->End_Object);
    int offset = (step - cross->Signal_Epoch) % cross->CycleTime();
    for (int slot=0; slot<link->Explicit_Signal_Slot; ++slot)
        offset -= cross->GreenTime(slot) + cross->Signal_Yellow + cross->Signal_All_Red;
    const int green = cross->GreenTime(link->Explicit_Signal_Slot);
    if (offset < 0 || offset >= green + cross->Signal_Yellow) return 'R';
    return offset < green ? 'G' : 'Y';
}

bool Allows_Explicit_Turn(int link_id, int lane_id, int next)
{
    const auto* link = Link_Array[link_id];
    const auto* lane = Lane_Array[link_id][lane_id];
    return (lane->Left_Turn && link->Next_Left_Link == next) ||
        (lane->Straight_Turn && link->Next_Straight_Link == next) ||
        (lane->Right_Turn && link->Next_Right_Link == next);
}

bool Have_Space_In_Target_Lane(int Link_ID, int Lane_ID, int Cell_ID)
{
    if (Link_ID < 0 || Link_ID >= G_Link_Number || !Link_Array[Link_ID] ||
        Lane_ID < 0 || Lane_ID >= Link_Array[Link_ID]->Lane_Number) return false;
    const auto* lane = Lane_Array[Link_ID][Lane_ID];
    if (!lane || Cell_ID < 0 || Cell_ID >= lane->Cell_Number) return false;
	
	if (Meter_Per_Cell >= VEHICLE_LENGTH)
	{		
		if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[Cell_ID]->IsVehInCell() == false)
			return true;
		else
			return false;
	}
	else
	{
		int Cell_Number_In_Half_Side = VEHICLE_LENGTH;

		if ((Cell_ID - Cell_Number_In_Half_Side >= 0) && (Cell_ID + Cell_Number_In_Half_Side < Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1))   //intermediate of link
		{
			for (int i = Cell_ID - Cell_Number_In_Half_Side; i < Cell_ID + Cell_Number_In_Half_Side; i++)
				if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[i]->IsVehInCell() == true)
					return false;
			return true;
		}
		else if (Cell_ID - Cell_Number_In_Half_Side < 0)   //the beginning of links
		{
			for (int i = 0; i < (std::min)(lane->Cell_Number, Cell_ID + Cell_Number_In_Half_Side); i++)
				if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[i]->IsVehInCell() == true)
					return false;
			return true;
		}
		else //others
			return false;
	}
}

int Get_Min_Value(int a, int b)
{
	if (a >= b)
		return b;
	else
		return a;
}

Struct_Shortest_Path* Get_Shortest_Path(int Start_Link_ID, int End_Link_ID)
{
	if (Start_Link_ID < 0 || Start_Link_ID >= G_Link_Number || Start_Link_ID >= MAX_LINK_NUMBER ||
		End_Link_ID < 0 || End_Link_ID >= G_Link_Number || End_Link_ID >= MAX_LINK_NUMBER ||
		!Link_Array[Start_Link_ID] || !Link_Array[End_Link_ID]) return nullptr;

	Struct_Shortest_Path* spi;
	//extern CSimuFun* simuFun;
	CSimuFun* simuFun = CSimuFun::GetCSimuFunInstance();
	//2021.12 修改为模拟驾驶员经验对拥堵判断的A*算法,char = 'R'
	if (simuFun->Information_Ready == true)     //information has been ready &&time sp is chosen
		spi = Shortest_Path('T', Start_Link_ID, End_Link_ID, nullptr);
	else
		spi = Shortest_Path_Array[Start_Link_ID][End_Link_ID];

	return spi;
}

double Get_Lane_Travel_Time(int Link_ID, int Lane_ID)
{
	double Travel_Time = 0.0;
	int num = 0;
	int distance = Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1;
	for (int cell_i = Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1; cell_i >= 0; cell_i--) //iterate cell  forward
	{
		if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[cell_i]->IsVehInCell())
		{
			int Spd = Lane_Array[Link_ID][Lane_ID]->Lane_Cell[cell_i]->GetVehFromCell()->Cur_Spd;
			if (Spd == 0) Spd = 1;
			Travel_Time += distance / Spd;		
			num++;
		}
	}
	if (num == 0) return 0;
	double res = Travel_Time / num;
	if(res <= 0) printf("Get_Lane_Travel_Time res = 0");
	return res;
}

double Get_Link_Travel_Time(int Link_ID)
{
	double Travel_Time = 0.0;
	int laneHasVeh = Link_Array[Link_ID]->Lane_Number;
	for (int i = 0; i < Link_Array[Link_ID]->Lane_Number; i++) //iterate lane
	{
		double laneTime = Get_Lane_Travel_Time(Link_ID, i);
		
		if (laneTime == 0) {
			laneHasVeh--;
		}
		else {
			Travel_Time += laneTime;
		}		
	}
	if (laneHasVeh == 0) return 0;
	//x5 -- 20220217 实验时由于地图和实际地图尺寸有差异，故放大做弥补
	double res = (Travel_Time / laneHasVeh);

	return res*5;
}

void createLogFile(string SimID) {
	//日志文件名格式为 2022-05-19 01-02-03 SimID.txt
	time_t curtime;
	time(&curtime);
	tm* nowtime = localtime(&curtime);
	string year = to_string(1900 + nowtime->tm_year);
	string month = to_string(1 + nowtime->tm_mon);
	string day = to_string(nowtime->tm_mday);
	string hour = to_string(nowtime->tm_hour);
	string min = to_string(nowtime->tm_min);
	string sec = to_string(nowtime->tm_sec);

	string filePath = "../log/" + year + "-" + month + "-" + day + " " + hour + "-" + min + "-" + sec + " " + SimID + ".txt";
	cout << "log path = " << filePath << endl;

	extern string logFilePath;
	logFilePath = filePath;

	//格式化文件名
}

void logOut(string logContent) {
	extern string logFilePath;
	time_t curtime;
	time(&curtime);
	tm* nowtime = localtime(&curtime);
	string year = to_string(1900 + nowtime->tm_year);
	string month = to_string(1 + nowtime->tm_mon);
	string day = to_string(nowtime->tm_mday);
	string hour = to_string(nowtime->tm_hour);
	string min = to_string(nowtime->tm_min);
	string sec = to_string(nowtime->tm_sec);
	ofstream OutFile;
	OutFile.open(logFilePath, ofstream::app);
	string head = "[" + year + "/" + month + "/" + day + " " + hour + ":" + min + ":" + sec + "] ";
	//cout << head << endl;
	OutFile << head << logContent << endl;
	OutFile.close();
}

void initInfoLogOut(string MapPath, string SimID, string kafIP, webParm* web) {
	string tmp;
	createLogFile(SimID);
	logOut("Start Function: SimInit");
	logOut("Params received:");
	tmp = MapPath;
	string content = "MapPath = " + (string)MapPath;
	logOut(content);
	tmp = SimID;
	content = "SimID = " + (string)SimID;
	logOut(content);
	tmp = kafIP;
	content = "kafIP = " + (string)kafIP;
	logOut(content);

	logOut("webParm info:");
	content = "\troadNum = " + to_string(web->roadNum);
	logOut(content);
	content = "\tlaneNum = " + to_string(web->laneNum);
	logOut(content);
	content = "\tcontrollerNum = " + to_string(web->controllerNum);
	logOut(content);
	content = "\tvehicleFollowModelNum = " + to_string(web->vehicleFollowModelNum);
	logOut(content);

	logOut("\ttrafficFlowParm:");
	for (int i = 0; i < web->roadNum; i++) {
		content = "\t\tflow[" + to_string(i) + "].demand = " + to_string(web->flow[i].demand);
		logOut(content);
		content = "\t\tflow[" + to_string(i) + "].extra = " + to_string(web->flow[i].extra);
		logOut(content);
		content = "\t\tflow[" + to_string(i) + "].policy = " + to_string(web->flow[i].policy);
		logOut(content);
		content = "\t\tflow[" + to_string(i) + "].roadID = " + to_string(web->flow[i].roadID);
		logOut(content);
	}


	logOut("\tODParm:");
	for (int i = 0; i < web->roadNum; i++) {
		content = "\t\tod[" + to_string(i) + "].orgin = " + to_string(web->od[i].orgin);
		logOut(content);
		for (int j = 0; j < web->roadNum; j++) {
			content = "\t\tod[" + to_string(i) + "].dist[" + to_string(j) + "].dest = " + to_string(web->od[i].dist[j].dest);
			logOut(content);
			content = "\t\tod[" + to_string(i) + "].dist[" + to_string(j) + "].percent = " + to_string(web->od[i].dist[j].percent);
			logOut(content);
		}
	}

	logOut("\tsignalParm:");
	for (int i = 0; i < web->controllerNum; i++) {
		content = "\t\tsignal[" + to_string(i) + "].crossID = " + to_string(web->signal[i].crossID);
		logOut(content);
		content = "\t\tsignal[" + to_string(i) + "].cycleTime = " + to_string(web->signal[i].cycleTime);
		logOut(content);
		content = "\t\tsignal[" + to_string(i) + "].ewLeft = " + to_string(web->signal[i].ewLeft);
		logOut(content);
		content = "\t\tsignal[" + to_string(i) + "].ewStraight = " + to_string(web->signal[i].ewStraight);
		logOut(content);
		content = "\t\tsignal[" + to_string(i) + "].snLeft = " + to_string(web->signal[i].snLeft);
		logOut(content);
		content = "\t\tsignal[" + to_string(i) + "].snStraight = " + to_string(web->signal[i].snStraight);
		logOut(content);
	}
}