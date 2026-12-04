# -*- coding: utf-8 -*-
"""goalkit：把常用动作收成子命令的薄入口。

  goalkit status | check | run | doctor | live | install | uninstall | sync | help

只做参数翻译，不复制判定逻辑——真正的实现仍在 goal_gate.py。
"""

import hashlib
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from gk_manifest import PAYLOAD
ORIGIN_FILE = ".goalkit-origin"

USAGE = """goalkit <command>

  status      一屏看清进度（只读）
  check       干跑：会怎么判（不写盘）
  run         跑「## 验收命令」并记录结果
  trust       授权本账本的 verify / 验收命令（改命令后需重跑）
  resume      把 paused / 过期自动暂停的账本拉回 active
  doctor      体检：注册 / 解释器 / 触发记录
  live        doctor + 实时对账
  install     透传给 install.py（可带 --scope / --dir / --dry-run）
  uninstall   卸载钩子与文件
  sync        源文件 → 安装位置（按哈希只拷贝有变化的）
  archive     合并多段「## 验收项」，历史压成归档行（改前自动备份）
  panel       目标追踪：底部置顶窄条 + 任务栏进度（--dock / --taskbar / --once）
  inject      把目标进度注入输入框工具栏（CDP，需调试端口 9222）
  setup       一键：装钩子 + 写面板/注入器自启（--watch 指定项目根）
  teardown    一键：停面板/注入器 + 删自启（钩子另用 uninstall）
  supervise   守护：掉线自动重启（--install / --uninstall / --status）
  path        打印 bin 目录；`path --install` 写进 ~/.bashrc，`--uninstall` 撤销
  help        这份说明

示例
  goalkit status
  goalkit run
  goalkit resume
  goalkit doctor live
  goalkit sync              # 改完源文件后同步到安装位置
  goalkit path --install
"""

FLAGS = {"status": ["--status"], "check": ["--check"], "run": ["--check", "--run"]}
MARK_BEGIN = "# >>> goalkit >>>"
MARK_END = "# <<< goalkit <<<"


def to_bash_path(path):
    """C:\\Users\\a → /c/Users/a，Windows 下写 .bashrc 用。"""
    p = path.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return "/%s/%s" % (m.group(1).lower(), m.group(2)) if m else p


