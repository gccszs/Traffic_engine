#include "pch.h"
#include "Origin.h"
#include "Global.h"
#include "Veh.h"
#include "CoachTrial.h"
#include <math.h>


COrigin::COrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real)
{
	this->Located_Link_ID = Located_Link_ID;
	this->Located_Cell_ID = Located_Cell_ID;
	this->Demand = Demand;
	this->Is_Real = Is_Real;
	this->Time_To_Generate_Veh = 0;
	this->Next_Vehicle_Epoch = 0.0;
}

COrigin::~COrigin(void)
{
}


//0. tell Link type
//1. Randomly choose
//2. If occupied, randomly choose another
//if all lane are occupied, return -1;
int COrigin::Get_Load_Lane_ID()
{
	int i = 0;
	int Load_Lane_ID;
	int Sum_Of_Lane = Link_Array[Located_Link_ID]->Lane_Number;
	if (Located_Cell_ID != 0)
		Load_Lane_ID = Sum_Of_Lane - 1; //the far right lane
	else
	{
		while (i < 10)
		{
			Load_Lane_ID = Get_Random_Number(0, Sum_Of_Lane - 1);      //random line, between 0-(Sum_Of_Line-1)
			if (!Lane_Array[Located_Link_ID][Load_Lane_ID]->Lane_Cell[Located_Cell_ID]->IsVehInCell())
				break;
			else
				i++;
		}
	}

	if (i == 10)
		Load_Lane_ID = -1;

	return Load_Lane_ID;
}

void COrigin::Set_Vihecle_Gen_Model(std::unique_ptr<VehGeneratingInterval>&& Interval) {
	Gen_Interval = std::move(Interval);
}

void COrigin::Set_Online_Input_Flag(int f) {
	Online_Flag = f;
}

void COrigin::Set_Online_Input_Path(std::string input_Path) {
	Online_Input_Path = input_Path;
}


/*
	³µÁ¾Éú³É
*/
void COrigin::Produce_Veh()
{
	extern int simu_time;

	if (coach_trial.enabled && (Located_Link_ID == coach_trial.main || Located_Link_ID == coach_trial.ramp)) {
        // Offered demand is independent of traffic state; blocked departures retry.
        if (trial_departures >= static_cast<long long>(simu_time)*Demand/60) return;
    } else if (Online_Flag) {
		std::ifstream infile;
		infile.open(Online_Input_Path);
		int i = 0;
		bool online_produce_veh = 0;
		while (infile >> i) {
			if (i == simu_time) {
				online_produce_veh = 1; 
				break;
			}
		}
		infile.close();
		if(!online_produce_veh) return;		
	}
	else {
		if (Gen_Interval) {
			extern int Start_Simu_Time;

			if (simu_time < Next_Vehicle_Epoch) {
				return;
			}
			else {
				Next_Vehicle_Epoch += (*Gen_Interval)();
			}
		}
		else {
			if (!Is_It_Time())
				return;
		}
	}

	const bool trial = coach_trial.enabled && (Located_Link_ID == coach_trial.main || Located_Link_ID == coach_trial.ramp);
    const bool imported = Link_Array[Located_Link_ID]->Explicit_Approach && !trial;
    int Load_Lane_ID = trial || imported ? -1 : Get_Load_Lane_ID();
    if (trial) {
        Load_Lane_ID = -1;
        for (int i=0; i<Cross_Array[coach_trial.cross]->Cross_Lane_Number; ++i) {
            auto* lane = Cross_Lane_Array[coach_trial.cross][i];
            if (lane && lane->Start_Link_ID==Located_Link_ID && lane->End_Link_ID==coach_trial.outlet &&
                lane->End_Lane_ID==coach_trial.outlane) {
                Load_Lane_ID=lane->Start_Lane_ID;
                break;
            }
        }
    }
	if (!imported && Load_Lane_ID == -1)
		return;

	bool Able_Flag = imported || Have_Space_In_Target_Lane(this->Located_Link_ID, Load_Lane_ID, this->Located_Cell_ID);
	if (Able_Flag)
	{
		extern int Total_Veh_Number;
		extern std::mutex in_vehicle_number;
		
		
		auto spi = Get_Veh_SPI();
		if (!spi)
			return;
		if (imported)
		{
            const int count = Link_Array[Located_Link_ID]->Lane_Number;
            for (int i = 0; i < count; ++i)
			{
                const int lane = (next_entry_lane + i) % count;
                if ((spi->Shortest_Path[1] < 0 || Allows_Explicit_Turn(Located_Link_ID, lane, spi->Shortest_Path[1])) &&
					Have_Space_In_Target_Lane(Located_Link_ID, lane, Located_Cell_ID))
				{
					Load_Lane_ID = lane;
                    next_entry_lane = (lane + 1) % count;
					break;
				}
			}
			if (Load_Lane_ID < 0) return;
		}
		int End_Link_ID = spi->End_Link_ID;
		const auto ordinal = trial_departures + 1;
        int Veh_Type = trial && coach_trial.as_coach && Located_Link_ID == coach_trial.target &&
            ordinal == coach_trial.ordinal ? 3 : Get_Veh_Type();
        if (trial) {
            const auto* lane = Lane_Array[Located_Link_ID][Load_Lane_ID];
            const int scan = (std::min)(lane->Cell_Number, Located_Cell_ID+24);
            for (int i=Located_Cell_ID; i<scan; ++i) {
                const auto* other = lane->Lane_Cell[i]->GetVehFromCell();
                if (other && (i-Located_Cell_ID)*Meter_Per_Cell < other->BodyLengthM()+2.5) return;
            }
        }
		
		auto owner = std::make_unique<CVeh>(Total_Veh_Number, Veh_Type, Located_Cell_ID, Located_Link_ID, End_Link_ID, spi.get());
        auto* p = owner.get();
		//add 2022 Get_Veh_Link_Time();
		if (Dynamic_Route_Flag == 1) {
			std::unique_ptr<int[]> times(Get_Veh_Link_Time());
			if (times) p->Set_Time_Array(times.get());
		}
			
        p->Lane_Loc = Load_Lane_ID;
        g_all_vehs.push_back({std::move(owner), p->Veh_ID, true, p});
        p->registration = &g_all_vehs.back();
        Lane_Array[Located_Link_ID][Load_Lane_ID]->Lane_Cell[Located_Cell_ID]->PutVehInCell(p);
		std::unique_lock<std::mutex> lck(in_vehicle_number);
		Total_Veh_Number++;
        ++generated_count;
        if (trial) {
            ++trial_departures;
            p->trial_origin_ordinal = ordinal;
            if (Located_Link_ID == coach_trial.target && ordinal == coach_trial.ordinal)
                coach_trial.subject = p->Veh_ID;
        }
		lck.release()->unlock();
	}
}

