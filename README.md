# 课题二输入输出接口演示

这是用于两人共同开发的 GitHub 协作目录，Python服务需要Python 3.10+标准库。网页和 HTTP 接口提交的新仿真统一使用 DeepSeek API，每次提交须提供密钥。开始共同开发前请阅读 [GitHub 协作入门](docs/GitHub协作入门.md) 和 [修改约定](CONTRIBUTING.md)；上传范围见 [上传文件说明](docs/上传文件说明.md)。

网页新任务使用 **Hawkes＋昼夜节律**。在“用户何时参与”可设置基础上线率、帖子激励和模拟开始时刻，结果会显示逐轮上线记录。调用外部模型的网页任务使用 **POSIM BDI**。结果中的 POSIM 热度曲线按固定时间窗统计模拟原创、转发、评论和总活动量。[活跃调度说明](docs/Hawkes与昼夜节律说明.md) · [BDI与用户画像接入](docs/POSIM-BDI与用户画像接入.md)

了解 Demo 的技术、参考论文、数据来源和运行方法，请阅读 [简易手册](docs/简易手册.md)。新增推荐模式的机制与边界见 [小红书式推荐机制说明](docs/小红书式推荐机制说明.md)。

接手开发或联调时，可以从 [Agent 交接文档](AGENT_HANDOFF.md) 查找当前状态、代码入口与验证方法。

课题一提供标准数据，课题三提交发布方案并通过接口取得仿真结果。当前网页默认演示**云南昭通“小小徐”婚礼邀约事件**。事件与待发布正文依据截至 2026-11-21 的公开报道整理，2,000 个仿真用户的人口属性分布参考公开资料。关系、初始态度和传播概率由仿真规则设定。[事件数据说明](docs/云南昭通婚礼事件演示数据说明.md)

网页的“仿真平台”提供小红书和微博。选择平台后，只列出该平台的数据集和历史任务，并自动绑定对应推荐算法。小红书绑定 `xiaohongshu_public_v2`，微博绑定 `weibo_public_v1`。数据目录为 `data/synthetic/<platform_id>/`、`data/real/<platform_id>/` 和 `data/local/<platform_id>/`。已导入的平台数据按 `runtime/datasets/<platform_id>/<dataset_id>.json` 保存，每个任务保存独立的输入快照和结果。历史数据仍可按原任务链接读取。

网页把参考公开报道、调研统计或平台观测的数据标为“真实数据”（来源声明为 `observed` 或 `mixed`）。完全基于虚构设定生成的数据标为“合成数据”（`synthetic`）。导入后的数据说明列出原文、画像、关系和观测曲线各自的来源。

### 微博仿真

选择 **微博** 后，可载入课题一采集的微博原帖，用 55,100 名合成用户及其关注网络运行仿真。用户画像和关注关系由仿真程序生成。[微博画像来源表](data/synthetic/weibo/weibo_profile_sources.csv)

