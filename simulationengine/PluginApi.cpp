#include "PluginApi.h"

#include "Plugin.h"

#include <iostream>

#include "BLog.h"
#include "Global.h"

// 用于定义内部模块
#include <pybind11/embed.h>
#include <pybind11/stl.h>

namespace py = pybind11;

//以下为定义给插件的导出函数
PYBIND11_EMBEDDED_MODULE(sim_plugin, m) {
	m.doc() = "the module for SimulationEngine plugin";
	m.def("log", &spLog, "use internal log", py::arg("log_text"), py::arg("level") = 2);
	m.def("have_space_in_target_lane", &spHaveSpaceInTargetLane, "Determine if there is an empty Cell on the target Lane", py::arg("link_id"), py::arg("lane_id"), py::arg("cell_id") = 0);
	m.def("get_random_lane_id", &spGetRandomLaneID, "Get a random Lane from the origin");
	m.def("get_shortest_path", &spGetShortestPath, "Get a Shortest path(by OD)", py::arg("start_id"), py::arg("end_id"), py::arg("origin_id") = -1, py::arg("end_od") = false);
	m.def("determine_veh_gen", &spDeterVehGenInterval, "Determine if the origin has reached the interval for generating vehicles", py::arg("link_id"), py::arg("origin_id"), py::arg("cell_id") = 0);
}

void spLog(std::string log_text, int level)
{
	switch (level)
	{
	case 0:
	{
		LOG_TRACE(log_text);
		break;
	}
	case 1:
	{
		LOG_DEBUG(log_text);
		break;
	}
	case 2:
	{
		LOG_INFO(log_text);
		break;
	}
	case 3:
	{
		LOG_WARN(log_text);
		break;
	}
	case 4:
	{
		LOG_ERROR(log_text);
		break;
	}
	case 5:
	{
		LOG_FATAL(log_text);
		break;
	}
	default:
		break;
	}
}

bool spHaveSpaceInTargetLane(int link_id, int lane_id, int cell_id)
{
	if (link_id < 0 || link_id >= G_Link_Number || link_id >= MAX_LINK_NUMBER || !Link_Array[link_id] ||
		lane_id < 0 || lane_id >= MAX_LANE_NUMBER || lane_id >= Link_Array[link_id]->Lane_Number) return false;
	auto lane = Lane_Array[link_id][lane_id];
	if (!lane || cell_id < 0 || cell_id >= lane->Cell_Number || !lane->Lane_Cell[cell_id]) return false;
	return Have_Space_In_Target_Lane(link_id, lane_id, cell_id);
}

int spGetRandomLaneID(int link_id, int origin_id)
{
	int lane_id = -1;
	if (link_id < 0 || link_id >= G_Link_Number || link_id >= MAX_LINK_NUMBER) return lane_id;
	if (origin_id >= 0)
	{
		CLink* link = Link_Array[link_id];
		if ((link != NULL) && (origin_id < link->Origin_Number && origin_id < MAX_ORIGIN_NUMBER))
		{
			COrigin* origin = link->Origin_Array[origin_id];
			if (origin) lane_id = origin->Get_Load_Lane_ID();
		}
	}
	
	return lane_id;
}

std::vector<int> spGetShortestPath(int start_id, int end_id, int origin_id, bool end_od)
{
	std::vector<int> ret_spi;
	Struct_Shortest_Path* spi = NULL;
	if (end_od)
	{
		if (origin_id != -1)
		{
			if (origin_id >= 0 && origin_id < MAX_ORIGIN_NUMBER)
			{
				if (start_id >= 0 && start_id < MAX_LINK_NUMBER && start_id < G_Link_Number)
				{
					CLink* link = Link_Array[start_id];
					if ((link != NULL) && (origin_id < link->Origin_Number && origin_id < MAX_ORIGIN_NUMBER))
					{
						COrigin* origin = link->Origin_Array[origin_id];
						if (origin) spi = origin->Get_Veh_SPI();
					}
				}
			}
		}
	}
	else
	{
		if (end_id >= 0 && end_id < MAX_LINK_NUMBER && end_id < G_Link_Number && start_id >= 0 && start_id < G_Link_Number && start_id < MAX_LINK_NUMBER && Link_Array[start_id] && Link_Array[end_id])
		{
			spi = Get_Shortest_Path(start_id, end_id);//产生的路径路由不能超过MAX_ROUTE_LENGTH个
		}
	}

	if (!spi) return ret_spi;
	for (size_t i = 0; i < MAX_ROUTE_LENGTH; i++)
	{
		if (spi->Shortest_Path[i] == -1)
			break;//遇到-1说明没有了

		ret_spi.push_back(spi->Shortest_Path[i]);
	}
	// 不能delete 以前写的逻辑是引擎初始化时就会去获取所有link到link的最短路径, 然后把指针保存到全局变量中
	// 感觉这样写不好, 不如去写一个命中缓存机制, 但为了尽量不改原逻辑, 此处就不改了
	//delete spi;

	return ret_spi;
}

bool spDeterVehGenInterval(int link_id, int origin_id, int cell_id)
{
	if (link_id < 0 || link_id >= G_Link_Number || link_id >= MAX_LINK_NUMBER) return false;
	if (origin_id >= 0)
	{
		CLink* link = Link_Array[link_id];
		if ((link != NULL) && (origin_id < link->Origin_Number && origin_id < MAX_ORIGIN_NUMBER))
		{
			COrigin* origin = link->Origin_Array[origin_id];
			if (!origin || cell_id != origin->Located_Cell_ID) return false;
			if (origin->Gen_Interval) {
				if (simu_time < origin->Next_Vehicle_Epoch) {
					return false;
				}
			}
			else {
				if (!(origin->Is_It_Time()))
					return false;
			}
			return true;
		}
	}

	return false;
}

