#include "PluginTakeOver.h"

#include "BLog.h"
#include "Plugin.h"
#include "Utils.h"

#include "Global.h"

//用于格式化字符串
#include <boost/format.hpp>

// 用于json相关
#include <boost/json.hpp>

extern std::mutex in_vehicle_number;

namespace SimPlugin
{
	bool g_enable_takeover = false;

	void EnablePluginTakeOver()
	{
		g_enable_takeover = true;
	}

	void UnenablePluginTakeOver()
	{
		g_enable_takeover = false;
	}

	bool GetPluginTakeOverState()
	{
		return g_enable_takeover;
	}

	bool TakeOverProduceVeh(int origin_link_id, int origin_id, int origin_cell_id)
	{
		if (!GetSimPluginEnvState())
		{
			LOG_DEBUG("[TakeOver] ProduceVeh: NOT START PLUGIN ENV!");
			return false;
		}

		// 构造传递给脚本的参数(sim_arg)的json字符串
		std::string sim_arg = boost::str( boost::format("{\"link_id\":%1%, \"origin_id\":%2%, \"cell_id\":%3% }")%origin_link_id %origin_id%origin_cell_id);

		std::string arg_ = sim_arg, result_;
		if (!RunPluginMain(PLUGININFO::CONTROLTYPE::kProduceVeh, arg_, result_))
		{
			LOG_DEBUG("[TakeOver] ProduceVeh: Run ProduceVeh Main Plugin Failed!");
			return false;
		}

		if (result_.empty())
		{
			LOG_DEBUG("[TakeOver] ProduceVeh: The results returned by the plugin are not in the correct format!");
			return false;
		}
		
		LOG_DEBUG("[TakeOver] Call Result: " << result_);

		// 解析插件结果的json
		boost::json::parse_options opts;
		opts.allow_comments = true;			// 允许注释
		opts.allow_invalid_utf8 = false;	// 不允许UTF8之外的编码格式
		opts.allow_trailing_commas = true;	// 允许多余的逗号

		auto json_obj = boost::json::parse(result_, {}, opts);
		if (json_obj.is_null())
		{
			LOG_DEBUG("[TakeOver] Parse Result Json Failed!");
			return false;
		}

		if (json_obj.at("produce").as_bool())
		{
			int lane_id = json_obj.at("lane_id").as_int64(),
				cell_id = json_obj.at("cell_id").as_int64();

			std::string route_str = json_obj.at("route").as_string().c_str();
			std::vector<std::string> route_path_str = SimUtils::SplitString(route_str, ' ');
			if ((!route_path_str.empty()) && (route_path_str.size() <= 50)) // 原引擎逻辑Struct_Shortest_Path路由不能超过50个
			{
				// 插件返回的不一定是最短路径, 但引擎逻辑里初始化CVeh需要一个Struct_Shortest_Path结构体, 为了尽量不改原逻辑, 此处暂且先不改
				
				// 将string转为int
				std::vector<int> route_path;
				for (auto& r : route_path_str)
				{
					route_path.push_back(atoi(r.c_str()));
				}

				Struct_Shortest_Path s_path;
				s_path.End_Link_ID = route_path.back();
				s_path.Shortest_Path_Type = 0; //必须为0
				int route_dist = 0; //路径经过的Cell数, 不包括起点和终点Link
				for (size_t i = 0; i < route_path.size(); i++)
				{
					int route_link_id = route_path[i];
					s_path.Shortest_Path[i] = route_link_id;
					if ((i != 0) && (i != (route_path.size() - 1)))
					{
						int link_cell_num = Lane_Array[route_link_id][0]->Cell_Number;
						route_dist += link_cell_num;
					}
				}
				if (route_path.size() < MAX_ROUTE_LENGTH) s_path.Shortest_Path[route_path.size()] = -1; //最后一个为-1
				s_path.Shortest_Path_Dist = route_dist;
				
				// 新建车辆并放入Cell中
				CVeh* p = new CVeh(Total_Veh_Number, 0, cell_id, origin_link_id, s_path.End_Link_ID, &s_path);
				p->Lane_Loc = lane_id;
				Lane_Array[origin_link_id][lane_id]->Lane_Cell[cell_id]->PutVehInCell(p);
				VEHINFO v_info;
				v_info.is_in_network = true;
				v_info.veh_id = p->Veh_ID;
				v_info.p_veh = p;
				g_all_vehs.push_back(v_info);//加入全局链表

				// 更新下次生成时间
				COrigin* origin = Link_Array[origin_link_id]->Origin_Array[origin_id];
				if (origin->Gen_Interval) origin->Next_Vehicle_Epoch += (*(origin->Gen_Interval))();

				std::unique_lock<std::mutex> lck(in_vehicle_number);
				Total_Veh_Number++;
				lck.release()->unlock();
			}
		}

		return true;
	}

