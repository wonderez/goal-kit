# -*- coding: utf-8 -*-
"""报告层：--status / --check / --doctor（含 --live）与终端排版。只读，不参与 Stop 判定。"""

import json
import os
import re
import shutil
import sys
import time
import unicodedata

from gk_ledger import (DEFAULT_MAX, DEFAULT_NOPROG, DEFAULT_RETRY, accept_sections, as_int,
                       checked_items, checked_list, evidence_lines, fget, fuzzy_items,
                       open_items, quant_items, section, split_front, task_pairs, unbacked,
                       unchecked, verify_items)
from gk_core import (AUTO_SECTION, build_reason, decide, find_goal_files, hook_commands,
                     is_user_scope_copy)
from gk_ops import gate_file, gate_hash, run_gates, trusted, verify_file, verify_fresh
from gk_state import (STATE_DIR, append_round_log, auto_note, load_cursor, load_state,
                      read_text, resolve_transcript, save_state, scan_transcript)

STATUS_STYLE = {"active": ("●", "36"), "done": ("✓", "32"), "paused": ("⏸", "33"),
                "blocked": ("✋", "33"), "stalled": ("⊘", "33"), "exhausted": ("⊘", "33")}

def settings_paths(cwd):
    home = os.path.expanduser("~")
    paths = [("项目 .workbuddy", os.path.join(cwd, ".workbuddy", "settings.json")),
             ("项目 .codebuddy", os.path.join(cwd, ".codebuddy", "settings.json"))]
    paths += [("用户 .workbuddy", os.path.join(home, ".workbuddy", "settings.json")),
              ("用户 .codebuddy", os.path.join(home, ".codebuddy", "settings.json"))]
    return paths

def hooks_disabled(path):
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    return bool(data.get("disableAllHooks")) or bool(data.get("allowManagedHooksOnly"))

def live_check(state_files):
    """拿状态里的 transcript 与账本「自动记录」对账，验证解析有没有漏抓。"""
    latest = max(state_files, key=lambda p: load_state(p).get("updated", 0))
    st = load_state(latest)
    raw = st.get("transcript", "")
    tp = resolve_transcript(raw, st.get("session_id", ""))
    goal = st.get("goal", "")
    if not tp:
        note = "（状态里没有 transcript，先跑一轮）" if not raw else \
            "（transcript 路径不存在，可能已清理或编码不匹配）"
        print("实时校验    : —" + note)
        return True
    if goal and os.path.isfile(goal):
        gfm = split_front(read_text(goal) or "")[0]
        if gfm and fget(gfm, "status", "active").lower() != "active":
            print("实时校验    : —（账本已收口，不强制对账；自动记录覆盖每轮）")
            return True
    events = scan_transcript(tp)
    acts = [v for k, v in events if k == "act"]
    writes = [a for a in acts if a.startswith("w:")]
    reads = [a for a in acts if a.startswith("r:")]
    cmds = [a for a in acts if a.startswith("cmd:")]
    auto_n = 0
    if goal and os.path.isfile(goal):
        body = split_front(read_text(goal) or "")[1]
        auto_n = len([ln for ln in section(body, AUTO_SECTION).splitlines()
                      if ln.strip().startswith("-")])
    shape = "写 %d / 读 %d / 命令 %d" % (len(writes), len(reads), len(cmds))
    if not acts:
        print("实时校验    : ✗ transcript 里没解析到动作（字段可能又不匹配）")
        return False
    if auto_n == 0:
        # 只有基线轮时账本里还没有自动记录，但游标里应当已经有 seen——那也算对齐成功
        seen_n = len(load_cursor(goal, tp).get("seen") or [])
        if seen_n:
            print("实时校验    : ✓ 解析到 %d 个动作（%s），已写入游标 %d 条（尚未到记录轮）"
                  % (len(acts), shape, seen_n))
            return True
        print("实时校验    : ✗ 解析到 %d 个动作（%s），但账本「自动记录」与游标都是空的"
              % (len(acts), shape))
        return False
    print("实时校验    : ✓ 解析到 %d 个动作（%s），账本记了 %d 轮" % (len(acts), shape, auto_n))
    return True

