#include "pch.h"
#include "JunctionFlow.h"
#include "Global.h"
#include "Veh.h"
#include "CoachTrial.h"
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <set>
#include <tuple>
#include <unordered_map>
#include <unordered_set>

namespace {
using Path = CCross_Lane;
using Paths = std::vector<const Path*>;

struct Point {
    double x, y;
    Point operator-(Point p) const { return {x-p.x, y-p.y}; }
    double dot(Point p) const { return x*p.x + y*p.y; }
    double cross(Point p) const { return x*p.y - y*p.x; }
};

Point start(const Path& path) {
    const auto& p = Link_Array[path.Start_Link_ID]->Lane_Middle_End_Point[path.Start_Lane_ID];
    return {p.x, p.y};
}

Point finish(const Path& path) {
    const auto& p = Link_Array[path.End_Link_ID]->Lane_Middle_Start_Point[path.End_Lane_ID];
    return {p.x, p.y};
}

double distanceSquared(Point p, Point a, Point b) {
    const Point ab = b-a, ap = p-a;
    const double t = ab.dot(ab) ? std::clamp(ap.dot(ab)/ab.dot(ab), 0., 1.) : 0.;
    const Point delta = ap - Point{t*ab.x, t*ab.y};
    return delta.dot(delta);
}

// The explicit engine builds straight connectors between lane centre gates.
// Compare their swept corridors, including merges and near-parallel paths.
bool conflict(const Path& a, const Path& b) {
    if ((a.Start_Link_ID == b.Start_Link_ID && a.Start_Lane_ID == b.Start_Lane_ID) ||
        (a.End_Link_ID == b.End_Link_ID && a.End_Lane_ID == b.End_Lane_ID)) return true;
    const Point p = start(a), q = finish(a), r = start(b), s = finish(b);
    if ((q-p).cross(r-p)*(q-p).cross(s-p) < 0 &&
        (s-r).cross(p-r)*(s-r).cross(q-r) < 0) return true;
    const double clearance = 2.4 * Pixel_Per_Cell / Meter_Per_Cell;
    return std::min({distanceSquared(p,r,s), distanceSquared(q,r,s),
                     distanceSquared(r,p,q), distanceSquared(s,p,q)}) < clearance*clearance;
}

struct Load {
    int count = 0;
    const CVeh* head = nullptr;
    int nextIndex = 0;
    // A lane can release at most one head per tick. Its successor may
    // have a different destination when another junction refills the gap.
    const CVeh* second = nullptr;

