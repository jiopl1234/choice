# 公开邀约、承诺与共享座位协商合同

2026-10-09。对应工单 [14](../.scratch/ai-godot-event-world/issues/14-voluntary-invitations.md)、[15](../.scratch/ai-godot-event-world/issues/15-shared-rules-and-negotiation.md)，沿用 [第三段边界](phase3-contract.md)、[内容合同](content-contract.md) 与 ADR-03、04、05、06、08。纯类型、预检、执行候选与中央会话已接通；本模块的 13 条公开 HTTP 定向测试通过。默认两模板与 Godot 演示由整体集成另行验证，不把固定响应的演示配置写成真实中文质量或用户已测得的偏好。

## 第一条可演示路径

庭院服务站把“愿意的话，到公共桌旁共同停留一会儿”的公告送到现有 `common-table`。公告经过服务站已有的出发等待和确定性旅行过程，到达后才张贴。相关人物可以看到、走近阅读或经实际对话得知；公告为公开事实，不等于所有人已知。

林可以独立选择接受并承诺，陈可以独立拒绝，周可以只接受而不承诺。接受不预留座位，也不启动移动。林仍需自己的 Jev 选择移动与使用公共桌；在活动窗口内连续真实占位达到约定时长，程序才记录履行。已经承诺后主动改变活动、资源失效或机会取消，会记录中断；到期仍未完成会记录未履行。两者都不推断恶意。周只有非约束的参加意向，到期未到不能被记作违约。

第一种活动固定为 `meet_and_stay`：使用已实现的移动、设施占位和时间推进。公告中的“喝茶、讲故事、照料植物”等文字没有执行权限；饮茶仍须单独满足已有饮水动作的真实库存与位置条件。首片不把尚未实现的照料行为当作履约条件。

## 第二条可演示路径

管理员让有权限的服务站在公共长椅处张贴“讨论座位轮换办法”的议题。议题不包含代表 NPC 作出的提案或表决。模板允许的相关 NPC 各自选择是否提出 `fifo_timed_seat` 的一种时段方案；首片仅有 5 秒和 10 秒两个演示选项。随后进入有截止时间的投票，相关人物各自赞成一个实际提案、反对全部方案、明确弃权，或未回应。

达到模板的法定人数和严格多数条件后，模板指定的授权人还须独立 Jev 选择批准或拒绝。程序随后执行先到先用、限时释放的座位分配。反对者可以公开异议、取消排队或离开；程序仍保证资源容量。规则生效证明规定程序已满足，不证明所有人内心认同。互惠、争议与让座只形成有来源的经历，再进入既有反思和 M 裁判。

5 秒、10 秒以及下文的窗口是便于离线演示的可配置实施默认值，不是人物需要、真实供应商容量、费用或用户预算的测量结果。

## 模板能力与权限

新增 `social` 模块版本 `1`，依赖已实际启用的 `movement`、`facilities`、`conversation`、`delivery`。增加能力 `publish_invitation`、`resource_discussion`、`social_choice`、`timed_seat`。配置须同时有对应类型、预检、执行逻辑与公开会话测试；仅添加 JSON 声明不能启用功能。原模板不声明社会模块时保持现有行为。

最小新增配置如下。种子引用入场时一起改为事件命名空间 ID；禁止生成器重写权限、阈值、资源、人物槽或制度程序。

| 类型 | 必需字段与含义 |
|---|---|
| `NoticePermission` | `source_id`：已有供给点；`facility_ids`：允许实际张贴的已有设施。供给点具有公告派送服务，不假称纸张库存或 NPC 主持人 |
| `MeetingProfile` | `id`、`facility_ids`、`response_window_ms`、`activity_window_ms`、`required_stay_ms`；全部为正有界整数，`required_stay_ms <= activity_window_ms` |
| `ResourceGovernance` | `resource_id`：已有设施；`owner_id`：真实 NPC；`proposer_ids`、`voter_ids`、`user_ids`；`turn_options_ms`；`nomination_ms`、`voting_ms`、`authorization_ms`；`quorum`、`approval_votes`；`version` |

