#include "pch.h"
#include "Setting.h"
#include <math.h>
#include <cmath>
#include "Global.h"
#include "CarFollowingModels.h"

int Location_From_Gipps(int Cur_Loc, double Cur_Spd)
{
	//Eular method is used, and h=1;
	int Next_Loc = int(Cur_Loc + Cur_Spd);
	return Next_Loc;
}

double Speed_From_Gipps(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed)
{
	///////////////////////
	//parameters
	const double tau = 1.0;
	if (!std::isfinite(Max_Speed) || Max_Speed <= 0 ||
		!std::isfinite(Veh_Spd) || Veh_Spd < 0 ||
		!std::isfinite(FrontVeh_Spd) || FrontVeh_Spd < 0 || FrontVeh_Loc <= Veh_Loc) return 0.0;
	double Vmax = Max_Speed;   //free flow speed
	double A = 1.7;               //Acceleration: 1.7m/s^2            
	double B = 3.0;             //the estimated breaking parameter: 3.0m/s^2                 
	double B0 = 2.8;           //the actual braking parameter: 2.8m/s^2                    
	double THETA = 0.5;       // theta is safety margin parameter, gipps sets theta equals one-half of tao   
	double S0 = VEHICLE_LENGTH;     //here is 7m       //veh length of the (first) veh : 6.5m

	double v = Veh_Spd;
	double vleader = FrontVeh_Spd;
	double s = double(FrontVeh_Loc) - double(Veh_Loc);
	double x = B * B * (tau / 2 + THETA) * (tau / 2 + THETA) + B * (2 * (s - S0) - tau * v + vleader * vleader / B0);
	if (x < 0) x = 0;
	double y = pow(x, 0.5);
	//Vfree= v + 2.5*a*tau*(1 - v/Vmax)*(0.025 + v/Vmax)^0.5;
	//Vcong= -B*(tau/2 + THETA) + (B^2*(tau/2 + THETA)^2 + B*(2*(s - S0) - tau*v + vleader^2/B0))^0.5;
	double Vfree = v + 2.5 * A * tau * (1 - v / Vmax) * pow((0.025 + v / Vmax), 0.5);
	double Vcong = -B * (tau / 2 + THETA) + y;   //1.73

	Vfree = ceil(Vfree);
	Vcong = floor(Vcong);

	double VV = std::fmin(Vfree, Vcong);

	if (VV < 0)
		VV = 0;

	return std::fmax(0.0, std::fmin(VV, Max_Speed));
}


int Speed_From_VDR(int Veh_Loc, int Veh_Spd, int Last_FrontVeh_Loc, int Max_Speed)
{
	////////////////////////////////////////////////////////
	// 	Step 0: determination of the randomization parameter p(v)
	// 		For standing cars (v = 0) one has p(v = 0)=p2 .
	// 		For moving cars ,(v>0) the randomization is chosen as p(v)=p.
	if (Max_Speed <= 0 || Last_FrontVeh_Loc <= Veh_Loc) return 0;
	Veh_Spd = (Veh_Spd < 0) ? 0 : Get_Min_Value(Veh_Spd, Max_Speed);
	double pv;
	double p2 = CA_P2;
	double p = CA_P;
	if (Veh_Spd == 0)
		pv = p2;
	else
		pv = p;

	////////////////////////////////////////////////////////
	// Step 1: acceleration
	// All cars that have not already reached the maximal velocity vmax acceleration by one unit: v -> v+1
	if (Veh_Spd < Max_Speed)
		Veh_Spd++;

	////////////////////////////////////////////////////////
	// 	Step 2: safety distance
	// 		If a car has d empty cells in front of it and is its velocity v (after step 1) larger then d, then it reduces the velocity to d:
	// 		v -> min{d,v}
	double d = double(Last_FrontVeh_Loc) - double(Veh_Loc) - 1.0;
	if (d < Veh_Spd) Veh_Spd = static_cast<int>(d);

	// 	Step 3: randomization
	// 		With probability p, the velocity is reduced by one unit (if v after step 2):v -> v-1
	if (Veh_Spd != 0)
		if (True_Or_False(pv, 100))
			Veh_Spd--;

	// 	Step 4: driving
	// 		After steps 1-3 the new velocity vn for each car n has been determined forward by vn cells: xn -> xn+vn.

	return Veh_Spd;
}