    void add(const CVeh* car) {
        ++count;
        const auto ahead = [](const CVeh* a, const CVeh* b) {
            return !b || (!a->is_in_cross && (b->is_in_cross || a->Cell_Loc > b->Cell_Loc));
        };
        if (ahead(car,head)) {
            second = head;
            head = car;
            nextIndex = car->Current_Link_Index + (car->is_in_cross ? 2 : 1);
        } else if (ahead(car,second)) second = car;
    }
};

using Occupancy = std::unordered_map<const CLane*, Load>;

// Include cars already in a connector as reservations at their receiving lane.
// Allow 5 m for a car and 3 m for the standstill gap and cell rounding.
int capacity(const CLane* lane) {
    return std::max(1, int(lane->Cell_Number * double(Meter_Per_Cell) / (VEHICLE_LENGTH + 3)));
}

bool eligible(const CVeh& car, int index, int lane) {
    if (index < 0 || index+1 >= MAX_ROUTE_LENGTH) return false;
    const int next = car.Current_Route_Array[index], after = car.Current_Route_Array[index+1];
    if (next < 0 || next >= G_Link_Number) return false;
    return after < 0 || !Link_Array[next]->Explicit_Approach || Allows_Explicit_Turn(next, lane, after);
}

// Only the last storage slot can close a cycle. Follow the actual queue
// leaders' routes until a compatible lane has room. Count the slot about to
// be freed by this movement, so circulating traffic can advance into a gap.
bool room(const Occupancy& occupied, const CLane* source, const CLane* target, const CVeh& car) {
    const auto it = occupied.find(target);
    const int count = it == occupied.end() ? 0 : it->second.count;
    // Keep one physical space in reserve for traffic already inside a
    // saturated loop. External arrivals may never consume this reserve.
    const bool reserve = count >= capacity(target);
    if (count > capacity(target)) return false;
    if (count+1 < capacity(target)) return true;
    bool canRotate = false;
    std::vector<const CLane*> work{target};
    std::unordered_set<const CLane*> visited;
    while (!work.empty()) {
        const auto* lane = work.back();
        work.pop_back();
        if (!visited.insert(lane).second) continue;
        const auto pos = occupied.find(lane);
        Load load = pos == occupied.end() ? Load{} : pos->second;
        if (lane == target) {
            if (!load.head) load = {1, &car, car.Current_Link_Index+2};
        } else if (lane == source) {
            return !reserve || load.count >= capacity(lane);
        } else if (load.count < capacity(lane)) {
            if (!reserve) return true;
            continue;
        } else if (load.head && !load.head->is_in_cross && Have_Space_In_Target_Lane(load.head->Link_Loc, load.head->Lane_Loc, 0)) {
            canRotate = true;
        }
        if (!load.head || load.nextIndex >= MAX_ROUTE_LENGTH) continue;
        const int next = load.head->Current_Route_Array[load.nextIndex];
        if (next < 0) {
            if (!reserve) return true;
            continue;
        }
        for (int i=0; i<Link_Array[next]->Lane_Number; ++i)
            if (eligible(*load.head, load.nextIndex, i)) work.push_back(Lane_Array[next][i]);
    }
    // A one-slot link can be the shared gap of two cycles. Allow a
    // handoff only when the resulting loop still has physical clearance.
    return !reserve && count == 0 && canRotate;
}

struct Junction {
    Paths active;
    Paths admitted;
    Paths waiting;
    std::unordered_set<const CLane*> held;
    std::vector<CVeh*> requests;
};

void admit(CVeh& car, Junction& junction, Occupancy& occupied) {
    const int link = car.Link_Loc, lane = car.Lane_Loc;
    const int cross = Link_Array[link]->End_Object->Object_ID;
    const auto* source = Lane_Array[link][lane];
    const int index = car.Current_Link_Index+1;
    if (index < 1 || index+1 >= MAX_ROUTE_LENGTH || !car.ApproachIsGreen(link)) return;
    const int next = car.Current_Route_Array[index];
    const Path* best = nullptr;
    const Path* waiting = nullptr;
    car.junction_wait = "turn_lane";
    for (int id : source->connectors) {
        const auto* path = Cross_Lane_Array[cross][id];
        const int exit = path->End_Lane_ID;
        if (path->End_Link_ID != next || !eligible(car,index,exit)) continue;
        const auto* target = Lane_Array[next][exit];
        car.blocking_vehicle = -1;
        if (junction.held.count(target)) {
            car.junction_wait = "reserved";
            continue;
        }
        if (!Have_Space_In_Target_Lane(next,exit,0) || !car.RoadFootprintRoom(next,exit,0,0)) {
            car.junction_wait = "downstream";
            for (int i=0; i<target->Cell_Number; ++i) {
                const auto* leader = target->Lane_Cell[i]->GetVehFromCell();
                if (leader) { car.blocking_vehicle = leader->Veh_ID; break; }
            }
            continue;
        }
        if (!room(occupied,source,target,car)) {
            car.junction_wait = "storage";
            const auto load = occupied.find(target);
            if (load != occupied.end() && load->second.head) car.blocking_vehicle = load->second.head->Veh_ID;
            continue;
        }
        car.junction_wait = "conflict";
        const auto overlaps = [&](const Path* other) { return conflict(*path,*other); };
        if (std::any_of(junction.waiting.begin(),junction.waiting.end(),overlaps)) continue;
        // An older request already blocked by this tick's batch must not
        // prevent compatible lanes from joining that same batch. Next tick
        // these reservations become active and the oldest waiter takes priority.
        if (std::any_of(junction.admitted.begin(),junction.admitted.end(),overlaps)) continue;
        if (std::any_of(junction.active.begin(),junction.active.end(),overlaps)) {
            if (!waiting) waiting = path;
            continue;
        }
        if (!best || std::abs(exit-lane) < std::abs(best->End_Lane_ID-lane)) best = path;
    }
    if (!best) {
        // Let an already occupied path clear for the oldest feasible request.
        // A blocked downstream lane must not reserve the entire junction.
        if (waiting) junction.waiting.push_back(waiting);
        car.Update_Loc_And_Spd(&car,0.);
        return;
    }
    const double pitch = best->Cell_Length_Coordinate / Pixel_Per_Cell;
    const double speed = pitch > 0 ? car.Cur_Spd / pitch : 1.;
    const int remaining = source->Cell_Number-car.Cell_Loc;
    const int excess = std::max(0,car.RoadAdvance(car.Cur_Spd)-remaining);
    const int advance = ConnectorAdvance(*best,speed);
    const int entry = pitch > 0 ? std::min({int(excess/pitch),advance,best->Cell_Number-1}) : 0;
    car.Enter_Cross(link,lane,car.Cell_Loc,best->Cross_Lane_ID);
    if (!car.is_in_cross) return;
    if (entry > 0) car.Veh_Run_in_Cross(cross,best->Cross_Lane_ID,0,best->Cross_Lane_ID,entry);
    car.Cur_Spd = std::min(speed,double(advance));
    car.junction_arrival = -1;
    car.junction_wait = nullptr;
    junction.admitted.push_back(best);
    auto& from = occupied.at(source);
    --from.count;
    from.head = from.second;
    from.second = nullptr;
    if (from.head) from.nextIndex = from.head->Current_Link_Index + (from.head->is_in_cross ? 2 : 1);
    occupied[Lane_Array[next][best->End_Lane_ID]].add(&car);
}
}

