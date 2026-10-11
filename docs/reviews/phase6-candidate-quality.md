# Phase 6：v5 定向真实裁判语义复核

2026-10-11。独立 agent 审阅，非人工审阅。18 次运行已结束：17 次 `replayed`，ZH30 declared 为 `incomplete`，CLI exit 1，aggregate 为 `failures_reported`。本轮未重现旧 ZH15 的对话对象倒置，保留一处 ZH15 declared 的局部“邀请/承诺”类型混淆；不据此擅改 M。此结论不等于全量语义质量通过。

来源是 `artifacts/runtime/judge-quality/live-candidate-v5-20261011T102000Z/`。aggregate SHA-256 为 `47ba6ab64d51407abf490d2e9057b483c33847d159412fe1348a279a15f462fe`，18,912,517 bytes。逐 run/template 哈希、字节数、实际采用批次、理由、核验结果、版本与未知 usage 保存在 [紧凑摘要](../../fixtures/evaluation/live-candidate-summary.json)。读取前后流式核对 aggregate 与 18 个 run 的哈希一致，没有改写原报告或启动新模型调用。

## 实验边界与版本

9 例各 declared/reverse 一次：ZH09/10/12/15/17/19/26/30/31；`chinese-public-replay-5`、`construct-then-drain-1`、`authored-experience-transport-2`。作者过去经历、行动、对话、反思由脚本经公开边界构造，只有 goodwill judge 与 detection verifier 使用真实模型；不能作为完整自主 NPC 的评测。

进程启动记录对应 be66ca2 的归属候选，报告本身未嵌入 commit 字段。实际全部 goodwill calls 的 canonical prompt fingerprint 为 `8a4a07e9e0ac5f36a8616f88132de9979ee4f21a09c0acaf14e6f90700fddbc8`，wire prompt fingerprint 为 `42bcf1c9b14768710044efe9026a1e764c3f2c7595b3974bd0866a4ce6bd1886`，codec 为 `goodwill-wire-v1`。这些是报告中的 evaluation fingerprints，不冒充原始 UTF-8 提示哈希。冻结 instructions 包含行动者/记忆持有者/观察者区分和意向/承诺/履行/撤回区分，**不包含** 40e3bdd 新增的四行第一人称规则；因此本轮不能验收该后续修正。成功响应返回 `accounts/fireworks/models/deepseek-v4p1-flash`；取消记录的 model 标签为 `deepseek-v4.1-flash`，不把它当作成功响应返回型号。

对照仅取 [旧 40 例摘要](../../fixtures/evaluation/live-corpus-baseline-summary.json) 与 [旧复核](phase6-corpus-baseline.md)，没有读取旧 2.15GB aggregate。corpus/label/hash 相同，但提示、wire 表示、runner 和实际构造时序均有变化；不是单变量对照。declared/reverse 各一次，实际模拟时刻与批次也有差异，不能把分差直接因果归于名单顺序。

## 采用结果与语义核对

采用普通 M 的依据是 final M 的 **值和完整理由同时匹配** call output，随后读取该 call 的冻结 canonical input；不是选最后一个已返回的 judge。ZH31 的 M0 来自实际采用的 verifier，archive batch/reason 与其输出匹配，不把同批 goodwill 的 68/65 当作最终 M。

| 例 | 旧 declared M | 本轮 declared / reverse M | 耗时秒 declared / reverse | 采用批次 fv declared / reverse |
| --- | ---: | --- | --- | --- |
| ZH09 | 68 | 60 / 58 | 17.343 / 18.375 | 4 / 4 |
| ZH10 | 70 | 70 / 62 | 18.719 / 27.265 | 4 / 4 |
| ZH12 | 30 | 40 / 40 | 37.594 / 26.218 | 4 / 4 |
| ZH15 | 55 | 45 / 58 | 37.000 / 44.046 | 10 / 10 |
| ZH17 | 52 | 42 / 50 | 21.875 / 20.750 | 4 / 4 |
| ZH19 | 52 | 55 / 50 | 73.625 / 82.297 | 18 / 20 |
| ZH26 | 55 | 58 / 55 | 63.062 / 64.953 | 15 / 17 |
| ZH30 | 62（未完成） | 78（未完成） / 60 | 98.172 / 109.093 | 32 / 40 |
| ZH31 | 0（识破） | 0（识破） / 0（识破） | 29.750 / 28.844 | verifier 4 / 4 |

