# -*- coding: utf-8 -*-
"""会话 → 工作目录解析（只读本机元数据，不碰对话内容）。

WorkBuddy 把每个会话写在 `~/.workbuddy/projects/<slug>/<id>.jsonl`，
记录里同时带 `aiTitle`（侧栏标题）与 `cwd`（当时的真实目录）。
这里只解析这两个键，索引 30 秒一刷、按 mtime 增量，供注入器在
"没有配置监视目录"时也能定位当前项目。

公开接口：
  resolve(title, project="") -> (cwd, source)   source: session / miss
  index_size() -> int
"""

import json
import os
import time

TAIL_BYTES = 65536
TTL = 30.0
_CACHE = {"at": 0.0, "files": {}}


def _projects_dir():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")


def _tail_lines(path, limit=TAIL_BYTES):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > limit:
                f.seek(size - limit)
                f.readline()          # 丢掉半行
            data = f.read()
        return data.decode("utf-8", errors="ignore").splitlines()
    except Exception:
        return []


def _head_lines(path, limit=32768):
    try:
        with open(path, "rb") as f:
            data = f.read(limit)
        return data.decode("utf-8", errors="ignore").splitlines()
    except Exception:
        return []


def _parse_file(path):
    """标题通常在文件开头，cwd 以最后一次写入为准。"""
    title = cwd = None
    head = _head_lines(path)
    for line in head:
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if title is None and isinstance(obj.get("aiTitle"), str):
            title = obj["aiTitle"]
        if cwd is None and isinstance(obj.get("cwd"), str):
            cwd = obj["cwd"]
        if title and cwd:
            break
    for line in reversed(_tail_lines(path)):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj.get("cwd"), str):
            cwd = obj["cwd"]
            break
        if not title and isinstance(obj.get("aiTitle"), str):
            title = obj["aiTitle"]
    if title and cwd:
        return title.strip(), os.path.normpath(cwd)
    return None


def _scan(force=False):
    """按 mtime 增量；返回 title -> [(cwd, mtime)]。"""
    now = time.time()
    if force or now - _CACHE["at"] >= TTL:
        base = _projects_dir()
        seen = set()
        if os.path.isdir(base):
            for slug in os.listdir(base):
                d = os.path.join(base, slug)
                if not os.path.isdir(d):
                    continue
                try:
                    names = os.listdir(d)
                except OSError:
                    continue
                for fn in names:
                    if not fn.endswith(".jsonl"):
                        continue
                    p = os.path.join(d, fn)
                    try:
                        mt = os.path.getmtime(p)
                    except OSError:
                        continue
                    seen.add(p)
                    cached = _CACHE["files"].get(p)
                    if cached and cached[0] == mt:
                        continue
                    _CACHE["files"][p] = (mt, _parse_file(p))
        for p in list(_CACHE["files"]):
            if p not in seen:
                _CACHE["files"].pop(p, None)
        _CACHE["at"] = now
    index = {}
    for p, (mt, parsed) in _CACHE["files"].items():
        if parsed:
            title, cwd = parsed
            index.setdefault(title, []).append((cwd, mt))
    return index


def latest(within=600):
    """最近活跃会话的 cwd（jsonl mtime 最新且在时间窗内）。"""
    _scan()
    best = None
    now = time.time()
    for _p, (mt, parsed) in _CACHE["files"].items():
        if not parsed or now - mt > within:
            continue
        if best is None or mt > best[0]:
            best = (mt, parsed[1])
    return best[1] if best else None


def resolve(title, project=""):
    """标题（+项目名）→ (绝对目录, 来源)。来源只有 session / miss。"""
    title = (title or "").strip()
    if not title:
        return None, "miss"
    rows = _scan().get(title) or []
    rows = [(c, m) for c, m in rows if os.path.isdir(c)]
    if not rows:
        return None, "miss"
    if project:
        key = project.strip().lower()
        hit = [c for c, _m in rows if os.path.basename(c).lower() == key]
        if hit:
            return hit[0], "session"
    # 同名会话属于不同目录：取最近写入的，但在日志里保留歧义信息
    rows.sort(key=lambda x: x[1], reverse=True)
    return rows[0][0], "session"


def ambiguous(title):
    rows = _scan().get((title or "").strip()) or []
    return len({os.path.normcase(c) for c, _m in rows}) > 1


def index_size():
    return sum(len(v) for v in _scan().values())


def refresh():
    _scan(force=True)
