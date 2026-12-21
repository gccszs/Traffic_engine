"""Run an embedded Python following plugin against a seeded engine over stdin."""
import json
import unittest
from plugin_fixture import engine_session


INVALID_REPLIES = {
    'exception': RuntimeError('following plugin failure'),
    'python_none': None,
    'json_null': 'null',
    'backwards': '{"new_cell_id":PREVIOUS,"new_speed":0.0}',
    'empty': '',
    'malformed': '{',
    'array': '[]',
    'missing_cell': '{"new_speed":0.0}',
    'missing_speed': '{"new_cell_id":CURRENT}',
    'string_speed': '{"new_cell_id":CURRENT,"new_speed":"slow"}',
    'non_finite': '{"new_cell_id":CURRENT,"new_speed":1e999}',
    'overflow': json.dumps({'new_cell_id': 2**50, 'new_speed': 0.0}),
    'negative_cell': '{"new_cell_id":-1,"new_speed":0.0}',
    'fractional_cell': '{"new_cell_id":0.5,"new_speed":0.0}',
    'overshoot': '{"new_cell_id":10000,"new_speed":1.0}',
    'negative_speed': '{"new_cell_id":CURRENT,"new_speed":-1.0}',
    'speeding': '{"new_cell_id":CURRENT,"new_speed":10000.0}',
}

PLUGIN = '''
import json
from pathlib import Path

calls = 0

def follow(arg):
    global calls
    data = json.loads(arg)
    cell = data["cur_cell_id"]
    case = mode
    if mode == "invalid":
        case = list(invalid)[calls % len(invalid)]
    if mode == "crowd" and data["front_cell_id"] + 1 <= cell + data["max_speed"]:
        case = "occupied"
    with Path(__file__).with_name("calls.txt").open("a") as trace:
        print(case, file=trace)
    calls += 1
    if mode == "hold":
        return json.dumps({"new_cell_id": cell, "new_speed": 0})
    if case == "occupied":
        # The leader advances one cell each step. Try to occupy that same cell.
        target = data["front_cell_id"] + 1
        return json.dumps({"new_cell_id": target, "new_speed": target - cell})
    if mode in ("advance", "crowd"):
        return json.dumps({"new_cell_id": cell + 1, "new_speed": 1.0})
    reply = invalid[case]
    if isinstance(reply, Exception):
        raise reply
    if reply is None:
        return None
    return reply.replace("CURRENT", str(cell)).replace("PREVIOUS", str(cell - 1))
'''


class FollowingPluginTests(unittest.TestCase):
    def simulate(self, mode, scenario='scenarios/basic'):
        settings = f'mode = {mode!r}\ninvalid = {INVALID_REPLIES!r}\n'
        controls = {'cf': 'follow'} if mode else {}
        with engine_session(scenario, seed=42, controls=controls, source=settings + PLUGIN) as (client, plugin):
            trajectory = [client.step()['vehicles'] for _ in range(len(INVALID_REPLIES))]
            calls = (plugin / 'calls.txt').read_text().splitlines() if mode else []
            return trajectory, calls

    def test_invalid_plugin_matches_builtin(self):
        # The basic road always uses the destination lane. In the junction
        # fixture the seeded first vehicle must merge before going straight.
        for scenario in ('scenarios/basic', 'signals/scenario'):
            with self.subTest(scenario=scenario):
                builtin, _ = self.simulate(None, scenario)
                fallback, calls = self.simulate('invalid', scenario)
                self.assertEqual(set(calls), set(INVALID_REPLIES))
                self.assertEqual(fallback, builtin)

    def test_cannot_jump_to_current_leader(self):
        trajectory, calls = self.simulate('crowd')
        self.assertIn('occupied', calls)
        first_pair = next(frame for frame in trajectory if len(frame) > 1)
        follower = first_pair[1]
        self.assertEqual((follower['cell_id'], follower['speed']), (0, 0))

    def test_valid_plugin_controls_motion(self):
        for mode, speed in [('hold', 0), ('advance', 1)]:
            with self.subTest(mode=mode):
                trajectory, calls = self.simulate(mode)
                self.assertGreater(len(calls), 1)
                for step, frame in enumerate(trajectory, 1):
                    leader = frame[0]
                    self.assertEqual(leader['speed'], speed)
                    self.assertEqual(leader['cell_id'], step * speed)


if __name__ == '__main__':
    unittest.main()