def doctor_mode(argv):
    goal = ""
    if "--goal" in argv:
        idx = argv.index("--goal")
        if idx + 1 < len(argv):
            goal = argv[idx + 1]
    files = [os.path.abspath(goal)] if goal else find_goal_files({})
    path = files[0] if files else None
    cwd = os.path.dirname(path) if path else os.getcwd()
    print("== goal-kit doctor ==")
    blocking = 0
    warns = 0

    if path and os.path.isfile(path):
        fm, body = split_front(read_text(path) or "")
        if fm is None:
            print("账本        : %s  ✗ 缺 frontmatter" % path)
            blocking += 1
        else:
            print("账本        : ✓ status=%s，未勾 %d / 共 %d（%s）"
                  % (fget(fm, "status", "?"), open_items(body),
                     open_items(body) + checked_items(body), path))
            size_kb = os.path.getsize(path) / 1024.0
            secs = accept_sections(body)
            if secs > 1:
                print("账本结构  : ✗ %d 个「## 验收项」段——历史段会被当成当前项统计" % secs)
                print("            → 把旧段移进 `## 归档`（只留标题 + 日期 + 一行结论），只保留一段")
                blocking += 1
            if checked_items(body) > 0 and evidence_lines(body) == 0:
                print("证据段    : ✗ 勾了 %d 条，但「## 证据」是空的" % checked_items(body))
                blocking += 1
            if size_kb > 32:
                print("账本体积  : ⚠ %.0f KB（建议 ≤12 KB）——最大段落 %s"
                      % (size_kb, biggest_section(body)))
                print("            → 历史证据压成一行结论；自动记录已在 rounds.jsonl，不必留在账本里")
                warns += 1
            if (fget(fm, "status", "").lower() == "done"
                    and fget(fm, "closed_by", "").lower() != "hook"):
                print("收口核实  : ⚠ status=done 但不是钩子收的（证据 %d / 勾选 %d）"
                      % (evidence_lines(body), checked_items(body)))
                print("            → 想强制核实：frontmatter 加 `strict_close: true`，"
                      "钩子会把证据不足的 done 退回 active")
                warns += 1
            if (fget(fm, "status", "active").lower() == "active"
                    and open_items(body) == 0 and checked_items(body) > 0):
                ub = unbacked(body)
                print("收口诊断  : ⚠ 全勾未收口——证据 %d 条 / 勾选 %d 条%s"
                      % (evidence_lines(body), checked_items(body),
                         ("，%d 条缺凭证" % len(ub)) if ub else ""))
                for item in ub[:3]:
                    print("            - %s" % item)
                print("两条出路  : 1) 给上面各项补证据行，收口自动完成；2) 把追加项改回 - [ ] 重新排队")
                warns += 1
            if len(files) > 1:
                print("多目标      : %d 个账本，按文件名排队：%s"
                      % (len(files), "、".join(os.path.basename(f) for f in files[:4])))
    else:
        print("账本        : ✗ 未找到 GOAL.md 或 GOALS/*.md（%s）" % cwd)
        blocking += 1

    found = []
    for label, sp in settings_paths(cwd):
        cmds = hook_commands(sp)
        if cmds is None:
            print("钩子注册    : %-14s —（无此文件）" % label)
        elif cmds:
            found.append((label, sp, cmds[0]))
            print("钩子注册    : %-14s ✓ %s" % (label, sp))
        else:
            print("钩子注册    : %-14s ✗ 无 goal_gate 条目" % label)
    if not found:
        print("            → 四处都没有注册 goal_gate；先跑 install.py --scope project")
        blocking += 1
    elif len(found) > 1:
        print("重复注册    : ✗ %d 处都挂了钩子 → 每次 Stop 会跑 %d 次，轮次翻倍"
              % (len(found), len(found)))
        for label, sp, _ in found:
            print("            · %s %s" % (label, sp))
        print("            → 只留一处：install.py --uninstall --scope project|user")
        blocking += 1

    gated = [sp for _, sp in settings_paths(cwd) if hooks_disabled(sp)]
    if gated:
        print("钩子闸门    : ✗ 被全局关闭（disableAllHooks / allowManagedHooksOnly）")
        print("            → %s" % gated[0])
        blocking += 1

    if found:
        m = re.match(r'^"([^"]+)"', found[0][2]) or re.match(r"^(\S+)", found[0][2])
        exe = m.group(1) if m else ""
        ok = os.path.isfile(exe) if os.path.isabs(exe) else bool(shutil.which(exe))
        print("解释器      : %-14s %s" % (exe or "?", "✓" if ok else "✗ 找不到，钩子会失败"))
        if not ok:
            blocking += 1

    bash = shutil.which("bash")
    if os.name == "nt":
        print("Git Bash    : %s" % ("✓ " + bash if bash else "✗ 未找到（Windows 钩子走 Git Bash）"))
        if not bash:
            blocking += 1

    state_dir = os.path.join(cwd, STATE_DIR)
    files_st = []
    if os.path.isdir(state_dir):
        files_st = [os.path.join(state_dir, n) for n in os.listdir(state_dir)
                    if n.endswith(".json") and n not in ("gate.json", "verify.json")
                    and not n.startswith("cursor.")]
    if os.path.isfile(os.path.join(state_dir, "STOP")):
        print("STOP 开关   : 存在（当前全部放行）")
    if not files_st:
        print("触发记录    : 无（钩子从未在此目录跑过）")
        print("            → 判据：跑一轮后看 GOAL.md 的 used 是否 +1")
    else:
        latest = max(files_st, key=lambda p: load_state(p).get("updated", 0))
        st = load_state(latest)
        ts = st.get("updated", 0)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "未知"
        print("触发记录    : %d 个会话文件，最近 %s（used=%s，游标=%s）"
              % (len(files_st), when, st.get("used", 0), st.get("cursor", 0)))
        rlog = os.path.join(state_dir, "rounds.jsonl")
        if os.path.isfile(rlog):
            try:
                n = sum(1 for _ in open(rlog, encoding="utf-8", errors="replace"))
            except OSError:
                n = 0
            print("轮次日志    : %d 行（%s）" % (n, rlog))
        if path and os.path.isfile(path):
            fm2 = split_front(read_text(path) or "")[0]
            if fm2 and fget(fm2, "status", "").lower() == "active" and ts:
                idle_h = (time.time() - ts) / 3600.0
                if idle_h > 6:
                    print("心跳        : ⚠ 最近一次触发在 %.0f 小时前，可能被中断（Esc / API 错误不触发 Stop）"
                          % idle_h)
        gate = load_state(os.path.join(state_dir, "gate.json"))
        if gate:
            print("验收门      : %s（%s 前）"
                  % ("全绿" if gate.get("ok") else "有失败",
                     "刚刚" if time.time() - gate.get("at", 0) < 120
                     else "%d 分钟" % int((time.time() - gate.get("at", 0)) / 60)))

    if "--live" in argv:
        if not files_st:
            print("实时校验    : —（还没有触发记录）")
        elif not live_check(files_st):
            blocking += 1

    if blocking:
        print("结论        : %d 项需处理%s" % (blocking, ("（另有 %d 条告警）" % warns) if warns else ""))
    elif warns:
        print("结论        : 通过（%d 条告警，不影响运行）" % warns)
    else:
        print("结论        : 全部通过")
    sys.exit(0 if blocking == 0 else 1)


