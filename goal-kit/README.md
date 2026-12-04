# goal-kit · 给 WorkBuddy 装一个 `/goal` 长跑模式

桌面端没有原生 `/goal`（`app.asar` 里 0 命中，引擎里虽有 `GoalService` 但入口未暴露）。这个包用 **Stop 钩子**把"停"接管：目标没收敛就继续下一轮，最多 `max_rounds` 轮。

纯 Python 标准库，零依赖。当前版本 1.25.0。

## 快速开始（5 分钟）

前置：`goalkit setup`（钩子 + 注入器 + 守护），**不需要**先配监视目录——会从会话记录自动解析当前项目路径。

1. **开目标**（任意项目目录）
   ```
   /goal 把 12 个页面的表单抽成统一组件，全部通过类型检查
   ```
   先出草案；回「开始」后建 `GOAL.md`、建任务镜像、开跑。加 `--now` 跳过确认。
2. **看进度**（自动刷新，不用管）
   - 输入框工具栏胶囊：`◐ 第 5 轮 · 7/7`，**跟随当前会话所属项目**切换（≤2 秒），无目标时不显示
   - WorkBuddy 任务栏图标上的进度条
   - 任务面板里的 ☐/☑ 列表（要展开才看得到）
   - 每轮聊天里的一行 `◐ … · 7/50 · 3 项待办`
3. **收口**：验收项全勾 + 证据对得上 → 钩子写 `status: done`，胶囊自动消失。想看总结：`/goal status`。
4. **中途调整**：`/goal pause` / `resume` / `tasks` / `add <一条验收项>` / `clear`。

面板没出现？先 `goalkit panel --auto --once` 看它扫到了什么。

## 文档地图

| 想知道 | 看 |
| --- | --- |
| 怎么装、怎么用 | 快速开始 / 安装 / 命令入口 |
| 目标进度显示在哪 | 目标追踪 UI（任务镜像）/ 目标追踪面板（窄条 + 任务栏） |
| 会不会误触发 | 用户级安装：会不会误触发 |
| 中断、重开、做完了没落盘 | 中断了会怎样 |
| 账本每段写什么 | 账本结构 |
| 为什么它拦得住 | 一轮发生了什么 / 十条护栏 |
| 出错怎么查 | 看状态 / 干跑 / 体检 |
| 和 Claude Code、Codex、Pi、Hermes 比 | 外部怎么做的，我们借了什么 |
| 为什么 v1.10.0 这么改 / 回放数据 | `docs/IMPROVEMENT-PLAN-2026-11-26.md` |
| 它有哪些坑 | 已知限制 |

版本索引（细节都在对应章节）：

| 版本 | 主要变化 |
| --- | --- |
| v1.25 | 跨会话总轮次封顶（`max_total_rounds`）、过期自动暂停、`goalkit resume` |
| v1.24 | 指针按会话 ID 拆分，根治多窗口串台；中文路径 mojibake 修复 |
| v1.23 | 运行记录审查 14 项修复：索引落盘、信任门、verify 预算、守护退避 |
| v1.18 | 统一视图模型、配置 v2、setup/teardown、多窗口注入、doctor 覆盖展示面 |
| v1.18.1 | 守护进程：面板/注入器掉线自动重启，记录退出码 |
| v1.22 | 全面重构：XSS 转义、pid 创建时间校验、索引预筛（23.7 s→1 s）、模块拆分、JS 外置 |
| v1.21 | 会话指针：钩子每轮写 cwd，切对话不再串项目 |
| v1.20.1 | 恢复悬浮任务清单（向上展开、全文换行、超高滚动） |
| v1.20 | 目录自动解析：会话记录里的 cwd 优先，`--watch` 变可选 |
| v1.19 | 只看输入框胶囊：窄条默认停用、去掉重复悬浮卡、切换对话 2 秒内同步 |
| v1.17 | `goalkit inject`：把进度注入输入框工具栏（CDP） |
| v1.16 | 高 DPI 清晰渲染 + 阿里系字体 + 环形进度图标 |
| v1.15 | 面板可视化配置（`--config` / 右键）+ 配置热加载 |
| v1.14 | 面板 `--auto` 自动出现、`--install` 开机自启、单实例 |
| v1.13 | 底部窄条 + 任务栏进度 + `panel --json` |
| v1.12 | 任务镜像、胶囊 `systemMessage`、`/goal tasks` |
| v1.11 | 模块拆分、pytest/CI、git、可复现打包 |
| v1.10 | 基线轮、账本游标、单段化、`strict_close` |

## 组成

| 文件 | 作用 |
| --- | --- |
| `commands/goal.md` | `/goal <目标>`：先出草案 → 确认后建账本 |
| `skills/goal/SKILL.md` | 剧本：每轮推进一格，用证据换勾选 |
| `hooks/goal_gate.py` | 入口：argv 分发 + Stop 主流程 |
| `hooks/gk_core.py` | 判定：定位账本、八道闸门、理由、落盘 |
| `hooks/gk_ops.py` | 执行：验收命令、逐条 verify、工作目录 |
| `hooks/gk_report.py` | 报告：`--status` / `--check` / `--doctor`（含 `--live`） |
| `hooks/gk_ledger.py` | 账本解析：frontmatter、勾选项、证据匹配、路径归一化 |
| `hooks/gk_state.py` | 状态与 transcript：锁、读写、增量解析、动作归类 |
| `hooks/gk_cli.py` | `goalkit` 子命令入口（只做参数翻译） |
| `hooks/gk_archive.py` | `goalkit archive`：多段账本合并成单段 |
| `hooks/gk_panel.py` | `goalkit panel`（可选）：底部窄条 + 任务栏进度；v1.19 起默认不启动 |
| `bin/goalkit` · `bin/goalkit.cmd` | 加进 PATH 就能直接 `goalkit status` |
| `templates/GOAL.md` | 账本模板 |
| `install.py` | 安装 / 卸载 / dry-run（13 个文件） |
| `tests/selftest.py` | 场景自测，不需要 WorkBuddy 就能验 |
| `tests/test_pytest.py` · `tests/test_units.py` | pytest 入口与纯函数单测（94 项） |
| `build.py` | 打 zip（排除缓存/状态，版本取 pyproject） |
| `plugin/` | 插件形态，见其 README |

## 两处作用域：都叫 `.workbuddy`

| | 项目级 | 用户级 |
| --- | --- | --- |
| 配置根 | `<项目>/.workbuddy/` | `~/.workbuddy/` |
| settings | `.workbuddy/settings.json` | `~/.workbuddy/settings.json` |
| `/goal` 命令 | `.workbuddy/commands/goal.md` | `~/.workbuddy/commands/goal.md` |
| 技能 | `.workbuddy/skills/goal/SKILL.md` | `~/.workbuddy/skills/goal/SKILL.md` |
| 钩子 | `.workbuddy/hooks/*.py`（9 个） | `~/.workbuddy/hooks/*.py`（9 个） |
| 生效范围 | 该目录及其子目录 | 所有项目 |

> 项目里的 `.workbuddy/` 同时也是记忆目录（`.workbuddy/memory`），所以配置根和它同处一处，不会多出一个目录。
> `.codebuddy/` 是 CodeBuddy CLI 的旧默认：doctor 会同时检查，但新装请用 `.workbuddy`；需要旧位置就 `--root .codebuddy`。

