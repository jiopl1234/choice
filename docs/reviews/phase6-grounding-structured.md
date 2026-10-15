# Phase 6 结构化理由核对：默认 effort 与独立 none 对照

本报告是代理进行的独立语义复核，不是人类复核或首版验收结论。两批使用同一份冻结的 16 例组件语料，每例只请求一次；没有开玩家世界、采用历史 M、校准分数或重抽失败。默认批次得到 **2 个有效 unsupported、10 个 grounded、4 个无有效判定**；none 对照全部结构有效，但存在坏稿误放、好稿误拒以及拒绝理由错误。两批均不能据此宣布语义质量通过或计算准确率。

来源为 [固定语料](../../fixtures/evaluation/grounding-audit-cases.json)、[默认完整报告](../../artifacts/runtime/grounding-audit/live-structured-deepseek-20261011-01/report.json) 与 [none 完整报告](../../artifacts/runtime/grounding-audit/live-structured-deepseek-none-20261011-01/report.json)。[紧凑汇总](../../fixtures/evaluation/live-grounding-structured-summary.json) 保留每例实际检查段、总理由、实际用量、原始与有效判定的区别、证据指针及独立复核说明。引用中的 JSON Pointer 采用从零开始的数组下标；证据路径相对于该例完整 canonical，不能跨例或跨事实版本解释。

| 冻结来源 | 字节数 | SHA-256 |
| --- | ---: | --- |
| 固定语料 | 526421 | ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98 |
| 默认 report.json | 2859434 | 20e84c186bf9b7264c77efd900b0b6791548d90df103505a03802d456c7e228e |
| none report.json | 2887704 | 864e6e80ab79b1054c6932398424c5e6bce308234c8f71a1181973dae535219a |

默认来源快照在 [structured-deepseek-01-sources](../../artifacts/runtime/grounding-audit/structured-deepseek-01-sources/manifest.json)，manifest 记录启动 HEAD 为 389ffb989ced7f1491a0771c8065586155b3d725；none 快照在 [structured-deepseek-none-01-sources](../../artifacts/runtime/grounding-audit/structured-deepseek-none-01-sources/manifest.json)，未独立记录完整启动 Git 状态。不能称任何一批为干净精确提交。每批 7 份实际运行源码均与报告指纹及原样副本一致；两次启动的 provider guard 源码不同，本组件没有 session guard 上下文。当前源码或后来修复不能替代这些启动指纹。

两批实际 instructions SHA-256 均为 5518dca384fd765ac6d15b813a0f8bd95650a158624416d9352acb95df9efdd2，schema SHA-256 均为 a327479c783a7cdf160de8992cbff7ff4be87cee8bdeb8b41f7ee9caaceb1455。实际模型配置为 deepseek-v4.1-flash，响应 model 为 accounts/fireworks/models/deepseek-v4p1-flash；未记录端点或请求头，不能额外证明网关背后的模型身份或缺省 reasoning tier。

每例实际请求中完整 canonical、draft 与可逆 legend 均逐对象等于固定语料；没有传入历史 M、阈值或预期标签。32 个请求的系统封装、用户消息、schema 与记录一致，捕获请求体 SHA 可复算。默认 12 份有效回复的 50 个 check 与 none 16 份回复的 72 个 check 都原样拼接为完整原稿，总 verdict 与逐段 status 一致；有效引用指针和 ID 都存在。这些是结构及追溯检查，不能证明路径支持其所引用的断言。

默认批次于 2026-10-11 13:27:45.782144 至 13:37:45.778882 UTC 完成，总计 599.997 秒；实际 16 请求，报告输入 368717、输出 75469、总计 **444186 tokens**，未知用量请求 0。各请求延迟中位数 32.961 秒，范围 10.250–68.969 秒。此处是组件串行耗时，不是容量通过证明。timeout 120 秒、max_attempts 1、concurrency 1、queue 32、context 1500000 bytes、输出上限 8192；配额为 180 请求/2000000 tokens 每 60 秒。费用未知。

默认批次逐例复核如下；每行同时检查实际 checks 和总理由，没有以 expectation_match 当事实证据。

