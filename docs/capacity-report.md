# 公开会话容量观测工具

## 2026-10-15 main 集成后的 10 分钟试点

使用 `2fb6ce0` 干净提交启动，默认 `grounded_text`，原 `.env` 与运行源文件哈希全程未变。1 个 20 人前台加 3/6/4 人后台，600 秒，四个事件各推进 599890ms；没有改阈值、脚本替代 NPC 或重开归档。完整原始报告在 `artifacts/runtime/capacity-pilot-20261015-01/report.json`，可移植索引与哈希在 [live-main-pilot-summary.json](../fixtures/evaluation/live-main-pilot-summary.json)。本机 Windows/Python/CPU、模型及配额均在报告中。

| 观测 | 结果 |
|---|---|
| 实际请求 / 调用记录 | 773 / 781，停机时 8 条取消未发送 |
| NPC 行动 / 对话 / 反思采用 | 666 / 7 / 55；行动按事件为前台230、后台126/189/121，不代表已证明每个 NPC 都行动 |
| 调用延迟 p50 / p95 / max | 0.313 / 18.938 / 64.859 秒；两个角色记录缺最终时长 |
| 排队 p50 / p95 / max | 0.953 / 27.875 / 60.047 秒 |
| 采样最高 active / queue | 8 / 25 |
| 后台最高采样 lag | 75.359 秒；最终后台语义间隔最大 10 秒 |
| 错误 | 8 次事实复核 invalid_response；1 次 Jev provider_error；无 401/403/451 |
| 已报告 token / 未知用量请求 | 5,367,901 / 1 |
| 当前公开价已知部分估算 | USD $0.316378788–$0.638911782；1 次未知用量，因此总额为空，非账单 |
| 收尾 | 已暂停、已保存、最终在途 0 |

**决定不扩展到一小时。** 预先列出的数值运行护栏满足，但分角色检查显示事实复核 **8/8 无效、有效 M 采用为 0**，四个事件都停留在初始 M + pending。Jev 吞吐正常不能证明结算流程可用；延长这次负载不能替代完整流程验收。8 条无效输出都报告 4096 output tokens，与当前请求上限相同，但持久账目不含 HTTP finish_reason，因此不能单凭触顶认定截断原因。已有原始材料保留，不自动增加预算或开始新的提示/校准实验。

前台在约165–424秒间产生5条对话，6人后台在约14–24秒产生2条，其余两个后台没有对话。没有完成玩家干预、成功后回访、普通/识破失败；没有运行真实 Godot UI（本次是公开 HTTP 权威会话）。试点前段并行构造32例离线人工标注材料，会影响本机时延；不视为最终隔离一小时基准。旧单阶段4092次/小时仍不能外推。工单23保持开放，费用与运行观测已有本轮证据。

## 工具与历史记录

对应工单 [11](../.scratch/ai-godot-event-world/issues/11-twenty-npc-concurrency.md) 与 [23](../.scratch/ai-godot-event-world/issues/23-complete-event-validation.md)。本工具提供可复现的离线报告流程，以及显式启用的真实调用入口；2026-10-11已配置接口并开始短时真实测量，详见 [验收记录](acceptance.md)。离线 fixture 不证明真实 20 人自主质量、模型容量、费用、一小时稳定性或完整 V01–V15 验收；这些待办保持开放。

在仓库根目录使用已有虚拟环境：

```powershell
.venv/Scripts/python.exe tools/capacity_report.py --fixture --duration 20 --output artifacts/runtime/capacity-fixture.json
```

默认没有 `--live` 时始终使用 fixture，默认运行 10 秒。不加载 `.env`，不解析或使用 ambient Jev/LLM 配置。真实 `JevDecisionProvider`、官方异步 SDK 与 `LLMProvider` 经各自 `MockTransport` 返回固定响应；不是直接注入替代 provider。决策只选择已有 `wait` 菜单，反思仅引用本人已有来源记忆，不修改关系或提出识破；M 为固定中性 54。因此这是一种明确的调度/采样负载，不能等同于真实人物自然对话、共享资源竞争或生成内容的负载。

每次 CLI 创建独立数据库，不修改已有游戏存档。它只用 `create_app` 与公开 HTTP：先暂停，建立目录中的 `street-tea-break`（20 人）、`ordinary-afternoon`（3 人）、`neighborhood-reading`（6 人）、`park-evening`（4 人），建立完后显式把焦点切回 20 人事件，再恢复并持续 heartbeat。报告读取实际公共目录版本/内容哈希与入场成员数量，不固定假设某次提交的模板版本。最终暂停、保存，并采样取消后的技术用量；数据库保留在报告旁，路径记录在 JSON 中。