def path_cmd(rest):
    bin_path = os.path.join(ROOT, "bin")
    print("bin 目录  : %s" % bin_path)
    print("bash 用法 : %s" % to_bash_path(bin_path))
    print("Windows   : %s" % os.path.join(bin_path, "goalkit.cmd"))

    if "--install" not in rest and "--uninstall" not in rest:
        print("\n临时生效（当前终端）：")
        print('  export PATH="%s:$PATH"' % to_bash_path(bin_path))
        print("永久生效（写进 ~/.bashrc）：")
        print("  goalkit path --install")
        print("撤销：goalkit path --uninstall")
        return 0

    rc_path = os.path.join(os.path.expanduser("~"), ".bashrc")
    line = 'export PATH="%s:$PATH"' % to_bash_path(bin_path)
    block = "%s\n%s\n%s\n" % (MARK_BEGIN, line, MARK_END)
    try:
        old = open(rc_path, encoding="utf-8").read() if os.path.isfile(rc_path) else ""
    except OSError as exc:
        print("! 读不到 %s：%s" % (rc_path, exc))
        return 1

    if "--uninstall" in rest:
        if MARK_BEGIN not in old:
            print("\n%s 里没有 goalkit 配置块，无需清理。" % rc_path)
            return 0
        cleaned = re.sub(re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END) + r"\n?",
                         "", old, flags=re.S)
        try:
            with open(rc_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(cleaned)
        except OSError as exc:
            print("! 写入失败：%s" % exc)
            return 1
        print("\n已移除配置块：%s" % rc_path)
        print("执行 `source ~/.bashrc` 后生效。")
        return 0

    if MARK_BEGIN in old:
        print("\n已存在 goalkit 配置块，未重复写入：%s" % rc_path)
        return 0
    if old and not os.path.isfile(rc_path + ".goalkit.bak"):
        try:
            with open(rc_path + ".goalkit.bak", "w", encoding="utf-8", newline="\n") as f:
                f.write(old)
            print("\n已备份：%s.goalkit.bak" % rc_path)
        except OSError:
            pass
    try:
        with open(rc_path, "a", encoding="utf-8", newline="\n") as f:
            if old and not old.endswith("\n"):
                f.write("\n")
            f.write(block)
    except OSError as exc:
        print("! 写入失败：%s" % exc)
        return 1
    print("\n已写入：%s" % rc_path)
    print("下一步：")
    print("  source ~/.bashrc")
    print("  goalkit status")
    return 0


def take_goal(rest):
    """把 --goal PATH 原样带过去（它由两个 token 组成）。"""
    out, i = [], 0
    while i < len(rest):
        if rest[i] == "--goal" and i + 1 < len(rest):
            out += ["--goal", rest[i + 1]]
            i += 2
        else:
            i += 1
    return out


def file_md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def default_root(scope, workdir):
    if scope == "user":
        return os.path.join(os.path.expanduser("~"), ".workbuddy")
    return os.path.join(os.path.abspath(workdir), ".workbuddy")


def sync_cmd(rest):
    """源文件 → 安装位置：按哈希只拷贝有变化的，记下源目录方便下次一键同步。"""
    def flag(name):
        if name in rest:
            i = rest.index(name)
            if i + 1 < len(rest):
                return rest[i + 1]
        return None

    dry = "--dry-run" in rest
    src_arg, scope = flag("--from"), flag("--scope")
    dir_arg, root_arg = flag("--dir"), flag("--root")
    is_dev = os.path.isfile(os.path.join(ROOT, "install.py"))

    if scope not in (None, "project", "user"):
        print("! --scope 只认 project / user")
        return 2
    if root_arg:
        dst = os.path.abspath(root_arg)
    elif scope:
        dst = default_root(scope, dir_arg or os.getcwd())
    else:
        # 默认：开发目录推出去到用户级；安装副本更新它自己
        dst = ROOT if not is_dev else default_root("user", dir_arg or os.getcwd())

    if src_arg:
        src = os.path.abspath(src_arg)
    elif is_dev:
        src = ROOT
    else:
        origin = os.path.join(ROOT, ORIGIN_FILE)
        try:
            src = open(origin, encoding="utf-8").read().strip() if os.path.isfile(origin) else ""
        except OSError:
            src = ""
        if not src:
            print("! 不知道源目录在哪。两个办法：")
            print("  goalkit sync --from <源目录>")
            print("  或到源目录重跑 install.py（会记下来源）")
            return 1

    if not os.path.isfile(os.path.join(src, "hooks", "goal_gate.py")):
        print("! 不像 goalkit 源目录：%s（缺 hooks/goal_gate.py）" % src)
        return 1

    print("源目录    : %s" % src)
    print("目标      : %s" % dst)
    if dry:
        print("[dry-run] 只看不写\n")
    updated = skipped = 0
    for s_rel, d_rel in PAYLOAD:
        s_path, d_path = os.path.join(src, s_rel), os.path.join(dst, d_rel)
        if not os.path.isfile(s_path):
            print("! 源缺文件：%s" % s_path)
            return 1
        same = os.path.isfile(d_path) and file_md5(s_path) == file_md5(d_path)
        if same:
            skipped += 1
            print("  最新 %s" % d_rel)
            continue
        updated += 1
        print("  %s %s" % ("新增" if not os.path.isfile(d_path) else "更新", d_rel))
        if not dry:
            os.makedirs(os.path.dirname(d_path), exist_ok=True)
            with open(s_path, "rb") as f:
                data = f.read()
            with open(d_path, "wb") as f:
                f.write(data)
            if d_rel.startswith("bin/") and not d_path.endswith(".cmd"):
                try:
                    os.chmod(d_path, 0o755)
                except OSError:
                    pass

    if not dry and os.path.abspath(src) != os.path.abspath(dst):
        with open(os.path.join(dst, ORIGIN_FILE), "w", encoding="utf-8", newline="\n") as f:
            f.write(src + "\n")
    print("\n%s：%d 个更新，%d 个已是最新" % ("[dry-run] 将更新" if dry else "同步完成", updated, skipped))
    return 0


def surfaces():
    """doctor 尾部的展示面体检：守护、自启、子进程、CDP、目录解析。"""
    sys.path.insert(0, HERE)
    import gk_consts
    import gk_lifecycle as lc
    from gk_config import load_config
    cfg = load_config()
    print("\n面板 / 注入器")
    sup = lc.read_pid("supervisor")
    print("  守护    ：自启=%s 进程=%s" % ("有" if lc.startup_exists("supervisor") else "无",
                                         str(sup) if sup else "未运行"))
    print("  面板    ：%s" % ("运行中" if lc.read_pid("panel") else "未启用（可选）"))
    pid = lc.read_pid("inject")
    print("  注入器  ：进程=%s" % (str(pid) if pid else "未运行"))
    print("  监视目录：%s" % ("、".join(cfg["roots"]) or "（空）"))
    port = gk_consts.CDP_PORT
    try:
        import json as _json
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % port, timeout=2) as r:
            n = len([x for x in _json.loads(r.read()) if x.get("type") == "page"])
        print("  CDP     ：可达（%d 个页面）" % n)
        try:
            from gk_cdp import CDP
            from gk_inject import context, resolve_dir
            c = CDP(port)
            ctx = context(c)
            c.close()
            cwd, src = resolve_dir(ctx, cfg["roots"])
            label = ctx.get("project") or (ctx.get("title") or "")[:18] or "?"
            print("  解析    ：%s → %s (%s)" % (label, cwd or "未解析", src))
        except Exception as exc:
            print("  解析    ：不可用（%s）" % exc)
    except Exception:
        print("  CDP     ：不可达（注入器会等待）")