int Location_From_VDR(int Cur_Loc, int Cur_Spd)
{
	int This_Time_Location = Cur_Spd + Cur_Loc;
	return This_Time_Location;
}

int Location_From_IDM(int Cur_Loc, double Cur_Spd)
{
	//Eular method is used, and h=1;
	int Next_Loc = int(Cur_Loc + Cur_Spd);
	return Next_Loc;
}

double Speed_From_IDM(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed)
{
	if (!std::isfinite(Max_Speed) || Max_Speed <= 0 ||
		!std::isfinite(Veh_Spd) || Veh_Spd < 0 ||
		!std::isfinite(FrontVeh_Spd) || FrontVeh_Spd < 0 || FrontVeh_Loc <= Veh_Loc) return 0.0;
	double Vmax = Max_Speed;   //free flow speed
	double A = 1.7;                         //Acceleration: 1.7m/s^2
	double B = 3.0;                       //the estimated breaking parameter: 3.0m/s^2
	double T = 1.5;                       //time headway---1.5(s)
	double s0 = VEHICLE_LENGTH;                        //minimum gap---2(m)
	double index = 4;						// index of acceleration

	double dv = Veh_Spd - FrontVeh_Spd;
	double v = Veh_Spd;
	double s = double(FrontVeh_Loc) - double(Veh_Loc);
	double sb = Veh_Spd - B;

	double Ssafe = s0 + v * T + v * dv / (2 * sqrt(A * B));

	double Aspeed = A * (1 - pow((Veh_Spd / Vmax), index)) * 0.5;
	double Ad = A * (std::tanh(Heaviside(s - Ssafe))) * 0.5;
	double Asafe = B * pow((Ssafe / s), 2) * (Heaviside(dv) + Heaviside(sb - s));

	double Next_Speed = Veh_Spd + Aspeed + Ad - Asafe;

	if (Next_Speed > Vmax)
		Next_Speed = Vmax;
	else if (Next_Speed <= 0)
		Next_Speed = 0.0;
	else
		Next_Speed = floor(Next_Speed);

	return Next_Speed;
}

double Speed_From_Standard_IDM(int position, double speed, int leader_position, double leader_speed, double speed_limit)
{
    if (!std::isfinite(speed_limit) || speed_limit <= 0 || !std::isfinite(speed) || speed < 0 ||
        !std::isfinite(leader_speed) || leader_speed < 0) return 0;
    constexpr double acceleration = 1.7, braking = 3.0, headway = 1.5, minimum_gap = 2.0;
    const double gap = double(leader_position) - double(position) - VEHICLE_LENGTH;
    if (gap <= 0) return 0;
    const double closing_speed = speed - leader_speed;
    const double desired_gap = minimum_gap + std::fmax(0.0, speed * headway +
        speed * closing_speed / (2 * std::sqrt(acceleration * braking)));
    const double dv = acceleration * (1 - std::pow(speed / speed_limit, 4) - std::pow(desired_gap / gap, 2));
    return std::fmax(0.0, std::fmin(speed_limit, speed + dv));
}

double Heaviside(double x)
{
	return x <= 0.0 ? 0.0 : 1.0;
}


int Location_From_Newell(int CurX, int CurLeaderX, double Max_Speed)    //t-tao or t-1 is current time, t is next step
{
	double u = Max_Speed;    //FREE_FLOW_SPEED
	double w = WAVE_SPEED;
	double k = MAX_DENSITY;

	//	double tao= 1;
	double delta = 1.0;

	double Xfree = CurX + u;
	double Xcong = CurLeaderX - delta;

	int XX = int(Get_Min_Value(Xfree, Xcong));

	return XX;
}


double Speed_From_Newell(double CurLeaderV, double Max_Speed)
{
	if (!std::isfinite(Max_Speed) || Max_Speed <= 0 ||
		!std::isfinite(CurLeaderV) || CurLeaderV < 0) return 0.0;
	double Vfree = Max_Speed;
	double Vcong = CurLeaderV;

	Vfree = ceil(Vfree);
	Vcong = floor(Vcong);

	double VV = std::fmin(Vfree, Vcong);

	return std::fmax(0.0, std::fmin(VV, Max_Speed));
}
