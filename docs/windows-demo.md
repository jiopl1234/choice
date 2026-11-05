# Windows 启动与 20 人事件演示

本文给出在 Windows 上从零启动游戏、进入约 20 人的日常事件并干净关闭的最小有序步骤，对应工单 23 的“可重复的启动与演示说明”。命令均来自仓库现有脚本（`scripts/setup.ps1`、`scripts/start.ps1`、`tools/run_game.py`）。

**验证状态。** 编写时只有 Linux 机器、没有 Godot，也没有真实模型凭证。文中每条命令末尾标注验证情况：

- 【Linux 已验证】在 Linux 上实际执行并得到所述结果（后端、启动器、报告工具这类与平台无关的部分）。
- 【未在本机验证】涉及 PowerShell、Windows 路径、Godot 窗口或真实模型，**没有被执行过**。

本文不表示 Windows 上的完整演示已经被执行。第一次在 Windows 上照做时，请把任何偏差记入 [验证清单](validation-walkthrough.md) 的“问题”栏。

## 0. 先决条件

| 项 | 要求 | 说明 |
|---|---|---|
| 系统 | Windows 10/11 x64，PowerShell | 既有试点在 Windows 11 上完成 |
| uv | 已安装，`uv --version` 可运行 | <https://docs.astral.sh/uv/>；Python 3.12 由 uv 提供，无需另装 |
| Godot | 官方 4.7.2 stable Windows x64 | 实际渲染需要可用的显卡驱动；下载官方 `godot-builds` 发布页的 ZIP 并核对发布页给出的校验值（验收记录里 4.7.2 ZIP 的 SHA-256 为 `731980f9608d61333e5baf54a2ef17210acc7a538446c0cb9969f002aca1e953`，以官方页面为准） |
| 真实模型（仅 live） | Jev 与通用 LLM 两套完整配置 | 见第 3 步；只有 `unconfigured`/场景回放时不需要 |

## 1. 创建 Python 环境

在仓库根目录的 PowerShell 中：

```powershell
.\scripts\setup.ps1
```

脚本会在缺少 `.venv` 时运行 `uv venv --python 3.12 .venv`，随后 `uv sync --locked --extra dev`，依赖严格按 `uv.lock` 安装。

- 在 Linux 上以等价的 `uv sync --locked --extra dev` 验证为 `Checked 43 packages`，`uv.lock` 可被 `--locked` 接受。【Linux 已验证】
- `setup.ps1` 本身（PowerShell、`.venv\Scripts\python.exe` 路径）。【未在本机验证】

## 2. 放置 Godot

