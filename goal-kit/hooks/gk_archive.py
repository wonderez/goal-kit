# -*- coding: utf-8 -*-
"""把"按轮次追加验收项"的账本合并成单段，历史轮次压成归档行。

背景：长跑项目里 agent 会写 `## 验收项（第 N 轮）`，钩子按第一段统计后其余段变成
"看不见的历史"，或者跨段累加导致进度失真。这个命令做一次结构手术：

  - 所有验收项按原顺序并入唯一的 `## 验收项`
  - 每个旧段在 `## 归档` 留一行（标题 + 条数）
  - 旧段里的说明文字以 `  > ` 形式保留（最多 3 行/段），不静默丢弃
  - 默认顺带把「自动记录」裁到最近 5 行（全量在 .goal-state/rounds.jsonl）
  - 改前先备份 `GOAL.md.bak-<时间戳>`

用法：goalkit archive [--goal PATH] [--dry-run] [--keep-auto N]
"""

import os
import re
import shutil
import sys
import time

from gk_ledger import ITEM_DONE, ITEM_OPEN, append_line, split_front, trim_auto_notes
from gk_state import detect_newline

HEAD = re.compile(r"^##[ \t]*验收项[^\n]*\r?\n", re.M)
ITEM = re.compile(r"^[ \t]*[-*][ \t]*\[[ xX]\][ \t]*(.+)$", re.M)
ARCHIVE = "归档"


def find_sections(body):
    """返回 [(start, end, title, chunk)]，按出现顺序。"""
    heads = list(HEAD.finditer(body))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        # 段尾还要止于下一个任意 ## 标题
        nxt = re.search(r"^##[ \t]", body[m.end():], re.M)
        if nxt:
            end = min(end, m.end() + nxt.start())
        title = m.group(0).strip("# \t\r\n")
        out.append((m.start(), end, title, body[m.end():end]))
    return out


def merge_text(text, keep_auto=5, dry=False):
    """纯函数：返回 (new_text, report dict)。text 为整篇账本。"""
    fm, body = split_front(text)
    if fm is None:
        return text, {"ok": False, "error": "缺 frontmatter（--- 开头）"}
    secs = find_sections(body)
    if len(secs) <= 1:
        return text, {"ok": True, "sections": len(secs), "changed": False}

    items, notes = [], []
    for start, end, title, chunk in secs:
        for ln in chunk.splitlines():
            s = ln.strip()
            if not s:
                continue
            if ITEM.match(ln):
                items.append(s if s.startswith(("-", "*")) else "- " + s)
            elif len([n for n in notes if n[0] == title]) < 3:
                notes.append((title, s[:120]))

    # 第一段之前的内容保留；最后一段之后的内容保留
    head = body[:secs[0][0]]
    tail = body[secs[-1][1]:]
    merged = "## 验收项\n\n" + "\n".join(items) + "\n\n"

    new_body = head + merged + tail
    # 每个旧段一行，带上条数
    archive_lines = []
    for start, end, title, chunk in secs[1:]:
        n = len(ITEM.findall(chunk))
        label = title.replace("验收项", "").strip("（） ") or "历史轮次"
        archive_lines.append("- %s：%d 条已并入" % (label, n))
    prose = [n for n in notes if any(n[0] == t for _, _, t, _ in secs[1:])]
    for title, line in prose:
        archive_lines.append("  > %s" % line)

    for line in archive_lines:
        new_body = append_line(new_body, ARCHIVE, line)

    if keep_auto and keep_auto > 0:
        new_body = trim_auto_notes(new_body, keep_auto)

    new_text = "---\n" + fm.strip("\n") + "\n---\n" + new_body
    return new_text, {
        "ok": True, "sections": len(secs), "items": len(items),
        "archive": len(archive_lines), "prose": len(prose),
        "before": len(text.encode("utf-8")), "after": len(new_text.encode("utf-8")),
        "changed": True,
    }


def archive_cmd(rest):
    goal = ""
    if "--goal" in rest:
        i = rest.index("--goal")
        if i + 1 < len(rest):
            goal = rest[i + 1]
    dry = "--dry-run" in rest
    keep = 5
    if "--keep-auto" in rest:
        i = rest.index("--keep-auto")
        if i + 1 < len(rest) and rest[i + 1].isdigit():
            keep = int(rest[i + 1])

    if not goal:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from gk_core import find_goal_files
        files = find_goal_files({})
        if not files:
            print("找不到 GOAL.md / GOALS/*.md；用 --goal 指定")
            return 1
        goal = files[0]

    try:
        with open(goal, encoding="utf-8") as f:
            text = f.read()
    except OSError as exc:
        print("! 读不到 %s：%s" % (goal, exc))
        return 1

    new_text, rep = merge_text(text, keep_auto=keep, dry=dry)
    print("账本      : %s" % goal)
    if not rep.get("ok"):
        print("! %s" % rep.get("error"))
        return 1
    print("验收项段  : %d" % rep["sections"])
    if not rep.get("changed"):
        print("结论      : 已是单段，无需合并")
        return 0
    print("合并      : %d 条验收项，%d 行归档，%d 行旧说明保留"
          % (rep["items"], rep["archive"], rep["prose"]))
    print("体积      : %.1f KB → %.1f KB" % (rep["before"] / 1024.0, rep["after"] / 1024.0))
    if dry:
        print("[dry-run] 未写入")
        return 0

    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = "%s.bak-%s" % (goal, stamp)
    shutil.copyfile(goal, bak)
    nl = detect_newline(goal)
    with open(goal, "w", encoding="utf-8", newline=nl) as f:
        f.write(new_text)
    print("备份      : %s" % bak)
    print("结论      : 已合并。`goalkit doctor` 复查，然后继续推进")
    return 0
