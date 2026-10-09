# 通用内容与 AI 入场准备合同

2026-10-09。对应工单 12、13。本页记录实施选择与实际支持范围，不把实施取舍追写成用户原话。真实接口、中文生成质量、供应商延迟和费用仍待用户配置凭证后的评估。

## 模板

`backend/choice/templates.py` 的 `EventTemplate` 是严格、禁止未知字段的定义。目录在应用启动时完整校验；无效内容不创建会话或挑战。它配置时间、地点、地图边界、人物初态、方向关系、设施、供给库存、日常议题、阈值、能力与模块。

| 字段 | 当前合同 |
|---|---|
| `template_id` / `template_version` | 目录内唯一身份；版本为 1–3 段数字字符串 |
| `content_schema_version` | 当前只支持整数 `1` |
| `time_of_day` | `{season: 春/夏/秋/冬, day: 1..366, hour: 0..23, minute: 0..59}`；日历语境与从零开始的模拟时间分开 |
| `topics` | 1–8 个普通生活议题 |
| `npcs` | 1–100 个固定人物槽，包含不同的目标、性格、需要、观察表现、记忆和方向关系 |
| `props` / `supply_sources` | 场景内设施与真实供给点；容量、位置、库存、配送速度和出库时间受既有类型限制 |
| `initial_m` / 阈值 | 手工初值严格满足 `loss_threshold < initial_m < win_threshold`；阈值入场后锁定 |
| `capabilities` | `move`、`use`、`speak`、`respond`、`delivery` 的子集 |
| `modules` | `{name, version: "1", dependencies}` 列表；不能重复，依赖必须完整声明并实际启用 |
| `generation` | 缺省或 `null` 表示手工候选；`GenerationPolicy` 对象表示 AI 候选 |

当前模块版本只支持下表。这里列的是实际已有机制，不能用声明提前启用工单 14–19。

| 模块 | 依赖 | 允许的能力 |
|---|---|---|
| `movement` | 无 | `move` |
| `facilities` | `movement` | `use` |
| `conversation` | `movement` | `speak`、`respond` |
| `delivery` | `movement`、`facilities` | `delivery`；必须有真实供给点 |

花坛目前是普通设施；季节与时间目前是内容语境。它们不代表已实现植物生长、天气变化、健康机制、路径容量或社会规则。未知模块、未知能力、版本不兼容、依赖缺失、运行时代码字段和坏引用都在入场前拒绝。后续扩展须同时增加类型、执行逻辑、依赖验证及公开行为测试。

为恢复旧的手工定义，未显式提供能力/模块时，按原有基础机制补上默认声明，有供给点时包括配送。显式提供的声明不会被补齐依赖。随附目录已明确写出版本、时间、议题和能力/模块，包含四场手工日常：庭院 3 人、阅读室 6 人、街角茶歇 20 人、公园 4 人，合计 33 个独立实例人物。第五项 `generated-courtyard` 是固定 3 个角色槽的 AI 候选，仅在准备成功后实例化。

## 来源与独立身份

模板预检使用与 UUID 实例同长度的身份空间，避免仅在实际进入时才发现身份过长。每次合法实例化给人物、设施、供给点、记忆，以及记忆来源和全部 `evidence_ids` 加事件命名空间。计分名单完整固定。同名人物可以存在于不同事件，其身份和记忆仍独立。

初始记忆只能引用本模板实体或本人记录，不能直接引用其他人物的私有记忆、旧事件身份或不存在的来源。推断必须列出已有依据；本人记录之间不得循环或自证。初始时间戳为零，过去经历由文字说明。人物不能带入运行时意图、已知事实或认知版本；设施运行版本和供给预留也不能作为新实例种子。

候选只在首次成功入场时绑定一个完整事件。目录刷新、另一个请求 ID、退出重开或生成器再次返回内容，都不能为已绑定候选创造另一个挑战。失败归档后也不能重新采样该候选。首次准备失败时挑战尚未建立，因此只保留准备状态和解释；后续请求如何恢复准备由会话层统一处理。

## 生成范围

`GenerationPolicy` 当前 `schema_version=1`，配置 `fields`、每人的记忆/目标/性格数量上限与普通生活指导文字。`fields` 中声明的内容必须全部填写；未声明的字段必须完全省略，不能写 `null` 代替省略。人物列表恰好覆盖每个固定槽一次。

允许字段为 `title`、`description`、`npc.name`、`npc.activity`、`npc.observable`、`npc.goals`、`npc.traits`、`npc.memories`、`npc.relations`、`association_tags`。生成的文字须包含有内容的中文；槽位、人物职责、位置、地图、设施、供给点、库存、阈值、能力和模块保持模板所声明的值。文字不会获得执行权限；程序不执行生成脚本，也不从叙述里创造新机制。是否写出合理、丰富的普通生活细节还需要真实中文模型评估。

模型输出中的方向关系使用数组，例如 `relations: [{target_slot_id: "chen", trust: 45.0, description: "认识但尚不熟悉"}]`。目标必须是其他固定槽，不能重复、指向自己或使用新身份。完整校验后再转成运行时既有的 `NPCState.relations` 字典；方向性与稀疏关系保留。生成器输入中的模板关系仍是领域字典，不可把它原样当作模型输出。