**两处都装也不会打架**：用户级副本在检测到项目级已注册时自动让位（`is_user_scope_copy` + `project_hook_present`），项目级优先。`--doctor` 仍会提示重复注册，方便你清理。

## 什么时候被触发

不是定时，是**每次"回答结束"触发一次**。链路：

```
宿主判定本轮结束 → 读 settings.hooks.Stop → Git Bash 起 python3
   → stdin 收到 {session_id, transcript_path, cwd}
   → 脚本读 GOAL.md + .goal-state/ + transcript
   → stdout 输出 {"decision": "block", "reason": ..., "systemMessage": ...}
   → CLI 解析成 preventContinuation，把 reason 注入上下文
   → 模型继续干活 → 再次结束 → 再触发
```

三个入口都能起效：

| 入口 | 怎么用 |
| --- | --- |
| `/goal <目标>` | 建账本、出草案、等你确认 |
| 技能自动加载 | 说"跑到收敛 / 别提前收工"，`skills/goal` 按 description 命中 |
| 直接写 `GOAL.md` | 手写也行，钩子只认文件，不认你怎么建的 |

## 中断了会怎样

| 情形 | 现在的行为 | 风险 |
| --- | --- | --- |
| 同会话中断后 `/resume` | `.goal-state` 还在，计数接着走 | 无 |
| 关掉重开，账本 `stale_after_hours`（默认 72h）内更新过 | 自动接管，本会话轮次从 0 起算，累计轮次继续累加 | 符合预期——这就是"继续" |
| 账本超过 72h 没动 | **自动暂停**（`status: paused` + `paused_by: stale`）并在自动记录里写明；`goalkit resume` 一条命令恢复 | 无；胶囊会显示 ⏸，不会静默消失 |
| 换账号 / 换会话继续同一目标 | 在**同一项目目录**发消息即可；账本按目录接管，本会话轮次从 0 起算，累计继续 | 换账号不共享会话（conversation-id 属于账号），但目标不受影响 |
| 干到一半被打断，账本没记 | 新会话看到"未勾选"，仍会要求继续 | 可能重做；靠 3 轮无进展熔断止损 |
| 活干完了但没落盘 | 同上，要求补证据 / 勾选 | 需要补 `done`，否则下一轮还会被拉回 |
| 无关对话，但项目里有**新鲜**的 active 账本 | **会接管** | 剩余风险：钩子看不见"你这句话是不是在说这件事" |

最后一行是唯一还会误驱动的场景。缓解手段：任务结束就写 `status: done`、临时 `touch .goal-state/STOP`、或把 `stale_after_hours` 调小。没有做"用对话内容猜意图"的匹配——误判的代价比收益大。

## 用户级安装：会不会误触发

用户级 = 所有项目、每次"回答结束"都会起一次钩子。所以真正的防线是**动手前的四道判断**，任一不满足就静默退出、输出 0 字节、不改任何文件：

| 顺序 | 判断 | 不满足时 |
| --- | --- | --- |
| 1 | cwd 或上层 4 级能找到 `GOAL.md` / `GOALS/*.md` | 放行，零动作 |
| 2 | frontmatter 能解析 | 放行 |
| 3 | **归属成立**：有 ≥1 个验收项，且有 `goalkit: 1` 或 `goal:` 字段 | 放行，且**不写 `done`** |
| 4 | `.goal-state/STOP` 不存在 | 全部放行 |

第 3 条是专门防"别人的 `GOAL.md`"：没有验收项的笔记、没有 `goal:` 标记的清单，一律不接管、不改写。

其他误触发面：

| 场景 | 现在的行为 |
| --- | --- |
| 项目级也装了 | 用户级自动让位（`is_user_scope_copy`） |
| `disableAllHooks` / `allowManagedHooksOnly` | 钩子根本不执行；`--doctor` 报红 |
| 账本 `status` 不是 `active` | 放行 |
| 想临时全停 | `touch .goal-state/STOP` |

唯一不可避免的成本：即使不接管，每次回答结束仍会起一个 Python 进程，约 85–100 ms。

## 安装

```bash
python3 install.py --scope project --dry-run
python3 install.py --scope project
python3 install.py --scope user
```

参数只有这几个：

| 参数 | 可选值 | 说明 |
| --- | --- | --- |
| `--scope` | `project` / `user` | 装到哪一层。**只认这两个词**，传项目名会直接报错 |
| `--dir` | 路径 | `project` 时的具体项目目录，默认当前目录 |
| `--root` | 路径 | 直接指定配置根，覆盖 `--scope` / `--dir` 的推导 |
| `--dry-run` | — | 只打印计划，不写文件 |
| `--purge` / `--purge-goal` | — | 卸载时删状态 / 账本 |

三种常见用法：

```bash
cd /path/to/project && python3 install.py --scope project   # 装到当前项目
python3 install.py --scope project --dir /path/to/project   # 装到指定项目（不用 cd）
python3 install.py --scope user                             # 装给所有项目
```

`--scope` 不接项目名——项目是谁由 `--dir` 决定。想指定一个完全自定义的落点，用 `--root /abs/path`。

装完先体检，再干活：

```bash
goalkit panel --install --watch <你的项目父目录>   # 可选：装目标面板（底部窄条 + 任务栏进度）
goalkit panel --config                            # 之后随时可视化改配置
python3 hooks/goal_gate.py --doctor
/goal 把这 12 个页面的表单抽成统一组件，全部通过类型检查
```

## 账本结构

| 段 | 回答什么 | 谁写 |
| --- | --- | --- |
| `## 验收项` | 什么算完成，每条能被证据回答是/否 | 人 / `/goal` |
| `## 归档` | 历史轮次：一行一轮（标题 + 日期 + 结论），不放勾选框 | 人 |
| `## 边界` | 不许破坏什么 | 人 / `/goal` |
| `## 不可达成` | 什么情况该停手 | 人 / `/goal` |
| `## 迭代策略` | 失败后怎么换路 | 人 / `/goal` |
| `## 证据` | 凭什么说完成了 | 每轮 |
| `## 自动记录` | 机器看到的动作 | 钩子 |
| `## 任务映射` | `- [T3] 验收项 1`，任务覆盖率 | 可选 |
| `## 下一步` | 当前唯一动作 | 每轮 |

字段：

```yaml
goal: 一句话目标
status: active          # active | paused | blocked（done 由钩子写）
closed_by: ""           # hook = 钩子核实后收口；空 = 手改
closed_at: ""           # 钩子收口时写日期
paused_by: ""           # stale / budget：自动暂停的原因（goalkit resume 清除）
max_rounds: 50          # 单会话轮次上限（换会话重置）
max_total_rounds: 0     # 跨会话累计上限，0 = 不限；到顶自动暂停
used: 0                 # 本会话轮次（钩子维护）
total_used: 0           # 累计轮次（钩子维护）
no_progress_limit: 3    # 连续 N 轮无新东西即熔断
retry_limit: 3          # 同一调用失败 N 次警告，2N 次停手
deadline_minutes: 0     # 墙钟预算，0 = 不限
stale_after_hours: 72   # 超过 N 小时没更新就不接管
strict_evidence: false  # 开启后，勾选项里的标记必须在证据里出现
strict_close: true      # 手写 status:done 会被按证据重判，不通过退回 active
strict_decomposition: false
auto_note_keep: 5       # 自动记录只留最近 N 行（0 = 全留）
workspace: ""           # 作业目录；账本在 A、产出在 B 时填 B 的绝对路径
evidence_hash: ""       # 钩子维护
stall_count: 0          # 钩子维护
```