	bool TakeOverCarFollowing(int cur_cell_id, double cur_speed, int front_cell_id, double front_speed, double max_speed, int& new_cell_id, double& new_speed)
	{
		if (!GetSimPluginEnvState())
		{
			LOG_DEBUG("[TakeOver] CarFollowing: NOT START PLUGIN ENV!");
			return false;
		}

		// 构造传递给脚本的参数(sim_arg)的json字符串
		std::string sim_arg = boost::str(
			boost::format("{\"cur_cell_id\":%d, \"cur_speed\":%f, \"front_cell_id\":%d, \"front_speed\":%f, \"max_speed\":%f }") 
			% cur_cell_id % cur_speed % front_cell_id % front_speed % max_speed);

		std::string arg_ = sim_arg, result_;
		if (!RunPluginMain(PLUGININFO::CONTROLTYPE::kCarFollowing, arg_, result_))
		{
			LOG_DEBUG("[TakeOver] CarFollowing: Run CarFollowing Main Plugin Failed!");
			return false;
		}

		if (result_.empty())
		{
			LOG_DEBUG("[TakeOver] CarFollowing: The results returned by the plugin are not in the correct format!");
			return false;
		}

		LOG_DEBUG("[TakeOver] Call Result: " << result_);

		// 解析插件结果的json
		boost::json::parse_options opts;
		opts.allow_comments = true;			// 允许注释
		opts.allow_invalid_utf8 = false;	// 不允许UTF8之外的编码格式
		opts.allow_trailing_commas = true;	// 允许多余的逗号

		auto json_obj = boost::json::parse(result_, {}, opts);
		if (json_obj.is_null())
		{
			LOG_DEBUG("[TakeOver] Parse Result Json Failed!");
			return false;
		}

		int ret_new_cell_id = json_obj.at("new_cell_id").as_int64();
		double ret_new_speed = json_obj.at("new_speed").as_double();
		new_cell_id = ret_new_cell_id;
		new_speed = ret_new_speed;

		return true;
	}

	bool TakeOverChangeLane(int link_id, int change_to_lane_id, int cur_cell_id, double cur_speed, int cf_cell_id, double cf_speed, double& new_speed)
	{
		if (!GetSimPluginEnvState())
		{
			LOG_DEBUG("[TakeOver] ChangeLane: NOT START PLUGIN ENV!");
			return false;
		}

		// 构造传递给脚本的参数(sim_arg)的json字符串
		std::string sim_arg = boost::str(
			boost::format("{\"link_id\":%d, \"change_to_lane_id\":%d, \"cur_cell_id\":%d, \"cur_speed\":%f, \"cf_cell_id\":%d, \"cf_speed\":%f }")
			% link_id % change_to_lane_id % cur_cell_id % cur_speed % cf_cell_id % cf_speed);

		std::string arg_ = sim_arg, result_;
		if (!RunPluginMain(PLUGININFO::CONTROLTYPE::kCarChangeLane, arg_, result_))
		{
			LOG_DEBUG("[TakeOver] ChangeLane: Run CarFollowing Main Plugin Failed!");
			return false;
		}

		if (result_.empty())
		{
			LOG_DEBUG("[TakeOver] ChangeLane: The results returned by the plugin are not in the correct format!");
			return false;
		}

		LOG_DEBUG("[TakeOver] Call Result: " << result_);

		// 解析插件结果的json
		boost::json::parse_options opts;
		opts.allow_comments = true;			// 允许注释
		opts.allow_invalid_utf8 = false;	// 不允许UTF8之外的编码格式
		opts.allow_trailing_commas = true;	// 允许多余的逗号

		auto json_obj = boost::json::parse(result_, {}, opts);
		if (json_obj.is_null())
		{
			LOG_DEBUG("[TakeOver] Parse Result Json Failed!");
			return false;
		}

		double ret_new_speed = json_obj.at("new_speed").as_double();
		new_speed = ret_new_speed;

		return true;
	}



}
