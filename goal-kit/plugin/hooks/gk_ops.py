# -*- coding: utf-8 -*-
"""执行层：验收命令、逐条 verify、工作目录与结果落盘。

judge（gk_core.decide）只决定"该不该拦"，这里只负责"真去跑"。
"""

import hashlib
import os
import subprocess
import time

from gk_ledger import section
from gk_state import STATE_DIR, load_state, save_state

def gate_commands(body):
    """「## 验收命令」里的每条 shell：- `pytest -q` 或 - pytest -q。"""
    cmds = []
    for ln in section(body, "验收命令").splitlines():
        s = ln.strip()
        if not s or (s.startswith("（") and s.endswith("）")):
            continue
        if s.startswith("- "):
            s = s[2:]
        s = s.strip().strip("`").strip()
        if s:
            cmds.append(s)
    return cmds

def gate_hash(cmds):
    return hashlib.sha1("\n".join(cmds).encode("utf-8")).hexdigest()[:12]

def run_one(cmd, cwd, timeout=120):
    start = time.time()
    try:
        p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        rc = p.returncode
        tail = ((p.stdout or "") + (p.stderr or "")).strip()[-400:]
    except subprocess.TimeoutExpired:
        rc, tail = 124, "timeout after %ds" % timeout
    except Exception as exc:
        rc, tail = 125, str(exc)[:200]
    return rc, int((time.time() - start) * 1000), tail

def job_cwd(ctx):
    """作业目录：frontmatter 的 workspace 优先（账本在 A、实际改动在 B）。"""
    ws = (ctx.get("workspace") or "").strip()
    if ws and os.path.isdir(ws):
        return ws
    return os.path.dirname(os.path.abspath(ctx["path"])) or "."

def run_gates(ctx, budget=None):
    """执行「## 验收命令」。budget 为总预算秒数，逐条递减；None 表示每条独立 120 s。"""
    cmds = gate_commands(ctx["body"])
    results, ok = [], True
    cwd = job_cwd(ctx)
    deadline = time.time() + budget if budget else None
    for cmd in cmds:
        timeout = 120
        if deadline:
            timeout = int(deadline - time.time())
            if timeout <= 0:
                ok = False
                results.append({"cmd": cmd, "rc": 124, "ms": 0, "tail": "预算用尽，未执行"})
                continue
        rc, ms, tail = run_one(cmd, cwd, timeout)
        ok = ok and rc == 0
        results.append({"cmd": cmd, "rc": rc, "ms": ms, "tail": tail})
    return cmds, results, ok

def gate_file(goal_path):
    return os.path.join(os.path.dirname(os.path.abspath(goal_path)), STATE_DIR, "gate.json")

def verify_file(goal_path):
    return os.path.join(os.path.dirname(os.path.abspath(goal_path)), STATE_DIR, "verify.json")

def verify_fresh(ctx, budget=None):
    """逐条可执行验收：fp（证据+勾选）一致的结果可复用；否则实跑。dry 只读缓存不写。"""
    rec = load_state(verify_file(ctx["path"]))
    items = ctx["verify"]
    if rec.get("fp") == ctx["hash"] and rec.get("results"):
        return rec
    if ctx.get("dry"):
        return {"ok": False, "stale": True, "results": rec.get("results") or {}, "fp": rec.get("fp", "")}
    results, ok = {}, True
    cwd = job_cwd(ctx)
    deadline = time.time() + budget if budget else None
    for it in items:
        timeout = 120
        if deadline:
            timeout = int(deadline - time.time())
            if timeout <= 0:
                results[it["id"]] = {"item": it["item"], "cmd": it["cmd"], "rc": 124,
                                     "ms": 0, "tail": "预算用尽，未执行"}
                ok = False
                continue
        rc, ms, tail = run_one(it["cmd"], cwd, timeout)
        results[it["id"]] = {"item": it["item"], "cmd": it["cmd"], "rc": rc, "ms": ms, "tail": tail}
        ok = ok and rc == 0
    rec = {"at": int(time.time()), "fp": ctx["hash"], "ok": ok, "results": results}
    save_state(verify_file(ctx["path"]), rec)
    return rec

