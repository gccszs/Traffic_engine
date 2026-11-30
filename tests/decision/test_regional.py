import sys
from pathlib import Path
from threading import Event
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
from decision_provider import Decision
from regional_control import BoundedProvider, local_phase


class RegionalTests(unittest.TestCase):
    def setUp(self):
        self.state = {'step':10, 'version':3}
        self.signal = {'actions':[0, 3], 'cross_id':0, 'current_phase':-1, 'earliest_switch_time':0}
        self.demand = {(0, 0): {'queue':5, 'forecast_queue':5, 'downstream':5},
                       (0, 3): {'queue':3, 'forecast_queue':4, 'downstream':0}}

    def test_pressure_and_actuated_are_distinct(self):
        self.assertEqual(local_phase('actuated', self.signal, self.demand, 10), 0)
        self.assertEqual(local_phase('pressure', self.signal, self.demand, 10), 3)
        self.assertIsNone(local_phase('fixed', self.signal, self.demand, 10))

    def test_stale_provider_cannot_actuate(self):
        class Stale:
            def decide(self, *args, **kwargs):
                return Decision('0', 'jev', 'accepted', 0, 1, 9, 3)

        self.assertEqual(BoundedProvider(Stale()).choose(self.state, self.signal, self.demand), (3, 'stale_state'))

    def test_timeout_uses_pressure_and_bounds_concurrency(self):
        release = Event()

        class Slow:
            def decide(self, *args, **kwargs):
                release.wait(timeout=2)

        worker = BoundedProvider(Slow(), deadline_s=.015)
        try:
            self.assertEqual(worker.choose(self.state, self.signal, self.demand), (3, 'deadline_exceeded'))
            self.assertEqual(worker.choose(self.state, self.signal, self.demand), (3, 'provider_busy'))
        finally:
            release.set()
            worker.worker.join(timeout=2)
