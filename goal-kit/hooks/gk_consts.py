# -*- coding: utf-8 -*-
"""全局常量：端口、轮询、缓存时长。改动只在这里。"""

import os

CDP_PORT = 9222                # WorkBuddy 调试端口（WorkDaddy 启动器会带）
INJECT_INTERVAL_S = 2.0        # 注入器轮询
PANEL_POLL_S = 3               # 底部窄条默认轮询（可被配置覆盖）
POINTER_TTL_S = 600            # 钩子写的 cwd 指针有效期
MEMORY_S = 15                  # 窗口内记住上次目录的宽限
SESSIONS_TTL_S = 30            # 会话索引刷新间隔
FIND_TTL_S = 300               # 目录名 → 路径 的命中缓存
FIND_MISS_S = 30               # 没找到时的负缓存
LOG_MAX_BYTES = 1000000       # 日志轮转阈值
LOG_KEEP = 3                   # 日志保留份数
ERR_MAX_BYTES = 1000000        # 守护子进程 stderr 轮转阈值
WAIT_LOG_S = 300               # 注入器掉线日志的最小间隔（避免每 7 s 一行）


def home():
    """运行时根目录。测试设 GOALKIT_HOME 指到临时目录，避免污染生产指针/日志/锁。"""
    return os.environ.get("GOALKIT_HOME") or os.path.join(os.path.expanduser("~"), ".workbuddy")