微博信息流按关系强度、话题兴趣、近 6 小时的模拟互动和帖子时效打分。每轮展示配额优先用于高分匹配。展示后，各用户的 Agent 根据本人画像和帖子预览决定点开或划过。DeepSeek Agent 每位用户每步合并一次调用，对本步各条预览作决定，计入已有的模型调用预算。结果的展示记录保留点开决策及依据，微博点开的概率字段为 `null`。关系分享按话题年龄衰减。POSIM BDI 将本步成功分享接触和推荐点开合为一个感知批次，再执行信念、动机和意图三阶段。权重为演示参数。[微博个性化推送算法备案](https://beian.cac.gov.cn/api/static/fileUpload/principalOrithm/additional/user_a5771f31-adbf-45e2-babf-855f4801a7e7_495cb7ba-bc35-413f-8d10-2f58d7784a20.pdf#page=1) · [微博年报中的信息流说明](https://static.cninfo.com.cn/finalpage/2022-03-11/1212542327.PDF#page=119)

微博列表中的昭通婚礼样本来自本地观测包。在另一台电脑上安装本地观测包后，运行以下命令生成该样本。原帖和评论按 10 分钟汇总，曲线用于比较同平台同事件的结果。观测时间以第一条样本原帖所在时间格为起点，转发时间和总热度相关系数均为空。

```sh
python3 generate_weibo_demo_data.py --observed-directory data/local/weibo/zhaotong_wedding_authenticated_20261202
```

小红书的公开用户数据、推荐推流依据以及它们与当前仿真模型的对应关系，见 [小红书平台画像与推流规则](docs/小红书平台画像与推流规则.md)。

新仿真使用 DeepSeek API，接口沿用引擎 ID `ollama_agent_demo`，提交时须提供 `X-Model-Api-Key`。小红书平台固定启用 `xiaohongshu_public_v2`（API Agent 引擎版本 `ollama-agent-demo-2.4-api-xhs-feedback`）：依据官方备案和小红书团队论文实现多路召回、个性化排序、长序列多样性、冷启动、兴趣发现、分数驱动打开及合成私人反馈闭环；保留原关系分享，并额外增加信息流推荐。网页不再提供关闭或替换平台算法的自由组合；`xiaohongshu_like_v1` 仅供旧请求和历史结果兼容。线上私有模型与真实权重未公开，观看、点赞、收藏和不感兴趣概率也尚未用课题一日志校准。[推荐机制与来源](docs/小红书式推荐机制说明.md)

微博的 DeepSeek 直接决策任务会在每个仿真步内并发请求不同 Agent 的判断，最多同时进行 16 次请求；同一用户的多条接触按顺序逐条判断，以便前一条决策先更新其计划和发表状态。POSIM BDI只接入认知与调用机制：同一步先并发处理各活跃用户的Belief，再并发Desire，最后并发Intention，每阶段最多16个请求；不替换现有传播环境、推荐算法和结果结构。仿真在下一步处理新帖。运行进度和结果记录所用的并发上限。

信息仍随首发时间衰减：默认每步30分钟、信息半衰期3小时，首发3小时后新鲜度50%，6小时后25%。关系分享按该比例降低接触概率；小红书推荐信息流按话题年龄降低打开概率，微博推荐按被展示帖子的年龄降低打开概率，两条通路并行。转发、反驳和评论均不重置话题年龄。时间尺度是未经真实平台日志校准的演示假设。[用户 Agent 模型说明](docs/用户Agent模型说明.md)介绍既有规则与路径证据；[外部 API 接入说明](docs/外部API-Agent接入说明.md)介绍实际模型调用；[时间衰减说明](docs/时间衰减论文与实现说明.md)说明论文与当前半衰期的区别。

## 直接体验（macOS）

1. 双击本文件夹里的 **一键启动.command**，启动本机服务并打开网页。
2. 在“仿真平台”选择小红书，在“课题一数据”选择合成样例，设置“仿真人数”，再点击 **加载所选数据**。默认使用样例中的全部用户，选择较小规模时按圈层抽取用户并保留入选用户之间的关系。确认 DeepSeek 模型名并填写 API 密钥。样例包含 2,000 个合成账号、20,252 条有向关系、6 个圈层和 1 条待发布内容。实际参与人数由仿真结果决定。
3. 选择内容、发布者及个人行为参数，在“时间与信息衰减”中选择 3、6 或 12 小时，或用小时或分钟自定义信息半衰期。设置模拟总时长后点击开始仿真。小红书平台自动绑定“保留关系分享＋增加推荐”的实验算法，页面不能换成其他平台算法；默认模拟3天，每步30分钟、半衰期3小时，即使没有新帖也继续推进至设定时间。两个 Agent 引擎允许同一用户在相邻步发表，每人每步最多发表一条，任务内发表总次数不限。每人默认保留最近 1000 条接触记忆、检索 5 条，新接触的重要性累计超过 150 分后生成规则反思。当前页面不设模型调用总数预算。页面持续显示进度、模型调用次数和当前用户。
4. 查看推荐模式的模拟展示、打开、完播、点赞、收藏、不感兴趣和Agent评论／转发漏斗，以及信息新鲜度、完整帖子路径与个人反馈主题；传播过程回放按 1 分钟、3 分钟、5 分钟……72 小时的固定时间节点展示用户首次参与和连接（更长的任务按天延伸），包含首发及结束时刻，可播放、暂停或拖动时间轴。原有两张节点图继续保留。可随时点击 **停止仿真**；当前模型调用结束后不再发起后续调用，保留已生成路径和完整当轮态度更新，并显示“部分结果”。在“历史运行”中选中已结束的任务后，可点击“删除记录”，在提示框中确认；成功后页面会提示并刷新列表。
5. 改选其他发布用户，可在相同模型设定下再跑一遍。随机种子控制上线、探索和打开等抽样；大模型重新推理可能不同，应同时保存实际请求和响应，不能以单次结果判断真实效果排序。

页面保留单一用户 Agent 态度传播模式。当前默认数值轴表示“对婚礼公开邀约及大规模网络参与事件的总体评价”：−1为质疑或担忧、0为中性及等待核实、+1为支持或祝福，不评价当事人人格或婚姻关系。赞同／反驳针对所接触的消息。输入与公式见[态度模型说明](docs/态度模型说明.md)，当前事件来源和数据边界见[云南昭通婚礼事件演示数据说明](docs/云南昭通婚礼事件演示数据说明.md)。

网页支持按讨论圈层筛选、搜索并勾选多个初始发布用户。曲线和传播图保持可读尺寸，较大图形在各自区域内滚动。修改输入后须重新应用。

“用户首次参与概览”和“完整帖子传播路径”均支持全屏查看、适应窗口和缩放。全屏工具栏可选择“全部／仅分享／仅推荐／分享且推荐”，默认全部；“分享且推荐”是用户交集：只保留全部实际接触记录中同时收到过分享和推荐的用户。筛选只作用于当前全屏图，关闭后页面内嵌图恢复全部。仅分享/仅推荐只匹配对应渠道，历史 `relation` 仅在全部中显示；没有可见连线的普通节点隐藏，初始发布节点保留。“分享且推荐”在概览中保留这些用户的首次参与连线及其直接来源节点；在帖子路径中保留被这些用户接收过的帖子、直接父帖和初始帖。导出 PDF 时使用当前筛选结果，并在 PDF 中标注筛选渠道。历史结果没有渠道字段时，仅分享/仅推荐/分享且推荐会提示没有对应连线或用户，选择“全部”查看原图。鼠标悬停或键盘聚焦节点可查看人员信息，帖子节点同时显示帖子编号、行为、来源和时间；点击帖子会保留详情并切换到作者的独立记录。信息取自该次任务的输入画像和保存结果。全屏可通过退出按钮或 Esc 返回，查看和缩放不会重新运行仿真。

两张图均可点击标题旁的 **导出 PDF**，在新打开的完整图页面中，通过浏览器打印窗口选择 **另存为 PDF**。导出保留标题、任务编号、结果说明和圈层图例，包含整张图，不受当前滚动位置和图内缩放影响；画幅随图形调整，超大图会等比缩小。鼠标悬停显示的详细信息不包含在 PDF 中。导出在本机完成，不重新运行仿真，也不需要模型在线。

全屏图内支持 Mac 触控板双指捏合及 Ctrl＋鼠标滚轮缩放（2.5%–400%），缩放以光标附近的位置为中心；达到图的滚动边界时，位置会受边界限制。普通双指滑动或滚轮用于在图内平移，工具栏仍可直接调整缩放、适应窗口或恢复原始大小。

默认地址为 `http://127.0.0.1:8765`。如果端口被其他程序使用，启动器会选择空闲端口，并显示实际地址。再次双击会复用本目录已有服务。双击 **停止服务.command** 可停止；已完成任务和导入数据仍保留。

如果双击提示没有执行权限，可在终端运行 `zsh 一键启动.command`，或运行 `python3 launcher.py start`。Linux 使用 `python3 launcher.py start` 启动、`python3 launcher.py stop` 停止。

Windows 安装 Python 3.10+ 后，可双击 `启动服务.bat`，或在项目目录运行：

```powershell
py -3 server.py --port 8765
```

若没有 `py` 命令，改用 `python server.py --port 8765`。保留运行窗口，在浏览器打开 `http://127.0.0.1:8765`，按 Ctrl+C 停止。Windows 不使用依赖 Unix 文件锁的 `launcher.py`；该入口尚未在 Windows 电脑实测。端口被占用时，将 `8765` 改为另一个空闲端口，并相应修改浏览器地址及客户端的 `--base-url`。

该服务只监听本机回环地址，用于本机联调。上传 GitHub 后，每位协作者各自在自己的电脑运行；课题三运行在其他电脑且需要访问同一个服务时，还需要单独部署并确定访问方式。

课题一/三的详细接入说明见 [数据接入](docs/handoff/课题一数据接入与使用说明.md) 和 [服务调用](docs/handoff/课题三仿真服务调用说明.md)。

## 微博日常行为仿真复核

可用 Node.js 18+ 在命令行复核原有的 24 小时仿真及校准报告。[微博日均数据来源](https://www3.xinhuanet.com/tech/20251018/2a5ba3e3daf54dc6975e86d8587e8730/c.html)

```sh
node web/app.js 20261203
node --test tests/test_weibo_daily_baseline.cjs
```

## 课题一采集的微博原帖

选择**微博**后，数据输入区会显示**课题一采集的微博原帖**。按标题、话题标签、原帖链接或编号搜索，选中后点击**载入原帖**。页面预填对应圈层的模拟首发者、发帖时刻和模拟时长。填写 DeepSeek API 密钥后可运行。也可直接打开[微博原帖库](http://127.0.0.1:8765/?platform=weibo&release_plans=1)。

交付包共收录 2,511 条微博原帖。每条原帖可作为独立的首发内容，共用现有 55,100 名合成用户及其关系网。原帖正文、来源和互动快照随方案保存，初始内容立场统一设为 0。观测窗在 1 分钟至 30 天时使用原时长，超出范围的方案预填 3 天。

在仓库目录运行下列命令可重新生成方案库。

```sh
python3 weibo_release_plans.py --archive '../../课题二交付_v1.zip'
```

课题三可用 `GET /api/v1/platforms/weibo/release-plans` 读原帖列表。对单帖路径 `/api/v1/platforms/weibo/release-plans/{content_id}` 发 GET 可读完整仿真输入，发 POST 并传空 JSON 对象可直接导入并取得回执。导入后的 `metadata.release_plan` 可用于准备 DeepSeek 仿真请求。

## 微博历史帖批量回测

在仓库目录运行下列命令。回测读取本地交付包和现有 5,000 人合成人群，使用本地规则 Agent。每帖以自己的快照时点为止，同微博原帖累计值比较直接作用于模拟首发帖的点赞、转发和评论。

```sh
python3 weibo_backtest.py \
  --archive '../../课题二交付_v1.zip' \
  --population data/local/weibo/weibo-delivery-v1-local-pilot-v3.json \
  --output runtime/weibo-backtest/delivery-v1-baseline
```

默认使用发布后 1 至不足 7 天的快照，每帖运行 3 次。旧试跑帖单列，其余帖按发帖日留出最近一批。首评时差只使用采集条数与快照相符、且时间在观察窗内的评论。重复执行同一命令可从已保存的检查点继续。

结果包含逐帖汇总 `posts.csv`、逐次仿真 `runs.csv` 和各组误差 `summary.json`，均写入指定目录。

## 课题一提供什么

平台选择使用 `data/synthetic/xiaohongshu/zhaotong_wedding_2000.json` 作为小红书 2,000 人合成画像模板；课题一真实小红书数据放入 `data/real/xiaohongshu/`。原兼容样例仍保留在 `data/` 根目录，以 `docs/input.schema.json` 为机器可读结构。导入接口为 `POST /api/v1/datasets`，上传内容就是该JSON对象，不需要套额外字段。

昭通婚礼的[本地微博观测样本](data/local/weibo/zhaotong_wedding_authenticated_20261202/README.md)包含 6 条个人博主原帖、543 条可见顶层评论，以及逐帖覆盖情况、10 分钟和日度热度曲线。该目录供本地微博数据分析使用。原统计窗为北京时间 2026 年 10 月 25 日至 11 月 8 日，包含 529 条评论。

| 字段 | 内容 | 当前用途 |
| --- | --- | --- |
| `schema_version` | 数据格式版本，目前为 `1.0` | 校验接口格式 |
| `dataset_id` / `data_version` | 数据集编号与数据版本 | 追溯输入与输出 |
| `provenance` | 来源类型、来源说明，可选来源名称 | 区分合成、观测及混合数据 |
| `platform` | 单个平台的编号和名称 | 绑定该平台的数据目录与唯一推荐算法；小红书使用 `platform_id=xiaohongshu` |
| `event` | 事件编号、标题和事实锚点 | 保留事件事实；本版不生成或改写新闻 |
| `contents` | 适配后内容、模态标签及 `stance` | 本版所选内容必须有数值立场；推荐实验版使用标题、正文与可选人工主题标签，尚不理解图片像素 |
| `cohorts` | 圈层编号、名称 | 给圈层统计提供定义 |
| `users` | 用户编号、名称、主圈层、角色及 `opinion`，画像可选 | 每个用户必须有初始态度；Agent行为使用角色、profile.activity_level和profile.interests，其他背景字段不另加权 |
| `relations` | 有向影响关系及概率 | 旧关系传播使用模拟接触概率；推荐实验版将已有关系作为排序信号，不能把它自动视为关注关系 |
| `evaluation_reference` | 可选的真实原创、转发、评论时间序列 | 与仿真热度曲线对齐并计算 Pearson 热度相关系数；合成数据不能冒充真实对照 |
| `behavior_rules` / `metadata` | 可选规则和补充信息 | 预留元数据，当前不改变激活过程 |

`source_user_id -> target_user_id` 表示前者可影响后者，并非“前者关注后者”。如果数据是关注关系，需要先确认传播方向，再转换。输入概率是演示参数，真实概率仍需估计；缺失时不能凭空补成真实观测。

一个用户在本版中归入一个主圈层。圈层可能来自画像标注或网络社区划分，需要在来源说明中写清。数据集导入接口接受完整的用户数组和关系数组。文件大小由运行环境的可用资源决定。内容上限为 30 条，圈层上限为 100 个。仿真提交等控制请求的正文上限为 16 MiB。

导入会检查编号重复、缺失引用、自环、重复边、概率范围、整数类型等。错误返回中文说明及字段位置。相同 `dataset_id` 与相同内容可以重复导入；相同编号对应不同内容会返回409。修改数据时请使用新的 `dataset_id` 并更新 `data_version`，避免历史结果的来源被覆盖。每次任务另存完整输入快照和内容哈希。

数据格式不匹配时，后续增加“原始数据到本JSON”的适配器，保持课题三接口不变。

## 课题三调用什么

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/v1/platforms` | 读取已注册平台、固定推荐算法以及合成／真实数据目录中的可选数据集 |
| `GET /api/v1/platforms/{platform_id}/datasets/{dataset_id}` | 读取一个与平台绑定的可选数据集 |
| `GET /api/v1/capabilities` | 调用前确认模型能力、计算字段、指标口径与未实现功能 |
| `GET /api/v1/simulations?platform_id=weibo` | 按平台列出历史任务。省略平台可查看所有历史任务 |
| `GET /api/v1/datasets/{dataset_id}?platform_id=weibo` | 读取该平台已导入的数据集 |
| `POST /api/v1/simulations` | 提交方案，返回任务编号，HTTP 202。跨平台同编号时须提供 `platform_id` |
| `GET /api/v1/simulations/{job_id}` | 查询状态、进度、输入参数及完成摘要 |
| `DELETE /api/v1/simulations/{job_id}` | 删除指定的已完成、已停止或失败任务及其保存结果；运行中的任务返回409 |
| `GET /api/v1/simulations/{job_id}/dataset` | 读取该次任务的输入快照，供历史结果查看使用 |
| `GET /api/v1/simulations/{job_id}/timeseries` | 逐步新增与累计节点激活曲线 |
| `GET /api/v1/simulations/{job_id}/graph` | 节点及本次成功激活边 |
| `GET /api/v1/simulations/{job_id}/cohorts` | 各圈层人数、激活人数、激活比例 |
| `GET /api/v1/simulations/{job_id}/opinions` | 态度引擎的用户态度、逐轮统计和更新记录 |
| `GET /api/v1/simulations/{job_id}/agents` | 用户记忆、规则反思与行为记录 |
| `GET /api/v1/simulations/{job_id}/propagation` | 完整帖子、接触证据和传播路径 |
| `GET /api/v1/simulations/{job_id}/evaluation` | POSIM口径热度曲线；有真实对照时返回热度相关系数 |
| `GET /api/v1/simulations/{job_id}/llm` | 实际模型请求／响应、耗时及token统计 |
| `POST /api/v1/simulations/{job_id}/cancel` | 请求停止Agent任务，JSON正文为{}，当前调用结束后保留部分结果 |
| `GET /api/v1/simulations/{job_id}/bundle` | 下载包含参数和元数据的完整结果 |

`data/sample_qwen_dataset.json` 是混合来源输入：事件摘要和待发布正文来自公开报道，用户、网络、态度和概率仍为合成；`data/sample_qwen_simulation.json` 是原关系传播的兼容请求，省略 `recommendation_parameters`，仍使用 `engine=ollama_agent_demo`、`run_until_extinct=false`、`time_parameters.duration_minutes=4320`（3天）和 `llm_parameters` 显式包含 `provider`/`model`，`max_calls=null`。网页新方案会显式提交 `"recommendation_parameters":{"mode":"xiaohongshu_public_v2"}`。只有两个Agent引擎的按总时长结束任务可使用推荐；旧API请求不自动切换。半衰期通过 `half_life_minutes` 独立设置。两个Agent引擎支持1至43200分钟的总时长；提交时可省略 `steps`，服务派生 `ceil(duration_minutes/step_minutes)`，默认为144轮。显式提供 `steps` 时必须与派生值一致。最后不足整轮时精确截止到设定分钟数，无新传播的时段记录零新增，不为填满时间制造新事件。

旧固定窗口API仍支持1至100步；旧自然模式仍可用 `run_until_extinct=true`、省略steps或传null，但不能同时提供duration_minutes。模型每次请求超时与输出长度仍受控；输出错误会纠正或明确跳过该次决策，连接／模型／超时／有限预算错误仍明确失败；null调用预算表示不设总数。数据生成及旧自然模式说明见[500用户自然传播说明](docs/500用户自然传播说明.md)。

任务状态为 `queued`、`running`、`cancelling`、`completed`、`cancelled`、`failed`。completed可读完整结果，cancelled可读带标记的部分结果；其他未完成状态读结果返回409，不存在任务返回404。若运行中服务被意外终止，重启后该任务标为失败，可重新提交；已经完成的结果仍可查询。

只要本机演示服务保持运行，关闭或刷新网页不会停止后台仿真。重新打开原任务链接或刷新当前平台页面，可自动恢复排队、运行中或正在停止的任务。恢复使用原输入和参数，包括该次任务的推荐模式，不会重新提交或重跑仿真。微博页面入口为 `http://127.0.0.1:8765/?platform=weibo`。

“历史运行”列表中的活跃任务可点击“查看进度”，已结束任务可点击“查看结果”；手动停止的任务显示为部分结果，失败任务显示错误说明。查看已结束结果只读取保存记录，不要求模型在线。当前监控的任务需先完成或停止，再切换历史结果。删除时须在确认框再次确认；服务仅移除所选任务的保存记录，不删除已导入的数据集或其他任务。删除后原任务链接失效；已下载到本机的JSON文件不受影响。

也可直接打开 `http://127.0.0.1:8765/?job={job_id}`，将 `{job_id}` 替换为32位任务编号。地址中指定的任务优先：未结束时恢复进度，已结束时显示对应结果，不会自动切换到其他活跃任务。提交成功后地址立即带上任务编号，可复制保存。下载仍对应所查看的任务；输入使用 `/api/v1/simulations/{job_id}/dataset`，即使当前导入数据有变化，也按该次保存的快照展示。

无需网页的课题三调用示例：

```sh
DEMO_MODEL_API_KEY=<所选服务商的密钥> python3 client_example.py --base-url http://127.0.0.1:8765
```

客户端默认导入500人、模拟3天的时长方案，`--timeout 0`（默认）一直等待；正数timeout仅停止客户端等待，不截断后台传播。Ctrl+C会提交任务停止请求。每次输出按job_id分目录保存，包含模型实际请求、响应与来源证据。

机器可读接口说明为 `docs/openapi.json`，也可通过服务的 `/api/v1/openapi.json` 读取。详细字段说明见 `docs/接口说明.md`。

## 结果怎样解释

旧关系模式中，每条新帖在下一轮沿作者的有向关系尝试模拟接触。小红书式推荐实验版则从已发表帖子中选择候选，按兴趣、已有关系、新近度、先前互动和作者多样性排序，再记录模拟展示；展示后的打开概率受从首发计时的半衰期衰减，成功打开才进入接触账本。用户只根据自己的画像、已接触消息及检索记忆作出行为决策，可阅读、忽略、赞同传播、反驳或评论。每条非种子帖都引用该作者实际收到的来源帖子和接触记录，环境核验后写入完整路径。用户可以多次发表；首次参与的父边另存作人数概览。

第0步包含种子。时长模式的 `requested_steps` 是按总时长派生的轮数；正常完成的 `finished_reason=horizon_reached`、`metadata.stopping_reason=time_horizon_reached`，实际分钟精确等于请求时长。旧自然模式的 `requested_steps` 与进度总步数仍为null，按实际结束轮次统计。手动停止时状态为cancelled，完整结果仍可读取，metadata.partial_result=true；取消前尚未开始计算时可以只有第0步一个点。

Agent把过程分为模拟接触、记忆检索与行为决策、同步态度更新。已参与用户仍可接触、改变态度并在上限内再次发表。同轮态度更新仅执行一次；规则反思是已有消息的证据摘要，不会再额外修改数值态度。图中的首次参与用户数与完整帖子数应分别统计。

**节点激活、推荐展示、打开、观看、点赞、收藏、不感兴趣和赞同／反驳行为均为模拟代理，不是实际曝光、阅读、转发、播放或完播。** 推荐模式的 `propagation.impressions` 记录模拟展示，`propagation.feedback_events` 记录合成私人反馈，`observations` 只记录打开后的模拟接触；三者可用 `impression_id` 和 `feedback_event_id` 关联。真实曝光和播放字段仍为 `null`，不能补成0。圈层激活率以导入用户为分母；空圈层比例为 `null`，显示为“—”。页面将轮次按设定时长换算为仿真分钟／小时，不能据此解释为真实时间预测，也不同于程序计算耗时。

新鲜度为 `2**(-elapsed_minutes/half_life_minutes)`，种子在第0步首发；第k步通常使用 `k*step_minutes` 的话题年龄，时长模式的最后短步使用设定的终点。转发和反驳不会重置年龄。旧关系模式把新鲜度乘在关系接触概率上；小红书推荐把它乘在展示后的基础打开概率上，微博推荐使用同一公式按被展示帖子的年龄计算打开衰减。接触成功后仍使用原有态度更新与传播规则，不让用户态度随时间自动归零。历史 `ic_deffuant_demo` 请求完全省略 `time_parameters` 时保持旧的抽象轮次行为；两个Agent引擎始终补齐仿真时钟，只有这两个引擎接受duration_minutes。

即使输入标为真实观测数据，输出仍是 `result_kind=simulation`。外部模型 API 读取本人已见帖子文本和结构化画像作行为判断，其解释未经真实人群校准；程序不执行事实核验，不根据地区或职业推断态度。角色、活跃度与兴趣提供给模型，α/β为提示偏好（两者都为0时禁止表达），ε/μ仍控制程序数值态度更新。发表文字继续使用模板，不是外部模型生成的自由评论。

后续仍需实证校准推荐和行为参数并验证文本决策，再按数据条件扩展大模型评论正文与反思、真实平台曝光数据接入及回测。本版不包含策略寻优、跨平台仿真或自动校准。推荐实验版尚未处理图像像素，也不能据此声称复现小红书线上排序公式。

对照任务书的逐项核对见 [课题二要求核对](docs/课题二要求核对.md)。当前只能说明输入输出工程原型可联调，尚不满足课题二全部研究与验证要求。

## 文件与验证

| 路径 | 用途 |
| --- | --- |
| `data/` | 当前Agent合成输入与请求，以及旧态度／基础IC回归样例 |
| `generate_demo_data.py` | 用固定种子重建态度传播输入、请求和审计报告 |
| `contracts.py` | 数据与方案校验 |
| `model.py` | 引擎入口、基础 IC 与结果统计 |
| `opinion_model.py` | 历史态度引擎，有界信任更新与立场相关传播 |
| `agent_model.py` / `agent_policy.py` | 用户独立记忆、规则策略与有证据的帖子路径 |
| `xhs_recommendation.py` / `xhs_recommendation_v2.py` | 历史兼容分派及公开机制近似的召回、排序、重排与反馈再排序 |
| `xhs_feedback.py` | 合成观看、完播、点赞、收藏和不感兴趣规则；参数待课题一日志校准 |
| `generate_agent_demo_data.py` | 保留240人规则Agent样例 |
| `generate_qwen_demo_data.py` | 默认重新生成500人网络；population=24保留历史小样例生成路径 |
| `api_policy.py` | 外部模型 API 结构化决策、超时预算及实际调用审计 |
| `server.py` | 输入、异步任务、持久化和输出接口 |
| `web/` | 演示网页 |
| `docs/` | 数据结构、接口说明、OpenAPI |
| `client_example.py` | 课题三无网页调用示例 |
| `runtime/jobs/{job_id}/` | 每次任务的输入快照、参数、状态和完整结果 |
| `output/` | 调用样例输出和验收材料 |

开发或检查时可在本目录运行：

```sh
python3 -m unittest discover -s tests -p test_model.py -v
python3 -m unittest discover -s tests -p test_opinion_model.py -v
python3 -m unittest discover -s tests -p 'test_time*.py' -v
python3 -m unittest discover -s tests -p 'test_agent*.py' -v
python3 -m unittest discover -s tests -p 'test_api*.py' -v
python3 -m unittest discover -s tests -p 'test_contract_docs.py' -v
python3 -m unittest discover -s tests -p 'test_natural*.py' -v
python3 tests/test_http_acceptance.py --base-url http://127.0.0.1:8765
```

HTTP验收前须启动服务。命令行启动可以用 `python3 launcher.py start --no-browser`，或 `python3 server.py --port 8765` 前台运行。前台运行用 Ctrl+C 停止。

本模型机制参考 [NDlib 的 IndependentCascadesModel](https://github.com/GiulioRossetti/ndlib/blob/master/ndlib/models/epidemics/IndependentCascadesModel.py)。本版代码为独立实现，没有复制上游源文件；本 Demo 的运行不需要下载 NDlib 或其他参考仓库。

外部模型 API 连接、密钥、模型、超时或预算耗尽仍明确失败。输出错误先提供具体字段反馈，最多3次实际尝试仍无效则明确跳过该次决策、继续其他用户；不自动退回规则。仅当唯一错误为证据漏列本人已知的选定来源时，程序追加该来源，保留原始响应及修复前后证据。模型选择不是发表概率估计，外部模型首次参与边的 `probability`／`action_probability` 为 `null`（未估计），不能补成0或1。每个实际调用及失败记录保存在任务目录；完整结果含 `llm`。固定随机种子不保证重新推理完全一致，保存的真实请求和响应用于审计。页面和结果同时显示自动纠正、重试与跳过计数；`decision_source=validation_skip`、`skipped=true` 表示未发表的环境占位，不能当作模型选择阅读。跳过会影响传播结果，应纳入实验记录。

独立真实外部 API 小样例验收可运行 `python3 tests/run_api_smoke.py --base-url http://127.0.0.1:8765`，需要设置 `DEMO_MODEL_API_KEY`；脚本使用保留的24人固定窗口样例。500人499层长链与取消一致性使用标明的模型替身测试，不能据此声称500人真实模型全程已经验证。

完整帖路径深度为 `summary.max_post_depth`；`max_depth`继续保留用户首次参与树口径。主页面显示完整帖子路径深度。同一用户多次发表时，完整路径可能深于首次参与树。历史24人输入另保存在 `sample_qwen24_dataset.json` / `sample_qwen24_simulation.json`；旧240人输入继续用于兼容和回归。