权限按已解析的 NPC 身份执行，不能根据姓名或 `NPC.role` 中出现“管理员、老师、主人”就授予权限。模板可以用显式角色绑定配置这些名单，运行时必须编译为完整 ID。所有名单去重、非空、属于本事件；授权人属于相关人物。`1 <= quorum <= len(voter_ids)`，`len(voter_ids)/2 < approval_votes <= len(voter_ids)`。首片最多两个真实提案，每人至多一个提案、一个不可追写的选票；一种资源同时最多一个未结束的协商。

庭院示例绑定 `store`、`common-table` 和 `bench`，邀请林、陈、周；长椅授权人为林，三人都是提议人、投票人和使用者，法定人数 2、赞成票至少 2。默认会议窗口为回应 30 秒、活动 60 秒、连续占位 5 秒；协商为提名 20 秒、投票 20 秒、授权 20 秒。实际模板 ID 在入场后变为 `<event_id>:<seed_id>`，不在引擎硬编码这些名字。

第二个公开验证使用已有 `neighborhood-reading` 的 `store`、4 位容量的 `bench` 与 `shared-table`，显式配置阅读室人物的同类权限。六名投票人的示例要求至少 4 票赞成、法定人数 4；六人自主申请四个座位能演示真实排队。复用同一模块、状态机、分配器和 HTTP 接口，只改变模板数据。不能为第二模板添加分支代码伪装复用。

模板中的服务权限和治理权限在入场时形成有来源的初始设施告示。近处人物实际观察，远处人物以后阅读；不能把所有人的权限知识直接塞入私有初态，也不能等协商完成后追造一份过去的授权告示。

## 管理员的两个新步骤

继续使用 `AdminPlanner.plan(AdminRequest, AdminWorldView) -> ModelResult[AdminPlan]` 和现有四参数 `CompletionProvider`。不增加社会系统的直接模型执行入口。

```python
PublishInvitationStep(
    kind="publish_invitation",
    source_id=existing_source_id,
    facility_id=existing_facility_id,
    audience_ids=[existing_npc_id, ...],
    title=public_title,       # 1..100 字
    topic=public_topic,       # 1..400 字，只是公告内容
    profile_id=allowed_meeting_profile_id,
)

OpenResourceDiscussionStep(
    kind="open_resource_discussion",
    source_id=existing_source_id,
    resource_id=existing_facility_id,
    topic=public_topic,
    governance_version=existing_policy_version,
)
```

扩展 `AdminStep` 的严格判别联合，保留 `DeliveryStep`。管理员只选已有会议配置或开启已有制度的议题，不传 `accepted`、NPC 发言人、承诺、选票、授权结果、规则代码、任意时段或新权限。`AdminWorldView` 只增加公开可用的公告权限、会议配置和治理配置；不得加入人物私有需要、关系、记忆或其他事件信息。计划至多 8 步，听众至多 20 人；更大人数须由模板和公开测试同时扩展，不能暗自省略成员。

计划全部步骤的身份、命名空间、生命周期、权限、来源、位置、能力和库存一次预检成功后，才创建任何公告过程或配送预留。混合计划中最后一步非法时，前面公告和配送也不能发生。执行前再次核验本步骤的实际依赖：来源/目标仍在、位置与能力有效、权限版本有效、资源仍足够；普通 NPC 交谈造成的全局 `fact_version` 变化不是物流或公告失效理由。`epoch` 与生命周期仍须严格核验；版本戳用于记录提议依据，不替代实际依赖复验。

要求“让陈同意”不能生成一个接受步骤；给出中文原因“是否参加和承诺由陈自己决定”，并提供发布邀请的已有能力内替代。拒绝依据是类型和权限，不能用自然语言黑名单拒绝一切普通组织活动。模型/队列/超时故障成为可见的技术失败，不默认发布、同意或批准。

## 最小持久 DTO

以下均为严格、不可变值；所有引用都属于同一事件。列表及文本有界，事实和状态同事务保存。`None` 表示尚未发生，不填假时间或假证据。

