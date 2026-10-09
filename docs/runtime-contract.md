# 首段运行契约

该文档用于并行实现的集成边界；必要变更先同步相关实现者。

## 进程与入口

Python 包位于 backend/choice，Godot 项目位于 game。服务默认只监听 127.0.0.1:8765。后端提供应用工厂 create_app，可注入存储位置和模型依赖以进行公开边界验证。

## 首段 HTTP 契约

- GET /health → {status: ok, protocol_version: 1, ai_mode: unconfigured|live|fixture}。
- GET /v1/catalog → {events: [{template_id, title, description, npc_count}]}。
- GET /v1/events → {events: [事件摘要]}。
- POST /v1/events，输入 {template_id, request_id} → 事件快照。
- GET /v1/events/{id}/snapshot?view=limited|full → 事件快照。
- POST /v1/focus，输入 {event_id, request_id} → 事件快照。
- POST /v1/session/pause，输入 {paused, request_id} → {paused}。
- POST /v1/session/heartbeat → {alive: true}。
- POST /v1/session/shutdown → {saved: true}。
- POST /v1/events/{id}/interventions，输入 {text, request_id} → {request_id, status, message}；未完成该能力前明确 unavailable，不伪造执行成功。

事件快照至少包括 event_id、title、description、outcome、simulation_mode、paused、simulation_time_ms、epoch、revision、m（value、win_threshold、loss_threshold、pending、reason）、npcs、props、dialogue、ai_status。NPC 包含 id、name、role、x、y、activity、color、observable；full 视图才增加 memories、goals、relations、suspicion。坐标采用场景逻辑像素；初始区域建议约 900×600。props 至少包含 id、kind、name、x、y、capacity。

状态通知通过 WS /v1/stream 提供，包含 type、event_id、epoch、sequence、snapshot。首段可先轮询快照作为连接恢复后备；不能让两个来源把旧事件补丁应用到当前视图。

控制接口使用启动时的本地会话凭证；通过 Authorization: Bearer 传递。开发环境可通过 CHOICE_SESSION_TOKEN 注入，正常启动生成临时凭证并由启动器交给客户端，不硬编码固定公开密钥。运行客户端需要能按配置指定服务地址和凭证。

## 模型边界

独立 choice.ai 包提供类型化 ModelResult（payload、usage、provider、model 等）以及 JevDecisionProvider.choose(state, question, options) 与 LLMProvider.complete(role, state, instructions, schema) 异步入口。具体响应类型由适配器维护并向调用方同步。模型适配器不写世界、不假造未配置的模型结果，异常应结构化返回给会话层。

后端与客户端实现必须通过此真实契约联调；不能只各自对着不同形状的 fixture 运行。

## 首段实际接入细节

- 应用工厂：`choice.app.create_app`；服务命令：`python -m choice`；正常桌面入口：`tools/run_game.py`。
- 后端环境：`CHOICE_HOST`（仅回环）、`CHOICE_PORT`、`CHOICE_DB_PATH`、`CHOICE_SESSION_TOKEN`，可选 `CHOICE_TEMPLATE_PATH`。
- Godot 只接收 `CHOICE_API_URL` 和本次 `CHOICE_SESSION_TOKEN`，模型连接配置不传入客户端。
- 启动器使用空闲回环端口避免误连其他服务；同一 SQLite 存档由 OS 锁保护，只允许一个运行中的权威会话。
- 当前目录的 `template_id` 同时标识一个稳定候选；首次入场实例化，再次入场即使请求 ID 不同也返回绑定事件。新候选必须有新身份，不能靠复制请求创建重试分支。
- 快照另含 `session_revision` 与 `focus_event_id`；WS `/v1/stream` 使用相同 Bearer 凭证，默认 limited，可通过 `?view=full` 请求完整显式字段。消息的 `sequence` 随持久提交递增，连接恢复后以完整快照为准。
- CLI 在关闭命令保存完成后优雅退出 HTTP 服务；测试工厂仍可独立验证关闭后的响应，不受 CLI 进程策略影响。

供应商工厂为 `choice.ai.create_providers(AIConfig.from_env())`；应在服务生命周期内创建并关闭，不能按 NPC 每帧重建。只有显式 live 且两边配置完整时才建立真实适配器；fixture 明确独立。结果类型及接入示例见 `tests/providers/README.md`。

以上是本段实际实施选择；不把接口存在解释为后续 NPC、管理员或裁判玩法已经完成。
