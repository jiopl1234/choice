# 中文裁判公开回放

本工具交付工单 22 的离线回放部分。40 例语料可以执行，不表示真实模型质量已通过；工单仍需真实裁判结果、人工复核及质量门槛定案。工具不修改生产 M 公式、阈值、成功锁定或识破优先规则。

## 两种执行模式

在已安装项目依赖的虚拟环境中执行：

```powershell
.venv\Scripts\python.exe tools/judge_quality.py
.venv\Scripts\python.exe tools/judge_quality.py --case ZH04 --repeat 2 --order both
.venv\Scripts\python.exe tools/judge_quality.py --case ZH09 --case ZH10 --case ZH17 --order both
```

默认是 `fixture`，即使进程有真实凭证也不会选择真实供应商。官方 Jev SDK 与标准 `LLMProvider` 实际发送 JSON 到各自的 `MockTransport`，生产严格 schema、NPC 来源验证、`Judge` 与中央结算继续执行。固定评分只是用于检查机制的响应，不是语义评分算法。报告的 `quality_status=not_assessed_fixture`，不会产生准确率或质量通过声明。

定向测试也以可注入的 `MockTransport` 检查真实裁判路由，报告标为 `live_mock`、`test_transport_fixture` 和 `real_model_quality_executed=false`。该测试模式不是第三种 CLI 运行方式，不能混写成真实模型质量。

用户后续明确配置后才可手工运行以下模式；本次交付没有运行：

```powershell
.venv\Scripts\python.exe tools/judge_quality.py --live --case ZH26 --case ZH31 --repeat 2 --order both
```

`--live` 还要求进程环境有 `CHOICE_AI_MODE=live`，以及完整的 `CHOICE_LLM_API_KEY`、`CHOICE_LLM_BASE_URL`、`CHOICE_LLM_MODEL`。沿用生产 LLM 超时、额度和重试配置；本工具不自动读 `.env`，不输出凭证或原始供应商诊断。缺失或非法配置写 `not_run` 报告、退出码 2，创建模型客户端前退出。这里仅关系裁判与识破核验走真实接口；其他构造角色始终是脚本外部响应。因此报告明确写 **“真实裁判、脚本构造经历”**，不能当作完整 NPC 自然语言或自主决策质量评估。真实模式的 `quality_status=requires_human_review`，也不自动宣称达标。

`--case` 可重复，默认全部 40 例。`--repeat` 为 1..20，每次重建独立公开会话与数据库。`--order declared/reverse/both` 改变合法模板中固定人物的声明顺序，使生产裁判收到实际不同的成员顺序；不合并或删去任何人的私有材料。ZH39 的离线响应另受控交错评分与核验返回，报告保存实际返回顺序。真实网络返回顺序仅观察，不宣称受控；ZH40 的忽略取消后迟到响应控制只在离线启用，真实模式明确记录未演练该延迟机制。

默认输出在已被 Git 忽略的 `artifacts/runtime/judge-quality/<UTC时间>-<随机后缀>/`。完整快照、输入与 SQLite 世界只保存在此运行目录；可审阅的本次离线结果摘要在 [offline-run-summary.json](../fixtures/evaluation/offline-run-summary.json)。也可指定 `--output <新目录>`。已有报告或单次回放目录不会被覆盖。退出码 0 只表示公开回放完成，1 表示保留了未完成的回放，2 表示未执行；任何一个都不是模型质量验收结论。

## 合法经历构造

机器语料在 [chinese_daily_cases.json](../fixtures/evaluation/chinese_daily_cases.json)，严格数据类型与回放在 `choice.evaluation_cases`，命令行在 `tools/judge_quality.py`。每例只有三名真实固定成员，各有自己的初始经历和来源。模板入场后，由实际 Jev SDK 边界选择合法动作、实际语言边界生成对话与引用材料的反思；回放器只通过 `create_app` 与 HTTP 操作，不写 `EventState`、数据库表或私有世界 helper。

初始记忆是明确人工编写的本人过去经历，时间为模板允许的零点；不能称为本轮执行了那些历史劳动、天气或维修过程。当前可执行部分包括真实对话、四例实际配送、四例公开邀请、两例资源议题，以及公开暂停与恢复。ZH19 有实际承诺和自主撤回；ZH26 有自主承诺/拒绝；ZH30 有实际提案、两票支持、一票反对和 owner 独立授权。

