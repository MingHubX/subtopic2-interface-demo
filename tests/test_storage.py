"""Task lifecycle checks that do not require an open network port."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import server

ROOT = Path(__file__).resolve().parents[1]


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.runtime = Path(self.temp.name)
        self.store = server.Store(self.runtime)
        self.dataset = json.loads((ROOT / 'data/sample_dataset.json').read_text(encoding='utf-8'))
        self.request = json.loads((ROOT / 'data/sample_simulation.json').read_text(encoding='utf-8'))
        self.store.import_dataset(self.dataset)

    def tearDown(self):
        self.store.executor.shutdown(wait=True)
        self.temp.cleanup()

    def wait_job(self, job_id):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            state = self.store.state(job_id)
            if state['status'] in ('completed', 'failed'):
                return state
            time.sleep(0.01)
        self.fail('job did not finish')

    def test_completed_result_survives_store_restart_and_preserves_input(self):
        job_id = self.store.submit(self.request)['job_id']
        self.assertEqual(self.wait_job(job_id)['status'], 'completed')
        before = self.store.result(job_id)
        snapshot = server.read_json(self.runtime / 'jobs' / job_id / 'dataset.json')
        self.assertEqual(snapshot, server.validate_dataset(self.dataset))
        self.assertEqual(before['metadata']['dataset_content_hash'], server.content_hash(snapshot))
        self.store.executor.shutdown(wait=True)
        self.store = server.Store(self.runtime)
        self.assertEqual(self.store.state(job_id)['status'], 'completed')
        self.assertEqual(self.store.result(job_id), before)

    def test_interrupted_task_becomes_failed_and_cannot_expose_a_partial_result(self):
        job_id = 'a' * 32
        server.write_json(self.runtime / 'jobs' / job_id / 'state.json', {
            'job_id': job_id, 'status': 'running', 'error': None,
            'progress': {'completed_steps': 3, 'total_steps': 12},
        })
        recovered = server.Store(self.runtime)
        try:
            state = recovered.state(job_id)
            self.assertEqual(state['status'], 'failed')
            self.assertEqual(state['error']['code'], 'service_restarted')
            with self.assertRaises(server.APIError) as caught:
                recovered.result(job_id)
            self.assertEqual(caught.exception.status, 409)
        finally:
            recovered.executor.shutdown(wait=True)

    def test_running_task_returns_not_ready_and_worker_failure_is_persisted(self):
        entered, release = threading.Event(), threading.Event()

        def fail_later(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            raise RuntimeError('deliberate test failure')

        with self.assertLogs(level='ERROR'):
            with patch('server.run_simulation', side_effect=fail_later):
                job_id = self.store.submit(self.request)['job_id']
                self.assertTrue(entered.wait(5))
                try:
                    with self.assertRaises(server.APIError) as caught:
                        self.store.result(job_id)
                    self.assertEqual(caught.exception.status, 409)
                    self.assertEqual(caught.exception.details['status'], 'running')
                finally:
                    release.set()
                state = self.wait_job(job_id)
                self.assertEqual(state['status'], 'failed')
                self.assertEqual(state['error']['code'], 'simulation_failed')
        saved = server.read_json(self.runtime / 'jobs' / job_id / 'state.json')
        self.assertEqual(saved['status'], 'failed')
        self.assertFalse((self.runtime / 'jobs' / job_id / 'result.json').exists())

    def test_two_concurrent_jobs_keep_separate_requests_and_outputs(self):
        other = copy.deepcopy(self.request)
        other['publisher_ids'] = ['u13']
        other['random_seed'] = 42
        first_id = self.store.submit(self.request)['job_id']
        other_id = self.store.submit(other)['job_id']
        self.assertNotEqual(first_id, other_id)
        self.assertEqual(self.wait_job(first_id)['status'], 'completed')
        self.assertEqual(self.wait_job(other_id)['status'], 'completed')
        first, second = self.store.result(first_id), self.store.result(other_id)
        self.assertEqual(first['request']['publisher_ids'], ['u01'])
        self.assertEqual(second['request']['publisher_ids'], ['u13'])
        self.assertEqual(first['metadata']['random_seed'], self.request['random_seed'])
        self.assertEqual(second['metadata']['random_seed'], 42)
        for job_id in (first_id, other_id):
            self.assertTrue((self.runtime / 'jobs' / job_id / 'dataset.json').exists())


if __name__ == '__main__':
    unittest.main()
