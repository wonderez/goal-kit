# -*- coding: utf-8 -*-
"""pytest 侧的最小适配。

1. selftest 里的场景大量 `subprocess.run(capture_output=True)`。pytest 默认捕获会替换
   `sys.stdin` 为不可用的伪对象，Windows 上子进程复制该句柄会报 WinError 6。
   这里每个用例前把 stdin 指向 devnull，句柄有效、行为不变。
2. 场景之间共享 `selftest.FAILED`，串行执行即可；不引入并行。
"""

import os
import sys

import pytest


@pytest.fixture(autouse=True)
def _valid_stdin(monkeypatch):
    devnull = open(os.devnull, "r")
    monkeypatch.setattr(sys, "stdin", devnull)
    try:
        yield
    finally:
        devnull.close()
