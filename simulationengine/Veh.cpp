#include "pch.h"
#include "Veh.h"
#include "CoachTrial.h"
#include "Mobil.h"
#include "Cell.h"
//#include "traffic.h"
#include "Global.h"
#include "Setting.h"
#include <math.h>
#include "CarFollowingModels.h"
#include "RestrictedFormula.h"
#include "EngineOut.h"

// 插件相关
#include "Plugin.h"
#include "PluginTakeOver.h"


CVeh::CVeh(int Veh_ID, int Veh_Type, int Start_Cell_ID, int Start_Link_ID, int End_Link_ID, Struct_Shortest_Path* Shortest_Route_Path)
{
	this->Veh_ID = Veh_ID;
	this->Start_Link_ID = Start_Link_ID;
	this->End_Link_ID = End_Link_ID;

	/*
	for (int j = 0; j < MAX_ROUTE_LENGTH; j++)
		if (Shortest_Route_Path->Shortest_Path[j] != -1)
			Current_Route_Array[j] = Shortest_Route_Path->Shortest_Path[j];
	*/

	// modify 2024.1.22 -1也要赋值 后面的逻辑会判断-1
	for (int j = 0; j < MAX_ROUTE_LENGTH; j++)
		Current_Route_Array[j] = Shortest_Route_Path->Shortest_Path[j];

	if (Shortest_Route_Path->Shortest_Path_Type != 0) printf("Veh(): Shortest_Path_Type error");
	Current_Route_Dist = Shortest_Route_Path->Shortest_Path_Dist;
	
	Clear_Dest_Lane_Array();// add 2024.1.22 先初始化
	Current_Link_Index = 0;
	Set_Dest_Lane(Start_Link_ID);

	Veh_State = 0;
	Driver_Type = Get_Random_Number(0, 2);
	this->Veh_Type = Veh_Type;
	//2022 add afh123
	Rely_param = ((double)rand() / (RAND_MAX));

	Max_Speed_Percent = Set_Max_Speed_Percent();     //Set_Max_Speed() must exist prior to Set_Init_Speed()
	Set_On_Link_Max_Speed(Start_Link_ID);
	Cur_Spd = Set_Init_Speed(Start_Cell_ID);

	Last_Spd = Cur_Spd;

	Cell_Loc = Start_Cell_ID;
	Last_Cell_Loc = Start_Cell_ID;

	Link_Loc = Start_Link_ID;
	Lane_Loc = -1;

	Receive_Guidance = -1;
	Detected_Flag = -1;
	Cross_Move_Check_Time = -1;
	Waiting_Time = 0;
	Dest_Lane_Number = -1;
	Simutime_Passing_Detector_Middle = -1;
	Re_Route_Flag = false;
	Set_Veh_Color();
	//	Freshman=true;

	is_in_cross = false;
	cross_id = -1;
	cross_lane_id = -1;
	cross_cell_id = -1;
}


CVeh::~CVeh()
{
}

char Get_Rand_Color()
{
	//set color by random
	int Ran = Get_Random_Number(0, 3);
	if (Ran == 0)
		return 'R';
	if (Ran == 1)
		return 'K';
	if (Ran == 2)
		return 'G';
	if (Ran == 3)
		return 'B';

	return 'O';
}

void  CVeh::Set_Veh_Color()
{
	//use uniform color
	//this->Veh_Color = Get_Rand_Color();
	this->Veh_Color = 'R';
	// switch (Veh_Type)
	// {
	// case 0:
		// this->Veh_Color='G';
		// break;
	// case 1:
		// this->Veh_Color='B';
		// break;
	// case 2:
		// this->Veh_Color='K';
		// break;
	// }
}

void CVeh::Set_Dest_Lane(int Link_ID)
{
	// On the destination road every lane can reach the terminal destination.
	if (Link_ID == End_Link_ID) {
		Clear_Dest_Lane_Array();
		for (int lane = 0; lane < Link_Array[Link_ID]->Lane_Number; ++lane) Dest_Lane[lane] = lane;
		return;
	}

	int i, j;
	j = 0;
	int Next_Link = -1;
	if (Current_Link_Index < MAX_ROUTE_LENGTH - 2)
	{
		Next_Link = Current_Route_Array[Current_Link_Index + 1];
	}
	else
	{
		printf("Error---CVeh::Set_Dest_Lane()~~~1");
		return;
	}

	if (Next_Link < 0)
	{
		printf("Error---CVeh::Set_Dest_Lane()~~~2");
		return;
	}
	
	if (Link_Array[Link_ID]->Explicit_Approach)
	{
		for (int lane = 0; lane < Link_Array[Link_ID]->Lane_Number; ++lane)
			if (Allows_Explicit_Turn(Link_ID, lane, Next_Link)) Dest_Lane[j++] = lane;
		return;
	}
	for (i = 0; i < Link_Array[Link_ID]->Lane_Number; i++)
	{
		if (Lane_Array[Link_ID][i]->Left_Turn)
		{
			if (Link_Array[Link_ID]->Next_Left_Link == Next_Link
				|| Link_Array[Link_ID]->Next_RThree_Link == Next_Link
				|| Link_Array[Link_ID]->Next_RFour_Link == Next_Link
				|| Link_Array[Link_ID]->Next_UTurn_Link == Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
			}
		}
		else if (Lane_Array[Link_ID][i]->Straight_Turn)
		{
			if (Link_Array[Link_ID]->Next_Straight_Link == Next_Link
				|| Link_Array[Link_ID]->Next_RTwo_Link == Next_Link
				|| Link_Array[Link_ID]->Next_RThree_Link == Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
			}
		}
		else if (Lane_Array[Link_ID][i]->Right_Turn)
		{
			if (Link_Array[Link_ID]->Next_Right_Link == Next_Link
				|| Link_Array[Link_ID]->Next_ROne_Link == Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
			}
		}
		
	}


	int flag = 0;
	for (i = 0; i < Link_Array[Next_Link]->Lane_Number; i++)
	{
		if (Dest_Lane[i] != -1)
		{
			flag = 1;
			break;
		}
	}

	if (flag == 0) {
		printf("Dest lane can not be nothing");
	}

}

double CVeh::Set_Max_Speed_Percent()
{
	double percent = MAX_SPEED_PERCENT_1;
	switch (Veh_Type)
	{
	case 0:
		percent = MAX_SPEED_PERCENT_1;
		break;
	case 1:
		percent = MAX_SPEED_PERCENT_2;
		break;
	case 2:
		percent = MAX_SPEED_PERCENT_3;
		break;
	}
	return percent;

}

int CVeh::Set_Init_Speed(int Start_Cell_ID)
{
	int Init_Speed;

	if (Start_Cell_ID == 0)
		Init_Speed = this->Max_Speed;
	else
		Init_Speed = this->Max_Speed;

	return Init_Speed;
}

bool CVeh::MergeTailInCross(int cross) const
{
    return coach_trial.enabled && !is_in_cross && merge_tail_cross == cross &&
        Link_Loc == coach_trial.outlet && Lane_Loc == coach_trial.outlane &&
        Cell_Loc >= 0 && Cell_Loc * Meter_Per_Cell < BodyLengthM();
}

bool CVeh::RoadFootprintRoom(int link, int lane_id, int cell, double clearance) const
{
    const auto* lane = Lane_Array[link][lane_id];
    const int span = int(std::ceil((std::max(CoachLengthM, BodyLengthM()) + clearance)/Meter_Per_Cell));
    for (int i=std::max(0,cell-span); i<std::min(lane->Cell_Number,cell+span+1); ++i) {
        const auto* other = lane->Lane_Cell[i]->GetVehFromCell();
        if (!other || other==this) continue;
        const double leader_body = i>=cell ? other->BodyLengthM() : BodyLengthM();
        if (std::abs(i-cell)*Meter_Per_Cell < leader_body+clearance) return false;
    }
    return true;
}

// The two approaches can have distinct connector IDs but share one outlet.
// Reserve the conflict area even on the tick a leader leaves its connector.
bool CVeh::MergeConnectorOccupied() const
{
    for (int i=0; i<MAX_CROSS_LANE_NUMBER; ++i) {
        const auto* path = Cross_Lane_Array[coach_trial.cross][i];
        if (!path || path->End_Link_ID != coach_trial.outlet || path->End_Lane_ID != coach_trial.outlane) continue;
        for (int k=0; k<path->Cell_Number; ++k) {
            if (path->Cross_Lane_Cell[k]->IsVehInCell()) return true;
        }
    }
    return false;
}

// One step is one second. Reserve the distance consumed by the *next*
// movement and each subsequent braking step above the target speed.
// A clear connector moves one cross cell per step. A blocked one is a
// stop line. This forecast is read-only: only a refused move counts as wait.
double CVeh::MergeApproachSpeed(int link, int lane, int cell, double proposed) const
{
    const int remaining = Lane_Array[link][lane]->Cell_Number - 1 - cell;
    const double brake = 3.0 / Meter_Per_Cell;
    const double through = double(CELL_LENGTH_IN_CROSS) / Pixel_Per_Cell;
    if (proposed <= 0 || remaining > VEHICLE_LENGTH + proposed * (proposed / brake + 2)) return proposed;

    const bool occupied = !RoadFootprintRoom(coach_trial.outlet, coach_trial.outlane, 0)
                       || MergeConnectorOccupied();
    // Do not accelerate into a green that will end before the vehicle can
    // enter at connector speed. Keep the same stop buffer as the signal model.
    const auto phase = Lane_Array[link][Dest_Lane[0]]->Phase;
    bool stop = false;
    if (phase && !coach_trial.ProbeApproach(link)) {
        const auto signal = phase->Get_Phase_LCT();
        const double needed = remaining + (occupied ? through : 0.0);
        stop = signal.Light_Color != 'G' || (signal.Left_Time > 0 && needed >= signal.Left_Time * through);
    }
    // At the last cell, let the admission checks make the final decision.
    if (remaining == 0) return std::min(proposed, through);
    const double target = occupied || stop ? 0.0 : through;
    // Match the red-light car-following headway before the phase flips.
    // A one-second reserve also gives the following platoon time to react.
    const double available = stop ? std::max(0, remaining - VEHICLE_LENGTH) : double(remaining);
    double limit = std::min(proposed, available);
    while (limit > target) {
        double distance = stop ? limit : 0.0;
        for (double v=limit; v>target; v-=brake) distance += v;
        if (distance <= available) break;
        limit -= 1.0;
    }
    return std::min(proposed, std::max(target, limit));
}

bool CVeh::MergeOutletRoom(int link, int lane, int from_cross)
{
    if (!coach_trial.enabled || link != coach_trial.outlet || lane != coach_trial.outlane ||
        from_cross != coach_trial.cross) return true;
    if (RoadFootprintRoom(link,lane,0)) return true;
    ++merge_wait_steps;
    const auto* receiving = Lane_Array[link][lane];
    for (int i=0; i<std::min(receiving->Cell_Number,20); ++i) {
        const auto* leader = receiving->Lane_Cell[i]->GetVehFromCell();
        if (!leader || !leader->MergeTailInCross(from_cross)) continue;
        ++tail_block_steps;
        last_tail_leader = leader->Veh_ID;
        last_tail_block_step = simu_time;
        break;
    }
    return false;
}

void CVeh::Set_On_Link_Max_Speed(int Link_ID)
{
	this->Max_Speed = int(Link_Array[Link_ID]->Limited_Speed * this->Max_Speed_Percent);
    if (coach_trial.enabled && Veh_Type == 3)
        Max_Speed = std::min(Max_Speed, static_cast<int>((100.0/3.6)/Meter_Per_Cell));
}

