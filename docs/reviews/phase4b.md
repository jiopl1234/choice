# 第四段后半独立审查

固定 diff：`2a8cc85502c9b6e9d87a4b9a5818fe7faa73dd7c...a1f0d2bd2cd6cd3f82a71b0fff5c1c0e22b8c1a7`，候选提交 `a1f0d2b feat: preserve historical worlds across explicit version upgrades`。范围为有界 v1→v2 迁移、历史来源、显式未来模型政策、运行时标签变化、依赖缺失、原路径恢复与 Godot 继续入口。真实模型质量及容量工单仍保持开放。

## Standards

独立 gpt-6.1-sol xhigh 审查未发现需修正的规范违反。单一权威、类型化命令、事务提交、独立用量账及客户端代次检查均保留。相邻测试变化只统一同一个替身的模型身份。

已考虑全部 12 项 Fowler 基线异味：Mysterious Name、Duplicated Code、Feature Envy、Data Clumps、Primitive Obsession、Repeated Switches、Shotgun Surgery、Divergent Change、Speculative Generality、Message Chains、Middle Man、Refused Bequest；没有达到有实质影响的报告门槛。版本投影与客户端校验分别属于各自边界，薄会话帮助方法保留必要上下文。

两个提交均存在，固定 diff 非空，包含 1 个提交、23 个文件。所有 17 个改动代码/测试文件及依赖规则文档已核查覆盖；图提示 metadata_changed，以固定 git show 源码补证，不声称图证明调用完整。审查者没有编辑、运行测试、真实 API 或 Godot。

## Spec 与补充修复

独立 gpt-6.1-sol max 审查确认 1 项 P2：固定 versioning.py:444–450 恢复前只校验备份中的事件 JSON 和语义摘要，没有校验 SQLite 格式标记。规格第 195 行要求“已完成结果和旧档案在升级后保持可解释”；工单 21 要求“失败升级不损坏原始档案”。将临时旧备份的 PRAGMA user_version 改为 99 后，恢复命令错误地 exit 0 并声称恢复 v1，实际将健康的 v2 库替换为 v99，下一次公开启动拒绝打开。

审查者与主代理分别在隔离固定提交及旧样本副本上复现；主代理复现目录为 C:/Users/Chinese/AppData/Local/Temp/choice-phase4b-spec-c4uqyk9h/case-0kvaqr95。仅修改副本的格式元数据，没有修改规范样本、世界表或调用真实模型。应在任何复制之前拒绝不受支持的旧备份格式，已有备份的升级路径也须执行相同校验。

主代理另确认 Standards 审查者提示的模型口径边界：管理员提示的版本摘要虽被记录，却没有直接参与重开比较，且管理员文件没有包含在旧实现摘要列表中。

两项均已通过公开 red→green 修复。重开直接比较提示与评价版本，实现摘要覆盖按相对路径排序的全部已安装 choice Python 源码；实际部署副本分别修改 admin.py、social_admin.py 的提示后必须明确选择，原身份、M、人物、事实与历史保持不变。共用 migration_rows 在读取升级来源或恢复备份时首先限定旧格式标记为 0/1；备份标成 2/99 的恢复与已有备份升级均拒绝，原数据库和备份 SHA256 不变，公开历史仍可读。

作者版本整文件 14 passed；2026-10-11 主代理独立复验新增 6 个参数用例，6 passed、8 deselected（8.05 秒），原始记录 artifacts/runtime/phase4b-review-fixes.xml。最终后端、工具与版本测试 mypy 53 源文件通过；backend/tests/tools Ruff check 与 96 文件格式检查通过。规范样本与规格 SHA256 未改变。Standards 0 项，Spec 1 项 P2 已关闭，主代理补充的提示版本缺陷也已关闭；本段修复验收完成，工单 21 关闭。真实 AI 质量与容量仍未验收。

## 全仓验证

主代理唯一一次全仓 pytest 为 368 passed、1 failed（共 369 项，84.65 秒），实际 Godot、进程恢复及版本测试均在通过项内。唯一失败来自同一测试供应商在不同人物的反思分支报告不同模型名。统一该替身标签后，完整 conversation 文件 6 passed；行为与证据断言未改变。首次全仓结果及后续定向结果分别保留，不改写首次记录。
