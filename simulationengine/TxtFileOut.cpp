#include "pch.h"
#include <iostream>
#include <fstream>
#include "constanceStruct.h"
using namespace std;

void vehicleOutFun(VehiclePersistantStruct* vehicleData)
{
	ofstream vehicleOutFile;

	vehicleOutFile.open("D:\\vehicleDataFile.txt", ofstream::app);
	// 这一句是将信息输出到窗口，用于测试
	//printf("{\"simID\":%s,\"stepNum\":%u,\"vehicle\":{\"vehicleID\":%u,\"roadID\":%u,\"speed\":%f,\"acceleration\":%f,\"xPosition\":%f,\"yPosition\":%f}}",
	//	vehicleData->simID, vehicleData->stepNum, vehicleData->vehicleID, vehicleData->roadID, vehicleData->speed,
	//	vehicleData->acceleration, vehicleData->xPosition, vehicleData->yPosition);

	vehicleOutFile << "{\"simID\":" << vehicleData->simID
		<< ",\"stepNum\":" << vehicleData->stepNum
		<< ",\"vehicle\":{\"vehicleId\":" << vehicleData->vehicleID
		<< ",\"roadID\":" << vehicleData->roadID
		<< ",\"speed\":" << vehicleData->speed
		<< ",\"acceleration\":" << vehicleData->acceleration
		<< ",\"xPosition\":" << vehicleData->xPosition
		<< ",\"yPosition\":" << vehicleData->yPosition << "}}" << endl;

	vehicleOutFile.close();
}

void phaseOutFun(PhasePersistantStruct* phaseData)
{
	ofstream phaseOutFile;

	phaseOutFile.open("D:\\phaseDataFile.txt", ofstream::app);
	// 这一句是将信息输出到窗口，用于测试
	//printf("{\"simID\":%s,\"stepNum\":%u,\"phase\":{\"phaseId\":%u,\"xPosition\":%f,\"yPosition\":%f,\"color\":%u}}",
	//		phaseData->simID, phaseData->stepNum, phaseData->phaseId, phaseData->xPosition, phaseData->yPosition, phaseData->color);
	
	phaseOutFile << "{\"simID\":" << phaseData->simID 
			 << ",\"stepNum\":" << phaseData->stepNum
			 << ",\"phase\":{\"phaseId\":" << phaseData->phaseId
			 << ",\"xPosition\":" << phaseData->xPosition
			 << ",\"yPosition\":" << phaseData->yPosition
			 << ",\"color\":" << phaseData->color << "}}" << endl;
	
	phaseOutFile.close();
}

void phaseInBuffer(CString str)
{
	ofstream phaseOutFile;
	phaseOutFile.open("D:\\phaseDataFile.txt", ofstream::app);

	phaseOutFile << str << endl;

	phaseOutFile.close();
}

void vehicleInBuffer(CString str)
{
	ofstream vehicleOutFile;
	vehicleOutFile.open("D:\\vehicleDataFile.txt", ofstream::app);

	vehicleOutFile << str << endl;

	vehicleOutFile.close();
}