# Phase 6：两份真实生成样本的独立复核

两份 `generated-courtyard` 准备都达到 `ready`，实际独立 AI 初评均采用 **M55**，阈值仍为 80/20。本轮证明公开准备、共享绑定、暂停重入及有限观察投影在这两个样本中成功；保留两处生成叙事衔接问题、两处理由正文引用不符和裸短号可读性问题，不将机制成功等同叙事全优。复核者为 agent，并非 human review；没有启动新 API 调用、Godot 或回写原事件。

## 来源与实际版本

源目录为 `artifacts/runtime/generated-probe/live-20261011T110000Z/`。目录名不是实际开始时间；以下 UTC 时间取自各 `report.json.started_at`，耗时取自 `wall_seconds`，没有另造结束时间。

| 样本 | 实际开始（UTC） | wall 秒 | 公开阶段首次记录（秒） | 初评 | 记忆数 |
|---|---|---:|---|---:|---:|
| 1 | 2026-10-11 10:53:28.077578 | 53.734 | queued 0.031 → generating 0.297 → evaluating 35.750 → ready 53.719 | 55 | 9 |
| 2 | 2026-10-11 10:54:22.587890 | 34.875 | queued 0.031 → generating 0.296 → evaluating 24.859 → ready 34.843 | 55 | 12 |

manifest 的启动 HEAD 是 `8e67dc6776f2adbada71bfc9b2defda51657dbd5`。报告记录的裁判提示含四行第一人称/引语来源规则，**不含后来 68fc2ce 的六行承诺、历史帮助和绝对概括规则**。生成提示版本为 `event-generator-v2`，初评版本为 `goodwill-a0582e00be4a1e12`，证据版本为 `initial-evidence-v1`。

`RecordedCompletion` 透明包裹真实 LLM adapter，记录完整 **canonical provider 入参**（state、instructions、schema）及 adapter 返回结果。它不是外部 HTTP body 抓包；裁判 adapter 随后执行 `goodwill-wire-v1` 编码并附加 wire 指令。复核使用固定 8e67dc6 的 codec 源码与报告中的原输入离线还原，不使用当前提示或最终世界猜测历史批次。两份保存的 `preparation.initial_evaluation.evidence_snapshot` 与对应 `calls[1].state` 逐项相等，证据 digest 一致，可准确还原此处初评。summary 保存 canonical/wire hash、批次映射与版本；普通 runtime_jobs 仍只存生命周期元数据，不能泛称任意历史输入均可恢复。

两份 canonical instructions SHA256 同为 `394152ffb572f913a20eb13c720a3d62d5ae97985cd176ed93d724b8edeae5b0`；重建的实际 wire prompt SHA256 同为 `a0582e00be4a1e12775761bf4fae9111b82b617e2d0ad2f49369476d84fbe114`，与保存版本匹配。供应商配置模型是 `deepseek-v4.1-flash`，返回模型是 `accounts/fireworks/models/deepseek-v4p1-flash`，版本别名仍标 `unverified_alias`。wrapper 使存档 `configured_labels.llm` 为 null，因此配置型号以 manifest 为依据，不能从 null 推断未配置。

## 内容、人物与语义

固定庭院的三人槽保持林阿姨（退休邻居、照料花坛）、陈立（新搬来的上班族）、周悦（在家办公的自由职业者），姓名两次都沿用模板。每份拥有三个不同 NPC ID，各人的记忆归自己，推断引用自己已有记忆；全局事件与记忆 ID 由不同事件前缀隔开。两次各有六条有向关系，不是共享一份全员心理。

内容有实际差异：样本一林阿姨记得自家水壶及昨日独自浇花，陈立记得绕半圈找到小桌，周悦听项目同行谈茶歇；样本二加入东侧月季缺水、物资间茶叶/备用长椅、陈立同事的建议、周悦上周改方案与购买茶叶待办，三人各四条记忆。traits、goals、关系描述及信任值也变化。这证明此模板内细节变化，不证明大量不同身份或广泛叙事多样性。

