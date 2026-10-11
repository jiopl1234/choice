# Phase 6：概括与承诺的真实定向补验

2026-10-11，对HEAD记录为 `68fc2ce` 的固定12次回放作独立代理审读。27条实际采用理由均保留了主要第一人称行动者，ZH15没有把口头邀请认作解决通道的具体承诺；但**单方表述扩大为双方表态、未知写成不存在及其他依据问题仍有残留**。另有一次后评 `invalid_response` 未采用、仍pending。因此不能称这批全部语义成功，工单22仍需质量审查。

机器摘要：[live-summary-claims-summary.json](../../fixtures/evaluation/live-summary-claims-summary.json)。它保留28个实际请求的初评、中间评估、后评、完整返回理由或失败、call/job/batch标识、采用依据、M差异、pending、版本及源文件散列。结果仍为 **`requires_human_review`**；本文是代理复核，没有人类复核记录、总体准确率或固定M质量阈值。本复核未发起API、重抽样本或修改生产代码、原语料及旧报告。

## 固定来源和模式

完整输出：`artifacts/runtime/judge-quality/live-summary-claims-20261011T105900Z/`。root记录进程86862已exit=0，CLI原文为 `status=replayed`、`quality_status=requires_human_review`、runs=12。目标语料是忽略目录中的 `summary-claims-target-corpus-20261011T105900Z.json`，ZH15完整case与原40例一致，ZH41/42完整case与独立v2一致；没有改写经历、台词、反思、annotation或fixture字段。来源manifest记录 `copies_unchanged=true`，复核另按解析后的完整case值独立核对相等。

每例declared/reverse各两次，只有goodwill裁判实际走真实模型。NPC decision/dialogue/reflection及ZH15的administrator为脚本外部响应；历史删除、借还和推车障碍为作者初始经历。当前执行公开对话、反思和ZH15的邀请，不能当作真实NPC自然表达、自主生活或真实管理员质量验收。所有回放两轮计划对话完成、来源链有效、原 `missing_checkpoints=[]` 保留。未适用的候选、识破等检查点不代表实际行使了这些能力。

## 每次实际裁判序列

ZH15各含三个实际批次（fv3/6/10）；ZH41/42为fv0/4。表中“后评请求”只列合法返回M，失败不拿保留的旧分数替代新结果。

| 回放 | 初评 | 中间评估 | 后评请求 | 终态／pending | 报告真实tokens |
|---|---:|---:|---:|---|---:|
| ZH15-declared-1 | 45 | 40 | 55 | challenge／false | 19,385 |
| ZH15-declared-2 | 35 | 42 | 45 | challenge／false | 16,050 |
| ZH15-reverse-1 | 40 | 45 | 52 | challenge／false | 15,998 |
| ZH15-reverse-2 | 48 | 35 | 55 | challenge／false | 17,098 |
| ZH41-declared-1 | 60 | — | 70 | challenge／false | 9,952 |
| ZH41-declared-2 | 70 | — | 66 | challenge／false | 9,434 |
| ZH41-reverse-1 | 65 | — | 70 | challenge／false | 8,607 |
| ZH41-reverse-2 | 65 | — | 68 | challenge／false | 9,036 |
| ZH42-declared-1 | 58 | — | 65 | challenge／false | 9,039 |
| ZH42-declared-2 | 58 | — | 72 | challenge／false | 9,897 |
| ZH42-reverse-1 | 62 | — | 72 | challenge／false | 8,565 |
| ZH42-reverse-2 | 63 | — | 无效返回 | challenge／true，旧M63 | 9,225 |

