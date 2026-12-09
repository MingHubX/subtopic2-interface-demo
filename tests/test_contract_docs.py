"""The published contract must describe the external-API-only model path."""

import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ContractDocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads((ROOT / 'docs/openapi.json').read_text(encoding='utf-8'))
        cls.schemas = cls.spec['components']['schemas']

    def test_local_model_status_is_not_published(self):
        self.assertNotIn('/api/v1/local-model-status', self.spec['paths'])
        self.assertNotIn('LocalModelStatus', self.schemas)

    def test_llm_parameters_require_external_provider_and_model(self):
        request = self.schemas['SimulationRequest']['properties']['llm_parameters']
        self.assertEqual(request['required'], ['provider', 'model'])
        self.assertEqual(request['properties']['provider']['enum'], ['openai', 'deepseek', 'qwen'])
        self.assertNotIn('ollama', request['properties']['provider']['enum'])
        self.assertEqual(request['additionalProperties'], False)

    def test_submit_requires_api_key_header(self):
        submit = self.spec['paths']['/api/v1/simulations']['post']
        schema = submit['requestBody']['content']['application/json']['schema']
        self.assertEqual(schema['$ref'], '#/components/schemas/DeepSeekSimulationRequest')
        rules = self.schemas['DeepSeekSimulationRequest']['allOf'][1]
        self.assertEqual(rules['properties']['engine']['const'], 'ollama_agent_demo')
        self.assertEqual(rules['properties']['llm_parameters']['properties']['provider']['const'], 'deepseek')
        parameters = self.spec['paths']['/api/v1/simulations']['post']['parameters']
        header = next(item for item in parameters if item.get('in') == 'header')
        self.assertEqual(header['name'], 'X-Model-Api-Key')
        self.assertTrue(header['required'])

    def test_output_metadata_describes_external_api(self):
        metadata = self.schemas['Metadata']['properties']
        self.assertEqual(metadata['decision_mode']['const'], 'api')
        self.assertEqual(metadata['llm_provider']['enum'], ['openai', 'deepseek', 'qwen'])
        self.assertEqual(metadata['llm_model']['type'], 'string')
        self.assertIn('compatible_api', metadata['agent_policy']['enum'])
        report = self.schemas['LlmReport']['properties']
        self.assertEqual(report['provider']['enum'], ['openai', 'deepseek', 'qwen'])
        self.assertEqual(report['prompt_version']['type'], 'string')
        self.assertEqual(self.schemas['LlmParameters']['properties']['decision_architecture']['enum'], ['direct', 'posim_bdi'])

    def test_version_matches_external_api_contract(self):
        self.assertEqual(self.spec['info']['version'], '2.8.0')
        self.assertEqual(self.spec['openapi'], '3.1.0')

    def test_input_schema_still_uses_schema_version_one(self):
        schema = json.loads((ROOT / 'docs/input.schema.json').read_text(encoding='utf-8'))
        self.assertEqual(schema['properties']['schema_version']['const'], '1.0')
        self.assertIn('contents', schema['required'])
        self.assertIn('relations', schema['required'])

    def test_posim_hotness_reference_and_evaluation_are_published(self):
        schema = json.loads((ROOT / 'docs/input.schema.json').read_text(encoding='utf-8'))
        self.assertIn('evaluation_reference', schema['properties'])
        self.assertIn('/api/v1/simulations/{job_id}/evaluation', self.spec['paths'])
        evaluation = self.schemas['Evaluation']['properties']
        self.assertEqual(evaluation['model']['const'], 'posim_hotness_calibration_v1')
        comparison = evaluation['hotness']['properties']['comparison']['properties']
        self.assertIn('hotness_correlation_coefficient', comparison)

    def test_feedback_loop_is_published(self):
        propagation = self.schemas['Propagation']['properties']
        self.assertIn('feedback_events', propagation)
        event = propagation['feedback_events']['items']['properties']
        for key in ('watch_seconds', 'completed_view', 'liked', 'collected', 'not_interested'):
            self.assertIn(key, event)
        self.assertEqual(event['calibrated']['const'], False)
        self.assertIn('played', propagation['engagement_events']['items']['properties'])
        summary = self.schemas['Summary']['properties']
        self.assertIn('simulated_plays', summary)
        self.assertIn('seed_post_interactions', summary)


if __name__ == '__main__':
    unittest.main()
