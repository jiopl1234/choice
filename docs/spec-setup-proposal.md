# to-spec 发布配置草案

2026-10-09 · 用户已选择“本地工单，采用推荐设置”；下述配置已生效。

规格已登记为 [本地工单](../.scratch/ai-godot-event-world/spec.md)，状态为 ready-for-agent。本稿保留发布前的配置预览与确认依据，方便以后追溯；当前生效设置位于项目说明入口及相应配置文档。

## 建议设置

| 项目 | 推荐值 | 依据 |
|---|---|---|
| 工单系统 | 本地 Markdown | 当前没有 Git 仓库或远程；setup 技能明确支持这种方式 |
| 规格位置 | `.scratch/ai-godot-event-world/spec.md` | 使用技能的本地工单约定，一项功能一个目录 |
| 分流标签 | 默认五个标签，当前规格使用 `ready-for-agent` | to-spec 明确要求该标签；triage 技能已安装，尚无项目自定义映射 |
| 项目说明入口 | `AGENTS.md` | 当前两个说明入口均不存在；建议沿用本对话已提供的 AGENTS.md 约定 |
| 领域文档 | 单一上下文；优先沿用现有设计与 ADR | 无多包项目迹象；无需为了设置而拆分文档或新建领域模型 |
| 主要测试入口 | 公开游戏会话：玩家操作与模拟推进 → 可观察的游戏结果 | 最大限度通过一个高层入口验证领域行为；少量界面冒烟和真实 AI 评估补充 |

本地发布后，正文在工单目录中作为唯一维护版本；原规格草稿改为指向该文件，避免维护两份不同规格。标签仅登记工作状态，不自动派发开发任务。

## 拟写入的项目说明

若采用推荐，创建 `AGENTS.md`，原样保留用户此前给出的两段规则，并追加以下 Agent skills 配置。不会创建并行的 `CLAUDE.md`。

```markdown
<!-- codebase-memory-mcp:start -->
For structural codebase exploration, use the installed `codebase-memory` skill.
<!-- codebase-memory-mcp:end -->

<!-- CODEGRAPH_START -->
## CodeGraph

In repositories indexed by CodeGraph (a `.codegraph/` directory exists at the repo root), reach for it BEFORE grep/find or reading files when you need to understand or locate code:

- **MCP tool** (when available): `codegraph_explore` answers most code questions in one call — the relevant symbols' verbatim source plus the call paths between them, including dynamic-dispatch hops grep can't follow. Name a file or symbol in the query to read its current line-numbered source. If it's listed but deferred, load it by name via tool search.
- **Shell** (always works): `codegraph explore "<symbol names or question>"` prints the same output.

If there is no `.codegraph/` directory, skip CodeGraph entirely — indexing is the user's decision.
<!-- CODEGRAPH_END -->

## Agent skills

### Issue tracker

本项目使用本地 Markdown 工单，规格和任务位于 `.scratch/`。参见 `docs/agents/issue-tracker.md`。

### Triage labels

采用默认的五个分流标签；参见 `docs/agents/triage-labels.md`。

### Domain docs

采用 single-context，沿用现有设计与 ADR；参见 `docs/agents/domain.md`。
```

## 拟写入的工单规则

目标：`docs/agents/issue-tracker.md`。

```markdown
# Issue tracker: Local Markdown

规格和实现工单位于本项目的 `.scratch/`，不要求存在远程仓库。

## Conventions

- 每项功能使用 `.scratch/<feature-slug>/`。
- 规格位于 `.scratch/<feature-slug>/spec.md`。
- 实现工单按 `.scratch/<feature-slug>/issues/<NN>-<slug>.md` 分文件，从 01 编号；不把全部工单合成一份。
- 文件顶部使用 `Status:` 记录分流状态，标签映射见 `triage-labels.md`。
- 评论和处理记录追加在 `## Comments` 下。
- 技能要求“发布工单”时，创建或更新相应本地文件；不因此自动创建 Git 仓库、远程项目或发起开发。
- 技能要求“获取工单”时，按用户指定路径或编号读取；已有规格先更新，避免重复登记。

## Current feature

AI 驱动的 Godot 2D 事件世界规格位于 `.scratch/ai-godot-event-world/spec.md`。
```

## 拟写入的标签映射

目标：`docs/agents/triage-labels.md`。

```markdown
# Triage Labels

| 技能角色 | 本项目标签 | 含义 |
|---|---|---|
| needs-triage | needs-triage | 需要维护者分流 |
| needs-info | needs-info | 等待必要信息 |
| ready-for-agent | ready-for-agent | 可交由代理处理 |
| ready-for-human | ready-for-human | 需要人工处理 |
| wontfix | wontfix | 不予实施 |

本地工单通过顶部的 `Status:` 行使用这些标签。标签不表示测试已经通过，也不覆盖正文中明确列出的待定决定或用户授权范围。
```

## 拟写入的领域文档规则

目标：`docs/agents/domain.md`。

```markdown
# Domain Docs

本项目采用 single-context。

## 阅读顺序

1. 如存在，读取根目录的 CONTEXT.md；若存在 CONTEXT-MAP.md，则先按其定位相关上下文。
2. 读取当前任务相关的 ADR。已有架构决定保存在 docs/decisions.md；未来如建立 docs/adr/，再读取其中相关记录。
3. 结合当前规格和游戏设计核对领域规则，保留“已确认”和“建议”的区别。

CONTEXT 或 ADR 目录缺失时继续工作，不仅因缺失而建议创建；这些文档按实际需要逐步形成。当前没有应用源码，不为纯文档整理建立代码索引。

## 术语与冲突

使用项目既有术语：事件、NPC、M、管理员、识破、成功锁定、归档、前台/后台、知识视图、能力。

如后续决定与既有 ADR 冲突，明确指出受影响的 ADR、理由和替代方案；不静默覆盖。模型参数、费用、并发数等未经验证的建议不能写成实测结论。
```

## 测试入口草案

通过公开游戏会话驱动入场、干预、推进、暂停、切换、关闭和恢复，然后验证玩家可见快照、角色实际收到的信息、结果通知与档案。以模型供应商和时钟边界的可控替身复现异步故障；不直接调用每个内部函数做重复测试。

补充少量 Godot 界面冒烟测试，以及独立的中文模型质量与真实并发评估。当前没有现成测试，这些是测试设计，尚未执行。

## 核对依据

to-spec 要求核对测试入口：`Check with the user that these seams match their expectations.`

其 setup 技能要求展示配置草案后再写入：`Let them edit before writing.` 并要求在两个说明入口都不存在时，让用户选择创建哪一个。本稿提出 AGENTS.md，保留更改为其他入口或远程工单系统的选择。
