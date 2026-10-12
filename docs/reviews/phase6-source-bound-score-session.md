# 来源绑定评分：候选游戏接入

2026-10-12 UTC。阶段起点 `c93dd68`。本轮把来源绑定 M 说明接入候选分支的正常游戏会话、初评、存档和 Godot，供后续真实模型评估使用。默认仍为 `grounded_text`；只有显式设置 `CHOICE_GOODWILL_PROFILE=source_bound` 才采用候选。主工作区代码与用户 `.env` 未改，DeepSeek 模型选择保持不变。

**首版仍未验收。** 本轮没有真实供应商调用，全部新增评分和核验响应为固定替身。上一轮的恐惧顺从、旁观者关系和复杂多人场景分歧仍然存在，见[真实 v2 对照](phase6-source-bound-score-v2.md)。接入完成不证明这些语义问题已解决，也没有选择实验中的 `reasoning_effort=none` 为运行默认。

## 玩家可见行为

- M 仍直接采用模型返回的数值。友善、信任、合作标签用于解释，不转换为分数，也不重抽分数求通过。
- 完整信息的“评分依据”页显示 AI 关系评价、编号引用、当次原始记录及成员背景。私有记忆标明持有人，推断保留为未证实的个人推断；文本按普通文本显示，不执行 BBCode。
- 有限快照没有 `m.explanation` 字段；切回有限观察或切换事件时，Godot 同步清空之前的私有依据。完整快照中的来源属于评分时刻，不随之后的记忆和关系改写。
- 普通失败保留当次评分和来源并永久归档；成功保存结果。确认识破时 M 归零，清除不再对应当前 M 的评分说明，保留识破核验理由与归档来源。
- 评分方案改变会触发现有的“采用当前模型继续”流程。旧 M 和依据保留，明确选择仅影响今后的判断。

## 实现与追溯

`AIConfig` / `AIProviders` 保存显式评分方案，事件生成与运行评分使用同一选择。新增 `SourceBoundJudge` 适配现有结算协议，继续沿用独立识破核验、证据批次、有效性与取消检查、阈值规则和成功锁定。

冻结说明以 `GoodwillJudgment.explanation_json` 随判断流转，采用时保存到事件的私有 `judgment_explanation`，完整投影才将它放入 `m.explanation`。未通过或未齐备的判断保留最近有效值及其说明。技术恢复使用原判断，不因另一阶段超时重抽 M；持久化审计区分两种评分角色，不能把旧格式原稿当作新格式恢复。

初评、运行调用账本和历史政策记录实际角色 `goodwill_judge:source_bound`、提示摘要与 `source-bound-score-v2`，不会虚报已做自由文本事实复核。`FrozenScoreInput` 的 Mapping 只暴露编码后的模型输入；本地审计另存完整原始输入与可逆映射。这样连未通过的初评也可追溯，且不会向模型重复发送完整上下文。

审查时修复了两个问题：极长合法姓名可能令紧凑理由超过快照的 4000 字限制；初评审计原本只留下编码输入。前者在紧凑理由中改用成员数量提示，详情仍保留完整姓名；后者保存原始输入和 ID 映射。两项都先复现失败再修复。

## 验证

公开 HTTP 测试覆盖显式环境配置、原 M 与原始来源、有限视图、成功与普通失败边界、归档禁止重试、关闭恢复、版本选择和生成初评的真实元数据。真实 Godot 4.7.2 headless 测试通过常用场景控件进入事件、打开依据、切换信息模式并保存关闭；界面布局、可见文本与同步隐私清除均有断言。

恢复测试在原方案与候选方案上覆盖评分/核验两种返回顺序、有效或无效评分、识破核验 true/false/持续超时，24 项通过。后续审计修复后的相关三个测试文件合计 **119 passed in 27.08s**。后端 53 个文件 mypy 通过，修改的 Python 文件与后端 Ruff 通过。

第一轮全量 **694 passed in 168.64s**，记录在 `artifacts/runtime/source-bound-session-full-20261012-01.xml`，SHA-256 `7e74b4e771f2a6f78354899326cb6860eb812fd89fd193b7bfdcdca11448b0ea`。

审计修复后的最终全量 **694 passed in 173.96s**，记录在 `artifacts/runtime/source-bound-session-full-20261012-02.xml`，SHA-256 `d12b6ff679759fc10ed96fcd1b1f12db146b826851c18c4589c1887a45b474fa`。最终状态的 mypy、Ruff 与 `git diff --check` 均通过。两次原始全量结果分别保留，没有覆盖前一份。

离线复现（候选工作区，模型替身不会调用供应商）：

```powershell
$env:CHOICE_GODOT = 'C:\Users\Chinese\choice\.tools\godot\Godot_v4.7.2-stable_win64_console.exe'
.venv\Scripts\python.exe -X utf8 -m pytest tests/runtime/test_source_bound_session.py tests/runtime/test_score_explanation.py tests/runtime/test_judging.py -q
```

## Standards（主代理复核，独立审查待补）

依据根 `AGENTS.md`、`docs/agents/issue-tracker.md`、领域与 ADR 文档复核。结构查询先经图索引与覆盖检查；图属于主工作区且候选相关路径过期或缺失，实际结论来自候选源码。新增来源说明按现有模型/界面边界测试，未添加私有游戏操作接口。Godot 使用现有 Container、Theme 和普通文本标签；默认配置保持兼容。

[`code-review` 技能](C:/Users/Chinese/.agents/skills/code-review/SKILL.md) 要求 “Both axes run as **parallel sub-agents**”。此前独立审查代理已遭遇账户用量限制，本轮没有重开代理绕过限制；以上是主代理复核，不算独立双轴验收。

## Spec（主代理复核，独立审查待补）

对应 US17 的可见 M 与说明、US55/57/58 的故障和历史保留、US62 的版本追溯，以及 ADR-05/06/07 的知识隔离、同批结算与完整归档。固定响应验证已覆盖候选公开路径，但 US18/19 的真实关系理解尚未达标：来源真实不等于关系归属、正负评价或 M 正确。

完整解释会增加全视图大小；Godot 既有 2 MiB 响应上限仍在，长期记忆增长与约 20 人代表性会话需要实测。未完成新方案的 40 例质量、重复和顺序敏感性、真实 Godot 体验与一小时持续社交容量。工单 22/23 及整体目标继续开放，不将本候选设为默认或集成主工作区。
