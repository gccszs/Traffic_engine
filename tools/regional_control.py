"""Local selection policies consume only phase actions approved by the engine."""

import math
from queue import Empty, Queue
from threading import Thread

from decision_provider import Decision


STRATEGIES = ('fixed', 'actuated', 'pressure')


def imported_green(policy, default, observed):
    """Adjust at most one base green per cycle, keeping every approach in rotation."""
    if policy not in ('actuated', 'pressure'):
        return default
    queue = observed['queue']
    if policy == 'pressure':
        queue = max(queue, observed['forecast_queue']) - observed['downstream']
    # Allow two extra seconds per queued vehicle, bounded by the setcycle API.
    return min(300, default + min(default, max(0, round(2 * queue))))


def local_phase(policy, controller, demand, step, *, managed_fixed=False):
    available = controller['actions']
    if not available:
        return None
    cross = controller['cross_id']
    active = controller['current_phase']
    if policy == 'fixed':
        if not managed_fixed or step < controller['earliest_switch_time'] + 5:
            return None
        rotation = (0, 3, 1, 4, 2, 5)
        start = rotation.index(active) if active in rotation else -1
        order = rotation[start + 1:] + rotation[:start + 1]
        return next((phase_id for phase_id in order if phase_id in available and phase_id != active), None)

    def score(phase_id):
        observed = demand[cross, phase_id]
        if policy == 'actuated':
            return observed['queue']
        return max(observed['queue'], observed['forecast_queue']) - observed['downstream']

    target = max(available, key=lambda phase_id: (score(phase_id), phase_id == active, -phase_id))
    if target == active or score(target) <= 0:
        return None
    return target


def fresh_decision(decision, state, candidates, fallback, deadline_ms):
    """Revalidate a provider result against the exact boundary before actuation."""
    if not isinstance(decision, Decision) or not math.isfinite(decision.latency_ms) or not 0 <= decision.latency_ms <= deadline_ms:
        return fallback, 'deadline_or_invalid'
    if (decision.step, decision.version) != (state['step'], state['version']):
        return fallback, 'stale_state'
    if decision.action not in candidates:
        return fallback, 'unavailable_action'
    return decision.action, decision.reason


class BoundedProvider:
    def __init__(self, provider, deadline_s=.15):
        self.provider = provider
        self.deadline_s = deadline_s
        self.worker = None

    def choose(self, state, controller, demand):
        available = controller['actions']
        if not available:
            return None, 'no_eligible_phase'
        cross = controller['cross_id']
        fallback = local_phase('pressure', controller, demand, state['step'])
        if not any(demand[cross, phase]['queue'] for phase in available):
            return None, 'no_observed_queue'
        if self.worker and self.worker.is_alive():
            return fallback, 'provider_busy'
        candidates = {'hold': 'Keep the current signal program'}
        observations = {str(phase): dict(demand[cross, phase]) for phase in available}
        for phase in available:
            candidates[str(phase)] = f'Request engine-approved phase {phase}'
        request = {'step': state['step'], 'version': state['version'], 'cross_id': cross,
                   'current_phase': controller['current_phase'], 'phase_observations': observations}
        fallback_key = 'hold' if fallback is None else str(fallback)
        responses = Queue(maxsize=1)

        def call():
            try:
                response = self.provider.decide(request, candidates, fallback_key, deadline_s=self.deadline_s)
            except Exception:
                response = None
            responses.put(response)

        self.worker = Thread(target=call, name='regional-provider', daemon=True)
        self.worker.start()
        try:
            response = responses.get(timeout=self.deadline_s)
        except Empty:
            return fallback, 'deadline_exceeded'
        if response is None:
            return fallback, 'provider_error'
        action, reason = fresh_decision(response, state, candidates, fallback_key, self.deadline_s * 1000)
        return (None if action == 'hold' else int(action)), reason