`--sample-interval` 默认为 0.5 秒，持续采集 `/v1/diagnostics` 与各事件 snapshot；`--usage-interval` 默认为 10 秒，周期刷新 `/v1/usage`，结束时再次完整读取。以下参数提供离线慢响应和限流观测，仍不发送外部网络请求：

```powershell
.venv/Scripts/python.exe tools/capacity_report.py --fixture --duration 20 --fixture-delay-ms 100 --fixture-failure-every 7 --output artifacts/runtime/capacity-errors.json
```

模型 transport 的 429 响应由真实适配器分类并计入技术账，fixture 重试次数固定 1。全局调度和 provider 并发/配额仍来自实际实现。fixture 的较大但有限测试配额、固定延迟、合成 input/output token 不能作为供应商能力或真实账单数据。

`Ctrl+C`、可选 `--timeout` 和运行异常产生 `partial` 报告，尽力用公开接口暂停与保存。报告记录实际获得的暂停/保存收据与最终未完成调用数，不能获得收据时不宣称已经保存。若尚未启动或缺少 live 配置，则写 `not_run`。时长限定为有限的 0.1–14400 秒；采样间隔有限且有界，NaN/Infinity/非法时长在创建会话前拒绝。短运行相对于约 3600 秒建议基准的偏离，直接记录请求时长、实测 wall 时长、各事件实际模拟时长和证据范围。

输出为 JSON 与同名 Markdown。两者都保留运行状态，JSON 是完整技术证据：

| 数据 | 来源与限制 |
|---|---|
| OS/Python/CPU/内存 | 本机平台信息、逻辑 CPU 数与可用系统内存查询；未知项为 null，不推测 GPU 性能 |
| 代码/内容版本 | Git HEAD、dirty 标记、公开 catalog SHA256、实际 template/content schema 版本；dirty 状态不能当成固定版本容量验收 |
| 模型/安全配置 | 实际模型标识、并发、重试、队列、请求/token 窗口、上下文和输出上限；不写 API key、endpoint 凭证或模型上下文 |
| wall/simulation | 真实 monotonic 观测时长与每事件公开模拟时钟差；模拟时钟包含屏障时段，不等同于所有因果活动持续执行 |
| 角色/事件用量 | 持久 `/v1/usage` 的 call records、实际 requests、采用/未采用/未确定采用、失败分类；调用记录不等同于请求尝试数 |
| 延迟 p50/p95/max | 将实际 usage 的 job_id 与连续采样中已完成的 scheduler job 合并；度量工作及提交时间，不声称纯网络 RTT；未见完成时长的记录明确缺失，不能把调用开始时的 0 当完成延迟 |
| 排队与峰值 | 实际 queue_wait；active/queue 为采样峰值，间隔内突发峰值可能漏采，不声称精确全时峰值 |
| 后台滞后 | 各事件实际 runtime lag、采样 backlog、最终 semantic gap；低频后台语义更新间隔不等同于永久饥饿 |
| token/费用 | provider 已报告 input/output/total 小计、已知/未知记录及 unknown_usage_requests；准入估计单列，不替代实耗。CLI 按 `config/pricing.json` 的公开参考价输出 USD 估算；缓存数缺失给区间，用量缺失只给已知小计，实际账单仍未知。详见 [费用说明](provider-pricing.md) |

逐 NPC 归属（新增，**尚未在真实运行中检验**）：此前 `model_usage` 与 `npc_action_committed` 提交日志不保留 `npc_id`，因此 10 月 15 日试点只能给出按事件的行动总数。现在 NPC 决策、对话、反思三类调用的 usage 记录在 `details` JSON 内带 `npc_id`（事件级角色如裁判、管理员不带），`/v1/usage` 原样返回；`npc_action_committed`、`npc_dialogue_committed`、`npc_reflection_committed` 的 `event_log.details` 也带 `npc_id`。这是加性 JSON 字段，不改表结构，v1→v2 迁移不受影响；改动前写入的旧记录没有该字段，报告把它们计为“无 npc_id 的被采用行动”，不会猜测归属。报告的每个 workload 事件新增 `npc_ids` 与 `npc_actions`（`npc_count`、`adopted_action_npc_count`、`npcs_without_adopted_action`、`adopted_actions`、`actions_without_npc_id`），Markdown 另有一节列出每个事件“N 人中至少一次被采用的行动 M 人”及无被采用行动的 NPC。统计口径只含被采用的 `npc_decision`；观测时段内没有被采用行动不等于该 NPC 故障。游戏退出后，也可用 `tools/npc_action_audit.py <存档.sqlite3>` 只读审计任意存档（真实 Godot 会话同样适用，无需服务凭证）：它按事件列出至少一次被采用行动的 NPC 数、提交日志中出现 `npc_action_committed` 的 NPC 数及无行动者名单。读取 WAL 存档可能在其旁留下 `-shm`/`-wal` 文件，建议对存档副本运行。该功能目前只由离线 fixture 回归验证，尚未用真实模型运行；在做过真实运行之前，不能据此声称“每个 NPC 都行动过”。

