# 供应商调用限额

本模块落实工单 11 的供应商边界。以下默认值是可配置的实施参数，不是测得的供应商容量、用户费用预算或约 20 人场景的最终容量验收。原边界回归使用 HTTP MockTransport 和官方 Jev SDK 的可注入 HTTP transport；2026-10-11 用户配置凭证后开始真实联调，结果另记入验收记录。

## 配置

在项目根目录 `.env` 设置 `CHOICE_AI_MODE=live`，以及 `CHOICE_JEV_API_KEY`、`CHOICE_JEV_BASE_URL`、`CHOICE_JEV_MODEL`、`CHOICE_LLM_API_KEY`、`CHOICE_LLM_BASE_URL`、`CHOICE_LLM_MODEL`。地址和模型按实际服务填写，密钥只保留在本地；不要把凭证写入示例、报告或版本控制。两个供应商必须同时配置完整才会启用真实模式。

`ProviderConfig` 保留原来前 6 个位置参数：api_key、base_url、model、timeout_seconds、max_concurrency、max_attempts。新参数使用关键字。`AIConfig.from_env()` 读取下面的共享配置，每个配置都可用 `CHOICE_JEV_` 或 `CHOICE_LLM_` 替代 `CHOICE_AI_` 单独覆盖；空值沿用共享默认。

| 环境变量后缀 | 默认 | 范围与含义 |
| --- | ---: | --- |
| TIMEOUT_SECONDS | 30 | 大于 0、有限、至多 300 秒；整个调用含排队、配额等待与重试 |
| MAX_CONCURRENCY | 4 | 1–64；活跃逻辑调用，包括配额等待和重试退避 |
| MAX_QUEUE_SIZE | 32 | 0–1024；等待活跃调用位置的 FIFO 队列 |
| MAX_ATTEMPTS | 3 | 1–5；首次调用也计一次 |
| QUOTA_WINDOW_SECONDS | 60 | 大于 0、有限、至多 3600 秒；滚动窗口 |
| MAX_REQUESTS_PER_WINDOW | 120 | 1–100000；每次尝试单独计数 |
| MAX_TOKENS_PER_WINDOW | 120000 | 1–100000000；实际用量加仍未知的估算占额 |
| MAX_CONTEXT_BYTES | 64000 | 1–2000000；完整请求 JSON 的 UTF-8 大小 |
| MAX_OUTPUT_TOKENS | 8192 | 1–100000；LLM 输出硬配置上限 |
| DEFAULT_OUTPUT_TOKENS | 1024 | 1–100000；普通角色输出申请，Jev 的输出预约估算 |

