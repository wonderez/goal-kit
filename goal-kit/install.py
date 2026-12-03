# -*- coding: utf-8 -*-
"""把 /goal 工具包装进 WorkBuddy（斜杠命令 + 技能 + Stop 钩子）。

用法：
  python3 install.py --scope project --dry-run
  python3 install.py --scope project
  python3 install.py --scope user
  python3 install.py --uninstall --scope project

默认路径（WorkBuddy 桌面端）：
  project -> <dir>/.workbuddy/
  user    -> ~/.workbuddy/
CodeBuddy CLI 用旧默认 .codebuddy 时，显式传 --root <dir>/.codebuddy。
"""

import argparse
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MARK_BEGIN = "# >>> goalkit >>>"
MARK_END = "# <<< goalkit <<<"
ORIGIN_FILE = ".goalkit-origin"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks"))
from gk_manifest import PAYLOAD


def pick_python():
    for exe in ("python3", "python"):
        if shutil.which(exe):
            return exe
    return "python"


def default_root(scope, workdir):
    # WorkBuddy 桌面端：项目级与用户级都叫 .workbuddy（项目里的 .workbuddy/memory 可佐证）
    if scope == "user":
        return os.path.join(os.path.expanduser("~"), ".workbuddy")
    return os.path.join(workdir, ".workbuddy")


def load_json(path):
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as exc:
            print("! 现有 settings.json 无法解析：%s" % exc)
            print("  已中止，避免覆盖你的配置。请先手工修好或备份。")
            sys.exit(2)
    return {}


def hook_command(python_exe, script):
    return '"%s" "%s"' % (python_exe, script.replace("\\", "/"))


HOOK_TIMEOUT = 60      # 必须大于 goal_gate.HOOK_BUDGET（20 s），留解释器与 IO 余量


def add_hook(settings, command, timeout=HOOK_TIMEOUT):
    """注册 Stop 钩子。已存在则原地更新命令与 timeout——换解释器后不留第二条（否则一轮跑两遍）。"""
    hooks = settings.setdefault("hooks", {})
    stop = hooks.setdefault("Stop", [])
    for entry in stop:
        for item in entry.get("hooks", []):
            if "goal_gate.py" not in item.get("command", ""):
                continue
            changed = False
            if item.get("command") != command:
                item["command"] = command
                changed = True
            if item.get("timeout") != timeout:
                item["timeout"] = timeout
                changed = True
            return "updated" if changed else "same"
    stop.append({"hooks": [{"type": "command", "command": command, "timeout": timeout}]})
    return "added"


def remove_hook(settings):
    removed = 0
    stop = (settings.get("hooks") or {}).get("Stop") or []
    keep = []
    for entry in stop:
        kept = [h for h in entry.get("hooks", []) if "goal_gate.py" not in h.get("command", "")]
        removed += len(entry.get("hooks", [])) - len(kept)
        if kept:
            entry = dict(entry, hooks=kept)
            keep.append(entry)
    if settings.get("hooks") is not None:
        settings["hooks"]["Stop"] = keep
    return removed


def prune_settings(settings):
    """删完条目后，把空的 Stop 数组和空的 hooks 对象一并清掉。"""
    hooks = settings.get("hooks")
    if isinstance(hooks, dict):
        if isinstance(hooks.get("Stop"), list) and not hooks["Stop"]:
            hooks.pop("Stop")
        if not hooks:
            settings.pop("hooks")


