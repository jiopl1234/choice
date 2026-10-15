# 模型费用估算

2026-10-15 核对公开价，配置在 `config/pricing.json`。容量与质量 CLI 默认读取这份配置，支持 `--prices <JSON>`；不会修改 `.env`、请求模型或配额。价格文件严格校验，重复模型、负数、NaN/Infinity 和未知字段均拒绝。

| 服务与档位 | 输入 / 百万 token | 缓存输入 | 输出 |
|---|---:|---:|---:|
| TypeSafe Jev 1.13 | $0.042 | $0.042 | 免费 |
| Fireworks DeepSeek V4.1 Flash Standard | $0.30 | $0.006 | $1.20 |

来源：[TypeSafe 模型价格](https://docs.typesafe.ai/models)、[Fireworks Serverless 价格](https://docs.fireworks.ai/serverless/pricing)。没有因 Jev 新版发布切换模型。

当前 LLM 使用中转地址，返回模型标签属于 Fireworks。Fireworks 价格只作为参考，不能证明中转商实际收费；因此配置 `basis=public_reference`。取得账户价后可用同一格式另存价格文件并改为 `account_rates`。币种为 USD，不自行估算汇率、折扣、税费或账户余额。

[DeepSeek 官方直连价](https://api-docs.deepseek.com/quick_start/pricing/)目前按峰谷分别计价：V4.1 Flash 输入 $0.30/$0.15，缓存 $0.006/$0.003，输出 $1.20/$0.60（每百万 token）。当前接口并非 DeepSeek 直连，因此不套用其谷价。

只对供应商报告的 input/output token 估价，不使用配额预约或估算 token。已知缓存数按命中和未命中分别计算；历史记录缺少缓存数时返回参考费用区间。缺用量、未配置模型或回放异常导致用量记录未返回时，总额为空并列出已知部分小计与缺失数，不将未知请求算零。`missing_ledgers` 是缺少调用记录的运行数量，不猜测其中请求数。Jev 输出免费，因此输出计数缺失不影响已知输入的估算。fixture 和脚本角色不计费，实际账单字段始终为空。

用户已于 2026-10-15 同意暂按 Fireworks 标准公开价输出明确标注的估算；此授权没有将中转商账单视为已知。

旧报告保持原样，可单独生成当前公开价下的回顾估算：

```powershell
.venv\Scripts\python.exe tools/estimate_cost.py <原始报告.json> --output <新费用文件.json>
```

只接受原始 capacity、quality 或 study 报告，保留原报告与价格文件 SHA-256。不要同时累加原始报告与其摘要/副本；历史价格不明时这是当前价参考，不是历史实际账单。

2026-10-15 已实际回算旧 `capacity-live-hour-20261011T112438Z.json`：按当前公开价 USD **$1.477348806–$1.629556722**，83 条 LLM 缓存计数未知导致区间，0 条未知用量/未定价模型。输出为 `artifacts/runtime/integration-20261015/historical-hour-cost.json`，哈希及估算副本收录于 `fixtures/evaluation/live-main-pilot-summary.json`，不修改原报告。该数值只覆盖这一次旧容量运行，不是全部历史实验总额。
