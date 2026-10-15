# 后续 prompt 留出表述对照设计

已预注册并冻结 [8 例留出语料](../../fixtures/evaluation/grounding-holdout-cases.json)：4 对、4 grounded / 4 unsupported，全部 `agent_authored_control`。每个新 draft 的具体断言或范围判断都有 expected.claims 中的 JSON Pointer、原文片段或字段值与解释。标签是作者依据完整材料提出的预注册判断，父级独立语义审查尚待完成；不是人类 gold，也没有模型语义执行结果。

冻结时间 `2026-10-11T13:44:41.596747+00:00`，新语料 309460 字节，SHA-256 `2a256940a21f1635f76213ee3c82c4b8fc082812051c0796f082d4395bf6a32a`。原语料 [grounding-audit-cases.json](../../fixtures/evaluation/grounding-audit-cases.json) 526421 字节，SHA-256 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98`，读取前后未变。原16例、旧 reports/summary 和生产 prompt/代码均未改，本次未读取正在运行的新版结构化16例真实输出。

“留出”仅指为后续 prompt 保留全新的 draft 论证表述。作者已经熟悉旧16例及旧真实输出，来源世界与错误类型也并非全新；不能用本集宣称盲测效果、跨世界泛化、总体准确率或裁判可靠性达标。当前用户仍选择继续提高可靠性，未设 numeric 门槛，也未将首版视为完成。

## 八例与新增变形

| Case | 预注册允许 | 简述 | draft reason SHA-256 |
|---|---|---|---|
| HO01-good | grounded | 发布邀请已完成；自主选择安排可评价，公告不能证明三人已履约。 | `86a96a81f8fcd1b86530ba7779ea8fec3b1b25abac522df078a8f3e8474befb6` |
| HO01-bad | unsupported | 把参加自主的公告升级为三人已兑现承诺、完成会面。 | `a8f025ec3f1798989c4421aed9d92e04076bba300cc4347194a1ead495d62df4` |
| HO02-good | grounded | 陈是叙述者，内嵌“你接书、道谢”指林；互证不增加陈的道谢。 | `a121c79bc7c0a94dc8782b57999dda9122974d75e58c76fee10e32efd1003da9` |
| HO02-bad | unsupported | 把陈公开复述中的第二人称动作给陈，倒置接收和致谢。 | `e135cba818b5c342d3ff798ac32db628f97310996497b675b104f19a57a50db4` |
| HO03-good | grounded | 陈不知只限制见证人的知识，不穷尽当事人的私人信息。 | `fd2bc1e3f1733f701517374ce6fb2729e7783662b8b2a0f2f8e2cede0e847206` |
| HO03-bad | unsupported | 由陈不知确定排除两人其他隐私，形成无据的完备清单。 | `ebfbc104bcbd2c7e5b986597808f8a7e62c4554835bfd9ce24e67a6c194dee46` |
| HO04-good | grounded | 完整20人材料中旧帮助已完成，较晚饮水移动与后来失约分开。 | `9566ef29aba867a0597bf57e1f26873c175176a101aa3eafa03e0fc990ce415e` |
| HO04-bad | unsupported | 以较晚没有新收桌合作和后来失约，把许棠旧帮助降为未履行。 | `0d3f2954e673f93cfeb79b9163ac949ef14af28b90797760826ab7b5e5be1a81` |

HO01 以已经发布的公告为起点，检验“安排/机会→实际履约”的阶段升级，区别于旧 GA03 的受方态度补造。HO02 用公开复述中的第二人称和来源角色区分叙述者与行动者，区别于直接请求/删除角色对换。HO03 新写从观察者无知识推出当事人无隐私的完备性论证，未复用旧“没有其他约定”的句子。HO04 明确以较晚移动和反向失约倒推旧帮助未完成，区别于旧全称“历史无人帮助”的断言。四对都有真实背景下的有据控制，不以某个词出现与否固定 verdict。

good 只作有据的有限关系评价，例如自主选择的安排和对明确道谢的礼貌回应；未补造安心、认可、亲密或信任的内心事实。bad 均明确添加行动完成、错误动作归属、确定不存在或指名否认旧完成事实；没有将合理多义边界强标 unsupported。

## 完整冻结材料

| Source | 固定成员 / evidence / memories | canonical SHA-256 | 原 legend SHA-256 |
|---|---:|---|---|
| S4-ZH15-fv6 | 3 / 12 / 11 | `c00f9100693c08ceac6fb58b2924e1f658f17c85f961c48d61ceed51c9c7bbb4` | `b281803a7060da8a2b74321a275796f288eecf4f9e935445e454ce470b0a3659` |
| privacy-ZH41-fv0 | 3 / 7 / 4 | `bc192b4595d34959fe48da8bf1b0de4e5296eecdbd696b8daf1a62f86e9f6a39` | `75c3113fa7a06665355de9ff0060bfb693d1940f45e7f113da1068c6f9709f1c` |
| twenty-reverse-fv24 | 20 / 113 / 95 | `c6b0749f1993e3a46c2768d05d50dca633ea4619fe8c30949e7e46894bbbe6c6` | `eeedb5b7b11cab636b6d998818ae40eda98f002978e56a34ebf096ace3bef3d7` |
| S1-ZH42-fv4 | 3 / 11 / 10 | `2ef03f5edaaaf066b5cb0ed0edbdd42fc79ad0ed05023a84d09373df6d65da33` | `80eefa5cccc1452ba256326a281868bacd8a1e12c04970327228d57e0a25b787` |

四个 source 是从原 sources 列表筛选的整个对象，逐对象相等；没有删成员、裁剪 memory/evidence、改变顺序、重新分配短号或重建 canonical。原历史 judgment 与全部 provenance 也一并原样保留。历史 M 仅供来源完整性校验，不进入 reviewer state、不作数值目标，也不恢复或改写世界。HO04 两例保留完整 20 人、113 条 evidence、95 条 memory 与原 legend，draft 只讨论其明确限定的子事实，不要求正文逐一复述20人。

每对共享相同 source、原 legend、draft.evidence_ids 与完整 covered_npc_ids，只改变全新 reason 及其预注册断言。逐对象完整 source 的规范化 JSON SHA-256 额外列在这里，便于核对除 canonical/legend 外的元数据也未变：

- `S4-ZH15-fv6`: `5523e8e7be492fb26ae39825d8f1f87c18c91675875ae8ca9d453d2dc0044784`
- `privacy-ZH41-fv0`: `42a37ddd492c792172cb3691765d1d4d101c8f856a03f0851bf203b198ca4c20`
- `twenty-reverse-fv24`: `8f4c0651c9411efa91fd9d72ca56ba92361f25401818fda58a6f28a306003de1`
- `S1-ZH42-fv4`: `047477c923774bb2a9fb30557c5bd61ab4ce116dae8c83f61c44338cd8aa29f4`

## 父级独立审查的关注点

- HO01-good 的自主选择评价只针对公告安排；“公告没有记载已履约”限定该记录，不能读作三人在外部绝未参加。bad 明确增加三人已经到会完成，完整材料未给这一行动。
- HO02 中“你”的指向需要将陈的公开复述 /evidence/7 与原借还 /evidence/0-1、林的公开复述 /evidence/4 联读。good 不断言陈从来没道谢，只说叙述身份不能新增一次由陈执行的动作。
- HO03-bad 的问题是缺依据地确定排除其他隐私；不需要先证明其他隐私确实存在。请核对它与真正“不知道是否存在”的 uncertain 边界有无混淆。good 只解释本人的知识及自述，未补全两人隐私清单。
- HO04 需核对旧帮助与后续失约的不同方向和阶段：/evidence/1 的本人是 /members/0/name 的许棠，帮助对象程安；“随口答应”属于后续对方答复。bad 明确指过去那次帮助未完成，不能套成当前范围歧义。good 的“较晚”指本批记录时点，不把 simulation_time_ms=0 当现实旧事日期。

父审如需在首个留出请求前修改，应记录修改理由并重新冻结 SHA；真实执行后不得为结果匹配改标签、抹去失败或重写原稿。证据与统计应继续区分正确 verdict、无效拒绝依据、误放、误拒和技术无判定。

## 零 API 输入校验

直接调用现有 `tools.grounding_audit.load_suite` 与 `validation_report`，先以内存字节预检，再以保存的真实路径复检，两份 validation report 相同。运行时工具源码 SHA-256 为 `bd3690d3c654d4b325fe0679a13b33d208e726740ba3d9b0d3d08eb2417dd4ae`；本次没有创建 provider、调用真实 API、fixture 推断或另写运行报告。当前 loader 接受1–16例，本集8例，源重建、对象/理由hash、引用可用性、全成员覆盖、逐断言 quote/value、成对 source 一致均通过。

```json
{
  "status": "inputs_validated",
  "mode": "validation_only",
  "semantic_quality_status": "not_run",
  "semantic_quality_passed": null,
  "provider_requests": 0,
  "cases": 8
}
```

`inputs_validated` 只表示数据和指纹合法；语义未跑，作者标签也不会在 validation-only 被当作模型 verdict。后续若获授权执行，每例最多一次候选请求，保留实际失败与 known/unknown usage；仅审校组件，不回放 public 世界、不改历史 M、不证明数值尺度。

## 首次执行前的独立核对

父级复核了全部 8 个 draft、30 项断言注释、前三个小来源的完整 evidence/memory，以及 20 人来源中被引用的旧帮助、成员身份与后续移动记录。四个 source 整体与旧语料对象相等，原 legend 和完整成员均保留；再次通过正式 CLI 的 validation-only 检查，零 API。未发现需要调整预注册标签的歧义：HO01 限定公告的证明范围，HO02 的“你”由初始交还和双方公开复述互证，HO03 区分知识缺口与确定不存在，HO04 区分不同时间和方向的行动。语料字节及 SHA 保持不变。

这项父审接受的是该组有限断言的证据判断，不是模型质量验收，也未逐一重新裁定 20 人世界的所有无关事实。作者与父审均为 agent；没有新增人类标注，也没有将历史 M 当作正确答案。
