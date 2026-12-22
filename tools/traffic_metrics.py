"""Measures derived from complete engine snapshots."""

from collections import Counter, deque
from statistics import median


QUEUE_CELLS = 60


class TrafficMetrics:
    def __init__(self):
        self.history = deque(maxlen=61)
        self.stopped_steps = 0
        self.phase_observations = {}

    def read(self, state, signals, *, advance=False):
        vehicles = state["vehicles"]
        stopped = [vehicle for vehicle in vehicles if vehicle["speed"] == 0]
        approach_queues = Counter((v["link_id"], v["lane_id"]) for v in stopped
                                  if not v["in_cross"] and 0 <= v.get("remaining_cells", -1) < QUEUE_CELLS)
        outlet_occupancy = Counter(v["link_id"] for v in vehicles
                                   if not v["in_cross"] and 0 <= v["cell_id"] < QUEUE_CELLS)
        step, exits = state["step"], state["exited_vehicles"]
        if advance:
            self.stopped_steps += len(stopped)
            self.history.append((step, exits))
        elif not self.history:
            self.history.append((step, exits))
        window_step, window_exits = self.history[0]
        demand = {}
        for controller in signals:
            for phase in controller["phases"]:
                approaches = phase["approaches"]
                queue = sum(approach_queues[a["link_id"], a["lane_id"]] for a in approaches)
                outgoing = {a["exit_link_id"] for a in approaches if a.get("exit_link_id", -1) >= 0}
                for approach in approaches:
                    outgoing.update(approach.get("exit_link_ids", ()))
                occupancy = sum(outlet_occupancy[link] for link in outgoing)
                key = controller["cross_id"], phase["id"]
                samples = self.phase_observations.setdefault(key, deque(maxlen=7))
                if advance:
                    samples.append(queue)
                demand[key] = {"queue": queue, "downstream": occupancy,
                               "forecast_queue": median(samples) if samples else queue}
        result = {"stationary": len(stopped), "approach_queue": sum(approach_queues.values()),
                  "generated": state["generated_vehicles"], "exited": exits,
                  "mean_speed": sum(v["speed"] for v in vehicles) / len(vehicles) if vehicles else 0,
                  "exit_rate_per_minute": (exits - window_exits) * 60 / (step - window_step) if step > window_step else None,
                  "stopped_vehicle_steps": self.stopped_steps,
                  "conservation_gap": state["generated_vehicles"] - exits - len(vehicles)}
        if state.get("units"):
            result["mean_speed_mps"] = (sum(v["speed_mps"] for v in vehicles) / len(vehicles)
                                        if vehicles else None)
        return result, demand
