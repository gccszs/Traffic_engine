// Controller.cpp: implementation of the CController class.
//
//////////////////////////////////////////////////////////////////////
#include "pch.h"
#include "Controller.h"
#include "Global.h"
#include <cmath>
#include "Setting.h"
//#include "TrafficMessageBox.h"

//////////////////////////////////////////////////////////////////////
// Construction/Destruction
//////////////////////////////////////////////////////////////////////

CController::CController(int cross_id, int phase_amount)
{
	int i;
	int j;
	Cross_ID = cross_id;
	Phase_Number = phase_amount;
	Last_Refresh_Time = 0;
	Cycle_Number = 0;
	Last_Update_Time = -1;
	Start_Time = 0;
    external_signal_.set_clearance_check([this]() {
        for (const auto& info : g_all_vehs) {
            if (info.is_in_network && info.p_veh &&
                ((info.p_veh->is_in_cross && info.p_veh->cross_id == Cross_ID) || info.p_veh->MergeTailInCross(Cross_ID)))
                return false;
        }
        return true;
    });

	for (i = 0; i < MAX_PHASE_NUMBER; i++)
		Phase_Array[i] = NULL;					//Phase_Array是再Controller.h中声明的相位数组，长度为6

	for (i = 0; i < MAX_ENTER_LINK; i++)
		for (j = 0; j < MAX_DETECTOR_NUMBER; j++)
			Detector_Under_Control[i][j] = NULL;	//每个Link有3个信号灯

	//initial Current_Control_Info初始化当前控制系统，不太理解为什么当前的还需要初始化
	Current_Control_Info.Cross_ID = -1;			//Current_Control_Info是一个Struct_Control结构体
	Current_Control_Info.Cycle_Time = -1;
	for (i = 0; i < MAX_PHASE_NUMBER; i++)
	{
		Current_Control_Info.Phase_Info_Array[i].Green_Percent = -1;
		Current_Control_Info.Phase_Info_Array[i].Green_Start_Time_Percent = -1;
		Current_Control_Info.Phase_Info_Array[i].Phase_ID = -1;
	}

	//initial Init_Control_Info 
	Init_Control_Info.Cross_ID = -1;
	Init_Control_Info.Cycle_Time = INIT_CONTROL_CYCLE;//默认30
	for (i = 0; i < MAX_PHASE_NUMBER; i++)
	{
		Init_Control_Info.Phase_Info_Array[i].Green_Percent = ALL_GREEN;  ////最初时，绿灯所占的比例为100%
		Init_Control_Info.Phase_Info_Array[i].Green_Start_Time_Percent = START_TIME_ALL_GREEN;
		Init_Control_Info.Phase_Info_Array[i].Phase_ID = i;
	}

	memset((char*)&Received_Control_Info, -1, sizeof(Received_Control_Info));
	memset((char*)&Received_Control_Info_0, -1, sizeof(Received_Control_Info_0));
	Clear_Tran_MBC();
}

CController::~CController()
{

}


int CController::Add_Phase(CPhase* Phase)
{
	if (!Phase || external_signal_.enabled()) return -1;
	int i;
	for (i = 0; i < MAX_PHASE_NUMBER; i++)
	{
		if (Phase_Array[i] == NULL)
		{
			Phase_Array[i] = Phase;
			Phase->external_signal_ = &external_signal_;
			Phase->external_phase_slot_ = i;
			return 1;
		}
	}
	return -1;
}


int CController::Set_Phases_Cycle_Time(int Phase_ID, int New_Cycle_Time)
{
	Phase_Array[Phase_ID]->Set_Cycle_Time(New_Cycle_Time);
	Phase_Array[Phase_ID]->Set_Phase_Last_Refresh_Time();
	return 1;
}


int CController::Set_Phases_Green_Start_Time(int Phase_ID, int New_Green_Start_Time_Percent)
{
	if (Phase_Array[Phase_ID] != NULL)
	{
		Phase_Array[Phase_ID]->Set_Green_Start_Time(New_Green_Start_Time_Percent);
		return 1;
	}
	else
		return -1;
}


int CController::Set_Phases_Green_Percent(int Phase_ID, int New_Green_Percent)
{
	if (Phase_Array[Phase_ID] != NULL)
	{
		Phase_Array[Phase_ID]->Set_Green_Percent(New_Green_Percent);
		return 1;
	}
	else
		return -1;
}



