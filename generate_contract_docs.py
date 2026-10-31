"""Generate the machine-readable, versioned input and API contracts."""
import json
from pathlib import Path
from capabilities import service_capabilities

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / 'docs'
DOCS.mkdir(exist_ok=True)

IDENTIFIER = {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,80}$', 'minLength': 1, 'maxLength': 80}
ENGINES = ['ic_demo', 'ic_deffuant_demo', 'local_agent_demo']
OPINION = {'type': 'number', 'minimum': -1, 'maximum': 1}
PROBABILITY = {'type': 'number', 'minimum': 0, 'maximum': 1}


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
                           'title': text(300), 'text': text(20000, 0),
                           'stance': {**OPINION, 'description': '对统一话题命题的内容立场；态度引擎所选内容必须提供。'}}, ['content_id', 'modality', 'title', 'text'], True), 1, 30),
    'cohorts': array(obj({'cohort_id': IDENTIFIER, 'name': text()}, ['cohort_id', 'name'], True), 1, 100),
    'users': array(obj({'user_id': IDENTIFIER, 'display_name': text(), 'cohort_id': IDENTIFIER,
                        'role': IDENTIFIER, 'opinion': {**OPINION, 'description': '用户初始态度；态度引擎要求每个用户提供，缺失不补零。'},
                        'profile': {'type': 'object', 'description': '兼容画像对象。local_agent_demo读取activity_level（0..1）和interests（最多30条、每条1..100字符）；缺少时使用规则默认值。其他引擎只保留画像。'}},
                       ['user_id', 'display_name', 'cohort_id', 'role'], True), 1, 500),
    'relations': array(obj({'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
                            'activation_probability': {'type': 'number', 'minimum': 0, 'maximum': 1}},
                           ['source_user_id', 'target_user_id', 'activation_probability'], True), 0, 10000),
    'behavior_rules': {'type': 'object', 'description': '预留规则元数据，当前不参与概率计算。'},
}, ['schema_version', 'dataset_id', 'data_version', 'provenance', 'platform', 'event', 'contents', 'cohorts', 'users', 'relations'], True)
schema.update({
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'title': '课题一输入课题二的数据结构 v1.0',
    'description': '结构校验之外，服务还检查唯一ID、引用完整性、重复边、自环、元数据深度和有限数值。文本模态的text不可为空；一个用户归属一个主圈层。ic_deffuant_demo与local_agent_demo要求每个用户提供opinion、所选内容提供stance；本地Agent另按引擎检查计算画像字段。',
})
schema['properties']['contents']['items']['allOf'] = [{
    'if': {'properties': {'modality': {'const': 'text'}}, 'required': ['modality']},
    'then': {'properties': {'text': {'minLength': 1}}},
}]
(DOCS / 'input.schema.json').write_text(json.dumps(schema, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

opinion_parameter_properties = {
    'confidence_threshold': {'type': 'number', 'minimum': 0, 'maximum': 2, 'default': 0.5,
                             'description': '仅接受与轮初态度差值不大于此值的接触消息。'},
    'convergence_rate': {**PROBABILITY, 'default': 0.25, 'description': '接收者向可接受消息平均立场靠近的比例。'},
    'endorse_probability': {**PROBABILITY, 'default': 0.6, 'description': '赞同式传播概率系数；实际概率还乘以立场接近程度。'},
    'criticize_probability': {**PROBABILITY, 'default': 0.2, 'description': '反驳式传播概率系数；实际概率还乘以立场差异程度。'},
}
opinion_parameters = obj(opinion_parameter_properties, [])
normalized_opinion_parameters = obj(opinion_parameter_properties, opinion_parameter_properties)
time_parameter_properties = {
    'step_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440, 'default': 30,
                     'description': '一轮对应的仿真分钟数，是场景设定而非真实速度标定。'},
    'half_life_minutes': {'type': 'number', 'minimum': 1, 'maximum': 43200, 'default': 180,
                          'description': '原始信息自首发计龄的指数新鲜度半衰期；转发不重置。'},
}
time_parameters = obj(time_parameter_properties, [])
normalized_time_parameters = obj(time_parameter_properties, time_parameter_properties)
agent_parameter_properties = {
    'memory_limit': {'type': 'integer', 'minimum': 5, 'maximum': 100, 'default': 40,
                     'description': '每个用户保留的外部接触记忆上限；完整接触账本另行保存。'},
    'retrieval_count': {'type': 'integer', 'minimum': 1, 'maximum': 10, 'default': 5,
                        'description': '一次决策最多检索的记忆数，不得大于memory_limit。'},
    'max_posts_per_agent': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'default': 3,
                            'description': '每位用户在本次任务中的发帖总上限，包含种子帖。'},
    'cooldown_steps': {'type': 'integer', 'minimum': 1, 'maximum': 10, 'default': 2,
                       'description': '同一用户两次发表之间的最小轮次间隔。'},
    'reflection_interval': {'type': 'integer', 'minimum': 1, 'maximum': 20, 'default': 3,
                            'description': '规则反思的轮次间隔；需要至少两条已接触消息作为依据。'},
}
agent_parameters = obj(agent_parameter_properties, [])
normalized_agent_parameters = obj(agent_parameter_properties, agent_parameter_properties)
# There are only five valid memory limits below the retrieval maximum.
agent_parameter_constraints = [{
    'if': {'properties': {'memory_limit': {'const': limit}}, 'required': ['memory_limit']},
    'then': {'properties': {'retrieval_count': {'maximum': limit}}},
} for limit in range(5, 10)]
agent_parameters['allOf'] = agent_parameter_constraints
normalized_agent_parameters['allOf'] = agent_parameter_constraints
simulation = obj({
    'dataset_id': IDENTIFIER, 'content_id': IDENTIFIER,
    'publisher_ids': {**array(IDENTIFIER, 1, 500), 'uniqueItems': True},
    'steps': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'default': 12},
    'random_seed': {'type': 'integer', 'minimum': 0, 'maximum': 4294967295, 'default': 20261029},
    'engine': {'type': 'string', 'enum': ENGINES, 'default': 'ic_demo'},
    'opinion_parameters': opinion_parameters,
    'time_parameters': time_parameters,
    'agent_parameters': agent_parameters,
    'scenario_name': {**text(200), 'default': '演示发布方案'},
}, ['dataset_id', 'content_id', 'publisher_ids'])
simulation['allOf'] = [{
    'if': {'properties': {'engine': {'enum': ['ic_deffuant_demo', 'local_agent_demo']}}, 'required': ['engine']},
    'then': {'description': '服务另检查数据集中每个用户有opinion且所选内容有stance。local_agent_demo会补齐时间参数；历史态度引擎省略整个时间对象时仍无衰减。'},
    'else': {'not': {'anyOf': [{'required': ['opinion_parameters']}, {'required': ['time_parameters']}]}},
}, {
    'if': {'properties': {'engine': {'const': 'local_agent_demo'}}, 'required': ['engine']},
    'then': {'description': '仅使用本地规则策略；不接受大模型、密钥或网络调用配置。'},
    'else': {'not': {'required': ['agent_parameters']}},
}]

