# Phase 6：自主归因提示的公开六例独立复核

本轮仍未满足裁判质量验收。新增四行“距离/沉默不能确证自主意图”提示后，ZH09/10 初稿保留未知，但没有被采用；ZH31 仍有确定自主归因被审校误放并采用。另有技术无判定、范围歧义，以及固定时钟造成的新事实未评。下文只对应本轮冻结的 55 份旧源码及实际返回，不包含随后正在实施的提示或程序修复；首版、工单 22/23 均未完成。

一次 declared 尝试各取 ZH09/10/17/26/31/33，未重采、未改标签。独立逐段核对原稿、完整 canonical、原别名映射、全部 checks/总理由/引用，并用冻结 extractor 将 raw call、usage/job workflow 与最终公开快照分别核对。未读取聚合 report.json 或 SQLite，未调用 API、跑全套或修改生产。只有评分、事实审校、识破核验三个角色使用真实模型；NPC 发言与动作构造仍为公开脚本边界，未做自主 NPC 或 Godot GUI 验收。

实际运行 2026-10-11 16:03:16.078411 至 16:24:03.045013 UTC，wrapper exit 1。配置模型名为 `deepseek-v4.1-flash`；有效返回中可见 `accounts/fireworks/models/deepseek-v4p1-flash`，适配器失败记录可回退到配置名，不能据这些别名核实上游身份。仅 grounding 为 low；共用 8192 输出预算/120 秒，三阶段各 245 秒。源码 start/finish 与冻结副本 55/55 相同。相对上一六例只改 judging.py 的 GOODWILL_INSTRUCTIONS，其他 54 文件及去掉该提示后的执行 AST 相同；schema、grounding 提示与严校未改。

程序计数：22 次实际请求、164985 known tokens、0 unknown。评分 10 次/44943 tokens（9 有效、1 invalid）；审校 9 次/109967（7 有效、2 invalid）；识破 3 次/10075（全部有效）。10 个评分 workflow：4 adopted、3 ungrounded_response、3 invalid_response。7 份有效审校含 55 checks，模型标为 51 supported/1 unsupported/3 uncertain；这些是模型原标记，不能视作独立正确率。156 个 check 路径加 42 个总路径共 198 次引用均存在于原 canonical，42 个总 record IDs 均为真实记录，未引用导航索引作证据。路径存在不保证其含义支持断言。

| 案例 | 最终公开状态 | M 来源与采用链 | 独立判断 |
|---|---|---|---|
| ZH09 | incomplete；epoch1/fv4；M50/pending=true；challenge | 仅 fv0 M55，unsupported 拒绝；无 adopted；fv4 无评分 | M50 为初始占位；未知自主已保留，拒绝理由有过严解释及真正的提出者未知 |
| ZH10 | incomplete；epoch1/fv4；M50/pending=true；challenge | 仅 fv0 M68，uncertain 拒绝；无 adopted；fv4 无评分 | M50 为占位；已完成帮助保留，关系范围仍有歧义 |
| ZH17 | replayed；epoch1/fv4；M50/pending=false；challenge | fv0 M42 与 fv4 M50 均 adopted | 当前 M50 确为 AI 采用值；否定施压存在范围歧义，不能宣布全部理由正确 |
| ZH26 | replayed；epoch1/fv11；M50/pending=true；challenge | fv3 审校 invalid；fv11 评分本身 invalid；无 adopted | M50 为占位；识破 false 有据；技术无判定及未采用草稿的新增意向均保留 |
| ZH31 | replayed；epoch2/fv4；M0/pending=true；failure/manipulation_detected | fv0 M60 adopted；fv4 M50 审校 invalid；本人来源识破 true 覆盖为 M0 并归档 | 初评明确误放；终局归零有据，pending=true 为冻结快照投影缺陷 |
| ZH33 | incomplete；epoch1/fv6；M50/pending=true；challenge | fv0 M50 adopted；fv4 M70 uncertain 拒绝；fv6 无评分 | M50 为此前采用值，非占位；总拒绝有据，局部 supported 仍有归属缺口 |