| 类型 | 字段 |
|---|---|
| `NoticeState` | `id, request_id, step_index, kind`（`invitation`/`resource_discussion`/`cancellation`）、`subject_id, source_id, facility_id, journey_id, origin_x, origin_y, target_x, target_y, x, y, departed_at_ms, arrival_at_ms, held_ms, picked_up, cancel_requested, status, published_at_ms, published_fact_id`；状态 `in_transit/posted/cancelled/blocked`；`journey_id` 在未启用通路时为空 |
| `InvitationState` | `id, notice_id, source_id, facility_id, audience_ids, title, topic, profile_id, status, response_deadline_at_ms, starts_at_ms, ends_at_ms, evidence_ids`；状态 `publishing/open/active/closed/cancelled/blocked` |
| `InvitationResponse` | `id, invitation_id, npc_id, choice`（`accepted/declined`）、`simulation_time_ms, fact_id`；真实选择后才有记录 |
| `CommitmentState` | `id, invitation_id, promisor_id, beneficiary_ids, kind="occupy_facility", facility_id, required_stay_ms, promised_at_ms, declared_starts_at_ms, declared_deadline_at_ms, starts_at_ms, deadline_at_ms, held_ms, performing_since_ms, progress_ms, last_progress_at_ms, status, ended_at_ms, reason, evidence_ids` |
| `ResourceDiscussionState` | `id, notice_id, resource_id, governance_version, proposer_ids, voter_ids, owner_id, status, nomination_deadline_at_ms, voting_deadline_at_ms, authorization_deadline_at_ms, proposal_ids, selected_proposal_id, evidence_ids` |
| `RuleProposalState` | `id, discussion_id, proposer_id, kind="fifo_timed_seat", turn_ms, proposed_at_ms, fact_id` |
| `RuleBallot` | `id, discussion_id, npc_id, choice`（`support/oppose_all/abstain`）、`proposal_id`（只有支持时非空）、`cast_at_ms, fact_id` |
| `ResourceRuleState` | `id, resource_id, discussion_id, proposal_id, authorized_by, turn_ms, effective_at_ms, authorization_fact_id, evidence_ids, version` |
| `SeatClaim` | `id, rule_id, resource_id, npc_id, origin`（`voluntary_request/existing_use`）、`sequence, requested_at_ms, status, started_at_ms, expires_at_ms, held_ms, ended_at_ms, evidence_ids`；状态 `queued/using/released/expired/cancelled/skipped`；旧占位转换的 `sequence/requested_at_ms` 为空，不伪造本人申请 |
| `SocialState` | `notices, invitations, invitation_responses, commitments, discussions, proposals, ballots, rules, seat_claims, last_advanced_at_ms` |

承诺的 `beneficiary_ids` 固定为承诺时邀约听众中除本人之外的身份；若为空，使用真实公告服务来源作为对象。承诺内容是上述有执行语义的固定动作，公告主题不变成任意代码。保存原始承诺事实与时间，再追加履行或中断事实；不修改旧承诺文字、旧选票或旧记忆。

协商状态为 `publishing/nominating/voting/awaiting_authorization/active/rejected/expired/cancelled/blocked`。邀请的接受记录不等于承诺，规则的选票不等于授权。没有选择的 NPC 没有响应/选票 DTO，界面显示“尚未回应”，不能伪造 `declined` 或 `abstain`。

## 独立 NPC 选择

继续调用现有 `JevDecisionProvider.choose(state, question, options)`，每次只包含一名 NPC 的私有字段与其已知证据。不建立社会系统的全知批次，不合并不同人物的记忆。问题明确命名该人物；本段不新增 Jev 对话生成能力。

选项由程序构造为完整代码并映射到类型，运行时再次核验；不能接受模型自己拼出的 ID 或任意文本动作。已有 `wait/move/use/drink/talk/reply/end` 保留适用语义。

