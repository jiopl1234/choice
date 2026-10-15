# 2026-10-15 候选集成与独立双轴审查

按用户调整后的顺序，将正确性修复与 M 质量策略分开。候选 `2090c68` 已合入 main，合并提交 `605ac0a880b1caef47eb9925cfa4ea8e7d9d97a0`；固定比较基线为 `a9edd27e9505007e0208b89ebe9985eb0beb4834`。恢复 `.env.example`，保留 main 与候选两侧工单评论。没有修改 `.env`，没有切换默认 `grounded_text`。`6e897ae` 的 review-8 身份提示仅位于显式 `source_reviewed` 路径，不影响默认裁判。

本次候选至 main 的完整差异是唯一独立双轴审查对象。候选内部提交由主代理签收，不再逐提交积压独立审查。两个独立只读子代理分别使用 gpt-6.1-sol xhigh（Standards）与 max（Spec）；没有发起真实 API、实验、修改文件或重复全套测试。图覆盖元数据变化的文件均以当前源码补充核实。

## Standards 原始发现

**[P2] Documented compatibility breach — duplicate reviews invalidate full game snapshots.** `game/scripts/score_explanation.gd:93` 要求每个评价位置有独立复核，但后端按维度、方向、成员集合与来源去重。现有 `test_identical_evidence_is_reviewed_once_before_the_original_m_is_adopted` 已要求保留四项评价而只存三条复核，Godot 却请求不存在的 `a03-positive.s0` 并拒绝整个全信息快照。显示函数同样重复此假设。应复用相同不可变声明的复核，保留原始评价及一次真实复核，不额外重采样。

未发现其他可执行的 Standards 问题；历史 fixture 仅为上下文，不证明模型质量。

## Spec 原始发现

**[P2] Deduplicated reviews invalidate Godot full snapshots.** 规格 US17 要求看到当前有效 M、变化理由与待评估提示。后端接受重复评价共享复核，但客户端按每个评价索引要求单独结果并要求 NPC 列表顺序一致，导致合法结果被整个快照解析拒绝。需要按相同语义成员集合、来源、维度和方向复用已有结果。

**[P2] Interrupted quality runs can receive a complete zero-cost estimate.** 已发送请求的真实回放若在最终暂停等步骤异常，外层失败记录没有 `calls`，费用聚合把缺失账目当成空列表，得到完整零值或偏低总额。应保留部分记录或明确将账目缺失的聚合标为不完整，遵守“未知不等于零”。

未发现额外未授权变更或其他集成特有的规格缺失。独立人工金标、M 锚定决策、模型质量、自主玩法与新的容量验收仍待完成。

## 主代理修复与验证

两项发现合并为两个修复：Godot 验证与显示共用相同的复核身份解析，成员顺序不改变身份；仍验证来源、维度、正负方向、支持状态及全部复核项，兼容历史独立重复复核。费用计算新增缺账目数量，缺失时仅显示已知部分，总额为空；历史报告估算入口采用同样规则。

先增加回归，两项均按审查描述失败：中断费用为 `estimated`，重复评价导致 Godot 来源页空白且后续会话动作超时。修复后定向 20 passed，覆盖同顺序、反序、轮转三个真实 Godot 客户端场景，保留每个评价显示且实际复核请求仍为三次。

合并后、修复前全套 842 passed；修复后全套 **846 passed（190.86 秒）**，报告为 `artifacts/runtime/integration-20261015/full-after-review.xml`。Mypy 57 个源文件通过，Ruff 检查与 140 文件格式检查通过。真实客户端覆盖使用本机 Godot 4.7.2，但 AI 响应均为固定测试数据。以上为程序集成验收，不是 M 质量认可。新的 DeepSeek 校准实验保持暂停，等待独立人工标签、预注册阈值与评分 ADR 决策。