void ResolveJunctionRequests() {
    if (std::none_of(g_all_vehs.begin(),g_all_vehs.end(),[](const VEHINFO& item) {
        return item.is_in_network && item.p_veh->junction_requested;
    })) return;
    Occupancy occupied;
    std::map<int,Junction> nodes;
    for (const auto& item : g_all_vehs) {
        if (!item.is_in_network) continue;
        auto* car = item.p_veh;
        if (car->is_in_cross) {
            const auto* path = Cross_Lane_Array[car->cross_id][car->cross_lane_id];
            nodes[car->cross_id].active.push_back(path);
            occupied[Lane_Array[path->End_Link_ID][path->End_Lane_ID]].add(car);
        } else {
            const int link = car->Link_Loc;
            occupied[Lane_Array[link][car->Lane_Loc]].add(car);
            const auto* road = Link_Array[link];
            const bool missedCycle = road->Explicit_Signal_Slot >= 0 && car->junction_arrival >= 0 &&
                simu_time-car->junction_arrival >= static_cast<const ACross*>(road->End_Object)->ActiveCycle(simu_time);
            if (car->junction_requested || missedCycle) {
                nodes[Link_Array[link]->End_Object->Object_ID].requests.push_back(car);
            }
        }
    }
    for (auto& entry : nodes) {
        auto& junction = entry.second;
        auto& queue = junction.requests;
        std::sort(queue.begin(),queue.end(),[](const CVeh* a, const CVeh* b) {
            return std::tie(a->junction_arrival,a->Veh_ID) < std::tie(b->junction_arrival,b->Veh_ID);
        });
        for (auto* car : queue) {
            if (car->junction_requested) {
                car->junction_requested = false;
                admit(*car,junction,occupied);
            } else {
                // Two short links with equal signal periods may free an outlet
                // only during a competing green. After a missed cycle retain
                // one available receiving slot until this approach is green.
                const auto* source = Lane_Array[car->Link_Loc][car->Lane_Loc];
                const int index = car->Current_Link_Index+1;
                if (index >= MAX_ROUTE_LENGTH-1 || occupied.at(source).head != car) continue;
                const int next = car->Current_Route_Array[index];
                for (int id : source->connectors) {
                    const auto* path = Cross_Lane_Array[entry.first][id];
                    if (path->End_Link_ID != next || !eligible(*car,index,path->End_Lane_ID)) continue;
                    const auto* target = Lane_Array[next][path->End_Lane_ID];
                    if (!room(occupied,source,target,*car)) continue;
                    junction.held.insert(target);
                    break;
                }
            }
        }
    }
}

