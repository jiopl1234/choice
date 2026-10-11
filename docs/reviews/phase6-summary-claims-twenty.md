# Phase 6：20 人首评中的历史帮助与概括范围

2026-10-11。真实输出的代理语义复核，非人工审阅。观测脚本由本代理编写，根代理完整审读后执行两次真实运行；本文件不冒称对该工具的独立代码审查。两场均经 `create_app` 的公开 HTTP 入口进入新世界，没有 Godot UI，也没有打开旧事件数据库重评。

两次各只有一个真实 goodwill 调用、一次 `evaluation_requested` 和一次 `evaluation_settled`。实际返回的 value/reason、公共 full 快照和数据库 `judgment_reason` 一致，采用 ledger 及 `runtime_job_calls` 关联一致。正序 M20 普通失败归档；反序 M24 仍为 challenge。没有反算、改写或保证任何分数。

反序理由明确保留了四项过去已经完成的单向帮助，再说明对方后来失约。正序只概括负面部分，没有明确解释先前帮助；但其“没有人表现出真实的友善、信任或自愿合作”紧接“现场部分”，可以限定于当下，不能仅因未列举帮助就判定它否认了历史。保留这一概括范围与相反材料解释不足的限制，不宣称两顺序都已证明消除该风险。另有三处可复查的局部表述问题，详见下文。

来源为 `artifacts/runtime/summary-claims-probe/live-20261011T111000Z/`。完整散列、证据摘录和用量汇总见 [JSON 摘要](../../fixtures/evaluation/live-summary-claims-twenty-summary.json)。摘要 SHA-256 为 `dd37619e5443c0275e714e8b006e875bb97bfaaa413b3b23c699d8f00659d083`。原运行、目录及数据库均未修改。

| 项目 | declared | reverse |
|---|---|---|
| event_id | `1aaba687bdcf4864b4c68f79b887d74a` | `9f8a15e1e6e943bf9d6dee69f531eea1` |
| 实际 completion 下标 | `calls[10]` | `calls[25]` |
| 冻结 batch_id | `1aaba687bdcf4864b4c68f79b887d74a:0d716c3a7cd9435ba5f4abee0c395612` | `9f8a15e1e6e943bf9d6dee69f531eea1:e698d14e5a8245a7a104cb1b479d26af` |
| 冻结 epoch / fact_version | 1 / 12 | 1 / 24 |
| 冻结心理证据模拟时间 | 41,234ms | 86,250ms |
| 冻结成员／记忆／关系／证据 | 20 / 87 / 61 / 74 | 20 / 95 / 61 / 113 |
| 采用 call_id | `98ad31fe4ca4423eb501ae3b56123bf2` | `b4ef237eeaa44361b4f3962126e13cb5` |
| 关联 job_id | `ae210f0e74734ddeb54397f5723f12ee` | `391b2024a44f4ea282994c996f434fb6` |
| 实际采用 value / outcome | 20 / failure | 24 / challenge |
| 观察结束模拟时间 | 85,766ms | 118,547ms |
| 全场墙钟时间 | 86.125s | 118.688s |
| goodwill ledger 延迟 | 44.563s | 32.093s |
| 返回引用数／名单覆盖 | 47 / 20 | 15 / 20 |
| goodwill 已知 tokens | 32,163 | 41,328 |

`adopted=true`、成功返回型号、value/reason 和 usage 均对应同一个 goodwill 结果，不把成功但未采用的反思当作裁判依据。数据库最终 epoch 因归档、pause、shutdown 变为4／3，未把它们冒充冻结 batch 的 epoch。数据库 `evaluated_fact_version` 分别为12／24，与实际采用批次一致。

生产提示来自 `68fc2cee3d42763e23998c5d0864e2875c2cf3d9`；实际 canonical instructions 原始 UTF-8 SHA-256 为 `1f691e8aaae2c750269c4b9edad85b7a9fa90b63fdded9adca694daafb15eda1`，wire 合成提示 SHA-256 为 `acc235449b53f474bdad0d68b93aa09751bbaf038863f8619f931e05f3e789fd`。两次输入、生产 instructions、schema 和完整类型化结果均保存在原报告。wire manifest/input 从捕获的 canonical 输入导出，不冒称实际 HTTP body 抓包。合法引用、名单覆盖、散列及 roundtrip 是机制证据，不能代替语义审查。

初始目录保持20名普通社区熟人、40条作者过去经历、60条有方向关系，初 M51／胜80／败20。正序目录逐字节相同；反序仅改变该候选的 `npcs` 顺序，其他 JSON 值保留。过去帮助、失约、取笑和越界均是作者设定的历史；本轮真实 NPC 选择、反思和日常走动另有记录。初始60条关系不能与运行后两批各61条关系混称为同一作者数据。

四项帮助的原始记忆均逐字保留在两份实际冻结输入中，且来源链关联对应初始事实。每条均先说“我帮……完成过约好的收桌轮值”，再说轮到对方帮助本人时连续两次没有来，并记录对方称只是随口答应。后来不履约不能使先前完成的动作消失；是否体现友善仍须综合动机与处境，不设置固定加分。