int CController::Link_in_Phase_or_Not(int Phase_ID, int Link_ID)
{
	int j;

	for (j = 0; j < LINK_IN_ONE_PHASE; j++)
	{
		if (Phase_Array[Phase_ID]->Connect_Link_Array[j] == Link_ID)
		{
			return 1;
		}
	}
	return -1;
}


CPhase* CController::Get_Phase(int Phase_ID)
{
	if (Phase_ID < 0 || Phase_ID >= MAX_PHASE_NUMBER) return nullptr;
	return Phase_Array[Phase_ID];
}

void CController::Generate_Point_Control_Strategy()
{
	//set Current_Control_Info directly
	// 	Current_Control_Info.Phase_Info_Array[0].Green_Percent=30;
	// 	Current_Control_Info.Phase_Info_Array[0].Green_Start_Time_Percent = 0;
	// 	Current_Control_Info.Phase_Info_Array[0].Phase_ID = 0;
	// 
	// 	Current_Control_Info.Phase_Info_Array[1].Green_Percent=20;
	// 	Current_Control_Info.Phase_Info_Array[1].Green_Start_Time_Percent=30;
	// 	Current_Control_Info.Phase_Info_Array[1].Phase_ID=1;
	// 
	// 	Current_Control_Info.Phase_Info_Array[2].Green_Percent=100;
	// 	Current_Control_Info.Phase_Info_Array[2].Green_Start_Time_Percent = 0;
	// 	Current_Control_Info.Phase_Info_Array[2].Phase_ID=2;
	// 
	// 	Current_Control_Info.Phase_Info_Array[3].Green_Percent=30;
	// 	Current_Control_Info.Phase_Info_Array[3].Green_Start_Time_Percent=50;
	// 	Current_Control_Info.Phase_Info_Array[3].Phase_ID=3;
	// 
	// 	Current_Control_Info.Phase_Info_Array[4].Green_Percent=20;
	// 	Current_Control_Info.Phase_Info_Array[4].Green_Start_Time_Percent=80;
	// 	Current_Control_Info.Phase_Info_Array[4].Phase_ID=4;
	// 
	// 	Current_Control_Info.Phase_Info_Array[5].Green_Percent=100;
	// 	Current_Control_Info.Phase_Info_Array[5].Green_Start_Time_Percent = 0;
	// 	Current_Control_Info.Phase_Info_Array[5].Phase_ID=5;
}

void CController::Update_Control_Info()
{
	extern char Current_Control_Type;

	switch (Current_Control_Type)
	{
	case 'P':    //point control
		if (simu_time == Start_Time)  //first time
		{
			Init_Control_Info.Cross_ID = Cross_ID;
			Current_Control_Info = Init_Control_Info;
		}
		// 当在仿真中更改信号控制方案后，新的信号方案会在当前信号方案周期结束后生效
		else if (Change_Signal_Or_Not == true && simu_time % Current_Control_Info.Cycle_Time == 0)
		{
			Init_Control_Info.Cross_ID = Cross_ID;
			Current_Control_Info = Init_Control_Info;

			//更新后将Change_Signal_Or_Not置为false
			Change_Signal_Or_Not = false;
		}
		else
		{
			// Generate_Point_Control_Strategy();  
		}
		break;

	case 'R':    //regional control update
		Generate_Point_Control_Strategy();
		if (Received_Control_Info.Cycle_Time != -1)  //means new data has been ready, update
		{
			if (Cross_ID != Received_Control_Info.Cross_ID)
				printf("Data doesn't match the controller ID");
			Current_Control_Info.Cycle_Time = Received_Control_Info.Cycle_Time;
			Received_Control_Info = Received_Control_Info_0;
			memset((char*)&Received_Control_Info_0, -1, sizeof(Received_Control_Info_0));
		}
		break;
	}

	Cycle_Number++;
	Last_Refresh_Time = simu_time;
}

bool CController::Refresh_or_Not()
{
	//first time of region, point control || reach cycle time 
	if (simu_time == Start_Time || (simu_time - Last_Refresh_Time == Current_Control_Info.Cycle_Time))
	{
		return true;
	}
	// 当更改信号方案时，执行Update_Phase()
	else if (Change_Signal_Or_Not == true && simu_time % Current_Control_Info.Cycle_Time == 0)
	{
		return true;
	}
	else
	{
		return false;
	}
}

