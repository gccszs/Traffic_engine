#include "OpeHandle.h"

#include "Global.h"
#include "TrafficSim.h"

#include "BLog.h"
#include "Utils.h"

#include <boost/format.hpp>
#include <boost/json.hpp>
#include <sstream>
#include <iomanip>
#include <algorithm>
#include <cctype>
#include <stdexcept>
#include <fstream>
// #include <boost/pfr.hpp>

namespace SimOpe
{
	bool g_init_sim = false;	// 是否初始化了仿真环境
	HANDLE g_ctrl_sim_event = CreateEvent(NULL, TRUE, FALSE, NULL);	// 用于控制仿真是否继续

	bool IsBlocked() { return WaitForSingleObject(g_ctrl_sim_event, 0) != WAIT_OBJECT_0; }

	void TryBlockCurrentFlow()
	{
		WaitForSingleObject(g_ctrl_sim_event, INFINITE);
	}

	void SetBlockState()
	{
		ResetEvent(g_ctrl_sim_event);
	}

	void UnsetBlockState()
	{
		SetEvent(g_ctrl_sim_event);
	}

	void SetMapFile(std::string map_file_path)
	{
        if (g_init_sim) throw std::runtime_error("Changing road requires a new simulation session");
		Open_File_PathName = map_file_path;
	}

	void SetODFile(std::string od_cfg_path)
	{
        if (g_init_sim) throw std::runtime_error("Changing OD file requires a new simulation session");
		Config_File_PathName = od_cfg_path;
	}

	bool InitSimEnv()
	{
		if (!g_init_sim)
		{// 初始化仿真环境
			if (!std::ifstream(Open_File_PathName).good() || !std::ifstream(Config_File_PathName).good())
				throw std::runtime_error("Road or OD file does not exist or cannot be read");
			TrafficSim* sim = TrafficSim::GetTrafficSimInstance();
			sim->PrepareForNewKernel();//路网初始化
			
			CSimuFun* simuFun = CSimuFun::GetCSimuFunInstance();
			simuFun->Set_Controller_State(Current_Control_Type, simu_time);
			g_init_sim = true;
			return true;
		}
		return false;
	}

	bool ChangeVehAttr(int veh_id, std::string attr_name, std::string value)
	{
		if (veh_id < 0) return false;
		CVeh* veh = nullptr;
		for (auto& info : g_all_vehs)
			if (info.veh_id == veh_id && info.is_in_network) { veh = info.p_veh; break; }
		if (!veh) return false;
		if (attr_name == "Veh_Color") {
			if (value.size() != 1 || std::string("RKGBOW").find(value[0]) == std::string::npos) return false;
			veh->Veh_Color = value[0]; return true;
		}
		// Route/type mutation requires state migration; reject until it is implemented.
		if (attr_name != "Driver_Type") return false;
		try {
			size_t consumed = 0; int type = std::stoi(value, &consumed);
			if (consumed != value.size() || type < 0 || type > 2) return false;
			veh->Driver_Type = type; return true;
		} catch (const std::exception&) { return false; }
	}

	bool MoveVehPosition(int veh_id, int link_id, int lane_id, int cell_id, int recal_route)
	{
		return false;
	}

	bool MoveVehPosition(int veh_id, int x_pos, int y_pos, int recal_route)
	{
		return false;
	}

	std::string Offline2OnlineOpe(std::string input_cmd)
	{
		std::istringstream input(input_cmd); std::vector<std::string> args; std::string token;
		while (input >> std::quoted(token)) args.push_back(token);
		if (!input.eof() || args.empty()) return {};
		std::string ope = args[0];
		std::transform(ope.begin(), ope.end(), ope.begin(), [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
		boost::json::object cmd{{"type", "eng"}, {"ope", ope}}, data;
		if (ope == "start" || ope == "pause" || ope == "exit" || ope == "stop") {
			if (args.size() != 1) return {};
		} else if (ope == "setroad" || ope == "setod") {
			if (args.size() != 2 || args[1].empty()) return {};
			data["File"] = args[1];
		} else if (ope == "setdelay" || ope == "setmaxstep") {
			if (args.size() != 2) return {};
			try {
				size_t consumed = 0; int value = std::stoi(args[1], &consumed);
				if (consumed != args[1].size() || value < 0) return {};
				data[ope == "setdelay" ? "Delay" : "Step"] = value;
			} catch (const std::exception&) { return {}; }
		} else if (ope == "changesimmode") {
			if (args.size() != 2 || (args[1] != "STEP" && args[1] != "INTEROPE")) return {};
			data["Mode"] = args[1];
		} else if (ope == "setmainplugin") {
			if (args.size() != 3 || args[2].empty()) return {};
			if (args[1] != "pv" && args[1] != "cf" && args[1] != "cl" && args[1] != "lr" && args[1] != "cr" && args[1] != "cu") return {};
			data["ConType"] = args[1]; data["Name"] = args[2];
		} else return {};
		if (!data.empty()) cmd["data"] = std::move(data);
		return boost::json::serialize(cmd);
	}

	void ClearSimOpeEnv()
	{
		ClearNetwork();
        webParmInfo = {};
		CloseHandle(g_ctrl_sim_event);
		g_init_sim = false;
	}
}