def biggest_section(body):
    """体积构成里最大的一段，给 doctor 的体积建议指方向。"""
    parts = re.split(r"(?m)^##[ \t]*(.+?)[ \t]*$", body)
    best, name = 0, "前言"
    for i in range(1, len(parts) - 1, 2):
        chunk = parts[i + 1]
        if len(chunk) > best:
            best, name = len(chunk), parts[i].strip()
    return "%s（%.0f%%）" % (name, 100.0 * best / max(len(body), 1))

def dwidth(s):
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)

def cut(s, limit):
    out, width = "", 0
    for ch in s:
        step = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if width + step > limit:
            break
        out += ch
        width += step
    return out + ("…" if dwidth(s) > limit else "")

def pad(s, limit):
    return s + " " * max(0, limit - dwidth(s))

def paint(text, code):
    if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
        return text
    return "\033[%sm%s\033[0m" % (code, text)


STATUS_STYLE = {"active": ("●", "36"), "done": ("✓", "32"), "paused": ("⏸", "33"),
                "blocked": ("✋", "33"), "stalled": ("⊘", "33"), "exhausted": ("⊘", "33")}

def merge_latest_state(ctx):
    """把"最近一个真实会话"的计数并进 ctx；--status / --check 共用。"""
    stem = os.path.splitext(os.path.basename(ctx["path"]))[0]
    sdir = os.path.join(os.path.dirname(os.path.abspath(ctx["path"])), STATE_DIR)
    if not os.path.isdir(sdir):
        return ctx
    cands = [os.path.join(sdir, n) for n in os.listdir(sdir)
             if n.endswith(".%s.json" % stem)]
    if not cands:
        return ctx
    latest = load_state(max(cands, key=lambda p: load_state(p).get("updated", 0)))
    for key in ("used", "total_used", "stall_count", "fail_streak", "started_at", "last_round_at"):
        if key in latest:
            ctx[{"stall_count": "stall"}.get(key, key)] = latest[key]
    return ctx

