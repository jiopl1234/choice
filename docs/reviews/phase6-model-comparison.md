# Phase 6：临时模型对照的中断结果

这次四回放计划**未完成，不能作语义质量比较**。ZH15-declared-1 有完整 run.json，但为 incomplete、七次裁判结构失败、零采用；ZH15-reverse-1 被中断，仅持久账保留另七次结构失败。ZH42 两个顺序未执行，没有总 report.json。两例已落账 **14 个真实 goodwill requests、50,873 已知 tokens、0 adopted**；这不是全部付费请求/用量的完整账，未落账的在途请求不能假设为零。费用未知。

本报告与 [live-model-comparison-summary.json](../../fixtures/evaluation/live-model-comparison-summary.json) 为独立 agent 数据复核，没有 human review 或模型准确率。没有重抽至通过、修改 .env、生产代码、原语料或旧报告，也没有新增 API 调用。停止动作由 root 执行，复核者没有停止进程。

## 固定启动与停止证据

源目录：`artifacts/runtime/judge-quality/live-model-compare-20261011T111839Z/`。同名 sibling `.launch.json` 记录实际开始时间 `2026-10-11T11:18:39.9192624Z`，启动 HEAD `db7d42e3b7bdcbccf00c923149dc851624b54926`、完整 production_sources hash 清单和 CLI hash；dirty 清单含用户 .env.example 删除及两份当时未跟踪的旧审读产物，不能称启动工作树全净。目录名不是四例均完成的证据。

临时子进程 overrides 如下；只裁判走真实模型，NPC 决策、对话、反思及管理员为脚本外部响应。没有真实 Godot UI 或 Jev 自主生活验收。

| 参数 | launch 保存值 |
|---|---|
| CHOICE_LLM_MODEL | gpt-6.1-sol |
| CHOICE_LLM_OUTPUT_TOKEN_PARAMETER | max_completion_tokens |
| CHOICE_LLM_DEFAULT_OUTPUT_TOKENS | 8192 |
| CHOICE_LLM_MAX_ATTEMPTS | 1 |
| CHOICE_LLM_TIMEOUT_SECONDS | 120 |
| cases / repeat / order | ZH15、ZH42 / 1 / both |

这些是本地 gateway 配置别名；失败 ledger 的 `model=gpt-6.1-sol` 也不能验证上游身份，model_verification 保持 `unverified_alias`。原始外部响应未保存，不能据该字符串断言真实供应商模型身份或具体不兼容点。

`.stop.json` 记录 `2026-10-11T11:23:43.8265431Z`，root 对 session 66244 发送 Ctrl+C，工具 exit=1、匹配该输出的 Python 进程数为 0。原因是第一份已连续七次 invalid_response、零裁判采用而停止剩余付费尝试，comparison_complete=false、default_env_changed=false。该 exit 不是一份不存在的总报告的 CLI 完成状态。

目标语料原文件为 `artifacts/runtime/summary-claims-target-corpus-20261011T105900Z.json`，SHA256 `b57e07671ff8fbb3ac7b9acd37a579ba2e5087cf7a0cade4aea1eef8a5210a14`，与此前 DeepSeek 补验使用的完整语料相同。ZH15 是口头邀请未解决周悦推车通行障碍，未给出清障承诺；ZH42 是陈立归还、林阿姨接收并道谢、周悦仅目击。历史经历不能冒充本轮动作，单方未来借书表态不能倒填为双方明确表态，未知其他约定不等于不存在。ZH42 本次未执行，这些只是待检验的案例要求。

## 实际中断范围

| 计划回放 | 原产物/状态 | 已落账真实 judge | 已知 tokens | 已采用理由 |
|---|---|---:|---:|---:|
| ZH15-declared-1 | 完整 run.json；incomplete，missing judged/settled | 7，全部 invalid_response | 25,436 | 0 |
| ZH15-reverse-1 | template + DB/WAL/SHM；被中断，无 run.json | 7，全部 invalid_response | 25,437 | 0 |
| ZH42-declared-1 | 未执行，无子目录产物 | 无已记录调用 | 不适用 | 不适用 |
| ZH42-reverse-1 | 未执行，无子目录产物 | 无已记录调用 | 不适用 | 不适用 |

