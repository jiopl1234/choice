# 旧版本存档样本

`v1.sqlite3` 由固定提交 `1eba39b0e6a50de41df10fc6ce26f201f0ad2a6d` 的应用通过公开 HTTP 生成：一个进行中事件、一个普通失败完整档案，含各自人物、带来源的记忆、事实、评价与候选绑定。两个事件保存并暂停，没有真实模型请求。

`v1.json` 记录数据库 SHA-256、来源提交和关闭前公开完整视图。有限视图的权限规则仍由应用执行。旧格式没有完整提示/评价版本信息，迁移应记录未知，不能把当前版本或当前配置倒填为旧版本的真实出处。

重新生成另一个样本（不要覆盖本样本或用户存档）：

```powershell
git archive --format=zip --output=artifacts/runtime/archive-v1-source.zip 1eba39b0e6a50de41df10fc6ce26f201f0ad2a6d
Expand-Archive -LiteralPath artifacts/runtime/archive-v1-source.zip -DestinationPath artifacts/runtime/archive-v1-source
.venv\Scripts\python.exe -X utf8 tests/support/build_legacy_archive.py --source artifacts/runtime/archive-v1-source --destination artifacts/runtime/rebuilt-v1.sqlite3
```

导出目录必须是指定提交的未修改内容。生成器只调用旧应用的入场、快照、暂停和保存接口，并在外部模型边界提供明确固定响应，不直接插入数据库或修改世界状态。重新生成会有新的随机事件身份，因此不要求文件字节与现有样本相同；迁移测试使用已提交样本及其校验值。

测试应复制数据库至各自临时目录，不能原地迁移此样本。运行产生的 `.lock`、WAL 与 SHM 是临时运行文件，不是样本内容。
