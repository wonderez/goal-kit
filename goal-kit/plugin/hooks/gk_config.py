# -*- coding: utf-8 -*-
"""面板 / 注入器共享配置：v2 分节、校验迁移、原子写、按 mtime 缓存。

文件：~/.workbuddy/goalkit-panel.json
{
  "version": 2,
  "roots": ["D:/作品"],
  "panel": {"taskbar": true, "autohide": false, "poll": 3, "ui": {}},
  "inject": {"enabled": true}
}
"""

import copy
import json
import os
import re
from gk_log import swallow

DEFAULTS = {
    "version": 2,
    "roots": [],
    "panel": {"taskbar": True, "autohide": False, "poll": 3, "ui": {}},
    "inject": {"enabled": True},
}
_CACHE = {"key": None, "cfg": None}


def config_path():
    return os.path.join(os.path.expanduser("~"), ".workbuddy", "goalkit-panel.json")


def _norm(cfg):
    """迁移 v1 扁平配置 + 校验，永不抛错。"""
    out = {"version": 2, "roots": [], "panel": dict(DEFAULTS["panel"]),
           "inject": dict(DEFAULTS["inject"])}
    if not isinstance(cfg, dict):
        return out
    roots = cfg.get("roots")
    if isinstance(roots, list):
        out["roots"] = [r for r in roots if isinstance(r, str) and r.strip()]
    panel = cfg.get("panel") if isinstance(cfg.get("panel"), dict) else cfg  # v1 平铺
    for k in ("taskbar", "autohide"):
        if k in panel:
            out["panel"][k] = bool(panel[k])
    try:
        poll = int(re.sub(r"\D", "", str(panel.get("poll", 3))) or 3)
    except Exception:
        poll = 3
    out["panel"]["poll"] = max(2, min(30, poll))
    if isinstance(panel.get("ui"), dict):
        ui = {}
        for k in ("x", "y"):
            try:
                ui[k] = int(panel["ui"][k])
            except Exception as _e:
                swallow("gk_config:55", _e)
        out["panel"]["ui"] = ui
    inj = cfg.get("inject") if isinstance(cfg.get("inject"), dict) else {}
    if "enabled" in inj:
        out["inject"]["enabled"] = bool(inj["enabled"])
    return out


def load_config():
    """按 (mtime, size) 缓存；返回深拷贝，调用方改了不会污染缓存。"""
    path = config_path()
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return _norm({})
    if _CACHE["key"] == key and _CACHE["cfg"] is not None:
        return copy.deepcopy(_CACHE["cfg"])
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    cfg = _norm(raw)
    _CACHE.update({"key": key, "cfg": cfg})
    return copy.deepcopy(cfg)


def save_config(data):
    """原子写：临时文件 + os.replace，避免读到半截 JSON。"""
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cfg = _norm(data)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    _CACHE.update({"key": None, "cfg": None})
    return path
