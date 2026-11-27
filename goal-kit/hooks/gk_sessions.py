# -*- coding: utf-8 -*-
"""会话 → 工作目录解析（只读本机元数据，不碰对话内容）。

WorkBuddy 把每个会话写在 `~/.workbuddy/projects/<slug>/<id>.jsonl`，
记录里同时带 `aiTitle`（侧栏标题）与 `cwd`（当时的真实目录）。
这里只解析这两个键，不读、不记录对话内容。

性能：首次全量扫描会逐文件读取，1032 个会话曾实测 23.7 s；
现在做了三件事——行级预筛（不含关键字不 json 解析）、只读头部 32 KB + 尾部 64 KB、
把结果按 mtime 落盘缓存到 ~/.workbuddy/goalkit-sessions.json，之后只解析变化的文件。

公开接口：
  resolve(title, project="") -> (cwd, source)   source: session / miss
  index_size() -> int
  refresh() -> None
"""

import json
import os
import time

import gk_consts
from gk_log import swallow

HEAD_BYTES = 32768
TAIL_BYTES = 65536
KEYS = ('"aiTitle"', '"cwd"')
_CACHE = {"at": 0.0, "files": {}, "index": {}}


def _projects_dir():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")


def _disk_cache():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-sessions.json")


def _read_chunk(path, limit, tail):
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if tail and size > limit:
                f.seek(size - limit)
                f.readline()          # 丢掉半行
                data = f.read()
            elif tail:
                data = f.read()
            else:
                data = f.read(limit)
        return data.decode("utf-8", errors="ignore").splitlines()
    except Exception:
        return []


def _parse_file(path):
    """标题通常在文件开头，cwd 以最后一次写入为准。"""
    title = cwd = None
    for line in _read_chunk(path, HEAD_BYTES, tail=False):
        if '"aiTitle"' not in line and '"cwd"' not in line:
            continue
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
    for line in reversed(_read_chunk(path, TAIL_BYTES, tail=True)):
        if '"cwd"' not in line and '"aiTitle"' not in line:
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


def _load_disk():
    try:
        with open(_disk_cache(), encoding="utf-8") as f:
            raw = json.load(f)
        for p, (mt, title, cwd) in raw.items():
            _CACHE["files"][p] = (float(mt), (title, cwd))
    except Exception as _e:
        swallow("gk_sessions:95", _e)


def _save_disk():
    try:
        os.makedirs(os.path.dirname(_disk_cache()), exist_ok=True)
        tmp = _disk_cache() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({p: [mt, t, c] for p, (mt, (t, c)) in _CACHE["files"].items()
                       if _CACHE["files"][p][1]}, f, ensure_ascii=False)
        os.replace(tmp, _disk_cache())
    except Exception as _e:
        swallow("gk_sessions:107", _e)


def _scan(force=False):
    """TTL 内直接返回上次索引；否则按 mtime 增量解析变化过的文件。"""
    now = time.time()
    if not force and now - _CACHE["at"] < gk_consts.SESSIONS_TTL_S:
        return _CACHE["index"]
    if not _CACHE["files"]:
        _load_disk()
    base = _projects_dir()
    seen = set()
    changed = False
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
                if cached and abs(cached[0] - mt) < 1e-6 and cached[1]:
                    continue
                _CACHE["files"][p] = (mt, _parse_file(p))
                changed = True
    for p in list(_CACHE["files"]):
        if p not in seen:
            _CACHE["files"].pop(p, None)
            changed = True
    index = {}
    for p, (mt, parsed) in _CACHE["files"].items():
        if parsed:
            title, cwd = parsed
            index.setdefault(title, []).append((cwd, mt))
    _CACHE["index"] = index
    _CACHE["at"] = now
    if changed:
        _save_disk()
    return index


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
    rows.sort(key=lambda x: x[1], reverse=True)
    return rows[0][0], "session"


def index_size():
    return sum(len(v) for v in _scan().values())


def refresh():
    _scan(force=True)
