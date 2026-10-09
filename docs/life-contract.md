# 天气、生活需要与植物照料合同

2026-10-09。对应工单 [16](../.scratch/ai-godot-event-world/issues/16-weather-and-shelter.md)、[17](../.scratch/ai-godot-event-world/issues/17-daily-needs-and-rest.md)、[19](../.scratch/ai-godot-event-world/issues/19-shared-garden-ecology.md)，沿用 [第三段边界](phase3-contract.md)、[内容合同](content-contract.md)、[社会合同](social-contract.md)、[通路合同](traffic-contract.md) 及 ADR-03、04、05、06、08。

第三段 b 已接入严格模板、纯生活规则、唯一会话提交者和公开 HTTP：普通天气渐变、渴/疲劳/舒适度、真实饮用与休息、单处共享植物照料均可运行。默认目录的 `life-garden` 提供这些能力；未声明生活模块的原四个普通候选保持原范围。下文记录实际接口与实施选择，不把场景文字或模型意愿当成已经发生的物理过程。

## 普通生活的三条路径

第一条天气路径：模板已存在的本地天气系统带来晴天到多云、再到小雨的渐变。露天人物实际看到云量或感到雨，随后可以独立选择去既有遮蔽设施，也可以继续原计划。完全封闭且没有窗口的室内人物不会收到全局天气通知。管理员只安排模板许可的自然过程，不能一句话立刻让所有人淋雨、感到舒服或改变计划。

第一条需要路径：疲劳人物自己的 Jev 选择移动到休息设施、申请位置、休息一个时段。只有实际获得位置并持续休息才逐渐减少疲劳；另一个人物可以等待、离开或向身边真实人物求助。饮水只消耗实际在设施中的一份茶或水。程序不自动替人物决定休息、续租、喝水或答应帮助。

第一条植物路径：人物实际观察到花坛的土壤状态，自主选择照料。水和浇水工具先从真实供给点送达花坛设施。人物到达、有容量、有水、有工具时开始浇灌，真实扣水，土壤水分随执行过程逐渐变化。工具为可重复使用的现场资产；中断保留已经浇下的水和已经发生的消耗，不凭空补回。

这些路径只模拟日常环境和少量需要，不增加诊断、治疗、灾难、生存危机或自动惩罚。下面的数值是可配置游戏量，不代表人体、植物、真实气象或供应商容量的测量值。天气、饮水、休息和浇灌不能直接增减 M、信任、怀疑或结局。

## 模板与能力

生活系统按事件单独组合，旧模板不声明新模块时保持原行为。以下模块版本 `1` 已实现严格类型、执行逻辑、引用校验与公开行为验收。

| 模块 | 依赖与新能力 |
|---|---|
| `weather` | `movement`、`facilities`；`transition_weather`。配置天气初态、合法自然来源、有限过渡与真实遮蔽区域 |
| `needs` | `movement`、`facilities`、`conversation`；新增 `rest`。饮茶/水复用已有 `use` 能力与明确菜单，求助复用已有对话。天气需要影响可选，没有天气模块也可休息/饮水 |
| `ecology` | `movement`、`facilities`、`delivery`；`water_plant`。天气存在时才采用实际降雨输入，不强制开启天气 |

| 配置 DTO | 最小字段与规则 |
|---|---|
| `ExposureZone` | `id, min_x, min_y, max_x, max_y, exposure`（`outdoor/roofed/indoor`）、`sky_visible`。矩形有限、范围合法；首片禁止重叠，未配置位置视为露天；`indoor` 可明确有窗或无窗 |
| `ShelterDefinition` | `facility_id, zone_id`。引用现有设施和遮蔽区，设施交互区域必须落在该区内；不创造额外坐标权威或新座位 |
| `WeatherSourceDefinition` | `id, name, kind="local_weather_system", allowed_profile_ids`。模板声明的真实自然系统来源，不是模型臆造的 NPC、预言或物资供给点 |
| `WeatherProfile` | `id, from_kind, to_kind, precursor_ms, duration_ms, target_cloud, target_rain, target_warmth`。仅 `clear/cloudy/light_rain`；连续量在 0..1，时间正且有界；合法起终态由程序限制，禁止无来源瞬变 |
| `NeedProfile` | `enabled`：`thirst/fatigue/comfort` 子集；`idle/moving/working` 按实际活动给出有限每分钟速率，另含饮用改善量、天气体感与分段配置；各人初值只在模板 `NPCState.needs`，不是 NPC 行为选择表 |
| `RestProfile` | `id, facility_ids, duration_ms, fatigue_recovery_per_minute, comfort_recovery_per_minute`。只在真实休息区、获准占位时生效；时段有限 |
| `PlantDefinition` | `id, facility_id, initial_moisture, water_loss_per_minute, rain_gain_per_minute, moisture_gain_per_water_unit, care_duration_ms, seasonal_loss_multipliers`。一个现有设施至多一处植物，首片要求设施容量为 1；土壤水分为 0..100 |