void CVeh::Veh_On_Link(int Cross_id, int Link_ID, int Lane_ID, int Cell_ID)
{
	if (Link_ID < 0 || Link_ID >= MAX_LINK_NUMBER)
	{
		printf("Error---CVeh::Veh_On_Link()");
		return;
	}

    // A later lane in the traversal may encounter a car that already moved.
    if (last_lane_change == simu_time) return;
	bool Flag = Dest_Lane_or_Not(Lane_ID, Link_Array[Link_ID]->Lane_Number);

	//2021.12 动态路径规划
	const int reverse = Link_Array[Link_ID]->Next_UTurn_Link;
	if (Dynamic_Route_Flag == 1 && !(reverse >= 0 && Current_Link_Index + 1 < MAX_ROUTE_LENGTH &&
		Current_Route_Array[Current_Link_Index + 1] == reverse))
		Dynamic_Route(Link_ID, Lane_ID, Cell_ID);
	
	if (Flag) {
#ifdef OLDOUT
		printf("car %d on the dest lane\n", this->Veh_ID);
#endif // OLDOUT		
		Drive_on_Dest_Lane(Link_ID, Lane_ID, Cell_ID);
	}
	else {
#ifdef OLDOUT
		printf("car %d not on the dest lane\n", this->Veh_ID);
#endif // OLDOUT
		Drive_not_on_Dest_Lane(Link_ID, Lane_ID, Cell_ID);
	}
}

//if or not on destination lane
bool CVeh::Dest_Lane_or_Not(int Lane_ID, int Lane_Number)
{
	bool On_Dest_Lane = false;
	for (int i = 0;i < Lane_Number;i++)
	{
		if (Lane_ID == Dest_Lane[i])
			On_Dest_Lane = true;
	}
	return On_Dest_Lane;
}
bool CVeh::ApproachIsGreen(int link) const
{
	if (coach_trial.ProbeApproach(link)) return true;
	if (Link_Array[link]->Explicit_Approach) return Explicit_Signal_Color(link, simu_time) == 'G';
	const int dest = Dest_Lane[0];
	if (dest < 0 || dest >= Link_Array[link]->Lane_Number) return false;
	auto* phase = Lane_Array[link][dest]->Phase;
	return !phase || phase->Get_Phase_LCT().Light_Color == 'G';
}

void CVeh::Drive_on_Dest_Lane(int Link_ID, int Lane_ID, int Cell_ID)
{
	double Big_Number = 2000000.0;
	int Cur_FrontVeh_Loc = int(Big_Number);
	double Cur_FrontVeh_Spd = Big_Number;
	int Cur_Location = 0;
	double Cur_Speed;
	int Last_FrontVeh_Loc = int(Big_Number);
	double Last_FrontVeh_Spd = 0;

	CVeh* Front_pVeh = NULL;
	Front_pVeh = Get_Front_Veh_on_Link(Link_ID, Lane_ID, Cell_ID, Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1);

	if (Front_pVeh != NULL)
	{
		Cur_FrontVeh_Loc = Front_pVeh->Cell_Loc;
		Cur_FrontVeh_Spd = Front_pVeh->Cur_Spd;

		Last_FrontVeh_Loc = Front_pVeh->Last_Cell_Loc;
        if (coach_trial.enabled) {
            const int padding = static_cast<int>(std::ceil((Front_pVeh->BodyLengthM() + 2.5 - VEHICLE_LENGTH)/Meter_Per_Cell));
            Cur_FrontVeh_Loc -= padding;
            Last_FrontVeh_Loc -= padding;
        }
		Last_FrontVeh_Spd = Front_pVeh->Last_Spd;
	}
	else //there is no ahead veh
	{
		if (!ApproachIsGreen(Link_ID))     // Conservatively stop for yellow, red or unknown signals.
		{
			Cur_FrontVeh_Loc = Lane_Array[Link_ID][Lane_ID]->Cell_Number;      //suppose the front veh is at the end of the link, Note the last Cell ID is (Cell_Number-1).
			Cur_FrontVeh_Spd = 0;

			Last_FrontVeh_Loc = Lane_Array[Link_ID][Lane_ID]->Cell_Number;      //suppose the front veh is at the end of the link, Note the last Cell ID is (Cell_Number-1).
			Last_FrontVeh_Spd = 0;
		}
		else  //able to access intersection.
		{
			//suppose the loc and spd is very big, so that the veh can gradually slow down
			Cur_FrontVeh_Loc = int(Big_Number);
			Cur_FrontVeh_Spd = Big_Number;

			Last_FrontVeh_Loc = int(Big_Number);
			Last_FrontVeh_Spd = Big_Number;
		}
	}

	if ((SimPlugin::GetPluginTakeOverState()) && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing)))
	{
		SimPlugin::TakeOverCarFollowing(Cell_ID, this->Cur_Spd, Last_FrontVeh_Loc, Last_FrontVeh_Spd, this->Max_Speed, 
			Cur_Location, Cur_Speed);
	}
	else
	{
		Cur_Speed = Get_Cur_Speed(Cell_ID, Car_Following_Model_Type != 'G' ? Cur_Spd : int(Cur_Spd), Last_FrontVeh_Loc, Last_FrontVeh_Spd, this->Max_Speed);
		if (coach_trial.enabled && Veh_Type == 3)
            Cur_Speed = std::min(Cur_Speed, this->Cur_Spd + 2.0/Meter_Per_Cell);
		Cur_Location = Get_Cur_Location(Cell_ID, Cur_Speed, Last_FrontVeh_Loc, this->Max_Speed);
	}

	//std::cout <<  std::endl;
	//std::cout << Veh_ID << "-" << Cur_FrontVeh_Loc << "-" << Cur_Location << std::endl;
	//prevent from crashing
    if (coach_trial.enabled && (Link_ID == coach_trial.main || Link_ID == coach_trial.ramp)) {
        double safe = MergeApproachSpeed(Link_ID, Lane_ID, Cell_ID, Cur_Speed);
        if (Front_pVeh) {
            const double room = Cur_FrontVeh_Loc - Cell_ID - VEHICLE_LENGTH;
            safe = std::min(safe, std::max(0.0, room));
        }
        if (safe < Cur_Speed) {
            Cur_Speed = safe;
            Cur_Location = Cell_ID + RoadAdvance(safe);
        }
    }

	if (Cur_Location >= Cur_FrontVeh_Loc)
	{
		Cur_Location = Cur_FrontVeh_Loc - 1;
		Cur_Speed = 0;
	}

    if (Change_Lane_Model_Type != 'A' &&
        TryMobil(Link_ID, Lane_ID, Cell_ID, Cur_Location, Cur_Speed, false)) return;

	if (Leave_Net_Or_Not(Link_ID, Lane_ID, Cell_ID, Cur_Location))    //finish the trip: leave the network or arrive destination
		return;

	if (Able_To_Enter_Cross(Link_ID, Lane_ID, Cell_ID, Cur_Location))
	{
		int Cross_ID = Link_Array[Link_ID]->End_Object->Object_ID;
		int Cross_Lane_ID = Choose_Cross_Lane(Cross_ID, Link_ID, Lane_ID);
		if (Cross_Lane_ID >= 0 && Have_Space_Next_Link(Cross_ID, Cross_Lane_ID))
		{
			Enter_Cross(Link_ID, Lane_ID, Cell_ID, Cross_Lane_ID);
			return;
		}
		else
		{
			Cur_Speed = 0;
			Cur_Location = Cell_ID;
		}
	}

	Veh_Run_on_Link(Link_ID, Lane_ID, Cell_ID, Link_ID, Lane_ID, Cur_Location, Cur_Speed,1);
}

void CVeh::Drive_not_on_Dest_Lane(int Link_ID, int Lane_ID, int Cell_ID)
{
	/*
	MAX    			 a   Cell_ID   b
	-------------------------------------------
   | No Merging |************|
	-------------------------------------------
	*/

	int a = Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1 - (PROHIBIT_CHANGE_LANE_DISTANCE / Meter_Per_Cell);
	int b = Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1 - (LONG_TIME_WAIT_REGION / Meter_Per_Cell);
	if (Cell_ID >= b && Cell_ID < a)
	{
		if (this->Cur_Spd == 0)
		{
			this->Waiting_Time++;
		}
		else
		{
			this->Waiting_Time = 0;
		}
		if (this->Waiting_Time > MAX_WAITING_TIME &&
			!(Link_Array[Link_ID]->Next_UTurn_Link >= 0 && Current_Link_Index + 1 < MAX_ROUTE_LENGTH &&
			  Current_Route_Array[Current_Link_Index + 1] == Link_Array[Link_ID]->Next_UTurn_Link))
		{
			After_Long_Time_Waiting(Link_ID, Lane_ID);
			this->Waiting_Time = 0;
			return;
		}
	}
	
	//////////////////////////////////////////////////////////
	CVeh* Front_pVeh = NULL;
	int Cur_FrontVeh_Loc;
	double Cur_FrontVeh_Spd;
	int Cur_Location;
	double Cur_Speed;
	int Wait_Cell_ID;
	int Last_FrontVeh_Loc;
	double Last_FrontVeh_Spd;

	Wait_Cell_ID = Get_Wait_Cell_ID(Link_ID, Lane_ID);
	Front_pVeh = Get_Front_Veh_on_Link(Link_ID, Lane_ID, Cell_ID, Wait_Cell_ID);

	if (Front_pVeh != NULL)
	{
		Cur_FrontVeh_Loc = Front_pVeh->Cell_Loc;
		Cur_FrontVeh_Spd = Front_pVeh->Cur_Spd;

		Last_FrontVeh_Loc = Front_pVeh->Last_Cell_Loc;
        if (coach_trial.enabled) {
            const int padding = static_cast<int>(std::ceil((Front_pVeh->BodyLengthM() + 2.5 - VEHICLE_LENGTH)/Meter_Per_Cell));
            Cur_FrontVeh_Loc -= padding;
            Last_FrontVeh_Loc -= padding;
        }
		Last_FrontVeh_Spd = Front_pVeh->Last_Spd;
	}
	else
	{
		Cur_FrontVeh_Loc = Wait_Cell_ID;
		Cur_FrontVeh_Spd = 0;

		Last_FrontVeh_Loc = Wait_Cell_ID;
		Last_FrontVeh_Spd = 0;
	}


	if ((SimPlugin::GetPluginTakeOverState()) && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing)))
	{
		SimPlugin::TakeOverCarFollowing(Cell_ID, this->Cur_Spd, Last_FrontVeh_Loc, Last_FrontVeh_Spd, this->Max_Speed,
			Cur_Location, Cur_Speed);
	}
	else
	{
		Cur_Speed = Get_Cur_Speed(Cell_ID, Car_Following_Model_Type != 'G' ? Cur_Spd : int(Cur_Spd), Last_FrontVeh_Loc, Last_FrontVeh_Spd, this->Max_Speed);
		if (coach_trial.enabled && Veh_Type == 3)
            Cur_Speed = std::min(Cur_Speed, this->Cur_Spd + 2.0/Meter_Per_Cell);
		Cur_Location = Get_Cur_Location(Cell_ID, Cur_Speed, Last_FrontVeh_Loc, this->Max_Speed);
	}

	////////////////
	//prevent from crashing
	if (Cur_Location >= Wait_Cell_ID)
		Cur_Location = (std::max)(Cell_ID, Wait_Cell_ID - 1);
	if (Cell_ID >= Wait_Cell_ID - 1) Cur_Speed = 0;

	if (Front_pVeh != NULL)
		if (Cur_Location >= Front_pVeh->Cell_Loc)
			Cur_Location = Front_pVeh->Cell_Loc -  1;

	int Merged_or_Not = -1;
	// 	if(true==Begin_Merge_At_Some_Location())
    if (Change_Lane_Model_Type != 'A') {
        if (TryMobil(Link_ID, Lane_ID, Cell_ID, Cur_Location, Cur_Speed, true)) return;
    } else {
        Merged_or_Not = Change_Lane(Link_ID, Lane_ID, Cell_ID, Cur_Location, Cur_Speed);
    }

	if (Merged_or_Not == 1)
		return;

	Veh_Run_on_Link(Link_ID, Lane_ID, Cell_ID, Link_ID, Lane_ID, Cur_Location, Cur_Speed,1);

}

