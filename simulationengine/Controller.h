#pragma once
#include "pch.h"
#include "Setting.h"
#include "Phase.h"
#include "Communicator.h"
#include "Detector.h"
#include "Structure.h"
#include "SignalControl.h"
#include <string>
#include <vector>
/*
	Controller，个人理解为信号灯控制系统
	Controller的关联和依赖关系如下，可见其关联项有Struct_Control、Struct_Control_Received等，
	其依赖项有CPhase、CDetector
*/
class CController
{
private:
	CPhase* Phase_Array[MAX_PHASE_NUMBER];
	SafeSignalControl external_signal_;
	bool External_Phase_Is_Valid(int slot, std::string* reason = nullptr) const;
public:
	int Cross_ID;
	int Phase_Number;//相位数
	Struct_Control_Received Received_Control_Info;//Struct_Control_Received 目前？
	Struct_Control_Received Received_Control_Info_0;  //buffer 
	Struct_Control Current_Control_Info;//Struct_Control包含crossId、周期、相位信息
	Struct_Control Init_Control_Info;
	int Last_Refresh_Time;//可能是记录最后一次相位改变的时间
	/*
		one intersection is connected with at most 4 links, and each link has 3 detectors at most
		每个路口最多有4个Link，MAX_ENTER_LINK初始默认为4
		Detector即信号灯，MAX_DETECTOR_NUMBER默认为3
	*/
	CDetector* Detector_Under_Control[MAX_ENTER_LINK][MAX_DETECTOR_NUMBER]; //见上面
	int Cycle_Number;//相位周期个数
	Struct_Update_Data Update_Data;//关于Controller和车道数据的更新
	TranStruct_MBC_Detector tran_mbc_detector;//
	int Start_Time;    //start time of current control type
	int Last_Update_Time;

	CController(int cross_id, int phase_amount);
	virtual ~CController();
	int Add_Phase(CPhase* Phase);
	int Set_Phases_Cycle_Time(int Phase_ID, int New_Cycle_Time);
	int Set_Phases_Green_Start_Time(int Phase_ID, int New_Green_Start_Time_Percent);
	int Set_Phases_Green_Percent(int Phase_ID, int New_Green_Percent);
	int Link_in_Phase_or_Not(int Phase_ID, int Link_ID);
	CPhase* Get_Phase(int Phase_ID);
	void Update_Control_Info(); //修改Controller信息
	void Generate_Point_Control_Strategy();
	bool Refresh_or_Not();
	void Update_Phase();
	void Controller_Run();
	bool Request_External_Phase(int phase_id, int now, std::string& reason);
	ExternalSignalState Get_External_Signal_State(int now) const;
	std::vector<int> Get_External_Phase_Actions(int now, bool include_temporarily_unavailable = false) const;
	void Calculate_Upload_Data();
	//void Save_Update_Data();
	void Calculate_Controller_Update_Data();
	//TODO:统计功能未实现
	//void Calculate_Lane_Update_Data();
	//void Send_Data(SOCKET sendSocket, SOCKADDR_IN addrTo);
	void Clear_Tran_MBC();
	bool Update_or_Not();
	//void Reset_Detector();
	int New_Phase_Start_or_Not();
	int Get_Veh_Sum(int Link_ID, int Lane_ID, int Smaller_Cell_ID, int Bigger_Cell_ID);
	//int Get_Delay_Time(int Link_ID, int Lane_ID);

};