error = obj({'error': {'type': 'object', 'required': ['code', 'message'], 'properties': {
    'code': {'type': 'string'}, 'message': {'type': 'string'}, 'field': {'type': 'string'},
}, 'additionalProperties': True}}, ['error'])
metadata = {'type': 'object', 'required': ['engine', 'dataset_id', 'data_version', 'data_kind', 'time_unit', 'content_effect_modeled'],
            'properties': {'engine': {'enum': ENGINES}, 'dataset_id': IDENTIFIER, 'data_version': text(80),
                           'data_kind': {'enum': ['synthetic', 'observed', 'mixed']}, 'time_unit': {'const': 'step'},
                           'content_effect_modeled': {'type': 'boolean', 'description': '新引擎只计算显式数值立场，不理解正文语义。'},
                           'opinion_effect_modeled': {'type': 'boolean'}, 'text_semantics_modeled': {'const': False},
                           'opinion_parameters': normalized_opinion_parameters,
                           'time_parameters': normalized_time_parameters,
                           'time_decay_modeled': {'type': 'boolean'},
                           'agent_parameters': normalized_agent_parameters,
                           'agent_policy': {'const': 'local_rules'},
                           'agent_effect_modeled': {'type': 'boolean'},
                           'memory_retrieval_mode': {'const': 'recency_importance_structured_relevance'},
                           'reflection_mode': {'const': 'evidence_based_rule_summary'},
                           'llm_used': {'const': False},
                           'elapsed_time_unit': {'const': 'minute'},
                           'limitations': array({'type': 'string'}, 0, 30)},
            'additionalProperties': True}