//动态路径规划
//add 2022 
void CVeh::Dynamic_Route(int Link_ID, int Lane_ID, int Cell_ID) {
	if (Link_Array[Link_ID]->End_Object->Object_Type != 'C')return;
	if (Cell_ID >= max(Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1 - (RE_ROUTE_LOCATION / Meter_Per_Cell), Lane_Array[Link_ID][Lane_ID]->Cell_Number / 2) && !Re_Route_Flag)
	{
		Re_Route_Flag = true;
		//std::cout << "Veh_ID:" << Veh_ID << "ReRoute in link" << Link_ID << std::endl;		
		double Left_Travel_Time = 0;
		double Straight_Travel_Time = 0;
		double Right_Travel_Time = 0;
		int Next_Cross_Id = -1;
		Struct_Shortest_Path* spi = nullptr;
		for (int i = 0; i < MAX_CROSS_NUMBER; i++) {
			if (Link_Array[Link_ID]->End_Object->Object_ID == Cross_Array[i]->Object_ID) {
				Next_Cross_Id = i;
				break;
			}
		}
		if (Next_Cross_Id == -1) printf("class veh dynamic route:can not find next cross");
		int temp_L = 0, temp_S = 0, temp_R = 0;
		// 十字路口
		if (0 == Cross_Array[Next_Cross_Id]->Cross_type) {
			Left_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Left_Link);
			Straight_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Straight_Link);
			Right_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Right_Link);
			if (Left_Travel_Time != 0) {
				temp_L = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link];
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = Left_Travel_Time;
			}
			if (Straight_Travel_Time != 0) {
				temp_S = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link];
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = Straight_Travel_Time;
			}
			if (Right_Travel_Time != 0) {
				temp_R = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link];
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = Right_Travel_Time;
			}
			//最短路径算法
			spi = Shortest_Path('R', Link_ID, End_Link_ID, Link_Travel_Time_Array);

			if (Left_Travel_Time != 0) {
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = temp_L;
			}
			if (Straight_Travel_Time != 0) {
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = temp_S;
			}
			if (Right_Travel_Time != 0) {
				Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = temp_R;
			}
		}
		else if (1 == Cross_Array[Next_Cross_Id]->Cross_type) { //T字路口

			if (Link_Array[Link_ID]->Next_Left_Link == -1) {
				Straight_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Straight_Link);
				Right_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Right_Link);
				if (Straight_Travel_Time != 0) {
					temp_S = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = Straight_Travel_Time;
				}
				if (Right_Travel_Time != 0) {
					temp_R = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = Right_Travel_Time;
				}
				//最短路径算法
				spi = Shortest_Path('R', Link_ID, End_Link_ID, Link_Travel_Time_Array);

				if (Straight_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = temp_S;
				}
				if (Right_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = temp_R;
				}
			}
			else if (Link_Array[Link_ID]->Next_Straight_Link == -1) {
				Left_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Left_Link);
				Right_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Right_Link);
				if (Left_Travel_Time != 0) {
					temp_L = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = Left_Travel_Time;
				}
				if (Right_Travel_Time != 0) {
					temp_R = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = Right_Travel_Time;
				}
				//最短路径算法
				spi = Shortest_Path('R', Link_ID, End_Link_ID, Link_Travel_Time_Array);

				if (Left_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = temp_L;
				}
				if (Right_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Right_Link] = temp_R;
				}
			}
			else if (Link_Array[Link_ID]->Next_Right_Link == -1) {
				Left_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Left_Link);
				Straight_Travel_Time = Get_Link_Travel_Time(Link_Array[Link_ID]->Next_Straight_Link);
				if (Left_Travel_Time != 0) {
					temp_L = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = Left_Travel_Time;
				}
				if (Straight_Travel_Time != 0) {
					temp_S = Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link];
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = Straight_Travel_Time;
				}
				//最短路径算法
				spi = Shortest_Path('R', Link_ID, End_Link_ID, Link_Travel_Time_Array);

				if (Left_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Left_Link] = temp_L;
				}
				if (Straight_Travel_Time != 0) {
					Link_Travel_Time_Array[Link_Array[Link_ID]->Next_Straight_Link] = temp_S;
				}
			}
			else {
				printf("dynamic route:T路口error");
			}
		}
		else {//环形路口适配待补充
			printf("dynamic route:环形路口适配待补充");
		}


		//依据原路径和新路径的差值比随机决定是否切换新路径
		if (nullptr == spi) { printf("dynamic route: spi = null"); return; }
		//std::cout << Veh_ID << " in " << Link_ID << "atpoint!" << std::endl;
		if (Current_Route_Dist == 0|| spi->Shortest_Path_Dist==0||Current_Route_Dist / Cur_Spd <= spi->Shortest_Path_Dist) {
			return;
		}
		int Expect_Spd = Max_Speed / 2;
		double Re_Route_percent = spi->Shortest_Path_Dist / ceil(Current_Route_Dist / Expect_Spd);
		if (Rely_param > Re_Route_percent) {
			//std::cout <<Veh_ID<<" in "<<Link_ID << "reroute!" << std::endl;	
			Re_Route_Number++;
			if (Last_Route_Link(spi))
			{	
				for (int i = 0; i < MAX_ROUTE_LENGTH - i - 1; i++)
					Current_Route_Array[Current_Link_Index + i] = spi->Shortest_Path[i];
				Current_Route_Dist = spi->Shortest_Path_Type == 0 ? spi->Shortest_Path_Dist : spi->Shortest_Path_Dist / Expect_Spd;
			}
			Clear_Dest_Lane_Array();
			Set_Dest_Lane(Link_ID);
		}
	}
}

void CVeh::Set_Time_Array(int* Time_Array)
{
	for (int i = 0; i < G_Link_Number; i++) {
		Link_Travel_Time_Array[i] = Time_Array[i];
	}
}

CVeh* CVeh::Get_Front_Veh_on_Link(int Link_ID, int Lane_ID, int Cell_ID, int Last_Cell_ID)
{
	int i;
	for (i = Cell_ID + 1;i <= Last_Cell_ID;i++)
		if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[i]->IsVehInCell())
			return Lane_Array[Link_ID][Lane_ID]->Lane_Cell[i]->GetVehFromCell();

	return NULL;
}

double CVeh::Get_Cur_Speed(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed)
{
	double Cur_Speed = -1;
	switch (Car_Moving_Model_Type)
	{
	case 'A':
		Cur_Speed = (double)Speed_From_VDR(Veh_Loc, (int)Veh_Spd, FrontVeh_Loc, (int)Max_Speed);
		break;
	case 'F':
		switch (Car_Following_Model_Type)
		{
		case 'G':
			Cur_Speed = Speed_From_Gipps(Veh_Loc, Veh_Spd, FrontVeh_Loc, FrontVeh_Spd, Max_Speed,
                coach_trial.enabled && Veh_Type == 3 ? 2.0 : 1.7,
                coach_trial.enabled && Veh_Type == 3 ? 4.0 : 3.0);
			break;
        case 'X': {
            const double gap = (std::max)(0.0, double(FrontVeh_Loc) - Veh_Loc - VEHICLE_LENGTH);
            const double fallback = Speed_From_Gipps(Veh_Loc,Veh_Spd,FrontVeh_Loc,FrontVeh_Spd,Max_Speed);
            const double requested = custom_following({Veh_Spd,gap,FrontVeh_Spd,Max_Speed}, fallback);
            Cur_Speed = (std::clamp)(requested, 0.0, (std::max)(0.0,(std::min)(gap,Max_Speed)));
            break;
        }
        case 'D':
            Cur_Speed = Speed_From_Standard_IDM(Veh_Loc, Veh_Spd, FrontVeh_Loc, FrontVeh_Spd, Max_Speed);
            break;
			/*case 'N':
				Cur_Speed = Speed_From_Newell(FrontVeh_Spd, Max_Speed);
				break;*/
		}
		break;
	}
	return Cur_Speed;
}
int CVeh::RoadAdvance(double speed) const
{
	// A one-second step. Tolerate roundoff at integer boundaries (e.g. ten 0.1 steps).
	return static_cast<int>(std::floor(road_remainder + speed + 1e-10));
}

int CVeh::Get_Cur_Location(int Cur_Loc, double Cur_Spd, int FrontVeh_Loc, double Max_Speed)
{
	int Cur_Location = -1;
	int FrontVehLoc = FrontVeh_Loc;
	double MaxSpeed = Max_Speed;
	switch (Car_Moving_Model_Type)
	{
	case 'A':
		Cur_Location = Location_From_VDR(Cur_Loc, (int)Cur_Spd);
		break;
	case 'F':
		switch (Car_Following_Model_Type)
		{
		case 'X':
		case 'G':
		case 'D':
			Cur_Location = Cur_Loc + RoadAdvance(Cur_Spd);
			break;
		case 'N':
			Cur_Location = Location_From_Newell(Cur_Loc, FrontVehLoc, MaxSpeed);
			break;
		}
		break;
	}
	return Cur_Location;
}

int CVeh::ExitCell(int link, int lane) const
{
	const auto* destination = Link_Array[link]->Dest;
	if (link != End_Link_ID || !destination) return -1;
	return (std::min)(destination->Located_Cell_ID, Lane_Array[link][lane]->Cell_Number - 1);
}

bool CVeh::Leave_Net_Or_Not(int Link_ID, int Lane_ID, int Start_Cell_ID, int End_Cell_ID)
{
    const int exit_cell = ExitCell(Link_ID, Lane_ID);
    if (exit_cell < 0) return false;
    if (Start_Cell_ID <= exit_cell && exit_cell <= End_Cell_ID)
	{
		CVeh* p;

		extern int Out_Veh_Number;
        if (Lane_Array[Link_ID][Lane_ID]->Lane_Cell[Start_Cell_ID]->GetVehFromCell() != this) return false;
		p = Delete_Current_Link_Cell_Veh(Link_ID, Lane_ID, Start_Cell_ID);	//pay attention to recording
		//离开路网 删除全局中的车辆信息 并删除自身
		int id = p->Veh_ID;
		for (auto& veh : g_all_vehs)
		{
			if (veh.veh_id == id) {
				veh.is_in_network = false;
				veh.p_veh = NULL;
				break;
			}
		}

		p = NULL;

		extern std::mutex out_vehicle_number;
		std::unique_lock<std::mutex> lck(out_vehicle_number);
		Out_Veh_Number++;
		lck.release()->unlock();

#ifdef _DEBUG
		if (DBTEST_SWITCH)
		{
			extern int simID;
			VehiclePersistantStruct vehDt{};
			vehDt.acceleration = this->Cur_Spd - this->Last_Spd;
			//vehDt.direction = 0;
			//vehDt.distanceOnRoad = this->Cell_Loc;
			//vehDt.laneID = Lane_ID;
			vehDt.roadID = Link_Array[Link_ID]->Road_Id;
			vehDt.simID = m_GSimID;
			vehDt.speed = this->Cur_Spd;
			vehDt.stepNum = simu_time;
			vehDt.vehicleID = this->Veh_ID;
			vehDt.xPosition = 0;
			vehDt.yPosition = 0;
			//vehDt.zPosition = 0.0;
			vehDt.inCrossFlag = 0;
			vehDt.correctFlag = 1;//means leave from network
			//ADO::getInstance()->vehicleInBuffer(vehDt);	//	mod 18.11.05:不写入数据库
			//TODO:输出暂时等待陈鹏飞
			vehicleOutFun(&vehDt);
			//ADO::getInstance()->vehicleOutFun(vehDt);	//add 18.11.05
		}
#endif
		delete this;//删除自身 防止内存泄露
		return true;
	}
	else
		return false;
}