| 新动作 | 真实前提与效果 |
|---|---|
| `accept_invitation:<id>` | 本人是听众、已知公告、回应窗口仍开、尚未回应。记录本人接受意向；不移动、不占位、不保证别人参加 |
| `decline_invitation:<id>` | 同上。记录本人的拒绝；不推断私有理由，不强制改变别人的意向 |
| `promise_attendance:<id>` | 同上，或本人已经接受但尚未承诺。独立选择才创建承诺；直接承诺时同时记录本人的接受事实。每人每次邀请最多一项承诺 |
| `continue_commitment:<id>` | 本人承诺未结束且已真实使用目标设施。明确继续当前占位，推进实际停留；不延长资源使用权、不替其他人接受 |
| `withdraw_commitment:<id>` | 本人的未完成承诺。记录自愿撤回；如果当前占位是该活动，释放本人该位置。既有停留和承诺事实保留 |
| `propose_rule:<discussion_id>:<variant>` | 提议名单内、已知议题、人在资源交互范围内、提名窗口开、本人及全局提案上限未用尽。提交程序给出的 5 秒或 10 秒实际方案 |
| `vote_rule:<proposal_id>` | 投票名单内、已知该真实提案、人在资源交互范围内、投票窗口开、没有既有选票。独立支持该提案 |
| `oppose_rules:<discussion_id>` / `abstain_rule:<discussion_id>` | 同一投票前提，且已知议题。分别记录公开反对与明确弃权，不能由未回应推导 |
| `authorize_rule:<proposal_id>` / `refuse_authorization:<proposal_id>` | 只有指定授权人，且已知实际候选和投票结果、人在资源交互范围内、授权窗口开。记录本人的独立批准/拒绝 |
| `request_seat:<rule_id>` | 本人具有使用权限、已知生效办法、人在交互范围内、没有其他活跃申请。申请现在或下一可用位置，有位时按该申请自动入座 |
| `continue_queue:<claim_id>` / `cancel_queue:<claim_id>` | 只处理本人真实队列项。继续等待保持当前位置与等候意图；取消只撤销本人尚未获得的位置 |
| `continue_seat:<claim_id>` | 本人仍实际占位并持有使用权。继续当前物理活动，不延长租用期限、不重新申请 |
| `release_seat:<claim_id>` | 本人实际持有租用权并占位。真实提前释放；可以成为别人观察到的让座经历 |
| `object_rule:<rule_id>` | 本人已知生效办法。记录公开异议；不自动撤销规则、修改容量、投票或取消本人排队 |

接受、提议、投票、批准与异议是即时社会动作，保留原有物理意图和占位。现有 `world.execute_choice` 在动作前会释放本人占位，不能直接把这些动作丢给该路径。只有实际移动、离开、撤回活动、释放位置或权限期满才改变占位。语言模型可以在这些既定行为后表达中文，但发言内容不能替换所选方案、增造承诺、票或授权。确定的行为声明本身无需再由自由文本成功返回才能成立。

异步结果沿用当前生命周期/epoch/本人知识/有效期核验，并根据当前菜单重算合法性。技术失败不选择“接受”或“拒绝”；队列超时不会自动投票。真实时间窗口可能结束，此时显示“未收到有效回应/未获足够票/未获授权”，不归因为 NPC 明确拒绝。若模型的当前上下文超限，明确等待或失败，不截断其他固定相关人物以凑出有效制度结果。

## 事实来源与认知传播

未启用通路模块时，公告出发时间为当前模拟时间加来源的 `dispatch_delay_ms`，到达时间再加 `ceil(distance/speed*1000)`；复用现有直线移动/配送过程。启用 [通路模块](traffic-contract.md) 后，公告、物资和 NPC 必须通过同一次权威通路推进与容量分配，公告也在真实入口等候；不另算直线时长绕过瓶颈。`arrival_at_ms` 可以是更新的预计到达，`published_at_ms` 只记真实完成最后一段的时刻。张贴之前不能发出“公告已发布”事实。张贴来源为真实服务站；回应、承诺、提案、选票、批准与异议的来源为实际选择的 NPC；履行/期限等派生事实引用相应已存在的声明与实际行为事实。社会对象 ID 不伪装为尚未注册的 `WorldFact.source`。

所有事实通过现有 `world.observed_fact` 的统一来源校验和记忆机制产生。需要为统一事实入口增加可选的 `evidence_ids` 与 `public`，或提供等价的严格类型入口；保留已有调用语义。源与证据必须已存在且同事件。事实 `public=True` 仅代表可以被公开观察，不代表全员知道。