天气来源属于新的环境实体类型，入场时加事件命名空间并加入严格的世界来源集合，再产生初始环境事实。不能跳过当前 `WorldFact.source` 校验，也不能用一个不存在的天气 ID 充当证据。模板配置区域、设施、资源与权限，生成器继续只能改已有允许字段，不能生成执行代码或改天气程序。

本片不启用 `hunger/eat/snack`，严格类型不接受这些未实现声明。需要复用原 `thirst/fatigue/comfort`。季节读取既有 `content_config.time_of_day.season`，选择固定损耗系数；各季节默认系数为 1。本片不增加自动历法、季节瞬变、产量、死亡或复杂生态链。

## 唯一库存与物资过程

统一既有 `ItemKind` 为 `tea/bench/water/watering_can`。`Prop.inventory`、`SupplySource.inventory/reserved`、`AdminStock`、`DeliveryStep`、持久配送 DTO、预检和公共库存展示使用同一组类型；只有 `bench` 增加容量，其他品种进入对应库存。没有第二份水账或工具计数。

只有 `bench` 在真实送达后增加设施容量；其他物品在真实送达后加入对应设施库存。水、茶和食物各自独立，不把茶暗中转换为浇灌水。配送继续全案按来源/品种合计预留，出货时扣库存并释放预留，实际抵达才入库。出货前取消释放预留；已经出货的事实不回滚。启用通路时物资与人物、公告共用同一行程和容量，生活模块不另建移动路线。

`PlantState` 不包含可取用水箱、工具余额或食物；`NeedProfile` 不包含一个隐藏的饮水供应。土壤水分是已经进入土壤的环境状态，不能作为库存取出。照料使用植物所依附的 `Prop.inventory`，供给仍来自原 `SupplySource`。首片不实现人物跨设施搬运工具、凭空补水或从任意附近设施抽取水；缺资源时提供从已有供给点配送的能力内方案。

首片一个植物设施初始容量为 1，照料开始必须真实占位，且一个植物对象最多一个活跃照料过程；即使随后合法增添座位，也不能借设施增容绕过这一条件。照料占位独占现场 `watering_can`，防止两人借同一工具。库存记录场地所持的工具数量，工具在同一设施使用期间不被当消耗品删除；可用性由真实占位和活跃照料过程推导，不新增影子工具计数。每一动作需要现场工具至少 1 个，不能把邻近场地的工具算过来。若以后开放共享工具、多植物或带离场地，须先实现同一库存账本下的真实借出/归还与预留；本片明确不支持这些能力。

## 管理员过渡步骤

```python
TransitionWeatherStep(
    kind="transition_weather",
    source_id=existing_weather_source_id,
    profile_id=allowed_weather_profile_id,
)
```

扩展现有 `AdminStep` 严格判别联合，继续通过 `AdminPlanner.plan` 和四参数 `CompletionProvider` 提议。`AdminWorldView` 只提供公开当前天气、可用自然来源与合法过渡、已有位置/能力/库存；不加入人物私有需要。实际开始时间、持续时间、来源事实、数值端点和版本由程序按模板决定。

同一计划最多一个天气过渡，不能在已有过渡未结束时覆盖它。天气来源、当前起态、配置版本、时间边界与全部配送资源在任何效果前完整预检；混合计划最后一步非法不能先改变天气。模型提出瞬变、灾害、直接舒适度写入、跨事件天气或伪来源，整计划拒绝并用中文给出已有合理过渡或物资配送替代，不按关键词粗暴拒绝日常请求。

提交前复验 epoch、生命周期与实际天气/资源依赖；无关对话导致全局 `fact_version` 变化不让合法过渡或配送过期。模型失败、超时或上下文超限不自动采样一个天气。取消未开始过渡可停止未来部分；已经开始的自然过程不倒退，继续到原合法端点，若要回到其他状态须重新提议允许的后续渐变。

