#include "DLLExport.h"
#include "Global.h"
#include "pch.h"
#include "Dest.h"
#include "CoachTrial.h"
#include "TrafficSim.h"
#include <fstream>
#include <iostream>
#include <time.h>
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include "MultiDestOrigin.h"
#include <mutex>
#include <memory>
#include <optional>
#include <deque>
#include <limits>
#include <stdexcept>

#include <args.hxx>

#include "BLog.h"
#include "Plugin.h"
#include "PluginTakeOver.h"
#include "BWebSocket.h"
#include "Utils.h"
#include "OpeHandle.h"

// 用于json相关
#include <boost/json.hpp>
#include "RestrictedFormula.h"

/*****************************************************************//**
 * @brief	为了方便写代码, 将toolset升级为v143 更新了依赖
 * @date	2024.1.12
 *********************************************************************/
 // 网络间/线程间通信全部采用json格式 (TODO: 改为protobuf)

void SetWebParm(webParm* web);

//branch -dev 
//2021.12.20 开发路径规划算法by afh123

//2024.1.15
//如果为DLL则启用kafka, 采用在SimInit调用SetWebParm函数初始化配置;
//EXE则为单机版不使用kafka, 单机版从本地读xml文件初始化配置Get_XML_SimConfig

std::optional<unsigned int> g_random_seed;
std::atomic<bool> g_running{true};						// 是否运行程序
int g_max_sim_step = 0;						// 最大仿真步数
bool is_sim_step = false;					// 是否以仿真步为粒度
std::string g_sim_files_dir = "SimFiles";	// 仿真文件目录(包括需要的路网/OD文件, 插件目录等)
int sim_delay_ms = 0;						// 仿真一步(操作)的延迟(毫秒)

int g_step_target = 0;  // Temporary stop for a single step command, independent of the run limit.
bool ReachedStepLimit()
{
    return (g_max_sim_step > 0 && simu_time >= g_max_sim_step) ||
           (g_step_target > 0 && simu_time >= g_step_target);
}

bool g_at_step_boundary = true;
std::mutex g_sim_mutex;
BWebSocket* g_bws = nullptr;// WebSokcet to Backend

struct PendingModelCommand { uint64_t id; char model; };
std::deque<PendingModelCommand> g_pending_models;
struct PendingSignalCommand { uint64_t id; int cross; int phase; };
std::deque<PendingSignalCommand> g_pending_signals;
uint64_t g_next_command_id = 1, g_state_version = 0;

// 向外部发送仿真结果
void SendOpeMsg(const std::string& msg, const std::string& addition)
{
	//LOG_DEBUG("[#] " << __FUNCTION__ << "[Msg: " << msg << " Add: " << addition << "]");
	//重新封装
	/*
	{
		"type": "frontend",
		"ope": "simdata",
		"time": ...,
		"data": {
			"pos": "veh_run",
			"step_num": 1,
			"result": {"id": 1, "in_cross":false, "link_id":2, "lane_id":1, "cell_id":3, "x":796.01, "y":456.44, "cur_spd":14.00, "last_spd":12.00}
		}
	}
	*/
    // The payload is already JSON. Copy it directly into the wire envelope once.
    const auto timestamp = SimUtils::TimestampConvert("-1", "milliseconds");
    std::string data_str;
    data_str.reserve(msg.size() + addition.size() + timestamp.size() + 48);
    data_str.append("{\"type\":\"frontend\", \"ope\":\"").append(addition)
            .append("\", \"time\":").append(timestamp).append(", \"data\":").append(msg).push_back('}');
	if (g_bws != nullptr) {
		g_bws->send_text(data_str);
	}
	LOG_INFO("[*] Send: " << data_str);
}

// Called only with g_sim_mutex held at a complete simulation-step boundary.
void ApplyModelCommands()
{
    while (!g_pending_models.empty()) {
        auto command = g_pending_models.front();
        g_pending_models.pop_front();
        Car_Following_Model_Type = command.model;
        ++g_state_version;
        boost::json::object result;
        result["result"] = "command_applied";
        result["command_id"] = command.id;
        result["effective_step"] = simu_time;
        result["version"] = g_state_version;
        result["model"] = std::string(1, command.model);
        SendOpeMsg(boost::json::serialize(result), "handleope");
    }
    while (!g_pending_signals.empty()) {
        auto command = g_pending_signals.front();
        g_pending_signals.pop_front();
        std::string reason;
        auto* controller = Cross_Array[command.cross]->Controller;
        const bool accepted = controller->Request_External_Phase(command.phase, simu_time, reason);
        boost::json::object result;
        result["result"] = accepted ? "command_applied" : "command_rejected";
        result["command_id"] = command.id;
        result["effective_step"] = simu_time;
        result["cross_id"] = command.cross;
        result["phase_id"] = command.phase;
        result["reason"] = reason;
        if (accepted) ++g_state_version;
        result["version"] = g_state_version;
        SendOpeMsg(boost::json::serialize(result), "handleope");
    }
}

