#include "pch.h"
#include "G2Detector.h"

CG2Detector::~CG2Detector(void)
{

}

CG2Detector::CG2Detector(int Link_ID, int Lane_ID, int Cell_ID)
{
	this->Located_Link_ID = Link_ID;
	this->Located_Lane_ID = Lane_ID;
	this->Located_Cell_ID = Cell_ID;

	/*
	---------------------------------------------
	 Scan region <---  detector |
	---------------------------------------------
	*/
	for (int i = 0; i < SCAN_REGION; i++)
		Scan_Region[i] = Lane_Array[Located_Link_ID][Located_Lane_ID]->Lane_Cell[Located_Cell_ID - i];

	for (int i = 0; i < SCAN_REGION; i++)
	{
		Veh_In_Scan_Last_Time[i] = NULL;
		Veh_In_Scan_This_Time[i] = NULL;
		Passed_Veh[i] = NULL;
	}

	Record_Frequency = NCURVE_RECORD_FREQ;
	Arrival_Count = 0;
	Mean_Speed = 0;
	Veh_Number = 0;

	string strLink;
	string strLane;
	string strCell;
	strLink = std::to_string(Located_Link_ID);
	strLane = std::to_string(Located_Lane_ID);
	strCell = std::to_string(Located_Cell_ID);
	Detector_ID = strLink + "." + strLane + "." + strCell;

	//convert from string to char*
	string str;
	str = "G2Detector(" + Detector_ID + ").csv";
	int Length = str.size() + 1;
	Data_File_Name = new char[Length];
	strncpy(Data_File_Name, str.c_str(), Length);
}