# Jev 仓库与资料核验

核验日期：2026-10-09。按用户要求使用已安装的 AnySearch CLI 检索，并读取官方文档及仓库 README；以下为资料核验，不是运行或压测结果。

## 1. 推荐接入方式

推荐官方 Jev 异步 SDK 配合项目自己的队列、限流、角色信息隔离和状态提交层。JevTown 可参考 NPC 组织与模型分工，但不直接作为 Godot 后端。没有从本轮核验结果中确认一个能直接满足全部玩法、安全修改和并发要求的 Godot 一体化仓库。

| 仓库 | 本轮确认的用途 | 对本项目的适用方式与限制 |
|---|---|---|
| [typesafe-ai/typesafe-sdk-python](https://github.com/typesafe-ai/typesafe-sdk-python) | 官方 Python 同步/异步客户端；结构化判断调用 | 首选接入层，适合本地 Python 服务；不包含世界状态、NPC 记忆、游戏调度或存档 |
| [typesafe-ai/typesafe-sdk-js](https://github.com/typesafe-ai/typesafe-sdk-js) | 官方 JS/TS SDK，支持类型化调用 | 若后端改用 Node/TS，这是直接替代方案；不需要为并发同时部署两种 SDK |
| [NevaMind-AI/JevTown](https://github.com/NevaMind-AI/JevTown) | Jev 选择行动，LLM 处理语言和记忆的多角色模拟示例 | 可研究其分工和循环；基于浏览器/PixiJS，需要迁移到 Godot，不能视为经过本项目规模验证的服务 |
| [cobanov/awesome-jev](https://github.com/cobanov/awesome-jev)、[hellogumbo/awesome-jev](https://github.com/hellogumbo/awesome-jev) | 生态资源目录 | 用于继续发现项目，不作为性能、安全或兼容性证明 |

JevTown README 将项目标为 MVP，默认 5 名角色，可配置到 50 名，并设置每次运行 2,000 次调用的保护限制；这些是示例配置，不是本游戏的 NPC 上限或游戏规则。README 仍指向 `feat/jev-demo-solarium` 示例分支，实施前应核对分支与具体提交。其代码标注 MIT，第三方资产需单独核对许可。[JevTown README](https://raw.githubusercontent.com/NevaMind-AI/JevTown/main/README.md)

## 2. Jev 的能力边界

Jev 是 TypeSafe 的 System One 类型化判断模型，适合在给定状态下回答受限问题。Choice 用于有限选项，Noul 用于二元判断，Score 用于有序等级。它不能直接生成角色台词、复杂干预方案或自由文本记忆，因此需要和 LLM 配合。[API 文档](https://docs.typesafe.ai/api)

一次请求可以包含同一 state 上的多个独立问题，减少重复上下文；这不是跨 NPC 隐私的通行证，也不能把依赖前一个答案的问题当作独立问题一起执行。问题 key 不是语义提示，应在正文明确对象。Choice 最多 255 个选项，Score 使用 2–10 个有序等级；不能把等级概率加权结果直接理解成客观的精确友善度。[API 文档](https://docs.typesafe.ai/api)、[Fan-out 模式](https://docs.typesafe.ai/patterns/fan-out)

官方描述了数字处理、无关上下文、提示注入和选项顺序等局限。中文内容需要单独验证，不能从英文示例直接推断游戏中理解动机和识破操控的可靠性。[模型局限](https://docs.typesafe.ai/model-jaggedness/jev-1.13)

## 3. 本次读取的官方参数

下表是核验日文档中的参数，可能变化，也不是对具体账户或本项目的性能承诺。上线前应再次核对账户配额与模型标识。

| 项目 | 文档列出的值 |
|---|---|
| 模型 | `jev-1.13.0` |
| 当前别名 | `jev-latest`、`jev-preview` 当时均指向该版本 |
| 输入价格 | 每 100 万输入 token 0.042 美元 |
| 输出价格 | 免费 |
| 速率 | 80 请求/秒，100K token/秒；需结合实际账户与服务情况 |
| 上下文 | state 加全部 questions 合计 64K；state 加最长单个 question 为 32K |
| 输入模态与语言 | 文本；英语更强，中文等语言须验证 |

以上参数来源：[官方模型页](https://docs.typesafe.ai/models)。Jev 价格不包含本游戏使用的通用 LLM、重试、存储或其他服务费用。

建议锁定显式模型版本，而不是让浮动别名更新后悄悄改变同一事件的裁判口径。每个事件保存评分原则、提示词及模型版本；升级需进行中文固定样本回归，不能直接替换所有进行中的事件。

## 4. 异步与高并发落地

Python SDK 提供 `AsyncTypeSafeClient`，官方用法包含 HTTP/2 选项、自定义 HTTP 客户端、超时与重试配置。实施时锁定 SDK 版本并以该版本接口为准，不复制旧教程假定底层客户端参数永远相同。[Python SDK 用法](https://docs.typesafe.ai/sdk/python/usage)

需要本项目自行完成的部分：

1. 事件与角色分队列；限制同时在途数量、请求速率、token 速率。
2. 同知识范围合并问题；不同 NPC 保持私有上下文隔离。
3. 串行提交状态；废弃过期模型结果，防止重复执行。
4. 统一有限重试；区分 401、422、429、529 等错误类别，遵守服务端等待提示。
5. 记录每个角色和事件的用量、等待、超时、成本及后台滞后。

异步只让等待期间可以处理其他工作，不会提高供应商许可的速率。并发数不能简单等于“请求/秒”；输入长度和响应时间同样影响容量。相关请求与错误结构见 [官方 API](https://docs.typesafe.ai/api)。

## 5. 还没有验证的内容

- 约 20 人中文事件的平均和高分位延迟、可玩等待时间、真实费用。
- 中文日常场景的 M 稳定性、对恐惧顺从的区分能力、识破误判率。
- JevTown 分支在目标机器上的可运行性，以及其默认循环在本玩法上的适用程度。
- 任一本地替代项目与原始 Jev 的质量等价性；未确认可直接自托管原版模型权重。
- Godot 与模型供应商的实际连接实现；当前交付没有运行相关 SDK 或发起付费推理。

这些事项列入 [开发与验收计划](delivery-plan.md)，不能以仓库 README 的功能描述代替实际证据。

## 6. 其他技术依据

| 来源 | 本方案使用的依据 |
|---|---|
| [Godot 4.7.2 官方发布页](https://godotengine.org/download/archive/4.7.2-stable/) | 建议固定的引擎版本；不代表已在本机安装 |
| [Godot 线程安全](https://docs.godotengine.org/en/stable/tutorials/performance/thread_safe_apis.html) | 活跃场景树的线程约束与安全更新方式 |
| [FastAPI WebSocket](https://fastapi.tiangolo.com/advanced/websockets/) | 本地双向通信能力，持久化和重连仍需自行实现 |
| [SQLite 事务](https://www.sqlite.org/transactional.html) | 重要状态、结局和日志原子提交的存储基础 |

技术选型是基于这些能力提出的项目判断，不是上述官方文档对本游戏架构的背书。
