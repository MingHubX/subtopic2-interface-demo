"""Generate the machine-readable, versioned input and API contracts."""
import json
from pathlib import Path
from capabilities import service_capabilities

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / 'docs'
DOCS.mkdir(exist_ok=True)

IDENTIFIER = {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,80}$', 'minLength': 1, 'maxLength': 80}


def text(length=200, minimum=1):
    return {'type': 'string', 'minLength': minimum, 'maxLength': length}


def obj(properties, required, metadata=False):
    properties = dict(properties)
    if metadata:
        properties['metadata'] = {'type': 'object', 'description': '保留元数据；最多50字段、嵌套最多5层；不改变当前模型概率。'}
    return {'type': 'object', 'required': list(required), 'properties': properties, 'additionalProperties': False}


def array(items, minimum=0, maximum=100):
    return {'type': 'array', 'items': items, 'minItems': minimum, 'maxItems': maximum}


schema = obj({
    'schema_version': {'const': '1.0', 'type': 'string'},
    'dataset_id': IDENTIFIER, 'data_version': text(80),
    'provenance': obj({'kind': {'type': 'string', 'enum': ['synthetic', 'observed', 'mixed']},
                       'description': text(2000), 'source': text(1000)}, ['kind', 'description'], True),
    'platform': obj({'platform_id': IDENTIFIER, 'name': text()}, ['platform_id', 'name'], True),
    'event': obj({'event_id': IDENTIFIER, 'title': text(300), 'fact_anchor': text(8000)}, ['event_id', 'title', 'fact_anchor'], True),
    'contents': array(obj({'content_id': IDENTIFIER, 'modality': {'type': 'string', 'enum': ['text', 'image_text', 'short_video']},
                           'title': text(300), 'text': text(20000, 0)}, ['content_id', 'modality', 'title', 'text'], True), 1, 30),
    'cohorts': array(obj({'cohort_id': IDENTIFIER, 'name': text()}, ['cohort_id', 'name'], True), 1, 100),
    'users': array(obj({'user_id': IDENTIFIER, 'display_name': text(), 'cohort_id': IDENTIFIER,
                        'role': IDENTIFIER, 'profile': {'type': 'object', 'description': '保留画像，当前不参与概率计算。'}},
                       ['user_id', 'display_name', 'cohort_id', 'role'], True), 1, 500),
    'relations': array(obj({'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
                            'activation_probability': {'type': 'number', 'minimum': 0, 'maximum': 1}},
                           ['source_user_id', 'target_user_id', 'activation_probability'], True), 0, 10000),
    'behavior_rules': {'type': 'object', 'description': '预留规则元数据，当前不参与概率计算。'},
}, ['schema_version', 'dataset_id', 'data_version', 'provenance', 'platform', 'event', 'contents', 'cohorts', 'users', 'relations'], True)
schema.update({
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'title': '课题一输入课题二的数据结构 v1.0',
    'description': '结构校验之外，服务还检查唯一ID、引用完整性、重复边、自环、元数据深度和有限数值。文本模态的text不可为空；一个用户归属一个主圈层。',
})
schema['properties']['contents']['items']['allOf'] = [{
    'if': {'properties': {'modality': {'const': 'text'}}, 'required': ['modality']},
    'then': {'properties': {'text': {'minLength': 1}}},
}]
(DOCS / 'input.schema.json').write_text(json.dumps(schema, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

simulation = obj({
    'dataset_id': IDENTIFIER, 'content_id': IDENTIFIER,
    'publisher_ids': {**array(IDENTIFIER, 1, 500), 'uniqueItems': True},
    'steps': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 12},
    'random_seed': {'type': 'integer', 'minimum': 0, 'maximum': 4294967295, 'default': 20261029},
    'engine': {'type': 'string', 'enum': ['ic_demo'], 'default': 'ic_demo'},
    'scenario_name': {**text(200), 'default': '演示发布方案'},
}, ['dataset_id', 'content_id', 'publisher_ids'])

error = obj({'error': {'type': 'object', 'required': ['code', 'message'], 'properties': {
    'code': {'type': 'string'}, 'message': {'type': 'string'}, 'field': {'type': 'string'},
}, 'additionalProperties': True}}, ['error'])
metadata = {'type': 'object', 'required': ['engine', 'dataset_id', 'data_version', 'data_kind', 'time_unit', 'content_effect_modeled'],
            'properties': {'engine': {'const': 'ic_demo'}, 'dataset_id': IDENTIFIER, 'data_version': text(80),
                           'data_kind': {'enum': ['synthetic', 'observed', 'mixed']}, 'time_unit': {'const': 'step'},
                           'content_effect_modeled': {'const': False}, 'limitations': array({'type': 'string'}, 0, 30)},
            'additionalProperties': True}
summary = {'type': 'object', 'properties': {
    **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'initial_publishers', 'total_activated_users', 'newly_activated_users', 'max_depth', 'cross_cohort_transmissions', 'steps_completed', 'requested_steps']},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'peak_step': {'type': ['integer', 'null'], 'description': '排除第0步；无新增激活时为null。'},
    'real_exposure_users': {'type': 'null'}, 'views': {'type': 'null'},
}, 'additionalProperties': True}
time_item = obj({
    **{k: {'type': 'integer', 'minimum': 0} for k in ['step', 'new_activated_users', 'cumulative_activated_users', 'active_spreaders']},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
}, ['step', 'new_activated_users', 'cumulative_activated_users', 'active_spreaders', 'activation_rate'])
node = {'type': 'object', 'required': ['id', 'label', 'cohort_id', 'activated', 'activated_at_step', 'parent_user_id', 'depth'],
        'properties': {'id': IDENTIFIER, 'label': text(), 'cohort_id': IDENTIFIER, 'role': IDENTIFIER,
                       'activated': {'type': 'boolean'}, 'activated_at_step': {'type': ['integer', 'null']},
                       'parent_user_id': {'type': ['string', 'null']}, 'depth': {'type': ['integer', 'null']}},
        'additionalProperties': False}
