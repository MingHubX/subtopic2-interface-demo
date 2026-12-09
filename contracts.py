"""课题一标准化输入与课题三仿真请求的校验，仅使用 Python 标准库。"""

import math
import re
from decimal import Decimal, ROUND_CEILING

from opinion_scale import PERSONAL_SCALE
from platform_registry import WEIBO_RECOMMENDATION_MODE, platform_for_dataset

SCHEMA_VERSION = "1.0"
ENGINE = "ic_demo"
OPINION_ENGINE = "ic_deffuant_demo"
AGENT_ENGINE = "local_agent_demo"
OLLAMA_ENGINE = "ollama_agent_demo"
DEMO_API_PROVIDER = "deepseek"
API_PROVIDERS = ("openai", "deepseek", "qwen")
LLM_DEFAULTS = {
    "max_calls": 80, "timeout_seconds": 60,
    "temperature": 0.2, "max_output_tokens": 384,
}
AGENT_DEFAULTS = {
    "memory_limit": 1000,
    "retrieval_count": 5,
    "reflection_threshold": 150,
}
AGENT_PARAMETER_BOUNDS = {"memory_limit": (5, 1000), "retrieval_count": (1, 10),
                          "reflection_threshold": (1, 2**53 - 1)}
RETIRED_AGENT_PARAMETERS = ("max_posts_per_agent", "cooldown_steps", "reflection_interval")
OPINION_DEFAULTS = {
    "confidence_threshold": 0.5,
    "convergence_rate": 0.25,
    "endorse_probability": 0.6,
    "criticize_probability": 0.2,
}
TIME_DEFAULTS = {"step_minutes": 30.0, "half_life_minutes": 180.0}
LEGACY_RECOMMENDATION_MODE = "xiaohongshu_like_v1"
RECOMMENDATION_MODE = "xiaohongshu_public_v2"
XHS_RECOMMENDATION_MODES = (LEGACY_RECOMMENDATION_MODE, RECOMMENDATION_MODE)
RECOMMENDATION_MODES = (*XHS_RECOMMENDATION_MODES, WEIBO_RECOMMENDATION_MODE)
RECOMMENDATION_DEFAULTS = {
    "feed_size": 2,
    "max_impressions_per_step": 12,
    "daily_sessions_at_full_activity": 2.0,
    "exploration_rate": 0.15,
    "open_probability": 0.25,
}
MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_STEPS = 100
MAX_DURATION_MINUTES = 43200
ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,80}\Z", re.ASCII)


class ValidationError(Exception):
    def __init__(self, field, message):
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")

    def as_dict(self):
        return {"field": self.field, "message": self.message}


def _object(value, field, required=(), optional=()):
    if not isinstance(value, dict):
        raise ValidationError(field, "应为 JSON 对象")
    missing = sorted(set(required) - value.keys())
    if missing:
        raise ValidationError(f"{field}.{missing[0]}", "缺少必填字段")
    extra = set(value) - set(required) - set(optional)
    if extra:
        raise ValidationError(field, "不支持的字段：" + ", ".join(sorted(map(str, extra))))
    return value


def _text(value, field, maximum=200, empty=False):
    if not isinstance(value, str):
        raise ValidationError(field, "应为字符串")
    try:
        value.encode('utf-8')
    except UnicodeEncodeError:
        raise ValidationError(field, "包含无效的 Unicode 字符")
    if not empty and not value.strip():
        raise ValidationError(field, "不能为空")
    if len(value) > maximum:
        raise ValidationError(field, f"长度不能超过 {maximum} 个字符")
    return value


def _id(value, field):
    if not isinstance(value, str) or ID_PATTERN.fullmatch(value) is None:
        raise ValidationError(field, "仅允许 1 至 80 位英文字母、数字、下划线或连字符")
    return value