第一例耗时 155.578 秒，drain 在 65.546 秒开始，冻结外部回放时钟 532900 ms/fv8。七个记录的真实调用分别位于 run.json `/calls/5`、`15`、`25`、`35`、`45`、`55`、`65`：每个是不同 batch_id/job_id，但输入 fact_version 均为 3、attempts=1。它们是此公开 runtime 回放期间发生的七个独立批次，不能将 attempts=1 误读为本轮只付费一次；也未由复核者人工反复重跑。

七次均为 adapter 返回 `invalid_response`，消息为 `The provider output did not match the response schema.`、retryable=false、status_code=null，payload/output=null、账本 adopted=false/discarded。它们有真实供应商报告 tokens，不是未发送失败或未知用量。报告包含原 canonical 输入、wire manifest、提示及失败元数据，**不含原始外部响应或被拒绝 payload**；因此无法区分具体 JSON/schema、wire ID 或网关行为原因，不能硬判模型语义能力差或接口永远不兼容。

`initial_judgment` 这个快照 stage 仍为 fv3/pending=true，名字不表示成功初评。最终原快照 fv8/M50/pending=true，AI waiting；保存状态 evaluated_fact_version=-1、judgment_reason=null，说明没有有效 AI 初评。M50 为暂存默认值，不能拿来与 DeepSeek 真实返回 M 比较。第一例 durable ledger 与 run.json 全部用量逐项相等，七个对应 runtime job 均为 discarded；没有任何实际采用的初评、中间评估或后评理由可以审读。

第二例只读副本（必须带原 WAL）看到 fv8、evaluated_fact_version=-1、M50/pending=true、judgment_reason=null、epoch1、simulation_time=519700 ms，三人/15 条记忆仍在。七个持久 judge job 均 discarded/invalid_response；末尾是 clock_advanced、npc_action_committed，没有 pause/shutdown 记录。缺少 run.json、冻结历史输入、被拒绝输出、完整检查点和耗时，不能从最终世界或第一例批次补造第二例原输入、missing 列表或完成状态。

14 条已落账 judge usage 的 unknown_usage_requests 均为 0，但中断前可能未落账的请求/取消及用量**仍未知**。摘要明确 complete_paid_total=false，未将完整取消数填成 0。所有失败与两个未执行案例均保留，没有把中断产物修成四例成功报告。

## 对照可说明与不能说明的事

此前 [phase6-summary-claims-live.md](phase6-summary-claims-live.md) 的 DeepSeek 12 次补验有 28 个真实请求、27 adopted、142,286 已知 tokens，另一次后评 invalid_response/pending 被保留。与本次相同的 ZH15/ZH42 子集为八次回放、20 个请求、19 adopted、105,257 已知 tokens；样本次数也不同。本报告只读取它的紧凑摘要/审读文档及本次单 run，没有载入原40例的2GB aggregate。

旧 ZH15 的已采用理由未把口头邀请认成清障具体承诺；旧 ZH42 仍有初批单方扩大为双方、未知写成无其他约定、单向道谢写成互谢的具体残留。当前因零 adopted，无法核验这些点是否改善，也无法核验双方表态、未知/不存在、互谢、主体时间来源的自然语言质量；“没有输出错误理由”不代表语义纠正。

第一例实际 canonical/wire 提示 SHA256 分别为 `1f691e8aaae2c750269c4b9edad85b7a9fa90b63fdded9adca694daafb15eda1` / `acc235449b53f474bdad0d68b93aa09751bbaf038863f8619f931e05f3e789fd`，与旧补验一致，含当前六行概括/承诺约束；ledger 为 `goodwill_judge-acc235449b53f474`、`goodwill-evidence-v2`。canonical 与 wire 边界分开记录；七份 canonical hash 与对应 wire manifest 一致，来源 ID 可沿原批次/成员/保存设施核对。但输出预算、token 参数、尝试次数、截止和模型别名存在差异，不能作严格单变量因果或总体准确率结论。上游身份也未核验。

