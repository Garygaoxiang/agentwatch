# CLAUDE.md — AgentWatch 私人定制维护说明

> 本文件供 Claude Code 在本仓库工作时阅读。记录了用户的私人定制、git 结构和维护流程。
> 用户（Gary）会在有需求时请 Claude 帮忙更新定制，请先读完本文件再动手。

## 项目是什么

AgentWatch：为 Claude Code 打造的手表提醒工具。通过 Claude Code 的 6 个 hooks 捕获事件，
经 Bark 推送到手机 / Apple Watch / 安卓手环。纯 Python 标准库，零额外依赖。

- 上游作者仓库：https://github.com/dongxutang918-afk/agentwatch
- 用户的 fork：https://github.com/Garygaoxiang/agentwatch （GitHub 用户名：Garygaoxiang）
- 用户其实是本项目的贡献者（提过 guard-mode / away-mode / pushover-ntfy 等 PR）。

## Git 结构（重要）

```
本地 F:\agentwatch
├─ origin   → github.com/Garygaoxiang/agentwatch     (用户 fork，放定制)
└─ upstream → github.com/dongxutang918-afk/agentwatch (作者，拉更新用)

分支：
├─ main       → 跟 upstream/main（作者主线，别在这里放定制）
└─ my-custom  → 跟 origin/my-custom（★用户全部私人定制都在这个分支，日常停留在此）
```

- 认证：Windows Git Credential Manager 已永久保存，推送无需再登录。
- **维护铁律**：定制只放 `my-custom`。绝不在 `my-custom` 上直接 pull 作者 main，
  也别指望 GitHub 网页的 "Sync fork"（它只同步 main）。同步作者更新用下方 merge 流程。

### 同步作者更新（不会覆盖定制）
```
git -C F:\agentwatch fetch upstream
git -C F:\agentwatch checkout my-custom
git -C F:\agentwatch merge upstream/main    # 有冲突就解决
git -C F:\agentwatch push
```

### 备份定制到云端
```
git -C F:\agentwatch add -A
git -C F:\agentwatch commit -m "说明"
git -C F:\agentwatch push
```

## 已做的私人定制（都在 my-custom 分支）

commit `a6a6e51` — 涉及 7 个文件：

1. **修仙版人格包**（`persona.py`）
   - 新增原创主题 `cultivation`（显示名「修仙版」），当前已启用。
   - 全部原创、规避版权：无任何小说人物/专有名词，只用通用修仙意象（炼丹、洞府禁制、
     传讯玉简、走火入魔等）。AI 自称「弟子」，称呼用户为「**道友**」。
   - 同时给 `THEME_NAMES` / `THEME_ORDER` / `PERSONAS` 三处都加了该主题。

2. **通知标题带项目名前缀**（`event_parser.py` + `message_builder.py`）
   - `event_parser.extract_project()` 从 hook 事件的 `cwd` 取目录名。
   - `build_message(project=...)` 给标题加 `【项目名】` 前缀，区分多项目同时运行。
   - 动态：哪个项目目录触发 hook 就显示哪个名字，无需配置。

3. **状态徽标 + 拆分「等你输入」状态**（`classifier.py` + `message_builder.py` + `policy.py`）
   - `message_builder.STATE_BADGES`：每种交互状态加醒目 emoji 前缀，一眼可辨：
     🔴 需要批准(yes/no/选项) · 💬 等你回复/输入 · 🟡 需要注意 · ✅ 项目完成 ·
     ⏳ 疑似等待 · ⚠️ 危险 · 🛡️ 拦截 · 🧭 跑偏 · ❗ 失败 · 🚫 拒绝
   - 新增 `input_required` 事件类型：把「等你打字回复/继续输入」从「批准 yes/no」中拆出。
     classifier 用 `_INPUT_KEYWORDS_*`（如 "waiting for your input"）优先识别。
   - `policy.py`：`input_required` 纳入可推送 + Away 模式关键事件穿透。
   - 6 个人格包都补了 `input_required` 文案。

4. **CLI 小修**（`cli.py`）
   - `persona set` 的可选主题改为动态读取 `_VALID_THEMES`（原来硬编码，会拒绝新主题）。
   - `persona test` 新增支持 `input` / `attention` 预览。
   - store.py 的 pending action 里存了 `project`，供审批超时后台推送带项目名。

标题最终格式：`{徽标}【{项目名}】{修仙风标题}`，例：`🔴【garyg】候道友开阵`

## 环境与运行

- Windows 11，Python 3.13（venv 在 `F:\agentwatch\.venv`）。
- agentwatch 以可编辑模式安装（`pip install -e .`），**改代码即时生效**，
  但 **Claude Code 的 hook 进程要新开会话才重新加载**。
- CLI：`F:\agentwatch\.venv\Scripts\agentwatch.exe <命令>`
- 配置：`config.json`（**被 gitignore，含 Bark key，绝不提交/上传**）。
  当前 Bark 已配好、persona = cultivation。

### 常用命令
```
.venv\Scripts\agentwatch.exe doctor                    # 健康检查
.venv\Scripts\agentwatch.exe persona set cultivation   # 切修仙版
.venv\Scripts\agentwatch.exe persona test input        # 预览「等你回复」文案
.venv\Scripts\agentwatch.exe simulate permission-request
```

## Windows 平台坑（已踩过，注意）

- 官方 `install_claude_hooks_windows.ps1` 有 bug：在 PS 5.1 下会把 `settings.json`
  写成**空 hooks + 带 UTF-8 BOM**，导致 `agentwatch doctor` 报 "unparseable settings"。
  正确做法：用 Python 读写 `~/.claude/settings.json`（`utf-8-sig` 读、`utf-8` 无 BOM 写），
  写入 6 个 hooks，命令形如 `"F:\agentwatch\.venv\Scripts\python.exe" -m agentwatch.cli hook --event <Event>`。
- PowerShell 管道给原生程序传 stdin 常带 BOM/编码问题；测试 hook 时用 Python subprocess
  直接喂 UTF-8 字节更可靠。
- 控制台中文乱码只是 GBK 显示问题，不影响真实推送；预览用 `[Console]::OutputEncoding = UTF8`。

## 给未来 Claude 的提醒

- 用户用中文交流。
- 改定制前先 `git -C F:\agentwatch status` 确认在 `my-custom` 分支。
- 改完记得测试（simulate / persona test），再 commit + push 到 origin 备份。
- 人格文案保持原创、规避版权。
- 不要把 `config.json`、`logs/` 纳入提交。