summary = {'type': 'object', 'properties': {
    **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'initial_publishers', 'total_activated_users', 'newly_activated_users', 'max_depth', 'cross_cohort_transmissions', 'steps_completed', 'requested_steps']},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'peak_step': {'type': ['integer', 'null'], 'description': '排除第0步；无新增激活时为null。'},
    'real_exposure_users': {'type': 'null'}, 'views': {'type': 'null'},
    **{k: {'type': 'integer', 'minimum': 0} for k in ['opinion_changed_users', 'simulated_contacts', 'endorse_transmissions', 'criticize_transmissions', 'comment_transmissions', 'total_posts', 'repeated_publications', 'agent_decisions', 'agent_reflections']},
    'initial_mean_opinion': OPINION, 'final_mean_opinion': OPINION,
    'simulated_duration_minutes': {'type': 'number', 'minimum': 0},
    'peak_time_minutes': {'type': ['number', 'null'], 'minimum': 0},
    'extinct_time_minutes': {'type': ['number', 'null'], 'minimum': 0},
    'final_freshness_factor': PROBABILITY,
}, 'additionalProperties': True}
time_item = obj({
    **{k: {'type': 'integer', 'minimum': 0} for k in ['step', 'new_activated_users', 'cumulative_activated_users', 'active_spreaders']},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
    'new_posts': {'type': 'integer', 'minimum': 0, 'maximum': 500},
    'cumulative_posts': {'type': 'integer', 'minimum': 0, 'maximum': 2500},
}, ['step', 'new_activated_users', 'cumulative_activated_users', 'active_spreaders', 'activation_rate'])
node = {'type': 'object', 'required': ['id', 'label', 'cohort_id', 'activated', 'activated_at_step', 'parent_user_id', 'depth'],
        'properties': {'id': IDENTIFIER, 'label': text(), 'cohort_id': IDENTIFIER, 'role': IDENTIFIER,
                       'activated': {'type': 'boolean'}, 'activated_at_step': {'type': ['integer', 'null']},
                       'parent_user_id': {'type': ['string', 'null']}, 'depth': {'type': ['integer', 'null']},
                       'initial_opinion': OPINION, 'final_opinion': OPINION,
                       'message_stance': {**OPINION, 'type': ['number', 'null']},
                       'propagation_action': {'enum': ['seed', 'endorse', 'criticize', 'comment', None]}},
        'additionalProperties': False}
node['properties']['activated_at_minutes'] = {'type': ['number', 'null'], 'minimum': 0}
edge = obj({'source': IDENTIFIER, 'target': IDENTIFIER, 'step': {'type': 'integer', 'minimum': 1},
            'kind': {'const': 'simulated_activation'}, 'probability': PROBABILITY,
            'action': {'enum': ['endorse', 'criticize', 'comment']}, 'message_stance': OPINION,
            'contact_probability': PROBABILITY, 'action_probability': PROBABILITY,
            'base_contact_probability': PROBABILITY, 'freshness_factor': PROBABILITY,
            'elapsed_minutes': {'type': 'number', 'minimum': 0},
            'contact_step': {'type': 'integer', 'minimum': 1, 'maximum': 100},
            'contact_elapsed_minutes': {'type': 'number', 'minimum': 0}},
           ['source', 'target', 'step', 'kind', 'probability'])
cohort_item = {'type': 'object', 'required': ['cohort_id', 'name', 'population_users', 'activated_users', 'activation_rate', 'first_activation_step', 'seed_users'],
               'properties': {'cohort_id': IDENTIFIER, 'name': text(),
                              **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'activated_users', 'seed_users']},
                              'activation_rate': {'type': ['number', 'null'], 'minimum': 0, 'maximum': 1},
                              'first_activation_step': {'type': ['integer', 'null']}}, 'additionalProperties': False}
