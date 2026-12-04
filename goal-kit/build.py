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
# docs/ 是本地开发记录（审查/修复报告），不随分发包发布
EXCLUDE_DIRS = {"__pycache__", ".goal-state", ".pytest_cache", ".git", "dist", "docs"}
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


def sync_plugin():
    """把 hooks/ 的代码镜像到 plugin/hooks/，避免分发包里是旧代码。

    只覆盖同名文件；plugin/hooks/hooks.json 是插件专有的，不动。
    """
    src = os.path.join(HERE, "hooks")
    dst = os.path.join(HERE, "plugin", "hooks")
    os.makedirs(dst, exist_ok=True)
    n = 0
    for name in sorted(os.listdir(src)):
        if not (name.endswith(".py") or name.endswith(".js")):
            continue
        a, b = os.path.join(src, name), os.path.join(dst, name)
        data = open(a, "rb").read()
        if os.path.isfile(b) and open(b, "rb").read() == data:
            continue
        with open(b, "wb") as f:
            f.write(data)
        n += 1
    for rel in ("commands/goal.md", "skills/goal/SKILL.md"):
        a, b = os.path.join(HERE, rel), os.path.join(HERE, "plugin", rel)
        os.makedirs(os.path.dirname(b), exist_ok=True)
        data = open(a, "rb").read()
        if not (os.path.isfile(b) and open(b, "rb").read() == data):
            with open(b, "wb") as f:
                f.write(data)
            n += 1
    print("plugin  : 同步 %d 个文件" % n)
    return n


def main():
    out = os.path.join(os.path.dirname(HERE), "goal-kit.zip")
    if "--out" in sys.argv:
        i = sys.argv.index("--out")
        if i + 1 < len(sys.argv):
            out = sys.argv[i + 1]
    sync_plugin()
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