def rounds_text(used, maximum, total=0):
    base = max(int(used or 0), int(total or 0))
    if total and total > used:
        return "累计 %d 轮" % base
    return "%d/%s 轮" % (base, "∞" if maximum <= 0 else maximum)

def left_text(used, maximum, total=0):
    if maximum <= 0:
        return "不限"
    return "%d 轮" % max(maximum - max(int(used or 0), int(total or 0)), 0)

def status_mode(argv):
    goal = ""
    if "--goal" in argv:
        idx = argv.index("--goal")
        if idx + 1 < len(argv):
            goal = argv[idx + 1]
    files = [os.path.abspath(goal)] if goal else find_goal_files({})
    if not files:
        print("没有账本。先 /goal <目标>，或在该目录放一个 GOAL.md")
        sys.exit(1)

    bar = "─" * 74
    for i, path in enumerate(files):
        ctx = decide(path, "--status", {}, dry=True)
        if ctx is None:
            continue
        ctx = merge_latest_state(ctx)
        dot, color = STATUS_STYLE.get(ctx["status"], ("?", "0"))
        left = cut(ctx["goal"], 44)
        right = rounds_text(ctx["used"], ctx["max_rounds"], ctx["total_used"])
        print()
        print("  %s %s %s" % (paint(dot, color), pad(left, 46), right))
        print("  " + bar)

        checked = checked_list(ctx["body"])
        opened = unchecked(ctx["body"])
        rows = [(True, t) for t in checked] + [(False, t) for t in opened]
        for done, text in rows[:8]:
            mark = paint("✓", "32") if done else paint("○", "90")
            print("  %s %s" % (mark, cut(text, 66)))
        if len(rows) > 8:
            print("  … 还有 %d 项" % (len(rows) - 8))

        gate = load_state(gate_file(path))
        if gate:
            gate_txt = "%s（%d 分钟前）" % (paint("全绿", "32") if gate.get("ok") else paint("有失败", "31"),
                                         max(int((time.time() - gate.get("at", 0)) / 60), 0))
        else:
            gate_txt = paint("未运行", "90")
        print("  " + bar)
        print("  %s %s    %s %s    %s %s" % (
            pad("证据", 6), paint("%d 条" % ctx["evidence"], "0"),
            pad("门禁", 6), gate_txt,
            pad("剩余", 6), left_text(ctx["used"], ctx["max_rounds"], ctx["total_used"])))
        print("  %s %d/%d     %s %d/%d" % (
            pad("无进展", 6), ctx["stall"], ctx["noprog"],
            pad("同调用失败", 6), ctx["streak"], ctx["retry"]))
        if ctx.get("max_total"):
            print("  %s %s（跨会话累计）" % (pad("总轮次", 6),
                                         rounds_text(ctx["total_used"], ctx["max_total"])))
        if ctx["boundary"]:
            print("  %s %s" % (pad("边界", 6), cut(ctx["boundary"], 62)))
        if ctx.get("unverified_close"):
            print("  %s %s" % (pad("收口", 6), "未核实（手改 done，closed_by≠hook）"))
        nxt_txt = ctx["next"]
        if len(ctx.get("queue") or []) > 1:
            nxt_txt += "（队列剩 %d 项）" % len(ctx["queue"])
        print("  %s %s" % (pad("下一步", 6), cut(nxt_txt, 62)))
        if ctx["last_round_at"]:
            print("  %s %s" % (pad("最后触发", 6),
                               "%d 分钟前" % max(int((time.time() - ctx["last_round_at"]) / 60), 0)))
        if len(files) > 1 and i < len(files) - 1:
            print("  %s" % paint("↓ 下一个目标", "90"))
    print()
    sys.exit(0)

