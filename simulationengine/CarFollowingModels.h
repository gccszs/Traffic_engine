#pragma once
int Location_From_Gipps(int Cur_Loc, double Cur_Spd);
double Speed_From_Gipps(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed, double acceleration = 1.7, double deceleration = 3.0);
int Speed_From_VDR(int Veh_Loc, int Veh_Spd, int Last_FrontVeh_Loc, int Max_Speed);
int Location_From_VDR(int Cur_Loc, int Cur_Spd);

int Location_From_Newell(int CurX, int CurLeaderX, double Max_Speed);
double Speed_From_Newell(double CurLeaderV, double Max_Speed);
int Location_From_IDM(int Cur_Loc, double Cur_Spd);
double Speed_From_Standard_IDM(int position, double speed, int leader_position, double leader_speed, double speed_limit);
double Speed_From_IDM(int Veh_Loc, double Veh_Spd, int FrontVeh_Loc, double FrontVeh_Spd, double Max_Speed);
double Heaviside(double x);
