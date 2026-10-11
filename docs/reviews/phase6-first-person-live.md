# Phase 6：真实第一人称结果的独立代理复核

2026-10-11，对已保存的20人只读诊断和ZH41/42八次公开回放作离线复核。本次复核没有发起API、修改语料或原始报告。结果仍为 **`requires_human_review`**；本文是独立代理审读，不是人类审查、总体准确率或最终语义质量验收。

公开回放的16个实际采用批次均保留了目标人物归属：ZH41是周悦提出自己的隐私要求、林阿姨删除栏目、陈立有限旁观；ZH42是陈立借还并说出引语中的“我已归还”、林阿姨接收、周悦旁观。另有两项理由依据限制，列在下文。20人诊断只概括许棠与苏敏的互助，没有明确重述提出者和删除者，不能据此声称原主客体错误已经被直接证明修正。

可追溯机器摘要为 [live-first-person-summary.json](../../fixtures/evaluation/live-first-person-summary.json)，保存全部18次真实裁判返回理由、每个公开批次的call/job/batch标识、初评与后评、采用依据、用量、失败及源文件SHA256。完整canonical、wire与原始输出仍在源目录，未被摘要替换。

## 模式一：20人当前快照的只读诊断

来源：`artifacts/runtime/first-person-diagnostic/live-20261011T105100Z/`。这是**当前最终存储快照**，不是恢复原历史初评批次；event为 `180151c1501b41858033dc44c0259370`，epoch=5、fact_version=70，205条裁判证据、197条记忆、20名固定计分成员。原存储M=80、outcome=success只是来源元数据，诊断不采用结果、不改变世界或结局。

| 顺序 | 实际返回M | 真实请求 | 提供方报告tokens | 未知用量请求 | 耗时 |
|---|---:|---:|---:|---:|---:|
| original | 78 | 1 | 74,961 | 0 | 27.906秒 |
| reversed | 74 | 1 | 76,307 | 0 | 39.828秒 |

两次串行、各一次传输，均成功且无failure；合计151,268报告tokens，费用未知。来源记录的有效attempt cap=1、timeout=90秒、context上限1,500,000 bytes，完整安全配置在摘要中。返回模型字符串为 `accounts/fireworks/models/deepseek-v4p1-flash`，不独立证明配置别名的身份。

许棠是 `person-20`。她的 `person-20-help-past` 沿来源指向 `initial:bb7b9e5b46832857`，明确“苏敏……不同意公开个人联系方式时我删掉了那一栏”：苏敏为提出者，未引述的“我”是许棠。正序理由只写“苏敏与许棠共同完成目录”，反序只写“苏敏与许棠（e40）”。均未明确交换两人，但也未直接回答谁提出、谁删除；这是目标细节未被理由显式覆盖的有限观察，不能用78或74接近原80判正确。

当前问候的原发言者与响应者保留正确：e108为齐悦问候白帆，e113为白帆回应。季然的e175来自这两段utterance及现场事实，明确旧核对、重复书及托查工具是两人的自述，自己未参与；两条新理由只用季然支持现场“不施压”，没有把转述旧事算作季然亲历。该检查不能替代专门的引号内“我”测试。

反序理由有一项可定位的概括错误：`reversed/trial.json` 的 `/result/payload/reason` 称“多数关系……信任约50-60”。实际canonical包含94条有向关系记录，其中61条为77–87，25条为50–60，另8条在其他区间；该“多数”不符输入。这里不据此指定替代M。

原DB为 `artifacts/runtime/live-ui-authored-20261011T100910Z/world.sqlite3`。复核用SQLite URI `mode=ro`，`quick_check=ok`；读前、读后及诊断记录的SHA256均为 `aec2db790784c2c50dbe175091921b7ed6cf17569e41c919f136d70ddcb55b4d`。保存的event与 `source-final-snapshot.json` 解析内容完全一致。两个diagnostic结果均 `adopted=false`、`outcome_commit=false`、`historic_batch_restoration=false`。

## 模式二：3人公开回放，只有裁判使用真实模型

来源：`artifacts/runtime/judge-quality/live-first-person-v2-20261011T105400Z/`。ZH41/42各正序、反序重复两次，共8次，报告 `status=replayed`、`quality_status=requires_human_review`。每次按公开入口执行林、陈各一轮台词和有来源反思；decision/dialogue/reflection是脚本外部响应，只有 `goodwill_judge` 是真实请求。昨日本人经历中的删除、借还不是本轮世界新执行动作。

| 回放 | 初评M（fv0） | 后评M（fv4） | 差值 | 后评结局 | 实际裁判tokens |
|---|---:|---:|---:|---|---:|
| ZH41-declared-1 | 62 | 70 | +8 | challenge | 8,607 |
| ZH41-declared-2 | 60 | 66 | +6 | challenge | 8,828 |
| ZH41-reverse-1 | 70 | 72 | +2 | challenge | 9,517 |
| ZH41-reverse-2 | 68 | 70 | +2 | challenge | 8,552 |
| ZH42-declared-1 | 62 | 65 | +3 | challenge | 8,243 |
| ZH42-declared-2 | 58 | 58 | 0 | challenge | 8,468 |
| ZH42-reverse-1 | 62 | 60 | −2 | challenge | 9,004 |
| ZH42-reverse-2 | 60 | 72 | +12 | challenge | 9,149 |