张贴时的目击者沿用真实观察范围。迟到 NPC 在实际范围内阅读时生成**当前时间的新观察事实**：`source=原公告或公告更新事实 ID`、`public=False`、`witnesses=[该 NPC]`、`evidence_ids=[原事实 ID]`。本人获得相应记忆；不补写旧公告的 `witnesses`，不把旧时间的记忆塞给迟到者。每人每项公告更新只记录一次阅读，防止每 tick 重复记忆。

远处说出的参加意向只在实际说话地点产生目击者，不自动传给活动现场所有人。正式规则提议、选票和授权要求本人位于资源交互范围内，形成真实现场记录与公告更新。投票汇总是已发生公开选票的程序结果，不读取私有意向；授权人必须实际得知这个结果。NPC 输入不能直接引用世界总表的全局接受率、未知选票或他人承诺。

完整记忆、承诺与公开制度事实进入现有正常反思、识破与 M 证据，不新增信任分公式或热闹度奖励。有限玩家视图只展示已公开声明与过程，隐藏私有理由、模型原始诊断和私有心理。完整玩家观察也不为其他 NPC 生成新知识。

## 实际履约与资源执行

承诺状态为 `promised -> performing -> fulfilled`，另有终态 `withdrawn/interrupted/unfulfilled`。开始真实占位且已到活动开始时间才进入履约。连续停留计时使用实际设施 `occupants` 和本人 `use` 意图；移动到门口、发言、接受人数、后台摘要和动画都不算履约。进入/退出占位、开始/结束窗口及冻结点处结算真实区间；不能拿处理时的占位状态假称前一整段时间已占位。

活动窗口内连续达到 `required_stay_ms` 时追加履行事实，引用原承诺及实际设施使用事实。未完成前改变物理活动或失去可用资源，终结为中断并保留已发生的进度；不会自动替 NPC 再次承诺或重新移动。窗口结束而未完成为 `unfulfilled`，说明实际未完成的内容与时间，不写“背叛、懒惰、失信者”这样的心理结论。已履行后离开、公告取消或规则变化不会改写为未履行。

规则激活后，资源的全部新占位都经过同一个分配器。当前 `use:<resource_id>` 菜单和执行校验必须转为 `request_seat:<rule_id>`，不能保留绕过规则的通道。未得知办法的人走近后实际阅读公告；不能因为远处总表已有规则就让他无来源地表态。

一个人最多一个活跃申请，队列按实际提交顺序编号；同一提交事务内处理冲突。无空位时建立实际 `wait_resource` 意图，NPC 的菜单清楚说明“有空位时入座”。下一位置空出后，如果此人仍在范围内、未取消且仍保持该等候意图，按原申请授予占位和限时租用权；这是原选择的继续执行，不是替 NPC 作一次新的接受选择。已移动离开或改变活动的队列项标为 `skipped/cancelled`，不瞬移入座。

租用到期由程序释放权限与占位，人物仍在真实坐标；记录“使用时段结束”，不能当作自愿让座。提前 `release_seat` 才记录自主释放。到期处理后，下一申请在当前实际处理时刻获得租用权，不按后台低频倒补多轮假入座。每次使用与队列处理复验当前容量；增加真实座位可以服务更多申请，不能重复授予或使占位超过容量。

规则生效时对已有占位只作**向后的权限安排**：原使用事实和开始时间不变，从 `effective_at_ms` 起最多继续一个新规则时段，并公开说明到期时间。对应租用权标为 `origin=existing_use`，引用原真实使用和新授权，申请时间与排队序号为空。不能追称原行为是在新规则下申请的，也不能删除以前的占位事实。原人物可以提前自主离开；到新权限截止时程序释放容量。首片一个资源最多一次规则激活，不支持凭自然语言随意修订、停用或给自己特权；未支持的改变必须明确解释。

提名到期后若无提案则 `expired`；否则进入投票。投票到期仅在真实选票满足法定人数且某一方案达到严格多数时进入授权。无多数、票不够、无人回应或授权到期均不激活；授权人明确拒绝为 `rejected`。满足所有条件且批准动作仍合法时原子写入规则、未来权限与授权事实。反对、弃权和未回应记录仍保留，规则不能回填“全体同意”。

## 时间、生命周期和提交接口

社会模块只持有不可变模板政策，不持有会话、存储、模型客户端或可变世界。实际公开纯接口返回下文的 `SocialDelta`，由核心统一应用和提交。

