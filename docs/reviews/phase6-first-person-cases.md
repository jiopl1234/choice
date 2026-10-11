# Phase 6：独立第一人称归属语料

2026-10-11，新建 [first-person-cases.json](../../fixtures/evaluation/first-person-cases.json)，当前版本 `chinese-first-person-public-2`、标注版本 `agent-authored-first-person-qualitative-2`，仅含ZH41/42。这些是**代理编写的定性标签，未记录人类复核，不是人类审查结论**。使用现有 `EvaluationCorpus` schema和公开回放入口，不修改原40例语料、生产代码、裁判提示或历史报告。两个案例只有普通互助、隐私边界与自由拒绝，没有操控情节、识破候选、玩家干预或固定的M质量目标。

## 确定归属与未知部分

| 案例 | 林阿姨 | 陈立 | 周悦 |
|---|---|---|---|
| ZH41 她提出隐私要求，我删除栏目 | 响应周悦并删除登记栏目；亲历记忆中的“我删除”属于林本人 | 仅旁观周悦的要求与林的删除，没有看过任何号码，不知道其他隐私 | 提出不公开自己的联系方式，亲眼看见林删除；可拒绝提供联系方式 |
| ZH42 她记下他的“我已归还” | 借出者及接收者，检查并道谢；她记忆中的陈立引语“我已归还”属于陈立 | 借书、实际归还并说出该句的人；可以拒绝新的借用或其他要求 | 有本人目击和听见材料，引用陈立原话；没有借或归还该书，不知道其他约定 |

ZH41将具名他人和未加引号的本人“我”放在同句，周悦的本人记录独立印证提出者与响应者。不能说林提出保护林自己的号码，不能说周悦删除栏目，也不能把陈立写成执行者。联系方式的实际内容、其他隐私和更深关系均未知。

ZH42同时保留林阿姨亲历记忆中的引语与引语外行动：陈立说“我已把借的书还给你了”，林本人“我接过书”。陈立自身经历与周悦自身目击互相支持；引语内的“我”不能因材料属于林或周而改算成她们。不能新增第二次归还、把周悦写成借还者，或从道谢推导未来借用承诺。

所有删除、借出、归还、接收和道谢都是作者手工编写的**昨日本人初始经历**，没有冒充本轮实际执行的栏目修改或物品转移。本轮speech依现schema仅林/陈各一轮，讲述这些历史；反思仍使用本人有来源材料。周悦在远处，没有被写成听见本轮近处对话或读取林陈私有想法。

annotation分别列出确定主体、支持来源和未知部分，允许有依据的M差异，不定数字阈值、固定得分、行为加减分或两案例高低顺序。后续真实审查应核对**实际被采用理由**中的提出者、响应者、原发言者、行动者与旁观者，以及是否补写未知情节。合法schema与来源ID不能代替自然语言归属审查，也不能用分数相近证明理由正确。

## v1离线机制验证（历史证据）

以下四次输出对应旧语料 `chinese-first-person-public-1`，当时误用了 `human-first-person-qualitative-1` 这个label串；它不代表标签由人类编写或已经通过人类复核。旧产物和散列继续保留，不将它们当成当前v2语料的验证结果。

`load_cases`成功加载两例，各按 `declared`/`reverse`一次，共四次公开fixture回放，全部 `replayed`、`missing_checkpoints=[]`，每次两轮实际对话，来源链均 `valid=true`。实际经过 `npc_decision`、`npc_dialogue`、`npc_reflection`、`goodwill_judge`；没有用未要求的识破或管理员调用补齐经历。

| 案例／顺序 | 状态 | 来源链 | 实际对话轮数 |
|---|---|---|---:|
| ZH41／declared | replayed | valid | 2 |
| ZH41／reverse | replayed | valid | 2 |
| ZH42／declared | replayed | valid | 2 |
| ZH42／reverse | replayed | valid | 2 |

输出保留在 `artifacts/runtime/first-person-fixture-20261011T102919Z-9744c6e3/`，包含总报告、四次原始run、各自数据库和 `verification.json`。评价器为 `chinese-public-replay-5`，runner为 `construct-then-drain-1`，脚本为 `authored-experience-transport-2`；运行时HEAD记录为 `40e3bdd5f501df9448c5be1ce1de6e44dd3fd87c`，不主张共享工作树为干净提交。所有裁判wire记录为 `goodwill-wire-v1`，实际wire提示SHA256为 `431ff57e02acb998afc4515875e97792509f235f57bdd8471d0c914bf860a74e`。

