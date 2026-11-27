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
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gk_ledger import (evidence_lines, fget, items_body, open_items, checked_items,
                       section, split_front)
from gk_state import load_state

POLL_MS = 3000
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


def read_goal(path):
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
    return {
        "path": os.path.abspath(path),
        "goal": fget(fm, "goal", "（未填写）"),
        "status": fget(fm, "status", "active").lower(),
        "closed_by": fget(fm, "closed_by", ""),
        "used": int(fget(fm, "used", "0") or 0),
        "max_rounds": int(fget(fm, "max_rounds", "50") or 0),
        "opened": opened,
        "checked": checked,
        "total": opened + checked,
        "evidence": evidence_lines(body),
        "next": queue[0] if queue else "推进下一个未勾选的验收项",
        "queue": len(queue),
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


def should_show(snap):
    """有 active 目标就显示；没有就藏起来（不销毁，轮询继续）。"""
    return any(g["status"] == "active" for g in snap["goals"])


# ---------- 自启与单实例 ----------

def config_path():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-panel.json")


def load_config():
    try:
        with open(config_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(data):
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return path


def startup_dir():
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def startup_script(pythonw, script):
    """启动文件夹里的 .cmd：start 拉起 pythonw，不留控制台。

    只用 ASCII：监视目录写在 ~/.workbuddy/goalkit-panel.json（UTF-8），
    避免 .cmd 在不同代码页下把中文路径读坏。
    """
    return ('@echo off\r\n'
            'start "" "%s" "%s" --auto\r\n' % (pythonw, os.path.abspath(script)))


def _pythonw():
    exe = sys.executable.replace("python.exe", "pythonw.exe")
    return exe if os.path.isfile(exe) else sys.executable


def pid_path():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-panel.pid")


def quit_panel():
    """结束正在跑的常驻面板（Esc 只是暂时隐藏，不再等于退出）。"""
    try:
        with open(pid_path(), encoding="utf-8") as f:
            pid = int(f.read().strip())
    except Exception:
        print("没有正在跑的面板")
        return 0
    try:
        import subprocess
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        print("已结束面板进程 %d" % pid)
    except Exception as exc:
        print("结束失败：%s" % exc)
    return 0


def _script():
    """自启应指向"已安装副本"，避免仓库搬家后失效。"""
    deployed = os.path.join(os.path.expanduser("~"), ".workbuddy", "hooks", "gk_panel.py")
    return deployed if os.path.isfile(deployed) else os.path.abspath(__file__)


def spawn_auto():
    """立即拉起一个 --auto 实例；脱离当前进程，关掉终端也不退。目录读配置。"""
    args = [_pythonw(), _script(), "--auto"]
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        import subprocess
        subprocess.Popen(args, creationflags=flags, close_fds=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as exc:
        print("! 启动失败：%s" % exc)
        return False


_SINGLE = {"handle": None}


def single_instance():
    """同名互斥体：已有实例返回 False，避免开一堆窄条。"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        h = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\goalkit-panel")
        _SINGLE["handle"] = h
        return ctypes.windll.kernel32.GetLastError() != 183
    except Exception:
        return True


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


def uninstall(dry=False):
    targets = [os.path.join(startup_dir(), "goalkit-panel.cmd"), config_path()]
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
    print("正在运行的窄条手动关掉即可（Esc 或任务管理器结束 pythonw）。")
    return 0


def short(text, limit=18):
    t = " ".join((text or "").split())
    return t if len(t) <= limit else t[:limit] + "…"


def strip_text(snap):
    g = next((x for x in snap["goals"] if x["path"] == snap["driver"]), None)
    if not g:
        return "◌ 没有进行中的目标", ""
    if g["status"] == "done":
        head = "✓ 已收口 · %s" % short(g["goal"])
    elif g["total"] and g["opened"] == 0:
        head = "◑ 待收口 · %s · %d/%d" % (short(g["goal"]), g["checked"], g["total"])
    else:
        left = max(g["total"] - g["checked"], 0)
        head = "◐ %s · %d/%d · %d 项待办" % (short(g["goal"]), g["used"], g["max_rounds"], left)
    extra = "+%d" % (snap["active"] - 1) if snap["active"] > 1 else ""
    return head, extra


# ---------- Windows：任务栏进度 ----------

class _Taskbar:
    """ITaskbarList3 的最小封装（ctypes，无第三方依赖）。非 Windows 上为空实现。"""

    CLSID = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
    # 优先 ITaskbarList4（继承 v3 的进度接口）；部分系统上 v3 的 IID 会 E_NOINTERFACE
    IIDS = ("{C43DC798-95D1-4BEA-9030-BB99E2983A1A}", "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEA84}")

    def __init__(self):
        self.ok = False
        self.ptr = None
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD),
                            ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

            ole32 = ctypes.windll.ole32
            ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
            ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p,
                                               wintypes.DWORD, ctypes.POINTER(GUID),
                                               ctypes.POINTER(ctypes.c_void_p)]
            ole32.CoCreateInstance.restype = ctypes.c_long
            ole32.CoInitialize(None)

            def guid(s):
                g = GUID()
                ole32.CLSIDFromString(s, ctypes.byref(g))
                return g

            p = ctypes.c_void_p()
            clsid = guid(self.CLSID)
            for iid in self.IIDS:
                hr = ole32.CoCreateInstance(ctypes.byref(clsid), None, 1,
                                            ctypes.byref(guid(iid)), ctypes.byref(p))
                if hr == 0 and p:
                    break
                p = ctypes.c_void_p()
            if not p:
                return

            vtbl = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
            self._ct = ctypes
            self._HrInit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[3])
            self._SetState = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p,
                                                wintypes.HWND, ctypes.c_int)(vtbl[10])
            self._SetValue = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND,
                                                ctypes.c_ulonglong, ctypes.c_ulonglong)(vtbl[9])
            self._SetTip = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.HWND,
                                              ctypes.c_wchar_p)(vtbl[19])
            if self._HrInit(p) != 0:
                return
            self.ptr = p
            self.ok = True
        except Exception:
            self.ok = False

    def apply(self, hwnd, done, total, tip):
        if not self.ok or not hwnd:
            return
        try:
            if total <= 0:
                self._SetState(self.ptr, hwnd, 0)
            else:
                self._SetState(self.ptr, hwnd, 2)
                self._SetValue(self.ptr, hwnd, int(done), int(total))
            self._SetTip(self.ptr, hwnd, tip)
        except Exception:
            pass

    def clear(self, hwnd):
        if self.ok and hwnd:
            try:
                self._SetState(self.ptr, hwnd, 0)
            except Exception:
                pass


def _assert_topmost(root):
    """重新声明 HWND_TOPMOST：别的置顶窗口不会把窄条压下去。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = int(root.winfo_id())
        # SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
        ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception:
        pass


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
        except Exception:
            pass
    return 0, 0, 0, 0


def log_error(text):
    """把异常写进 ~/.workbuddy/goalkit-panel.log，pythonw 下没有控制台只能靠它。"""
    try:
        path = os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-panel.log")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(path) and os.path.getsize(path) > 200000:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%m-%d %H:%M:%S"), text.rstrip()))
    except Exception:
        pass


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


