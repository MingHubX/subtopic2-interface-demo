"""Generate the machine-readable, versioned input and API contracts."""
import json
from pathlib import Path
from capabilities import service_capabilities
from api_policy import API_ENDPOINTS
from bdi_policy import EMOTIONS
from contracts import AGENT_DEFAULTS, AGENT_PARAMETER_BOUNDS, DEMO_API_PROVIDER, OLLAMA_ENGINE, RETIRED_AGENT_PARAMETERS, MAX_REQUEST_BYTES, RECOMMENDATION_MODES
from opinion_scale import PERSONAL_SCALE

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / 'docs'
DOCS.mkdir(exist_ok=True)

IDENTIFIER = {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,80}$', 'minLength': 1, 'maxLength': 80}
ENGINES = ['ic_demo', 'ic_deffuant_demo', 'local_agent_demo', 'ollama_agent_demo']
OPINION = {'type': 'number', 'minimum': -1, 'maximum': 1}
OPINION_NEUTRAL_POINT = {'type': 'number', 'exclusiveMinimum': -1, 'exclusiveMaximum': 1,
                         'description': '用户在参考量尺上视为中立的分数；个人量尺模式下映射为个人分0。'}
STANCE_PERCEPTION = {'const': PERSONAL_SCALE, 'type': 'string',
                     'description': '启用接收者个人量尺。网页新任务自动启用；既有 API 请求省略时沿用统一立场分。'}
PROBABILITY = {'type': 'number', 'minimum': 0, 'maximum': 1}


def text(length=200, minimum=1):
    return {'type': 'string', 'minLength': minimum, 'maxLength': length}


def obj(properties, required, metadata=False):
    properties = dict(properties)
    if metadata:
        properties['metadata'] = {'type': 'object', 'description': '保留元数据；最多50字段、嵌套最多5层。仅约定的引擎字段会参与模拟。'}
    return {'type': 'object', 'required': list(required), 'properties': properties, 'additionalProperties': False}


def array(items, minimum=0, maximum=100):
    result = {'type': 'array', 'items': items, 'minItems': minimum}
    if maximum is not None:
        result['maxItems'] = maximum
    return result


opinion_parameter_properties = {
    'confidence_threshold': {'type': 'number', 'minimum': 0, 'maximum': 2, 'default': 0.5,
                             'description': '仅接受与轮初态度差值不大于此值的接触消息。'},
    'convergence_rate': {**PROBABILITY, 'default': 0.25, 'description': '接收者向可接受消息平均立场靠近的比例。'},
    'endorse_probability': {**PROBABILITY, 'default': 0.6, 'description': '赞同式传播倾向。规则引擎用作系数，外部模型读取为行为偏好。'},
    'criticize_probability': {**PROBABILITY, 'default': 0.2, 'description': '反驳式传播倾向。规则引擎用作系数，外部模型读取为行为偏好。'},
}
profile_opinion_parameters = {
    **obj({key: {name: value for name, value in field.items() if name != 'default'}
           for key, field in opinion_parameter_properties.items()}, []),
    'description': '画像显式提供的个人参数。缺项使用 simulation.opinion_parameters 中对应的场景默认值。',
}


hotness_reference_point = obj({
    'elapsed_minutes': {'type': 'number', 'minimum': 0, 'maximum': 43200},
    **{key: {'type': ['integer', 'null'], 'minimum': 0, 'maximum': 2**31 - 1}
       for key in ('original', 'repost', 'comment')},
}, ['elapsed_minutes', 'original', 'repost', 'comment'])
hotness_reference = obj({
    'bin_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440,
                    'description': '固定时间窗宽度；points须从0开始按该值连续递增。'},
    'source_description': text(2000),
    'source': text(1000),
    'platform_id': {**IDENTIFIER, 'description': '须与数据集平台匹配。微博对照必填。'},
    'event_id': {**IDENTIFIER, 'description': '须与数据集事件匹配。微博对照必填。'},
    'points': array(hotness_reference_point, 2, 43201),
}, ['bin_minutes', 'source_description', 'points'], True)
evaluation_reference = obj({
    'hotness': hotness_reference,
}, ['hotness'], True)


schema = obj({
    'schema_version': {'const': '1.0', 'type': 'string'},
    'dataset_id': IDENTIFIER, 'data_version': text(80),
    'provenance': obj({'kind': {'type': 'string', 'enum': ['synthetic', 'observed', 'mixed']},
                       'description': text(2000), 'source': text(1000)}, ['kind', 'description'], True),
    'platform': obj({'platform_id': IDENTIFIER, 'name': text()}, ['platform_id', 'name'], True),
    'event': obj({'event_id': IDENTIFIER, 'title': text(300), 'fact_anchor': text(8000)}, ['event_id', 'title', 'fact_anchor'], True),
    'contents': array(obj({'content_id': IDENTIFIER, 'modality': {'type': 'string', 'enum': ['text', 'image_text', 'short_video']},
                           'title': text(300), 'text': text(20000, 0),
                           'stance': {**OPINION, 'description': '对话题的发布参考立场；态度引擎所选内容必须提供。'}}, ['content_id', 'modality', 'title', 'text'], True), 1, 30),
    'cohorts': array(obj({'cohort_id': IDENTIFIER, 'name': text()}, ['cohort_id', 'name'], True), 1, 100),
    'users': array(obj({'user_id': IDENTIFIER, 'display_name': text(), 'cohort_id': IDENTIFIER,
                        'role': IDENTIFIER, 'opinion': {**OPINION, 'description': '用户初始态度。启用个人量尺时视为本人量尺上的分数；态度引擎要求每个用户提供。'},
                        'profile': {'type': 'object', 'properties': {
                            'opinion_neutral_point': OPINION_NEUTRAL_POINT,
                            'opinion_parameters': profile_opinion_parameters,
                            'identity_description': text(600), 'psychological_traits': array(text(160), 0, 5),
                            'initial_event_opinions': array(text(160), 0, 5),
                            'initial_emotions': obj({key: PROBABILITY for key in EMOTIONS}, [])}, 'description': '画像对象。态度与用户 Agent 引擎读取 opinion_parameters。个人量尺模式读取 opinion_neutral_point。Agent 读取活跃度与兴趣。BDI 还读取身份描述、心理倾向、初始事件观点及初始情绪。'}},
                       ['user_id', 'display_name', 'cohort_id', 'role'], True), 1, None),
    'relations': array(obj({'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
                            'activation_probability': {'type': 'number', 'minimum': 0, 'maximum': 1}},
                           ['source_user_id', 'target_user_id', 'activation_probability'], True), 0, None),
    'behavior_rules': {'type': 'object', 'description': '预留规则元数据，当前不参与概率计算。'},
    'evaluation_reference': {**evaluation_reference,
                             'description': '可选真实观测对照。POSIM热度口径为固定时间窗内原创、转发、评论之和，不含点赞；仅observed或mixed数据集可提供。'},
}, ['schema_version', 'dataset_id', 'data_version', 'provenance', 'platform', 'event', 'contents', 'cohorts', 'users', 'relations'], True)
schema.update({
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'title': '课题一输入课题二的数据结构 v1.0',
    'description': '结构校验之外，服务还检查唯一ID、引用完整性、重复边、自环、元数据深度和有限数值。文本模态的text不可为空；一个用户归属一个主圈层。态度及两个Agent引擎要求每个用户提供opinion、所选内容提供stance；Agent另按引擎检查计算画像字段。可选evaluation_reference.hotness用于POSIM口径热度曲线对照和Pearson系数，synthetic数据不能冒充真实观测。已注册平台的数据必须使用该平台固定绑定的推荐算法；小红书式推荐可读取所选内容metadata.recommendation_topics和visual_tags人工标签，不识别图像像素。',
})
schema['properties']['contents']['items']['properties']['metadata']['description'] = (
    '可选 recommendation_topics 和 visual_tags 字符串数组，供小红书式实验推荐做人工主题匹配；不包含图像像素识别。'
)
schema['properties']['contents']['items']['allOf'] = [{
    'if': {'properties': {'modality': {'const': 'text'}}, 'required': ['modality']},
    'then': {'properties': {'text': {'minLength': 1}}},
}]
(DOCS / 'input.schema.json').write_text(json.dumps(schema, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

opinion_parameters = {
    **obj(opinion_parameter_properties, []),
    'description': '场景默认值，用于接收者画像未提供的参数。',
}
normalized_opinion_parameters = obj(opinion_parameter_properties, opinion_parameter_properties)
time_parameter_properties = {
    'step_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440, 'default': 30,
                     'description': '一轮对应的仿真分钟数，是场景设定而非真实速度标定。'},
    'half_life_minutes': {'type': 'number', 'minimum': 1, 'maximum': 43200, 'default': 180,
                          'description': '原始信息自首发计龄的指数新鲜度半衰期；转发不重置。'},
    'duration_minutes': {'type': 'number', 'minimum': 1, 'maximum': 43200,
                         'description': '仅两个Agent引擎支持的模拟总时长。页面默认4320分钟（3天），与半衰期分别设置。服务派生ceil(duration_minutes/step_minutes)轮，允许超过旧100步；没有新帖也继续到时长终点，最后不足整轮时按此时间精确截止。'},
}
time_parameters = obj(time_parameter_properties, [])
normalized_time_parameters = obj(time_parameter_properties, ['step_minutes', 'half_life_minutes'])
agent_parameter_descriptions = {
    'memory_limit': '每个用户保留的最近外部接触记忆条数；完整接触账本另行保存。',
    'retrieval_count': '从接触记忆中检索的条数上限，不得大于memory_limit；BDI可另外纳入当步感知。',
    'reflection_threshold': '同一用户自上次反思以来的新接触重要性（每条1至10分）累计超过该值时生成规则摘要。',
}
agent_parameter_properties = {
    name: {'type': 'integer', 'minimum': limits[0], 'maximum': limits[1],
           'default': AGENT_DEFAULTS[name], 'description': agent_parameter_descriptions[name]}
    for name, limits in AGENT_PARAMETER_BOUNDS.items()
}
compatible_agent_parameters = {
    **agent_parameter_properties,
    **{name: {'deprecated': True, 'description': '供旧请求和历史结果兼容，新任务提交时忽略此字段。'}
       for name in RETIRED_AGENT_PARAMETERS},
}
agent_parameters = obj(compatible_agent_parameters, [])
normalized_agent_parameters = obj(compatible_agent_parameters, ['memory_limit', 'retrieval_count'])
normalized_agent_parameters['anyOf'] = [{'required': ['reflection_threshold']},
                                        {'required': ['cooldown_steps', 'reflection_interval']}]
# There are only five valid memory limits below the retrieval maximum.
agent_parameter_constraints = [{
    'if': {'properties': {'memory_limit': {'const': limit}}, 'required': ['memory_limit']},
    'then': {'properties': {'retrieval_count': {'maximum': limit}}},
} for limit in range(5, 10)]
agent_parameters['allOf'] = agent_parameter_constraints
normalized_agent_parameters['allOf'] = agent_parameter_constraints
recommendation_parameter_properties = {
    'mode': {'type': 'string', 'enum': ['off', *RECOMMENDATION_MODES], 'default': 'off',
             'description': '微博绑定 weibo_public_v1，小红书绑定 xiaohongshu_public_v2。两种算法均依据公开资料近似实现，权重尚未校准。'},
    'feed_size': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'default': 2,
                  'description': '每名上线用户在一次仿真轮次最多展示的帖子数。'},
    'max_impressions_per_step': {'type': 'integer', 'minimum': 1, 'maximum': 50, 'default': 12,
                                 'description': '整轮模拟展示上限，限制本机 Agent 推理开销。'},
    'daily_sessions_at_full_activity': {'type': 'number', 'minimum': 0, 'maximum': 24, 'default': 2,
                                        'description': '活跃度为1时每日平均上线次数的合成设定。'},
    'exploration_rate': {**PROBABILITY, 'default': 0.15,
                         'description': '从非最高分候选中探索展示的合成概率。'},
    'open_probability': {**PROBABILITY, 'default': 0.25,
                         'description': '小红书仿真基础打开概率。微博由用户 Agent 决定是否点开，兼容旧请求中的此字段。'},
}
recommendation_parameters = obj(recommendation_parameter_properties, [])
normalized_recommendation_parameters = obj(recommendation_parameter_properties,
                                           [name for name in recommendation_parameter_properties if name != 'open_probability'])