// 处理用户请求的操作
std::string HandleOpe(std::string msg, std::string addition)
{
    std::lock_guard<std::mutex> state_lock(g_sim_mutex);
    try {
	//请求操作的json格式:
	/*
	{
		"type": "eng",
		"ope" : "hi",
		"time": 1732941296123,
		"data" : {
			"VehID":1,
			"Attr" : "Veh_Type",
			"Value" : 1
		}
	}
	*/

	//解析JSON
	boost::json::parse_options opts;
	opts.allow_comments = true;			// 允许注释
	opts.allow_invalid_utf8 = false;	// 不允许UTF8之外的编码格式
	opts.allow_trailing_commas = true;	// 允许多余的逗号

	auto json_obj = boost::json::parse(msg, {}, opts);
	if (json_obj.is_null()) {
		LOG_ERROR("[!] " << __FUNCTION__ << ": Parse Json Error!");
		return "err";		// 解析失败
	}
	// 获取type 
	std::string type = json_obj.at("type").as_string().c_str();
	if (type != "eng") {
		LOG_DEBUG("[#] Unknown message: " << msg);
		return "unk"; //不是由"eng"处理的
	}

	// 获取操作类型
	std::string ope = json_obj.at("ope").as_string().c_str();
	transform(ope.begin(), ope.end(), ope.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });//全部转为小写
	boost::json::object ope_args;// 获取参数
	if (json_obj.as_object().contains("data")) ope_args = json_obj.at("data").as_object();
	
    // Both arms of the comparison run the same immutable fixture.
    if (coach_trial.enabled && ope != "getstate" && ope != "getsignals" && ope != "hi" &&
        ope != "step" && ope != "start" && ope != "pause" && ope != "exit" && ope != "stop" &&
        ope != "setdelay" && ope != "setmaxstep" && ope != "changesimmode")
        throw std::invalid_argument("coach_trial_locked");

    if (ope == "setcoachtrial") {
        const auto main = ope_args.at("Main").as_int64(), ramp = ope_args.at("Ramp").as_int64();
        const auto outlet = ope_args.at("Outlet").as_int64(), target = ope_args.at("Target").as_int64();
        const auto ordinal = ope_args.at("Ordinal").as_int64();
        const auto as_coach = ope_args.at("Coach").as_bool();
        if (coach_trial.enabled || !g_at_step_boundary || !SimOpe::IsBlocked() || simu_time != 0)
            throw std::invalid_argument("Coach trial must be configured before stepping");
        SimOpe::InitSimEnv();
        if (Car_Moving_Model_Type != 'F' || Car_Following_Model_Type != 'G' || Change_Lane_Model_Type != 'A' ||
            Meter_Per_Cell != 1 || Pixel_Per_Cell != 1 ||
            main < 0 || ramp < 0 || outlet < 0 || main >= G_Link_Number || ramp >= G_Link_Number ||
            outlet >= G_Link_Number || main == ramp || (target != main && target != ramp) ||
            ordinal < 1 || ordinal > 1000)
            throw std::invalid_argument("Coach trial requires an unstarted metric F ramp fixture");
        auto* a = Link_Array[main]; auto* b = Link_Array[ramp]; auto* out = Link_Array[outlet];
        if (!a || !b || !out || !a->Is_Origin || !b->Is_Origin || !out->Is_Dest ||
            a->End_Object != b->End_Object || a->End_Object != out->Start_Object ||
            a->End_Object->Object_Type != 'C')
            throw std::invalid_argument("Expected two approaches and a common receiving road");
        const int cross = a->End_Object->Object_ID;
        int chosen = -1;
        for (int l=0; l<out->Lane_Number; ++l) {
            bool from_a=false, from_b=false;
            for (int i=0; i<Cross_Array[cross]->Cross_Lane_Number; ++i) {
                auto* line=Cross_Lane_Array[cross][i];
                if (line && line->End_Link_ID == outlet && line->End_Lane_ID == l && line->Cell_Number>0) {
                    from_a |= line->Start_Link_ID == main;
                    from_b |= line->Start_Link_ID == ramp;
                }
            }
            if (from_a && from_b) { chosen=l; break; }
        }
        if (chosen < 0) throw std::invalid_argument("No shared merge outlet lane");
        const auto* probe = ope_args.if_contains("Probe");
        coach_trial = {true,as_coach,int(main),int(ramp),int(outlet),int(target),int(ordinal),cross,chosen,-1,
                       probe && probe->as_bool()};
        SendOpeMsg(boost::json::serialize(boost::json::object{{"result","coach_trial"},{"outlane",chosen},{"cross_id",cross}}), "handleope");
    }
    else if (ope == "getsignals") {
        boost::json::array signals;
        for (int i = 0; i < G_Cross_Number; ++i) {
            if (!Cross_Array[i]) continue;
            if (Cross_Array[i]->Cross_type == EXPLICIT_MOVEMENT_CROSS) {
                const auto* cross = Cross_Array[i];
                boost::json::array phases;
                int current = -1;
                for (int link_id : IncomingLinks[i]) {
                    const auto* link = Link_Array[link_id];
                    if (link->End_Object != Cross_Array[i] || link->Explicit_Signal_Slot < 0) continue;
                    const char color = Explicit_Signal_Color(link_id, simu_time);
                    if (color == 'G') current = link->Explicit_Signal_Slot;
                    boost::json::array approaches;
                    for (int lane_id = 0; lane_id < link->Lane_Number; ++lane_id) {
                        const auto* lane = Lane_Array[link_id][lane_id];
                        const auto* stop = lane->Lane_Cell[lane->Cell_Number - 1]->Cell_Center;
                        boost::json::array exits;
                        for (const auto& movement : link->Explicit_Movements)
                            if (Allows_Explicit_Turn(link_id, lane_id, movement.first)) exits.push_back(movement.first);
                        approaches.push_back(boost::json::object{{"link_id", link_id}, {"lane_id", lane_id},
                            {"exit_link_id", -1}, {"exit_link_ids", std::move(exits)},
                            {"x", stop->x}, {"y", stop->y}});
                    }
                    phases.push_back(boost::json::object{{"id", link->Explicit_Signal_Slot},
                        {"color", std::string(1, color)}, {"green", cross->GreenTime(link->Explicit_Signal_Slot)},
                        {"approaches", std::move(approaches)}});
                }
                if (!phases.empty()) signals.push_back(boost::json::object{{"cross_id", i},
                    {"enabled", false}, {"current_phase", current}, {"target_phase", -1},
                    {"stage", "fixed"}, {"earliest_switch_time", -1}, {"min_green", 5},
                    {"cycle_seconds",cross->CycleTime()}, {"cycle_start",cross->Signal_Epoch},
                    {"yellow", cross->Signal_Yellow}, {"all_red", cross->Signal_All_Red}, {"actions", boost::json::array{}},
                    {"phases", std::move(phases)}});
                continue;
            }
            if (!Cross_Array[i]->Controller) continue;
            auto* c = Cross_Array[i]->Controller;
            auto state = c->Get_External_Signal_State(simu_time);
            boost::json::object item;
            item["cross_id"] = i;
            item["enabled"] = state.enabled;
            item["current_phase"] = state.current_phase;
            item["target_phase"] = state.target_phase;
            item["stage"] = state.stage;
            item["earliest_switch_time"] = state.earliest_switch_time;
            item["min_green"] = state.min_green;
            item["yellow"] = state.yellow;
            item["all_red"] = state.all_red;
            if (!state.enabled && c->Current_Control_Info.Cycle_Time > 0)
                item["native_cycle"] = c->Current_Control_Info.Cycle_Time;
            boost::json::array actions;
            for (int action : c->Get_External_Phase_Actions(simu_time)) actions.push_back(action);
            item["actions"] = std::move(actions);
            boost::json::array configurable;
            for (int action : c->Get_External_Phase_Actions(simu_time, true)) configurable.push_back(action);
            item["configurable_phases"] = std::move(configurable);
            boost::json::array phases;
            for (int j = 0; j < MAX_PHASE_NUMBER; ++j) {
                auto* phase = c->Get_Phase(j);
                if (!phase) continue;
                boost::json::object light;
                light["id"] = phase->Get_Phase_ID();
                light["color"] = std::string(1, phase->Get_Current_Color());
                light["direction"] = phase->Direction;
                boost::json::array approaches;
                for (int link_id : phase->Connect_Link_Array) {
                    if (link_id < 0 || link_id >= G_Link_Number || !Link_Array[link_id]) continue;
                    for (int lane_id = 0; lane_id < Link_Array[link_id]->Lane_Number; ++lane_id) {
                        const auto* lane = Lane_Array[link_id][lane_id];
                        if (!lane || lane->Phase != phase || lane->Cell_Number <= 0) continue;
                        const auto* cell = lane->Lane_Cell[lane->Cell_Number - 1];
                        if (!cell || !cell->Cell_Center) continue;
                        boost::json::object approach;
                        approach["link_id"] = link_id;
                        approach["lane_id"] = lane_id;
                        const auto* link = Link_Array[link_id];
                        const int exit_link = phase->Direction == 0 ? link->Next_Left_Link :
                            (phase->Direction == 1 ? link->Next_Straight_Link : link->Next_Right_Link);
                        approach["exit_link_id"] = exit_link;
                        boost::json::array exits;
                        bool all_occupied = true, complete = true;
                        if (exit_link >= 0 && exit_link < G_Link_Number && Link_Array[exit_link]) {
                            for (int k : lane->connectors) {
                                const auto* connection = Cross_Lane_Array[i].at(k);
                                if (!connection || connection->Start_Link_ID != link_id ||
                                    connection->Start_Lane_ID != lane_id || connection->End_Link_ID != exit_link)
                                    continue;
                                const int out = connection->End_Lane_ID;
                                const auto* downstream = out >= 0 && out < Link_Array[exit_link]->Lane_Number ?
                                    Lane_Array[exit_link][out] : nullptr;
                                if (!downstream || downstream->Cell_Number <= 0 || !downstream->Lane_Cell[0]) {
                                    complete = false;
                                    continue;
                                }
                                const bool occupied = downstream->Lane_Cell[0]->IsVehInCell();
                                all_occupied = all_occupied && occupied;
                                exits.push_back(boost::json::object{
                                    {"lane_id", out}, {"entry_occupied", occupied}});
                            }
                        }
                        if (complete && !exits.empty()) {
                            approach["downstream_entry_blocked"] = all_occupied;
                            approach["exit_lanes"] = std::move(exits);
                        }
                        approach["x"] = cell->Cell_Center->x;
                        approach["y"] = cell->Cell_Center->y;
                        approaches.push_back(std::move(approach));
                    }
                }
                light["approaches"] = std::move(approaches);
                phases.push_back(std::move(light));
            }
            item["phases"] = std::move(phases);
            signals.push_back(std::move(item));
        }
        boost::json::object result;
        result["result"] = "signals";
        result["step"] = simu_time;
        result["version"] = g_state_version;
        result["signals"] = std::move(signals);
        SendOpeMsg(boost::json::serialize(result), "handleope");
    }
    else if (ope == "requestphase") {
        auto cross = ope_args.at("CrossID").as_int64();
        auto phase = ope_args.at("PhaseID").as_int64();
        if (cross < 0 || cross >= G_Cross_Number || cross >= G_Cross_Number ||
            !Cross_Array[cross] || !Cross_Array[cross]->Controller || phase < 0 || phase >= MAX_PHASE_NUMBER ||
            !Cross_Array[cross]->Controller->Get_Phase(static_cast<int>(phase)))
            throw std::invalid_argument("Invalid signal controller or phase");
        if (ope_args.if_contains("ExpectedStep") && ope_args.at("ExpectedStep").as_int64() != simu_time)
            throw std::invalid_argument("Stale signal decision state");
        if (g_pending_signals.size() >= 128) throw std::runtime_error("Signal command queue full");
        auto id = g_next_command_id++;
        g_pending_signals.push_back({id,static_cast<int>(cross),static_cast<int>(phase)});
        boost::json::object receipt;
        receipt["result"] = "command_queued";
        receipt["command_id"] = id;
        receipt["accepted_step"] = simu_time;
        SendOpeMsg(boost::json::serialize(receipt), "handleope");
        if (g_at_step_boundary) ApplyModelCommands();
    }
    else if (ope == "getstate") {
        if (ope_args.if_contains("Initialize") && ope_args.at("Initialize").as_bool()) {
            if (!g_at_step_boundary || !SimOpe::IsBlocked() || simu_time != 0)
                throw std::invalid_argument("Initial state requires a paused step zero");
            SimOpe::InitSimEnv();
        }
        int64_t offset = 0, limit = 100;
        if (ope_args.if_contains("Offset")) offset = ope_args.at("Offset").as_int64();
        if (ope_args.if_contains("Limit")) limit = ope_args.at("Limit").as_int64();
        if (offset < 0 || limit < 1 || limit > 1000) throw std::invalid_argument("Invalid snapshot page");
        // All snapshot storage is released together after serialization.
        boost::json::monotonic_resource snapshot;
        boost::json::object state(18, &snapshot);
        state["result"] = "state";
        state["step"] = simu_time;
        state["version"] = g_state_version;
        state["paused"] = SimOpe::IsBlocked();
        state["at_step_boundary"] = g_at_step_boundary;
        state["moving_model"] = std::string(1, Car_Moving_Model_Type);
        state["lane_change_model"] = std::string(1, Change_Lane_Model_Type);
        state["following_model"] = std::string(1, Car_Following_Model_Type);
        // The F model integrates at one simulated second per step. Road and
        // junction speeds count different cells, so they need separate scales.
        const bool calibrated = Car_Moving_Model_Type == 'F' && Meter_Per_Cell > 0 && Pixel_Per_Cell > 0;
        const double meters_per_coordinate = calibrated ? double(Meter_Per_Cell) / Pixel_Per_Cell : 0.0;
        const double cross_cell_m = CELL_LENGTH_IN_CROSS * meters_per_coordinate;
        if (calibrated) {
            state["units"] = boost::json::object{{"step_seconds", 1.0},
                {"road_cell_m", Meter_Per_Cell}, {"cross_cell_m", cross_cell_m},
                {"meters_per_coordinate", meters_per_coordinate}};
        }
        state["pending_commands"] = g_pending_models.size() + g_pending_signals.size();
        boost::json::array vehicles(&snapshot);
        vehicles.reserve((std::min)(static_cast<size_t>(limit), g_all_vehs.size()));
        int64_t active = 0;
        for (const auto& info : g_all_vehs) {
            if (!info.is_in_network || !info.p_veh) continue;
            auto index = active++;
            if (index < offset || index - offset >= limit) continue;
            const auto* v = info.p_veh;
            // Reserve for the full road snapshot, including optional coach fields.
            boost::json::object item(coach_trial.enabled ? 23 : 14, &snapshot);
            item["id"] = info.veh_id;
            if (coach_trial.enabled) {
                item["vehicle_type"] = v->Veh_Type == 3 ? "coach" : "car";
                item["body_length_m"] = v->BodyLengthM();
                item["origin_link_id"] = v->Start_Link_ID;
                item["origin_ordinal"] = v->trial_origin_ordinal;
                item["tail_in_merge"] = v->MergeTailInCross(coach_trial.cross);
                item["merge_wait_steps"] = v->merge_wait_steps;
                item["tail_block_steps"] = v->tail_block_steps;
                item["last_tail_leader"] = v->last_tail_leader;
                item["last_tail_block_step"] = v->last_tail_block_step;
            }
            item["speed"] = v->Cur_Spd;
            if (v->junction_wait && v->Cur_Spd == 0) {
                item["junction_wait"] = v->junction_wait;
                if (v->Current_Link_Index >= 0 && v->Current_Link_Index+1 < MAX_ROUTE_LENGTH)
                    item["receiving_link_id"] = v->Current_Route_Array[v->Current_Link_Index+1];
                if (v->blocking_vehicle >= 0) item["blocking_vehicle_id"] = v->blocking_vehicle;
            }
            if (calibrated) {
                const double pitch = v->is_in_cross ?
                    Cross_Lane_Array[v->cross_id][v->cross_lane_id]->Cell_Length_Coordinate * meters_per_coordinate :
                    Meter_Per_Cell;
                item["speed_mps"] = v->Cur_Spd * pitch;
            }
            item["in_cross"] = v->is_in_cross;
            item["link_id"] = v->Link_Loc;
            item["destination_link_id"] = v->End_Link_ID;
            item["lane_id"] = v->Lane_Loc;
            item["cell_id"] = v->Cell_Loc;
            item["cross_id"] = v->cross_id;
            item["cross_lane_id"] = v->cross_lane_id;
            item["cross_cell_id"] = v->cross_cell_id;
            const CCell* cell = nullptr;
            if (v->is_in_cross && v->cross_id >= 0 && v->cross_id < G_Cross_Number &&
                v->cross_lane_id >= 0 && v->cross_lane_id < Cross_Array[v->cross_id]->Cross_Lane_Number) {
                const auto* lane = Cross_Lane_Array[v->cross_id][v->cross_lane_id];
                if (lane && v->cross_cell_id >= 0 && v->cross_cell_id < lane->Cell_Number)
                    cell = lane->Cross_Lane_Cell[v->cross_cell_id];
            }
            else if (!v->is_in_cross && v->Link_Loc >= 0 && v->Link_Loc < G_Link_Number &&
                     v->Lane_Loc >= 0 && v->Lane_Loc < Link_Array[v->Link_Loc]->Lane_Number) {
                const auto* lane = Lane_Array[v->Link_Loc][v->Lane_Loc];
                if (lane && v->Cell_Loc >= 0 && v->Cell_Loc < lane->Cell_Number) {
                    cell = lane->Lane_Cell[v->Cell_Loc];
                    item["remaining_cells"] = lane->Cell_Number - 1 - v->Cell_Loc;
                }
            }
            if (cell && cell->Cell_Center) {
                item["x"] = cell->Cell_Center->x;
                item["y"] = cell->Cell_Center->y;
            }
            vehicles.push_back(std::move(item));
        }
        if (coach_trial.enabled) state["trial_vehicle_id"] = coach_trial.subject;
        state["active_vehicles"] = active;
        state["generated_vehicles"] = Total_Veh_Number;
        state["exited_vehicles"] = Out_Veh_Number;
        state["seed"] = g_random_seed ? boost::json::value(*g_random_seed) : boost::json::value(nullptr);
        state["offset"] = offset;
        state["vehicles"] = std::move(vehicles);
        boost::json::array origins(&snapshot);
        boost::json::object generated(&snapshot);
        boost::json::object departures(&snapshot);
        for (int link_id = 0; link_id < G_Link_Number; ++link_id) {
            auto* link = Link_Array[link_id];
            if (link && link->Explicit_Layout && link->Is_Dest && link->Dest)
                departures[std::to_string(link_id)] = link->Dest->exited_count;
            if (!link || !link->Is_Origin || link->Origin_Number != 1 || !link->Origin_Array[0] ||
                link->Origin_Array[0]->Online_Flag || link->Origin_Array[0]->Is_Real) continue;
            origins.push_back(boost::json::object{{"link_id", link_id}, {"vehicles_per_minute", link->Origin_Array[0]->Demand}});
            if (link->Explicit_Layout) generated[std::to_string(link_id)] = link->Origin_Array[0]->generated_count;
        }
        state["editable_origins"] = std::move(origins);
        if (!generated.empty()) state["generated_by_link"] = std::move(generated);
        if (!departures.empty()) state["exits_by_link"] = std::move(departures);
        SendOpeMsg(boost::json::serialize(state), "handleope");
    }
    else if (ope == "movevehicle") {
        const auto vehicle_id = ope_args.at("VehicleID").as_int64();
        const auto expected = ope_args.at("ExpectedStep").as_int64();
        const auto x = boost::json::value_to<double>(ope_args.at("X"));
        const auto y = boost::json::value_to<double>(ope_args.at("Y"));
        const auto reject = [](const char* reason) {
            SendOpeMsg(boost::json::serialize(boost::json::object{
                {"result", "vehicle_move_rejected"}, {"reason", reason}}), "handleope");
        };
        if (!g_at_step_boundary || !SimOpe::IsBlocked() || expected != simu_time) {
            reject("stale"); return "err";
        }
        if (!std::isfinite(x) || !std::isfinite(y) || vehicle_id < 0) {
            reject("invalid"); return "err";
        }
        CVeh* vehicle = nullptr;
        for (const auto& info : g_all_vehs) {
            if (info.is_in_network && info.veh_id == vehicle_id) { vehicle = info.p_veh; break; }
        }
        if (!vehicle) { reject("not_on_road"); return "err"; }
        if (SimPlugin::GetPluginTakeOverState()) { reject("plugin"); return "err"; }

        const int old_link = vehicle->Link_Loc, old_lane = vehicle->Lane_Loc, old_cell = vehicle->Cell_Loc;
        const bool from_cross = vehicle->is_in_cross;
        auto* origin = [&]() -> CCell* {
            if (from_cross) {
                const auto cross = vehicle->cross_id, lane_id = vehicle->cross_lane_id, cell = vehicle->cross_cell_id;
                if (cross < 0 || cross >= G_Cross_Number || lane_id < 0 || lane_id >= Cross_Array[cross]->Cross_Lane_Number)
                    return nullptr;
                const auto* lane = Cross_Lane_Array[cross][lane_id];
                return lane && cell >= 0 && cell < lane->Cell_Number ? lane->Cross_Lane_Cell[cell] : nullptr;
            }
            if (old_link < 0 || old_link >= G_Link_Number || !Link_Array[old_link] ||
                old_lane < 0 || old_lane >= Link_Array[old_link]->Lane_Number) return nullptr;
            const auto* lane = Lane_Array[old_link][old_lane];
            return lane && old_cell >= 0 && old_cell < lane->Cell_Number ? lane->Lane_Cell[old_cell] : nullptr;
        }();
        if (!origin || origin->GetVehFromCell() != vehicle) { reject("invalid"); return "err"; }

        // Resolve against actual native cells, including curves and divided roads.
        const double across = .5 * LANE_WIDTH;
        const double along = .5 * std::max(1, Pixel_Per_Cell);
        double best = across * across + along * along;
        int target_link = -1, target_lane = -1, target_cell = -1;
        for (int i = 0; i < G_Link_Number; ++i) {
            if (!Link_Array[i]) continue;
            const double half_width = .5 * Link_Array[i]->Lane_Width;
            for (int j = 0; j < Link_Array[i]->Lane_Number; ++j) {
                auto* lane = Lane_Array[i][j];
                if (!lane) continue;
                for (int k = 0; k < lane->Cell_Number; ++k) {
                    auto* cell = lane->Lane_Cell[k];
                    if (!cell || !cell->Cell_Center) continue;
                    const double dx = x - cell->Cell_Center->x, dy = y - cell->Cell_Center->y;
                    const double distance = dx * dx + dy * dy;
                    if (distance > half_width * half_width + along * along) continue;
                    if (distance >= best) continue;
                    best = distance;
                    target_link = i; target_lane = j; target_cell = k;
                }
            }
        }
        if (target_link < 0) { reject("off_road"); return "err"; }
        auto* lane = Lane_Array[target_link][target_lane];
        auto* dest = lane->Lane_Cell[target_cell];
        const int exit_cell = vehicle->ExitCell(target_link, target_lane);
        if (exit_cell >= 0 && target_cell > exit_cell) { reject("past_destination"); return "err"; }
        if (!vehicle->RoadFootprintRoom(target_link, target_lane, target_cell, 0.0)) {
            reject("occupied"); return "err";
        }
        const bool reroute = from_cross || target_link != old_link;
        const auto route = reroute ? Get_Shortest_Path(target_link, vehicle->End_Link_ID) : nullptr;
        if (reroute && !route) { reject("no_route"); return "err"; }

        if (origin != dest) {
            // Evaluate a rerouted placement without touching occupancy, RNG or the live vehicle.
            CVeh candidate = *vehicle;
            if (route) {
                std::copy_n(route->Shortest_Path, MAX_ROUTE_LENGTH, candidate.Current_Route_Array);
                candidate.Current_Link_Index = 0;
            }
            candidate.Clear_Dest_Lane_Array();
            candidate.Set_Dest_Lane(target_link);
            if (!candidate.Dest_Lane_or_Not(target_lane, Link_Array[target_link]->Lane_Number) &&
                target_cell >= candidate.Get_Wait_Cell_ID(target_link, target_lane)) {
                reject("missed_lane_change"); return "err";
            }
            origin->PutVehInCell(nullptr);
            dest->PutVehInCell(vehicle);
            vehicle->is_in_cross = false;
            vehicle->cross_id = vehicle->cross_lane_id = vehicle->cross_cell_id = -1;
            vehicle->Cross_Move_Check_Time = -1;
            vehicle->Link_Loc = target_link;
            vehicle->Lane_Loc = target_lane;
            vehicle->Cell_Loc = vehicle->Last_Cell_Loc = target_cell;
            vehicle->road_remainder = 0;
            vehicle->Cur_Spd = vehicle->Last_Spd = 0;
            vehicle->Veh_State = 0;
            vehicle->Waiting_Time = 0;
            vehicle->junction_wait = nullptr;
            vehicle->metered_since = vehicle->junction_arrival = -1;
            vehicle->junction_requested = false;
            vehicle->Receive_Guidance = -1;
            vehicle->Detected_Flag = -1;
            vehicle->Simutime_Passing_Detector_Middle = -1;
            vehicle->Re_Route_Flag = false;
            if (route) {
                std::copy_n(route->Shortest_Path, MAX_ROUTE_LENGTH, vehicle->Current_Route_Array);
                vehicle->Current_Link_Index = 0;
                vehicle->Current_Route_Dist = route->Shortest_Path_Dist;
            }
            vehicle->Dest_Lane.swap(candidate.Dest_Lane);
            vehicle->Set_On_Link_Max_Speed(target_link);
            ++g_state_version;
        }
        SendOpeMsg(boost::json::serialize(boost::json::object{
            {"result", "vehicle_moved"}, {"vehicle_id", vehicle_id}, {"effective_step", simu_time},
            {"version", g_state_version}, {"link_id", target_link}, {"lane_id", target_lane},
            {"cell_id", target_cell}}), "handleope");
    }
    else if (ope == "settrialleft") {
        const auto expected = ope_args.at("ExpectedStep").as_int64();
        const auto percent = ope_args.at("LeftPercent").as_int64();
        const auto& ids = ope_args.at("LinkIDs").as_array();
        if (!g_at_step_boundary || !SimOpe::IsBlocked() || expected != simu_time ||
            ids.empty() || ids.size() > 4 || percent < 0 || percent >= 100 ||
            SimPlugin::GetPluginTakeOverState())
            throw std::invalid_argument("Invalid trial route update or stale simulation boundary");
        struct TrialRoute { CMultiDestOrigin* origin; int straight; int left; };
        std::vector<TrialRoute> routes;
        for (const auto& id : ids) {
            const auto index = id.as_int64();
            if (index < 0 || index >= G_Link_Number || !Link_Array[index])
                throw std::invalid_argument("Invalid trial origin");
            const auto* link = Link_Array[index];
            auto* origin = link->Is_Origin && link->Origin_Number == 1 ?
                dynamic_cast<CMultiDestOrigin*>(link->Origin_Array[0]) : nullptr;
            const int straight = link->Next_Straight_Link, left = link->Next_Left_Link;
            auto exit_link = [](int i) {
                return i >= 0 && i < G_Link_Number && Link_Array[i] && Link_Array[i]->Is_Dest;
            };
            if (!origin || origin->Is_Real || origin->Online_Flag || straight == left ||
                !exit_link(straight) || !exit_link(left) ||
                !Get_Shortest_Path(static_cast<int>(index), straight) ||
                !Get_Shortest_Path(static_cast<int>(index), left) ||
                std::any_of(routes.begin(), routes.end(), [origin](const auto& route) { return route.origin == origin; }))
                throw std::invalid_argument("Trial routes require distinct reachable boundary exits");
            routes.push_back({origin, straight, left});
        }
        for (const auto& route : routes)
            route.origin->Set_Trial_Destinations(route.straight, route.left, static_cast<int>(percent));
        SendOpeMsg(boost::json::serialize(boost::json::object{
            {"result", "command_applied"}, {"command_id", g_next_command_id++},
            {"version", ++g_state_version}, {"effective_step", simu_time}, {"left_percent", percent}}), "handleope");
    }
    else if (ope == "setdemand") {
        const auto link_id = ope_args.at("LinkID").as_int64();
        const auto rate = ope_args.at("VehiclesPerMinute").as_int64();
        const auto expected = ope_args.at("ExpectedStep").as_int64();
        if (!g_at_step_boundary || !SimOpe::IsBlocked() || expected != simu_time ||
            link_id < 0 || link_id >= G_Link_Number || rate < 0 || rate > 60)
            throw std::invalid_argument("Invalid demand or stale simulation boundary");
        auto* link = Link_Array[link_id];
        if (!link || !link->Is_Origin || link->Origin_Number != 1 || !link->Origin_Array[0] ||
            link->Origin_Array[0]->Online_Flag || link->Origin_Array[0]->Is_Real ||
            (SimPlugin::GetPluginTakeOverState() && SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kProduceVeh)))
            throw std::invalid_argument("Demand can only edit a builtin boundary origin");
        auto* origin = link->Origin_Array[0];
        if (origin->Demand != rate) {
            origin->Set_Vihecle_Gen_Model(VehicleGenModel::from(0, static_cast<double>(rate), 0));
            origin->Demand = static_cast<int>(rate);
            origin->Next_Vehicle_Epoch = simu_time;
        }
        boost::json::object receipt{{"result", "command_applied"}, {"command_id", g_next_command_id++},
            {"version", ++g_state_version}, {"effective_step", simu_time},
            {"link_id", link_id}, {"vehicles_per_minute", rate}};
        SendOpeMsg(boost::json::serialize(receipt), "handleope");
    }
    else if (ope == "setformula" || ope == "setcycle") {
        if (!g_at_step_boundary || !SimOpe::IsBlocked() || simu_time!=ope_args.at("ExpectedStep").as_int64() ||
            coach_trial.enabled || Car_Moving_Model_Type!='F' || SimPlugin::GetPluginTakeOverState())
            throw std::invalid_argument("Model control unavailable at this boundary");
        if (ope=="setcycle") {
            const auto id=ope_args.at("Cross").as_int64();
            if (id<0 || id>=G_Cross_Number || !Cross_Array[id]) throw std::invalid_argument("Invalid junction");
            auto* cross=Cross_Array[id];
            if (!cross->Explicit_Signal_Approaches || (simu_time && (simu_time-cross->Signal_Epoch)%cross->CycleTime()!=0))
                throw std::invalid_argument("Expected the start of a signal cycle");
            const auto& values=ope_args.at("Green").as_array();
            if (values.size()!=cross->Explicit_Signal_Approaches) throw std::invalid_argument("Invalid cycle size");
            std::vector<int> plan;
            for (const auto& value:values) {
                const auto green=value.as_int64();
                if (green<5 || green>300) throw std::invalid_argument("Invalid green duration");
                plan.push_back(int(green));
            }
            // Validate the complete cycle before replacing any live interval.
            const auto clearance = [&](const char* key, int previous) {
                const auto* value = ope_args.if_contains(key);
                if (!value) return previous;
                const auto seconds = value->as_int64();
                if (seconds < 1 || seconds > 30) throw std::invalid_argument("Invalid signal clearance");
                return static_cast<int>(seconds);
            };
            const int yellow = clearance("Yellow", cross->Signal_Yellow);
            const int allRed = clearance("AllRed", cross->Signal_All_Red);
            cross->Signal_Yellow = yellow;
            cross->Signal_All_Red = allRed;
            cross->Signal_Plan=std::move(plan);
            cross->Signal_Epoch=simu_time;
        } else {
            const auto& kind=ope_args.at("Kind").as_string();
            const auto& expr=ope_args.at("Expression");
            if (kind=="following") {
                custom_following=RestrictedFormula(expr,4);
                Car_Following_Model_Type='X';
            } else if (kind=="lane_change") {
                custom_lane_change=RestrictedFormula(expr,7);
                Change_Lane_Model_Type='X';
            } else throw std::invalid_argument("Invalid model type");
        }
        boost::json::object receipt{{"result","command_applied"},{"command_id",g_next_command_id++},
            {"version",++g_state_version},{"effective_step",simu_time}};
        SendOpeMsg(boost::json::serialize(receipt),"handleope");
    }
    else if (ope == "setlanechange") {
        const auto& model=ope_args.at("Model").as_string();
        if (!g_at_step_boundary || !SimOpe::IsBlocked() || simu_time!=ope_args.at("ExpectedStep").as_int64() ||
            coach_trial.enabled || Car_Moving_Model_Type!='F' || (model!="A" && model!="M" && model!="E" && model!="H") ||
            (SimPlugin::GetPluginTakeOverState() && (SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarChangeLane)
              || SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing))))
            throw std::invalid_argument("Lane change model unavailable at this boundary");
        Change_Lane_Model_Type=model[0];
        boost::json::object receipt{{"result","command_applied"},{"command_id",g_next_command_id++},
            {"version",++g_state_version},{"effective_step",simu_time},{"lane_change_model",model}};
        SendOpeMsg(boost::json::serialize(receipt),"handleope");
    }
    else if (ope == "setfollowing") {
        if (Car_Moving_Model_Type != 'F') throw std::invalid_argument("Following controls require F mode");
        if (SimPlugin::GetPluginTakeOverState() && SimPlugin::GetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing))
            throw std::invalid_argument("Following plugin is active; builtin model switch would not take effect");
        std::string model = ope_args.at("Model").as_string().c_str();
        if (model != "G" && model != "D") throw std::invalid_argument("Select Gipps (G) or standard IDM (D)");
        if (ope_args.if_contains("ExpectedStep") && ope_args.at("ExpectedStep").as_int64() != simu_time)
            throw std::invalid_argument("Stale decision state");
        if (g_pending_models.size() >= 128) throw std::runtime_error("Command queue full");
        const auto id = g_next_command_id++;
        g_pending_models.push_back({id, model[0]});
        boost::json::object receipt;
        receipt["result"] = "command_queued";
        receipt["command_id"] = id;
        receipt["accepted_step"] = simu_time;
        SendOpeMsg(boost::json::serialize(receipt), "handleope");
        if (g_at_step_boundary) ApplyModelCommands();
    }
    else if (ope == "step") {
        auto count = ope_args.at("Count").as_int64();
        if (count < 1 || count > (std::numeric_limits<int>::max)() - simu_time)
            throw std::invalid_argument("Invalid step count");
        if (!g_at_step_boundary) throw std::invalid_argument("Finish interactive step before stepping");
        if (g_max_sim_step > 0 && simu_time + count > g_max_sim_step)
            throw std::invalid_argument("step_limit_exceeded");
        SimOpe::InitSimEnv();
        is_sim_step = true;
        g_step_target = simu_time + static_cast<int>(count);
        SimOpe::UnsetBlockState();
        SendOpeMsg("{\"result\":\"step_ok\"}", "handleope");
    }
    else if (ope == "hi")
	{
		LOG_INFO("[+] Init backend manager ok!");
	}
	else if (ope == "start")
	{
        if (g_max_sim_step > 0 && simu_time >= g_max_sim_step)
            throw std::invalid_argument("step_limit_reached");
        g_step_target = 0;
		SimOpe::InitSimEnv();// 初始化仿真环境

		SimOpe::UnsetBlockState();
		LOG_INFO("[*] Start(Resume) Sim");
		SendOpeMsg("{\"result\": \"start_ok\"}", "handleope");
	}
	else if (ope == "pause")
	{
        g_step_target = 0;
		SimOpe::SetBlockState();
		LOG_INFO("[*] Pause Sim");
		SendOpeMsg("{\"result\": \"pause_ok\"}", "handleope");
	}
	else if ((ope == "exit") || (ope == "stop"))
	{
		SimOpe::SetBlockState();
		g_running = false;
		//SendOpeMsg("{\"result\": \"exit_ok\"}", "handleope");
	}
	else if (ope == "setroad")
	{
		std::string road_network_file = ope_args.at("File").as_string().c_str();
		std::string true_file_path = g_sim_files_dir + "\\" + road_network_file;
		SimOpe::SetMapFile(true_file_path);
		LOG_INFO("[+] Use Map File: " << Open_File_PathName);
		SendOpeMsg("{\"result\": \"setroad_ok\"}", "handleope");
	}
	else if (ope == "setod")
	{
		if (ope_args.if_contains("File"))
		{// 从本地文件中读取配置参数
			std::string od_path = ope_args.at("File").as_string().c_str();
			std::string true_file_path = g_sim_files_dir + "\\" + od_path;
			SimOpe::SetODFile(true_file_path);
			LOG_INFO("[+] Use OD File: " << Config_File_PathName);
			SendOpeMsg("{\"result\": \"setod_ok\"}", "handleope");
		}
	}
	else if (ope == "setmaxstep")
	{
		auto step = ope_args.at("Step").as_int64();
        if (step < 0 || step > (std::numeric_limits<int>::max)()) throw std::invalid_argument("Step out of range");
        if (step && (step < simu_time || step < g_step_target))
            throw std::invalid_argument("step_limit_below_current_or_pending_step");
		g_max_sim_step = static_cast<int>(step);
		LOG_INFO("[+] Set Max Sim Step: " << g_max_sim_step);
		SendOpeMsg("{\"result\": \"setmaxstep_ok\"}", "handleope");
	}
	else if (ope == "changesimmode")
	{
		std::string mode = ope_args.at("Mode").as_string().c_str();
        if (!g_at_step_boundary) throw std::invalid_argument("Change mode at a completed step boundary");
		if (mode == "STEP")
			is_sim_step = true;
		else if (mode == "INTEROPE")
			is_sim_step = false;
        else throw std::invalid_argument("Unknown simulation mode");
		LOG_INFO("[*] Change Sim Mode: " << mode);
		SendOpeMsg("{\"result\": \"changesimmode_ok\"}", "handleope");
	}
	else if (ope == "setmainplugin") 
	{
		bool ope_result = false;
		std::string type = ope_args.at("ConType").as_string().c_str();
		std::string name = ope_args.at("Name").as_string().c_str();
		if (type == "pv") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kProduceVeh, name);
		}
		else if (type == "cf") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing, name);
		}
		else if (type == "cl") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kCarChangeLane, name);
		}
		else if (type == "lr") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kLinkRun, name);
		}
		else if (type == "cr") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kCrossRun, name);
		}
		else if (type == "cu") {
			ope_result = SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kControllerRun, name);
		}
		if (ope_result) SimPlugin::EnablePluginTakeOver();
		if (!ope_result) {
			LOG_ERROR("[!] Set Main Plugin: " << type << " " << name << " Err!");
			SendOpeMsg("{\"result\": \"setmainplugin_err\"}", "handleope");
		}
		else {
			LOG_INFO("[*] Set Main Plugin: " << type << " " << name << " OK!");
			SendOpeMsg("{\"result\": \"setmainplugin_ok\"}", "handleope");
		}
	}
	else if (ope == "setdelay") 
	{
		auto requested_delay = ope_args.at("Delay").as_int64();
        int new_delay = static_cast<int>((std::max)(int64_t(0), (std::min)(int64_t(1000), requested_delay)));
		if (new_delay < 0) new_delay = 0;
		if (new_delay > 1000) new_delay = 1000;
		sim_delay_ms = new_delay;//毫秒
		LOG_INFO("[*] Set New Delay: " << new_delay);
		SendOpeMsg("{\"result\": \"setdelay_ok\"}", "handleope");
	}
	else { throw std::invalid_argument("Unknown engine operation"); }
	return ope;
    } catch (const std::exception& e) {
        LOG_ERROR("Invalid command: " << e.what());
        boost::json::object error{{"result", "command_err"}};
        if (dynamic_cast<const std::invalid_argument*>(&e)) error["reason"] = e.what();
        SendOpeMsg(boost::json::serialize(error), "handleope");
        return "err";
    }
}