## 一轮发生了什么

```
Agent 认为"干完了" → 准备结束
        ↓
Stop 钩子 → 找账本（cwd 向上 4 级 / GOALS/*.md）→ 读账本 + 增量读 transcript
        ↓
未收口 且 未超轮次/时间 且 本轮有真动作 且 未触发熔断
        ↓
{"decision": "block", "reason": "第 7/50 轮…缺口…边界…",
 "systemMessage": "◐ 清空 B5 文案队列 · 7/50 · 3 项待办"}
        ↓
Agent 被迫继续；用户界面同时看到一行进度
```

## 目标追踪 UI：任务镜像 + 一行胶囊（v1.12.0）

宿主那条"2 个后台任务运行中"的胶囊只认 `run_in_background` 的真实进程，**没有外部注入入口**
（`ConversationBackgroundTasks` 只由工具入参 + `terminal_update` 喂数据）。所以不复用它，
改成两个原生位置的组合，零侵入：

| 位置 | 谁写 | 形态 |
| --- | --- | --- |
| 原生任务面板 | agent 在勾选时 `TaskCreate` / `TaskUpdate` | 条目级勾选 + 进行中状态，可展开 |
| `systemMessage` | 钩子每轮 | 一行：`◐ <目标前 16 字> · 7/50 · 3 项待办` |

- 任务是**镜子**：账本仍是唯一判定依据，任务与账本冲突时改任务，不改账本。
- 验收项 ≤12 条一条建一个任务；>12 条按批建（每 10 条一组），避免面板爆炸。
- 宿主没有任务工具时**先试一次** `TaskCreate`，真报错才跳过；`## 任务映射` 没建全时，拦截理由会提醒 `/goal tasks`（`task_mirror: false` 可关）。
- 已有账本补建：`/goal tasks`（幂等，只补缺的）。
- 方案对比与可交互原型：仓库根目录 `goal-ui-proposal.html`。

## 可选：底部窄条 + 任务栏进度（v1.13–1.18，默认关闭）

任务面板在消息流里会被滚走，所以补两个"常驻但零遮挡"的显示面：

```bash
goalkit panel              # 手动：窄条 + 任务栏（默认不随开机启动）
goalkit panel --dock       # 只要底部窄条
goalkit panel --taskbar    # 只更新任务栏进度（无窗口）
goalkit panel --once       # 打印一次，立刻退出
goalkit panel --json       # 机读快照（其它渲染器复用）
goalkit panel --watch D:/作品/mind --watch D:/作品/Horror   # 多项目
goalkit panel --auto          # 有 active 目标才显示，收口后自动隐藏
goalkit panel --install --watch D:/作品 --watch D:/10_Projects   # 开机自启 + 立即拉起
goalkit panel --uninstall     # 移除自启与配置
goalkit panel --config        # 可视化设置窗（目录/任务栏/自动隐藏/刷新间隔/自启）
goalkit panel --quit          # 结束常驻面板（Esc 只是隐藏 30 分钟）
```

**可视化配置**：`goalkit panel --config`，或**右键点窄条**打开。窗内可增删监视目录（目录选择器）、
开关任务栏进度与"仅前台显示"、调刷新间隔（2–30 s）、一键装/卸开机自启，并实时预览窄条文案。
保存写 `~/.workbuddy/goalkit-panel.json`；常驻实例每个周期重读配置，**不用重启**即可生效。

| 面 | 表现 | 说明 |
| --- | --- | --- |
| 底部窄条 | 屏幕底部一行 `◐ 目标 · 7/50 · 3 项待办`，点开看清单，可拖动 | 无边框、置顶；`--auto` 有 active 目标才出现，收口后自动隐藏 |
| 任务栏进度 | WorkBuddy 图标上的进度条 + 悬停提示 | Windows 专用；多目标显示"最近驱动"的那个，数量写进提示 |

窄条上的操作：

| 动作 | 结果 |
| --- | --- |
| 左键单击 | 展开前 8 个目标/条目；再点收起 |
| 右键单击 | 打开可视化设置窗（同 `goalkit panel --config`） |
| 按住拖动 | 移动位置（本次运行有效） |
| `Esc` | 暂时隐藏 30 分钟（进程仍在，目标刷新后会再出现）；要彻底结束用 `goalkit panel --quit` |

规则与边界：

- **只读**：只读 `GOAL.md` 与 `.goal-state/`，不写账本、不参与 Stop 判定；关掉面板不影响钩子。
- **多目标**：`GOALS/` 本身串行，面板按 `last_round_at` 选"驱动中"的那个，其余用 `+N` 标出；不做合并进度（3/5 与 12/37 不可比）。
- **任务栏只认窗口**：`ITaskbarList3/4` 每个窗口一个进度值，多窗口各自显示自己的目标。
- Windows 上优先用 `ITaskbarList4`（继承 v3）；部分系统 v3 的 IID 会 `E_NOINTERFACE`，代码自动回退。
- 非 Windows：窄条可用，任务栏自动跳过。
- **自动打开**：`--install` 写一个启动项（`%APPDATA%\...\Startup\goalkit-panel.cmd`）+ 配置 `~/.workbuddy/goalkit-panel.json`，登录后以 `--auto` 常驻；没有 active 目标时不显示，有目标才出现。单实例互斥体防重复。卸载：`--uninstall`。
- 常驻实例从 `~/.workbuddy/goalkit-panel.json` 读监视目录；手动 `goalkit panel` 只看当前目录 + `--watch`。
- 启动项是纯 ASCII 的 `.cmd`（`start "" pythonw ... --auto`），中文目录只写在 JSON 配置里，避免代码页问题。

## 视觉：字体与高 DPI（v1.16.0）

窄条在 200% 缩放下会糊，根因不是字体，是**进程没声明 DPI 感知**：系统把 430×38 的窗口整体放大 2 倍。
v1.16 起在创建任何窗口前调 `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)`，再按 `device/96` 缩放全部几何、
用 `tk scaling` 对齐字号——同一个窗口在 100% / 200% 下都是原生像素渲染。

| 用途 | 字体（缺失时回退微软雅黑 UI） |
| --- | --- |
| 目标标题 | 阿里妈妈方圆体 VF |
| 轮次 / 数字 / 列表 | 阿里妈妈数黑体 |
| 辅助说明 | 阿里巴巴普惠体 3.0 55 Regular |

图标是一枚**环形进度**：灰色轨道 + 绿色进度弧 + 中心点，进度满时整圈变绿（Tk 的 360° arc 画不出来，
用整圈代替）。标题按像素宽度二分截断加省略号，不同 DPI / 字号下都不会压到右侧的 `4/50 · 7 项待办`。

验证方式：`PrintWindow` 抓窗口自身位图（本机 `ImageGrab`/BitBlt 抓不到自建 Tk 窗口），
在 200% 下检查像素边界是否锐利、文字是否溢出。

## 嵌入输入框：`goalkit inject`（v1.17.0，可选）