把 Godot 解压到仓库内不入库的 `.tools\godot\`，使其中存在 `Godot_v4.7.2-stable_win64_console.exe`（启动器只自动发现文件名匹配 `Godot*_console.exe` 的文件，取排序最后一个）：

```powershell
New-Item -ItemType Directory -Force .tools\godot | Out-Null
# 把 ZIP 中的 Godot_v4.7.2-stable_win64.exe 与 Godot_v4.7.2-stable_win64_console.exe 放入 .tools\godot\
```

也可不放进仓库，每次用 `-Godot` 指定，或设置环境变量 `CHOICE_GODOT`：

```powershell
.\scripts\start.ps1 -Godot 'C:\Tools\Godot\Godot_v4.7.2-stable_win64.exe'
```

- 查找顺序：`-Godot`/`CHOICE_GODOT` → `.tools\godot\Godot*_console.exe` → PATH 中的 `godot`/`godot4`。指定路径不存在时直接报 `Godot executable not found`。在 Linux 上用假的可执行文件验证了“给出路径则通过、未给出则报错”两个分支。【Linux 已验证】
- 真实 Godot 4.7.2 能否加载本项目、导入资源。【未在本机验证】（仓库的既有验收记录称此前在 4.7.2 Windows 上通过。）

## 3. 配置 `.env`

```powershell
Copy-Item .env.example .env
notepad .env
```

`.env` 已被 Git 忽略。**不要把密钥粘贴到聊天、命令行参数、截图或日志中**；也不要运行会打印 `.env` 内容的命令（例如 `Get-Content .env`、`env`/`Get-ChildItem Env:` 之后截图）。启动器自己不显示配置值。

| 目的 | `.env` 中的设置 |
|---|---|
| 只看界面、不调用任何模型 | `CHOICE_AI_MODE=unconfigured`（模板默认值） |
| 真实模型演示 | `CHOICE_AI_MODE=live`，并填满 `CHOICE_JEV_API_KEY`、`CHOICE_JEV_BASE_URL`、`CHOICE_JEV_MODEL`、`CHOICE_LLM_API_KEY`、`CHOICE_LLM_BASE_URL`（须包含 `/v1` 之类前缀，适配器会追加 `/chat/completions`）、`CHOICE_LLM_MODEL` |

其余数值项（并发、超时、窗口、上下文）见 [供应商限额](provider-limits.md)。需要与 2026-10-15 试点同条件对照时，对照该试点 JSON `fixtures/evaluation/live-main-pilot-summary.json` 的 `provider_config`，其中记录了当时的超时 90 秒、并发 4、请求窗口 180/60 秒等；本文不替你设定这些值，也不声称默认值等同试点配置。

**配置不完整会静默降级。** `live` 但任一供应商缺项时，后端把模式回报为 `unconfigured`，人物只会等待、不请求模型。这一点在 Linux 上用空密钥验证：`/health` 返回 `"ai_mode":"unconfigured"`，进入 20 人事件后 `/v1/usage` 为 0 条。【Linux 已验证】启动后务必在界面顶部的连接状态确认出现“真实模型”，而不是“模型尚未配置，人物等待 AI”。

shell 中已设置的同名环境变量优先于 `.env`（启动器用 `load_dotenv(override=False)`）。若上一次会话在同一个 PowerShell 里设置过 `$env:CHOICE_AI_MODE`，先 `Remove-Item Env:CHOICE_AI_MODE`。

## 4. 预检

```powershell
.\scripts\start.ps1 -Check
```

期望输出 `Ready: Python 3.12, Godot <文件名>` 与“AI configuration values are not displayed”。缺依赖时提示 `Run scripts/setup.ps1 first.`。启动器逻辑在 Linux 上以假 Godot 验证为输出 `Ready: …`、返回 0。【Linux 已验证】PowerShell 包装与真实 Godot 路径。【未在本机验证】

可选的离线界面冒烟（临时存档，强制 `unconfigured` 并丢弃所有供应商变量，不会产生模型调用）：

```powershell
.\scripts\start.ps1 -Smoke
.venv\Scripts\python.exe tools\run_game.py --smoke --scenario crowd-success
```

后者用固定模型替身跑完 20 人的移动、对话、配送与成功，界面标明“开发验证模式 · 固定模型替身”。【未在本机验证】（需要 Godot；Linux 上无 Godot。）

## 5. 启动并进入 20 人事件

```powershell
.\scripts\start.ps1
```

启动器会：选一个空闲回环端口、生成一次性会话凭证、以 `python -m choice` 启动后端，再启动 Godot。保存默认在 `data\choice.sqlite3`，日志在 `artifacts\runtime\backend.log` 与 `godot.log`（**每次启动都会覆盖**，需要保留请见第 8 步）。

在 Linux 上以假 Godot 走完整的启动器路径：后端起来、`.env` 被读取（`.env` 写 `CHOICE_AI_MODE=fixture` 后 `/health` 回报 `fixture`）、`CHOICE_DB_PATH` 环境变量被尊重、假客户端通过本次凭证调用 `/health`、入场 20 人事件和 `shutdown`，随后启动器返回 0 且后端日志出现 `Application shutdown complete`；假客户端的环境里只有 `CHOICE_API_URL` 与 `CHOICE_SESSION_TOKEN` 两个 `CHOICE_` 变量，`.env` 里的密钥没有传给客户端。【Linux 已验证】

Godot 窗口（1440×900）打开后：

1. 顶部状态显示“本地世界已连接”。
2. 左侧“可进入的事件”中点击 **街坊们的午后茶歇**（卡片上写“20 位人物 · 首次进入后保存”）。其余 8 个候选人数较少，不是本次演示目标。
3. 场景载入后，中间庭院应出现 20 个人物标记；顶部 M 栏显示 `M 51.0 · 成功 ≥ 80.0 / 失败 ≤ 20.0 · 观察中`（初始 M 和阈值来自模板 `street-tea-break` v1.2）。
4. 顶部连接状态文字：live 应显示“真实模型”；`unconfigured` 显示“模型尚未配置，人物等待 AI”；固定替身显示“开发验证模式 · 固定模型替身”。

入场路径（目录、入场请求、20 个 NPC、`ai_status`）的后端部分在 Linux 上直接验证过：`POST /v1/events {"template_id":"street-tea-break"}` 返回标题“街坊们的午后茶歇”、20 个 NPC、`foreground`、未暂停。【Linux 已验证】Godot 窗口中的点击与显示。【未在本机验证】

## 6. 演示脚本（约 10–15 分钟，live）

本节所有 Godot 交互 【未在本机验证】。

观察与干预的具体步骤、通过条件和证据位置见 [V01–V15 验证清单](validation-walkthrough.md)。最短的一次演示可以这样走：

1. 保持“有限观察”，等待 1–2 分钟，观察人物自行移动与对话，右侧下拉“眼前的声音/生活记录/社会往来/环境与生活/评分依据”各看一页。
2. 点击一个人物，再勾选“完整信息”，查看其记忆、需要与关系；切回“有限观察”，私有内容应立即消失。
3. 在右下“提交意图”文本框写一个合法请求，例如“把两份茶送到自助饮水桌”，点“提交意图”；观察排队、规划、执行、完成状态。
4. 点“暂停全部事件”，确认时钟停止；再点“继续全部事件”。
5. 从左侧切到另一个事件再切回，确认回到同一事件。
6. 点“保存并退出”。
7. 重新运行 `.\scripts\start.ps1`，在左侧“已经发生的生活”里重新进入同一事件：时钟应停在退出时刻并显示“等待继续”，人物、记忆与 M 保持原值，点“继续全部事件”后才推进（关闭恢复）。
8. 若该事件已成功，再次进入应显示“成功已锁定”且时钟继续走（成功后再进入）；若要演示失败档案，另用独立存档按 [验证清单](validation-walkthrough.md) V04 的构造条件制造普通失败，再进入时应为“失败归档 · 只读”且没有提交意图入口。这两项都需要真实模型并可能无法在一次演示内触发，记录实际结果即可。

## 7. 关闭

首选方式：窗口内点 **保存并退出**，界面出现“全部事件已保存并暂停。”，Godot 关闭，启动器随之返回；PowerShell 提示符回来即表示后端已保存并退出。（窗口交互与提示符返回 【未在本机验证】）

其他情形：

- 在 PowerShell 按 `Ctrl+C`：启动器捕获中断，先请求后端保存关闭，必要时仅结束自己启动的进程树。
- 直接关闭 Godot 窗口或杀掉进程：不会得到“已保存”确认，由后端存活检测在心跳停止约 15 秒（默认租约）后暂停世界；重新启动不会补算现实中流逝的时间。
- 不要手动结束 `python.exe`；若端口或存档仍被占用，先确认没有遗留的 `choice` 进程，再启动。

后端的保存关闭路径（`/v1/session/shutdown` → `{"saved":true}` → 进程自行退出，`.lock` 随后释放）在 Linux 上验证过。【Linux 已验证】`taskkill` 兜底、窗口关闭与 Ctrl+C 在 Windows 的行为。【未在本机验证】

重新开始一局：失败的事件无法重试，成功的会保留。要从头开始，请换一个存档而不是删除失败档案：

```powershell
$env:CHOICE_DB_PATH = 'data\demo-02.sqlite3'
.\scripts\start.ps1
```

（启动器只在 `CHOICE_DB_PATH` 未设置时才使用默认的 `data\choice.sqlite3`；在 Linux 上验证过该变量被采用。【Linux 已验证】）

## 8. 保存证据

退出后立即复制（下一次启动会覆盖日志）：

```powershell
$run = "artifacts\runtime\demo-$(Get-Date -Format yyyyMMddTHHmmss)"
New-Item -ItemType Directory -Force $run | Out-Null
Copy-Item artifacts\runtime\backend.log, artifacts\runtime\godot.log $run
Copy-Item data\choice.sqlite3 $run\world.sqlite3
```

截图用 Godot 窗口截图（或 `Win+Shift+S`）存入同一目录。`artifacts\` 与 `data\` 不入库；不要提交 `.env`。

逐 NPC 的行动归属可对存档副本只读审计，无需服务凭证：

```powershell
.venv\Scripts\python.exe tools\npc_action_audit.py $run\world.sqlite3
```

输出每个事件“N 人中至少一次被采用的行动 M 人”及无被采用行动的 NPC。该字段只存在于本次改动之后写入的记录里；在更早版本下产生的存档会全部显示为“无 npc_id”。工具在 Linux 上对离线 fixture 会话和旧版 `fixtures/archives/v1.sqlite3` 验证过；**尚未用过真实模型会话**。【Linux 已验证（仅 fixture）】

## 9. fixture 模式与 live 模式

| 想做什么 | 做法 | 能证明什么 |
|---|---|---|
| 看界面，不调模型 | `.env` 保持 `CHOICE_AI_MODE=unconfigured`，运行 `.\scripts\start.ps1` | 界面与存档流程；人物不会行动，M 保持待评估。不是完整游戏体验 |
| 离线 20 人完整界面回放 | `.venv\Scripts\python.exe tools\run_game.py --smoke --scenario crowd-success`（或 `crowd-failure`；加 `--capture <png>` 渲染并截图） | 20 人会话的程序组合；模型为标记的固定替身，不代表 AI 质量 |
| 离线 20+3 负载观测（无 Godot） | `.venv\Scripts\python.exe tools\capacity_report.py --fixture --duration 20` | 调度/采样流程；Linux 已验证（短时 4 秒），报告含逐 NPC 行动小节 |
| 真实模型 | `.env` 设 `CHOICE_AI_MODE=live` 且两套配置完整，运行 `.\scripts\start.ps1` | 真实行为；产生费用，按 [费用说明](provider-pricing.md) 估算 |

**不要把 `.env` 里的 `CHOICE_AI_MODE=fixture` 当作离线可玩模式。** 它让后端使用空的开发脚本：Linux 上入场 20 人事件后，每个决策都以 `invalid_response` 失败（脚本耗尽），无人行动。【Linux 已验证】离线回放请用 `--scenario`，那是 `tools/ui_scenario.py` 提供的完整脚本替身。

切换步骤：

1. 先正常退出当前会话（第 7 步）。
2. 改 `.env` 中的 `CHOICE_AI_MODE`（以及 live 所需的 6 个配置项），并清掉 shell 里同名的环境变量。
3. 若不想让两种模式共用同一存档，设置新的 `CHOICE_DB_PATH`。同一存档在不同模式间切换会触发“模型标签变化/需要明确选择”之类的版本保护，界面会显示“采用当前模型继续”，属预期行为（见 [版本与档案](versioned-archives.md)），但会使演示变得复杂。
4. 重新 `.\scripts\start.ps1`，在界面确认第 5 步的状态文案；也可在启动前用 `-Check` 复核。

## 10. 常见问题

| 现象 | 处理 |
|---|---|
| `Run scripts/setup.ps1 first.` | 先执行第 1 步 |
| `Godot executable not found` | 第 2 步；或加 `-Godot` |
| `Missing dependencies: …` | 重新 `.\scripts\setup.ps1` |
| `Backend did not start. See …\backend.log` | 看 `artifacts\runtime\backend.log` 末尾；常见原因是存档被另一进程占用（同一 SQLite 只允许一个权威会话） |
| 连接状态一直是“模型尚未配置” | live 配置缺项，见第 3 步的静默降级说明 |
| 一直在“等待”但 live 已配置 | 查看 `backend.log` 的失败分类；密钥错误通常是 401/403，已在日志里分类而不打印密钥 |

## 11. 本文未覆盖

- 真实 Windows 上从头到尾的一次执行记录：尚无。
- 约一小时容量基准、玩家干预、成功后回访、普通失败与识破失败的真实 Godot 观察：见 [验证清单](validation-walkthrough.md)，其中逐项标注 2026-10-15 试点没有运行到的部分。
