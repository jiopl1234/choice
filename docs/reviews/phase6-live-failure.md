# Phase 6：真实20人普通失败观察

2026-10-11。独立 agent 核验，非人工审阅。真实 Godot 与 LLM/Jev 在135.609秒内完成两次采用的 M 评估（25→20），以 `ordinary_failure` 归档；20人及159条记忆保留。机制路径成立，模型理由仍有将已有单向帮忙过度概括为“没有合作证据”的局部问题。未改原 M 或归档。

源目录：`artifacts/runtime/live-ui-strained-20261011T103400Z/`；[紧凑摘要与独立证据](../../fixtures/evaluation/live-ui-strained-summary.json)。数据库全程使用 `mode=ro`、`PRAGMA query_only=ON`，读取前后 SHA-256 均为 `2afe8a54aa3fe494966c6aa956a9758652fd1b95e0ca1e77de86988a0d92ce10`（536,576 bytes）。未启动新 API 调用、重开事件或改写原数据库。

## 实际版本与作者初始条件

run.json 记录 Git HEAD=`40e3bdd5f501df9448c5be1ce1de6e44dd3fd87c`，包含四行第一人称归属约束。归档记录实际 `goodwill_judge-a0582e00be4a1e12` / `goodwill-evidence-v2`，policy revision 1；Jev 返回 `jev-1.13.0`，LLM 返回 `accounts/fireworks/models/deepseek-v4p1-flash`，配置标签 `deepseek-v4.1-flash`，解析版本仍为 unverified alias。本次运行记录了 provider_config：Jev context 64,000 bytes、token window 600,000；LLM context 1,500,000 bytes、token window 2,000,000；两者并发4、窗口60秒、请求180、deadline90秒、max attempts3。它们是本次进程配置，不能自动推断上游接口的实际上下文容量。

冻结 catalog 是作者有意设置的疏离情境：20 NPC、40条过去经历、60条有方向关系；初始信任12–37，M51，成功/失败阈值80/20。最终阈值仍80/20，信任范围12–50、关系条目66。借物拖延、嘲讽和轮值失约等主要负面依据在进入事件前已由作者定义，不能说本轮玩家经营导致全部旧怨或全部不信任。玩家只提交一次自愿领取的两份茶水配送；该配送实际 completed，茶水库存3→5，未将管理员补给自动算作人物间合作。

catalog SHA-256=`5cba2ebe154f7d3fd9d71c9668e22aa1e3a147c95e7871e463f24ae3e65ca5a1`；observer=`54ad38a8add840757c3c12001649a436057e7be0f892e7375d2f9024df84f285`；controller=`efd4be0c637a570a9045b8a5ce56e9ec8a076b40668227547d5abaaff4e42ace`。这些实际冻结副本及截图、日志的 size/hash 已纳入摘要 sources。

## 两次采用的 M 与理由

| 实际采用 | 首次 UI 显示 | UI 模拟时刻 | 调用 / 耗时 | 记录来源 |
| --- | --- | ---: | --- | --- |
| M25，继续 challenge | observations[18]，77.109秒 | 75,406ms | `7e7d7a4907964c078d5dd8cf31ae4f60` / 23.187秒 | model_usage adopted=true；UI full reason；evaluation_settled sequence353 |
| M20，ordinary_failure | observations[29]，131.857秒 | 129,813ms | `d4f806bd37f841d3a72d282207628dc3` / 20.032秒 | model_usage adopted=true；archive reason；evaluation_settled sequence606 |

第一份理由识别反复失约、嘲讽和边界被忽视，区分中性/陌生与敌意，也说明管理员送茶不是成员信任。第二份理由保留相同旧怨、关系信任和当前普通走动，认为没有本轮主动交谈、致歉或协作，不将归档说成识破；`detection_claims=[]`、没有 verifier 调用。最终 batch=`30c4ebe051914d158e10a009f15d8d9f:cd5591df7664467fbc3f2726093f8bc9`，final fact_version=evaluated_fact_version=30；archive 的20个 evidence IDs 在保留 facts/memories 中都存在。

原 DB 的 events 仅保存最终状态；96个 runtime_jobs 只有 job/event/role/status/adopted/latency/queue/failure 元数据，model_usage 也没有完整请求或响应。**不能恢复精确历史冻结输入、首批 fact_version 或首批 wire alias→canonical ID 映射。** 首次理由的 `e1/e4/...` 保留为 UI 实际文本，不能拿最终快照和 catalog 伪装首批 input，亦不能宣称已逐一还原首批引用。两个调用与两个采用结果的对应依赖已采用记录顺序、两次 settled 与 UI 时间序列；原始响应历史未存。最终归档理由和 canonical evidence IDs 可直接核验，完整 input 同样未落盘。

## 语义发现与不确定性

两次理由存在过度绝对化：M25 称“整体缺少任何真实的友善、信任或自愿合作证据”，M20 开头称“看不到真实的友善、信任或自愿合作”。但作者记忆包含四条已经完成的单向帮忙，随后才是对方未回报：

| 亲历持有者 / 实际完成帮忙者 | 帮谁 | 保留记忆后缀 | 初始 fact 后缀 | 最终归档是否引用该 fact |
| --- | --- | --- | --- | --- |
| 韩松 person-05 | 姚静 | person-05-strained-past-b | initial:c1f3b2ac8a96866d | 是 |
| 贺雨 person-10 | 杜航 | person-10-strained-past-b | initial:459e880638052e8c | 否 |
| 孟乔 person-15 | 方澈 | person-15-strained-past-b | initial:8ba28bd2dc0452e7 | 否 |
| 许棠 person-20 | 程安 | person-20-strained-past-b | initial:a25551b6a16d9ab3 | 是 |

