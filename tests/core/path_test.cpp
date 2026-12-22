#include <cassert>
#include <iostream>
#include <climits>
#define CHECK(x) do { if (!(x)) throw std::runtime_error(#x); } while (0)
static CMyObject objects[MAX_CROSS_NUMBER + MAX_MARGINALPOINT_NUMBER];
static CLink links[MAX_LINK_NUMBER];
static CLane lanes[MAX_LINK_NUMBER];
static int custom[MAX_LINK_NUMBER];
CMyObject* node(char kind,int id) { int index=kind=='C'?id:MAX_CROSS_NUMBER+id; objects[index].Object_Type=kind; objects[index].Object_ID=id; return &objects[index]; }
void reset() { G_Link_Number=0; for(int i=0;i<MAX_LINK_NUMBER;++i) { Link_Array[i]=nullptr; Lane_Array[i][0]=nullptr; custom[i]=1;  } }
void road(int id,CMyObject* from,CMyObject* to,int cells,int time=1) { links[id]={}; links[id].Object_ID=id; links[id].Start_Object=from;links[id].End_Object=to;links[id].Current_On_Link_Time=time; lanes[id].Cell_Number=cells; Link_Array[id]=&links[id]; Lane_Array[id][0]=&lanes[id]; if(id>=G_Link_Number) G_Link_Number=id+1; BuildRoutingIndex(); }
void expect(Struct_Shortest_Path* raw,std::initializer_list<int> ids,int cost,int type=0) { std::unique_ptr<Struct_Shortest_Path> p(raw); CHECK(p);int k=0;for(int id:ids) CHECK(p->Shortest_Path[k++]==id); CHECK(p->Shortest_Path[k]==-1);CHECK(p->Shortest_Path_Dist==cost);CHECK(p->Shortest_Path_Type==type);CHECK(p->End_Link_ID==*(ids.end()-1)); }
int main() {
 reset();
 road(0,node('M',0),node('C',75),100,100);
 road(1,node('C',75),node('C',100),5,20);
 road(2,node('C',100),node('C',150),6,20);
 road(3,node('C',75),node('C',150),20,3);
 road(4,node('C',150),node('M',1),200,200);
 expect(Shortest_Path('D',0,4,nullptr),{0,1,2,4},11);
 expect(Shortest_Path('T',0,4,nullptr),{0,3,4},3);
 custom[1]=1;custom[2]=1;custom[3]=20;
 expect(Shortest_Path('R',0,4,custom),{0,1,2,4},2,1);
 expect(Shortest_Path('D',0,0,nullptr),{0},0);
 CHECK(!Shortest_Path('R',0,4,nullptr));CHECK(!Shortest_Path('X',0,4,nullptr));
 CHECK(!Shortest_Path('D',-1,4,nullptr));CHECK(!Shortest_Path('D',0,MAX_LINK_NUMBER,nullptr));CHECK(!Get_Shortest_Path(MAX_LINK_NUMBER,0));
 road(5,node('C',75),node('C',150),1);
 expect(Shortest_Path('D',0,4,nullptr),{0,5,4},1);
 // Distinct namespaces: C0 and M0 must not collapse into the same graph node.
 reset();road(0,node('M',2),node('C',0),100);road(1,node('C',0),node('M',0),7);road(2,node('M',0),node('M',1),100);
 expect(Shortest_Path('D',0,2,nullptr),{0,1,2},7);
 reset();road(0,node('M',0),node('C',0),10);road(1,node('C',0),node('M',1),10);
 expect(Shortest_Path('D',0,1,nullptr),{0,1},0);
 reset();road(0,node('M',0),node('C',3),10);road(1,node('C',4),node('M',1),10);
 CHECK(!Shortest_Path('D',0,1,nullptr));
 road(2,node('C',3),node('C',4),-1);CHECK(!Shortest_Path('D',0,1,nullptr));
 lanes[2].Cell_Number=0;expect(Shortest_Path('D',0,1,nullptr),{0,2,1},0);
 Lane_Array[2][0]=nullptr;CHECK(!Shortest_Path('D',0,1,nullptr));
 // 49 links plus sentinel fit the 50-element legacy route; 50 links do not.
 for(int count : {MAX_ROUTE_LENGTH-1,MAX_ROUTE_LENGTH}) {
  reset(); road(0,node('M',0),node('C',0),1);
  for(int i=1;i<count-1;++i) road(i,node('C',i-1),node('C',i),1);
  road(count-1,node('C',count-2),node('M',1),1);
  std::unique_ptr<Struct_Shortest_Path> p(Shortest_Path('D',0,count-1,nullptr));
  if(count==MAX_ROUTE_LENGTH) CHECK(!p);
  else { CHECK(p);for(int i=0;i<count;++i)CHECK(p->Shortest_Path[i]==i);CHECK(p->Shortest_Path[count]==-1);CHECK(p->Shortest_Path_Dist==count-2); }
 }
 reset();road(0,node('M',0),node('C',0),1);road(1,node('C',0),node('C',1),INT_MAX);road(2,node('C',1),node('C',2),INT_MAX);road(3,node('C',2),node('M',1),1);
 CHECK(!Shortest_Path('D',0,3,nullptr));
 // The more direct geometric edge cannot override an explicit turn prohibition.
 reset();road(0,node('M',0),node('C',0),20);
 road(1,node('C',0),node('C',1),1);
 road(2,node('C',0),node('C',2),10);
 road(3,node('C',2),node('C',1),10);
 road(4,node('C',1),node('M',1),20);
 for (int i = 0; i < 5; ++i) links[i].Explicit_Layout = true;
 links[0].Explicit_Approach=links[1].Explicit_Approach=links[2].Explicit_Approach=links[3].Explicit_Approach=true;
 links[0].Explicit_Movements[2]='R';
 links[1].Explicit_Movements[4]='S';
 links[2].Explicit_Movements[3]='S';
 links[3].Explicit_Movements[4]='S';
 expect(Shortest_Path('D',0,4,nullptr),{0,2,3,4},20);
 CHECK(!Shortest_Path('D',0,1,nullptr));
 links[0].Explicit_Movements[1]='R';
 expect(Shortest_Path('D',0,4,nullptr),{0,1,4},1);
 links[0].Explicit_Movements.erase(1);
 CHECK(!Shortest_Path('D',4,0,nullptr));
 road(5,node('M',1),node('M',2),20);
 links[5].Explicit_Layout = true;
 CHECK(!Shortest_Path('D',4,5,nullptr));
 BuildRoutingIndex();
 CHECK(routing.lookup.empty());
 auto retained = Get_Shortest_Path(0,4);
 CHECK(retained && retained == Get_Shortest_Path(0,4));
 CHECK(!Get_Shortest_Path(4,5));
 CHECK(routing.lookup.size() == 2);
 for (int i=0; i<RoutingIndex::capacity; ++i) routing.remember({7,i}, nullptr);
 CHECK(routing.lookup.size()==RoutingIndex::capacity && routing.lookup.count({0,4})==0);
 CHECK(retained->Shortest_Path[1]==2);
 ResetRouting();
 CHECK(routing.lookup.empty() && routing.recent.empty() && routing.outgoing.empty());
 std::cout << "Shortest-path regression passed: sparse/high IDs, typed nodes, parallel roads, modes, unreachable, capacity, overflow\n";
}
