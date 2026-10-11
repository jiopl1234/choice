# Phase 6b：完整裁判输入的可逆编码审查

2026-10-11。固定 `git diff 33dbb0b...9735bb5`，独立 gpt-6.1-sol xhigh 代理分别按 code-review 的 Standards 与 Spec 轴审查。原实现的140项定向回归不替代独立审查或真实质量判断。Tier 2 图覆盖均报告 metadata_changed，结论由固定提交源码和无网边界反例确认。

## Standards

一项明确标准违规，P2：`judge_wire._map_state` 假定成员 relations 是对象；完整顶层形状且JSON合法的 `relations=[]` 可穿过入口，在 `.items()` 抛出 AttributeError。直接 `LLMProvider.complete` 未返回结构化失败，违反 `docs/runtime-contract.md` 中异常应结构化返回会话层的要求。HTTP次数为0；生产Judge另外接住异常，因此没有证明分数污染。

一项启发式建议，P3 possible Duplicated Code：适配器和回放审计各自重复 goodwill 角色加批次形状的判定，未来修改可能使传输和审计声明分离。此项是维护建议，不是当前行为缺陷。

## Spec

一项P2：回放审计在记录调用之前先执行编码。700条、每条3000字符的合法完整材料超过canonical上限时，编码ValueError使包装层丢失调用记录；直接适配器本应返回 context_limit/requests0，经包装却变成 provider_error/calls0。违反US59及真实评价保存技术失败的条款。未发现其他本片遗漏或scope creep；未发现固定M、材料截断、认知泄漏或旧档案重评。

## 修复与复核

`6bcbf8d` 在编码前验证所遍历容器，畸形关系返回 invalid_request 且不发送；回放先登记canonical调用，审计不能重建时标记 unavailable，再保留适配器真实 typed 失败与 not_sent，不能虚构wire。传输和报告共用 `uses_goodwill_wire`。

两项反例分别在旧实现复现，修复后相关provider/evaluation/judging回归119 passed / 28.16秒，5文件mypy、Ruff及格式通过。主代理独立复验三条边界3 passed / 0.67秒（`artifacts/runtime/wire-review-fix-root.xml`），并逐段核对修复diff。两轴发现均已处理；未来超限仍是可观察的技术失败，不能据边界回归宣称真实模型质量或长时容量通过。