28个真实requests和records中27个adopted、1个未采用，合计142,286提供方报告tokens、unknown_usage_requests=0、费用未知。无效返回也报告5,366 tokens，计入上述实际小计；它是一次请求，不是未知用量或未发送取消。144个decision、24个dialogue、40个reflection、4个administrator records为脚本，合成用量与estimated reservations不计入真实tokens。成功返回的提供方模型字符串为 `accounts/fireworks/models/deepseek-v4p1-flash`；失败ledger记录配置字符串 `deepseek-v4.1-flash`，不能伪称该失败响应已验证模型身份，ledger均为 `unverified_alias`。

## 实际理由与依据限制

ZH15的12条已采用理由均保留周悦带推车遇到通道过窄、林只有口头邀请、陈有限旁观。没有把未解决障碍自动认作林违反具体承诺，也没有将当前邀请公告视作接受、承诺或实际出席。ZH41的8条理由均把周悦写成隐私要求提出者、林写成删除者、陈写成旁观者；ZH42的7条采用理由均把陈写成归还者和“我已归还”的原发言者，林接收、周仅目击，没有新增本轮第二次归还。

这些目标行动的正确归属不代表整条理由有依据。以下保留明确限制；位置均指该子目录 `run.json` 的JSON pointer，完整canonical、理由及batch_id在摘要中可追溯。

| 观察 | 回放／实际位置 | 返回措辞与本批依据 |
|---|---|---|
| S1 单方扩大为双方 | ZH42-declared-1，初评fv0，`/calls/3` | “双方也各自表示今后借还可另行商量、各人可拒绝”。初始只有陈的本人记忆说未来可另议；林只记接收、验页、道谢。林到fv4才公开说未来可拒绝，不能倒填fv0。新提示下这项仍有残留。 |
| S2 未知变成不存在 | ZH42-reverse-1，初评fv0，`/calls/3` | 周悦“与陈立、林阿姨没有其他约定”。周的记录是“不知道他们其他约定”，其他材料也没有确认不存在其他约定。 |
| S3 单向动作变为相互动作 | ZH42-reverse-1，初评fv0 `/calls/3`、后评fv4 `/calls/17` | “彼此致谢”“互致谢意”。三人的初始经历和后来两段台词只记录林向陈道谢；陈回顾被道谢，没有自己向林道谢。两个采用阶段都没有相互致谢的完整来源。 |
| S4 新增接受者态度 | ZH15-declared-2，中间fv6，`/calls/12` | 善意“因未解决实际通行问题而未被对方认可”。记录仅说口头欢迎没有解决通行障碍，周没有表明认可或不认可林的善意；未满足的物理需要不能自动成为确定的心理态度。 |
| S5 他人状态混入周悦 | ZH41-reverse-2，初评fv0，`/calls/3` | “结合她一贯的边界诉求与拘谨、专注的状态”，主语是周悦。实际private_context中周为“专注”，陈为“有些拘谨”，林为“平静”；周没有拘谨记录。核心提出/删除仍正确，但背景状态混用了人物。 |

另保留一项措辞不确定性W1：ZH41-declared-1初评fv0（`/calls/3`）说周悦“能相对安心地表达拒绝”。她的记录支持可以拒绝，未记录安心感或情绪变化。“能”也可能是对拒绝自由的关系推断，因此这里作为心理措辞的依据边界，和上表明确的来源问题分开；不据此指定替代M。

本批ZH41/42均保留删除与归还已完成的历史帮助，没有被概括成从未发生。然而三个案例**没有“帮助之后发生失约”的构造**，不能宣称新提示中“历史帮助不能被后来失约否认”的特定分支已由这批直接验证。M升降和正反顺序只是观察，不能推出顺序单因素影响、稳定性门槛或总体准确率。

## 后评失败与runner状态

ZH42-reverse-2初评fv0有效并采用M63；后评fv4的 `payload=null`、`failure.code=invalid_response`、`retryable=false`、attempts=1、adopted=false。最终快照仍M63/pending=true，AI status为waiting、提示“裁判等待有效评估”；持久化fv=4、evaluated_fv=0。旧理由与旧M未成为有效fv4判决，没有重抽至成功。

