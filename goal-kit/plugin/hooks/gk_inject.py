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

import gk_view
from gk_cdp import CDP
from gk_panel import collect, load_config, save_config, log_error

BOOT = r"""
(() => {
  if (window.__gksGoal) { window.__gksGoal.mount(); return 'exists'; }
  const CHIP = 'gks-goal-chip';
  const style = document.createElement('style');
  style.id = 'gks-goal-style';
  style.textContent = `
  .gks-chip{display:none;align-items:center;gap:6px;height:26px;padding:0 9px;margin-left:6px;
    border-radius:8px;border:1px solid rgba(255,255,255,.10);background:rgba(255,255,255,.05);
    color:#d6d6dc;font:12px/1 -apple-system,"Microsoft YaHei UI",sans-serif;white-space:nowrap;
    user-select:none;cursor:default;flex:0 0 auto}
  .gks-chip:hover{background:rgba(255,255,255,.09);border-color:rgba(255,255,255,.16)}
  .gks-ring{width:14px;height:14px;display:inline-flex;flex:0 0 14px}
  .gks-ring svg{width:14px;height:14px;transform:rotate(-90deg)}
  .gks-track{fill:none;stroke:rgba(255,255,255,.18);stroke-width:2}
  .gks-arc{fill:none;stroke:#7cc4a4;stroke-width:2;stroke-linecap:round;
    stroke-dasharray:37.699;stroke-dashoffset:37.699;transition:stroke-dashoffset .4s}
  `;
  document.head.appendChild(style);

  const el = document.createElement('div');
  el.id = CHIP;
  el.className = 'gks-chip';
  el.innerHTML = '<span class="gks-ring"><svg viewBox="0 0 16 16">'
    + '<circle class="gks-track" cx="8" cy="8" r="6"></circle>'
    + '<circle class="gks-arc" cx="8" cy="8" r="6"></circle></svg></span>'
    + '<span class="gks-txt"></span>';

  const mount = () => {
    const left = document.querySelector('.cr-input-toolbar__left')
      || document.querySelector('.cr-input-toolbar');
    if (left && !left.contains(el)) left.appendChild(el);
  };
  mount();
  const mo = new MutationObserver(() => { if (!document.getElementById(CHIP)) mount(); });
  mo.observe(document.body, { childList: true, subtree: true });

  window.__gksProject = () => {
    try {
      const anchors = ['.cb-agent-card[class*="_selected"]', '[aria-current="true"]',
                       '.conversation-item--active', '.conversation-item [class*="selected"]'];
      let card = null;
      for (const sel of anchors) {
        for (const c of document.querySelectorAll(sel)) {
          if (c.closest('.collapsible-section')) { card = c; break; }
        }
        if (card) break;
      }
      const sec = card && card.closest('.collapsible-section');
      if (!sec) return '';
      const h = sec.querySelector('[class*="header"],[class*="title"]') || sec.firstElementChild;
      const name = ((h && h.innerText) || '').trim().split(String.fromCharCode(10))[0].trim();
      return name === '全部' ? '' : name;
    } catch (e) { return ''; }
  };

  window.__gksGoal = {
    update(d) {
      if (!d || !d.total) { el.style.display = 'none'; return; }
      el.style.display = 'inline-flex';
      el.querySelector('.gks-txt').textContent = d.chip || '';
      const arc = el.querySelector('.gks-arc');
      const ratio = Math.max(0, Math.min(1, d.checked / d.total));
      arc.style.strokeDashoffset = String(37.699 * (1 - ratio));
      arc.style.stroke = d.status === 'active' ? '#7cc4a4' : '#8a8a93';
    },
    mount,
    remove() {
      mo.disconnect();
      el.remove();
      const s = document.getElementById('gks-goal-style'); if (s) s.remove();
      delete window.__gksGoal;
    }
  };
  return 'ok';
})()
"""


def payload(roots):
    snap = collect(roots)
    g = next((x for x in snap["goals"] if x["path"] == snap["driver"]), None)
    if not g or g["status"] != "active":
        return {"total": 0}
    v = gk_view.view(g, snap.get("active", 1))
    return {
        "title": v["title"], "chip": gk_view.chip_text(v), "status": v["state"],
        "checked": v["checked"], "total": v["total"],
    }


def _mutex_free():
    if os.name != "nt":
        return True
    try:
        import ctypes
        h = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\goalkit-inject")
        _MUTEX["h"] = h
        return ctypes.windll.kernel32.GetLastError() != 183
    except Exception:
        return True


_MUTEX = {"h": None}


def _pid_path():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-inject.pid")