## 运行 DTO 与私有状态

所有 DTO 严格、不可变，文本与数量有界，身份和事实引用属于本事件。只有唯一会话提交者可以保存候选。

| DTO | 字段 |
|---|---|
| `WeatherState` | `kind, cloud, rain, warmth, source_id, evidence_ids, version`；三个连续量为 0..1，表示实际条件 |
| `WeatherTransitionState` | `id, request_id, source_id, profile_id, from_kind, to_kind, origin_cloud, origin_rain, origin_warmth, target_cloud, target_rain, target_warmth, scheduled_at_ms, starts_at_ms, started_at_ms, ends_at_ms, duration_ms, elapsed_ms, held_ms, status, evidence_ids`；状态 `scheduled/active/completed/cancelled` |
| `LocalExposure` | `npc_id, zone_id, exposure, rain_exposed, sky_visible, observed_weather_band, evidence_ids`；仅供本人认知和推进，不直接全员广播 |
| `PlantState` | `id, facility_id, moisture, appearance`（`dry/balanced/wet`）、`last_advanced_at_ms, version, evidence_ids`；没有第二套库存 |
| `CareActionState` | `id, npc_id, plant_id, facility_id, occupancy_claim_id, water_units_taken, consumption_fact_id, started_at_ms, ends_at_ms, ended_at_ms, elapsed_ms, duration_ms, held_ms, applied_moisture, status, evidence_ids`；状态 `active/completed/interrupted`，已扣水是不可回写的消耗记录 |
| `RestActionState` | `id, npc_id, facility_id, profile_id, occupancy_claim_id, started_at_ms, ends_at_ms, ended_at_ms, elapsed_ms, duration_ms, held_ms, status, evidence_ids`；状态 `active/completed/interrupted`；等待只保存在共用 `SeatClaim` |
| `LifeState` | `weather_sources, weather, transition, season, plants, care_actions, rest_actions, local_exposures, need_experiences, plant_observations, last_advanced_at_ms` |
| `LifeDelta` | `state, facts, needs_updates, seat_releases, inventory_consumptions`；所有事实为共用 `FactProposal`，库存消费携带旧版本/数量供唯一提交者原子复验 |

需要数值的唯一位置仍是 `NPCState.needs`，键限定已启用的三种需要，范围 0..100：渴、疲劳越大表示需要越强，舒适度越大表示越舒适。`LifeState.need_experiences` 只缓存本人已知分段与证据，不保存另一份人物需要。连续变化按实际经过时间积分并夹在范围内，不用每 tick 的固定增量，避免前台/后台或帧率改变结果。

闲置可有少量基础渴，实际移动可增加疲劳和渴，真实休息才降低疲劳，实际遮蔽/天气体感可改变舒适度；配置速率不能改意图、人格、关系或 M。饮一份真实茶/水沿用模板的明确改善量；消费失败时既不扣库存，也不改善需要。

连续需要变化不在每个 tick 都增 `knowledge_version` 或生成全员事实，否则会不停丢弃仍合法的慢模型结果。进入一个新的体感分段时至多记录一次本人可知体验；别人只看到真实的休息、饮用或实际表达，不能由疲劳数值推断私有理由。模型请求包含本人的当前 needs 和本人体验；异步结果回来仍复验位置、容量、库存和当前合法动作，而不是因无关数值小变动强制重采样。

## 自主菜单与真实动作

继续单名 NPC 的 Jev `choose`，问题命名本人，输入只包含本人私有需要与已得证据。程序构造完整动作代码并再次核验，语言模型不能补出执行步骤。

| 动作 | 前提与实际效果 |
|---|---|
| `move:<shelter_facility_id>` | 沿已有移动能力/通路走到真实设施，不自动占位、休息或替人物决定避雨；到真实遮蔽区才有对应体感 |
| `rest:<facility_id>` | 已知休息设施、本人在交互范围内、有合法位置。取得真实占位后开始有期限休息；无位时只能按实际共享队列请求或另选等待/求助 |
| `continue_rest:<action_id>` | 继续本人已生效的休息和占位；不续租、不重置已发生时间、不再申请第二座位 |
| `end_rest:<action_id>` | 自主停止并释放本人位置，保留此前恢复与经历 |
| `drink:<facility_id>` | 兼容旧茶动作，既有纯茶设施一次扣 `tea=1`；同时存在多个饮料的设施由程序菜单提供明确的 `drink_water:<facility_id>`，一次扣 `water=1`，不由模型暗选库存品种 |
| `ask_help:<npc_id>` | 本人选择向真实交互范围内的人请求帮助，建立既有对话轮次；可独立决定是否回应。请求本身不生成资源、接受或别人的意图 |
| `water_plant:<plant_id>` | 本人已知植物、到达、设施有容量、现场 water/tool 足够。真实占位后开始照料，一次扣 `water=1`；植物变化随实际执行进度产生 |
| `continue_care:<action_id>` / `stop_care:<action_id>` | 继续或中断本人实际过程；不重复扣水，不重置进度，不补回已经取出的水 |