bool CVeh::Able_To_Enter_Cross(int Link_ID, int Lane_ID, int Cell_ID, int Supposed_End_Cell_ID)
{
	int Next_Link = Current_Route_Array[Current_Link_Index + 1];

	if (Next_Link < 0)	  // last link, don't need anything about intersection
		return false;

	return ApproachIsGreen(Link_ID) && Supposed_End_Cell_ID >= Lane_Array[Link_ID][Lane_ID]->Cell_Number;
}

int CVeh::Choose_Cross_Lane(int Cross_ID, int Current_Link_ID, int Current_Lane_ID)
{
    if (coach_trial.enabled && Cross_ID==coach_trial.cross &&
        (Current_Link_ID==coach_trial.main || Current_Link_ID==coach_trial.ramp)) {
        for (int i=0; i<MAX_CROSS_LANE_NUMBER; ++i) {
            const auto* line=Cross_Lane_Array[Cross_ID][i];
            if (line && line->Start_Link_ID==Current_Link_ID && line->Start_Lane_ID==Current_Lane_ID &&
                line->End_Link_ID==coach_trial.outlet && line->End_Lane_ID==coach_trial.outlane) return i;
        }
        return -1;
    }
	//first, turning direction
	//through
	//right turning, left turning
		//start lane id
		//end lane id
	int i;
	int Turn_Direction = -1;
	int Cross_Line_End_ID;
	int Cross_Lane_ID = -1;
	int Next_Link_ID = -1;

	if (Current_Link_Index + 1 >= MAX_ROUTE_LENGTH) return -1;
	Next_Link_ID = Current_Route_Array[Current_Link_Index + 1];
	if (Next_Link_ID < 0 || Next_Link_ID >= G_Link_Number || !Link_Array[Next_Link_ID]) return -1;
	if (Link_Array[Current_Link_ID]->Explicit_Approach)
	{
		const int after = Current_Route_Array[Current_Link_Index + 2];
		int best = -1, distance = MAX_LANE_NUMBER;
		for (int i = 0; i < Cross_Array[Cross_ID]->Cross_Lane_Number; ++i)
		{
			const auto* lane = Cross_Lane_Array[Cross_ID][i];
			if (lane->Start_Link_ID != Current_Link_ID || lane->Start_Lane_ID != Current_Lane_ID ||
				lane->End_Link_ID != Next_Link_ID) continue;
			if (after >= 0 && Link_Array[Next_Link_ID]->Explicit_Approach &&
				!Allows_Explicit_Turn(Next_Link_ID, lane->End_Lane_ID, after)) continue;
			const int difference = std::abs(lane->End_Lane_ID - Current_Lane_ID);
			if (difference < distance && Have_Space_In_Target_Lane(Next_Link_ID, lane->End_Lane_ID, 0))
			{
				best = i;
				distance = difference;
			}
		}
		return best;
	}
	Turn_Direction = Get_Turn_Direction(Current_Link_ID, Next_Link_ID);

	if (Turn_Direction == 1 || Link_Array[Current_Link_ID]->Next_UTurn_Link == Next_Link_ID)
	{
		for (i = 0; i < MAX_CROSS_LANE_NUMBER; i++)
			if (Cross_Lane_Array[Cross_ID][i] != NULL)
				if (Cross_Lane_Array[Cross_ID][i]->Start_Link_ID == Current_Link_ID && Cross_Lane_Array[Cross_ID][i]->Start_Lane_ID == Current_Lane_ID)  //this lane is connected with the lane in crossing
					if (Cross_Lane_Array[Cross_ID][i]->End_Link_ID == Next_Link_ID)
					{
						Cross_Lane_ID = Cross_Lane_Array[Cross_ID][i]->Cross_Lane_ID;
						break;
					}
	}
	else
	{
		if (Turn_Direction == 3)   // roundabout fourth exit
		{
			Cross_Line_End_ID = Link_Array[Next_Link_ID]->Lane_Number - 1;     //the far right lane
		}
		else
		{
			//choose a loading lane randomly, when Turn_Direction == 0 or 2
			Cross_Line_End_ID = Get_Random_Number(0, Link_Array[Next_Link_ID]->Lane_Number - 1);
		}

		for (i = 0; i < MAX_CROSS_LANE_NUMBER; i++)
			if (Cross_Lane_Array[Cross_ID][i] != NULL)
				if (Cross_Lane_Array[Cross_ID][i]->Start_Link_ID == Current_Link_ID && Cross_Lane_Array[Cross_ID][i]->Start_Lane_ID == Current_Lane_ID)
					if (Cross_Lane_Array[Cross_ID][i]->End_Link_ID == Next_Link_ID && Cross_Lane_Array[Cross_ID][i]->End_Lane_ID == Cross_Line_End_ID)
					{
						Cross_Lane_ID = Cross_Lane_Array[Cross_ID][i]->Cross_Lane_ID;
						break;
					}
	}

	return Cross_Lane_ID;

}

bool CVeh::Have_Space_Next_Link(int Front_Cross_ID, int Front_Cross_Lane_ID)
{
    if (coach_trial.enabled && Front_Cross_ID == coach_trial.cross) {
        if (Front_Cross_Lane_ID < 0) return false;
        const auto* line = Cross_Lane_Array[Front_Cross_ID][Front_Cross_Lane_ID];
        if (!line) return false;
        if (line->End_Link_ID == coach_trial.outlet && line->End_Lane_ID == coach_trial.outlane) {
            if (!MergeOutletRoom(line->End_Link_ID, line->End_Lane_ID, Front_Cross_ID)) return false;
            if (MergeConnectorOccupied()) {
                ++merge_wait_steps;
                return false;
            }
            return true;
        }
    }
	if (Cross_Array[Front_Cross_ID]->Cross_type == EXPLICIT_MOVEMENT_CROSS)
	{
		const auto* connector = Cross_Lane_Array[Front_Cross_ID][Front_Cross_Lane_ID];
		if (Explicit_Signal_Color(connector->Start_Link_ID, simu_time) != 'G') return false;
		// Imported intersections yield to existing vehicles in any connector.
		for (int i = 0; i < Cross_Array[Front_Cross_ID]->Cross_Lane_Number; ++i)
		{
			const auto* lane = Cross_Lane_Array[Front_Cross_ID][i];
			for (int cell = 0; cell < lane->Cell_Number; ++cell)
				if (lane->Cross_Lane_Cell[cell]->IsVehInCell()) return false;
		}
		return Have_Space_In_Target_Lane(connector->End_Link_ID, connector->End_Lane_ID, 0);
	}
	const auto* movement = Cross_Lane_Array[Front_Cross_ID][Front_Cross_Lane_ID];
	if (Link_Array[movement->Start_Link_ID]->Next_UTurn_Link == movement->End_Link_ID &&
		!Have_Space_In_Target_Lane(movement->End_Link_ID, movement->End_Lane_ID, 0)) return false;
	if (!Yellow_Intersection)     //if donot use yellow intersection, vehs can enter the intersection directly.
		return true;

	int Cell_Number_To_Last_Veh = -1;
	int Next_Link_ID = -1;
	int Next_Lane_ID = -1;
	bool flag_end = false;
	bool flag_whole = false;
	CVeh* pVeh = NULL;
	extern int Entering_Boundry;
	extern int Checking_Region;

	Next_Link_ID = Cross_Lane_Array[Front_Cross_ID][Front_Cross_Lane_ID]->End_Link_ID;
	Next_Lane_ID = Cross_Lane_Array[Front_Cross_ID][Front_Cross_Lane_ID]->End_Lane_ID;

	int Veh_Number_In_Checking_Region = Get_Veh_Number_In_Checking_Region(Next_Link_ID, Next_Lane_ID, Checking_Region);
	if (Veh_Number_In_Checking_Region < Entering_Boundry)
		return true;
	else
		return false;
}

void CVeh::Enter_Cross(int Link_ID, int Lane_ID, int Cell_ID, int Cross_Lane_ID)
{
	int Cross_ID = Link_Array[Link_ID]->End_Object->Object_ID;
	int Next_Link_ID = Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->End_Link_ID;
	int Next_Lane_ID = Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->End_Lane_ID;

	if (Cross_Lane_Array[Cross_ID][Cross_Lane_ID] != NULL)
		if (Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cross_Lane_Cell[0] != NULL)   //there is cells in this lane
		{
			if (coach_trial.enabled && Cross_ID==coach_trial.cross) {
                const auto* lane = Cross_Lane_Array[Cross_ID][Cross_Lane_ID];
                const double pitch = double(CELL_LENGTH_IN_CROSS)*Meter_Per_Cell/Pixel_Per_Cell;
                for (int i=0; i<std::min(lane->Cell_Number,3); ++i) {
                    const auto* leader=lane->Cross_Lane_Cell[i]->GetVehFromCell();
                    if (leader && i*pitch < leader->BodyLengthM()+2.5) {
                        ++merge_wait_steps;
                        Cur_Spd=0;
                        return;
                    }
                }
            }
            if (Cross_Lane_Array[Cross_ID][Cross_Lane_ID]->Cross_Lane_Cell[0]->IsVehInCell()) //if there is a vehicle in the beginning of cross lane, then vehicle can be moved to cross lane, so wait in the end of the link lane
			{
				Cur_Spd = 0;
			}
			else
			{
				CVeh* p = NULL;
				p = Delete_Current_Link_Cell_Veh(Link_ID, Lane_ID, Cell_ID);
				Move_Veh_in_Cross(p, Cross_ID, Cross_Lane_ID, 0,0);   //move to Cell_ID = 0
				Veh_State = 1;
			}
		}
		else  //there should be a lane, but this lane is too short to generate a cell
		{
			Enter_Link(Link_ID, Lane_ID, Cell_ID, Next_Link_ID, Next_Lane_ID);
		}
}
bool CVeh::Veh_Run_on_Link(int Start_Link_ID, int Start_Lane_ID, int Start_Cell_ID, int End_Link_ID, int End_Lane_ID, int End_Cell_ID, double New_Speed, int Out_Put_Flag)
{
    if (Start_Link_ID == End_Link_ID && Start_Lane_ID == End_Lane_ID && End_Cell_ID < Start_Cell_ID) {
        End_Cell_ID = Start_Cell_ID;
        New_Speed = 0;
    }
    if (coach_trial.enabled) {
        const auto* dest = Lane_Array[End_Link_ID][End_Lane_ID];
        if (End_Cell_ID>=0 && End_Cell_ID<dest->Cell_Number && !RoadFootprintRoom(End_Link_ID,End_Lane_ID,End_Cell_ID)) {
            Update_Loc_And_Spd(this, 0.0);
            return false;
        }
    }
    if (!coach_trial.enabled && Start_Link_ID == End_Link_ID && Meter_Per_Cell > 0) {
        const int proposed = End_Cell_ID;
        const auto* lane = Lane_Array[End_Link_ID][End_Lane_ID];
        const bool changing = Start_Lane_ID != End_Lane_ID;
        if (changing && (End_Cell_ID < Start_Cell_ID || End_Cell_ID >= lane->Cell_Number)) return false;
        const int first = std::max(0, Start_Cell_ID - int(std::ceil(BodyLengthM()/Meter_Per_Cell)));
        const int last = std::min(lane->Cell_Number, std::max(Start_Cell_ID, End_Cell_ID) +
            int(std::ceil(std::max(CoachLengthM, BodyLengthM())/Meter_Per_Cell)) + 1);
        for (int i = first; i < last; ++i) {
            const auto* other = lane->Lane_Cell[i]->GetVehFromCell();
            if (!other || other == this) continue;
            if (i < Start_Cell_ID) {
                if (changing && (End_Cell_ID-i)*Meter_Per_Cell < BodyLengthM()) return false;
            } else {
                const int limit = i - int(std::ceil(other->BodyLengthM()/Meter_Per_Cell));
                if (changing && End_Cell_ID > limit) return false;
                End_Cell_ID = std::min(End_Cell_ID, limit);
            }
        }
        if (proposed >= Start_Cell_ID) End_Cell_ID = std::max(Start_Cell_ID, End_Cell_ID);
        if (changing || End_Cell_ID != proposed)
            New_Speed = End_Cell_ID - Start_Cell_ID;
    }
    auto* source = Lane_Array[Start_Link_ID][Start_Lane_ID]->Lane_Cell[Start_Cell_ID];
    if (source->GetVehFromCell() != this) return false;
    source->PutVehInCell(nullptr);
    if (!Move_Veh_on_Link(this, End_Link_ID, End_Lane_ID, End_Cell_ID)) {
        source->PutVehInCell(this);
        Update_Loc_And_Spd(this, 0.0);
        return false;
    }
    // Lane-change candidates are predictions. Consume the fraction once, only on commit.
    if (Start_Link_ID != End_Link_ID || Car_Moving_Model_Type != 'F')
        road_remainder = 0;
    else if (New_Speed > 0 && End_Cell_ID - Start_Cell_ID == RoadAdvance(New_Speed))
        road_remainder = (std::max)(0.0, road_remainder + New_Speed - (End_Cell_ID - Start_Cell_ID));
    Update_Loc_And_Spd(this, End_Link_ID, End_Lane_ID, End_Cell_ID, New_Speed, Out_Put_Flag);
    Last_Cell_Loc = Start_Cell_ID;
    return true;
}