def quit_inject(quiet=False):
    try:
        pid = int(open(_pid_path(), encoding="utf-8").read().strip())
    except Exception:
        if not quiet:
            print("没有正在跑的注入器")
        return 0
    try:
        import subprocess
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        if not quiet:
            print("已结束注入器 %d" % pid)
    except Exception as exc:
        if not quiet:
            print("结束失败：%s" % exc)
    try:
        os.remove(_pid_path())
    except OSError:
        pass
    return 0


def project_hint(c):
    try:
        return (c.eval("window.__gksProject ? window.__gksProject() : ''") or "").strip()
    except Exception:
        return ""


def find_project(name, roots, depth=3):
    """在监视根目录里按目录名找项目，最多往下 3 层；缓存 5 分钟。"""
    if not name:
        return None
    key = name.lower()
    hit = _FIND_CACHE.get(key)
    if hit and time.time() - hit[1] < 300:
        return hit[0]
    skip = {"node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build"}
    for root in roots:
        root = os.path.abspath(root)
        base = root.count(os.sep)
        for dirpath, dirnames, _ in os.walk(root):
            if dirpath.count(os.sep) - base > depth:
                dirnames[:] = []
                continue
            dirnames[:] = [d for d in dirnames if d not in skip and not d.startswith(".")]
            if os.path.basename(dirpath).lower() == key:
                _FIND_CACHE[key] = (dirpath, time.time())
                return dirpath
    _FIND_CACHE[key] = (None, time.time())
    return None


_FIND_CACHE = {}


def serve(port, roots, interval):
    """常驻：每个窗口一枚胶囊；切对话/切项目最多 2 秒跟上。"""
    try:
        with open(_pid_path(), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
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
                    except Exception:
                        pass
                    sessions.pop(tid, None)
            for t in ts:
                if t["id"] in sessions or len(sessions) >= 4:
                    continue
                c = CDP(port, target=t)
                c.eval(BOOT)
                sessions[t["id"]] = {"c": c, "name": "", "at": 0.0}
                log_error("inject: attach %s" % t["id"][:8])
            for tid, s in list(sessions.items()):
                c = s["c"]
                try:
                    if not c.eval("!!window.__gksGoal"):
                        c.eval(BOOT)
                    if not enabled:
                        c.eval("window.__gksGoal && window.__gksGoal.update({total:0})")
                        continue
                    name = project_hint(c)
                    if name:
                        s["name"], s["at"] = name, time.time()
                    elif time.time() - s["at"] > 15:
                        # 60 秒内拿不到项目就当"不知道"，宁可隐藏也不串台
                        c.eval("window.__gksGoal && window.__gksGoal.update({total:0})")
                        continue
                    proj = find_project(s["name"], roots)
                    data = payload([proj]) if proj else {"total": 0}
                    c.eval("window.__gksGoal && window.__gksGoal.update(%s)"
                           % json.dumps(data, ensure_ascii=False))
                except Exception as exc:
                    log_error("inject: drop %s (%s)" % (tid[:8], exc))
                    try:
                        c.close()
                    except Exception:
                        pass
                    sessions.pop(tid, None)
        except Exception as exc:
            log_error("inject: waiting (%s)" % exc)
            for s in sessions.values():
                try:
                    s["c"].close()
                except Exception:
                    pass
            sessions.clear()
            time.sleep(5)
            continue
        time.sleep(interval)


def run_once(port, roots):
    c = CDP(port)
    print(c.eval(BOOT))
    name = project_hint(c)
    proj = find_project(name, roots) if name else None
    data = payload([proj]) if proj else {"total": 0}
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
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs",
                        "Startup", "goalkit-inject.cmd")


def install(roots=None, spawn=True):
    cfg = load_config()
    if roots:
        cfg["roots"] = [os.path.abspath(r) for r in roots]
        save_config(cfg)
    if not cfg.get("roots"):
        cwd = os.getcwd()
        if os.path.isfile(os.path.join(cwd, "GOAL.md")) or os.path.isdir(os.path.join(cwd, "GOALS")):
            cfg["roots"] = [cwd]
            save_config(cfg)
        else:
            print("没有监视目录：请用 `goalkit inject --install --watch D:/作品` 指定项目根。")
            return 2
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
        with open(cmd, "w", encoding="ascii", newline="\r\n") as f:
            f.write('@echo off\r\nstart "" "%s" "%s" --daemon\r\n' % (exe, script))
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
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--interval", type=float, default=2.0)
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
    if not _mutex_free():
        print("已有一个注入器在跑")
        return 0
    serve(args.port, roots, max(1.0, args.interval))


if __name__ == "__main__":
    sys.exit(main())