llm_parameter_properties = {
    'provider': {'type': 'string', 'enum': list(API_ENDPOINTS),
                 'description': '外部模型 API 服务商；本机 Ollama 调用已移除，不接受 ollama。'},
    'model': {'type': 'string', 'minLength': 1, 'maxLength': 100, 'pattern': '^[A-Za-z0-9._:/-]+$',
              'description': '所选服务商的模型名，例如 deepseek-flash、gpt-4o-mini、qwen-plus。'},
    'max_calls': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 500, 'default': 80,
                  'description': '正整数表示请求预算，含格式纠正重试；null表示不设总调用上限。当前500用户示例明确传null。'},
    'timeout_seconds': {'type': 'integer', 'minimum': 5, 'maximum': 180, 'default': 60,
                        'description': '单次外部模型 API 请求的超时秒数。'},
    'temperature': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0.2},
    'max_output_tokens': {'type': 'integer', 'minimum': 128, 'maximum': 1024, 'default': 384},
}
llm_parameter_properties['decision_architecture'] = {'enum': ['direct', 'posim_bdi'], 'description': '省略时沿用direct；网页新任务默认POSIM三阶段BDI。'}
llm_parameters = obj(llm_parameter_properties, ['provider', 'model'])
normalized_llm_parameters = obj(llm_parameter_properties, [name for name in llm_parameter_properties if name != 'decision_architecture'])
simulation = obj({
    'dataset_id': IDENTIFIER, 'content_id': IDENTIFIER,
    'platform_id': {**IDENTIFIER, 'description': '指定数据集所属平台。同编号跨平台存在时必须提供。'},
    'publisher_ids': {**array(IDENTIFIER, 1, None), 'uniqueItems': True,
                      'description': '发布用户必须存在于本次数据集，数量不得超过该数据集的用户数。'},
    'steps': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 43200,
              'description': '旧固定窗口为1..100（省略默认12）；自然模式省略或传null。提供duration_minutes时可省略或传null，由服务派生；若显式提供整数，服务另检查必须等于ceil(duration_minutes/step_minutes)，允许超过100。'},
    'run_until_extinct': {'type': 'boolean', 'default': False,
                          'description': '仅两个Agent引擎支持的旧自然结束模式。true表示直到无新帖且当前渠道无法继续投递，或用户主动取消，不能与duration_minutes并用；当前页面使用模拟总时长结束。'},
    'random_seed': {'type': 'integer', 'minimum': 0, 'maximum': 4294967295,
                    'description': '研究复跑可选字段。新网页任务省略，分享与探索等环节使用系统随机来源。'},
    'engine': {'type': 'string', 'enum': ENGINES, 'default': 'ic_demo'},
    'opinion_parameters': opinion_parameters,
    'stance_perception': STANCE_PERCEPTION,
    'time_parameters': time_parameters,
    'agent_parameters': agent_parameters,
    'recommendation_parameters': recommendation_parameters,
    'llm_parameters': llm_parameters,
    'scenario_name': {**text(200), 'default': '演示发布方案'},
}, ['dataset_id', 'content_id', 'publisher_ids'])
simulation['allOf'] = [{
    'if': {'properties': {'engine': {'enum': ['ic_deffuant_demo', 'local_agent_demo', 'ollama_agent_demo']}}, 'required': ['engine']},
    'then': {'description': '服务另检查每个用户有opinion且所选内容有stance。两个Agent引擎补齐时间参数；历史态度引擎省略整个时间对象时仍无衰减。'},
    'else': {'not': {'anyOf': [{'required': [key]} for key in ('opinion_parameters', 'stance_perception', 'time_parameters')]}},
}, {
    'if': {'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']}}, 'required': ['engine']},
    'then': {'description': '按任务引擎选择本地规则或外部 API 策略；Agent参数缺少项补默认。'},
    'else': {'not': {'anyOf': [{'required': ['agent_parameters']}, {'required': ['run_until_extinct']},
                               {'required': ['recommendation_parameters']}]}},
}, {
    'if': {'properties': {'engine': {'const': 'ollama_agent_demo'}}, 'required': ['engine']},
    'then': {'description': 'ollama_agent_demo 是历史引擎名；当前仅调用 provider 指定的外部 API，不调用本机 Ollama。必须提供 provider、model 和 X-Model-Api-Key；其他参数缺少项补默认。'},
    'else': {'not': {'required': ['llm_parameters']}},
}, {
    'if': {'properties': {'run_until_extinct': {'const': True}}, 'required': ['run_until_extinct']},
    'then': {'required': ['engine'],
             'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']},
                            'steps': {'type': 'null'},
                            'time_parameters': {'not': {'required': ['duration_minutes']}}}},
    'else': {
        'if': {'properties': {'time_parameters': {'required': ['duration_minutes']}}, 'required': ['time_parameters']},
        'then': {'properties': {'steps': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 43200}}},
        'else': {'properties': {'steps': {'type': 'integer', 'minimum': 1, 'maximum': 100}}},
    },
}, {
    'if': {'properties': {'time_parameters': {'required': ['duration_minutes']}}, 'required': ['time_parameters']},
    'then': {'required': ['engine'],
             'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']},
                            'run_until_extinct': {'const': False}},
             'description': 'steps省略或为null时由服务派生；显式整数必须等于ceil(duration_minutes/step_minutes)，该跨字段算术约束由应用校验。'},
}, {
    'if': {'properties': {'recommendation_parameters': {
        'properties': {'mode': {'enum': list(RECOMMENDATION_MODES)}}, 'required': ['mode']}},
        'required': ['recommendation_parameters']},
    'then': {'required': ['engine', 'time_parameters'],
             'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']},
                            'time_parameters': {'required': ['duration_minutes']},
                            'run_until_extinct': {'const': False}},
             'description': '平台推荐要求按模拟总时长结束。推荐展示、打开和后续行为分别记录。'},
}]

