# 事实复核的输出与推理参数

用户已选择保持 `.env` 的 DeepSeek 模型。事实复核和其他角色继续使用该模型，不自动改为实验对照模型。

`CHOICE_LLM_GROUNDING_REASONING_EFFORT` 可显式设为 `none`、`low`、`high` 或 `max`；默认留空，维持供应商默认行为。只有 `goodwill_grounding` 请求携带该参数，普通评分、对话、反思和管理员请求不受影响。它不会增加重试次数、输出上限或请求配额，也不会改变严格响应校验。完整请求仍先经过大小和凭证检查，再计入同一供应商配额。

[Fireworks 的 Chat Completions 文档](https://docs.fireworks.ai/api-reference/post-chatcompletions)（2026-10-11 查阅）说明 DeepSeek V4 可使用 `reasoning_effort`，其中 `none` 关闭思考；[DeepSeek 官方文档](https://api-docs.deepseek.com/guides/thinking_mode/)也记录相应控制。具体默认档位取决于接口，不能跨供应商照搬。当前网关模型别名不构成上游身份或参数生效的验证，是否可用以实际请求及响应证据为准。

同日复查 Fireworks 文档，其 DeepSeek V4 默认档位列为 `low`。因此，当前网关下显式 `low` 与省略该字段的对照，只能报告实际请求和观察结果，不能预称降低了实际推理强度，也不能由一次差异推断网关默认档位。`none` 的结构化 16 例虽均返回完整响应，独立复核仍发现误放、误拒及错误引用；见 [结构化对照记录](reviews/phase6-grounding-structured.md)。该配置未作为生产默认。

此前冻结的 DeepSeek 组件批次在单个 20 人案例中返回 HTTP 200、`finish_reason=length`、8192 个输出 tokens、空的可见内容，严格客户端保留了 `invalid_response`。这说明该次没有完成有效输出，不能当作正确拒绝或据此替其他历史失败定因。调参实验只在独立进程执行，保留全部失败、完整输入、原标签和用量；没有验证依据前不修改项目 `.env`。
