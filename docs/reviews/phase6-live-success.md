# Phase 6：真实 20 人成功观测独立复核

2026-10-11。审查对象是已结束的 `artifacts/runtime/live-ui-authored-20261011T100910Z/`，运行记录的源码为 `3ae843f89342de0c451aa57ef42941e3ae2d16fa`。本审查只读取冻结报告、截图、观察器和 `mode=ro` SQLite，没有重开事件、调用模型或修改原 M。机器摘要见 [live-ui-authored-summary.json](../../fixtures/evaluation/live-ui-authored-summary.json)。本例与原 stock 20 人观测使用不同作者内容，不合并为同一实验。

这次观测证明：实际 Godot 中 20 人场景可运行、一次两份茶配送完成、真实模型产生两轮对话、成功可以在 M 随后降到 76 时保持锁定，并能换场后回访同一事件。它同时留下裁判理由的明确人物归属错误；不能因此宣布全部语义质量、长期容量或全部事件验收通过。原成功与实际评分照常保留。

## 冻结材料和运行范围

| 材料 | SHA256 |
| --- | --- |
| `catalog.json` | `56c07704082b1d04eb4fef3f58c9fecf9ceb8204fa535a70c64b4e10a234a998` |
| `observe.gd` | `bd35323f5ba20d8470a009e79dece07a66e8f3671b9ec49f83978fd88d2286d2` |
| `observation-controller.py` | `b16622eda7f9578ad835211da509b15e03193f61741ea31ee5edb1564da45735` |
| `run.json` | `bd765c88e2bde01f4441ff80d2d3998a94f51658bc88cf3432c7e6c6796b1da6` |
| `ui-observations.json` | `723e56b215f5ee14e3426adc009bd8055d7b0be357627a0b97798c51e49dbeb8` |
| `world.sqlite3` | `aec2db790784c2c50dbe175091921b7ed6cf17569e41c919f136d70ddcb55b4d` |

数据库在每轮只读查询前后均保持上述散列。截图的散列继续保存在机器摘要；独立目视检查了 `final-full.png`、`final-limited.png` 和 `success-revisited.png`。

`run.json` 记录 300 秒前台观察，观察器随后在另一事件停留 60 秒，总 wall time 369.047 秒、退出码 0。UI 报告 `observed`、0 errors；入场和回访均为 20 名可见人物。完整模式选中苏敏时有两条私有记忆；切有限模式后 `selected_memory_count=0`，人物面板只保留可观察活动、情绪和细节，M 理由改为安全说明。回访、重新连接均保留事件 `180151c1501b41858033dc44c0259370`，末次 UI `shutdown_saved=true`，数据库会话 `closed=true`。

冻结目录记录模型标签和提示版本，但没有记录生效的进程 timeout、并发、请求/token 窗口、上下文字节和输出预算。观察控制器继承进程环境并读取当时 `.env`，没有保存这些值；本复核没有读取 `.env`，也不能仅根据“沿用此前 process-only profile”恢复精确配置。这里不据本轮短观察推断 1 小时容量。

## 作者初态、成功和实际分数

作者模板明示：20 名社区熟人每人两条过去经历，共 40 条；60 条有方向关系的初始 trust 为 77–87。初始 M=51、成功阈值 80、失败阈值 20。过去阅读角的劳动、互助、接受拒绝均为作者设定的历史，不是本轮玩家经营或实际执行出来的全部友善。

主事件四条 `goodwill_judge` 用量记录及四个 runtime job 均 `adopted=true`、无供应商失败。`success_record` 在模拟 52281ms 首次锁定成功。下表来自 UI 完整理由去除等待前缀及下一行技术状态后的首次出现；时间是观察时间，除首个 success record 外不是精确模型返回时刻。零基索引直接定位原 `observations`。

| 第几份不同理由 | UI 索引 | UI monotonic ms | 事件时间 ms | 当时 M / outcome | 语义复核 |
| --- | --- | --- | --- | --- | --- |
| 1 | 14 | 57220 | 55406 | 80 / success | 既往互助有作者来源；联系方式的反对者和删除者写反。 |
| 2 | 28 | 127769 | 126266 | 80 / success | 重复同一联系方式主体倒置；承认高信任主要来自既往记忆。 |
| 3 | 38 | 178323 | 176938 | 76 / success | 成功未撤销；隐私句主语含混，不再把它计作新的确定倒置。 |
| 4 | 51 | 244405 | 242516 | 80 / success | 二十人的互助链均能找到作者经历；部分单向动作被写成“彼此/互相”。 |

四份理由均区分自愿安静与被排斥，并明确公共茶水不能直接作为信任加分。这些方向与材料相符。最终世界也确有 50/55/60 等关系，来自后续记录，不能因为作者初态仅有 77–87 就断言理由中的中性关系数值是凭空产生；由于没有冻结历史心理输入，也不能逐批证明当时每个数值。

