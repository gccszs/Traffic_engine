#pragma once
#include <string>
#include <vector>
#include <limits>
#include <functional>
#include <utility>

struct ExternalSignalState {
    bool enabled = false;
    int current_phase = -1;
    int target_phase = -1;
    std::string stage = "legacy";
    int earliest_switch_time = 0;
    int min_green = 5;
    int yellow = 3;
    int all_red = 2;
};

// A deterministic schedule, queried by CPhase at the exact vehicle simulation time.
// Only CController owns this object. It exposes phase requests, never raw light writes.
class SafeSignalControl {
    bool enabled_ = false;
    int target_ = -1;
    unsigned int previous_green_ = 0;
    int yellow_start_ = 0;
    int green_start_ = 0;
    mutable int released_at_ = -1;
    mutable int checked_at_ = -1;
    std::function<bool()> clearance_check_;
public:
    static constexpr int kMinGreen = 5;
    static constexpr int kYellow = 3;
    static constexpr int kAllRed = 2;
    void set_clearance_check(std::function<bool()> check) { clearance_check_ = std::move(check); }
    bool enabled() const { return enabled_; }
    ExternalSignalState state(int now) const {
        ExternalSignalState result;
        result.enabled = enabled_;
        if (!enabled_) return result;
        if (now >= green_start_ && released_at_ < 0 && checked_at_ != now) {
            checked_at_ = now; // Snapshot clearance once per simulation tick.
            if (now <= (std::numeric_limits<int>::max)() - kMinGreen && clearance_check_ && clearance_check_()) released_at_ = now;
        }
        result.target_phase = target_;
        result.earliest_switch_time = green_start_ + kMinGreen;
        if (now < yellow_start_) result.stage = "initial_hold";
        else if (now < green_start_ - kAllRed) result.stage = "yellow";
        else if (now < green_start_) result.stage = "all_red";
        else if (released_at_ < 0) { result.stage = "all_red"; result.earliest_switch_time = -1; }
        else { result.stage = "green"; result.current_phase = target_; result.earliest_switch_time = released_at_ + kMinGreen; }
        return result;
    }
    char color(int slot, int now) const {
        if (!enabled_ || slot < 0 || slot >= 6) return 'R';
        if (now < yellow_start_) return (previous_green_ & (1u << slot)) ? 'G' : 'R';
        if (now < green_start_ - kAllRed) return (previous_green_ & (1u << slot)) ? 'Y' : 'R';
        if (now < green_start_) return 'R';
        const ExternalSignalState current = state(now);
        return current.stage == "green" && slot == target_ ? 'G' : 'R';
    }
    bool request(int slot, int now, unsigned int initial_green, int initial_hold, std::string& reason) {
        if (slot < 0 || slot >= 6 || now < 0 || initial_hold < 0 || initial_hold > kMinGreen) {
            reason = "invalid_signal_request"; return false;
        }
        if (enabled_) {
            const ExternalSignalState current = state(now);
            if (current.stage != "green") { reason = "signal_transition_in_progress"; return false; }
            if (slot == target_) { reason = "already_active"; return true; }
            if (now < current.earliest_switch_time) { reason = "minimum_green_not_elapsed"; return false; }
            initial_green = 1u << target_;
            initial_hold = 0;
        }
        if (now > (std::numeric_limits<int>::max)() - initial_hold - kYellow - kAllRed - kMinGreen) {
            reason = "signal_time_overflow"; return false;
        }
        enabled_ = true;
        target_ = slot;
        previous_green_ = initial_green;
        yellow_start_ = now + initial_hold;
        green_start_ = yellow_start_ + kYellow + kAllRed;
        released_at_ = -1;
        checked_at_ = -1;
        reason = "transition_scheduled";
        return true;
    }
};