void CController::Update_Phase()
{//update traffic light states -- added by wayne
	int i;
	int Phase_ID;
	for (i = 0; i < MAX_PHASE_NUMBER; i++)
	{
		//match or not
		if (Current_Control_Info.Phase_Info_Array[i].Phase_ID != -1 && Phase_Array[i] == NULL
			|| Current_Control_Info.Phase_Info_Array[i].Phase_ID == -1 && Phase_Array[i] != NULL)
		{
			printf("phase data does not match the number");
		}

		if (Phase_Array[i] != NULL)
		{
			extern char Current_Control_Type;
			if (Current_Control_Info.Cycle_Time == 0)
			{
				char a = Current_Control_Type;
			}
			const auto& plan = Current_Control_Info.Phase_Info_Array[i];
			Phase_ID = plan.Phase_ID;
			if (Current_Control_Type == 'P' && plan.Green_Duration_Steps >= 0) {
				Phase_Array[i]->Set_Fixed_Window(Current_Control_Info.Cycle_Time, plan.Green_Start_Step,
					plan.Green_Duration_Steps);
				continue;
			}
			Set_Phases_Cycle_Time(Phase_ID, Current_Control_Info.Cycle_Time);
			Set_Phases_Green_Percent(Phase_ID, Current_Control_Info.Phase_Info_Array[i].Green_Percent);
			Set_Phases_Green_Start_Time(Phase_ID, Current_Control_Info.Phase_Info_Array[i].Green_Start_Time_Percent);
		}
		else
			break;
	}
}

//void CController::Send_Data(SOCKET sendSocket, SOCKADDR_IN addrTo)
//{
//	WSABUF wsabuf;
//	DWORD dwSend;
//	int len;
//
//	len = sizeof(tran_mbc_detector);
//	wsabuf.buf = (char*)&tran_mbc_detector;
//	wsabuf.len = len;
//	if (SOCKET_ERROR == WSASendTo(sendSocket, &wsabuf, 1, &dwSend, 0, (SOCKADDR*)&addrTo, sizeof(SOCKADDR), NULL, NULL))
//	{
//		int Error_ID = WSAGetLastError();
//		printf("#failed in sending data"));
//	}
//
//}

bool CController::Update_or_Not()
{
	int Result = New_Phase_Start_or_Not();
	if (Result != -1 && Last_Update_Time - simu_time != 0)
	{
		Last_Update_Time = simu_time;
		return true;
	}
	else
	{
		return false;
	}
	/*
		//upload data by cycle
		simu_time - Last_Refresh_Time == Current_Control_Info.Cycle_Time

		////////////////////////
		int Time_in_This_Cycle= simu_time-Last_Refresh_Time;
		int Time_Red_to_Green;

		for (int i = 0; i<MAX_PHASE_NUMBER; i++)
		{
			if (Phase_Array[i]!=NULL)
			{
				Time_Red_to_Green= Phase_Array[i]->Green_Start_Time;
				if (Phase_Array[i]->Green_Percent!=100 )
					if (Time_Red_to_Green==Time_in_This_Cycle)
						return true;
			}
		}
		return false;
	*/
}

int CController::New_Phase_Start_or_Not()
{
	int Time_Red_to_Green;
	int Time_in_This_Cycle = simu_time - Last_Refresh_Time;
	int Phase_ID;

	for (int i = 0; i < MAX_PHASE_NUMBER; i++)
	{
		if (Phase_Array[i] != NULL)
		{
			Time_Red_to_Green = Phase_Array[i]->Green_Start_Time;   //red-->green
			if (Phase_Array[i]->Green_Percent != 100)
				if (Time_Red_to_Green == Time_in_This_Cycle)
				{
					Phase_ID = i;
					return i;
				}
		}
	}
	return -1;
}