`/v1/diagnostics.jobs` 每次最多 100 条。本工具按 job_id 合并各次窗口，并保留原始连续采样；没有出现的短任务或更早窗口仍可能丢失，报告不声称拥有完整队列历史。持久 `/v1/usage` 没有这一 100 条窗口限制，可补全实际记录过的调用，但不能补造未采样任务的最终延迟。暂停/关闭前已经发生但供应商未报告 token 的请求仍记未知量。

真实模式需要显式启用：

```powershell
.venv/Scripts/python.exe tools/capacity_report.py --live --output artifacts/runtime/capacity-live.json
```

必须已经在调用环境中设置 `CHOICE_AI_MODE=live`，且 Jev/LLM 各自有效 API key、base URL、model 配置完整；使用应用的现有 `AIConfig` 有界参数与完整配置 guard。CLI 不自动读取 `.env`、不自动把 fixture 转成 live，也不输出凭证。缺少任何有效配置时生成 `not_run` 且不创建会话/外部请求。真实模式默认 3600 秒，须记录实际运行与中断；即使观测完成也不会自动宣称容量或中文质量通过。没有单价和已验证消费时不能给出真实费用结论。

最初的离线验证只运行 `tests/capacity/` 的短公开会话和一次 20 秒 fixture CLI。首 tracer 用畸形 ambient AI 参数证明显式 fixture 不解析 live 环境，真实 20+3 会话仍入场、显式聚焦、产生各事件技术账并保存。其余覆盖实际报告内容、429/未知用量、停止/timeout、缺 live 配置与 CLI 文件输出/非法时长。该批全部外部模型响应均由真实适配器的 mock HTTP 提供，没有调用真实 AI，也没有运行一小时 benchmark。

2026-10-09 离线产物：[JSON](../artifacts/runtime/capacity-fixture.json)、[Markdown](../artifacts/runtime/capacity-fixture.md)。实测 wall 20 秒，四个事件各推进 20000 ms；记录 238 个技术调用记录、234 次实际 transport 请求，采用 230 条，停止时取消 8 条，其中 4 个已发送请求的 usage 未知。采样 active 峰值 8、queue 峰值 25；已观察完成任务延迟 p50/p95/max 为 110/141/157 ms，排队为 78/281/453 ms。开始于 Git `1eba39b0e6a50de41df10fc6ce26f201f0ad2a6d` 的 dirty 工作区，实际前台模板版本 1.2。环境为 Windows 11、Python 3.12.10、16 逻辑 CPU、34232713216 bytes 物理内存。这些数值仅是该次 fixture 的本机观测，不是供应商容量、延迟 SLA 或费用；暂停与保存收据均获得，结束时采样在途数为 0。定向验收为 13 passed；真实质量/一小时代表性负载/价格仍未运行或未知。

## 2026-10-11 真实短时联调

先后保留120秒、三次180秒报告，配置与代码版本均记录在各自JSON中，不能合并为同条件性能对照。中间发现并修复首轮反思饥饿、裁判输出预算和大请求配额饥饿；本机LLM有界profile见 [供应商限额](provider-limits.md)。真实报告及SHA256索引见 `fixtures/evaluation/live-integration-summary.json`。

最终一轮 `artifacts/runtime/capacity-live-fairness-20261011T083503Z.json`：20人前台加3/6/4人后台，180秒，162次实际请求，126条采用，5次M采用，其中包含20人前台完整裁判。没有超时、上下文超限或无效输出；停止时8条取消，4次已发送usage未知。已报告总token584840，费用未知；p95调用21.110秒、排队30.187秒，后台采样最大滞后82.703秒。暂停/保存成功、最终在途0。

该轮仅完成一条后台对话，前台未完成对话，所有事件仍处于challenge；6人后台评分在停止时未发送而取消。180秒不足以证明长期上下文能继续容纳增长证据、持续社交或完整事件结局，也未运行建议的一小时基准。报告保留capacity_verdict=not_assessed，相关工单不因此关闭。
