# 两人协作约定

这份整理版作为后续共同维护的项目目录。原来的演示目录保留；上传后，请在各自从同一仓库取得的项目里工作，避免两套代码长期分别修改。

## 分工与修改

- 每次开始前先获取仓库的最新版本，并在 GitHub Issue 或双方约定的任务清单里写清负责人。
- 每个任务建立一个分支，例如 `feature/dataset-validation` 或 `fix/result-display`，完成后通过 Pull Request 汇入 `main`。
- 尽量按文件或功能分工。修改接口字段前先沟通，并同步更新样例、接口说明和相关测试。
- 一次提交只处理一个明确问题，写清具体修改，例如“修复空圈层激活率显示”，便于对方理解和回退。
- 提交 Pull Request 时说明：解决什么问题、怎样验证、是否改变输入或输出格式。由另一人检查后合并。

## 提交前检查

在项目根目录运行下面各组离线检查，无需启动服务，也不调用本地或云端大模型：

```sh
python3 -m unittest discover -s tests -p test_model.py -v
python3 -m unittest discover -s tests -p 'test_storage*.py' -v
python3 -m unittest discover -s tests -p test_io_review.py -v
python3 -m unittest discover -s tests -p 'test_opinion*.py' -v
python3 -m unittest discover -s tests -p test_demo_data.py -v
python3 -m unittest discover -s tests -p 'test_time*.py' -v
python3 -m unittest discover -s tests -p 'test_agent*.py' -v
python3 -m unittest discover -s tests -p 'test_api*.py' -v
python3 -m unittest discover -s tests -p 'test_contract_docs.py' -v
python3 -m unittest discover -s tests -p 'test_natural*.py' -v
```

Windows 环境按实际 Python 安装方式将 `python3` 换为 `python` 或 `py`。这里给出的是操作方法，不代表已经在 Windows 上实测。

修改网页或接口后，再按 README 启动本机服务，用合成样例检查对应功能。HTTP 验收会导入测试数据并生成任务，应明确指定测试服务地址；生命周期验收会重启服务，只在专用测试副本中执行。

网页另有多组可选浏览器检查，需要 Node.js 18+、Playwright 和已安装的 Google Chrome；这些是开发检查依赖，Python服务只依赖标准库，API Agent 任务另需所选外部模型服务与 API 密钥。在仓库根目录安装检查依赖：

```sh
npm install --no-save --package-lock=false playwright
```

运行中任务恢复检查 `check_active_job_ui.cjs` 使用纯 fixture：所有 API 响应和停止请求均由测试拦截，不向真实后端提交或停止任务，也不调用模型。它只从现有服务读取网页，可直接使用原来的 8765 服务，无需重启或另开端口：

```sh
DEMO_TEST_URL=http://127.0.0.1:8765 node tests/check_active_job_ui.cjs
```

该检查覆盖关闭后重开、任务地址与首页恢复、排队和停止中状态、短暂查询失败，以及完成后的结果读取。截图和报告保存在已忽略的 `output/playwright/active-job-ui/`。

下面会写入后端的检查须在专用测试服务运行。先在独立终端启动服务，使用单独的运行目录，避免把测试任务写入日常服务：

```sh
python3 server.py --port 8877 --runtime runtime/ui-check
```

然后在另一个终端运行检查：

```sh
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_browser_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_viewport_layout.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_opinion_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_time_decay_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_agent_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_qwen_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_natural_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_correction_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8877 node tests/check_history_ui.cjs
```

传播图全屏及手势检查仅读取已有任务。将地址和任务编号改为保存有完整 Agent 结果的服务与任务；默认使用本机已保存的500人演示结果，不会提交仿真或调用模型：

```sh
DEMO_TEST_URL=http://127.0.0.1:8765 DEMO_HISTORY_JOB=e3f70ce30fca4876b48565fb4d210706 node tests/check_graph_fullscreen_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8765 DEMO_HISTORY_JOB=e3f70ce30fca4876b48565fb4d210706 node tests/check_post_graph_fullscreen_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8765 DEMO_HISTORY_JOB=e3f70ce30fca4876b48565fb4d210706 node tests/check_channel_filter_ui.cjs
DEMO_TEST_URL=http://127.0.0.1:8765 DEMO_HISTORY_JOB=e3f70ce30fca4876b48565fb4d210706 node tests/check_graph_gestures_ui.cjs
```

手势检查使用浏览器真实 Ctrl＋滚轮输入，并合成 Safari 的手势事件检查累积缩放及清理逻辑；合成事件检查不代表已人工操作实体触控板或在 Safari 中完成实机验收。

Windows PowerShell 先设置 `$env:DEMO_TEST_URL='http://127.0.0.1:8877'`，再分别执行上面的 `node` 命令。使用专用测试服务的检查会导入合成数据、创建仿真任务，并将截图和报告写到已忽略的 `output/playwright/`；上面的纯 fixture 恢复检查和只读图形检查不写入后端。缩放检查使用 CSS zoom，不代表已测试浏览器原生缩放。检查后在服务终端按 Ctrl+C 停止。

## 哪些文件可以提交

提交源码、合成样例、接口文档和测试。不要提交以下内容：

- API 密钥、密码、`.env` 或真实个人数据；
- 虚拟环境、解释器、编辑器本机配置和缓存；
- `runtime/` 中的服务状态、任务快照和日志；
- `output/` 中的本机运行结果。

提交前在 GitHub Desktop 的 Changes 列表逐个查看文件，确认没有意外加入这些内容。合成样例继续保留来源标注；演示节点激活结果不能表述为真实曝光、播放或转发效果。

## 冲突处理

如果双方修改同一个位置，GitHub Desktop 可能要求解决冲突。一起确认应保留的内容，再完成合并；不确定时先保留当前分支，联系对方确认，避免强制覆盖对方版本。

第一次上传、邀请成员和日常操作见 [GitHub 协作入门](docs/GitHub协作入门.md)。

浏览器回归的前五组用测试专用路由将请求转为既有规则引擎；API 页面组使用明确的模型响应fixture，不做真实推理。真实外部 API 验收需单独运行 `python3 tests/run_api_smoke.py --base-url http://127.0.0.1:8765`，会使用真实模型服务与密钥，结果保存在已忽略的 `output/api_validation/`。

自然传播组用明确模型替身验证500用户、499层、自然结束及协作取消；不要在自动检查中默认发起500人的无总预算真实推理。服务停止信号会协作取消Agent任务，并保留状态查询直到当前调用结束。
