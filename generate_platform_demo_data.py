#!/usr/bin/env python3
"""Generate selectable platform-bound datasets for the web catalog."""

import argparse
import json
import random
from pathlib import Path

from contracts import validate_dataset
from generate_demo_data import DEFAULT_SEED
from generate_qwen_demo_data import build_qwen_demo
from platform_registry import platform_config


PROFILE_VERSION = 'v3'
# Bump the dataset revision when its input changes. Keep the profile seed stable.
DATASET_VERSION = 'v4'
DEMO_POPULATION = 2000
SOURCE_PROFILE_FILE = Path(f'data/synthetic/xiaohongshu/zhaotong_wedding_{DEMO_POPULATION}.json')
BASIS_POINTS = 10_000
GENDER = {'女性': 7000, '男性': 3000}
AGE_GROUPS = {'18–24岁': 4570, '25–34岁': 3799, '35–44岁': 985, '45岁及以上': 646}
CITY_TIERS = {'二线及以上': 5200, '三线及以下': 4800}
USAGE_PURPOSES = {'获取信息': 5510, '学习新知': 4235, '购物消费': 4178}
INTEREST_TOPICS = (
    '美妆个护', '服饰穿搭', '美食', '母婴育儿', '家居家装', '运动户外',
    '宠物', '文旅娱乐', '家电数码', '玩具乐器',
)


def _apportion(population, weights):
    """Round a complete distribution by largest remainder, breaking ties in input order."""
    counts, remainders = {}, {}
    for label, weight in weights.items():
        counts[label], remainders[label] = divmod(population * weight, BASIS_POINTS)
    unallocated = population - sum(counts.values())
    for label in sorted(weights, key=remainders.__getitem__, reverse=True)[:unallocated]:
        counts[label] += 1
    return counts


def _assign_public_profiles(users, seed):
    """Populate descriptive fields independently of the scenario graph and opinions."""
    rng = random.Random(f'xiaohongshu-profile-{PROFILE_VERSION}-{seed}')
    population = len(users)
    counts = {}
    assignments = {}
    for field, weights in [('gender', GENDER), ('age_group', AGE_GROUPS), ('city_tier', CITY_TIERS)]:
        quota = _apportion(population, weights)
        slots = [label for label, count in quota.items() for _ in range(count)]
        rng.shuffle(slots)
        counts[field] = quota
        assignments[field] = slots

    purpose_members = {}
    for label, weight in USAGE_PURPOSES.items():
        quota = _apportion(population, {True: weight, False: BASIS_POINTS - weight})[True]
        purpose_members[label] = set(rng.sample(range(population), quota))
    counts['usage_purposes'] = {label: len(members) for label, members in purpose_members.items()}

    for index, user in enumerate(users):
        profile = user['profile']
        profile.update({field: slots[index] for field, slots in assignments.items()})
        profile.pop('region', None)
        profile.pop('occupation_context', None)
        profile['usage_purposes'] = [label for label, members in purpose_members.items() if index in members]
        scenario_interest = profile['interests'][0].replace('文旅服务从业', '文旅服务关注')
        profile['interests'] = [scenario_interest, *rng.sample(INTEREST_TOPICS, 2)]
        profile['description'] = '小红书场景合成账号。人口分组参考公开统计，兴趣、角色、活跃度与初始态度属于仿真设定。'
        profile['identity_description'] = (
            f"虚构小红书账号的操作者，{profile['gender']}，{profile['age_group']}，"
            f"常住城市属于{profile['city_tier']}分组。"
        )
        if profile['usage_purposes']:
            profile['identity_description'] += '使用小红书的目的包括' + '、'.join(profile['usage_purposes']) + '。'
        user['display_name'] = user['display_name'].replace('合成·滇云', '合成·', 1)

    return counts


