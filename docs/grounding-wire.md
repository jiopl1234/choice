# 事实复核的可逆传输 ID

`grounding-wire-v1` 只改变 `goodwill_grounding` 完整冻结输入的传输表示，不截取、摘要或选择材料，不改变 M、审校判定或恢复规则。canonical 输入仍是领域和存档契约。编码先经过完整输入的凭证检查与 2 MB 上限，实际 HTTP 请求体仍须符合原配置的 context 上限；配额按实际完整请求体估计，原单次尝试守卫不变。

`encode_grounding` 复用 `encode_goodwill(canonical_input)` 的独立批次映射，编码 canonical 的类型化 ID、`draft.evidence_ids`、`draft.covered_npc_ids`、旧 `draft_reference_legend` 的值和 `source_reference_index` 的键。名单、记录、所有字段、列表顺序、重复记录的全部索引位置和成员导航均保留；仅既有生成来源前缀随来源 ID 可逆改写。原 `draft.reason`、其他叙述、姓名及旧 legend 的键保持逐字原样，重名人物不合并。

原文中仍出现的 canonical ID 通过 `narrative_reference_bridge` 连接到传输 ID，不替换原文。旧短号必须按旧 legend 的键解释，即使它恰好与新的传输短号同名。旧 legend 的值若不在完整 canonical ID 集内，则使用基于完整外层输入指纹的独立 `.u` 映射，逐字可还原其未知原值；`unresolved_reference_aliases` 明确标为非成员，不能进入证据、评分名单或路径导航。它不会借用外形相同的传输 ID。两个映射与原稿引用映射分别审计，grounding 的传输映射不写入 `ModelResult.output_reference_legend`。

实际传输提示在原语义提示后追加技术协议和传输 schema，原 canonical 语义提示、schema 与领域 validator 不改动。传输 schema 只收窄类型化引用到本批实际记录和评分名单；无记录时只能返回空证据 ID 列表。响应先校验传输 schema 和 wire 树中的路径，再解码类型化 ID 及 `/members/i/relations/<key>` 中的关系键，按 RFC 6901 还原 `/`、`~`，最后通过原 canonical schema 和完整审校 validator。理由、checks.quote、次序与重复值不会修补；漏人、漏段、跨批 ID、仅来源 ID、未知 ID、非法转义、不存在路径、`/canonical_input` 或导航字段前缀仍失败。

持久政策的 `prompt_versions.goodwill_grounding` 使用共享 `wire_prompt(base)`，覆盖原语义提示、codec 版本和静态传输说明；本批 alias 枚举只属于实际请求，不进入政策标签。原 `implementation_digest` 继续覆盖实现文件，旧历史不回填。公开部署副本的 codec 版本改动回归先因 grounding 提示标签未变化而失败，补齐静态口径后验证重开仍须明确接受未来政策，并保留旧人物、事实、M 与历史政策。版本档案、grounding HTTP 与审计相关定向集为 47 passed（15.85 秒），3 个相关 Python 文件 mypy、Ruff check/format 通过。提取共享函数没有改变实际最终提示或请求体：冻结 16 例的原/线输入、提示、schema、完整 body hash 和请求参数逐项相同，零发送核对记录为 `artifacts/runtime/grounding-wire-offline-20261011T165702Z/static-policy-prompt-check.json`，SHA256 `c4522403996a44de65cf2da431ff55eb5ba3dcab3a7e3c80db037a825f7d659b`。

公开回放的 `calls[i].input`、`instructions`、`schema` 保留 canonical 参数。新的 `calls[i].grounding_wire` 单独保存 codec 版本、完整外层 canonical/wire 输入 SHA256、core 传输映射、旧 legend、未解析映射、叙述桥接、实际提示/schema SHA256，以及完整 HTTP 请求对象的紧凑 UTF-8 SHA256。`request_parameters`、`body_key_order`、实际 instructions 与 `encode_grounding(input).wire_json` 可重建该请求对象，不记录 endpoint、headers 或凭证。

审计的 `prepared_representation_not_transport_confirmation` 仅表示本地准备。返回或取消后，`transport_attempted`/`not_sent` 和 `request_attempts` 以实际 `ModelResult.usage.requests` 更新；已发送的 429、取消和未知用量仍留账，context 拒绝或配额等待中的未发送取消不伪记请求。该审计不改变 v8/runner4 的时钟、终端定义或失败保留行为，也不回填旧报告。独立组件工具原有的 canonical 参数和实际捕获 body 仍保留，可用冻结 codec 重建映射；本次没有修改该工具的报告格式。

离线 MockTransport 回归从冻结 17 项中的 7 fail/10 pass 到 17 pass，随后补叙述桥接、未解析引用、完整输入前置检查和独立审计边界。最终 grounding/provider/审计定向集为 108 passed（7.24 秒），现有公开回放与 provider/配额/取消定向集为 121 passed（38.92 秒），评分运行时模块为 92 passed（21.12 秒）；没有运行完整 suite。8 个相关 Python 文件的 mypy、Ruff check/format 与 diff 检查通过。测试只验证无损传输、严校及既有结算机制，不证明 DeepSeek 事实判断改善。

冻结原 16 例的 7 份来源全部精确还原，原语料 SHA256 `ec5345709d581a01057b29c8acce99040c5632d9925eb4a5e5c214f309d1dd98` 前后不变。以相同当前语义提示/schema、low、8192、120 秒和 1500000 字节上限仅本地准备比较，完整 HTTP 紧凑 UTF-8 请求体的变化范围为增加 1697 至减少 28090 字节（约增加 9.07% 至减少 14.73%）；小输入的技术协议和枚举开销可能超过 ID 节省。GA06-bad 请求体从 192044 到 163954 字节，完整外层输入从 169757 到 128781 字节。记录见 ignored `artifacts/runtime/grounding-wire-offline-20261011T165702Z/result.json`，SHA256 `2bc125a277af1fb69fe00dc4a64b04051096b275e614df197a3489a0301cb8c1`。这是当前代码的字节比较，不能当作历史批次的 token、延迟、费用或质量对照；实际请求为 0，没有读取留出结果。

父代理审查上述实现与政策补强后，运行完整自动回归：`python -m pytest -q --junitxml=artifacts/runtime/candidate-grounding-wire-full-20261011.xml`，607 passed（149.62 秒），无失败、错误或跳过；Godot 测试使用本机 4.7.2 控制台引擎。XML 为 96127 字节，SHA256 `5203c220d4306436428f4febbe6addfea87acce887ccf8ce025a14f83f307b2c`。这补充了前述定向测试阶段的结果，未调用真实模型，也未完成语义质量验收。