series = {'type': 'object', 'required': ['time_unit', 'items'], 'properties': {
    'time_unit': {'const': 'step'}, 'items': array(time_item, 2, 101),
    'step_zero_includes_publishers': {'const': True},
    'elapsed_time_unit': {'const': 'minute'},
    'step_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440},
}, 'additionalProperties': False}
graph = {'type': 'object', 'required': ['nodes', 'edges'], 'properties': {
    'graph_type': {'const': 'simulated_activation_forest'}, 'nodes': array(node, 1, 500), 'edges': array(edge, 0, 499),
}, 'additionalProperties': False}
cohorts = {'type': 'object', 'required': ['population_scope', 'items'], 'properties': {
    'population_scope': {'const': 'imported_users'}, 'deduplication_key': {'const': 'user_id'},
    'membership_rule': {'const': 'one_primary_cohort_per_user'}, 'items': array(cohort_item, 1, 100),
}, 'additionalProperties': False}

opinion_item = obj({
    'user_id': IDENTIFIER, 'initial_opinion': OPINION, 'final_opinion': OPINION,
    'opinion_change': {'type': 'number', 'minimum': -2, 'maximum': 2},
    'contact_count': {'type': 'integer', 'minimum': 0},
    'update_count': {'type': 'integer', 'minimum': 0, 'maximum': 100},
}, ['user_id', 'initial_opinion', 'final_opinion', 'opinion_change', 'contact_count', 'update_count'])
opinion_time = obj({
    'step': {'type': 'integer', 'minimum': 0, 'maximum': 100},
    'mean_opinion': OPINION, 'mean_absolute_opinion': PROBABILITY,
    'changed_users': {'type': 'integer', 'minimum': 0, 'maximum': 500},
    'contact_count': {'type': 'integer', 'minimum': 0, 'maximum': 10000},
    'updates': {'type': 'integer', 'minimum': 0, 'maximum': 500},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
}, ['step', 'mean_opinion', 'mean_absolute_opinion', 'changed_users', 'contact_count', 'updates'])
opinion_event = obj({
    'target': IDENTIFIER, 'step': {'type': 'integer', 'minimum': 1, 'maximum': 100},
    'opinion_before': OPINION, 'opinion_after': OPINION,
    'contact_count': {'type': 'integer', 'minimum': 1, 'maximum': 500},
    'accepted_message_count': {'type': 'integer', 'minimum': 0, 'maximum': 500},
    'accepted_mean_stance': {**OPINION, 'type': ['number', 'null']},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
}, ['target', 'step', 'opinion_before', 'opinion_after', 'contact_count', 'accepted_message_count', 'accepted_mean_stance'])
opinions = obj({
    'model': {'const': 'deffuant_inspired_one_sided'},
    'parameters': normalized_opinion_parameters, 'content_stance': OPINION,
    'items': array(opinion_item, 1, 500), 'timeseries': array(opinion_time, 2, 101),
    'events': array(opinion_event, 0, 50000),
}, ['model', 'parameters', 'content_stance', 'items', 'timeseries', 'events'])

