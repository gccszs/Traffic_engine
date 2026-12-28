#pragma once
#include <algorithm>
#include <set>
#include <utility>
#include <vector>

// An imported movement is a directed pair of road IDs, not a lane or a turn
// class. Two exits of the same class can therefore be controlled separately.
struct MovementPhase {
    int green, yellow, allRed;
    std::set<std::pair<int, int>> movements;

    int duration() const { return green + yellow + allRed; }
};

struct MovementPeriod {
    int start, offset;
    int boundary = 0; // End of the last complete cycle of the previous period.
    int epoch = 0;    // First P1 green. Wait at all-red if alignment requires it.
    int cycle = 0;
    std::vector<MovementPhase> phases;

    char color(int id, int step) const {
        if (step < epoch) return 'R';
        int elapsed = static_cast<int>((static_cast<long long>(step) - epoch) % cycle);
        for (int i = 0; i < id; ++i) elapsed -= phases[i].duration();
        if (elapsed < 0) return 'R';
        const auto& phase = phases[id];
        return elapsed < phase.green ? 'G' : elapsed < phase.green + phase.yellow ? 'Y' : 'R';
    }

    bool allows(int source, int target, int step) const {
        for (int i = 0; i < static_cast<int>(phases.size()); ++i)
            if (phases[i].movements.count({source, target}) && color(i, step) == 'G') return true;
        return false;
    }
};

struct MovementProgram {
    std::vector<MovementPeriod> periods;

    const MovementPeriod* at(int step) const {
        if (periods.empty()) return nullptr;
        const auto next = std::upper_bound(periods.begin(), periods.end(), step,
            [](int t, const MovementPeriod& p) { return t < p.boundary; });
        return next == periods.begin() ? nullptr : &*(next - 1);
    }
};
