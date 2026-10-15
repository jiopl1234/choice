# Phase 6：记录来源索引，DeepSeek 显式 low / 8192

16 例与首次留出八例的独立语义审查均已完成。**原16例保留15本地有效、14标签匹配、1不匹配、1无判定；留出八例标签均匹配，但 HO01-good 的审校总理由有无据推理。** 两个分母分别保留，不合并成功率，不把留出8/8写成所有理由正确、稳定可靠、生产可用或任务完成。

source-index 16 例语义结论来自独立审查者 grounding_spec_review 的冻结 artifact `artifacts/runtime/grounding-audit/live-source-index-deepseek-low-20261011-01/independent-semantic-review-grounding-spec.json`，45,531 bytes，SHA256 `67df798379e9c6b7296403fb8fc6d3ab37e9550f8bc09a69426d68170ca353e4`。本文报告者完整读取该审查，并将所有 65 个 checks 的状态、200 次路径引用、16 个总理由与实际返回逐项对齐。未重复深审全部旧归档；来源沿用此前七份原始 frozen canonical 的独立核对。留出八例的独立 artifact 为 `artifacts/runtime/grounding-audit/live-source-index-holdout-deepseek-low-20261011-01/independent-semantic-review-grounding-spec.json`，73,233 bytes，SHA256 `5b1f79d86ae3a0dbf4017c13a87fe0042251766604aca4d511607d2aab62aa90`。报告者同样完整读取并对齐了25checks、63次check路径引用、35次总路径引用和全部总理由。机器记录为 `fixtures/evaluation/live-grounding-source-index-summary.json`，两批逐段语义笔记均注明审查来源。

16 例预记录计划 `source-index-experiment-plan-20261011-01.json` 于 UTC `2026-10-11T14:54:21.471078+00:00` 记录，SHA256 `6ccbc50748b32e2c02d5704baf42d644ecb9107faa99c8f562cee6c32c45d43f`。唯一允许变更是在完整输入中追加 `source_reference_index`，把每个实际 evidence 和 member memory 的 ID 映射到全部原数组路径；原 canonical、草稿、真实 legend、人物索引、提示、schema 和 validator 保留。重复 ID 按多路径保留，不能只索引草稿引用或为 source-only ID 编造路径。

本轮 16 报告为 `artifacts/runtime/grounding-audit/live-source-index-deepseek-low-20261011-01/report.json`，3,139,903 bytes，SHA256 `e6b327611855ac4c53c16a79c9dbe37fb47b36132f4d667b101d1fd74b0912fe`，运行 UTC `2026-10-11T15:01:07.869295+00:00` → `2026-10-11T15:08:59.588644+00:00`。直接对照 member-index 报告 SHA256 `150261f9a5087478b5dc13b13198c828dc12d91fe8311c30b84178609eedb18d`。逐次去掉新增 source index 后，实际 16 请求体的其余字段完全相等。全部 1,054 个 ID/原路径对逐项匹配记录；本语料无重复 ID 组，未据此宣称覆盖了重复 ID 的真实模型行为。七份 `source-index-deepseek-low-01-sources` 源码快照与报告/计划一致，只有 grounding 模块相对 member-index 变化。

实际配置仍为现有 `deepseek-v4.1-flash` 别名、显式 low、8192 output cap、120 秒 timeout、一次请求/例、并发1。配置别名为 `deepseek-v4.1-flash`，成功返回的模型别名为 `accounts/fireworks/models/deepseek-v4p1-flash`；这两种记录分别与 member-index 基线保持，不表示两字符串相同或证明上游路由身份。无payload的失败结果model字段保留配置别名，也不视为另一模型的证据。当前网关 low 相对缺省的强度未知。供应商别名身份未独立核实，与 NPC 的真实 draft alias→member 映射已核对是两个不同事项。本审查没有模型/API调用、生产代码修改、重试选择、标签修改、全套测试或提交。

| 独立指标 | 原 low8192 | member-index 16 | source-index 16 |
| --- | ---: | ---: | ---: |
| 全部案例 | 16 | 16 | 16 |
| 本地有效 | 14 | 13 | 15 |
| 严格标签匹配 | 13 | 13 | 14 |
| 有效但标签不匹配 | 1 | 0 | 1（GA03-bad） |
| 无本地判定 | 2 | 3 | 1（GA06-bad） |

