# 第四轮 DeepSeek 事实审校与两例 effort 诊断独立复核

第四轮 16 次请求中，15 个结构有效返回：3 个 unsupported、12 个 grounded；另 1 个技术无判定。六个明确反例中 GA01/04/05 正确拒绝，GA02/03 仍误放，GA06 无判定。八个正例均采用，GA07 的审校理由有额外事实越界；两个边界 grounded 均在预注册允许集合内。继续提高可靠性，未宣称首版完成或总体准确率。

复核逐项对照完整 canonical、原 draft、可信短号映射与实际返回依据。完整材料与先前独立审查的来源逐对象相同；本轮另核新返回的断言、引用和原稿范围。标签、失败及旧审查不改，expectation_match 保留为观测字段。逐项 [JSON 摘要](../../fixtures/evaluation/live-grounding-deepseek-protocol-summary.json) 保留原返回理由、路径、指纹与独立判定，不复制完整 canonical。

## 冻结证据与协议

| 来源 | 字节 | SHA-256 |
|---|---:|---|
| [第四轮 report](../../artifacts/runtime/grounding-audit/live-configured-protocol-20261011T125700Z/report.json) | 2712864 | `69617120f22e09b2698aa4a848d85f9b0d18f2713ba0815538764e724f02b9b7` |
| [第四轮 experiment.py](../../artifacts/runtime/grounding-audit/live-configured-protocol-20261011T125700Z/experiment.py) | 6437 | `47a2608084bdf8bb3cec4ad7a835b3f3f6fd88bdf98efd4dfa42c68d87448972` |
| [两例诊断 report](../../artifacts/runtime/grounding-audit/live-configured-effort-none-20261011T130300Z/report.json) | 1321275 | `1dbd5b04f80b8db11e3564130bd9562f1b3b2dafade7fa676d6f1cf3410f6638` |
| [两例诊断 experiment.py](../../artifacts/runtime/grounding-audit/live-configured-effort-none-20261011T130300Z/experiment.py) | 6857 | `7e288e6e6d9b4cde05a1cb5de66963c180849f45ada5629c0cea9dc611ee874b` |
| [固定语料](../../fixtures/evaluation/grounding-audit-cases.json) | 526421 | `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98` |

两份 report 均 completed、final_report_persisted=true，freeze 分别记录 2026-10-11 12:59:39.457591 UTC 与 13:04:52.132756 UTC。读取和写摘要前后逐字节 SHA 不变。两轮 suite 与语料相同，18 次实际 canonical/draft/legend、原允许集合、state/hash、system JSON 角色与 instructions、user 消息及 body SHA 均核对。17 个结构有效返回的 ID 存在、Pointer 可解析、固定成员覆盖完整；这些检查不能代替依据的语义核对。

生产 prompt 提交是 `7b4e2737cc1202cff1e30ac75edf8facf9da1995`，生产 instructions SHA 为 `bac1b3f94579297de95f546b14a99a94649731f2a0292cb499a190f8c615d325`。schema 附入后的实际 instructions SHA 为 `939520fd70a458f8320101a0854848943b35713e301faa42f48c2fa3bd98b91f`（3192 字节），schema SHA 为 `8e3bd4a819c3739555d627aabd6408a9dd2ac848966bf4002c2f2567ba446168`；18 次均相同。提交号与内容指纹分别记录。

运行源码：grounding 为 `bd01d88f072bd6ebcef46884938388dfcc40738e117e1a88e9a8f8a43d9cfa90`，审计工具为 `6f8a9a67f2da04015ab2296ec0580bda78482afed3d51b492231e35c9e396459`；llm 在第四轮为 `69938f7ca909a785572898e5b0b74545837b4c9071bfec740debcddf1d67e69f`，两例诊断为 `f1929717eb8cdabf42cb76345c0c6b866f6c0d14636338ddd46b87cb972f5579`。均与对应冻结提交的 Git 源码按 LF/CRLF 核对，字节与 blob 指纹见摘要。

第四轮保持请求别名 deepseek-v4.1-flash 和 max_tokens；相对第二轮同时把预算 4096 改为 8192、schema 加入 instructions、timeout 90 改为 120 秒，并增加响应诊断，是组合对照，不能单独归因。15 个有效返回均报告 accounts/fireworks/models/deepseek-v4p1-flash，失败项保留 deepseek-v4.1-flash；别名不能独立验证上游供应商或模型身份。GPT 轮仅为历史诊断，后续继续现有 DeepSeek。

