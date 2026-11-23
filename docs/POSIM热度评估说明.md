# POSIM热度图与热度相关系数

## 1 已实现的口径

维护版Demo按固定时间窗统计四条序列：

- 原创 `original`：初始发布的种子帖；
- 转发 `repost`：Agent的赞同转发与反驳转发；
- 评论 `comment`：Agent发布的评论；
- 总热度 `total = original + repost + comment`。

点赞、展示、打开和仅阅读不计入总热度。这里统计的是仿真中实际形成的公开帖子，不是曝光量、观看量或真实平台热搜指数。

页面在仿真结果中显示模拟总热度、原创、转发、评论四条曲线。接口为：

```text
GET /api/v1/simulations/{job_id}/evaluation
```

完整结果的 `bundle.evaluation` 也包含同样内容。历史Agent任务读取时会按保存的帖子记录生成热度图，不需要重新运行模型。

## 2 热度相关系数

当课题一提供同一事件的真实活动时间序列后，系统将模拟总热度序列记为 `S`，真实总热度序列记为 `R`，在共同时间窗内计算Pearson相关系数：

```text
ρ = Σ(Sᵢ-S̄)(Rᵢ-R̄) / √[Σ(Sᵢ-S̄)² · Σ(Rᵢ-R̄)²]
```

接口字段为 `hotness.comparison.hotness_correlation_coefficient`，网页显示为 `Activity ρ`。同时返回 `pearson_by_series`，分别记录总热度、原创、转发和评论的系数。

- 越接近1：两条曲线的升降走势越一致；
- 越接近0：线性走势关系较弱；
- 越接近−1：走势相反；
- 没有真实对照、对齐时间窗少于2个，或至少一条曲线完全无波动：返回 `null` 和具体原因。

相关系数不衡量绝对数量误差，也不等于用户行为预测准确率、推荐准确率或因果验证。

## 3 课题一输入格式

真实对照作为数据集顶层可选字段提供：

```json
{
  "provenance": {
    "kind": "mixed",
    "description": "用户画像含合成字段，热度序列来自经授权的真实平台统计"
  },
  "evaluation_reference": {
    "hotness": {
      "bin_minutes": 30,
      "source_description": "事件发布后0至90分钟，每30分钟统计原创、转发和评论",
      "source": "课题一数据版本或内部文件编号",
      "points": [
        {"elapsed_minutes": 0, "original": 1, "repost": 0, "comment": 0},
        {"elapsed_minutes": 30, "original": 2, "repost": 8, "comment": 4},
        {"elapsed_minutes": 60, "original": 1, "repost": 13, "comment": 7},
        {"elapsed_minutes": 90, "original": 0, "repost": 6, "comment": 5}
      ]
    }
  }
}
```

约束如下：

1. `provenance.kind` 必须是 `observed` 或 `mixed`；合成数据不能声明真实对照。
2. `points` 至少2项，从 `elapsed_minutes=0` 开始，严格按 `bin_minutes` 连续递增。
3. 三类计数必须是非负整数，并使用同一统计范围、去重规则和事件起点。
4. 若没有可靠真实序列，应省略 `evaluation_reference`；网页仍显示模拟热度图，系数显示“待真实数据”。

## 4 当前边界

当前小红书500人样例没有课题一真实活动序列，因此只能验证热度统计和可视化流程，不能评价仿真与现实的吻合程度。后续接入真实数据时，除相关系数外，还应同时比较峰值时刻、总活动量和绝对误差，避免只用一个相关系数得出过度结论。