def build_xiaohongshu_synthetic(seed=DEFAULT_SEED):
    """Build the scenario graph and sample Xiaohongshu user profiles."""
    dataset, _request = build_qwen_demo(seed, population=DEMO_POPULATION)
    platform = platform_config('xiaohongshu')
    dataset['dataset_id'] = f'synthetic-xiaohongshu-zhaotong-wedding-{DEMO_POPULATION}-{DATASET_VERSION}-{seed}'
    dataset['data_version'] = f'xiaohongshu-synthetic-profile-{DATASET_VERSION}-{DEMO_POPULATION}-seed-{seed}'
    counts = _assign_public_profiles(dataset['users'], seed)
    dataset['platform'] = {
        'platform_id': platform['platform_id'],
        'name': platform['name'],
        'metadata': {
            'profile_source': 'synthetic',
            'recommendation_mode': platform['recommendation_mode'],
            'empirically_calibrated': False,
        },
    }
    dataset['provenance']['description'] = (
        f'事件和待发布内容依据公开报道人工整理。{DEMO_POPULATION}个合成用户的性别、年龄段、城市层级和使用目的参考公开资料。'
        '关系网络、角色、活跃度、初始态度和传播概率按原场景参数生成。'
    )
    dataset['provenance'].setdefault('metadata', {}).update(
        catalog_data_kind='synthetic',
        platform_bundle='xiaohongshu',
        user_profile_source_kind='synthetic',
        recommendation_parameters_calibrated=False,
    )
    metadata = dataset['metadata']
    metadata['platform_binding'] = {
        'platform_id': platform['platform_id'],
        'recommendation_mode': platform['recommendation_mode'],
        'binding_version': 'platform-bundle-2',
    }
    metadata['public_profile_basis'] = {
        'profile_version': PROFILE_VERSION,
        'reference_document': 'docs/小红书平台画像与推流规则.md',
        'population_scope': '18岁及以上的合成小红书账号操作者',
        'target_percent': {
            field: {label: weight / 100 for label, weight in weights.items()}
            for field, weights in [('gender', GENDER), ('age_group', AGE_GROUPS),
                                   ('city_tier', CITY_TIERS), ('usage_purposes', USAGE_PURPOSES)]
        },
        'counts': counts,
        'sources': {
            'gender': '70%为情景值，参考2025年上半年平台女性67%+与千瓜达人活跃粉丝样本女性74.08%。',
            'age_group': '千瓜2026年1月1日至3月20日达人活跃粉丝样本的成年年龄分组。',
            'city_tier': '2026年11月小红书商业生态大会相关报道披露二线及以上52%。',
            'usage_purposes': '艾媒2025年用户调查中的三项可重叠比例。',
            'interests': '千瓜报告涉及的内容主题。每人选两项，主题的真实占比未知。',
        },
        'assumptions': [
            '各人口分组按配额独立打乱，使用目的按多选项独立抽样，均缺少联合分布依据。',
            '具体省市和职业缺少可用分布，画像省略相应字段。',
            '人口分组用作描述和BDI身份背景，兴趣标签进入既有推荐与记忆计算。',
        ],
    }
    metadata['scenario_assumptions'].append('合成画像的人口分组与使用目的参考公开资料，关系和行为参数沿用原场景设定。')
    metadata['agent_inputs']['region_and_occupation'] = '具体省市和职业资料缺失，合成画像省略相应字段。'
    metadata['agent_inputs']['identity_description'] = '人口分组与使用目的作为BDI身份背景。'
    return validate_dataset(dataset)


def main(argv=None):
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
    parser.add_argument(
        '--output',
        type=Path,
        default=root / SOURCE_PROFILE_FILE,
    )
    args = parser.parse_args(argv)
    dataset = build_xiaohongshu_synthetic(args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(dataset, ensure_ascii=False, indent=2, allow_nan=False) + '\n',
        encoding='utf-8',
    )
    print(json.dumps({
        'path': str(args.output),
        'dataset_id': dataset['dataset_id'],
        'platform_id': dataset['platform']['platform_id'],
        'users': len(dataset['users']),
        'relations': len(dataset['relations']),
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
