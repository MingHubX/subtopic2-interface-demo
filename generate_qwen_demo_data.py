#!/usr/bin/env python3
"""Versioned 500-user timed demo and the historical 24-user fixture."""

import argparse
import json
from pathlib import Path

from contracts import LLM_DEFAULTS, OLLAMA_ENGINE, validate_dataset, validate_simulation

API_DEFAULTS = {'provider': 'deepseek', 'model': 'deepseek-flash'}
from generate_agent_demo_data import build_agent_demo
from generate_demo_data import DEFAULT_SEED


WEDDING_EVENT = {
    'event_id': 'yunnan-zhaotong-wedding-invitation-20261031',
    'title': '云南昭通“小小徐”婚礼邀约事件',
    'fact_anchor': (
        '【公开报道事实摘要】2026年10月，云南省昭通市彝良县洛旺苗族乡青年徐成红'
        '（网名“小小徐”）通过社交平台邀请网友参加10月31日婚礼，希望给婚礼增添人气；'
        '邀约引发广泛关注，多地网友前往，当地协调场地、交通和安全保障。后续出现“剧本”'
        '“炒作”等网络质疑，昭通市文旅部门11月3日回应媒体称正在核实处理；在权威结论'
        '公布前，这些质疑不得写成既定事实。仿真统一态度轴为“对婚礼公开邀约及大规模网络'
        '参与事件的总体评价”：-1为质疑或担忧，0为中性及等待核实，+1为支持或祝福；'
        '该数值不评价当事人人格、婚姻关系或地方群体。'
    ),
    'metadata': {
        'opinion_axis': {
            'negative_label': '质疑或担忧',
            'neutral_label': '中性及等待核实',
            'positive_label': '支持或祝福',
            'description': '对婚礼公开邀约及大规模网络参与事件的总体评价，不评价当事人人格或婚姻关系',
        },
        'source_checked_at': '2026-11-21',
        'sources': [
            {
                'publisher': '新华网',
                'published_at': '2026-10-29',
                'url': 'https://www.news.cn/20261029/df968a4067344e818e63300ba84cc3e4/c.html',
                'used_for': '婚礼邀约、时间、地点与公众响应',
            },
            {
                'publisher': '澎湃新闻',
                'published_at': '2026-10-31',
                'url': 'https://www.thepaper.cn/newsDetail_forward_34377129',
                'used_for': '网友赴约及当地文旅部门回应',
            },
            {
                'publisher': '扬子晚报/紫牛新闻（澎湃号转载）',
                'published_at': '2026-11-03',
                'url': 'https://www.thepaper.cn/newsDetail_forward_34395610',
                'used_for': '网络质疑仍在核实、不得作为既定事实',
            },
        ],
    },
}
WEDDING_CONTENT = {
    'content_id': 'content-001',
    'modality': 'text',
    'title': '事实梳理：云南昭通“小小徐”婚礼邀约引发关注',
    'text': (
        '【待发布·公开资料摘要】2026年10月，云南昭通彝良青年徐成红（网名“小小徐”）'
        '通过社交平台邀请网友参加10月31日婚礼，希望给婚礼增添人气。邀约引发广泛关注，'
        '多地网友前往，当地有关方面协调场地、交通和安全保障。后续网络上出现“剧本”'
        '“炒作”等质疑，昭通市文旅部门回应媒体称正在核实处理；在权威结论公布前，不应将'
        '相关质疑写成事实。讨论和转发时应尊重新人隐私，避免仿冒、围拍和借热点不当牟利。'
    ),
    'stance': 0.0,
    'metadata': {
        'synthetic': False,
        'manual_label': 'neutral_fact_summary',
        'score_source': 'manual_editorial_setting',
        'stance_assignment': '人工设为中性事实梳理；不表示已核实网络争议',
        'source_checked_at': '2026-11-21',
    },
}


