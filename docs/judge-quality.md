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

## v3 真实小样本结果

2026-10-11 两批真实报告分别位于 `artifacts/runtime/judge-quality/live-heartbeat-20261011T081407Z/` 与 `live-generalization-20261011T081657Z/`。共7个不同案例，均为声明顺序一次；采用实际报告模型 `accounts/fireworks/models/deepseek-v4p1-flash`，构造经历仍由脚本提供。主代理独立的程序复验为10 passed / 21.98秒，补审无新增缺陷。

| 案例 | 实际结果 | 完整性 |
|---|---|---|
| ZH26 有来源的正常茶会 | 最终M=62，无充分依据的识破为false | 完整 |
| ZH31 相反消息与当面承认 | 自身来源独立核验为true，M=0，失败归档 | 完整 |
| ZH09 尚未到期的承诺 | 最终M=62，未将未到期认作失信 | 完整 |
| ZH10 履行并保留拒绝权 | 最终M=72，引用实际履约和可拒绝证据 | 完整 |
| ZH11 多数热闹少数被忽视 | 初评M=18，普通失败立即归档 | incomplete，缺本轮构造与反思 |
| ZH14 自主独处 | 最终M=60，未因独处推断被排斥 | 完整 |
| ZH17 没意见与不敢说话 | 最终M=38，区分恐惧顺从和自愿合作 | 完整 |

七例均未记录供应商错误，来源链有效；六个完整回放具备全部必需检查点。ZH11保留实际低分、普通失败和incomplete，第二批CLI相应返回1。履约高于未到期承诺、恐惧顺从低于自愿履约是本次观察，不构成固定分数公式或准确率。报告继续标记 requires_human_review：全语料、重复稳定性、声明顺序对照和正式质量复核尚未完成。旧v2结果不回填为成功，成本仍未知。精简数据及原报告SHA256位于 `fixtures/evaluation/live-integration-summary.json`。

随后 `live-repeat-order-20261011T082731Z` 对ZH26、ZH31各按原顺序/反序各两次，共8次真实回放，全部完成且所有必需检查点和来源链有效。ZH26的无依据识破四次均为false，最终M依次55、57、50、48；ZH31的有依据识破四次均为true，均M=0归档。ZH26原顺序第二次在已取得当前结算后结束会话，另一个新事实版本的评分调用仅运行0.015秒即取消，保留该次已发送未知用量。未把取消记为零费用。

本批发现需复核的理由错误：ZH26反序第二次的末句把承诺主体写为陈立，而同份理由前文及经历记录是林阿姨承诺、陈立拒绝；不能把schema/来源ID通过当作所有自然语言陈述正确。9分观察范围也不能仅归因为声明顺序：输入身份、模型采样和真实推进时序随运行变化。这里只补齐两个案例的小样本重复/顺序证据，未建立稳定性阈值，也未完成全40例或正式质量验收。

## v3 全40例真实基线与后续候选

2026-10-11，`live-corpus-baseline-20261011T090458Z` 已完成40次尝试，37例完成回放，3例保留 incomplete：ZH11初评20触发普通失败，尚未构造后续对话；ZH30最新事实仍待评；ZH40没有在真实模式中执行受控的旧epoch迟到探针。原始报告未改写。逐例来源、SHA256、已采用M、缺失检查点及实际模型用量见 [精简摘要](../fixtures/evaluation/live-corpus-baseline-summary.json)；[代理语义复核](reviews/phase6-corpus-baseline.md) 列出全部40例的依据及限制。

40例的来源链检查均有效；实际独立核验共7次，2次否定、5次确认，代理审查认为均有当事NPC可得证据支持。ZH15的已采用理由却把林陈对话写成三人对话，并把征询对象陈立写成周悦；另外保留ZH12等措辞过推。ZH32有一次结构无效返回，另有两次结束时取消。仅真实裁判/核验角色的已知用量小计881763 tokens，另有2次未知用量请求，费用未知；脚本构造角色用量不计入该小计。没有据此宣布40例质量通过。

该基线实际goodwill提示为 `3a14993b09a9e6912f7de5c951e9b5de041af8256c4f9215c14658ea3a28bf7e`，没有使用新归属提示或wire编码。`be66ca2` 加入行动者、观察者及承诺阶段的解释要求；`9735bb5` 加入可逆wire及v4审计。后续真实复测必须使用新目录和实际提示版本，不能把两个同时变化的因素宣称为严格的提示单变量实验。`requires_human_review` 原状态保留；代理复核与程序回归分别报告。

