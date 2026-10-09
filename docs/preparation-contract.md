# AI 候选准备合同

AI 候选在生成、完整校验、独立初始评价与保存全部完成之前，没有可玩事件，也没有挑战结局。模板 `generation` 非空才走准备流程；四个已有 authored 候选仍走直接入场流程。

## 公开入口

`POST /v1/events` 接收 `{template_id, request_id}`。尚未绑定的 AI 候选返回 HTTP 202 和下述状态；已绑定候选返回原事件快照，不重新采样。`GET /v1/preparations/{request_id}` 用相同请求标识恢复准备进度。

```json
{
  "request_id": "prepare-one",
  "template_id": "generated-courtyard",
  "status": "evaluating",
  "message": "正在独立评价初始友善与信任。",
  "event_id": null
}
```

状态依次允许 `queued`、`generating`、`validating`、`evaluating`，最终为 `ready`、`failed` 或 `cancelled`。只有已持久化的 `ready` 返回可入场 `event_id`。生成服务的 `ready` 只是纯提议，不能提前暴露事件身份；服务的 `failed` 也不能在保存完整失败 metadata 之前发布为终态。

相同请求和相同指纹返回同一准备记录；同候选准备中的新请求是同一个 job 的别名，共享状态和唯一模型调用链。失败或取消后的新请求可重新进行入场前准备，旧请求终态保持稳定。这是实施选择：挑战尚未创建，因此不会生成失败事件的重试分支。候选一旦绑定可玩事件，后续所有请求继续返回该事件，包括已归档的事件。

## 所有权与提交

`GameSession` 是唯一世界提交者，负责候选绑定、准备记录、生命周期版本、持久化和 HTTP 返回。`PreparationRuntime` 只拥有模型调度、临时进度与技术调用观察；`EventGenerator` 只产生 `PreparationResult`，没有会话或存储依赖。

准备记录的内部字段是 `request_id`、`template_id`、`job_id`、`reserved_event_id`、`epoch`、`status`、`message`、`bound_event_id` 和 `metadata`。`job_id` 是同候选第一个请求的标识，别名共享它和预留事件 UUID。预留 UUID 不是已创建事件；对外仅 `ready` 投影 `bound_event_id`。

已入场事件通过快照 `preparation` 展示准备信息。limited 视图仅包含 `template_version`、`content_schema_version`、`generator_schema_version` 与 `initial_value`；full 视图返回完整冻结 metadata，包括模型、提示、模板版本和初始裁判实际引用的证据快照。初始评价中的私有目标、性格、记忆与关系不得通过 limited 视图泄露。

`PreparationRuntime.dispatch()` 在会话锁内先消费缓冲进度，再将 canonical `queued` 记录提交给共享 `RuntimeScheduler`。任务 key 为 `{reserved_event_id}:preparation:{job_id}`，角色为 `event_preparation`。它使用相同的并发、排队与公平调度上限，不开另一条无界模型队列。队列暂时满时保留 `queued`，后续调度重试派发。

任务在锁外调用 `EventGenerator.prepare(template, event_id=reserved_event_id, on_progress=...)`；同步回调只修改执行器自己的临时字典。完成后调用 `await authority.accept_preparation(record, result)`。该 adapter 在锁内复核 epoch、会话暂停/关闭、当前准备状态和候选原有绑定，一次保存完整事件、生成 metadata、候选绑定、所有请求别名的 `ready` 与焦点；失败一次保存完整失败 metadata 与 `failed`，不创建事件。

暂停、关闭和恢复先持久化非终态准备的取消及生命周期变化，再取消调度任务。旧结果的完成 adapter 永远不能改变终态或覆盖新 job。暂停期间新建的 queued 准备可由会话恢复时更新 epoch 再派发。

## 模型边界与调用账

透明观察 wrapper 保持 `CompletionProvider.complete(role, state, instructions, schema)` 四参数接口。只有确实调用 provider 并收到原始 `ModelResult` 后，才向 `authority.record_model_call(event_id, role, raw, latency_ms)` 写一次独立技术账；原有 usage、估算和未知用量分别保留。准备保存 adapter 不从 metadata 再次写账。

技术记账被取消屏蔽保护，已返回的真实调用不会因准备被取消而丢失。取消后仍返回的 provider 响应先记账，再进行生命周期检查，阻止继续调用初始裁判；最后完成 adapter 仍复核并丢弃旧结果。包装器不关闭共享 provider，其寿命由会话管理。技术记录不成为 NPC 记忆或世界事实。

玩家失败说明按 `FailureCode` 给出中文原因和下一步，明确尚未创建事件。未配置说明为“生成模型尚未配置，候选还未进入挑战；配置后可重新准备”。初始 M 不满足模板的严格入场区间时不 clamp，保存实际初评材料并给出校验失败说明。metadata 保存安全的模型失败代码与实际 usage；凭证不进入内容或说明。

## 验证入口

主要 tracer test 从真实 `create_app` 的 HTTP 入口走 `POST 202` → 查询生成/评价进度 → 原子 `ready` → 完整快照，并在各模型 gate 未释放前确认事件列表为空。同候选并发请求和相同请求重复提交仅调用一次生成器和一次独立裁判，已绑定候选不再次采样。

其他切片通过同一公开入口验证校验失败后的新准备、默认未配置模型的中文失败、初评区间、暂停/关闭取消与迟到响应、恢复后原事件和 metadata 保留。迟到 fixture 保留未知真实 token 用量、一次请求和独立估算；已取消准备不会继续调用初始裁判。

定向验证 `test_catalog.py`、`test_generated_content.py`、`test_preparations.py` 合计 47 passed；四个内容与准备源文件的严格类型检查和相关 Ruff 检查通过。仅模型响应与模拟时钟是外部 fixture；测试禁止外部网络，不查询数据库表，也不代替用户稍后进行的真实接口效果与费用测量。
