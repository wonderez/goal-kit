# -*- coding: utf-8 -*-
"""判定层：定位账本、八道闸门、理由生成、落盘。不含终端报告（见 gk_report）。"""

import hashlib
import json
import os
import re
import sys
import time

from gk_ledger import (DEFAULT_MAX, DEFAULT_NOPROG, DEFAULT_RETRY, accept_sections,
                       append_line, as_int, checked_items, checked_list, evidence_lines,
                       fingerprint, first_line, fget, fset, fuzzy_items, items_body,
                       open_items, quant_items, section, split_front, task_pairs,
                       trim_auto_notes, unbacked, unchecked, verify_items)
from gk_ops import gate_commands, gate_file, gate_hash, verify_file, verify_fresh
from gk_state import (STATE_DIR, append_round_log, auto_note, collect_events, load_cursor,
                      load_state, read_new_lines, read_text, resolve_transcript, save_cursor,
                      save_state, save_text, state_path)

AUTO_SECTION = "自动记录"
SEARCH_UP = 4
HOOK_BUDGET = 45      # Stop 钩子内给 verify / 门禁的总预算（秒），必须小于宿主 timeout(60)
MAX_SEEN = 400

def allow():
    sys.exit(0)

def find_goal_files(event):
    """cwd 起向上找；支持 GOALS/*.md 多目标；再退到项目根。"""
    env = os.environ.get("GOAL_FILE")
    if env and os.path.isfile(env):
        return [env]
    for base in (event.get("cwd"), os.getcwd()):
        if not base:
            continue
        cur = os.path.abspath(base)
        for _ in range(SEARCH_UP):
            single = os.path.join(cur, "GOAL.md")
            if os.path.isfile(single):
                return [single]
            gdir = os.path.join(cur, "GOALS")
            if os.path.isdir(gdir):
                files = sorted(os.path.join(gdir, n) for n in os.listdir(gdir) if n.endswith(".md"))
                if files:
                    return files
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    proj = os.environ.get("CODEBUDDY_PROJECT_DIR")
    if proj and os.path.isfile(os.path.join(proj, "GOAL.md")):
        return [os.path.join(proj, "GOAL.md")]
    return []

def find_goal(event):
    files = find_goal_files(event)
    return files[0] if files else None

def short_goal(text, limit=16):
    """systemMessage 里的一行标题：压平空白、超长截断。"""
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"


def round_record(ctx, kind):
    fresh = ctx.get("fresh") or []
    return {"at": int(time.time()), "session": ctx.get("sid", ""),
            "goal": os.path.basename(ctx["path"]), "round": ctx["used"], "kind": kind,
            "why": (ctx.get("why") or "")[:160],
            "stall": ctx.get("stall", 0), "streak": ctx.get("streak", 0), "n_actions": len(fresh),
            "writes": [a[2:] for a in fresh if a.startswith("w:")][:10],
            "reads": [a[2:] for a in fresh if a.startswith("r:")][:10],
            "cmds": [a[4:200] for a in fresh if a.startswith("cmd:")][:10]}

