"""Exercise native plugin departures using stdin and a temporary Python module."""
from contextlib import contextmanager
import json
import unittest
from plugin_fixture import engine_session


def spawn(cell=0, lane=0, route='0'):
    return {'produce': True, 'lane_id': lane, 'cell_id': cell, 'route': route}


@contextmanager
def plugin_engine(replies, fixture='basic'):
    # Keep raw return values (including Python None) distinct from JSON strings.
    outputs = [json.dumps(reply) if isinstance(reply, (dict, list)) else reply for reply in replies]
    source = f'''import json
outputs = iter({outputs!r})

def produce(request):
    reply = next(outputs, json.dumps(dict(produce=False)))
    if isinstance(reply, Exception):
        raise reply
    return reply

def hold(request):
    return json.dumps(dict(new_cell_id=json.loads(request)['cur_cell_id'], new_speed=0.0))
'''
    # Hold vehicles still so that collisions and both spacing checks are deterministic.
    with engine_session(f'roadnet/{fixture}.json', seed=723, source=source,
                        controls={'pv': 'produce', 'cf': 'hold'}) as (client, _):
        yield client


class PluginSpawn(unittest.TestCase):
    def assert_cells(self, state, cells):
        self.assertEqual(state['generated_vehicles'], len(cells))
        self.assertEqual(state['active_vehicles'], len(cells))
        self.assertEqual(state['exited_vehicles'], 0)
        self.assertEqual([(v['id'], v['cell_id']) for v in state['vehicles']], list(enumerate(cells)))

    def test_occupied_and_nearby_cells_do_not_consume_ids(self):
        with plugin_engine([spawn(20), spawn(20), spawn(17), spawn(23), spawn(40)]) as client:
            for step in range(1, 5):
                with self.subTest(step=step):
                    self.assert_cells(client.step(), [20])
            self.assert_cells(client.step(), [20, 40])

    def test_bad_output_does_not_mutate_state_or_prevent_next_departure(self):
        bad = [
            RuntimeError('departure plugin failure'), None, 'null', '',
            '{broken', [], {}, {'produce': 1}, {'produce': True}, {'produce': False},
            spawn(lane=-1), spawn(lane=1), spawn(lane=2**32), spawn(lane=False),
            spawn(-1), spawn(10000), spawn(2**32), spawn(2**63), spawn(0.5),
            spawn(route=[]), spawn(route=''), spawn(route='0x'), spawn(route='0\0junk'),
            spawn(route='-1'), spawn(route='0 999 0'), spawn(route='0 0'),
            spawn(route='0 ' * 50),
        ]
        with plugin_engine([*bad, spawn(route=' 0 ')]) as client:
            for reply in bad:
                with self.subTest(reply=reply):
                    self.assert_cells(client.step(), [])
            self.assert_cells(client.step(), [0])

    def test_zero_weight_internal_destination_remains_available_to_plugins(self):
        # Corridor calls origins 7 then 13. Road 9 connects two junctions and has
        # zero probability in every OD row, but is a declared destination.
        replies = [{'produce': False}, spawn(lane=1, route='13 9')]
        with plugin_engine(replies, 'corridor') as client:
            state = client.step()
            self.assert_cells(state, [0])
            vehicle, = state['vehicles']
            self.assertEqual((vehicle['link_id'], vehicle['destination_link_id']), (13, 9))

    def test_junction_route_must_connect_the_origin_to_a_destination(self):
        # The sole nonzero flow in junction.json travels west to east, via the middle lane.
        invalid_routes = ['3', '7 7', '7 3 0']
        replies = [spawn(lane=1, route=route) for route in [*invalid_routes, '7 3']]
        with plugin_engine(replies, 'junction') as client:
            for route in invalid_routes:
                with self.subTest(route=route):
                    self.assert_cells(client.step(), [])
            state = client.step()
            self.assertEqual(state['generated_vehicles'], 1)
            vehicle, = state['vehicles']
            self.assertEqual((vehicle['link_id'], vehicle['lane_id'], vehicle['destination_link_id']),
                             (7, 1, 3))


if __name__ == '__main__':
    unittest.main()