edge = obj({'source': IDENTIFIER, 'target': IDENTIFIER, 'step': {'type': 'integer', 'minimum': 1},
            'kind': {'const': 'simulated_activation'}, 'probability': {'type': 'number', 'minimum': 0, 'maximum': 1}},
           ['source', 'target', 'step', 'kind', 'probability'])
cohort_item = {'type': 'object', 'required': ['cohort_id', 'name', 'population_users', 'activated_users', 'activation_rate', 'first_activation_step', 'seed_users'],
               'properties': {'cohort_id': IDENTIFIER, 'name': text(),
                              **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'activated_users', 'seed_users']},
                              'activation_rate': {'type': ['number', 'null'], 'minimum': 0, 'maximum': 1},
                              'first_activation_step': {'type': ['integer', 'null']}}, 'additionalProperties': False}
series = {'type': 'object', 'required': ['time_unit', 'items'], 'properties': {
    'time_unit': {'const': 'step'}, 'items': array(time_item, 2, 101),
    'step_zero_includes_publishers': {'const': True},
}, 'additionalProperties': False}
graph = {'type': 'object', 'required': ['nodes', 'edges'], 'properties': {
    'graph_type': {'const': 'simulated_activation_forest'}, 'nodes': array(node, 1, 500), 'edges': array(edge, 0, 499),
}, 'additionalProperties': False}
cohorts = {'type': 'object', 'required': ['population_scope', 'items'], 'properties': {
    'population_scope': {'const': 'imported_users'}, 'deduplication_key': {'const': 'user_id'},
    'membership_rule': {'const': 'one_primary_cohort_per_user'}, 'items': array(cohort_item, 1, 100),
}, 'additionalProperties': False}


def response(schema_value, description='成功'):
    return {'description': description, 'content': {'application/json': {'schema': schema_value}}}


def ref(name):
    return {'$ref': '#/components/schemas/' + name}


def endpoint(tag, summary_text, success_code='200', output=None, input_name=None, job=False):
    item = {'tags': [tag], 'summary': summary_text,
            'responses': {success_code: response(output or {'type': 'object'})}}
    if input_name:
        item['requestBody'] = {'required': True, 'content': {'application/json': {'schema': ref(input_name)}}}
    if job:
        item['parameters'] = [{'in': 'path', 'name': 'job_id', 'required': True, 'schema': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}}]
    for code, description in [('400', 'JSON语法错误'), ('404', '资源不存在'), ('409', '数据集编号冲突或结果尚未完成'),
                              ('413', '请求超过4MB'), ('415', '请求类型应为application/json'), ('422', '字段或引用校验失败'), ('429', '演示队列已满')]:
        item['responses'][code] = response(ref('Error'), description)
    return item


def resource_schema(name):
    original = {'Timeseries': series, 'Graph': graph, 'Cohorts': cohorts}[name]
    return {**original, 'required': ['job_id', 'metadata'] + original['required'],
            'properties': {**original['properties'], 'job_id': {'type': 'string'}, 'metadata': ref('Metadata')}}