饮水、食物消费在唯一候选提交中原子核验并扣减；两个 NPC 抢最后一份时只一人成功。模型回复旧合法代码但资源已耗尽时记录安全未采用，不用随机行动代替。能力范围内取用饮料不要求人物必须超过人为需要阈值；意愿仍由模型判断。

休息与浇灌是有执行语义的物理用途。建议沿用 `Intent.kind="use"` 增加严格用途 `facility_use/rest/watering`，或等价的明确物理意图类型；不能只改 activity 文字便计算恢复。社会即时动作保留原物理意图与占位；当前 `execute_choice` 会在 wait/move/use/talk 等分支前释放占位，必须由共同动作路由明确选择何时结束物理活动，不能各模块各自维护第二份占位。

共享规则启用时，休息申请必须调用社会模块同一座位分配器，申请带 `purpose="rest"`；`SeatClaim` 增加这个严格用途信息，在获准时才启动实际休息。这是原自主申请的继续执行，不是程序再替 NPC 接受。租用先到期则休息中断，继续动作不能绕过权限。没有规则时也复用设施容量；休息时段到期按菜单所声明的过程释放位置。未实现坐着交谈的组合动作时，真实 talk/reply 可以结束休息，必须先结算此前休息，不能一边已释放座位一边仍恢复疲劳。

求助没有默认应答。接收者只有实际听到话才得知需要；其自己的 Jev 决定回应或不回应。文本答应带水也不能自动产生配送或库存；本片只有已有库存取用和管理员有来源配送，不宣称完成 NPC 物品转交。

## 感知、生态与证据

天气按已开始过程的实际 `elapsed_ms/duration_ms` 连续插值，结束后固定合法端点。来源预兆、实际变化及完成有来源事实。露天人物可观察天空并承受雨/暖条件；屋顶下可看到外界但不算淋雨；封闭室内无窗人物既不直接淋雨，也不收到天空变化。明确有窗时只能得到所见外部变化，不能附带外面人的私有体验。后来走出房间或得到真实告知产生当前时间的新观察，不补写旧 witnesses 或倒灌旧记忆。

植物随实际时间按配置缓慢损耗水分；只有真实暴露于降雨的花坛才得到雨水。室内/屋顶覆盖植物不能读取全局 rain 当作自身淋水。季节只调配置系数，不自动宣布植物危机。外观分段是可观察环境；远处 NPC 没有植物真实数值或隐蔽照料历史，走近/告知后才知道。

照料开始时真实扣一份水并产生消耗事实，随后按进度增加 `moisture_gain_per_water_unit` 的相应部分；完成不会再扣一次。中断保留已应用水分，已取出的剩余水视为本次使用中的消耗，不返还为新库存；工具仍是设施资产，释放占位后恢复可用。不能把水消耗回滚后再用同一份水反复照料。首片默认一个短时浇灌动作，不添加自动续水或一键完成整片花园。

实际需要体验、天气观察、休息、消费、照料开始/完成/中断，经统一 `world.observed_fact` 来源校验形成事实和有来源记忆。本人体验可为 `public=False,witnesses=[本人]`；公众行为只有真实目击者知道。延伸使用社会合同中的严格 evidence/public 入口，别新建没有验证的生活日志。新增派生事实引用真实来源、原过程及消耗事实；新环境实体必须注册，不能把动作 ID 当未经验证的来源。

这些材料进入现有反思、识破和 M 裁判；裁判仍覆盖固定成员。程序不因为下雨、减少疲劳、浇水成功或有人回答就写关系变化或固定分值。库存/容量失败属于物理失败，不能写成拒绝合作或人物动机。

## 纯推进接口与时间顺序

生活模块只依赖不可变模板政策和候选状态，没有存储、会话提交或模型调用引用。

