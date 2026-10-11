# V01–V15 证据索引

需求来源保持为 `.scratch/ai-godot-event-world/spec.md`。这张表把已有程序行为证据与真实模型、长时负载未测事项分开；不是全量通过声明。固定外部响应只能证明协议、规则和客户端的执行路径。

| 验收项 | 程序与客户端证据 | 当前边界 |
|---|---|---|
| V01 入场与模板 | `test_session.py`、`test_catalog.py`、`test_preparations.py`；真实生成进度/失败重试、9 个候选及 20 人显示 | 接口已配置，真实生成内容质量待评估 |
| V02 胜利与持续生活 | `test_judging.py`、`test_background_events.py`；`crowd-success` 真实 Godot 配送→成功→换场→回访 | 成功分值由明确的外部模型替身产生 |
| V03 成功锁定 | `test_judging.py` 成功后下降/识破仍保持；Godot 成功后继续干预、取消与重连 | 程序路径证据具备 |
| V04 普通失败 | `test_judging.py`、`test_process_recovery.py`；`crowd-failure` 实际只读重入 | 整场保存，普通失败保留实际分数 |
| V05 操控失败 | `test_judging.py` 的明确主张、受限核验、故障与同批顺序反例；真实 ZH26 否决无依据识破、ZH31 核验自身来源后 M=0 归档 | 两例完成且无接口错误；不推断全40例质量或重复稳定性 |
| V06 信息隔离 | `test_npc_actions.py`、`test_conversation.py`；Godot 完整/有限切换与延迟旧权限响应 | 社会撤回的远程知情漏洞已经公开 red→green 修复，返回读公告才知情 |
| V07 合法干预 | `test_admin_delivery.py`、`test_social.py`、`test_life.py`；配送/公告/天气/照料真实 UI | 无法实现的意图给出能力内反馈；真实语言理解质量待测 |
| V08 非法提议 | 管理员、供应商 schema、模板、`test_world_capabilities.py` 的整案零部分生效反例 | 不开放代码执行和直接心理/M/结局修改 |
| V09 资源与顺序 | 最后资源、对话轮次、通路、FIFO；`test_traffic.py`、生活/社会文件、客户端旧快照重放 | 跨模块最后真实停留区间已补正确结算，完整/不足时长均有公开回归 |
| V10 暂停与退出 | `test_lifecycle_ai.py`、`test_background_events.py`、生活文件；实际客户端暂停、重连与保存 | 无离线追赶 |
| V11 服务异常 | providers 配额/取消/边界文件及调度、无效裁判反例；真实120秒与多轮180秒测量 | 最后一轮FIFO修复后20人M采用，无超时/上下文超限/无效输出；对话偏少、后台滞后和长时表现仍待验收 |
| V12 恢复与幂等 | `test_client_recovery.py` 七次实际响应故障、`test_process_recovery.py` 六次真实事务进程中断 | 继续同一候选，不能用技术恢复重试失败 |
| V13 晚到响应 | 生命周期、归档、准备取消及 `test_cancelled_accounting.py` | 已丢弃结果的用量单独记账，不改档案 |
| V14 版本与长期记录 | 旧应用生成的 `fixtures/archives/v1.sqlite3`；`test_versioned_archives.py` 的迁移、失败回滚、受限恢复和标签变化；`test_versioned_client.py` 实际 Godot 明确继续 | 支持 v1→v2；历史未知版本保留未知，无法识别供应商同一标签内部的模型漂移 |
| V15 模板覆盖 | 庭院/阅读室/茶歇/公园/花坛/窄路；社会双模板、通用天气/需要/生态配置 | 共同能力复用有程序证据；真实模型体验待测 |

测试路径相对于 `tests/runtime/`；进程与客户端恢复文件位于 `tests/launcher/`。准确执行次数与阶段结果参见 `acceptance.md`，各次独立审查及修复记录位于 `reviews/`。

## 完整体验的可重复入口

```powershell
.venv\Scripts\python.exe tools\run_game.py --scenario crowd-success --capture artifacts/runtime/crowd-success.png
.venv\Scripts\python.exe tools\run_game.py --scenario crowd-failure --capture artifacts/runtime/crowd-failure.png
```

两个入口均使用临时存档、实际 Godot 和原有 HTTP 权威服务；20 名人物经过各自的模型接口获得脚本选择，移动、对话、资源、M 提交和归档由正式规则执行。界面始终标明固定模型替身。这证明了 20 人的程序会话组合，不表示真实 AI 中文质量、API 容量或费用已验收。

用户已配置接口与凭证，2026-10-11 两供应商连接验证通过并恢复真实联调。工单 11、22、23 中涉及真实模型与实测负载的条件继续保持开放；不得因离线演示和静态检查通过而将其勾为完成。
