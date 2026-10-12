# 行为归属提示与推理开销对照

两轮均不足以验收。保留配置中的 `deepseek-v4.1-flash`，未改主目录 `.env`，未把 `none` 选为正式配置，未写历史 M。工单 22、23 继续开放。

本报告由主代理复核。独立审查代理因账户用量限制未能完成后续审查；此处不替代独立验收。沿用同一份 11 例已知材料及原标注，它们不是人工金标准，也不是新的留出样本。

## 固定条件与结果

共同代码：`3a5331c92c7ec464bafe903dc06e4e26172435c3`。在必填逐项 `basis` 的基础上，仅增加“动作执行者不等于决定或安排者”的一般原则与值班例子。全部 canonical 输入、原稿、原有引用映射与顺序保留。两轮均逐例请求一次，最大输出 8192，超时 120 秒，并发 1，无重试。

| 项目 | agency / low | 相同代码 / none |
| --- | --- | --- |
| UTC 开始 | 2026-10-12 02:08:54 | 2026-10-12 02:21:12 |
| UTC 结束 | 2026-10-12 02:18:58 | 2026-10-12 02:23:17 |
| 实际请求 | 11 | 11 |
| 本地有效结果 | 9 | 9 |
| 技术无结果 | 2 次超时 | 2 次 invalid_response |
| 已报告 tokens | 178613 | 222662 |
| 用量未知请求 | 2 | 0 |
| 有效结果中整稿标签匹配 | 9 | 9 |
| 有效逐项结果 | 31：29 supported、2 unsupported | 24：22 supported、2 unsupported |

`low` 的已知 tokens 不含两个超时请求，不能直接当作它的全部用量。接口费用与独立核实的上游模型身份仍未知。返回结果显示供应方别名 `accounts/fireworks/models/deepseek-v4p1-flash`。本次耗时差异是单轮观察，不构成因果或总体性能结论。

## 未解决的问题

1. `low` 的 `GE01-actual-bad` 在 120.047 秒超时，`GE04-ambiguous-scope-boundary` 在 120.031 秒超时。不能把超时算成正确拒绝，关键“无猜疑 / 自主安排”错误在本轮没有有效语义结论。
2. `low` 的 `GE04-explicit-current-scope.checks[2].basis` 把 `e40` 描述成今天仅有走动、到场与等候的记录。实际 wire `e40` 是旧的已完成收桌帮助，随后才有对方失约；对应有类型路径引用的是 `e41/e46/e47`。原稿与顶层结论仍保留旧帮助，但这句依据说明的短号内容错位，不能声称每项依据均准确。
3. `none` 的 `GE01-actual-bad` 在供应方解析层返回了 `unsupported`，并识别“独处是自己的安排”缺乏依据。然而 12 个 quote 漏掉原稿最后 61 个字符，本地事实门正确拒绝整份结果。不能把这一供应方结论计入有效拒绝。它还把“没有互相猜疑”与行动合为一项并标 uncertain，仍未遵循拆分及确定无据断言的分类要求。
4. `none` 的 `GE01-faithful-control` 返回 HTTP 200 / stop，JSON 及静态 schema 有效，适配器却判为 invalid_response。旧审计没有保留可见响应原文，无法追认具体哪一个引用或解码条件失败；不把它称为语义误拦，也不伪造缺失诊断。
5. `none` 的 `GE04-explicit-current-scope.checks[1].basis` 将 `e41/e44/e45` 合写为梅舒的行动，其中 `e44` 实为季然到达。保留此依据归属混写问题。其边界例的 grounded 属预先允许的结果，不据此重标边界或宣布无歧义。

两轮中的其余已返回正例仍保留亲历动机、旧的已完成帮助、正确行动者与未知主体等区别；这些局部结果不等于全面稳健性，更不证明公开游戏中 M 的质量。

## 证据与复核范围

主代理读完两轮全部有效 checks/basis/reason，并检查了 `none` 中被最终校验拒绝的 12 项供应方结果。以每轮冻结模块离线重建全部 11 个完整请求体、schema、提示与无损还原，核对原 corpus 和执行前后 55 份源文件哈希；每轮核验的 60 个文件在读取前后不变。该复核不调用 API。

完整记录目录均位于 `artifacts/runtime/grounding-audit/`：

| 证据 | SHA-256 |
| --- | --- |
| `entailment-basis-deepseek-low-20261011-02-plan/live-once/report.json`（1851061 bytes） | `7b0e2be60bc078b19f43077c7910694d88d61679c9629aad540c6ba89fc16e21` |
| 上述 `execution.json` | `6c4a3cdec36c0e1ed83f607dea15f68903954fabd2fdad00de277086ef7f1be4` |
| 上述 `plan.json` | `63bc99dee63fe1209c7401561bbd48c47f3f9c00ea683306c1022c55318fc6d4` |
| 上述 `source-manifest.json` | `227037453b112a332df8b9f87b1985c2c279aadde702e56e3f40cd0425f0b290` |
| `entailment-basis-deepseek-none-20261011-01-plan/live-once/report.json`（1856429 bytes） | `9e4e017085381984954d53d01759593a628fbf8117763ab73b283431e319b75a` |
| 上述 `execution.json` | `9fd9837af9d41d9df0c371bfbdd772df640d4351b9749a43cb2fc09724d2660d` |
| 上述 `plan.json` | `e77168cb863a0118e3779f5891fc30d8b6c6345943b612d3dc1331c7532b67ad` |
| 上述 `source-manifest.json` | `240d463624a9477bb16fcfea824ce62f0054c7717dc8d90e5e217b0be41eee0b` |

可随仓库复查的摘要为 [agency](../../fixtures/evaluation/live-grounding-entailment-agency-summary.json)（109259 bytes，`1fd5a8c07936fc0d75e9b63407f1cff03b984d963ca330e868d4a99bfcf2b328`）与 [none](../../fixtures/evaluation/live-grounding-entailment-effort-none-summary.json)（146666 bytes，`9df543533a13313afa0ae46515062a5951ee0dd70dc96c9b325f49495a9e3c97`）。未查看或推断隐藏推理文本，只保留字符数。

## 后续修复

审计工具增加有限的布尔/计数诊断：原稿覆盖、成员覆盖、ID 资格、引用去重、路径解析与逐项/总体结论一致性。它不补全文本、不改变校验结果、不保存原始响应或隐藏推理。观察失败只记 unavailable，不能覆盖供应方结果或用量。

新增 7 种 HTTP 替身情形覆盖有效结果、漏段、错误 ID、缺少成员、越界路径、结论不一致和重复路径；连同原审计测试共 33 项通过。它们验证机制，不验证 DeepSeek 语义质量。原有 611 项全量测试与 agency 提示后的 51 项定向测试仍是各自当时版本的记录；没有用这些测试代替本轮真实错误。

下一步应解决原稿覆盖与引用定位问题，再重测公开游戏路径。原 16 例、公开六例、新双阶段一小时容量和 Godot 实机验收仍未补齐；不能据此关闭工单。