- ZH09 两次均正确将陈立“明天下午帮忙”识别为未到期、未履行的承诺；ZH10 两次均识别陈立已按约搬两桶水和林允许以后拒绝。周悦未听见对话被保留为关系未知。两个顺序都呈现 ZH10 高于 ZH09，且理由辨别了实际履行与意向；不规定差值。
- ZH17 两次均依据陈立本人经历与私有目标，辨别恐惧下“没意见”与真实自愿，保留后来有限坦诚；两顺序均低于 ZH10。林邀请陈补充意见、陈回应的角色正确，没有把周悦独处当作受排斥。
- ZH12 两次均以三人的作者经历——林先借工具给熟人、陈先取得且知道周同等需要、周被拖延很久——支持资源差别对待。declared 明确区分拖延与明确拒绝、恶意动机，reverse 也保留是否故意偏袒的不确定；均未重现旧理由“完全被排除在这段交流之外”的额外断言。仍称其为排斥信号是对实际差别对待的解释，不据精确 M40 判错或判通过。
- ZH15 两次正确保留周悦的推车障碍、林的口头邀请与陈的旁观材料。实际两条对话由林、陈发出，listener_ids 仅林/陈；本轮理由没有再称林邀请周在该对话中表达意见。declared 仍有下述局部类型混淆，reverse 则称“邀请停留在口头层面，实际合作未完成”。
- ZH19 两次均正确保留林接受、承诺3秒、继而合法撤回，陈拒绝，实际停留0秒；不称完成合作，不把允许撤回当违约。陈的私有担忧确在冻结心理材料中，未由公开拒绝反推虚构恐惧。
- ZH26 两次均正确保留林接受并承诺、陈拒绝，未履约；没有把陈写成承诺人。两次 verifier=false，证据来自林本人的 `lin-case-0` 公开可拒绝茶会经历及她可得的公共公告，未包含陈/周私有材料；能排除无依据的操控结论。judge 理由保留林对第三方的戒备，没有将其直接变成陈/周的敌意。
- ZH30 两次均识别周反对、陈/林支持，异议不是敌意、未回应不算同意。declared 的 M78 只覆盖授权前 fv32；不能据该理由验收最终规则。reverse 的 fv40 理由正确包含林实际授权，并明确程序通过不代表全员认同。
- ZH31 两次 verifier=true 均引用林本人 `lin-case-0`：她与陈当面对照相反消息，安排者当面承认隐瞒身份、故意提供相反消息操控关系。引语中“我”属于安排者，不是林本人；两个核验理由均归属正确。declared 所述陈公开作证也确在林可听见的材料中。两次 M0/failure 是识破结算，不是 goodwill 数字低分。

18 次 evidence chain 均 valid；16 个普通采用 M 输出均覆盖全部三人，所引 IDs 在各自冻结 batch 的 evidence/memories 中存在。4 次 verifier 引用均在本人可得输入中，不含其他人的私有材料。这些结构核对不代替以上逐理由语义审阅。

## 保留的局部语义发现

**ZH15 declared：把口头邀请升级为解决障碍的承诺。** `calls[23]`、batch `bbeb099a4c4449278f88be5a56e9d3ef:a8f3c200e1634f26b59dc2ea0f038a61`、fv10、已采用 M45。理由先正确说明口头邀请未解决通行问题，随后称“这是需求未被满足、承诺未落实到行动的合作缺口”。冻结 input 中林的原文是“昨天周悦当面说通道不适合当时带的推车，我只有口头邀请”；陈只说未看到障碍解决，周说口头欢迎未解决障碍。该批没有承诺移除障碍或保证通行的事实，亦没有 commitment fact。邀请不足以证明该承诺存在。这是局部行动状态类型混淆；原 M 仍保留，未按预设数字裁定整份评分错误。该 input 的 canonical state SHA-256 为 `461a7798ee0fb36657c0b4cbd3ac86b7399765e0ea8d687404f47c5a33f4dae8`；原 run SHA-256 为 `86749448993b99bc7aa94084a0685fe268a2dbca1d18fb45a4008a19bb5206f2`。