def add_bashrc(root):
    """把 <root>/bin 写进 ~/.bashrc（幂等）：装完 `goalkit status` 直接可用。

    只写一个标记块；卸载时由 strip_bashrc() 精确移除，不碰其它行。
    """
    rc_path = os.path.join(os.path.expanduser("~"), ".bashrc")
    p = os.path.join(root, "bin").replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    bash_path = "/%s/%s" % (m.group(1).lower(), m.group(2)) if m else p
    block = "%s\nexport PATH=\"%s:$PATH\"\n%s\n" % (MARK_BEGIN, bash_path, MARK_END)
    old = ""
    if os.path.isfile(rc_path):
        try:
            old = open(rc_path, encoding="utf-8").read()
        except OSError:
            return "fail"
    if MARK_BEGIN in old:
        return "exists"
    if old and not os.path.isfile(rc_path + ".goalkit.bak"):
        try:
            with open(rc_path + ".goalkit.bak", "w", encoding="utf-8", newline="\n") as f:
                f.write(old)
        except OSError:
            pass
    try:
        with open(rc_path, "a", encoding="utf-8", newline="\n") as f:
            if old and not old.endswith("\n"):
                f.write("\n")
            f.write(("\n" if old else "") + block)
        return "added"
    except OSError:
        return "fail"


