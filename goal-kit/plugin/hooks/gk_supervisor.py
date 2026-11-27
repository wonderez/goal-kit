# -*- coding: utf-8 -*-
"""守护进程：让面板与注入器掉线后自动回来。

  goalkit supervise --install     # 写开机自启（单个入口）并立即拉起
  goalkit supervise --uninstall   # 停掉守护及子进程、删自启
  goalkit supervise --status      # 看状态
  goalkit supervise               # 前台跑

为什么需要：这两个是 pythonw 无窗口进程，被杀/崩溃时没有任何提示；
守护进程是唯一能记录退出码并立即重启的地方。
"""

import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gk_panel import _pythonw, log_error, startup_dir

HERE = os.path.dirname(os.path.abspath(__file__))
TARGETS = [
    ("inject", "gk_inject.py", ["--daemon"]),
]
PID = os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-supervisor.pid")


def _cmd_path():
    return os.path.join(startup_dir(), "goalkit-supervisor.cmd")


def _child(name):
    for n, script, args in TARGETS:
        if n == name:
            return [_pythonw(), os.path.join(HERE, script)] + args
    raise KeyError(name)


def run():
    try:
        with open(PID, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    log_error("supervisor: start pid=%d" % os.getpid())
    procs = {}
    last_start = {}
    flags = 0x08000000  # CREATE_NO_WINDOW
    try:
        while True:
            for name, _script, _args in TARGETS:
                p = procs.get(name)
                if p is not None and p.poll() is None:
                    continue
                if p is not None:
                    log_error("supervisor: %s exited code=%s，准备重启" % (name, p.returncode))
                    if time.time() - last_start.get(name, 0) < 5:
                        time.sleep(8)          # 连续秒退就慢一点
                try:
                    err = open(os.path.join(os.path.expanduser("~"), ".workbuddy",
                                            "goalkit-%s.err" % name), "a", encoding="utf-8")
                    procs[name] = subprocess.Popen(_child(name), creationflags=flags,
                                                   stdout=err, stderr=err)
                    last_start[name] = time.time()
                    log_error("supervisor: %s -> pid=%d" % (name, procs[name].pid))
                except Exception as exc:
                    log_error("supervisor: 启动 %s 失败：%s" % (name, exc))
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        for name, p in procs.items():
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception:
                    pass
        try:
            os.remove(PID)
        except OSError:
            pass
        log_error("supervisor: stop")


def status():
    try:
        pid = int(open(PID, encoding="utf-8").read().strip())
    except Exception:
        print("守护     ：未运行")
        return
    alive = False
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            alive = True
    except Exception:
        pass
    print("守护     ：%s（pid %d）" % ("运行中" if alive else "已退出", pid))


def install():
    pythonw = _pythonw()
    script = os.path.join(HERE, "gk_supervisor.py")
    os.makedirs(startup_dir(), exist_ok=True)
    with open(_cmd_path(), "w", encoding="ascii", newline="\r\n") as f:
        f.write('@echo off\r\nstart "" "%s" "%s"\r\n' % (pythonw, script))
    # 旧的分散自启交给守护，删掉避免双开
    for old in ("goalkit-panel.cmd", "goalkit-inject.cmd"):
        try:
            os.remove(os.path.join(startup_dir(), old))
        except OSError:
            pass
    subprocess.Popen([pythonw, script], creationflags=0x08000000,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("已安装守护自启：%s" % _cmd_path())
    print("已接管注入器（旧自启项已移除；底部窄条不再默认启动）")
    return 0


def uninstall():
    try:
        pid = int(open(PID, encoding="utf-8").read().strip())
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        print("已结束守护 %d 及其子进程" % pid)
    except Exception:
        print("守护未在运行")
    try:
        os.remove(_cmd_path())
        print("已删除自启")
    except OSError:
        pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="goalkit supervise")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args(argv)
    if args.install:
        return install()
    if args.uninstall:
        return uninstall()
    if args.status:
        return status() or 0
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
