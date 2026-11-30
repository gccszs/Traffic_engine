#include "pch.h"
#include <iostream>
#include <fstream>
#include <sstream>
#include "EngineOut.h"
#include "Global.h"
using namespace std;

void vehicleOutFun(VehiclePersistantStruct* vehicleData)
{	
#ifdef _DEBUG
	std::ostringstream ss;
	ss.fill('0');
	//消息格式有变动 车辆出现在路口时 raodID变为crossID
	ss << getFormatTime();
	ss << " {\"simID\":" << vehicleData->simID
		<< ",\"stepNum\":" << vehicleData->stepNum
		<< ",\"vehicle\":{\"vehicleId\":" << vehicleData->vehicleID;
	if (vehicleData->inCrossFlag) {
		ss << ",\"crossID\":" << vehicleData->roadID;
		//ss << ",\"direction\":" << vehicleData->inCrossFlag;
	}
	else {
		ss << ",\"roadID\":" << vehicleData->roadID;
		//ss << ",\"direction\":" << vehicleData->inCrossFlag;
	}
	ss << ",\"speed\":" << vehicleData->speed
		<< ",\"acceleration\":" << vehicleData->acceleration
		<< ",\"xPosition\":" << vehicleData->xPosition
		<< ",\"yPosition\":" << vehicleData->yPosition << "}}";

	string out_path = getDefaultOutPath(2);
	writeDataToFile(ss.str(), out_path);
#endif // _DEBUG
}

void phaseOutFun(PhasePersistantStruct* phaseData)
{
#ifdef _DEBUG
	std::ostringstream ss;
	ss.fill('0');
	ss << getFormatTime();
	ss << " {\"simID\":" << phaseData->simID
		<< ",\"stepNum\":" << phaseData->stepNum
		<< ",\"phase\":{\"phaseId\":" << phaseData->phaseId
		<< ",\"xPosition\":" << phaseData->xPosition
		<< ",\"yPosition\":" << phaseData->yPosition
		<< ",\"color\":" << phaseData->color << "}}";

	string out_path = getDefaultOutPath(1);
	writeDataToFile(ss.str(), out_path);
#endif // _DEBUG
}

string getFormatTime()
{
	std::chrono::system_clock::time_point now = std::chrono::system_clock::now();
	std::time_t now_time_t = std::chrono::system_clock::to_time_t(now);
	std::tm* now_tm = std::localtime(&now_time_t);

	char buffer[128];
	int ret = strftime(buffer, sizeof(buffer), "[%Y/%m/%d %H:%M:%S", now_tm);

	std::ostringstream ss;
	ss.fill('0');

	std::chrono::milliseconds ms = std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()) % 1000;
	ss << buffer << "." << ms.count() << "]";

	return ss.str();
}

void writeDataToFile(string content, string file_path)
{
	ofstream OutFile;
	OutFile.open(file_path, ofstream::app);
	OutFile << content << endl;
	OutFile.close();
}

string getDefaultOutPath(int dir_num)
{
	string ret_path;
	switch (dir_num)
	{
	case 0:
		ret_path = "C:\\its\\simulationFile\\" + m_GSimID;
		break;
	case 1:
		ret_path = "phaseOutFile_" + m_GSimID + ".txt";
		break;
	case 2:
		ret_path = "vehicleOutFile_" + m_GSimID + ".txt";
		break;
	default:
		ret_path = "C:\\its\\simulationFile\\" + m_GSimID;
		break;
	}
	return ret_path;
}