def decide(path, sid, event, dry=False):
    text = read_text(path)
    if text is None:
        return None
    fm, body = split_front(text)
    if fm is None:
        return None

    truthy = ("1", "true", "yes", "on")
    ctx = {
        "path": path, "fm": fm, "body": body, "sid": sid, "dry": dry,
        "status": fget(fm, "status", "active").lower(),
        "closed_by": fget(fm, "closed_by", "").lower(),
        "strict_close": fget(fm, "strict_close", "false").lower() in truthy,
        "goal": fget(fm, "goal", "（goal 未填写）"),
        "workspace": fget(fm, "workspace", ""),
        "max_rounds": as_int(fget(fm, "max_rounds", str(DEFAULT_MAX)), DEFAULT_MAX),
        "max_total": as_int(fget(fm, "max_total_rounds", "0"), 0),
        "paused_by": fget(fm, "paused_by", "").lower(),
        "noprog": as_int(fget(fm, "no_progress_limit", str(DEFAULT_NOPROG)), DEFAULT_NOPROG),
        "retry": as_int(fget(fm, "retry_limit", str(DEFAULT_RETRY)), DEFAULT_RETRY),
        "deadline": as_int(fget(fm, "deadline_minutes", "0"), 0),
        "strict": fget(fm, "strict_evidence", "false").lower() in truthy,
        "gate_required": fget(fm, "gate_required", "false").lower() in truthy,
        "strict_decomp": fget(fm, "strict_decomposition", "false").lower() in truthy,
        "hash": fingerprint(body),
        "verdict": "allow", "mark": "", "why": "", "fresh": [],
    }
    ctx["opened"] = open_items(body)
    ctx["checked"] = checked_items(body)
    ctx["sections"] = accept_sections(body)
    # 归属判定：只接管"像账本"的文件，避免用户级安装在无关项目里误改别人的 GOAL.md
    marker = fget(fm, "goalkit", "").lower() in truthy
    owns = (ctx["opened"] + ctx["checked"]) > 0 and (marker or bool(fget(fm, "goal", "")))
    ctx["owns"] = owns
    ctx["evidence"] = evidence_lines(body)
    ctx["unbacked"] = unbacked(body)
    ctx["verify"] = verify_items(body)
    # 两条独立的证据规则：证据段空（只要勾过就拦）、条数不足、严格模式下的 token 对不上
    ctx["lacking_empty"] = ctx["checked"] > 0 and ctx["evidence"] == 0
    ctx["lacking"] = ctx["lacking_empty"] or (
        ctx["checked"] > 0 and (ctx["evidence"] < ctx["checked"]
                                or (ctx["strict"] and bool(ctx["unbacked"]))))

    st_path = state_path(path, sid)
    st = load_state(st_path)
    ctx["st_path"] = st_path
    ctx["used"] = int(st.get("used", 0))
    # 累计轮次跨会话：新会话从状态里取不到就回落到账本镜像，避免"重开一次就清零"
    ctx["total_used"] = max(int(st.get("total_used", 0)), as_int(fget(fm, "total_used", "0"), 0))
    ctx["stall"] = int(st.get("stall_count", 0))
    ctx["streak"] = int(st.get("fail_streak", 0))
    ctx["started_at"] = int(st.get("started_at", 0))
    ctx["last_round_at"] = int(st.get("last_round_at", 0))
    ctx["melted"] = bool(st.get("melted", False))
    fail_fp = st.get("fail_fp", "") if isinstance(st.get("fail_fp", ""), str) else ""

    transcript = resolve_transcript(event.get("transcript_path") or "", sid)
    ctx["transcript"] = transcript or st.get("transcript", "")
    ctx["scanned"] = bool(transcript and os.path.isfile(transcript))
    # 游标按账本存：新会话不再从 0 重扫 4 MB。老状态里的 cursor 做一次迁移。
    cur = load_cursor(path, transcript) if ctx["scanned"] else {}
    if ctx["scanned"] and not cur and int(st.get("cursor", 0) or 0) > 0:
        cur = {"cursor": int(st.get("cursor", 0)), "seen": st.get("seen") or []}
        ctx["cursor_migrated"] = True
    ctx["cursor"] = int(cur.get("cursor", 0) or 0)
    ctx["seen"] = [str(x) for x in (cur.get("seen") or [])][-MAX_SEEN:]
    # 基线轮：该 transcript 第一次被看到，只对齐游标与 seen，不把历史算成本轮产出
    ctx["baseline"] = bool(ctx["scanned"] and not cur)

    queue = []
    for ln in section(body, "下一步").splitlines():
        t = ln.strip().lstrip("-* ").strip()
        if t and not t.startswith(("（", "例：", "例如")):
            queue.append(t)
    ctx["queue"] = queue
    ctx["next"] = queue[0] if queue else "推进下一个未勾选的验收项"
    gaps = unchecked(body)
    ctx["total_open"] = len(gaps)
    ctx["gaps"] = [g[:40] for g in gaps[:3]]
    ctx["boundary"] = first_line(body, "边界")
    ctx["tasks"] = task_pairs(body)
    ctx["task_total"] = ctx["opened"] + ctx["checked"]
    # 任务面板镜像没建全时，在拦截理由里提醒一次（可用 task_mirror:false 关掉）
    ctx["task_hint"] = bool(ctx["task_total"] and len(ctx["tasks"]) < ctx["task_total"]
                            and fget(fm, "task_mirror", "true").lower() in truthy)

    # ---- 便宜闸门优先，避免为不接管的账本付 transcript 解析成本 ----
    stop_flag = os.path.join(os.path.dirname(os.path.abspath(path)), STATE_DIR, "STOP")
    if os.path.isfile(stop_flag):
        ctx["why"] = "检测到 .goal-state/STOP，全部放行"
        return ctx
    if not ctx["owns"]:
        ctx["why"] = "不是 goal-kit 账本（无验收项或缺 goal 标记），不接管"
        return ctx
    if ctx["status"] == "done":
        if ctx["closed_by"] == "hook":
            ctx["why"] = "已收口（closed_by=hook）"
            return ctx
        if not ctx["strict_close"]:
            ctx["why"] = "status=done（未经钩子核实）"
            ctx["unverified_close"] = True
            return ctx
        ctx["reopen"] = True          # 严格模式：done 必须由钩子认定，先退回 active 重判
    elif ctx["status"] != "active":
        if ctx["status"] == "paused" and ctx["paused_by"] == "stale":
            ctx["why"] = ("账本长时间未更新，已自动暂停（防旧目标驱动新会话）。"
                          "继续：跑 `goalkit resume`")
        elif ctx["status"] == "paused" and ctx["paused_by"] == "budget":
            ctx["why"] = ("总轮次已用尽，账本已暂停。调大 `max_total_rounds` 后跑 `goalkit resume`")
        else:
            ctx["why"] = ("blocked：等你解锁（看 ## 备注）" if ctx["status"] == "blocked"
                          else "status=%s" % ctx["status"])
        return ctx

    # 过期判定：中断很久的账本不要在新会话里自动接管，避免"上次没干完"变成"这次被驱动"
    stale_h = as_int(fget(fm, "stale_after_hours", "72"), 72)
    try:
        age_h = (time.time() - os.path.getmtime(path)) / 3600.0
    except OSError:
        age_h = 0.0
    ctx["age_h"], ctx["stale_h"] = age_h, stale_h
    if stale_h > 0 and age_h > stale_h:
        ctx["mark"] = "expired"
        ctx["why"] = ("账本已 %.0f 小时未更新（阈值 %d 小时），已自动暂停，避免新会话被旧目标驱动。"
                      "继续：跑 `goalkit resume`" % (age_h, stale_h))
        return ctx
    if ctx.get("reopen"):
        ctx["status"] = "active"

    # 单段化：多个「## 验收项」会把历史段一起统计，进度与缺口都失真
    if ctx["sections"] > 1:
        ctx["multi_block"] = ctx["sections"]
        ctx["verdict"] = "block"
        ctx["why"] = "账本有 %d 个「## 验收项」段" % ctx["sections"]
        return ctx

    # ---- 到这里才扫 transcript ----
    events = []
    if ctx["scanned"]:
        lines, new_cursor = read_new_lines(transcript, ctx["cursor"])
        for line in lines:
            if not any(k in line for k in ("file_path", "notebook_path", "command", "is_error")):
                continue
            try:
                collect_events(json.loads(line), events)
            except Exception:
                continue
        ctx["cursor"] = new_cursor

    seen = set(ctx["seen"])
    ordered = list(ctx["seen"])
    for kind, val in events:
        if kind != "act":
            continue
        if val not in seen:
            seen.add(val)
            ordered.append(val)
            if not ctx["baseline"]:
                ctx["fresh"].append(val)
    ctx["seen"] = ordered[-MAX_SEEN:]      # 保序淘汰，不再 list(set) 随机截断
    ctx["baseline_n"] = len(ordered)

    # 失败计数照常累计（历史失败也是事实）；只有"动作"不算本轮产出
    cur_fp = ""
    for kind, val in events:
        if kind == "call":
            cur_fp = val
        elif kind == "ok":
            ctx["streak"], fail_fp, cur_fp = 0, "", ""
        elif kind == "err":
            ctx["streak"] = ctx["streak"] + 1 if (cur_fp and cur_fp == fail_fp) else 1
            fail_fp = cur_fp
    ctx["fail_fp"] = fail_fp

    # 基线轮既不算"有进展"，也不算"空转"：它只是一次对齐
    ctx["progress"] = True if ctx["baseline"] else (
        bool(ctx["fresh"]) or ctx["hash"] != st.get("evidence_hash", ""))

    # 拆解硬门槛：strict_decomposition 开启时，含全称量词的账本先拆好再干活
    if ctx["strict_decomp"]:
        quants = quant_items(body)
        if quants:
            ctx["decomp_block"] = quants
            ctx["verdict"] = "block"
            ctx["why"] = "拆解粒度不合规"
            return ctx
    if ctx["opened"] == 0 and not ctx["lacking"]:
        if ctx["verify"]:
            vrec = verify_fresh(ctx, None if dry else HOOK_BUDGET)
            rows = list((vrec.get("results") or {}).values())
            fails = [r for r in rows if r.get("rc") not in (0, 124)]
            pending = [r for r in rows if r.get("rc") == 124]
            if not vrec.get("ok") or vrec.get("stale"):
                ctx["verify_block"] = vrec
                ctx["verdict"] = "block"
                if vrec.get("denied"):
                    ctx["why"] = "逐条验收未授权：先在本项目跑一次 `goalkit trust`（改命令后需重跑）"
                elif vrec.get("incomplete") or pending:
                    ctx["why"] = ("逐条验收未跑完（%d 条超预算）：先跑 `goalkit run` 把结果落盘"
                                  % max(len(pending), 1))
                elif fails:
                    ctx["why"] = "逐条验收未通过（%d 条失败）" % len(fails)
                else:
                    ctx["why"] = "逐条验收未运行或结果已过期"
                return ctx
        cmds = gate_commands(body)
        if ctx["gate_required"] and cmds:
            rec = load_state(gate_file(path))
            # 门禁必须对"当前这版账本"有效：命令集合一致 + 证据/勾选未变（fp 一致）
            fresh = rec.get("ok") is True and rec.get("hash") == gate_hash(cmds) \
                and rec.get("fp") == ctx["hash"]
            if not fresh:
                ctx["gate_block"] = True
                ctx["verdict"] = "block"
                ctx["why"] = "验收命令未通过、未运行，或账本在上次通过后又改过"
                return ctx
        ctx["mark"] = "done"
        ctx["why"] = "验收项全部勾选且证据对得上"
        return ctx
    if ctx["max_rounds"] > 0 and ctx["used"] >= ctx["max_rounds"]:
        ctx["mark"] = "exhausted"
        ctx["why"] = "轮次用尽 %d/%d" % (ctx["used"], ctx["max_rounds"])
        return ctx
    if ctx["max_total"] > 0 and ctx["total_used"] >= ctx["max_total"]:
        ctx["mark"] = "exhausted"
        ctx["budget_total"] = True
        ctx["why"] = "总轮次用尽 %d/%d（跨会话累计）" % (ctx["total_used"], ctx["max_total"])
        return ctx
    if ctx["deadline"] > 0 and ctx["started_at"]:
        used_min = max(int((time.time() - ctx["started_at"]) / 60), 0)
        if used_min >= ctx["deadline"]:
            ctx["mark"] = "exhausted"
            ctx["why"] = "超出时间预算 %d 分钟（上限 %d）" % (used_min, ctx["deadline"])
            return ctx

    ctx["stall"] = 0 if ctx["progress"] else ctx["stall"] + 1
    if ctx["stall"] >= ctx["noprog"]:
        ctx["mark"] = "stalled"
        ctx["why"] = "连续 %d 轮无新证据" % ctx["stall"]
        return ctx
    if 0 < ctx["retry"] * 2 <= ctx["streak"]:
        ctx["mark"] = "paused"
        ctx["why"] = "同一调用连续失败 %d 次，先停手" % ctx["streak"]
        return ctx

    if ctx.get("reopen"):
        ctx["close_incomplete"] = True
    ctx["verdict"] = "block"
    return ctx

