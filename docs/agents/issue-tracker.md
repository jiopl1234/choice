# Issue tracker: Local Markdown

规格和实现工单位于本项目的 `.scratch/`，不要求存在远程仓库。

## Conventions

- 每项功能使用 `.scratch/<feature-slug>/`。
- 规格位于 `.scratch/<feature-slug>/spec.md`。
- 实现工单按 `.scratch/<feature-slug>/issues/<NN>-<slug>.md` 分文件，从 01 编号；不把全部工单合成一份。
- 文件顶部使用 `Status:` 记录分流状态，标签映射见 `triage-labels.md`。
- 实施进度另用 `State: open|in-progress|closed` 记录，省略时视为 open。它不增加分流标签；只有全部本票验收行为和证据齐备才能 closed，真实模型评估未执行的票保持开放。
- 评论和处理记录追加在 `## Comments` 下。
- 技能要求“发布工单”时，创建或更新相应本地文件；不因此自动创建 Git 仓库、远程项目或发起开发。
- 技能要求“获取工单”时，按用户指定路径或编号读取；已有规格先更新，避免重复登记。

## Current feature

AI 驱动的 Godot 2D 事件世界规格位于 `.scratch/ai-godot-event-world/spec.md`。