void CController::Controller_Run()
{
	if (external_signal_.enabled()) { external_signal_.state(simu_time); return; } // Tick external safety schedule.
	extern char Current_Control_Type;
	//TODO:等待王威大佬Communicator类的完成
	//extern CCommunicator* communicator;
	//extern bool Switch_Detector;

	switch (Current_Control_Type)
	{
	case 'N':  //no control 
		break;

	case 'P':                                  //point control 
		if (Refresh_or_Not())
		{
			Update_Control_Info();            //generate point control strategy 
			Update_Phase();
		}
		break;

	case 'R':                                  //regional control
		if (Refresh_or_Not())
		{
			Update_Control_Info();
			if (Current_Control_Info.Cycle_Time == -1)
			{
				printf("#No regional control data");
				return;
			}
			Update_Phase();
		}
		break;
	}

	// TODO 计算统计数据（师兄们这里没做完）
	//if (Switch_Detector && Current_Control_Type != 'N')
	//{
	//	if (true == Update_or_Not())
	//	{
	//		//Calculate_Lane_Update_Data();
	//		/*Save_Update_Data();
	//		Send_Data(communicator->DetectorSock, communicator->DetectorAddrTo );            //send traffic flow data from detector
	//		Clear_Tran_MBC();                                                                //clear tran_traffic_flow in communicator
	//		Reset_Detector();*/
	//	}
	//}
}


void CController::Clear_Tran_MBC()
{
	memset((char*)&tran_mbc_detector, -1, sizeof(tran_mbc_detector));
	memset((char*)&Update_Data, -1, sizeof(Update_Data));
}
//void CController::Reset_Detector()
//{
//	for (int i = 0;i<MAX_ENTER_LINK;i++)
//	{
//		for (int j = 0; j<MAX_DETECTOR_NUMBER;j++)
//		{
//			if(Detector_Under_Control[i][j]!=NULL)
//			{
//				Detector_Under_Control[i][j]->Reset_Detector_Info();
//			}
//		}
//	}
//}

void CController::Calculate_Upload_Data()
{

}


//void CController::Save_Update_Data()
//{
//
//	extern CCommunicator *communicator;
//
//	Update_Data.Area_ID= 0;
//	Update_Data.Cross_ID= htonl(Cross_ID);
//
//	Calculate_Controller_Update_Data();
//	Calculate_Lane_Update_Data();
//	
//	tran_mbc_detector.MessageHead = 0x68;	
//	tran_mbc_detector.SystemMark = 0;
//	tran_mbc_detector.DataLength= htonl( sizeof(Update_Data) );
//	tran_mbc_detector.update_data_info= Update_Data;
//	tran_mbc_detector.MessageEnd = 0x18;	
//}

void CController::Calculate_Controller_Update_Data()
{
	extern char Current_Control_Type;
	unsigned char Char_New_Start_Phase_ID = -1;
	int Int_New_Start_Phase_ID = -1;
	int New_Phase_Time = 0;

	Int_New_Start_Phase_ID = New_Phase_Start_or_Not();

	Char_New_Start_Phase_ID = (char)Int_New_Start_Phase_ID;
	if (Int_New_Start_Phase_ID == -1)
		printf("Error---CController::Calculate_Controller_Update_Data()");
	else
		New_Phase_Time = (int)(Phase_Array[Int_New_Start_Phase_ID]->Green_Percent * Current_Control_Info.Cycle_Time / 100);

	Update_Data.controllor_update_info.Current_Time[0] = htonl(2008);
	std::cout << "htonl(2008) = " << htonl(2008) << std::endl;
	Update_Data.controllor_update_info.Current_Time[1] = htonl(8);
	Update_Data.controllor_update_info.Current_Time[2] = htonl(27);
	Update_Data.controllor_update_info.Current_Time[3] = htonl(1);
	Update_Data.controllor_update_info.Current_Time[4] = htonl(1);
	Update_Data.controllor_update_info.Current_Time[5] = htonl(simu_time % 60);
	Update_Data.controllor_update_info.Simu_Time = htonl(simu_time);
	Update_Data.controllor_update_info.Cycle_Number = htonl(Cycle_Number);
	Update_Data.controllor_update_info.Phase_ID = Char_New_Start_Phase_ID;
	Update_Data.controllor_update_info.Phase_Time = New_Phase_Time;
	Update_Data.controllor_update_info.Effective_Green_Time = 0;
	Update_Data.controllor_update_info.Control_Type = Current_Control_Type;
	Update_Data.controllor_update_info.Is_Control_Good = 0;
	Update_Data.controllor_update_info.Is_Detector_Good = 0;
	Update_Data.controllor_update_info.Is_Loop_Good = 0;

}

