# 断线与事务中断验收

对应工单 08、20，使用原有权威会话和 Godot 客户端。故障注入仅位于测试支持文件，正式服务没有此类控制接口。

## 真实客户端与 HTTP 故障

`tests/launcher/test_client_recovery.py` 启动实际本地服务、临时 SQLite 及真实 Godot，运行 `game/tests/recovery_smoke.gd`。`tests/support/network_authority.py` 包装实际响应流，只控制发送时机与丢失/重复，不改世界内容。NPC 模型明确使用外部供应商边界的固定响应，不验证真实 AI 质量。

公开场景操作覆盖七次实际响应故障：

1. 延迟完整信息快照，切回有限信息后才送达，私有记忆和 M 解释保持隐藏。
2. 延迟旧事件快照，在新事件进入之后送达，不能覆盖新场景或显示旧人物私密内容。
3. 捕获真实旧快照，再在新时间状态后重放，界面时间不得倒退。
4. 干预已经由服务接受后丢失回执；玩家重试使用原请求身份，仍只有一条干预和一份配送。
5. 快照请求失败后通过真实重连恢复同一事件。
6. 有延迟响应时释放整个场景，随后创建新视图；不触碰已释放对象，原候选和干预历史保持。

捕获和重放分别计为一次边界动作，因此合计七次；三个延迟响应都确认实际到达边界后才释放。观察入口仅为与控件相同的公开场景操作、可见界面状态及真实 HTTP 回执。未直接调用客户端私有响应处理函数。

初轮实际回归已经通过，说明现有客户端世代、事件、权限和版本检查处理了这些情形；本轮未为制造失败而修改生产行为。新增故障命中断言后再得 1 passed / `UI_RECOVERY_PASS`。脚本发现的解析或释放后访问错误都会使验收失败。

## 真实进程与 SQLite 提交

`tests/launcher/test_process_recovery.py` 的六种组合分别在成功、普通失败提交的三处结束进程：事件 INSERT 后、COMMIT 前、COMMIT 后。重开通过真实公开快照和候选入口检查，前两点恢复完整旧挑战，后一处恢复完整新结果，NPC、记忆、经历与档案同进退。历史读取使用未配置模型，不能重新采样填历史。

实现故障边界为 `tests/support/crash_authority.py` 内测试专用 SQLite 连接；正式存储实现未增加故障环境开关。已取得 6 passed，未来数据格式迁移若改变序列化结构，必须保持这些进程级故障测试有效。

## 重复运行

```powershell
.venv\Scripts\python.exe -X utf8 -m pytest tests\launcher\test_client_recovery.py -q
.venv\Scripts\python.exe -X utf8 -m pytest tests\launcher\test_process_recovery.py -q
```

客户端验收需要本机 Godot（`.tools/godot` 或 `CHOICE_GODOT`）；不具备引擎时明确失败，不能用后端替身冒充通过。现阶段工单 20 仍待最终独立审查，未执行整仓测试。
