# 庭院 · 日常之间

一个用 Godot 展示、由本地 Python 服务维护权威状态的 2D 事件世界。玩家观察日常生活，通过自然语言请求改变现实条件；NPC 高层决定与 M 的语义评价由 Jev 和通用 LLM 负责。

当前 21/23 张工单已完成各自范围内的验收与分段审查；22、23 继续进行真实中文质量、自主体验与长时容量验收。完整范围见 [产品规格](.scratch/ai-godot-event-world/spec.md) 和 [23 张工单](.scratch/ai-godot-event-world/tickets-proposal.md)，已取得的证据与未测事项见 [验收记录](docs/acceptance.md)。

## 在 Windows 启动

需要 Python 3.12、[uv](https://docs.astral.sh/uv/) 和 Godot 4。当前开发环境使用官方 Godot 4.7.2 Windows x64，执行文件放在不入库的 `.tools/godot/`。也可自行安装引擎，并在启动时指定路径。

```powershell
.\scripts\setup.ps1
.\scripts\start.ps1 -Check
.\scripts\start.ps1
# 使用其他位置的引擎：
.\scripts\start.ps1 -Godot 'C:\Tools\Godot\Godot_v4.7.2-stable_win64.exe'
```

逐步的启动、20 人事件演示、关闭与模式切换见 [Windows 启动与演示](docs/windows-demo.md)；V01–V15 的真实客户端检查表见 [验证清单](docs/validation-walkthrough.md)。

启动器创建只在本机监听的会话服务和临时访问凭证，再启动 Godot。保存默认位于 `data/choice.sqlite3`，日志位于 `artifacts/runtime/backend.log`。这些文件不进入 Git。正常使用“保存并退出”；客户端异常退出时由服务的存活检测暂停世界。重新启动不补算现实中经过的时间。

首次读取受支持的旧格式存档时，服务先保存同目录的 `.pre-v2.sqlite3` 备份，再升级原记录。旧事件或无法核实的模型别名需要继续选择时，界面会显示“采用当前模型继续”；这只决定今后的调用，原人物、事实、M 和结局保持原记录。失败档案始终只读。升级范围、依赖缺失提示与恢复入口见 [版本与档案](docs/versioned-archives.md)。

## 配置 AI

在项目根目录的 `.env` 中配置 Jev 密钥、通用 LLM API 地址、模型名称与密钥，并将 `CHOICE_AI_MODE` 设为 `live`；具体变量与有界配置见 [供应商限额](docs/provider-limits.md)。`.env` 已被 Git 忽略。LLM 地址须包含服务的 API 前缀（常见为 `/v1`），适配器会追加 `/chat/completions`，并要求支持严格 JSON schema 输出。具体服务必须通过结构化输出和错误处理联调后才算验收。

默认 `unconfigured` 不请求外部模型，人物等待有效 AI 决定，M 保留已有值并显示待评估；不能把这一模式当作完整游戏体验。固定响应只用于明确标识的开发验证，不代表真实模型质量。Jev 与 LLM 凭证仅交给后端，不传入 Godot、NPC 知识或存档中的游戏内容。

## 验证入口

```powershell
# 真正启动本地后端及 Godot，使用临时存档，不产生模型调用
.\scripts\start.ps1 -Smoke
# 可选：实际渲染窗口并保存本次界面截图（同样使用临时存档）
.venv\Scripts\python.exe tools\run_game.py --capture artifacts/runtime/game.png
# 完整配送、对话与结局联调：固定模型替身，绝不调用外部模型
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario success
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario failure
# 20 人布局与选人；AI 生成进度和失败重试的固定响应验证
.venv\Scripts\python.exe tools\run_game.py --smoke --scene-check crowd
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario crowd-success
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario crowd-failure
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario generated
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario generation-retry
# 通路、渐变天气、自愿邀请/协商、休息与植物照料（同样是标记的固定响应）
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario traffic
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario weather
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario social
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario social-cancel
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario life
# 也可把 --smoke 换为 --capture artifacts/runtime/lifecycle.png 查看真实渲染
# 公开行为回归与静态检查
.venv\Scripts\python.exe -m pytest tests\runtime\test_session.py
# 实际 Godot 响应故障与真实进程提交中断（均为离线验证）
.venv\Scripts\python.exe -m pytest tests\launcher\test_client_recovery.py tests\launcher\test_process_recovery.py
# 旧存档继续选择、真实迁移故障和模型标签变化（同样是离线验证）
.venv\Scripts\python.exe -m pytest tests\runtime\test_versioned_archives.py tests\launcher\test_versioned_client.py
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m ruff check backend tests tools
```

主要回归通过公开游戏会话验证，不查询内部数据库表来代替玩家可见结果。2026-10-11 的最终整合回归为 416 passed（103.40 秒）；实际 Godot、进程故障恢复与存档测试包含在其中。真实中文判断质量、真实 API 费用与多事件长时间容量另行记录，模拟响应通过不等于这些验证通过。

配送请求会显示排队、规划、执行和完成状态；已发生的步骤不会因取消而回滚。场景内可查看设施的实际占用与库存。完整信息模式显示人物的显式记忆、来源、需要和关系，切回有限模式立即隐藏私有内容；它不是模型的隐藏思维链。

目录包含庭院、公共阅读室、20 人公共会客角、公园、共享花坛、两种社会活动场景、小路两边的茶歇和一个 AI 生成候选。生成候选需要先完成内容校验与独立初评；手工配置可在未配置模型时用于查看场景。底部可切换对话、公开生活记录、社会往来和环境与生活。

社会活动区分未回应、接受、拒绝、承诺和实际履行；共享规则须经过人物提案、真实表态和管理者授权。生活模块记录渐变天气、实际休息和浇水；水来自设施中的真实库存，工具可重复使用。这些物理变化不会直接写入 M。第三阶段已完成独立审查与修复，以上入口的通过情况见验收记录。

## 离线评估与容量报告

```powershell
# 40 个中文案例；报告保留脚本标识，不能据此认定模型质量
.venv\Scripts\python.exe tools\judge_quality.py
# 20 人前台加 3 个后台，观测调度与未知用量；不调用真实模型
.venv\Scripts\python.exe tools\capacity_report.py --fixture --duration 20
```

见 [中文判定回放](docs/judge-quality.md)、[容量报告说明](docs/capacity-report.md)、[恢复故障记录](docs/recovery-contract.md) 和 [V01–V15 证据索引](docs/validation-matrix.md)。真实调用必须另行显式启用并配置；已有 40 例裁判基线、18 次定向复测、20 人真实成功/普通失败及十分钟多事件测量。完整语义质量及一小时负载仍在验收，已发现的理由错误与未完成回放保留在报告中。

## 规则与设计

- [玩法设计](docs/game-design.md)
- [技术设计及待验证选择](docs/technical-design.md)
- [运行契约](docs/runtime-contract.md)
- [实施与验收范围](docs/implementation-plan.md)

成功永久保留且世界继续低频生活；失败归档整个事件、人物与记忆，不能重试。管理员只能提出已有能力内的世界变化，不能直接修改认知、M 或结局。档案触发跨事件后果属于后期玩法。