WorkDaddy 证明了这条路：**不改进程、不改安装包**，用 `--remote-debugging-port=9222` 连渲染进程，
`Runtime.evaluate` 挂自己的 DOM。goal-kit 用同样方式放一个小胶囊：

```bash
goalkit inject --install  # 推荐：写开机自启 + 立即拉起（常驻、断线重连）
goalkit inject            # 前台跑，每 3 秒刷新
goalkit inject --once     # 注入一次（调试）
goalkit inject --remove   # 移除注入的节点
goalkit inject --quit     # 结束常驻注入器
goalkit inject --uninstall # 删除开机自启
```

**显示规则**：只认 `status: active` 的账本——有目标执行就出现，暂停 / 阻塞 / 收口后自动消失；
注入器本身常驻（约 20 MB），WorkBuddy 没开时每 5 秒重试，端口一出现就挂上去。

| 项 | 实现 |
| --- | --- |
| 位置 | `.cr-input-toolbar__left`，与「+ / main / 允许完全访问」同一行，26px 高 |
| 内容 | 胶囊 `◐ 第 5 轮 · 7/7`；hover 出卡片：目标全文、`第 5/50 轮 · 已勾 7/7 · 证据 8 条`、全部验收项（换行不省略，超高滚动）、下一步；随项目切换 ≤2 秒更新，判不出项目就隐藏 |
| 范围 | 只显示**当前会话所属项目**的 active 目标（侧栏分组标题 → 目录名）；切到没有目标的项目自动隐藏，不会串台 |
| 隔离 | 节点前缀 `gks-`；退出或 `--remove` 只删自己的；不碰 WorkDaddy 的 `.wbs-*` |
| 兜底 | 端口不在（正常启动）→ 报错退出，底部窄条仍在 |

**安全边界**：9222 是本机调试端口，任何本机程序连上就能在渲染进程执行任意 JS（等同登录态）。
只在需要时开启，不写进开机自启；不对外暴露。宿主升级改 DOM 时挂载会失败，脚本静态退化，不破坏宿主。
注入方式借鉴 WorkDaddy（AGPL-3.0）的思路，未复制其代码。

## 统一视图与生命周期（v1.18.0）

三条展示面（`systemMessage` / 底部窄条 / 输入框胶囊）不再各拼文案：

- `hooks/gk_view.py` 输出唯一字段：`title / state / round / checked / total / left / evidence / items / segments`；
  胶囊 `第 5 轮 · 7/7`、窄条 `第 5 轮 · 7/7 · 3 待办`、预览与 `--once` 全部来自它。
- 配置升级到 v2：`{version, roots, panel:{taskbar,autohide,poll,ui}, inject:{enabled}}`；
  v1 扁平配置自动迁移；`poll` 会被解析并夹到 2–30；写入用临时文件 + `os.replace`（原子），手改坏也不会冻结面板。
- 生命周期收敛：`goalkit setup --watch D:/作品` 一次装好钩子 + 面板 + 注入器；
  `goalkit teardown` 停进程、删自启，**保留**配置与账本；`panel --uninstall` 不再删共享配置（要删加 `--purge-config`）。
- `goalkit doctor` 末尾新增“面板 / 注入器”：自启、PID 是否存活、监视目录、CDP 是否可达。
- 注入器：所有 WorkBuddy 窗口各注入一份（最多 4 个）；项目识别有 4 级锚点兜底；
  暂停/阻塞的目标在窄条上保留 30 分钟再隐藏；拖动位置写入 `panel.ui`，下次沿用。

## 守护：掉线自动回来（v1.18.1）

面板和注入器都是 `pythonw` 无窗口进程，**被外部结束或崩溃时没有任何提示**——这就是"突然不生效"的常见原因。
现在由一个守护进程统一拉起：

```bash
goalkit supervise --install    # 写自启（单个入口）+ 立即拉起
goalkit supervise --status     # 守护与子进程状态
goalkit supervise --uninstall  # 停守护及子进程、删自启
```

| 行为 | 说明 |
| --- | --- |
| 单入口 | 启动项只剩 `goalkit-supervisor.cmd`，旧的面板/注入器 `.cmd` 会被移除，避免双开 |
| 退出记录 | 子进程退出时把 exit code 写进 `goalkit-panel.log`（`supervisor: panel exited code=…`） |
| 自动重启 | 每 5 秒巡检；5 秒内连续退出会退避 8 秒再试 |
| 收摊 | `taskkill /T` 一并结束子进程；`goalkit teardown` 也会走这里 |

## 目录解析：按会话 ID，多窗口互不干扰（v1.24.0）

胶囊不再要求你预先登记“监视目录”。页面 DOM 里的 `data-conversation-id` 就是
transcript 文件名、也是钩子的 `session_id`，两条链路终于有同一个键：

```
当前选中会话的 conversation_id
   ├─ 1. 本会话指针：goalkit-current.<sid>.json       ← 钩子每轮 Stop 写，最新
   ├─ 2. 本会话 transcript 最后记录的 cwd             ← 精确，不用猜标题
   ├─ 3. （没有会话 ID 的旧页面）标题 → cwd            ← 兼容旧版本
   ├─ 4. 监视目录：项目名 → 目录                      ← 兼容老配置
   └─ 5. 都失败 → 隐藏，绝不猜
```

- **多窗口**：每个窗口读自己选中会话的 ID，各查各的指针文件，后一个 Stop 不会覆盖前一个。
- **切会话**：2 秒内跟着变，不需要先发一条消息（旧版靠侧栏标题，会滞后一拍）。
- **中文路径**：指针与 transcript 的 cwd 落盘前都过 `fix_path()`，UTF-8/GBK 弄错也能救回来；
  救不回来就不落盘，由 transcript 兜底。
- 数据来源：`~/.workbuddy/projects/<slug>/<id>.jsonl` 里的 `aiTitle` 与 `cwd`；
  **只解析元数据，不读、不记录对话内容**，全程本机只读。
- 索引 30 秒一刷、按文件 mtime 增量；单文件只读头部 32 KB（标题）+ 尾部 64 KB（最新 cwd）。
- 目录被移动/删除：本轮隐藏并记日志，下次切回自动恢复；不报错、不清数据。
- 想核对解析结果：日志里形如 `inject: 项目 -> 路径 (session-id, 1a2b3c4d)`。

## 代码结构（v1.24.0）

| 模块 | 职责 |
| --- | --- |
| `gk_consts.py` | 常量单源：端口、轮询、缓存 TTL、日志阈值 |
| `gk_lifecycle.py` | pid 文件（带进程创建时间校验）、安全停止、自启项、无窗口拉起 |
| `gk_log.py` | 日志轮转 + 一次性去重 + 吞异常留痕 |
| `gk_config.py` | v2 配置：校验迁移、原子写、按 mtime 缓存、返回深拷贝 |
| `gk_taskbar.py` | 任务栏进度与窗口置顶（Win32） |
| `gk_panel.py` | 底部窄条 UI（可选），只保留界面与采集 |
| `gk_view.py` | 目标视图模型：胶囊 / 窄条 / 预览同一口径 |
| `gk_sessions.py` | 会话 jsonl → cwd 索引（预筛 + 落盘缓存，冷扫 <1 s） |
| `inject.js` | 注入脚本（外置，带 `GKS_V` 版本号，升级不刷新页面） |
| `gk_inject.py` | CDP 注入器：解析链、轮询、按项目取数 |
| `gk_supervisor.py` | 守护：掉线重启、子进程 stderr 落盘轮转、文件锁单实例 |
| `gk_cdp.py` | 仅标准库的 WebSocket + CDP 客户端 |
| `gk_version.py` | 版本唯一来源（pyproject / plugin.json 由测试对齐） |