/**
 * @brief 仿真工作线程.
 */
void SimWorkThread()
{
	//extern CSimuFun* simuFun;
	CSimuFun* simuFun = nullptr;
	CSimuFun::SimContext sim_context = { -2,-2,-2,-2 }; //仿真(操作)上下文
	while (g_running)
	{
		SimOpe::TryBlockCurrentFlow();
        if (!g_running) break;
        std::lock_guard<std::mutex> state_lock(g_sim_mutex);
        if (!g_running) break;
        if (SimOpe::IsBlocked()) continue;
        if (ReachedStepLimit()) { g_step_target = 0; SimOpe::SetBlockState(); continue; }
        simuFun = CSimuFun::GetCSimuFunInstance();
        try {
        if (g_at_step_boundary) ApplyModelCommands();

		std::string sim_result;
		if (is_sim_step) {//仿真一步
			sim_result = simuFun->Simu_Go_A_Step(nullptr, sim_delay_ms);
		}
		else{ //仿真一个操作
			sim_result = simuFun->Simu_Go_A_Step(&sim_context, sim_delay_ms);
			if (sim_result.find("sim_one_step") != std::string::npos) {
				sim_context.gen_veh_link_i = -2;
				sim_context.gen_veh_origin_i = -2;
				sim_context.run_veh_id = -2;
				sim_context.controller_cross_i = -2;
			}
		}

		g_at_step_boundary = sim_result.find("sim_one_step") != std::string::npos;
		//TODO: 以仿真步为粒度的暂时不处理
		SendOpeMsg(sim_result, "simdata");
        if (g_at_step_boundary) ApplyModelCommands();

		//判断是否到底最大步
		if (ReachedStepLimit())
		{
            g_step_target = 0;
			SimOpe::SetBlockState();//阻塞
		}
        } catch (const std::exception& e) {
            LOG_ERROR("Simulation paused after error: " << e.what());
            g_step_target = 0;
            SimOpe::SetBlockState();
        }
	}

}

