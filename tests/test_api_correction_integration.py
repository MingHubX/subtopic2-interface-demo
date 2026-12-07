"""Output correction through the real kernel and Store, with explicit model doubles."""
import copy
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from agent_model import run_agent_simulation
from api_policy import APIPolicy, APIPolicyError
from server import Store
from test_agent_model import ZeroRandom, fixture
from test_api_model import body
from test_api_policy import FakeHTTP, KEY, PARAMETERS, response


class CorrectingHTTP(FakeHTTP):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.bad_calls = 0
        self.repaired_once = False

    def __call__(self, path, request_body=None):
        if path != '/api/chat':
            return super().__call__(path, request_body)
        self.requests.append((path, copy.deepcopy(request_body)))
        # The initial user message always contains only this agent's context.
        payload = json.loads(request_body['messages'][1]['content'])
        source = payload['context']
        schema = payload['response_schema']['properties']
        memories = schema['source_memory_id']['enum']
        evidence = schema['evidence_memory_ids']['items']['enum']
        actions = schema['action']['enum']
        action = 'endorse' if 'endorse' in actions else actions[0]
        if self.mode == 'skip' and source['user_id'] == 'u2':
            self.bad_calls += 1
            return response(source_memory_id='unseen-memory', evidence_memory_ids=['unseen-memory'])
        alternatives = [memory_id for memory_id in evidence if memory_id != memories[0]]
        if self.mode == 'repair' and alternatives and not self.repaired_once:
            self.repaired_once = True
            return response(action=action, source_memory_id=memories[0],
                            evidence_memory_ids=[alternatives[0]])
        if self.mode == 'offline':
            raise APIPolicyError('api_timeout', 'explicit model double timeout')
        return response(action=action, source_memory_id=memories[0], evidence_memory_ids=[memories[0]])


def natural_request(data):
    request = body(data)
    request.update(steps=None, run_until_extinct=True)
    request['agent_parameters']['max_posts_per_agent'] = 1
    request['llm_parameters']['max_calls'] = None
    return request


def wait_for_task(store, job_id):
    for _ in range(500):
        state = store.state(job_id)
        if state['status'] in ('completed', 'cancelled', 'failed'):
            return state
        time.sleep(.01)
    raise AssertionError('model-double job did not complete')


class CorrectionIntegrationTests(unittest.TestCase):
    def test_skipped_agent_does_not_block_later_agents_or_erase_contacts(self):
        data = fixture(values=[0, 0, 0], edges=[(1, 2), (1, 3)])
        transport = CorrectingHTTP('skip')
        with patch('agent_model.random.Random', return_value=ZeroRandom()), patch(
                'api_policy.APIPolicy._request_json', side_effect=transport):
            result = run_agent_simulation(data, natural_request(data), policy=APIPolicy(PARAMETERS, KEY))
        self.assertEqual(transport.bad_calls, 3)
        decisions = {row['user_id']: row for row in result['agents']['decisions']}
        self.assertTrue(decisions['u2']['skipped'])
        self.assertFalse(decisions['u2']['executed'])
        self.assertIsNone(decisions['u2']['scheduled_step'])
        self.assertEqual(decisions['u2']['decision_source'], 'validation_skip')
        self.assertTrue(decisions['u3']['executed'])
        self.assertEqual({post['author_id'] for post in result['propagation']['posts']}, {'u1', 'u3'})
        self.assertEqual(result['summary']['llm_skipped_decisions'], 1)
        self.assertEqual(result['summary']['llm_invalid_calls'], 3)
        self.assertEqual(result['summary']['llm_retried_calls'], 2)
        self.assertEqual(result['summary']['finished_reason'], 'extinct')
        affected = next(row for row in result['opinions']['items'] if row['user_id'] == 'u2')
        self.assertGreater(affected['contact_count'], 0)
        self.assertNotEqual(affected['initial_opinion'], affected['final_opinion'])

    def test_repaired_evidence_keeps_real_parent_and_raw_output(self):
        data = fixture(values=[0, 0, 0, 0], edges=[(1, 2), (1, 3), (2, 4), (3, 4)])
        transport = CorrectingHTTP('repair')
        with patch('agent_model.random.Random', return_value=ZeroRandom()), patch(
                'api_policy.APIPolicy._request_json', side_effect=transport):
            result = run_agent_simulation(data, natural_request(data), policy=APIPolicy(PARAMETERS, KEY))
        repaired = next(row for row in result['agents']['decisions'] if row.get('validation_repaired'))
        self.assertEqual(repaired['user_id'], 'u4')
        self.assertTrue(repaired['executed'])
        self.assertTrue(repaired['validation_repairs'])
        audit = next(row for row in result['llm']['calls'] if row['call_id'] == repaired['model_call_id'])
        raw = json.loads(audit['response']['message']['content'])
        self.assertNotIn(raw['source_memory_id'], raw['evidence_memory_ids'])
        self.assertIn(raw['source_memory_id'], repaired['evidence_memory_ids'])
        self.assertEqual(audit['decision']['source_post_id'], repaired['source_post_id'])
        child = next(row for row in result['propagation']['posts'] if row['author_id'] == 'u4')
        self.assertEqual(child['parent_post_id'], repaired['source_post_id'])
        self.assertEqual(result['summary']['llm_corrected_decisions'], 1)
        self.assertEqual(result['summary']['llm_retried_calls'], 0)
        self.assertEqual(result['metadata']['llm_corrected_decisions'], 1)

    def test_store_saves_skip_audit_and_usable_results_across_restart(self):
        data = fixture(values=[0, 0, 0], edges=[(1, 2), (1, 3)])
        transport = CorrectingHTTP('skip')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('agent_model.random.Random', return_value=ZeroRandom()), patch(
                        'api_policy.APIPolicy._request_json', side_effect=transport):
                    job_id = store.submit(natural_request(data), api_key=KEY)['job_id']
                    state = wait_for_task(store, job_id)
                self.assertEqual(state['status'], 'completed', state)
                self.assertIsNone(state['error'])
                self.assertEqual(state['llm_progress']['skipped_decisions'], 1)
                self.assertEqual(state['metadata']['llm_skipped_decisions'], 1)
                result = store.result(job_id)
                self.assertEqual(result['summary']['llm_skipped_decisions'], 1)
                saved = json.loads((Path(directory) / 'jobs' / job_id / 'llm_calls/000003.json').read_text())
                self.assertTrue(saved['skipped'])
                self.assertEqual(saved['error']['code'], 'api_decision_invalid')
            finally:
                store.executor.shutdown(wait=True)
            restarted = Store(Path(directory))
            try:
                self.assertEqual(restarted.state(job_id)['status'], 'completed')
                self.assertEqual(restarted.result(job_id), result)
            finally:
                restarted.executor.shutdown(wait=True)

    def test_infrastructure_errors_still_fail_explicitly(self):
        data = fixture(values=[0, 0], edges=[(1, 2)])
        transport = CorrectingHTTP('offline')
        with tempfile.TemporaryDirectory() as directory:
            store = Store(Path(directory))
            try:
                store.import_dataset(data)
                with patch('agent_model.random.Random', return_value=ZeroRandom()), patch(
                        'api_policy.APIPolicy._request_json', side_effect=transport):
                    job_id = store.submit(natural_request(data), api_key=KEY)['job_id']
                    state = wait_for_task(store, job_id)
                self.assertEqual(state['status'], 'failed')
                self.assertEqual(state['error']['code'], 'api_timeout')
                self.assertEqual(state['metadata']['llm_skipped_decisions'], 0)
            finally:
                store.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