ACTION = {'enum': ['ignore', 'read', 'endorse', 'criticize', 'comment']}
PUBLISH_ACTION = {'enum': ['endorse', 'criticize', 'comment']}
NULL_ID = {**IDENTIFIER, 'type': ['string', 'null']}
STEP = {'type': 'integer', 'minimum': 0, 'maximum': 100}
MINUTES = {'type': 'number', 'minimum': 0, 'maximum': 144000}
evidence_ids = {**array(IDENTIFIER, 0, 100), 'uniqueItems': True}
memory = obj({
    'memory_id': IDENTIFIER, 'post_id': IDENTIFIER, 'observation_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'step': STEP, 'stance': OPINION,
    'importance': PROBABILITY, 'summary': text(25000),
}, ['memory_id', 'post_id', 'observation_id', 'source_user_id', 'step', 'stance', 'importance', 'summary'])
reflection = obj({
    'reflection_id': IDENTIFIER, 'step': STEP, 'evidence_memory_ids': evidence_ids,
    'mean_stance': OPINION, 'summary': text(25000),
}, ['reflection_id', 'step', 'evidence_memory_ids', 'mean_stance', 'summary'])
plan = obj({
    'plan_id': IDENTIFIER, 'action': PUBLISH_ACTION, 'source_post_id': IDENTIFIER,
    'observation_id': IDENTIFIER, 'evidence_memory_ids': evidence_ids,
    'created_step': STEP, 'scheduled_step': {'type': 'integer', 'minimum': 1, 'maximum': 110},
    'reason': text(25000),
}, ['plan_id', 'action', 'source_post_id', 'observation_id', 'evidence_memory_ids', 'created_step', 'scheduled_step', 'reason'])
agent_item = obj({
    'user_id': IDENTIFIER, 'role': IDENTIFIER,
    'profile_used': obj({'activity_level': PROBABILITY, 'interests': array(text(100), 0, 30)}, ['activity_level', 'interests']),
    'opinion': OPINION, 'memory_count': {'type': 'integer', 'minimum': 0, 'maximum': 100},
    'post_count': {'type': 'integer', 'minimum': 0, 'maximum': 5},
    'seen_posts': {**array(IDENTIFIER, 0, 2500), 'uniqueItems': True},
    'memories': array(memory, 0, 100), 'reflections': array(reflection, 0, 100),
    'plan': {'anyOf': [plan, {'type': 'null'}]},
}, ['user_id', 'role', 'profile_used', 'opinion', 'memory_count', 'post_count', 'seen_posts', 'memories', 'reflections', 'plan'])
decision = obj({
    'decision_id': IDENTIFIER, 'user_id': IDENTIFIER, 'step': STEP, 'elapsed_minutes': MINUTES,
    'action': ACTION, 'source_post_id': NULL_ID, 'observation_id': NULL_ID,
    'evidence_memory_ids': evidence_ids,
    'scheduled_step': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 110},
    'reason': text(25000), 'executed': {'type': 'boolean', 'description': '本轮是否实际生成新帖；阅读、忽略和延后计划均为false。'},
}, ['decision_id', 'user_id', 'step', 'elapsed_minutes', 'action', 'source_post_id', 'observation_id', 'evidence_memory_ids', 'scheduled_step', 'reason', 'executed'])
agents = obj({
    'policy': {'const': 'local_rules'}, 'parameters': normalized_agent_parameters,
    'items': array(agent_item, 1, 500), 'decisions': array(decision, 0, 50000),
}, ['policy', 'parameters', 'items', 'decisions'])
post = obj({
    'post_id': IDENTIFIER, 'author_id': IDENTIFIER, 'parent_post_id': NULL_ID,
    'root_post_id': IDENTIFIER, 'source_observation_id': NULL_ID,
    'step': STEP, 'elapsed_minutes': MINUTES, 'stance': OPINION,
    'action': {'enum': ['seed', 'endorse', 'criticize', 'comment']},
    'text': text(25000, 0), 'depth': {'type': 'integer', 'minimum': 0, 'maximum': 100},
}, ['post_id', 'author_id', 'parent_post_id', 'root_post_id', 'source_observation_id', 'step', 'elapsed_minutes', 'stance', 'action', 'text', 'depth'])
post_edge = obj({
    'source_post_id': IDENTIFIER, 'target_post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER, 'observation_id': IDENTIFIER,
    'step': STEP, 'elapsed_minutes': MINUTES, 'action': PUBLISH_ACTION,
}, ['source_post_id', 'target_post_id', 'source_user_id', 'target_user_id', 'observation_id', 'step', 'elapsed_minutes', 'action'])
observation = obj({
    'observation_id': IDENTIFIER, 'memory_id': IDENTIFIER, 'post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
    'step': STEP, 'elapsed_minutes': MINUTES, 'base_contact_probability': PROBABILITY,
    'contact_probability': PROBABILITY, 'freshness_factor': PROBABILITY,
}, ['observation_id', 'memory_id', 'post_id', 'source_user_id', 'target_user_id', 'step', 'elapsed_minutes', 'base_contact_probability', 'contact_probability', 'freshness_factor'])
propagation = obj({
    'graph_type': {'const': 'simulated_post_forest'}, 'posts': array(post, 1, 2500),
    'edges': array(post_edge, 0, 2499), 'observations': array(observation, 0, 50000),
}, ['graph_type', 'posts', 'edges', 'observations'])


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
    original = {'Timeseries': series, 'Graph': graph, 'Cohorts': cohorts, 'Opinions': opinions,
                'Agents': agents, 'Propagation': propagation}[name]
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
        'available_engines': array(obj({
            'engine': {'enum': ENGINES}, 'engine_version': text(80),
            'required_inputs': array({'type': 'string'}, 0, 30),
            'modeled_features': {'type': 'object', 'additionalProperties': {'type': 'boolean'}},
        }, ['engine', 'engine_version', 'required_inputs', 'modeled_features']), 3, 3),
        'limitations': array({'type': 'string'}, 1, 30),
    },
    'additionalProperties': False,
    'example': service_capabilities(),
}
spec = {
    'openapi': '3.1.0',
    'info': {'title': '课题二输入输出接口 Demo', 'version': '1.3.0',
             'description': '课题一标准JSON输入，课题三候选方案与结果接口。页面使用local_agent_demo运行独立记忆、规则决策、有界信任更新及话题时间衰减；无大模型调用，历史ic_demo与ic_deffuant_demo仍兼容。模拟接触和发表不能解释为真实曝光或转发。'},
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
        '/api/v1/example-opinion-dataset': {'get': endpoint('课题一输入', '取得带初始态度和内容立场的合成样例', output=ref('Dataset'))},
        '/api/v1/example-agent-dataset': {'get': endpoint('课题一输入', '取得本地用户Agent云南旅游合成样例', output=ref('Dataset'))},
        '/api/v1/simulations': {'post': endpoint('课题三输出', '提交候选发布方案', '202', output={
            'type': 'object', 'required': ['job_id', 'status', 'status_url'], 'properties': {
                'job_id': {'type': 'string'}, 'status': {'enum': ['queued']}, 'status_url': {'type': 'string'},
            }}, input_name='SimulationRequest')},
        '/api/v1/simulations/{job_id}': {'get': endpoint('课题三输出', '查询运行状态与摘要', job=True, output=ref('JobState'))},
        '/api/v1/simulations/{job_id}/timeseries': {'get': endpoint('课题三输出', '读取逐步激活曲线', job=True, output=ref('TimeseriesResponse'))},
        '/api/v1/simulations/{job_id}/graph': {'get': endpoint('课题三输出', '读取模拟激活图', job=True, output=ref('GraphResponse'))},
        '/api/v1/simulations/{job_id}/cohorts': {'get': endpoint('课题三输出', '读取圈层激活结果', job=True, output=ref('CohortsResponse'))},
        '/api/v1/simulations/{job_id}/opinions': {'get': endpoint('课题三输出', '读取态度轨迹和有界信任更新记录；基础IC返回409 output_not_available', job=True, output=ref('OpinionsResponse'))},
        '/api/v1/simulations/{job_id}/agents': {'get': endpoint('课题三输出', '读取本地用户Agent状态、记忆、规则反思和决策', job=True, output=ref('AgentsResponse'))},
        '/api/v1/simulations/{job_id}/propagation': {'get': endpoint('课题三输出', '读取完整帖子传播路径与模拟接触证据', job=True, output=ref('PropagationResponse'))},
        '/api/v1/simulations/{job_id}/bundle': {'get': endpoint('课题三输出', '下载完整结果JSON', job=True, output=ref('Bundle'))},
    },
    'components': {'schemas': {
        'Dataset': dataset_schema, 'SimulationRequest': simulation, 'Error': error, 'Metadata': metadata, 'Summary': summary,
        'ImportReceipt': import_receipt, 'Capabilities': capabilities_schema,
        'OpinionParameters': normalized_opinion_parameters, 'Opinions': opinions,
        'TimeParameters': normalized_time_parameters,
        'AgentParameters': normalized_agent_parameters, 'Agents': agents, 'Propagation': propagation,
        'TimeseriesResponse': resource_schema('Timeseries'), 'GraphResponse': resource_schema('Graph'), 'CohortsResponse': resource_schema('Cohorts'), 'OpinionsResponse': resource_schema('Opinions'),
        'AgentsResponse': resource_schema('Agents'), 'PropagationResponse': resource_schema('Propagation'),
        'Bundle': {'type': 'object', 'required': ['job_id', 'request', 'metadata', 'summary', 'timeseries', 'graph', 'cohorts'],
                   'properties': {'job_id': {'type': 'string'}, 'request': ref('SimulationRequest'), 'metadata': ref('Metadata'),
                                  'summary': ref('Summary'), 'timeseries': series, 'graph': graph, 'cohorts': cohorts,
                                  'opinions': opinions, 'agents': agents, 'propagation': propagation}, 'additionalProperties': False,
                   'allOf': [{'if': {'properties': {'metadata': {'properties': {'engine': {'const': 'local_agent_demo'}}, 'required': ['engine']}}, 'required': ['metadata']},
                              'then': {'required': ['opinions', 'agents', 'propagation']}}]},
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