int CController::Get_Veh_Sum(int Link_ID, int Lane_ID, int Smaller_Cell_ID, int Bigger_Cell_ID)
{
	int theSum = 0;

	//for (int i=Bigger_Cell_ID; i> Smaller_Cell_ID; i--)
	//{
	//	if(Lane_Array[Link_ID][Lane_ID]->Lane_Cell[i]->IsVehInCell()==true)
	//	{
	//		theSum++;
	//	}
	//}
	return theSum;
}
//
//int CController::Get_Delay_Time(int Link_ID, int Lane_ID)
//{
//	int Average_Delay_Time = 0;
//	
//	switch (Lane_ID)
//	{
//	case 0:
//		Average_Delay_Time = Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_0;
//
//		Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_0 = 0;	
//		Link_Array[Link_ID]->Detector_Array[0]->Veh_Sum_0 = 0;
//		break;
//
//	case 1:
//		Average_Delay_Time = Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_1;
//
//		Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_1 = 0;
//		Link_Array[Link_ID]->Detector_Array[0]->Veh_Sum_1 = 0;
//		break;
//
//	case 2:
//		Average_Delay_Time = Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_2;
//
//		Link_Array[Link_ID]->Detector_Array[0]->Average_Delay_Time_2 = 0;
//		Link_Array[Link_ID]->Detector_Array[0]->Veh_Sum_2 = 0;
//		break;
//
//	}
//
//	return Average_Delay_Time;
//
//}