安全要点：注入到宿主的所有文本都经 `esc()` 转义；`taskkill` 前比对进程创建时间，对不上绝不杀；
会话索引只解析 `aiTitle` / `cwd` 两个键，不读对话内容。

## v1.23.0：运行记录审查后的修复

拿 7 个真实账本 / 161 轮 / 434 行日志对账后修的 14 项，全部有回归断言：

| 类别 | 修了什么 |
| --- | --- |
| 会话索引缓存 | `_save_disk` 在推导式里解包 `None`（1528 个会话有 288 个没 title/cwd）→ TypeError 被吞，缓存从未落盘。改为跳过 None、唯一 tmp、`ensure_ascii=True`；冷扫 21.3 s → 1.7 s，热扫 0.12 s |
| 指针 | ① 只在事件显式带 `cwd` 时写（测试/后台调用不再把生产指针改成临时目录）；② 唯一 tmp + 代理字符清洗，并发 Stop 不再 WinError 5；③ 过期不再被 `memory` 兜底，切项目 2 s 内隐藏 |
| 测试隔离 | `GOALKIT_HOME` / `GOALKIT_PROJECTS` + 进程级 `HOME`/`USERPROFILE` 全指临时目录；selftest 与 pytest 并发跑 3 轮全绿，生产 `~/.bashrc`/指针/日志零改动 |
| 守护 | 注入器撞锁退出码 17（不再是 0）；守护识别 17 后 60 s 再看，其余崩溃指数退避（5/10/20/40/60），连续 3 次告警。历史 83 次重启、10 个 5 s 风暴窗的根因 |
| 验收 | Stop 内预算 45 s 且按条均分（旧版 20 s 跑不完 23 条会被算成"失败"并永久拦截）；`rc=124` 单列"未跑完"；新增 `goalkit trust` 信任门 |
| 显示 | 胶囊/状态表改用累计轮次（Horror 从 `2/400` 改为 `累计 61 轮`），meta 区分"本会话/累计" |
| 排查 | `rounds.jsonl` 的 block 行补 `why`；doctor 有 ⚠ 时输出"通过（N 条告警）"而不是"全部通过"，体积建议按最大段落给 |
| 其它 | `waiting` 日志 5 分钟最多一行；自启 `.cmd` 修掉 `\r\r\n`；`install.py --scope user` 自动写 `~/.bashrc` 的 PATH 块；删死文件 `.panel_block.py` |

## v1.24.0：指针按会话拆分（多窗口根治）

- **根因**：v1.21 起用单个 `goalkit-current.json` 承载“当前窗口的目录”，两个窗口后写覆盖先写；
  TTL 只能在「显示错项目」和「不显示」之间二选一，无法知道“这个窗口是谁”。
- **改法**：页面从侧栏选中卡片的 `data-conversation-id` 读会话 ID（它同时是 transcript 文件名与
  `session_id`），钩子改写成 `goalkit-current.<sid>.json`，注入器按 sid 查；没有指针就用该会话
  transcript 里最后记录的 cwd。旧全局指针文件自动删除。
- **顺带修**：Stop 事件按 UTF-8 显式解码，`cwd` 落盘前过 `fix_path()`。
  实测宿主管道里的中文路径会被写成 `D:\<tools>\09_鑷?鍔ㄥ寲宸ュ叿`（UTF-8 字节按 GBK 解码），
  `isdir()` 失败会让胶囊整枚消失——这是与全局指针独立的第二个缺陷。

## v1.25.0：跨账号续跑与过期自动化

| 改动 | 说明 |
| --- | --- |
| `max_total_rounds` | 跨会话累计上限（0 = 不限）。换账号、换会话都不重置；到顶自动 `paused` + `paused_by: budget`，胶囊显示 ⏸，不会静默放行 |
| 过期自动暂停 | 账本超过 `stale_after_hours`（默认 72h）没动，不再"静默不接管"，而是写 `status: paused` + `paused_by: stale`，并在自动记录里写明恢复命令 |
| `goalkit resume` | 一条命令把 `paused`（过期 / 预算 / 手停）拉回 `active`，清掉 `paused_by` / `paused_at` / `closed_*`，过期计时随之重置 |
| 状态表 | 设了总上限时多一行 `总轮次 8/200（跨会话累计）` |

背景：conversation-id 是**账号级**的（本机 7 个账号、745 个会话，两两交集为 0），换账号后旧会话不可见。
目标本身按项目目录走，不受影响；但每会话的 `max_rounds` 会重置，故补了跨会话封顶。

## 十条护栏

| # | 护栏 | 触发 |
| --- | --- | --- |
| 1 | 轮次上限 | `used >= max_rounds`（本会话）或 `total_used >= max_total_rounds`（跨会话） |
| 2 | 时间预算 | 超过 `deadline_minutes` |
| 3 | 无进展熔断 | 连续 `no_progress_limit` 轮无新动作、账本也没变 |
| 4 | 证据对账 | 验收项全勾但证据条数不足 |
| 5 | 证据匹配（可选） | `strict_evidence: true` 时，勾选项的标记在证据里找不到 |
| 6 | 同调用熔断 | 同一 tool+input 连续失败 `retry_limit` 次警告，2 倍停手 |
| 7 | 急停 | `.goal-state/STOP` 文件存在 |
| 8 | 边界守卫 | `## 边界` 每轮进 reason |
| 9 | 异常放行 | 崩溃 / 解析失败 / 找不到账本 → 退出 0 |
| 10 | 验收门（可选） | `gate_required: true` 时，「验收命令」不全绿不得收口 |

熔断只作用于当前会话，不改账本 `status`（只有 `done` 是全局的）。

## 多目标

一个仓库要并行推进几件事：建 `GOALS/` 目录，每个目标一个 `.md`。

```
GOALS/
├── 01-表单组件.md
└── 02-文档补齐.md
```

按文件名排队：只有第一个 `active` 的会被驱动，前一个 `done` 后自动轮到下一个。计数按 `<会话>.<账本>.json` 分开存，互不污染。

## 急停

```bash
touch .goal-state/STOP     # 立刻全部放行
rm .goal-state/STOP        # 恢复
```

比手改 `status` 快，也不动账本。

## 自动证据

钩子从 `transcript_path` 增量读 JSONL，抓 `file_path` / `command`，按工具名区分读写，去重后写进 `## 自动记录`：

```
- [auto] 第 4 轮 · 改动 2 个文件：a.ts、b.ts；查看 3 个文件；执行 1 条命令：pytest -q
```

"改动"只认写类工具，只读一律记"查看"。

⚠️ 已知口径：**新出现的只读动作也算"有进展"**。连续翻 10 个没看过的文件不会触发无进展熔断——它有动作，但没有产出。

## 缓存与"重写账本"

每轮真正被改的是 frontmatter 里三行计数（`used` / `total_used` / `stall_count`），证据与自动记录只追加。实测两轮之间 diff：

