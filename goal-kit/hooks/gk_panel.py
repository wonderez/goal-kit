# -*- coding: utf-8 -*-
"""目标追踪面板：任务栏进度（C）+ 屏幕底部置顶窄条（B）。

  goalkit panel                # 窄条 + 任务栏（默认）
  goalkit panel --dock         # 只窄条
  goalkit panel --taskbar      # 只任务栏
  goalkit panel --once         # 打印一次快照后退出（不建窗口）
  goalkit panel --json         # 输出机读快照（供其它渲染器复用）

数据只读：GOAL.md + .goal-state/。不写账本、不参与 Stop 判定。
窄条常驻但不抢焦点；WorkBuddy 不在前台时自动隐藏（--always 可关）。
任务栏进度用 ITaskbarList3：每个窗口只有一个进度值，多目标时显示"最近被驱动"的那个，
数量写进悬停提示——不做合并进度（3/5 与 12/37 不可比）。
"""

import argparse
import json
import os
import re
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_consts
import gk_lifecycle as lc
import gk_view
from gk_config import DEFAULTS, config_path, load_config, save_config
from gk_log import log_error
from gk_taskbar import _Taskbar, _assert_topmost, _win
from gk_ledger import (ITEM_ANY, evidence_lines, fget, items_body, open_items, checked_items,
                       section, split_front)
from gk_state import load_state

STATE_DIR = ".goal-state"

BG = "#17171a"
BG_SOFT = "#1e1e21"
LINE = "#3a3a3e"
TEXT = "#dcdce2"
MUTED = "#8a8a91"
ACCENT = "#7cc4a4"
AMBER = "#e0a04a"


# ---------- 数据 ----------

def _goal_files(root, depth=1):
    """root 下的账本：根目录 GOAL.md / GOALS/*.md；再往下扫一层子项目。"""
    root = os.path.abspath(root)
    out = []
    single = os.path.join(root, "GOAL.md")
    if os.path.isfile(single):
        out.append(single)
    gdir = os.path.join(root, "GOALS")
    if os.path.isdir(gdir):
        out += sorted(os.path.join(gdir, n) for n in os.listdir(gdir) if n.endswith(".md"))
    if depth > 0:
        try:
            subs = sorted(os.listdir(root))
        except OSError:
            subs = []
        for name in subs:
            if name.startswith((".", "_")) or name in ("node_modules", "__pycache__"):
                continue
            sub = os.path.join(root, name)
            if os.path.isdir(sub):
                out += _goal_files(sub, depth - 1)
    return out


def _last_round(path):
    """最近一次钩子触发时间：取该账本目录下所有会话状态的 updated 最大值。"""
    sdir = os.path.join(os.path.dirname(os.path.abspath(path)), STATE_DIR)
    if not os.path.isdir(sdir):
        return 0
    latest = 0
    stem = os.path.splitext(os.path.basename(path))[0]
    for name in os.listdir(sdir):
        if not name.endswith(".json") or name.startswith(("cursor.", "gate.", "verify.")):
            continue
        if not name.endswith(".%s.json" % stem):
            continue
        latest = max(latest, int(load_state(os.path.join(sdir, name)).get("updated", 0) or 0))
    return latest


_GOAL_CACHE = {}


def read_goal(path):
    key = None
    try:
        st = os.stat(path)
        key = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
        if key in _GOAL_CACHE:
            return _GOAL_CACHE[key]
    except OSError:
        return None
    val = _read_goal_uncached(path)
    if key is not None:
        _GOAL_CACHE[key] = val
    return val