def _build_full_demo(seed, population):
    dataset, request = build_agent_demo(seed, population=population)
    source_id = dataset['dataset_id']
    dataset['dataset_id'] = f'mixed-yunnan-zhaotong-wedding-qwen{population}-v1-{seed}'
    dataset['data_version'] = f'zhaotong-wedding-brief-v1-seed-{seed}'
    dataset['provenance']['kind'] = 'mixed'
    dataset['provenance']['source'] = 'public-reports-20261121-plus-synthetic-user-network'
    dataset['provenance']['description'] = (
        '云南昭通“小小徐”婚礼邀约事件的外部API传播演示：事件和待发布内容依据截至'
        f'2026-11-21的公开报道人工整理；{population}个用户、关系网络、圈层、数值态度和传播概率'
        '仍由固定规则合成，不是真实平台用户或传播日志，未经实证校准。'
    )
    dataset['provenance']['metadata'].update(
        event_source_kind='public_reports', user_network_source_kind='synthetic',
        source_checked_at='2026-11-21', empirically_calibrated=False,
    )
    dataset['platform'] = {
        'platform_id': 'synthetic-yunnan-public-discussion-network',
        'name': '云南公共事件讨论网络（合成）',
    }
    dataset['event'] = json.loads(json.dumps(WEDDING_EVENT, ensure_ascii=False))
    dataset['contents'] = [json.loads(json.dumps(WEDDING_CONTENT, ensure_ascii=False))]
    metadata = dataset['metadata']
    metadata['generator_version'] = f'qwen{population}-wedding-demo-1.0'
    metadata['qwen_population'] = {'source_dataset_id': source_id, 'users': population,
                                   'network': f'newly_generated_{population}_user_network', 'outcome_selected': False}
    metadata['runtime_feature_usage'] = (
        '外部模型 API 读取本人画像、态度、已见消息和记忆选择行为；环境管理接触、来源核验、冷却与数值态度。'
        '自然传播不设轮数、深度和模型调用总数上限，直到无新帖与待办或用户主动停止。'
    )
    metadata['agent_inputs'].update(
        role='合成角色作为外部模型行为上下文，不代表某类身份必然赞同或反对',
        activity_level='合成活跃度作为决策上下文，不额外加权接触概率',
        interests='兴趣标签用于记忆检索和外部模型决策参考',
    )
    metadata['scenario_assumptions'] = [
        '事件和待发布内容来自所列公开报道的人工摘要；网络质疑保持“待核实”状态。',
        '用户、圈层、关系、数值态度和传播概率均为合成，不是平台采样或用户调查。',
        '每个圈层均包含对本事件的正面、中性和负面数值态度；圈层标签不决定态度。',
        '圈层内连接倾向高于跨圈层连接；少量桥接者连接不同圈层，保留部分互惠关系。',
        '概率表示抽象轮次中的模拟接触机会，不是实际曝光率、阅读率或转发率。',
        f'{population}人是本次导入用户数，不代表{population}人都会实际参与传播。',
        '不设置传播层数和总轮数上限；个人发表上限和冷却仍是行为约束，手动停止保留部分结果。',
        '外部模型只选择行为和简短依据，反思与发表正文仍由程序规则生成。',
    ]
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号；角色、活跃度、兴趣和本人已见消息作为千问决策输入。'
            '地区、职业描述不单独作为态度推断依据；数据未经真实人群校准。'
        )
    dataset = validate_dataset(dataset)
    # Preserve the original dataset identity and provenance for saved imports;
    # the stopping condition belongs to this run's request, not the input data.
    request.pop('steps', None)
    request['time_parameters']['duration_minutes'] = 3 * 24 * 60.0
    request.update(dataset_id=dataset['dataset_id'], engine=OLLAMA_ENGINE,
                   run_until_extinct=False, scenario_name=f'云南昭通婚礼邀约事件外部API{population}用户传播演示',
                   llm_parameters={**LLM_DEFAULTS, **API_DEFAULTS, 'max_calls': None})
    request['agent_parameters']['max_posts_per_agent'] = 2
    return dataset, validate_simulation(request, dataset)