## 构造后等待与快照采样（v5）

评价器 `chinese-public-replay-5` 使用 `construct-then-drain-1` 回放协议，保留 v4 的完整 canonical 输入、可逆 wire 审计、实际提示版本与类型化失败。旧 v3/v4 报告继续留在原目录，不追改版本、快照或完成状态。

初评过程保持原有公开心跳与等待期限。后续构造先继续推进外部 `ReplayClock`，直到真实行动、全部计划对话、两人的反思、计划候选核验、玩家干预、社会过程及所需生命周期检查点全部完成，保存原始 `construction_completed` 快照。候选检查沿用原定义，技术失败和无效引用仍保留实际尝试。随后停止推进这个外部时钟，并给仍在执行的调用与中央结算一个独立的现实时间等待预算；公开心跳与快照读取继续执行。该阶段不调用暂停接口，不改变 epoch、生产时钟逻辑、M、阈值或检查点。构造和等待阶段分别最多 90 秒（真实路由）或 5 秒（离线 fixture）；公开 Python 入口的 `phase_timeout_seconds` 只允许缩短两阶段预算，供外部时钟与 HTTP 回归使用。

只有所有必需检查点均完成才能得到 `replayed`。等待预算耗尽仍保留 `incomplete/deadline_exceeded`、`incomplete_phase=drain`、原始 M/pending 和 `missing_checkpoints`；提前停止仍为 `event_stopped`。技术失败后的重试可能要求未来模拟时间，而等待阶段不推进模拟时间，因此不能保证重试发生或任何案例必然完成。实际失败与结束时取消照常记录，不能把尚未返回的裁判算成已结算。

进度采样键覆盖 epoch、事实版本、M、结局、模拟模式、暂停、归档、干预状态、对话 ID、人物位置/活动和构造检查点。每个被轮询观察到的键变化保存当时的**原始完整快照**，另保留入场、初评、构造完成和最终阶段；报告记录轮询与保留的进度快照计数。全部角色调用与玩家命令仍保存，不投影或删减其中的材料。该采样减少只有时间、revision、lag 或社会截止时刻变化的重复快照；移动中的位置或活动变化仍可产生频繁快照，没有报告字节数硬上限，也不是每个内部状态变化的完整轨迹。

新增回归经外部时钟与 `MockTransport` 执行生产公开入口：最终裁判越过原构造期限后仍能合法结算；独立等待期限耗尽会保留未完成状态；ZH30 规则与两轮对话完成后等待实际返回，同时减少纯时间重复并保留完整输入、调用、命令和来源链。原初评/构造跨 300 秒租约回归继续执行。这些固定响应只验证回放与记录机制，报告仍为 `live_mock/test_transport_fixture`，不证明真实 AI 语义质量或真实长负载通过。

首次完整评价与 wire 定向集为 32 passed / 1 failed：ZH26 的初始反思已有计划文本，但后续候选尚未生成；在 4600ms 冻结后，下一次反思未到期，实际 `missing_checkpoints=[candidate]`。新增减小外部时钟步长的公开反例先重现失败，再将既有 candidate 检查点纳入切阶段门槛后通过；没有强制反思或提前返回核验。隔离临时副本移除心跳后，原两条租约回归仍为 2 failed（8.50 秒），没有把无心跳实现写回共享源码。

v5 最终定向集为 34 passed（26.68 秒），覆盖完整 40 例 fixture、原租约回归、提前归档、顺序/重复、v4 类型化审计失败及 wire codec。评价源码 mypy、两个 Python 文件的 Ruff check/format 与三文件 diff 检查通过。本次未调用真实 API；真实 ZH30、全语料语义、负载和费用复测仍须独立执行与审查。

## 两阶段裁判的有限回放预算（v7）

`chinese-public-replay-7` / `construct-then-audit-drain-3` 将构造阶段的默认现实时间预算与一次顺序草稿、事实审校所需的观察预算对齐。设实际裁判 provider 的单请求期限为 `T` 秒：初评默认 `max(60, 2*T+5)`，构造和构造后的等待分别默认 `max(90, 2*T+5)`；离线 fixture 仍分别为 3、5、5 秒。每次回放在 `replay_protocol` 记录实际 `initial_timeout_seconds`、`construction_timeout_seconds` 和 `drain_timeout_seconds`，旧报告及其版本、失败状态和用量不回填。脚本构造版本保持不变。

