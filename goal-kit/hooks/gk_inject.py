# -*- coding: utf-8 -*-
"""把目标进度嵌进 WorkBuddy 的输入框工具栏（CDP 运行时注入）。

参考 WorkDaddy 的思路：不改进程、不改安装包，用本机调试端口连渲染进程，
Runtime.evaluate 挂一个自己的 DOM 节点。这里只做只读展示，不碰宿主与其它插件的节点。

  goalkit inject                # 注入并每 3 秒刷新
  goalkit inject --once         # 注入一次就退出（调试）
  goalkit inject --remove       # 移除注入的节点
  goalkit inject --port 9222

前置：WorkBuddy 以 --remote-debugging-port=9222 启动（WorkDaddy 启动器会带）。
端口不在就报错退出，底部窄条仍然是兜底。
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gk_cdp import CDP, CDPError
import gk_view
from gk_panel import collect, load_config, log_error

CIRC = 37.699  # 2πr, r=6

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
  .gks-pop{position:fixed;z-index:2147483000;width:388px;padding:10px 12px;border-radius:10px;
    box-sizing:border-box;overflow:auto;
    background:#1c1c20;border:1px solid rgba(255,255,255,.12);box-shadow:0 12px 32px rgba(0,0,0,.45);
    color:#e6e6ea;font:12px/1.5 -apple-system,"Microsoft YaHei UI",sans-serif;display:none}
  .gks-pop h4{margin:0 0 4px;font-size:12px;font-weight:600;color:#f0f0f4;
    white-space:normal;word-break:break-word}
  .gks-pop .gks-meta{color:#8f8f98;font-size:11px;margin-bottom:8px}
  .gks-pop ul{list-style:none;margin:0;padding:0;max-height:46vh;overflow:auto}
  .gks-pop li{display:flex;gap:6px;padding:3px 0;color:#c9c9d1;min-width:0}
  .gks-pop li .gks-t{flex:1;min-width:0;white-space:normal;word-break:break-word;line-height:1.45}
  .gks-pop li .gks-mark{width:14px;flex:0 0 14px;color:#6f6f78;text-align:center}
  .gks-pop li.done .gks-mark{color:#7cc4a4}
  .gks-pop li.done .gks-t{color:#8b8b94;text-decoration:line-through}
  .gks-pop .gks-sep{height:1px;background:rgba(255,255,255,.08);margin:8px 0}
  .gks-pop .gks-warn{color:#e0a04a;font-size:11px;margin:0 0 6px}
  `;
  document.head.appendChild(style);

  const el = document.createElement('div');
  el.id = CHIP;
  el.className = 'gks-chip';
  el.innerHTML = '<span class="gks-ring"><svg viewBox="0 0 16 16">'
    + '<circle class="gks-track" cx="8" cy="8" r="6"></circle>'
    + '<circle class="gks-arc" cx="8" cy="8" r="6"></circle></svg></span>'
    + '<span class="gks-txt"></span>';

  const pop = document.createElement('div');
  pop.className = 'gks-pop';
  document.body.appendChild(pop);

  const mount = () => {
    const left = document.querySelector('.cr-input-toolbar__left')
      || document.querySelector('.cr-input-toolbar');
    if (left && !left.contains(el)) left.appendChild(el);
  };
  mount();
  const mo = new MutationObserver(() => { if (!document.getElementById(CHIP)) mount(); });
  mo.observe(document.body, { childList: true, subtree: true });

  let data = null;
  let hideTimer = 0;

  const render = () => {
    if (!data || !data.total) { el.style.display = 'none'; pop.style.display = 'none'; return; }
    el.style.display = 'inline-flex';
    el.querySelector('.gks-txt').textContent = data.chip || '';
    const arc = el.querySelector('.gks-arc');
    const ratio = Math.max(0, Math.min(1, data.checked / data.total));
    arc.style.strokeDashoffset = String(37.699 * (1 - ratio));
    arc.style.stroke = data.status === 'active' ? '#7cc4a4' : '#8a8a93';
    el.title = '目标：' + data.title;
  };

  const showPop = () => {
    if (!data) return;
    const all = data.items || [];
    const items = all.map(it =>
      '<li class="' + (it.done ? 'done' : '') + '"><span class="gks-mark">'
      + (it.done ? '✓' : '○') + '</span><span class="gks-t">' + it.t + '</span></li>').join('')
      ;
    pop.innerHTML = '<h4>' + data.title + '</h4>'
      + '<div class="gks-meta">' + (data.meta || '') + '</div>'
      + (data.warning ? '<div class="gks-warn">' + data.warning + '</div>' : '')
      + '<ul>' + items + '</ul>'
      + '<div class="gks-sep"></div>'
      + '<div class="gks-meta" style="margin:0">下一步：' + data.next + '</div>';
    pop.style.display = 'block';
    const r = el.getBoundingClientRect();
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 348)) + 'px';
    // 锚在胶囊上方：用 bottom 定位，内容再高也只向上长，不会被窗口底边裁掉
    pop.style.top = 'auto';
    pop.style.bottom = (window.innerHeight - r.top + 8) + 'px';
    pop.style.maxHeight = Math.max(160, r.top - 12) + 'px';
  };
  const hidePop = () => { pop.style.display = 'none'; };

  el.addEventListener('mouseenter', () => { clearTimeout(hideTimer); showPop(); });
  el.addEventListener('mouseleave', () => { hideTimer = setTimeout(hidePop, 150); });
  pop.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  pop.addEventListener('mouseleave', hidePop);
  window.addEventListener('scroll', hidePop, true);

  window.__gksProject = () => {
    try {
      const anchors = ['.cb-agent-card[class*="_selected"]', '[aria-current="true"]',
                       '.conversation-item--active', '.conversation-item [class*="selected"]'];
      let card = null;
      for (const sel of anchors) { card = document.querySelector(sel); if (card) break; }
      const sec = card && card.closest('.collapsible-section');
      if (!sec) return '';
      const h = sec.querySelector('[class*="header"],[class*="title"]') || sec.firstElementChild;
      return ((h && h.innerText) || '').trim().split(String.fromCharCode(10))[0].trim();
    } catch (e) { return ''; }
  };

  window.__gksGoal = {
    update(d) { data = d; render(); if (pop.style.display === 'block') showPop(); },
    mount,
    remove() {
      mo.disconnect();
      el.remove(); pop.remove();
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
        "title": v["title"], "chip": gk_view.chip_text(v), "meta": gk_view.meta_line(v),
        "warning": gk_view.warning(v),
        "used": v["round"], "max": v["max_rounds"],
        "checked": v["checked"], "total": v["total"], "left": v["left"],
        "status": v["state"], "evidence": v["evidence"], "next": v["next"],
        "items": v["items"],
    }


def _mutex_free():
    """同名互斥体，防止起多个注入器互相抢着更新。"""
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


_FIND_CACHE = {}


def project_hint(c):
    """当前会话所属项目（侧栏分组标题 = 目录名）；拿不到返回空串。"""
    try:
        return (c.eval("window.__gksProject ? window.__gksProject() : ''") or "").strip()
    except Exception:
        return ""


def find_project(name, roots, depth=3):
    """在监视根目录里按目录名找项目，最多往下 3 层。"""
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


def serve(port, roots, interval):
    """常驻：所有 WorkBuddy 窗口各注入一份；端口没开就等，掉线重连。"""
    try:
        with open(_pid_path(), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    from gk_cdp import pages as list_pages
    sessions = {}
    warned = set()
    while True:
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
                sessions[t["id"]] = {"c": c}
                log_error("inject: attach %s" % t["id"][:8])
            for tid, s in list(sessions.items()):
                c = s["c"]
                try:
                    if not c.eval("!!window.__gksGoal"):
                        c.eval(BOOT)
                    name = project_hint(c)
                    if name:
                        proj = find_project(name, roots)
                        data = payload([proj] if proj else [])
                        if not proj and tid not in warned:
                            warned.add(tid)
                            log_error("inject: project '%s' 不在监视目录内，隐藏" % name)
                    else:
                        data = payload(roots)
                        if tid not in warned:
                            warned.add(tid)
                            log_error("inject: 找不到当前项目（窗口 %s），按全局显示" % tid[:8])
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
    data = payload([proj] if proj else ([] if name else roots))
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
    """写自启前确保有监视目录：显式给 --watch，或当前目录已有账本，或配置里已有 roots。"""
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
    os.makedirs(os.path.dirname(cmd), exist_ok=True)
    with open(cmd, "w", encoding="ascii", newline="\r\n") as f:
        f.write('@echo off\r\nstart "" "%s" "%s" --daemon\r\n' % (exe, script))
    print("监视目录：%s" % "、".join(load_config()["roots"]))
    print("已写入开机自启：%s" % cmd)
    if spawn:
        import subprocess
        flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0
        subprocess.Popen([exe, script, "--daemon"], creationflags=flags, close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("已拉起一个注入器（有 active 目标才显示胶囊）。")
    return 0


def uninstall():
    quit_inject(quiet=True)
    cmd = startup_cmd()
    try:
        os.remove(cmd)
        print("已删除自启：%s" % cmd)
    except OSError:
        print("没有自启项")
    print("正在跑的注入器需手动结束（任务管理器 → pythonw），或等它随 WorkBuddy 重启。")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="goalkit inject")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--watch", action="append", default=[], help="额外扫描目录（可重复）")
    ap.add_argument("--once", action="store_true", help="注入一次后退出")
    ap.add_argument("--remove", action="store_true", help="移除注入的节点")
    ap.add_argument("--daemon", action="store_true", help="常驻：掉线重连，等端口出现")
    ap.add_argument("--install", action="store_true", help="写开机自启并立即拉起")
    ap.add_argument("--uninstall", action="store_true", help="移除开机自启")
    ap.add_argument("--quit", action="store_true", help="结束正在跑的注入器")
    args = ap.parse_args(argv)

    if args.quit:
        return quit_inject()
    if args.uninstall:
        return uninstall()
    if args.install:
        return install([os.path.abspath(p) for p in args.watch] or None)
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
