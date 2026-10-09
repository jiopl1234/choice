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
