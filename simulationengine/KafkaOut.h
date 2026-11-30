#pragma once
#include <string>
#include <thread>
#include <deque>
#include "cppkafka/configuration.h"
#include "cppkafka/producer.h"

class KafSend
{
public:
	KafSend();
	~KafSend();

private:
	void KafkaInit(const std::string& kafBroker);		// 创建phase、vehicle kafka producer对象
	void vehicleKafSend();								// 向Kafka发送仿真车辆结果
	void phaseKafSend();								// 向Kafka发送仿真信号灯结果

private:
	std::thread tVehicle;		// 向kafka发送车辆仿真结果线程
	std::thread tPhase;			// 向kafka发送信号灯仿真结果线程

	int partition_value;
	std::string vehicleTopic;
	std::string phaseTopic;

	cppkafka::Configuration conf;
	cppkafka::Producer* producer;
	cppkafka::MessageBuilder* msVehicle;
	cppkafka::MessageBuilder* msPhase;
};

