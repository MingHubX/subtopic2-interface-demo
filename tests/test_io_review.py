"""输入输出语义与极端边界回归；不绑定端口、不调用外部服务。"""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from contracts import ValidationError, validate_dataset, validate_simulation
from capabilities import service_capabilities
from model import run_simulation
from server import MAX_BODY_BYTES, Store

ROOT = Path(__file__).resolve().parents[1]


def sample():
    return json.loads((ROOT / 'data/sample_dataset.json').read_text(encoding='utf-8'))


def request(dataset):
    return {
        'dataset_id': dataset['dataset_id'],
        'content_id': dataset['contents'][0]['content_id'],
        'publisher_ids': [dataset['users'][0]['user_id']],
        'steps': 12,
        'random_seed': 20261029,
    }


class InputOutputReviewTests(unittest.TestCase):
    def test_capability_semantics_match_actual_results_and_unknown_metrics(self):
        data = sample()
        capability = service_capabilities()
        result = run_simulation(data, request(data))
        self.assertEqual(capability['engine'], result['metadata']['engine'])
        self.assertEqual(capability['engine_version'], result['metadata']['engine_version'])
        self.assertEqual(capability['result_kind'], result['metadata']['result_kind'])
        self.assertEqual(capability['scope']['time_unit'], result['timeseries']['time_unit'])
        for key in ('population_scope', 'membership_rule'):
            self.assertEqual(capability['scope'][key], result['cohorts'][key])
        for metric in capability['outputs']['unavailable_metrics']:
            self.assertIn(metric, result['summary'])
            self.assertIsNone(result['summary'][metric])
        self.assertIsNone(capability['outputs']['unavailable_value'])
        self.assertEqual(capability['modeled_features']['content_effect'], result['metadata']['content_effect_modeled'])
        self.assertFalse(capability['modeled_features']['real_data_backtest'])
        self.assertEqual(capability['scope']['max_request_bytes'], MAX_BODY_BYTES)

    def test_dataset_import_has_no_user_or_relation_cap_and_preserves_structure_checks(self):
        data = sample()
        capability = service_capabilities()
        self.assertTrue(capability['modeled_features']['multi_publisher'])
        publishers = [data['users'][0]['user_id'], data['users'][1]['user_id']]
        result = run_simulation(data, {**request(data), 'publisher_ids': publishers})
        self.assertEqual(result['summary']['initial_publishers'], 2)
        self.assertEqual(result['timeseries']['items'][0]['cumulative_activated_users'], 2)
        with self.assertRaises(ValidationError):
            validate_simulation({**request(data), 'steps': capability['scope']['max_steps'] + 1}, data)
        scope = capability['scope']
        self.assertIsNone(scope['max_users'])
        self.assertEqual(scope['max_users_by_platform'], {})
        self.assertIsNone(scope['max_relations'])
        self.assertIsNone(scope['max_dataset_import_bytes'])
        duplicate_users = copy.deepcopy(data)
        duplicate_users['users'].append(copy.deepcopy(data['users'][0]))
        with self.assertRaises(ValidationError) as caught:
            validate_dataset(duplicate_users)
        self.assertEqual(caught.exception.field, f"dataset.users[{len(data['users'])}].user_id")
        duplicate_relations = copy.deepcopy(data)
        duplicate_relations['relations'].append(copy.deepcopy(data['relations'][0]))
        with self.assertRaises(ValidationError) as caught:
            validate_dataset(duplicate_relations)
        self.assertEqual(caught.exception.field, f"dataset.relations[{len(data['relations'])}]")

    def test_invalid_unicode_is_rejected_before_storage_or_job_creation(self):
        mutations = [
            lambda d: d['users'][0].update(display_name='\ud800'),
            lambda d: d['event'].update(fact_anchor='\udfff'),
            lambda d: d.update(metadata={'source': '\ud800'}),
            lambda d: d.update(metadata={'\udfff': 'value'}),
        ]
        for mutate in mutations:
            data = sample()
            mutate(data)
            with self.subTest(mutation=mutations.index(mutate)):
                with self.assertRaises(ValidationError):
                    validate_dataset(data)
        data = sample()
        with self.assertRaises(ValidationError):
            validate_simulation({**request(data), 'scenario_name': '\ud800'}, data)

    def test_legitimate_emoji_round_trips_through_import_and_output(self):
        data = sample()
        data['users'][0]['display_name'] = '媒体用户😀'
        data['metadata'] = {'备注': '保留中文与emoji🌱'}
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            try:
                store.import_dataset(data)
                imported = store.dataset(data['dataset_id'])
                self.assertEqual(imported['users'][0]['display_name'], '媒体用户😀')
                result = run_simulation(imported, request(imported))
                self.assertIn('媒体用户😀', [n['label'] for n in result['graph']['nodes']])
                json.dumps(result, ensure_ascii=False, allow_nan=False).encode('utf-8')
            finally:
                store.executor.shutdown(wait=True)

    def test_observed_input_does_not_turn_simulation_into_observed_exposure(self):
        data = sample()
        data['provenance'] = {'kind': 'observed', 'description': '测试来源标签，不宣称是真实数据'}
        result = run_simulation(data, request(data))
        self.assertEqual(result['metadata']['data_kind'], 'observed')
        self.assertEqual(result['metadata']['result_kind'], 'simulation')
        self.assertEqual(result['graph']['graph_type'], 'simulated_activation_forest')
        self.assertIsNone(result['summary']['real_exposure_users'])
        self.assertIsNone(result['summary']['views'])
        self.assertEqual(result['timeseries']['time_unit'], 'step')

    def test_stored_content_profiles_and_rules_do_not_fake_a_modeled_effect(self):
        data = sample()
        changed = copy.deepcopy(data)
        changed['contents'][0].update(text='完全不同的内容，但当前模型并不读取语义。', modality='short_video')
        changed['users'][0]['profile'] = {'interests': ['另一种兴趣']}
        changed['behavior_rules'] = {'probability_multiplier': 0, 'unimplemented': True}
        first = run_simulation(data, request(data))
        second = run_simulation(changed, request(changed))
        for section in ('summary', 'timeseries', 'graph', 'cohorts'):
            self.assertEqual(first[section], second[section], section)
        self.assertNotEqual(first['metadata']['dataset_sha256'], second['metadata']['dataset_sha256'])
        self.assertFalse(second['metadata']['content_effect_modeled'])
        self.assertFalse(second['metadata']['profile_effect_modeled'])
        self.assertFalse(second['metadata']['behavior_rules_applied'])

    def test_array_reordering_cannot_change_same_seed_simulation(self):
        data = sample()
        changed = copy.deepcopy(data)
        for key in ('users', 'cohorts', 'relations'):
            changed[key].reverse()
        req = request(data)
        first, second = run_simulation(data, req), run_simulation(changed, req)
        for section in ('summary', 'timeseries', 'graph', 'cohorts'):
            self.assertEqual(first[section], second[section], section)

    def test_maximum_supported_population_and_horizon_keep_output_consistent(self):
        data = sample()
        cohort = data['cohorts'][0]['cohort_id']
        data['cohorts'] = [data['cohorts'][0]]
        data['users'] = [
            {'user_id': f'user{i:03}', 'display_name': f'用户{i}', 'cohort_id': cohort, 'role': 'audience'}
            for i in range(500)
        ]
        data['relations'] = [
            {'source_user_id': 'user000', 'target_user_id': f'user{i:03}', 'activation_probability': 1}
            for i in range(1, 500)
        ]
        result = run_simulation(data, {**request(data), 'steps': 100})
        self.assertEqual(len(result['timeseries']['items']), 101)
        self.assertEqual(len(result['graph']['nodes']), 500)
        self.assertEqual(len(result['graph']['edges']), 499)
        self.assertEqual(result['summary']['total_activated_users'], 500)
        self.assertEqual(result['summary']['max_depth'], 1)
        self.assertEqual(result['cohorts']['items'][0]['activation_rate'], 1)
        self.assertEqual(sum(x['new_activated_users'] for x in result['timeseries']['items']), 500)


if __name__ == '__main__':
    unittest.main()
