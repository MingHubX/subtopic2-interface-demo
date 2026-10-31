"""Offline Qwen contracts, data and Store integration; every provider is mocked."""
import copy
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from contracts import LLM_DEFAULTS, OLLAMA_ENGINE, ValidationError, validate_simulation
from generate_agent_demo_data import build_agent_demo
from generate_qwen_demo_data import build_qwen_demo
from server import APIError, Store, local_model_status

ROOT = Path(__file__).resolve().parents[1]


class QwenContractTests(unittest.TestCase):
    def test_defaults_are_independent_and_fixed_to_local_qwen(self):
        data, request = build_qwen_demo(population=24)
        request.pop('llm_parameters')
        normalized = validate_simulation(request, data)
        self.assertEqual(normalized['llm_parameters'], LLM_DEFAULTS)
        normalized['llm_parameters']['max_calls'] = 1
        self.assertEqual(validate_simulation(request, data)['llm_parameters']['max_calls'], 80)
        for model in ['other', 'qwen2.5:7b-cloud', None, True]:
            with self.subTest(model=model), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': {'model': model}}, data)

    def test_invalid_numbers_and_external_endpoints_are_rejected(self):
        data, request = build_qwen_demo(population=24)
        for name, low, high in [('max_calls', 1, 500), ('timeout_seconds', 5, 180), ('max_output_tokens', 128, 1024)]:
            for value in [True, False, '10', float(low), low - 1, high + 1, 10**400] + ([] if name == 'max_calls' else [None]):
                with self.subTest(name=name, value=str(value)[:20]), self.assertRaises(ValidationError) as caught:
                    validate_simulation({**request, 'llm_parameters': {name: value}}, data)
                self.assertEqual(caught.exception.field, 'simulation.llm_parameters.' + name)
        for value in [True, None, -0.1, 1.1, float('nan'), float('inf')]:
            with self.subTest(temperature=value), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': {'temperature': value}}, data)
        for parameters in [None, [], {'endpoint': 'https://example.com'}, {'api_key': 'unused'}]:
            with self.subTest(parameters=parameters), self.assertRaises(ValidationError):
                validate_simulation({**request, 'llm_parameters': parameters}, data)

    def test_old_engines_do_not_accept_or_acquire_llm_parameters(self):
        data, request = build_qwen_demo(population=24)
        for engine in ['ic_demo', 'ic_deffuant_demo', 'local_agent_demo']:
            body = {key: request[key] for key in ('dataset_id', 'content_id', 'publisher_ids')}
            body.update(engine=engine, llm_parameters={})
            with self.subTest(engine=engine), self.assertRaises(ValidationError) as caught:
                validate_simulation(body, data)
            self.assertEqual(caught.exception.field, 'simulation.llm_parameters')
            body.pop('llm_parameters')
            self.assertNotIn('llm_parameters', validate_simulation(body, data))


class QwenFixtureTests(unittest.TestCase):
    def test_reproducible_induced_subgraph_preserves_source_edges(self):
        data, request = build_qwen_demo(population=24)
        source, _ = build_agent_demo()
        self.assertEqual((data, request), build_qwen_demo(population=24))
        for name, value in [('sample_qwen24_dataset.json', data), ('sample_qwen24_simulation.json', request)]:
            self.assertEqual(json.loads((ROOT / 'data' / name).read_text()), value)
        self.assertEqual(len(data['users']), 24)
        self.assertEqual(len(data['cohorts']), 6)
        self.assertTrue(all(sum(u['cohort_id'] == c['cohort_id'] for u in data['users']) == 4 for c in data['cohorts']))
        ids = {u['user_id'] for u in data['users']}
        self.assertEqual(data['relations'], [edge for edge in source['relations'] if edge['source_user_id'] in ids and edge['target_user_id'] in ids])
        self.assertNotEqual(data['dataset_id'], source['dataset_id'])
        self.assertEqual(len(source['users']), 240)
        self.assertEqual(request['engine'], OLLAMA_ENGINE)


class QwenStatusTests(unittest.TestCase):
    def test_status_never_infers_and_handles_missing_model_or_service(self):
        for payload, installed in [({'models': []}, False), ({'models': [{'name': 'qwen2.5:7b', 'digest': 'mock'}]}, True)]:
            with self.subTest(installed=installed), patch('server.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())) as transport:
                result = local_model_status()
                self.assertTrue(result['service_available'])
                self.assertEqual(result['available'], installed)
                self.assertEqual(result['model_installed'], installed)
                transport.assert_called_once_with('http://127.0.0.1:11434/api/tags', timeout=3)
        with patch('server.urlopen', side_effect=OSError('offline')):
            self.assertFalse(local_model_status()['available'])


class QwenStoreTests(unittest.TestCase):
    def test_failure_keeps_audit_and_progress_without_rule_fallback(self):
        from ollama_policy import OllamaPolicyError
        data, request = build_qwen_demo(population=24)
        record = {'call_id': 'mock-call', 'user_id': 'u001', 'step': 1,
                  'request': {'model': 'qwen2.5:7b'}, 'response': None,
                  'elapsed_seconds': .01, 'decision': None,
                  'error': {'code': 'ollama_unavailable', 'message': 'mock failure'}}
        def failed(dataset, normalized, progress, *, decision_callback, should_cancel=None):
            decision_callback({'completed_calls': 1, 'max_calls': 80, 'active_user_id': 'u001',
                               'model': 'qwen2.5:7b', 'status': 'failed', 'last_call_seconds': .01,
                               'audit_record': copy.deepcopy(record)})
            raise OllamaPolicyError('ollama_unavailable', '本地模型不可用（mock）')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=failed) as run:
                    job_id = store.submit(request)['job_id']
                    for _ in range(300):
                        state = store.state(job_id)
                        if state['status'] == 'failed': break
                        time.sleep(.01)
                    self.assertEqual(state['status'], 'failed', state)
                    self.assertEqual(state['error']['code'], 'ollama_unavailable')
                    self.assertEqual(state['llm_progress']['completed_calls'], 1)
                    self.assertTrue(state['metadata']['llm_attempted'])
                    self.assertFalse(state['metadata']['llm_used'])
                    self.assertNotIn('audit_record', state['llm_progress'])
                    self.assertEqual(run.call_count, 1)
                saved = json.loads((Path(directory) / 'jobs' / job_id / 'llm_calls/000001.json').read_text())
                self.assertEqual(saved, record)
                with self.assertRaises(APIError) as caught: store.result(job_id)
                self.assertEqual(caught.exception.code, 'result_not_ready')
                self.assertIn('llm', state['outputs'])
            finally:
                store.executor.shutdown(wait=True)

    def test_only_one_active_qwen_job_is_admitted(self):
        data, request = build_qwen_demo(population=24)
        entered, release = threading.Event(), threading.Event()
        def held(*args, **kwargs):
            from ollama_policy import OllamaPolicyError
            entered.set(); release.wait(5)
            raise OllamaPolicyError('mock_finished', 'mock task finished')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('server.run_simulation', side_effect=held):
                    store.submit(request)
                    self.assertTrue(entered.wait(2))
                    with self.assertRaises(APIError) as caught: store.submit(request)
                    self.assertEqual(caught.exception.code, 'local_model_busy')
                    self.assertEqual(caught.exception.status, 429)
                    self.assertEqual(len(store.jobs), 1)
                    release.set(); store.executor.shutdown(wait=True)
            finally:
                release.set(); store.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
