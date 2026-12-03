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


def trust_file(goal_path):
    return os.path.join(os.path.dirname(os.path.abspath(goal_path)), STATE_DIR, "verify.trust")


def trusted(goal_path, cmds, kind="verify"):
    """命令集合必须被显式授权过（按 kind 分别记哈希）。

    用户级安装下，任何克隆来的仓库只要带一份 GOAL.md，就能在每次 Stop 里
    借 `verify:` / `## 验收命令` 执行任意命令。这里把"执行"变成一次性显式动作：
    `goalkit trust` 写入当前命令集合的哈希，改命令后自动失效。
    """
    if not cmds:
        return True
    rec = load_state(trust_file(goal_path))
    return bool(rec.get(kind)) and rec.get(kind) == gate_hash(cmds)


def write_trust(goal_path, verify_cmds, gate_cmds=()):
    save_state(trust_file(goal_path), {
        "verify": gate_hash(list(verify_cmds)),
        "gate": gate_hash(list(gate_cmds)),
        "at": int(time.time()),
    })


def verify_commands(ctx):
    return [it["cmd"] for it in ctx.get("verify") or []]


def allow_commands(ctx):
    return gate_commands(ctx["body"])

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

def _timeout_left(deadline, remain):
    """总预算按剩余条数均分；最少 3 s；没有预算就是每条 120 s。"""
    if not deadline:
        return 120
    left = deadline - time.time()
    if left <= 1:
        return 0
    return max(3, int(left / max(1, remain)))


def run_gates(ctx, budget=None):
    """执行「## 验收命令」。budget 为总预算秒数，按条均分；None 表示每条独立 120 s。"""
    cmds = gate_commands(ctx["body"])
    cwd = job_cwd(ctx)
    if not trusted(ctx["path"], cmds, "gate"):
        return cmds, [{"cmd": c, "rc": 126, "ms": 0, "tail": "未授权：先跑 goalkit trust"}
                      for c in cmds], False
    results, ok = [], True
    deadline = time.time() + budget if budget else None
    for i, cmd in enumerate(cmds):
        timeout = _timeout_left(deadline, len(cmds) - i)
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
    """逐条可执行验收：fp（证据+勾选）一致的结果可复用；否则实跑。dry 只读缓存不写。

    预算按条均分；跑不完的条目记 rc=124 并标 incomplete——不缓存成"失败"，
    否则下一次 Stop 会拿着缓存永久拦截。补跑用 `goalkit run`（每条 120 s）。
    """
    rec = load_state(verify_file(ctx["path"]))
    items = ctx["verify"]
    if rec.get("fp") == ctx["hash"] and rec.get("results"):
        return rec
    if ctx.get("dry"):
        return {"ok": False, "stale": True, "results": rec.get("results") or {}, "fp": rec.get("fp", "")}
    if not trusted(ctx["path"], [it["cmd"] for it in items], "verify"):
        return {"ok": False, "denied": True, "results": {}, "fp": ""}
    results, ok, incomplete = {}, True, False
    cwd = job_cwd(ctx)
    deadline = time.time() + budget if budget else None
    for i, it in enumerate(items):
        timeout = _timeout_left(deadline, len(items) - i)
        if timeout <= 0:
            incomplete = True
            results[it["id"]] = {"item": it["item"], "cmd": it["cmd"], "rc": 124,
                                 "ms": 0, "tail": "预算用尽，未执行"}
            continue
        rc, ms, tail = run_one(it["cmd"], cwd, timeout)
        if rc == 124:
            incomplete = True
        results[it["id"]] = {"item": it["item"], "cmd": it["cmd"], "rc": rc, "ms": ms, "tail": tail}
        ok = ok and rc == 0
    rec = {"at": int(time.time()), "fp": ctx["hash"], "ok": ok, "incomplete": incomplete,
           "results": results}
    save_state(verify_file(ctx["path"]), rec)
    return rec