```
-used: 1        +used: 2
-total_used: 1  +total_used: 2
-stall_count: 0 +stall_count: 1
```

对前缀缓存**没有影响**，原因不是"写在文件末尾"，而是：上下文里的账本是读取那一刻的快照，历史消息不可变，重写文件不会回改任何已有前缀。

成本只有两项：重读整本账本（模板约 1.1 KB ≈ 700 tokens/次），或不重读、只吃 `reason`（约 60 tokens/轮）。
位置只影响 `git diff` 噪音与按行增量读取，不影响命中率。真正杀缓存的是压缩（重写历史）和 system prompt 变更——这两件我们都不做。

## 拆解与推进纪律（v1.8.0）

工具不替你拆解，但开始管拆解质量：

| 行为 | 触发处 | 效果 |
| --- | --- | --- |
| 全称量词点名 | `--check` | 验收项含"全部/所有/每个…"→ 提示拆成逐条原子项（不拦截） |
| 缺凭证点名 | 拦截理由 | 报出具体哪几条勾了没凭证，不再只报条数 |
| 全勾未收口诊断 | `--doctor` | 12 项全勾却停在 active 时，给两条出路：补证据 / 改回未勾 |
| 队列式下一步 | 拦截理由 / `--status` | `## 下一步` 多行=队列，报"队列剩 N 项"，做完一项出队下一项 |
| 每轮机器日志 | Stop 钩子 | 每轮（含空转轮与收口轮）都往 `## 自动记录` 追加摘要，过程可回溯 |
| **逐条可执行验收** | 收口判定 | 验收项挂 `verify: <命令>`，收口时逐条真跑，rc≠0 即使勾了也不算数（v1.9.0） |
| **拆解硬门槛** | `strict_decomposition: true` | 含全称量词的账本开工即拦，必须先拆成原子项（v1.9.0） |
| **机读轮次日志** | 每轮 | `.goal-state/rounds.jsonl` 一行一轮（动作全量）；账本自动记录可用 `auto_note_keep` 只留近 N 行（v1.9.0） |

配套纪律写进 `skills/goal/SKILL.md` 与模板：**N 个并行交付物 = N 条验收项**；
未收口前禁止向用户发"是否继续"；中断/压缩/限流恢复后直接续队列；追加验收项必须先补证据再勾选。

## v1.10.0：修的是"读数"，不是"判定"

在 `D:\<workspace>` 的 5 个账本（13 会话 / 91 轮）上回放后改的。五个问题都不是判定逻辑错，而是"记的数不对"：

| 现象 | 改法 | 现在的行为 |
| --- | --- | --- |
| 新会话首轮把历史动作记成本轮产出（11/11 会话，首轮占 29–100%，中位 85%） | 游标从"按会话"改为"按账本 + transcript"存（`.goal-state/cursor.<hash>.json`）；首次见到 transcript 记一次**基线轮**，只对齐不计进展 | 换会话不再重扫 4 MB，也不再白送一轮"有进展" |
| 账本被当日志写：出现 6 个「## 验收项」段、归档段一起统计 | 「## 验收项」只允许一段，多段直接拦；统计只看第一段，`###` 归档不计 | 进度/缺口/证据对账恢复语义 |
| 手写 `status: done` 绕过证据对账（2/5 项目） | `done` 由钩子写并标 `closed_by: hook`；`strict_close: true` 时手改按证据重判，不通过退回 active | 收口从"声明"变成"认定" |
| 证据段为空但已勾 7 条也不拦（只在"全勾"时判） | 证据段为空、或条数少于勾选数 → 只要勾过就拦 | 半程目标也有证据约束 |
| 账本 54 KB（自动记录 7 KB + 备注 5.7 KB） | 模板默认 `auto_note_keep: 5`，历史进 `## 归档` | 单轮读取从 ~15 k tokens 降到 ~3 k |

配套：`--doctor` 新增四项体检（多段 / 无证据 / 体积 >32 KB / done 未核实），`verify`·门禁共享 20 s 预算（宿主 timeout 调到 60 s），放行也写 `rounds.jsonl`（同因 10 分钟去重），Windows 路径比较改 `normcase`，`## 自动记录` 不再被插到账本开头。

回放依据与完整方案：`docs/IMPROVEMENT-PLAN-2026-11-26.md`。

## v1.11.0：拆开、可测、可打包

v1.10.0 之前所有判定都在一个 1138 行的 `goal_gate.py` 里。现在按职责拆开，行为不变（221 条场景断言全过）：

| 文件 | 职责 | 行数 |
| --- | --- | --- |
| `hooks/goal_gate.py` | 入口：argv 分发 + Stop 主流程 | ~130 |
| `hooks/gk_core.py` | 判定：定位账本 / 八道闸门 / 理由 / 落盘 | ~520 |
| `hooks/gk_ops.py` | 执行：验收命令、逐条 verify、工作目录 | ~110 |
| `hooks/gk_report.py` | 报告：`--status` / `--check` / `--doctor` | ~470 |
| `hooks/gk_archive.py` | `goalkit archive`：多段账本合并 | ~150 |

配套：

- **`goalkit archive`**：把「验收项（第一轮…第六轮）」合并成单段，旧段压成 `## 归档` 一行，说明文字保留，改前备份。实测 Horror：6 段 → 1 段，53 KB → 44 KB。
- **pytest**：`python -m pytest` 跑 85 项（74 个场景 + 11 个纯函数单测），`selftest.py` 仍可独立跑。
- **CI**：`.github/workflows/ci.yml`，Windows + Ubuntu × Python 3.9/3.12。
- **打包**：`python build.py` 生成 `goal-kit.zip`，版本只从 `pyproject.toml` 读，重复打包可复现。

## 逐条可执行验收（v1.9.0，最可靠的收口方式）

在验收项末尾挂一行命令，收口时钩子逐条真实执行：

```markdown
- [ ] #24 传纸条：out/note.mp4 存在且可解码 verify: ffprobe -v error out/note.mp4
- [ ] #25 包书皮：out/bookcover.mp4 存在 verify: ffprobe -v error out/bookcover.mp4
```

| 行为 | 说明 |
| --- | --- |
| 收口时执行 | 只在 `--check --run` 与真实 Stop 收口尝试时跑，`--check` 干跑不执行 |
| 先授权再执行 | 首次执行前需在项目里跑一次 `goalkit trust`；授权绑定"当前这组命令"的哈希，改命令后失效（防止陌生仓库的 GOAL.md 借 Stop 执行任意命令） |
| 结果绑定账本 | 结果与证据+勾选指纹绑定，账本改过就重跑；命令改动也会重跑 |
| 失败点名 | 拦截理由列出失败条目与 rc，`goalkit run` 可复跑看输出 |
| 预算按条均分 | Stop 内共 45 s（宿主 timeout 60 s），按剩余条数均分、最少 3 s；跑不完标"未跑完"，提示 `goalkit run`，不算失败 |
| 无副作用 | 命令要求幂等、单条 < 60 秒；结果存 `.goal-state/verify.json` |

优先级：`verify` > 「验收命令」门禁 > 证据文字匹配。挂了 verify 的项不再靠证据 token 猜。

## 钩子输出协议（v1.9.1 修正，关键）