def build_qwen_demo(seed=DEFAULT_SEED, *, population=500):
    if type(population) is not int:
        raise ValueError('Qwen demo population must be an integer')
    if population in (500, 2000):
        return _build_full_demo(seed, population)
    if population != 24:
        raise ValueError('Qwen demo population must be 24, 500 or 2000')
    dataset, request = build_agent_demo(seed)
    original_id = dataset['dataset_id']
    source = request['publisher_ids'][0]
    neighbors = {edge['target_user_id'] for edge in dataset['relations'] if edge['source_user_id'] == source}
    role_order = {'media': 0, 'opinion_leader': 1, 'community_organizer': 2, 'audience': 3}
    selected = set()
    for cohort in sorted(dataset['cohorts'], key=lambda row: row['cohort_id']):
        members = [user for user in dataset['users'] if user['cohort_id'] == cohort['cohort_id']]
        members.sort(key=lambda user: (user['user_id'] != source, user['user_id'] not in neighbors,
                                      role_order.get(user['role'], 3), user['user_id']))
        selected.update(user['user_id'] for user in members[:4])
    dataset['users'] = [user for user in dataset['users'] if user['user_id'] in selected]
    dataset['relations'] = [edge for edge in dataset['relations']
                            if edge['source_user_id'] in selected and edge['target_user_id'] in selected]
    dataset['dataset_id'] = f'synthetic-yunnan-qwen24-v2-{seed}'
    dataset['data_version'] = f'qwen24-induced-v1-seed-{seed}'
    dataset['provenance']['description'] = (
        '云南旅游外部API小规模合成演示：从原240名虚构用户中按6个圈层各取4人，保留其诱导子图。'
        '确定性优先选择初始发布者的邻接用户和不同角色，便于检验传播；不按模型结果挑选，不是随机人口样本。'
        '全部内容、态度、关系和参数为合成假设，未经真实云南旅游数据校准。'
    )
    metadata = dataset['metadata']
    metadata['generator_version'] = 'qwen24-demo-data-1.0'
    metadata['qwen_subset'] = {'source_dataset_id': original_id, 'source_population': 240,
                               'selected_user_ids': sorted(selected), 'per_cohort': 4,
                               'selection': 'publisher_neighbors_then_role_then_id',
                               'relations': 'induced_subgraph_without_new_edges',
                               'outcome_selected': False}
    metadata['runtime_feature_usage'] = (
        '外部模型 API 读取本人角色、活跃度、兴趣、轮初态度、已见帖子、检索记忆与规则反思，选择行为。'
        '接触、冷却上限、来源核验、模板发表和Deffuant数值态度更新由程序执行。'
    )
    metadata['agent_inputs'].update(
        role='合成角色作为外部模型决策上下文，不代表特定角色必然赞同或反对',
        activity_level='合成活跃度作为决策上下文；不另行加权接触概率',
        interests='兴趣标签用于结构化记忆检索，也提供给外部模型作行为决策参考',
    )
    metadata['scenario_assumptions'] = [
        line for line in metadata['scenario_assumptions']
        if 'Agent另以角色' not in line
    ] + ['本版使用24人诱导子图控制模型调用耗时；缺失的其他216名用户不在本次任务的统计分母内。',
         '外部模型仅决定行为与简短理由；反思仍是规则摘要，帖文仍为规则模板。']
    for user in dataset['users']:
        user['profile']['description'] = (
            '云南背景的虚构账号。角色、活跃度、兴趣及个人已见消息作为外部模型决策输入；'
            '数值态度、接触和冷却由程序管理。地区和职业描述不另作为态度推断依据。'
        )
    dataset = validate_dataset(dataset)
    request.update(dataset_id=dataset['dataset_id'], engine=OLLAMA_ENGINE, steps=6,
                   scenario_name='云南旅游外部API24用户合成演示', llm_parameters={**LLM_DEFAULTS, **API_DEFAULTS})
    request['agent_parameters']['max_posts_per_agent'] = 2
    return dataset, validate_simulation(request, dataset)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument('--population', type=int, choices=[24, 500], default=500)
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).resolve().parent / 'data')
    args = parser.parse_args(argv)
    dataset, request = build_qwen_demo(args.seed, population=args.population)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prefix = 'sample_qwen' if args.population == 500 else 'sample_qwen24'
    for name, payload in [(prefix + '_dataset.json', dataset), (prefix + '_simulation.json', request)]:
        (args.output_dir / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    print(json.dumps({'dataset_id': dataset['dataset_id'], 'users': len(dataset['users']),
                      'relations': len(dataset['relations']), 'engine': request['engine']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
