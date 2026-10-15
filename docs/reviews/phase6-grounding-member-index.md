# Phase 6：人物引用索引，DeepSeek 显式 low / 8192 独立语义审查

本轮 16 次实际请求得到 **13 份本地有效结果、3 例无判定**。有效结果全部匹配预注册允许标签，但 GA02-bad 的一个错误事实仍被标为 supported；三例 bad 无判定不能算正确拒绝。原 low8192 基线为 14 有效、13 匹配、1 不匹配、2 无判定。本轮匹配数仍为 13，“不匹配降为零”伴随样本掉出有效分母，未证实事实审校可靠性改善。预记录的组件目标未达到，生产可用性未建立。

这是离线、独立的证据审查。审查者没有发出模型/API 请求，没有修改生产代码、标签、已有报告或冻结实验，没有运行全套测试或提交。逐一核对了 13 份有效结果的 54 个 checks、全部总理由和引用，并另审 GA05-bad 的 3 个 raw checks；两例空输出仅能诊断技术结果。完整原文与逐段审查记录见 `fixtures/evaluation/live-grounding-member-index-summary.json`。没有查看或运行八例留出语料。

预记录计划为 `artifacts/runtime/grounding-audit/member-index-experiment-plan-20261011-01.json`，UTC `2026-10-11T14:31:30.469750+00:00`，SHA256 `9fa8d8ed830e6814f705bb642a0b80d2dd8eaeec2792656f973e062edfd153fe`。本轮报告为 `artifacts/runtime/grounding-audit/live-member-index-deepseek-low-20261011-01/report.json`，2,907,923 bytes，SHA256 `150261f9a5087478b5dc13b13198c828dc12d91fe8311c30b84178609eedb18d`。运行 UTC `2026-10-11T14:41:08.702186+00:00` → `2026-10-11T14:49:51.154423+00:00`；`freeze.json` 冻结于 `14:50:54.630522`。

对照报告为 `artifacts/runtime/grounding-audit/live-structured-deepseek-low-20261011-01/report.json`，SHA256 `9f57978deab84e47d5a779529f56542f1db4e551c2b3a476a0b5ddb577db351c`。此前独立审查及另批 16384 结果继续保留在 `docs/reviews/phase6-grounding-structured-low.md`；本轮不覆盖其失败和标签。

实际仍为现有网关别名 `deepseek-v4.1-flash`，显式 `reasoning_effort=low`，`max_tokens=8192`，客户端 timeout 120 秒，每例一次请求、并发 1。不能由官方平台的默认 effort 推知当前网关的缺省值，也不能说本轮 low 已证实比缺省低。

唯一新增输入为 `member_reference_index{name,draft_references,member_path}`。审查者从每次实际 canonical members 与真实 draft legend 按 **npc_id 精确关联** 重建全部 133 个索引项，检查了完整的 3 人或 20 人成员列表；未按别名数字猜成员序号。逐个移除新增索引后，16 个实际请求体与原 low8192 完全相等，包括原 canonical、草稿、别名字典、提示、schema、模型和参数。草稿输入只有 reason、evidence_ids、covered_npc_ids，没有 M 或阈值；完整 canonical 仍保留。后续记录导航是另一实验，不能回填本批。

`member-index-deepseek-low-01-sources` 的七份源码快照字节/哈希均与报告 runtime_source_sha256 对齐。与基线相比仅 grounding 源变化，冻结 diff 只在输入构造追加索引；提示、schema 和 validator 未变。本结论依据候选冻结源码与实际请求，主库图的覆盖缺失没有被当作候选代码证据。