拦截时输出 `{"decision": "block", "reason": ...}`。**不能用 `continue:false`**——Stop 事件下
平台只在 `allowed=false && message && blocking` 时才注入反馈并重新唤起模型，`continue:false`
只会"温和失败"，回合照样结束（表现为做一段就停）。依据：`codebuddy-lite-wb.mjs` 的
`executeStopHooks` / `convertSdkOutputToResult`。

## 命令入口：goalkit

装完会多一个入口，不用再记相对路径：

```bash
goalkit status          # 一屏看清进度（只读）
goalkit check           # 干跑：会怎么判
goalkit run             # 跑「## 验收命令」并记录
goalkit resume          # 把 paused / 过期自动暂停的账本拉回 active
goalkit trust           # 授权本账本的 verify / 验收命令（改命令后需重跑）
goalkit doctor          # 体检：注册 / 解释器 / 触发记录
goalkit doctor live     # 体检 + 实时对账
goalkit sync            # 源文件 → 安装位置（改完源文件后跑一下）
goalkit archive         # 多段账本合并成单段（改前备份）
goalkit panel           # 底部窄条 + 任务栏（--auto / --config / --install / --once）
goalkit setup --watch D:/作品   # 一键：钩子 + 面板 + 注入器
goalkit teardown        # 停两个进程并删自启（账本与配置保留）
goalkit install --scope user   # 透传给 install.py
```

shim 只有 10 行：定位自身 → 找 `../hooks/gk_cli.py` → 转发参数。换目录、换机器都不用改。

### 改完源文件怎么同步

```bash
goalkit sync                      # 一键：源目录 → 安装位置
goalkit sync --dry-run            # 先看会更新什么
goalkit sync --scope project --dir D:/work/foo   # 同步到某个项目
```

按哈希比对，只拷贝有变化的文件；`.goalkit-origin` 记着"这份安装来自哪个源目录"，
所以装完之后 `goalkit sync` 不用带任何参数。源目录搬家了就补一句 `--from <新路径>`。

### PATH 怎么加（写进 ~/.bashrc）

一条命令搞定，可重复执行、不重复写、先备份：

```bash
goalkit path --install
```

它做的事等价于手工三步：

```bash
# 1. 先确认 bin 在哪
goalkit path
#   bin 目录  : C:\Users\<user>\.workbuddy\bin
#   bash 用法 : /c/Users/<user>/.workbuddy/bin

# 2. 追加到 ~/.bashrc（Windows 路径要转成 /c/...，否则 Git Bash 找不到）
echo 'export PATH="/c/Users/<user>/.workbuddy/bin:$PATH"' >> ~/.bashrc

# 3. 生效
source ~/.bashrc
goalkit status
```

手工写入时，建议包一层标记，方便以后删除：

```bash
# >>> goalkit >>>
export PATH="/c/Users/<user>/.workbuddy/bin:$PATH"
# <<< goalkit <<<
```

项目级同理，把绝对路径换成项目的 `bin`。**注意**：PATH 是全局的，同名 `goalkit` 以先出现的为准——项目级和用户级都加时，把项目级放前面。

### 不想改 PATH

```bash
<项目>/.workbuddy/bin/goalkit status          # Git Bash / macOS / Linux
<项目>\.workbuddy\bin\goalkit.cmd status      # cmd / 终端
```

或者只在当前终端临时生效：

```bash
export PATH="/d/your/project/.workbuddy/bin:$PATH"
```

### 验证与撤销

```bash
command -v goalkit    # 有输出 = 生效
goalkit doctor        # 能跑 = 转发正常
```

撤销一条命令：

```bash
goalkit path --uninstall
source ~/.bashrc
```

它会只删 `# >>> goalkit >>>` 到 `# <<< goalkit <<<` 之间那段，其他内容不动。若之前用过 `--install`，原文件备份在 `~/.bashrc.goalkit.bak`。

### Windows 全局（可选）

cmd / PowerShell 用系统环境变量加入 `<项目>\.workbuddy\bin`，然后重开终端。这一步安装器**不会自动做**——改系统 PATH 不可逆，交给你决定。

等价的底层命令（不想用 shim 时）：

```bash
python3 hooks/goal_gate.py --status
python3 hooks/goal_gate.py --check --run
python3 hooks/goal_gate.py --doctor --live
```

## 看状态 / 干跑 / 体检

`--status` 长这样：

```
  ● 把 12 个页面的表单抽成统一组件                 7/50 轮
  ──────────────────────────────────────────────────────────────────────────
  ✓ 12 个页面全部通过 `tsc --noEmit`
  ✓ report 页表单迁移完成
  ○ 文档补齐
  ──────────────────────────────────────────────────────────────────────────
  证据   4 条    门禁   全绿（3 分钟前）    剩余   43 轮
  无进展 0/3     同调用失败 0/3
  边界   public/api.ts 导出签名不许改
  下一步 补齐 docs/usage.md 的三处截图
  最后触发 2 分钟前
```

表格用 `unicodedata.east_asian_width` 计算显示宽度，中文按双宽补齐；重定向到文件时自动去掉颜色（`NO_COLOR` 也认），所以能直接进 CI 日志。

`--check` 输出：目标 / 状态 / 轮次 / 时间预算 / 验收项 / 证据对账 / 证据匹配 / 可判定性 / 任务映射 / 连续失败 / 无进展 / 判定与理由。

`--doctor` 输出：账本能否解析 / 四处 settings 注册了没 / 解释器与 Git Bash 在不在 / **历史上触发过几次**。退出码 0 / 1，可接 CI。

加 `--live` 会再做一次**实时比对**：用状态里记录的 transcript 重新解析动作，与账本「自动记录」对账。

```
实时校验    : ✓ 解析到 12 个动作（写 5 / 读 6 / 命令 1），账本记了 4 轮
```

解析漏抓、字段又变了、或钩子压根没跑过，这一行会直接报红——比看 `used` 涨不涨更确定。

## 外部怎么做的，我们借了什么

| 产品 | 它的机制 | 借了什么 | 没借什么 |
| --- | --- | --- | --- |
| Claude Code | 原生 `/goal` = prompt 型 Stop hook；`decision: block` / exit 2；`stop_hook_active` 守卫；连续 8 次 block 硬上限 | 守卫与硬上限的意识 | 上限按"连续 block"算，我们按会话轮次 |
| Codex CLI 0.128 | `/goal` + `continuation.md` / `budget_limit.md`；状态 pursuing/paused/achieved/unmet/budget-limited；**token 预算**是主要停止条件 | 终态语义、`pause/resume/clear` 子命令、五段合同 | token 预算（拿不到 usage 就用不了） |
| Pi 扩展 | `agent_before_settle` 续跑；goal 状态存 session entries（不进上下文）；**只追加不改写**（缓存友好）；blocked 需同一阻塞连续 3 轮 | "只追加"的写法、blocked 三连判据 | 宿主扩展 API |
| Hermes | judge 小模型；`/goal gate add npm test`；`/goal wait`；默认 20 轮 | **可执行质量门**、心跳提示 | LLM judge（会放水）、wait（我们没有后台进程概念） |

本轮吸收的三项：

1. **验收门**：`## 验收命令` + `gate_required`，从"证据里写了字"升级为"命令真的退出 0"。
2. **子命令**：`/goal status | pause | resume | add | clear`，对齐各家最常用的操作面。
3. **心跳**：`--doctor` 会提示"最近一次触发在 N 小时前"，因为 Esc 中断和 API 错误**不会触发 Stop**。

