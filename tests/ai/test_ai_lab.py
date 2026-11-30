"""Test editable experiment drafts with no external provider or engine."""

import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))

from ai_lab import AiLab


def make_draft(roadnet_name='basic', experiment_kind='car_following'):
    roadnet = json.loads((ROOT / 'tests' / 'roadnet' / f'{roadnet_name}.json').read_text(encoding='utf-8'))
    return {
        'schema_version': '1',
        'title': '跟驰模型比较',
        'experiment_kind': experiment_kind,
        'roadnet': roadnet,
        'duration_steps': 300,
        'seeds': [1, 2],
        'variants': [{'id': 'first', 'model': 'G', 'policy': 'fixed', 'demand_scale': 1.0}],
        'metrics': ['mean_speed', 'exited'],
        'assumptions': ['初始流量采用场景默认值。'],
    }


class AiLabTests(unittest.TestCase):
    def test_suggest_passes_an_editable_draft_as_context(self):
        draft = make_draft()
        edited = {**draft, 'duration_steps': 500}
        provider = Mock(return_value=edited)
        lab = AiLab(provider)

        result = lab.suggest({'prompt': ' 延长实验 ', 'draft': draft})

        provider.assert_called_once_with('延长实验', draft)
        self.assertEqual(result, {'status': 'ready_for_review', 'draft': edited, 'errors': []})
        self.assertEqual(draft['duration_steps'], 300)

    def test_offline_validation_checks_runtime_fields_and_roadnet(self):
        draft = make_draft()
        self.assertEqual(AiLab.validate(draft)['status'], 'ready_for_review')
        candidates = [
            {**draft, 'execute_now': True},
            {**draft, 'experiment_kind': 'urban_signals'},
            {**draft, 'seeds': [True]},
            {**draft, 'seeds': [3, 3]},
            {**draft, 'roadnet': {**draft['roadnet'], 'edges': []}},
            {**draft, 'variants': [{**draft['variants'][0], 'demand_scale': float('inf')}]},
            {**draft, 'metrics': ['unknown']},
        ]
        for index, candidate in enumerate(candidates):
            with self.subTest(candidate=index):
                result = AiLab.validate(candidate)
                self.assertEqual(result['status'], 'invalid')
                self.assertIsNone(result['draft'])
                self.assertTrue(result['errors'])

    def test_offline_validation_accepts_all_experiment_families(self):
        examples = [
            ('junction', 'urban_signals'), ('corridor', 'urban_signals'),
            ('basic', 'car_following'), ('ramp', 'ramp_congestion'), ('mixed', 'ramp_congestion'),
        ]
        for map_name, experiment_kind in examples:
            with self.subTest(map_name=map_name, experiment_kind=experiment_kind):
                self.assertEqual(AiLab.validate(make_draft(map_name, experiment_kind))['status'], 'ready_for_review')

    def test_no_provider_and_partial_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            lab = AiLab.from_env()
            self.assertEqual(lab.status(), {'configured': False, 'configuration_error': False})
            self.assertEqual(lab.suggest({'prompt': 'Plan'})['status'], 'not_configured')
        with patch.dict(os.environ, {'SIMENGPI_AI_MODEL': 'example'}, clear=True):
            lab = AiLab.from_env()
            self.assertEqual(lab.status(), {'configured': False, 'configuration_error': True})
            self.assertEqual(lab.suggest({'prompt': 'Plan'})['status'], 'configuration_error')

    def test_configuration_rejects_invalid_values_and_does_not_echo_key(self):
        config = {'endpoint': 'https://example.test/v1/chat/completions', 'model': 'example', 'api_key': 'fake-secret'}
        invalid = [
            {'endpoint': None},
            {'endpoint': 'http://example.test/v1/chat/completions'},
            {'endpoint': 'https://example.test:fake-secret/v1/chat/completions'},
            {'endpoint': 'https://user:fake-secret@example.test/v1/chat/completions'},
            {'model': ''},
            {'api_key': 'fake-secret\nheader'},
        ]
        for index, overrides in enumerate(invalid):
            with self.subTest(config=index), self.assertRaises(ValueError) as caught:
                AiLab.from_config({**config, **overrides})
            self.assertNotIn('fake-secret', str(caught.exception))

    def test_provider_header_and_body_and_sanitized_failures(self):
        draft = make_draft()
        endpoint = 'https://example.test/v1/chat/completions'
        provider_response = {'choices': [{'message': {'content': json.dumps(draft)}}]}

        def transport(request, timeout):
            self.assertEqual(request.full_url, endpoint)
            self.assertEqual(request.get_method(), 'POST')
            self.assertEqual(request.get_header('Authorization'), 'Bearer fake-secret')
            self.assertEqual(timeout, 15)
            body = json.loads(request.data)
            self.assertEqual(body['model'], 'example')
            self.assertEqual(body['messages'][0]['role'], 'system')
            self.assertEqual(json.loads(body['messages'][1]['content']), {'prompt': '计划', 'draft': None})
            self.assertNotIn(b'fake-secret', request.data)
            return io.BytesIO(json.dumps(provider_response).encode('utf-8'))

        config = {'endpoint': endpoint, 'model': 'example', 'api_key': 'fake-secret'}
        lab = AiLab.from_config(config, request_function=transport)
        self.assertTrue(lab.status()['configured'])
        self.assertEqual(lab.suggest({'prompt': '计划'})['draft'], draft)

        broken_transport = Mock(side_effect=OSError('fake-secret'))
        lab = AiLab.from_config(config, request_function=broken_transport)
        self.assertEqual(lab.suggest({'prompt': '计划'}), {
            'status': 'provider_error', 'draft': None, 'errors': ['The model failed to return a draft.'],
        })


if __name__ == '__main__':
    unittest.main()