int COrigin::Get_Veh_Type()
{
	return 0;
}

bool COrigin::Is_It_Time()
{
	return Is_It_Time_Prob();        //generate vehs by given demand in XML file
}

bool COrigin::Is_It_Time_Prob()
{
	extern int Current_Demand;

	if (!Slider_Demand_or_Not)
	{
		if (Is_Real)
		{
			Demand--;
			return true;
		}
		else
		{
			Current_Demand = Get_Current_Demand();
		}
	}
	else
		Current_Demand = Current_Slider_Demand;

	bool flag = True_Or_False((double)Current_Demand / 60, 1000);   // the unit of demand is veh/min, here we convert it to probability in binomial distribution here by over 60
	return flag;
}

/*
bool COrigin::Is_It_Time_Headway()
{
	bool flag = false;
	extern int Current_Demand;

	if (simu_time >= this->Time_To_Generate_Veh)
	{
		Current_Demand = Get_Current_Demand();
		double lambda = (double)Current_Demand / 60;
		int head_way = Get_Headway(lambda);
		Time_To_Generate_Veh = simu_time + head_way;
	}

	return flag;
}
*/

bool COrigin::Is_It_Time_Time()
{
	return simu_time == 10;
}

int COrigin::Get_Current_Demand()
{
	if (Demand != -1)
	{
		return Demand;
	}
	if (G_Demand_Number == 0)
	{
		return 0;
	}

	extern int simu_time;
	extern int Start_Simu_Time;

	//all convert to seconds
	int x = simu_time + Start_Simu_Time;
	int xa = 0;
	int xb = 0;
	int ya = 0;
	int yb = 0;
	double y = 0;

	double e = 0;

	bool flag = false;     //true: current time falls into the given time interval

	int TIMES = 1000;

	for (int i = 0; i < G_Demand_Number - 1; i++)
	{
		xa = int(3600 * Demand_Array[i][0]);      //time in Demand_Array[i][0] is in hour
		xb = int(3600 * Demand_Array[i + 1][0]);
		ya = int(TIMES* Demand_Array[i][1]);   //the unit of demand is veh/min
		yb = int(TIMES* Demand_Array[i + 1][1]);

		if (x >= xa && x < xb)
		{
			flag = true;
			break;
		}
	}


	if (flag)    //two ends are a and b
	{
		//fixed part of demand
		double Fixed_Part = (x - xa)*(yb - ya) / (xb - xa) + ya;

		//random part of demand
		int ee = int(TIMES*e);
		int Rand_Part = 0;   //Get_Random_Number(-ee, ee);

		//demand
		y = Fixed_Part + Rand_Part;
		y = y / TIMES;
	}
	else
		y = 0;

	return int(y);
}


std::shared_ptr<Struct_Shortest_Path> COrigin::Get_Veh_SPI()
{
	return NULL;
}

int* COrigin::Get_Veh_Link_Time()
{
	return nullptr;
}


int COrigin::Get_Headway(double lambda)
{
	if (lambda < 0.000001)
	{
		return 1000000;
	}

	int Int_Headway = 0;
	int Max_Number = 10000;
	double ran = Get_Random_Number(0, Max_Number);
	ran = ran / Max_Number;
	double headway = -(1 / lambda) * log(ran);

	Int_Headway = int(headway + 0.5);
	if (Int_Headway == 0)
		Int_Headway++;

	return Int_Headway;
}

COrigin* COrigin::GetClassType(void)
{
	return this;
}