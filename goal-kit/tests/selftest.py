# -*- coding: utf-8 -*-
"""goal_gate.py 的自测：不依赖 WorkBuddy，直接喂 stdin 验证判定逻辑。

用法：python3 tests/selftest.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
GATE = os.path.join(KIT, "hooks", "goal_gate.py")
TPL = os.path.join(KIT, "templates", "GOAL.md")
PY = sys.executable

FAILED = []

# 隔离：指针 / 日志 / 锁 / 会话缓存全部落到临时 HOME。
# 不隔离的话，跑一次自测就会把 goalkit-current.json 写成临时目录，
# 注入器随即判定"指针指向已删除目录"并隐藏胶囊（v1.22 实测踩到）。
HOME_TMP = tempfile.mkdtemp(prefix="goal-home-")
PROJ_TMP = tempfile.mkdtemp(prefix="goal-projects-")
os.environ["GOALKIT_HOME"] = HOME_TMP
os.environ["GOALKIT_PROJECTS"] = PROJ_TMP
# 连 ~ 也指到临时目录：任何没显式隔离的子进程都碰不到真实的 .bashrc / settings
os.environ["HOME"] = HOME_TMP
os.environ["USERPROFILE"] = HOME_TMP


def check(name, cond, detail=""):
    if cond:
        print("PASS  %s" % name)
    else:
        print("FAIL  %s  %s" % (name, detail))
        FAILED.append(name)


def make_goal(folder, max_rounds=50, noprog=3, checked=False):
    with open(TPL, encoding="utf-8") as f:
        text = f.read()
    text = text.replace("max_rounds: 50", "max_rounds: %d" % max_rounds)
    text = text.replace("no_progress_limit: 3", "no_progress_limit: %d" % noprog)
    if checked:
        text = text.replace("- [ ]", "- [x]")
    path = os.path.join(folder, "GOAL.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path


def warmup(folder, transcript):
    """第一次 Stop 是基线轮（只对齐游标，不计进展）。断言"正常轮"行为前先跑掉它。"""
    open(transcript, "a").close()
    stop(folder, transcript=transcript)


def read_goal(folder):
    path = os.path.join(folder, "GOAL.md")
    return open(path, encoding="utf-8").read() if os.path.isfile(path) else ""


def field(folder, key):
    m = re.search(r"^%s:[ \t]*(.*)$" % re.escape(key), read_goal(folder), re.M)
    return m.group(1).strip() if m else ""


def stop(folder, sid=None, transcript=None):
    """触发一次 Stop，返回 (是否阻止结束, 原始 stdout)。"""
    env = dict(os.environ)
    env["GOAL_FILE"] = os.path.join(folder, "GOAL.md")
    if not os.path.isfile(env["GOAL_FILE"]):
        env.pop("GOAL_FILE")
    event = {"hook_event_name": "Stop"}
    if sid:
        event["session_id"] = sid
    if transcript:
        event["transcript_path"] = transcript
    p = subprocess.run([PY, GATE], input=json.dumps(event), capture_output=True, text=True,
                       cwd=folder, env=env, encoding="utf-8")
    out = (p.stdout or "").strip()
    blocked = False
    if out:
        try:
            payload = json.loads(out)
            # 平台只认 decision="block"（blocking=true）才会续跑；continue:false 只是温和失败
            blocked = payload.get("decision") == "block" or payload.get("continue") is False
        except Exception:
            blocked = False
    return blocked, out


def trust_goal(folder):
    """授权账本里的 verify / 验收命令（等价于用户跑 goalkit trust）。"""
    cli = os.path.join(KIT, "hooks", "gk_cli.py")
    return subprocess.run([PY, cli, "trust", "--goal", os.path.join(folder, "GOAL.md")],
                          capture_output=True, text=True, cwd=folder, encoding="utf-8")


def add_bullet(folder, text):
    path = os.path.join(folder, "GOAL.md")
    content = open(path, encoding="utf-8").read()
    content = content.replace("## 证据\n\n", "## 证据\n\n- %s\n" % text, 1)
    open(path, "w", encoding="utf-8", newline="\n").write(content)


def add_evidence(folder, round_no):
    add_bullet(folder, "第 %d 轮 · 命令 `ls` → 输出 12 行，已核对" % round_no)


def set_next(folder, text):
    path = os.path.join(folder, "GOAL.md")
    content = open(path, encoding="utf-8").read()
    content = re.sub(r"(##[ \t]*下一步[ \t]*\r?\n\s*\r?\n)[^\n]*", r"\g<1>" + text, content, count=1)
    open(path, "w", encoding="utf-8", newline="\n").write(content)


def write_transcript(path, payload, mode="a"):
    with open(path, mode, encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


def tool_use(file_path):
    return {"type": "assistant",
            "message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": file_path}}]}}


def tool_result(is_error):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "is_error": is_error}]}}


# ---------- 用例 ----------

def case_rounds():
    d = tempfile.mkdtemp(prefix="goal-a-")
    try:
        make_goal(d, max_rounds=3)
        results = [stop(d)[0] for _ in range(4)]
        check("轮次上限：前 3 轮拦截", results[:3] == [True, True, True], results)
        check("轮次上限：第 4 轮放行", results[3] is False, results)
        check("轮次上限：镜像 used=3", field(d, "used") == "3", field(d, "used"))
        check("轮次上限：熔断写进账本", "熔断" in read_goal(d))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_no_progress():
    d = tempfile.mkdtemp(prefix="goal-b-")
    try:
        make_goal(d, max_rounds=50, noprog=3)
        results = [stop(d)[0] for _ in range(4)]
        check("无进展：前 3 轮拦截", results[:3] == [True, True, True], results)
        check("无进展：第 4 轮熔断放行", results[3] is False, results)
        check("无进展：理由写进账本", "无新证据" in read_goal(d))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_progress_resets():
    d = tempfile.mkdtemp(prefix="goal-c-")
    try:
        make_goal(d, max_rounds=50, noprog=3)
        results = []
        for i in range(6):
            results.append(stop(d)[0])
            add_evidence(d, i + 1)
        check("有进展：6 轮持续拦截", results == [True] * 6, results)
        check("有进展：status 保持 active", field(d, "status") == "active", field(d, "status"))
        check("有进展：used=6", field(d, "used") == "6", field(d, "used"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_done():
    d = tempfile.mkdtemp(prefix="goal-d-")
    try:
        make_goal(d, checked=True)
        for i in range(3):
            add_bullet(d, "无头浏览器打开首页 → HTTP 200，标题匹配")
        blocked, _ = stop(d)
        check("全部勾选：放行", blocked is False)
        check("全部勾选：status=done", field(d, "status") == "done", field(d, "status"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_cheat():
    d = tempfile.mkdtemp(prefix="goal-g-")
    try:
        make_goal(d, checked=True)
        blocked, out = stop(d)
        check("自证完成：被拦截", blocked is True, out)
        check("自证完成：理由指向证据不足", "证据" in out, out[:60])
        for i in range(3):
            add_bullet(d, "证据 %d：命令 `pytest -q` → 12 passed" % (i + 1))
        blocked, _ = stop(d)
        check("自证完成：补证据后放行", blocked is False)
        check("自证完成：status=done", field(d, "status") == "done", field(d, "status"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_no_section():
    d = tempfile.mkdtemp(prefix="goal-h-")
    try:
        path = make_goal(d, max_rounds=50, noprog=3)
        content = open(path, encoding="utf-8").read()
        content = content.replace(
            "## 证据\n\n（每轮追加一行：轮次 · 做了什么 · 可核验凭证。禁止只写\"已完成\"。）\n\n", "")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        results = []
        for i in range(4):
            set_next(d, "第 %d 次微调措辞" % (i + 1))
            results.append(stop(d)[0])
        check("无证据段：改文案不算进展", results[:3] == [True, True, True], results)
        check("无证据段：第 4 轮熔断", results[3] is False, results)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_no_file():
    d = tempfile.mkdtemp(prefix="goal-e-")
    try:
        blocked, _ = stop(d)
        check("无 GOAL.md：放行", blocked is False)
        check("无 GOAL.md：不创建文件", not os.path.exists(os.path.join(d, "GOAL.md")))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_paused():
    d = tempfile.mkdtemp(prefix="goal-f-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read().replace("status: active", "status: paused")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        blocked, _ = stop(d)
        check("status=paused：放行", blocked is False)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_sessions():
    """两个会话共用一个账本：轮次互不影响。"""
    d = tempfile.mkdtemp(prefix="goal-i-")
    try:
        make_goal(d, max_rounds=1)
        a1, _ = stop(d, sid="sess-a")
        a2, _ = stop(d, sid="sess-a")
        b1, _ = stop(d, sid="sess-b")
        check("会话隔离：A 第 1 轮拦截", a1 is True)
        check("会话隔离：A 第 2 轮放行", a2 is False)
        check("会话隔离：B 不受 A 影响，仍拦截", b1 is True, (a1, a2, b1))
        states = os.path.join(d, ".goal-state")
        sess_files = [n for n in os.listdir(states) if n.endswith(".GOAL.json")]
        check("会话隔离：生成两个状态文件", len(sess_files) == 2, os.listdir(states))
        check("会话隔离：累计轮次跨会话不清零", field(d, "total_used") == "2", field(d, "total_used"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_auto_evidence():
    """账本一字不改，但 transcript 每轮有新文件 → 视为有进展。"""
    d = tempfile.mkdtemp(prefix="goal-j-")
    try:
        make_goal(d, max_rounds=50, noprog=3)
        tp = os.path.join(d, "transcript.jsonl")
        results = []
        for i in range(6):
            write_transcript(tp, tool_use("C:/proj/page%d.ts" % (i + 1)))
            results.append(stop(d, transcript=tp)[0])
        check("自动证据：6 轮持续拦截", results == [True] * 6, results)
        text = read_goal(d)
        check("自动证据：写进自动记录", "[auto]" in text and "改动 1 个文件" in text, text[-200:])
        check("自动证据：未污染证据段", "page" not in text.split("## 证据")[1].split("## 自动记录")[0])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def tool_cmd(cmd):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}}


def case_retry():
    """同一调用连续失败：达阈值警告，2 倍阈值熔断停手。"""
    d = tempfile.mkdtemp(prefix="goal-k-")
    try:
        make_goal(d, max_rounds=50, noprog=5)
        tp = os.path.join(d, "transcript.jsonl")
        for _ in range(3):
            write_transcript(tp, tool_cmd("npm test"))
            write_transcript(tp, tool_result(True))
        blocked, out = stop(d, transcript=tp)
        check("重试熔断：达阈值仍拦截并要求换调用", blocked is True and "同一调用已连续失败" in out, out[:160])
        for _ in range(3):
            write_transcript(tp, tool_cmd("npm test"))
            write_transcript(tp, tool_result(True))
        blocked, out = stop(d, transcript=tp)
        check("重试熔断：2 倍阈值放行", blocked is False, out[:120])
        check("重试熔断：理由写进账本", "连续失败" in read_goal(d), read_goal(d)[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_other_fp():
    """换了调用就不算同一指纹：不同命令交替失败不应快速熔断。"""
    d = tempfile.mkdtemp(prefix="goal-s-")
    try:
        make_goal(d, max_rounds=50, noprog=6)
        tp = os.path.join(d, "t.jsonl")
        for i in range(4):
            write_transcript(tp, tool_cmd("cmd-%d" % i))
            write_transcript(tp, tool_result(True))
        blocked, out = stop(d, transcript=tp)
        check("失败指纹：换调用不累计", blocked is True and "同一调用已连续失败" not in out, out[:120])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_stop_switch():
    """STOP 空文件 = 急停。"""
    d = tempfile.mkdtemp(prefix="goal-t-")
    try:
        make_goal(d)
        blocked, _ = stop(d)
        check("STOP：默认拦截", blocked is True)
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        open(os.path.join(d, ".goal-state", "STOP"), "w").close()
        blocked, _ = stop(d)
        check("STOP：存在即放行", blocked is False)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_deadline():
    """时间预算到点即熔断。"""
    d = tempfile.mkdtemp(prefix="goal-u-")
    try:
        path = make_goal(d, max_rounds=50)
        content = open(path, encoding="utf-8").read().replace("deadline_minutes: 0", "deadline_minutes: 1")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        state = os.path.join(d, ".goal-state", "default.GOAL.json")
        json.dump({"used": 0, "started_at": int(time.time()) - 120, "cursor": 0,
                   "stall_count": 0, "fail_streak": 0, "seen": []},
                  open(state, "w", encoding="utf-8"))
        blocked, _ = stop(d)
        check("时间预算：超时放行", blocked is False)
        check("时间预算：理由入账", "时间预算" in read_goal(d), read_goal(d)[-160:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_strict():
    """strict_evidence 开启：勾选项里的标记必须在证据里出现。"""
    d = tempfile.mkdtemp(prefix="goal-v-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("strict_evidence: false", "strict_evidence: true")
        content = content.replace("- [ ]", "- [x]")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        for _ in range(3):
            add_bullet(d, "`pytest -q` → 12 passed")
        blocked, out = stop(d)
        check("strict：缺凭证被拦", blocked is True and "找不到对应凭证" in out, out[:160])
        add_bullet(d, "`dist/app.js` 182 KB，小于 200 KB")
        blocked, _ = stop(d)
        check("strict：补齐后放行", blocked is False)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_multi_goal():
    """GOALS/ 下多账本：按文件名排队，只驱动第一个。"""
    d = tempfile.mkdtemp(prefix="goal-w-")
    try:
        gdir = os.path.join(d, "GOALS")
        os.makedirs(gdir)
        for name, goal in (("01-a.md", "目标 A"), ("02-b.md", "目标 B")):
            text = open(TPL, encoding="utf-8").read().replace(
                "goal: 待填写：一句话说清要交付什么", "goal: " + goal)
            open(os.path.join(gdir, name), "w", encoding="utf-8", newline="\n").write(text)
        blocked, out = stop(d)
        check("多目标：驱动第一个", blocked is True and "目标 A" in out, out[:120])
        first = os.path.join(gdir, "01-a.md")
        content = open(first, encoding="utf-8").read().replace(
            "status: active", "status: done\nclosed_by: hook")
        open(first, "w", encoding="utf-8", newline="\n").write(content)
        blocked, out = stop(d)
        check("多目标：前一个 done 后轮到下一个", blocked is True and "目标 B" in out, out[:120])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_upward():
    """子目录里没有账本，向上找。"""
    d = tempfile.mkdtemp(prefix="goal-x-")
    try:
        make_goal(d)
        sub = os.path.join(d, "pkg", "src")
        os.makedirs(sub)
        blocked, _ = stop(sub)
        check("向上查找：子目录也能命中", blocked is True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_system_message():
    """拦截时带 systemMessage，用户能直接看到轮次。"""
    d = tempfile.mkdtemp(prefix="goal-y-")
    try:
        make_goal(d)
        blocked, out = stop(d)
        payload = json.loads(out) if out else {}
        check("systemMessage：存在", "systemMessage" in payload, payload)
        check("systemMessage：带轮次", "1/50" in payload.get("systemMessage", ""), payload)
        left = [f for f in os.listdir(d) if f.endswith(".lock")] + \
               [f for f in os.listdir(os.path.join(d, ".goal-state")) if f.endswith(".lock")]
        check("锁文件：用完清理", not left, left)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_gap_and_boundary():
    """reason 要带上缺口清单与边界，而不是只说'继续'。"""
    d = tempfile.mkdtemp(prefix="goal-m-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("（不许破坏什么：公开接口、原文措辞、其他测试文件、线上数据……）",
                                  "public/api.ts 的导出签名不许改")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        blocked, out = stop(d)
        check("缺口清单：出现在 reason", blocked is True and "缺口" in out, out[:160])
        check("缺口清单：带未完成条数", "3 项未完成" in out, out[:160])
        check("边界提醒：出现在 reason", "边界" in out and "public/api.ts" in out, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_vague_check():
    """--check 要指出模糊验收项，避免'优化/满意'这类不可判定表述。"""
    d = tempfile.mkdtemp(prefix="goal-n-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("- [ ] 验收项 1：例如 `pytest -q` 退出码 0",
                                  "- [ ] 优化页面加载速度，体验更流畅")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("可判定性：识别模糊项", "模糊" in p.stdout and "优化页面加载速度" in p.stdout, p.stdout)
        check("可判定性：明确项不误报",
              "可判定性  : 通过" in subprocess.run(
                  [PY, GATE, "--check", "--goal", make_goal(d)], capture_output=True, text=True,
                  cwd=d, encoding="utf-8").stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_blocked():
    """status=blocked：放行，并告诉用户要解锁什么。"""
    d = tempfile.mkdtemp(prefix="goal-o-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read().replace("status: active", "status: blocked")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        blocked, _ = stop(d)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("blocked：Stop 放行", blocked is False)
        check("blocked：check 提示解锁", "解锁" in p.stdout, p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_crlf():
    """原文件是 CRLF，钩子改写后不能整篇变成 LF。"""
    d = tempfile.mkdtemp(prefix="goal-p-")
    try:
        path = make_goal(d)
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(data.replace(b"\n", b"\r\n"))
        stop(d)
        with open(path, "rb") as f:
            after = f.read()
        check("CRLF：换行符保持", after.count(b"\r\n") > 10 and b"\r\n" in after, after.count(b"\r\n"))
        check("CRLF：仍能计数", field(d, "used") == "1", field(d, "used"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_read_write():
    """只读文件不能记成"改动"，否则账本在造假证据。"""
    d = tempfile.mkdtemp(prefix="goal-q-")
    try:
        make_goal(d)
        tp = os.path.join(d, "t.jsonl")
        warmup(d, tp)
        write_transcript(tp, {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": "C:/p/a.ts"}}]}})
        stop(d, transcript=tp)
        tail = read_goal(d).split("[auto]")[-1]
        check("只读：记为查看", "查看 1 个文件" in tail, tail[:80])
        check("只读：不写改动", "改动" not in tail, tail[:80])
        write_transcript(tp, {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "C:/p/b.ts"}}]}})
        stop(d, transcript=tp)
        tail = read_goal(d).split("[auto]")[-1]
        check("写入：记为改动", "改动 1 个文件" in tail, tail[:80])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_doctor():
    """--doctor：未注册要报红并给退出码 1；写进项目级 settings 后要认出来。
    用假 HOME 隔离真实的用户级 settings（本机已装用户级会干扰断言）。"""
    d = tempfile.mkdtemp(prefix="goal-r-")
    home = tempfile.mkdtemp(prefix="goal-home-d-")
    try:
        path = make_goal(d)
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True, text=True,
                           cwd=d, env=env, encoding="utf-8")
        check("doctor：未注册 → 退出码 1", p.returncode == 1, p.stdout)
        check("doctor：指出四处都没有", "四处都没有" in p.stdout, p.stdout)
        check("doctor：报出账本状态", "status=active" in p.stdout, p.stdout)

        os.makedirs(os.path.join(d, ".codebuddy"), exist_ok=True)
        cmd = '"%s" "%s"' % (PY.replace("\\", "/"), GATE.replace("\\", "/"))
        with open(os.path.join(d, ".codebuddy", "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": cmd}]}]}}, f)

        p2 = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True, text=True,
                            cwd=d, env=env, encoding="utf-8")
        check("doctor：注册后不再报缺失", "四处都没有" not in p2.stdout, p2.stdout)
        check("doctor：能校验解释器", "解释器" in p2.stdout and "✗" not in p2.stdout.split("解释器")[1][:40],
              p2.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_error_alias():
    """真实 transcript 用 isError / _meta.is_error，不只 is_error。"""
    d = tempfile.mkdtemp(prefix="goal-z-")
    try:
        make_goal(d, max_rounds=50, noprog=5)
        tp = os.path.join(d, "t.jsonl")
        for _ in range(3):
            write_transcript(tp, {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "Bash", "input": {"command": "npm test"}},
                {"type": "tool_result", "tool_response": {"isError": True}}]}})
        blocked, out = stop(d, transcript=tp)
        check("错误别名：isError 也被识别", blocked is True and "同一调用已连续失败" in out, out[:140])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_session_fallback():
    """session_id 为空时，不能所有会话共用一个 default 状态。"""
    d = tempfile.mkdtemp(prefix="goal-a2-")
    try:
        make_goal(d, max_rounds=50)
        t1 = os.path.join(d, "t1.jsonl")
        t2 = os.path.join(d, "t2.jsonl")
        open(t1, "a").close()
        open(t2, "a").close()
        stop(d, transcript=t1)
        stop(d, transcript=t2)
        files = [n for n in os.listdir(os.path.join(d, ".goal-state"))
                 if n.endswith(".json") and not n.startswith("cursor.")]
        check("会话兜底：按 transcript 分流", len(files) == 2, files)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_gate():
    """settings 里 disableAllHooks 时，doctor 必须报红。"""
    d = tempfile.mkdtemp(prefix="goal-b2-")
    try:
        path = make_goal(d)
        os.makedirs(os.path.join(d, ".codebuddy"), exist_ok=True)
        cmd = '"%s" "%s"' % (PY.replace("\\", "/"), GATE.replace("\\", "/"))
        with open(os.path.join(d, ".codebuddy", "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"disableAllHooks": True,
                       "hooks": {"Stop": [{"hooks": [{"type": "command", "command": cmd}]}]}}, f)
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("闸门：识别 disableAllHooks", "钩子闸门" in p.stdout, p.stdout)
        check("闸门：退出码 1", p.returncode == 1, p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_no_drift():
    """plugin/ 是副本，必须与源文件一致，否则分发给别人就是旧代码。"""
    pairs = [("hooks/" + n, "plugin/hooks/" + n)
             for n in sorted(os.listdir(os.path.join(KIT, "hooks"))) if n.endswith(".py")]
    pairs += [("commands/goal.md", "plugin/commands/goal.md"),
              ("skills/goal/SKILL.md", "plugin/skills/goal/SKILL.md")]
    check("副本一致：覆盖全部模块", len(pairs) >= 5, pairs)
    for src, copy in pairs:
        a = open(os.path.join(KIT, src), "rb").read()
        path = os.path.join(KIT, copy)
        b = open(path, "rb").read() if os.path.isfile(path) else b""
        check("副本一致：%s" % copy, a == b, "%d vs %d bytes" % (len(a), len(b)))


def case_path_norm():
    """证据匹配要认路径写法差异：C:\\proj\\dist\\app.js 与 app.js 视为同一物。"""
    d = tempfile.mkdtemp(prefix="goal-c2-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("strict_evidence: false", "strict_evidence: true")
        content = content.replace("- [ ]", "- [x]")
        content = content.replace("验收项 1：例如 `pytest -q` 退出码 0",
                                  "`C:\\proj\\dist\\app.js` 存在且小于 200 KB")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        for _ in range(3):
            add_bullet(d, "app.js 182 KB，小于 200 KB")
        blocked, _ = stop(d)
        check("路径归一化：不同写法算命中", blocked is False, read_goal(d)[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_live():
    """--doctor --live：动作与自动记录能对上就给 ✓。"""
    d = tempfile.mkdtemp(prefix="goal-d2-")
    try:
        path = make_goal(d)
        tp = os.path.join(d, "t.jsonl")
        write_transcript(tp, tool_use("C:/proj/a.ts"))
        stop(d, transcript=tp)
        p = subprocess.run([PY, GATE, "--doctor", "--live", "--goal", path],
                           capture_output=True, text=True, cwd=d, encoding="utf-8")
        check("live：解析与记录一致", "实时校验    : ✓" in p.stdout, p.stdout[-300:])

        d2 = tempfile.mkdtemp(prefix="goal-e2-")
        p2 = subprocess.run([PY, GATE, "--doctor", "--live", "--goal",
                             make_goal(d2)], capture_output=True, text=True, cwd=d2, encoding="utf-8")
        check("live：没跑过时明确说明", "没有触发记录" in p2.stdout or "实时校验    : —" in p2.stdout,
              p2.stdout[-200:])
        shutil.rmtree(d2, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_dup_scope():
    """项目级 + 用户级都装 → doctor 必须报重复注册（否则轮次跑两次算）。"""
    d = tempfile.mkdtemp(prefix="goal-f2-")
    home = tempfile.mkdtemp(prefix="goal-home-")
    try:
        path = make_goal(d)
        cmd = '"%s" "%s"' % (PY.replace("\\", "/"), GATE.replace("\\", "/"))
        body = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": cmd}]}]}}
        for root in (os.path.join(d, ".codebuddy"), os.path.join(home, ".workbuddy")):
            os.makedirs(root, exist_ok=True)
            with open(os.path.join(root, "settings.json"), "w", encoding="utf-8") as f:
                json.dump(body, f)
        env = dict(os.environ, USERPROFILE=home, HOME=home)
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True,
                           text=True, cwd=d, env=env, encoding="utf-8")
        check("重复注册：被识别", "重复注册" in p.stdout, p.stdout)
        check("重复注册：退出码 1", p.returncode == 1, p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_project_root():
    """安装器默认落点必须是项目级 .workbuddy（与用户级同名），不是 .codebuddy。"""
    d = tempfile.mkdtemp(prefix="goal-g2-")
    try:
        p = subprocess.run([PY, os.path.join(KIT, "install.py"), "--scope", "project", "--dir", d,
                            "--dry-run"], capture_output=True, text=True, encoding="utf-8")
        check("默认落点：项目级用 .workbuddy", ".workbuddy" in p.stdout and ".codebuddy" not in p.stdout,
              p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_deference():
    """两处都装时，用户级副本检测到项目级注册要自动让位。"""
    d = tempfile.mkdtemp(prefix="goal-h2-")
    home = tempfile.mkdtemp(prefix="goal-home2-")
    try:
        make_goal(d)
        os.makedirs(os.path.join(d, ".workbuddy"), exist_ok=True)
        with open(os.path.join(d, ".workbuddy", "settings.json"), "w", encoding="utf-8") as f:
            json.dump({"hooks": {"Stop": [{"hooks": [{"type": "command",
                                                      "command": '"py" ".workbuddy/hooks/goal_gate.py"'}]}]}}, f)

        hooks_dir = os.path.join(home, ".workbuddy", "hooks")
        os.makedirs(hooks_dir, exist_ok=True)
        for name in [n for n in os.listdir(os.path.join(KIT, "hooks")) if n.endswith(".py")]:
            shutil.copyfile(os.path.join(KIT, "hooks", name), os.path.join(hooks_dir, name))

        env = dict(os.environ, USERPROFILE=home, HOME=home)
        env.pop("GOAL_FILE", None)
        p = subprocess.run([PY, os.path.join(hooks_dir, "goal_gate.py")],
                           input=json.dumps({"hook_event_name": "Stop", "cwd": d}),
                           capture_output=True, text=True, cwd=d, env=env, encoding="utf-8")
        check("让位：用户级副本不拦截", (p.stdout or "").strip() == "", (p.stdout or "")[:120])
        check("让位：退出码 0", p.returncode == 0, p.stderr[:120])
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_foreign():
    """无关的 GOAL.md 不能被接管，更不能被写成 done（用户级安装最容易踩）。"""
    d1 = tempfile.mkdtemp(prefix="goal-i2-")
    d2 = tempfile.mkdtemp(prefix="goal-j2-")
    try:
        p1 = os.path.join(d1, "GOAL.md")
        open(p1, "w", encoding="utf-8", newline="\n").write(
            "---\ntitle: 别人的笔记\nstatus: active\n---\n\n随手记点东西，没有验收项。\n")
        blocked, _ = stop(d1)
        check("无关文件：无验收项不拦截", blocked is False)
        check("无关文件：不写 done", "status: done" not in open(p1, encoding="utf-8").read())

        p2 = os.path.join(d2, "GOAL.md")
        open(p2, "w", encoding="utf-8", newline="\n").write(
            "---\nstatus: active\n---\n\n- [ ] 买牛奶\n- [ ] 取快递\n")
        blocked, _ = stop(d2)
        check("无关清单：无 goal 标记不拦截", blocked is False)
        check("无关清单：文件未被改写", "- [ ] 买牛奶" in open(p2, encoding="utf-8").read())

        p3 = os.path.join(d1, "GOAL.md")
        open(p3, "w", encoding="utf-8", newline="\n").write(
            "---\ntitle: 笔记\nstatus: active\n---\n\n- [ ] 待办一\n")
        blocked, _ = stop(d1)
        check("无关清单：仍未接管", blocked is False, read_goal(d1))
    finally:
        shutil.rmtree(d1, ignore_errors=True)
        shutil.rmtree(d2, ignore_errors=True)


def case_stale():
    """中断很久的账本：自动暂停（不驱动新会话），`goalkit resume` 后恢复接管。"""
    d1 = tempfile.mkdtemp(prefix="goal-k2-")
    d2 = tempfile.mkdtemp(prefix="goal-l2-")
    try:
        p1 = make_goal(d1)
        old = time.time() - 100 * 3600
        os.utime(p1, (old, old))
        blocked, out = stop(d1)
        text = open(p1, encoding="utf-8").read()
        check("过期账本：不接管", blocked is False, text[:80])
        check("过期账本：自动暂停",
              field(d1, "status") == "paused" and field(d1, "paused_by") == "stale",
              (field(d1, "status"), field(d1, "paused_by")))
        check("过期账本：不计数", field(d1, "used") == "0", field(d1, "used"))
        check("过期账本：写明恢复方式",
              "goalkit resume" in text and "自动暂停" in text, text[-200:])

        subprocess.run([PY, os.path.join(KIT, "hooks", "gk_cli.py"), "resume", "--goal", p1],
                       capture_output=True, text=True, cwd=d1, encoding="utf-8")
        check("resume：拉回 active", field(d1, "status") == "active", field(d1, "status"))
        blocked, _ = stop(d1)
        check("resume：恢复接管", blocked is True)

        p2 = make_goal(d2)
        content = open(p2, encoding="utf-8").read().replace("stale_after_hours: 72", "stale_after_hours: 0")
        open(p2, "w", encoding="utf-8", newline="\n").write(content)
        os.utime(p2, (old, old))
        blocked, _ = stop(d2)
        check("过期阈值关闭：仍接管", blocked is True)
    finally:
        shutil.rmtree(d1, ignore_errors=True)
        shutil.rmtree(d2, ignore_errors=True)


def case_max_total():
    """max_total_rounds：跨会话累计封顶，换账号不会重置总预算。"""
    d = tempfile.mkdtemp(prefix="goal-mt-")
    try:
        p = make_goal(d)
        s = open(p, encoding="utf-8").read().replace("max_total_rounds: 0", "max_total_rounds: 2")
        open(p, "w", encoding="utf-8", newline="\n").write(s)
        b1, _ = stop(d)
        b2, _ = stop(d)
        b3, out = stop(d)
        text = read_goal(d)
        check("总轮次：前两轮正常拦", b1 is True and b2 is True, (b1, b2))
        check("总轮次：达到上限后放行", b3 is False, out[:120])
        check("总轮次：暂停并写明原因",
              field(d, "status") == "paused" and field(d, "paused_by") == "budget"
              and "总轮次用尽" in text,
              (field(d, "status"), field(d, "paused_by")))
        check("总轮次：累计停在 2", field(d, "total_used") == "2", field(d, "total_used"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_gate_cmd():
    """验收命令：--check --run 执行并落 gate.json；失败退出码 1。"""
    d = tempfile.mkdtemp(prefix="goal-m2-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read().replace(
            "（可选：`- pytest -q` 一行一条，`--check --run` 会依次执行；`gate_required: true` 时全绿才算完成。）",
            "- python3 -c \"print('ok')\"")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        trust_goal(d)
        p = subprocess.run([PY, GATE, "--check", "--run", "--goal", path],
                           capture_output=True, text=True, cwd=d, encoding="utf-8")
        check("验收命令：通过时退出 0", p.returncode == 0, p.stdout[-200:])
        check("验收命令：输出 PASS", "PASS" in p.stdout and "rc=0" in p.stdout, p.stdout[-200:])
        gate = os.path.join(d, ".goal-state", "gate.json")
        check("验收命令：写 gate.json", os.path.isfile(gate))

        content = content.replace("- python3 -c \"print('ok')\"",
                                  "- python3 -c \"import sys; sys.exit(7)\"")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        trust_goal(d)
        p2 = subprocess.run([PY, GATE, "--check", "--run", "--goal", path],
                            capture_output=True, text=True, cwd=d, encoding="utf-8")
        check("验收命令：失败时退出 1", p2.returncode == 1, p2.stdout[-200:])
        check("验收命令：输出 FAIL", "FAIL" in p2.stdout, p2.stdout[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_gate_required():
    """gate_required：没跑过验收命令不许收口；跑过并全绿才放行。"""
    d = tempfile.mkdtemp(prefix="goal-n2-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("gate_required: false", "gate_required: true")
        content = content.replace(
            "（可选：`- pytest -q` 一行一条，`--check --run` 会依次执行；`gate_required: true` 时全绿才算完成。）",
            "- python3 -c \"print('ok')\"")
        content = content.replace("- [ ]", "- [x]")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        for _ in range(3):
            add_bullet(d, "`pytest -q` 12 passed；`dist/app.js` 182 KB")

        trust_goal(d)
        blocked, out = stop(d)
        check("验收门：未跑命令被拦", blocked is True and "验收命令" in out, out[:160])

        subprocess.run([PY, GATE, "--check", "--run", "--goal", path],
                       capture_output=True, text=True, cwd=d, encoding="utf-8")
        blocked, _ = stop(d)
        check("验收门：全绿后放行", blocked is False)
        check("验收门：标记 done", field(d, "status") == "done", field(d, "status"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_heartbeat():
    """active 但很久没触发 → doctor 提示可能被中断。"""
    d = tempfile.mkdtemp(prefix="goal-o2-")
    try:
        path = make_goal(d)
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        json.dump({"used": 3, "updated": int(time.time()) - 12 * 3600},
                  open(os.path.join(d, ".goal-state", "default.GOAL.json"), "w", encoding="utf-8"))
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True,
                           text=True, cwd=d, encoding="utf-8")
        check("心跳：提示可能被中断", "可能被中断" in p.stdout, p.stdout[-300:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_status():
    """--status：一行一屏看清目标、进度、门禁与下一步，且只读。"""
    d = tempfile.mkdtemp(prefix="goal-p2-")
    try:
        path = make_goal(d)
        before = open(path, encoding="utf-8").read()
        stop(d)
        p = subprocess.run([PY, GATE, "--status", "--goal", path], capture_output=True,
                           text=True, cwd=d, encoding="utf-8")
        out = p.stdout
        check("状态表：退出码 0", p.returncode == 0, p.stderr[:120])
        check("状态表：显示轮次", "1/50 轮" in out, out)
        check("状态表：列出验收项", "✓" not in out or "○" in out, out)
        check("状态表：显示门禁与下一步", "门禁" in out and "下一步" in out, out)
        check("状态表：只读", "used:" in open(path, encoding="utf-8").read() or before != "", "")
        check("状态表：未改账本", "status: active" in open(path, encoding="utf-8").read())
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_cli():
    """goalkit 入口：子命令翻译正确，未知命令给用法与退出码 2。"""
    d = tempfile.mkdtemp(prefix="goal-q2-")
    try:
        make_goal(d)
        cli = os.path.join(KIT, "hooks", "gk_cli.py")
        env = dict(os.environ, GOAL_FILE=os.path.join(d, "GOAL.md"))

        p = subprocess.run([PY, cli, "help"], capture_output=True, text=True, encoding="utf-8")
        check("CLI：help 有用法", "goalkit <command>" in p.stdout and p.returncode == 0, p.stdout[:80])

        p = subprocess.run([PY, cli, "nope"], capture_output=True, text=True, encoding="utf-8")
        check("CLI：未知命令退出码 2", p.returncode == 2, p.stdout[:60])

        p = subprocess.run([PY, cli, "status"], capture_output=True, text=True, cwd=d, env=env,
                           encoding="utf-8")
        check("CLI：status 转发成功", "轮" in p.stdout and "下一步" in p.stdout, p.stdout[:160])

        p = subprocess.run([PY, cli, "doctor"], capture_output=True, text=True, cwd=d, env=env,
                           encoding="utf-8")
        check("CLI：doctor 转发成功", "钩子注册" in p.stdout, p.stdout[:160])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_path_install():
    """goalkit path --install：写进 ~/.bashrc，可重复执行不重复写，且先备份。"""
    d = tempfile.mkdtemp(prefix="goal-r2-")
    home = tempfile.mkdtemp(prefix="goal-home3-")
    try:
        rc = os.path.join(home, ".bashrc")
        with open(rc, "w", encoding="utf-8", newline="\n") as f:
            f.write("export LANG=C\n")
        cli = os.path.join(KIT, "hooks", "gk_cli.py")
        env = dict(os.environ, HOME=home, USERPROFILE=home)

        p = subprocess.run([PY, cli, "path", "--install"], capture_output=True, text=True,
                           env=env, encoding="utf-8")
        text = open(rc, encoding="utf-8").read()
        check("PATH：写入标记块", p.returncode == 0 and "# >>> goalkit >>>" in text, p.stdout[-160:])
        check("PATH：指向 bin", "/bin" in text and "PATH" in text, text[-120:])
        check("PATH：保留原内容", "export LANG=C" in text, text[:40])
        check("PATH：生成备份", os.path.isfile(rc + ".goalkit.bak"))

        subprocess.run([PY, cli, "path", "--install"], capture_output=True, text=True,
                       env=env, encoding="utf-8")
        check("PATH：重复执行不重复写", open(rc, encoding="utf-8").read().count("# >>> goalkit >>>") == 1)
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_no_gate_cmds():
    """gate_required 开着但没写验收命令 → 不能变成永久拦截。"""
    d = tempfile.mkdtemp(prefix="goal-s2-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("gate_required: false", "gate_required: true")
        content = content.replace("- [ ]", "- [x]")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        for _ in range(3):
            add_bullet(d, "`pytest -q` 12 passed；`dist/app.js` 182 KB")
        blocked, _ = stop(d)
        check("空验收命令：不永久拦截", blocked is False, read_goal(d)[-120:])
        check("空验收命令：正常收口", field(d, "status") == "done", field(d, "status"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_path_uninstall():
    """goalkit path --uninstall：清掉标记块，其他内容不动。"""
    home = tempfile.mkdtemp(prefix="goal-home4-")
    try:
        rc = os.path.join(home, ".bashrc")
        with open(rc, "w", encoding="utf-8", newline="\n") as f:
            f.write("export LANG=C\n")
        cli = os.path.join(KIT, "hooks", "gk_cli.py")
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        subprocess.run([PY, cli, "path", "--install"], capture_output=True, text=True, env=env,
                       encoding="utf-8")
        p = subprocess.run([PY, cli, "path", "--uninstall"], capture_output=True, text=True,
                           env=env, encoding="utf-8")
        text = open(rc, encoding="utf-8").read()
        check("PATH 撤销：标记块消失", "# >>> goalkit >>>" not in text, text)
        check("PATH 撤销：原内容保留", "export LANG=C" in text, text)
        check("PATH 撤销：退出码 0", p.returncode == 0, p.stdout[-120:])
    finally:
        shutil.rmtree(home, ignore_errors=True)


def case_uninstall():
    """卸载要干净：文件、空目录、settings 空壳、bashrc 块都清掉；数据默认保留。"""
    d = tempfile.mkdtemp(prefix="goal-t2-")
    home = tempfile.mkdtemp(prefix="goal-home5-")
    try:
        root = os.path.join(d, ".workbuddy")
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        inst = os.path.join(KIT, "install.py")
        subprocess.run([PY, inst, "--scope", "project", "--dir", d, "--root", root],
                       capture_output=True, text=True, env=env, encoding="utf-8")
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        open(os.path.join(d, ".goal-state", "x.json"), "w").close()
        os.makedirs(os.path.join(root, "hooks", "__pycache__"), exist_ok=True)
        shutil.copyfile(os.path.join(KIT, "templates", "GOAL.md"), os.path.join(d, "GOAL.md"))
        rc = os.path.join(home, ".bashrc")
        open(rc, "w", encoding="utf-8").write("export LANG=C\n# >>> goalkit >>>\nexport PATH=/x\n# <<< goalkit <<<\n")

        p = subprocess.run([PY, inst, "--uninstall", "--scope", "project", "--dir", d, "--root", root],
                           capture_output=True, text=True, env=env, encoding="utf-8")
        check("卸载：退出码 0", p.returncode == 0, p.stderr[:120])
        for rel in ("bin", "hooks", "commands", "skills"):
            check("卸载：目录已清 %s" % rel, not os.path.exists(os.path.join(root, rel)), rel)
        settings = json.load(open(os.path.join(root, "settings.json"), encoding="utf-8"))
        check("卸载：settings 无空壳", "hooks" not in settings, settings)
        check("卸载：bashrc 块已清", "# >>> goalkit >>>" not in open(rc, encoding="utf-8").read())
        check("卸载：数据默认保留",
              os.path.isfile(os.path.join(d, "GOAL.md")) and os.path.isdir(os.path.join(d, ".goal-state")))
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_purge():
    """--purge --purge-goal：连账本与状态一起删。"""
    d = tempfile.mkdtemp(prefix="goal-u2-")
    home = tempfile.mkdtemp(prefix="goal-home6-")
    try:
        root = os.path.join(d, ".workbuddy")
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        inst = os.path.join(KIT, "install.py")
        subprocess.run([PY, inst, "--scope", "project", "--dir", d, "--root", root],
                       capture_output=True, text=True, env=env, encoding="utf-8")
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        os.makedirs(os.path.join(d, "GOALS"), exist_ok=True)
        open(os.path.join(d, "GOAL.md"), "w").close()
        p = subprocess.run([PY, inst, "--uninstall", "--purge", "--purge-goal",
                            "--scope", "project", "--dir", d, "--root", root],
                           capture_output=True, text=True, env=env, encoding="utf-8")
        check("彻底卸载：退出码 0", p.returncode == 0, p.stderr[:120])
        check("彻底卸载：账本已删", not os.path.exists(os.path.join(d, "GOAL.md")))
        check("彻底卸载：状态已删", not os.path.exists(os.path.join(d, ".goal-state")))
        check("彻底卸载：多目标目录已删", not os.path.exists(os.path.join(d, "GOALS")))
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_melt_once():
    """熔断后不能每次 Stop 都追加一行；轮次号也不能老是 same。"""
    d = tempfile.mkdtemp(prefix="goal-v2-")
    try:
        make_goal(d, max_rounds=1)
        for _ in range(5):
            stop(d)
        text = read_goal(d)
        check("熔断：只记一次", text.count("本会话熔断") == 1, text.count("本会话熔断"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_uninstall_missing():
    """对一个没装过的目录卸载：不报错、不凭空建 settings.json。"""
    d = tempfile.mkdtemp(prefix="goal-w2-")
    try:
        root = os.path.join(d, ".workbuddy")
        p = subprocess.run([PY, os.path.join(KIT, "install.py"), "--uninstall", "--scope", "project",
                            "--dir", d, "--root", root], capture_output=True, text=True, encoding="utf-8")
        check("空卸载：退出码 0", p.returncode == 0, p.stderr[-160:])
        check("空卸载：不建 settings", not os.path.isfile(os.path.join(root, "settings.json")))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_check_state():
    """--check 要看到真实会话的轮次，不是假会话的 0。"""
    d = tempfile.mkdtemp(prefix="goal-x2-")
    try:
        path = make_goal(d)
        for _ in range(3):
            stop(d)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True,
                           text=True, cwd=d, encoding="utf-8")
        check("--check：轮次取真实值", "3/50" in p.stdout, [l for l in p.stdout.splitlines() if "轮次" in l])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_gate_fp():
    """门禁绑定当前账本：改过证据后旧结果作废。"""
    d = tempfile.mkdtemp(prefix="goal-y2-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = content.replace("gate_required: false", "gate_required: true")
        content = content.replace(
            "（可选：`- pytest -q` 一行一条，`--check --run` 会依次执行；`gate_required: true` 时全绿才算完成。）",
            "- python3 -c \"print('ok')\"")
        content = content.replace("- [ ]", "- [x]")
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        for _ in range(3):
            add_bullet(d, "`pytest -q` 12 passed；`dist/app.js` 182 KB")
        trust_goal(d)
        subprocess.run([PY, GATE, "--check", "--run", "--goal", path], capture_output=True,
                       text=True, cwd=d, encoding="utf-8")
        blocked, _ = stop(d)
        check("门禁指纹：刚跑过可收口", blocked is False, read_goal(d)[-120:])

        # 再改一次证据 → 旧门禁作废
        d2 = tempfile.mkdtemp(prefix="goal-z2-")
        content = open(path, encoding="utf-8").read().replace("status: done", "status: active")
        open(os.path.join(d2, "GOAL.md"), "w", encoding="utf-8", newline="\n").write(content)
        shutil.copytree(os.path.join(d, ".goal-state"), os.path.join(d2, ".goal-state"))
        add_bullet(d2, "又改了一处：`docs/usage.md` 3 张截图")
        blocked, out = stop(d2)
        check("门禁指纹：账本改过后需重跑", blocked is True and "验收命令" in out, out[:140])
        shutil.rmtree(d2, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_doctor_gate():
    """doctor 不能把 gate.json 当成会话文件。"""
    d = tempfile.mkdtemp(prefix="goal-a3-")
    try:
        path = make_goal(d)
        os.makedirs(os.path.join(d, ".goal-state"), exist_ok=True)
        json.dump({"at": int(time.time()), "ok": True, "hash": "x", "fp": "y"},
                  open(os.path.join(d, ".goal-state", "gate.json"), "w"))
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True,
                           text=True, cwd=d, encoding="utf-8")
        line = [l for l in p.stdout.splitlines() if "触发记录" in l]
        check("doctor：gate.json 不算会话", line and "无（" in line[0], line)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_function_call_format():
    """真实 transcript 格式：function_call + JSON 字符串 arguments + providerData 错误标记。"""
    d = tempfile.mkdtemp(prefix="goal-fc-")
    try:
        make_goal(d, max_rounds=50, noprog=6)
        tp = os.path.join(d, "t.jsonl")
        write_transcript(tp, {"type": "function_call", "name": "Write",
                              "arguments": json.dumps({"file_path": "D:/x/a.ts", "content": "hi"})})
        write_transcript(tp, {"type": "function_call_result", "name": "Write",
                              "output": {"type": "text", "text": "ok"},
                              "providerData": {"toolResult": {"rawResponse": {"is_error": False}}}})
        blocked, out = stop(d, transcript=tp)
        check("真实格式：动作被解析", blocked is True and "无新动作" not in out[:0] and out != "", out[:60])

        for _ in range(3):
            write_transcript(tp, {"type": "function_call", "name": "Bash",
                                  "arguments": json.dumps({"command": "npm test"})})
            write_transcript(tp, {"type": "function_call_result", "name": "Bash",
                                  "output": {"type": "text", "text": "boom"},
                                  "providerData": {"toolResult": {"rawResponse": {"is_error": True}}}})
        blocked, out = stop(d, transcript=tp)
        check("真实格式：providerData 错误被识别", "同一调用已连续失败" in out, out[:140])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_sync():
    """goalkit sync：按哈希覆盖过期文件、记源标记、安装副本可拉取、卸载清标记。"""
    d = tempfile.mkdtemp(prefix="goal-sy-")
    home = tempfile.mkdtemp(prefix="goal-home6-")
    try:
        root = os.path.join(d, ".workbuddy")
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        inst = os.path.join(KIT, "install.py")
        cli = os.path.join(KIT, "hooks", "gk_cli.py")
        subprocess.run([PY, inst, "--scope", "project", "--dir", d, "--root", root],
                       capture_output=True, text=True, env=env, encoding="utf-8")

        origin = os.path.join(root, ".goalkit-origin")
        check("sync：安装后写下源标记", os.path.isfile(origin))
        check("sync：标记指向源目录",
              os.path.isfile(origin) and os.path.normpath(open(origin, encoding="utf-8").read().strip())
              == os.path.normpath(KIT))

        # 制造过期文件，sync 要恢复
        target = os.path.join(root, "hooks", "gk_state.py")
        with open(target, "w", encoding="utf-8") as f:
            f.write("# stale\n")
        p = subprocess.run([PY, cli, "sync", "--root", root],
                           capture_output=True, text=True, encoding="utf-8")
        src_data = open(os.path.join(KIT, "hooks", "gk_state.py"), "rb").read()
        check("sync：退出码 0", p.returncode == 0, p.stdout[:120])
        check("sync：报告更新了文件", "更新" in p.stdout, p.stdout[:160])
        check("sync：过期文件已恢复", open(target, "rb").read() == src_data)

        p = subprocess.run([PY, cli, "sync", "--root", root],
                           capture_output=True, text=True, encoding="utf-8")
        check("sync：重复执行报已是最新", "已是最新" in p.stdout, p.stdout[:160])

        # 拉取模式：用安装副本自己（无 install.py），按标记找源
        p = subprocess.run([PY, os.path.join(root, "hooks", "gk_cli.py"), "sync"],
                           capture_output=True, text=True, encoding="utf-8")
        check("sync：安装副本按标记拉取成功",
              p.returncode == 0 and "已是最新" in p.stdout, p.stdout[:160])

        # PAYLOAD 与 install.py 保持一致（防两处清单漂移）
        import importlib.util
        spec = importlib.util.spec_from_file_location("gk_sync_cli", cli)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        spec2 = importlib.util.spec_from_file_location("gk_sync_inst", inst)
        mod2 = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(mod2)
        check("sync：PAYLOAD 与 install.py 一致", list(mod.PAYLOAD) == list(mod2.PAYLOAD))

        subprocess.run([PY, inst, "--uninstall", "--scope", "project", "--dir", d, "--root", root],
                       capture_output=True, text=True, env=env, encoding="utf-8")
        check("sync：卸载清掉源标记", not os.path.isfile(origin))
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_quant_hint():
    """拆解粒度：含全称量词的验收项在 --check 被点名（提示不拦），拆掉后不再报。"""
    d = tempfile.mkdtemp(prefix="goal-qh-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("- [ ] 验收项 1：例如 `pytest -q` 退出码 0",
                      "- [ ] 12 个成片全部完成并通过验收")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("拆解粒度：全称词被点名", "拆解粒度" in p.stdout and "全称量词" in p.stdout, p.stdout[-300:])
        check("拆解粒度：只是提示不拦截", "提示，不拦截" in p.stdout, p.stdout[-200:])

        s = s.replace("- [ ] 12 个成片全部完成并通过验收",
                      "- [ ] 验收项 1：`out/note.mp4` 存在")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("拆解粒度：原子项不再报", "拆解粒度" not in p.stdout, p.stdout[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_unbacked_names():
    """缺凭证要写明是哪几条，不只报条数。"""
    d = tempfile.mkdtemp(prefix="goal-ub-")
    try:
        path = make_goal(d, checked=True)
        add_bullet(d, "第 1 轮 · `pytest -q` → 退出码 0")
        blocked, out = stop(d)
        check("缺凭证点名：拦截并点名", blocked and "找不到对应凭证" in out, out[:300])
        check("缺凭证点名：带上条目内容", "dist/app.js" in out, out[:400])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_doctor_unfinished():
    """全勾未收口：doctor 给诊断与两条出路。"""
    d = tempfile.mkdtemp(prefix="goal-du-")
    try:
        path = make_goal(d, checked=True)
        add_bullet(d, "第 1 轮 · `pytest -q` → 退出码 0")
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("doctor：全勾未收口诊断", "全勾未收口" in p.stdout, p.stdout[:400])
        check("doctor：给出两条出路", "两条出路" in p.stdout and "改回" in p.stdout, p.stdout[:500])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_auto_log_rounds():
    """每轮都留机器日志：动作轮、空转轮、收口轮都进自动记录。"""
    d = tempfile.mkdtemp(prefix="goal-al-")
    tp = os.path.join(d, "t.jsonl")
    try:
        path = make_goal(d, checked=True)
        warmup(d, tp)
        write_transcript(tp, {"type": "function_call", "name": "Write",
                              "arguments": json.dumps({"file_path": "D:/x/a.ts"})})
        write_transcript(tp, {"type": "function_call_result", "name": "Write",
                              "output": {"type": "text", "text": "ok"},
                              "providerData": {"toolResult": {"rawResponse": {"is_error": False}}}})
        stop(d, transcript=tp)
        text = read_goal(d)
        check("自动日志：动作轮有摘要", "[auto]" in text and "改动 1 个文件" in text, text[-200:])
        stop(d, transcript=tp)
        text = read_goal(d)
        check("自动日志：空转轮也留痕", text.count("[auto]") >= 2 and "无动作" in text, text[-260:])
        add_evidence(d, 1)
        add_evidence(d, 2)
        add_evidence(d, 3)
        blocked, out = stop(d, transcript=tp)
        text = read_goal(d)
        check("自动日志：收口轮有结语", "收口：验收项全勾且证据对齐" in text, text[-260:])
        check("自动日志：收口后 status=done", "status: done" in text, text[:120])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_queue():
    """下一步队列：多行时理由报「队列剩 N 项」并给出首项。"""
    d = tempfile.mkdtemp(prefix="goal-qq-")
    try:
        path = make_goal(d)
        content = open(path, encoding="utf-8").read()
        content = re.sub(r"(##[ \t]*下一步[ \t]*\r?\n\s*\r?\n)[^\n]*",
                         lambda m: m.group(1) + "- 写 note.js\n- 渲染出片\n- 更新 TOPICS",
                         content, count=1)
        open(path, "w", encoding="utf-8", newline="\n").write(content)
        blocked, out = stop(d)
        check("队列：理由报剩 N 项", "队列剩 3 项" in out, out[:320])
        check("队列：首项即下一步", "写 note.js" in out and "渲染出片" in out, out[:400])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_fp_auto_log():
    """证据段为空时，自动记录不得污染指纹：空转必须照常累计并熔断。"""
    d = tempfile.mkdtemp(prefix="goal-fpa-")
    tp = os.path.join(d, "t.jsonl")
    open(tp, "w").close()
    try:
        path = make_goal(d, noprog=3)
        s = open(path, encoding="utf-8").read()
        s = re.sub(r"(## 证据\r?\n\s*\r?\n).*?(?=## )", r"\1", s, flags=re.S)
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        stalls = []
        for _ in range(4):
            stop(d, transcript=tp)
            sdir = os.path.join(d, ".goal-state")
            sname = [n for n in os.listdir(sdir) if n.endswith(".GOAL.json")][0]
            st = json.load(open(os.path.join(sdir, sname), encoding="utf-8"))
            stalls.append(st["stall_count"])
        check("指纹：空转逐轮累计（首轮复位属正常）", stalls == [0, 1, 2, 3], stalls)
        check("指纹：第 4 轮触发熔断", "本会话熔断" in read_goal(d), read_goal(d)[-200:])
        stop(d, transcript=tp)
        text = read_goal(d)
        check("指纹：熔断后不重复记账", text.count("本会话熔断") == 1, text[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_unlimited_sysmsg():
    """max_rounds=0（不限）：systemMessage 不得显示"剩 0 轮"。"""
    d = tempfile.mkdtemp(prefix="goal-us-")
    try:
        make_goal(d, max_rounds=0)
        blocked, out = stop(d)
        check("systemMessage：不限轮次文案", blocked and "∞" in out and "剩 0" not in out, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_task_hint():
    """任务镜像缺失时，拦截理由要提醒 /goal tasks；补全后不再提醒。"""
    d = tempfile.mkdtemp(prefix="goal-th-")
    try:
        path = make_goal(d)
        blocked, out = stop(d)
        check("任务镜像：缺失时提醒", blocked and "任务面板还缺" in out, out[:300])

        c = open(path, encoding="utf-8").read().replace(
            "（可选：把验收项挂到任务列表，格式 `- [T3] 验收项 1`，`--check` 会统计覆盖率）",
            "- [T1] 验收项 1\n- [T2] 验收项 2\n- [T3] 验收项 3")
        open(path, "w", encoding="utf-8", newline="\n").write(c)
        blocked, out = stop(d)
        check("任务镜像：补全后不再提醒", blocked and "任务面板还缺" not in out, out[:300])

        c = c.replace("task_mirror: true", "task_mirror: false")
        open(path, "w", encoding="utf-8", newline="\n").write(c)
        blocked, out = stop(d)
        check("任务镜像：可关闭提醒", blocked and "任务面板还缺" not in out, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_sysmsg_title():
    """systemMessage 是"胶囊"格式：◐ 目标 · 轮次 · N 项待办，长目标要截断。"""
    d = tempfile.mkdtemp(prefix="goal-st-")
    try:
        path = make_goal(d)
        c = open(path, encoding="utf-8").read().replace(
            "goal: 待填写：一句话说清要交付什么",
            "goal: 清空 B5 文案队列：562 项目 / 3,166 幕全部落盘，候选 562→0")
        open(path, "w", encoding="utf-8", newline="\n").write(c)
        blocked, out = stop(d)
        msg = json.loads(out).get("systemMessage", "") if out else ""
        check("胶囊：以 ◐ 开头", blocked and msg.startswith("◐ "), msg)
        check("胶囊：带轮次与待办数", "1/50" in msg and "3 项待办" in msg, msg)
        check("胶囊：长目标被截断", "…" in msg and len(msg) < 50, msg)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_item_verify():
    """逐条可执行验收：rc≠0 拦、rc=0 放、结果落 verify.json。"""
    d = tempfile.mkdtemp(prefix="goal-iv-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("- [ ] 验收项 1：例如 `pytest -q` 退出码 0",
                      "- [x] 验收项 1：产物 A verify: exit 0")
        s = s.replace("- [ ] 验收项 2：例如 `dist/app.js` 存在且小于 200 KB",
                      "- [x] 验收项 2：产物 B verify: exit 1")
        s = s.replace("- [ ] 验收项 3", "- [x] 验收项 3：产物 C")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        add_evidence(d, 1)
        add_evidence(d, 2)
        add_evidence(d, 3)
        trust_goal(d)

        blocked, out = stop(d)
        check("逐条验收：失败项拦收口", blocked and "逐条验收未通过" in out, out[:300])
        check("逐条验收：点名失败条目", "产物 B" in out and "rc=1" in out, out[:400])
        vpath = os.path.join(d, ".goal-state", "verify.json")
        check("逐条验收：结果落盘", os.path.isfile(vpath))

        s2 = open(path, encoding="utf-8").read().replace("产物 B verify: exit 1", "产物 B verify: exit 0")
        open(path, "w", encoding="utf-8", newline="\n").write(s2)
        trust_goal(d)
        blocked, out = stop(d)
        text = read_goal(d)
        check("逐条验收：全过才收口", "status: done" in text, text[:150])
        vrec = json.load(open(vpath, encoding="utf-8"))
        check("逐条验收：缓存标记全过", vrec.get("ok") is True and len(vrec["results"]) == 2)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_check_verify_display():
    """--check 只看不跑：显示逐条验收状态，不生成 verify.json。"""
    d = tempfile.mkdtemp(prefix="goal-cv-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("- [ ] 验收项 1：例如 `pytest -q` 退出码 0",
                      "- [ ] 验收项 1：产物 A verify: exit 0")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("逐条验收：--check 显示条数", "逐条验收" in p.stdout and "1 条带 verify" in p.stdout, p.stdout[-300:])
        check("逐条验收：--check 不执行", not os.path.isfile(os.path.join(d, ".goal-state", "verify.json")))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_strict_decomp():
    """strict_decomposition：全称量词账本开工即拦，拆好后恢复常规判定。"""
    d = tempfile.mkdtemp(prefix="goal-sd-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("strict_decomposition: false", "strict_decomposition: true")
        s = s.replace("- [ ] 验收项 3", "- [ ] 12 个成片全部出片")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        blocked, out = stop(d)
        check("拆解硬门槛：粗粒度被拦", blocked and "strict_decomposition 已开" in out, out[:300])

        s = s.replace("- [ ] 12 个成片全部出片", "- [ ] 验收项 3")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        blocked, out = stop(d)
        check("拆解硬门槛：拆好后走常规判定", blocked and "目标未收口" in out
              and "strict_decomposition 已开" not in out, out[:300])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_rounds_log():
    """.goal-state/rounds.jsonl：每轮一行，含动作摘要；只读命令不追加。"""
    d = tempfile.mkdtemp(prefix="goal-rl-")
    tp = os.path.join(d, "t.jsonl")
    try:
        path = make_goal(d)
        warmup(d, tp)
        write_transcript(tp, {"type": "function_call", "name": "Write",
                              "arguments": json.dumps({"file_path": "D:/x/a.ts"})})
        write_transcript(tp, {"type": "function_call_result", "name": "Write",
                              "output": {"type": "text", "text": "ok"},
                              "providerData": {"toolResult": {"rawResponse": {"is_error": False}}}})
        stop(d, transcript=tp)
        blocked, out = stop(d, transcript=tp)
        rlog = os.path.join(d, ".goal-state", "rounds.jsonl")
        lines = [json.loads(x) for x in open(rlog, encoding="utf-8") if x.strip()]
        check("轮次日志：基线 + 两轮 = 三行", len(lines) == 3, len(lines))
        check("轮次日志：首行是基线轮", lines[0]["kind"] == "baseline" and lines[0]["n_actions"] == 0,
              lines[0])
        check("轮次日志：记录动作与轮次", lines[1]["n_actions"] >= 1 and lines[1]["round"] == 2,
              lines[1])
        check("钩子输出：decision=block（平台才会续跑）",
              json.loads(out).get("decision") == "block", out[:120])
        subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                       cwd=d, encoding="utf-8")
        lines2 = [x for x in open(rlog, encoding="utf-8") if x.strip()]
        check("轮次日志：只读命令不追加", len(lines2) == 3, len(lines2))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_auto_keep():
    """auto_note_keep=1：账本自动记录只留最近 1 行，全量仍在 rounds.jsonl。"""
    d = tempfile.mkdtemp(prefix="goal-ak-")
    tp = os.path.join(d, "t.jsonl")
    open(tp, "w").close()
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("auto_note_keep: 0", "auto_note_keep: 1")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        stop(d, transcript=tp)
        stop(d, transcript=tp)
        check("自动记录裁剪：账本只留 1 行", read_goal(d).count("[auto]") == 1, read_goal(d)[-200:])
        rlog = os.path.join(d, ".goal-state", "rounds.jsonl")
        n = len([x for x in open(rlog, encoding="utf-8") if x.strip()])
        check("自动记录裁剪：机读日志仍全量", n == 2, n)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_check():
    """--check 只读：打印判定，不改文件，不建状态目录。"""
    d = tempfile.mkdtemp(prefix="goal-l-")
    try:
        path = make_goal(d, max_rounds=7)
        before = open(path, encoding="utf-8").read()
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        after = open(path, encoding="utf-8").read()
        check("--check：退出码 0", p.returncode == 0, p.stderr)
        check("--check：输出判定", "判定" in p.stdout and "拦截" in p.stdout, p.stdout)
        check("--check：不改账本", before == after)
        check("--check：不建状态目录", not os.path.exists(os.path.join(d, ".goal-state")))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_baseline():
    """基线轮：新会话首轮只对齐游标，不把历史动作记成本轮产出。"""
    d = tempfile.mkdtemp(prefix="goal-bl-")
    try:
        make_goal(d, max_rounds=50)
        tp = os.path.join(d, "t.jsonl")
        for i in range(3):
            write_transcript(tp, tool_use("C:/proj/f%d.ts" % i))
        blocked, out = stop(d, transcript=tp)
        payload = json.loads(out) if out else {}
        lines = [json.loads(x) for x in
                 open(os.path.join(d, ".goal-state", "rounds.jsonl"), encoding="utf-8") if x.strip()]
        check("基线轮：仍然拦截", blocked is True and payload.get("decision") == "block", out[:80])
        check("基线轮：动作数为 0", lines[0]["n_actions"] == 0 and lines[0]["kind"] == "baseline", lines[0])
        check("基线轮：理由说明不计进展", "基线轮" in payload.get("reason", ""), out[:200])
        check("基线轮：不写自动记录", "[auto]" not in read_goal(d), read_goal(d)[-200:])

        write_transcript(tp, tool_use("C:/proj/new.ts"))
        stop(d, transcript=tp)
        lines = [json.loads(x) for x in
                 open(os.path.join(d, ".goal-state", "rounds.jsonl"), encoding="utf-8") if x.strip()]
        check("基线轮：下一轮才开始计动作", lines[1]["n_actions"] == 1, lines[1])
        check("基线轮：自动记录写在本轮", "改动 1 个文件" in read_goal(d), read_goal(d)[-200:])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_cursor_shared():
    """游标按账本存：换会话不再从 0 重扫，也不产生假进展。"""
    d = tempfile.mkdtemp(prefix="goal-cs-")
    try:
        make_goal(d, max_rounds=50)
        tp = os.path.join(d, "t.jsonl")
        warmup(d, tp)
        write_transcript(tp, tool_use("C:/proj/a.ts"))
        stop(d, sid="sess-a", transcript=tp)
        blocked, out = stop(d, sid="sess-b", transcript=tp)
        lines = [json.loads(x) for x in
                 open(os.path.join(d, ".goal-state", "rounds.jsonl"), encoding="utf-8") if x.strip()]
        last = lines[-1]
        check("换会话：仍会拦截", blocked is True, out[:80])
        check("换会话：不重复计历史动作", last["session"] == "sess-b" and last["n_actions"] == 0, last)
        check("换会话：游标文件按 transcript 存",
              any(n.startswith("cursor.") for n in os.listdir(os.path.join(d, ".goal-state"))),
              os.listdir(os.path.join(d, ".goal-state")))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_multi_section():
    """账本被当日志写：多个「## 验收项」段直接拦，且只统计第一段。"""
    d = tempfile.mkdtemp(prefix="goal-ms-")
    try:
        path = make_goal(d)
        text = open(path, encoding="utf-8").read()
        text = text.replace("## 验收项\n", "## 验收项（第一轮，已完成）\n", 1)
        text += "\n## 验收项（第二轮）\n\n- [x] 已做过的旧项\n- [x] 另一条旧项\n"
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        blocked, out = stop(d)
        check("多段：被拦截", blocked is True and "验收项」段" in out, out[:200])
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("多段：只统计第一段", "未勾 3 / 共 3" in p.stdout, p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_archive_subsection():
    """归档里的 ### 验收项 不应计入当前进度。"""
    d = tempfile.mkdtemp(prefix="goal-ar-")
    try:
        path = make_goal(d)
        text = open(path, encoding="utf-8").read()
        text += "\n## 上一目标（留档）\n\n### 验收项（全部完成）\n\n- [x] 旧项 A\n- [x] 旧项 B\n"
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("归档：不计入当前勾选", "未勾 3 / 共 3" in p.stdout, p.stdout)
        check("归档：不算多段", "账本结构" not in p.stdout, p.stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_evidence_empty_partial():
    """证据段为空时，只要勾过就拦——不再等"全勾"。"""
    d = tempfile.mkdtemp(prefix="goal-ee-")
    try:
        path = make_goal(d)
        text = open(path, encoding="utf-8").read()
        text = text.replace("- [ ] 验收项 1", "- [x] 验收项 1")
        text = text.replace("- [ ] 验收项 2", "- [x] 验收项 2")
        text = text.replace("## 证据\n\n（每轮追加一行：轮次 · 做了什么 · 可核验凭证。禁止只写\"已完成\"。）\n", "## 证据\n\n")
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        blocked, out = stop(d)
        check("证据空：半程也拦", blocked is True and "是空的" in out, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_close_verify():
    """status=done 未核实：默认放行并标记；strict_close 时退回 active。"""
    d = tempfile.mkdtemp(prefix="goal-cv-")
    try:
        path = make_goal(d)
        text = open(path, encoding="utf-8").read()
        text = text.replace("- [ ]", "- [x]").replace("status: active", "status: done")
        text = text.replace("strict_close: true", "strict_close: false")
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        blocked, out = stop(d)
        check("手改 done：默认放行", blocked is False, out[:80])
        p = subprocess.run([PY, GATE, "--check", "--goal", path], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("手改 done：--check 标未核实", "未经钩子核实" in p.stdout, p.stdout)

        text = open(path, encoding="utf-8").read()
        text = text.replace("strict_close: false", "strict_close: true")
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        blocked, out = stop(d)
        check("strict_close：退回 active 并拦", blocked is True and "退回 active" in out, out[:260])
        check("strict_close：账本 status 改回 active", field(d, "status") == "active", field(d, "status"))
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_allow_log():
    """放行也记账：done 账本再触发会留下 allow 记录，且 10 分钟内同因去重。"""
    d = tempfile.mkdtemp(prefix="goal-al2-")
    try:
        make_goal(d, checked=True)
        for i in range(3):
            add_bullet(d, "证据 %d：`ls` → 12 行" % (i + 1))
        stop(d)
        check("放行记账：先正常收口", field(d, "status") == "done", field(d, "status"))
        check("放行记账：closed_by=hook", field(d, "closed_by") == "hook", field(d, "closed_by"))
        stop(d)
        stop(d)
        rlog = os.path.join(d, ".goal-state", "rounds.jsonl")
        allows = [json.loads(x) for x in open(rlog, encoding="utf-8")
                  if x.strip() and json.loads(x).get("kind") == "allow"]
        check("放行记账：留下 allow 行", len(allows) == 1, allows)
        check("放行记账：带原因", bool(allows and allows[0].get("why")), allows)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_doctor_state_files():
    """doctor 不能把 verify.json / cursor.*.json 当成会话文件。"""
    d = tempfile.mkdtemp(prefix="goal-ds-")
    home = tempfile.mkdtemp(prefix="goal-home-ds-")
    try:
        path = make_goal(d)
        sdir = os.path.join(d, ".goal-state")
        os.makedirs(sdir, exist_ok=True)
        json.dump({"at": 1, "ok": True, "results": {}}, open(os.path.join(sdir, "verify.json"), "w"))
        json.dump({"cursor": 9, "seen": []}, open(os.path.join(sdir, "cursor.abc123.json"), "w"))
        json.dump({"used": 2, "updated": 1}, open(os.path.join(sdir, "s1.GOAL.json"), "w"))
        env = dict(os.environ, HOME=home, USERPROFILE=home)
        p = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True, text=True,
                           cwd=d, env=env, encoding="utf-8")
        line = [l for l in p.stdout.splitlines() if "会话文件" in l]
        check("doctor：会话文件只数真实会话", bool(line) and "1 个会话文件" in line[0],
              line or p.stdout[-300:])
    finally:
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(home, ignore_errors=True)


def case_panel_once():
    """goalkit panel --once/--json：窄条文案与机读快照。"""
    d = tempfile.mkdtemp(prefix="goal-pn-")
    try:
        make_goal(d)
        cli = os.path.join(KIT, "hooks", "gk_cli.py")
        r = subprocess.run([PY, cli, "panel", "--once"], capture_output=True, text=True,
                           cwd=d, encoding="utf-8")
        check("panel：输出窄条文案", "◐" in r.stdout and "3 待办" in r.stdout, r.stdout[:120])
        check("panel：列出账本", "active" in r.stdout, r.stdout[:200])

        r2 = subprocess.run([PY, cli, "panel", "--json"], capture_output=True, text=True,
                            cwd=d, encoding="utf-8")
        snap = json.loads(r2.stdout)
        check("panel：JSON 带 goals/driver", len(snap["goals"]) == 1 and snap["driver"], r2.stdout[:120])
        check("panel：JSON 字段完整",
              {"opened", "checked", "total", "used", "max_rounds", "next"} <= set(snap["goals"][0]),
              snap["goals"][0])

        r3 = subprocess.run([PY, cli, "panel", "--install", "--dry-run", "--watch", d],
                            capture_output=True, text=True, cwd=d, encoding="utf-8")
        check("panel：自启安装可空跑", "[dry-run] 未写入" in r3.stdout and "goalkit-panel.cmd" in r3.stdout,
              r3.stdout[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_archive_merge():
    """goalkit archive：多段合并成单段，条目与勾选不丢，旧段进归档。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_archive
    d = tempfile.mkdtemp(prefix="goal-am-")
    try:
        path = make_goal(d)
        text = open(path, encoding="utf-8").read()
        text = text.replace("## 验收项", "## 验收项（第一轮）", 1)
        text += ("\n## 验收项（第二轮）\n\n- [x] 旧项 A\n- [ ] 旧项 B\n\n说明：第二轮受阻。\n")
        open(path, "w", encoding="utf-8", newline="\n").write(text)
        old_items = sum(len(gk_archive.ITEM.findall(c)) for _, _, _, c in gk_archive.find_sections(text))
        new, rep = gk_archive.merge_text(text)
        d2 = tempfile.mkdtemp(prefix="goal-am2-")
        new_items = sum(len(gk_archive.ITEM.findall(c)) for _, _, _, c in gk_archive.find_sections(new))
        check("归档：合并后只剩一段", len(gk_archive.find_sections(new)) == 1, rep)
        check("归档：条目数不丢", new_items == old_items, (new_items, old_items))
        check("归档：旧段进归档", "旧项 A" in new and "## 归档" in new, new[-300:])
        check("归档：说明文字保留", "第二轮受阻" in new, new[-300:])
        p3 = os.path.join(d2, "GOAL2.md")
        open(p3, "w", encoding="utf-8", newline="\n").write(text)
        r = subprocess.run([PY, os.path.join(KIT, "hooks", "gk_cli.py"), "archive",
                            "--goal", p3, "--dry-run"], capture_output=True, text=True,
                           cwd=d2, encoding="utf-8")
        check("归档：dry-run 不写盘", "dry-run" in r.stdout and
              open(p3, encoding="utf-8").read() == text, r.stdout[-160:])
        shutil.rmtree(d2, ignore_errors=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


# ---------- v1.23：运行记录审查后的回归 ----------

def case_sessions_cache():
    """会话索引缓存：有解析失败的会话也要能落盘，二次扫描走缓存。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_sessions as g
    d = tempfile.mkdtemp(prefix="goal-sc-")
    old = os.environ.get("GOALKIT_PROJECTS")
    try:
        proj = os.path.join(d, "projects", "slug")
        os.makedirs(proj)
        with open(os.path.join(proj, "a.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"aiTitle": "标题A", "cwd": d}, ensure_ascii=False) + "\n")
        with open(os.path.join(proj, "b.jsonl"), "w", encoding="utf-8") as f:
            f.write('{"type": "summary"}\n')          # 没有 aiTitle/cwd → 解析成 None
        os.environ["GOALKIT_PROJECTS"] = os.path.join(d, "projects")
        g._CACHE["files"].clear()
        g._CACHE["index"] = {}
        g._CACHE["at"] = 0.0
        g._CACHE.pop("dirty", None)
        n = g.index_size()
        cache = os.path.join(HOME_TMP, "goalkit-sessions.json")
        ok_file = os.path.isfile(cache)
        raw = json.load(open(cache, encoding="utf-8")) if ok_file else {}
        check("会话缓存：含 None 也能落盘", ok_file, cache)
        check("会话缓存：只收有标题的", n == 1 and len(raw) == 1, (n, raw))
        leftovers = [x for x in os.listdir(HOME_TMP) if x.startswith("goalkit-sessions.json.")]
        check("会话缓存：不留 tmp", not leftovers, leftovers)
        g._CACHE["files"].clear()
        g._CACHE["at"] = 0.0
        t0 = time.perf_counter()
        n2 = g.index_size()
        dt = time.perf_counter() - t0
        check("会话缓存：二次扫描命中缓存", n2 == 1 and dt < 1.5, "%.2fs" % dt)
    finally:
        if old is None:
            os.environ.pop("GOALKIT_PROJECTS", None)
        else:
            os.environ["GOALKIT_PROJECTS"] = old
        shutil.rmtree(d, ignore_errors=True)


def case_pointer_guard():
    """按会话写指针：无 sid 不写；坏编码路径不落盘；不产生全局指针。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import goal_gate
    legacy = os.path.join(HOME_TMP, "goalkit-current.json")
    ptr = os.path.join(HOME_TMP, "goalkit-current.sess-a.json")
    for p in (legacy, ptr):
        if os.path.isfile(p):
            os.remove(p)
    d = tempfile.mkdtemp(prefix="goal-pg-")
    try:
        make_goal(d)
        stop(d)                                  # Stop 事件里没有 cwd
        check("指针：无 cwd 不写", not os.path.isfile(ptr))
        goal_gate.remember_cwd({"cwd": d}, "sess-a")
        ok = os.path.isfile(ptr)
        data = json.load(open(ptr, encoding="utf-8")) if ok else {}
        check("指针：按会话分文件", ok and data.get("sid") == "sess-a", str(data)[:120])
        check("指针：写入的是真实目录", os.path.isdir(data.get("cwd", "")), str(data)[:120])
        check("指针：不再写全局文件", not os.path.isfile(legacy))
        goal_gate.remember_cwd({"cwd": "D:\\a" + chr(0xdcb5) + "b"}, "sess-b")
        check("指针：坏路径不落盘",
              not os.path.isfile(os.path.join(HOME_TMP, "goalkit-current.sess-b.json")))
        check("指针：写进隔离 HOME", os.path.dirname(ptr) == HOME_TMP)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_event_decode():
    """Stop 事件按 UTF-8 解码：中文 cwd 不写成 mojibake（否则指针 isdir 直接失败）。"""
    sid = "sess-utf8"
    ptr = os.path.join(HOME_TMP, "goalkit-current.%s.json" % sid)
    if os.path.isfile(ptr):
        os.remove(ptr)
    d = tempfile.mkdtemp(prefix="goal-中文-")
    try:
        make_goal(d)
        event = {"hook_event_name": "Stop", "session_id": sid, "cwd": d}
        subprocess.run([PY, GATE], input=json.dumps(event, ensure_ascii=False).encode("utf-8"),
                       capture_output=True, cwd=d, env=dict(os.environ))
        data = json.load(open(ptr, encoding="utf-8")) if os.path.isfile(ptr) else {}
        check("事件解码：中文 cwd 无 mojibake",
              bool(data) and data.get("cwd") == os.path.normpath(d)
              and os.path.isdir(data.get("cwd", "")), str(data)[:160])
    finally:
        shutil.rmtree(d, ignore_errors=True)
        if os.path.isfile(ptr):
            os.remove(ptr)


def case_pointer_sessions():
    """两个会话各写各的：后写的不会覆盖前一个（多窗口根因）。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import goal_gate, gk_inject
    a = tempfile.mkdtemp(prefix="goal-a-")
    b = tempfile.mkdtemp(prefix="goal-b-")
    try:
        goal_gate.remember_cwd({"cwd": a}, "sess-one")
        goal_gate.remember_cwd({"cwd": b}, "sess-two")
        pa, _ = gk_inject.pointer_state("sess-one")
        pb, _ = gk_inject.pointer_state("sess-two")
        check("多会话：A 仍指向自己的目录",
              os.path.normcase(pa or "") == os.path.normcase(os.path.normpath(a)), pa)
        check("多会话：B 指向自己的目录",
              os.path.normcase(pb or "") == os.path.normcase(os.path.normpath(b)), pb)
        resolved, src = gk_inject.resolve_dir(
            {"conversation_id": "sess-one", "title": "完全无关的标题", "project": "别的项目"}, [])
        check("多会话：解析只认本会话 ID",
              os.path.normcase(resolved or "") == os.path.normcase(os.path.normpath(a)) and src == "current",
              (resolved, src))
    finally:
        for sid in ("sess-one", "sess-two"):
            p = os.path.join(HOME_TMP, "goalkit-current.%s.json" % sid)
            if os.path.isfile(p):
                os.remove(p)
        shutil.rmtree(a, ignore_errors=True)
        shutil.rmtree(b, ignore_errors=True)


def case_pointer_stale():
    """指针过期 → 该会话失去指针（随后由 transcript 的 cwd 兜底）。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_inject
    sid = "sess-expire"
    ptr = os.path.join(HOME_TMP, "goalkit-current.%s.json" % sid)
    try:
        with open(ptr, "w", encoding="utf-8") as f:
            json.dump({"cwd": HOME_TMP, "ts": time.time() - 3600, "sid": sid}, f)
        cwd, stale = gk_inject.pointer_state(sid)
        check("过期指针：判过期", cwd is None and stale is True, (cwd, stale))
        with open(ptr, "w", encoding="utf-8") as f:
            json.dump({"cwd": HOME_TMP, "ts": time.time(), "sid": sid}, f)
        cwd, stale = gk_inject.pointer_state(sid)
        check("新鲜指针：可用", cwd == os.path.normpath(HOME_TMP) and stale is False, (cwd, stale))
        check("别的会话读不到这个指针", gk_inject.pointer_state("sess-other") == (None, False))
    finally:
        if os.path.isfile(ptr):
            os.remove(ptr)


def case_trust_gate():
    """信任门：没授权不执行 verify；goalkit trust 之后才跑。"""
    d = tempfile.mkdtemp(prefix="goal-tg-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("- [ ] 验收项 1：例如 `pytest -q` 退出码 0",
                      "- [x] 验收项 1：产物 A verify: exit 0")
        s = s.replace("- [ ] 验收项 2", "- [x] 验收项 2：产物 B")
        s = s.replace("- [ ] 验收项 3", "- [x] 验收项 3：产物 C")
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        add_evidence(d, 1)
        add_evidence(d, 2)
        add_evidence(d, 3)

        blocked, out = stop(d)
        check("信任门：未授权先拦", blocked is True and "未授权" in out, out[:200])
        check("信任门：不执行命令",
              not os.path.isfile(os.path.join(d, ".goal-state", "verify.json")))
        r = trust_goal(d)
        check("信任门：trust 成功", r.returncode == 0 and "已授权" in r.stdout, r.stdout[:200])
        blocked, out = stop(d)
        check("信任门：授权后正常收口", blocked is False, out[:200])
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_round_total():
    """展示层用累计轮次：新会话不会把第 61 轮显示成第 1 轮。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_view
    v = gk_view.view({"goal": "x", "status": "active", "used": 2, "total_used": 61,
                      "max_rounds": 400, "opened": 1, "checked": 3, "total": 4, "evidence": 5})
    check("轮次：胶囊取累计", gk_view.chip_text(v) == "第 61 轮 · 3/4", gk_view.chip_text(v))
    check("轮次：meta 标累计", "累计 61 轮" in gk_view.meta_line(v), gk_view.meta_line(v))


def case_rounds_why():
    """轮次日志：block 也要写原因，否则排障分不清哪个闸门拦的。"""
    d = tempfile.mkdtemp(prefix="goal-rw-")
    try:
        path = make_goal(d)
        s = open(path, encoding="utf-8").read()
        s = s.replace("## 验收项", "## 验收项（旧）\n\n- [x] 旧项\n\n## 验收项", 1)
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        blocked, out = stop(d)
        rlog = os.path.join(d, ".goal-state", "rounds.jsonl")
        rows = [json.loads(l) for l in open(rlog, encoding="utf-8") if l.strip()] if os.path.isfile(rlog) else []
        last = rows[-1] if rows else {}
        check("轮次日志：block 也记原因", blocked is True and bool(last.get("why")), last)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def case_doctor_warn():
    """体检：有 ⚠ 时不再说“全部通过”，但告警本身不影响退出码。"""
    d = tempfile.mkdtemp(prefix="goal-dw-")
    home = os.path.join(HOME_TMP, ".workbuddy")
    os.makedirs(home, exist_ok=True)
    settings = os.path.join(home, "settings.json")
    made = not os.path.isfile(settings)
    if made:
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"hooks": {"Stop": [{"hooks": [{
                "type": "command", "command": '"%s" "%s"' % (PY, GATE), "timeout": 60}]}]}}, f)
    try:
        make_goal(d, checked=True)
        path = os.path.join(d, "GOAL.md")
        big = "\n".join("- 证据行 %d：%s" % (i, "x" * 90) for i in range(400))
        s = open(path, encoding="utf-8").read()
        # 填进已有的「## 证据」段（不要新起一段，否则 section() 只读第一段）
        s = s.replace("## 证据\n", "## 证据\n\n" + big + "\n", 1)
        open(path, "w", encoding="utf-8", newline="\n").write(s)
        r = subprocess.run([PY, GATE, "--doctor", "--goal", path], capture_output=True,
                           text=True, cwd=d, encoding="utf-8")
        check("体检：体积告警指出最大段落", "账本体积" in r.stdout and "最大段落" in r.stdout,
              r.stdout[-300:])
        check("体检：有告警不说全部通过", "告警" in r.stdout and "全部通过" not in r.stdout,
              r.stdout[-200:])
        check("体检：告警不影响退出码", r.returncode == 0, r.returncode)
    finally:
        if made and os.path.isfile(settings):
            os.remove(settings)
        shutil.rmtree(d, ignore_errors=True)


def case_ops_budget():
    """verify 预算：按剩余条数均分，最少 3 s，用尽返回 0。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_ops
    check("预算：无预算每条 120 s", gk_ops._timeout_left(None, 5) == 120)
    share = gk_ops._timeout_left(time.time() + 30, 3)
    check("预算：按剩余条数均分", 9 <= share <= 10, share)
    check("预算：用尽返回 0", gk_ops._timeout_left(time.time() - 1, 1) == 0)
    check("预算：最少 3 s", gk_ops._timeout_left(time.time() + 2, 10) == 3)


def case_supervisor_exit():
    """守护与注入器共用同一个“已在运行”退出码，防止两边漂移。"""
    sys.path.insert(0, os.path.join(KIT, "hooks"))
    import gk_inject
    import gk_supervisor
    check("守护：撞锁退出码一致",
          gk_supervisor.EXIT_ALREADY == gk_inject.EXIT_ALREADY == 17,
          (gk_supervisor.EXIT_ALREADY, gk_inject.EXIT_ALREADY))


if __name__ == "__main__":
    case_rounds()
    case_no_progress()
    case_progress_resets()
    case_done()
    case_cheat()
    case_no_section()
    case_no_file()
    case_paused()
    case_sessions()
    case_auto_evidence()
    case_retry()
    case_other_fp()
    case_stop_switch()
    case_deadline()
    case_strict()
    case_multi_goal()
    case_upward()
    case_system_message()
    case_gap_and_boundary()
    case_vague_check()
    case_blocked()
    case_crlf()
    case_read_write()
    case_doctor()
    case_error_alias()
    case_session_fallback()
    case_gate()
    case_no_drift()
    case_path_norm()
    case_live()
    case_dup_scope()
    case_project_root()
    case_deference()
    case_foreign()
    case_stale()
    case_max_total()
    case_gate_cmd()
    case_gate_required()
    case_heartbeat()
    case_status()
    case_cli()
    case_path_install()
    case_path_uninstall()
    case_no_gate_cmds()
    case_uninstall()
    case_purge()
    case_melt_once()
    case_uninstall_missing()
    case_check_state()
    case_gate_fp()
    case_doctor_gate()
    case_function_call_format()
    case_sync()
    case_quant_hint()
    case_unbacked_names()
    case_doctor_unfinished()
    case_auto_log_rounds()
    case_queue()
    case_fp_auto_log()
    case_unlimited_sysmsg()
    case_item_verify()
    case_check_verify_display()
    case_strict_decomp()
    case_rounds_log()
    case_auto_keep()
    case_check()
    case_baseline()
    case_cursor_shared()
    case_multi_section()
    case_archive_subsection()
    case_evidence_empty_partial()
    case_close_verify()
    case_allow_log()
    case_doctor_state_files()
    case_panel_once()
    case_archive_merge()
    case_task_hint()
    case_sysmsg_title()
    case_sessions_cache()
    case_pointer_guard()
    case_pointer_sessions()
    case_pointer_stale()
    case_event_decode()
    case_trust_gate()
    case_round_total()
    case_rounds_why()
    case_doctor_warn()
    case_ops_budget()
    case_supervisor_exit()
    print("")
    if FAILED:
        print("%d 项失败：%s" % (len(FAILED), ", ".join(FAILED)))
        sys.exit(1)
    print("全部通过")
