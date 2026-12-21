from pathlib import Path
r = Path(__file__).resolve().parents[2]
s=(r/'simulationengine/PluginApi.cpp').read_bytes().decode('latin1')
f=s[s.index('bool spHaveSpaceInTargetLane('):]
t='''#include <vector>
#include <memory>
#include <cassert>
#include <cstddef>
#define MAX_LINK_NUMBER 4
#define MAX_LANE_NUMBER 2
#define MAX_ORIGIN_NUMBER 2
#define MAX_ROUTE_LENGTH 3
struct Struct_Shortest_Path { int Shortest_Path[3]={0,1,-1}; } path;
struct COrigin { int Located_Cell_ID=0; bool Gen_Interval=true; int Next_Vehicle_Epoch=10; int Get_Load_Lane_ID(){return 1;} std::shared_ptr<Struct_Shortest_Path> Get_Veh_SPI(){return nullptr;} bool Is_It_Time(){return true;} } origin;
struct CLink {int Origin_Number=1; int Lane_Number=1; COrigin* Origin_Array[2]={&origin,nullptr};} link;
struct Lane {int Cell_Number=1; int* Lane_Cell[1];} lane;
int cell=0; int G_Link_Number=2; int simu_time=10;
CLink* Link_Array[4]={&link,&link,nullptr,nullptr}; Lane* Lane_Array[4][2]={{&lane,nullptr},{&lane,nullptr}};
std::shared_ptr<Struct_Shortest_Path> Get_Shortest_Path(int,int){return std::make_shared<Struct_Shortest_Path>(path);}
bool Have_Space_In_Target_Lane(int,int,int){return true;}
'''+f+'''
int main(){
 lane.Lane_Cell[0]=&cell;
 assert(!spHaveSpaceInTargetLane(-1,0,0)); assert(!spHaveSpaceInTargetLane(4,0,0));
 assert(!spHaveSpaceInTargetLane(0,1,0)); assert(!spHaveSpaceInTargetLane(0,0,1)); assert(spHaveSpaceInTargetLane(0,0,0));
 assert(spGetRandomLaneID(0,1)==-1); assert(spGetRandomLaneID(0,0)==1);
 assert(spGetShortestPath(-1,0,0,false).empty()); assert(spGetShortestPath(0,0,0,true).empty());
 assert(spGetShortestPath(0,1,0,false).size()==2);
 assert(!spDeterVehGenInterval(0,1,0)); assert(!spDeterVehGenInterval(0,0,1));
 assert(spDeterVehGenInterval(0,0,0)); simu_time=9; assert(!spDeterVehGenInterval(0,0,0));
}
'''
(r/'tests/control/generated_plugin.cpp').write_text(t,encoding='latin1')
