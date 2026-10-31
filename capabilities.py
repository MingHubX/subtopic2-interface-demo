"""机器可读的当前能力边界；不是正式课题二验收声明。"""

from contracts import ENGINE, OPINION_ENGINE, MAX_RELATIONS, MAX_STEPS, MAX_USERS, SCHEMA_VERSION
from model import ENGINE_VERSION, OPINION_ENGINE_VERSION


def service_capabilities():
    """返回新的独立对象，供课题三在调用前确认数据与指标口径。"""
    return {
        'schema_version': SCHEMA_VERSION,
        'stage': 'interface_demo',
        'engine': ENGINE,
        'engine_version': ENGINE_VERSION,
        'available_engines': [
            {
                'engine': ENGINE, 'engine_version': ENGINE_VERSION,
                'required_inputs': ['users', 'relations', 'publisher_ids'],
                'modeled_features': {'opinion_dynamics': False, 'numeric_content_stance': False,
                                     'endorse_criticize_actions': False, 'text_semantics': False,
                                     'time_decay': False},
            },
            {
                'engine': OPINION_ENGINE, 'engine_version': OPINION_ENGINE_VERSION,
                'required_inputs': ['users[].opinion', 'contents[selected].stance',
                                    'relations', 'publisher_ids'],
                'modeled_features': {'opinion_dynamics': True, 'numeric_content_stance': True,
                                     'endorse_criticize_actions': True, 'text_semantics': False,
                                     'time_decay': True},
            },
        ],
        'result_kind': 'simulation',
        'scope': {
            'platforms_per_dataset': 1, 'events_per_dataset': 1,
            'max_users': MAX_USERS, 'max_relations': MAX_RELATIONS,
            'max_steps': MAX_STEPS, 'max_request_bytes': 4 * 1024 * 1024,
            'time_unit': 'step', 'population_scope': 'imported_users',
            'membership_rule': 'one_primary_cohort_per_user',
            'opinion_range': [-1, 1], 'confidence_threshold_range': [0, 2],
            'simulated_time': {'unit': 'minute', 'step_minutes_range': [1, 1440],
                               'half_life_minutes_range': [1, 43200],
                               'origin': 'initial_publication', 'repost_resets_age': False},
        },
        'inputs': {
            'propagation': ['users.user_id', 'relations.source_user_id',
                            'relations.target_user_id', 'relations.activation_probability',
                            'publisher_ids', 'steps', 'random_seed'],
            'grouping': ['users.cohort_id', 'cohorts'],
            'stored_without_behavior_effect': ['contents', 'users.role', 'users.profile',
                                             'behavior_rules', 'event.fact_anchor', 'platform'],
            'probability_source': 'provided_by_input_not_automatically_calibrated',
        },
        'outputs': {
            'summary': '导入用户中的模拟节点激活规模，包含初始发布节点。',
            'timeseries': '第0至请求轮次的新增与累计模拟激活；step不对应真实时钟。',
            'graph': '全部导入节点及本次模拟的成功激活父边，不是现实因果链。',
            'cohorts': '按唯一主圈层统计；分母为导入人数，空圈层比例为null。',
            'opinions': '仅 ic_deffuant_demo 提供初始与最终态度、逐轮统计及接触更新日志；基础 IC 不提供。',
            'unavailable_metrics': ['real_exposure_users', 'views'],
            'unavailable_value': None,
        },
        'modeled_features': {
            'multi_publisher': True, 'content_effect': False,
            'opinion_dynamics_available': True,
            'time_decay_available': True,
            'modality_effect': False, 'heterogeneous_agent_behavior': False,
            'platform_recommendation': False, 'cross_platform': False,
            'fact_consistency_check': False, 'key_node_identification': False,
            'real_time_mapping': False, 'automatic_calibration': False,
            'real_data_backtest': False,
        },
        'limitations': [
            '仅完成输入、简化传播计算与结果接口的工程闭环，不代表课题二全部要求已满足。',
            '节点激活不等于真实曝光、阅读、播放、转发或态度认同；来源标签不会改变结果类型。',
            '当前未集成NDlib、OASIS或大模型；参数和结果尚未经过真实数据校准与独立回测。',
            '顶层 engine 和 modeled_features 描述默认基础 IC；各引擎的额外能力见 available_engines。',
            '态度引擎借鉴Deffuant的有界信任思想，采用单向同步更新；不是原始双方对称模型，不理解正文或生成反驳文本。',
            '时间步长与信息半衰期是仿真假设；指数新鲜度只降低接触机会，尚未用真实时间戳校准。',
        ],
    }