生成结果和初评结果均通过记录的严格 schema。角色、位置、颜色固定；生成 payload 只含 title、description、人物允许文本/记忆/关系、association_tags，没有增加设施、资源数量、动作或结算机制。保存能力仍是 move/use/speak/respond/delivery，life/traffic 为 null。浇花、接水等文字是目标或过去经历，本轮没有实际执行它们，不能把文字当成新增可运行浇水机制。

两份初评都覆盖原三人，结构 `evidence_ids` 分别为 9/12 条且全部属于该冻结输入。M 与理由准确保存、采用；不是观察脚本赋值。林阿姨介绍垃圾分类、陈立持有这段记忆的行动归属保持正确；两份未发现确定的演员/记忆持有者倒置。理由保留新邻关系尚浅、独处属于自主选择，没有按“陌生”直接判敌意。分数由 AI 综合，复核不以预设数字答案判错。

仍有以下局部问题，原 M 不回写：

| 发现 | 精确来源（相应 sample 的 report.json） | 核实结果 |
|---|---|---|
| 水壶衔接缺口 | sample-2 `calls[0].result.payload.npcs[0].memories[1]`、`observable.detail`、`goals[2]` | “今早把浇水壶拎回社区物资间”，当前却手持空壶并计划放回；没有记录再次取回，不能补造中间动作消解。 |
| 会议时间不一致 | sample-2 `npcs[2].memories[0]`、`memories[3]`、`goals[0]` | 亲历写“午间”，依赖该经历的推断及目标却写“上午”。两份源文字保留，不把午间等同上午。 |
| 正文引用不符 | sample-1 `calls[1].result.payload.reason`、`state.members[2].memories[0:2]` | “周悦与林阿姨、陈立之间只有远远见过或听说”标 e11/e12；固定 codec 映射实际为周悦午间会议/同行谈庭院茶歇，具体人物关系依据在 `members[2].relations`。 |
| 正文引用不符 | sample-2 `calls[1].result.payload.reason`、`state.members[2].memories[0]`、`memories[3]` | “周悦觉得林阿姨浇花热心”标 e13/e16；实际为会议/休息推断，真实依据在周悦对林阿姨的 relations。 |

上述短号均从**实际初评 canonical 输入经固定 codec 的完整映射**核对，未凭最终 facts 或名单顺序猜测。相应人物关系结论在输入中有依据，所以这是理由局部错引，不是确定的行动主体矛盾；结构证据 ID 有效也不代表正文引用正确。两份 reason 还包含裸 eN，没有批次前缀、未复原为 canonical ID；这另属可读性问题，不能作为永久审计 ID。summary 分别保留此三类判定。

样本二开头“尚无任何实际相遇、交谈或合作发生”未明确时间范围，而同段承认陈立搬来时得到帮助，输入也有点头/几句交谈的历史关系。它可指当前开场尚无新互动，故保留时间范围歧义，不硬判它已否认全部历史帮助。

## 准备、信息边界与重入

两个 start/alias 返回 202，所有捕获到的 queued/generating/evaluating 公开响应 `event_id=null`。数据库可以保留内部 reserved_event_id，这与公开可进入事件不同；没有捕获准备期间事件列表或猜测 ID 访问，不能声称另测过这些入口。

每份数据库只有一个 events 行、一个 candidate_events 绑定、两个 preparations 行；prepare-one 与 prepare-alias 的 job_id 同为 prepare-one，最终绑定同一个 event ID。每份只有一次 generator 和一次 judge 真实调用，没有用 alias 重生成。暂停后 bound_reentry 返回 201、同 ID、paused=true，description/NPC/设施/M/初评摘要/事实版本/时钟与暂停后的 limited 一致，至 shutdown 没有新增生成调用。

full 可见记忆、目标、关系、traits 和完整初评证据；limited 三人均不含这些私有字段，history_provenance=null，preparation 仅有三个版本号与 initial_value，理由替换为通用初评说明。limited 保留公开姓名、职业角色、活动和 observable，这些公开职业不是私有角色泄漏。检查的是保存响应内容；**无真实 Godot UI**，不替代全景切有限模式的 UI 清理验收。