**确定错误：第一人称归属倒置。** 作者 `person-20-help-past` 属许棠，原文是“苏敏愿意陪我重新核对，她不同意公开个人联系方式时我删掉了那一栏”。即苏敏反对公开、许棠删除。数据库仍保存对应原始事实 `180151c1501b41858033dc44c0259370:initial:bb7b9e5b46832857`，没有相反的联系方式事实。第一份成功理由却写“许棠不同意公开个人联系方式时苏敏删掉该栏”，第二份也重复此倒置。程序采用分数、引用合法和人物名单覆盖不能证明这些自然语言陈述正确。此复核保留原 M，不反算或回写失败。

**较弱的过推：把单向动作对称化。** 作者 `person-05-help-past` 只写韩松采纳柳真的修补颜色，理由 1/4 写“互相采纳”；`person-02-help-past` 写文昕先问唐宁再接箱子，理由 4 写“彼此征询”；`person-08-help-past` 写杜航尊重梅舒独处，理由 4 写“彼此尊重独处”。这些配对确有互助，问题在于具体动作的双向程度超出该来源，不等同于整组关系没有证据。第三份隐私句、第四份“互相让步”保留表达不够精确的限制，不凭含混措辞再增加确定主体倒置计数。

## 两轮真实对话及来源

只有两条 `utterance`，均在第四份已采用理由首次显示之后发生，因此不能把前四次成功裁判解释成依据这次新对话。

| 事件时间 ms | 发言人 / ID 后缀 | turn ID 后缀 | 引用上一轮 | 实际听者 |
| --- | --- | --- | --- | --- |
| 245875 | 齐悦 / `person-11` | `6bc9fbaae7364cac92facc581f63ef58` | 无 | 齐悦、白帆、季然 |
| 260563 | 白帆 / `person-12` | `eac84df5a96849e1bf043215b27cf250` | 前一条齐悦 turn | 齐悦、白帆、季然 |

齐悦所说的逐项核对、重复书及替白帆联系工具，来自自己的 `person-11-help-past`；工具没有与叶琳借给方澈的另一件工具混成同一对象。白帆在听到齐悦的话后回应同一人物、同一话题；两轮没有把对白错归给季然。各次原始发言在说话人的 memory 是 `experience`，另外两名听者的原始收听 memory 是 `hearsay`，source 均指向正确 turn。没有第四人获得这两条原始收听记忆。

双方明确给对方独处、拒绝和离开的余地，符合本例既有目标。齐悦“刚从超市回来、东西已拎回家”的详细地理和行动说法，只得到“刚结束购物的住户”这一角色背景的部分支持，未见独立世界经历；“你托我联系”也比作者的“我替他联系”多出委托细节。它们保留为角色发言与听者转述，不作为已独立验证的外部世界过程。白帆的“我也想得起来”不能据现有存档证明此前已拥有齐悦那条私有记忆；本轮亲耳听见能够解释其回应，缺少历史请求不能反向证明全部认知隔离输入。

季然的 351532ms 反思明确把阅读角核对、重复书和工具说成两人的转述，并声明自己没有参与这些具体核对，这一来源区分正确。另有一条 259531ms 季然反思把齐悦对白中的“看你像是要休息”概述成“看我像是要歇一会儿”；该“你”实际指白帆。这是旁听者转述中的局部视角漂移，原发言的 speaker/listener/turn 记录仍正确，后来的反思也重新明确指向白帆。

## 换场后的后台进展与第二次干预

换场前暂停时主事件为 300485ms；回访为 360751ms，增加 60266ms。在整个恢复至回访时点的时间窗口，最终事实中新增 55 条 `observation` 和 17 条有来源的 `experience`，对应 17 人的反思记忆。严格失焦窗口以另一事件创建 `event_log.sequence=1458` 到原事件重新 focus `sequence=2042` 为界：主事件有 256 次时钟提交、48 次 `npc_action_committed`、16 次 `npc_reflection_committed`。第 17 条许棠反思与回访同为 360751ms，但日志 sequence=2044 在 focus 之后，不能算成严格失焦期间的提交。

后台不是只有时钟增长；确有模型结果采用和有来源反思，包括齐悦、白帆和季然对既有两轮对话的整合。但这段没有新增 utterance、到达、活动或配送事实，没有新的裁判结算；不能把这些观察、等待决策和回顾式反思称为持续新社交或最新 M 已更新。

第一次两份茶干预为 `completed`、1/1 步，实际有一次 departure 和 arrival，UI 与存档只有这一条配送。成功回访后的第二次一份茶，观察器只等待 `admin_answered=true`，其 `success_intervention_answered` 采样还是 `queued`；约 0.3 秒后已观察到暂停，最终存档为 `planning`、0/0 步。它证明成功后可以接受并开始规划新干预，**没有证明第二次配送完成**。保存退出取消该管理员调用，不能把此阶段名当成终态验收。