```python
LifeSystem(policy)
life.initialize(event) -> LifeDelta
life.admit_weather(event, state, step, *, request_id) -> LifeDelta
life.cancel_weather(event, state, request_id) -> LifeDelta
life.choices(event, state, npc_id) -> LifeChoiceView
life.execute(event, state, npc_id, code) -> LifeDelta
life.start_rest(event, state, actual_seat_claim) -> LifeDelta
life.start_care(event, state, actual_seat_claim) -> LifeDelta
life.advance(event, state, interval: LifeInterval) -> LifeDelta
life.reconcile(event, state) -> LifeDelta
life.hold(event, state, elapsed_ms) -> LifeDelta
life.public_view(state) -> LifePublicView
```

`LifeChoiceView` 是本人可知观察和合法选项。`LifeInterval(event_id, epoch, started_at_ms, ended_at_ms, activity_spans)` 来自权威世界推进，不能由玩家/模型提交。`ActivitySpan(npc_id, started_at_ms, ended_at_ms, kind, facility_id, occupancy_claim_id, exposure_zone_id)` 记录该时间段真实移动、等候、休息或照料用途及曝光区域；同人物各段不重叠、覆盖该次实际推进，全部引用本事件。这个输入是执行证据，不保存第二份坐标或需要。推进开始时须匹配本事件的当前时间游标，重复或跨代 interval 拒绝，不能二次积分同一时段。

世界时间协调者根据真实意图、移动到达、曝光区边界、天气阶段、资源期限和动作完成分割时间段，生活模块只读取这些段。不能看到 tick 结束时人物已坐下，就把前一整段行走时间算成休息；也不能看到人物已入室，就假称此前没有淋雨。启用通路时段必须来自同一权威通路推进，不另插值一条生活系统路线。若实施采用等价的逐边界推进而不显式返回 span，必须保留相同的公开时间语义。

`admit_weather` 在中央全案预检后安排既有自然过程；`execute` 提议消费/活动状态及带旧版本的库存扣量；`advance` 积分实际时间、天气、土壤和动作进度，不选择新行为；旧段结算后 `reconcile` 结束已失效动作，`observe` 增加真实感知。无变化不产生事实；中央提交者只对实际变化推进 revision，新增语义事实才推进 fact_version。它同时原子保存库存、状态、事实与收据，不得先公开改善再补扣库存。

共用座位租期到期时，生活模块结算至真实 `expires_at_ms`，中断原动作但不发第二份主动释放；由社会分配器生成 `expired` 与到期事实并授予原 FIFO 申请。中央只为当前新获授的 `rest/watering` claim 启动生活过程，保留原申请身份，开始时间为实际授位时刻；排队时间不产生收益，不由新的 Jev 申请替代旧队列。

暂停、关闭、归档期间无 need/天气/土壤变化；重开无离线补算。裁判屏障虽然现有公共时钟仍推进，`hold` 排除整段生活时间并顺延未发生的结束边界，不积累疲劳、休息收益、雨水、浇灌或季节损耗；同时更新内部推进游标到冻结段末，防止恢复后把这段时间补算。已经发生的开始、消耗和观察时间不改写。已扣水不退回，待恢复再完成剩余进度。成功事件仍按低频生活，后台按实际获准时间积分，不能用摘要补出休息或照料的 Jev 决定。

## Godot 公共字段

`EventSnapshot.life` 为公共投影，不直接作为所有 NPC 的上下文。严格解析与版本校验需要同步扩展，Godot 只显示服务给出的实际位置、进度和状态，不自己计算库存或需要。

| 字段 | 有限模式内容 |
|---|---|
| `weather/transition` | 实际 kind/cloud/rain/warmth、公开来源与证据；独立 transition 给出阶段、原起态/端点、真实 elapsed/duration/held 和开始/结束边界；场景效果同步实际条件，不提前显示最终天气 |
| `shelters` | 已有设施/区域身份与真实遮蔽边界，不增加另一份地图坐标权威 |
| `plants` | 设施身份、可见 dry/balanced/wet 外观、真实照料状态与进度；水分数字可作为公开环境测量，但不会自动教给远处 NPC |
| `rest_actions/care_actions` | 真实占位 claim、开始/结束、elapsed/duration/held、完成或中断、来源证据。排队仍在 `social.resource_use`；没有私有需要数字或猜测的理由 |
| `season` | 模板声明的固定季节，仅调已配置土壤损耗系数 |
| `props/supply_sources` | 原快照的同一库存增加 water/watering_can；配送仍显示真实途中/送达状态 |