error = obj({'error': {'type': 'object', 'required': ['code', 'message'], 'properties': {
    'code': {'type': 'string'}, 'message': {'type': 'string'}, 'field': {'type': 'string'},
}, 'additionalProperties': True}}, ['error'])
correction_counts = {
    'corrected_decisions': {'type': 'integer', 'minimum': 0, 'description': '仅补入本人已知的选定来源后通过核验的决策数；原始响应保持不变。'},
    'retried_calls': {'type': 'integer', 'minimum': 0, 'description': '同一次决策中第2或第3次实际模型请求数，仍计入实际调用与有限预算。'},
    'skipped_decisions': {'type': 'integer', 'minimum': 0, 'description': '连续3次输出无效后明确跳过且未发表的决策数，不计为模型选择阅读。'},
    'invalid_calls': {'type': 'integer', 'minimum': 0, 'description': '输出错误且未被接受的实际调用数；已机械修复的有效调用另计corrected_decisions。'},
}
validation_issue = {'type': 'object', 'required': ['field', 'code', 'message'],
                    'properties': {'field': text(100), 'code': text(100), 'message': text(4000),
                                   'allowed': {'type': 'array'}}, 'additionalProperties': True}
validation_issues = array(validation_issue, 0, None)
validation_repair = obj({'code': {'const': 'include_selected_source'}, 'field': {'const': 'evidence_memory_ids'},
                         'added_memory_id': IDENTIFIER, 'before': array(IDENTIFIER, 1, None),
                         'after': array(IDENTIFIER, 1, None)},
                        ['code', 'field', 'added_memory_id', 'before', 'after'])
validation_repairs = array(validation_repair, 0, None)
validation_failure = obj({'code': text(100), 'message': text(4000), 'issues': validation_issues}, ['code', 'message', 'issues'])
metadata = {'type': 'object', 'required': ['engine', 'dataset_id', 'data_version', 'data_kind', 'time_unit', 'content_effect_modeled'],
            'properties': {'engine': {'enum': ENGINES}, 'dataset_id': IDENTIFIER, 'data_version': text(80),
                           'data_kind': {'enum': ['synthetic', 'observed', 'mixed']}, 'time_unit': {'const': 'step'},
                           'content_effect_modeled': {'type': 'boolean', 'description': '态度与Agent引擎计算显式数值立场；千问引擎另使用本人已见文本作决策，尚无语义准确性验证。'},
                           'opinion_effect_modeled': {'type': 'boolean'}, 'text_semantics_modeled': {'type': 'boolean'},
                           'opinion_parameters': normalized_opinion_parameters,
                           'stance_perception': STANCE_PERCEPTION,
                           'time_parameters': normalized_time_parameters,
                           'time_decay_modeled': {'type': 'boolean'},
                           'agent_parameters': normalized_agent_parameters,
                           'recommendation_parameters': normalized_recommendation_parameters,
                           'recommendation_mode': {'enum': list(RECOMMENDATION_MODES)},
                           'delivery_mode': {'const': 'share_plus_recommendation'},
                           'private_feedback_mode': {'const': 'synthetic_rules'},
                           'delivery_channel_definitions': {'type': 'object', 'additionalProperties': {'type': 'string'}},
                           'platform_recommendation_modeled': {'type': 'boolean'},
                           'modality_effect_modeled': {'type': 'boolean', 'description': '首版只使用文字与人工标签，不识别图像像素或视频帧；推荐模式为false。'},
                           'agent_policy': {'enum': ['local_rules', 'compatible_api'], 'description': 'compatible_api 表示外部模型 API；local_rules 表示规则 Agent。'},
                           'agent_effect_modeled': {'type': 'boolean'},
                           'memory_retrieval_mode': {'const': 'recency_importance_structured_relevance'},
                           'reflection_mode': {'const': 'evidence_based_rule_summary'},
                           'llm_used': {'type': 'boolean', 'description': '本任务是否实际发生外部模型 API 调用；配置模型但零次调用时仍为false。'},
                           'llm_parameters': normalized_llm_parameters,
                           **{'llm_' + k: v for k, v in correction_counts.items()},
                           'llm_model': text(100), 'llm_provider': {'enum': list(API_ENDPOINTS)},
                           'llm_model_digest': text(200, 0), 'llm_prompt_version': text(80),
                           'cognitive_architecture': {'enum': ['direct', 'posim_bdi']}, 'cognitive_version': text(100),
                           'decision_mode': {'const': 'api'},
                           'api_decision_trigger_mode': {'enum': ['per_successful_contact',
                                                                  'per_active_user_step_exposure_batch']},
                           'run_until_extinct': {'type': 'boolean'},
                           'requested_steps': {'type': ['integer', 'null'], 'minimum': 1},
                           'partial_result': {'type': 'boolean', 'description': '用户取消保留的部分结果为true。'},
                           'stopping_reason': text(80),
                           'evaluation_model': {'const': 'posim_hotness_calibration_v1'},
                           'evaluation_version': text(80),
                           'hotness_reference_available': {'type': 'boolean'},
                           'weibo_engagement_model': text(100),
                           'weibo_open_policy': {'enum': ['local_rules', 'compatible_api']},
                           'elapsed_time_unit': {'const': 'minute'},
                           'limitations': array({'type': 'string'}, 0, 30)},
            'additionalProperties': True}
summary = {'type': 'object', 'properties': {
    **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'initial_publishers', 'total_activated_users', 'newly_activated_users', 'max_depth', 'cross_cohort_transmissions', 'steps_completed']},
    'requested_steps': {'type': ['integer', 'null'], 'minimum': 1},
    'extinct_step': {'type': ['integer', 'null'], 'minimum': 0},
    'finished_reason': {'enum': ['extinct', 'horizon_reached', 'cancelled']},
    'max_post_depth': {'type': 'integer', 'minimum': 0,
                       'description': '完整帖子来源图的最大深度；max_depth仍为用户首次参与森林深度。'},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'peak_step': {'type': ['integer', 'null'], 'description': '排除第0步；无新增激活时为null。'},
    'real_exposure_users': {'type': 'null'}, 'views': {'type': 'null'},
    **{k: {'type': 'integer', 'minimum': 0} for k in ['opinion_changed_users', 'simulated_contacts', 'endorse_transmissions', 'criticize_transmissions', 'comment_transmissions', 'total_posts', 'repeated_publications', 'agent_decisions', 'agent_reflections', 'llm_calls', 'api_contact_decisions', 'api_decision_cycles', 'api_exposures_processed']},
    **{k: {'type': 'integer', 'minimum': 0, 'description': '平台推荐模式的模拟展示与打开统计。'}
       for k in ['simulated_impressions', 'simulated_opens', 'recommended_impressions',
                 'relation_impressions', 'recommendation_opens', 'nonrelation_recommendation_opens']},
    **{k: {'type': 'integer', 'minimum': 0, 'description': '整场仿真的行为计数，尚未经真实行为日志校准。'}
       for k in ['simulated_completed_views', 'simulated_likes', 'simulated_collections',
                 'simulated_not_interested', 'recommendation_comments', 'recommendation_shares']},
    'simulated_plays': {'type': 'integer', 'minimum': 0, 'description': '微博仿真中成功开始播放的视频次数，每个用户每条帖子最多一次。'},
    'seed_post_interactions': obj({
        key: {'type': 'integer', 'minimum': 0} for key in ['likes', 'collections', 'plays', 'reposts', 'comments']
    }, ['likes', 'collections', 'plays', 'reposts', 'comments']),
    'simulated_watch_seconds': {'type': 'number', 'minimum': 0,
                                'description': '合成观看／阅读秒数总和，不是平台实测时长。'},
    **{k: {'type': 'integer', 'minimum': 0} for k in ['share_contacts', 'recommendation_reached_users',
                                                  'share_reached_users', 'both_sources_users']},
    **{'llm_' + k: v for k, v in correction_counts.items()},
    'initial_mean_opinion': OPINION, 'final_mean_opinion': OPINION,
    'simulated_duration_minutes': {'type': 'number', 'minimum': 0},
    'requested_duration_minutes': {'type': 'number', 'minimum': 1, 'maximum': 43200,
                                   'description': '仅按模拟总时长结束的Agent任务提供；取消任务的实际时长可能小于此值。'},
    'peak_time_minutes': {'type': ['number', 'null'], 'minimum': 0},
    'extinct_time_minutes': {'type': ['number', 'null'], 'minimum': 0},
    'final_freshness_factor': PROBABILITY,
}, 'additionalProperties': True}
time_item = obj({
    **{k: {'type': 'integer', 'minimum': 0} for k in ['step', 'new_activated_users', 'cumulative_activated_users', 'active_spreaders']},
    'activation_rate': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
    'new_posts': {'type': 'integer', 'minimum': 0},
    'cumulative_posts': {'type': 'integer', 'minimum': 0},
    'new_impressions': {'type': 'integer', 'minimum': 0},
    'cumulative_impressions': {'type': 'integer', 'minimum': 0},
    'new_opens': {'type': 'integer', 'minimum': 0},
    'new_completed_views': {'type': 'integer', 'minimum': 0},
    'new_likes': {'type': 'integer', 'minimum': 0},
    'new_collections': {'type': 'integer', 'minimum': 0},
    'new_plays': {'type': 'integer', 'minimum': 0},
    'new_not_interested': {'type': 'integer', 'minimum': 0},
    'new_share_contacts': {'type': 'integer', 'minimum': 0},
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
            'kind': {'const': 'simulated_activation'}, 'probability': {**PROBABILITY, 'type': ['number', 'null']},
            'action': {'enum': ['endorse', 'criticize', 'comment']}, 'message_stance': OPINION,
            'contact_probability': {**PROBABILITY, 'type': ['number', 'null']}, 'action_probability': {**PROBABILITY, 'type': ['number', 'null']},
            'probability_kind': {'enum': ['not_estimated', 'conditional_on_display_not_marginal'],
                                 'description': 'not_estimated表示模型行为未估计概率；conditional_on_display_not_marginal表示推荐模式只记录展示后条件概率，不估计整体传播概率。'},
            'base_contact_probability': {**PROBABILITY, 'type': ['number', 'null']}, 'freshness_factor': PROBABILITY,
            'elapsed_minutes': {'type': 'number', 'minimum': 0},
            'contact_step': {'type': 'integer', 'minimum': 1},
            'contact_elapsed_minutes': {'type': 'number', 'minimum': 0},
            'delivery_channel': {'enum': ['share', 'relation', 'recommendation'], 'description': 'share为关系分享，recommendation为信息流推荐；relation仅兼容旧版关系内信息流推荐。'},
            'impression_id': {**IDENTIFIER, 'type': ['string', 'null']}},
           ['source', 'target', 'step', 'kind', 'probability'])
