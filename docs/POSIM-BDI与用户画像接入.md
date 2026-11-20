# POSIM BDI 与用户画像接入

更新于2026-11-18，适用于维护版课题二Demo，接口版本2.2.0。

## 网页怎样使用

1. 在“导入课题一数据”中加载500人示例，或选择自己的JSON文件；支持1～500人、最多10,000条有向关系，文件不超过4MiB。
2. 也可编辑当前输入JSON，修改后点击“应用输入”。用户编号、圈层和关系引用必须一致。更改已有数据时换一个dataset_id，或更新data_version；同编号、同版本但内容不同会返回409，避免覆盖旧任务依据。
3. 在“用户认知方式”选择“POSIM BDI”。新网页默认使用此模式，原有“单次决策”保留为对照。
4. 选择模型、填写本次任务密钥并启动。每次有效BDI决策通常至少3次模型调用，纠错可能增加调用；冷却待办和已到发帖上限的环境分支不额外调用模型。
5. 结果中选择用户，可查看当前认知状态、每次动机、行动及三阶段调用编号。历史任务没有BDI时不补造状态，重新加载任务会恢复原决策模式。

[三用户可导入示例](../data/sample_bdi_dataset.json) · [对应请求](../data/sample_bdi_simulation.json)

默认本机入口为 http://127.0.0.1:8765 。网页的“查看BDI画像示例JSON”对应 GET /api/v1/example-bdi-dataset。

## 更换画像的输入接口

通过 POST /api/v1/datasets 导入完整数据集，再用返回的dataset_id提交仿真。修改画像不需要修改Python代码，500仅是默认样例人数。

| 字段 | 格式 | 实际用途 |
| --- | --- | --- |
| users[].role | 合法角色编号字符串 | 模型可见的角色；本地规则另有角色系数 |
| users[].opinion | -1～1 | 初始数值态度，由环境按接触信息更新 |
| profile.activity_level | 0～1 | 活跃度，参与原规则及模型上下文 |
| profile.interests | 最多30条，每条1～100字符 | 记忆检索、兴趣匹配及模型上下文 |
| profile.identity_description | 可选，1～600字符 | BDI稳定身份描述，模型不能改写 |
| profile.psychological_traits | 可选，最多5条，每条1～160字符 | BDI稳定心理倾向，属于输入假设 |
| profile.initial_event_opinions | 可选，最多5条，每条1～160字符 | BDI初始事件观点，后续可更新 |
| profile.initial_emotions | 可选对象，各强度0～1 | BDI初始六维情绪，缺少的分量为0 |

情绪键为 happiness、sadness、anger、fear、surprise、disgust。未提供新画像字段时，以角色和兴趣初始化身份，倾向和初始观点留空，不推断真实心理。

其他profile扩展字段可以作为元数据保存，但不会自动进入决策。例如新增occupation不会产生职业行为规则；需要进入身份上下文时，应在identity_description中明确表达。年龄、地区和职业不用于自动推断立场。

## 三阶段怎样连接

- Belief：读取本人画像、历史认知和已见记忆，更新事件观点及六维情绪。身份与心理倾向固定。两次决策间先按180分钟半衰期衰减情绪，这是未校准的适配假设，与话题新鲜度独立。
- Desire：接收刚更新的信念，生成最多3项动机、强度及已见证据。
- Intention：接收信念和动机，从原有阅读、忽略、赞同转发、反驳和评论中选择行动，并引用本人已见来源。

三个阶段分别请求模型，不以单次返回三个字段代替。任一阶段连续三次输出无效时，本次决策跳过且不发表，不提交半成品认知；网络故障按原规则停止任务。各阶段共享调用预算，剩余不足3次时不启动整条链。取消后不开始后续阶段。

三阶段成功后更新本人状态。行动为阅读或忽略时，已完成的认知更新仍可保存。冷却中的表达意向由原有待办机制安排，不等于当轮已发表。

## API请求与输出

仍使用历史引擎ID ollama_agent_demo，实际调用所选外部API。在llm_parameters中增加 decision_architecture=posim_bdi；省略时保留原direct行为。BDI建议使用max_output_tokens=768，小试可设max_calls=30。

新增输出：

- agents.cognitive_architecture：认知模式。
- agents.items[].bdi_state：本人最后完成的状态；未完成任何三阶段决策时为null。
- agents.decisions[].bdi：该次信念、动机、意图、依据及阶段调用编号，包含重试。
- llm.calls[].stage、stage_output：阶段类型与已验证输出；原始请求、响应、用量和耗时也保留。
- metadata.cognitive_version：认知适配版本；BDI提示版本为yunnan-posim-bdi-1.0。

任务输入快照、最终结果和调用审计继续保存在runtime/jobs下，密钥不进入这些文件。旧任务读取方式保持兼容。

## 方法来源与验证边界

参照 [POSIM论文§3.2](https://arxiv.org/html/2603.23884v1#S3.SS2) 和 [官方源码](https://github.com/DeepCogLab/posim)，以标准库独立适配到当前来源约束和动作接口，不依赖外层POSIM工程。

已接入结构化认知及三阶段决策；另外已加入独立适配的 [Hawkes上线调度与昼夜节律](Hawkes与昼夜节律说明.md)。热搜、邻居情绪传播和整套平台没有迁入。数值态度仍由环境更新，帖子仍是模板，检索和反思仍为原规则。情绪与观点是模拟状态，不是测得的人类心理，也不构成论文级效果复现。

本轮完成230项离线测试、6项专用服务HTTP检查，以及浏览器的导入、BDI/direct切换、认知回看、历史恢复和移动端宽度检查。浏览器使用模型替身，三用户例子为BDI 6次阶段调用、direct 2次；未运行真实500人付费实验。
