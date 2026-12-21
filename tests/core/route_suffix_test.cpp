#include <algorithm>
#include <cmath>
#include <iostream>
#include <limits>
using std::max;

#define REQUIRE(check) do { if (!(check)) throw std::runtime_error(#check); } while (0)

// The real vehicle methods below only need this part of the simulation state.
struct TestCross : CMyObject { int Cross_type = 0; };
TestCross* Cross_Array[MAX_CROSS_NUMBER]{};
int Re_Route_Number = 0, Meter_Per_Cell = 1;
double live_time = 0;
double Get_Link_Travel_Time(int link) {
    REQUIRE(link >= 0 && link < G_Link_Number && Link_Array[link]);
    return live_time;
}

struct CVeh {
    int Current_Route_Array[MAX_ROUTE_LENGTH];
    int guard = 0x1234abcd; // detect a one-past-end write even when distance gets reassigned
    int Current_Route_Dist = 10000;
    int Current_Link_Index = 0, End_Link_ID = 0;
    int Link_Travel_Time_Array[MAX_LINK_NUMBER]{};
    int Max_Speed = 4, lane_updates = 0;
    double Cur_Spd = 1, Rely_param = 1;
    bool Re_Route_Flag = false;
    void Clear_Dest_Lane_Array() { ++lane_updates; }
    void Set_Dest_Lane(int) { ++lane_updates; }
    void Dynamic_Route(int, int, int);
    bool Change_Route(int, int);
};

#include "vehicle_routes.inc"

static CVeh vehicle(int current, int end) {
    CVeh v;
    v.Current_Link_Index = current;
    v.End_Link_ID = end;
    std::fill_n(v.Link_Travel_Time_Array, MAX_LINK_NUMBER, 1);
    // Distinct stale entries expose a partial copy or missing tail cleanup.
    std::fill_n(v.Current_Route_Array, MAX_ROUTE_LENGTH, 37);
    v.Current_Route_Array[MAX_ROUTE_LENGTH - 2] = end;
    v.Current_Route_Array[MAX_ROUTE_LENGTH - 1] = -1;
    if (current >= 0 && current < MAX_ROUTE_LENGTH - 1) v.Current_Route_Array[current] = 0;
    return v;
}

static void unchanged(const CVeh& before, const CVeh& after) {
    REQUIRE(std::equal(before.Current_Route_Array, before.Current_Route_Array + MAX_ROUTE_LENGTH,
                       after.Current_Route_Array));
    REQUIRE(before.Current_Route_Dist == after.Current_Route_Dist);
    REQUIRE(before.Current_Link_Index == after.Current_Link_Index);
    REQUIRE(before.End_Link_ID == after.End_Link_ID);
    REQUIRE(std::equal(before.Link_Travel_Time_Array, before.Link_Travel_Time_Array + MAX_LINK_NUMBER,
                       after.Link_Travel_Time_Array));
    REQUIRE(after.lane_updates == 0);
}

static void check_route(int current, int end, bool fits, bool dynamic) {
    CVeh v = vehicle(current, end);
    const CVeh before = v;
    if (dynamic) {
        const int count = Re_Route_Number;
        v.Dynamic_Route(0, 0, 19);
        REQUIRE(Re_Route_Number == count + (fits ? 1 : 0));
        REQUIRE(v.lane_updates == (fits ? 2 : 0));
    } else {
        std::unique_ptr<Struct_Shortest_Path> path(Shortest_Path('D', 1, end, nullptr));
        REQUIRE(path);
        Shortest_Path_Array[1][end] = path.get();
        REQUIRE(v.Change_Route(0, 1) == fits);
        Shortest_Path_Array[1][end] = nullptr;
    }
    REQUIRE(v.guard == before.guard);
    if (!fits) {
        unchanged(before, v);
        return;
    }
    REQUIRE(v.End_Link_ID == end && v.Current_Link_Index == current);
    REQUIRE(v.Current_Route_Dist == (dynamic ? (end - 1) / 2 : max(0, end - 2) * 20));
    for (int i = 0; i < MAX_ROUTE_LENGTH; ++i) {
        const int expected = i < current ? before.Current_Route_Array[i] : i <= current + end ? i - current : -1;
        REQUIRE(v.Current_Route_Array[i] == expected);
    }
}

