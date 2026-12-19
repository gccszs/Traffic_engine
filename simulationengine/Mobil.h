#pragma once
#include <cmath>

// Acceleration terms in m/s^2. Evaluate both affected followers.
// https://traffic-simulation.de/info/info_MOBIL.html
namespace mobil {
constexpr double minimum_gap = 2.0;
constexpr double max_braking = 4.0;
constexpr double politeness = 0.3;
constexpr double threshold = 0.2;
inline double incentive(double own_before, double own_after, double old_back_before,
                        double old_back_after, double new_back_before, double new_back_after) {
    return own_after - own_before + politeness *
        (old_back_after - old_back_before + new_back_after - new_back_before);
}
inline bool safe(double front_gap, double rear_gap, double own_after, double new_back_after) {
    return front_gap >= minimum_gap && rear_gap >= minimum_gap &&
        own_after >= -max_braking && new_back_after > -max_braking;
}
}
