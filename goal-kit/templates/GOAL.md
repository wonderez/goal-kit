---
goal: 待填写：一句话说清要交付什么
goalkit: 1
status: active
max_rounds: 50
max_total_rounds: 0
used: 0
total_used: 0
no_progress_limit: 3
retry_limit: 3
deadline_minutes: 0
stale_after_hours: 72
strict_evidence: false
gate_required: false
strict_decomposition: false
strict_close: true
task_mirror: true
auto_note_keep: 5
evidence_hash: ""
stall_count: 0
workspace: ""
---

## 验收项

**只保留这一段**。历史轮次不要另起「## 验收项（第 N 轮）」，钩子会把多段一起统计；
已完成的内容移到 `## 归档`（只留标题 + 日期 + 一行结论），明细看 `.goal-state/rounds.jsonl`。

每条都要能被证据回答"是/否"。写不成这样的，先改写成这样。

**粒度规则（拆解质量由这里决定）**：
- N 个并行交付物 = N 条验收项，一条只验一个产物
- 禁止"全部 / 所有 / 每个都"型单项——它无法逐条勾选，会让进度永远停在 0
- 每条尽量绑定可执行判定（命令输出 / 文件路径 + 数字阈值），而不是"完成/做好"

- [ ] 验收项 1：例如 `pytest -q` 退出码 0
- [ ] 验收项 2：例如 `dist/app.js` 存在且小于 200 KB
- [ ] 验收项 3

**逐条可执行验收（强烈建议）**：在条目末尾挂 `verify: <命令>`，收口时钩子逐条真实执行，
退出码非 0 的项即使勾了也不算数（比证据文字匹配可靠）。命令一行一条，跑完即删不产生副作用。

例：`- [ ] 成片已出：out/note.mp4 verify: ffprobe -v error out/note.mp4`

## 拆解

（可选但推荐：任务号 → 验收项的映射，一行一条，开工前对齐粒度。

例：`#24 传纸条 → 验收项 1`、`#25 包书皮 → 验收项 2`）

## 验收命令

（可选：`- pytest -q` 一行一条，`--check --run` 会依次执行；`gate_required: true` 时全绿才算完成。）

## 边界

（不许破坏什么：公开接口、原文措辞、其他测试文件、线上数据……）

## 不可达成

（什么情况下该停手并报告：条件自相矛盾 / 缺权限 / 缺输入 / 合理尝试已穷尽）

## 迭代策略

（第一条路失败后：先记证据，再换路径；禁止盲试，禁止重复同一手段）

## 证据

（每轮追加一行：轮次 · 做了什么 · 可核验凭证。禁止只写"已完成"。）

## 自动记录

（钩子按 transcript 自动追加，不用手写。）

## 任务映射

（可选：把验收项挂到任务列表，格式 `- [T3] 验收项 1`，`--check` 会统计覆盖率）

## 下一步

（队列式：一行一项，做完一项出队下一项，全部出队才收口；例：第一件事、第二件事、第三件事）

## 归档

（历史轮次只留一行：`- 2026-11-25 第四轮：B5 清空，562 项落盘`。不要在这里放勾选框。）

## 备注

status 取值：active / paused / blocked（done 由钩子写，手改会被 `strict_close` 退回）
blocked = 需要你解锁，请在备注里写清缺什么
时间预算 deadline_minutes 填 0 表示不限
strict_evidence 开（true）后，勾选项里的命令 / 文件名 / 数字必须在「证据」里出现
gate_required 开（true）后，验收命令不全绿不得收口
strict_decomposition 开（true）后，验收项含"全部/所有/每个"等全称量词会被拦，必须先拆成原子项
strict_close 开（true）后，手写 status: done 会被按证据重判；不通过就退回 active
task_mirror 开（true）后，`## 任务映射` 没建全时拦截理由会提醒跑 `/goal tasks`；宿主没有任务工具就改成 false
auto_note_keep 填 N 表示自动记录只留最近 N 行（全量在 .goal-state/rounds.jsonl；0 = 全留）
workspace 填作业目录（绝对路径）——账本在 A、实际产出在 B 时，verify/门禁在 B 里执行
追加验收项时：先写证据行，再勾选；反过来会被证据对账拦住
轮次与失败计数存在 .goal-state/<session>.<账本>.json，游标存在 cursor.<transcript>.json
急停：在 .goal-state/ 下建一个名为 STOP 的空文件
