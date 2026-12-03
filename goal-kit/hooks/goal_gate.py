# -*- coding: utf-8 -*-
"""WorkBuddy Stop hook 入口：目标未收口时，强制继续干活。

stdin  : Stop 事件 JSON
stdout : {"decision": "block", "reason": "...", "systemMessage": "..."}
         无输出 → 允许结束

模块分工（v1.11.0 拆分，判定逻辑未变）：
  goal_gate.py  入口：argv 分发 + Stop 主流程
  gk_core.py    判定：定位账本 / 八道闸门 / 理由 / 落盘
  gk_ops.py     执行：验收命令、逐条 verify、工作目录
  gk_report.py  报告：--status / --check / --doctor
  gk_ledger.py  解析：frontmatter / 段落 / 勾选 / 证据匹配 / 指纹
  gk_state.py   状态：锁、原子写、transcript 增量、游标

铁律：
1. 账本唯一：目标与验收项在 GOAL.md；计数在 .goal-state/<会话>.<账本>.json。
2. 自己计数：不依赖 stop_hook_active（最多多顶一轮）。
3. 进展由机器认定：transcript 的新动作，或「证据」段变化。
4. 异常放行：任何解析/写入失败都退出 0，绝不把用户困在循环里。
"""

import hashlib
import json
import os
import sys
import time
import gk_consts
from gk_log import swallow

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from gk_core import (allow, append_line, auto_note, build_reason, decide, find_goal_files,
                         is_user_scope_copy, log_allow, persist, project_hook_present,
                         round_record, short_goal)
    from gk_report import check_mode, doctor_mode, rounds_text, status_mode
    from gk_state import append_round_log
except Exception:
    sys.exit(0)

AUTO_SECTION = "自动记录"

def emit(payload):
    sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.flush()

def remember_cwd(event):
    """记录本次 Stop 所在的真实目录；注入器用它判断"当前是哪个会话"。

    只认事件里显式带的 cwd——测试或后台调用没有 cwd 时不能写，
    否则会把生产指针改成临时目录，胶囊随即隐藏（v1.22 实测踩到）。
    唯一 tmp 名 + ensure_ascii：并发 Stop 不撞车，孤立代理字符也不会炸。
    """
    cwd = (event.get("cwd") or "").strip()
    if not cwd:
        return
    try:
        cwd = cwd.encode("utf-8", "replace").decode("utf-8")
        path = os.path.join(gk_consts.home(), "goalkit-current.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"cwd": os.path.normpath(cwd), "ts": time.time()}, f, ensure_ascii=True)
        os.replace(tmp, path)
    except Exception as _e:
        swallow("goal_gate:59", _e)


def main():
    argv = sys.argv[1:]
    if "--status" in argv:
        status_mode(argv)
        return
    if "--doctor" in argv:
        doctor_mode(argv)
        return
    if "--check" in argv:
        check_mode(argv)
        return

    raw = sys.stdin.read()
    try:
        event = json.loads(raw) if raw.strip() else {}
    except Exception:
        event = {}

    remember_cwd(event)
    files = find_goal_files(event)
    if not files:
        allow()
    # 项目级优先：用户级副本检测到项目级已注册时自动让位，避免一次结束跑两遍
    if is_user_scope_copy() and project_hook_present(event.get("cwd") or os.getcwd()):
        allow()
    sid = str(event.get("session_id") or "").strip()
    if not sid:
        # 源码里 session_id 可能是空串；用 transcript 路径兜底，避免所有会话共用一个 "default"
        tp = event.get("transcript_path") or ""
        sid = ("t-" + hashlib.sha1(tp.encode("utf-8")).hexdigest()[:10]) if tp else "default"

    chosen = None
    for path in files:
        ctx = decide(path, sid, event)
        if ctx is None:
            continue
        if ctx["verdict"] == "block":
            chosen = ctx
            break
        if ctx["mark"] in ("done", "exhausted", "stalled", "paused"):
            if ctx["mark"] == "done":
                ctx["body"] = append_line(
                    ctx["body"], AUTO_SECTION,
                    "- [auto] 第 %d 轮 · 收口：验收项全勾且证据对齐" % max(ctx["used"], 1))
            elif not ctx.get("melted"):
                ctx["body"] = append_line(
                    ctx["body"], AUTO_SECTION,
                    "- [auto] 第 %d 轮 · 本会话熔断：%s" % (max(ctx["used"], 1), ctx["why"]))
                ctx["melted"] = True
            persist(ctx)
            append_round_log(ctx["path"], round_record(ctx, ctx["mark"]))
        else:
            log_allow(ctx)
    if chosen is None:
        allow()

    now = int(time.time())
    chosen["started_at"] = chosen["started_at"] or now
    chosen["last_round_at"] = now
    chosen["used"] += 1
    chosen["total_used"] += 1
    # 基线轮只对齐游标，不写自动记录（否则会把建账前的动作写成"本轮改动"）
    if not chosen.get("baseline") and (chosen["fresh"] or chosen.get("scanned")):
        chosen["body"] = append_line(chosen["body"], AUTO_SECTION,
                                     auto_note(chosen["used"], chosen["fresh"]))
    reason = build_reason(chosen)
    persist(chosen)
    append_round_log(chosen["path"],
                     round_record(chosen, "baseline" if chosen.get("baseline") else "block"))
    # A 级依据（codebuddy-lite-wb.mjs · executeStopHooks）：
    # 平台只在 allowed=false && message && blocking=true 时才注入 `Stop hook feedback` 并重新唤起模型；
    # blocking 仅由 decision="block" 置位。continue:false 只会让钩子"温和失败"，回合照样结束。
    emit({
        "decision": "block",
        "reason": reason,
        "systemMessage": "◐ %s · %s · %d 项待办"
                         % (short_goal(chosen["goal"]),
                            rounds_text(chosen["used"], chosen["max_rounds"]), chosen["opened"]),
    })

if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        sys.stderr.write("goal_gate: %s\n" % exc)
        sys.exit(0)
