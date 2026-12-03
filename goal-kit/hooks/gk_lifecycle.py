# -*- coding: utf-8 -*-
"""进程生命周期：pid 文件（带创建时间校验）、存活判断、安全停止、开机自启项。

为什么要校验创建时间：Windows 会复用 pid。只凭 pid 文件去 taskkill，
有可能误杀一个无关进程。这里把进程创建时间写进 pid 文件，
停止前先比对，对不上就当作陈旧记录直接清掉，绝不 kill。
"""

import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes
import gk_consts
from gk_log import swallow

HOME = gk_consts.home()
_K32 = ctypes.windll.kernel32 if os.name == "nt" else None
if _K32 is not None:
    # 64 位下 HANDLE 不能截成 int；GetProcessTimes 四个指针都必须给，否则写 NULL 崩溃
    _K32.OpenProcess.restype = wintypes.HANDLE
    _K32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _K32.GetProcessTimes.restype = wintypes.BOOL
    _K32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _K32.CloseHandle.argtypes = [wintypes.HANDLE]
    _K32.CloseHandle.restype = wintypes.BOOL


def startup_dir():
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup")


def pythonw():
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("python.exe"):
        cand = exe[:-10] + "pythonw.exe"
        if os.path.isfile(cand):
            return cand
    return exe


def pid_path(name):
    return os.path.join(HOME, "goalkit-%s.pid" % name)


def _creation_time(pid):
    """进程创建时间（FILETIME 整数）；拿不到返回 None。"""
    if not _K32:
        return None
    h = _K32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return None
    try:
        ft, ex, ke, us = (wintypes.FILETIME() for _ in range(4))
        if not _K32.GetProcessTimes(h, ctypes.byref(ft), ctypes.byref(ex), ctypes.byref(ke),
                                   ctypes.byref(us)):
            return None
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime
    finally:
        _K32.CloseHandle(h)


def write_pid(name, script=""):
    try:
        os.makedirs(HOME, exist_ok=True)
        data = {"pid": os.getpid(), "ct": _creation_time(os.getpid()), "script": script,
                "ts": time.time()}
        tmp = pid_path(name) + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=True)
        os.replace(tmp, pid_path(name))
    except Exception as _e:
        swallow("gk_lifecycle:74", _e)


def read_pid(name):
    """返回 pid（已校验创建时间且仍存活），否则 None 并清理陈旧文件。"""
    path = pid_path(name)
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        pid, ct = int(d["pid"]), d.get("ct")
    except Exception:
        # 旧格式（纯数字）无法校验：当作陈旧，删文件不杀进程
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    live = _creation_time(pid)
    if live is None or (ct is not None and live != ct):
        try:
            os.remove(path)
        except OSError:
            pass
        return None
    return pid


def alive(name):
    return read_pid(name) is not None


def stop(name, tree=False):
    """安全停止：pid + 创建时间都对得上才 kill；返回是否真的杀了一个进程。"""
    pid = read_pid(name)
    if pid is None:
        return False
    args = ["taskkill", "/PID", str(pid)]
    if tree:
        args.append("/T")
    args.append("/F")
    try:
        subprocess.run(args, capture_output=True)
    except Exception:
        return False
    try:
        os.remove(pid_path(name))
    except OSError:
        pass
    return True


def write_startup(name, exe, script, *extra):
    os.makedirs(startup_dir(), exist_ok=True)
    path = os.path.join(startup_dir(), "goalkit-%s.cmd" % name)
    line = ('@echo off\r\nstart "" "%s" "%s"%s\r\n'
            % (exe, script, "".join(' ' + a for a in extra)))
    try:
        data = line.encode("ascii")
    except UnicodeEncodeError:
        # 路径含中文时 ascii 会炸；退回系统代码页，至少让 cmd 能读
        data = line.encode("mbcs", "replace")
    with open(path, "wb") as f:
        f.write(data)
    return path


def remove_startup(name):
    path = os.path.join(startup_dir(), "goalkit-%s.cmd" % name)
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def startup_exists(name):
    return os.path.isfile(os.path.join(startup_dir(), "goalkit-%s.cmd" % name))


def spawn(script, *args):
    """无窗口、独立于当前控制台地拉起。"""
    return subprocess.Popen([pythonw(), script] + list(args),
                            creationflags=0x08000000 | 0x00000200, close_fds=True,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