## 原件保护、冻结与复现

先记录全部 **11 个原文件** hash，再把两个 DB 复制到独立 ignored 目录 `artifacts/runtime/review-analysis/model-compare-frozen-20261011T111839Z/`；第二例完整复制 DB/WAL/SHM 并核对初始字节 hash。复核只以 URI `mode=ro`、query_only=ON 打开副本，两个 quick_check=ok，副本 main DB 前后 hash 一致。原件没有打开、checkpoint 或改写，11 个源 hash 在复制/查询/生成摘要后全部一致。副本 SHM 等临时文件不是原件冻结证据。

| 关键原文件 | 字节 | SHA256 |
|---|---:|---|
| sibling .launch.json | 8,115 | `94c446063c311623981ced3589cfc425270ddc855303fc4c51eee2a54328bd93` |
| sibling .stop.json | 393 | `4467935ca7ae7f66c14e0654a508f70ca95cbd0b87e74cda4d544fea05085303` |
| ZH15-declared-1/run.json | 1,071,116 | `aa7579e763893d96dbe35b2d02123de617ff844539236e75d9c0eb8901bc17b1` |
| ZH15-declared-1/world.sqlite3 | 536,576 | `8533bc79821c8ff70b10718aa2a94c18e88ec070188c3dad4be898d9d69198eb` |
| ZH15-reverse-1/world.sqlite3 | 487,424 | `ce530bf38cc8a2c82657911c922516f3d7e3a1e9c68f16a36e1e8f2943c33c29` |
| ZH15-reverse-1/world.sqlite3-wal | 4,140,632 | `99e00a4e18eaadbcfa1a4f4708696a7dc8d3ded3530faa15f4af0a245720cf8b` |
| ZH15-reverse-1/world.sqlite3-shm | 32,768 | `dc1f618063f55d81b08b3487d753a8ec56d320b50138f3080d655f3c4b18fba2` |

summary 保存全部源文件、模板、两个账本、第一例逐条失败与 batch/call/job/hash、旧对照固定 hash。原语料和旧对照文件未改；旧 requires_human_review 标签保留，不转为本报告额外的人类确认门槛。

## 后续单请求协议诊断

一小时容量批次结束后，主代理于 2026-10-11 12:33 UTC 另做了一次独立诊断，沿用第一例历史调用 `/calls/5` 的完整输入、提示与 schema，最多一次请求；没有修改 `.env` 或历史世界。见 [新诊断摘要](../../fixtures/evaluation/live-model-protocol-probe-summary.json)。只保存可见完成内容、结束原因、模型标签与用量，不记录 headers、地址、供应商错误正文或 reasoning 扩展。

该次 HTTP 200、finish_reason=stop，可见输出是合法 JSON，但把评分字段写成 `M`，严格 schema 要求的是 `value`。客户端因此返回 `invalid_response`（additionalProperties），没有采用其 48 分、没有自动改字段或放宽校验。实际请求 1 次，报告 3692 tokens，未知用量 0，费用未知。配置与返回的 `gpt-6.1-sol` 仍是未核实网关标签。

这确定了新诊断请求的具体结构错误，不能据此补造此前 14 次响应的内容或断言它们同因失败；也不能由一次可读理由宣布模型质量通过。默认游戏模型保持原配置。

离线复核命令只读冻结产物及已复制 DB，重写本次新 summary，不运行真实回放、不读取 .env：

```powershell
.venv/Scripts/python -X utf8 artifacts/runtime/review-analysis/phase6_model_comparison_review.py
```

可移植的源冻结校验（不需复制数据库或导入生产 provider）：

```powershell
.venv/Scripts/python -X utf8 -c @'
import hashlib, json
from pathlib import Path
summary = json.loads(Path('fixtures/evaluation/live-model-comparison-summary.json').read_text(encoding='utf-8'))
for row in summary['source_files']:
    path = Path(row['path'])
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    assert path.stat().st_size == row['bytes'] and h.hexdigest() == row['sha256']
print(f"{len(summary['source_files'])} original source hashes verified")
'@
```