def strip_bashrc():
    """移除 ~/.bashrc 里 goalkit 的 PATH 块，避免卸载后留下悬空路径。"""
    rc_path = os.path.join(os.path.expanduser("~"), ".bashrc")
    if not os.path.isfile(rc_path):
        return False
    try:
        text = open(rc_path, encoding="utf-8").read()
    except OSError:
        return False
    if MARK_BEGIN not in text:
        return False
    cleaned = re.sub(re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END) + r"\n?", "",
                     text, flags=re.S)
    try:
        with open(rc_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(cleaned)
        return True
    except OSError:
        return False


def prune_dirs(root):
    """清掉安装时创建、现在已空的目录（含 __pycache__）。"""
    cache = os.path.join(root, "hooks", "__pycache__")
    if os.path.isdir(cache):
        shutil.rmtree(cache, ignore_errors=True)
    removed = []
    for rel in ("bin", "hooks", "commands", "skills/goal", "skills"):
        path = os.path.join(root, rel)
        if os.path.isdir(path):
            try:
                os.rmdir(path)
                removed.append(rel)
            except OSError:
                pass
    return removed


def backup_settings(settings_path):
    """写 settings 前留一份带时间戳的备份——用户配置不可重建。"""
    if not os.path.isfile(settings_path):
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dst = "%s.bak-%s" % (settings_path, stamp)
    try:
        shutil.copyfile(settings_path, dst)
        return dst
    except OSError:
        return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=["project", "user"], default="project",
                    help="project=只装到某个项目（目录由 --dir 决定）；user=所有项目（~/.workbuddy）")
    ap.add_argument("--dir", default=os.getcwd(),
                    help="项目目录，scope=project 时生效（默认当前目录）")
    ap.add_argument("--root", default=None,
                    help="直接指定配置根目录，覆盖 --scope / --dir 的推导结果")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--purge", action="store_true", help="卸载时连 .goal-state/ 一起删")
    ap.add_argument("--purge-goal", action="store_true",
                    help="卸载时连 GOAL.md / GOALS/ 一起删（你的数据，不可恢复）")
    ap.add_argument("--no-path", action="store_true",
                    help="用户级安装时不要往 ~/.bashrc 写 PATH 配置块")
    args = ap.parse_args()

    root = os.path.abspath(args.root) if args.root else default_root(args.scope, args.dir)
    settings_path = os.path.join(root, "settings.json")
    settings = load_json(settings_path)

    if args.uninstall:
        removed = remove_hook(settings)
        prune_settings(settings)
        print("配置根目录：%s" % root)
        print("移除 Stop 钩子：%d 条" % removed)
        for src, rel in PAYLOAD:
            target = os.path.join(root, rel)
            if os.path.isfile(target):
                print("删除 %s" % target)
                if not args.dry_run:
                    os.remove(target)
        origin = os.path.join(root, ORIGIN_FILE)
        if os.path.isfile(origin):
            print("删除 %s" % origin)
            if not args.dry_run:
                os.remove(origin)
        if args.dry_run:
            print("\n[dry-run] 未写入、未删除任何文件。")
            return

        if removed or os.path.isfile(settings_path):
            os.makedirs(root, exist_ok=True)
            backup_settings(settings_path)
            with open(settings_path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(settings, f, ensure_ascii=False, indent=2)
                f.write("\n")
        pruned = prune_dirs(root)
        if pruned:
            print("清理空目录：%s" % "、".join(pruned))
        if strip_bashrc():
            print("已从 ~/.bashrc 移除 PATH 配置块（重开终端生效）")

        if args.purge or args.purge_goal:
            state_dir = os.path.join(args.dir, ".goal-state")
            if os.path.isdir(state_dir):
                shutil.rmtree(state_dir, ignore_errors=True)
                print("已删除状态目录：%s" % state_dir)
        if args.purge_goal:
            goal = os.path.join(args.dir, "GOAL.md")
            goals = os.path.join(args.dir, "GOALS")
            if os.path.isfile(goal):
                os.remove(goal)
                print("已删除账本：%s" % goal)
            if os.path.isdir(goals):
                shutil.rmtree(goals, ignore_errors=True)
                print("已删除多目标目录：%s" % goals)
        else:
            print("GOAL.md 与 .goal-state/ 保留（要一起删：--purge --purge-goal）")
        print("完成。settings.json 里已无 goalkit 条目。")
        return

    python_exe = pick_python()
    script_path = os.path.join(root, "hooks", "goal_gate.py")
    command = hook_command(python_exe, script_path)

    print("配置根目录：%s" % root)
    print("解释器：%s" % python_exe)
    for src, rel in PAYLOAD:
        print("复制 %s -> %s" % (src, os.path.join(root, rel)))
    added = add_hook(settings, command)
    print("hooks.Stop：%s" % {"added": "新增 1 条", "updated": "已存在，更新命令/超时",
                             "same": "已存在，跳过"}[added])
    print("settings：%s" % settings_path)

    if args.dry_run:
        print("\n[dry-run] 未写入任何文件。去掉 --dry-run 执行。")
        return

    for src, rel in PAYLOAD:
        src_path = os.path.join(HERE, src)
        dst_path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        shutil.copyfile(src_path, dst_path)
        if rel.startswith("bin/") and not dst_path.endswith(".cmd"):
            try:
                os.chmod(dst_path, 0o755)
            except OSError:
                pass

    os.makedirs(root, exist_ok=True)
    with open(settings_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
        f.write("\n")
    with open(os.path.join(root, ORIGIN_FILE), "w", encoding="utf-8", newline="\n") as f:
        f.write(HERE + "\n")

    if args.scope == "user" and not args.no_path:
        state = add_bashrc(root)
        print("bash PATH：%s（%s）"
              % ({"added": "已写入 ~/.bashrc", "exists": "已存在，跳过",
                  "fail": "写入失败，手工加 %s/bin" % root}[state], "~/.bashrc"))

    print("\n安装完成。下一步：")
    bin_dir = os.path.join(root, "bin")
    print("0. 命令入口：%s（把该目录加进 PATH 后可直接 goalkit status）"
          % bin_dir.replace("\\", "/"))
    print("   临时用：%s status" % os.path.join(bin_dir, "goalkit.cmd").replace("\\", "/"))
    print("   验证：goalkit doctor --live（没加 PATH 就用上面那条全路径）")
    print("1. 打开一个任务，输入 /goal <一句话目标>，生成 GOAL.md")
    print("2. 正常干活；到该停的时候，钩子会按 max_rounds 把你拉回来")
    print("3. 想收工时：把验收项全勾上，或把 frontmatter 的 status 改成 paused")
    print("4. 干跑诊断：python goal_gate.py --check --goal <GOAL.md 路径>")
    print("5. 插件形态（/<插件名>:goal）：见 plugin/README.md")


if __name__ == "__main__":
    main()
