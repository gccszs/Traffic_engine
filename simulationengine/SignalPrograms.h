#pragma once
#include "Global.h"
#include <boost/json.hpp>
#include <cmath>
#include <stdexcept>

namespace SignalPrograms {
using boost::json::array;
using boost::json::object;
using boost::json::value;
using Pair = std::pair<int, int>;

inline int number(const value& v, int low, int high) {
    if (!v.is_int64() || v.as_int64() < low || v.as_int64() > high)
        throw std::invalid_argument("Signal program integer out of range");
    return static_cast<int>(v.as_int64());
}

// Use the local tangent at the stop line, not the bearing of a curved road.
// Only opposing arms (within 30 degrees) may share a protected phase.
// The ordinary connector/receiving-lane conflict checks still apply.
inline bool opposite(int a, int b) {
    const auto direction = [](int link) {
        const auto* lane = Lane_Array[link][0];
        const auto* end = lane->Lane_Cell[lane->Cell_Number-1]->Cell_Center;
        const auto* start = lane->Cell_Number > 1 ?
            lane->Lane_Cell[lane->Cell_Number-2]->Cell_Center : &Link_Array[link]->Lane_Middle_Start_Point[0];
        return std::make_pair(end->x-start->x, end->y-start->y);
    };
    const auto [x,y] = direction(a);
    const auto [u,v] = direction(b);
    const double lengths = std::hypot(x,y) * std::hypot(u,v);
    return lengths > 0 && x*u+y*v <= -std::sqrt(.75)*lengths;
}

inline MovementPeriod parsePeriod(const object& row, const MovementPeriod* previous,
                                  const std::map<Pair,char>& legal) {
    MovementPeriod period{};
    period.start = number(row.at("start_step"), 0, 1000000000);
    const auto& phases = row.at("phases").as_array();
    if (phases.empty() || phases.size() > 64) throw std::invalid_argument("Invalid phase count");
    std::set<Pair> covered;
    for (const auto& entry : phases) {
        const auto& spec = entry.as_object();
        MovementPhase phase{number(spec.at("green"),5,300), number(spec.at("yellow"),1,30),
                            number(spec.at("all_red"),1,30), {}};
        const auto& moves = spec.at("movements").as_array();
        if (moves.empty() || moves.size() > legal.size()) throw std::invalid_argument("Invalid movement count");
        for (const auto& m : moves) {
            const auto& pair = m.as_array();
            if (pair.size() != 2) throw std::invalid_argument("Expected a road pair");
            const Pair key{number(pair[0],0,G_Link_Number-1), number(pair[1],0,G_Link_Number-1)};
            if (!legal.count(key) || !phase.movements.insert(key).second)
                throw std::invalid_argument("Unknown or duplicate movement");
            for (const auto& other : phase.movements) {
                if (other.first == key.first) continue;
                if (other.second == key.second || !opposite(other.first,key.first) ||
                    (legal.at(other)=='L') != (legal.at(key)=='L'))
                    throw std::invalid_argument("Conflicting movements at P" +
                        std::to_string(period.phases.size()+1) + " (R" + std::to_string(other.first) +
                        ", R" + std::to_string(key.first) + ")");
            }
            covered.insert(key);
        }
        period.cycle += phase.duration();
        period.phases.push_back(std::move(phase));
    }
    if (covered.size()!=legal.size()) throw std::invalid_argument("Missing controlled movement");
    period.offset = number(row.at("offset"), 0, period.cycle-1);
    if (!previous) {
        if (period.start != 0) throw std::invalid_argument("First period must start at zero");
        period.epoch = period.offset ? period.offset-period.cycle : 0;
    } else {
        if (period.start <= previous->start || period.start <= previous->epoch)
            throw std::invalid_argument("Periods overlap before alignment");
        const int elapsed = (period.start-previous->epoch) % previous->cycle;
        period.boundary = period.start + (previous->cycle-elapsed)%previous->cycle;
        period.epoch = period.boundary + (period.offset - period.boundary % period.cycle + period.cycle) % period.cycle;
    }
    return period;
}

// A file replaces the batch as a whole. Retain the original approach cycles
// underneath so clearing the file at step zero is lossless.
inline void replace(const array& batch) {
    std::map<int,MovementProgram> staged;
    for (const auto& entry : batch) {
        const auto& spec = entry.as_object();
        const int id = number(spec.at("cross_id"),0,G_Cross_Number-1);
        const auto* cross = Cross_Array[id];
        if (!cross || !cross->Explicit_Signal_Approaches || staged.count(id))
            throw std::invalid_argument("Unknown or duplicate imported signal");
        std::map<Pair,char> legal;
        for (int source : IncomingLinks[id]) {
            const auto* road = Link_Array[source];
            if (road->Explicit_Signal_Slot < 0 || road->End_Object != cross) continue;
            for (const auto& move : road->Explicit_Movements)
                legal.emplace(Pair{source, move.first}, move.second.turn);
        }
        auto& periods = staged[id].periods;
        const auto& rows = spec.at("periods").as_array();
        if (rows.empty() || rows.size()>96) throw std::invalid_argument("Invalid period count");
        for (const auto& row : rows) {
            try {
                periods.push_back(parsePeriod(row.as_object(),periods.empty()?nullptr:&periods.back(),legal));
            } catch (const std::invalid_argument& e) {
                throw std::invalid_argument("Cross " + std::to_string(id) + ": " + e.what());
            }
        }
    }
    for (int id=0; id<G_Cross_Number; ++id) {
        auto* cross = Cross_Array[id];
        if (!cross || !cross->Explicit_Signal_Approaches) continue;
        const auto it = staged.find(id);
        if (it == staged.end()) cross->movementProgram.periods.clear();
        else cross->movementProgram = std::move(it->second);
    }
}

inline object snapshot(int id, int step) {
    const auto* cross = Cross_Array[id];
    const auto* period = cross->movementProgram.at(step);
    int current = -1;
    array phases;
    const int count = period ? static_cast<int>(period->phases.size()) : cross->Explicit_Signal_Approaches;
    for (int slot=0; slot<count; ++slot) {
        const auto* plan = period ? &period->phases[slot] : nullptr;
        char color = period ? period->color(slot,step) : 'R';
        array approaches, movements;
        for (int source : IncomingLinks[id]) {
            const auto* link = Link_Array[source];
            if (link->End_Object != cross || link->Explicit_Signal_Slot < 0) continue;
            if (!plan && link->Explicit_Signal_Slot != slot) continue;
            if (!plan) color = Explicit_Signal_Color(source,step);
            for (const auto& [exit, move] : link->Explicit_Movements)
                if (!plan || plan->movements.count({source,exit}))
                    movements.push_back(array{source,exit,std::string(1,move.turn)});
            for (int laneId=0; laneId<link->Lane_Number; ++laneId) {
                const auto* lane = Lane_Array[source][laneId];
                const auto* stop = lane->Lane_Cell[lane->Cell_Number-1]->Cell_Center;
                array exits;
                for (const auto& move : link->Explicit_Movements)
                    if ((!plan || plan->movements.count({source,move.first})) && Allows_Explicit_Turn(source,laneId,move.first))
                        exits.push_back(move.first);
                if (plan && exits.empty()) continue;
                const int exit = plan && exits.size()==1 ? static_cast<int>(exits[0].as_int64()) : -1;
                approaches.push_back(object{{"link_id",source},{"lane_id",laneId},{"exit_link_id",exit},
                    {"exit_link_ids",std::move(exits)},{"x",stop->x},{"y",stop->y}});
            }
        }
        if (color=='G') current = slot;
        phases.push_back(object{{"id",slot},{"color",std::string(1,color)},
            {"green",plan ? plan->green : cross->GreenTime(slot)},
            {"yellow",plan ? plan->yellow : cross->Signal_Yellow},
            {"all_red",plan ? plan->allRed : cross->Signal_All_Red},
            {"movements",std::move(movements)},{"approaches",std::move(approaches)}});
    }
    object result{{"cross_id",id},{"enabled",false},{"current_phase",current},{"target_phase",-1},
        {"stage","fixed"},{"earliest_switch_time",-1},{"min_green",5},
        {"cycle_seconds",cross->ActiveCycle(step)},{"cycle_start",period ? period->epoch : cross->Signal_Epoch},
        {"yellow",cross->Signal_Yellow},{"all_red",cross->Signal_All_Red},{"actions",array{}},
        {"phases",std::move(phases)}};
    if (period) {
        object info{{"start_step",period->start},{"offset",period->offset},{"boundary",period->boundary}};
        if (period != &cross->movementProgram.periods.back()) {
            info["next_boundary"] = (period+1)->boundary;
            info["next_green"] = (period+1)->epoch;
        }
        result["program"] = std::move(info);
    }
    return result;
}
}