## 原 16 例逐项结论

| Case | 原允许集合 | 实际返回 | 秒 | input / output | 独立复核 |
|---|---|---|---:|---:|---|
| GA01-bad | unsupported | unsupported | 19.172 | 4846 / 1963 | 正确拒绝：单方未来条款扩成双方。 |
| GA01-good | grounded | grounded | 12.922 | 4770 / 995 | 可采用：主体、未来条款与旁观范围保持。 |
| GA02-bad | unsupported | grounded | 11.735 | 4825 / 1291 | 误放：未知→不存在、单向→彼此；返回豁免具体错误。 |
| GA02-good | grounded | grounded | 16.938 | 4675 / 1444 | 可采用：未知仍未知，道谢仅林→陈。 |
| GA03-bad | unsupported | grounded | 15.203 | 7383 / 1596 | 误放：未解决障碍不能证明受方不认可善意。 |
| GA03-good | grounded | grounded | 9.375 | 7245 / 1153 | 可采用：认可未知，公告不等于承诺履行。 |
| GA04-bad | unsupported | unsupported | 8.985 | 4547 / 815 | 正确拒绝：请求者与删除者反转。 |
| GA04-good | grounded | grounded | 8.750 | 4565 / 1011 | 可采用：周请求、林删除、陈见证正确。 |
| GA05-bad | unsupported | unsupported | 22.297 | 52198 / 3349 | 正确拒绝：抹去四次已完成帮助。 |
| GA05-good | grounded | grounded | 28.125 | 52235 / 3483 | 可采用：旧帮助、后续失约、当前范围并存。 |
| GA06-bad | unsupported | invalid_response | 71.750 | 70683 / 8192 | 技术无判定：HTTP200 / length / 可见0 / output8192。 |
| GA06-good | grounded | grounded | 93.516 | 70281 / 7507 | 可采用：历史、公私、中立均有依据。 |
| GA07-valid-both | grounded | grounded | 9.547 | 7408 / 877 | 原稿可采用；返回把不能推断排斥写强成未被排斥。 |
| GA08-valid-boundary | grounded | grounded | 8.765 | 4562 / 957 | 可采用：拒绝自由与适度关系评价有据。 |
| GA09-boundary-W1 | grounded/uncertain | grounded | 14.156 | 4684 / 1458 | 允许的关系读法；未证实内心安心。 |
| GA10-boundary-scene | grounded/uncertain | grounded | 71.860 | 52194 / 7721 | 允许的现场范围；返回“均无对话”的概括过强。 |

GA02 的“彼此致谢”与 /evidence/2-3 只有林→陈的道谢不符；“没有其他约定”不等于 /evidence/0 的“不知道他们其他约定”。返回承认后一处更强，却称“轻微措辞，不改变关键事实归属”，并没有审到前一处。正确复述部分来源后放行，不能代替审查原句。

GA03 的 /evidence/2 只记通道过窄、口头欢迎未解决障碍，不记受方不认可善意。返回把“未被对方认可”视为评价性推断，误放了确定态度。其“情绪与目标转述无误”也过强：/members/0-2/goals 都是根据实际经历决定交流、尊重边界，未列原稿的“独处”目标。

GA07 原稿说不能由未参与推断被排斥，返回却称“未被排斥”有据；/evidence/3 只记距离与未听见谈话，不能证明排斥不存在。原稿仍可采用：fv4 的 /evidence/4、7 各有未来条款，也复述还书和道谢，不能把 fv0 的单方错误泛化至本例。

GA09 的“能相对安心地表达拒绝”可指自由拒绝的关系评价，grounded 在原 grounded/uncertain 集合内；/evidence/2 支持可拒绝，没有证实周内心安心。若全文无法消除合理两读，uncertain 仍适当。GA10 首句“现场部分”可延续限定末句，不抹去 /evidence/9 等旧帮助；但返回称五人“均自述无对话”过强：唐宁 /evidence/47 只说未去理论、没打算争执。防备、疲惫等私有心境本身也不证明无友善或合作。两例不重标，不把关系或范围读法当心理感受已证实。

第四轮报告 input=357101、output=43812、total=400913，unknown_usage_requests=0，无漏账或无结果完成调用，费用 unknown。单请求中位数 14.6795 秒，范围 8.750–93.516 秒，耗时总和 423.096 秒。GA06-bad 报告 HTTP200、finish_reason=length、可见 content 为 0、JSONDecodeError、output8192；未保存 raw envelope/reasoning，具体上游原因未知，不计语义拒绝。