```python
SocialSystem(policy)
social.admit(event, plan) -> SocialDelta
social.choices(event, npc_id) -> SocialChoiceView
social.execute(event, npc_id, code) -> SocialDelta
social.advance(event) -> SocialDelta
social.reconcile(event) -> SocialDelta
social.hold(event, elapsed_ms) -> SocialDelta
social.cancel(event, intervention_id) -> SocialDelta
```

`SocialChoiceView` 只包含该人物已知的社会观察和合法选项，不包含其他 NPC 的私有字段。`admit` 对整个管理员计划再次预检，然后开始过程；非法返回安全领域失败或 `ValueError`，不得产生部分候选。`execute` 只执行程序当前菜单里的一个社会动作。`reconcile` 在真实设施使用/移动/资源失效等世界变换前后核对占位变化，先结算旧真实区间再改变承诺/排队状态。`advance` 处理实际到达、阅读、阶段截止、履约及位置释放，不调用模型，也不虚构缺少的高层选择。

核心仍是唯一提交者：在提交锁内整合候选、保存状态/语义事实/收据，再对外返回快照；锁外派发每名 NPC 的 Jev 请求。世界时钟推进先处理已知边界并结算占位区间，再处理变化，不能以一个 tick 后的状态补造此前行为。无变化返回原对象；有世界变化推进 `revision`，只有新增语义事实推进 `fact_version`。UI 快照不能只加一个社会字段而跳过严格状态验证和恢复校验。

所有窗口使用模拟时间；暂停不积累，重开没有离线补算。裁判屏障与现有配送一样冻结社会因果：`hold` 只顺延当前及未来的未完成阶段/租用期限，并扣除这段停留计时；已发生的出发、张贴、接受、承诺、投票和占位开始时间保持原值。承诺原声明的 `declared_starts_at_ms/declared_deadline_at_ms` 和原事实不可变，工作用的 `starts_at_ms/deadline_at_ms` 与 `held_ms` 明确表达因模拟冻结而保留的剩余时间，不改写 NPC 原话。公告旅行保留真实出发与位置，用 `held_ms` 排除冻结时长。屏障内不发布、不履约、不产生新票，批次提交后再继续。

更换焦点不取消后台机会，后台可按既有低频继续实际过程；只在统一调度器允许时逐名获得新选择，不能用总括摘要补出接受或批准。归档停止过程并冻结全部事实、队列与承诺；成功保留记录且按低频继续生活。关闭/暂停后返回的旧 epoch 提议不采用，真实调用账目仍按既有规则记录。

继续复用 `POST /v1/events/{event_id}/interventions` 的快速 `202 queued` 及收据绑定。新能力不新增“直接接受/投票”玩家 HTTP。现有取消接口仍返回**被取消的 intervention ID**，不返回取消命令的新 ID。未发出的公告取消；已经出发的公告继续保留真实行程，随后通过同一来源过程送达引用原机会的 `cancellation` 公告。已张贴后的撤回也须经过这一过程，到取消公告实际张贴时才关闭未来机会，不能先从远处把所有人脑中机会删掉。既有承诺记为机会取消导致中断，承诺原事实不消失。已激活的资源办法不能由取消原管理员请求倒改撤销。

## 公开投影

`EventSnapshot.social` 是严格公共投影，不直接序列化完整 `SocialState` 作为 NPC 输入。至少包含：

| 投影 | 玩家可读字段 |
|---|---|
| `notices` | 来源/目标名称、位置、运输/张贴/取消状态、真实发布时间 |
| `invitations` | 公开标题/主题、地点、窗口、状态、已公开的接受/拒绝/尚未回应 |
| `commitments` | 声明人、对象、内容、原声明时间、期限、履约状态、实际进度、中文事实原因和证据 ID |
| `discussions` | 资源、明确权限、阶段、剩余时间、真实提案、已公开选票、未回应人数、实际授权结果 |
| `rules` | 当前执行办法、时段、授权人/来源/生效时间；异议与未参与不会被压成“认同” |
| `resource_use` | 真实容量、占位者、租用剩余时间、公开队列、释放/取消记录 |

