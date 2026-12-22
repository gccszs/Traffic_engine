#include <memory>
#pragma once
#include "Structure.h"
#include "VehicleGenerating.h"
#include "Setting.h"
#include <memory>
#include <fstream>

class COrigin
{
public:
	COrigin(int Located_Link_ID, int Located_Cell_ID, int Demand, bool Is_Real);   //if demand=-1, then it is dynamic demand, otherwise the demand is a constant number, the value of demand
	~COrigin(void);

public:
	int trial_departures = 0;
    std::size_t generated_count = 0;
    int next_entry_lane = 0;
	int Located_Link_ID;
	int Located_Cell_ID;
	int Demand;
	bool Is_Real;//是否是实时数据产生的源点
	int Time_To_Generate_Veh;

	double Next_Vehicle_Epoch;
	std::unique_ptr<VehGeneratingInterval> Gen_Interval;

	int Online_Flag = 0;
	std::string Online_Input_Path = "";

public:
	void Produce_Veh();
	int Get_Current_Demand();
	int Get_Load_Lane_ID();
	int Get_Headway(double lambda);
	int Get_Veh_Type();
	void Set_Vihecle_Gen_Model(std::unique_ptr<VehGeneratingInterval>&& Interval);
	virtual std::shared_ptr<Struct_Shortest_Path> Get_Veh_SPI();
	virtual int* Get_Veh_Link_Time();
	void Set_Online_Input_Flag(int f);	
	void Set_Online_Input_Path(std::string input_Path);	
	bool Is_It_Time();
	bool Is_It_Time_Prob();
	bool Is_It_Time_Headway();
	bool Is_It_Time_Time();

	virtual COrigin* GetClassType(void);

};