def build_reason(ctx, round_no=None):
    if ctx.get("close_incomplete"):
        # 先说清"为什么本来该收口却没算"，再接具体缺口
        head = ("账本原先写着 status: done，但收口条件不成立，已退回 active（strict_close 已开）。")
        return head + build_reason(dict(ctx, close_incomplete=False), round_no)
    if ctx.get("multi_block"):
        return ("账本有 %d 个「## 验收项」段，进度会跨段累加——已完成的旧段被当成当前项统计。"
                "把历史段移进 `## 归档`（只留标题 + 日期 + 一行结论），只保留一段「## 验收项」后再继续。"
                "明细不用搬，`.goal-state/rounds.jsonl` 里有全量记录。" % ctx["multi_block"])
    if ctx.get("decomp_block"):
        q = ctx["decomp_block"]
        return ("strict_decomposition 已开：%d 条验收项含全称量词（%s…）。"
                "先拆成逐条原子项（N 个交付物 = N 条），再继续。"
                % (len(q), "；".join(q[:2])))
    if ctx.get("verify_block"):
        rec = ctx["verify_block"]
        res = rec.get("results") or {}
        if rec.get("denied"):
            return ("逐条验收未授权：本项目还没信任这组命令。确认账本可信后跑一次 "
                    "`goalkit trust`（只授权当前这批命令；改了 verify 要重跑）。")
        if rec.get("incomplete"):
            pend = [r for r in res.values() if r.get("rc") == 124]
            return ("逐条验收没跑完（%d 条超预算）：先跑 `goalkit run` 把结果落盘，"
                    "之后的 Stop 直接复用，不会重复执行。" % max(len(pend), 1))
        fails = [r for r in res.values() if r.get("rc") != 0]
        if fails:
            return ("逐条验收未通过 %d/%d 条：%s。先修复对应产物或 verify 命令；"
                    "`goalkit run` 可复跑查看输出。"
                    % (len(fails), len(res),
                       "；".join("%s（rc=%d）" % (f["item"][:30], f["rc"]) for f in fails[:3])))
        return "逐条验收未运行或结果已过期：执行 `goalkit run` 后再结束。"
    if ctx.get("gate_block"):
        return ("验收项都勾了，但「验收命令」没通过或没跑过。先执行 `goalkit run`"
                "（或 python3 hooks/goal_gate.py --check --run），全绿后再结束。")
    if ctx["lacking"]:
        if ctx.get("lacking_empty"):
            head = "有 %d 条已勾选，但「## 证据」是空的" % ctx["checked"]
            return (head + "。每勾一条就要有一行可核验凭证（命令输出 / 文件路径 / 行数 / 状态码）；"
                    "没证据就把勾去掉。")
        if ctx["unbacked"]:
            head = ("有 %d 条已勾选项在「证据」里找不到对应凭证：%s"
                    % (len(ctx["unbacked"]), "；".join(ctx["unbacked"][:3])))
        else:
            head = ("验收项已全部勾选，但「证据」只有 %d 条、勾选 %d 条，对不上"
                    % (ctx["evidence"], ctx["checked"]))
        return (head + "。逐条补上可核验的凭证（命令输出 / 文件路径 / 行数 / 状态码），"
                "或把对应项改回未勾选；追加的新项必须先补证据再勾选。")
    n = ctx["used"] if round_no is None else round_no
    parts = ["目标未收口：%s。" % ctx["goal"]]
    if ctx.get("baseline"):
        parts.append("本轮是基线轮：已对齐历史 %d 个动作，不计入进展；从下一轮开始计。"
                     % ctx.get("baseline_n", len(ctx.get("seen") or [])))
    if ctx["max_rounds"] > 0:
        parts.append("第 %d/%d 轮（剩 %d 轮）。"
                     % (n, ctx["max_rounds"], max(ctx["max_rounds"] - n, 0)))
    q = ctx.get("queue") or []
    if len(q) > 1:
        parts.append("下一步（队列剩 %d 项）：%s；随后：%s。"
                     % (len(q), q[0], "、".join(q[1:3]) + ("…" if len(q) > 3 else "")))
    else:
        parts.append("下一步：%s。" % ctx["next"])
    if ctx.get("gaps"):
        parts.append("缺口（%d 项未完成）：%s。" % (ctx["total_open"], "；".join(ctx["gaps"])))
    if ctx.get("boundary"):
        parts.append("边界（不许破坏）：%s。" % ctx["boundary"])
    if ctx.get("task_hint"):
        parts.append("任务面板还缺 %d 条镜像（%d/%d）：先跑 `/goal tasks` 建一下；不建不影响判定。"
                     % (ctx["task_total"] - len(ctx["tasks"]), len(ctx["tasks"]), ctx["task_total"]))
    if ctx["retry"] > 0 and ctx["streak"] >= ctx["retry"]:
        parts.append("同一调用已连续失败 %d 次：换参数或换工具，别原样重试。" % ctx["streak"])
    parts.append("把本轮实际产出写进「证据」，没有新证据不得标记完成。")
    parts.append("不要向用户请示是否继续——直接按「下一步」队列推进，直到全部勾选或熔断。")
    return "".join(parts)