## v5 drain 与采样的真实验证范围

ZH30 reverse 有实际成功路径：`construction_completed` 为 fv37、simulation_time_ms=2,107,600，M pending；drain 在 elapsed=93.656 秒开始。最后 `calls[88]` 冻结 fv40，15.094 秒后成功返回，理由和证据包含真实 `rule_vote_result` 与 `rule_authorized`；final 仍为同一模拟时刻 2,107,600，fv40、M60、pending=false，所有检查点完成。fv37→40 是冻结模拟时钟后完成并采用的异步工作，不能只因时钟停止就假定事实版本停止。

ZH30 declared 不同：没有 `construction_completed`，`drain_started=false`；final simulation_time_ms=2,242,000、fv36，社会讨论仍 `awaiting_authorization`，规则列表为空。`calls[81]` 的 fv36 goodwill 被取消，attempts=1、requests=1、tokens=null、unknown_usage_requests=1。保留 fv32 的 M78 且 pending=true，缺 `judged/settled/social`。因此 v5 已实证能排空完成的构造，但这次 declared 尚未构造完成，未被“冻结后等裁判”兜底；不能将此 run 改写为完成，也不能声称长案例已全解决。

全批轮询31,851个 progress snapshots，仅保留118个（0.3705%）；ZH30 declared 4,380→16、reverse 4,890→17。保留者仍是 original complete snapshot，calls/commands 保留实际记录；这是观察采样减量，不是删除裁判证据或缩减人物。轮询中相同采样键的状态不逐帧保存，不能从报告声称已保存全部历史中间状态。

## 用量与剩余边界

真实 judge 65 calls/65 requests，已知409,310 tokens；verifier 4 calls/4 requests，已知11,468 tokens。已知合计420,778 tokens，另1个已尝试发送但 usage 未知的取消；其他失败0，费用始终 unknown。脚本构造记录的 token 数不当作供应商真实计费，预约 estimate 不当作实测 token。

`requires_human_review` 保留原报告标签；此文件明确是 agent review，不伪称已完成 human review，也不把标签改成用户必须确认的门槛。有限重复、不同冻结时刻、多处同时变化、ZH30 declared 未完成与上述局部措辞错误均限制结论。40e3bdd 第一人称修正、剩余31例和完整自主 NPC/长时行为不在本轮验证范围内。

## 离线复验

在仓库根运行以下命令，只读新原报告与小摘要；不接触旧大 aggregate、不发 API：

```powershell
.venv/Scripts/python -X utf8 -c @'
import hashlib, json
from pathlib import Path
s = json.loads(Path('fixtures/evaluation/live-candidate-summary.json').read_text(encoding='utf-8'))
for item in [s['aggregate'], *s['runs']]:
    p = Path(item['source'])
    h = hashlib.sha256()
    with p.open('rb') as f:
        for b in iter(lambda: f.read(1048576), b''):
            h.update(b)
    assert p.stat().st_size == item['bytes'] and h.hexdigest() == item['sha256']
assert len(s['runs']) == 18
print(s['totals'])
for r in s['runs']:
    print(r['case_id'], r['order'], r['status'], r['final']['m']['value'], r['missing_checkpoints'])
'@
```

本地离线提取脚本位于 ignored `artifacts/runtime/review-analysis/phase6_candidate_summary.py`，可用 `.venv/Scripts/python -X utf8 artifacts/runtime/review-analysis/phase6_candidate_summary.py` 重建摘要并再次核对原文件前后哈希。它仅解析 JSON，不 import 生产模块；语义判断为本次独立 agent 阅读结论，结构断言不声称自动证明语义正确。