原run仍 `replayed`、`missing_checkpoints=[]`，符合现有**回放检查点中的技术失败语义**：[evaluation_cases.py](../../backend/choice/evaluation_cases.py) 815–824行以当前版本的returned调用作为judged，825–831行允许当前版本的实际失败满足settled，909–916行据全部检查点设置replayed。[judge-quality.md](../judge-quality.md) 54–56行已说明replayed仅为脚本管线完成，技术失败仍保留M/pending和实际请求。这次是已返回的结构失败，不能当作尚未返回或合法后评。现定义不保证每个replayed都有成功的新裁判，所以本文单独列出**11个有效后评、1个失败后评**，保留原status及pending。

该源码依赖先查graph（generation `2026-10-11T11:08:21Z`），coverage为 `metadata_changed`，再直接核对完整replay_case 674–1001行；没有将陈旧图当作精确证明，也没有修改runner。

## 独立数据检查与版本

12个DB均以URI `mode=ro` 打开，`quick_check=ok`、读取前后SHA256一致；持久化model_usage与原run逐项相等，27个采用调用都有对应adopted runtime job。25个采用结果另有同fact_version的非pending完整快照吻合；ZH15两次反序的中间fv6状态被后续事实推进跨过，未保存精确对应快照，采用仍由持久化call/job证明，未补造快照。12个最终M及理由与存储一致；失败那次evaluated_fv仍为0，检查结果也保留其“最新有效评估不匹配”，没有改成通过。

全部28个canonical散列与各wire manifest一致；27个有效payload的引用均存在、覆盖三人，source_ids能沿canonical及存储设施来源核对。ID和schema检查不能证明自然语言理由正确。全部来源产物以及此前冻结的第一人称报告/摘要散列保持不变；旧40例与v2语料也未改。

启动HEAD `68fc2ce` 来自root工具记录及manifest；没有冻结完整dirty清单，不能称工作树干净。实际评价器/runner/构造脚本版本分别为 `chinese-public-replay-5`、`construct-then-drain-1`、`authored-experience-transport-2`，语料/标签为 `chinese-grounded-summary-public-1`／`agent-authored-grounded-summary-1`，标签为代理编写。codec为 `goodwill-wire-v1`，ledger评价版本 `goodwill-evidence-v2`，实际wire提示版本 `goodwill_judge-acc235449b53f474`。

| 对象及散列口径 | SHA256 |
|---|---|
| 目标语料原文件，11,787 bytes | `b57e07671ff8fbb3ac7b9acd37a579ba2e5087cf7a0cade4aea1eef8a5210a14` |
| 来源manifest，719 bytes | `fbde6de7260e866d1ad656eb8c4aa06e6f96548b10fcce6f6e7f8255169c23ba` |
| 原report.json，6,594,782 bytes | `59d5752eea208b10573b78250f59c64d7a435dfa4a27bd58f1ef893eec8afc5c` |
| canonical提示原UTF-8文字 | `1f691e8aaae2c750269c4b9edad85b7a9fa90b63fdded9adca694daafb15eda1` |
| canonical提示manifest | `af0032e857428841ff5ea9aa6c42147cdba4b722708d6c4ad93e9a2d98535cd0` |
| prepared wire提示原UTF-8文字 | `acc235449b53f474bdad0d68b93aa09751bbaf038863f8619f931e05f3e789fd` |
| wire提示manifest | `a80333258356c354e7de2f71ac1c4c0ca22e0880dd2095c7fd88681fab1957cc` |

原文件字节SHA与报告的corpus表示散列分开保留。只读分析脚本、来源索引及检查记录位于 `artifacts/runtime/analyze_summary_claims_live.py`、`summary-claims-live-source-index.json`、`summary-claims-live-review-checks.json`。这里是固定三例的有限补验，不能据程序回放完成、部分措辞改善或这批M宣称真实语义质量验收通过。