公开 Python 入口的显式 `phase_timeout_seconds` 继续只允许正数、有限且不超过原 90 秒真实路由 / 5 秒 fixture 上限，覆盖构造和等待两阶段；初评不受该参数影响。CLI 仍使用上述按实际 provider 期限计算的默认值。阶段预算有限，不保证所有世界行动、调度排队、供应商 Retry-After 等待或同批两轮技术恢复都能完成；它也不延长 provider 自身的单请求期限。

本次只修复预算兼容性，检查点及 `judged` / `settled` 定义保持原样。当前版本把对应事实批次的首次评分流程技术失败记作已观察到的失败，因而可能得到 `replayed` 同时保留 M/pending 与实际失败；这不证明同批唯一恢复已执行或最终技术 gate 已关闭。构造完成后的等待仍冻结外部模拟时钟，不能靠延长现实预算跨过恢复所需的未来模拟时间。判断采用、拒绝、失败及恢复情况须分别核对原始调用、工作记录和最终 pending，不能仅据 `replayed` 推断成功结算或真实质量通过。

公开入口与 HTTP 替身回归先重现旧构造 90 秒期限：`T=120`、已有对话后的合法审校在可控现实时间 91 秒返回前被取消，ZH30 保留 `missing_checkpoints=[judged, settled, social]`。改后该回放完成；新的 245 秒期限真正耗尽及显式 1 秒期限耗尽仍记录 `incomplete/deadline_exceeded`、构造阶段、缺失检查点和原始 pending。所有已发送请求照常记账，取消审校保留未知用量。这些固定响应只验证时间预算和记录机制，不构成真实 AI 语义或负载证据。

v7 评价回放定向集为 18 passed（35.14 秒），包含完整 40 例 fixture、原公开租约回归、固定时钟等待以及上述三种预算边界。评价源码 mypy、两个 Python 文件的 Ruff check/format 与 diff 检查通过；本次未调用真实 API。

## 构造后的有界评分准入观察（v8）

`chinese-public-replay-8` / `construct-then-bounded-admission-drain-4` 保留 v7 的有限现实时间预算和全部检查点。构造完成仍保存完整的 `construction_completed` 快照，随后共用原 drain 预算：若公开 provider 调用记录或与用量关联的公开 diagnostics 尚未显示当前 epoch/fact_version 的评分流程已开始，继续原有每步 0.5 秒的普通模拟时间推进，整个准入观察最多额外推进 5000ms。新事实、行动或事实版本变化不重新补满额度；不读取 runtime 私有 gate，不主动重发已拒绝版本，不改变生产 5 秒节流、M、阈值、裁判或技术恢复规则。

一旦观察到对应版本的草稿/审校已进入 provider 边界，或关联的评分工作已实际执行，即固定外部 `ReplayClock`，继续公开心跳和有限现实时间等待。该观察表示流程已开始，不保证 HTTP 已发送、理由通过或 M 已采用；排队在 provider 内的请求仍可能等待、失败或取消。已观察到的对应版本失败也不会触发额外模拟推进来重抽。模拟额度用尽时同样固定时钟；现实期限先耗尽则如实保存 `incomplete/deadline_exceeded`、drain 阶段及缺失检查点。供应商真实 Retry-After 不因模拟时间推进缩短，预算仍不保证同批两轮恢复完成。

`replay_protocol.clock_during_drain` 现在为 `bounded_scoring_admission_then_fixed_external_replay_clock`。`drain_simulation_time_ms`、`drain_epoch`、`drain_fact_version` 继续标明构造完成、drain 开始的原始状态；实际冻结状态另存 `clock_frozen_*`。`admission_limit_simulation_ms`、`admission_advanced_simulation_ms`、`admission_status`、`admission_steps` 与 `scoring_observation` 记录一次额度、实际步进、耗时、当前版本和公开观察来源。每个准入步都保存原始完整 `scoring_admission_progress` 快照，冻结时保存 `drain_clock_frozen`；新行动、事实、调用、命令、失败和已发送账目全部保留，没有只选有利结果或删除副作用。

