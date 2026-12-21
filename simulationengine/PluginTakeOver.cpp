#include "PluginTakeOver.h"

#include "BLog.h"
#include "Plugin.h"
#include "PluginApi.h"

#include "Global.h"

//用于格式化字符串
#include <boost/format.hpp>

// 用于json相关
#include <boost/json.hpp>
#include <charconv>
#include <cmath>
#include <limits>
#include <memory>
#include <sstream>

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

		if (origin_link_id < 0 || origin_link_id >= G_Link_Number)
			return false;
		auto* link = Link_Array[origin_link_id];
		if (!link || origin_id < 0 || origin_id >= link->Origin_Number || origin_id >= MAX_ORIGIN_NUMBER)
			return false;
		auto* origin = link->Origin_Array[origin_id];
		if (!origin || origin->Located_Link_ID != origin_link_id || origin->Located_Cell_ID != origin_cell_id)
			return false;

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

		boost::system::error_code error;
		const auto reply = boost::json::parse(result_, error, {}, opts);
		if (error || !reply.is_object()) return false;
		const auto& fields = reply.as_object();
		const auto* produce = fields.if_contains("produce");
		if (!produce || !produce->is_bool()) return false;
		if (!produce->as_bool()) return true;

		const auto* lane = fields.if_contains("lane_id");
		const auto* cell = fields.if_contains("cell_id");
		const auto* route = fields.if_contains("route");
		if (!lane || !lane->is_int64() || lane->as_int64() < 0 || lane->as_int64() >= link->Lane_Number ||
			!cell || !cell->is_int64() || cell->as_int64() < 0 || cell->as_int64() > (std::numeric_limits<int>::max)() ||
			!route || !route->is_string()) return false;
		const int lane_id = static_cast<int>(lane->as_int64());
		const int cell_id = static_cast<int>(cell->as_int64());

		// A plugin may choose a non-shortest route, but each turn needs an actual connector.
		auto connected = [](int from, int to) {
			const auto* node = Link_Array[from]->End_Object;
			if (!node || node != Link_Array[to]->Start_Object || node->Object_Type != 'C') return false;
			const int cross = node->Object_ID;
			if (cross < 0 || cross >= G_Cross_Number || !Cross_Array[cross])
				return false;
			for (int i = 0; i < Cross_Array[cross]->Cross_Lane_Number; ++i) {
				const auto* turn = Cross_Lane_Array[cross][i];
				if (turn && turn->Start_Link_ID == from && turn->End_Link_ID == to) return true;
			}
			return false;
		};

		Struct_Shortest_Path path{};
		for (int& id : path.Shortest_Path) id = -1;
		const auto& text = route->as_string();
		std::istringstream input(std::string(text.data(), text.size()));
		int count = 0;
		for (std::string token; input >> token; ) {
			if (count >= MAX_ROUTE_LENGTH - 1) return false; // reserve the -1 sentinel
			int id;
			const auto end = token.data() + token.size();
			const auto parsed = std::from_chars(token.data(), end, id);
			if (parsed.ec != std::errc{} || parsed.ptr != end || id < 0 || id >= G_Link_Number ||
				!Link_Array[id] || !Lane_Array[id][0]) return false;
			if (count == 0 ? id != origin_link_id : !connected(path.Shortest_Path[count - 1], id))
				return false;
			path.Shortest_Path[count++] = id;
		}
		if (!count) return false;
		path.End_Link_ID = path.Shortest_Path[count - 1];
		if (!Link_Array[path.End_Link_ID]->Dest) return false;
		for (int i = 1; i < count - 1; ++i)
			path.Shortest_Path_Dist += Lane_Array[path.Shortest_Path[i]][0]->Cell_Number;

		// Check the live cell and both gaps with the same rules as built-in departures.
		std::lock_guard<std::mutex> lock(in_vehicle_number);
		if (!spHaveSpaceInTargetLane(origin_link_id, lane_id, cell_id)) return false;
		if (link->Explicit_Approach && count > 1 &&
			!Allows_Explicit_Turn(origin_link_id, lane_id, path.Shortest_Path[1])) return false;

		// Prepare all allocations before publishing the cell, vehicle record, epoch and ID.
		auto vehicle = std::make_unique<CVeh>(Total_Veh_Number, 0, cell_id, origin_link_id, path.End_Link_ID, &path);
		vehicle->Lane_Loc = lane_id;
		std::list<VEHINFO> pending;
		auto* car = vehicle.get();
        pending.push_back({std::move(vehicle), car->Veh_ID, true, car});
        car->registration = &pending.back();
		double next_epoch = origin->Next_Vehicle_Epoch;
		if (origin->Gen_Interval) next_epoch += (*origin->Gen_Interval)();

		Lane_Array[origin_link_id][lane_id]->Lane_Cell[cell_id]->PutVehInCell(car);
		g_all_vehs.splice(g_all_vehs.end(), pending);
		origin->Next_Vehicle_Epoch = next_epoch;
		++Total_Veh_Number;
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

		boost::system::error_code error;
		const auto reply = boost::json::parse(result_, error, {}, opts);
		if (error || !reply.is_object()) {
			LOG_DEBUG("[TakeOver] CarFollowing: expected a JSON object, using built-in model");
			return false;
		}

		const auto& fields = reply.as_object();
		const auto* cell = fields.if_contains("new_cell_id");
		const auto* speed = fields.if_contains("new_speed");
		if (!cell || !cell->is_int64() || cell->as_int64() < 0 ||
			cell->as_int64() > (std::numeric_limits<int>::max)() || !speed || !speed->is_number()) {
			LOG_DEBUG("[TakeOver] CarFollowing: invalid position or speed field, using built-in model");
			return false;
		}

		// Only publish a complete pair. The caller also checks the live leader and speed limit.
		const double value = speed->to_number<double>(error);
		if (error || !std::isfinite(value)) {
			LOG_DEBUG("[TakeOver] CarFollowing: invalid numeric speed, using built-in model");
			return false;
		}
		new_cell_id = static_cast<int>(cell->as_int64());
		new_speed = value;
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
			LOG_DEBUG("[TakeOver] ChangeLane: Run ChangeLane Main Plugin Failed!");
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

		boost::system::error_code error;
		const auto reply = boost::json::parse(result_, error, {}, opts);
		if (error || !reply.is_object()) return false;
		const auto* speed = reply.as_object().if_contains("new_speed");
		if (!speed || !speed->is_number()) return false;
		const double value = speed->to_number<double>(error);
		if (error || !std::isfinite(value) || value < 0) return false;
		new_speed = value;
		return true;
	}



}
