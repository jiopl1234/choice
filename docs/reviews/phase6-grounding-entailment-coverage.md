# 原稿覆盖导航的首轮实测

候选 `70173cf` 未通过质量验收。关键坏稿本轮覆盖完整并正确拒绝两处心理/自主安排推断，但两个范围控制出现语义回退，另一个正例因无效路径没有结果。保持 DeepSeek，主 `.env` 未改，候选未集成；工单 22/23 开放。

固定同一份 11 例及原始标签、全部 canonical 输入与原稿。wire-v2 新增逐字无损的覆盖清单，审计增加有限校验标记。DeepSeek `none`/8192/T120、并发 1、逐例一次，无重试。2026-10-12 02:38:48 至 02:41:09 UTC，11 请求，226464 已报告 tokens（输入 217164、输出 9300），0 未知用量。价格与独立上游模型身份仍未知。

10 份本地有效结果，8 份整体标签匹配；1 份技术无结果。有效结果含 60 个 check：49 supported、8 unsupported、3 uncertain。不得把剩余一份当作正确拒绝，也不能以关键坏稿被拒绝抵消正例退步。

| 样本 | 观察 |
| --- | --- |
| GE01 实际坏稿 | 374 字符全部覆盖，原来漏掉的末尾 61 字符本轮保留。checks[3] 无猜疑、checks[14] 自主安排均正确 unsupported。checks[21] 仍有“未记载长期积累”向“缺乏积累”的范围风险；checks[22] 对评分档位结论判 uncertain，存在越过纯事实核对职责的疑问。 |
| GE01 正确改写 | HTTP 200/stop、JSON 与静态 schema 通过，适配器返回 invalid_response。新诊断确认全文/名单完整、ID 合法、引用去重、总体结论一致，但 paths_resolve=false。可见响应原文未留存，不能指出具体哪个路径，也不能判定其语义结论。 |
| GE02 / GE03 四例 | 有效区分“没有记录其他约定”与“从未有过其他约定”，保留私有推断、未知主体与不可排除特定人物的区别。 |
| GE04 明确当前范围 | 错误 uncertain：原句只说今天材料没有新增帮助完成的记载，复核却当成对现实中是否发生帮助的确定否定。首项 basis 还把打气筒内容写进韩松记忆；实际该引用属于姚静，韩松记忆是柳真占桌及韩松帮姚静收桌。 |
| GE04 模糊范围 | 错误 unsupported，超出冻结的 grounded/uncertain 允许标签。把“前述其中一个时段”固定为旧收桌记忆，又将“材料没有记载”当作断言事情没发生。未重标样本。 |
| GE05 / GE06 / GE07 | 本人当次动机、还书/接收/道谢/旁观的主体方向、旧的已完成帮助均保持有效支持。 |

以上由主代理阅读全部有效 checks/basis/reason 并复核决定性来源；完整独立语义审查仍因审查代理账号用量限制待补。以冻结模块离线重建 11 份实际请求体和 schema，检查无损还原、覆盖清单逐字拼接、55 个源文件执行前后散列一致；60 个核验文件读取前后不变，零 API。没有读取或推断隐藏推理文本。

证据目录：`artifacts/runtime/grounding-audit/entailment-coverage-deepseek-none-20261011-01-plan/`。

| 文件 | bytes | SHA-256 |
| --- | --- | --- |
| `live-once/report.json` | 1896117 | `8d39a6bf86886cdd86b55221ea5eb094f57e6f9933145d0736938e05cafc5ba4` |
| `plan.json` | 9343 | `d5e27baf2b2c406d30b24ab9f949d16ea08adccb958fdf037e42d6dcf946ab99` |
| `execution.json` | 15415 | `85499264075314402f4cc57e9de871fc457dbc0f47304e107f87132cb24e8dfc` |
| `source-manifest.json` | 5851 | `ef2799c3f86cb6ef509deaf120b444e385109619e0fb43ac840b74c69af58403` |

仓库摘要：[live-grounding-entailment-coverage-summary.json](../../fixtures/evaluation/live-grounding-entailment-coverage-summary.json)，177205 bytes，SHA-256 `9554d0cb16c4a744a49add3ec57c13aaa7308cceeccc18bce4458cde2e97da38`。

下一步先将导航的切分粒度从逗号级收粗，减少范围限定与后续断言分离的提示影响。这是待验证假设，不把单次回退归因确定化。全文上下文、原严格校验和全部失败记录保留；尚不扩大为公开游戏或容量通过。

## 第二轮：仅取消逗号切分

候选 `55142b0` 的同 11 例已完成，2026-10-12 02:49:40 至 02:51:54 UTC。仅导航的分隔表达式移除中英文逗号，保留此前全部参数、原稿、来源、核心提示、schema 与严校。11 请求、224363 已知 tokens（217128 输入、7235 输出）、0 未知，11 份本地有效、9 整体标签匹配；37 项中 28 supported、6 unsupported、3 uncertain。

GE01 坏稿全文完整，包含“无猜疑”和“自主安排”的 checks[2]/[6] 以正确缺证理由拒绝，但合并了多项可独立判断的断言；最后一项仍混合旧交往缺证与评分评价。GE01 正确改写这次得到合法 grounded，原失败记录保留。GE04 明确当前范围恢复 grounded；模糊范围的 uncertain 虽属于原允许标签，其依据仍错误声称原稿把“未记录”推为“未发生”，不能将标签匹配算成正确原因。

新的明确误拦是 GE02 正确“未说明另有约定”和 GE03 正确“不能确认或排除未知主体”，均被判 uncertain。原稿如实描述资料边界，复核却把资料内容本身未知误作原稿断言不确定。GE04 依据里仍混写 e44（季然到达）与梅舒行动。此次未显示无效路径不证明路径稳定性已经解决；也不把各轮分歧单独归因于标点。

主代理读完全部 37 项、依据与总理由，按冻结模块重建全部请求体、完整输入及导航等值，55 份源文件执行前后不变，60 份核验文件读取前后不变；零新增 API，独立复核仍待补齐。

目录：`artifacts/runtime/grounding-audit/entailment-coverage-deepseek-none-20261011-02-plan/`。

| 文件 | bytes | SHA-256 |
| --- | --- | --- |
| `live-once/report.json` | 1882217 | `cac80d6083121257c05082e8f05a91718c9584c7356524a2b4fccfd5df9e5d48` |
| `plan.json` | 9325 | `637a36b1b9861b2d53d10c4047af4e19c3fc2514e10659b6a3c61abefaeea92e` |
| `execution.json` | 15409 | `a19bf711e9089eb305d9edb95e124eccd46ac0486e1cedbf487445f496d2314f` |
| `source-manifest.json` | 5848 | `7912946ad1decc711cbf5df2d5c001025f7a1f533930a301dd13e8aa2760ba62` |

摘要：[live-grounding-entailment-coarse-summary.json](../../fixtures/evaluation/live-grounding-entailment-coarse-summary.json)，163177 bytes，SHA-256 `ef29f505598efb72ad5fc9bc090d8394cb3c0455f8edc1476ec73509b67dffd9`。