def _list(value, field, minimum=0, maximum=100):
    if not isinstance(value, list):
        raise ValidationError(field, "应为数组")
    if maximum is not None and not minimum <= len(value) <= maximum:
        raise ValidationError(field, f"数量须在 {minimum} 至 {maximum} 之间")
    if len(value) < minimum:
        raise ValidationError(field, f"数量至少为 {minimum}")
    return value


def _integer(value, field, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(field, "应为整数，不能使用布尔值")
    if not minimum <= value <= maximum:
        raise ValidationError(field, f"须在 {minimum} 至 {maximum} 之间")
    return value


def _probability(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(field, "应为 0 至 1 之间的数值，不能使用布尔值")
    if not 0 <= value <= 1 or not math.isfinite(value):
        raise ValidationError(field, "须为 0 至 1 之间的有限数值")
    return float(value)


def _bounded_number(value, field, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(field, f"应为 {minimum} 至 {maximum} 之间的数值，不能使用布尔值")
    if not minimum <= value <= maximum or not math.isfinite(value):
        raise ValidationError(field, f"须为 {minimum} 至 {maximum} 之间的有限数值")
    return float(value)


def _metadata(value, field, depth=0):
    """复制有限深度的纯 JSON 元数据，拒绝非有限数字及非 JSON 对象。"""
    if depth > 5:
        raise ValidationError(field, "元数据嵌套不能超过 5 层")
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _text(value, field, 8000, empty=True)
    if isinstance(value, (int, float)):
        if isinstance(value, int) and not -(2**63) <= value <= 2**63 - 1:
            raise ValidationError(field, "元数据整数须在 64 位有符号整数范围内")
        if not math.isfinite(value):
            raise ValidationError(field, "元数据不能包含 NaN 或 Infinity")
        # JSON has one numeric type. Browsers serialize 28.0 as 28; retain a
        # single representation so equivalent imports share one fingerprint.
        if isinstance(value, float) and value.is_integer() and -(2**63) <= value <= 2**63 - 1:
            return int(value)
        return value
    if isinstance(value, list):
        _list(value, field, maximum=100)
        return [_metadata(x, f"{field}[{i}]", depth + 1) for i, x in enumerate(value)]
    if isinstance(value, dict):
        if len(value) > 50:
            raise ValidationError(field, "元数据对象最多包含 50 个字段")
        out = {}
        for k, v in value.items():
            _text(k, field, 80)
            out[k] = _metadata(v, f"{field}.{k}", depth + 1)
        return out
    raise ValidationError(field, "应为可序列化的 JSON 元数据")


def _optional_metadata(source, target, field, keys=("metadata",)):
    for k in keys:
        if k in source:
            if not isinstance(source[k], dict):
                raise ValidationError(f"{field}.{k}", "应为 JSON 对象")
            target[k] = _metadata(source[k], f"{field}.{k}")


def validate_dataset(payload):
    """返回严格校验、保留已支持元数据的独立输入副本。"""
    required = ("schema_version", "dataset_id", "data_version", "provenance", "platform", "event", "contents", "cohorts", "users", "relations")
    _object(payload, "dataset", required, ("behavior_rules", "metadata", "evaluation_reference"))
    if payload["schema_version"] != SCHEMA_VERSION:
        raise ValidationError("dataset.schema_version", "本演示仅支持版本 1.0")
    out = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": _id(payload["dataset_id"], "dataset.dataset_id"),
        "data_version": _text(payload["data_version"], "dataset.data_version", 80),
    }
    p = _object(payload["provenance"], "dataset.provenance", ("kind", "description"), ("source", "metadata"))
    if p["kind"] not in ("synthetic", "observed", "mixed"):
        raise ValidationError("dataset.provenance.kind", "须为 synthetic、observed 或 mixed")
    out["provenance"] = {"kind": p["kind"], "description": _text(p["description"], "dataset.provenance.description", 2000)}
    if "source" in p:
        out["provenance"]["source"] = _text(p["source"], "dataset.provenance.source", 1000)
    _optional_metadata(p, out["provenance"], "dataset.provenance")
    p = _object(payload["platform"], "dataset.platform", ("platform_id", "name"), ("metadata",))
    out["platform"] = {"platform_id": _id(p["platform_id"], "dataset.platform.platform_id"), "name": _text(p["name"], "dataset.platform.name")}
    _optional_metadata(p, out["platform"], "dataset.platform")
    p = _object(payload["event"], "dataset.event", ("event_id", "title", "fact_anchor"), ("metadata",))
    out["event"] = {"event_id": _id(p["event_id"], "dataset.event.event_id"), "title": _text(p["title"], "dataset.event.title", 300), "fact_anchor": _text(p["fact_anchor"], "dataset.event.fact_anchor", 8000)}
    _optional_metadata(p, out["event"], "dataset.event")

    out["contents"] = []
    content_ids = set()
    for i, p in enumerate(_list(payload["contents"], "dataset.contents", 1, 30)):
        f = f"dataset.contents[{i}]"
        _object(p, f, ("content_id", "modality", "title", "text"), ("stance", "metadata"))
        cid = _id(p["content_id"], f + ".content_id")
        if cid in content_ids:
            raise ValidationError(f + ".content_id", "内容编号重复")
        content_ids.add(cid)
        if p["modality"] not in ("text", "image_text", "short_video"):
            raise ValidationError(f + ".modality", "须为 text、image_text 或 short_video")
        item = {"content_id": cid, "modality": p["modality"], "title": _text(p["title"], f + ".title", 300), "text": _text(p["text"], f + ".text", 20000, empty=p["modality"] != "text")}
        if "stance" in p:
            item["stance"] = _bounded_number(p["stance"], f + ".stance", -1, 1)
        _optional_metadata(p, item, f)
        out["contents"].append(item)

    out["cohorts"] = []
    cohort_ids = set()
    for i, p in enumerate(_list(payload["cohorts"], "dataset.cohorts", 1, 100)):
        f = f"dataset.cohorts[{i}]"
        _object(p, f, ("cohort_id", "name"), ("metadata",))
        cid = _id(p["cohort_id"], f + ".cohort_id")
        if cid in cohort_ids:
            raise ValidationError(f + ".cohort_id", "圈层编号重复")
        cohort_ids.add(cid)
        item = {"cohort_id": cid, "name": _text(p["name"], f + ".name")}
        _optional_metadata(p, item, f)
        out["cohorts"].append(item)

    out["users"] = []
    user_ids = set()
    for i, p in enumerate(_list(payload["users"], "dataset.users", 1, None)):
        f = f"dataset.users[{i}]"
        _object(p, f, ("user_id", "display_name", "cohort_id", "role"), ("opinion", "profile", "metadata"))
        uid = _id(p["user_id"], f + ".user_id")
        if uid in user_ids:
            raise ValidationError(f + ".user_id", "用户编号重复")
        user_ids.add(uid)
        cid = _id(p["cohort_id"], f + ".cohort_id")
        if cid not in cohort_ids:
            raise ValidationError(f + ".cohort_id", "引用的圈层不存在")
        role = _id(p["role"], f + ".role")
        item = {"user_id": uid, "display_name": _text(p["display_name"], f + ".display_name"), "cohort_id": cid, "role": role}
        if "opinion" in p:
            item["opinion"] = _bounded_number(p["opinion"], f + ".opinion", -1, 1)
        _optional_metadata(p, item, f, ("profile", "metadata"))
        profile = item.get("profile", {})
        if "opinion_neutral_point" in profile:
            field = f + ".profile.opinion_neutral_point"
            neutral_point = _bounded_number(profile["opinion_neutral_point"], field, -1, 1)
            if abs(neutral_point) == 1:
                raise ValidationError(field, "个人中立点须严格介于 -1 与 1 之间")
            profile["opinion_neutral_point"] = neutral_point
        if "opinion_parameters" in profile:
            field = f + ".profile.opinion_parameters"
            parameters = _object(profile["opinion_parameters"], field, optional=tuple(OPINION_DEFAULTS))
            profile["opinion_parameters"] = {
                name: _bounded_number(value, f"{field}.{name}", 0, 2 if name == "confidence_threshold" else 1)
                for name, value in parameters.items()
            }
        if "identity_description" in profile:
            _text(profile["identity_description"], f + ".profile.identity_description", 600)
        for name in ("psychological_traits", "initial_event_opinions"):
            if name in profile:
                for j, value in enumerate(_list(profile[name], f + ".profile." + name, 0, 5)):
                    _text(value, f + ".profile." + name + f"[{j}]", 160)
        if "initial_emotions" in profile:
            from bdi_policy import EMOTIONS
            emotions = _object(profile["initial_emotions"], f + ".profile.initial_emotions", optional=EMOTIONS)
            for name, value in emotions.items():
                _probability(value, f + ".profile.initial_emotions." + name)
        out["users"].append(item)

    out["relations"] = []
    relations = set()
    for i, p in enumerate(_list(payload["relations"], "dataset.relations", 0, None)):
        f = f"dataset.relations[{i}]"
        _object(p, f, ("source_user_id", "target_user_id", "activation_probability"), ("metadata",))
        a, b = _id(p["source_user_id"], f + ".source_user_id"), _id(p["target_user_id"], f + ".target_user_id")
        if a not in user_ids or b not in user_ids:
            raise ValidationError(f, "关系引用的用户不存在")
        if a == b:
            raise ValidationError(f, "不允许指向自身的关系")
        if (a, b) in relations:
            raise ValidationError(f, "同一方向的关系重复")
        relations.add((a, b))
        item = {"source_user_id": a, "target_user_id": b, "activation_probability": _probability(p["activation_probability"], f + ".activation_probability")}
        _optional_metadata(p, item, f)
        out["relations"].append(item)
    if "evaluation_reference" in payload:
        if out["provenance"]["kind"] == "synthetic":
            raise ValidationError(
                "dataset.evaluation_reference",
                "真实观测对照不能标记为 synthetic；请将 provenance.kind 设为 observed 或 mixed",
            )
        reference = _object(
            payload["evaluation_reference"],
            "dataset.evaluation_reference",
            ("hotness",),
            ("metadata",),
        )
        hotness = _object(
            reference["hotness"],
            "dataset.evaluation_reference.hotness",
            ("bin_minutes", "source_description", "points"),
            ("source", "metadata", "platform_id", "event_id"),
        )
        bin_minutes = _bounded_number(
            hotness["bin_minutes"],
            "dataset.evaluation_reference.hotness.bin_minutes",
            1,
            1440,
        )
        normalized_hotness = {
            "bin_minutes": bin_minutes,
            "source_description": _text(
                hotness["source_description"],
                "dataset.evaluation_reference.hotness.source_description",
                2000,
            ),
            "points": [],
        }
        if "source" in hotness:
            normalized_hotness["source"] = _text(
                hotness["source"], "dataset.evaluation_reference.hotness.source", 1000
            )
        for key, expected in (("platform_id", out["platform"]["platform_id"]),
                              ("event_id", out["event"]["event_id"])):
            field = f"dataset.evaluation_reference.hotness.{key}"
            if key in hotness or out["platform"]["platform_id"] == "weibo":
                if hotness.get(key) != expected:
                    raise ValidationError(field, "真实观测须与数据集的平台和事件一致")
                normalized_hotness[key] = expected
        available = None
        for i, point in enumerate(_list(
            hotness["points"], "dataset.evaluation_reference.hotness.points", 2, 43201
        )):
            field = f"dataset.evaluation_reference.hotness.points[{i}]"
            point = _object(point, field, ("elapsed_minutes", "original", "repost", "comment"))
            elapsed = _bounded_number(point["elapsed_minutes"], field + ".elapsed_minutes", 0, MAX_DURATION_MINUTES)
            expected = i * bin_minutes
            if not math.isclose(elapsed, expected, rel_tol=0.0, abs_tol=1e-9):
                raise ValidationError(
                    field + ".elapsed_minutes",
                    "须从0开始并按 bin_minutes 连续递增",
                )
            counts = {key: None if point[key] is None else _integer(point[key], f"{field}.{key}", 0, 2**31 - 1)
                      for key in ("original", "repost", "comment")}
            observed = {key for key, value in counts.items() if value is not None}
            if not observed or (available is not None and observed != available):
                raise ValidationError(field, "须提供至少一项观测且各时间格的已观测指标一致")
            available = observed
            normalized_hotness["points"].append({"elapsed_minutes": elapsed, **counts})
        _optional_metadata(hotness, normalized_hotness, "dataset.evaluation_reference.hotness")
        out["evaluation_reference"] = {"hotness": normalized_hotness}
        _optional_metadata(reference, out["evaluation_reference"], "dataset.evaluation_reference")
    _optional_metadata(payload, out, "dataset", ("behavior_rules", "metadata"))
    return out


def validate_simulation(payload, dataset):
    _object(payload, "simulation", ("dataset_id", "content_id", "publisher_ids"), ("platform_id", "steps", "random_seed", "engine", "scenario_name", "opinion_parameters", "stance_perception", "time_parameters", "agent_parameters", "llm_parameters", "run_until_extinct", "recommendation_parameters", "activity_parameters"))
    did = _id(payload["dataset_id"], "simulation.dataset_id")
    if did != dataset["dataset_id"]:
        raise ValidationError("simulation.dataset_id", "请求的数据集与已载入数据集不一致")
    if "platform_id" in payload and _id(payload["platform_id"], "simulation.platform_id") != dataset["platform"]["platform_id"]:
        raise ValidationError("simulation.platform_id", "所选平台与数据集的平台不一致")
    cid = _id(payload["content_id"], "simulation.content_id")
    if cid not in {x["content_id"] for x in dataset["contents"]}:
        raise ValidationError("simulation.content_id", "引用的内容不存在")
    pubs = _list(payload["publisher_ids"], "simulation.publisher_ids", 1, len(dataset["users"]))
    users = {x["user_id"] for x in dataset["users"]}
    seen = set()
    for i, uid in enumerate(pubs):
        _id(uid, f"simulation.publisher_ids[{i}]")
        if uid not in users:
            raise ValidationError(f"simulation.publisher_ids[{i}]", "引用的发布用户不存在")
        if uid in seen:
            raise ValidationError(f"simulation.publisher_ids[{i}]", "发布用户重复")
        seen.add(uid)
    engine = payload.get("engine", ENGINE)
    if engine not in (ENGINE, OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE):
        raise ValidationError("simulation.engine", "当前支持 ic_demo、ic_deffuant_demo、local_agent_demo 和外部 API Agent（历史引擎名 ollama_agent_demo）")
    platform_bundle = platform_for_dataset(dataset)
    if platform_bundle is not None and engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
        raise ValidationError(
            "simulation.engine",
            platform_bundle["name"] + "平台数据须使用绑定推荐算法支持的用户 Agent 引擎",
        )
    opinion_parameters = None
    if "stance_perception" in payload:
        if engine not in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE):
            raise ValidationError("simulation.stance_perception", "个人量尺仅适用于态度传播或用户 Agent 引擎")
        if payload["stance_perception"] != PERSONAL_SCALE:
            raise ValidationError("simulation.stance_perception", f"须为 {PERSONAL_SCALE}")
    if engine in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE):
        for i, user in enumerate(dataset["users"]):
            if "opinion" not in user:
                raise ValidationError(f"dataset.users[{i}].opinion", "态度模式要求每个用户提供明确的初始态度，范围为 -1 至 1")
        content = next(x for x in dataset["contents"] if x["content_id"] == cid)
        if "stance" not in content:
            raise ValidationError("simulation.content_id", "态度模式要求所选内容提供 stance（-1 至 1），请修改数据集后重新导入")
        parameters = _object(payload.get("opinion_parameters", {}), "simulation.opinion_parameters", optional=tuple(OPINION_DEFAULTS))
        opinion_parameters = {
            name: _bounded_number(parameters.get(name, default), f"simulation.opinion_parameters.{name}", 0, 2 if name == "confidence_threshold" else 1)
            for name, default in OPINION_DEFAULTS.items()
        }
        if engine in (AGENT_ENGINE, OLLAMA_ENGINE):
            for i, user in enumerate(dataset["users"]):
                profile = user.get("profile", {})
                field = f"dataset.users[{i}].profile"
                if "activity_level" in profile:
                    _bounded_number(profile["activity_level"], field + ".activity_level", 0, 1)
                if "interests" in profile:
                    for j, value in enumerate(_list(profile["interests"], field + ".interests", 0, 30)):
                        _text(value, f"{field}.interests[{j}]", 100)
                if dataset["platform"]["platform_id"] == "weibo" and "feed_open_tendency" in profile:
                    _probability(profile["feed_open_tendency"], field + ".feed_open_tendency")
    elif "opinion_parameters" in payload:
        raise ValidationError("simulation.opinion_parameters", "态度参数仅适用于态度传播或用户 Agent 引擎")
    natural = payload.get("run_until_extinct", False)
    if type(natural) is not bool:
        raise ValidationError("simulation.run_until_extinct", "应为布尔值")
    if "run_until_extinct" in payload and engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
        raise ValidationError("simulation.run_until_extinct", "自然结束模式仅适用于用户 Agent 引擎")
    if natural and payload.get("steps") is not None:
        raise ValidationError("simulation.steps", "自然结束模式不接受固定步数；请省略 steps 或设为 null")
    timing_parameters = None
    duration = None
    if "time_parameters" in payload or engine in (AGENT_ENGINE, OLLAMA_ENGINE):
        if engine not in (OPINION_ENGINE, AGENT_ENGINE, OLLAMA_ENGINE):
            raise ValidationError("simulation.time_parameters", "时间衰减参数仅适用于态度传播及用户 Agent 引擎")
        parameters = _object(payload.get("time_parameters", {}), "simulation.time_parameters",
                             optional=(*TIME_DEFAULTS, "duration_minutes"))
        timing_parameters = {
            name: _bounded_number(parameters.get(name, default), f"simulation.time_parameters.{name}", 1, 1440 if name == "step_minutes" else 43200)
            for name, default in TIME_DEFAULTS.items()
        }
        if "duration_minutes" in parameters:
            if engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
                raise ValidationError("simulation.time_parameters.duration_minutes", "模拟总时长仅适用于用户 Agent 引擎")
            duration = _bounded_number(parameters["duration_minutes"], "simulation.time_parameters.duration_minutes",
                                       1, MAX_DURATION_MINUTES)
            if natural:
                raise ValidationError("simulation.run_until_extinct", "按模拟总时长结束时不能同时启用自然结束模式")
            timing_parameters["duration_minutes"] = duration
    if duration is not None:
        # Decimal avoids a spurious extra round for e.g. 4.2 / 1.4.
        steps = int((Decimal(str(duration)) / Decimal(str(timing_parameters["step_minutes"]))).to_integral_value(rounding=ROUND_CEILING))
        if payload.get("steps") is not None:
            supplied_steps = _integer(payload["steps"], "simulation.steps", 1, MAX_DURATION_MINUTES)
            if supplied_steps != steps:
                raise ValidationError("simulation.steps", "应省略 steps，或与模拟总时长推导的轮数一致")
    else:
        steps = None if natural else _integer(payload.get("steps", 12), "simulation.steps", 1, MAX_STEPS)
    result = {
        "dataset_id": did,
        "content_id": cid,
        "publisher_ids": sorted(seen),
        "steps": steps,
        "engine": engine,
        "scenario_name": _text(payload.get("scenario_name", "演示发布方案"), "simulation.scenario_name", 200),
    }
    if "random_seed" in payload:
        result["random_seed"] = _integer(payload["random_seed"], "simulation.random_seed", 0, 2**32 - 1)
    if "platform_id" in payload:
        result["platform_id"] = payload["platform_id"]
    if "run_until_extinct" in payload:
        result["run_until_extinct"] = natural
    if opinion_parameters is not None:
        result["opinion_parameters"] = opinion_parameters
    if "stance_perception" in payload:
        result["stance_perception"] = payload["stance_perception"]
    if timing_parameters is not None:
        result["time_parameters"] = timing_parameters
    if "agent_parameters" in payload or engine in (AGENT_ENGINE, OLLAMA_ENGINE):
        if engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
            raise ValidationError("simulation.agent_parameters", "用户 Agent 参数仅适用于 local_agent_demo 和 ollama_agent_demo")
        parameters = _object(payload.get("agent_parameters", {}), "simulation.agent_parameters",
                             optional=(*AGENT_DEFAULTS, *RETIRED_AGENT_PARAMETERS))
        result["agent_parameters"] = {
            name: _integer(parameters.get(name, default), f"simulation.agent_parameters.{name}",
                           *AGENT_PARAMETER_BOUNDS[name])
            for name, default in AGENT_DEFAULTS.items()
        }
        if result["agent_parameters"]["retrieval_count"] > result["agent_parameters"]["memory_limit"]:
            raise ValidationError("simulation.agent_parameters.retrieval_count", "检索条数不能大于每人记忆容量")
    if "recommendation_parameters" in payload:
        if engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
            raise ValidationError("simulation.recommendation_parameters", "平台推荐仅适用于用户 Agent 引擎")
        p = _object(payload["recommendation_parameters"], "simulation.recommendation_parameters",
                    optional=("mode", *RECOMMENDATION_DEFAULTS))
        mode = p.get("mode", "off")
        if mode not in ("off", *RECOMMENDATION_MODES):
            raise ValidationError("simulation.recommendation_parameters.mode", "不支持该推荐算法，允许 off、" + "、".join(RECOMMENDATION_MODES))
        if mode in RECOMMENDATION_MODES and duration is None:
            raise ValidationError("simulation.time_parameters.duration_minutes", "平台推荐须设置模拟总时长")
        if mode == WEIBO_RECOMMENDATION_MODE and dataset["platform"]["platform_id"] != "weibo":
            raise ValidationError("simulation.recommendation_parameters.mode", "微博推荐要求微博平台数据集")
        result["recommendation_parameters"] = {
            "mode": mode,
            "feed_size": _integer(p.get("feed_size", RECOMMENDATION_DEFAULTS["feed_size"]),
                                  "simulation.recommendation_parameters.feed_size", 1, 5),
            "max_impressions_per_step": _integer(p.get("max_impressions_per_step", RECOMMENDATION_DEFAULTS["max_impressions_per_step"]),
                                                 "simulation.recommendation_parameters.max_impressions_per_step", 1, 50),
            "daily_sessions_at_full_activity": _bounded_number(
                p.get("daily_sessions_at_full_activity", RECOMMENDATION_DEFAULTS["daily_sessions_at_full_activity"]),
                "simulation.recommendation_parameters.daily_sessions_at_full_activity", 0, 24),
            "exploration_rate": _probability(p.get("exploration_rate", RECOMMENDATION_DEFAULTS["exploration_rate"]),
                                             "simulation.recommendation_parameters.exploration_rate"),
        }
        if mode != WEIBO_RECOMMENDATION_MODE or "open_probability" in p:
            open_probability = _probability(p.get("open_probability", RECOMMENDATION_DEFAULTS["open_probability"]),
                                             "simulation.recommendation_parameters.open_probability")
            if mode != WEIBO_RECOMMENDATION_MODE:
                result["recommendation_parameters"]["open_probability"] = open_probability
    if platform_bundle is not None:
        expected_mode = platform_bundle["recommendation_mode"]
        actual_mode = result.get("recommendation_parameters", {}).get("mode")
        if actual_mode != expected_mode:
            raise ValidationError(
                "simulation.recommendation_parameters.mode",
                platform_bundle["name"] + "平台固定绑定 " + expected_mode + "，不能关闭或替换为其他平台算法",
            )
    if "activity_parameters" in payload:
        from activity_model import DEFAULTS as ACTIVITY_DEFAULTS, MODE as ACTIVITY_MODE
        if engine not in (AGENT_ENGINE, OLLAMA_ENGINE):
            raise ValidationError("simulation.activity_parameters", "动态活跃仅适用于用户Agent引擎")
        a = _object(payload["activity_parameters"], "simulation.activity_parameters", optional=("mode", *ACTIVITY_DEFAULTS))
        mode = a.get("mode", "off")
        if mode not in ("off", ACTIVITY_MODE):
            raise ValidationError("simulation.activity_parameters.mode", "不支持的活跃模式")
        if mode == ACTIVITY_MODE and duration is None:
            raise ValidationError("simulation.time_parameters.duration_minutes", "动态活跃须设置有限模拟总时长")
        bounds = {"baseline_sessions_per_day": (0, 24), "excitation_strength": (0, .8),
                  "excitation_half_life_minutes": (1, 1440), "circadian_strength": (0, 1)}
        result["activity_parameters"] = {"mode": mode}
        for key, (low, high) in bounds.items():
            result["activity_parameters"][key] = _bounded_number(a.get(key, ACTIVITY_DEFAULTS[key]), "simulation.activity_parameters." + key, low, high)
        result["activity_parameters"]["start_hour"] = _integer(a.get("start_hour", ACTIVITY_DEFAULTS["start_hour"]), "simulation.activity_parameters.start_hour", 0, 23)
    if "llm_parameters" in payload or engine == OLLAMA_ENGINE:
        if engine != OLLAMA_ENGINE:
            raise ValidationError("simulation.llm_parameters", "模型 API 参数仅适用于 ollama_agent_demo（历史引擎名，现仅支持外部 API）")
        parameters = _object(payload.get("llm_parameters", {}), "simulation.llm_parameters",
                             optional=(*LLM_DEFAULTS, "provider", "model", "decision_architecture"))
        provider = parameters.get("provider")
        if provider == "ollama":
            raise ValidationError("simulation.llm_parameters.provider",
                                  "本机 Ollama 调用已移除；请使用 openai、deepseek 或 qwen 外部 API")
        if provider not in API_PROVIDERS:
            raise ValidationError("simulation.llm_parameters.provider",
                                  "provider 必填，且须为 openai、deepseek 或 qwen")
        model = parameters.get("model")
        if not isinstance(model, str) or not model.strip() or len(model) > 100 or \
                not re.fullmatch(r"[A-Za-z0-9._:/-]+", model, re.ASCII):
            raise ValidationError("simulation.llm_parameters.model",
                                  "model 必填，应为 1 至 100 位的字母、数字或 . _ : / -")
        architecture = parameters.get("decision_architecture", "direct")
        if architecture not in ("direct", "posim_bdi"):
            raise ValidationError("simulation.llm_parameters.decision_architecture", "仅支持direct或posim_bdi")
        result["llm_parameters"] = {
            "provider": provider,
            "model": model,
            "max_calls": None if parameters.get("max_calls", 80) is None else _integer(parameters.get("max_calls", 80), "simulation.llm_parameters.max_calls", 1, 500),
            "timeout_seconds": _integer(parameters.get("timeout_seconds", 60), "simulation.llm_parameters.timeout_seconds", 5, 180),
            "temperature": _bounded_number(parameters.get("temperature", 0.2), "simulation.llm_parameters.temperature", 0, 1),
            "max_output_tokens": _integer(parameters.get("max_output_tokens", 384), "simulation.llm_parameters.max_output_tokens", 128, 1024),
        }
    if engine == OLLAMA_ENGINE and "decision_architecture" in parameters:
        result["llm_parameters"]["decision_architecture"] = architecture
    return result