// Ensure the worker exits before Python and event resources are released.
class SimWorkerGuard {
    std::thread& thread_;
public:
    explicit SimWorkerGuard(std::thread& thread) : thread_(thread) {}
    void stop() {
        if (!thread_.joinable()) return;
        g_running = false;
        SimOpe::UnsetBlockState();
        if (thread_.joinable()) thread_.join();
    }
    ~SimWorkerGuard() { stop(); }
};

class PluginEnvGuard {
public:
    ~PluginEnvGuard() {
        if (SimPlugin::GetSimPluginEnvState()) {
            SimPlugin::EndEnableMutliThreads();
            SimPlugin::ShutdownSimPluginEnv();
        }
    }
};

int main(int argc, const char* argv[])
{
	// 解析命令行参数
	args::ArgumentParser parser("SimEng (Plugin + Interactive version).", "SimEngPI version [1.0].");
	args::HelpFlag help(parser, "help", "Display this help menu", { 'h', "help" });
	args::Flag arg_background(parser, "background", "Run the app without console (background)", { 'b', "back" });
	args::ValueFlag<int> arg_log_level(parser, "loglevel", "Set Log Output level (0:trace,1:debug,2:info,3:warning,4:error,5:fatal)", { 'l', "log" });
	args::Group group_sim(parser, "Below group is for set sim info", args::Group::Validators::DontCare);
	args::ValueFlag<std::string> arg_seed(group_sim, "seed", "Deterministic builtin random seed (0..4294967295)", { "seed" });
	args::ValueFlag<std::string> arg_sim_id(group_sim, "simid", "Set SimID", { 's', "sid" });
	args::ValueFlag<std::string> arg_sim_files(group_sim, "simfile", "SimFiles(OD/Road/Plugins) Path", { 'f', "sfile" });
	args::ValueFlag<std::string> arg_roadnetwork(group_sim, "roadnetwork", "Road File Path", { 'r', "road" });
	args::ValueFlag<std::string> arg_sim_od(group_sim, "simod", "OD File Path", { 'o', "od" });
	args::Group group_online(parser, "Below group is for set online info (If PORT are not set, offline mode is used.)", args::Group::Validators::DontCare);
	args::ValueFlag<std::string> arg_connect_ip(group_online, "connectip", "Set IP to Connect (default 127.0.0.1)", { 'i', "ip" });
	args::ValueFlag<std::string> arg_connect_port(group_online, "connectport", "Set Port to Connect", { 'p', "port" });
	args::ValueFlag<std::string> arg_ws_url(group_online, "connectws", "Set Ws Url to Connect", { 'w', "ws" });
	args::Group group_plugin(parser, "Below group is for set plugin info", args::Group::Validators::DontCare);
	args::Flag arg_noplugin(group_plugin, "nopugin", "Launch without plugin env", {'n', "noplugin"});
	args::ValueFlag<std::string> arg_py_home(group_plugin, "pyhome", "Set Python Env Home", { 'y', "pyhome" });
	args::ValueFlag<std::string> arg_plugin_dir(group_plugin, "plugindir", "Set Plugin Dir", { 'd', "plugin" });


	try
	{
		parser.ParseCLI(argc, argv);
	}
	catch (args::Help)
	{
		std::cout << parser;
		return 0;
	}
	catch (args::ParseError e)
	{
		std::cerr << e.what() << std::endl;
		std::cerr << parser;
		return 1;
	}
	catch (args::ValidationError e)
	{
		std::cerr << e.what() << std::endl;
		std::cerr << parser;
		return 1;
	}
	// 设置控制台输出编码
    if (arg_seed) {
        const auto seed = args::get(arg_seed);
        if (seed.empty() || seed.size() > 10 || seed.find_first_not_of("0123456789") != std::string::npos ||
            std::stoull(seed) > (std::numeric_limits<unsigned int>::max)()) {
            std::cerr << "Seed must be an unsigned 32-bit integer" << std::endl;
            return 1;
        }
        g_random_seed = static_cast<unsigned int>(std::stoull(seed));
        std::srand(*g_random_seed);
        VehGeneratingInterval::seed_random(*g_random_seed);
        Seed_MultiDest_Random(*g_random_seed);
    }
	SetConsoleOutputCP(65001);
	if (arg_background) {
		HWND hwnd = GetConsoleWindow();
		ShowWindow(hwnd, SW_HIDE);//隐藏窗口
	}

	int log_level = 2;//默认INFO
	if (arg_log_level) { log_level = args::get(arg_log_level); if (log_level < 0 || log_level > 5) log_level = 2; }

	//初始化日志
	Logger::Instance().Init("test.log", Logger::console, log_level, 1, 1);
	LOG_INFO("[+] Init BLog Over!");

	// 设置当前工作目录为程序的当前目录
	char path[MAX_PATH];
	DWORD result = GetModuleFileNameA(NULL, path, MAX_PATH);
	std::string full_path(path);
	std::string directory = full_path.substr(0, full_path.find_last_of("\\/"));// 获取路径的目录部分（不包括文件名和扩展名）
	if (!SetCurrentDirectoryA(directory.c_str())) {
		LOG_ERROR("Error changing working directory.");
		return 1;
	}
	LOG_INFO("[+] SetWorkDir: " << directory);


	// 解析仿真ID
	std::string sim_id;
#ifndef _DEBUG
	if (!arg_sim_id)
	{
		LOG_FATAL("[!] No SimID!");
		return 1;
	}

	sim_id = args::get(arg_sim_id);
#else 
	sim_id = "DEBUG_MODE";
#endif // _DEBUG

	//以前的遗留代码 设置仿真ID
	m_GSimID = sim_id;
	blockThreadSt = 1;// 没什么用
	LOG_INFO("[+] Set SimID " << m_GSimID << " Over!");

	if (arg_sim_files) g_sim_files_dir = args::get(arg_sim_files);
	LOG_INFO("[+] Set SimFiles Path: " << g_sim_files_dir << " Over!");
	if (arg_roadnetwork) {
		Open_File_PathName = g_sim_files_dir + "\\" + args::get(arg_roadnetwork);
		LOG_INFO("[+] Use RoadNetwork File: " << Open_File_PathName);
	}
	Config_File_PathName = g_sim_files_dir + "\\" + "od.xml";
	if (arg_sim_od) Config_File_PathName = g_sim_files_dir + "\\" + args::get(arg_sim_od);
	LOG_INFO("[+] Use OD File: " << Config_File_PathName);


	PluginEnvGuard plugin_guard;
	if (!arg_noplugin)
	{
		// 启动插件环境
		std::string py_home = directory + "\\..\\..\\..\\vcpkg_installed\\x64-windows\\x64-windows\\tools\\python3";
		std::string plugin_dir = ".\\" + g_sim_files_dir + "\\plugins";
		if (arg_py_home) py_home = args::get(arg_py_home);
		if (arg_plugin_dir)	plugin_dir = args::get(arg_plugin_dir);

		LOG_INFO("[+] Start Init Plugin Env: " << plugin_dir);
		if (!SimPlugin::StartSimPluginEnv(py_home, plugin_dir)) return 1;
		int plugin_num = SimPlugin::InitSimPluginAll();
		LOG_DEBUG("[#] Find Plugin Count: " << plugin_num);
		LOG_INFO("[+] Init Plugin Env Over");

		//DEBUG TEST
		//SimPlugin::SetMainPlugin(SimPlugin::PLUGININFO::kCarFollowing, "example");
		//SimPlugin::EnablePluginTakeOver();

		//主线程释放全局解释器的锁 允许工作线程调用python解释器
		SimPlugin::EnableMutliThreads();
	}
	else 
	{
		LOG_INFO("[-] Launch as no plug-in!");
	}


	//单机版时, WebParamInfo通过在PrepareForNewKernel中调用Get_XML_SimConfig从本地读取


	// 新建仿真线程
	std::unique_ptr<BWebSocket> websocket_owner;
	std::thread t_simwork(&SimWorkThread);
	SimUtils::SetThreadName((uint64_t)t_simwork.native_handle(), "SimWorkThread");
	SimWorkerGuard worker_guard(t_simwork);
	LOG_INFO("[+] Base Initialization Complete!");

	while (g_running)
	{
		if (arg_connect_port)
		{// 连接到后端管理服务上
			std::string c_ip = "127.0.0.1", c_port = "3822", c_ws_url = "/ws/exe/debug";
			//如果没指定ws_url 则默认连接/ws/exe/simid 如果simfiles参数存在则连接/ws/exe/simfiles
			if (arg_sim_files)
				c_ws_url = "/ws/exe/" + args::get(arg_sim_files);
			else
				c_ws_url = "/ws/exe/" + m_GSimID;

			if (arg_connect_ip) c_ip = args::get(arg_connect_ip);
			if (arg_connect_port) c_port = args::get(arg_connect_port);
			if (arg_ws_url) c_ws_url = args::get(arg_ws_url);
			websocket_owner.reset(new BWebSocket(c_ip, c_port, c_ws_url));
            g_bws = websocket_owner.get();
			if (!g_bws->connect()) {
				LOG_FATAL("[!] Connect websocket to backend failed!");
				return 1;
			}
			LOG_INFO("[+] Connect websocket to backend ok...");
			std::string hello_msg = boost::str(boost::format("{\"type\":\"backend\", \"ope\":\"hello\", \"time\":%1%}")%SimUtils::TimestampConvert("-1", "milliseconds"));
			g_bws->send_text(hello_msg);

			while (1) {
				std::string msg = g_bws->receive_text();
				if (msg.empty()) {
					LOG_ERROR("[!] ws recv msg is empty! something went wrong...");
					worker_guard.stop();
                    g_bws->close();
					return 1;
				}
				LOG_DEBUG("[#] Recv Msg: " << msg);
				std::string result = HandleOpe(msg, "online");
				if ((result == "exit") || (result == "stop")) break;
			}
			worker_guard.stop();
            g_bws->close();
			LOG_INFO("[-] connect websocket to backend close...");
			g_running = false;
			break;
		}
		else
		{// 单机调试模式
            std::string input_cmd;
            // Never interleave an interactive prompt with machine-readable pipe replies.
            DWORD console_mode = 0;
            if (GetConsoleMode(GetStdHandle(STD_INPUT_HANDLE), &console_mode))
                std::cout << "[>] ";
            if (!std::getline(std::cin, input_cmd)) { g_running = false; break; }
            if (!input_cmd.empty() && input_cmd.back() == '\r') input_cmd.pop_back();
            if (input_cmd.empty()) continue;
            if (input_cmd == "q" || input_cmd == "quit") { g_running = false; break; }

			// 转成需要的json字符串
			std::string json_cmd = input_cmd.front() == '{' ? input_cmd : SimOpe::Offline2OnlineOpe(input_cmd);
			if (!json_cmd.empty())
			{
				std::string result = HandleOpe(json_cmd, "offline");
			}
		}
	}

	worker_guard.stop();
    websocket_owner.reset();
    g_bws = nullptr;
	SimPlugin::EndEnableMutliThreads();

	// 退出前的工作
	SimOpe::ClearSimOpeEnv();
	blockThreadSt = -1;

	LOG_DEBUG("[#] EXIT!");
	return 0;
}