void CVeh::After_Long_Time_Waiting(int Link_ID, int Lane_ID)
{
	int Next_Link_ID = -1;

	//do not consider one lane with two directions
	if (Lane_Array[Link_ID][Lane_ID]->Left_Turn) {
		if (-1 == Link_Array[Link_ID]->Next_Left_Link) {
			Next_Link_ID = Link_Array[Link_ID]->Next_RThree_Link;
		}
		else {
			Next_Link_ID = Link_Array[Link_ID]->Next_Left_Link;
		}
	}
	else if (Lane_Array[Link_ID][Lane_ID]->Straight_Turn) {
		if (-1 == Link_Array[Link_ID]->Next_Straight_Link) {
			Next_Link_ID = Link_Array[Link_ID]->Next_RTwo_Link;
		}
		else {
			Next_Link_ID = Link_Array[Link_ID]->Next_Straight_Link;
		}
	}
	else if (Lane_Array[Link_ID][Lane_ID]->Right_Turn) {
		if (-1 == Link_Array[Link_ID]->Next_Right_Link) {
			Next_Link_ID = Link_Array[Link_ID]->Next_ROne_Link;
		}
		else {
			Next_Link_ID = Link_Array[Link_ID]->Next_Right_Link;
		}
	}
	else
	{
		Next_Link_ID = Link_Array[Link_ID]->Next_RFour_Link;
	}
	if (Next_Link_ID < 0 || Next_Link_ID >= G_Link_Number || !Link_Array[Next_Link_ID]) return;
	if (Change_Route(Link_ID, Next_Link_ID))
	{
		Clear_Dest_Lane_Array();
		Set_Dest_Lane(Link_ID);
	}
}

int CVeh::Get_Wait_Cell_ID(int Link_ID, int Lane_ID)
{
	// 	int THE_ECL;
	//		THE_ECL =  ENFORCE_CHANGE_LINE + Link_Array[Link_ID]->The_OD->Located_Cell_ID;
	//		THE_ECL =  ENFORCE_CHANGE_LINE;
	// 	int Sum_Of_Front_Cell= Lane_Array[Link_ID][0]->Cell_Number - Cell_ID;
	int THE_FCLD;
	int Wait_Cell_ID = 0;
	int Line_Amount_Between_Dest;
	Line_Amount_Between_Dest = Get_Lane_Number_to_Dest_Lane(Lane_ID);
	if (Line_Amount_Between_Dest != 0)
		Wait_Cell_ID = 0;

	if (Link_ID == End_Link_ID) {
#ifdef OLDOUT
		printf("Link_ID == End_Link_ID, Link_ID = %d, End_Link_ID = %d\n", Link_ID, End_Link_ID);
#endif // OLDOUT
		THE_FCLD = PROHIBIT_CHANGE_LANE_DISTANCE + Link_Array[Link_ID]->Dest->Located_Cell_ID;
	}
	else {
#ifdef OLDOUT
		printf("Link_ID != End_Link_ID\n");
#endif // OLDOUT
		THE_FCLD = PROHIBIT_CHANGE_LANE_DISTANCE;
	}
#ifdef OLDOUT
	printf("Veh.cpp  886 Wait_Cell_ID = %d\n", Wait_Cell_ID);
	printf("Veh.cpp  888 THE_FCLD = %d\n", THE_FCLD);
#endif // OLDOUT

	//no veh can pass Wait_Cell_IDprintf("Veh.cpp  743 Link_ID = %d, Lane_ID = %d, Cell_Number = %d\n", Link_ID, Lane_ID, Lane_Array[Link_ID][Lane_ID]->Cell_Number);
	Wait_Cell_ID = Lane_Array[Link_ID][Lane_ID]->Cell_Number - 1 - THE_FCLD - Line_Amount_Between_Dest;
#ifdef OLDOUT
	printf("Veh.cpp  890 Wait_Cell_ID = %d\n", Wait_Cell_ID);
#endif // OLDOUT

	return Wait_Cell_ID;
}

int CVeh::Get_Turn_Direction(int Current_Link_ID, int Next_Link_ID)
{
	int Turn_Direction = -1;

	if (Link_Array[Current_Link_ID]->Next_Left_Link == Next_Link_ID
		|| Link_Array[Current_Link_ID]->Next_RThree_Link == Next_Link_ID)
		Turn_Direction = 0;
	else if (Link_Array[Current_Link_ID]->Next_Straight_Link == Next_Link_ID
		|| Link_Array[Current_Link_ID]->Next_RTwo_Link == Next_Link_ID)
		Turn_Direction = 1;
	else if (Link_Array[Current_Link_ID]->Next_Right_Link == Next_Link_ID
		|| Link_Array[Current_Link_ID]->Next_ROne_Link == Next_Link_ID)
		Turn_Direction = 2;
	else if (Link_Array[Current_Link_ID]->Next_UTurn_Link == Next_Link_ID
		|| Link_Array[Current_Link_ID]->Next_RFour_Link == Next_Link_ID)
		Turn_Direction = 3;

	return Turn_Direction;
}

int CVeh::Get_Veh_Number_In_Checking_Region(int Link_ID, int Lane_ID, int Region)
{
    const auto* lane = Lane_Array[Link_ID][Lane_ID];
    int occupied = 0;
    for (int i = 0; i < std::min(Region, lane->Cell_Number); ++i)
        if (lane->Lane_Cell[i] && lane->Lane_Cell[i]->IsVehInCell()) ++occupied;
    return occupied;
}

void CVeh::Clear_Dest_Lane_Array()
{
	int i;
	for (i = 0;i < MAX_DEST_LANE_NUMBER;i++)
		Dest_Lane[i] = -1;
}

bool CVeh::Change_Route(int Current_Link_ID, int Next_Link)
{
	int i;
	bool flag = false;
	Struct_Shortest_Path* Shortest_Route_Path;
	Shortest_Route_Path = ShortestPath_with_Guidance(Next_Link);
	flag = Last_Route_Link(Shortest_Route_Path);

	if (flag)
	{
		for (i = 0; i < MAX_ROUTE_LENGTH - i - 1; i++)
			Current_Route_Array[Current_Link_Index + i + 1] = Shortest_Route_Path->Shortest_Path[i];
		Current_Route_Dist = Shortest_Route_Path->Shortest_Path_Type == 0 ? Shortest_Route_Path->Shortest_Path_Dist: Shortest_Route_Path->Shortest_Path_Dist/Cur_Spd;
		return true;
	}
	return false;
}

//delete the vehicle in current cell, return this vehicle's pointer
CVeh* CVeh::Delete_Current_Link_Cell_Veh(int Link_ID, int Lane_ID, int Cell_ID)
{
	CVeh* p = NULL;
	p = Lane_Array[Link_ID][Lane_ID]->Lane_Cell[Cell_ID]->GetVehFromCell();
	if (p == NULL)
	{
		printf("didn't find the vehicle  \n Delete_Current_Link_Cell_Veh");
		return 0;
	}
	Lane_Array[Link_ID][Lane_ID]->Lane_Cell[Cell_ID]->PutVehInCell(NULL);

	return p;
}

int CVeh::Get_Lane_Number_to_Dest_Lane(int Current_Lane_ID)
{
	int Lane_Number;
	int Nearest_Dest_Lane_ID;
	Nearest_Dest_Lane_ID = Get_Nearest_Dest_Lane_ID(Current_Lane_ID);

	Lane_Number = abs(Nearest_Dest_Lane_ID - Current_Lane_ID) - 1;

	return Lane_Number;
}

bool CVeh::Decide_Change_Lane(int Cell_ID)
{
	if (Cell_ID * Meter_Per_Cell <= VEHICLE_LENGTH)    //can't change lanes at the beginning of a lane; o/w, errors may occur
		return false;

	bool flag = True_Or_False(PROB_OF_CHANGE_LANE, 100);
	return flag;
}

int CVeh::Get_Dest_Lane(int Lane_ID)
{
	int Change_Dest_Lane = -1;
	int Nearest_Dest_Lane_ID = Get_Nearest_Dest_Lane_ID(Lane_ID);
	
	if (Nearest_Dest_Lane_ID > Lane_ID)
		Change_Dest_Lane = Lane_ID + 1;
	else
		Change_Dest_Lane = Lane_ID - 1;

	return Change_Dest_Lane;
}

void CVeh::Enter_Link(int Cross_id, int Cell_ID, int Cross_Lane_ID)
{
	CVeh* p = NULL;
	int next_link;
	int next_line;

	next_link = Cross_Lane_Array[Cross_id][Cross_Lane_ID]->End_Link_ID;
	next_line = Cross_Lane_Array[Cross_id][Cross_Lane_ID]->End_Lane_ID;
	if (MergeOutletRoom(next_link,next_line,Cross_id) && RoadFootprintRoom(next_link,next_line,0,0))
	{
		//move vehicle to the j th cell in the lane of next link.
		p = Delete_Current_Cross_Cell_Veh(Cross_id, Cross_Lane_ID, Cell_ID);
		Move_Veh_on_Link(p, next_link, next_line, 0);
        if (coach_trial.enabled) merge_tail_cross = Cross_id;

		Clear_Dest_Lane_Array();
		Set_Dest_Lane();
		Set_On_Link_Max_Speed(next_link);

		Veh_State = 0;  //enter link, then change the state into 0
		Current_Link_Index++;
		Receive_Guidance = -1;
		Cur_Spd = std::min({double(Max_Speed), double(Link_Array[next_link]->Limited_Speed),
            Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cell_Length_Coordinate / Pixel_Per_Cell});
		Re_Route_Flag = false;
	}
	else
	{
		//there is a vehicle stuck in the cell of next link, so this vehicle have to stop and wait
		Cur_Spd = 0;
	}

	p = NULL;
}