def _read_goal_uncached(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None
    fm, body = split_front(text)
    if fm is None:
        return None
    opened, checked = open_items(body), checked_items(body)
    queue = [ln.strip().lstrip("-* ").strip() for ln in section(body, "下一步").splitlines()
             if ln.strip() and not ln.startswith(("（", "例：", "例如"))]
    items = []
    for ln in items_body(body).splitlines():
        m = re.match(ITEM_ANY, ln)
        if m:
            text = re.split(r"\s+verify:\s*", m.group(1).strip(), flags=re.I)[0].strip()
            items.append({"t": text, "done": "[x]" in ln[:8].lower()})
    return {
        "path": os.path.abspath(path),
        "goal": fget(fm, "goal", "（未填写）"),
        "status": fget(fm, "status", "active").lower(),
        "closed_by": fget(fm, "closed_by", ""),
        "used": int(fget(fm, "used", "0") or 0),
        "total_used": int(fget(fm, "total_used", "0") or 0),
        "max_rounds": int(fget(fm, "max_rounds", "50") or 0),
        "max_total": int(fget(fm, "max_total_rounds", "0") or 0),
        "opened": opened,
        "checked": checked,
        "total": opened + checked,
        "evidence": evidence_lines(body),
        "next": queue[0] if queue else "推进下一个未勾选的验收项",
        "queue": len(queue),
        "items": items,
        "segments": len(re.findall(r"^## 验收项", body, flags=re.M)),
        "last_round_at": _last_round(path),
        "mtime": int(os.path.getmtime(path)),
    }


def collect(roots):
    seen, goals = set(), []
    for root in roots:
        for path in _goal_files(root):
            real = os.path.normcase(os.path.abspath(path))
            if real in seen:
                continue
            seen.add(real)
            g = read_goal(path)
            if g:
                goals.append(g)
    goals.sort(key=lambda g: (g["last_round_at"], g["mtime"]), reverse=True)
    active = [g for g in goals if g["status"] == "active"]
    driver = active[0] if active else (goals[0] if goals else None)
    return {
        "updated": int(time.time()),
        "roots": [os.path.abspath(r) for r in roots],
        "goals": goals,
        "driver": driver["path"] if driver else None,
        "active": len(active),
    }


def should_show(snap, grace=1800):
    """active 必显；paused/blocked 宽限 30 分钟再隐藏，避免"突然消失"。"""
    now = time.time()
    for g in snap["goals"]:
        st = (g.get("status") or "").lower()
        if st == "active":
            return True
        if st in ("paused", "blocked") and now - int(g.get("last_round_at") or 0) < grace:
            return True
    return False


# ---------- 自启与单实例 ----------

def startup_dir():
    return lc.startup_dir()


def startup_script(pythonw, script):
    """启动文件夹里的 .cmd：start 拉起 pythonw，不留控制台。

    只用 ASCII：监视目录写在 ~/.workbuddy/goalkit-panel.json（UTF-8），
    避免 .cmd 在不同代码页下把中文路径读坏。
    """
    return ('@echo off\r\n'
            'start "" "%s" "%s" --auto\r\n' % (pythonw, os.path.abspath(script)))


def _pythonw():
    return lc.pythonw()


def pid_path():
    return lc.pid_path("panel")


def quit_panel():
    """安全停止：pid 与创建时间都对得上才杀（见 gk_lifecycle.stop）。"""
    print("已结束面板进程" if lc.stop("panel") else "没有正在跑的面板")
    return 0


def _script():
    """自启应指向"已安装副本"，避免仓库搬家后失效。"""
    deployed = os.path.join(os.path.expanduser("~"), ".workbuddy", "hooks", "gk_panel.py")
    return deployed if os.path.isfile(deployed) else os.path.abspath(__file__)


def spawn_auto():
    """立即拉起一个 --auto 实例；脱离当前进程，关掉终端也不退。目录读配置。"""
    try:
        lc.spawn(_script(), "--auto")
        return True
    except Exception as exc:
        print("! 启动失败：%s" % exc)
        return False


_SINGLE = {"f": None}


def single_instance():
    """文件锁：已有实例返回 False，避免开一堆窄条；进程退出自动释放。"""
    if os.name != "nt":
        return True
    try:
        import msvcrt
        f = open(pid_path() + ".lock", "a+")
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        _SINGLE["f"] = f
        return True
    except Exception:
        return False


def write_startup(roots, extra=None):
    """写配置 + 启动项，不拉起进程（GUI 与 CLI 共用）。其他配置键保留。"""
    pythonw = _pythonw()
    script = _script()
    cmd_path = os.path.join(startup_dir(), "goalkit-panel.cmd")
    cfg = load_config()
    cfg["roots"] = [os.path.abspath(r) for r in roots]
    if extra:
        cfg.update(extra)
    save_config(cfg)
    os.makedirs(os.path.dirname(cmd_path), exist_ok=True)
    with open(cmd_path, "w", encoding="ascii", newline="\r\n") as f:
        f.write(startup_script(pythonw, script))
    return cmd_path


def autostart_on():
    return os.path.isfile(os.path.join(startup_dir(), "goalkit-panel.cmd"))


def install(roots, dry=False):
    pythonw = _pythonw()
    script = _script()
    cmd_path = os.path.join(startup_dir(), "goalkit-panel.cmd")
    cfg = {"roots": [os.path.abspath(r) for r in roots]}
    print("面板配置  : %s" % config_path())
    print("开机自启  : %s" % cmd_path)
    print("监视目录  : %s" % "、".join(cfg["roots"]))
    print("启动命令  : %s %s --auto" % (pythonw, script))
    if dry:
        print("\n--- 将写入的自启脚本 ---")
        print(startup_script(pythonw, script).strip())
        print("[dry-run] 未写入")
        return 0
    write_startup(cfg["roots"])
    print("\n已安装：下次登录自动启动；现在先拉起一个。")
    spawn_auto()
    return 0


def uninstall(dry=False, purge_config=False):
    """默认只删本面的启动项；配置是共享的（注入器也读），--purge-config 才整份删。"""
    targets = [os.path.join(startup_dir(), "goalkit-panel.cmd")]
    if purge_config:
        targets.append(config_path())
    removed = [p for p in targets if os.path.isfile(p)]
    if dry:
        print("将删除：%s" % ("、".join(removed) if removed else "（没有可删的）"))
        return 0
    for p in removed:
        try:
            os.remove(p)
        except OSError:
            pass
    print("已删除：%s" % ("、".join(removed) if removed else "（没有可删的）"))
    if not purge_config:
        print("配置保留（roots 与注入器共用）：%s" % config_path())
    return 0


def short(text, limit=18):
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"


def strip_parts(snap):
    """窄条 / 胶囊共用的展示字段（见 gk_view）。"""
    g = next((x for x in snap["goals"] if x["path"] == snap["driver"]), None)
    if not g:
        return {"title": "没有进行中的目标", "chip": "", "meta": "", "extra": "",
                "state": "none", "glyph": "◌", "checked": 0, "total": 0,
                "used": 0, "max_rounds": 0, "left": 0, "evidence": 0,
                "next": "", "items": [], "warning": ""}
    v = gk_view.view(g, snap.get("active", 1))
    return {
        "title": v["title"], "chip": gk_view.chip_text(v), "meta": gk_view.meta_line(v),
        "extra": v["extra"], "state": v["state"], "glyph": v["glyph"],
        "checked": v["checked"], "total": v["total"], "used": v["round"],
        "max_rounds": v["max_rounds"], "left": v["left"], "evidence": v["evidence"],
        "next": v["next"], "items": v["items"], "warning": gk_view.warning(v),
    }


def strip_text(snap):
    p = strip_parts(snap)
    if not p["chip"]:
        return "%s %s" % (p["glyph"], short(p["title"])), p["extra"]
    scope = "全局 · " if snap.get("active", 0) > 1 else ""
    line = "%s %s%s · %s" % (p["glyph"], scope, short(p["title"]), p["chip"])
    if p["state"] == "active" and p["left"]:
        line += " · %d 待办" % p["left"]
    elif p["state"] == "done":
        line += " · 已收口"
    elif p["state"] == "paused":
        line += " · 已暂停"
    elif p["state"] == "blocked":
        line += " · 已阻塞"
    return line, p["extra"]


# ---------- Windows：任务栏进度 ----------

def _workarea():
    """可用工作区（排除任务栏）。拿不到就退回整屏。"""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class RECT(ctypes.Structure):
                _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                            ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

            r = RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
                return r.left, r.top, r.right, r.bottom
        except Exception as _e:
            swallow("gk_panel:360", _e)
    return 0, 0, 0, 0


def _fg_name():
    """前台窗口的进程名（小写），拿不到就返回空串。"""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k32.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        k32.CloseHandle(h)
        return os.path.basename(buf.value).lower()
    except Exception:
        return ""


_DPI = {"scale": 1.0, "done": False}


def enable_dpi():
    """在创建任何 Tk 窗口前声明 DPI 感知，否则整窗会被系统放大 → 模糊。"""
    if os.name != "nt" or _DPI["done"]:
        return
    try:
        import ctypes
        try:
            # PER_MONITOR_AWARE_V2
            if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                _DPI["done"] = True
                return
        except Exception as _e:
            swallow("gk_panel:403", _e)
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            _DPI["done"] = True
            return
        except Exception as _e:
            swallow("gk_panel:409", _e)
        ctypes.windll.user32.SetProcessDPIAware()
        _DPI["done"] = True
    except Exception as _e:
        swallow("gk_panel:413", _e)


def _apply_scale(root):
    """返回 device/96 比例，并让 Tk 按真实 DPI 渲染字体。"""
    dpi = 96.0
    try:
        dpi = float(root.winfo_fpixels("1i"))
    except Exception as _e:
        swallow("gk_panel:422", _e)
    scale = max(1.0, round(dpi / 96.0, 2))
    _DPI["scale"] = scale
    try:
        root.tk.call("tk", "scaling", dpi / 72.0)
    except Exception as _e:
        swallow("gk_panel:428", _e)
    return scale


def _fonts(root):
    import tkinter.font as tkfont
    fams = set(tkfont.families(root))

    def pick(*names):
        for n in names:
            if n in fams:
                return n
        return "Microsoft YaHei UI"

    return {
        "title": (pick("阿里妈妈方圆体 VF", "阿里妈妈方圆体 VF Medium", "阿里巴巴普惠体 3.0 55 Regular"), 10),
        "num": (pick("阿里妈妈数黑体", "阿里巴巴普惠体 3.0 65 Medium"), 9),
        "small": (pick("阿里巴巴普惠体 3.0 55 Regular", "阿里妈妈数黑体"), 8),
    }


def run_gui(roots, taskbar_only=False, autohide=False, smoke_ms=0, auto=False):
    import tkinter as tk

    enable_dpi()
    cfg = load_config()
    base_roots = list(roots)
    roots = base_roots + [r for r in cfg["roots"] if r not in base_roots] if auto else roots
    pc = cfg["panel"]
    want_taskbar = bool(pc["taskbar"])
    autohide = autohide or bool(pc["autohide"])
    poll = max(2, int(pc["poll"]))

    taskbar = _Taskbar()
    hwnds, _ = _win()
    last_scan = time.time()

    root = tk.Tk()
    root.report_callback_exception = lambda *a: log_error("".join(traceback.format_exception(*a)))
    S = _apply_scale(root)
    F = _fonts(root)

    def p(n):
        return int(round(n * S))

    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=BG)
    w, h = p(452), p(40)
    wa = _workarea()
    right = wa[2] or root.winfo_screenwidth()
    bottom = wa[3] or root.winfo_screenheight()
    left = wa[0]
    x = left + (right - left - w) // 2
    y = bottom - h - p(12)
    ui = cfg["panel"].get("ui") or {}
    try:
        ux, uy = int(ui.get("x")), int(ui.get("y"))
        if 0 <= ux <= right - w and 0 <= uy <= bottom - h:
            x, y = ux, uy
    except Exception as _e:
        swallow("gk_panel:489", _e)
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    if taskbar_only or auto:
        root.withdraw()

    canvas = tk.Canvas(root, width=w, height=h, bg=BG, highlightthickness=0)
    canvas.pack()

    def rrect(x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return canvas.create_polygon(pts, smooth=True, **kw)

    rrect(p(1), p(1), w - p(1), h - p(1), p(18), fill=BG_SOFT, outline=LINE, width=max(1, p(1)))

    # 左侧环形进度：轨道 + 进度弧 + 中心点
    cx, cy, rad = p(20), h // 2, p(8)
    ring_track = canvas.create_oval(cx - rad, cy - rad, cx + rad, cy + rad,
                                    outline="#3c3c43", width=max(1, p(2)))
    ring_arc = canvas.create_arc(cx - rad, cy - rad, cx + rad, cy + rad, start=90, extent=-1,
                                 style="arc", outline=ACCENT, width=max(1, p(2)))
    dot = canvas.create_oval(cx - p(2), cy - p(2), cx + p(2), cy + p(2), fill=ACCENT, outline="")

    label = canvas.create_text(p(36), cy, text="读取中…", anchor="w", fill=TEXT, font=F["title"])
    prog = canvas.create_text(w - p(34), cy, text="", anchor="e", fill=MUTED, font=F["num"])
    extra = canvas.create_text(w - p(26), cy, text="", anchor="e", fill=MUTED, font=F["num"])
    chev = canvas.create_line(w - p(17), cy - p(4), w - p(12), cy, w - p(17), cy + p(4),
                              fill="", width=max(1, p(1.6)), capstyle="round", joinstyle="round")

    import tkinter.font as tkfont
    f_title = tkfont.Font(family=F["title"][0], size=F["title"][1])
    f_num = tkfont.Font(family=F["num"][0], size=F["num"][1])

    def fit(text, font, limit):
        """按像素宽度截断，避免不同 DPI / 字号下溢出。"""
        if font.measure(text) <= limit:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + "…") <= limit:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…"

    popup = {"win": None}

    def close_popup(_=None):
        if popup["win"] is not None:
            try:
                popup["win"].destroy()
            except Exception as _e:
                swallow("gk_panel:542", _e)
            popup["win"] = None

    def open_popup(snap):
        close_popup()
        top = tk.Toplevel(root)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=BG)
        rows = []
        for g in snap["goals"][:8]:
            mark = "✓" if g["status"] == "done" else ("◐" if g["status"] == "active" else "·")
            rows.append("%s %s  %d/%d%s" % (mark, short(g["goal"], 24), g["checked"], g["total"],
                                            "" if g["status"] == "active" else "  (%s)" % g["status"]))
        if not rows:
            rows = ["没有找到账本"]
        hh = p(36) + p(22) * len(rows)
        top.geometry("%dx%d+%d+%d" % (w, hh, x, y - hh - p(6)))
        cv = tk.Canvas(top, width=w, height=hh, bg=BG, highlightthickness=0)
        cv.pack()
        r = p(12)
        cv.create_polygon([r, 1, w - r, 1, w, 1, w, 1 + r, w, hh - r, w, hh,
                           w - r, hh, r, hh, 1, hh, 1, hh - r, 1, 1 + r, 1, 1],
                          smooth=True, fill=BG_SOFT, outline=LINE, width=max(1, p(1)))
        cv.create_text(p(16), p(17), text="目标（点空白处关闭）", anchor="w", fill=MUTED,
                       font=F["small"])
        for i, line in enumerate(rows):
            cv.create_text(p(16), p(36) + i * p(22), text=line, anchor="w", fill=TEXT, font=F["num"])
        top.bind("<Escape>", close_popup)
        top.bind("<Button-1>", lambda e: close_popup())
        popup["win"] = top

    def toggle(_=None):
        if popup["win"] is not None:
            close_popup()
            return
        open_popup(snap["last"])

    snap = {"last": {"goals": [], "driver": None, "active": 0}}
    suppress = {"until": 0.0}

    def hide_temporarily(_=None):
        close_popup()
        suppress["until"] = time.time() + 1800
        root.withdraw()
        log_error("panel hide: 30 min")

    def refresh():
        nonlocal hwnds, last_scan, roots, want_taskbar, autohide, poll
        try:
            _refresh()
        except Exception:
            log_error(traceback.format_exc())
        root.after(poll * 1000, refresh)

    def _refresh():
        nonlocal hwnds, last_scan, roots, want_taskbar, autohide, poll
        cfg = load_config()      # 设置窗保存后，下个周期自动生效
        pc = cfg["panel"]
        want_taskbar = bool(pc["taskbar"])
        autohide = bool(pc["autohide"])
        poll = max(2, int(pc["poll"]))
        if auto:
            roots = base_roots + [r for r in cfg["roots"] if r not in base_roots]
        s = collect(roots)
        snap["last"] = s
        parts = strip_parts(s)
        ew = f_num.measure(parts["extra"]) if parts["extra"] else 0
        px_ = w - p(34) - (ew + p(10) if ew else 0)
        canvas.coords(prog, px_, cy)
        canvas.itemconfigure(prog, text=parts["chip"])
        canvas.itemconfigure(extra, text=parts["extra"], )
        canvas.coords(extra, w - p(24), cy)
        pw = f_num.measure(parts["chip"]) if parts["chip"] else 0
        scope = "全局 · " if s.get("active", 0) > 1 else ""
        canvas.itemconfigure(label, text=fit(scope + parts["title"], f_title,
                                             px_ - pw - p(10) - p(36)))
        g = next((x for x in s["goals"] if x["path"] == s["driver"]), None)
        if g and g["total"]:
            ratio = max(0.0, min(1.0, g["checked"] / float(g["total"])))
        else:
            ratio = 0.0
        tone = ACCENT if g and g["status"] == "active" else "#6f6f78"
        if ratio >= 0.999:                 # 360° 的 arc 在 Tk 里会画不出来，用整圈代替
            canvas.itemconfigure(ring_track, outline=tone)
            canvas.itemconfigure(ring_arc, state="hidden")
            canvas.itemconfigure(dot, fill=tone)
        elif ratio <= 0.001:
            canvas.itemconfigure(ring_track, outline="#3c3c43")
            canvas.itemconfigure(ring_arc, state="hidden")
            canvas.itemconfigure(dot, fill=tone)
        else:
            canvas.itemconfigure(ring_track, outline="#3c3c43")
            canvas.itemconfigure(ring_arc, state="normal", extent=-(ratio * 359.9))
            canvas.itemconfigure(ring_arc, outline=tone)
            canvas.itemconfigure(dot, fill=tone)
        canvas.itemconfigure(chev, fill=MUTED if s["goals"] else "")
        if taskbar.ok and want_taskbar:
            if time.time() - last_scan > 30:
                hwnds, _ = _win()
                last_scan = time.time()
            if g and g["status"] == "active" and g["total"]:
                tip = "目标：%s  %d/%d%s" % (short(g["goal"], 24), g["checked"], g["total"],
                                            "（共 %d 个目标）" % s["active"] if s["active"] > 1 else "")
                for h_ in hwnds:
                    taskbar.apply(h_, g["checked"], g["total"], tip)
            else:
                for h_ in hwnds:
                    taskbar.clear(h_)
        if not taskbar_only and root.winfo_viewable():
            _assert_topmost(root)
        if auto and not taskbar_only:
            want = should_show(s) and time.time() >= suppress["until"]
            if want and not root.winfo_viewable():
                root.deiconify()
                root.attributes("-topmost", True)
            elif not want and root.winfo_viewable() and popup["win"] is None:
                root.withdraw()
        elif autohide and not taskbar_only:
            fg = _fg_name()
            me = os.path.basename(sys.executable).lower()
            if fg and fg not in ("workbuddy.exe", me):
                if popup["win"] is None and root.winfo_viewable():
                    root.withdraw()
            elif not root.winfo_viewable():
                root.deiconify()
                root.attributes("-topmost", True)

    # 拖动
    drag = {"x": 0, "y": 0, "moved": False}

    def start(e):
        drag["x"], drag["y"] = e.x_root - root.winfo_x(), e.y_root - root.winfo_y()

    def move(e):
        drag["moved"] = True
        root.geometry("+%d+%d" % (e.x_root - drag["x"], e.y_root - drag["y"]))

    def save_pos(_=None):
        if not drag["moved"]:
            return
        drag["moved"] = False
        try:
            data = load_config()
            data["panel"]["ui"] = {"x": root.winfo_x(), "y": root.winfo_y()}
            save_config(data)
        except Exception as _e:
            swallow("gk_panel:689", _e)

    canvas.bind("<Button-1>", lambda e: (start(e), toggle()))
    canvas.bind("<ButtonRelease-1>", save_pos)
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<Button-3>", lambda e: open_config())
    root.bind("<Escape>", hide_temporarily)

    def bye():
        for h_ in hwnds:
            taskbar.clear(h_)
        log_error("panel exit: normal")
        try:
            os.remove(pid_path())
        except OSError:
            pass
        root.destroy()

    def open_config():
        """右键窄条 → 打开设置窗（独立进程，关掉不影响面板）。"""
        try:
            import subprocess
            subprocess.Popen([_pythonw(), _script(), "--config"], close_fds=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as _e:
            swallow("gk_panel:714", _e)

    root.protocol("WM_DELETE_WINDOW", bye)
    lc.write_pid("panel", "gk_panel.py")
    log_error("panel start: auto=%s taskbar=%s roots=%d pid=%d scale=%.2f"
              % (auto, want_taskbar, len(roots), os.getpid(), S))
    refresh()
    if smoke_ms:
        root.after(int(smoke_ms), bye)
    root.mainloop()


# ---------- 可视化配置 ----------

def run_config(smoke_ms=0):
    """设置窗：目录、任务栏、自动隐藏、刷新间隔、开机自启。保存即热加载。"""
    import tkinter as tk
    from tkinter import filedialog

    enable_dpi()
    cfg = load_config()
    roots = list(cfg.get("roots") or [])
    if not roots:
        cwd = os.getcwd()
        if os.path.isfile(os.path.join(cwd, "GOAL.md")):
            roots = [cwd]

    root = tk.Tk()
    root.title("goal-kit 目标面板 · 设置")
    root.configure(bg=BG)
    w, h = 580, 540
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    S = _apply_scale(root)
    F = _fonts(root)

    def P(n):
        return int(round(n * S))

    w, h = P(580), P(540)
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def label(text, size=9, color=TEXT, bold=False):
        fam = F["title"][0] if bold else F["small"][0]
        return tk.Label(root, text=text, bg=BG, fg=color,
                        font=(fam, size, "bold" if bold else "normal"), anchor="w")

    def button(parent, text, cmd, width=10):
        return tk.Button(parent, text=text, command=cmd, width=width, relief="flat", bd=0,
                         bg="#232327", fg=TEXT, activebackground="#2c2c31", activeforeground=TEXT,
                         font=(F["small"][0], 9), cursor="hand2")

    label("目标面板设置", 13, TEXT, True).place(x=P(24), y=P(18))
    label("改动保存后，常驻面板会在下个刷新周期自动应用", 9, MUTED).place(x=P(24), y=P(46))

    label("监视目录", 10, TEXT, True).place(x=P(24), y=P(80))
    box = tk.Listbox(root, bg=BG_SOFT, fg=TEXT, selectbackground="#2f6b5b", selectforeground="#ffffff",
                     highlightthickness=0, bd=0, font=(F["small"][0], 9), height=5,
                     activestyle="none")
    box.place(x=P(24), y=P(102), width=P(420), height=P(104))
    for r in roots:
        box.insert("end", r)

    def add_dir():
        p = filedialog.askdirectory(title="选择要监视的项目目录（其下子项目也会被扫描）")
        if not p:
            return
        p = os.path.abspath(p)
        if p not in roots:
            roots.append(p)
            box.insert("end", p)
            preview()

    def del_dir():
        for i in reversed(box.curselection()):
            box.delete(i)
            del roots[i]
        preview()

    button(root, "添加目录", add_dir, 9).place(x=P(456), y=P(102), width=P(100))
    button(root, "移除所选", del_dir, 9).place(x=P(456), y=P(136), width=P(100))

    label("显示", 10, TEXT, True).place(x=P(24), y=P(224))
    v_task = tk.BooleanVar(value=bool(cfg["panel"]["taskbar"]))
    v_hide = tk.BooleanVar(value=bool(cfg["panel"]["autohide"]))
    for text, var, yy in (("在任务栏图标显示进度（Windows）", v_task, 246),
                          ("只在 WorkBuddy 前台时显示窄条", v_hide, 272)):
        tk.Checkbutton(root, text=text, variable=var, bg=BG, fg=TEXT, selectcolor=BG_SOFT,
                       activebackground=BG, activeforeground=TEXT, highlightthickness=0,
                       font=(F["small"][0], 9), anchor="w",
                       command=lambda: preview()).place(x=P(24), y=P(yy))

    label("刷新间隔", 9, MUTED).place(x=P(24), y=P(306))
    v_poll = tk.StringVar(value=str(int(cfg["panel"]["poll"])))
    tk.Spinbox(root, from_=2, to=30, increment=1, width=4, textvariable=v_poll, bg=BG_SOFT, fg=TEXT,
               relief="flat", bd=0, buttonbackground="#232327", insertbackground=TEXT,
               font=(F["small"][0], 9)).place(x=P(96), y=P(302))
    label("秒", 9, MUTED).place(x=P(150), y=P(306))

    label("开机自启", 10, TEXT, True).place(x=P(24), y=P(344))
    st = label("", 9, MUTED)
    st.place(x=P(96), y=P(346))

    def refresh_status():
        st.configure(text="已安装" if autostart_on() else "未安装",
                     fg=ACCENT if autostart_on() else MUTED)

    def do_start():
        save(quiet=True)
        write_startup(roots)
        refresh_status()
        note("已写入开机自启；下次登录自动运行")

    def do_stop():
        try:
            os.remove(os.path.join(startup_dir(), "goalkit-panel.cmd"))
        except OSError:
            pass
        refresh_status()
        note("已移除开机自启（正在跑的实例不受影响）")

    button(root, "安装", do_start, 6).place(x=P(160), y=P(340), width=P(64))
    button(root, "移除", do_stop, 6).place(x=P(230), y=P(340), width=P(64))
    refresh_status()

    label("预览", 10, TEXT, True).place(x=P(24), y=P(384))
    prev = label("…", 9, TEXT)
    prev.place(x=P(24), y=P(408))
    prev2 = label("", 9, MUTED)
    prev2.place(x=P(24), y=P(430))

    msg = label("", 9, ACCENT)
    msg.place(x=P(24), y=P(508))

    def note(text, color=ACCENT):
        msg.configure(text=text, fg=color)

    def preview():
        rs = [r for r in roots if os.path.isdir(r)]
        if not rs:
            prev.configure(text="还没有监视目录")
            prev2.configure(text="添加一个包含 GOAL.md 的项目目录")
            return
        s = collect(rs)
        head, more = strip_text(s)
        prev.configure(text=head + ("   " + more if more else ""))
        prev2.configure(text="扫描到 %d 个账本，其中进行中 %d 个" % (len(s["goals"]), s["active"]))

    def save(quiet=False):
        data = load_config()
        data["roots"] = [r for r in roots if os.path.isdir(r)]
        data["panel"].update({
            "taskbar": bool(v_task.get()),
            "autohide": bool(v_hide.get()),
            "poll": max(2, min(30, int(v_poll.get() or 3))),
        })
        save_config(data)
        if autostart_on():
            write_startup(data["roots"])
        if not quiet:
            note("已保存。面板会在 %d 秒内应用" % data["panel"]["poll"])

    def done():
        save(quiet=True)
        root.destroy()

    button(root, "取消", root.destroy, 8).place(x=P(380), y=P(474), width=P(80))
    button(root, "保存并应用", done, 10).place(x=P(468), y=P(474), width=P(100))

    preview()
    root.bind("<Escape>", lambda e: root.destroy())
    if smoke_ms:
        root.after(int(smoke_ms), root.destroy)
    root.mainloop()
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="goalkit panel", add_help=True)
    ap.add_argument("--dock", action="store_true", help="只显示底部窄条")
    ap.add_argument("--taskbar", action="store_true", help="只更新任务栏进度（无窗口）")
    ap.add_argument("--once", action="store_true", help="打印一次快照后退出")
    ap.add_argument("--json", action="store_true", help="输出机读 JSON")
    ap.add_argument("--autohide", action="store_true", help="WorkBuddy 不在前台时隐藏窄条")
    ap.add_argument("--smoke", type=int, default=0, help="启动 N 毫秒后自动退出（自检）")
    ap.add_argument("--auto", action="store_true", help="有 active 目标才显示，收口后自动隐藏")
    ap.add_argument("--install", action="store_true", help="写入开机自启并立即拉起")
    ap.add_argument("--uninstall", action="store_true", help="移除面板开机自启（配置保留）")
    ap.add_argument("--purge-config", action="store_true", help="卸载时连配置文件一起删")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要写入的内容")
    ap.add_argument("--config", action="store_true", help="打开可视化设置窗")
    ap.add_argument("--quit", action="store_true", help="结束正在跑的常驻面板")
    ap.add_argument("--watch", action="append", default=[], help="额外扫描的项目目录（可重复）")
    args = ap.parse_args(argv)

    if args.quit:
        return quit_panel()
    if args.config:
        return run_config(args.smoke)
    if args.uninstall:
        return uninstall(args.dry_run, args.purge_config)
    if args.install:
        roots = [os.path.abspath(p) for p in args.watch] or [os.getcwd()]
        return install(roots, args.dry_run)

    roots = [os.getcwd()] + [os.path.abspath(p) for p in args.watch]
    if args.auto:                     # 常驻实例按安装时写的配置扫描；手动运行只看当前目录
        for r in load_config().get("roots", []):
            if r not in roots:
                roots.append(r)
    if args.json:
        print(json.dumps(collect(roots), ensure_ascii=False, indent=2))
        return 0
    if args.once:
        s = collect(roots)
        head, more = strip_text(s)
        print(head, more)
        for g in s["goals"]:
            print("  %-6s %2d/%2d  %s" % (g["status"], g["checked"], g["total"], g["path"]))
        return 0
    if os.name != "nt" and (args.taskbar or not args.dock):
        print("提示：任务栏进度仅 Windows 可用；这里只显示窄条")
    if args.auto:
        sys.excepthook = lambda *a: log_error("".join(traceback.format_exception(*a)))
    if args.auto and not single_instance():
        print("已有一个面板在跑（互斥体 goalkit-panel），本次退出")
        return 0
    try:
        run_gui(roots, taskbar_only=args.taskbar, autohide=args.autohide,
                smoke_ms=args.smoke, auto=args.auto)
    except Exception:
        log_error("panel crash:\n" + traceback.format_exc())
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