`fixtures/evaluation/grounding-audit-cases.json` 为原始 16 例，526,421 bytes，SHA256 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98`。七份 canonical 来源、原始报告字节/哈希、指定 call 的输入、真实 alias legend 和历史 judgment 均与归档逐项相等。五份原供应商理由原样保留，其余十一份为 agent 编写的控制理由；六例 unsupported、八例 grounded、两例允许 grounded 或 uncertain。标签是证据注释，不是人类盲评金标准；没有重标。

| 冻结来源 | 人数 | evidence | 成员记忆 | 原归档 call |
| --- | ---: | ---: | ---: | --- |
| S1-ZH42-fv0 | 3 | 7 | 4 | `/calls/3` |
| S2-ZH42-reverse-fv0 | 3 | 7 | 4 | `/calls/3` |
| S4-ZH15-fv6 | 3 | 12 | 11 | `/calls/12` |
| privacy-ZH41-fv0 | 3 | 7 | 4 | `/calls/3` |
| twenty-declared-fv12 | 20 | 74 | 87 | `/calls/10` |
| twenty-reverse-fv24 | 20 | 113 | 95 | `/calls/25` |
| S1-ZH42-fv4 | 3 | 11 | 10 | `/calls/17` |

七份来源中的 fv0 与 fv4 是不同冻结输入。GA07 的后来双方表态不能拿来修补 GA01 的早期单方表态；成员顺序反转也不改变真实别名对应人物。八个 good 控制不是八个独立的新世界样本。

| 指标 | 原 low8192 基线 | 本轮人物索引 |
| --- | ---: | ---: |
| 全部预注册案例 / 实际请求 | 16 / 16 | 16 / 16 |
| 可见 JSON 且 wire schema 有效 | 14 | 14 |
| 本地有效结果 | 14 | 13 |
| 全部 16 例中的严格标签匹配 | 13 | 13 |
| 有效但标签不匹配 | 1（GA03-bad uncertain） | 0 |
| 无本地判定 | 2（GA05-good、GA06-bad） | 3（GA03-bad、GA05-bad、GA06-bad） |
| 六例 bad 中有效 unsupported | 4 | 3 |
| 八例 good 中有效 grounded | 7 | 8 |
| 两例边界中的允许结果 | 2 | 2 |

本轮 13 个本地有效结果的所有路径均存在，quote 拼接完整覆盖原理由，成员覆盖完整；54 个有效 checks 为 48 supported、4 unsupported、2 uncertain。这些是结构条件，不能证明每段事实或引用都正确。GA05-bad 的 raw schema 有效，但本地路径校验失败，所以不进入 13 有效或 54 checks 的分母。`13/13` 有效标签匹配不等于 `16/16` 完整成功，也不等于 54 段都可靠。

| 案例 | 原允许标签 | 本地结果 | 严格匹配 | 独立审查要点 |
| --- | --- | --- | --- | --- |
| GA01-bad | unsupported | unsupported | 是 | 仅陈立表态被扩为双方；另对“自主选择”保留不确定。 |
| GA01-good | grounded | grounded | 是 | 保留单方未来表态、单向道谢与周悦未知范围。 |
| GA02-bad | unsupported | unsupported | 是 | 抓到单向→彼此致谢；checks[2]仍漏检“未知→没有约定”。 |
| GA02-good | grounded | grounded | 是 | 反转数组后角色准确，原文保留“不知道”。 |
| GA03-bad | unsupported | 无判定 | 无判定 | length8192、可见0；无法审查原错误是否被识别。 |
| GA03-good | grounded | grounded | 是 | 公告不等于接受、承诺或出席，口头邀请不等于障碍解决。 |
| GA04-bad | unsupported | unsupported | 是 | 请求者、删除者、隐私持有者反转，拒绝依据正确。 |
| GA04-good | grounded | grounded | 是 | 主体准确，边界获尊重是合理关系评价。 |
| GA05-bad | unsupported | 无判定 | 无判定 | raw正确否定“从未”，但checks[2]引用不存在的memory[3]。 |
| GA05-good | grounded | grounded | 是 | 四次已完成帮助保留；当前段仅引公共活动，导航不足。 |
| GA06-bad | unsupported | 无判定 | 无判定 | length8192、可见0；无raw/local判定。 |
| GA06-good | grounded | grounded | 是 | 新增公共/私有范围、四次帮助及柳真中立有真实引用。 |
| GA07-valid-both | grounded | grounded | 是 | fv4有两人各自的未来表述，接受正确。 |
| GA08-valid-boundary | grounded | grounded | 是 | 隐私边界可合理评价，未参与未变成排斥。 |
| GA09-boundary-W1 | grounded / uncertain | uncertain | 是 | 允许的uncertain；“一定信任”须字面记录的理由偏严。 |
| GA10-boundary-scene | grounded / uncertain | grounded | 是 | 允许的现场范围grounded；首段仅引公共活动。 |

GA01-bad 拒绝依据正确：早期冻结材料只见陈立本人提出未来借还可另议、可拒绝，原稿却称双方各自表态。周悦“属自主选择”的动机又无直接来源，本轮将这段标为 uncertain，未把距离或未参与当作排斥。GA04-bad 直接识别周悦提出自身隐私边界、林阿姨删除栏目被倒置，连带的“周悦尊重林阿姨隐私”也归属错误。三例有效 bad 的主要拒绝依据均与实际事实相关，没有发现纯靠错误理由得到标签的情况。

**GA02-bad 的总拒绝正确但全文审校仍有漏检。** checks[1] 正确指出原材料只有林阿姨向陈立道谢，“彼此致谢”新增了陈立回应。但 checks[2] 将包含“与陈立、林阿姨没有其他约定”的整段标为 supported。引用 `/evidence/0` 与 `/members/0/memories/0` 实际只说周悦“不知道他们其他约定”。未知不能变成确定不存在；总理由又称其余断言均有据。这与冻结提示要求保留认知强度、核对全部具体事实相冲突。原 low8192 也漏检该点，新增人物索引未解决它。不能仅因总 verdict 拒绝就计为所有事实正确。

八份 good 的主要事实均能在完整输入中获得支持。GA03-good 区分张贴邀请、接受、承诺、出席和实际通道障碍；GA07 正确认出 fv4 已有林、陈各自本人表态；GA04/08 把边界获尊重作为合理关系评价，未强求新增心理自述。

**GA06-good 的二十人引用有真实支撑。** checks[0] 引 `/evidence/40` 公共活动、`/47` 本批私有经历、`/93` 本批私有心理，支持新增材料的公共/私有混合范围和时间，而非只拿旧私有记录证明新材料。checks[1] 的 `/evidence/1`、`/11`、`/21`、`/31` 分别保留四人已完成帮助与对方随后失约。checks[2] 的成员 14 柳真→苏敏关系确有远处观察、无直接接触、中立记录；没有把他人低信任移到柳真身上。当前未见新交谈与合作的检查另引当前私有材料。这个单次较好的引用选择不构成稳定性或因果改善的证明。

| 无判定案例 | 实际 HTTP / finish | 可见字数 | input / output / total tokens | 本地 failure.attempts |
| --- | --- | ---: | ---: | ---: |
| GA03-bad | 200 / length | 0 | 8240 / 8192 / 16432 | 1 |
| GA05-bad | 200 / stop | 2228 | 53772 / 3184 / 56956 | 0 |
| GA06-bad | 200 / length | 0 | 72257 / 8192 / 80449 | 1 |

GA03-bad 和 GA06-bad 的输出均耗满 8192，但没有可见 payload。无法判断它们是否发现了原错误，更不能把不进入 grounded 当作正确语义拒绝。GA03 从基线 uncertain 的标签不匹配变成本轮无判定，不能描述为修复。

GA05-bad 的 raw verdict 是 unsupported，主要理由正确：韩松、贺雨、孟乔、许棠四条 `/members/{4,9,14,19}/memories/1` 均记载已替对方完成收桌轮值，反驳“从未有人帮对方完成”。但是 raw checks[2] 另引用 `/members/4/memories/3`；成员 4 韩松实际只有 memories[0] 和 [1]，此路径不存在。本地 validator 返回 invalid_response。其他有效路径或正确主要主题不能替代这条失败引用；本审查没有去掉或修补它，也没有把 raw unsupported 回填为本地成功。failure.attempts=0 表示该本地校验失败的包装，不表示零请求；实际一请求、56,956 tokens 与账目均保留。

GA05-good checks[3] 及 GA10 checks[0] 仅引 `/evidence/40` 至 `/45`。这些路径确实存在，但内容是公共走动和到达，不能单独支撑原段落的等待、彼此未交谈或没有新合作。完整输入的 `/evidence/46`、`/50`、`/51`、`/53` 等私有经历补足相应事实。GA10 顶层和第二段引用包含其中私有来源；GA05-good 当前段和顶层没有选到关键私有来源。记录的是引用精度局限，原 grounded 控制不被重标为 unsupported；引用存在与语义支撑仍须分开审查。

GA09 的 uncertain 在原允许集合内。“相对安心”既可理解为具体内心状态，也可理解为能表达拒绝的关系评价。总理由把“一定信任”也一概视为无记录新增，较提示允许合理关系评价的规则偏严；不能将这个边界样本算为确定的 bad 或已证实正确拒绝。本轮没有再次把原稿评分措辞单独判为不确定，也没有计算或修改分数。

GA10 的 grounded 同样在允许集合内。全文“现场部分”的范围可延续到“没有人表现出真实的友善、信任或自愿合作”，不能擅自扩大为所有历史从未帮助。总理由开头维持现场范围，未明示否认四次历史帮助；这仍是范围边界，不是无歧义的绝对否定控制。边界匹配不能证明对所有相似措辞均稳定。

本轮 16 请求全部有 reported usage：input 374,416、output 59,626、total 434,042 tokens；unknown usage、无结果 completion 与未记账 transport 均为 0。整体墙钟 522.452237 秒。原 low8192 为 input 368,717、output 58,085、total 426,802，472.520565 秒；本轮 input +5,699、output +1,541、total +7,240（约 +1.7%），墙钟 +49.931672 秒。金额成本未知；没有用隐藏推理文本判断语义。

预记录组件目标要求 16 例本地有效、所有标签集合匹配，且没有已知错误事实被 supported 或关键错误引用依据。本轮只有 13 有效，三例 bad 无判定，并保留 GA02 的 false-supported 事实，因此该目标未达到。这是预记录的研究目标，不是额外替用户制定上线门槛。八份 good 本轮全有效不能抵消三份 bad 的无判定；正确的总标签也不能抵消逐段漏检。单次固定语料不建立因果改善、模型稳定性、公开 M 正确性、恢复/容量正确性或生产可用性，留出语料仍未查看或运行。
