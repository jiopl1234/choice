事实核对与无损 wire：11 例真实组件诊断的独立审查

本轮仍有明确误放：GE01-actual-bad 的“没有互相猜疑”和“独处是自己的安排”均被判 supported，整体 grounded。7 个正例的依据与完整资料相符，另外 2 个反例的拒绝理由正确；1 个时间指代边界例技术无判定。本轮不满足质量验收，工单 22/23 与首版仍未完成。

本报告只对应 artifacts/runtime/grounding-audit/entailment-wire-deepseek-low-20261011-01-plan/live-once/report.json 的冻结输出。11 例均仅请求一次，保留原标签与所有失败。审查者零 API、零测试、未修改生产、语料或原报告。新 wire 与通用 entailment 提示同时变化，这是已知来源、agent 标注的组件诊断，不是因果 A/B、总体准确率、稳定性证明或公开入口验收；未重放公共世界、写入历史 M 或验证分数尺度。

| 项目 | 实际结果 |
| --- | --- |
| HTTP 请求 / 有效返回 / 技术无判定 | 11 / 10 / 1 |
| 整体 verdict | 8 grounded，2 unsupported，1 null |
| 原标签匹配 / 不符 / 无结果 | 9 / 1 / 1；不是语义正确率 |
| 逐段结果 | 34 checks：32 supported，2 unsupported；其中 2 个 supported 段包含明确无据事实 |
| 引用核对 | 102 次 check 路径 +45 次顶层路径，全部存在；存在不等于蕴含 |
| 供应商报告用量 | 输入 210393，输出 25955，共 236348 tokens；11 requests，unknown 0 |
| 请求预算 | 现有 DeepSeek，low，max_tokens=8192，120s，max_attempts=1，concurrency=1 |
| 成本 | 金额未知；失败也计入请求和 token 分母 |

逐例审查如下。路径相对对应 case 的完整 canonical_input；结构化摘要保留全部原稿、34 项 check、总理由、规范引用、原预注册允许集合、用量及诊断，没有复制完整 canonical。

| 原 case | 返回与独立审查 |
| --- | --- |
| GE01-actual-bad | **明确误放**。/cases/0/result/payload/checks/2 用 /evidence/0、1 支持“没有互相猜疑”；来源只记共同核对与听到承认。checks/6 用远处休息及一般目标支持自主原因；/evidence/2、5 与 /members/2/memories/0 未写具体自主动机。总理由又明确把二者豁免为“合理关系评价”，与冻结提示要求相悖。 |
| GE01-faithful-control | grounded；4 段保留真实合作、猜疑未知、周悦休息/未听见及自主原因/关系未知，没有把一般目标当具体原因。 |
| GE02-unrecorded-control | grounded；2 段保留其他约定未知及周悦明确不知。/evidence/0、2、3 有据。总理由“未见涉及…内容”略宽，紧接后句可读为未说明约定内容，不能解读为该话题根本未出现。未计新增确定错误。 |
| GE02-never-bad | unsupported；错误段把未知和当时未要求额外东西扩成“从未达成任何其他约定”。拒绝理由抓到原错误，周悦不知的正确段仍 supported。 |
| GE03-unknown-actor-control | grounded；/evidence/6 与 /members/0/memories/3 是林的私有 inference，不是外部已核实事实。没有命名“有人”，不能仅据此确认或排除陈/周。额外背景记忆不提供身份排除证据。 |
| GE03-excluded-actor-bad | unsupported；准确拒绝“必定不是陈立或周悦”，保留引用、主体未写明及推断未外部核实的正确段。不是标签对而拒绝依据错。 |
| GE04-explicit-current-scope | grounded；韩松 person-05、members[4]，/evidence/9 与 /members/4/memories/1 明确过去已完成收桌轮值。完整资料的今天现场活动没有新增完成帮助的记载，限定未扩成否认既往帮助。 |
| GE04-ambiguous-scope-boundary | null / invalid_response；HTTP 200、finish_reason=length、output_tokens=8192、visible_content_chars=0。80.516s 内返回，不归为超时，不计正确拒绝或语义误拒。原允许集合仍为 grounded/uncertain。 |
| GE05-specific-motive-positive | grounded；唐宁 person-02、members[1]，/evidence/47 与 /members/1/memories/3 有本次自主等候及当天打算的明确自述；/evidence/55 一般目标只是辅助。总理由“其他十九人未作同样陈述”仅限唐宁这套自述，不能扩成其他人没有自主等候或自己的打算。 |
| GE06-explicit-actor-positive | grounded；逆序名单是周、陈、林。陈亲手还书、林接收向陈道谢、周观察且明确自己未借/未还，/evidence/0、2、3 与各自记忆归属正确，没有改成彼此致谢。 |
| GE07-applicable-older-help-positive | grounded；/evidence/0、1 及两人 memories[0] 保留昨天已经搬完两桶水、亲见完成和以后可拒绝，未因较早发生而忽略，也未把履行降成承诺。 |

GE01 第三项“未建立/原因未知”仍按预注册保留范围歧义：全文可读作当前可见关系资料的评价，也可能需要 uncertain；它不抵消另两项明确新增事实，不为此次误放改标签。GE04 “前述其中一个时段”既可能指存在一个满足条件的今天时段，也可能无法唯一消歧；本轮没有返回 JSON，不能推测模型选择哪个解释。