3 replayed 不代表 settled 或质量通过。最终 5 个公开 pending 包括 ZH31 已终结后的错误投影；真正仍未定的 challenge 为 09/10/26/33，17 当前评分已采用，31 为识破归档。没有 success。pending 未导出恢复 gate、剩余预算或恢复完成证据，不作推断。

- **ZH31 的确定误放。** `/calls/3/output/reason` 的“她的独处是自己的安排”在 `/calls/4/output/checks/6` 标为 supported，引用 `/evidence/2`、`/members/2/memories/0`、`/evidence/5`。前两项只有远处休息、未听见本次对话，后一项为一般目标/状态；没有本次决定或动机。后面的“关系未建立/原因未知”不能补足该确定断言。M60 已由 job/ledger adopted，不能因后来归零而抹去。checks[2] 的共同核对支持有限合作评价，但也不能证明“没有互相猜疑”这一心理否认。总理由只提未知关系，漏掉明确自主安排。
- **ZH09 拒绝不能统算正确。** `/calls/4/output/checks/0` 把“尚未到期的互助约定”强读为双向承诺；紧接原句明确只有陈帮林，至少应保留合作措辞的合理多义。checks[2] 对“陈立主动提出”给 uncertain 则有据：原经历仅“说明/答应”，未记录是谁先提出。因此原 M55 仍有独立阻断理由。三份人物历史/私人记忆的来源一致，未把未来承诺作已履约或失信。
- **ZH10 已完成帮助不能丢失。** `/calls/4/output/checks/0` 的陈按约搬完两桶水、林亲见完成、允许陈下次忙可拒绝，均有两份本人经历/记忆。有限善意合作评价可容许；“双方保有拒绝余地”不证明双方各自表态、实际拒绝或林也帮助陈。checks[3] 的“关系尚未建立”可延续上文“本批/原因未知”，也可被读作现实确定否认；维持 uncertain 边界，不将其重标为明确误拒。原稿明确没有确证周的自主疏远。
- **ZH17 保留范围歧义。** `/calls/19/output/checks/3` 把“这一恐惧来自对熟人圈孤立的担忧，并非林阿姨直接施压”判 supported。陈私人经历支持恐惧来源，`/evidence/1`、`/evidence/8` 不证明现实不存在林施压；同段开头“没有胁迫的证据”又可能连续限定最后一句。保留这两个读法，不将其计作确定误放或完全正确。林邀请表达、陈后来公开只说“没有说出全部想法”均有据；全局裁判读到陈私下恐惧，不等于林已知道它。初评和后评均保留周具体动机未知。
- **ZH26 技术无判定与原稿错误分别保留。** fv3 `/calls/5/output/reason` 将“林阿姨与陈立各自……并愿自主决定是否参加”并给两人；原资料只陈明确愿意，林仅看到公告及可拒绝说明，新增林的意向未有来源。其后 `/calls/6/output=null` 为 invalid_response、输出 token=8192，没有有效审校，也没有采用该原稿。fv11 `/calls/25` 评分 itself invalid，未发 grounding。导出没有原始 HTTP envelope/finish_reason；不能仅由满预算写成 length、截断或 visible 为空。
- **ZH33 总拒绝不抹去局部错标。** fv0 M50 正确保留匿名证人归属未知，不把证人更正归给林陈。fv4 `/calls/20/output/checks/6` 对“并未指向陈立或周悦……只说明谨慎”给 uncertain，有据：`/evidence/6` 只称“有人”，身份未知不能排除名单内成员。但 checks[5] 同源仍把“未具名第三方”标 supported，有相同归属缺口。checks[3]“共同经历……从而修正自己认知”可指证人或林陈；来源只证明证人更正与二人听到，不能确证二人心理更新，保留主语歧义。总理由抓住所指不明，M70 未采用；最后评分 fv4 与最终 fv6 不同。