LLM 按 `role` 的冒号前缀申请输出：`event_generator` 使用 MAX_OUTPUT_TOKENS；`goodwill_judge` 使用 2048 与 DEFAULT_OUTPUT_TOKENS 中的较大值；完整事实复核 `goodwill_grounding`（不含冒号后缀的审计角色）使用 DEFAULT_OUTPUT_TOKENS 与按本次工作量估算的可见输出中的较大值，见 [事实复核的输出与推理参数](grounding-model-protocol.md#输出预算与有界输入)；其余角色使用 DEFAULT_OUTPUT_TOKENS。所有申请都夹在 MAX_OUTPUT_TOKENS 上限内。`CHOICE_LLM_OUTPUT_TOKEN_PARAMETER` 只允许 `max_tokens`（第三方兼容默认）或 `max_completion_tokens`，每次只发送所选参数，不通过额外生成试探兼容性。OpenAI 已弃用 max_tokens，o-series 需要 max_completion_tokens，该新参数包括可见输出和 reasoning tokens。[官方 Chat Completions 文档](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

模型报告超过申请的 completion_tokens，或报告小于 input/output 已知部分之和的 total_tokens，都会得到 `invalid_response`；有效但因长度停止的 JSON 同样不能成为裁判结果。

`finish_reason` 不是 `stop`（或可见内容不是字符串）时仍为 `invalid_response`，失败码、重试与恢复规则、玩家文案都不变；`ModelFailure.detail` 另记本地组成的技术事实，例如 `incomplete_completion finish_reason=length output_tokens=4096 output_limit=4096`。finish_reason 只取 stop/length/content_filter/tool_calls/function_call，缺失记 `missing`，其他远端值记 `other`，不回显原文；未报告的输出数记 `unknown`。持久用量账目只为 `invalid_response` 保存这类本地 `failure_detail`，`/v1/usage` 与容量报告的逐调用记录因此能区分截断与格式错误；HTTP 错误体摘要仍只留在内存结果和日志中。可移植的质量报告（评价回放的 usage、裁判质量与事实复核审计记录）不包含任何 detail。端点需要支持所选输出参数和现有严格 JSON schema；未知 usage 不能证明实际生成 token 没有越额。Jev 只做有限选项选择，官方 SDK 没有在此路径设置生成输出 token 上限，其输出配置用于预约估算。

完整上下文超过限制时返回 `context_limit`，不发送、不截断、不省略裁判成员或证据。唯一的例外在适配器之外：事实复核按 `CHOICE_LLM_GROUNDING_MAX_SOURCES` 在发送前确定地选择来源，并记录省略数，见 [有界复核输入](grounding-model-protocol.md#输出预算与有界输入)；关系裁判仍收到完整输入。一个完整请求的预约本身超过 token 窗口时返回 `rate_limit`，也不发送。队列满返回 `queue_full`。暂时没有窗口额度的调用会等待，整个调用截止时间到了返回不自动重试的 `timeout`。这些失败消息不含模型内容、原始服务器错误、URL 或凭证。

## 预约、发送与实际用量

每个真实适配器实例有独立的内存窗口，按单调时钟和尝试开始时间计算。完成的尝试在发送时间加窗口长度之后退出账目；仍在等待供应商结果的尝试即使过了窗口也保留预约，直到终结，防止慢响应跨窗口释放出虚假的额度。服务重启会重建窗口，这不是跨进程共享的供应商计费账本。

已活跃的调用按预约到达顺序等待请求和 token 额度，等待者数量受 MAX_CONCURRENCY 限制。队首完整请求暂时无法预约时，后来的小请求也等待，避免持续小调用耗尽大请求所需的额度；因此窗口中可能暂时留有未使用额度。队首预约成功、取消或超时后立即让下一位继续，每次重试重新加入队尾。单请求本身超过 token 窗口仍立即拒绝，不进入预约队列；等待时间仍计入原来的整个调用截止时间。

输入预约使用完整请求 UTF-8 字节数作为 token 估算，加上该调用的输出申请；它包含 state、问题或指令、选项或 schema，不包含 Authorization。该估算刻意保守，但不是供应商 tokenizer 的实测值。收到有效 total_tokens 后以实际值替换预约。只收到部分计数时，保留预约与已知部分之和中较大的值。usage 缺失、响应损坏、连接失败、超时或发送后的取消，都不能当成零费用：未知占额一直保留到窗口到期。

实际报告可以超过原来的估算；模块保留真实值，即使它高于配置窗口，然后暂停后续发送，直到恢复额度。限额因此约束发送准入和后续背压，不能作为供应商账单的金额保证。请求计数表示交给 HTTP 客户端或官方 SDK 的尝试，并不证明供应商已经生成或收费。排队和配额等待期间取消没有发送尝试，也没有留下预约；一旦交给客户端，取消不会被记成未发送。

SDK 重试固定为 0，常规供应商调用由 `Calls` 管理有限重试。429、过载和连接失败遵守有限尝试和 Retry-After；每次重试都重新预约并消耗请求额度。认证、请求/响应校验失败、拒绝和任何超时不在同次供应商调用内自动重试。取消向调用方传播，清理活跃位置和等待队列，同时保留已发送未知占额。`Calls` 的退避期间也占用活跃调用位置，因此退避不会形成额外无界等待任务。

裁判初稿与事实核对每次 `complete` 只发送一次请求；运行时另有一次沿用冻结批次的技术恢复。供应商返回的 Retry-After（包括已解析的 HTTP 日期）会保存为私有 UTC 截止时间，恢复必须同时满足该真实时间门和原有的 5 秒模拟时间门。该会话的裁判与独立核验共享仍有效的供应商等待期限，取最长截止时间；加速模拟时钟、切换事件、新事实、政策变更、暂停或重开都不能提前发送。等待由调度准入检查，不占用网络睡眠任务或会话锁；真实等待到期不会补算离线世界时间，也不会重置恢复预算。旧存档缺少此技术字段时默认没有尚未记录的供应商等待。

已排队的阶段若在执行前遇到共享等待期限，会延期并释放调度位置；未发送不记作供应商失败、请求或用量，也不消耗额外恢复机会。运行时的 draft、review、detection 阶段使用任务局部 `guarded_stage`，每阶段最多一次实际请求，由冻结 collection 统一管理唯一技术恢复；已有真实 HTTP429 回执仍按实际失败及未知用量记录，不能藏成未发送延期。阶段还在供应商内部并发、配额等待完成后，真实发送及尝试记账前再次检查；若此时仍须等待，返还未发送预约与活跃位置。检查先等已返回草稿或审校结果的短记账任务发布截止时间，不在供应商内等待该时间到期。未设置此会话检查的普通角色、组件及直接 detection 调用仍遵守原配置尝试上限。同一 epoch 的冻结 collection 保留已完成的草稿、原始 ID 映射与核验结果，到期只继续未发送阶段。暂停、关闭或重开仍按原取消契约废弃该 epoch 的 collection；不能复用旧草稿进入新 epoch，也不能借此重置同事实与政策的预算，原 M/pending 与持久化账目保留。

取消通过 `ModelCallCancelled(asyncio.CancelledError)` 继续传播，其 `result` 携带安全的用量与估算，`role` 保存实际 LLM 角色，Jev 由外层任务角色补充。队列或配额等待中尚未发送时请求数为零；已发送后的未知用量不能消失。全局调度只将这份取消信息持久记账一次，并标为未采用；生成准备内取消初始裁判时仍记为 `goodwill_judge`，不混为准备任务。超时继续使用 `TIMEOUT`，取消不触发重试或后续模型调用。

## 公开接入

`CHOICE_LLM_SCORING_REASONING_EFFORT` 只控制 `goodwill_judge` 及其冒号后缀角色；
`CHOICE_LLM_GROUNDING_REASONING_EFFORT` 独立控制 `goodwill_grounding` 及其后缀角色。
两者可选 `none`、`low`、`high`、`max`，未设置时不发送 `reasoning_effort`。
非法值在本地拒绝，错误不回显原配置。它们不更换模型，也不改变 NPC、管理员、
事件生成和识破核验请求。供应商接受字段不代表其内部实现已获核实；真实质量须单独评测。
本轮只增加可选配置，默认值和主工作区 `.env` 未改变。

存档政策按当前实际评分/复核角色保存 `configured_reasoning_efforts`：`null` 表示已知未显式发送，
空映射表示旧记录或适配器配置未知。变更后重开需要按既有版本政策接口明确选择今后的口径；
原 M、历史政策和用量不重写。此字段不含凭证或接口地址。

`CompletionProvider.complete(role, state, instructions, schema)` 和 `DecisionProvider.choose(state, question, options)` 的协议签名保持不变。调用不会共享对话、扩充知识视图或混合 NPC 上下文。

`ModelResult.usage` 只保存供应商真实报告的 input_tokens/output_tokens/total_tokens 与尝试数 requests。多次尝试中某项未知，该项累计值仍为 None。尾部新增 `ModelResult.accounting: ModelAccounting`：

| 字段 | 含义 |
| --- | --- |
| estimated_tokens | 该逻辑调用全部已发送尝试最初预约的估算总和；不是实际计费 |
| reported_tokens | 已知 total_tokens 的实际小计；完全未知时为 None |
| unknown_usage_requests | 终结后 total_tokens 仍未知的尝试数；说明实际小计是否完整 |
| omitted_sources | 有界事实复核没有发送的来源条数；完整输入为 0。持久用量只在大于 0 时写入 |

真实适配器提供 `limits_snapshot()`，返回不可变 `ProviderLimitsSnapshot`。`AIProviders.limits_snapshot()` 返回按 `jev`/`llm` 标记的安全汇总；unconfigured、fixture 和自定义替身没有实际适配器账目，返回空映射。

| 汇总字段 | 含义 |
| --- | --- |
| active_calls / in_flight | 活跃逻辑调用 / 尚未终结的 HTTP 或 SDK 尝试 |
| queued / waiting_for_quota | 等待活跃位置 / 已活跃但等待请求或 token 额度 |
| window_requests | 该窗口发送数，加上跨窗口仍未终结的尝试 |
| window_tokens | 实际已知用量加估算占额 |
| reported_tokens | 当前账目已知实际 token 小计；没有已知报告时为 None |
| estimated_tokens | 当前账目尚未被有效 total_tokens 替换的占额 |
| unknown_usage_requests | 当前账目终结后仍未知 total_tokens 的尝试数 |
| max_concurrency / max_queue_size / quota_window_seconds / max_requests_per_window / max_tokens_per_window / max_context_bytes / max_output_tokens | 对应配置上限 |

调用关闭前由上层取消其任务；调用取消后仍可读取安全汇总。限额模块不访问世界、事件存储、玩家输入或其他 NPC 私有状态。角色公平性、事件优先级、后台滞后和持久指标由上层工单后续片段实现。

## 验证边界

`tests/providers/test_limits.py` 经过真实 LLM JSON 请求与官方 Jev SDK 请求，覆盖队列满、并发、滚动请求窗口、token 预约与实际对账、未知 usage、取消、跨窗口慢请求、重试计数、截止时间、超上下文和输出越额。`test_limits_config.py` 验证共享默认、逐供应商覆盖和非法数值。pytest 的全局外网守卫保持启用；完整项目测试留给实施结束时的根代理。真实供应商质量、计费和最终吞吐尚未验证。

## 2026-10-11 本地联调配置

代码默认值未随测量改变。本机忽略入库的 `.env` 已启用 live；LLM 的 DEFAULT_OUTPUT_TOKENS=4096、TIMEOUT_SECONDS=60、MAX_CONTEXT_BYTES=160000、MAX_TOKENS_PER_WINDOW=200000。其余并发4、队列32、最多3次尝试、每60秒120次请求和输出硬上限8192保持原值。Jev 配置保持原值。这是限定试验的本地参数，不是供应商允许额度、费用上限或长期容量保证。

调参依据：180秒真实负载中20人裁判两次在HTTP前触及64000字节上限。只读最终存档重建的完整裁判body为127829字节，加4096输出后的预约为131925；因此单改上下文而保留120000窗口仍会在准入前拒绝。160000加4096小于200000，当前组合至少允许一份这种完整输入进入；共享人物调用仍会竞争同一窗口，等待也计入60秒截止时间。

隔离诊断 `artifacts/runtime/live-full-roster-diagnostic-20261011T082139Z.json` 使用并发1、重试1、无排队的临时profile，保留全部20人、事实、个人记忆与心理证据。真实裁判返回有效M=60和完整20人覆盖，报告47681输入、2376输出、50057总token；费用未知。该诊断不回写M，原数据库SHA256前后相同，不能视为历史失败批次重试成功或多事件吞吐验收。

最终输入距离160000上限尚余32171字节，后续事实和记忆仍会增长。简单去JSON空白也不足以落回原64000上限；任何进一步压缩都须保留所有者、来源和证据含义，不能静默删掉人物或记忆。本轮未实现新的压缩协议。

## 2026-10-11 后续有界配置

完成 600 秒真实 20 人前台加 3 个后台测量后，本机 `.env` 的七项运行参数调整为该次实测配置：Jev 超时 90 秒、每 60 秒最多 180 次请求/600000 tokens；LLM 超时 90 秒、每 60 秒最多 180 次请求/2000000 tokens、完整 wire 请求最多 1500000 UTF-8 字节。原密钥、地址、模型、并发 4、队列 32、重试最多 3 次及输出限制不变。代码默认值仍未提高；这些是本地配置，不是供应商套餐额度或费用上限。

该次实际报告 807 次请求、5758437 tokens，没有超时、上下文超限或无效响应；8 条结束取消均尚未发送。费用未知。相较较低的本地窗口，这套配置减少等待，但会允许更高的调用用量。完整指标和局限记录在 `reviews/phase6-capacity-10min.md`；600 秒测量不代表一小时或无限运行保证。

`9735bb5` 已加入完整关系批次的可逆 ID 编码，不删减成员、经历或关系，canonical 仍保留 2000000 字节硬边界。完整 wire 请求随后受上述独立字节上限与窗口准入约束，字节数不等同于模型 token 数。上下文继续增长仍可能触及边界；触及时保留原有效 M 和技术失败，不截断证据或猜测分值。
