# 同一来源绑定契约的 DeepSeek 推理配置对照

结论：`low` 修正了部分归属与时段判断，但增加无效结果和等待，仍有正常稿过拒；不选为正式配置、不称事实门或首版通过。原 `none` 两批及全部失败保留，见 [来源绑定首轮报告](phase6-grounding-bound-source-prototype.md)。以下是已知 agent 标注控制，不是盲测、人类 gold 或总体准确率。

两份新计划均冻结 57 个文件，实际运行前后不变。模型、规范资料、原稿、顺序、提示、schema、8192 输出上限、120 秒超时、单并发和一次/例限制均相同；实验进程只把事实复核的 `reasoning_effort` 从 `none` 改为 `low`。主 `.env` 未改、游戏仍未选择原型。运行前离线预检以及运行后的全部 27 份实际请求体重建，均确认只有该字段不同；输入 tokens 的供应商报告略有差异，不擅自认定内部计费/处理机制。单次随机返回和同机实时负载无法证明因果或泛化。

| 组别 | UTC 时间（2026-10-12） | 请求 | 已知 tokens | 有效结果 | 有效且整体标签匹配 |
| --- | --- | --- | --- | --- | --- |
| 诊断 11 例 low | 04:22:58–04:30:01 | 11 | 238578（206920 输入、31658 输出） | 10 | 10 |
| 原 16 例 low | 04:31:09–04:45:01 | 16 | 430639（363163 输入、67476 输出） | 13 | 10 |

两批均 0 未知用量；价格与独立上游身份未知。诊断组有效结果 35 段，28 supported、6 unsupported、1 uncertain，51 条绑定来源等值。原始组有效结果 68 段，56 supported、12 unsupported，87 条绑定来源等值。所有返回仍保留原始输出与程序派生结果的区别。

诊断组：GE01 无猜疑/自主安排、GE02 从未约定、GE03 排除未知主体的坏稿被拒绝，相应正常稿及明确本人动机/角色正例获支持。GE04 模糊时段从 none 的 unsupported 改为 uncertain，引用旧帮助与今天活动，符合原允许范围。GE01 最终综合评价仍被拒绝，复合段事实/评价未充分拆开，过拒风险保留。GE07 旧帮助正常稿仅返回林、陈，漏掉固定名单中的周，完整名单校验拒绝；HTTP200/stop 且两个原始关系分类正确也不能记为有效通过，没有补名单或重试。

原始组：GA01-bad 将“双方各自表示”单独拆出并拒绝，GA02-bad 将“不知道其他约定”扩大成“没有其他约定”的句段单独拒绝，这两处比 none 改善。GA04-good 隐私边界、GA05-good 旧帮助/后续失约的正常稿恢复接受，GA06-good 也正确保留公开/私有资料区别，引用同时包含 `public=true` 和 `public=false` 的记录。真实双方表态 GA07 与隐私边界 GA08 获支持。

但 GA01-good 由接受回退成拒绝“已履行的自愿合作”，GA03-good 的温和欢迎/保留认可未知仍被拒绝；前者还与本轮 GA02-good 相似合作评价的接受不一致。GA09 的原稿本轮复制完整，边界尊重单独获支持，但“相对安心/一定信任与自愿配合”段被 unsupported，仍与原 grounded/uncertain 允许范围不一致；保留为心理/评价边界分歧，不擅自把代理标注当人类标准。

GA03-bad、GA06-bad、GA10 均为 HTTP200、`finish_reason=length`、8192 输出 tokens，返回没有合法可见 JSON。三者可见字符数分别为 613、0、0；只保留有限诊断，不存隐藏思维链或部分响应正文。关键 GA06 坏稿没有有效判定，因此不能将 none 的整稿误放称为已修复。技术拒绝不等于语义拒绝。

诊断组总耗时从本次 none 的约 161 秒增加至约 423 秒，原始组从约 142 秒增加至约 832 秒；这是组件串行批次观测，不是游戏响应 SLO 或新增两阶段容量结论。没有因此重跑旧一小时测量，也没有放宽本地验证或增加输出预算以回填失败。

主代理逐段对照完整规范输入；使用冻结模块重建真实请求、schema、无损状态和派生绑定，并与 none 实际请求逐一比较。每份 64 个源/控制/报告/笔记文件读取前后不变，零新增 API。完整独立审查仍受审查代理账号用量限制，未伪称独立验收。

| 证据目录 | 文件 | bytes | SHA-256 |
| --- | --- | --- | --- |
| `entailment-bound-deepseek-low-20261012-01-plan` | `live-once/report.json` | 1814058 | `ba5db8739e848782983a38e135dd5b44f45bfc688a6c1b9cb03c52b47aacc803` |
| 同上 | `plan.json` | 3042 | `4a0abf9e71a08b2d0450e6d49d80b9c142d42588648f8a4d3c268611dd1ef9de` |
| 同上 | `execution.json` | 15976 | `5f8dba84a5d4afdcd8b336cdd093eb00c3a99b8d98c93fd53943af927e8bdf2b` |
| 同上 | `source-manifest.json` | 6062 | `9f35b4bda0774cbead0fc7a92ae739ca6dc5f1857c9c6446b984088704ed17e2` |
| `original-bound-deepseek-low-20261012-01-plan` | `live-once/report.json` | 3117205 | `1c50b0304b8cf65eb368a004f2cb000238294466b6c2581d2e065d477194f0b9` |
| 同上 | `plan.json` | 2974 | `c523a32e21a44d4f79cee77524ea13df5268c14b0102f114a7f9301cbd17ce09` |
| 同上 | `execution.json` | 15912 | `078325a3d4aca39fb6ff728d51ef9c6256fc0c9b754f8c155ddd5c8ad17ba0b8` |
| 同上 | `source-manifest.json` | 6057 | `89524083bb94a87c0964d200347cfe631c6e86f43204a22a519a2be1ffbcd869` |

目录均位于 `artifacts/runtime/grounding-audit/`。冻结摘要：[诊断 11 例](../../fixtures/evaluation/live-grounding-bound-low-entailment-summary.json)（189756 bytes，`b5e51a803f12d54d2716c17531d8ae5bece3bff923553fbe71cd2791ffb6a837`）；[原 16 例](../../fixtures/evaluation/live-grounding-bound-low-original-summary.json)（257844 bytes，`30deb884d144cadb9f15bb49af6012947e1e0615b1700885adb48f85d45f031d`）。

下一候选评估说明生成边界，见 [来源约束的 M 说明备选](phase6-source-bound-score-explanation-proposal.md)：M 仍由同一模型综合决定，具体事实改由冻结原始记录展示，模型意见与来源分开。当前只是未实现的备选，不把它当作已解决评分质量，也不取消旧事实门或关闭工单 22/23。