/******************************以下为原代码逻辑***********************************/
void SetWebParm(webParm* web)
{
    if (!web || web->roadNum < 0 || web->roadNum > MAX_ROAD_NUMBER ||
        web->controllerNum < 0 || web->controllerNum > MAX_SIGNAL_NUMBER)
        throw std::invalid_argument("Invalid legacy DLL configuration size");
    webParmInfo = {};
    webParmInfo.roadNum = web->roadNum;
    webParmInfo.laneNum = web->laneNum;
    webParmInfo.controllerNum = web->controllerNum;
    webParmInfo.flow.assign(web->flow, web->flow + web->roadNum);
    webParmInfo.signal.assign(web->signal, web->signal + web->controllerNum);
    webParmInfo.od.resize(web->roadNum);
    for (int i = 0; i < web->roadNum; ++i) {
        auto& row = webParmInfo.od[i];
        row.orgin = web->od[i].orgin;
        row.inputPath = web->od[i].inputPath;
        row.dist.assign(web->od[i].dist, web->od[i].dist + web->roadNum);
    }
}

bool SimInit(char* MapPath, char* SimID, char* kafIP, webParm* web)
{
	//设置仿真地图路径
	Open_File_PathName = MapPath;

	//设置仿真号
	m_GSimID = SimID;

	//初始化线程标识
	blockThreadSt = 1;

	//设置仿真参数
	SetWebParm(web);

	//设置kafka的Broker IP
	kafBroker = kafIP;
	return true;
}