void CVeh::Enter_Link(int Current_Link, int Current_Lane, int Current_Cell, int Next_Link, int Next_Lane)
{
	int Next_Cell;
	Next_Cell = 0;

	if (RoadFootprintRoom(Next_Link,Next_Lane,0,0))
	{
		if (!Veh_Run_on_Link(Current_Link, Current_Lane, Current_Cell, Next_Link, Next_Lane, Next_Cell, 1, 1)) return;

		Clear_Dest_Lane_Array();
		Set_Dest_Lane();
		Set_On_Link_Max_Speed(Next_Link);

		Veh_State = 0;
		Current_Link_Index++;
		Receive_Guidance = -1;
		Cur_Spd = std::min({double(Max_Speed), double(Link_Array[Next_Link]->Limited_Speed), 1.0});
		Re_Route_Flag = false;
	}
	else
	{
		Cur_Spd = 0;
	}
}

int CVeh::Move_Veh_in_Cross(CVeh* p, int Cross_id, int Cross_Lane_ID, int Move_Cell_ID, int Out_Put_Flag)
{
	if (Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Move_Cell_ID]->IsVehInCell())
	{
		printf("Fault, the cell that the vehicle wants to move into is occupied");
		return 0;
	}

	//2024.12.1 新增
	p->road_remainder = 0;
	p->is_in_cross = true;//在Cross中
	p->cross_id = Cross_id;
	p->cross_lane_id = Cross_Lane_ID;
	p->cross_cell_id = Move_Cell_ID;
	p->Link_Loc = -1;
	p->Lane_Loc = -1;
	p->Cell_Loc = -1;

	Update_Loc_And_Spd(p, SPEED_IN_CROSS);
	Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Move_Cell_ID]->PutVehInCell(p);
	//need to add
#ifdef _DEBUG
	if (DBTEST_SWITCH&&Out_Put_Flag)
	{
		extern int simID;
		VehiclePersistantStruct vehDt{};
		vehDt.acceleration = this->Cur_Spd - this->Last_Spd;
		//vehDt.direction = 0;
		//vehDt.distanceOnRoad = Move_Cell_ID;
		//vehDt.laneID = Cross_id;
		vehDt.roadID = Cross_Array[Cross_id]->Cross_id;
		vehDt.simID = m_GSimID;
		vehDt.speed = this->Cur_Spd;
		vehDt.stepNum = simu_time;
		vehDt.vehicleID = this->Veh_ID;
		vehDt.xPosition = (double)(Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Move_Cell_ID]->Cell_Center->x);
		vehDt.yPosition = (double)(Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Move_Cell_ID]->Cell_Center->y);
		//vehDt.zPosition = 0.0;
		vehDt.correctFlag = 0;//nothing
		vehDt.inCrossFlag = Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Turn_Direction + 1;//1 left turn; 2 through traffic; 3 right turn;
		vehicleOutFun(&vehDt);
	}
#endif
	return 1;
}

//implement Delete_Current_Cell_Veh() first
int CVeh::Move_Veh_on_Link(CVeh* p, int Move_Link_ID, int Move_Lane_ID, int Move_Cell_ID)
{
	if (!p || Move_Link_ID < 0 || Move_Link_ID >= G_Link_Number || !Link_Array[Move_Link_ID] ||
        Move_Lane_ID < 0 || Move_Lane_ID >= Link_Array[Move_Link_ID]->Lane_Number)
	{
		printf("Fault, Lane_ID");
		return 0;
	}
    const auto* lane = Lane_Array[Move_Link_ID][Move_Lane_ID];
    if (!lane || Move_Cell_ID < 0 || Move_Cell_ID >= lane->Cell_Number || !lane->Lane_Cell[Move_Cell_ID]) return 0;
	{
		if (Lane_Array[Move_Link_ID][Move_Lane_ID]->Lane_Cell[Move_Cell_ID] && Lane_Array[Move_Link_ID][Move_Lane_ID]->Lane_Cell[Move_Cell_ID]->IsVehInCell() == true)
		{
			printf("Destination place is occupied");
			return 0;
		}

		//2024.12.1 新增
		p->is_in_cross = false;//在Link中
		p->cross_id = -1;
		p->cross_lane_id = -1;
		p->cross_cell_id = -1;
		p->Link_Loc = Move_Link_ID;
		p->Lane_Loc = Move_Lane_ID;
		p->Cell_Loc = Move_Cell_ID;

		Lane_Array[Move_Link_ID][Move_Lane_ID]->Lane_Cell[Move_Cell_ID]->PutVehInCell(p);
	}

	return 1;
}

void CVeh::Update_Loc_And_Spd(CVeh* p, int New_Link_ID, int New_Lane_ID, int New_Cell_ID, double New_Speed, int Out_Put_Flag)
{
	p->Link_Loc = New_Link_ID;
	p->Lane_Loc = New_Lane_ID;

	p->Last_Cell_Loc = p->Cell_Loc;
	p->Last_Spd = p->Cur_Spd;

	p->Cell_Loc = New_Cell_ID;
	p->Cur_Spd = New_Speed;
	//save state to database
#ifdef _DEBUG
	if (DBTEST_SWITCH&&Out_Put_Flag)
	{
		extern int simID;
		VehiclePersistantStruct vehDt{};
		vehDt.acceleration = this->Cur_Spd - this->Last_Spd;
		//vehDt.direction = 0;
		//vehDt.distanceOnRoad = this->Cell_Loc;
		//vehDt.laneID = New_Lane_ID;
		vehDt.roadID = Link_Array[New_Link_ID]->Road_Id;
		vehDt.simID = m_GSimID;
		vehDt.speed = this->Cur_Spd;
		vehDt.stepNum = simu_time;
		vehDt.vehicleID = this->Veh_ID;
		const auto* lane = Lane_Array[New_Link_ID][New_Lane_ID];
		if (lane && this->Cell_Loc >= 0 && this->Cell_Loc < lane->Cell_Number) {
			const auto* position = lane->Lane_Cell[this->Cell_Loc]->Cell_Center;
			vehDt.xPosition = position->x;
			vehDt.yPosition = position->y;
		}
		//vehDt.zPosition = 0.0;
		vehDt.correctFlag = 0;//nothing
		vehDt.inCrossFlag = 0;
		//ADO::getInstance()->vehicleInBuffer(vehDt);	//	mod 18.11.05:不写入数据库
		//TODO:输出暂时等待陈鹏飞
		//std::cout << "vehicleOutFun!\n";
		vehicleOutFun(&vehDt);
		//ADO::getInstance()->vehicleOutFun(vehDt);	//add 18.11.05
	}
#endif
}

//used in Intersection
void CVeh::Update_Loc_And_Spd(CVeh* p, double New_Speed)
{
	p->Last_Spd = p->Cur_Spd;
	p->Cur_Spd = New_Speed;

}

Struct_Shortest_Path* CVeh::ShortestPath_with_Guidance(int Next_Link)
{
	//choose a new shortest path
	Struct_Shortest_Path* spi = Get_Shortest_Path(Next_Link, End_Link_ID);

	int Link_ID = -1;
	int End_Of_Route = 100000000;
	bool flag = false;    //the existence of flag is to avoid: in Shortest_Pant[], 115,-1,-1,-1,-1,-1,109
	if (NULL != spi) {
		for (int i = 0; i < MAX_ROUTE_LENGTH;i++)
		{
			Link_ID = spi->Shortest_Path[i];
			if (Link_ID != -1)
				if (flag == false && Link_Array[Link_ID]->End_Object->Object_Type == 'M')    //only when Object_Type=='M', the destination will be changed.
				{
					End_Of_Route = i;
					this->End_Link_ID = Link_ID;        //Change the destination of this veh
					printf("change End_Link_ID\n");
					flag = true;
				}

			if (i > End_Of_Route)
				spi->Shortest_Path[i] = -1;
		}
	}
	return spi;
}

CVeh* CVeh::Delete_Current_Cross_Cell_Veh(int Cross_id, int Cross_Lane_ID, int Cell_ID)
{
	CVeh* p = NULL;
	p = Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Cell_ID]->GetVehFromCell();
	if (p == NULL)
	{
		printf("Fault, the one intended to delete does not exist.");
		return 0;
	}
	Cross_Lane_Array[Cross_id][Cross_Lane_ID]->Cross_Lane_Cell[Cell_ID]->PutVehInCell(NULL);

	return p;
}

//get the nearest lane in destination lane array
int CVeh::Get_Nearest_Dest_Lane_ID(int Current_Lane_ID)
{
	int Nearest_Dest_Lane_ID = Dest_Lane[0];
	for (int i = 1; i < MAX_LANE_NUMBER;i++)
	{
		if (Dest_Lane[i] != -1)
			if (abs(Dest_Lane[i] - Current_Lane_ID) <= abs(Nearest_Dest_Lane_ID - Current_Lane_ID))
				Nearest_Dest_Lane_ID = Dest_Lane[i];
	}
	if (Nearest_Dest_Lane_ID < 0) // added by wayne
		Nearest_Dest_Lane_ID = Current_Lane_ID;
	return Nearest_Dest_Lane_ID;
}

bool CVeh::Last_Route_Link(Struct_Shortest_Path* spi)
{
	int Link_ID;
	if (NULL != spi) {    
		for (int i = 0; i < MAX_ROUTE_LENGTH; i++)
		{
			Link_ID = spi->Shortest_Path[i];
			if (this->End_Link_ID == Link_ID)
				return true;
		}
	}
	return false;
}

//apply Clear_Dest_Lane_Array() before using this
void CVeh::Set_Dest_Lane()
{
	int Next_Link = -1;
	int Next_Next_Link = -1;
	int a, b, c;                 // record the number of left, straight and  right turn lane
	int i;
	int j;
	j = 0;
	a = 0;
	b = 0;
	c = 0;

	if (Current_Link_Index < MAX_ROUTE_LENGTH - 2)
	{
		Next_Link = Current_Route_Array[Current_Link_Index + 1];
		Next_Next_Link = Current_Route_Array[Current_Link_Index + 2];
	}

	if (Next_Link < 0)   //current link is the destination link
	{
		printf("fault: already been destination");
		return;
	}

	if (Next_Next_Link < 0)  //there is no next-next link, then all lane is destination lane
	{
		if (Link_Array[Next_Link]->End_Object->Object_Type == 'M')   //drive out of network
		{
			for (i = 0;i < Link_Array[Next_Link]->Lane_Number;i++)
			{
				if (i >= MAX_LANE_NUMBER)
				printf("Dest_Lane  out of boundary");
				else
					Dest_Lane[i] = i;
			}
		}
		else  //destination inside network
		{
			Dest_Lane[0] = Link_Array[Next_Link]->Lane_Number - 1;   //the far right one
		}

		return;
	}

	if (Link_Array[Next_Link]->Explicit_Approach)
	{
		for (int lane = 0; lane < Link_Array[Next_Link]->Lane_Number; ++lane)
			if (Allows_Explicit_Turn(Next_Link, lane, Next_Next_Link)) Dest_Lane[j++] = lane;
		Dest_Lane_Number = j > 1 ? j : -1;
		return;
	}
	for (i = 0;i < Link_Array[Next_Link]->Lane_Number;i++)
	{
		if (Lane_Array[Next_Link][i]->Left_Turn)     //the i th lane, able to left turn
		{
			if (Link_Array[Next_Link]->Next_Left_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_RThree_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_RFour_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_UTurn_Link == Next_Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
				a++;
			}
		}
		else if (Lane_Array[Next_Link][i]->Straight_Turn)
		{
			if (Link_Array[Next_Link]->Next_Straight_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_RTwo_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_RThree_Link == Next_Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
				b++;
			}
		}
		else if (Lane_Array[Next_Link][i]->Right_Turn)
		{
			if (Link_Array[Next_Link]->Next_Right_Link == Next_Next_Link
				|| Link_Array[Next_Link]->Next_ROne_Link == Next_Next_Link)
			{
				Dest_Lane[j] = i;
				j++;
				c++;
			}
		}
		else
		printf("Set_Dest_Lane, no turning direction!");
	}

	if (a > 1)
		Dest_Lane_Number = a;
	else if (b > 1)
		Dest_Lane_Number = b;
	else if (c > 1)
		Dest_Lane_Number = c;
	else
		Dest_Lane_Number = -1;

	if (Dest_Lane[0] == -1)
	{
		printf("Dest lane can not be nothing");
	}
}