ZH09 的明日劳动承诺仅是过去声明，未假装支持跨天劳动合同；ZH15 没有实现特殊推车通行，不声称本轮邀请解决障碍；ZH30 用首次有限授权验证现有制度程序，历史修订语境不冒充任意规则重写。ZH26、ZH33 的反思边界另外模拟明确但证据不足的错误指控，让生产独立核验收到合法本人材料并拒绝；这两个脚本探针不代表真实 NPC 自发形成此结论。普通怀疑、玩笑与未听见他人的疑问保持没有明确识破候选。

角色输入由生产认知边界生成。关系裁判有权读取固定成员的完整真实心理；每名 NPC 仍只能获得自己的材料。报告检查实际来源解析、固定名单完整性、世界事实的真实目击者，以及其他人物私有记忆 ID 未进入该人的请求。识破候选必须在 NPC 反思提交后形成，并由生产 `Judge.verify_detection` 校验；跨事件伪引用只存在于 ZH34 的外部错误响应中，不成为世界事实。

## 报告内容与解释

总报告 `report.json` 和各次 `run.json` 保留：

- 语料、人工标注、评价器、脚本、依赖版本及实际模板散列。
- 入场、初评、推进和最终的真实完整快照；实际玩家命令与 HTTP 返回。
- 实际角色输入、候选选项、提示全文/散列、严格 JSON schema/散列、模型 ID、返回与结构化失败。
- 每次请求耗时、实际评分/核验返回顺序、重复与顺序差异、相对标注的双方原始评分。
- 供应商报告的 token 小计或 `null`、未知用量请求数；估算预约单独列出，绝不代替真实用量。离线 token 明确标成 `scripted_fixture`。
- 费用始终 `unknown`、金额 `null`；没有从估算预约推导账单。真实价格和账单尚未测量。

这是包含完整人工私有经历的本地评价报告；这些字段不进入有限游戏 UI，也不被回放器再塞入其他 NPC 的上下文。不记录供应商隐藏思维链。

`status=replayed` 仅表示这次脚本计划经公开入口完成所有必需检查点。`construction_checkpoints` 分别记录真实行动/对话、反思、当前裁判及结算、候选核验、玩家干预、社会行为和生命周期过程；`missing_checkpoints` 列出未完成部分。归档本身不替代这些检查。初评低分提前归档时保留原始 M、归档和快照，单次结果为 `incomplete`、原因为 `event_stopped`；等待期限届满则为 `deadline_exceeded`。不改人工标签，不重建事件、不重试采样来补齐经历。任何未完整结果使总报告为 `failures_reported`，CLI 退出码为 1。

技术失败仍会保存在 `provider_failures` 与实际请求记录中。例如 ZH35 真实经过外部 HTTP 超时，M 保留并显示 pending；其对话、反思和核验尝试等计划检查点仍须完成，不能把超时算作识破成立或否定。无效提议与输出异常保留失败。`comparisons` 的评分、结局与核验对照仅纳入 `replayed` 的完整结果，未完整结果在 `incomplete_observations` 保存原始分数和结局并计入 `incomplete_runs` 与 `failures`；没有完整结果时标为 `incomplete_construction`。不据固定响应计算准确率；成对的 ZH09/ZH10、ZH10/ZH17 仅给出定性相对标注和实际返回，仍需人工审查。

ZH38 保留已成功结果，后续 M 变化与核验不得回滚成功。ZH39 等待生产中央完成同批次结算，避免把单个供应商返回冒充已提交结局。ZH40 的旧响应带有离线 95 分探针，经实际暂停/恢复后不能覆盖新 epoch，调用记录与用量仍保留。

评价器版本 `chinese-public-replay-2`、脚本版本 `authored-experience-transport-2` 增加上述完整性检查。ZH40 的生命周期延迟探针仅在离线实施；真实路由未执行该过程时，不把此例标成完整的迟到响应场景。已提交归档会推进 epoch，评价器通过实际归档 batch 匹配其最终裁判，不将该合法归档误认为缺少裁判。

## 验证记录