int BlockThreadSt()
{
	return blockThreadSt;
}

// DLL导出函数 - 设置仿真步，并开始仿真；
bool SetSimStep(int step)
{
    if (step < 0 || step > (std::numeric_limits<int>::max)() - simu_time) return false;
	clock_t start, end;
	ofstream TimeOutFile;
	//extern CSimuFun* simuFun;
	CSimuFun* simuFun = CSimuFun::GetCSimuFunInstance();
	/// ////这里必须要加上 不加上资源会调用错误
	//AFX_MANAGE_STATE(AfxGetStaticModuleState());

	TrafficSim* sim = TrafficSim::GetTrafficSimInstance();
	sim->PrepareForNewKernel();//路网初始化
	//mKafSend = new KafSend();
	//USES_CONVERSION;
	string MapPath = Open_File_PathName;
	string simID = m_GSimID;
	string kafIP = kafBroker;
	initInfoLogOut(MapPath, simID, kafIP, &webParmInfo);
	simuFun->Set_Controller_State(Current_Control_Type, simu_time);
	eachSetStep = step + simu_time;

	start = clock();
	if (!Is_Sim_Started) {
		Is_Sim_Started = true;
	}
	while (simu_time < eachSetStep)
	{
		//等待本次设置的仿真步进行仿真

		std::cout << "Step " << simu_time << ":" << endl;
		simuFun->Simu_Go_A_Step();
	}
	end = clock();
	std::cout << "本次仿真步数为: " << step << ". 耗时: " << (double)(end - start) / CLOCKS_PER_SEC << "秒. " << endl;

	return true;
}

void SimStopRel()
{
	kafStop = true;
	mSignal = STOP;
	blockThreadSt = -1;
}