edge['allOf'] = [{
    'if': {'properties': {'probability_kind': {'const': 'not_estimated'}}, 'required': ['probability_kind']},
    'then': {'required': ['action_probability'], 'properties': {'probability': {'type': 'null'}, 'action_probability': {'type': 'null'}}},
}, {
    'if': {'properties': {'probability_kind': {'const': 'conditional_on_display_not_marginal'}}, 'required': ['probability_kind']},
    'then': {'required': ['action_probability'], 'properties': {'probability': {'type': 'null'},
                                                                  'action_probability': {**PROBABILITY, 'type': ['number', 'null']}}},
}, {
    'if': {'not': {'required': ['probability_kind']}},
    'then': {'properties': {'probability': PROBABILITY, 'action_probability': PROBABILITY}},
}]
cohort_item = {'type': 'object', 'required': ['cohort_id', 'name', 'population_users', 'activated_users', 'activation_rate', 'first_activation_step', 'seed_users'],
               'properties': {'cohort_id': IDENTIFIER, 'name': text(),
                              **{k: {'type': 'integer', 'minimum': 0} for k in ['population_users', 'activated_users', 'seed_users']},
                              'activation_rate': {'type': ['number', 'null'], 'minimum': 0, 'maximum': 1},
                              'first_activation_step': {'type': ['integer', 'null']}}, 'additionalProperties': False}
series = {'type': 'object', 'required': ['time_unit', 'items'], 'properties': {
    'time_unit': {'const': 'step'}, 'items': array(time_item, 1, None),
    'step_zero_includes_publishers': {'const': True},
    'elapsed_time_unit': {'const': 'minute'},
    'step_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440},
}, 'additionalProperties': False}
graph = {'type': 'object', 'required': ['nodes', 'edges'], 'properties': {
    'graph_type': {'const': 'simulated_activation_forest'}, 'nodes': array(node, 1, None), 'edges': array(edge, 0, None),
}, 'additionalProperties': False}
cohorts = {'type': 'object', 'required': ['population_scope', 'items'], 'properties': {
    'population_scope': {'const': 'imported_users'}, 'deduplication_key': {'const': 'user_id'},
    'membership_rule': {'const': 'one_primary_cohort_per_user'}, 'items': array(cohort_item, 1, 100),
}, 'additionalProperties': False}

opinion_item = obj({
    'user_id': IDENTIFIER, 'initial_opinion': OPINION, 'final_opinion': OPINION,
    'opinion_neutral_point': OPINION_NEUTRAL_POINT,
    'opinion_parameter_overrides': profile_opinion_parameters,
    'opinion_change': {'type': 'number', 'minimum': -2, 'maximum': 2},
    'contact_count': {'type': 'integer', 'minimum': 0},
    'update_count': {'type': 'integer', 'minimum': 0},
}, ['user_id', 'initial_opinion', 'final_opinion', 'opinion_change', 'contact_count', 'update_count'])
opinion_time = obj({
    'step': {'type': 'integer', 'minimum': 0},
    'mean_opinion': {**OPINION, 'description': '启用个人量尺时，先将各人的态度换算为参考分再取均值。'},
    'mean_absolute_opinion': {**PROBABILITY, 'description': '启用个人量尺时使用换算后的参考分绝对值。'},
    'changed_users': {'type': 'integer', 'minimum': 0},
    'contact_count': {'type': 'integer', 'minimum': 0},
    'updates': {'type': 'integer', 'minimum': 0},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
}, ['step', 'mean_opinion', 'mean_absolute_opinion', 'changed_users', 'contact_count', 'updates'])
opinion_event = obj({
    'target': IDENTIFIER, 'step': {'type': 'integer', 'minimum': 1},
    'opinion_before': OPINION, 'opinion_after': OPINION,
    'contact_count': {'type': 'integer', 'minimum': 1},
    'accepted_message_count': {'type': 'integer', 'minimum': 0},
    'accepted_mean_stance': {**OPINION, 'type': ['number', 'null'],
                             'description': '可接受消息的平均立场。启用个人量尺时使用该接收者的解读分。'},
    'elapsed_minutes': {'type': 'number', 'minimum': 0}, 'freshness_factor': PROBABILITY,
}, ['target', 'step', 'opinion_before', 'opinion_after', 'contact_count', 'accepted_message_count', 'accepted_mean_stance'])
opinions = obj({
    'model': {'const': 'deffuant_inspired_one_sided'},
    'parameters': normalized_opinion_parameters, 'content_stance': OPINION,
    'stance_perception': STANCE_PERCEPTION,
    'items': array(opinion_item, 1, None), 'timeseries': array(opinion_time, 1, None),
    'events': array(opinion_event, 0, None),
}, ['model', 'parameters', 'content_stance', 'items', 'timeseries', 'events'])

