#pragma once
#include "Setting.h"
#include "Veh.h"
#include "Point.h"
class CVeh;
class CG2Detector;
class Cpoint;

class CCell
{
private:
	CVeh* Veh_p;

public:
	Cpoint center;
	Cpoint* Cell_Center = &center;
	int main_conflict = -1;
	int Cell_ID;
	std::vector<int> Conflict_Area_ID_Array;       //in a conflcit, -1 means not in a conflict
	CCell* Straight_Conflict_Cell;
	int Cross_Lane_ID;                            //the cell is in this cross lane.
	int Conflict_Area_ID_Amount;       //how many conflict area this cell is in.
	CG2Detector* pG2Detector;
public:
	CCell();
	CCell(double x, double y, int ID);
	virtual ~CCell();
	void Init_Cell();
	void PutVehInCell(CVeh* pVeh);
	bool IsVehInCell();
	CVeh* GetVehFromCell();

};