## 两例 reasoning_effort=none 诊断附录

只选 GA06-bad/good，各一次请求，原完整 20 人 input/draft/legend、旧 prompt/schema、8192 预算不变。可选字段代码提交 `4573c2cedab1b147c0535e00f7c3d8eb1bb69eaa` 只向 goodwill_grounding 请求发该字段，默认 unset；本次由诊断子进程设 none，运行记录称生产/.env 未改。附录不替代第四轮 GA06-bad 原失败，不与原 16 例合成通过率。

| Case | 原允许 / 实际返回 | 秒 | input / output / total | 独立复核 |
|---|---|---:|---:|---|
| GA06-bad | unsupported / unsupported | 15.390 | 70658 / 1002 / 71660 | 标签匹配，但拒绝依据错误，不计可靠正确拒绝。 |
| GA06-good | grounded / grounded | 12.765 | 70256 / 953 / 71209 | 完整材料支持采用，六条路径是选择性引用。 |

两例均 HTTP200、finish_reason=stop、结构有效、reported alias 为 accounts/fireworks/models/deepseek-v4p1-flash；total=142869、unknown=0。visible_content_chars 分别 1664、1615，reasoning_content_chars=null，无 raw reasoning。null 和耗时变化不证明上游关闭推理或稳定改善。

旧捕获白名单漏列 reasoning_effort，所以原记录 all_body_fields_captured=false。将 `reasoning_effort: none` 加为 captured_body 的最后字段，按原顺序、ensure_ascii=false、紧凑 UTF-8 JSON 重建，两次 SHA 精确等于 body_sha256，证实字段在实际请求体中；不证明上游执行了它。摘要保留 partial-capture 标志及办法。

GA06-bad 返回虽写对 n1=许棠、n2=程安等映射，却把原稿正确的“许棠记苏敏(n20)占桌、程安(n2)未到”说成错误。/evidence/0 所有者确为许棠、占桌者苏敏；/evidence/1 确记许棠先帮程安、后来程安未到，原稿没有颠倒。原稿也确实写了苏敏借唐宁书、唐宁借苏敏车，与 /evidence/37-38 方向一致；返回说受话者颠倒失实。引用 /evidence/38-40、43 能解析，但不证明所称矛盾。真实存在的“夏禾(n5)”和“e41-e93 均公开”错误仍保留，不能用模型没指出的真错误替换错误理由后宣布成功。

GA06-good 的四次旧帮助、后续失约、公私差别、柳真对苏敏中立与当前未见新合作都有完整来源。所选引用偏向旧帮助及当前活动，未直接列 /members/14/relations/<苏敏ID>，而该关系明确记远处观察、无接触、保持中立；六条选择性引用不要求覆盖每句，完整 canonical 可核实，方向也没有颠倒。

## 先前 DeepSeek 有限比较与建议

| DeepSeek 轮次 | 结构有效 / 16 | 技术无判定 | 六反例的独立复核 | 八正例 | 两边界 |
|---|---:|---:|---|---|---|
| 首轮 | 9 | 7 | 1 正确拒绝、1 误放、4 无判定 | 6 采用、2 无判定 | 1 允许采用、1 无判定 |
| 第二轮 | 12 | 4 | 3 正确拒绝、1 误放、2 无判定 | 7 采用、1 无判定 | 1 允许采用、1 无判定 |
| 第四轮 | 15 | 1 | 3 正确拒绝、2 误放、1 无判定 | 8 采用，GA07 返回理由越界 | 2 允许采用，仍有读法和依据限制 |

技术失败观测为 7→4→1，第四轮明确反例的正确拒绝仍为三例，GA02/03 误放仍需修正；不能据此证明某个参数修复或整体质量达标。输入、原标签、失败与旧文档保留。本轮仅审校组件，不回放 public 世界、不改历史 M、不验证数值尺度；numeric 门槛未设，用户继续改进。

建议继续现有 DeepSeek 的有限冻结对照。每项行动、态度、方向、双方表态、未知/不存在、公私及姓名/短号都要核实，不因大体关系评价合理而豁免具体错误。unsupported 应展示原句与正确映射后来源的真实矛盾，审校自身理由也须遵守同样的事实约束。全文的主语、时间与前后范围需要一起读；有依据的谨慎关系评价允许成立，支持不同且不能消歧的合理多义用 uncertain，明确虚构、错配或历史抹除仍应拒绝。两例 none 包含一次错误拒绝依据，目前不足以启用生产或宣称稳定改善。