ACTION = {'enum': ['ignore', 'read', 'endorse', 'criticize', 'comment']}
PUBLISH_ACTION = {'enum': ['endorse', 'criticize', 'comment']}
NULL_ID = {**IDENTIFIER, 'type': ['string', 'null']}
STEP = {'type': 'integer', 'minimum': 0}
MINUTES = {'type': 'number', 'minimum': 0}
evidence_ids = {**array(IDENTIFIER, 0, 100), 'uniqueItems': True}
memory = obj({
    'memory_id': IDENTIFIER, 'post_id': IDENTIFIER, 'observation_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'step': STEP, 'stance': OPINION,
    'perceived_stance': {**OPINION, 'description': '记忆持有者按自己的量尺解读到的立场。stance保留帖子参考分。'},
    'importance': PROBABILITY, 'summary': text(25000),
}, ['memory_id', 'post_id', 'observation_id', 'source_user_id', 'step', 'stance', 'importance', 'summary'])
reflection = obj({
    'reflection_id': IDENTIFIER, 'step': STEP, 'evidence_memory_ids': evidence_ids,
    'mean_stance': OPINION, 'summary': text(25000),
}, ['reflection_id', 'step', 'evidence_memory_ids', 'mean_stance', 'summary'])
plan = obj({
    'plan_id': IDENTIFIER, 'action': PUBLISH_ACTION, 'source_post_id': IDENTIFIER,
    'observation_id': IDENTIFIER, 'evidence_memory_ids': evidence_ids,
    'created_step': STEP, 'scheduled_step': {'type': 'integer', 'minimum': 1},
    'reason': text(25000),
}, ['plan_id', 'action', 'source_post_id', 'observation_id', 'evidence_memory_ids', 'created_step', 'scheduled_step', 'reason'])
agent_item = obj({
    'user_id': IDENTIFIER, 'role': IDENTIFIER,
    'profile_used': obj({'activity_level': PROBABILITY, 'interests': array(text(100), 0, 30),
                         'identity_description': text(600), 'psychological_traits': array(text(160), 0, 5),
                         'initial_event_opinions': array(text(160), 0, 5),
                         'initial_emotions': obj({key: PROBABILITY for key in EMOTIONS}, [])}, ['activity_level', 'interests']),
    'bdi_state': {'type': ['object', 'null'], 'additionalProperties': True, 'description': '完成三阶段后的本人认知状态，尚未触发时为null。'},
    'opinion': OPINION, 'memory_count': {'type': 'integer', 'minimum': 0, 'maximum': 100},
    'post_count': {'type': 'integer', 'minimum': 0},
    'seen_posts': {**array(IDENTIFIER, 0, None), 'uniqueItems': True},
    'shown_posts': {**array(IDENTIFIER, 0, None), 'uniqueItems': True,
                    'description': '推荐模式中该用户已被模拟展示的帖子，不等同于实际打开。'},
    'recommendation_feedback': {'type': 'object', 'additionalProperties': True,
                                'description': '该用户合成私人反馈的正负主题摘要；calibrated固定为false，不是输入画像事实。'},
    'memories': array(memory, 0, 100), 'reflections': array(reflection, 0, None),
    'plan': {'anyOf': [plan, {'type': 'null'}]},
}, ['user_id', 'role', 'profile_used', 'opinion', 'memory_count', 'post_count', 'seen_posts', 'memories', 'reflections', 'plan'])
decision = obj({
    'decision_id': IDENTIFIER, 'user_id': IDENTIFIER, 'step': STEP, 'elapsed_minutes': MINUTES,
    'action': ACTION, 'source_post_id': NULL_ID, 'observation_id': NULL_ID,
    'evidence_memory_ids': evidence_ids,
    'scheduled_step': {'type': ['integer', 'null'], 'minimum': 1},
    'reason': text(25000), 'executed': {'type': 'boolean', 'description': '本轮是否实际生成新帖；阅读、忽略和延后计划均为false。'},
    'decision_source': {'enum': ['api', 'ollama', 'environment', 'validation_skip']},
    'skipped': {'type': 'boolean', 'description': '输出多次无效后的环境跳过；action=read仅为无发表占位，不能解释成模型选择阅读。'},
    'validation_error': validation_failure,
    'validation_repaired': {'type': 'boolean'}, 'validation_repairs': validation_repairs,
    'model_call_id': NULL_ID,
    'trigger_observation_id': IDENTIFIER,
    'trigger_delivery_channel': {'enum': ['share', 'recommendation']},
    'trigger_observation_ids': {**array(IDENTIFIER, 1, None), 'uniqueItems': True},
    'trigger_delivery_channels': array({'enum': ['share', 'recommendation']}, 1, None),
    'bdi': {'type': 'object', 'additionalProperties': True, 'description': '该次信念、动机、意图、版本和各阶段调用编号。'},
    'bdi_failed_stage': {'enum': ['belief', 'desire', 'intention']},
}, ['decision_id', 'user_id', 'step', 'elapsed_minutes', 'action', 'source_post_id', 'observation_id', 'evidence_memory_ids', 'scheduled_step', 'reason', 'executed'])
decision['allOf'] = [{
    'if': {'anyOf': [
        {'properties': {'decision_source': {'const': 'validation_skip'}}, 'required': ['decision_source']},
        {'properties': {'skipped': {'const': True}}, 'required': ['skipped']},
    ]},
    'then': {'required': ['decision_source', 'skipped', 'validation_error'],
             'properties': {'decision_source': {'const': 'validation_skip'}, 'skipped': {'const': True},
                            'action': {'const': 'read'}, 'executed': {'const': False},
                            'scheduled_step': {'type': 'null'}}},
}, {
    'if': {'properties': {'validation_repaired': {'const': True}}, 'required': ['validation_repaired']},
    'then': {'required': ['validation_repairs'], 'properties': {'validation_repairs': {'minItems': 1}}},
}]
agents = obj({
    'policy': {'enum': ['local_rules', 'compatible_api', 'ollama_qwen25']}, 'parameters': normalized_agent_parameters,
    'items': array(agent_item, 1, None), 'decisions': array(decision, 0, None),
}, ['policy', 'parameters', 'items', 'decisions'])
post = obj({
    'post_id': IDENTIFIER, 'author_id': IDENTIFIER, 'parent_post_id': NULL_ID,
    'root_post_id': IDENTIFIER, 'source_observation_id': NULL_ID,
    'step': STEP, 'elapsed_minutes': MINUTES, 'stance': OPINION,
    'action': {'enum': ['seed', 'endorse', 'criticize', 'comment']},
    'text': text(25000, 0), 'depth': {'type': 'integer', 'minimum': 0},
}, ['post_id', 'author_id', 'parent_post_id', 'root_post_id', 'source_observation_id', 'step', 'elapsed_minutes', 'stance', 'action', 'text', 'depth'])
post_edge = obj({
    'source_post_id': IDENTIFIER, 'target_post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER, 'observation_id': IDENTIFIER,
    'step': STEP, 'elapsed_minutes': MINUTES, 'action': PUBLISH_ACTION,
    'delivery_channel': {'enum': ['share', 'relation', 'recommendation']}, 'impression_id': NULL_ID,
    'feedback_event_id': NULL_ID,
}, ['source_post_id', 'target_post_id', 'source_user_id', 'target_user_id', 'observation_id', 'step', 'elapsed_minutes', 'action'])
observation = obj({
    'observation_id': IDENTIFIER, 'memory_id': IDENTIFIER, 'post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
    'step': STEP, 'elapsed_minutes': MINUTES, 'base_contact_probability': {**PROBABILITY, 'type': ['number', 'null']},
    'contact_probability': {**PROBABILITY, 'type': ['number', 'null']}, 'freshness_factor': PROBABILITY,
    'perceived_stance': {**OPINION, 'description': '该接收者对已接触帖子的解读分，按接收者量尺计算。'},
    'delivery_channel': {'enum': ['share', 'relation', 'recommendation']}, 'impression_id': NULL_ID,
    'ranking_score': {'type': 'number', 'minimum': 0, 'maximum': 1,
                      'description': '启发式排序分，不是行为或传播概率。'},
}, ['observation_id', 'memory_id', 'post_id', 'source_user_id', 'target_user_id', 'step', 'elapsed_minutes', 'base_contact_probability', 'contact_probability', 'freshness_factor'])
recommendation_impression = obj({
    'impression_id': IDENTIFIER, 'target_user_id': IDENTIFIER, 'post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'channel': {'enum': ['relation', 'recommendation']},
    'is_existing_relation': {'type': 'boolean', 'description': '是否存在作者到接收者的输入有向关系；不改变此次通过推荐信息流获得消息的事实。'},
    'step': STEP, 'elapsed_minutes': MINUTES,
    'ranking_score': {'type': 'number', 'minimum': 0, 'maximum': 1,
                      'description': '公开机制启发的合成排序分，不是实际平台权重或点击概率。'},
    'score_components': obj({name: PROBABILITY for name in
                             ['interest_match', 'recent_behavior_match', 'relation_strength', 'engagement_quality',
                              'recency', 'cold_start', 'interest_discovery', 'feedback_positive_match',
                              'feedback_negative_match', 'prior_engagement', 'author_diversity',
                              'topic_interest', 'recent_heat']}, []),
    'selection_mode': {'enum': ['ranked', 'explore', 'interest_discovery']},
    'algorithm_version': text(100), 'recall_sources': array(text(80), 0, 10),
    'base_ranking_score': PROBABILITY, 'feedback_adjustment': {'type': 'number', 'minimum': -1, 'maximum': 1},
    'diversity_penalty': {'type': 'number', 'minimum': 0}, 'sequence_similarity': PROBABILITY,
    'rank_position': {'type': 'integer', 'minimum': 1, 'maximum': 5},
    'configured_open_probability': PROBABILITY, 'score_multiplier': {'type': 'number', 'minimum': 0},
    'position_bias': PROBABILITY, 'session_fatigue': PROBABILITY,
    'base_contact_probability': {**PROBABILITY, 'type': ['number', 'null']},
    'contact_probability': {**PROBABILITY, 'type': ['number', 'null']},
    'open_decision': obj({
        'source': {'enum': ['local_rules', 'compatible_api']},
        'action': {'enum': ['open', 'skip', 'undecided']}, 'reason': text(120),
        'model_call_id': NULL_ID,
    }, ['source', 'action', 'reason']),
    'opened': {'type': 'boolean', 'description': '模拟打开后才生成 observation 和个人记忆；展示本身不等于打开。'},
    'feedback_event_id': IDENTIFIER,
}, ['impression_id', 'target_user_id', 'post_id', 'source_user_id', 'channel', 'step', 'elapsed_minutes',
    'ranking_score', 'score_components', 'selection_mode', 'base_contact_probability',
    'contact_probability', 'opened'])
feedback_event = obj({
    'feedback_event_id': IDENTIFIER, 'impression_id': IDENTIFIER, 'post_id': IDENTIFIER,
    'source_user_id': IDENTIFIER, 'target_user_id': IDENTIFIER, 'step': STEP,
    'elapsed_minutes': MINUTES, 'opened': {'type': 'boolean'},
    'watch_seconds': {'type': 'number', 'minimum': 0}, 'completion_rate': PROBABILITY,
    'completed_view': {'type': 'boolean'}, 'liked': {'type': 'boolean'},
    'collected': {'type': 'boolean'}, 'not_interested': {'type': 'boolean'},
    'primary_feedback': {'enum': ['skip', 'watched', 'completed_view', 'like', 'collect', 'not_interested']},
    'public_action': {'enum': ['comment', 'share', None]}, 'public_post_id': NULL_ID,
    'topic_labels': array(text(100), 0, 12),
    'feedback_source': {'const': 'synthetic_rules'}, 'calibrated': {'const': False},
    'model_version': text(100), 'sampled_probabilities': {'type': 'object', 'additionalProperties': PROBABILITY},
    'affinity_score': PROBABILITY, 'assumed_content_duration_seconds': {'type': 'number', 'minimum': 3, 'maximum': 600},
}, ['feedback_event_id', 'impression_id', 'post_id', 'source_user_id', 'target_user_id', 'step',
    'elapsed_minutes', 'opened', 'watch_seconds', 'completion_rate', 'completed_view', 'liked',
    'collected', 'not_interested', 'primary_feedback', 'public_action', 'public_post_id',
    'topic_labels', 'feedback_source', 'calibrated', 'model_version', 'sampled_probabilities'])
