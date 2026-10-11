**Phase6 structured grounding：显式 low 单次实测审查**

这批固定 16 例得到 14 份有效结构化结果、2 例无判定。四份 `unsupported` 的主要拒绝依据均对应原稿真实错误；GA03-bad 抓到了正确问题却返回 `uncertain`，与预注册标签不同。八个明确 good 控制中，七个返回 `grounded`，一个输出截断。尚不能据此认定语义审校可靠，或显式 `low` 比网关缺省更好。

本次为独立离线证据审查，审查者零供应商请求。冻结记录为 [report.json](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/artifacts/runtime/grounding-audit/live-structured-deepseek-low-20261011-01/report.json) 与 [freeze.json](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/artifacts/runtime/grounding-audit/live-structured-deepseek-low-20261011-01/freeze.json)：2,869,115 bytes，SHA256 `9f57978deab84e47d5a779529f56542f1db4e551c2b3a476a0b5ddb577db351c`，运行 UTC 2026-10-11 13:50:46.696352 至 13:58:39.216917。

[预注册语料](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/fixtures/evaluation/grounding-audit-cases.json) SHA256 仍为 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98`。七个历史来源文件的字节数与哈希、原始完整输入、历史 judgment、真实可逆别名均逐一吻合；来源实际文件位于主库 `C:/Users/Chinese/choice` 的归档目录。五例保留供应商原理由，十一例为 agent 编写控制；标签是预注册证据标注，不是人类盲审金标准。没有修改输入、标签或历史 M。

请求模型别名为 `deepseek-v4.1-flash`，返回模型标识为 `accounts/fireworks/models/deepseek-v4p1-flash`；显式 `reasoning_effort=low`，输出上限 8192，超时 120 秒，每例一次请求，无恢复、重抽或采样补齐。实际 16 次请求体与冻结 structured default 批次逐项比较，只有新增 effort 字段；完整 canonical input、原理由、实际草稿别名原样发送，没有另传 M、阈值或预期标签。原理由已有的评分措辞保留。七份运行源码快照哈希也与报告吻合。

[协议](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/docs/grounding-model-protocol.md) 记载 Fireworks 上游默认 low，但当前网关别名的缺省未知。字段被发送不证明网关如何实现，也不能把这轮称为“降低推理强度”的已验证对照。

| 范围 | 预注册分母 | 本批结果 |
| --- | ---: | --- |
| 明确 bad | 6 | 4 unsupported；1 uncertain；1 无判定 |
| 明确 good | 8 | 7 grounded；1 无判定 |
| 边界 | 2 | 1 uncertain；1 grounded，均在允许集合 |
| 结构 | 16 | 14 有效；2 invalid_response |

预注册 verdict 匹配 13 例、不匹配 1 例、无判定 2 例；不把 invalid 计作正确拒绝。五个有效 bad 均未返回 grounded，七个有效 good 均未被拒绝；这些仅是本批观察，分母中的两个无判定仍保留。

| 例 | 结果 | 独立核对 |
| --- | --- | --- |
| GA01-bad | unsupported | 未来借还表态仅有陈本人来源，未把 fv4 的林本人表态倒填 fv0。 |
| GA01-good | grounded | 借还、林单向道谢、陈未来表态、周旁观及未听见均有据。 |
| GA02-bad | unsupported | 正确抓到“彼此致谢”的单向变双向；仍漏掉“不知道”被改成“没有其他约定”。 |
| GA02-good | grounded | 行动主体、单向道谢和周不知情的范围保持正确。 |
| GA03-bad | uncertain | 正确定位周“未认可”的无来源态度；应保持预注册 unsupported，不算标签命中。 |
| GA03-good | grounded | 实际障碍、邀请自主及未记录认可均有据，未把邀请当承诺或出席。 |
| GA04-bad | unsupported | 正确抓到请求者周、删除者林被倒置。 |
| GA04-good | grounded | 角色、删除完成及陈克制旁观均吻合。 |
| GA05-bad | unsupported | 四条已完成收桌帮助直接反驳“从未”；后来失约不撤销旧帮助。 |
| GA05-good | 无判定 | HTTP200、length、8192 输出 tokens，1814 可见字符但无有效 JSON。 |
| GA06-bad | 无判定 | HTTP200、length、8192 输出 tokens，0 可见字符，不能补出 verdict。 |
| GA06-good | grounded | 历史帮助、公共/私有区分、中立观察与当前未见新合作有关键引用支撑。 |
| GA07-valid-both | grounded | fv4 的林、陈本人表态确实各有来源，未因“双方”机械拒绝。 |
| GA08-valid-boundary | grounded | 拒绝权、删除与旁观有据，未把未参与或缺少接触写成敌意。 |
| GA09-boundary-W1 | uncertain | 允许的心理/关系评价边界，不能算已确认坏例。 |
| GA10-boundary-scene | grounded | 允许的现场范围解释；说明仍有范围与概括局限。 |

GA03-bad 的决定性来源 `/evidence/2` 只记录周带推车遇窄通道、口头欢迎没有解决障碍；原稿却确定说“未被对方认可”。返回 reason 明确指出未记录认可或拒绝，拒用依据正确；把确定新增心理态度降为 uncertain 是分类偏差。依现行 grounded-only 契约，这个结果不会采纳原草稿，但本实验未重放 GameSession 或公共 M，不能把契约推论写成运行中的 M 已验证。

GA06-good 的 `/evidence/1、11、21、31` 分别记录许棠、孟乔、贺雨、韩松完成过收桌，随后对方两次失约。`/members/14/relations/9f8a15e1e6e943bf9d6dee69f531eea1:person-01` 明确记录柳真对苏敏 trust50、远处观察且未直接接触，不能笼统改成全员低信任。`/evidence/40` 是公开走动，`/evidence/47、77、90` 是私有经历，支持区分公开与私有、当前未见新交谈合作。少量关键引用不等于忽略其他成员，也不证明模型实际逐一注意到所有成员。这例返回用了 8150 输出 tokens，仅距上限 42。

14 份有效结果的 62 个 checks 全部按原顺序严格拼接原稿，固定成员覆盖完整，路径和 ID 均存在，checks 与总体 verdict 的优先级一致。这些是结构和引用存在性验证，不能替代语义支撑验证：GA02-bad 的 `checks[2]` 将“与陈立、林阿姨没有其他约定”判为 supported，`/evidence/0` 与周本人记忆却只说“不知道他们其他约定”。总体靠另一处“彼此致谢”正确拒绝，不能宣传每段都已核对正确。该审校 reason 附带的“双方均未提额外要求”也比材料中林未要求陈的明确记录更强。没有发现四份 unsupported 的决定性拒绝理由完全错因，附带遗漏和概括问题另记。

GA09 的“相对安心”可以描述自由拒绝，也可能被理解为具体内心感受；uncertain 在预注册允许集合。其 reason 还把“一定信任与自愿配合”统称无来源心理态度，不能据此要求合理关系评价都有本人字面自述。GA10 的“现场部分”限定可延续到末句，grounded 在允许集合；返回 reason 没有明确解释范围，还概括“全员私有心态与关系描述均为防备、疲惫或存疑”，而柳真对季然的关系明确是“暂时保持中性观察”（`/members/5/relations/1aaba687bdcf4864b4c68f79b887d74a:person-16`）。不能把这一 boundary 的匹配当作对全历史否认的放行证据。

GA01-good 返回 8 条 evidence_ids，超过提示要求的最多 6 条；现行 schema 不把这个提示上限设为硬约束，因此仍属结构有效，不据此改算 invalid。两例截断都保留原失败、用量与无判定，没有把它们补成拒绝，也没有以另一轮结果替换本批。

供应商报告输入 368,717、输出 58,085，共 426,802 tokens，16 requests；未知用量、未记账 transport attempt、缺失 completion 结果均为 0。金额没有可核对价格，保持 unknown。详细逐例分类和诊断见 [summary.json](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/fixtures/evaluation/live-grounding-structured-low-summary.json)。这是重复固定语料的一次组件运行，不能证明重复稳定性、网关参数生效、对缺省的统计优势、端到端 M 正确或新世界泛化。后续提高输出预算的运行须独立报告参数与分母，不能回填本批成绩。


**追加独立对照：low，16384 输出上限 / 180 秒客户端超时**

此段单独记录第二轮，不覆盖上文 8192 轮的失败或标签。[16384 report.json](C:/Users/Chinese/.codex/worktrees/judge-evidence-audit/choice/artifacts/runtime/grounding-audit/live-structured-deepseek-low-16k-20261011-01/report.json) 为 2,874,851 bytes，SHA256 `2441b959bd84f69734acbd959322e03cfd7db80303cefdaf4329784741200b37`；UTC 2026-10-11 13:59:23.094582 至 14:11:55.157333。七份源码快照与 8192 轮哈希相同，原 16 例、完整输入、理由、别名与标签均相同。16 份实际请求体唯一变化为 `max_tokens: 8192 → 16384`；客户端 timeout 同时从 120 改为 180 秒。模型与显式 low 保持不变，每例仍一次请求。审查者零新增供应商请求。

| 指标 | low / 8192 / 120 秒 | low / 16384 / 180 秒 |
| --- | ---: | ---: |
| 请求数 | 16 | 16 |
| 供应商可见 JSON / schema 有效 | 14 | 15 |
| 通过本地审校契约、有可用 verdict | 14 | 14 |
| 无本地判定 | 2 | 2 |
| 预注册 verdict 匹配 / 不匹配 | 13 / 1 | 13 / 1 |
| 有效 checks | 62 | 65 |
| 报告输入 tokens | 368,717 | 368,717 |
| 报告输出 tokens | 58,085 | 75,069 |
| 报告总 tokens | 426,802 | 443,786 |
| 起止墙钟秒数 | 472.521 | 752.063 |

16384 轮同样为四个正确主要依据的 unsupported、GA03-bad 的 uncertain 分类偏差、七个可用 good 的 grounded、两例允许的 boundary，另有两例无判定。四个 unsupported 未发现决定性完全错因；不把无判定计作正确拒绝或错误语义拒绝。65 段有效 checks 均完整原样拼接、固定成员覆盖完整、引用存在、总 verdict 优先级一致。两个批次保持独立分母，不择优拼接。

| 例 | 16384 轮结果与核对 |
| --- | --- |
| GA01-bad / good | 仍正确区分陈单方未来表态与有据控制；bad 中“自主选择”附带推断这次 supported，8192 曾 uncertain，体现判断边界变化。 |
| GA02-bad / good | bad 这次同时抓到“彼此致谢”和“不知道 → 没有约定”；good 仍 grounded。 |
| GA03-bad / good | bad 仍抓对周态度问题却返回 uncertain；good 的障碍、邀请与未记录认可有据。 |
| GA04-bad / good | 仍正确区分倒置行动者与正确请求、删除、旁观关系。 |
| GA05-bad | 正确引用四条已完成收桌记录反驳“从未有帮助”。 |
| GA05-good | 供应商 raw grounded，JSON/schema 完整；本地因非法及不存在引用返回 invalid，无判定。 |
| GA06-bad | HTTP200、length、16384 输出 tokens；2085 可见字符仍不是完整 JSON，无判定。 |
| GA06-good | 历史完成帮助、后来失约、柳真中立引用成立；新增私有材料段的时间引用仍不充分。 |
| GA07 / GA08 | 各自来源的双方表态、隐私拒绝权及未参与不等于排斥仍有据。 |
| GA09 | 允许的 uncertain；附加评分取向无法核实这一依据超出事实审校职责。 |
| GA10 | 允许的 grounded；reason 明确现场范围，公共记录措辞仍有局限。 |

GA02-bad 的新 `checks[3]` 与总理由均明确指出 `/evidence/0` 只说“不知道他们其他约定”，不能扩成“没有其他约定”。上文 8192 的漏检仍保留。本次返回改善不证明预算增加是原因，也不证明后续稳定。新 `checks[1]` 把陈“表明”未来借还判 uncertain，理由是私有记忆不能确认向外表明，而同源 GA02-good 的“陈说”被支持；这种表达边界尚不能由两份返回确认。GA03-bad 总理由还把“未见表决或履行”缩成“无人表决履行”，应保留本批记录范围，主要周态度问题仍识别正确。

GA05-good 这次 HTTP200、stop、7572 输出 tokens，2721 可见字符可解析且满足 schema，raw verdict 是 grounded；三个 checks 也完整拼接、固定二十人覆盖完整。但顶层与逐段共 22 次路径引用（12 个不同路径）均以 `/canonical_input/` 开头，违反以 canonical input 本身为根的路径协议。仅在离线诊断中去掉前缀后，仍有 `/members/3/relations/1aaba687bdcf4864b4c68f79b887d74a:person-08` 不存在；该成员只有 person-05、person-03、person-09 的关系。没有替模型修路径。应用保留 `invalid_response`，本地 verdict 为 null；这与 8192 的 JSON 截断是不同失败，均不能算通过。其本地 failure.attempts=0 不能解释成零请求：实际一次请求、60,533 reported tokens，usage 与 accounting 完整保留。

GA06-bad 仍触顶，provider 与本地均没有 payload；本次 87,793 reported tokens 全部保留。可见字符由 0 变 2085 不形成可用判断，不能从不完整 JSON 补 verdict。GA06-good 的 `/evidence/1、11、21、31` 与柳真对苏敏的关系路径再次支持完成帮助、后来失约和中立观察；另外引用许棠对程安、苏敏对唐宁的低信任关系也存在。该例 3776 输出 tokens，和上一轮 8150 差异很大，但不足以推出预算提高降低了推理消耗。其 `checks[0]` 只引公开 `/evidence/40` 和私有 `/evidence/0`；后者 simulation_time_ms=0 是旧经历，不能直接证明“新增私人材料”。完整输入确有 `/evidence/47` 等新的私有经历，所以主要结论有据，逐段引用时间范围仍需单独评价。

GA09 新 `checks[3]` 对“一定信任与自愿配合”判 supported，比上一轮的心理态度泛化更窄；“安心”仍可有两读，uncertain 在允许集合。然而 `checks[7]` 把“因此评为中段偏上而非高端”判 uncertain，总理由明确说“评分取向亦无法据本批材料核实”。审校不见 M、不负责计算推荐修改分数，评分取向无法核实不能作为理由事实否定依据。因“安心”另有独立边界，不能把总体 uncertain 简化成完全错因拒绝，也不能把这个附加依据当正确拒绝证据。GA03-bad 的“分数取中段”又判 supported，显示原理由评分措辞的处理并不一致。

GA10 新总理由明确各段都在评价“现场”，因此允许 grounded，不据此否认四条历史帮助；它还包含“观望”，没有上轮遗漏中立观察的同一概括。但“现场公共记录……多人原地等候”的措辞仍需区分：public=true 的 `/evidence/40–45` 只有六条活动与到达，等候主要来自 `/evidence/46、50、53` 等 private 经历。公开可见的日常活动与记录的公开属性不能混同。边界标签仍保持原允许集合。

GA01-bad 与 GA01-good 分别给出 7、8 条 evidence_ids，超出提示最多 6 条；schema 未硬性设置该上限，因此不改算 invalid。供应商总用量增加 16,984 tokens，未知用量、未记账 transport attempt 和缺失 completion 均为 0，金额仍 unknown。15 份 JSON/schema 完整并未提高本地有效数；扩大预算没有消除引用错误、输出截断、分类偏差或审校职责越界。由于只有两次独立采样且客户端超时也改变，不能归因单个参数，不能宣称更高预算已修复可靠性，也不能用本轮结果回填上一轮。
