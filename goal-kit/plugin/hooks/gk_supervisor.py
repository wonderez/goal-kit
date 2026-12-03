# -*- coding: utf-8 -*-
"""守护进程：让注入器掉线后自动回来。

  goalkit supervise --install     # 写开机自启（单个入口）并立即拉起
  goalkit supervise --uninstall   # 停掉守护及子进程、删自启
  goalkit supervise --status      # 看状态
  goalkit supervise               # 前台跑

单实例：文件锁（进程退出自动释放）。
子进程 stdout/stderr 写到 ~/.workbuddy/goalkit-<name>.err，按大小轮转。
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gk_consts
import gk_lifecycle as lc
from gk_log import log_error, swallow

HERE = os.path.dirname(os.path.abspath(__file__))


def _script():
    """自启应指向已安装副本（纯 ASCII 路径），仓库路径含中文时 .cmd 会写坏。"""
    deployed = os.path.join(lc.HOME, "hooks", "gk_supervisor.py")
    return deployed if os.path.isfile(deployed) else os.path.join(HERE, "gk_supervisor.py")
TARGETS = [
    ("inject", "gk_inject.py", ["--daemon"]),
]
EXIT_ALREADY = 17      # 注入器撞锁时的退出码，见 gk_inject.EXIT_ALREADY
MAX_BACKOFF = 60       # 连续崩溃/撞锁的最大退避秒数
_LOCK = {"f": None}
_ERR = {}


def _child(name):
    for n, script, args in TARGETS:
        if n == name:
            return [os.path.join(HERE, script)] + args
    raise KeyError(name)


def _err_path(name):
    return os.path.join(lc.HOME, "goalkit-%s.err" % name)


def _err_handle(name):
    """复用句柄；超过阈值就轮转一次。"""
    path = _err_path(name)
    try:
        if os.path.isfile(path) and os.path.getsize(path) > gk_consts.ERR_MAX_BYTES:
            os.replace(path, path + ".1")
    except OSError:
        pass
    f = _ERR.get(name)
    if f is None or f.closed:
        f = open(path, "a", encoding="utf-8")
        _ERR[name] = f
    return f


def _lock():
    if os.name != "nt":
        return True
    try:
        import msvcrt
        f = open(lc.pid_path("supervisor") + ".lock", "a+")
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        _LOCK["f"] = f
        return True
    except Exception:
        return False


def run():
    lc.write_pid("supervisor", "gk_supervisor.py")
    log_error("supervisor: start pid=%d" % os.getpid())
    procs = {}
    fails = {}
    try:
        while True:
            for name, _script, _args in TARGETS:
                p = procs.get(name)
                if p is not None and p.poll() is None:
                    fails[name] = 0
                    continue
                if p is not None:
                    code = p.returncode
                    if code == EXIT_ALREADY:
                        # 另一个实例正持锁（多半是上个守护被杀后遗留的孤儿）：
                        # 这不是崩溃，5 s 一次重拉只会刷日志、白耗 CPU
                        log_error("supervisor: %s 已在运行（另一实例持锁），%d s 后再看"
                                  % (name, MAX_BACKOFF))
                        procs[name] = None
                        time.sleep(MAX_BACKOFF)
                        continue
                    fails[name] = fails.get(name, 0) + 1
                    delay = min(MAX_BACKOFF, 5 * 2 ** min(fails[name] - 1, 4))
                    log_error("supervisor: %s exited code=%s（连续 %d 次），%d s 后重启"
                              % (name, code, fails[name], delay))
                    if fails[name] >= 3:
                        log_error("supervisor: %s 连续秒退，疑似双开或依赖缺失；看 %s"
                                  % (name, _err_path(name)))
                    time.sleep(delay)
                try:
                    err = _err_handle(name)
                    procs[name] = _spawn(_child(name), err)
                    log_error("supervisor: %s -> pid=%d" % (name, procs[name].pid))
                except Exception as exc:
                    swallow("supervisor.spawn", exc)
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs.values():
            if p.poll() is None:
                try:
                    p.terminate()
                except Exception as _e:
                    swallow("gk_supervisor:103", _e)
        try:
            os.remove(lc.pid_path("supervisor"))
        except OSError:
            pass
        log_error("supervisor: stop")


def _spawn(args, err):
    import subprocess
    return subprocess.Popen([lc.pythonw()] + args, creationflags=0x08000000,
                            stdout=err, stderr=err, close_fds=True)


def status():
    pid = lc.read_pid("supervisor")
    print("守护     ：%s" % ("运行中（pid %d）" % pid if pid else "未运行"))


def install():
    if lc.read_pid("supervisor") is None:
        lc.write_startup("supervisor", lc.pythonw(), _script())
        lc.spawn(_script())
        print("已安装守护自启：%s" % os.path.join(lc.startup_dir(), "goalkit-supervisor.cmd"))
    else:
        print("守护已在运行（pid %d），不重复拉起" % lc.read_pid("supervisor"))
    for old in ("panel", "inject"):
        lc.remove_startup(old)
    print("已接管注入器（旧自启项已移除；底部窄条不再默认启动）")
    return 0


def uninstall():
    killed = lc.stop("supervisor", tree=True)
    print("已结束守护及其子进程" if killed else "守护未在运行")
    for old in ("supervisor", "inject", "panel"):
        lc.remove_startup(old)
    print("已删除自启")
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
        status()
        return 0
    if not _lock():
        print("已有一个守护在跑")
        return 0
    run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
