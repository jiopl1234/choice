# 第四段前半独立审查

固定 diff：`4ed1dcd32fec9c0b0d4ae2d279bf8b3857608245...da9b232ab485b1e296e59a1bfa7c14fae7469347`。候选提交 `da9b232 feat: add public recovery and offline validation reports`。两个独立 gpt-6.1-sol 代理分别进行 Standards（xhigh）与 Spec（max）审查。范围为客户端故障恢复、中文案例回放、容量观测、20 人客户端流程、默认模板可达性修正及旧格式样本准备。版本迁移实现属于下一片；真实模型质量与长时容量明确未完成。

## Standards

发现 1 项 P2 合同违反：固定 `evaluation_cases.py:772` 将任何 `simulation_mode == "stopped"` 视为 `replayed`，绕过对话、反思、识破候选、社会行为及干预完成条件。如果真实裁判在初评就归档，脚本对话和玩家命令可能完全没有执行，总报告与 CLI 却称为完成。

这违反 `docs/judge-quality.md:54` 对 `replayed` 的定义：“这次脚本计划经公开入口完成”，以及未完成构造应保留为失败的要求。应保留真实终态，同时分别报告构造未完成，仅在检查点实际完成时返回 `replayed`。

其余所审范围未确认有实质影响的规范违反或 Fowler 基线异味。固定响应、未知费用、真实质量/容量待办、测试故障注入与旧样本准备的范围说明符合现有合同。

## Spec

发现 1 项 P2 报告完整性错误，同一 `evaluation_cases.py:772–780` 分支及 `988–991` 汇总逻辑使尚未构造的情境进入完整案例比较。规格第 202 行要求比较证据引用、解释合理性、重复评估分歧与顺序敏感性；工单 22 要求案例通过公开会话和合法经历构建。

审查者在固定 `da9b232` 独立导出中执行 ZH04，真实 LLM 适配器经 MockTransport 初评返回合法 M=10。事件立即普通失败，但报告/单次状态均为 `replayed`、比较 failures=0；真实对话仅 0/2、`planned_dialogue_completed=false`，唯一调用角色是 goodwill_judge。应保留原始普通失败，将案例记为未完整构造，并排除出已完成场景的比较。

其余所审范围未确认有实质影响的规格缺陷。真实质量、长时负载和工单 21 的未完成范围标注准确。

## 复现与修复

图覆盖报告存在 `metadata_changed`，两个结论均使用固定提交源文件补证，未宣称图完整。审查过程未编辑生产代码、未运行真实模型或全仓测试。

主代理独立重跑审查者公开复现，确认 M=10 的完整真实档案与错误完成标记同时存在。作者另以初评 0/20 两个真实适配器 MockTransport 反例得到 red。修复后必须满足计划的全部实际检查点才算完成；提前归档保留原始 M 与档案，记为 incomplete/event_stopped，不进入完整场景比较，CLI 返回 1。当前批次和实际干预回执也纳入检查，旧批次或空回执不能冒充完成。

作者定向 8 passed，mypy/Ruff/格式检查通过；主代理独立复验两个提前归档反例，2 passed。新版评估 chinese-public-replay-2 与脚本 authored-experience-transport-2 的实际 CLI 40 例全部完成，报告位于 artifacts/runtime/judge-quality/20261009T161847Z-57c96d3c/report.json，SHA256 为 48270ea1cc2b3b2d3dd08b414b835f3629372e0af4b583c303c7cebfbf502a66；精简结果保存在 fixtures/evaluation/offline-run-summary.json。两轴同一根因均已修复关闭。真实模型质量仍为 not_run。

Standards：1 项（P2 报告状态违反合同）；Spec：1 项（P2 未构造案例被计为完成）。