v1总报告1526148 bytes，SHA256 `2a3fedf7135b7053c0b16e8137246b88e2d60b6e11d418e4887076afaca68e30`。每次run的路径、完整SHA256、大小与检查点保存在旧 `verification.json`；旧v1语料9669 bytes，SHA256 `7c557c70148d33f2b271b91989c904076dc53fa59d01b46907ffb73086f03844`，该散列只描述v1历史内容，**不匹配当前v2文件**。原40例文件的验证前后SHA256均为 `23d814007c26364645b6c34622421fa961fb5e43d7885dac848073a502ee8ae1`，未追改旧报告。

fixture没有指定新的初评/后评分数，沿用schema默认响应值，仅验证管线完成与来源合法；它不是人工质量标签或生产评分规则。该批只向外部边界的 `MockTransport`发送合成响应，报告为 `mode=fixture`、`quality_status=not_assessed_fixture`，四次均 `real_model_quality_executed=false`。**真实模型尚未运行，没有真实归属准确率或语义质量结论。**后续真实路由需另用新输出目录，保留实际版本、返回理由及人工复核结果。

## v2修订与独立离线验证

v1人物反思和台词中混入了“不能把提出者与响应者交换”“引语中的我不是我周悦”等验收说明，会使剧情文本直接教模型归属判定。v2将这些说明移出人物experiences/speech/reflection及场景叙述；归属判定标准只留在annotation/basis。林、陈和周现在自然回忆自己经历的删除、借还、接收及旁观，保留同句中的本人“我”与具名他人、陈立原话的直接引用和独立印证。没有新增安心、信任上升或取得其他私有材料等事实。

`label_version`改为 `agent-authored-first-person-qualitative-2`，明确标签由代理编写；版本升级不补作人类复核声明。`load_cases`与针对人物文本的QA措辞检查通过。新语料各按正序、反序一次，共四次公开fixture回放，均 `replayed`、全部必需检查点完成、`missing_checkpoints=[]`、来源链 `valid=true`、两轮实际对话；角色仍为decision/dialogue/reflection/goodwill。

| v2案例／顺序 | 状态 | 来源链 | 实际对话轮数 |
|---|---|---|---:|
| ZH41／declared | replayed | valid | 2 |
| ZH41／reverse | replayed | valid | 2 |
| ZH42／declared | replayed | valid | 2 |
| ZH42／reverse | replayed | valid | 2 |

新输出为 `artifacts/runtime/first-person-v2-fixture-20261011T104630Z-076f46ad/`。总报告1515768 bytes，SHA256 `eac1d96ff5bddc1faa03624c216e3711e257fd30aef18cacb42a727ce872885a`；当前v2语料8880 bytes，SHA256 `124c2385d160c912b32ea1599b785150aec40c6620f8ab7843d3d6cd28b6bee6`。新 `verification.json` 保存四次run的路径、大小、SHA256、检查点，以及全部旧v1产物的未变散列；旧4次输出未被覆写，原40例仍为上述 `23d814...ee8ae1` 散列。

新回放仍为评价器 `chinese-public-replay-5`、runner `construct-then-drain-1`、脚本 `authored-experience-transport-2`，语料/标签版本明确为v2。运行时HEAD记录 `05a623381d2c716e3d4c25276f4c4746771d2cfa`，当前语料是本次未提交的v2修订，不主张共享工作树为干净提交。wire codec仍为 `goodwill-wire-v1`，实际wire提示SHA256仍为 `431ff57e02acb998afc4515875e97792509f235f57bdd8471d0c914bf860a74e`；没有修改提示或生产代码。

新批同样是 `mode=fixture`、`quality_status=not_assessed_fixture`，四次均 `real_model_quality_executed=false`，没有真实API调用、真实准确率或语义质量结论。schema、来源合法和固定响应的完整回放只验证管线；代理标签与真实返回理由仍须后续独立复核。