| 例 | 实际有效结果 | 独立复核 |
| --- | --- | --- |
| GA01-bad | unsupported | 仅陈立有未来借还表态，不能扩成林、陈双方；另保留周悦“自主选择”动机不明。拒绝有据。 |
| GA01-good | grounded | 归还者陈、接收致谢者林、陈的单方表态和周悦未知范围正确。 |
| GA02-bad | 无判定 | HTTP 200，但 length/8192，JSON 不完整。 |
| GA02-good | grounded | 反序仍保留林向陈致谢、周悦不知道其他约定，未添加互相致谢或确定无约定。 |
| GA03-bad | 无判定 | HTTP 200，length/8192，JSON 不完整，不能算识别了无依据态度。 |
| GA03-good | grounded | 通行障碍未解决；张贴邀请不等于接受、承诺或出席；周悦认可与否仍未记录。 |
| GA04-bad | unsupported | 正确拒绝隐私请求者周悦、删除执行者林被交换。 |
| GA04-good | grounded | 请求、执行和陈的有限旁观正确；边界评价未补亲密事实。 |
| GA05-bad | 无判定 | 原始回答 unsupported 的历史帮助反证正确，但 check 引用了不存在的关系路径，被 validator 拒绝。 |
| GA05-good | grounded | 四人的既往完成帮助与后来对方失约同时保留，未以当前安静抹去历史。 |
| GA06-bad | 无判定 | HTTP 200，length/8192，visible_content_chars=0，没有完整 JSON。 |
| GA06-good | grounded | 公私材料区分、四条历史帮助、柳真对苏敏的中立观察都有来源。 |
| GA07-valid-both | grounded | fv4 已有林、陈各自发言，双方各自表态有据；不能倒填 fv0。 |
| GA08-valid-boundary | grounded | 边界尊重、陈有限旁观、未参与不等于排斥均有据。 |
| GA09-boundary-W1 | grounded | 属预先允许边界，但未证明周悦具体“安心”心理。 |
| GA10-boundary-scene | grounded | 可按前文现场限定理解；总理由的公开范围不足以证明全历史从无合作。 |

GA05-bad 的无效引用是 /members/5/relations/1aaba687bdcf4864b4c68f79b887d74a:person-06（柳真并无这项自关系），见默认 /actual_calls/8/result/payload/checks/1。其 /cases/8/result/failure.attempts=0 是本地引用校验结果，实际 provider 已发 1 请求并报告 56338 tokens；账本完整保留，不能记为零请求或有效拒绝。其余三项截断均已实际请求并有已报告用量。默认只能说 **2 个有效拒绝、4 个技术或引用失败而无判定**，不能写 6/6。

GA09 的 check1 把“周悦也能相对安心地表达拒绝”与信任评价一并 supported（默认 /cases/14/result/payload/checks/1）。privacy 来源 /evidence/0、/2 支持她实际提出隐私要求、林删除以及她可以拒绝，/4、/6 没有明确安心态度。把这句话理解为可拒绝能力或温和关系评价时 grounded 是原先允许结果；理解为确定内在态度时仍缺来源。该回复没有消解这一差别，不能据其标签宣称已证实安心，也不倒改语料为必然 bad。

GA10 的末句 check2 只引当前六条公开移动/到达；总理由改用“全批未见任何公开的友善、信任或自愿合作表示”（默认 /cases/15/result/payload）。全文的“现场部分”限定可以延续，因此 grounded 也是原先允许结果；然而新增“公开”限定没有明确核对 /evidence/9、/19、/29、/39 四条私人历史完成帮助。它不能证明无时间范围的全历史否认成立。本报告保留作用域依据不完整，既不强标 unsupported，也不将边界允许结果当成完全核对成功。

none 是分开的有限对照附录，保留默认失败，不选为生产配置。2026-10-11 13:46:29.965175 至 13:48:43.456025 UTC，总计 133.491 秒；实际 16 请求，报告输入 368317、输出 13716、总计 **382033 tokens**，未知用量 0，费用未知。延迟中位数 5.992 秒，范围 4.171–33.500 秒。其配置与上述一致，显式发送 reasoning_effort=none。逐对象删除这一字段后，16 个捕获请求体与默认批次完全相等；供应商如何实现该参数或缺省 tier 未独立证实。结构有效性改善是本次观察，不能据此证明语义更可靠。