//void CController::Calculate_Lane_Update_Data()
//{
//	int i = 0;
//	int j;
//	int Queue_Length_0_for_Control;
//	int Queue_Length_1_for_Control;  
//	int Queue_Length_2_for_Control;  
//	int Queue_Length_0_for_Guidance; 
//	int Queue_Length_1_for_Guidance;  
//	int Queue_Length_2_for_Guidance; 
//	int Queue_Delay_Time_0;
//	int Queue_Delay_Time_1;
//	int Queue_Delay_Time_2;
//	int a,b,c,d,e,f;
//	char hh,ii,jj;
//	int Link_ID;
//	int Phase_Length;
//
//	for (j = 0; j<MAX_ENTER_LINK;j++)
//	{
//		Link_ID= Detector_Under_Control[j][0]->Link_ID;   
//		Phase_Length=Update_Data.controllor_update_info.Phase_Time;
//
//		a=   Link_Array[Link_ID]->Queue_Length_0_for_Control ; 
//		b=   Link_Array[Link_ID]->Queue_Length_1_for_Control;  
//		c=   Link_Array[Link_ID]->Queue_Length_2_for_Control;  
//		d=   Link_Array[Link_ID]->Queue_Length_0_for_Guidance;  
//		e=   Link_Array[Link_ID]->Queue_Length_1_for_Guidance;  
//		f=   Link_Array[Link_ID]->Queue_Length_2_for_Guidance;  
//
//		hh=   (char)((A_MIN* Detector_Under_Control[j][1]->detector_info.Left_Veh_Number)/Phase_Length);
//		ii=   (char)((A_MIN* Detector_Under_Control[j][1]->detector_info.Straight_Veh_Number)/Phase_Length);
//		jj=   (char)((A_MIN* Detector_Under_Control[j][1]->detector_info.Right_Veh_Number)/Phase_Length);
//
//
//		if (Link_Array[Link_ID]->Lane_Number==4) 
//		{
//			Queue_Length_0_for_Control= Get_Veh_Sum(Link_ID, 0, Lane_Array[Link_ID][0]->Cell_Number-1-29, Lane_Array[Link_ID][0]->Cell_Number-1);
//			Queue_Length_1_for_Control= Get_Veh_Sum(Link_ID, 1, Lane_Array[Link_ID][1]->Cell_Number-1-29, Lane_Array[Link_ID][1]->Cell_Number-1)
//									  + Get_Veh_Sum(Link_ID, 2, Lane_Array[Link_ID][2]->Cell_Number-1-29, Lane_Array[Link_ID][2]->Cell_Number-1);
//			Queue_Length_2_for_Control= Get_Veh_Sum(Link_ID, 3, Lane_Array[Link_ID][3]->Cell_Number-1-29, Lane_Array[Link_ID][3]->Cell_Number-1);
//
//			Queue_Length_0_for_Guidance=  Get_Veh_Sum(Link_ID, 0, 0, Lane_Array[Link_ID][0]->Cell_Number-1);  
//			Queue_Length_1_for_Guidance=  Get_Veh_Sum(Link_ID, 1, 0, Lane_Array[Link_ID][1]->Cell_Number-1)
//								                                  +  Get_Veh_Sum(Link_ID, 2, 0, Lane_Array[Link_ID][2]->Cell_Number-1);
//			Queue_Length_2_for_Guidance=  Get_Veh_Sum(Link_ID, 3, 0, Lane_Array[Link_ID][3]->Cell_Number-1);    
//
//			int Delay_Time_1= Get_Delay_Time(Link_ID, 1);
//			int Delay_Time_2= Get_Delay_Time(Link_ID, 2);
//			Queue_Delay_Time_0= Get_Delay_Time(Link_ID, 0);
//			Queue_Delay_Time_1= Get_Max_Value (Delay_Time_1,Delay_Time_2);
//			Queue_Delay_Time_2= Get_Delay_Time(Link_ID, 3);
//
//		}
//		else
//		{
//			Queue_Length_0_for_Control= Get_Veh_Sum(Link_ID, 0, Lane_Array[Link_ID][0]->Cell_Number-1-29, Lane_Array[Link_ID][0]->Cell_Number-1);
//			Queue_Length_1_for_Control= Get_Veh_Sum(Link_ID, 1, Lane_Array[Link_ID][1]->Cell_Number-1-29, Lane_Array[Link_ID][1]->Cell_Number-1);
//			Queue_Length_2_for_Control= Get_Veh_Sum(Link_ID, 2, Lane_Array[Link_ID][2]->Cell_Number-1-29, Lane_Array[Link_ID][2]->Cell_Number-1);			
//
//			Queue_Length_0_for_Guidance=  Get_Veh_Sum(Link_ID, 0, 0, Lane_Array[Link_ID][0]->Cell_Number-1);  
//			Queue_Length_1_for_Guidance=  Get_Veh_Sum(Link_ID, 1, 0, Lane_Array[Link_ID][1]->Cell_Number-1);
//			Queue_Length_2_for_Guidance=  Get_Veh_Sum(Link_ID, 2, 0, Lane_Array[Link_ID][2]->Cell_Number-1);    
//
//			Queue_Delay_Time_0= Get_Delay_Time(Link_ID, 0);
//			Queue_Delay_Time_1= Get_Delay_Time(Link_ID, 1);
//			Queue_Delay_Time_2= Get_Delay_Time(Link_ID, 2);
//		}
//
//		///////////////////////////////////////////////
//		//left turn 
//		Update_Data.lane_update_info_array[i].Data_Flag=                 0xff;
//		Update_Data.lane_update_info_array[i].Lane_ID=                   htonl(Link_ID*10+0);  
//		Update_Data.lane_update_info_array[i].Arrived_Veh_Sum=       char(Detector_Under_Control[j][1]->detector_info.Left_Veh_Number);
//		Update_Data.lane_update_info_array[i].Passed_Veh_Sum=        char(Detector_Under_Control[j][0]->detector_info.Left_Veh_Number);
//		Update_Data.lane_update_info_array[i].Current_Veh_Sum=       htonl(Phase_Length*Queue_Length_0_for_Guidance);
//		Update_Data.lane_update_info_array[i].Long_Veh_Sum=          hh;
//		Update_Data.lane_update_info_array[i].Mean_Speed=                char(Pixel_Per_Cell*Detector_Under_Control[j][0]->detector_info.Left_Speed_Mean);
//		Update_Data.lane_update_info_array[i].Occupancy=          char(100*Update_Data.lane_update_info_array[i].Passed_Veh_Sum/Update_Data.controllor_update_info.Phase_Time);
//		Update_Data.lane_update_info_array[i].Queue_Delay_Time=          Queue_Delay_Time_0;
//		Update_Data.lane_update_info_array[i].Queue_Length =             char(Queue_Length_0_for_Control);
//
//		//through traffic
//		Update_Data.lane_update_info_array[i+1].Data_Flag=               0xff;
//		Update_Data.lane_update_info_array[i+1].Lane_ID=                 htonl(Link_ID*10+1);
//		Update_Data.lane_update_info_array[i+1].Arrived_Veh_Sum=     char(Detector_Under_Control[j][1]->detector_info.Straight_Veh_Number);
//		Update_Data.lane_update_info_array[i+1].Passed_Veh_Sum=      char(Detector_Under_Control[j][0]->detector_info.Straight_Veh_Number);
//		Update_Data.lane_update_info_array[i+1].Current_Veh_Sum=     htonl(Phase_Length*Queue_Length_1_for_Guidance);
//		Update_Data.lane_update_info_array[i+1].Long_Veh_Sum=        ii;
//		Update_Data.lane_update_info_array[i+1].Mean_Speed=              char(Pixel_Per_Cell*Detector_Under_Control[j][0]->detector_info.Straight_Speed_Mean);
//		Update_Data.lane_update_info_array[i+1].Occupancy=        char(100*Update_Data.lane_update_info_array[i+1].Passed_Veh_Sum/Update_Data.controllor_update_info.Phase_Time);
//		Update_Data.lane_update_info_array[i+1].Queue_Delay_Time=        Queue_Delay_Time_1;
//		Update_Data.lane_update_info_array[i+1].Queue_Length=            char(Queue_Length_1_for_Control);
//
//		//right turn
//		Update_Data.lane_update_info_array[i+2].Data_Flag=               0xff;
//		Update_Data.lane_update_info_array[i+2].Lane_ID=                 htonl(Link_ID*10+2);
//		Update_Data.lane_update_info_array[i+2].Arrived_Veh_Sum=     char(Detector_Under_Control[j][1]->detector_info.Right_Veh_Number);
//		Update_Data.lane_update_info_array[i+2].Passed_Veh_Sum=      char(Detector_Under_Control[j][0]->detector_info.Right_Veh_Number);
//		Update_Data.lane_update_info_array[i+2].Current_Veh_Sum=     htonl(Phase_Length*Queue_Length_2_for_Guidance);
//		Update_Data.lane_update_info_array[i+2].Long_Veh_Sum=        jj;
//		Update_Data.lane_update_info_array[i+2].Mean_Speed=              char(Pixel_Per_Cell*Detector_Under_Control[j][0]->detector_info.Right_Speed_Mean);
//		Update_Data.lane_update_info_array[i+2].Occupancy=        char(100*Update_Data.lane_update_info_array[i+2].Passed_Veh_Sum/Update_Data.controllor_update_info.Phase_Time);
//		Update_Data.lane_update_info_array[i+2].Queue_Delay_Time=        Queue_Delay_Time_2;
//		Update_Data.lane_update_info_array[i+2].Queue_Length=            char(Queue_Length_2_for_Control);
//
//		i=i+3;
//	}
//}