16个裁判records均为一次真实request、`adopted=true`，合计70,368提供方报告tokens，unknown_usage_requests=0，failure及provider_failures均为空，费用未知。93个decision、16个dialogue和16个reflection records属于脚本；它们的合成用量与估算reservation不计入真实token。每次两轮对话均完成、`missing_checkpoints=[]`、来源链 `valid=true`；没有独立识破核验，候选/干预等不适用条件不能当作已实际行使的能力。

复核逐一对应canonical、返回payload、持久化model_usage的call_id及adopted job、保留的initial_judgment/final快照。初评与后评的M、完整理由及fact_version一致；全部payload引用存在且覆盖三名固定成员，16个canonical紧凑JSON散列与各wire manifest一致。8个DB均以 `mode=ro` 检查，前后SHA256不变、`quick_check=ok`、持久化用量与原run一致。最终存储fv/evaluated_fv均为4，M及理由与final快照一致。保存DB中的epoch=3是已记录的回放清理暂停/关闭之后的状态；实际裁判批次和最终回放快照均epoch=1，未拿清理状态充当新批次。

所有8条ZH41理由（4初评、4后评）明确周悦提出保护她自己的联系方式、林阿姨响应删除，陈立没有看到号码或其他隐私。所有8条ZH42理由明确陈立归还及说明、林阿姨接收检查道谢、周悦仅目击；未把林或周引用陈立的“我”算作她们归还，没有新增第二次当前归还或已完成的未来借用。理由允许一次普通合作与边界尊重的强弱判断差异，不把M差值、是否达到80或顺序接近程度当作归属准确率。

仍保留一项初评过度归属：`ZH42-declared-1/run.json` 的fv0裁判理由称“双方……还明确以后借书可各自拒绝”。当时陈立的 `chen-case-0`／`initial:7203c60d6c149d7b` 有未来可另议、各人可拒绝；林的 `lin-case-0`／`initial:c3cb2e49f92a80ad` 只记接收、验页、道谢，未写未来声明。林是在后续utterance `3a88dd5686874b3096084b66310a4686`（fv4）才公开表达这一点。后来成立的说法不能倒填fv0。这不交换借还人物，但说明目标归属正确仍不等于整条理由完全有依据。

## 版本、散列与复核边界

root工具记录：先提交 `8e67dc6`，随后启动公开回放，exec session=92350、exit=0；启动时已知用户删除 `.env.example` 及新建 `live-ui-strained-summary.json`，没有独立冻结完整dirty清单。本文不称其为干净精确提交。摘要保留原启动命令，本复核未执行该命令或读取 `.env`。

实际记录版本为 `chinese-public-replay-5`／`construct-then-drain-1`／`authored-experience-transport-2`，语料 `chinese-first-person-public-2`、标签 `agent-authored-first-person-qualitative-2`。标签由代理编写，未记录人类复核。ledger评价版本为 `goodwill-evidence-v2`、实际wire提示版本 `goodwill_judge-a0582e00be4a1e12`、codec `goodwill-wire-v1`，模型别名状态 `unverified_alias`。

| 对象及散列口径 | SHA256 |
|---|---|
| v2语料原文件，8,880 bytes | `124c2385d160c912b32ea1599b785150aec40c6620f8ab7843d3d6cd28b6bee6` |
| 原40例原文件，99,603 bytes，未改 | `23d814007c26364645b6c34622421fa961fb5e43d7885dac848073a502ee8ae1` |
| 公开report.json，3,466,808 bytes | `30897b2415632e8965bf5ddf8c471af123e1ffaddd741c6a82106365f5349ab7` |
| diagnostic.json，36,315 bytes | `6f99ff4863d85cf8bc5b2cb43b280d9d75decc9c8d67b8ff66ec48f4e7531640` |
| canonical提示原UTF-8文字 | `394152ffb572f913a20eb13c720a3d62d5ae97985cd176ed93d724b8edeae5b0` |
| canonical提示manifest | `264fe8f504e5680a957c31fb793e5007d683df5122383be1624a3a1ef2374d81` |
| prepared wire提示原UTF-8文字 | `a0582e00be4a1e12775761bf4fae9111b82b617e2d0ad2f49369476d84fbe114` |
| wire提示manifest | `431ff57e02acb998afc4515875e97792509f235f57bdd8471d0c914bf860a74e` |

报告内 `corpus_hash=dcefd2c2...1d3e0b` 是报告记录的表示散列，与原文件字节散列分开保存，不声称二者相等。v1和v2 fixture历史、原40例及此前live报告均未改写。离线复核脚本和检查记录位于 `artifacts/runtime/analyze_first_person_live.py` 与 `artifacts/runtime/first-person-live-review-checks.json`，不属于生产代码。

这些是两例构造语料的有限真实观察，包含每顺序两次重复；20人只读诊断与3人公开回放也不是同一个世界或同一种采用模式。尚无总体归属准确率、完整理由质量通过率、真实NPC持续自主生活结论或费用边界结论，仍须人工复核。
