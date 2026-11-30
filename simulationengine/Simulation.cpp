#include "pch.h"
#include "Simulation.h"
#include "Constance.h"
Simulation::Simulation(void)
	:m_simStep(0)
	, m_vehicleIdStart(1)
	, m_AccidentsProcessingTime(1)
	, m_simScale(0)
	, m_uDrivingDirectionRule(0)
	, m_ODLastGenerateVehicleTime(0)

{
	/**************************************************
	设置默认的行驶方向规则为：右行规则。
	**************************************************/
	m_uDrivingDirectionRule = RIGHT_RULE;
}

SimulationPersistanceStruct& Simulation::getSimInfo()
{
	return this->m_simInfo;
}

Simulation::~Simulation(void)
{
}
