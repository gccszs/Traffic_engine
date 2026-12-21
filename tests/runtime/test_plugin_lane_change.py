"""Seeded lane-change plugin tests against the native engine over stdin."""
import json
import unittest

from plugin_fixture import engine_session


PLUGIN = """
from pathlib import Path

def change(request):
    with Path(__file__).with_name("calls.jsonl").open("a") as calls:
        print(request, file=calls)
    if isinstance(reply, Exception):
        raise reply
    return reply
"""


class LaneChangePluginTests(unittest.TestCase):
    def simulate(self, reply=..., *, seed=42, steps=2):
        controls = {} if reply is ... else {'cl': 'change'}
        source = f'reply = {reply!r}\n' + PLUGIN
        with engine_session('signals/scenario', seed=seed, controls=controls, source=source) as (client, plugin):
            frames = [client.step()['vehicles'] for _ in range(steps)]
            if controls:
                calls = (plugin / 'calls.jsonl').read_text().splitlines()
                self.assertTrue(calls)
            return frames

    def test_numeric_speed_controls_forward_motion(self):
        # Car 0 enters lane 2 at cell 40, then needs lane 1 to go straight.
        for speed in (0, 1, 1.0, 40.0):
            with self.subTest(speed=speed):
                first, second = self.simulate(json.dumps({'new_speed': speed}))
                self.assertEqual((first[0]['lane_id'], first[0]['cell_id']), (2, 40))
                self.assertEqual((second[0]['lane_id'], second[0]['cell_id'], second[0]['speed']),
                                 (1, 40 + speed, speed))

    def test_invalid_reply_preserves_builtin_trajectory(self):
        baseline = self.simulate(steps=12)
        for reply in (RuntimeError('plugin error'), None, '', 'null', '{', '[]', '{}',
                      '{"new_speed":"1"}', '{"new_speed":true}', '{"new_speed":1e999}',
                      '{"new_speed":-1}', '{"new_speed":1e50}'):
            with self.subTest(reply=reply):
                self.assertEqual(self.simulate(reply, steps=12), baseline)

    def test_cannot_exceed_following_proposal(self):
        # This seed delays the first lane change until braking has begun.
        baseline = self.simulate(seed=3, steps=6)
        self.assertEqual(baseline[-1][0]['speed'], 30)
        frames = self.simulate('{"new_speed":40.0}', seed=3, steps=6)
        self.assertEqual(frames[-1][0], baseline[-1][0])


if __name__ == '__main__':
    unittest.main()