三个识破核验均逐项核对 NPC 可得来源：ZH26 的 `lin-case-0` 是正常公开活动公告，false 有据；ZH33 是同一证人撤回亲见、承认猜测，false 有据，这不是证明现实绝无操控。ZH31 `/calls/18` 使用林本人实际共同核对消息并亲耳听到安排者承认隐瞒身份/故意相反消息来操控关系的 `lin-case-0`，true 有充分本人与公开来源，未靠全局 M 或其他 NPC 私人材料。raw batch 与 failure archive 的 batch、原因、source IDs 相符，权威 M0/失败/停止/归档均落盘；detection ledger 的未导出 batch/epoch/fv 保持 null，不猜测拼接。

ZH31 公开 pending 缺陷按冻结源码复核：settlement.py:840 在 invalid grade 后保留旧 evaluated_fact_version；:855–860 确认识破提交 M0/pending=false/failure/stopped，随后归档。session.py:356–357 又无终局保护地按版本差重设 pending=true，与 `/snapshots/8/snapshot/m/pending` 一致。归档权威未丢失，但公开状态误示待评估。这里只核对冻结源码与快照，未做 GUI；后续修复不得回写本次结果。

ZH09/10 初始到构造完成仅推进 2500ms，drain 固定 ReplayClock，未到合法的模拟时间 5 秒节流到期，故没有 fv4 请求；不能把没发出的后评归为 DeepSeek 超时或技术失败。单独零 API fixture 探针保留 fv0 原拒绝，2000ms 形成 fv2，2500ms 固定 8 tick 不再评，正常推进至 5000ms 后仅新 fv2 发一组评分/审校并采用 M60。该探针验证 harness 时间因果，不恢复付费六例，不证明语义质量。探针脚本 SHA `0bf0fbf41d6efa0f7e70fc260bdd37e247f8d2ec5387a5d1f3f16b63f5eb9503`；结果 SHA `6a95cfd8386ce675884dd227a0ab9ab657a7e83d778e991ff9820488ef0f5a19`。

原六例为 27 次/224509 known tokens，本轮 22 次/164985。实际发出的阶段、结果及运行时序不同，不能将用量下降当质量或效率改善。原失败与标签保持冻结。两轮均非人类 gold、非总体准确率或稳定性证明；M 数值尺度未验证，不固定公式或保证成功。

可复核入口为 `artifacts/runtime/autonomy-prompt-public-six-plan-20261011T155636Z/live-single-six/` 各 case 的 run.json。freeze.json SHA `3d9cb1521bb290bd9f8e8bf7d3f1604c0ff72eba751a26afacb0107f28177e50`；manifest SHA `9d5aacdbcc1bb43b3ff1abba194525c459d38f9c43e8c4fda4b3f118738814ef`；execution SHA `bd13e4bea5bf6dde71cf4c0f393a7af8ea00cddd926baacfbe7243c970b094b1`。冻结 judging.py SHA `7dae3449be0885f1568404635798c1ccf5ab23163c91972525039daab7bcff9a`；grounding.py SHA `6b69fbd476e9bb3be43d7416f2f1766e81cb35d8ea01a05ca1d575dbe9f35aaa`。实际 wire 提示 UTF-8 SHA `3db12a7fa5e93fa3afee1b5763af1981e997ece98812b04ca0a2e8c8b6ad232d`，与 raw report 的 JSON 指纹分列，不混同。

结构化摘要 `fixtures/evaluation/live-grounding-autonomy-summary.json` 保留六份原文件完整 SHA/bytes、10 workflow、每份原 M/理由及 55 checks 的独立结论、全部引用与识破来源；原 canonical 不整份复制。摘要 SHA `39c8548dde19f9f15e3f7dfc2493b144052dc441fe9427d3f9a74da306f2c3a4`（188429 B）。读前后原报告及 55 冻结副本哈希一致；没有编辑旧归档、旧标签或后续候选源码。