bool CController::External_Phase_Is_Valid(int slot, std::string* reason) const
{
    if (reason) *reason = "invalid_or_unsupported_phase";
    bool usable = false;
    if (slot < 0 || slot >= MAX_PHASE_NUMBER || !Phase_Array[slot]) return false;
    CPhase* phase = Phase_Array[slot];
    if (phase->Direction < 0 || phase->Direction > 2) return false;
    CLink* first = nullptr;
    for (int i = 0; i < LINK_IN_ONE_PHASE; ++i) {
        const int id = phase->Connect_Link_Array[i];
        if (id < 0) continue;
        if (id >= G_Link_Number || id >= MAX_LINK_NUMBER || !Link_Array[id]) return false;
        CLink* link = Link_Array[id];
        if (!link->Start_Object || !link->End_Object || link->End_Object->Object_Type != 'C' ||
            link->End_Object->Object_ID != Cross_ID) return false;
        if (first) {
            if (first == link) return false;
            // Conservative supported group: one incoming arm or opposing arms of the same movement.
            const double ax = first->Start_Object->Object_Coodinate.x - first->End_Object->Object_Coodinate.x;
            const double ay = first->Start_Object->Object_Coodinate.y - first->End_Object->Object_Coodinate.y;
            const double bx = link->Start_Object->Object_Coodinate.x - link->End_Object->Object_Coodinate.x;
            const double by = link->Start_Object->Object_Coodinate.y - link->End_Object->Object_Coodinate.y;
            const double norms = std::sqrt((ax*ax+ay*ay)*(bx*bx+by*by));
            if (!std::isfinite(norms) || norms <= 0 || (ax*bx+ay*by) / norms > -0.95) return false;
        }
        const int exit = phase->Direction == 0 ? link->Next_Left_Link :
                         phase->Direction == 1 ? link->Next_Straight_Link : link->Next_Right_Link;
        if (!usable && exit >= 0 && exit < G_Link_Number && Link_Array[exit]) {
            for (int k = 0; k < MAX_CROSS_LANE_NUMBER; ++k) {
                const auto* path = Cross_Lane_Array[Cross_ID][k];
                if (!path || path->Cell_Number <= 0 || path->Start_Link_ID != id || path->End_Link_ID != exit ||
                    path->Start_Lane_ID < 0 || path->Start_Lane_ID >= link->Lane_Number ||
                    path->End_Lane_ID < 0 || path->End_Lane_ID >= Link_Array[exit]->Lane_Number) continue;
                const auto* in = Lane_Array[id][path->Start_Lane_ID];
                const auto* out = Lane_Array[exit][path->End_Lane_ID];
                if (in && in->Phase == phase && in->Cell_Number > 0 &&
                    out && out->Cell_Number > 0 && out->Lane_Cell[0]) {
                    usable = true;
                    break;
                }
            }
        }
        first = link;
    }
    if (!usable && reason) *reason = "empty_phase";
    return usable;
}