dataset_schema = {k: v for k, v in schema.items() if k != '$schema'}
import_receipt = obj({
    'dataset_id': IDENTIFIER, 'data_version': text(80),
    'data_kind': {'enum': ['synthetic', 'observed', 'mixed']},
    'content_hash': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
    'stats': obj({k: {'type': 'integer', 'minimum': 0} for k in ('users', 'relations', 'contents', 'cohorts')},
                 ['users', 'relations', 'contents', 'cohorts']),
    'warnings': array({'type': 'string'}, 0, 30),
}, ['dataset_id', 'data_version', 'data_kind', 'content_hash', 'stats', 'warnings'])
capabilities_schema = {
    'type': 'object',
    'required': ['schema_version', 'stage', 'engine', 'engine_version', 'result_kind',
                 'scope', 'inputs', 'outputs', 'modeled_features', 'limitations'],
    'properties': {
        'schema_version': {'const': '1.0'}, 'stage': {'const': 'interface_demo'},
        'engine': {'const': 'ic_demo'}, 'engine_version': text(80), 'result_kind': {'const': 'simulation'},
        'scope': {'type': 'object'}, 'inputs': {'type': 'object'}, 'outputs': {'type': 'object'},
        'modeled_features': {'type': 'object', 'additionalProperties': {'type': 'boolean'}},
        'limitations': array({'type': 'string'}, 1, 30),
    },
    'additionalProperties': False,
    'example': service_capabilities(),
}
spec = {
    'openapi': '3.1.0',
    'info': {'title': '课题二输入输出接口 Demo', 'version': '1.0.0',
             'description': '课题一标准JSON输入，课题三候选方案与结果接口。仅有ic_demo简化模型；节点激活不等于曝光或播放。'},
    'servers': [{'url': 'http://127.0.0.1:8765', 'description': '默认本机地址；若端口占用，以启动器实际显示地址为准。'}],
    'paths': {
        '/api/v1/health': {'get': endpoint('服务信息', '读取本机服务身份与健康状态')},
        '/api/v1/capabilities': {'get': endpoint('服务信息', '调用前读取模型能力、限制与指标口径', output=ref('Capabilities'))},
        '/api/v1/input-schema': {'get': endpoint('服务信息', '读取课题一输入的JSON Schema')},
        '/api/v1/openapi.json': {'get': endpoint('服务信息', '读取本接口说明')},
        '/api/v1/datasets': {'post': endpoint('课题一输入', '导入标准数据集', '201', output=ref('ImportReceipt'), input_name='Dataset')},
        '/api/v1/datasets/{dataset_id}': {'get': {
            **endpoint('课题一输入', '读取已导入数据集', output=ref('Dataset')),
            'parameters': [{'in': 'path', 'name': 'dataset_id', 'required': True, 'schema': IDENTIFIER}],
        }},
        '/api/v1/example-dataset': {'get': endpoint('课题一输入', '取得合成样例', output=ref('Dataset'))},
        '/api/v1/simulations': {'post': endpoint('课题三输出', '提交候选发布方案', '202', output={
            'type': 'object', 'required': ['job_id', 'status', 'status_url'], 'properties': {
                'job_id': {'type': 'string'}, 'status': {'enum': ['queued']}, 'status_url': {'type': 'string'},
            }}, input_name='SimulationRequest')},
        '/api/v1/simulations/{job_id}': {'get': endpoint('课题三输出', '查询运行状态与摘要', job=True, output=ref('JobState'))},
        '/api/v1/simulations/{job_id}/timeseries': {'get': endpoint('课题三输出', '读取逐步激活曲线', job=True, output=ref('TimeseriesResponse'))},
        '/api/v1/simulations/{job_id}/graph': {'get': endpoint('课题三输出', '读取模拟激活图', job=True, output=ref('GraphResponse'))},
        '/api/v1/simulations/{job_id}/cohorts': {'get': endpoint('课题三输出', '读取圈层激活结果', job=True, output=ref('CohortsResponse'))},
        '/api/v1/simulations/{job_id}/bundle': {'get': endpoint('课题三输出', '下载完整结果JSON', job=True, output=ref('Bundle'))},
    },
    'components': {'schemas': {
        'Dataset': dataset_schema, 'SimulationRequest': simulation, 'Error': error, 'Metadata': metadata, 'Summary': summary,
        'ImportReceipt': import_receipt, 'Capabilities': capabilities_schema,
        'TimeseriesResponse': resource_schema('Timeseries'), 'GraphResponse': resource_schema('Graph'), 'CohortsResponse': resource_schema('Cohorts'),
        'Bundle': {'type': 'object', 'required': ['job_id', 'request', 'metadata', 'summary', 'timeseries', 'graph', 'cohorts'],
                   'properties': {'job_id': {'type': 'string'}, 'request': ref('SimulationRequest'), 'metadata': ref('Metadata'),
                                  'summary': ref('Summary'), 'timeseries': series, 'graph': graph, 'cohorts': cohorts}, 'additionalProperties': False},
        'JobState': {'type': 'object', 'required': ['job_id', 'status', 'progress', 'request', 'metadata', 'summary', 'outputs', 'error'],
                     'properties': {'job_id': {'type': 'string'}, 'status': {'enum': ['queued', 'running', 'completed', 'failed']},
                                    'progress': obj({'completed_steps': {'type': 'integer'}, 'total_steps': {'type': 'integer'}}, ['completed_steps', 'total_steps']),
                                    'request': ref('SimulationRequest'), 'metadata': ref('Metadata'),
                                    'summary': {'anyOf': [ref('Summary'), {'type': 'null'}]},
                                    'outputs': {'type': 'object', 'additionalProperties': {'type': 'string'}},
                                    'error': {'type': ['object', 'null']}}, 'additionalProperties': True},
    }},
}
(DOCS / 'openapi.json').write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('已生成 docs/input.schema.json 和 docs/openapi.json')