def setup_cmd(rest):
    scope = "project" if "--project" in rest else "user"
    roots = [os.path.abspath(rest[i + 1]) for i, x in enumerate(rest[:-1]) if x == "--watch"]
    args = [sys.executable, os.path.join(ROOT, "install.py"), "--scope", scope]
    if scope == "project" and "--dir" in rest:
        args += ["--dir", rest[rest.index("--dir") + 1]]
    rc = subprocess.call(args)
    if rc:
        return rc
    sys.path.insert(0, HERE)
    from gk_panel import install as panel_install, load_config, save_config
    cfg = load_config()
    if roots:
        cfg["roots"] = roots
        save_config(cfg)
    if not cfg["roots"]:
        print("! 没有监视目录：请带 --watch D:/作品")
        return 2
    if "--with-panel" in rest:
        panel_install(cfg["roots"])
    from gk_inject import install as inject_install
    inject_install(cfg["roots"])
    from gk_supervisor import install as supervisor_install
    supervisor_install()
    return 0


def teardown_cmd():
    sys.path.insert(0, HERE)
    from gk_supervisor import uninstall as supervisor_uninstall
    supervisor_uninstall()
    from gk_panel import uninstall as panel_uninstall
    from gk_inject import uninstall as inject_uninstall
    inject_uninstall()
    panel_uninstall()
    print("已停止并移除面板 / 注入器的自启；配置与账本保留。")
    return 0


