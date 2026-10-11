# 第六段 c：构造完成后的裁判等待

固定基线 `86b222d3efea32d226c39cdb679369d3b5b70e30`，候选 `3ae843f89342de0c451aa57ef42941e3ae2d16fa`；比较命令 `git diff 86b222d...3ae843f`。提交只有 `3ae843f fix: drain completed replay construction before ending evaluation`，范围为回放器、相应公开入口回归及说明。两位未实现本片的 gpt-6.1-sol 子代理分别独立审查，以下保持两轴分开。

## Standards

未发现违反已有标准。构造完成后仅停止推进注入时钟；心跳、真实返回及中央结算继续执行。超时保留 `incomplete`、pending 与缺失检查点，未将替身测试写成真实质量通过，也未追改旧报告。

未发现有可复现影响、值得要求重构的 Fowler smell。新增采样 helper 职责明确；未仅因 `replay_case` 较长提出重构。

标准来源为 `AGENTS.md`、`docs/agents/`、`docs/runtime-contract.md`、`pyproject.toml` 及技能的十二项 Fowler 启发式。新增公开入口回归独立执行 **4 passed / 4.58 秒**，未调用真实 API。

## Spec

缺失或部分要求 0、越界 0、实现错误 0。`evaluation_cases.py:885` 仅在全部计划对话、已提交反思、候选、干预、社会及生命周期检查点完成后进入等待；`793` 持续公开续租，`794` 仅停止外部时钟推进，`914` 仍要求全部检查点完成才标记 `replayed`。符合规格 173 的外部边界验证及工单 22 的公开经历和失败保留要求。

修改限于回放控制、报告采样与有界测试预算，没有更改生产 M、阈值或生命周期规则。超时保留阶段、pending 和缺失项；保存被采样时的完整快照及全部调用，继续区分替身质量并拒绝覆盖旧报告。符合工单 22 不增加固定 M 或暗中保胜规则、工单 23 仅组合和修复既有能力的边界。

独立复验新增四项回归 **4 passed / 4.98 秒**，未调用真实 API。

## 证据范围

父代理先查询 Tier 2 图与路径覆盖，generation `2026-10-11T10:10:03Z`；两条 Python 路径均提示 `metadata_changed`，以固定候选源码和完整差异回退核对。主要路径为 `run_evaluation → replay_case → create_app/ReplayClock/snapshot` 与公开 heartbeat/pause/usage。作者定向集 **34 passed / 26.68 秒**、mypy/Ruff 通过，完整 40 例 fixture 也在其中；这些测试只证明回放机制。新真实复测使用独立 v5 输出目录，旧 40 例基线未修改。

两轴各 0 项发现；本次审查不代替真实裁判语义复核或长期容量验收。