engagement_event = obj({
    'observation_id': IDENTIFIER, 'post_id': IDENTIFIER, 'target_user_id': IDENTIFIER,
    'delivery_channel': {'enum': ['share', 'recommendation']}, 'step': STEP, 'elapsed_minutes': MINUTES,
    **{key: {'type': 'boolean'} for key in ['liked', 'collected', 'played', 'video_eligible']},
    'sampled_probabilities': obj({key: PROBABILITY for key in ['liked', 'collected', 'played']},
                                ['liked', 'collected', 'played']),
}, ['observation_id', 'post_id', 'target_user_id', 'delivery_channel', 'step', 'elapsed_minutes',
    'video_eligible', 'liked', 'collected', 'played', 'sampled_probabilities'])
propagation = obj({
    'graph_type': {'const': 'simulated_post_forest'}, 'posts': array(post, 1, None),
    'edges': array(post_edge, 0, None), 'observations': array(observation, 0, None),
    'impressions': array(recommendation_impression, 0, None),
    'feedback_events': array(feedback_event, 0, None),
    'engagement_events': array(engagement_event, 0, None),
}, ['graph_type', 'posts', 'edges', 'observations'])

agents['properties']['cognitive_architecture'] = {'enum': ['direct', 'posim_bdi']}

llm_call_error = obj({'code': text(100), 'message': text(4000), 'issues': validation_issues}, ['code', 'message'])
llm_call = obj({
    'call_id': IDENTIFIER, 'user_id': IDENTIFIER, 'step': STEP,
    'request': {'type': 'object', 'additionalProperties': True, 'description': '实际发往所选外部模型 API 的请求；含本用户的受限上下文与输出schema。'},
    'response': {'type': ['object', 'null'], 'additionalProperties': True, 'description': '实际外部模型 API 响应；无响应的失败请求为null。'},
    'elapsed_seconds': {'type': 'number', 'minimum': 0},
    'stage': {'enum': ['belief', 'desire', 'intention', 'recommendation_open']},
    'stage_output': {'type': ['object', 'null'], 'additionalProperties': True},
    'attempt': {'type': 'integer', 'minimum': 1, 'maximum': 3},
    'validation_issues': validation_issues, 'repairs': validation_repairs,
    'skipped': {'type': 'boolean'},
    'decision': {'type': ['object', 'null'], 'additionalProperties': True, 'description': '适配并核验的策略提案；失败时为null，内部概率标记可保留。'},
    'error': {'anyOf': [llm_call_error, {'type': 'null'}]},
}, ['call_id', 'user_id', 'step', 'request', 'response', 'elapsed_seconds', 'decision', 'error'])
llm = obj({
    'provider': {'enum': list(API_ENDPOINTS)}, 'model': text(100),
    'model_digest': text(200, 0), 'prompt_version': text(200),
    'endpoint': text(500),
    'parameters': normalized_llm_parameters,
    'cognitive_architecture': {'enum': ['direct', 'posim_bdi']},
    'calls': array(llm_call, 0, None),
    'summary': obj({**correction_counts, 'call_count': {'type': 'integer', 'minimum': 0},
                    'prompt_tokens': {'type': 'integer', 'minimum': 0},
                    'completion_tokens': {'type': 'integer', 'minimum': 0},
                    'total_duration_seconds': {'type': 'number', 'minimum': 0}},
                   ['call_count', 'prompt_tokens', 'completion_tokens', 'total_duration_seconds']),
}, ['provider', 'model', 'model_digest', 'prompt_version', 'endpoint', 'parameters', 'calls', 'summary'])
llm_progress = obj({
    **correction_counts,
    'active_stage': {'enum': ['belief', 'desire', 'intention']},
    'completed_calls': {'type': 'integer', 'minimum': 0},
    'max_calls': {'type': ['integer', 'null'], 'minimum': 1, 'maximum': 500},
    'active_user_id': NULL_ID, 'model': text(100),
    'status': {'enum': ['generating', 'completed', 'failed', 'correcting', 'skipped']},
    'last_call_seconds': {'type': ['number', 'null'], 'minimum': 0},
}, ['completed_calls', 'max_calls', 'active_user_id', 'model', 'status', 'last_call_seconds'])
JOB_STATUSES = ['queued', 'running', 'cancelling', 'completed', 'failed', 'cancelled']
cancel_receipt = obj({'job_id': {'type': 'string'}, 'status': {'enum': JOB_STATUSES},
                      'cancel_requested': {'type': 'boolean'}}, ['job_id', 'status', 'cancel_requested'])
delete_receipt = obj({'job_id': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'},
                      'deleted': {'const': True}}, ['job_id', 'deleted'])


def response(schema_value, description='成功'):
    return {'description': description, 'content': {'application/json': {'schema': schema_value}}}


def ref(name):
    return {'$ref': '#/components/schemas/' + name}


job_list_item = obj({
    'job_id': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'},
    'status': {'enum': JOB_STATUSES},
    'created_at': {'type': ['string', 'null'], 'format': 'date-time'},
    'started_at': {'type': ['string', 'null'], 'format': 'date-time'},
    'finished_at': {'type': ['string', 'null'], 'format': 'date-time'},
    'scenario_name': {'type': ['string', 'null'], 'maxLength': 200},
    'engine': {'enum': [*ENGINES, None]},
    'dataset_id': {**IDENTIFIER, 'type': ['string', 'null']},
    'platform_id': {**IDENTIFIER, 'type': ['string', 'null']},
    'summary': {'anyOf': [ref('Summary'), {'type': 'null'}]},
    'error': {'anyOf': [
        {'type': 'object', 'required': ['code', 'message'],
         'properties': {'code': text(100), 'message': text(4000)}, 'additionalProperties': True},
        {'type': 'null'},
    ]},
}, ['job_id', 'status', 'created_at', 'started_at', 'finished_at', 'scenario_name', 'engine', 'dataset_id', 'summary', 'error'])
job_list = obj({
    'items': array(ref('JobListItem'), 0, None),
    'total': {'type': 'integer', 'minimum': 0},
}, ['items', 'total'])
job_list['description'] = '当前服务运行目录中已恢复或创建的任务摘要，按创建时间从新到旧排列；不分页，不触发推理或新建任务。'


def endpoint(tag, summary_text, success_code='200', output=None, input_name=None, job=False, api_key=False, request_size_limit=True):
    item = {'tags': [tag], 'summary': summary_text,
            'responses': {success_code: response(output or {'type': 'object'})}}
    if input_name:
        item['requestBody'] = {'required': True, 'content': {'application/json': {'schema': ref(input_name)}}}
    if job:
        item['parameters'] = [{'in': 'path', 'name': 'job_id', 'required': True, 'schema': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}}]
    if api_key:
        item.setdefault('parameters', []).append({'in': 'header', 'name': 'X-Model-Api-Key', 'required': True,
                                                  'schema': {'type': 'string', 'minLength': 1, 'maxLength': 512},
                                                  'description': '本次任务的 DeepSeek API 密钥，仅在任务内存中使用。'})
    for code, description in [('400', 'JSON语法错误'), ('404', '资源不存在'), ('409', '数据集编号冲突或结果尚未完成'),
                              ('413', f'请求超过{MAX_REQUEST_BYTES // (1024 * 1024)} MiB'), ('415', '请求类型应为application/json'), ('422', '字段或引用校验失败'), ('429', '演示队列已满')]:
        if code != '413' or request_size_limit:
            item['responses'][code] = response(ref('Error'), description)
    return item


activity_parameter_properties = {
    'mode': {'enum': ['off', 'hawkes_circadian_v1'], 'default': 'off'},
    'baseline_sessions_per_day': {'type': 'number', 'minimum': 0, 'maximum': 24, 'default': 2},
    'excitation_strength': {'type': 'number', 'minimum': 0, 'maximum': .8, 'default': .4},
    'excitation_half_life_minutes': {'type': 'number', 'minimum': 1, 'maximum': 1440, 'default': 60},
    'circadian_strength': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': .7},
    'start_hour': {'type': 'integer', 'minimum': 0, 'maximum': 23, 'default': 8},
}
activity_parameters = obj(activity_parameter_properties, [])
simulation['properties']['activity_parameters'] = activity_parameters
simulation['allOf'].append({
    'if': {'required': ['activity_parameters']},
    'then': {'required': ['engine'], 'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']}}},
})
simulation['allOf'].append({
    'if': {'required': ['activity_parameters'], 'properties': {'activity_parameters': {
        'required': ['mode'], 'properties': {'mode': {'const': 'hawkes_circadian_v1'}}}}},
    'then': {'required': ['time_parameters'], 'properties': {'time_parameters': {'required': ['duration_minutes']},
                                                           'run_until_extinct': {'const': False}}},
})
metadata['properties'].update(activity_model={'const': 'hawkes_circadian_v1'}, activity_version=text(80),
                               activity_parameters=activity_parameters)
