# V01–V15 证据索引

需求来源保持为 `.scratch/ai-godot-event-world/spec.md`。这张表把已有程序行为证据与真实模型、长时负载未测事项分开；不是全量通过声明。固定外部响应只能证明协议、规则和客户端的执行路径。

表中既有真实会话和容量记录对应主分支的单阶段裁判。隔离分支 `codex/judge-evidence-audit` 新增的草稿与事实复核两阶段尚未集成，也尚未完成真实质量和容量验收，不能沿用旧结果作为新流程通过的证据。用户已选择继续使用现有 DeepSeek 提高可靠性，工单22、23保持开放。

| 验收项 | 程序与客户端证据 | 当前边界 |
|---|---|---|
| V01 入场与模板 | `test_session.py`、`test_catalog.py`、`test_preparations.py`；生成进度/失败重试、9 个候选及 20 人显示；两次真实生成均完成内容校验与初评 M55，重入保持同一事件 | [真实生成复核](reviews/phase6-live-generation.md) 保留水壶归还衔接、会议时段及理由局部错引；真实生成走公开 HTTP，未冒充该批 Godot 界面验收 |
| V02 胜利与持续生活 | `test_judging.py`、`test_background_events.py`；真实 Jev/LLM 的 20 人 Godot 会话 M80 成功，切场 60 秒后回到同一事件 | [真实成功复核](reviews/phase6-live-success.md)：离开期间有48次行动和16次反思提交，没有新增对话/裁判；第二次成功后干预只到规划，未冒称已完成 |
| V03 成功锁定 | `test_judging.py` 成功后下降/识破仍保持；真实20人成功后 M80→76 仍保持成功，回访及重连保留原身份 | 真实分值下跌有采用证据；成功后识破的反事实仍由固定外部响应验证 |
| V04 普通失败 | `test_judging.py`、`test_process_recovery.py`；真实20人普通日常旧怨场景 M25→20、ordinary_failure、同候选只读重入与重连 | 整场20人及159条记忆保存，普通失败保留M20；作者初始经历没有直接指定裁判分数，语义理由单独复核 |
| V05 操控失败 | `test_judging.py` 的明确主张、受限核验、故障与同批顺序反例；真实 ZH26 否决无依据识破、ZH31 核验自身来源后 M=0 归档 | 40例基线、8次重复/顺序及18次定向报告分别保留；构造经历有脚本，真实部分仅裁判/核验，不冒充完全自主发现操控 |
| V06 信息隔离 | `test_npc_actions.py`、`test_conversation.py`；Godot 完整/有限切换与延迟旧权限响应 | 社会撤回的远程知情漏洞已经公开 red→green 修复，返回读公告才知情 |
| V07 合法干预 | `test_admin_delivery.py`、`test_social.py`、`test_life.py`；配送/公告/天气/照料真实 UI；真实20人成功和普通失败会话均完成自然语言两份茶请求、出发和送达 | 真实语义观测限于已测配送请求，不推断任意自然语言都可理解；其他能力仍有外部固定响应验证 |
| V08 非法提议 | 管理员、供应商 schema、模板、`test_world_capabilities.py` 的整案零部分生效反例 | 不开放代码执行和直接心理/M/结局修改 |
| V09 资源与顺序 | 最后资源、对话轮次、通路、FIFO；`test_traffic.py`、生活/社会文件、客户端旧快照重放 | 跨模块最后真实停留区间已补正确结算，完整/不足时长均有公开回归 |
| V10 暂停与退出 | `test_lifecycle_ai.py`、`test_background_events.py`、生活文件；实际客户端暂停、重连与保存 | 无离线追赶 |
| V11 服务异常 | providers 配额/取消/边界文件及调度、无效裁判反例；真实短时、600秒及1小时1前台+3后台测量 | [旧单阶段小时报告](reviews/phase6-capacity-hour.md)：4092次实际请求、34810203已知tokens、费用未知，后台最高滞后84.406秒；对话集中在前约3.5分钟，不能作为持续社交、长证据增长或新两阶段容量验收 |
| V12 恢复与幂等 | `test_client_recovery.py` 七次实际响应故障、`test_process_recovery.py` 六次真实事务进程中断 | 继续同一候选，不能用技术恢复重试失败 |
| V13 晚到响应 | 生命周期、归档、准备取消及 `test_cancelled_accounting.py` | 已丢弃结果的用量单独记账，不改档案 |
| V14 版本与长期记录 | 旧应用生成的 `fixtures/archives/v1.sqlite3`；`test_versioned_archives.py` 的迁移、失败回滚、受限恢复和标签变化；`test_versioned_client.py` 实际 Godot 明确继续 | 支持 v1→v2；历史未知版本保留未知，无法识别供应商同一标签内部的模型漂移 |
| V15 模板覆盖 | 庭院/阅读室/茶歇/公园/花坛/窄路；社会双模板、通用天气/需要/生态配置；真实1前台+3后台均有调用和推进 | 共同能力复用已验证；实际付费负载集中于四种日常模板，不声称每种生活模块都有完整真实体验 |

测试路径相对于 `tests/runtime/`；进程与客户端恢复文件位于 `tests/launcher/`。准确执行次数与阶段结果参见 `acceptance.md`，各次独立审查及修复记录位于 `reviews/`。

## 完整体验的可重复入口

```powershell
.venv\Scripts\python.exe tools\run_game.py --scenario crowd-success --capture artifacts/runtime/crowd-success.png
.venv\Scripts\python.exe tools\run_game.py --scenario crowd-failure --capture artifacts/runtime/crowd-failure.png
```

两个入口均使用临时存档、实际 Godot 和原有 HTTP 权威服务；20 名人物经过各自的模型接口获得脚本选择，移动、对话、资源、M 提交和归档由正式规则执行。界面始终标明固定模型替身。这证明了 20 人的程序会话组合，不表示真实 AI 中文质量、API 容量或费用已验收。

用户已配置接口与凭证，2026-10-11 两供应商连接验证通过并恢复真实联调。工单11的限定实测范围已验收，22、23继续处理中文理由问题和长时容量；两次真实生成已有结果和问题清单。最新416项整合回归通过；程序证据不替代语义审查。真实成功/失败的作者初始经历、冻结目录、Godot截图和原数据库分别保留在 `artifacts/runtime/live-ui-authored-20261011T100910Z/` 与 `artifacts/runtime/live-ui-strained-20261011T103400Z/`，不混同于上面的固定模型演示。
