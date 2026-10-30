"""机器可读的当前能力边界；不是正式课题二验收声明。"""

from contracts import ENGINE, MAX_RELATIONS, MAX_STEPS, MAX_USERS, SCHEMA_VERSION
from model import ENGINE_VERSION


def service_capabilities():
    """返回新的独立对象，供课题三在调用前确认数据与指标口径。"""
    return {
        'schema_version': SCHEMA_VERSION,
        'stage': 'interface_demo',
        'engine': ENGINE,
        'engine_version': ENGINE_VERSION,
        'result_kind': 'simulation',
        'scope': {
            'platforms_per_dataset': 1, 'events_per_dataset': 1,
            'max_users': MAX_USERS, 'max_relations': MAX_RELATIONS,
            'max_steps': MAX_STEPS, 'max_request_bytes': 4 * 1024 * 1024,
            'time_unit': 'step', 'population_scope': 'imported_users',
            'membership_rule': 'one_primary_cohort_per_user',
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
            'unavailable_metrics': ['real_exposure_users', 'views'],
            'unavailable_value': None,
        },
        'modeled_features': {
            'multi_publisher': True, 'content_effect': False,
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
        ],
    }