for key in ('online_sessions', 'unique_online_users', 'pending_share_deliveries'):
    summary['properties'][key] = {'type': 'integer', 'minimum': 0}
time_item['properties'].update(online_users={'type': 'integer', 'minimum': 0},
                               expected_online_users={'type': 'number', 'minimum': 0},
                               circadian_factor={'type': 'number', 'minimum': 0})
activity_row = obj({
    'step': {'type': 'integer', 'minimum': 1}, 'elapsed_minutes': {'type': 'number', 'minimum': 0},
    'clock_hour': {'type': 'number', 'minimum': 0, 'exclusiveMaximum': 24},
    'online_user_ids': {**array(IDENTIFIER, 0, None), 'uniqueItems': True},
    'online_users': {'type': 'integer', 'minimum': 0},
    'expected_online_users': {'type': 'number', 'minimum': 0},
    **{key: {'type': 'number', 'minimum': 0} for key in
       ('excitation_mass', 'baseline_hazard', 'excitation_hazard', 'circadian_factor')},
}, ['step', 'elapsed_minutes', 'clock_hour', 'online_user_ids', 'online_users', 'expected_online_users',
    'excitation_mass', 'baseline_hazard', 'excitation_hazard', 'circadian_factor'])
activity = obj({'model': {'const': 'hawkes_circadian_v1'}, 'version': text(80),
                'parameters': activity_parameters, 'items': array(activity_row, 0, None)},
               ['model', 'version', 'parameters', 'items'])

hotness_point = obj({
    'elapsed_minutes': {'type': 'number', 'minimum': 0},
    **{name: {'type': 'integer', 'minimum': 0} for name in ('total', 'original', 'repost', 'comment')},
}, ['elapsed_minutes', 'total', 'original', 'repost', 'comment'])
hotness_stats = obj({
    'total_activity': {'type': 'integer', 'minimum': 0},
    'peak_activity': {'type': 'integer', 'minimum': 0},
    'peak_elapsed_minutes': {'type': ['number', 'null'], 'minimum': 0},
}, ['total_activity', 'peak_activity', 'peak_elapsed_minutes'])
hotness_curve = obj({'points': array(hotness_point, 1, None), 'stats': hotness_stats}, ['points', 'stats'])
observed_hotness_point = obj({
    'elapsed_minutes': {'type': 'number', 'minimum': 0},
    **{name: {'type': ['integer', 'null'], 'minimum': 0} for name in ('total', 'original', 'repost', 'comment')},
}, ['elapsed_minutes', 'total', 'original', 'repost', 'comment'])
hotness_reference_output = obj({
    'source_description': text(2000), 'source': {'type': ['string', 'null'], 'maxLength': 1000},
    'platform_id': IDENTIFIER, 'event_id': IDENTIFIER,
    'available_series': array({'enum': ['total', 'original', 'repost', 'comment']}, 1, 4),
    'points': array(observed_hotness_point, 2, None),
    'stats': {'anyOf': [hotness_stats, {'type': 'null'}]},
}, ['source_description', 'source', 'points', 'stats'])
hotness_comparison = obj({
    'reference_available': {'type': 'boolean'},
    'metric': {'const': 'pearson_correlation_on_aligned_activity_counts'},
    'aligned_bins': {'type': 'integer', 'minimum': 0},
    'hotness_correlation_coefficient': {'type': ['number', 'null'], 'minimum': -1, 'maximum': 1},
    'pearson_by_series': obj({name: {'type': ['number', 'null'], 'minimum': -1, 'maximum': 1}
                              for name in ('total', 'original', 'repost', 'comment')},
                             ['total', 'original', 'repost', 'comment']),
    'reason': {'type': ['string', 'null'], 'maxLength': 1000},
}, ['reference_available', 'metric', 'aligned_bins', 'hotness_correlation_coefficient',
    'pearson_by_series', 'reason'])
evaluation = obj({
    'model': {'const': 'posim_hotness_calibration_v1'}, 'version': text(80),
    'definition': {'type': 'object', 'additionalProperties': True},
    'hotness': obj({
        'simulation': hotness_curve,
        'reference': {'anyOf': [hotness_reference_output, {'type': 'null'}]},
        'comparison': hotness_comparison,
        'ignored_actions': {'type': 'object', 'additionalProperties': {'type': 'integer', 'minimum': 0}},
    }, ['simulation', 'reference', 'comparison', 'ignored_actions']),
}, ['model', 'version', 'definition', 'hotness'])