## 用量与边界

| role | 样本一已知 tokens | 样本二已知 tokens | 实际 requests / adopted | failed / unknown sent usage |
|---|---:|---:|---:|---:|
| event_generator | 5,697 | 5,338 | 2 / 2 | 0 / 0 |
| goodwill_judge | 5,316 | 5,074 | 2 / 2 | 0 / 0 |
| npc_decision / Jev | 0 | 0 | 0 / 0 | 0 / 0 |

合计 4 次请求、4 条 usage、21,425 已知 tokens，四条均 adopted，无供应商失败、无已发调用取消、未知 usage 为 0，费用 unknown。另有每份三条 npc_decision runtime job 在暂停时 cancelled，均没有 model_usage 或 runtime_job_calls 记录；它们不算六次已发取消请求。世界仅走到 266/265 ms，日志为 prepared_event_created、clock_advanced、session_paused、session_shutdown；没有实际自主对话或生活执行，本轮不能证明生成后长时可玩。

profile 已记录在 manifest：LLM 1,500,000 context bytes、2,000,000 token 窗口、90 秒截止，Jev 已配置但没有实际请求。字节限额、estimated_tokens 和窗口预约不是供应商实测 token 或容量证明。本报告只审核两个三人样本，不代替 20 人生成、Godot 或一小时验收。

## 冻结与离线复现

DB 用 SQLite URI `mode=ro` 且 `PRAGMA query_only=ON` 查询，六个源文件的前后 SHA256 均一致；以下为完整源 hash，summary 同时保存 size、每批 canonical/wire hash、结果、来源索引与用量。

| 源文件（sample 行相对 live 目录；其余相对 generated-probe） | 字节 | SHA256 |
|---|---:|---|
| live-20261011T110000Z/manifest.json | 1,745 | `c83df0ec4baa0cbcf42a11ebcbd4055d0970223c921eae845baeee68d3630c4d` |
| run.py | 10,331 | `cd06d8c31b55ab0dd4bd7832686adac1347694ad97acd66c4ed1faee6bd5331d` |
| sample-1/report.json | 131,482 | `32d4630b863b3ba07033784771a54f075bf489957c24714cfa919d5c518c8ada` |
| sample-1/world.sqlite3 | 159,744 | `912dfd9a07d4c65da0912ed9ebb73ee54e3a778816207bf13a1e2f0e14f428cb` |
| sample-2/report.json | 138,093 | `65157f85306dec47210a6aa3169b9ce0b49dc6e624137303f7ac20774e794778` |
| sample-2/world.sqlite3 | 176,128 | `930193563967acc4b14d9d810ad7fc223d0f0242de835768eba3a7b5b3fce698` |

在仓库根目录运行下面的**离线复核命令**，只读取冻结 JSON/DB 和固定 commit 的 codec，不运行真实生成脚本或读取 .env；重新输出本次 summary。helper 在 ignored artifacts 中，没有生产代码修改。

```powershell
.venv/Scripts/python -X utf8 artifacts/runtime/review-analysis/phase6_generation_review.py
```

可移植的只读源冻结检查如下，不导入生产 provider；应得到 `6 source hashes verified`。

```powershell
.venv/Scripts/python -X utf8 -c @'
import hashlib, json
from pathlib import Path
summary = json.loads(Path('fixtures/evaluation/live-generation-summary.json').read_text(encoding='utf-8'))
for row in summary['source_files']:
    path = Path(row['path'])
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    assert path.stat().st_size == row['bytes'] and h.hexdigest() == row['sha256']
print(f"{len(summary['source_files'])} source hashes verified")
'@
```

结构判断先查 codebase-memory Tier2（generation 2026-10-11T11:01:56Z）：encode_goodwill 的入站包括 LLMProvider.complete；judge_wire.py、ai/llm.py、versioning.py 的 coverage 均 metadata_changed，故读固定 8e67dc6 源码回退确认 canonical→wire 边界及提示版本。仅检查本报告依赖的边界，不宣称全仓覆盖。