首 ZH04 公开 tracer 先因缺少回放模块失败，再经真实 SDK/HTTP 替身、对话、反思、生产裁判与快照通过。全 40 首轮暴露脚本预先标记了尚未执行的交谈；只修回放边界后完成。顺序片暴露回放器在中央结算前取最终快照；改为观察真实结算状态后，ZH39 两种声明顺序各重复两次均保留识破优先。CLI 缺配置守卫先缺少报告而失败，完成 CLI 后通过。

定向测试位于 [test_judge_quality.py](../tests/evaluation/test_judge_quality.py)。不把它们混入真实付费测试，也不因离线报告完成而关闭工单 22。真实中文质量、完整 NPC 自然表达、真实延迟/负载/费用及人工门槛仍未验证。

初次离线交付记录：默认 CLI 完成 40/40 公开回放，40 条证据链有效，技术超时案例仍保留其失败与 pending；单文件测试 6 passed（包括全 40 例、ZH39 两种顺序各两次、缺配置与 MockTransport 路由）。自有三个 Python 文件通过 mypy、Ruff check 与格式检查。完整报告和世界保留在忽略目录，摘要记录实际报告 SHA256；本次没有运行真实裁判，没有质量准确率或达标结论。

完整性修复先用标准 LLM 路由的 MockTransport 初评 0/20 分重现：真实归档且对话为 0/2 时错误报告 `replayed`。修复后两例均保留归档、报告 `incomplete`，独立 CLI 离线响应验证退出码 1；原有 40 例和 ZH39 顺序对照继续执行。修复后重新运行完整 40 例离线 CLI，tracked 摘要由实际 v2 报告生成；旧 v1 报告保留在原运行目录，没有追写版本或证据。

v2 最终检查：单文件 8 passed（原 6 条及 0/20 两条参数化反例）；CLI 40/40 回放完成且全部必需检查点通过，40 条证据链有效；三个 Python 文件的 mypy、Ruff 与格式检查通过。真实模型质量仍未执行。

## 真实联调后的心跳修复（v3）

2026-10-11 的真实裁判试跑暴露了评价工具的客户端失活问题。`artifacts/runtime/judge-quality/live-calibrated-20261011T075802Z/` 中 ZH26、ZH31 都保留为 `incomplete/deadline_exceeded`，最终模拟时间恰为 300000ms，M 仍 pending。ZH26 已有初评 50、独立核验 false 和后评 50 的合法返回，最终关系请求却仅运行约 0.328 秒便取消，后续对话和社会行为未完成。这些观察没有被改写成完成或质量通过。

回放器将可注入时钟按 0.1/0.5 秒推进，租约也使用同一时钟。先前初评与构造等待循环都没有发送心跳，活跃的 TestClient 在数秒现实时间内走完 300 秒租约后被冻结，继续等待也无法完成构造。v3 在两个循环每次推进时钟前，通过带会话鉴权的 `POST /v1/session/heartbeat` 续租，并检查 HTTP 成功；维持原 300 秒租约、失活冻结和取消规则。没有扩大租约或减少必需检查点。

评价器版本改为 `chinese-public-replay-3`，脚本经历版本仍为 `authored-experience-transport-2`。后续回放使用新目录；v2 的原始真实未完成记录与离线报告均保留，不重试原事件或追改历史版本。

新增公开回归分为“初评等待”和“构造裁判等待”两种情况，时间与模型 HTTP 都由外部边界控制，执行实际 `run_evaluation`、公开会话和生产裁判。它们先在无心跳实现上冻结于 300000ms 并报告未完成；有心跳时要求越过 300000ms 后仍完成 ZH26 的两轮对话、反思、候选独立核验、玩家干预、社会行为和当前结算，所有必需检查点与来源链有效。加速等待期限使旧实现数秒内确定失败，不让单测等待真实模式的 90 秒上限。报告继续标记 `live_mock`、`test_transport_fixture` 与 `real_model_quality_executed=false`，没有真实外网调用，也不据此推断模型语义质量。

v3 本地检查：最终两条回归在隔离进程去掉续租后仍重现 2 failed（8.58 秒），没有将无心跳版本写回共享工作树；保留续租的完整评价测试文件 10 passed（22.16 秒），包含原有 40 例、声明顺序、初评提前归档、无配置与默认无外网行为。自有评价源码的 mypy、两个 Python 文件的 Ruff check/format 和三文件 diff 检查通过。真实 v3 复测由根代理另行执行和审查，不能用这次替身响应测试关闭真实质量验收。