// Positions are vehicle fronts. A successful move consumes the whole step.
bool CVeh::TryMobil(int link, int lane, int cell, int next, double speed, bool required)
{
    const int n = Link_Array[link]->Lane_Number;
    const double pitch = Meter_Per_Cell;
    if (n < 2 || pitch <= 0 || cell*pitch <= BodyLengthM() || next < cell ||
        (!required && simu_time - last_lane_change < 4)) return false;
    const double remaining = (Lane_Array[link][lane]->Cell_Number - 1 - next)*pitch;
    if (!required && remaining < PROHIBIT_CHANGE_LANE_DISTANCE) return false;
    const auto nearest = [&](int which, int dir) -> CVeh* {
        const auto* road = Lane_Array[link][which];
        // Search only the local neighbourhood, even on long expressways.
        const int span = int(std::ceil(250.0/pitch)) + next-cell;
        for (int i=cell+dir; i>=0 && i<road->Cell_Number && std::abs(i-cell)<=span; i+=dir) {
            if (auto* car = road->Lane_Cell[i]->GetVehFromCell()) return car;
        }
        return nullptr;
    };
    const auto accel = [&](const CVeh* car, const CVeh* leader) {
        if (!car) return 0.0;
        const double v=car->Cur_Spd*pitch, limit=car->Max_Speed*pitch;
        const int headway = leader ? int(std::floor((leader->Cell_Loc-car->Cell_Loc)*pitch
                                        -leader->BodyLengthM()+VEHICLE_LENGTH)) : 2000000;
        const double lead_speed = leader ? leader->Cur_Spd*pitch : v;
        const double result = Car_Following_Model_Type=='D'
            ? Speed_From_Standard_IDM(0,v,headway,lead_speed,limit)
            : Speed_From_Gipps(0,v,headway,lead_speed,limit);
        if (Car_Following_Model_Type == 'X') {
            const double gap = (std::max)(0.0, double(headway)-VEHICLE_LENGTH);
            return (std::clamp)(custom_following({v,gap,lead_speed,limit}, result), 0.0, (std::min)(limit,gap))-v;
        }
        return result-v;
    };
    auto* front=nearest(lane,1);
    auto* back=nearest(lane,-1);
    const double before=accel(this,front), oldBefore=accel(back,this), oldAfter=accel(back,front);
    const int goal=Get_Nearest_Dest_Lane_ID(lane);
    int chosen=-1, chosenCell=cell;
    double best=0, chosenSpeed=0;
    for (int dest : {lane-1,lane+1}) {
        if (dest<0 || dest>=n) continue;
        if (required ? std::abs(goal-dest)>=std::abs(goal-lane) : !Dest_Lane_or_Not(dest,n)) continue;
        const auto* target=Lane_Array[link][dest];
        if (!target || next>=target->Cell_Number || cell>=target->Cell_Number ||
            target->Lane_Cell[cell]->IsVehInCell()) continue;
        auto* newFront=nearest(dest,1);
        auto* newBack=nearest(dest,-1);
        const double gap=newFront ? (newFront->Cell_Loc-next)*pitch-newFront->BodyLengthM() : 1e6;
        const double rear=newBack ? (cell-newBack->Cell_Loc)*pitch-BodyLengthM() : 1e6;
        const double after=accel(this,newFront), backAfter=accel(newBack,this);
        if (!mobil::safe(gap,rear,after,backAfter)) continue;
        const double accepted=std::min(speed,std::max(0.0,Cur_Spd+after/pitch));
        const int landing=std::min(next,cell+RoadAdvance(accepted));
        if (newBack && rear+(landing-cell)*pitch-(newBack->Cur_Spd*pitch+backAfter)<mobil::minimum_gap)
            continue;
        // A necessary turn adds urgency, never an exemption from gap or braking checks.
        const double urgency=required ? (remaining<100.0 ? 10.0 : 1.0) : 0.0;
        const double backBefore=accel(newBack,newFront);
        const double gain=after-before;
        double score=mobil::incentive(before,after,oldBefore,oldAfter,backBefore,backAfter)+urgency-mobil::threshold;
        if (Change_Lane_Model_Type == 'E') score=gain+urgency-mobil::threshold;
        if (Change_Lane_Model_Type == 'H') {
            // Require one second of clearance in both directions, then prefer a larger lead gap.
            const double ownGap=front ? (front->Cell_Loc-next)*pitch-front->BodyLengthM() : 1e6;
            if (gap < Cur_Spd*pitch || (newBack && rear < newBack->Cur_Spd*pitch)) continue;
            score=required ? 1.0 : (std::min)(gap,250.0)-(std::min)(ownGap,250.0)-5.0;
        }
        if (Change_Lane_Model_Type == 'X')
            score=custom_lane_change({gain,oldAfter-oldBefore,backAfter-backBefore,gap,rear,Cur_Spd*pitch,urgency},score);
        if (score>best) { chosen=dest; best=score; chosenSpeed=accepted; chosenCell=landing; }
    }
    if (chosen<0 || !Veh_Run_on_Link(link,lane,cell,link,chosen,chosenCell,chosenSpeed,1)) return false;
    last_lane_change=simu_time;
    return true;
}

int CVeh::Change_Lane(int Link_ID, int Lane_ID, int Cell_ID, int Cur_Location, double Cur_Speed)
{
	int Lane_Changed_Or_Not = -1;    //-1 don't want to change lane; 0 wants to change, but no space; 1 succeed
	int Change_Desitnate_Lane;
	Change_Desitnate_Lane = Get_Dest_Lane(Lane_ID);

	if ((SimPlugin::GetPluginTakeOverState()) && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarChangeLane)))
	{
		int Cell_ID_Before_Proc = Cell_ID;
		double Speed_Before_Proc = this->Cur_Spd;
		if (Decide_Change_Lane(Cell_ID))
		{
			if (Have_Space_In_Target_Lane(Link_ID, Change_Desitnate_Lane, Cell_ID_Before_Proc))
			{
				double New_Speed = 0.0;
				SimPlugin::TakeOverChangeLane(Link_ID, Change_Desitnate_Lane, Cell_ID_Before_Proc, Speed_Before_Proc, Cur_Location, Cur_Speed, New_Speed);
				
				Lane_Changed_Or_Not = Veh_Run_on_Link(Link_ID, Lane_ID, Cell_ID, Link_ID, Change_Desitnate_Lane, Cell_ID_Before_Proc, New_Speed, 0) ? 1 : 0;
			}
			else    //if driver wants to change lane, but there is not enough space, then he decelerate a little (return 0).
			{
				this->Cur_Spd = Get_Random_Number(0, (int)Cur_Spd);   //random decelerate if want to change lane but can't
				Lane_Changed_Or_Not = 0;
			}
		}
		else
			Lane_Changed_Or_Not = -1;

	}
	else
	{//原逻辑
		//processing sequence: smaller number lane to bigger number lane
		//lane-changing from processed lane to unprocessed lane
		if (Change_Desitnate_Lane > Lane_ID)
		{
			// don't do anything but moving the veh to the adjacent cell in the adjacent lane
			int Cell_ID_Before_Proc = Cell_ID;
			double Speed_Before_Proc = this->Cur_Spd;
			if (Decide_Change_Lane(Cell_ID))
			{
				if (Have_Space_In_Target_Lane(Link_ID, Change_Desitnate_Lane, Cell_ID_Before_Proc))
				{
					double New_Speed = Change_Lane_Model(Link_ID, Change_Desitnate_Lane, Cell_ID_Before_Proc, Cur_Location, Speed_Before_Proc);
					Lane_Changed_Or_Not = Veh_Run_on_Link(Link_ID, Lane_ID, Cell_ID, Link_ID, Change_Desitnate_Lane, Cur_Location, New_Speed, 0) ? 1 : 0;
				}
				else    //if driver wants to change lane, but there is not enough space, then he decelerate a little (return 0).
				{
					this->Cur_Spd = Get_Random_Number(0, (int)Cur_Spd);   //random decelerate if want to change lane but can't
					Lane_Changed_Or_Not = 0;
				}
			}
			else
				Lane_Changed_Or_Not = -1;
		}
		else  //bigger id lane to smaller id lane; i.e., unprocessed lane to processed lane
		{
			int Cell_ID_After_Proc = Cur_Location;
			double Speed_After_Proc = Cur_Speed;
			if (true == Decide_Change_Lane(Cell_ID))
			{
				if (Have_Space_In_Target_Lane(Link_ID, Change_Desitnate_Lane, Cell_ID_After_Proc))
				{
					double New_Speed = Change_Lane_Model(Link_ID, Change_Desitnate_Lane, Cell_ID_After_Proc, Cur_Location, Speed_After_Proc);
					Lane_Changed_Or_Not = Veh_Run_on_Link(Link_ID, Lane_ID, Cell_ID, Link_ID, Change_Desitnate_Lane, Cell_ID_After_Proc, New_Speed, 0) ? 1 : 0;
				}
				else
				{
					this->Cur_Spd = Get_Random_Number(0, (int)Cur_Spd);   //random decelerate if can't 
					Lane_Changed_Or_Not = 0;
				}
			}
			else
				Lane_Changed_Or_Not = -1;
		}
	}

	return Lane_Changed_Or_Not;
}