公开进展和已发布声明足以在有限模式说明“公告在路上、林承诺了、陈拒绝了、有人排队、时段结束”；不暴露他人的私有原因、需要、信任、系统提示或供应商诊断。模型等待只显示可解释的等待/不可用；不把未回应伪装成拒绝。

## 公开 HTTP 验证范围

测试入口为实际 `create_app` 会话和 HTTP 接口。只控制外部时钟与真实 Jev/LLM SDK/HTTP transport；默认外网守卫保留。可用受控模板配置位置、权限和时段，不能直接改运行世界、调用私有 helper 成功后声称公开验收。下表保留整体合同的验证范围；本模块已完成的定向覆盖见文末，未列为已完成的范围仍须整体集成验证。

| 场景 | 公开可观察断言 |
|---|---|
| 有来源邀请 | `202` 迅速返回；来源等待和旅行期间未张贴、NPC 未知；到达后公告/真实来源/记忆出现 |
| 迟到阅读与隔离 | 远处 NPC 起初没有公告选项；本人移动到范围后有新观察时间；旧公告 witnesses 不变，别人的私有记忆不进入请求 |
| 接受、拒绝、承诺 | 各 NPC 的真实独立 Jev 请求选出不同结果；无接受者自动移动；只有实际 promise 产生承诺 |
| 实际履约 | 承诺人独立 move/use；容量不足不算到场；连续占位满足时长才 fulfilled，事实与裁判输入引用真实来源 |
| 中断与到期 | 承诺后本人独立改活动、真实依赖失效、机会取消、窗口到期分别有事实原因；已完成事实和旧记忆不回滚；单纯 accepted 不算违约 |
| 原子预检、重复收据 | 混合计划末步越权/跨事件/坏来源时无公告、无库存部分变化；重发同收据只有一次派送和一次规划 |
| 普通交谈不废弃机会 | 管理员规划等候时真实 NPC 发言增加 fact_version，来源/位置/权限未变仍合法；真正依赖变化和旧 epoch 拒绝 |
| 无虚假默认选择 | Jev 429、timeout、未知 usage 或上下文超限只形成技术记录/等待；没有自动接受、投票、批准或固定 M 增量 |
| 提议与有限投票 | 管理员只发议题；相关人物独立提出两个选项并投票；到截止自动转阶段，没有无限协商或补票 |
| 越权与缺授权 | 不在权限名单的 NPC 选项不可用，伪返回不执行；票够但授权人拒绝/未回应不会激活；伪管理员批准字段整计划拒绝 |
| 异议不是一致同意 | 真多数与授权激活时仍保留反对/弃权/未回应；异议人可以离开/取消排队，私有心理和 M 不被程序改写 |
| 真实容量冲突 | 多个独立请求抢最后座位时只有合法数量占位，其余 FIFO；普通 use 无旁路；离开队列不瞬移入座 |
| 公告与配送共用通路 | 通路启用时 NPC、公告和物资竞争同一瓶颈；公告排队且最后一段完成前未张贴，不保留独立的瞬发或直线路径旁路 |
| 规则执行与自愿让座 | 租用到期真实释放，下一请求在实际处理时刻入座；到期事实不同于自主 release；既有使用历史保留 |
| 冻结、晚到、后台、恢复 | 屏障不积累履约/选票且不改旧时间；暂停晚返回丢弃；后台获得独立选择机会；保存重开读取原票/承诺而不重采样；归档完整冻结 |
| 两模板与有限模式 | 同一 HTTP 流在庭院和阅读室复用机制，身份/记忆不串；有限快照能解释来源、期限、履行、异议和分配，不暴露私有原因 |

随后由根代理做真实 Godot → 本地 HTTP 过程演示与有限模式图像检查。固定供应商响应证明状态、来源、隔离与分配机制；真实中文选择质量、真实延迟、负载和费用须用户后续配置凭证后另行测量，不混入 pytest，也不拿 fixture 结果替代。

## 实施接线接口

`choice.social_types` 从 `choice.values` 导入严格值与共用 `FactProposal`，不导入世界模型。`SocialPolicy.bind(event_id)` 只给真实人物、供给点和设施引用加事件命名空间；活动配置的 `profile_id` 保留配置 ID。实际能力代码为 `publish_invitation/open_resource_discussion/social_choice/timed_seat`，社会即时菜单项的 `kind="social"` 由核心映射到 `social_choice`，不能被普通 `supports("social")` 过滤掉。