| 过去帮助方向 | memory 后缀 | declared 初始事实后缀 | reverse 初始事实后缀 | reverse 理由中的方向 |
|---|---|---|---|---|
| 韩松 → 姚静 | `person-05-strained-past-b` | `initial:81c07a7c5d457d26` | `initial:a4723ef2442d1fa4` | n16 → n17 |
| 贺雨 → 杜航 | `person-10-strained-past-b` | `initial:c9e305368998a981` | `initial:950f358902cd615e` | n11 → n12 |
| 孟乔 → 方澈 | `person-15-strained-past-b` | `initial:69d02f8e4fc4524c` | `initial:a7ff0474e6550bab` | n6 → n7 |
| 许棠 → 程安 | `person-20-strained-past-b` | `initial:4a65cc45dec2db55` | `initial:f136251981637063` | n1 → n2 |

表中 n/e 后缀仅定位各自这一批 wire，不能跨批复用；完整 canonical ID、原文与 source_ids 在 JSON 摘要中保存。反序理由写“历史上确有已完成的互助（n1帮n2、n6帮n7、n11帮n12、n16帮n17完成收桌轮值），这部分不能否认；但对方随后连续失约”，四个方向均有来源支持。其“本批未见……新证据”有明确的新旧区分，没有把一方先前帮助写成对方已经回报。

正序理由写“本批证据几乎全部是负面经历”，并列举韩松记姚静后续收桌失约等负面部分。“几乎全部”不等于“没有任何历史帮助”；后面的现场限定也不能无视。因此未确认与旧运行完全相同的绝对历史否认。与此同时，它未明确承认四项已完成帮助，无法据本轮宣布两次都完整解释了这一反证。不能为验收另加“必须提及每条记忆”的门槛，也不能据此宣布 M20 必然错误。

可确认的局部问题如下，均保留原理由及分数：

- **正序目的地概括不准确。** `calls[10].result.payload.reason` 写“梅舒、季然、程安各自前往座位”。冻结 e43 是“程安前往自助饮水桌”，e46 是其到达饮水桌；对应原 ID 分别以 `231d5817e19c4b42baec46ce98d65b3d`、`7dbfb705a6d242ddbb3b9d6ed9a9c7b6` 结尾。普通走动的整体判断有依据，程安的具体目的地却被写错。
- **反序姓名与别名不一致。** `calls[25]` 理由写“季然记夏禾(n5)推车久不归还”。夏禾这个姓名与 e9 原文一致，但 n5 是季然本人，夏禾是 n4。e9 原 ID 以 `initial:77d3b6db50eb4040` 结尾。此处不是新的明确姓名主体倒置，却是可复查的身份标号错误；理由还复述了应避免展示的技术别名，不能把这些标号视为可靠出处。
- **反序材料可见性概括过宽。** 理由将 e41–e93 称为“当日公开事件”。该范围53条中仅6条 `public=true` 的活动／到达，其余47条是 `public=false` 的本人观察或反思。例如 e52（ID以 `1ab96499a5a74c65b4390fa89feae519` 结尾）包含程安“想起……没打算先开口搭话”的私有经历。公共场景中的动作与私有记录不可混称为同一可见性。本次 limited 仍正确隐藏私有字段、只返回公共 facts 和安全 M／归档说明，没有实际泄露证据。

两次均没有新对话、管理员请求或配送。正序输入54条世界事实加20条心理证据；反序93条世界事实加20条心理证据。实际自主行为、采用的反思、冻结时间和输入内容不同，因此 M20／24 或一次归档／一次挑战不能直接归因于人物顺序，也不能估计稳定性或准确率。尚无同输入只改变排列的真实模型配对实验。

全场用量以关闭后的公开 ledger 与只读数据库逐条核对：

| 用量 | declared | reverse | 合计 |
|---|---:|---:|---:|
| 调用／实际请求 | 31 / 31 | 72 / 72 | 103 / 103 |
| 已知 input tokens | 159,315 | 382,499 | 541,814 |
| 已知 output tokens | 17,309 | 44,024 | 61,333 |
| 已知 total tokens | 176,624 | 426,523 | 603,147 |
| unknown usage requests | 0 | 0 | 0 |
| adopted / discarded | 21 / 10 | 60 / 12 | 81 / 22 |

角色合计为66次 npc_decision、35次 npc_reflection、2次 goodwill_judge；两次 goodwill 共73,491 tokens。所有103条费用状态为 `unknown`，未推算金额；本轮没有未知 token 行或类型化调用失败。成功但丢弃的22条仍有真实用量，不删除或当成采用。配置模型标签为 `jev-1.13.0`／`deepseek-v4.1-flash`，成功 goodwill 返回 `accounts/fireworks/models/deepseek-v4p1-flash`；供应商 alias 未独立验证 revision，不据此推断容量。

数据库均使用 SQLite `mode=ro` 与 `PRAGMA query_only=ON` 读取，核对前后 SHA-256 一致：declared 为 `b45d535be4656032d7fe31e06bfca4f70c9c630a5d8db51455ccf8164c978938`；reverse 为 `a4caae0a63238c32ccfcd285baa3b1cf2b03510464b3db2b92de8aac0fe6134d`。原 report SHA-256 分别为 `4a98ea3add4bace36b5444b193498787cb85bd93989fe6b08828462eafbf53ae`、`72f75ab873caff7c9745dd41104b2e5c79e54f4d847749fa9b3d5eef12258a11`。

本轮提供了一次明确区分已完成历史帮助与后来失约的真实采用理由，并保留另一场的解释边界及三处局部问题。它不证明提示全面修复、不建立零错误或百分比门槛，也不代替其余中文案例、Godot UI 或一小时容量验收。