生成输出 schema 版本为 `2`。所有输出对象及 `$defs` 都禁止额外属性、完整列出必填字段；记忆的 `evidence_ids` 也必填，可为空数组。字段子集未使用的定义同样必须有效。这样满足现有真实适配器的本地检查与官方 strict structured output 的对象合同；官方要求对象闭合、字段全部必填。[OpenAI 官方 Structured Outputs 文档](https://developers.openai.com/api/docs/guides/structured-outputs)

生成器输入仅含当前候选的模板材料、固定槽、已有设施与能力、允许字段和数量限制。服务没有会话、存储或旧档案依赖，也没有旧档案输入参数。关联标签只存为线索，不开启跨事件后果。声明生成记忆时，遗漏记忆会失败，不会默默使用种子记忆替代模型生成。

## 纯准备服务

公开服务类型位于 `backend/choice/generation.py`：

```python
EventGenerator(generator_provider, judge_provider)
await generator.prepare(template, event_id=reserved_id, on_progress=observer)
```

两依赖均使用现有四参数 `CompletionProvider.complete(role, state, instructions, schema)`。生成角色为 `event_generator`；初始 M 通过独立的 `Judge.evaluate`、角色 `goodwill_judge` 判断，不能由生成器自报 M，也不能用关系均值、模板初值或固定加减分代替。

`on_progress` 是同步 `Callable[[PreparationProgress], None]`。进度对象包含 `stage` 与 `message`，阶段依次为 `generating`、`validating`、`evaluating`、`ready`，失败为 `failed`。调用方不可持有会话提交锁等待模型；同步观察者应只转交状态，不阻塞或执行世界提交。服务的 `ready` 仅表示纯提议准备完毕，公开接口应在完整保存与候选绑定提交后才显示可入场。

结果为 `PreparationResult(prepared, metadata, failure)`；`prepared` 是 `PreparedEvent(event, metadata)` 或 `None`，`ok` 只在有效提议存在且无故障时成立。提议已经通过完整模板与世界状态校验，仍由唯一会话提交者负责保存、首次绑定和生命周期核验。暂停、关闭或准备代次过期后，晚到结果不能提交。

本轮实施选择：初始 AI M 必须严格满足模板的开放入场区间 `loss < M < win`。等于或超过任一边界时准备失败，记录真实评分与原因；不截断分数、不立刻形成获胜/失败挑战、不创建半个可玩实例。因为挑战尚未创建，这属于准备材料无效，不是普通失败归档。此规则是为了保持首次展示的挑战有效，不是改写用户的评分语义。

## 版本与证据

`PreparationMetadata` 是严格 Pydantic 值，可用 `model_dump(mode="json")` 整体保存。它记录模板身份、内容合同与模板版本、模板摘要、生成提示版本、生成内容摘要、关联标签、生成和裁判模型调用，以及初始评价。

每次已返回调用保留角色、供应商、模型、提示版本、已知 token 用量、请求数、估算预留、真实上报用量、未知用量请求数和模型故障代码。未知用量保持 `null`，估算不会冒充实际用量。返回内容无效或准备失败也保留已有调用证据。

初始评价保存实际 M、理由、引用证据、完整计分名单、批次/事实版本、提示版本、证据版本与摘要。`evidence_snapshot` 保存裁判实际收到的完整材料，包括临时初始环境/心理证据、方向关系与有来源记忆；仅保存引用 ID 或摘要不足以解释后来变化后的初始判断。快照含私有心理，普通有限信息响应不能直接暴露它。完整提议与元数据应与首次候选绑定同事务冻结保存，回访读取保存内容，不重新调用模型改写历史。

当前默认生成提示为 `event-generator-v2`，元数据记录 `generator_schema_version=2`，初始证据版本为 `initial-evidence-v1`；裁判提示版本包含现有裁判说明的内容摘要。生成策略的 `schema_version=1` 是配置合同版本，与模型输出版本分开。

## 验证边界

`tests/runtime/test_catalog.py` 经 `create_app` 与 HTTP 验证不同手工配置、角色/记忆隔离、方向关系、多来源记忆重命名，以及启动前拒绝非法配置。`tests/runtime/test_generated_content.py` 调用真实纯准备服务，只替换模型边界，验证固定槽位、声明字段、独立初评、来源拒绝、模型故障、开放入场区间、完整初评证据与调用元数据。公开准备请求、排队进度、幂等绑定、保存/重开与暂停晚到结果由会话集成测试验证。自动测试禁外部网络，所有可控模型响应明确标为 fixture；这些测试不证明真实中文生成质量或真实容量。

兼容回归分别通过实际 `ScriptedLLMProvider` 和实际 `LLMProvider` 的 HTTP `MockTransport`，覆盖默认生成与字段子集、闭合关系数组、记忆必填依据，以及不同角色的独立调用。HTTP 替身只验证实际适配器接受并发送 strict schema，不能声称供应商已经真实生成过该内容。