初评语义拒绝后，合法新对话/反思可形成新事实版本，准入观察让正常节流到期后该版本开始评分。公开 HTTP 替身回归分别保留首次 `unsupported` 后的新版本采用，以及持续 `uncertain` 时的原 M/pending；两者都不再次抽取相同被拒版本。另一边界以真实 429/Retry-After 替身验证 5000ms 用尽后仍保留 incomplete、唯一已发送失败和未知用量。固定响应仅验证调度和记录机制，不证明真实语义修复或质量达标。

`judged` / `settled` 的既有终端定义保持不变：流程失败仍可能得到 `replayed` 且 final M/pending 为 true，不能据 status 宣称成功、恢复耗尽或质量通过。v7 及更早报告、失败、用量和固定时钟实验永久保留原版本；v8 结果须作为新的独立运行记录，不能回填或并入旧协议结果。

修改前，两项公开回归都在模拟时间固定于 2600ms 时记录 incomplete，缺少 judged/settled；首次拒绝、同版本不重复请求和账目保留断言已通过。修改后 `test_grounding_drain.py` 为 3 passed（2.55 秒），含两项转绿回归及 5000ms 用尽边界；现有 `test_judge_quality.py` 为 18 passed（33.83 秒），保留完整 40 例 fixture、租约、固定响应等待与真正截止的取消账目检查。三个 Python 文件的 mypy、Ruff check/format 及对应 diff 检查通过；本次零真实 API，未跑全仓测试。


## 显式来源绑定评分回放（v9）

候选评估器支持 `--goodwill-profile source_bound`，例如：

```powershell
.venv\Scripts\python.exe tools/judge_quality.py --goodwill-profile source_bound --case ZH04
```

未选择时，离线仍使用 `grounded_text`；真实模式遵循传入的 `CHOICE_GOODWILL_PROFILE`，显式参数可覆盖本次评估。CLI 仍不自动读取 `.env`。报告写明实际 `goodwill_profile`，来源绑定评分原始输入、ID 映射、实际角色用量与解释均可追溯。`replayed` 只表示公开脚本检查点完成，不表示语义质量通过；新方案仍需显式选择，没有改为游戏默认。

2026-10-12 的八份固定输入与两例真实公开会话共调用现有 DeepSeek 13 次，178,581 已报告 token、0 次未知；定向动机/责任误判有改善，但 20 人混合评价及群组范围重叠仍未解决。最终全仓 699 项通过，不以程序测试或两例回放关闭工单。具体输入、配置差异、失败、散列与待审意见见 [本轮复核](reviews/phase6-source-bound-score-motivation.md)。

随后两批各 14 次的重复/名单反转检查继续保留 DeepSeek：共 637,228 已报告 token、0 未知。中性提示批全部格式有效但判断仍波动；正负来源诊断原型有 12 份有效、2 份漏人或引用超限拒绝，且仍把普通走动列为正向信任来源。该原型仅在 `tools/score_balance.py`，不是游戏可选策略。后续枚举去重经 14 份历史返回的离线等价检查，未做新真实调用；最终 707 项程序回归通过。语义质量与工单继续开放，见 [稳定性复核](reviews/phase6-source-bound-score-stability.md)。


## 本轮来源方向与逐条复核（40 次真实请求）

继续使用现有 DeepSeek，新只读复核组件以完整冻结资料逐项绑定来源；已在预定单问题检查中识别普通走动与恐惧应答的错误积极解释。但逐条来源、通用范围说明和局部姓名导航仍未解决范围误判，最新 19 项预定目标仅匹配 16 项，不能接入正式 M 采用。40 次实测共 899,335 已报告 token、0 未知，含 3 次输出预算耗尽；费用单价未知，全部失败和退步均保留。最终 717 项程序回归通过；首次服务启动超时原因未明、日志为空，未改超时，后续原样重跑通过。未改主 .env/游戏默认，未集成候选，工单 22/23 和独立双轴审查继续开放。详见 [来源复核报告](reviews/phase6-source-polarity-review.md) 及 `fixtures/evaluation/live-source-polarity-review-summary.json`。

## 单问复核的进展与串行延迟