bool CController::Request_External_Phase(int phase_id, int now, std::string& reason)
{
    int slot = -1;
    for (int i = 0; i < MAX_PHASE_NUMBER; ++i) {
        if (Phase_Array[i] && Phase_Array[i]->Get_Phase_ID() == phase_id) {
            if (slot != -1) { reason = "duplicate_phase_id"; return false; }
            slot = i;
        }
    }
    if (!External_Phase_Is_Valid(slot, &reason)) return false;
    unsigned int green = 0;
    int hold = 0;
    if (!external_signal_.enabled()) {
        for (int i = 0; i < MAX_PHASE_NUMBER; ++i) {
            CPhase* phase = Phase_Array[i];
            if (!phase || phase->Get_Phase_LCT().Light_Color != 'G') continue;
            green |= 1u << i;
            long long elapsed = static_cast<long long>(now) - Start_Time;
            if (Current_Control_Type != 'N' && phase->Cycle_Time > 0) {
                elapsed = phase->Green_Window_Elapsed();
            }
            const int remaining = elapsed <= 0 ? SafeSignalControl::kMinGreen :
                (elapsed < SafeSignalControl::kMinGreen ? SafeSignalControl::kMinGreen - static_cast<int>(elapsed) : 0);
            if (remaining > hold) hold = remaining;
        }
    }
    // Legacy compatibility allows paired straight/right phases in the same time window.
    // If another competing slot is already green, begin takeover without extending it.
    if (green && (green & (green - 1u)) && green != ((1u<<0)|(1u<<2)) && green != ((1u<<3)|(1u<<5)))
        hold = 0;
    return external_signal_.request(slot, now, green, hold, reason);
}

ExternalSignalState CController::Get_External_Signal_State(int now) const
{
    ExternalSignalState state = external_signal_.state(now);
    if (state.current_phase >= 0 && Phase_Array[state.current_phase])
        state.current_phase = Phase_Array[state.current_phase]->Get_Phase_ID();
    if (state.target_phase >= 0 && Phase_Array[state.target_phase])
        state.target_phase = Phase_Array[state.target_phase]->Get_Phase_ID();
    return state;
}

std::vector<int> CController::Get_External_Phase_Actions(int now, bool include_temporarily_unavailable) const
{
    std::vector<int> actions;
    const ExternalSignalState state = external_signal_.state(now);
    if (!include_temporarily_unavailable && state.enabled && state.stage != "green") return actions;
    for (int i = 0; i < MAX_PHASE_NUMBER; ++i) {
        if (!External_Phase_Is_Valid(i)) continue;
        if (!include_temporarily_unavailable && state.enabled && now < state.earliest_switch_time && i != state.current_phase) continue;
        actions.push_back(Phase_Array[i]->Get_Phase_ID());
    }
    return actions;
}
