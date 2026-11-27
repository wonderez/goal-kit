# -*- coding: utf-8 -*-
"""日志：追加写 + 按大小轮转 + 一次性去重。所有常驻组件共用一个文件。"""

import os
import time

import gk_consts

PATH = os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-panel.log")
_ONCE = {}


def _rotate(path):
    try:
        if os.path.getsize(path) <= gk_consts.LOG_MAX_BYTES:
            return
        for i in range(gk_consts.LOG_KEEP - 1, 0, -1):
            src = path if i == 1 else "%s.%d" % (path, i)
            dst = "%s.%d" % (path, i + 1)
            if os.path.isfile(src):
                os.replace(src, dst)
    except Exception:
        pass


def log_error(text):
    try:
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        _rotate(PATH)
        with open(PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%m-%d %H:%M:%S"), text))
    except Exception:
        pass


def log_once(key, text, ttl=3600):
    """同样的异常一小时只记一次，避免刷屏。"""
    now = time.time()
    if now - _ONCE.get(key, 0) < ttl:
        return
    _ONCE[key] = now
    log_error(text)


def swallow(where, exc=None):
    """吞异常时留痕：`except Exception as e: swallow("tag", e)`。"""
    log_once("swallow:" + where, "swallow %s: %s" % (where, exc or ""))