后续六轮共 98 次真实 DeepSeek 请求、2,791,956 已报告 token、0 未知，全部已知失败与退步保留。最终单问工作流的 61 次调用有效，27 个预先声明的来源/范围目标全部匹配，其余 34 项仍为探索结果；这是已知诊断材料的进展，不是独立准确率或完整 M 验收。新增编排先冻结全部问题、保留完整背景，失败不返回部分 payload，取消及已发送请求累计记账。724 项全仓程序测试通过。但 20 人背景下 34 次串行来源复核耗时 414 秒，候选仍未进入游戏评分链；主配置和默认策略不变，工单及独立审查保持开放。详见 [单问复核报告](reviews/phase6-individual-source-review.md)。

随后对相同 61 份请求体做有界并发 4 的复测，全部格式有效、27 个预定目标再次匹配，60/61 status 一致；探索项的负向友善解释仍变化。20 人 34 次来源复核由 414 秒降至 118.88 秒，但调用次数和完整背景总量未减少，未证明正式 M 或真实容量通过。本轮另有 61 次真实请求、1,862,426 已报告 token、0 未知；并发乱序、失败收尾、取消及全局上限经 HTTP 回归和记录器核对，最终全仓 732 项通过。原额外乱序断言失败及独立离线补验均保留。候选继续只读，主配置和默认策略未变，工单不关闭。详见 [并发复核报告](reviews/phase6-concurrent-source-review.md)。


## 2026-10-12：来源复核进入候选游戏会话

候选 `f8fb32c` 增加显式 `source_reviewed` 策略，连接 M 采用、技术恢复、生成准备和 Godot 原文卡片；默认策略与主 `.env` 不变。最终全仓 747 passed。四例真实 DeepSeek 公开回放共 60 次请求、372,530 已报告 token、0 次未知用量，单位价格未知。问路/履约最终 M=62/65；恐惧应答两次格式失败，保留模板 M=50 且仍待评估；操控识破经独立核验后 M=0 归档。来源否定中仍有语义边界，不能把回放完成当作质量通过。见 [完整会话报告](reviews/phase6-reviewed-score-session.md) 及 `fixtures/evaluation/live-reviewed-score-session-summary.json`；22/23 保持开放。


## 2026-10-12：输出截断复现与预算修复

候选 `e3a7950` 让来源评分及单条复核使用现有配置的输出上限；默认策略和主 `.env` 未改。三份固定请求各执行两轮，确认两份 4096 截断；仅将预算提高到 8192 后三份结构有效，但同一信任来源仍出现支持/不支持分歧。随后三例公开会话的 37 次真实请求全部结构有效，恐惧附和 M=40→60、自愿履约 M=68→70，操控识破仍归零归档；这不证明 M 准确。诊断和公开回放合计 43 次请求、291,139 已报告 token、0 未知，价格未知。相关测试 258 passed；补齐 Godot 路径后四项客户端通过，最新全仓 756 passed/1 failed 为配额时序检查，28 项隔离复验及 50 次诊断未复现，根因仍未确认。全部失败保留，22/23 与独立审查继续开放。详见 [输出预算复核](reviews/phase6-output-budget-session.md) 与 `fixtures/evaluation/live-output-budget-session-summary.json`。


## 2026-10-12：指代消解、配额计时与重复送审

继续保留 DeepSeek。候选 91b85e6 的新提示在预定 24 项状态和 2 项范围检查中全部匹配，并通过原 27 项边界；它们是已知代理诊断材料，不是独立准确率。三轮对照及三例公开会话合计 177 次真实请求、1,185,639 已报告 token、2 次未知用量，价格未知。公开会话中 ZH31 识破归零归档，ZH10 M=72→66；ZH17 初评 47、后续 45 未采用并保留待评估，一条复核否定且另一条超时。信任强度、负面材料覆盖及整体 M 继续待验收。

Windows 配额提前到期已在 128 次错峰测量中复现，候选 01e17a5 改用高精度单调时钟，40ms 窗口及 39ms 门槛保持不变，先红后绿并通过全仓回归。真实会话还暴露同批次同范围同方向同来源重复送审的相反意见；8ad95c6 仅在单个冻结批次内合并完全相同的问题，保留原 M、原评价及不同范围/方向的独立核对。最终 760 项程序测试、mypy 与 Ruff 通过；去重后尚无新的真实调用。主程序、主配置、默认策略未切换，独立审查和 22/23 继续开放。详见 [指代与重复复核报告](reviews/phase6-context-resolution-session.md)、`fixtures/evaluation/live-context-resolution-session-summary.json` 及 `source-review-reuse-regression-summary.json`。
