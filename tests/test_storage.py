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

    def test_delete_finished_job_removes_only_its_saved_record(self):
        first_id = self.store.submit(self.request)['job_id']
        second_id = self.store.submit(self.request)['job_id']
        self.assertEqual(self.wait_job(first_id)['status'], 'completed')
        self.assertEqual(self.wait_job(second_id)['status'], 'completed')
        second_result = self.store.result(second_id)
        server.write_json(self.runtime / 'jobs' / first_id / 'llm_calls' / '000001.json', {'test': True})

        self.assertEqual(self.store.delete(first_id), {'job_id': first_id, 'deleted': True})
        self.assertFalse((self.runtime / 'jobs' / first_id).exists())
        self.assertTrue(self.store.dataset_path(self.dataset['dataset_id']).exists())
        self.assertEqual(self.store.history()['total'], 1)
        self.assertEqual(self.store.history()['items'][0]['job_id'], second_id)
        self.assertEqual(self.store.result(second_id), second_result)
        with self.assertRaises(server.APIError) as caught:
            self.store.state(first_id)
        self.assertEqual(caught.exception.status, 404)
        with self.assertRaises(server.APIError) as caught:
            self.store.delete(first_id)
        self.assertEqual(caught.exception.status, 404)

        self.store.executor.shutdown(wait=True)
        self.store = server.Store(self.runtime)
        self.assertEqual(self.store.history()['total'], 1)
        self.assertEqual(self.store.result(second_id), second_result)

    def test_delete_rejects_active_job_and_invalid_id(self):
        entered, release = threading.Event(), threading.Event()
        run = server.run_simulation

        def delayed(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return run(*args, **kwargs)

        with patch('server.run_simulation', side_effect=delayed):
            job_id = self.store.submit(self.request)['job_id']
            self.assertTrue(entered.wait(5))
            try:
                with self.assertRaises(server.APIError) as caught:
                    self.store.delete(job_id)
                self.assertEqual((caught.exception.status, caught.exception.code), (409, 'job_not_finished'))
                self.assertTrue((self.runtime / 'jobs' / job_id / 'state.json').exists())
                self.assertEqual(self.store.history()['total'], 1)
            finally:
                release.set()
        self.assertEqual(self.wait_job(job_id)['status'], 'completed')
        for invalid in ('../datasets', 'f' * 32, None):
            with self.subTest(invalid=invalid), self.assertRaises(server.APIError) as caught:
                self.store.delete(invalid)
            self.assertEqual(caught.exception.status, 404)

    def test_delete_waits_for_in_progress_result_and_snapshot_reads(self):
        for reader_name in ('result', 'job_dataset'):
            with self.subTest(reader=reader_name):
                job_id = self.store.submit(self.request)['job_id']
                self.assertEqual(self.wait_job(job_id)['status'], 'completed')
                expected = getattr(self.store, reader_name)(job_id)
                state_read, release_read = threading.Event(), threading.Event()
                delete_started, delete_done = threading.Event(), threading.Event()
                outcomes = {}
                original_state = self.store.state

                def paused_state(selected_id):
                    state = original_state(selected_id)
                    state_read.set()
                    if not release_read.wait(5):
                        raise RuntimeError('test timeout')
                    return state

                def read_task():
                    try:
                        outcomes['read'] = getattr(self.store, reader_name)(job_id)
                    except Exception as exc:
                        outcomes['read_error'] = exc

                def delete_task():
                    delete_started.set()
                    try:
                        outcomes['delete'] = self.store.delete(job_id)
                    except Exception as exc:
                        outcomes['delete_error'] = exc
                    finally:
                        delete_done.set()

                with patch.object(self.store, 'state', side_effect=paused_state):
                    reading = threading.Thread(target=read_task)
                    deleting = threading.Thread(target=delete_task)
                    reading.start()
                    try:
                        self.assertTrue(state_read.wait(5))
                        deleting.start()
                        self.assertTrue(delete_started.wait(5))
                        self.assertFalse(delete_done.wait(.05), 'deletion overtook a saved-record read')
                    finally:
                        release_read.set()
                        reading.join(5)
                        if deleting.ident is not None:
                            deleting.join(5)
                self.assertFalse(reading.is_alive())
                self.assertFalse(deleting.is_alive())
                self.assertNotIn('read_error', outcomes)
                self.assertNotIn('delete_error', outcomes)
                self.assertEqual(outcomes['read'], expected)
                self.assertEqual(outcomes['delete'], {'job_id': job_id, 'deleted': True})


if __name__ == '__main__':
    unittest.main()
