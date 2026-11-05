# 事实复核的输出与推理参数

用户已选择保持 `.env` 的 DeepSeek 模型。事实复核和其他角色继续使用该模型，不自动改为实验对照模型。

`CHOICE_LLM_GROUNDING_REASONING_EFFORT` 可显式设为 `none`、`low`、`high` 或 `max`；默认留空，维持供应商默认行为。只有 `goodwill_grounding` 请求携带该参数，普通评分、对话、反思和管理员请求不受影响。它不会增加重试次数、输出上限或请求配额，也不会改变严格响应校验。完整请求仍先经过大小和凭证检查，再计入同一供应商配额。

[Fireworks 的 Chat Completions 文档](https://docs.fireworks.ai/api-reference/post-chatcompletions)（2026-10-11 查阅）说明 DeepSeek V4 可使用 `reasoning_effort`，其中 `none` 关闭思考；[DeepSeek 官方文档](https://api-docs.deepseek.com/guides/thinking_mode/)也记录相应控制。具体默认档位取决于接口，不能跨供应商照搬。当前网关模型别名不构成上游身份或参数生效的验证，是否可用以实际请求及响应证据为准。

同日复查 Fireworks 文档，其 DeepSeek V4 默认档位列为 `low`。因此，当前网关下显式 `low` 与省略该字段的对照，只能报告实际请求和观察结果，不能预称降低了实际推理强度，也不能由一次差异推断网关默认档位。`none` 的结构化 16 例虽均返回完整响应，独立复核仍发现误放、误拒及错误引用；见 [结构化对照记录](reviews/phase6-grounding-structured.md)。该配置未作为生产默认。

此前冻结的 DeepSeek 组件批次在单个 20 人案例中返回 HTTP 200、`finish_reason=length`、8192 个输出 tokens、空的可见内容，严格客户端保留了 `invalid_response`。这说明该次没有完成有效输出，不能当作正确拒绝或据此替其他历史失败定因。调参实验只在独立进程执行，保留全部失败、完整输入、原标签和用量；没有验证依据前不修改项目 `.env`。

## 无损成员引用导航

`grounding_input` 增加 `member_reference_index`，每个 canonical 成员按原列表顺序保留一行：`name` 是原姓名，`draft_references` 是实际 `dict(output_reference_legend)` 中值精确等于该成员 `npc_id` 的全部 alias，`member_path` 是相对于 canonical 输入的 `/members/i`。没有匹配 alias 时保留空列表；重名成员仍各有一行，非成员 alias 不借用，不按短号、`person` 编号或人物顺序推测身份。此字段只提供导航，不推断事实、关系、态度或结局。

原 `canonical_input`、完整 `draft.reason`、草稿引用与 `draft_reference_legend` 保持原样，输入材料不因生成导航而被修改。提示文本、响应 schema、validator、模型、预算和 effort 档位保持不变。输出引用仍必须落在原 canonical 的真实证据或成员材料：新增导航不是可接受的证据来源，不接受 `/member_reference_index/...` 或 `/canonical_input/...` 前缀，不接受不存在的关系路径，也不借导航修正错误 ID。

离线公开 HTTP 替身回归先出现 2 项缺字段失败，改后专属定向集为 27 passed（0.68 秒），覆盖逆序 20 人、不同短号与人物编号、多个 alias、实际字典覆盖、重名、空 legend 及上述严格拒绝边界。连同现有审计工具测试的定向集为 53 passed（4.41 秒），mypy、Ruff check/format 与 diff 检查通过；这些测试只验证传输和协议，不证明模型事实判断改善。

冻结原 16 例逐一比较，新增输入只多 `member_reference_index`，其余三个原字段完全相等，3 人或 20 人名单全部保留。按原请求的 UTF-8 JSON 序列化，输入增加 331–2049 字节，HTTP 请求体增加 369–2291 字节；新增后最大请求体 172086 字节，原批次配置上限为 1500000 字节，没有扩大该上限。原语料 SHA256 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98` 与原报告 SHA256 `20e84c186bf9b7264c77efd900b0b6791548d90df103505a03802d456c7e228e` 前后不变。此比较只核对已有冻结输入的增量，没有新模型调用、token 或费用测量，也没有修改原标签、失败或结论。

## 完整记录路径导航

`grounding_input` 追加 `source_reference_index`，把原记录 ID 映射到该记录在 canonical 输入中的全部路径。按原 evidence 顺序遍历，再按原成员和各成员 memories 顺序遍历；重复 ID 保留多条路径，不按草稿引用过滤，不只保留第一处。每条路径都指向原 `/evidence/i` 或 `/members/i/memories/j` 记录且其 ID 与索引键一致。`source_ids` 中的上游来源标识若不是实际记录 ID，不会生成路径。

该字段只提供记录位置，不新增事实或别名，也不替代材料。原 `canonical_input`、`draft`、`draft_reference_legend` 与 `member_reference_index` 全部保持原样，提示、响应 schema、validator、模型、预算和 effort 不变。`/source_reference_index/...` 不是可接受的证据路径；既有导航前缀、`/canonical_input/...` 前缀、不存在的材料路径及错误 ID 仍失败，不通过导航自动修正模型响应。

公开 HTTP 回归先出现 2 项缺字段失败；改后 grounding 与审计工具定向集为 57 passed（5.06 秒），在原 53 项基础上覆盖正逆序完整记录、同一 ID 的四处位置、未引用记录、上游来源不造路径及新增导航不能充当证据。所有索引路径解回原 canonical 后 ID 一致，原树与完整理由未变。两个 Python 文件的 mypy、Ruff check/format 与 diff 检查通过。本次未调用真实 API，也未读取或修改 8 例留出标签。

离线逐一比较已冻结的 member-index 16 例，新输入只多本字段，原四字段完全相等。其 3 人或 20 人输入分别包含 11、21、23、161 或 208 个记录位置；本批没有重复记录 ID，重复位置的保留另由公开回归验证。紧凑 UTF-8 JSON 输入增量分别为 859、1760、1968、13834、17911 字节；沿原实际序列化方式，输入增量范围为 882–18328 字节，HTTP 请求体增量为 928–19162 字节。新增后最大请求体为 191273 字节，原配置上限 1500000 字节未扩大。字节数不等于 token 或费用；新增实际用量、延迟与语义质量尚未测量。

上述冻结报告 SHA256 `150261f9a5087478b5dc13b13198c828dc12d91fe8311c30b84178609eedb18d`（2907923 字节）与原语料 SHA256 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98` 前后保持。原失败、标签和报告不改写，导航传输回归不构成模型质量通过证据。

## 输出预算与有界输入

2026-10-15 的 main 试点中，8 次 `goodwill_grounding` 全部 `invalid_response`，每次都报告恰好 4096 output tokens（当时的申请上限）；同一 20 人事件的复核输入随历史从约 61k 增到 100k tokens。当时账目没有 finish_reason，截断只是假设。本节三项改动都没有用真实模型验证，不能证明复核因此恢复可用，也不改变提示、schema、模型、effort 或默认 `grounded_text`。

**截断可诊断。** 非 `stop` 完成仍为 `invalid_response`，另在技术 detail 和持久用量 `failure_detail` 中记录 `finish_reason`、报告的输出数与本次申请上限，见 [供应商调用限额](provider-limits.md)。下次运行可以直接区分“因长度停止”与“完成但格式或来源无效”。

**输出预算随工作量。** 复核输出按原稿逐段复制 quote，并给每段来源路径、basis 和 status，所以长原稿和大名单需要更多输出。完整复核角色 `goodwill_grounding` 申请 `max(DEFAULT_OUTPUT_TOKENS, 估算)`，仍受 MAX_OUTPUT_TOKENS 硬上限约束。估算只来自响应契约：总结 512、每个分句 256（按句号、分号、逗号等切分，最多 128 段）、原稿每个字符 1（quote 原样复制）、每个评分成员 8。单句 3 人复核仍申请原默认值；带冒号后缀的审计角色、关系裁判和其他角色不变。常数是契约推出的余量，不是实测输出；若供应商把推理 tokens 计入 completion tokens，可见输出估算不包含这部分，仍需由 DEFAULT/MAX 配置提供余量。更大的申请也会增大配额预约。

**有界复核输入。** `FactGroundingReviewer` 按 `CHOICE_LLM_GROUNDING_MAX_SOURCES`（默认 256，范围 1–1000000，只读 LLM 前缀）限制一次复核收到的来源条数。来源指 `/evidence` 和各成员 `memories` 中的记录；成员本身及其 goals、relations、needs 不删减。超过上限时按确定规则选择：

1. 必留：初稿 `evidence_ids` 引用的全部记录，以及理由正文按 wire 别名或原 ID 点名的记录（`restore_response` 只改写 ID 字段，理由里仍是别名；同一 ID 的所有位置），再加这些记录经 `source_ids` 可达的记录（传递闭包）；每个评分成员的 `private_context` 记录。必留来源本身超过上限时全部保留，其余全部省略。
2. 余下名额按 `simulation_time_ms` 从新到旧补足，同时间时取列表中较后的记录。
3. 保留记录维持原列表顺序；`source_reference_index` 按有界输入重建，`member_reference_index`、draft 与 legend 不变。

省略发生时请求顶层增加 `"source_bound": {"kept_sources": K, "omitted_sources": N}`；未超过上限时请求与原来逐字节相同，没有该字段。复核结果的 `ModelResult.accounting.omitted_sources` 记录 N，裁判工作流合计草稿与复核；持久用量记录在 N>0 时写 `omitted_sources`，容量报告的逐调用记录可以直接显示。模型返回的 evidence_ids、evidence_paths、checks 及 `_valid_checks` 都对实际发送的有界快照校验：只在完整输入中存在的路径、被省略记录的 ID 都是 `invalid_response`。传输 wire 仍对这份有界快照无损编码，类型化 ID 枚举只含保留记录。

默认 256 高于冻结复核语料的最大来源数（208），因此既有审计材料与 20 人冻结案例仍得到完整输入，这个上限只截住更长历史的增长。每条记录文本最多 4000 字符，所以条数上限也限制了字节上限，但不等同于 token 上限。

已知局限：一是省略的来源中如有与原稿矛盾的材料，复核看不到，可能误放；二是原稿如实写“本批未记载”某事时，复核只能确认有界输入中未记载，提示仍称输入为完整冻结材料，省略只由 `source_bound` 数据标明，模型是否据此谨慎判断未经验证；三是未被引用的旧来源若恰好是支持依据，可能导致误拒。按时间选取不等于按相关性选取。持久政策目前只记录 effort，不记录该来源上限，运行中改变上限只能从逐调用的 `omitted_sources` 看出。以上设计尚未用真实模型运行验证，须用冻结或真实长历史批次另行评估误放与误拒。