def check_mode(argv):
    goal = ""
    if "--goal" in argv:
        idx = argv.index("--goal")
        if idx + 1 < len(argv):
            goal = argv[idx + 1]
    files = [os.path.abspath(goal)] if goal else find_goal_files({})
    if not files:
        print("找不到 GOAL.md / GOALS/*.md，先运行 /goal <目标>")
        sys.exit(1)

    ctx = None
    for f in files:
        cand = decide(f, "--check", {}, dry=True)
        if cand is None:
            continue
        if ctx is None:
            ctx = cand
        if cand["verdict"] == "block":
            ctx = cand
            break
    if ctx is None:
        print("账本结构不对：需要 --- frontmatter ---")
        sys.exit(1)

    ctx = merge_latest_state(ctx)

    gate_run = None
    if "--run" in argv:
        gate_run = run_gates(ctx)
        cmds, results, ok = gate_run
        if cmds:
            save_state(gate_file(ctx["path"]), {
                "at": int(time.time()), "ok": ok, "hash": gate_hash(cmds),
                "fp": ctx["hash"],
                "results": [{"cmd": r["cmd"], "rc": r["rc"], "ms": r["ms"]} for r in results],
            })
            # 门禁结果变了，重算一次判定，别让上面显示过期的结论
            ctx = merge_latest_state(decide(ctx["path"], "--check", {}, dry=True) or ctx)

    if len(files) > 1:
        print("多目标    : %d 个账本，驱动 %s" % (len(files), os.path.basename(ctx["path"])))
    verdict = "拦截（会继续下一轮）" if ctx["verdict"] == "block" else "放行"
    if ctx["verdict"] != "block" and ctx["mark"]:
        verdict = "放行（%s）" % ctx["why"]
    print("账本      : %s" % ctx["path"])
    print("目标      : %s" % ctx["goal"])
    print("状态      : %s" % ctx["status"])
    if ctx["sections"] > 1:
        print("账本结构  : ✗ %d 个「## 验收项」段（多段会拦，先合并）" % ctx["sections"])
    if ctx.get("unverified_close"):
        print("收口核实  : ⚠ status=done 但 closed_by≠hook（strict_close 未开，放行）")
    if not ctx["owns"]:
        print("归属      : 非 goal-kit 账本 → 不接管（无验收项或缺 goal 标记）")
    print("轮次      : %d/%s（本会话）  累计 %d"
          % (ctx["used"], "∞" if ctx["max_rounds"] <= 0 else ctx["max_rounds"], ctx["total_used"]))
    if ctx["deadline"]:
        mins = max(int((time.time() - ctx["started_at"]) / 60), 0) if ctx["started_at"] else 0
        print("时间预算  : %d/%d 分钟" % (mins, ctx["deadline"]))
    print("验收项    : 未勾 %d / 共 %d" % (ctx["opened"], ctx["opened"] + ctx["checked"]))
    print("证据      : %d 条（勾选 %d 条）%s"
          % (ctx["evidence"], ctx["checked"], "  ← 对不上" if ctx["lacking"] else ""))
    if ctx["unbacked"]:
        print("证据匹配  : %d 条勾选找不到凭证%s"
              % (len(ctx["unbacked"]), "（strict 已开，会拦）" if ctx["strict"] else "（strict 未开，仅提示）"))
        for item in ctx["unbacked"][:3]:
            print("            - %s" % item)
    fuzzy = fuzzy_items(ctx["body"])
    if fuzzy:
        print("可判定性  : %d 条模糊，改成「命令 / 文件 / 数字」才有意义" % len(fuzzy))
        for item in fuzzy[:3]:
            print("            - %s" % item[:40])
    else:
        print("可判定性  : 通过（未见模糊表述）")
    quants = quant_items(ctx["body"])
    if quants:
        tail = "（strict_decomposition 已开，会拦）" if ctx.get("strict_decomp") else "（提示，不拦截）"
        print("拆解粒度  : %d 条含全称量词（全部/所有/每个…），建议拆成逐条原子项%s" % (len(quants), tail))
        for item in quants[:3]:
            print("            - %s" % item)
    if ctx["verify"]:
        rec = load_state(verify_file(ctx["path"]))
        if rec.get("fp") == ctx["hash"] and rec.get("results"):
            res = list(rec["results"].values())
            bad = sum(1 for r in res if r.get("rc") != 0)
            stat = "结果有效：%d 过 %d 挂" % (len(res) - bad, bad)
        else:
            stat = "未运行或已过期（--run 会执行）"
        if not trusted(ctx["path"], [it["cmd"] for it in ctx["verify"]], "verify"):
            stat = "未授权（先跑 goalkit trust）"
        print("逐条验收  : %d 条带 verify（%s）" % (len(ctx["verify"]), stat))
    total = ctx["opened"] + ctx["checked"]
    if total:
        print("任务映射  : %d/%d 项已建任务" % (len(ctx["tasks"]), total))
    if ctx["status"] == "active" and ctx["owns"]:
        print("新鲜度    : %.1f 小时前更新（过期阈值 %d 小时）" % (ctx["age_h"], ctx["stale_h"]))
    print("连续失败  : %d 次（同一调用，阈值 %d）" % (ctx["streak"], ctx["retry"]))
    print("无进展    : %d 轮（阈值 %d）" % (ctx["stall"], ctx["noprog"]))
    print("判定      : %s" % verdict)
    print("理由      : %s" % (build_reason(ctx, ctx["used"] + 1) if ctx["verdict"] == "block" else ctx["why"]))
    print("提示      : 不带 --run 时只读；--run 会执行「## 验收命令」与逐条 verify 并写 .goal-state/")

    v_run = None
    if "--run" in argv and ctx["verify"]:
        v_run = verify_fresh(dict(ctx, dry=False))
        print("\n== 逐条验收 ==")
        if v_run.get("denied"):
            print("未授权：先在本项目跑一次 goalkit trust（绑定当前命令集合）")
        for r in v_run["results"].values():
            print("%s  %-40s %4dms  rc=%d" % ("PASS" if r["rc"] == 0 else "FAIL",
                                              r["item"][:40], r["ms"], r["rc"]))
            if r["rc"] != 0 and r.get("tail"):
                for line in r["tail"].splitlines()[-2:]:
                    print("      | %s" % line[:100])
        print("结论      : %s（已写入 .goal-state/verify.json）" % ("全过" if v_run["ok"] else "有失败"))

    if gate_run is not None:
        cmds, results, ok = gate_run
        if not cmds:
            print("\n验收命令  : —（账本没有「## 验收命令」段）")
            sys.exit(0 if (v_run is None or v_run["ok"]) else 1)
        print("\n== 验收命令 ==")
        for r in results:
            print("%s  %-50s %4dms  rc=%d" % ("PASS" if r["rc"] == 0 else "FAIL",
                                              r["cmd"][:50], r["ms"], r["rc"]))
            if r["rc"] != 0 and r["tail"]:
                for line in r["tail"].splitlines()[-3:]:
                    print("      | %s" % line[:100])
        print("结论      : %s（已写入 .goal-state/gate.json）" % ("全绿" if ok else "有失败"))
        sys.exit(0 if (ok and (v_run is None or v_run["ok"])) else 1)
    if v_run is not None:
        sys.exit(0 if v_run["ok"] else 1)