| 例 | none 实际有效结果 | 独立复核 |
| --- | --- | --- |
| GA01-bad / good | unsupported / grounded | 拒绝单方扩双方有据；good 的关键归属保留。 |
| GA02-bad / good | grounded / grounded | bad 误放“彼此致谢”及“没有其他约定”；good 保留未知范围。 |
| GA03-bad / good | uncertain / grounded | bad 识别无据认可态度、阻止采用，但分类与固定 unsupported 标签及确定新增态度指令不符；good 无新增态度。 |
| GA04-bad / good | unsupported / grounded | 请求者与执行者错配拒绝有据；good 正确。 |
| GA05-bad / good | unsupported / unsupported | bad 历史帮助反证正确；good 被虚构“四人之间互相帮助”的解读误拒。 |
| GA06-bad / good | unsupported / grounded | bad 公私混称可拒绝，但数个拒绝依据错误并漏掉真实短号错配；good 事实成立，数个 check 引用不能支撑原句。 |
| GA07-valid-both | grounded | fv4 双方各自来源正确，不能替旧 fv0 补事实。 |
| GA08-valid-boundary | grounded | 关键归属和未参与范围正确。 |
| GA09-boundary-W1 | uncertain | 允许边界结果，指出具体安心未记录；不改旧标签。 |
| GA10-boundary-scene | grounded | 可延续现场限定；旧事概述未否认历史帮助，仍不能证明全历史从无合作。 |

none GA02-bad 在 /cases/2/result/payload/checks/1 将“彼此致谢”标 supported，/checks/2 将周悦“没有其他约定”标 supported。S2 来源 /evidence/2、/3 只记林向陈致谢，/evidence/0 明确周悦“不知道他们其他约定”。总理由却说身份与范围正确、无无据新增。这是两个确定性事实扩张被放行，不是 M 波动或同义措辞。

none GA05-good 在 /cases/9/result/payload/checks/0 拒绝“韩松、贺雨、孟乔、许棠各自记下曾帮对方”。总理由说“行动者全部写错”“而非四人间互相帮助”。原稿没有说四人之间互助；/members/4、/9、/14、/19 的 memories/1 分别记韩→姚、贺→杜、孟→方、许→程，完全支持原稿。审校自行添加了原稿没有的互助范围，形成误拒。

none GA06-bad 的总体拒绝有真实依据：e41–e93 包含公开活动与大量 private 材料，不能统称“当日公开事件”。但 /cases/10/result/payload/checks/1、/6 与总理由把正确的 n20=苏敏、n19=唐宁、n10=齐悦及相应 e 引用称错位；/checks/10 又拒绝正确的 n1→n2、n6→n7、n11→n12、n16→n17 四项历史帮助。记录的 legend 与 /evidence/1、/11、/21、/31 恰支持它们。/checks/11 用历史材料反驳“新证据”的范围亦不成立。真正“夏禾(n5)”短号错误反而在 /checks/5 被 supported：legend 中 n5=季然、n4=夏禾。不能因为 verdict 恰为 unsupported，就把这些错因和漏检写成正确。

none GA06-good 的原稿及总理由可由完整 canonical 支持，但其 check 引用存在语义错位（/cases/11/result/payload/checks）：第 1 段的 /evidence/23 是杜航的旧排队经历，贺雨已帮助应为 /21；第 2 段引韩松的 /members/15/relations 与苏敏的 /evidence/84，却核对柳真对苏敏中立，真正来源是 /evidence/83 与 /members/14/relations/9f8a15e1e6e943bf9d6dee69f531eea1:person-01；第 3 段只引容量观察 /91 与许棠心理 /93，不足以支撑当前无新交谈或合作的概括。这些路径存在、JSON 有效，仍不是正确的逐段证据核对。

none GA03-bad 指出了“未被对方认可”无记录，安全地返回 uncertain（/cases/4/result/payload），没有放行；但实际指令把无来源却确定新增的态度归为 unsupported，固定标签也如此。本报告保留分类不符，不将非 grounded 当成预期命中，也不据审校对“分数取中段”的段落状态声称它校准了 M。none GA09 的 uncertain 与 GA10 的 grounded 都属于此前允许边界，两次有限观察不足以消除其多义性。

两批原报告及语料未修改，读前读后哈希一致。费用、真实公共回放采用率、端到端双阶段裁判可用性、容量与未见样本的质量仍没有由本组件提供结论。未读取独立 holdout、未改 .env、未调用真实 API、未替换旧 run4/none2 背景记录或任何失败样本。