完整观察可按既有权限查看 `NPCState.needs`，有限模式保持真实公开表现。切换玩家观察模式不会给 NPC 添知识，原始供应商诊断、密钥、提示与他人私有身体体验不会进入公共 life 字段。

## 第一条公开 HTTP 红测试与后续垂直片

第一条 tracer 用实际 `create_app`、现有会话/管理员/快照 HTTP：配置一个露天 NPC、一个无窗室内 NPC、可用遮蔽设施和真实天气来源。`LifeModels.providers()` 创建实际 `JevDecisionProvider` 与 `LLMProvider`：分别由 `httpx2.MockTransport` 和 `httpx.MockTransport` 返回离线 HTTP 响应。管理员响应包含 `TransitionWeatherStep`；Jev 的实际 SDK 请求记录各人物 state，固定策略先返回 wait，再让露天人物选择 move。只替换外部模型 HTTP 与时钟，默认外网守卫，不直接修改 EventState 或调用私有推进函数完成验收。

首片已按此路径红转绿：管理员 POST 快回 `202 queued`；合法自然过程开始；半程快照条件严格处于起终值之间；露天请求含实际观察，室内请求不含未知外部天气；只有后续有效 Jev move 才开始移动，真实进入区域后体感改变。原红点是严格模板尚无 `life` 与天气声明，接线后通过真实公开接口验收。

| 后续公共 HTTP 片 | 必须可观察的结果 |
|---|---|
| 无来源/瞬变/混合非法 | 整计划无天气、公告或库存部分变化；中文原因和已有能力内方案；普通日常请求不会被词表误拒 |
| 身体需要与独立休息 | 完整快照显示按相同实际时间变化；自己的 Jev 含本人需要，别人的请求不含；位置/占位前没有休息收益 |
| 座位竞争及社会规则 | 两人抢最后位置只有一人实际休息；另一人自主等候/求助/离开；instant social 不结束旧休息，租用到期不能继续恢复 |
| 饮水争抢 | 最后一份仅消费一次、改善一次；旧模型返回时重新核验；重复收据或连续 care 不再次扣同一动作的水 |
| 带来源资源与浇灌 | 先从真实供给点配送 water/tool；途中不可用；无工具/水/位置无照料；实际开始扣水，半程土壤有部分变化，完成无第二次扣水 |
| 停止照料和工具复用 | 中断保留已浇水与消耗，释放后下一人才能用同一现场工具；不产生第二套库存或把邻近工具当现场资产 |
| 室内植物/知情边界 | 户外雨改变实际暴露植物，屋顶/室内植物不淋雨；远处 NPC 后来观察有新来源，不补写旧 witnesses |
| 模型失败和背景运行 | 故障保留仍有效的旧意图/等待，没有自动 rest/drink/同意求助；背景只积分真实时间与旧动作，不用摘要造新选择 |
| 暂停、屏障、恢复与归档 | 所有生活量在停止因果时不积累，旧开始/消耗时间保留；重开读取原进度/库存，无重采样、双消费或离线变化 |
| 正常裁判与有限展示 | 真实天气/休息/照料证据进入既有裁判，程序无固定 M 修改；Godot 有限模式能理解条件和进展且不泄露私有需要 |

离线 transport 响应证明执行、隔离、时间和资源机制，不证明真实中文自主反应、延迟、负载、费用或外部供应商容量。根代理已完成真实 Godot → 本地 HTTP 的生活场景运行，模型仍使用明确 fixture；真实 AI 评估待用户配置凭证后单独运行，不能混入 pytest。

## 第三段 b 实施记录

2026-10-09，第一片从真实 `create_app` 与 HTTP 写 `test_life.py`：配置本地晴天到多云的渐变、一名露天人物、一名无窗室内人物和已有遮蔽长椅，固定响应先等候再独立选择移动。实际 red 在模板入场处出现：当时生产模板拒绝 `life` 与天气声明，保留了严格能力边界；没有把纯规则的类型检查称为 HTTP 验收通过。