我们比上面几家多的部分：跨会话账本、会话隔离、过期判定、证据对账、STOP 急停、Windows / Git Bash 落地、以及"判定全在本地脚本"带来的可审计性。

## 验收命令怎么用

```bash
python3 hooks/goal_gate.py --check --run
```

```
== 验收命令 ==
PASS  pytest -q                                            1842ms  rc=0
FAIL  node src/check-size.js                               231ms  rc=7
      | dist/app.js 240 KB，超过 200 KB
结论      : 有失败（已写入 .goal-state/gate.json）
```

规则：单条 < 60 秒、幂等、无副作用；`gate_required: true` 时全绿才允许收口。
门禁结果绑定**当前这版账本**：改过验收项或证据后，旧结果自动作废，必须重跑。
**警惕**：门只会检查"命令过没过"，不会检查"你是否把测试改松了"——它是完成门，不是质量门。

## 向谁借的

| 来源 | 借了什么 |
| --- | --- |
| goalgo（六字段合同） | 验收项可判定化、`## 边界`、`## 不可达成`、`## 迭代策略`、先草案后确认 |
| 原生 `GoalService` | 三态语义、reason 带缺口、`blocked` 终态、`systemMessage` 进度条 |
| 本机 CLI 源码 | `continue:false` → `preventContinuation`；`systemMessage` 会被转发给用户 |

## 源码对照核过的事

拿 `codebuddy-lite-wb.mjs` 逐条核对假设，四处对得上，三处对不上（已修）：

| 假设 | 源码证据 | 结论 |
| --- | --- | --- |
| Stop 会收到 `session_id` / `transcript_path` / `cwd` | `convertToSdkInput` 构造 payload，`cwd` 缺省取 `getWorkDir()` | ✓ |
| `continue:false` 能阻止结束 | 只让钩子"温和失败"，回合照样结束 | ✗ 已修（v1.9.1 改 `decision:block`） |
| `systemMessage` 会展示给用户 | `i.systemMessages.push(t.systemMessage)` | ✓ |
| 钩子超时 30s 够用 | 默认 `(timeout ?? 60) * 1000` | ✓ |
| 错误标记只叫 `is_error` | 实为 `is_error` / `isError` / `_meta.is_error` / `_meta.isError` | ✗ 已修 |
| `session_id` 一定有值 | `session_id: i.session_id || ""`，可能为空串 | ✗ 已修（用 transcript 路径兜底） |
| 钩子一定执行 | `disableAllHooks` / `allowManagedHooksOnly` 可全局关闭 | ✗ doctor 新增闸门检查 |

## 已知限制

- Hooks 是 **Beta**；升级后重跑 `tests/selftest.py`。
- 桌面端确实会把 Stop 透传给 CLI（5 个真实项目、13 会话已验证）；换宿主版本仍建议先跑 `--doctor` 看触发记录。
- Windows 钩子命令走 **Git Bash**，不支持 cmd/PowerShell。
- transcript 结构未固定：已在真实会话（751 行 / 247 次工具调用）上验证 `function_call` / `function_call_result` / `providerData.toolResult.rawResponse.is_error` 三类结构，解析 219 个动作；其他宿主版本未验证。
- 中文项目 slug 可能被宿主写成 mojibake（如 `d-浣滃搧-hyper`），`resolve_transcript` 会自动还原为 `d-作品-hyper` 并按 session_id 兜底查找。
- 长跑必然触发上下文压缩；压缩后只有 `GOAL.md` 还在。
- 每轮真实 token 消耗，`max_rounds: 100` 是最坏 100 轮成本。
- 基线轮（新会话首轮）的 `n_actions` 恒为 0，这是设计而非故障；`rounds.jsonl` 里 `kind=baseline`。
- 多段账本（v1.9.x 时期写出来的）会一直被拦，必须先合并成一个 `## 验收项` 段。
- `strict_close` 只对 v1.10.0 之后新建的账本默认开启；老账本仍是手改 done 即放行（`--doctor` 会标"未核实"）。
- 多目标只驱动队首，暂不支持并行推进。
- 面板：任务栏每个窗口只有一个进度值，同窗口多目标只显示"驱动中"那个（其余 `+N`）；不要指望合并进度。
- 面板：`Esc` 只是隐藏 30 分钟；结束进程用 `goalkit panel --quit`，卸载只删自启与配置、不杀进程。
- 面板：设置窗目前只改目录/任务栏/前台限制/间隔，**宽度与位置**还没有做进配置。
- 面板：常驻约 60 MB 内存，3 秒轮询；只读本地文件，不联网。
- **信任边界**：`verify` / 验收命令仍是账本里的任意 shell，只在自己的仓库里开用户级安装。
- 插件形态的 `${CODEBUDDY_PLUGIN_ROOT}` 未实测。

## 还没做的方向

| # | 方向 | 现状 |
| --- | --- | --- |
| 1 | 任务与账本漂移检测（面板显示 completed，账本还没勾） | 只有 `## 任务映射` 覆盖率，钩子读不到任务状态 |
| 2 | 多目标并行推进（现在是排队） | 需要独立轮次预算 |
| 3 | 锁的公平性（抢不到锁时直接放行） | 极端并发下可能漏计一轮 |
| 4 | 面板宽度/位置/主题进配置 | 目前只在代码里 |

## 卸载

三档，按你想删到哪一步选：

| 目标 | 命令 |
| --- | --- |
| 只撤钩子与程序文件 | `python3 install.py --uninstall --scope project` |
| 连计数 / 门禁记录一起删 | `python3 install.py --uninstall --purge --scope project` |
| 连账本一起删（不可恢复） | `python3 install.py --uninstall --purge --purge-goal --scope project` |

**会删干净的东西**

- 13 个文件（commands / skills / hooks ×9 / bin ×2）
- `settings.json` 里的 Stop 条目；空的 `hooks.Stop` 与 `hooks` 对象一并清掉
- 安装时创建、现在已经空的目录（`bin` `hooks` `commands` `skills/goal` `skills`）与 `hooks/__pycache__`
- `~/.bashrc` 里 `# >>> goalkit >>>` 到 `# <<< goalkit <<<` 那段（重开终端生效）
- `.goalkit-origin`（sync 用的源标记）

**默认保留**

- `GOAL.md` / `GOALS/`：你的账本，只有 `--purge-goal` 才删
- `.goal-state/`：计数与门禁记录，只有 `--purge` 才删
- `.workbuddy/` 目录本身：它是 WorkBuddy 的配置根（还放 `memory/`），不动；`settings.json` 会剩一个 `{}`

用户级同理，把 `--scope project` 换成 `--scope user`。两处都装过就跑两次。

```
$ python3 install.py --uninstall --scope project
移除 Stop 钩子：1 条
删除 …/hooks/goal_gate.py
…
清理空目录：bin、hooks、commands、skills/goal、skills
已从 ~/.bashrc 移除 PATH 配置块（重开终端生效）
GOAL.md 与 .goal-state/ 保留（要一起删：--purge --purge-goal）
完成。settings.json 里已无 goalkit 条目。
```

## 分享

打包整个 `goal-kit/`（已有 `goal-kit.zip`），对方解压跑 `install.py`；市场安装走 `plugin/`。