int main() {
    TestCross nodes[MAX_ROUTE_LENGTH + 1]{};
    CLink links[MAX_ROUTE_LENGTH]{};
    CLane lanes[MAX_ROUTE_LENGTH]{};
    G_Link_Number = MAX_ROUTE_LENGTH;
    for (int i = 0; i <= MAX_ROUTE_LENGTH; ++i) {
        nodes[i].Object_ID = i;
        Cross_Array[i] = &nodes[i];
        if (i == MAX_ROUTE_LENGTH) break;
        Link_Array[i] = &links[i];
        links[i].Object_ID = i;
        links[i].Start_Object = &nodes[i];
        links[i].End_Object = &nodes[i + 1];
        Lane_Array[i][0] = &lanes[i];
        lanes[i].Cell_Number = 20;
    }
    links[0].Next_Straight_Link = 1;  // left and right are absent
    // Index 48 holds the last possible road. Index 49 is reserved for -1.
    for (bool dynamic : {false, true}) {
        for (int current : {0, 8, 24, 25, 45}) {
            check_route(current, 48 - current, true, dynamic);
            check_route(current, 49 - current, false, dynamic);
            check_route(current, 3, true, dynamic);
        }
        for (int invalid : {-1, 48, 49, 50, (std::numeric_limits<int>::max)()})
            check_route(invalid, 3, false, dynamic);
    }
    check_route(47, 1, true, false);
    check_route(47, 2, false, false);

    // A T junction has missing turns. Live costs apply to just this attempt,
    // even when the car is stopped and its speed limit is one cell per step.
    nodes[1].Cross_type = 1;
    live_time = 7;
    CVeh stopped = vehicle(25, 3);
    stopped.Max_Speed = 1;
    stopped.Cur_Spd = 0;
    stopped.Dynamic_Route(0, 0, 19);
    REQUIRE(stopped.Current_Route_Dist == 8);
    REQUIRE(stopped.Link_Travel_Time_Array[1] == 1);
    REQUIRE(stopped.lane_updates == 2);
    stopped.Dynamic_Route(0, 0, 19);
    REQUIRE(stopped.lane_updates == 2);
    nodes[1].Cross_type = 0;
    live_time = 0;

    for (int lane : {-1, 1, MAX_LANE_NUMBER}) {
        CVeh car = vehicle(25, 3);
        const CVeh saved = car;
        car.Dynamic_Route(0, lane, 19);
        unchanged(saved, car);
    }
    CVeh car = vehicle(25, 3);
    const CVeh saved = car;
    Meter_Per_Cell = 0;
    car.Dynamic_Route(0, 0, 19);
    Meter_Per_Cell = 1;
    unchanged(saved, car);
    REQUIRE(!car.Change_Route(0, -1));
    REQUIRE(!car.Change_Route(0, MAX_LINK_NUMBER));
    unchanged(saved, car);

    // Live shortest paths are separately allocated.
    CSimuFun::GetCSimuFunInstance()->Information_Ready = true;
    links[2].Current_On_Link_Time = 12;
    REQUIRE(car.Change_Route(0, 1));
    REQUIRE(car.Current_Route_Dist == 12 && car.Current_Route_Array[29] == -1);
    CSimuFun::GetCSimuFunInstance()->Information_Ready = false;

    // Incomplete and malformed cached proposals must change neither the trip
    // nor the shared route used by other vehicles.
    CVeh v = vehicle(25, 3);
    const CVeh before = v;
    REQUIRE(!v.Change_Route(0, 1));
    Struct_Shortest_Path cached{};
    cached.End_Link_ID = 3;
    Shortest_Path_Array[1][3] = &cached;
    auto reject = [&](std::initializer_list<int> suffix) {
        std::fill_n(cached.Shortest_Path, MAX_ROUTE_LENGTH, 0);
        std::copy(suffix.begin(), suffix.end(), cached.Shortest_Path);
        const auto saved = cached;
        REQUIRE(!v.Change_Route(0, 1));
        unchanged(before, v);
        REQUIRE(std::equal(saved.Shortest_Path, saved.Shortest_Path + MAX_ROUTE_LENGTH, cached.Shortest_Path));
    };
    reject({1, 2, 3}); // no terminator
    reject({1, -1, 3, -1});
    reject({1, 2, 3, 4, -1});
    reject({1, 3, 4, 3, -1});
    reject({1, MAX_LINK_NUMBER, 3, -1});
    reject({1, 3, -1}); // disconnected roads
    reject({2, 3, -1}); // proposed first road does not match the turn
    nodes[2].Object_Type = 'M';
    reject({1, 2, 3, -1}); // premature exit
    std::cout << "Vehicle reroute regression passed: both offsets, exact capacity, stale tails, rejected paths\n";
}