初始生产分工是新 `life_types.py`、`life.py` 与公开 HTTP 测试；中央模板、库存、会话、认知和事实提交由核心接线。`life_types.py` 只依赖 `choice.values`，不 import `models`；`life.py` 可读取 `EventState`，不依赖 `world`、会话、存储或模型调用。各规则返回 `LifeDelta`，由唯一会话提交者应用公共 `values.FactProposal` 并创建知情记忆。事实始终给出实际 `time_ms` 与明确 `listener_ids`，室内无窗人物不作为天空见证人。

最小天气配置为 `LifeConfiguration.weather`，包含 `initial`、`zones`、`shelters`、`sources`、`profiles`。入场一次调用 `namespace(event_id)`，来源、区域、过渡和设施引用按事件独立。合法普通状态为 `clear/cloudy/light_rain`，只允许相邻状态变化；预兆至少 1 秒、最多 10 分钟，渐变至少 1 秒、最多 1 小时。这些是本片的有界游戏参数选择，未声称是用户给定的数值或真实气象测量。云量达到 0.4 的无雨条件归为多云，正雨量归为本模块的小雨；类型拒绝矛盾的初态/终点名称、零时长和灾害名称。

实际接口是 `LifeSystem(policy)` 的 `initialize(event)`、`validate_world(event)`、`validate_weather_step(event,state,step)`、`admit_weather(event,state,step,request_id=...)`、`advance(event,state,interval)`、`observe(event,state)`、`hold(event,state,elapsed_ms)`、`choices(event,state,npc_id)` 与 `public_view(state)`。`advance` 接收已经完成物理推进的候选：事件时间等于 interval 末端，life 游标等于 interval 开始，每名 NPC 的活动段连续完整且无重叠；重复区间、其他事件或旧 epoch 拒绝。

曝光矩形采用半开 `[min,max)` 边界且不允许面积重叠。`activity_spans(motions)` 只切分通路/世界执行器给出的真实 `MotionSpan`，不另建轨迹；核心补未登记的静止 NPC，真实到达与曝光边界必须保留。天气冻结只更新游标、未来期限与 held 记录，不改变旧 `scheduled_at_ms`、真实 `started_at_ms` 或已发生的天气事实。

玩家投影为 `LifePublicView{weather,transition,shelters,rest_actions,season,plants,care_actions}`，不包含人物的私有知情缓存。NPC 只得到自己的 `LifeChoiceView`；封闭无窗时当前天气为 null，有窗可见云雨但不获得外部温暖度，植物只给本人已观察的外观/证据，不给土壤数字。休息与照料只在共用分配器实际授位且物理位置、意图用途、容量、资源均合法后开始。

收尾 Standards 审查指出，最初直接注入 `AIProviders(models,models,"fixture")` 只验证公开程序路径，没有经过实际 SDK 适配器，与上述外部边界承诺不符。现在所有生活用例均经过真实 Jev SDK/LLM HTTP 适配器；FIFO 复用的 `SocialModels.providers()` 也使用相同边界。保留原选择和 completion 策略，实际 LLM 负责输出 schema 校验与结果解析；裁判门控位于 mock HTTP 响应处。未安排的角色返回固定 503，配置 `max_attempts=1` 防止隐式重试，模式标签仍为 `fixture`。测试额度与上下文上限是离线配置，不声称测量了供应商容量。

迁移后先复验天气 tracer（1 passed），再定向运行整个 `test_life.py`（8 passed），不运行全仓测试或真实网络。公开 HTTP 验收共 8 个用例：真实天气渐变与室内隔离、最后座位两人竞争、最后一份水唯一消费、按真实时间浇灌与远人知识隔离、天气开始前/后取消两个边界、FIFO 三秒租期恢复与原申请授位、裁判屏障/暂停/关闭/离线重开继续照料。生命周期用例确认 30 秒真实照料后土壤为 38，60 秒裁判等待和暂停/离线均不累积需要或浇灌；恢复剩余 30 秒后土壤为 56。全程只消费一份水、工具不消耗，旧开始与消耗事实不改写。这些具体数值来自明确测试模板的游戏速率。

默认目录保留原 4 authored 普通主题与 1 个可选 AI 候选，再添加 `life-garden`（3 人）、`social-courtyard`（3 人）、`social-reading-room`（6 人）、`narrow-path-tea`（2 人）。新增 14 人各有独立来源记忆、目标与方向关系；事件入场命名空间保持身份/记忆隔离。社会样本复用同一机制，窄路茶歇以容量 1 的真实通路提供工单 18 已实现能力的普通入口。目录公开入场与重开回归共 10 个用例，不改变原 33 名 authored NPC 的位置或内容。
