"""Structural and reproducibility checks for the synthetic Yunnan scenario."""

from collections import Counter
import copy
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import unittest

from contracts import validate_dataset, validate_simulation
from generate_demo_data import DEFAULT_SEED, build_demo
from model import run_simulation
from server import APIError, Store, write_json

ROOT = Path(__file__).resolve().parents[1]


class DemoDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset, cls.request, cls.audit = build_demo()

    def test_default_generation_is_reproducible_and_matches_shipped_files(self):
        self.assertEqual((self.dataset, self.request, self.audit), build_demo(DEFAULT_SEED))
        for name, expected in [('sample_opinion_dataset.json', self.dataset),
                               ('sample_opinion_simulation.json', self.request),
                               ('sample_opinion_audit.json', self.audit)]:
            self.assertEqual(json.loads((ROOT / 'data' / name).read_text(encoding='utf-8')), expected)
        self.assertEqual(validate_dataset(self.dataset), self.dataset)
        self.assertEqual(validate_simulation(self.request, self.dataset), self.request)
        canonical = json.dumps(self.dataset, ensure_ascii=False, sort_keys=True,
                               separators=(',', ':'), allow_nan=False).encode('utf-8')
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), self.audit['dataset_sha256'])
        self.assertLess(len(json.dumps(self.dataset, ensure_ascii=False).encode('utf-8')), 4 * 1024 * 1024)

    def test_other_generation_seed_changes_data_and_identity_without_aliasing(self):
        other, other_request, _ = build_demo(DEFAULT_SEED + 1)
        self.assertNotEqual(other['dataset_id'], self.dataset['dataset_id'])
        self.assertNotEqual(other['relations'], self.dataset['relations'])
        self.assertEqual(other_request['dataset_id'], other['dataset_id'])
        original = self.dataset['users'][0]['profile']['activity_level']
        other['users'][0]['profile']['activity_level'] = -100
        self.assertEqual(self.dataset['users'][0]['profile']['activity_level'], original)

    def test_network_has_local_structure_bridges_and_unequal_connectivity(self):
        users = {user['user_id']: user for user in self.dataset['users']}
        relations = self.dataset['relations']
        sizes = Counter(user['cohort_id'] for user in users.values())
        self.assertEqual(len(users), 240)
        self.assertEqual(len(sizes), 6)
        self.assertGreater(len(set(sizes.values())), 1)
        pairs = {(edge['source_user_id'], edge['target_user_id']) for edge in relations}
        self.assertEqual(len(pairs), len(relations))
        self.assertTrue(all(source != target for source, target in pairs))
        within = sum(users[source]['cohort_id'] == users[target]['cohort_id'] for source, target in pairs)
        outside = len(pairs) - within
        within_possible = sum(size * (size - 1) for size in sizes.values())
        outside_possible = len(users) * (len(users) - 1) - within_possible
        self.assertGreater(within / within_possible, outside / outside_possible)
        self.assertGreater(outside, 0)
        self.assertTrue(any((target, source) in pairs for source, target in pairs))
        out = Counter(source for source, _ in pairs)
        degrees = [out[uid] for uid in users]
        self.assertGreater(max(degrees), 3 * statistics.median(degrees))
        self.assertLess(len(pairs) / (len(users) * (len(users) - 1)), 0.1)
        probabilities = {edge['activation_probability'] for edge in relations}
        self.assertGreater(len(probabilities), 100)
        self.assertGreater(min(probabilities), 0)
        self.assertLess(max(probabilities), 1)

    def test_each_cohort_contains_different_views_and_activity_levels(self):
        for cohort in self.dataset['cohorts']:
            members = [user for user in self.dataset['users'] if user['cohort_id'] == cohort['cohort_id']]
            values = [user['opinion'] for user in members]
            with self.subTest(cohort=cohort['cohort_id']):
                self.assertTrue(any(value < -0.2 for value in values))
                self.assertTrue(any(-0.2 <= value <= 0.2 for value in values))
                self.assertTrue(any(value > 0.2 for value in values))
                self.assertGreater(len({user['profile']['activity_level'] for user in members}), 1)

    def test_yunnan_context_is_explicitly_synthetic_with_one_shared_evaluation_axis(self):
        self.assertEqual(self.dataset['provenance']['kind'], 'synthetic')
        self.assertFalse(self.audit['empirically_calibrated'])
        self.assertIn('yunnan', self.dataset['dataset_id'])
        self.assertIn('云南', self.dataset['event']['title'])
        axis = self.dataset['event']['metadata']['opinion_axis']
        self.assertEqual(axis['negative_label'], '负面评价')
        self.assertEqual(axis['positive_label'], '正面评价')
        self.assertTrue(all(user['profile'].get('region') for user in self.dataset['users']))
        self.assertGreater(len({user['profile']['region'] for user in self.dataset['users']}), 1)
        self.assertEqual(len(self.dataset['contents']), 3)
        stances = [content['stance'] for content in self.dataset['contents']]
        self.assertTrue(any(value > 0.2 for value in stances))
        self.assertTrue(any(value < -0.2 for value in stances))
        self.assertTrue(any(-0.2 <= value <= 0.2 for value in stances))
        self.assertTrue(all('合成' in content['text'] for content in self.dataset['contents']))

    def test_each_content_variant_runs_with_unchanged_engine_and_finite_outputs(self):
        for content in self.dataset['contents']:
            with self.subTest(content=content['content_id']):
                result = run_simulation(self.dataset, {**self.request, 'content_id': content['content_id']})
                self.assertEqual(result['metadata']['engine'], 'ic_deffuant_demo')
                self.assertEqual(result['opinions']['content_stance'], content['stance'])
                self.assertEqual(len(result['graph']['nodes']), len(self.dataset['users']))
                self.assertEqual(len(result['opinions']['items']), len(self.dataset['users']))
                self.assertEqual(len(result['timeseries']['items']), self.request['steps'] + 1)
                json.dumps(result, ensure_ascii=False, allow_nan=False)

    def test_cli_writes_only_the_three_samples_to_an_explicit_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, str(ROOT / 'generate_demo_data.py'),
                            '--output-dir', folder], check=True, capture_output=True, text=True)
            self.assertEqual({path.name for path in Path(folder).iterdir()},
                             {'sample_opinion_dataset.json', 'sample_opinion_simulation.json', 'sample_opinion_audit.json'})
            saved = json.loads((Path(folder) / 'sample_opinion_dataset.json').read_text(encoding='utf-8'))
            self.assertEqual(saved, self.dataset)

    def test_browser_integer_and_python_float_metadata_share_dataset_identity(self):
        python_input = copy.deepcopy(self.dataset)
        python_input['users'][0]['profile']['reach_weight'] = 28.0
        browser_input = copy.deepcopy(python_input)
        browser_input['users'][0]['profile']['reach_weight'] = 28
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            try:
                # Simulate a dataset stored before integer-valued metadata
                # floats were canonicalized, then import from both clients.
                write_json(store.dataset_path(python_input['dataset_id']), python_input)
                self.assertIsInstance(store.dataset(python_input['dataset_id'])['users'][0]['profile']['reach_weight'], int)
                first = store.import_dataset(python_input)
                second = store.import_dataset(browser_input)
                self.assertEqual(first['content_hash'], second['content_hash'])
                changed = copy.deepcopy(browser_input)
                changed['users'][0]['profile']['reach_weight'] = 29
                with self.assertRaises(APIError) as caught:
                    store.import_dataset(changed)
                self.assertEqual(caught.exception.status, 409)
            finally:
                store.executor.shutdown(wait=True)


if __name__ == '__main__':
    unittest.main()