int ConnectorAdvance(const CCross_Lane& lane, double speed) {
    const double pitch = lane.Cell_Length_Coordinate * Meter_Per_Cell / Pixel_Per_Cell;
    if (pitch <= 0) return 1;
    const double turnLimit = lane.Turn_Direction == 1 ? 10. : (lane.Turn_Direction == 0 ? 6. : 4.);
    const double limit = std::min({turnLimit, double(Link_Array[lane.Start_Link_ID]->Limited_Speed),
                                  double(Link_Array[lane.End_Link_ID]->Limited_Speed)});
    return std::max(1, int(std::min(limit,speed*pitch + 2.)/pitch));
}

// Use a short-lived snapshot of queues for new trips only. Preserve the OD
// rotation, turn restrictions, and routes of cars already in the network.
std::shared_ptr<Struct_Shortest_Path> DepartureRoute(std::shared_ptr<Struct_Shortest_Path> path) {
    static int sampled = -1;
    static std::vector<int> costs, approaching;
    static std::set<std::pair<int,int>> saturated;
    constexpr int travelSpeed = 10; // metres per second
    constexpr int minuteDistance = 60 * travelSpeed;
    const int* route = path->Shortest_Path;
    if (route[1] < 0 || route[2] < 0 || coach_trial.enabled) return path;
    if (sampled != simu_time || int(costs.size()) != G_Link_Number || g_all_vehs.empty()) {
        sampled = simu_time;
        costs.resize(G_Link_Number);
        approaching.assign(G_Link_Number,0);
        std::map<std::pair<int,int>, int> turns;
        saturated.clear();
        std::vector<int> cycles(G_Link_Number);
        int horizon = minuteDistance;
        for (int i=0; i<G_Link_Number; ++i) {
            costs[i] = Lane_Array[i][0]->Cell_Number;
            const auto* road = Link_Array[i];
            if (road->Explicit_Signal_Slot < 0) continue;
            const auto* cross = static_cast<const ACross*>(road->End_Object);
            if (const auto* period = cross->movementProgram.at(simu_time)) {
                cycles[i] = period->cycle;
                horizon = 2*minuteDistance;
            }
        }
        for (const auto& info : g_all_vehs) {
            if (!info.is_in_network) continue;
            const auto* car = info.p_veh;
            // Keep the one-minute road estimate. For separately timed turns
            // include the next minute of arrivals as well: a platoon already
            // on its way may still be waiting when the next green starts.
            double distance = 0;
            for (int j=car->Current_Link_Index; j>=0 && j+1<MAX_ROUTE_LENGTH &&
                 car->Current_Route_Array[j+1]>=0 && distance < horizon; ++j) {
                const int id = car->Current_Route_Array[j];
                if (j == car->Current_Link_Index && car->is_in_cross) continue;
                if (distance < minuteDistance) ++approaching[id];
                if (cycles[id]) ++turns[{id, car->Current_Route_Array[j+1]}];
                const int begin = j == car->Current_Link_Index ? car->Cell_Loc : 0;
                distance += (Lane_Array[id][0]->Cell_Number-begin)*Meter_Per_Cell;
            }
            if (car->is_in_cross || car->Cur_Spd*Meter_Per_Cell >= 2.) continue;
            const int id = car->Link_Loc;
            costs[id] += 60 / Link_Array[id]->Lane_Number;
        }
        for (int i=0; i<G_Link_Number; ++i)
            costs[i] += 5*approaching[i]/Link_Array[i]->Lane_Number;
        // A full turn queue can spill back over the entire approach.
        // Price each full batch as one cycle of delay in routing cells.
        for (const auto& [movement, count] : turns) {
            const auto [id, next] = movement;
            const auto* road = Link_Array[id];
            const auto& lanes = road->Explicit_Movements.at(next).lanes;
            int spaces = 0;
            for (int lane : lanes) spaces += capacity(Lane_Array[id][lane]);
            if (spaces == 0 || count < spaces) continue;
            const long long cycleCells = travelSpeed * cycles[id] / Meter_Per_Cell;
            const long long cost = costs[id] + cycleCells * (count / spaces);
            costs[id] = int(std::min<long long>(cost, (std::numeric_limits<int>::max)()));
            // Limit only the constrained turn once both its storage and
            // another batch upstream are committed. Try a detour first.
            if (int(lanes.size()) < road->Lane_Number && count >= 2*spaces)
                saturated.insert(movement);
        }
    }
    for (int i=1; i+1<MAX_ROUTE_LENGTH && route[i+1]>=0; ++i) {
        if (costs[route[i]] <= Lane_Array[route[i]][0]->Cell_Number) continue;
        std::shared_ptr<Struct_Shortest_Path> alternate(Shortest_Path('R',route[0],path->End_Link_ID,costs.data()));
        if (!alternate) break;
        // Routing weights are not physical distances.
        alternate->Shortest_Path_Type = 0;
        alternate->Shortest_Path_Dist = 0;
        for (int j=1; j+1<MAX_ROUTE_LENGTH && alternate->Shortest_Path[j+1]>=0; ++j)
            alternate->Shortest_Path_Dist += Lane_Array[alternate->Shortest_Path[j]][0]->Cell_Number;
        path = std::move(alternate);
        break;
    }
    // Backpressure for an oversubscribed bottleneck. Keep the next OD in
    // rotation and retry outside the network rather than stacking vehicles
    // on an already full chain of short approaches.
    for (int i=1; i+1<MAX_ROUTE_LENGTH && path->Shortest_Path[i+1]>=0; ++i) {
        const int id = path->Shortest_Path[i];
        const auto* link = Link_Array[id];
        const int phases = link->Explicit_Signal_Slot < 0 ? 1 :
            static_cast<const ACross*>(link->End_Object)->Explicit_Signal_Approaches;
        // One minute of effective green at a 2.5 s discharge headway.
        constexpr int servicePerMinute = 24;
        if (approaching[id]*phases >= servicePerMinute*link->Lane_Number) return {};
        if (saturated.count({id, path->Shortest_Path[i+1]})) return {};
    }
    return path;
}