def persist(ctx):
    if ctx.get("dry"):
        return
    fm, body = ctx["fm"], ctx["body"]
    # 自动记录可只留最近 N 行；全量在 .goal-state/rounds.jsonl（0 = 全留）
    keep = as_int(fget(fm, "auto_note_keep", "0"), 0)
    if keep > 0:
        body = trim_auto_notes(body, keep)
    if ctx["mark"] == "expired":
        # 过期自动暂停：写回账本，避免每次 Stop 都重新判一遍；resume 即可恢复
        fm = fset(fm, "status", "paused")
        fm = fset(fm, "paused_by", "stale")
        fm = fset(fm, "paused_at", time.strftime("%Y-%m-%d"))
    elif ctx.get("budget_total"):
        # 总轮次封顶：暂停而不是静默放行，胶囊上能看见"已暂停"
        fm = fset(fm, "status", "paused")
        fm = fset(fm, "paused_by", "budget")
        fm = fset(fm, "paused_at", time.strftime("%Y-%m-%d"))
    elif ctx["mark"] == "done":
        fm = fset(fm, "status", "done")
        fm = fset(fm, "closed_by", "hook")          # 收口由钩子认定，便于区分手改
        fm = fset(fm, "closed_at", time.strftime("%Y-%m-%d"))
    elif ctx.get("reopen"):
        fm = fset(fm, "status", "active")
        fm = fset(fm, "closed_by", "")
    fm = fset(fm, "used", str(ctx["used"]))
    fm = fset(fm, "total_used", str(ctx["total_used"]))
    fm = fset(fm, "stall_count", str(ctx["stall"]))
    fm = fset(fm, "evidence_hash", ctx["hash"])
    save_text(ctx["path"], fm, body)
    save_state(ctx["st_path"], {
        "session_id": ctx["sid"],
        "goal": ctx["path"],
        "transcript": ctx.get("transcript", ""),
        "used": ctx["used"],
        "total_used": ctx["total_used"],
        "stall_count": ctx["stall"],
        "fail_streak": ctx["streak"],
        "fail_fp": ctx.get("fail_fp", ""),
        "evidence_hash": ctx["hash"],
        "started_at": ctx.get("started_at", 0),
        "last_round_at": ctx.get("last_round_at", 0),
        "melted": bool(ctx.get("melted", False)),
        "updated": int(time.time()),
    })
    # 游标与 seen 按账本存，新会话接着上次的位置读，不再从 0 重扫
    save_cursor(ctx["path"], ctx.get("transcript", ""), {
        "cursor": ctx["cursor"],
        "seen": ctx["seen"],
        "updated": int(time.time()),
    })

