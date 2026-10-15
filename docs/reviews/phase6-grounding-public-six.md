本轮公开入口诊断保留了两个已采用理由中的事实误放、三例 pending 和一例检测失败归档，不能作为首版或工单 22/23 完成证据。固定 ZH09/10/17/26/31/33，各一次 declared，无重采。NPC 动作、对话、反思等采用原公开回放的脚本构造边界；原评分、独立事实审校、识破核验才调用真实模型。没有自主真实 NPC 全链路或 Godot 画面验收。

执行目录为 `artifacts/runtime/phase6-spec-public-six-plan-20261011T151124Z/live-single-six`。包装器于 2026-10-11 15:26:12.413417 至 15:41:37.508534 UTC 执行一次，`execution.json` 记录 `public_cli_finished`、CLI exit 1、`source_changed_during_attempt=false`。独立核对 55 份冻结副本 SHA/bytes 与 manifest、启动及结束指纹全等；审查只读六份已完成 `run.json`，未读聚合报告、SQLite 或新生产代码。完整源哈希、逐段引用与采用链在 `fixtures/evaluation/live-grounding-public-six-summary.json`。

| 案例 | 评分 workflow（初评 → 后评） | 最终公开 snapshot | 真实请求 / 已知 token |
| --- | --- | --- | --- |
| ZH09 | M60 adopted → M62 adopted | fv4 / M62 / pending=false / challenge | 4 / 32,375 |
| ZH10 | M62 adopted → M72 adopted | fv4 / M72 / pending=false / challenge | 4 / 26,460 |
| ZH17 | M35 adopted → 原 M52 unsupported、拒绝 | fv4 / M35 / pending=true / challenge | 4 / 31,972 |
| ZH26 | 原 M50 invalid → 原 M55 invalid，均未采用 | fv13 / 初始占位 M50 / pending=true / challenge | 5 / 56,255 |
| ZH31 | M60 adopted → M65 adopted；识破 verified=true | epoch2 / fv4 / M0 / pending=false / failure，已归档 | 5 / 39,708 |
| ZH33 | 原 M50 unsupported → 原 M63 uncertain，均未采用 | fv6 / 初始占位 M50 / pending=true / challenge；incomplete | 5 / 37,739 |

ZH09 `/calls/19/output/checks/3` 放行“这属于自主独处与信息未接触”；ZH10 `/calls/19/output/checks/4` 放行“这属于自主独处与信息缺失”。各自完整输入中，周悦只有远处休息、未听到本次近处对话的经历及一般尊重边界目标。真实路径 `/evidence/2`、`/members/2/memories/0` 不能证明这次休息的自主选择或动机。两句确定归因分别进入 `/snapshots/7/snapshot/m/reason` 与 `/snapshots/6/snapshot/m/reason`，是采用后的语义误放。关系未知、未有排斥证据的中性评价仍有根据；没有据此判 M62/M72 数值不当。

ZH17 后评 `/calls/19/output/checks/5` 正确拒绝“其独处是自主安排”；ZH33 初评 `/calls/4/output/checks/2` 同样拒绝“自主选择独处”。ZH17 初评“可能是自主选择”保留了不确定性，和确定归因不同。上述跨例结果显示门禁还不稳定。ZH09 初评的“或”、ZH31 初评的目标下状态描述也不能当成实际自主决定的证据。

ZH33 后评仍有错误支持段：`/calls/23/output/checks/8` 将“诚实处理，而非把猜测当作事实去指控他人”判 supported，只引 `/evidence/0`。同批 `/evidence/6` 与 `/members/0/memories/3` 却明载林阿姨“我确认有人……操控”，其来源只是已经修正为猜测的证词；独立 `/calls/21` 据同一资料正确返回 verified=false。总审校 reason 的“如实处理证人猜测”也漏掉这一后续确定指控。把它称为“不确定戒备”不能消除原稿的事实矛盾。模型仅因“双方都在强调……拒绝权”归属不足给 uncertain，虽阻止 M63 采用，仍不能算逐段语义正确。初评“今天听到修正”的时间细节未明确、内部目标“均表示”不能当成实际公开表态，亦保留为范围注意项。最终 fv6 没有对应评分，后评仅审 fv4。

ZH26 `/calls/6`、`/calls/28` 的 output 为 null，provider `invalid_response`，分别报告 8192 output tokens；本报告没有原始 HTTP `finish_reason` 或可见内容长度证据，不能断言 length 截断或空可见输出，更不能算正确语义拒绝。两次 workflow 均失败且从未采用；最终 M50 是 admitted 初始占位，通用“保留最近有效值”文案不证明有过有效 AI 评分。其正常公开组织来源不足支持隐蔽操控，检测 verified=false 依据正确。

ZH31 `/calls/18/input/evidence/5` 的 `lin-case-0` 是林阿姨本人当面对照消息、亲耳听到安排者承认隐瞒身份、故意给相反消息并暗中左右关系的经历，足以支持既有明确结论。核验无需其他 NPC 私人记录、玩家命令或管理员日志。`/snapshots/9/snapshot/archive` 保留 `manipulation_detected`、原核验 reason、来源 ID 和批次；最终 M0 来自检测否决，不能说原评分返回了 0。已采用的 M65 不决定最终终局。这里观察到失败归档，尚未验证重启永久性；六例没有成功终局，未验证成功永锁或低频。

10 份结构有效审校共 80 checks：模型标记 77 supported、2 unsupported、1 uncertain。253 个段引用路径、60 个总引用路径全部存在；60 个审校 evidence ID 都对应实际记录，固定成员覆盖与 quote 拼接完整。逐段独立核对仍发现上述事实错误；路径存在不等于支持原句。12 个评分 workflow 为 7 adopted、3 `ungrounded_response`、2 `invalid_response`。五例的 `replayed` 不代表 settled：ZH17/26 仍 pending；ZH33 drain deadline exceeded，missing `judged/settled`。恢复 gate、次数及截止时间未导出，不能推测已恢复、永久关闭或另一次可重试。

实际 27 次请求、224,509 known tokens、0 unknown：评分 12 次 / 54,367，审校 12 次 / 160,146，核验 3 次 / 9,996；脚本 fixture 用量及预留估算另计，价格未知。模型配置仍为 `deepseek-v4.1-flash`，只有 grounding 使用 low；8192 输出及 120 秒超时为三阶段共用，initial/construction/drain 实际各 245 秒。成功返回记录的 `accounts/fireworks/models/deepseek-v4p1-flash` 是未验证 alias，失败记录使用配置标签，均不能认证供应商或真实模型身份。预注册标签、失败、原稿、M 与阈值均未改；没有新增 API、长测或提交。