// Only meter a newly generated departure at the outer boundary. Check actual
// slow queues in the last 100 metres of the route's eligible lanes. A single
// vehicle on a short segment, or a freely moving platoon, is not spillback.
bool BoundaryQueueFull(const CVeh& car) {
    int congested = 0;
    double distance = 0;
    for (int i=1; i+1 < MAX_ROUTE_LENGTH && distance < 150; ++i) {
        const int id = car.Current_Route_Array[i];
        if (id < 0 || car.Current_Route_Array[i+1] < 0) break;
        distance += Lane_Array[id][0]->Cell_Number*Meter_Per_Cell;
        if (distance > 250) break; // even the final 100 m are outside the local window
        int queued = 0, spaces = 0;
        for (int j=0; j<Link_Array[id]->Lane_Number; ++j) {
            if (!eligible(car,i,j)) continue;
            const auto* lane = Lane_Array[id][j];
            const int cells = std::min(lane->Cell_Number, int(100 / Meter_Per_Cell));
            spaces += std::max(1, int(cells * Meter_Per_Cell / (VEHICLE_LENGTH + 3)));
            for (int k=lane->Cell_Number-cells; k<lane->Cell_Number; ++k) {
                const auto* v = lane->Lane_Cell[k]->GetVehFromCell();
                if (v && v->Cur_Spd * Meter_Per_Cell < 2.) ++queued;
            }
        }
        if (queued && queued*4 >= spaces) ++congested;
        else congested = 0;
        if (congested == 2 || (queued >= 3 && queued*4 >= spaces)) return true;
    }
    return false;
}