def is_user_scope_copy():
    # Windows 路径大小写不敏感：统一 normcase 再比，否则 C:\ 与 c:\ 会让让位失效、双跑双计
    me = os.path.normcase(os.path.abspath(__file__))
    home = os.path.normcase(os.path.abspath(os.path.expanduser("~")))
    return me.startswith(os.path.join(home, ".workbuddy") + os.sep) or \
        me.startswith(os.path.join(home, ".codebuddy") + os.sep)

def project_dirs(cwd):
    """项目级配置根：WorkBuddy 用 .workbuddy；.codebuddy 是 CodeBuddy CLI 的旧默认。"""
    return [os.path.join(cwd, ".workbuddy"), os.path.join(cwd, ".codebuddy")]

def project_hook_present(cwd):
    for d in project_dirs(cwd):
        if hook_commands(os.path.join(d, "settings.json")):
            return True
    return False

def hook_commands(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return ["<settings.json 解析失败>"]
    cmds = []
    for entry in ((data.get("hooks") or {}).get("Stop") or []):
        for item in entry.get("hooks", []):
            cmd = item.get("command", "")
            if "goal_gate" in cmd:
                cmds.append(cmd)
    return cmds

def log_allow(ctx):
    """放行也留一行机读记录（10 分钟内同因去重）。否则事后无法回答"为什么没接管"。"""
    state_dir = os.path.join(os.path.dirname(os.path.abspath(ctx["path"])), STATE_DIR)
    if not os.path.isdir(state_dir):
        return
    append_round_log(ctx["path"], {
        "at": int(time.time()), "session": ctx.get("sid", ""),
        "goal": os.path.basename(ctx["path"]), "round": ctx.get("used", 0),
        "kind": "allow", "stall": ctx.get("stall", 0), "streak": ctx.get("streak", 0),
        "n_actions": 0, "why": (ctx.get("why") or "")[:60],
    }, dedup_window=600)

