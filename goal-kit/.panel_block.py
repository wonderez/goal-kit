# ---------- 窄条（B） ----------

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
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            _DPI["done"] = True
            return
        except Exception:
            pass
        ctypes.windll.user32.SetProcessDPIAware()
        _DPI["done"] = True
    except Exception:
        pass


def _apply_scale(root):
    """返回 device/96 比例，并让 Tk 按真实 DPI 渲染字体。"""
    dpi = 96.0
    try:
        dpi = float(root.winfo_fpixels("1i"))
    except Exception:
        pass
    scale = max(1.0, round(dpi / 96.0, 2))
    _DPI["scale"] = scale
    try:
        root.tk.call("tk", "scaling", dpi / 72.0)
    except Exception:
        pass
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
    roots = base_roots + [r for r in cfg.get("roots", []) if r not in base_roots] if auto else roots
    want_taskbar = bool(cfg.get("taskbar", True))
    autohide = autohide or bool(cfg.get("autohide", False))
    poll = max(2, int(cfg.get("poll", 3) or 3))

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
    extra = canvas.create_text(w - p(26), cy, text="", anchor="e", fill=MUTED, font=F["num"])
    chev = canvas.create_line(w - p(18), cy - p(4), w - p(13), cy, w - p(18), cy + p(4),
                              fill="", width=max(1, p(1.6)), capstyle="round", joinstyle="round")

    def set_accent(color):
        canvas.itemconfigure(ring_arc, outline=color)
        canvas.itemconfigure(dot, fill=color)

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
        if g and g["total"]:
            ratio = max(0.0, min(1.0, g["checked"] / float(g["total"])))
        else:
            ratio = 0.0
        canvas.itemconfigure(ring_arc, extent=-(ratio * 359.9 if ratio else 1))
        set_accent(ACCENT if g and g["status"] == "active" else "#6f6f78")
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
    drag = {"x": 0, "y": 0}

    def start(e):
        drag["x"], drag["y"] = e.x_root - root.winfo_x(), e.y_root - root.winfo_y()

    def move(e):
        root.geometry("+%d+%d" % (e.x_root - drag["x"], e.y_root - drag["y"]))

    canvas.bind("<Button-1>", lambda e: (start(e), toggle()))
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
        except Exception:
            pass

    root.protocol("WM_DELETE_WINDOW", bye)
    try:
        with open(pid_path(), "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log_error("panel start: auto=%s taskbar=%s roots=%d pid=%d scale=%.2f"
              % (auto, want_taskbar, len(roots), os.getpid(), S))
    refresh()
    if smoke_ms:
        root.after(int(smoke_ms), bye)
    root.mainloop()