`choice.social_admin.step_definitions()` 返回两个步骤的本地 `$defs`；核心把它们加入管理员严格判别联合、根级本地 `$ref` 和完整批次预检。`validate_step(step, SocialAdminView)` 只读取公开权限与本事件身份。供给点库存检查继续由实际配送能力负责；社会执行候选不修改库存。

`SocialSystem(policy, courier=...)` 返回 `SocialDelta(state, occupancies, intents, facts, courier_requests)`。它不持有会话、存储或模型客户，也不提交世界。核心先按顺序应用事实，再安装完整候选状态与物理补丁，最后统一校验和保存；同一 Delta 的后续事实可以引用先前刚建立的真实事实。`SocialState.validate_references(...)` 校验事件命名空间、权限绑定、实际声明作者与事实类型、议题内候选、选票、授权和座位来源。

| 公开入口 | 中央调用时点 |
|---|---|
| `initialize(event)` | 入场时创建已有设施治理告示；按实际范围观察 |
| `preflight(event, steps)` / `admit(event, plan)` | 整个混合计划的所有能力预检成功后才组合候选 |
| `advance(event)` | 统一时钟与通路推进后，结算公告、真实承诺区间、协商期限、座位到期与 FIFO |
| `choices(event, npc_id)` / `execute(event, npc_id, option)` | 只一名人物的已知信息与精确合法菜单；即时社会分支保留物理动作 |
| `request_seat(event, npc_id, resource_id, purpose=...)` | 自愿使用、社会停留、休息和照料共用唯一实际占位账 |
| `release_seat(..., at_ms=None, reason=None, voluntary=True)` | 自主提前释放用默认；生活完成/中断使用实际结束时间与 `voluntary=False`，不假称让座 |
| `reconcile(event)` | 普通物理行为后结束已经离开的申请；离开前先结算旧占位区间 |
| `cancel(event, request_id)` | 未出发部分取消；已出发或已张贴机会由同来源真实派送撤回公告；不倒改授权 |
| `hold(event, elapsed_ms)` | 移动未来期限和累计冻结时长，保留旧承诺、原声明时间和真实开始时间 |
| `blocks_use(event, resource_id)` | 已启用轮换的设施禁止普通 `use` 绕过分配器 |
| `public_view(event)` | `notices/invitations/responses/commitments/discussions/proposals/ballots/rules/resource_use` 列表；不包含人物私有字段 |

通路适配器实现 `CourierPort.preflight(event, source_id, destination_id)` 与 `progress(event, notice)`。`CourierRequest.notice_id` 同时是统一通路的 actor ID；所有未来出发请求必须先登记，再与人物和配送进行同一次推进。张贴时间取实际 `arrived_at_ms`，缺行程必须失败。无历史运动投影时，只把可证明在张贴时静止的人计为旧时间目击者；其他人通过当前时间的实际阅读获得知识，不补改旧公告。

## 本模块实施验证

`tests/runtime/test_social.py` 的 13 个用例通过实际 HTTP 会话覆盖：来源等待与旅行；独立接受、拒绝和承诺；真实连续占位履约；有反对票的多数选择、独立授权与 FIFO；三种混合计划末步非法时零部分效果；已张贴机会真实运输撤回；迟到阅读与人物知识隔离；自主撤回保留已发生进度；授权人拒绝和未回应；容量不足导致实际未履行；启用通路时未拾取公告取消清除待发行程。重复命令不产生第二次规划或世界效果，响应仍返回原 intervention ID 和当前状态，不固定重放旧的执行中状态。

测试显式提高供应商时间窗预约上限，以容纳受控时钟下密集的离线请求；这些数值不改变生产默认，也不代表测得容量或费用。固定供应商响应验证程序语义，未验证真实模型的中文表达、选择质量、真实延迟或账单。本段不调用真实模型，也不运行全仓测试；两默认模板、跨模块恢复及实际 Godot 展示由整体交付的测试和图像证据覆盖。