def _win():
    """枚举顶层窗口，返回 (WorkBuddy 窗口列表, 前台进程名)。"""
    if os.name != "nt":
        return [], ""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32

        def proc_name(pid):
            h = k32.OpenProcess(0x1000, False, pid)
            if not h:
                return ""
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
            k32.CloseHandle(h)
            return os.path.basename(buf.value).lower()

        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if proc_name(pid.value) == "workbuddy.exe":
                found.append(hwnd)
            return True

        user32.EnumWindows(cb, 0)
        fg = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        return found, proc_name(pid.value)
    except Exception:
        return [], ""


# ---------- 窄条（B） ----------

def run_gui(roots, taskbar_only=False, autohide=False, smoke_ms=0, auto=False):
    import tkinter as tk

    cfg = load_config()
    base_roots = list(roots)
    roots = base_roots + [r for r in cfg.get("roots", []) if r not in base_roots] if auto else roots
    want_taskbar = bool(cfg.get("taskbar", True))
    autohide = autohide or bool(cfg.get("autohide", False))
    poll = max(2, int(cfg.get("poll", 3) or 3))

    taskbar = _Taskbar()
    hwnds, _ = _win()
    last_scan = time.time()

    root = tk.Tk()
    root.report_callback_exception = lambda *a: log_error("".join(traceback.format_exception(*a)))
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=BG)
    w, h = 430, 38
    wa = _workarea()
    right = wa[2] or root.winfo_screenwidth()
    bottom = wa[3] or root.winfo_screenheight()
    left = wa[0]
    x = left + (right - left - w) // 2
    y = bottom - h - 12          # 任务栏之上，别被它盖住
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    if taskbar_only or auto:
        root.withdraw()

    canvas = tk.Canvas(root, width=w, height=h, bg=BG, highlightthickness=0)
    canvas.pack()

    def rrect(x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return canvas.create_polygon(pts, smooth=True, **kw)

    rrect(1, 1, w - 1, h - 1, 17, fill=BG_SOFT, outline=LINE)
    icon = canvas.create_oval(16, 13, 28, 25, outline=ACCENT, width=1.4)
    canvas.create_line(22, 15, 22, 19, 25, 21, fill=ACCENT, width=1.4)
    label = canvas.create_text(36, 19, text="读取中…", anchor="w", fill=TEXT,
                               font=("Microsoft YaHei UI", 9))
    extra = canvas.create_text(w - 18, 19, text="", anchor="e", fill=MUTED,
                               font=("Microsoft YaHei UI", 8))

    popup = {"win": None}

    def close_popup(_=None):
        if popup["win"] is not None:
            try:
                popup["win"].destroy()
            except Exception:
                pass
            popup["win"] = None

    def open_popup(snap):
        close_popup()
        top = tk.Toplevel(root)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=BG)
        rows = []
        for g in snap["goals"][:8]:
            left = max(g["total"] - g["checked"], 0)
            mark = "✓" if g["status"] == "done" else ("◐" if g["status"] == "active" else "·")
            rows.append("%s %s  %d/%d%s" % (mark, short(g["goal"], 22), g["checked"], g["total"],
                                            "" if g["status"] == "active" else "  (%s)" % g["status"]))
        if not rows:
            rows = ["没有找到账本"]
        hh = 34 + 20 * len(rows)
        top.geometry("%dx%d+%d+%d" % (w, hh, x, y - hh - 6))
        cv = tk.Canvas(top, width=w, height=hh, bg=BG, highlightthickness=0)
        cv.pack()
        cv.create_rectangle(1, 1, w - 1, hh - 1, fill=BG_SOFT, outline=LINE)
        cv.create_text(14, 16, text="目标（点空白处关闭）", anchor="w", fill=MUTED,
                       font=("Microsoft YaHei UI", 8))
        for i, line in enumerate(rows):
            cv.create_text(14, 34 + i * 20, text=line, anchor="w", fill=TEXT,
                           font=("Microsoft YaHei UI", 9))
        top.bind("<Escape>", close_popup)
        top.bind("<Button-1>", lambda e: close_popup())
        popup["win"] = top

    def toggle(_=None):
        if popup["win"] is not None:
            close_popup()
            return
        open_popup(snap["last"])

    snap = {"last": {"goals": [], "driver": None, "active": 0}}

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
        want_taskbar = bool(cfg.get("taskbar", True))
        autohide = bool(cfg.get("autohide", False))
        poll = max(2, int(cfg.get("poll", 3) or 3))
        if auto:
            roots = base_roots + [r for r in cfg.get("roots", []) if r not in base_roots]
        s = collect(roots)
        snap["last"] = s
        head, more = strip_text(s)
        canvas.itemconfigure(label, text=head)
        canvas.itemconfigure(extra, text=more)
        g = next((x for x in s["goals"] if x["path"] == s["driver"]), None)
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
    drag = {"x": 0, "y": 0}

    def start(e):
        drag["x"], drag["y"] = e.x_root - root.winfo_x(), e.y_root - root.winfo_y()

    def move(e):
        root.geometry("+%d+%d" % (e.x_root - drag["x"], e.y_root - drag["y"]))

    canvas.bind("<Button-1>", lambda e: (start(e), toggle()))
    canvas.bind("<B1-Motion>", move)
    canvas.bind("<Button-3>", lambda e: open_config())
    suppress = {"until": 0.0}

    def hide_temporarily(_=None):
        close_popup()
        suppress["until"] = time.time() + 1800
        root.withdraw()
        log_error("panel hide: 30 min")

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
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", bye)
    try:
        with open(pid_path(), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log_error("panel start: auto=%s taskbar=%s roots=%d pid=%d" % (auto, want_taskbar, len(roots), os.getpid()))
    refresh()
    if smoke_ms:
        root.after(int(smoke_ms), bye)
    root.mainloop()


# ---------- CLI ----------

# ---------- 可视化配置 ----------

def run_config(smoke_ms=0):
    """设置窗：目录、任务栏、自动隐藏、刷新间隔、开机自启。保存即热加载。"""
    import tkinter as tk
    from tkinter import filedialog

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
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def label(text, size=9, color=TEXT, bold=False):
        return tk.Label(root, text=text, bg=BG, fg=color,
                        font=("Microsoft YaHei UI", size, "bold" if bold else "normal"), anchor="w")

    def button(parent, text, cmd, width=10):
        return tk.Button(parent, text=text, command=cmd, width=width, relief="flat", bd=0,
                         bg="#232327", fg=TEXT, activebackground="#2c2c31", activeforeground=TEXT,
                         font=("Microsoft YaHei UI", 9), cursor="hand2")

    label("目标面板设置", 13, TEXT, True).place(x=24, y=18)
    label("改动保存后，常驻面板会在下个刷新周期自动应用", 9, MUTED).place(x=24, y=46)

    label("监视目录", 10, TEXT, True).place(x=24, y=80)
    box = tk.Listbox(root, bg=BG_SOFT, fg=TEXT, selectbackground="#2f6b5b", selectforeground="#ffffff",
                     highlightthickness=0, bd=0, font=("Microsoft YaHei UI", 9), height=5,
                     activestyle="none")
    box.place(x=24, y=102, width=420, height=104)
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

    button(root, "添加目录", add_dir, 9).place(x=456, y=102, width=100)
    button(root, "移除所选", del_dir, 9).place(x=456, y=136, width=100)

    label("显示", 10, TEXT, True).place(x=24, y=224)
    v_task = tk.BooleanVar(value=bool(cfg.get("taskbar", True)))
    v_hide = tk.BooleanVar(value=bool(cfg.get("autohide", False)))
    for text, var, yy in (("在任务栏图标显示进度（Windows）", v_task, 246),
                          ("只在 WorkBuddy 前台时显示窄条", v_hide, 272)):
        tk.Checkbutton(root, text=text, variable=var, bg=BG, fg=TEXT, selectcolor=BG_SOFT,
                       activebackground=BG, activeforeground=TEXT, highlightthickness=0,
                       font=("Microsoft YaHei UI", 9), anchor="w",
                       command=lambda: preview()).place(x=24, y=yy)

    label("刷新间隔", 9, MUTED).place(x=24, y=306)
    v_poll = tk.StringVar(value=str(int(cfg.get("poll", 3))))
    tk.Spinbox(root, from_=2, to=30, increment=1, width=4, textvariable=v_poll, bg=BG_SOFT, fg=TEXT,
               relief="flat", bd=0, buttonbackground="#232327", insertbackground=TEXT,
               font=("Microsoft YaHei UI", 9)).place(x=96, y=302)
    label("秒", 9, MUTED).place(x=150, y=306)

    label("开机自启", 10, TEXT, True).place(x=24, y=344)
    st = label("", 9, MUTED)
    st.place(x=96, y=346)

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

    button(root, "安装", do_start, 6).place(x=160, y=340, width=64)
    button(root, "移除", do_stop, 6).place(x=230, y=340, width=64)
    refresh_status()

    label("预览", 10, TEXT, True).place(x=24, y=384)
    prev = label("…", 9, TEXT)
    prev.place(x=24, y=408)
    prev2 = label("", 9, MUTED)
    prev2.place(x=24, y=430)

    msg = label("", 9, ACCENT)
    msg.place(x=24, y=508)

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
        data.update({
            "roots": [r for r in roots if os.path.isdir(r)],
            "taskbar": bool(v_task.get()),
            "autohide": bool(v_hide.get()),
            "poll": max(2, min(30, int(v_poll.get() or 3))),
        })
        save_config(data)
        if autostart_on():
            write_startup(data["roots"])
        if not quiet:
            note("已保存。面板会在 %d 秒内应用" % data["poll"])

    def done():
        save(quiet=True)
        root.destroy()

    button(root, "取消", root.destroy, 8).place(x=380, y=474, width=80)
    button(root, "保存并应用", done, 10).place(x=468, y=474, width=100)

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
    ap.add_argument("--uninstall", action="store_true", help="移除开机自启与配置")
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
        return uninstall(args.dry_run)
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
    run_gui(roots, taskbar_only=args.taskbar, autohide=args.autohide,
            smoke_ms=args.smoke, auto=args.auto)
    return 0


if __name__ == "__main__":
    sys.exit(main())