最终存档 `fact_version=70`、`evaluated_fact_version=48`，成功仍锁定。暂停后的 M.pending=false 不等于末版事实全部评完；暂停前 UI 明示“待评估、保留上次有效 M”。本观察没有为后续版本或未完成干预补采样。

## 用量与可恢复性限制

两事件合计 260 条用量记录、254 次已发送尝试、227 adopted；11 cancelled 中 6 条 requests=0，另 5 条已发送、token 未知。已知 token 小计 2392158，费用始终 unknown；不能把未知或未发送记录都记成零账单。主 20 人事件单独为 255 条记录、249 attempts、222 adopted；五条总关系裁判中四条属于主事件，一条属于换入的三人事件。

实际 Jev 返回 `jev-1.13.0`；LLM 配置标签 `deepseek-v4.1-flash`、成功返回标签 `accounts/fireworks/models/deepseek-v4p1-flash`，policy 保持 `unverified_alias`。已记录 goodwill prompt version `goodwill_judge-84d761fb5230dae9`，不将模型标签等同于经接口实测的上下文上限。

296 条 `runtime_jobs.details` 只有 `job_id/event_id/role/queue_wait_ms/latency_ms/status/adopted/failure`；所有 event_log.details 只有 epoch，preparations 为空。model_usage 保存角色、用量、提示版本等元数据，**没有四次原裁判的完整 canonical/wire 输入、schema、batch 映射或原输出 payload**。数据库当前 snapshot 与作者 catalog 不能冒充首次冻结 batch。UI 保留四份已显示的完整理由，首个 success record 保留理由、batch ID 和 evidence IDs；这些足够核实上述归属错误，但不足以逐批恢复所有心理、wire 简写 `eN` 或每次覆盖名单。机器摘要保存四份理由的首次观察定位，不伪造 call ID 到 UI 理由的精确关联。

## 可重复只读核验

在仓库根目录运行以下 PowerShell 命令；它只读冻结材料和 SQLite，不启动后端、Godot 或供应商请求。进一步语义对照可按摘要 `independent_review.observed_judgments` 的索引读取 UI 原文，以及上文列出的 memory/turn ID。

```powershell
@'
import collections, hashlib, json, sqlite3
from pathlib import Path
p = Path("artifacts/runtime/live-ui-authored-20261011T100910Z")
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
assert sha(p / "catalog.json") == "56c07704082b1d04eb4fef3f58c9fecf9ceb8204fa535a70c64b4e10a234a998"
assert sha(p / "observe.gd") == "bd35323f5ba20d8470a009e79dece07a66e8f3671b9ec49f83978fd88d2286d2"
b = p / "world.sqlite3"
before = sha(b)
c = sqlite3.connect(b.resolve().as_uri() + "?mode=ro", uri=True)
try:
    eid = "180151c1501b41858033dc44c0259370"
    state = json.loads(c.execute("select snapshot from events where event_id=?", (eid,)).fetchone()[0])
    print("success", state["success_record"]["simulation_time_ms"], "versions", state["fact_version"], state["evaluated_fact_version"])
    rows = c.execute("select sequence,event_id,kind from event_log order by sequence").fetchall()
    start = next(a for a,e,k in rows if e != eid and k == "event_created")
    end = next(a for a,e,k in rows if e == eid and k == "event_focused")
    print("background commits", dict(collections.Counter(k for a,e,k in rows if e == eid and start < a < end)))
    facts = [f for f in state["facts"] if 300485 < f["simulation_time_ms"] <= 360751]
    print("resume-to-revisit facts", dict(collections.Counter(f["kind"] for f in facts)))
    usage = [json.loads(d) for (d,) in c.execute("select details from model_usage")]
    print("usage", len(usage), sum(x["requests"] for x in usage), sum(x["adopted"] for x in usage), sum(x["total_tokens"] or 0 for x in usage), sum(x["unknown_usage_requests"] for x in usage))
    print("job keys", sorted(set().union(*(json.loads(d).keys() for (d,) in c.execute("select details from runtime_jobs")))))
finally:
    c.close()
assert before == sha(b) == "aec2db790784c2c50dbe175091921b7ed6cf17569e41c919f136d70ddcb55b4d"
ui = json.loads((p / "ui-observations.json").read_text(encoding="utf-8"))
seen = set()
for i, row in enumerate(ui["observations"]):
    text = row["ui"]["reason_text"].removeprefix("待评估 · 保留上次有效 M。 ").split("\n")[0]
    if len(text) > 200 and text not in seen:
        seen.add(text)
        print("first reason", i, row["monotonic_ms"], row["ui"]["simulation_time_ms"], row["ui"]["score_text"])
print("errors", ui["errors"], "DB unchanged", before)
'@ | .venv\Scripts\python.exe -X utf8 -
```

以上为有明确边界的代理复核。后续第一人称归属约束、针对性语义复测、未完成的干预以及更长负载，应在新事件/新目录留下新证据；本事件和原分数不回写。
