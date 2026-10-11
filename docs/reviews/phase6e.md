# Phase 6e：承诺、表态与历史概括的提示补审

2026-10-11。固定差异 `8e67dc6...68fc2ce`，仅 `backend/choice/judging.py` 的六行提示。已观察的局部错误为邀请被说成解决障碍的承诺、一个人的未来说法被称为双方已明确同意，以及总体负面关系理由忽略已发生的单向帮助。原返回、M、结局与报告保持原样。

新增要求核对实际答应的内容，分别依据各人的表态，不借后来的材料解释较早批次；保留已完成历史行为，仍结合其动机和后续处境判断友善；区分未记录、目前未见与明确未发生，核对概括的时间范围和相反经历。没有数字目标、固定加减分、强制提高M或新的执行能力，也没有改动NPC输入、识破核验、成功锁定与归档机制。

## 独立审查

- Standards（phase6b_standards）：0项硬规范违规、0项可操作Fowler异味；逐项考虑12类异味，未报告机械工具已覆盖的问题。前后提示约束的是不同推断，不建议为几行文本增加抽象层。
- Spec（live_spec_review）：0项发现。补充证据依据与主体/时间限制符合工单22，保留LLM综合M及动机与处境判断，没有把单向帮助必然解释成友善。“一人的陈述”约束来源，不把观察者强行当行动者。

两轴均未编辑候选、调用真实API或把代理审查冒充人类质量标注。Tier2图索引定位后，coverage报告metadata_changed，均用固定候选源码和规格回退核验。上述零发现只涉及这六行的契约与规范，不能证明实际模型遵从。

## 程序与版本证据

根代理运行 `tests/runtime/test_judging.py` 和 `tests/runtime/test_versioned_archives.py`：51 passed，16.54秒；Ruff check与该文件format通过。JUnit位于 `artifacts/runtime/grounded-summary-prompt-regression.xml`，8542 bytes，SHA256 `fd866c2a82982b3def54fc2aba29b94dbe3d53ca5a25e8c9ca468ae52f29dbbf`。较早的416项全量回归在本补充之前，不能追改为此提交的全量结果。

本次canonical提示原始UTF-8 SHA256为 `1f691e8aaae2c750269c4b9edad85b7a9fa90b63fdded9adca694daafb15eda1`，wire提示原始UTF-8 SHA256为 `acc235449b53f474bdad0d68b93aa09751bbaf038863f8619f931e05f3e789fd`。它们不是evaluation报告的JSON指纹；真实报告须按实际发送提示判断版本。

有限真实复查范围为ZH15及自然叙述的ZH41/42，各正反顺序两次，共12次；另以两个独立20人负面初态，经公开会话观察正反顺序的首个裁判结果。原语料、旧事件、M和门槛不改。存在实质矛盾或未完成时原样登记，不补抽直至通过；工单22的关闭仍取决于实际采用的理由及分歧复核。
