# 第一段独立审查

日期：2026-10-09。固定基线 `93f129c0e090b0ffee89ca490bac3b1c403caced`，被审提交 `a5312e0d0fe3a5a462b0f2c6361bc39ec77a297e`。两个独立 gpt-6.1-sol 子代理分别使用 xhigh、max 检查 Standards 与 Spec。命令：`git diff 93f129c0e090b0ffee89ca490bac3b1c403caced...a5312e0d0fe3a5a462b0f2c6361bc39ec77a297e`。

范围是工单 01、02 及供应商、客户端、启动器基础。后续 NPC 决策、管理员、裁判、归档与真实质量/容量不被冒充为本段已完成。

## Standards

1. **[P2，硬违反，必须修复] Schema 引用校验允许额外联网，并泄漏异常。** `_validation.py:58` 仅检查 `$ref`，遗漏 `$dynamicRef`，并把嵌套 `$id` 下的引用都当成根引用。`llm.py:164`、`scripted.py:74` 未捕获引用解析异常。违反供应商契约“No remote schema resolution is allowed”及运行契约“异常应结构化返回给会话层”。公开 `complete` + MockTransport 重现了 `_WrappedReferencingError`；外部 URL 获取边界被测试探针阻断，没有真实访问远程 schema。
2. **判断性建议：可能的 Duplicated Code；非阻断。** `main.gd:350` 与 `main.gd:440` 重复请求 generation 判断，并分别维护 selection/view 失效规则。可以提取统一上下文检查，减少规则漂移。这是 Fowler heuristic，并非硬标准。

没有发现测试绑定私有函数或数据库表结构。以上行号属于被审提交。

## Spec

1. **[P2，缺失] 配置区域没有显示。** 工单 01 要求“显示区域、模拟时间、独立 NPC 身份、初始 M 与本事件胜负阈值”。客户端未读取 `region`，庭院标签固定“午间庭院”，没有显示模板区域。
2. **[P2，实现错误] 合法场景配置不能可靠观察。** 工单 01 要求“事件定义能够配置普通生活场景及人物初态”，无效输入应在启动前说明。快照删除尺寸、绘制固定 900×600。宽 4000 且 NPC x=3500 的合法配置被裁掉；宽及 x=10000 后端接受，Godot 却因 `<10000` 拒绝整份快照。应传递尺寸、按区域缩放并统一边界。
3. **[P2，重入错误] 目录重入永久复用旧请求。** 工单 01 要求重读保留身份和状态；运行契约规定同候选再次进入返回绑定事件。客户端永久缓存请求 ID，A→B→A 返回 A 快照但服务焦点仍为 B，客户端遂拒绝该响应。新命令 ID 正常重入；已完成的入场不应作为新操作重放。

没有发现额外范围蔓延。模型、社交及生命系统的后续工作不计为本段缺陷。

## 主代理修复与复验

| 审查项 | 处理 | 复验状态 |
|---|---|---|
| Schema 引用 | 限定根本地引用子集，显式使用默认拒绝检索的 registry，live/fixture 共用验证；全局测试禁止外网与默认 live | 四类绕过反例由 red 转 green；正常本地定义引用仍通过，异常转为结构化失败 |
| 重复上下文检查 | 已复核，留待涉及客户端请求上下文时统一整理；当前已有 generation/selection/view 回归，非阻断 | 不在本次修复中进行无关重构 |
| 区域显示 | 快照的 region 进入可见客户端文字 | 实际截图和 UI smoke 通过 |
| 尺寸与边界 | 后端保留 width/height，明确 1–10000 逻辑像素；坐标按各自边界校验；客户端适配实际范围 | 后端 1/4000/10000 的 3 项公开配置回归通过；两次实际渲染覆盖 1×1/10000×10000，包括边界位置与真实鼠标点击 |
| 新操作与旧重试 | 新的目录重入使用新的命令，候选绑定仍防复制 | 两次 A→B→A 通过原事件身份和实际焦点断言 |

主代理复验命令：`tools/run_game.py --smoke`、`--capture artifacts/runtime/phase1-wide.png --scene-check wide`、`--capture artifacts/runtime/phase1-tiny.png --scene-check tiny`。三次均 exit 0 并出现 `UI_SMOKE_PASS`；两张实际 GPU 渲染图已观察。新增点击回归最初失败于 headless DisplayServer 的全局事件分发；改用公开 `Viewport.push_input` 投递真正鼠标事件后，经过正常 GUI 命中路径通过，没有直接调用选人方法来替代点击。

Standards 共 2 项（1 项硬违反、1 项建议），该轴最严重的是 schema 解析越过供应商边界；Spec 共 3 项，该轴最严重的是合法配置无法进入或完整观察。两条轴分别记录，不合并排序。首次完整项目测试套件留到所有实施阶段结束；本段运行相关文件与实际引擎/进程验证。
