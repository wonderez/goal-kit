# -*- coding: utf-8 -*-
"""把目标进度嵌进 WorkBuddy 输入框工具栏（CDP 运行时注入，只读）。

只做一枚胶囊：`第 5 轮 · 7/7`。不做悬浮卡（明细在任务面板 / 账本里，避免重复）。
只显示**当前会话所属项目**的 active 目标；项目判断不出来就隐藏，绝不回退到别的项目。

  goalkit inject --install     # 自启（守护进程会拉起）
  goalkit inject --remove      # 摘掉页面里的胶囊
  goalkit inject --quit        # 结束常驻注入器
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_consts
import gk_lifecycle as lc
import gk_sessions
import gk_view
from gk_cdp import CDP
from gk_panel import collect, load_config, save_config, log_error
from gk_log import swallow

def _load_boot():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inject.js")
    try:
        with open(p, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return "(() => 'no-inject-js')()"


BOOT = _load_boot()


def payload(roots):
    snap = collect(roots)
    g = next((x for x in snap["goals"] if x["path"] == snap["driver"]), None)
    if not g or g["status"] != "active":
        return {"total": 0}
    v = gk_view.view(g, snap.get("active", 1))
    return {
        "title": v["title"], "chip": gk_view.chip_text(v), "status": v["state"],
        "checked": v["checked"], "total": v["total"],
        "meta": gk_view.meta_line(v), "items": v["items"], "next": v["next"],
    }


_LOCK = {"f": None}
_WAIT = {"at": 0.0}
EXIT_ALREADY = 17      # 已有一个注入器持锁；守护据此判断"健康"而不是"崩溃"


def _acquire_lock():
    """文件锁：进程退出自动释放，避免 pid 复用造成的假阳性。"""
    if os.name != "nt":
        return True
    try:
        import msvcrt
        f = open(lc.pid_path("inject") + ".lock", "a+")
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        _LOCK["f"] = f
        return True
    except Exception:
        return False


def _pid_path():
    return lc.pid_path("inject")


def quit_inject(quiet=False):
    """安全停止：pid 与创建时间都对得上才杀（见 gk_lifecycle.stop）。"""
    killed = lc.stop("inject")
    if not quiet:
        print("已结束注入器" if killed else "没有正在跑的注入器")
    return 0


def context(c):
    """页面当前会话：{project, title, conversation_id}。

    conversation_id 来自 `data-conversation-id`，与 transcript 文件名 / 钩子的
    session_id 是同一个 UUID——多窗口靠它各认各的会话，不再共享全局指针。
    """
    try:
        raw = c.eval("window.__gksContext ? window.__gksContext() : null")
        if isinstance(raw, dict):
            return {"project": (raw.get("project") or "").strip(),
                    "title": (raw.get("title") or "").strip(),
                    "conversation_id": (raw.get("conversationId") or "").strip()}
    except Exception as _e:
        swallow("gk_inject:89", _e)
    try:
        return {"project": (c.eval("window.__gksProject ? window.__gksProject() : ''") or "").strip(),
                "title": "", "conversation_id": ""}
    except Exception:
        return {"project": "", "title": "", "conversation_id": ""}


def project_hint(c):
    return context(c).get("project", "")


def pointer_state(sid):
    """该会话的 cwd 指针：(cwd 或 None, 是否过期/无效)。

    按会话分文件：`goalkit-current.<sid>.json`。没有 sid 或没有文件 → (None, False)。
    """
    sid = (sid or "").strip()
    if not sid:
        return None, False
    path = os.path.join(lc.HOME, "goalkit-current.%s.json" % sid)
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except FileNotFoundError:
        return None, False
    except Exception:
        return None, True
    cwd = gk_consts.fix_path(d.get("cwd") or "")
    if not cwd or not os.path.isdir(cwd):
        return None, True
    if time.time() - float(d.get("ts") or 0) > gk_consts.POINTER_TTL_S:
        return None, True
    return os.path.normpath(cwd), False


def resolve_dir(ctx, roots):
    """返回 (目录, 来源)：current → session-id → session → roots → miss。

    有会话 ID 就只认这个会话：指针 → 该会话 transcript 的 cwd → 隐藏（绝不猜侧栏，
    侧栏选中类会滞后）。没有会话 ID（旧页面）才退回标题/项目名。
    """
    sid = (ctx.get("conversation_id") or "").strip()
    if sid:
        cur, _stale = pointer_state(sid)
        if cur:
            return cur, "current"
        cwd, src = gk_sessions.resolve_sid(sid)
        if cwd:
            return cwd, src
        return None, "miss"
    title = ctx.get("title") or ""
    project = ctx.get("project") or ""
    if title:
        cwd, src = gk_sessions.resolve(title, project)
        if cwd:
            return cwd, src
    if project:
        p = find_project(project, roots)
        if p:
            return p, "roots"
    return None, "miss"


def find_project(name, roots, depth=3):
    """在监视根目录里按目录名找项目，最多往下 3 层；缓存键含 roots。"""
    if not name:
        return None
    key = (name.lower(), tuple(roots))
    hit = _FIND_CACHE.get(key)
    if hit:
        ttl = gk_consts.FIND_TTL_S if hit[0] else gk_consts.FIND_MISS_S
        if time.time() - hit[1] < ttl:
            return hit[0]
    skip = {"node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build"}
    found = None
    for root in roots:
        root = os.path.abspath(root)
        base = root.count(os.sep)
        for dirpath, dirnames, _ in os.walk(root):
            if dirpath.count(os.sep) - base > depth:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            if os.path.basename(dirpath).lower() == key[0]:
                found = dirpath
                break
        if found:
            break
    _FIND_CACHE[key] = (found, time.time())
    return found


_FIND_CACHE = {}


def serve(port, roots, interval):
    """常驻：每个窗口一枚胶囊；解析链 会话索引 → 监视目录 → 记忆 → 隐藏。"""
    lc.write_pid("inject", "gk_inject.py")
    from gk_cdp import pages as list_pages
    sessions = {}
    while True:
        enabled = bool(load_config()["inject"].get("enabled", True))
        try:
            ts = list_pages(port)
            ids = {t["id"] for t in ts}
            for tid in list(sessions):
                if tid not in ids:
                    try:
                        sessions[tid]["c"].close()
                    except Exception as _e:
                        swallow("gk_inject:188", _e)
                    sessions.pop(tid, None)
            for t in ts:
                if t["id"] in sessions or len(sessions) >= 4:
                    continue
                c = CDP(port, target=t)
                c.eval(BOOT)
                sessions[t["id"]] = {"c": c, "path": "", "src": "", "at": 0.0}
                log_error("inject: attach %s" % t["id"][:8])
            for tid, s in list(sessions.items()):
                c = s["c"]
                try:
                    if not c.eval("!!window.__gksGoal"):
                        c.eval(BOOT)
                    if not enabled:
                        c.eval("window.__gksGoal && window.__gksGoal.update({total:0})")
                        continue
                    ctx = context(c)
                    cwd, src = resolve_dir(ctx, roots)
                    # 有会话 ID 时不启用"记住上次目录"：切会话要立刻跟着变，旧目录不能兜底
                    if not cwd and not ctx.get("conversation_id") and s["path"] \
                            and time.time() - s["at"] < gk_consts.MEMORY_S:
                        cwd, src = s["path"], "memory"
                    if not cwd:
                        c.eval("window.__gksGoal && window.__gksGoal.update({total:0})")
                        continue
                    if cwd != s["path"] or src != s["src"]:
                        who = ctx.get("project") or ctx.get("title", "")[:16] or "?"
                        log_error("inject: %s -> %s (%s%s)"
                                  % (who, cwd, src,
                                     (", " + ctx["conversation_id"][:8]) if ctx.get("conversation_id") else ""))
                    s["path"], s["src"], s["at"] = cwd, src, time.time()
                    data = payload([cwd])
                    c.eval("window.__gksGoal && window.__gksGoal.update(%s)"
                           % json.dumps(data, ensure_ascii=False))
                except Exception as exc:
                    log_error("inject: drop %s (%s)" % (tid[:8], exc))
                    try:
                        c.close()
                    except Exception as _e:
                        swallow("gk_inject:223", _e)
                    sessions.pop(tid, None)
        except Exception as exc:
            # 掉线期间每 7 s 一次太吵：同一类错误 5 分钟内只记一行
            if time.time() - _WAIT["at"] > gk_consts.WAIT_LOG_S:
                log_error("inject: waiting (%s)" % exc)
                _WAIT["at"] = time.time()
            for s in sessions.values():
                try:
                    s["c"].close()
                except Exception as _e:
                    swallow("gk_inject:231", _e)
            sessions.clear()
            time.sleep(5)
            continue
        time.sleep(interval)


def run_once(port, roots):
    c = CDP(port)
    print(c.eval(BOOT))
    cwd, src = resolve_dir(context(c), roots)
    print("解析：%s" % (("%s (%s)" % (cwd, src)) if cwd else "未解析"))
    data = payload([cwd]) if cwd else {"total": 0}
    print(c.eval("window.__gksGoal.update(%s); 'ok'" % json.dumps(data, ensure_ascii=False)))
    c.close()
    return 0


def remove(port):
    try:
        c = CDP(port)
        print(c.eval("window.__gksGoal ? (window.__gksGoal.remove(), 'removed') : 'not-injected'"))
        c.close()
    except Exception as exc:
        print("移除失败：%s" % exc)
        return 1
    return 0


def startup_cmd():
    return os.path.join(lc.startup_dir(), "goalkit-inject.cmd")


def install(roots=None, spawn=True):
    cfg = load_config()
    if roots:
        cfg["roots"] = [os.path.abspath(r) for r in roots]
        save_config(cfg)
    if not cfg.get("roots"):
        print("未配置监视目录：改由会话记录自动解析 cwd（无需 --watch）。")
    exe = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.isfile(exe):
        exe = sys.executable
    script = os.path.join(os.path.expanduser("~"), ".workbuddy", "hooks", "gk_inject.py")
    if not os.path.isfile(script):
        script = os.path.abspath(__file__)
    cmd = startup_cmd()
    sup = os.path.join(os.path.dirname(cmd), "goalkit-supervisor.cmd")
    os.makedirs(os.path.dirname(cmd), exist_ok=True)
    if os.path.isfile(sup):
        try:
            os.remove(cmd)          # 已由守护接管，避免双入口
        except OSError:
            pass
        print("监视目录：%s（自启由守护进程负责）" % "、".join(load_config()["roots"]))
    else:
        line = '@echo off\r\nstart "" "%s" "%s" --daemon\r\n' % (exe, script)
        try:
            data = line.encode("ascii")
        except UnicodeEncodeError:
            data = line.encode("mbcs", "replace")
        with open(cmd, "wb") as f:
            f.write(data)
        print("监视目录：%s" % "、".join(load_config()["roots"]))
        print("已写入开机自启：%s" % cmd)
    if spawn:
        import subprocess
        flags = 0x08000000
        subprocess.Popen([exe, script, "--daemon"], creationflags=flags, close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("已拉起一个注入器（有 active 目标才显示胶囊）。")
    return 0


def uninstall():
    quit_inject(quiet=True)
    try:
        os.remove(startup_cmd())
        print("已删除自启")
    except OSError:
        print("没有自启项")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="goalkit inject")
    ap.add_argument("--port", type=int, default=gk_consts.CDP_PORT)
    ap.add_argument("--interval", type=float, default=gk_consts.INJECT_INTERVAL_S)
    ap.add_argument("--watch", action="append", default=[])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--daemon", action="store_true")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--quit", action="store_true")
    args = ap.parse_args(argv)

    if args.quit:
        return quit_inject()
    if args.uninstall:
        return uninstall()
    if args.install:
        return install([os.path.abspath(p) for p in args.watch] or None, spawn=not args.daemon)
    if args.remove:
        return remove(args.port)

    roots = [os.getcwd()] + [os.path.abspath(p) for p in args.watch]
    for r in load_config().get("roots", []):
        if r not in roots:
            roots.append(r)
    if args.once:
        return run_once(args.port, roots)
    if not _acquire_lock():
        print("已有一个注入器在跑")
        return EXIT_ALREADY
    serve(args.port, roots, max(1.0, args.interval))


if __name__ == "__main__":
    sys.exit(main())
