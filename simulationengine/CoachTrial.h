#pragma once

// Opt-in native, metric two-approach merge A/B fixture. Ordinary scenarios
// retain their historical loading, routing and dynamics.
struct CoachTrial {
    bool enabled = false;
    bool as_coach = false;
    int main = -1, ramp = -1, outlet = -1, target = -1;
    int ordinal = 1, cross = -1, outlane = -1, subject = -1;
    // Test-only contention probe. The matched A/B runs retain fixture signals.
    bool unsignalized_probe = false;
    bool ProbeApproach(int link) const {
        return enabled && unsignalized_probe && (link == ramp || link == main);
    }
};
inline CoachTrial coach_trial;