def resume_cmd(rest):
    """把账本从 paused（含过期自动暂停）/ blocked 拉回 active，并清掉收口标记。"""
    sys.path.insert(0, HERE)
    from gk_core import find_goal_files
    from gk_ledger import fget, fset, split_front
    from gk_state import read_text, save_text

    goal = ""
    if "--goal" in rest:
        i = rest.index("--goal")
        if i + 1 < len(rest):
            goal = rest[i + 1]
    files = [os.path.abspath(goal)] if goal else find_goal_files({})
    if not files:
        print("没有账本。先 /goal <目标>，或在该目录放一个 GOAL.md")
        return 1
    for p in files:
        fm, body = split_front(read_text(p) or "")
        if fm is None:
            print("%s：读不到 frontmatter，跳过" % p)
            continue
        old = fget(fm, "status", "active")
        fm = fset(fm, "status", "active")
        for k in ("paused_by", "paused_at", "closed_by", "closed_at"):
            fm = fset(fm, k, "")
        save_text(p, fm, body)
        print("%s：%s → active（过期判定已重置）" % (p, old or "?"))
    return 0


def trust_cmd(rest):
    """授权当前账本的 verify / 验收命令（按命令集合哈希；改命令后需重跑）。"""
    sys.path.insert(0, HERE)
    from gk_core import decide, find_goal_files
    from gk_ops import allow_commands, gate_hash, verify_commands, write_trust

    goal = ""
    if "--goal" in rest:
        i = rest.index("--goal")
        if i + 1 < len(rest):
            goal = rest[i + 1]
    files = [os.path.abspath(goal)] if goal else find_goal_files({})
    if not files:
        print("没有账本。先 /goal <目标>，或在该目录放一个 GOAL.md")
        return 1
    for p in files:
        ctx = decide(p, "--trust", {}, dry=True)
        if not ctx:
            print("%s：读不到账本，跳过" % p)
            continue
        v, g = verify_commands(ctx), allow_commands(ctx)
        if not (v or g):
            print("%s：没有 verify / 验收命令，无需授权" % p)
            continue
        write_trust(p, v, g)
        print("%s：已授权 verify %d 条 / 验收命令 %d 条（verify=%s，gate=%s）"
              % (p, len(v), len(g), gate_hash(v), gate_hash(g)))
    return 0


def main():
    argv = sys.argv[1:]
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(USAGE)
        return 0
    cmd, rest = argv[0], argv[1:]

    if cmd in ("install", "uninstall"):
        script = os.path.join(ROOT, "install.py")
        args = [sys.executable, script] + (["--uninstall"] if cmd == "uninstall" else []) + rest
        return subprocess.call(args)

    if cmd == "supervise":
        sys.path.insert(0, HERE)
        from gk_supervisor import main as sup_main
        return sup_main(rest)

    if cmd == "setup":
        return setup_cmd(rest)
    if cmd == "teardown":
        return teardown_cmd()

    if cmd == "path":
        return path_cmd(rest)

    if cmd == "sync":
        return sync_cmd(rest)

    if cmd == "inject":
        sys.path.insert(0, HERE)
        from gk_inject import main as inject_main
        return inject_main(rest)

    if cmd == "panel":
        sys.path.insert(0, HERE)
        from gk_panel import main as panel_main
        return panel_main(rest)

    if cmd == "archive":
        sys.path.insert(0, HERE)
        from gk_archive import archive_cmd
        return archive_cmd(rest)

    if cmd == "trust":
        return trust_cmd(rest)

    if cmd == "resume":
        return resume_cmd(rest)

    if cmd == "doctor":
        args = ["--doctor"] + (["--live"] if "live" in rest else [])
    elif cmd == "live":
        args = ["--doctor", "--live"]
    elif cmd in FLAGS:
        args = list(FLAGS[cmd])
    else:
        print("未知命令：%s\n" % cmd)
        print(USAGE)
        return 2
    args += take_goal(rest)

    sys.path.insert(0, HERE)
    import goal_gate
    sys.argv = ["goal_gate.py"] + args
    try:
        goal_gate.main()
    except SystemExit as exc:
        code = int(exc.code or 0)
    else:
        code = 0
    if cmd in ("doctor", "live"):
        surfaces()
    return code


if __name__ == "__main__":
    sys.exit(main())
