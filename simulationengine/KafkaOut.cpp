#include "pch.h"
//#include "KafkaOut.h"
//#include "Global.h"
//
//
//
//KafSend::KafSend()
//	: partition_value(-1)
//	, vehicleTopic(CT2A(string("vehicle_") + m_GSimID))
//	, phaseTopic(CT2A(string("phase_") + m_GSimID))
//{
//	_CrtSetBreakAlloc(316);
//	KafkaInit(kafBroker);
//
//	// 初始化cs
//	::InitializeCriticalSection(&csVehicle);
//	::InitializeCriticalSection(&csPhase);
//
//	tVehicle = std::thread(&KafSend::vehicleKafSend, this);
//	tPhase = std::thread(&KafSend::phaseKafSend, this);
//}
//
//KafSend::~KafSend()
//{
//	cout << "callfor ~KafSend()" << endl;
//	if (tPhase.joinable())
//	{
//		tPhase.join();
//	}
//	if (tVehicle.joinable())
//	{
//		tVehicle.join();
//	}
//
//
//	// 释放cs
//	::DeleteCriticalSection(&csVehicle);
//	::DeleteCriticalSection(&csPhase);
//
//
//	// 销毁前flush
//	producer->flush();
//
//
//	cout << producer << endl;
//
//	if(msVehicle) delete msVehicle;
//	else cout << "msVehicle" << endl;
//	if(msPhase) delete msPhase;
//	else cout << "msPhase" << endl;
//	cout << "delete 3 items" << endl;
//}
//
//void KafSend::KafkaInit(const std::string& kafBroker)
//{
//	//_CrtSetBreakAlloc(217826);
//	conf = {
//		{ "metadata.broker.list", kafBroker }
//	};
//
//	// 只需要一个producer对象
//	producer = new cppkafka::Producer(conf);
//
//	// 分别设置车辆和信号灯的messagebuilder
//	msVehicle = new cppkafka::MessageBuilder(vehicleTopic);
//	msVehicle->partition(partition_value);
//	msPhase = new cppkafka::MessageBuilder(phaseTopic);
//	msPhase->partition(partition_value);
//}
//
//void KafSend::vehicleKafSend()
//{
//	while (!kafStop)
//	{
//		std::string temp;
//		if (vehicleBufQue.empty())
//		{
//			Sleep(100);
//		}
//		else
//		{
//			::EnterCriticalSection(&csVehicle);
//			temp = CT2A(vehicleBufQue.front());
//			vehicleBufQue.pop_front();
//			::LeaveCriticalSection(&csVehicle);
//			// 装载并发送消息
//			msVehicle->payload(temp);
//			producer->produce(*msVehicle);
//		}
//	}
//}
//
//void KafSend::phaseKafSend()
//{
//	while (!kafStop)
//	{
//		std::string temp;
//		if (phaseBufQue.empty())
//		{
//			Sleep(100);
//		}
//		else
//		{
//			::EnterCriticalSection(&csPhase);
//			temp = CT2A(phaseBufQue.front());
//			phaseBufQue.pop_front();
//			::LeaveCriticalSection(&csPhase);
//			// 装载并发送消息
//			msPhase->payload(temp);
//			producer->produce(*msPhase);
//		}
//	}
//}