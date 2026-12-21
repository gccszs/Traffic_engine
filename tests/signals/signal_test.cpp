#include <iostream>
#include <climits>
#define CHECK(x) do { if (!(x)) throw std::runtime_error(#x); } while (0)
int main() {
 CMyObject cross;cross.Object_ID=0;cross.Object_Type='C';cross.Object_Coodinate={0,0};
 CMyObject west;west.Object_ID=0;west.Object_Type='M';west.Object_Coodinate={-100,0};
 CMyObject east;east.Object_ID=1;east.Object_Type='M';east.Object_Coodinate={100,0};
 CMyObject north;north.Object_ID=2;north.Object_Type='M';north.Object_Coodinate={0,100};
 CLink roads[3];CMyObject* starts[]={&west,&east,&north};G_Link_Number=3;
 for(int i=0;i<3;++i){roads[i].Object_ID=i;roads[i].Start_Object=starts[i];roads[i].End_Object=&cross;Link_Array[i]=&roads[i];}
 int a[]={0,1},b[]={2,-1},bad[]={0,2};
 CController controller(0,3);
 auto* p0=new CPhase(10,100,1,60,0,a);
 auto* p1=new CPhase(20,0,1,60,0,b);
 auto* invalid=new CPhase(30,0,1,60,0,bad);
 CHECK(controller.Add_Phase(p0)==1);CHECK(controller.Add_Phase(p1)==1);CHECK(controller.Add_Phase(invalid)==1);
 CHECK(controller.Get_Phase(-1)==nullptr);CHECK(controller.Get_Phase(MAX_PHASE_NUMBER)==nullptr);
 std::string reason;
 // Geometric approaches alone are insufficient. Attach a lane, a turn and a usable exit.
 CHECK(controller.Get_External_Phase_Actions(0).empty());
 CHECK(!controller.Request_External_Phase(20,0,reason) && reason=="empty_phase");
 CLink outlet; Link_Array[3]=&outlet; G_Link_Number=4;
 CLane lanes[4]; int entry=0;
 for (int i=0;i<4;++i) Lane_Array[i][0]=&lanes[i];
 lanes[0].Phase=lanes[1].Phase=p0;
 lanes[2].Phase=p1;
 CCross_Lane paths[3]{};
 for (int i=0;i<3;++i) {
     roads[i].Next_Straight_Link=3;
     paths[i]={i,0,3,0,1};
     Cross_Lane_Array[0][i]=&paths[i];
 }
 CHECK(controller.Get_External_Phase_Actions(0).empty());
 lanes[3].Lane_Cell[0]=&entry;
 paths[2].Cell_Number=0;
 CHECK(!controller.Request_External_Phase(20,0,reason) && reason=="empty_phase");
 paths[2].Cell_Number=1;
 CHECK(controller.Get_External_Phase_Actions(0)==std::vector<int>({10,20}));
 CHECK(!controller.Request_External_Phase(30,0,reason));
 CHECK(!controller.Get_External_Signal_State(0).enabled);
 CHECK(controller.Request_External_Phase(20,0,reason));
 CHECK(controller.Get_External_Signal_State(0).stage=="initial_hold");
 CHECK(!controller.Request_External_Phase(10,1,reason));
 for(simu_time=0;simu_time<5;++simu_time){CHECK(p0->Get_Current_Color()=='G');CHECK(p1->Get_Current_Color()=='R');}
 for(simu_time=5;simu_time<8;++simu_time){CHECK(p0->Get_Current_Color()=='Y');CHECK(p1->Get_Current_Color()=='R');CHECK(controller.Get_External_Signal_State(simu_time).stage=="yellow");}
 for(simu_time=8;simu_time<10;++simu_time){CHECK(p0->Get_Current_Color()=='R');CHECK(p1->Get_Current_Color()=='R');}
 simu_time=10;CHECK(p1->Get_Current_Color()=='G');CHECK(p0->Get_Current_Color()=='R');
 CHECK(controller.Get_External_Signal_State(10).current_phase==20);
 CHECK(controller.Get_External_Signal_State(10).earliest_switch_time==15);
 CHECK(!controller.Request_External_Phase(10,10,reason));CHECK(reason=="minimum_green_not_elapsed");
 CHECK(controller.Request_External_Phase(20,10,reason));CHECK(controller.Get_External_Signal_State(10).earliest_switch_time==15);
 auto actions=controller.Get_External_Phase_Actions(10);CHECK(actions.size()==1 && actions[0]==20);
 // Legacy no-control mode must not override external signals.
 Current_Control_Type='N';CHECK(p0->Get_Phase_LCT().Light_Color=='R');CHECK(p1->Get_Phase_LCT().Light_Color=='G');
 simu_time=15;CHECK(controller.Request_External_Phase(10,15,reason));
 for(simu_time=15;simu_time<18;++simu_time){CHECK(p1->Get_Current_Color()=='Y');CHECK(p0->Get_Current_Color()=='R');}
 for(simu_time=18;simu_time<20;++simu_time){CHECK(p1->Get_Current_Color()=='R');CHECK(p0->Get_Current_Color()=='R');}
 simu_time=20;CHECK(p0->Get_Current_Color()=='G');CHECK(p1->Get_Current_Color()=='R');
 CHECK(controller.Get_External_Signal_State(20).current_phase==10);
 // Actual crossing occupancy extends clearance; green starts only after a clear-tick snapshot.
 simu_time=25;CHECK(controller.Request_External_Phase(20,25,reason));
 CVeh occupant;occupant.is_in_cross=true;occupant.cross_id=0;g_all_vehs.push_back({true,&occupant});
 simu_time=30;CHECK(p0->Get_Current_Color()=='R');CHECK(p1->Get_Current_Color()=='R');
 CHECK(controller.Get_External_Signal_State(30).stage=="all_red");CHECK(controller.Get_External_Signal_State(30).earliest_switch_time==-1);
 // The reference point is outside, but the coach tail still occupies the conflict zone.
 occupant.is_in_cross=false;occupant.cross_id=-1;occupant.tail_cross=0;
 simu_time=31;CHECK(p1->Get_Current_Color()=='R');
 CHECK(controller.Get_External_Signal_State(31).stage=="all_red");
 simu_time=32;CHECK(p1->Get_Current_Color()=='R');g_all_vehs.clear();CHECK(p1->Get_Current_Color()=='R');
 simu_time=33;CHECK(p1->Get_Current_Color()=='G');CHECK(controller.Get_External_Signal_State(33).earliest_switch_time==38);
 CHECK(!controller.Request_External_Phase(10,34,reason));CHECK(reason=="minimum_green_not_elapsed");
 CPhase empty;CHECK(empty.Get_Current_Color()=='R');CHECK(empty.Get_Phase_LCT().Light_Color=='R');
 SafeSignalControl overflow;CHECK(!overflow.request(0,INT_MAX,0,0,reason));
 delete p0;delete p1;delete invalid;
 std::cout<<"Signal control regression passed: actual Controller/Phase, min-green, yellow, all-red, phase IDs, unsupported conflicts, N-mode override\n";
}
