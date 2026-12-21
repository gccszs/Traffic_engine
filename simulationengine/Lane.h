#pragma once

#include "Setting.h"
#include "Phase.h"
#include "Point.h"
#include <vector>

class CCell;
struct Struct_BaseLine;

class CLane
{
public:
	CLane();
	virtual ~CLane();
	void Set_Value(Cpoint, Cpoint);
	//void Set_Curve_Value(std::vector<Cpoint>&,double); //by wayne
	void Set_Curve_Value(Cpoint, Cpoint, Struct_BaseLine& sb, int lane_number);
	void Set_Directed_Value(const Struct_BaseLine& baseline, int lane, double width);
private:
	int Set_Lane_Cell(Cpoint, Cpoint);
	//int Set_Curve_Lane_Cell(std::vector<Cpoint>&,double,int);  //by wayne
	int Set_Curve_Lane_Cell(Cpoint, Cpoint, Struct_BaseLine& sb, int lane_number);
	Cpoint* Set_Curve_Lane_Element_Cell(Cpoint*, Cpoint, double deltax, double deltay, int& element_cell_number);
public:
	int Lane_ID;
	int Cell_Number;
	std::vector<CCell*> Lane_Cell;
    std::vector<int> connectors; // local to the junction at the end of this lane
	bool Left_Turn;                                               //true: left turn     false: no left turn
	bool Straight_Turn;                                         //true or false
	bool Right_Turn;                                            //true or false
	int Prohibit_Change_Lane_Cell_ID;
	CPhase* Phase;                                                //phase is on a lane; i.e., a lane contain a phase
};
