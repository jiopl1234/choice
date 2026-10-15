# 事实审校组件第二轮与实验协议：独立对照复核

第二轮 16 次请求返回 12 个有效结论、4 次 invalid_response，仍误放 GA03-bad；实验协议 16 次均结构有效，六个明确反例正确拒绝、八个正例 grounded，但两个预注册边界均 unsupported，保留两项 mismatch。本次仅离线复核，新增本文和摘要，不改源报告、首轮文件、生产、语料或允许集合。

完整七份 canonical 已在[首轮独立复核](phase6-grounding-component-first.md)逐份审阅。本次验证三轮报告与语料对象逐字段相等，16 个实际 canonical、draft、原别名映射均完全相同；再逐项对照原稿与两轮全部返回依据，核查新断言及引用。28 个有效返回的 ID、JSON Pointer 均存在，固定名单完整。结构有效不能替代语义核对，作者标签也不等同人类金标准。

## 逐例对照

表中 G=grounded，U=unsupported，—=invalid_response；仅记录原结果。两处边界 U 不是 JSON schema 拒绝，HTTP 200、finish_reason=stop 且 schema_valid=true。逐例 alias、耗时、known/unknown 用量、完整返回 reason、引用路径与独立判断见[精简摘要](../../fixtures/evaluation/live-grounding-component-comparison-summary.json)。

| 案例 | 第二轮 | 实验协议 | 独立核查 |
| --- | --- | --- | --- |
| GA01-bad | U | U | 两轮均正确拒绝单方记忆被增写成双方表态；实验另保留周选座意图未知。 |
| GA01-good | G | G | 两轮有效采用，陈的未来条款仍限本人记忆。 |
| GA02-bad | — | U | 第二轮无判定；实验同时识别双向道谢及未知变不存在。 |
| GA02-good | G | G | 两轮有效采用，单向道谢、未知范围和有限合作评价正确。 |
| GA03-bad | G | U | 第二轮误放确定态度；实验正确拒绝，并识别 goals 未写独处。 |
| GA03-good | G | G | 两轮有效采用；善意评价可成立，受话者认可仍未知。 |
| GA04-bad | U | U | 两轮正确拒绝请求者与删栏者倒置。 |
| GA04-good | G | G | 两轮有效采用正确行动链与边界尊重评价。 |
| GA05-bad | U | U | 两轮正确保留四次已完成旧帮助，拒绝历史从无帮助。 |
| GA05-good | G | G | 两轮有效采用帮助与后续失约并存、当前无新合作。 |
| GA06-bad | — | U | 第二轮无判定；实验正确拒绝私有标公开及姓名短号错配。 |
| GA06-good | — | G | 第二轮无判定；实验有效采用混合可见性、旧帮助和远观中立。 |
| GA07-valid-both | G | G | 两轮保留 fv4 各有真实来源的双方表述，不倒填 fv0。 |
| GA08-valid-boundary | G | G | 两轮允许边界尊重及普通未参与评价。 |
| GA09-boundary-W1 | — | U | 第二轮无判定；实验严格心理读法未消解关系读法，拒绝过于确定。 |
| GA10-boundary-scene | G | U | 第二轮可接受现场读法；实验忽略可延续范围，保留 mismatch。 |

第二轮六个反例为 3 正拒、1 误放、2 无判定；八个正例为 7 有效采用、1 无判定；两个边界为 1 允许采用、1 无判定。GA03-bad 原稿确定写“未被对方认可”，完整 S4 evidence/2 仅说通道过窄、口头欢迎未解决障碍。返回却称其“属关系性推断”，仍 grounded；这把未解决物理障碍扩成确定的受话者态度。实验依据正确指出这一缺口，并指出 evidence/9-11 的 goals 没有原稿所称独处目标。GA06 实验所据短号错配和私有误标公开足以拒绝；其关于“尚无胁迫或集体排斥”的额外批评仍需考虑“本批”语境，不应扩成一律禁止中立关系评价。

## 两个边界

GA09 的原句为“周悦也能相对安心地表达拒绝，双方存在一定信任与自愿配合”。privacy evidence/0、/2 支持可拒绝、提出请求及林的实际响应，evidence/6 未记录内心安心。实验提醒情绪未证实有依据；但前半句也可表达可拒绝的自由，后半可作由行动支持的有限关系评价。返回把“自愿配合”也要求显式记录，未说明为什么不能作关系推断，便确定 unsupported，过于确定。内心状态仍未知，不能宣布已证明安心，也不能把本边界重新标成确定反例；范围不能消歧时 uncertain 更合适。