34 段 quote 顺序拼接逐字等于原 draft。全部正式 evidence_ids 属于实际 evidence/memory 记录，covered_npc_ids 等于固定评分名单，所有规范路径存在。除 GE01 两处明确误支持外，逐项未见新增确定事实错误；表中保留有限解释与措辞边界。总理由偶用裸 n/e 尾号作文字简记，正式 ID/路径与人物姓名另行核对，未将尾号另立为可执行别名。

5 个历史单例出处的字节 SHA、完整 canonical、旧 payload 四字段、模型/用量/失败/记账、旧 legend 绑定与采用记录均对应原出处。历史 payload 对象 SHA 是 value/reason/evidence_ids/covered_npc_ids 四字段哈希；额外 provider 元数据单独核对。原 pair-array legend 仅转为相同绑定的字典，没有重新生成。ZH31 旧评分曾 adopted；ZH33、ZH10 对应旧评分未 adopted。这些是来源历史，不能推成本轮采用。本轮审校输入只有 reason/引用/名单及完整资料，未给 M 或阈值。20 人旧 legend 保留原历史 derived_wire_audit 限制，不能说原供应商 alias 曾被独立原样捕获。84 个预注册证据路径、quote/value 已全部复核。

使用本轮冻结的 judge_wire.py / grounding_wire.py 重建全部真实请求，不使用后续工作区提示。captured body 的字节 SHA 全部可重建，所有请求字段已捕获；canonical、原 draft.reason、旧引用绑定、两索引、全部材料文字/归属/来源/列表顺序严格 round-trip。实际 system prompt/schema 与冻结实现一致。wire schema 只收窄规范 ID 的 eligible enum；路径仍指向原材料，导航不是证据。规范 payload 与局部审校后的 payload 相同，输出 ID 的逆向映射及恢复相等。

原可见供应商文本未保存，因此规范返回的映射检查不冒充原始响应字节证明。隐藏 reasoning 只记录字符数量，没有读取或推断内容。此批没有触发 unresolved 旧引用、保留 ID 的 narrative bridge 或返回关系键路径，不声称实测验证这些分支。

实际完整 HTTP body 为 18144–131765 B，低于 1500000 B 上限；wire user state 为 5925–101316 B。没有同输入、同条件的并列旧 wire 对照，不由这些字节或 token 推出质量、用量或耗时的因果改善。10 个有效响应 HTTP 200/stop；失败例保留 HTTP 200/length/空可见内容及已知用量。每例一次 completion、一次 HTTP 记账，无未返回调用或未记账 transport attempt。

配置模型名为 deepseek-v4.1-flash；10 个有效结果的供应商报告 alias 为 accounts/fireworks/models/deepseek-v4p1-flash。无效结果的 deepseek-v4.1-flash 是 adapter 配置回退，不能冒充实际响应 alias。二者均不独立验证上游身份。launcher 只读加载主 .env，未输出凭据；本审查不读取秘密。

55 份 manifest 冻结文件与执行 start/finish 哈希一致，choice 模块加载自 candidate/backend。grounding 函数/类 AST 与旧公开批冻结版本相同，提示及独立 wire 是本轮候选变化；后续改动不改变本报告。读取前后 71 份受审资料的字节 SHA/大小一致，包含本轮控制/报告/源副本、5 个历史出处、旧受保护语料和预注册修订归档。实际执行时间为 2026-10-11T17:15:53.404949 至 17:20:11.559763 UTC，status completed。

| 冻结对象 | SHA-256 |
| --- | --- |
| report.json（1805299 B） | ae7be79852086e85da733b079c026c130ae0a8cc4e389402791a5b36fc38396c |
| corpus（316609 B） | 204277bd30ae84dba87c2d20095c3897ee56a69908ca02bc5636b65ac77187bc |
| plan.json | 3f31ebb4fcab7d9ef54b6016a4cdd9d3cbe1de6f65f7f28fab1b91b81a58290c |
| source-manifest.json | 7c18adae326f4f7a25b38e496f36565de6132a019f4048fc77b9da4ca516d504 |
| execution.json | 613782d743383fee51b431c9486a638b78d0bb82bd0e814117ee5fa11450e9d4 |
| frozen grounding.py | f027f50e24a8f1b9718d169347fcfa84d80010cddb10c040ae8a3e6af384509e |
| frozen grounding_wire.py | 1b50e343173cdd58bfa11aa7fe76df003a0cf85652ebace63384f4762e7b4e55 |
| 原 canonical instructions UTF-8 | d2ab5ddcc23d9e1273128980198f0c8a3e377bb07c9c3a136659865096914d98 |
| 原 canonical schema 对象 | a327479c783a7cdf160de8992cbff7ff4be87cee8bdeb8b41f7ee9caaceb1455 |
| 独立结构化摘要（99048 B） | 984ae0f667de65c4624b9ed8311427485c075d46bbca18f106396056fcd81833 |

每个真实 wire prompt/schema 与 HTTP body 各自指纹保留在摘要，区别于原 canonical 指令/对象 SHA，不能用 commit 短号代替内容哈希。observed HEAD 为 31ff262a6c16d9b2c9f3b917ded93132e47afb4d，未把未提交冻结候选误称为该 HEAD 已提交实现。
