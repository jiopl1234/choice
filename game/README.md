# Godot 客户端

Windows 2D 客户端；世界、NPC 决策、M 和存储由本地 Python 服务拥有。客户端仅展示经过类型校验的快照与发送公开操作，轮询间隔为 0.65 秒，存活心跳约 1.95 秒。这些间隔是当前实现参数。

使用仓库启动器 `tools/run_game.py` 启动配套服务与客户端。客户端读取 `CHOICE_API_URL`（默认 `http://127.0.0.1:8765`）和 `CHOICE_SESSION_TOKEN`。环境变量优先于 Godot 用户数据目录中的 `connection.cfg`；可选配置如下，凭证须为本次服务的实际值：

```ini
[service]
endpoint="http://127.0.0.1:8765"
token=""
```

主场景是 `res://scenes/main.tscn`。首段功能包括事件目录与已有事件、庭院人物点击、M/阈值/时钟/结果、会话暂停、有限/完整信息、管理员真实响应和保存退出。模型未配置时保留后端已有 M 并展示待评估，不产生客户端 NPC 决策。失败结果显示为只读且关闭管理员入口。

网络组件只在 Godot 主线程发起请求并处理信号。连接、事件选择和信息模式分别有请求代次；事件身份、会话版本、epoch 与 revision 防止旧快照覆盖当前视图。切回有限信息会立即移除私有详情。请求未确认时管理员重试使用相同 request_id。

旧存档或模型版本变化需要明确选择时，右侧显示服务端的继续条件与“采用当前模型继续”按钮。此选择只记录今后的模型口径，不重写原 M、记忆或结局，也不会替玩家解除全部事件的暂停。普通“继续全部事件”不会绕过版本条件；失败档案始终只读，没有模型升级复活入口。依赖缺失时保留原事件并显示原因。

区域名称与尺寸读取权威快照；尺寸范围 1–10000，人物和设施坐标包含 0 与区域宽高的边界。区域按比例缩放到视图，人物标记保持屏幕尺寸，边缘留白保证可见和点击。目录新入场使用新命令，只有同一候选的未确认重试保留 request_id；实例身份由后端候选绑定保护。

使用 Godot 4.x 稳定 API，最低目标 4.3；当前实际验证引擎为官方 Godot 4.7.2。

```powershell
# 从仓库根目录运行，先启动真实服务并配置客户端环境变量。
& .tools/godot/Godot_v4.7.2-stable_win64_console.exe --headless --path game --editor --import --quit
& .tools/godot/Godot_v4.7.2-stable_win64_console.exe --headless --path game --script res://tests/ui_smoke.gd
```

公开场景冒烟覆盖 HTTP 入场、人物面板、心理字段清理、暂停时钟、真实管理员状态、重连与正常保存。它不能代替真实模型质量评估。设置 `CHOICE_CAPTURE_PATH` 为绝对 PNG 路径并以非 headless 模式执行同一脚本，可保存实际渲染的入场画面。

目录有第二候选时，冒烟还通过真实 A→B→A 入场验证身份与聚焦；区域断言覆盖显示名称、快照尺寸、标记可见边界和实际鼠标输入路径。

版本入口的实际客户端验收使用旧应用生成的存档副本：从仓库根目录执行 `.venv/Scripts/python.exe -m pytest tests/launcher/test_versioned_client.py`。默认 headless；如需实际渲染截图，可为该测试设置 `CHOICE_VERSION_CAPTURE` 绝对 PNG 路径。该入口固定为未配置模型模式，不加载真实供应商凭证，不修改原版本样本或玩家存档。

HTTP 与 JSON 接口参考 [Godot 官方 HTTPRequest 文档](https://docs.godotengine.org/en/4.3/classes/class_httprequest.html)和 [Godot 官方 JSON 文档](https://docs.godotengine.org/en/4.3/classes/class_json.html)。