def resource_schema(name):
    original = {'Timeseries': series, 'Graph': graph, 'Cohorts': cohorts, 'Opinions': opinions,
                'Agents': agents, 'Propagation': propagation, 'Llm': llm, 'Activity': activity,
                'Evaluation': evaluation}[name]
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
        }, ['engine', 'engine_version', 'required_inputs', 'modeled_features']), 4, 4),
        'limitations': array({'type': 'string'}, 1, 30),
    },
    'additionalProperties': False,
    'example': service_capabilities(),
}
platform_dataset_entry = obj({
    'dataset_id': IDENTIFIER, 'data_version': text(80),
    'data_kind': {'enum': ['synthetic', 'real']}, 'data_kind_name': text(80),
    'provenance_kind': {'enum': ['synthetic', 'observed', 'mixed']},
    'event_id': IDENTIFIER, 'event_title': text(300),
    'stats': obj({key: {'type': 'integer', 'minimum': 0} for key in ('users', 'relations', 'contents', 'cohorts')},
                 ['users', 'relations', 'contents', 'cohorts']),
}, ['dataset_id', 'data_version', 'data_kind', 'data_kind_name', 'provenance_kind', 'event_id', 'event_title', 'stats'])
platform_catalog = obj({
    'items': array(obj({
        'platform_id': IDENTIFIER, 'name': text(), 'recommendation_mode': text(80),
        'recommendation_name': text(), 'datasets': array(platform_dataset_entry, 0, None),
    }, ['platform_id', 'name', 'recommendation_mode', 'recommendation_name', 'datasets']), 1, None),
    'errors': array({'type': 'object', 'additionalProperties': True}, 0, None),
}, ['items', 'errors'])
weibo_plan_index = obj({
    'items': array(obj({
        'content_id': IDENTIFIER, 'title': text(300), 'publish_time': text(80), 'source_url': text(1000),
        'candidate_labels': array(text(200), 1, 100),
    }, ['content_id', 'title', 'publish_time', 'source_url', 'candidate_labels']), 0, None),
}, ['items'])
platform_query = {'in': 'query', 'name': 'platform_id', 'required': False, 'schema': IDENTIFIER}
spec = {
    'openapi': '3.1.0',
    'info': {'title': '课题二输入输出接口 Demo', 'version': '2.8.0',
             'description': '课题一标准JSON输入，课题三候选方案与结果接口。网页按平台注册表选择数据：平台用户画像数据和推荐算法固定绑定，首版只支持小红书；合成数据与课题一真实数据使用独立目录。当前页面使用 DeepSeek API，模拟总时长默认3天。POST /simulations 仅接受 DeepSeek 仿真，提交时必须提供 X-Model-Api-Key。小红书式推荐是公开研究启发的实验近似，模拟展示、打开、合成观看／点赞／收藏／不感兴趣和后续Agent发表分开记录；权重与反馈概率未经校准，不是平台私有算法或真实行为。接口保留固定步数和自然结束模式。历史任务仍可读取。模拟路径不等于真实曝光或转发，LLM决策不当作行为概率估计。'},
    'servers': [{'url': 'http://127.0.0.1:8765', 'description': '默认本机地址；若端口占用，以启动器实际显示地址为准。'}],
    'paths': {
        '/api/v1/health': {'get': endpoint('服务信息', '读取本机服务身份与健康状态')},
        '/api/v1/platforms': {'get': endpoint('课题一输入', '读取平台注册表、固定推荐算法和可选数据集', output=ref('PlatformCatalog'))},
        '/api/v1/platforms/weibo/release-plans': {
            'get': endpoint('课题一输入', '读取微博历史原帖待发布方案索引', output=weibo_plan_index),
        },
        '/api/v1/platforms/weibo/release-plans/{content_id}': {'get': {
            **endpoint('课题一输入', '将一条微博待发布方案组装为仿真输入', output=ref('Dataset')),
            'parameters': [{'in': 'path', 'name': 'content_id', 'required': True, 'schema': IDENTIFIER}],
        }},
        '/api/v1/platforms/{platform_id}/datasets/{dataset_id}': {'get': {
            **endpoint('课题一输入', '读取与所选平台绑定的合成或真实数据集', output=ref('Dataset')),
            'parameters': [
                {'in': 'path', 'name': 'platform_id', 'required': True, 'schema': IDENTIFIER},
                {'in': 'path', 'name': 'dataset_id', 'required': True, 'schema': IDENTIFIER},
            ],
        }},
        '/api/v1/capabilities': {'get': endpoint('服务信息', '调用前读取模型能力、限制与指标口径', output=ref('Capabilities'))},
        '/api/v1/input-schema': {'get': endpoint('服务信息', '读取课题一输入的JSON Schema')},
        '/api/v1/openapi.json': {'get': endpoint('服务信息', '读取本接口说明')},
        '/api/v1/datasets': {'post': endpoint('课题一输入', '导入标准数据集', '201', output=ref('ImportReceipt'), input_name='Dataset', request_size_limit=False)},
        '/api/v1/datasets/{dataset_id}': {'get': {
            **endpoint('课题一输入', '读取已导入数据集', output=ref('Dataset')),
            'parameters': [{'in': 'path', 'name': 'dataset_id', 'required': True, 'schema': IDENTIFIER}, platform_query],
        }},
        '/api/v1/example-dataset': {'get': endpoint('课题一输入', '取得合成样例', output=ref('Dataset'))},
        '/api/v1/example-opinion-dataset': {'get': endpoint('课题一输入', '取得带初始态度和内容立场的合成样例', output=ref('Dataset'))},
        '/api/v1/example-agent-dataset': {'get': endpoint('课题一输入', '取得本地用户Agent云南旅游合成样例', output=ref('Dataset'))},
        '/api/v1/example-bdi-dataset': {'get': endpoint('课题一输入', '读取三用户合成BDI画像示例', output=ref('Dataset'))},
        '/api/v1/example-qwen-dataset': {'get': endpoint('课题一输入', '取得500用户外部 API Agent 云南旅游合成样例', output=ref('Dataset'))},
        '/api/v1/simulations': {'get': {
            **endpoint('课题三输出', '按可选平台筛选已保存的任务与摘要', output=ref('JobList')),
            'parameters': [platform_query],
        },
                              'post': endpoint('课题三输出', '提交 DeepSeek 仿真方案', '202', api_key=True, output={
            'type': 'object', 'required': ['job_id', 'status', 'status_url'], 'properties': {
                'job_id': {'type': 'string'}, 'status': {'enum': ['queued']}, 'status_url': {'type': 'string'},
            }}, input_name='DeepSeekSimulationRequest')},
        '/api/v1/simulations/{job_id}': {
            'get': endpoint('课题三输出', '查询运行状态与摘要', job=True, output=ref('JobState')),
            'delete': endpoint('课题三输出', '删除指定的已完成、已停止或失败的模拟记录及保存结果；运行中的任务返回409', job=True, output=ref('DeleteReceipt')),
        },
        '/api/v1/simulations/{job_id}/dataset': {'get': endpoint('课题一输入', '读取该任务提交时保存的输入快照；不依赖当前已导入的同编号数据集', job=True, output=ref('Dataset'))},
        '/api/v1/simulations/{job_id}/cancel': {'post': endpoint('课题三输出', '请求停止Agent任务，当前调用结束后保留已完成记录', '202', output=ref('CancelReceipt'), input_name='CancelRequest', job=True)},
        '/api/v1/simulations/{job_id}/timeseries': {'get': endpoint('课题三输出', '读取逐步激活曲线', job=True, output=ref('TimeseriesResponse'))},
        '/api/v1/simulations/{job_id}/graph': {'get': endpoint('课题三输出', '读取模拟激活图', job=True, output=ref('GraphResponse'))},
        '/api/v1/simulations/{job_id}/cohorts': {'get': endpoint('课题三输出', '读取圈层激活结果', job=True, output=ref('CohortsResponse'))},
        '/api/v1/simulations/{job_id}/opinions': {'get': endpoint('课题三输出', '读取态度轨迹和有界信任更新记录；基础IC返回409 output_not_available', job=True, output=ref('OpinionsResponse'))},
        '/api/v1/simulations/{job_id}/agents': {'get': endpoint('课题三输出', '读取本地用户Agent状态、记忆、规则反思和决策', job=True, output=ref('AgentsResponse'))},
        '/api/v1/simulations/{job_id}/propagation': {'get': endpoint('课题三输出', '读取完整帖子传播路径、模拟接触与可选推荐展示账本', job=True, output=ref('PropagationResponse'))},
        '/api/v1/simulations/{job_id}/activity': {'get': endpoint('课题三输出', '读取动态上线集合、昼夜系数和Hawkes激励；旧任务返回409', job=True, output=ref('ActivityResponse'))},
        '/api/v1/simulations/{job_id}/evaluation': {'get': endpoint('课题三输出', '读取POSIM口径热度曲线；提供真实观测对照时同时返回Pearson热度相关系数', job=True, output=ref('EvaluationResponse'))},
        '/api/v1/simulations/{job_id}/llm': {'get': endpoint('课题三输出', '读取外部模型 API 实际调用、返回、参数与模型版本审计记录', job=True, output=ref('LlmResponse'))},
        '/api/v1/simulations/{job_id}/bundle': {'get': endpoint('课题三输出', '下载完整结果JSON', job=True, output=ref('Bundle'))},
    },
    'components': {'schemas': {
        'Dataset': dataset_schema, 'SimulationRequest': simulation, 'Error': error, 'Metadata': metadata, 'Summary': summary,
        'DeepSeekSimulationRequest': {'allOf': [ref('SimulationRequest'), {
            'type': 'object', 'required': ['engine', 'llm_parameters'],
            'properties': {'engine': {'const': OLLAMA_ENGINE},
                           'llm_parameters': {'properties': {'provider': {'const': DEMO_API_PROVIDER}}}},
        }]},
        'ImportReceipt': import_receipt, 'Capabilities': capabilities_schema, 'PlatformCatalog': platform_catalog,
        'OpinionParameters': normalized_opinion_parameters, 'Opinions': opinions,
        'TimeParameters': normalized_time_parameters,
        'RecommendationParameters': normalized_recommendation_parameters,
        'AgentParameters': normalized_agent_parameters, 'Agents': agents, 'Propagation': propagation,
        'ActivityParameters': activity_parameters, 'Activity': activity, 'ActivityResponse': resource_schema('Activity'),
        'EvaluationReference': evaluation_reference, 'Evaluation': evaluation,
        'EvaluationResponse': resource_schema('Evaluation'),
        'LlmParameters': normalized_llm_parameters, 'LlmReport': llm, 'LlmProgress': llm_progress,
        'CancelRequest': obj({}, []), 'CancelReceipt': cancel_receipt,
        'DeleteReceipt': delete_receipt,
        'JobListItem': job_list_item, 'JobList': job_list,
        'TimeseriesResponse': resource_schema('Timeseries'), 'GraphResponse': resource_schema('Graph'), 'CohortsResponse': resource_schema('Cohorts'), 'OpinionsResponse': resource_schema('Opinions'),
        'AgentsResponse': resource_schema('Agents'), 'PropagationResponse': resource_schema('Propagation'),
        'LlmResponse': resource_schema('Llm'),
        'Bundle': {'type': 'object', 'required': ['job_id', 'request', 'metadata', 'summary', 'timeseries', 'graph', 'cohorts'],
                   'properties': {'job_id': {'type': 'string'}, 'request': ref('SimulationRequest'), 'metadata': ref('Metadata'),
                                  'summary': ref('Summary'), 'timeseries': series, 'graph': graph, 'cohorts': cohorts,
                                  'opinions': opinions, 'agents': agents, 'propagation': propagation, 'llm': llm,
                                  'activity': activity, 'evaluation': evaluation}, 'additionalProperties': False,
                   'allOf': [{'if': {'properties': {'metadata': {'properties': {'engine': {'enum': ['local_agent_demo', 'ollama_agent_demo']}}, 'required': ['engine']}}, 'required': ['metadata']},
                              'then': {'required': ['opinions', 'agents', 'propagation', 'evaluation']}},
                             {'if': {'properties': {'metadata': {'properties': {'engine': {'const': 'ollama_agent_demo'}}, 'required': ['engine']}}, 'required': ['metadata']},
                              'then': {'required': ['llm']}}]},
        'JobState': {'type': 'object', 'required': ['job_id', 'status', 'progress', 'request', 'metadata', 'summary', 'outputs', 'error'],
                     'properties': {'job_id': {'type': 'string'}, 'status': {'enum': JOB_STATUSES},
                                    'cancel_requested': {'type': 'boolean'},
                                    'progress': obj({'completed_steps': {'type': 'integer', 'minimum': 0}, 'total_steps': {'type': ['integer', 'null'], 'minimum': 0}}, ['completed_steps', 'total_steps']),
                                    'request': ref('SimulationRequest'), 'metadata': ref('Metadata'),
                                    'llm_progress': llm_progress,
                                    'summary': {'anyOf': [ref('Summary'), {'type': 'null'}]},
                                    'outputs': {'type': 'object', 'additionalProperties': {'type': 'string'}},
                                    'error': {'type': ['object', 'null']}}, 'additionalProperties': True},
    }},
}
(DOCS / 'openapi.json').write_text(json.dumps(spec, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('已生成 docs/input.schema.json 和 docs/openapi.json')