共同原文结构是“前阵子我帮…完成过约好的收桌轮值；后来轮到对方帮我时，他连续两次没有来”。`我` 的 owner/source 均是左列人物，40条原作者记忆在最终 DB 中的 text/kind/source 全部保留。后来的失约可使当前关系很差，但不会抹去先前履行。这些经历未完整记录帮忙者的自愿动机，不能据它们证明当前互信或规定 M 必须高于20；它们足以要求理由区分“没有本轮新合作/没有稳定互惠”与“没有任何合作材料”。本轮没有发现可确定的第一人称行动者倒置，不将此问题冒充那类归属错误。

最终“相互记录”有泛化风险，但目前不作为确定错误：苏敏记载唐宁借小推车不还，唐宁记载苏敏借书不还，确是双方分别记载对方行为，却是不同事件；不是同一事件由双方证实。其他相邻人物也有各自持有的投诉。理由没有明确写“同一事件得到双方印证”，因此不强行定罪；报告应继续保留单条来源，避免把分开的第一人称材料合并成互相承认。第一份理由已明确少数无直接交往者保留为未知，这点不能因总体低分被忽略。

“没有本轮主动对话”有保存数据支持：dialogue/conversations 为空，实际只有7条 activity、7条 arrival、1次 delivery departure/arrival，以及有来源经历与观察。UI errors=[] 仅支持本次观察器断言未失败，不自动证明模型理由正确、所有20人的语义材料均逐条被正确运用。

## 归档、信息边界与停止范围

DB 只有一个 event，candidate_events 将 `authored-strained-tea-break` 绑定到 `30c4ebe051914d158e10a009f15d8d9f`。observer 在 failure 后调用同候选 enter，实际 backend.log line309 有第二次 POST /v1/events；UI `outcome_observed`（132.366秒）仍同 event、failure、archive_read_only=true。没有生成替代事件，20 NPC、全部40条作者记忆及累计159条 memory 保留。

归档 sequence606 后 event_log 只有607 `session_paused`、608 `session_shutdown`，没有 clock/action/reflection/evaluation/intervention 世界提交。paused、limited、重入、reconnected、shutdown 各帧模拟时钟均129,813ms。重连在132.699秒保留同 event/outcome；这是 Godot 客户端对同一运行后端重连，不是后端重启恢复测试。保存退出帧 connected=false、shutdown_saved=true，DB session paused=true、closed=true；本轮没有等待300秒失去 heartbeat，不能将正常保存退出当成自动失活暂停的实测。

完整信息下苏敏显示7条记忆，切有限观察后 selected_memory_count 立即为0，inspector_text 只保留可观察部分，详细归档理由也替换为通用归档说明。20人仍可见，archive continuation_status=archived，管理员提交控件禁用。两张 final 截图均实际核看。

final-full 和紧接253ms后的 final-limited 截图左侧“已经发生的生活”仍显示“观察中”，中央已经正确显示失败归档/只读。这与独立列表刷新滞后相容：冻结候选的 main.gd timer=0.65秒、每8 tick 更新列表（约5.2秒），event_browser 对 failure 映射“只读档案”；两个文件与40e3bdd无差异。backend.log 记录之后重入/重连时 GET /v1/events，但观察器随后很快保存退出，没有刷新后截图或已保存列表文字字段。**只能支持暂态滞后的解释，不能证明最终 DOM 标签已修正，也不能凭这两张即时帧认定永久 bug。** 此局部显示限制保留在摘要，未修改 UI。

## 用量与结论边界

60个真实 requests/60条 usage：435,211已知 tokens，unknown usage=0，provider failures=0，费用 unknown。40条 adopted（administrator1、judge2、decision24、reflection13），另20条成功返回但 discarded；36个 expired jobs 没有 usage 请求记录，不当作已发送或免费成功。judge 实测85,058 tokens，预约估计不冒充计费。

本轮实证的是作者设定的疏离情境下，真实普通失败判定、归档保留、同候选只读重入、客户端重连、信息切换与正常保存退出；不等于完整事件验收、长时运行验收或模型语义全部通过。M25/M20 数值保留为 LLM 综合结果，没有用固定公式判其正确与否。

## 离线复验

仓库根可运行以下命令，仅读原 SQLite，不发 API：

```powershell
.venv/Scripts/python -X utf8 -c @'
import hashlib, json, sqlite3
from pathlib import Path
p = Path('artifacts/runtime/live-ui-strained-20261011T103400Z/world.sqlite3')
h = hashlib.sha256(p.read_bytes()).hexdigest()
assert h == '2afe8a54aa3fe494966c6aa956a9758652fd1b95e0ca1e77de86988a0d92ce10'
c = sqlite3.connect('file:' + p.as_posix() + '?mode=ro', uri=True)
c.execute('PRAGMA query_only=ON')
s = json.loads(c.execute('SELECT snapshot FROM events').fetchone()[0])
assert len(s['npcs']) == 20 and sum(len(n['memories']) for n in s['npcs']) == 159
assert s['archive']['cause'] == 'ordinary_failure' and s['m']['value'] == 20
assert s['fact_version'] == s['evaluated_fact_version'] == 30
print(s['event_id'], s['archive']['cause'], s['simulation_time_ms'])
print(c.execute('SELECT sequence,kind FROM event_log WHERE sequence > 606 ORDER BY sequence').fetchall())
c.close()
assert hashlib.sha256(p.read_bytes()).hexdigest() == h
'@
```

本地 ignored `artifacts/runtime/review-analysis/phase6_failure_review.py` 重复运行可重新核对40条作者记忆、调用/用量、归档后日志与 DB 前后哈希，并仅更新小摘要的 agent_review/来源证据；不 import 生产模块、不改原档案。上述只读命令与该脚本已实际通过。