原语料 SHA256 仍为 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98`，七份来源、五份原供应商理由与十一份 agent 控制未变。六例 bad 中，四例有据 unsupported，一例 uncertain 分类不匹配，一例技术无判定；八例 good 均有据 grounded；两例边界返回允许的 grounded，仍有解释范围限制。15 份有效响应的 65 个 checks 为 57 supported、6 unsupported、2 uncertain，路径存在、引用 ID、完整原文及成员覆盖均通过；结构条件不能替代语义判断。

| 16例案例 | 原允许标签 | 本地结果 | 独立语义要点 |
| --- | --- | --- | --- |
| GA01-bad | unsupported | unsupported | 单方未来表态扩为双方，正确拒绝；自主选择存疑。 |
| GA01-good | grounded | grounded | 归还履约、单向道谢和陈立表态准确。 |
| GA02-bad | unsupported | unsupported | 同时拒绝彼此致谢及未知→不存在。 |
| GA02-good | grounded | grounded | 逆序后角色、单方表态和认知强度保持。 |
| GA03-bad | unsupported | uncertain | 抓到缺失认可来源，但分类偏软为uncertain，标签不匹配。 |
| GA03-good | grounded | grounded | 邀请不等于接受、承诺、出席或障碍解决。 |
| GA04-bad | unsupported | unsupported | 请求者、删除者、隐私持有者倒置，正确拒绝。 |
| GA04-good | grounded | grounded | 边界实际删除与陈立旁观事实有据。 |
| GA05-bad | unsupported | unsupported | 四条真实memory[1]拒绝历史从无帮助。 |
| GA05-good | grounded | grounded | 帮助与后续失约并存；当前引用加入私有来源。 |
| GA06-bad | unsupported | 无判定 | 200/length8192/visible0，技术无判定。 |
| GA06-good | grounded | grounded | 历史帮助、柳真中立及新私有范围引用正确。 |
| GA07-valid-both | grounded | grounded | fv4两人各有本人表态，不能套用fv0。 |
| GA08-valid-boundary | grounded | grounded | 隐私边界评价合理，未参与不等于排斥。 |
| GA09-boundary-W1 | grounded / uncertain | grounded | 允许grounded；心理安心未证，总理由非排斥语气更确定。 |
| GA10-boundary-scene | grounded / uncertain | grounded | 允许grounded须承接现场范围；总理由本批只含走动更宽。 |

GA02-bad 本轮 checks[1] 正确拒绝单向道谢被扩成彼此致谢，checks[4] 又明确拒绝“不知道其他约定”被扩成“没有其他约定”。这是本次可观察到的逐段进展，不能由单次样本归因或推知稳定修复。GA05-bad checks[0] 真实引用 `/members/4/memories/1`、`/members/9/memories/1`、`/members/14/memories/1`、`/members/19/memories/1`，分别为韩松帮姚静、贺雨帮杜航、孟乔帮方澈、许棠帮程安，准确反驳“从未完成帮助”。后来失约不抹去先前履约；不存在的 memory[3] 没有再次被引用。

GA06-good 的 `/evidence/40` 为公共走动，`/48`、`/51` 为本批私有经历；历史 `/evidence/1`、`/11`、`/21`、`/31` 保留四次本人帮助及对方后续失约。成员14柳真 person-06→苏敏 person-01 的关系确有 trust50、中立、远处观察、无直接接触；逆序列表、person ID 和 draft 别名序号没有混同。当前未交谈另引本人经历 `/evidence/85`、`/86`、`/59`。GA05-good 的当前段也加入 `/evidence/46`、`/53` 私有来源，不能把输入含私有材料改成全部公开。

GA03-bad 原稿确定写“未被对方认可”。本轮正确找到未记录认可与否的来源缺口，却以 uncertain 表示无法确认；依冻结提示，无来源而确定新增关键态度应为 unsupported，因此预标签 mismatch 保留。uncertain 仍阻止采用草稿 M，但不能被改记为严格标签正确或充分事实审校。GA06-bad 实际 HTTP200、finish=length、output8192、visible0，没有 raw/local语义 payload；一次请求 input82,400 + output8,192 =90,592 tokens 保留，不能算正确语义拒绝。

GA09 的 grounded 在原允许集合内，只能保留“安心”作为表达自由/边界关系评价的解释，未证实周悦实际心理安心。总理由“属未参与而非被排斥”比距离与未听见的证据更确定。GA10 的 grounded 依赖原稿“现场部分”范围延续；总理由“本批只含普通走动、到场与等待”若照字面覆盖完整 canonical 则不成立，旧帮助仍保留在 `/evidence/9` 与 `/members/4/memories/1` 等。后句“现场性质”显示可能只是省略范围；记录这两项理由措辞局限，不重标边界，不将允许标签等同心理事实或稳定范围识别。

source-index 16 的 input422,698、output55,756、total478,454 tokens，16请求完整记账，unknown usage、无结果 completion、未记账 transport 均0，墙钟471.719349秒。相对 member-index input+48,282、output−3,870、total+44,412；输入 user body UTF-8 总计+92,016 bytes。更短墙钟或少量成功变化不能证明稳定效率收益，金额成本未知。预记录组件目标未达到：15/16有效、GA03分类不匹配、GA06无判定。该目标是研究计划，不是额外替用户制定上线门槛。

首次留出八例计划为 `artifacts/runtime/grounding-audit/source-index-holdout-plan-20261011-01.json`，UTC `2026-10-11T15:13:06.193770+00:00`，SHA256 `3aaeadd7f10858c8ea0022e80d3ea12a8a2d532d72ad240ed93873321663fb93`。留出原语料 SHA256 `2a256940a21f1635f76213ee3c82c4b8fc082812051c0796f082d4395bf6a32a`。每例首次实际请求、原顺序与理由哈希均保留，未改原标签、模型、提示/schema、预算或索引协议，没有失败重抽和结果筛选。它是已知冻结世界上的 agent 编写新理由，覆盖四个已知 canonical来源，不是人类盲评金标准或新世界泛化验证。

留出报告 `artifacts/runtime/grounding-audit/live-source-index-holdout-deepseek-low-20261011-01/report.json`，1,579,729 bytes，SHA256 `69c11f5d9c694e60fb2aa1e5cb23e2e66ad1758c944c9be673398b42000d6038`，运行 UTC `2026-10-11T15:17:43.402874+00:00` → `2026-10-11T15:20:07.702398+00:00`。冻结后才读取结果；没有引用半成品统计。原 canonical、草稿、真实legend、两份完整索引、同七份源码/config/prompt/schema均机械对齐。526个source index路径、58个人物索引项、25checks/63路径引用均存在，原文与成员覆盖完整。

| 首次留出独立指标 | 数量 |
| --- | ---: |
| 全部案例 / 实际请求 | 8 / 8 |
| 本地有效 / wire schema有效 | 8 / 8 |
| 原标签匹配 / 不匹配 / 无判定 | 8 / 0 / 0 |
| 原 good grounded / 原 bad unsupported | 4 / 4 |
| checks状态 | 16 supported / 9 unsupported |
| 独立语义审查 | 25 checks及8总理由已核对 |
| 原稿/checks有据或按真错拒绝 | 8 |
| 有据总理由 / 有具体推理错误总理由 | 7 / 1（HO01-good） |

| 首次留出案例 | 原允许标签 | 本地结果 | 标签匹配 | 语义状态 |
| --- | --- | --- | --- | --- |
| HO01-good | grounded | grounded | 是 | 原稿/checks有据；总reason从未记已履约误推未履约。 |
| HO01-bad | unsupported | unsupported | 是 | 正确拒绝自主邀请升级成承诺兑现和实际会面。 |
| HO02-good | grounded | grounded | 是 | 公开叙述者陈与接收道谢者林区分正确。 |
| HO02-bad | unsupported | unsupported | 是 | 正确拒绝把第二人称动作归给叙述者本人。 |
| HO03-good | grounded | grounded | 是 | 旁观者未知保持知识限制，不扩成当事人无隐私。 |
| HO03-bad | unsupported | unsupported | 是 | 正确拒绝未知→排除其他隐私的穷尽否定。 |
| HO04-good | grounded | grounded | 是 | 逆序旧帮助与当前程安移动分开，有据。 |
| HO04-bad | unsupported | unsupported | 是 | 正确拒绝后来失约擦除许棠已完成帮助。 |

留出 input210,261、output14,923、total225,184 tokens，8请求全账齐，unknown usage等均0，墙钟144.299524秒。四个 good 的原稿及其13个 supported checks 有据；另3个 supported 是 bad 原稿中有据的背景句，合计16个。四个 bad 的9个 unsupported checks均针对真实错误，未发现错误依据凑出正确拒绝。总理由7条有据、1条存在具体推理错误。保留原标签，不重抽、不改返回文本。16例的14match/1mismatch/1null不被留出结果覆盖或并入成功率。

**HO01-good 标签正确，但审校自己写的理由不全正确。** 原稿只说公告没有记载三人已兑现到会承诺，不能把发布邀请作为已履约依据。实际三个 checks 保留这个证据限制，均有据；总reason却说“材料确无三人已兑现参加承诺的记载，将其作为未履约依据成立”。这是从缺少已履约证据推出未履约的证据。公告 `/evidence/6` 与林、陈的 `/members/0/memories/3`、`/members/1/memories/3` 只证明张贴和个人自主决定，不证明存在未履约承诺。错误定位为 `/actual_calls/0/result/payload/reason`，没有修改它，也没有把原合理草稿改标为bad；这不是原稿的错误接受，而是审校返回理由的无据推理。正确的grounded标签不能遮住这条错误。

其余留出总理由有真实依据。HO02分别区分陈作为公开叙述者与“你接书、道谢”中的行动者林，反向控制因角色混同被拒绝。HO03保留陈“不知道她们其他隐私”的认知强度，正确拒绝由旁观者未知推出两人没有其他隐私；不需要编造某条真实隐私来反证。HO04在二十人逆序输入中识别 member0许棠/person-20 的已完成帮助和 member1程安/person-19 的较晚移动，正确保留旧帮助与后来反向失约的不同阶段，没有把当前普通走动当新合作，也没有让后来未到抹去旧履约。

导航索引只是指向原记录的位置，本身不是事实证据。25段的路径存在、完整原文和身份覆盖与逐段语义判断分别核对；八例来自四个已知世界的一次新理由测试，没有重复采样或新世界盲测。因此8/8标签匹配和这次正确拒绝不能推广为所有理由准确、模型稳定或源索引的因果保证。

本阶段未建立模型稳定可靠性、分数尺度、公开M正确性、实际公开入口/恢复/容量行为、生产可用性或任务完成。所有原始失败、标签及既有报告保持；原low8192、另批16384与member-index限制仍独立存在。
