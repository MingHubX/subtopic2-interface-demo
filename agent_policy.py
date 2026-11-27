"""Bounded local agent decisions; this module never calls an external model.

The policy receives only one agent's own retrieved observations and reflections.
The environment, rather than the policy, checks and executes proposed actions.
"""

from typing import Protocol


PUBLICATION_ACTIONS = frozenset(("endorse", "criticize", "comment"))
ACTIONS = PUBLICATION_ACTIONS | {"read", "ignore"}
ROLE_WEIGHTS = {
    "media": (1.15, 0.75, 0.10),
    "opinion_leader": (1.25, 1.20, 0.18),
    "community_organizer": (1.00, 0.90, 0.32),
    "audience": (0.75, 1.00, 0.06),
}


class AgentPolicy(Protocol):
    def decide(self, context: dict, rng) -> dict:
        """Propose an action using this agent's bounded private context."""
        ...


class RulePolicy:
    """Explicit heterogeneous rules, not a Generative Agents reproduction."""

    def decide(self, context, rng):
        plan = context["plan"]
        if plan is not None:
            due = context["step"] >= plan["scheduled_step"]
            return {
                "action": plan["action"] if due else "read",
                "source_post_id": plan["source_post_id"],
                "observation_id": plan["observation_id"],
                "evidence_memory_ids": list(plan["evidence_memory_ids"]),
                "scheduled_step": None if due else plan["scheduled_step"],
                "reason": "冷却结束，执行已记录计划。" if due else "继续阅读，保留已记录的冷却后发表计划。",
                "_planned_action": plan["action"],
                "_publication_probability": context["plan_publication_probability"],
            }

        memories = context["memories"]
        private_feedback = context.get("private_feedback", {})
        source = next((memory for memory in memories
                       if not private_feedback.get(memory["observation_id"], {}).get("not_interested")),
                      memories[0])
        evidence = [item["memory_id"] for item in memories]
        decision = {
            "action": "read", "source_post_id": source["post_id"],
            "observation_id": source["observation_id"],
            "evidence_memory_ids": evidence, "scheduled_step": None,
            "reason": "阅读并保留已接触消息。", "_publication_probability": 0.0,
        }
        if private_feedback.get(source["observation_id"], {}).get("not_interested"):
            decision["action"] = "ignore"
            decision["reason"] = "本人已对该推荐内容选择不感兴趣，本轮不再公开表达。"
            return decision
        if context["post_count"] >= context["agent_parameters"]["max_posts_per_agent"]:
            decision["reason"] = "已达到个人发表次数上限，本轮仅阅读。"
            return decision

        activity = context["profile_used"]["activity_level"]
        relevance = source["relevance"]
        alignment = max(0.0, min(1.0, 1.0 - abs(context["opinion"] - source["stance"]) / 2.0))
        reach, criticism, comment = ROLE_WEIGHTS.get(context["role"], ROLE_WEIGHTS["audience"])
        attention = (0.35 + 0.65 * activity) * (0.75 + 0.25 * relevance)
        parameters = context["opinion_parameters"]
        endorse = parameters["endorse_probability"] * alignment * reach
        criticize = parameters["criticize_probability"] * (1.0 - alignment) * criticism
        comment_weight = comment * (parameters["endorse_probability"] + parameters["criticize_probability"]) / 2.0
        reflected = context["reflections"][-1] if context["reflections"] else None
        if reflected is not None:
            decision["evidence_memory_ids"] = sorted(set(evidence) | set(reflected["evidence_memory_ids"]))
            concordance = max(0.0, 1.0 - abs(reflected["mean_stance"] - source["stance"]) / 2.0)
            endorse *= 0.7 + 0.6 * concordance
            criticize *= 1.3 - 0.6 * concordance
            comment_weight *= 1.5
        weights = [attention * item for item in (endorse, criticize, comment_weight)]
        total = sum(weights)
        if total > 1:
            weights = [item / total for item in weights]
            total = 1.0
        decision["_publication_probability"] = total
        draw = rng.random()
        chosen = None
        boundary = 0.0
        for action, weight in zip(("endorse", "criticize", "comment"), weights):
            boundary += weight
            if draw < boundary:
                chosen = action
                break
        if chosen is None:
            if draw >= total + (1.0 - total) * attention:
                decision["action"] = "ignore"
                decision["reason"] = "活跃度、结构化兴趣与本轮抽样未触发表达，本轮忽略。"
            else:
                decision["reason"] = "依据活跃度、结构化兴趣与立场接近程度，本轮仅阅读。"
            return decision

        basis = "角色、活跃度、结构化兴趣与立场接近程度"
        if reflected is not None:
            basis += "，并参考已有证据反思"
        if context["step"] < context["next_allowed_step"]:
            decision["scheduled_step"] = context["next_allowed_step"]
            decision["_planned_action"] = chosen
            decision["reason"] = "依据" + basis + "形成表达意向；冷却中，已记录到期计划。"
        else:
            decision["action"] = chosen
            decision["reason"] = "依据" + basis + "选择模拟表达行为。"
        return decision
