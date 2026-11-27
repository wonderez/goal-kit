# -*- coding: utf-8 -*-
"""打包：把 goal-kit/ 打成可分发的 zip（排除缓存、状态、备份）。

用法：
  python build.py            # 写到 ../goal-kit.zip
  python build.py --out X.zip

版本号只从 pyproject.toml 读一处，避免 README / plugin.json 各写一遍。
"""

import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
EXCLUDE_DIRS = {"__pycache__", ".goal-state", ".pytest_cache", ".git", "dist"}
EXCLUDE_EXT = (".pyc", ".pyo", ".bak", ".tmp")
EXCLUDE_NAMES = {"goal-kit.zip", ".DS_Store"}


def version():
    """版本唯一来源：hooks/gk_version.py；缺失时退回 pyproject。"""
    try:
        sys.path.insert(0, os.path.join(HERE, "hooks"))
        from gk_version import __version__
        return __version__
    except Exception:
        pass
    try:
        with open(os.path.join(HERE, "pyproject.toml"), encoding="utf-8") as f:
            m = re.search(r'^version\s*=\s*"([^"]+)"', f.read(), re.M)
        return m.group(1) if m else "0.0.0"
    except OSError:
        return "0.0.0"


def collect(root):
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
        for name in sorted(files):
            if name in EXCLUDE_NAMES or name.endswith(EXCLUDE_EXT):
                continue
            path = os.path.join(folder, name)
            yield path, os.path.relpath(path, os.path.dirname(root))


def main():
    out = os.path.join(os.path.dirname(HERE), "goal-kit.zip")
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        if i + 1 < len(sys.argv):
            out = sys.argv[i + 1]
    ver = version()
    files = list(collect(HERE))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for path, rel in files:
            z.write(path, rel)
        z.writestr("goal-kit/VERSION", ver + "\n")
    size = os.path.getsize(out) / 1024.0
    print("版本    : %s" % ver)
    print("文件    : %d（+ VERSION）" % len(files))
    print("输出    : %s（%.0f KB）" % (out, size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