double CVeh::Change_Lane_Model(int Link_ID, int Lane_ID, int Cell_ID, int Cur_Location, double Cur_Speed)
{
	if (Change_Lane_Model_Type != 'A')
		return Cur_Speed;
	else
	{
		int Dest_Cur_FrontVeh_Loc;
		double Dest_Cur_FrontVeh_Spd;
		int Dest_Cur_Location;
		double Dest_Cur_Speed;
		int Dest_Last_FrontVeh_Loc;
		double Dest_Last_FrontVeh_Spd;

		int Dest_Wait_Cell_ID = Get_Wait_Cell_ID(Link_ID, Lane_ID);
		CVeh* Dest_Front_pVeh = Get_Front_Veh_on_Link(Link_ID, Lane_ID, Cell_ID, Dest_Wait_Cell_ID);

		if (Dest_Front_pVeh != NULL)
		{
			Dest_Cur_FrontVeh_Loc = Dest_Front_pVeh->Cell_Loc;
			Dest_Cur_FrontVeh_Spd = Dest_Front_pVeh->Cur_Spd;

			Dest_Last_FrontVeh_Loc = Dest_Front_pVeh->Last_Cell_Loc;
			Dest_Last_FrontVeh_Spd = Dest_Front_pVeh->Last_Spd;
		}
		else
		{
			Dest_Cur_FrontVeh_Loc = Dest_Wait_Cell_ID;
			Dest_Cur_FrontVeh_Spd = 0;

			Dest_Last_FrontVeh_Loc = Dest_Wait_Cell_ID;
			Dest_Last_FrontVeh_Spd = 0;
		}

		Dest_Cur_Speed = Get_Cur_Speed(Cell_ID, Car_Following_Model_Type != 'G' ? Cur_Spd : int(Cur_Spd), Dest_Last_FrontVeh_Loc, Dest_Last_FrontVeh_Spd, this->Max_Speed);
		Dest_Cur_Location = Get_Cur_Location(Cell_ID, Dest_Cur_Speed, Dest_Last_FrontVeh_Loc, this->Max_Speed);

		if (Dest_Cur_Location >= Dest_Wait_Cell_ID)
			Dest_Cur_Location = Dest_Wait_Cell_ID - 1;

		if (Dest_Front_pVeh != NULL)
			if (Dest_Cur_Location >= Dest_Front_pVeh->Cell_Loc)
				Dest_Cur_Location = Dest_Front_pVeh->Cell_Loc - 1;

		Cur_Speed = Cur_Speed > Dest_Cur_Speed ? Dest_Cur_Speed : Cur_Speed;
		return Cur_Speed;
	}
}

void CVeh::Veh_in_Cross(int Cross_ID, int Cross_Lane_ID, int Cell_ID)
{
	
    const auto* lane = Cross_Lane_Array[Cross_ID][Cross_Lane_ID];
    const int next_cell = Cell_ID + SPEED_IN_CROSS;
    CCell* Current_Cell = lane->Cross_Lane_Cell[Cell_ID];
    CCell* Prob_Next_Cell = next_cell < lane->Cell_Number ? lane->Cross_Lane_Cell[next_cell] : nullptr;
    int Cross_Lane_Turn_Direction = lane->Turn_Direction;
    if (coach_trial.enabled && Cross_ID==coach_trial.cross && Prob_Next_Cell) {
        const double pitch=double(CELL_LENGTH_IN_CROSS)*Meter_Per_Cell/Pixel_Per_Cell;
        for (int i=next_cell; i<std::min(lane->Cell_Number,next_cell+3); ++i) {
            const auto* leader=lane->Cross_Lane_Cell[i]->GetVehFromCell();
            if (leader && (i-next_cell)*pitch < leader->BodyLengthM()+2.5) {
                Cur_Spd=0;
                return;
            }
        }
    }

	if (Prob_Next_Cell == nullptr)
	{
		Enter_Link(Cross_ID, Cell_ID, Cross_Lane_ID);
		Detected_Flag = -1;
		return;
	}

	// there is vehicles in front
	if (Prob_Next_Cell->IsVehInCell() == true)
	{
		Cur_Spd = 0;
		return;
	}

	//no conflict in right turn direction
	if (Cross_Lane_Turn_Direction == 2)
	{
		Veh_Run_in_Cross(Cross_ID, Cross_Lane_ID, Cell_ID, Cross_Lane_ID, int(Cell_ID + SPEED_IN_CROSS));
		return;
	}

	//through-through and through-left turn
	bool Left_Enter = Able_To_Pass_Left_Through_Conflict(Cross_Lane_Turn_Direction, Cross_ID, Current_Cell, Prob_Next_Cell);
	bool Straight_Enter = Able_To_Pass_Through_Through_Conflict(Cross_ID, Prob_Next_Cell);

	if (Left_Enter == true && Straight_Enter == true)
		Veh_Run_in_Cross(Cross_ID, Cross_Lane_ID, Cell_ID, Cross_Lane_ID, int(Cell_ID + SPEED_IN_CROSS));
	else
		Cur_Spd = 0;
}

bool CVeh::Able_To_Pass_Left_Through_Conflict(int Cross_Lane_Turn_Direction, int Cross_ID, CCell* Current_Cell, CCell* Prob_Next_Cell)
{
	if (Enter_Conflict_Area_or_Not(Cross_Lane_Turn_Direction, Cross_ID, Prob_Next_Cell) == false)
		return true;

	bool Enter_Conflict_Area_Flag = false;
	int Conflict_Area_Flag = 0;
	int Conflict_Area_ID;
	while (TRUE)
	{
		//check different Conflict_Area_ID each time based on Conflict_Area_Flog
		Conflict_Area_ID = Get_Entering_Conflict_Area_ID(Cross_Lane_Turn_Direction, Conflict_Area_Flag, Cross_ID, Prob_Next_Cell); //Get the conflict area id that is entering

		if (Conflict_Area_ID == -1)       //already checked all conflict area, then break the loop
			break;

		if (Conflict_Occupied_or_Not(Cross_Lane_Turn_Direction, Cross_ID, Conflict_Area_ID) == true)	    //there is a vehicle inside the conflict area
		{
			Enter_Conflict_Area_Flag = false;                   //vehicle stops
			break;                                            //if condition could be satisfied, then break
		}
		else  //no vehicle in conflicts area
		{
			if (false == Priority_or_Not(Cross_Lane_Turn_Direction, Cross_ID, Current_Cell, Conflict_Area_ID)) //there is a waiting vehicle which has a priority to enter conflict
			{
				Enter_Conflict_Area_Flag = false;
				break;
			}
			else
			{
				Enter_Conflict_Area_Flag = true;
			}
		}
		Conflict_Area_Flag++;
	}

	return Enter_Conflict_Area_Flag;
}


bool CVeh::Able_To_Pass_Through_Through_Conflict(int Cross_ID, CCell* Next_Cell)
{
	if (Next_Cell->Straight_Conflict_Cell == NULL)    //means it has not the straight conflict problem
		return true;

	if (Next_Cell->Straight_Conflict_Cell->IsVehInCell() == true)
		return false;
	else
		return true;   //set priority between two straightly running vehs here if want 

}

void CVeh::Veh_Run_in_Cross(int Cross_ID, int Start_Cross_Lane_ID, int Start_Cell_ID, int End_Cross_Lane_ID, int End_Cell_ID)
{
	CVeh* p = NULL;
	p = Delete_Current_Cross_Cell_Veh(Cross_ID, Start_Cross_Lane_ID, Start_Cell_ID);
	Move_Veh_in_Cross(p, Cross_ID, End_Cross_Lane_ID, End_Cell_ID,1);
}


bool CVeh::Enter_Conflict_Area_or_Not(int Cross_Lane_Type, int Cross_ID, CCell* Next_Cell)
{
	switch (Cross_Lane_Type)
	{
	case 0:
		//if next cell is in a conflict area.
		if (Next_Cell->Conflict_Area_ID_Amount != 0)
			return true;
		break;

	case 1:
		for (int i = 0; i < MAX_CONFLICT_AREA_NUMBER;i++)
			if (Conflict_Area_Array[Cross_ID][i] != NULL)
				if (Conflict_Area_Array[Cross_ID][i]->Main_Cell == Next_Cell)
					return true;
		break;

	case 2:
		printf("Fault, there is a right turning vehicle in conflict area");
		break;
	}

	return false;
}


int CVeh::Get_Entering_Conflict_Area_ID(int Cross_Lane_Type, int Conflict_Area_Flag, int Cross_ID, CCell* Next_Cell)
{
	int Entering_Conflict_Area_ID = -1;
	switch (Cross_Lane_Type)
	{
	case 0:
		Entering_Conflict_Area_ID = Next_Cell->Conflict_Area_ID_Array[Conflict_Area_Flag];   //Cell_ID = 0 has been processed in Veh_in_Cross, then Cell_ID-SPEED_IN_CROSS can't be smaller than 0
		break;

	case 1:
		Entering_Conflict_Area_ID = -1;
		if (Conflict_Area_Flag == 0)
			for (int i = 0; i < MAX_CONFLICT_AREA_NUMBER;i++)
				if (Conflict_Area_Array[Cross_ID][i] != NULL)
					if (Conflict_Area_Array[Cross_ID][i]->Main_Cell == Next_Cell)
					{
						Entering_Conflict_Area_ID = Conflict_Area_Array[Cross_ID][i]->Conflict_ID;
						break;
					}
		break;

	case 2:
		printf("Fault, there is a right turning vehicle in conflict area");
		break;
	}

	return Entering_Conflict_Area_ID;
}


bool CVeh::Conflict_Occupied_or_Not(int Cross_Lane_Type, int Cross_ID, int Conflict_Area_ID)
{
	switch (Cross_Lane_Type)
	{
	case 0:
		if (Conflict_Area_Array[Cross_ID][Conflict_Area_ID]->Main_Cell->IsVehInCell() == true)
			return true;
		break;

	case 1:
		for (int i = 0;i < Conflict_Area_Array[Cross_ID][Conflict_Area_ID]->Conflict_Cell_Number; i++)
			if (Conflict_Area_Array[Cross_ID][Conflict_Area_ID]->Conflict_Cell_Array[i]->IsVehInCell() == true)
				return true;
		break;

	case 2:
		printf("Fault, there is a right turning vehicle in conflict area");
		break;
	}
	return false;
}

namespace {
CCell* cross_cell_offset(int cross_id, const CCell* cell, int offset)
{
    if (!cell || cell->Cross_Lane_ID < 0 || cell->Cross_Lane_ID >= MAX_CROSS_LANE_NUMBER) return nullptr;
    const auto* lane = Cross_Lane_Array[cross_id][cell->Cross_Lane_ID];
    const int index = cell->Cell_ID + offset;
    return lane && index >= 0 && index < lane->Cell_Number ? lane->Cross_Lane_Cell[index] : nullptr;
}
}

bool CVeh::Priority_or_Not(int Cross_Lane_Type, int Cross_ID, CCell* Current_Cell, int Conflict_Area_ID)
{
    for (int i = 0; i < Current_Cell->Conflict_Area_ID_Amount; ++i)
        if (Current_Cell->Conflict_Area_ID_Array[i] == Conflict_Area_ID) return true;

    const auto* conflict = Conflict_Area_Array[Cross_ID][Conflict_Area_ID];
    if (Cross_Lane_Type == 0) {
        auto* waiting = cross_cell_offset(Cross_ID, conflict->Main_Cell, -SPEED_IN_CROSS);
        auto* other = waiting ? waiting->GetVehFromCell() : nullptr;
        return !other || other->Cross_Move_Check_Time != simu_time - 1 || Platoon_or_Not(Cross_ID, Current_Cell);
    }
    if (Cross_Lane_Type == 1) {
        for (int i = 0; i < conflict->Conflict_Cell_Number; ++i) {
            auto* waiting = cross_cell_offset(Cross_ID, conflict->Conflict_Cell_Array[i], -SPEED_IN_CROSS);
            const auto* other = waiting ? waiting->GetVehFromCell() : nullptr;
            if (other && other->Cross_Move_Check_Time == simu_time - 1 && Platoon_or_Not(Cross_ID, waiting))
                return false;
        }
        return true;
    }
    return false;
}

bool CVeh::Platoon_or_Not(int Cross_ID, CCell* Current_Cell)
{
    auto* next = cross_cell_offset(Cross_ID, Current_Cell, SPEED_IN_CROSS);
    const auto* front = next ? next->GetVehFromCell() : nullptr;
    if (front && front->Cur_Spd == 0) return true;
    auto* following = cross_cell_offset(Cross_ID, Current_Cell, 2 * SPEED_IN_CROSS);
    front = following ? following->GetVehFromCell() : nullptr;
    return front && front->Cur_Spd > 0;
}
