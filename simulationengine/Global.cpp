#include "pch.h"
#include "Global.h"
#include <limits>
#include <queue>
#include <unordered_map>
#include <list>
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
std::vector<CMarginalPoint*> MarginalPoint_Array;
std::vector<ACross*> Cross_Array;
std::vector<CLink*> Link_Array;
std::vector<std::vector<int>> IncomingLinks;
std::vector<std::vector<CLane*>> Lane_Array;
std::vector<std::vector<CCross_Lane*>> Cross_Lane_Array;
std::vector<std::vector<CConflict_Area*>> Conflict_Area_Array;
std::vector<Struct_BaseLine> BaseLine_Array;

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
NetworkParameters webParmInfo;
std::multimap<FixedODMapOrigin, FixedODMapDest> Fixed_OD_Map;
/*
	最短路径
*/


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
// Topology is immutable during a session. Weights are read when relaxing each edge.
namespace {
struct RoutingIndex {
    using Key = std::pair<int, int>;
    using Entry = std::pair<Key, std::shared_ptr<Struct_Shortest_Path>>;
    static constexpr size_t capacity = 8192;
    std::vector<std::vector<int>> outgoing;
    std::list<Entry> recent;
    std::map<Key, std::list<Entry>::iterator> lookup;

    void remember(Key key, std::shared_ptr<Struct_Shortest_Path> value) {
        recent.emplace_front(key, std::move(value));
        try { lookup.emplace(key, recent.begin()); }
        catch (...) { recent.pop_front(); throw; }
        if (recent.size() > capacity) {
            lookup.erase(recent.back().first);
            recent.pop_back();
        }
    }
};
RoutingIndex routing;

int NodeIndex(const CMyObject* object) {
    if (!object || object->Object_ID < 0) return -1;
    const int id = object->Object_ID;
    if (object->Object_Type == 'C' && id < G_Cross_Number) return id;
    if (object->Object_Type == 'M' && id < G_MarginalPoint_Number) return G_Cross_Number + id;
    return -1;
}
bool ValidRoad(int id) {
    return id >= 0 && id < G_Link_Number && Link_Array[id] && Link_Array[id]->Object_ID == id;
}
}

void ResetRouting() { routing = RoutingIndex{}; }

void BuildRoutingIndex() {
    ResetRouting();
    routing.outgoing.resize(size_t(G_Cross_Number) + G_MarginalPoint_Number);
    for (int id = 0; id < G_Link_Number; ++id) {
        if (!ValidRoad(id)) continue;
        const int from = NodeIndex(Link_Array[id]->Start_Object);
        if (from >= 0) routing.outgoing[from].push_back(id);
    }
}

Struct_Shortest_Path* Shortest_Path(char Type, int Start_Link_ID, int End_Link_ID, int* Link_Time_Array)
{
    if (Type != 'D' && Type != 'T' && Type != 'R') return nullptr;
    if (Type == 'R' && Link_Time_Array == nullptr) return nullptr;
    if (!ValidRoad(Start_Link_ID) || !ValidRoad(End_Link_ID)) return nullptr;
    CLink* start = Link_Array[Start_Link_ID];
    CLink* end = Link_Array[End_Link_ID];
    const bool explicit_routes = start->Explicit_Layout;
    const int source = explicit_routes ? Start_Link_ID : NodeIndex(start->End_Object);
    const int target = explicit_routes ? End_Link_ID : NodeIndex(end->Start_Object);
    if (source < 0 || target < 0 || NodeIndex(start->Start_Object) < 0 || NodeIndex(end->End_Object) < 0)
        return nullptr;

    std::vector<int> route;
    route.push_back(Start_Link_ID);
    long long total_cost = 0;
    if (Start_Link_ID != End_Link_ID) {
        const auto link_cost = [&](int id) {
            if (Type == 'D') return Lane_Array[id][0] ? Lane_Array[id][0]->Cell_Number : -1;
            if (Type == 'T') return Link_Array[id]->Current_On_Link_Time;
            return Link_Time_Array[id];
        };
        struct Visit {
            long long distance = (std::numeric_limits<long long>::max)();
            int parent = -1, link = -1;
        };
        std::unordered_map<int, Visit> visited;
        using Entry = std::pair<long long, int>;
        std::priority_queue<Entry, std::vector<Entry>, std::greater<Entry>> pending;
        visited[source].distance = 0;
        pending.push(Entry{0, source});
        while (!pending.empty()) {
            const Entry entry = pending.top();
            pending.pop();
            const int from = entry.second;
            if (entry.first != visited.at(from).distance) continue;
            if (from == target) break;
            const auto relax = [&](int id) {
                if (!ValidRoad(id)) return;
                const auto* next = Link_Array[id];
                if (explicit_routes && next->Start_Object != Link_Array[from]->End_Object) return;
                const int to = explicit_routes ? id : NodeIndex(next->End_Object);
                const int cost = explicit_routes && id == End_Link_ID ? 0 : link_cost(id);
                if (to < 0 || cost < 0) return;
                auto& best = visited[to];
                const long long candidate = entry.first + cost;
                if (candidate < best.distance) {
                    best = {candidate, from, id};
                    pending.push(Entry{candidate, to});
                }
            };
            if (explicit_routes) {
                const auto* road = Link_Array[from];
                if (road->Explicit_Approach)
                    for (int id : {road->Next_Left_Link, road->Next_Straight_Link, road->Next_Right_Link})
                        relax(id);
            } else {
                for (int id : routing.outgoing.at(from)) relax(id);
            }
        }
        const auto found = visited.find(target);
        if (found == visited.end() || found->second.distance > (std::numeric_limits<int>::max)())
            return nullptr;
        total_cost = found->second.distance;
        std::vector<int> reversed;
        for (int node = target; node != source; node = visited.at(node).parent) {
            if (node < 0 || visited.at(node).parent < 0 || visited.at(node).link < 0) return nullptr;
            reversed.push_back(visited.at(node).link);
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

std::shared_ptr<Struct_Shortest_Path> Get_Shortest_Path(int start, int end)
{
    if (!ValidRoad(start) || !ValidRoad(end)) return {};
    if (CSimuFun::GetCSimuFunInstance()->Information_Ready)
        return std::shared_ptr<Struct_Shortest_Path>(Shortest_Path('T', start, end, nullptr));

    const RoutingIndex::Key key{start, end};
    const auto found = routing.lookup.find(key);
    if (found != routing.lookup.end()) {
        routing.recent.splice(routing.recent.begin(), routing.recent, found->second);
        return found->second->second;
    }
    // Negative results are bounded too. Callers retain ownership across eviction.
    std::shared_ptr<Struct_Shortest_Path> result(Shortest_Path('D', start, end, nullptr));
    routing.remember(key, result);
    return result;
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

void initInfoLogOut(string MapPath, string SimID, string kafIP, NetworkParameters* web) {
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
		for (int j = 0; j < web->od[i].dist.size(); j++) {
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