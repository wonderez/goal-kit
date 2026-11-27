# -*- coding: utf-8 -*-
"""任务栏进度与窗口置顶（Win32，仅 Windows）。"""

import ctypes
import os
import sys
from ctypes import wintypes
from gk_log import swallow

if os.name == "nt":
    _u = ctypes.windll.user32
else:
    _u = None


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
        except Exception as _e:
            swallow("gk_taskbar:86", _e)

    def clear(self, hwnd):
        if self.ok and hwnd:
            try:
                self._SetState(self.ptr, hwnd, 0)
            except Exception as _e:
                swallow("gk_taskbar:93", _e)


def _assert_topmost(root):
    """重新声明 HWND_TOPMOST：别的置顶窗口不会把窄条压下去。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        hwnd = int(root.winfo_id())
        # SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
        ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception as _e:
        swallow("gk_taskbar:106", _e)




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