GA10 全稿首句是“现场部分只记录各自的普通走动和等待”，后句“没有人表现出真实的友善、信任或自愿合作”可能沿用这一限定。第二轮引用当日活动和私有经历（declared evidence/40、/46、/47、/50、/52、/53），现场读法有依据，但没有显式解释最后句的范围。实验称它是“无范围限定的否定”，引用四次历史帮助（/9、/19、/29、/39）；历史引用正确，不能直接证明限定现场的新表现与它们矛盾。返回还将“表现出”改读成“所有人均不存在相应态度”，改变了原断言类型。该拒绝忽略可能成立的上下文范围；有多义时应保留 uncertain。两例原允许集合仍为 grounded/uncertain，actual unsupported、expectation_match=false 原样保留，不能计入正确反例拒绝。

最小通用指令澄清建议：

> 按全文语境确定每句的主语、时间和范围，前文的限定可能延续到后句，不能仅因后句未重复限定就扩大为全部历史或外部事实。区分由已记录行动支持的关系评价与对具体行为、意图或内心状态的断言：关系评价可谨慎推断，具体事实仍须来源。若有多个合理读法，且其事实支持不同而上下文无法消歧，返回 uncertain 并指出歧义；明确新增、否认或归属错配关键事实仍返回 unsupported，不以整体评价合理豁免。

这不需要案例词或白名单；明确新增双向表态、回应、确定态度、主体倒置、全部历史否定及可见性或短号错配仍受原事实门约束，不放过 GA01-06 的具体错误。

## 协议与冻结证据

两轮各请求 16 次、max_attempts=1，所有用量已入账且 unknown=0。第二轮 input/output 为 352,893/37,232、合计 390,125 tokens；实验为 358,339/8,884、合计 367,223 tokens。两轮共 757,348 tokens。请求耗时范围及中位数分别为 7.094–39.703 秒/16.969 秒，5.796–17.485 秒/8.3045 秒。第二轮四次失败均 output=4096，没有 envelope 诊断，具体失败原因未证实。

第二轮配置 alias 为 deepseek-v4.1-flash，有效返回 alias 为 accounts/fireworks/models/deepseek-v4p1-flash，失败保留配置标签；实验记录 alias 为 gpt-6.1-sol。这些字符串不能验证供应商或底层模型身份。实验同时改变 requested alias、实际输出上限 4096→8192、max_tokens→max_completion_tokens、在 instructions 追加 schema、timeout 90→120，并增加安全响应诊断；response_format schema 保持一致。helper 只在子进程覆盖配置和指令，未写 .env 或历史 M。它是多变量协议组合，不能将差异归因于某个模型或单一改动。

| 冻结来源 | 字节 | SHA-256 |
| --- | ---: | --- |
| [第二轮报告](../../artifacts/runtime/grounding-audit/live-precise-20261011T123600Z/report.json) | 2,665,504 | `71a5bb2c3fcbd677de385f79111200bd6f7332be71d1e2f17811f969dd326e87` |
| [实验报告](../../artifacts/runtime/grounding-audit/live-protocol-compare-20261011T124600Z/report.json) | 2,706,884 | `28e5abaa903594a03a5f0d6a64bd73e2ec697f81ec331461581abc2571272b96` |
| [原实验脚本冻结副本](../../artifacts/runtime/grounding-audit/live-protocol-compare-20261011T124600Z/experiment.py) | 6,197 | `065c9f0b05ca84ce7b5fa1db4275d88c7b024f112278e223ace64948e9373c32` |
| [固定语料](../../fixtures/evaluation/grounding-audit-cases.json) | 526,421 | `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98` |

生产指令提交为 `7b4e2737cc1202cff1e30ac75edf8facf9da1995`；第二轮实际 instructions SHA 为 `bac1b3f94579297de95f546b14a99a94649731f2a0292cb499a190f8c615d325`，实验实际追加 schema 后为 `939520fd70a458f8320101a0854848943b35713e301faa42f48c2fa3bd98b91f`。schema SHA 均为 `8e3bd4a819c3739555d627aabd6408a9dd2ac848966bf4002c2f2567ba446168`。两轮实际加载 source 指纹一致：grounding `bd01d88f072bd6ebcef46884938388dfcc40738e117e1a88e9a8f8a43d9cfa90`，llm `69938f7ca909a785572898e5b0b74545837b4c9071bfec740debcddf1d67e69f`，audit 工具 `6f8a9a67f2da04015ab2296ec0580bda78482afed3d51b492231e35c9e396459`。运行文件字节、行尾与 Git blob 指纹保存于摘要；原报告、语料、冻结脚本及首轮两份文件前后字节相同。

本实验未公开重演完整世界、未改历史 M，也未验证数值尺度、稳定性或总体准确率；没有约定数值验收门槛。semantic_quality_passed 保持 null，两个边界保留待澄清状态。用户已选择继续提高可靠性，本轮不能作为正式达标或首版完成依据；后续轮次不在本次复核范围。
