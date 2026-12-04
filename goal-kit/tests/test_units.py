# -*- coding: utf-8 -*-
"""纯函数单测：不启子进程，直接验证解析、指纹、归档这些最容易回归的地方。"""

import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "hooks"))

import gk_archive  # noqa: E402
import gk_ledger as L  # noqa: E402


def ledger(items, evidence="", archive=""):
    return (
        "---\ngoal: t\nstatus: active\n---\n\n"
        "## 验收项\n\n%s\n\n"
        "## 证据\n\n%s\n\n"
        "## 归档\n\n%s\n" % (items, evidence, archive)
    )


@pytest.mark.parametrize("body,checked", [
    ("- [x] a\n- [ ] b", 1),
    ("- [X] a", 1),
    ("* [x] a\n  - [ ] b", 1),
    ("普通文本", 0),
])
def test_checked_counts(body, checked):
    assert L.checked_items(body) == checked


def test_items_body_scopes_to_first_section():
    """第二个「验收项」段与归档子段不计入当前进度。"""
    text = ledger("- [ ] 当前 A",
                  archive="### 验收项（旧）\n\n- [x] 旧 B\n\n## 验收项（第二轮）\n\n- [x] 旧 C\n")
    assert L.accept_sections(L.split_front(text)[1]) == 2
    body = L.split_front(text)[1]
    assert L.open_items(body) == 1
    assert L.checked_items(body) == 0

    single = ledger("- [ ] 当前 A", archive="### 验收项（旧）\n\n- [x] 旧 B\n")
    assert L.accept_sections(L.split_front(single)[1]) == 1
    assert L.checked_items(L.split_front(single)[1]) == 0


def test_fingerprint_stable_and_ignores_auto_notes():
    body = L.split_front(ledger("- [x] a", "- 凭证：`pytest -q` 12 passed"))[1]
    a = L.fingerprint(body)
    assert a == L.fingerprint(body)
    assert a != L.fingerprint(body.replace("12 passed", "13 passed"))
    # 没有证据段时，自动记录/下一步的变化不应改变指纹（否则熔断失效）
    no_ev = L.split_front(ledger("- [x] a"))[1].replace("## 证据", "## 其他")
    no_ev += "\n## 自动记录\n\n- [auto] 第 1 轮 · 无动作\n\n## 下一步\n\n- 做别的\n"
    assert L.fingerprint(no_ev) == L.fingerprint(no_ev.replace("无动作", "改动 1 个文件"))


def test_token_hit_normalizes_paths():
    ev = "输出：C:/proj/dist/app.js 182 KB"
    assert L.token_hit("C:\\proj\\dist\\app.js", ev)
    assert L.token_hit("app.js", ev)
    assert not L.token_hit("other.ts", ev)


def test_unbacked_flags_missing_evidence():
    body = L.split_front(ledger("- [x] `dist/app.js` 小于 200 KB", "- `README.md` 已更新"))[1]
    assert L.unbacked(body) == ["`dist/app.js` 小于 200 KB"]


def test_archive_merge_is_idempotent():
    text = (
        "---\ngoal: t\nstatus: active\n---\n\n"
        "## 验收项（第一轮）\n\n- [x] A\n\n"
        "## 验收项（第二轮）\n\n- [ ] B\n\n说明一句\n"
    )
    once, rep = gk_archive.merge_text(text)
    assert rep["changed"] and len(gk_archive.find_sections(once)) == 1
    twice, rep2 = gk_archive.merge_text(once)
    assert not rep2["changed"]
    assert twice == once


def test_archive_keeps_item_count():
    text = (
        "---\ngoal: t\nstatus: active\n---\n\n"
        "## 验收项\n\n- [x] A\n- [ ] B\n\n"
        "## 验收项（第二轮）\n\n- [x] C\n"
    )
    new, _ = gk_archive.merge_text(text)
    assert new.count("- [") == 3
    assert "C" in new


def test_version_consistent():
    """版本只应有一处真相：pyproject、plugin.json、README 三处必须一致。"""
    root = os.path.dirname(HERE)
    py = re.search(r'^version\s*=\s*"([^"]+)"',
                   open(os.path.join(root, "pyproject.toml"), encoding="utf-8").read(), re.M).group(1)
    plugin = json.load(open(os.path.join(root, "plugin", ".codebuddy-plugin", "plugin.json"),
                            encoding="utf-8"))["version"]
    readme = re.search(r"当前版本 ([0-9.]+)",
                       open(os.path.join(root, "README.md"), encoding="utf-8").read()).group(1)
    assert py == plugin == readme, (py, plugin, readme)


# ---------- panel（B/C 的数据层） ----------

def _write_goal(folder, status="active", items=("- [ ] 页面 A", "- [x] 页面 B"), goal="把页面抽成组件"):
    os.makedirs(folder, exist_ok=True)
    text = (
        "---\ngoal: %s\nstatus: %s\nmax_rounds: 20\nused: 3\n---\n\n"
        "## 验收项\n\n%s\n\n## 下一步\n\n- 继续页面 C\n" % (goal, status, "\n".join(items))
    )
    path = os.path.join(folder, "GOAL.md")
    open(path, "w", encoding="utf-8", newline="\n").write(text)
    return path


def test_panel_collect(tmp_path):
    import gk_panel
    p = _write_goal(str(tmp_path))
    snap = gk_panel.collect([str(tmp_path)])
    g = snap["goals"][0]
    assert g["path"] == os.path.abspath(p)
    assert (g["opened"], g["checked"], g["total"]) == (1, 1, 2)
    assert g["next"] == "继续页面 C"
    assert snap["driver"] == os.path.abspath(p)
    head, extra = gk_panel.strip_text(snap)
    assert head.startswith("◐ ") and "第 3 轮" in head and "1/2" in head
    assert extra == ""


def test_panel_multi_goal(tmp_path):
    import gk_panel
    a = _write_goal(str(tmp_path / "a"), goal="目标 A")
    b = _write_goal(str(tmp_path / "b"), goal="目标 B")
    done = _write_goal(str(tmp_path / "c"), status="done", goal="目标 C")
    snap = gk_panel.collect([str(tmp_path / "a"), str(tmp_path / "b"), str(tmp_path / "c")])
    assert len(snap["goals"]) == 3
    assert snap["active"] == 2
    assert snap["driver"] in (os.path.abspath(a), os.path.abspath(b))
    head, extra = gk_panel.strip_text(snap)
    assert extra == "+1"


def test_panel_done_and_pending(tmp_path):
    import gk_panel
    _write_goal(str(tmp_path / "d"), status="done", goal="已完目标")
    snap = gk_panel.collect([str(tmp_path / "d")])
    head, _ = gk_panel.strip_text(snap)
    assert head.startswith("✓ ") and "已收口" in head

    _write_goal(str(tmp_path / "e"), items=("- [x] 只此一条",), goal="待收口目标")
    snap = gk_panel.collect([str(tmp_path / "e")])
    head, _ = gk_panel.strip_text(snap)
    assert head.startswith("◑ ") and "待收口" in head


def test_panel_should_show(tmp_path):
    import gk_panel
    _write_goal(str(tmp_path / "a"), status="active")
    assert gk_panel.should_show(gk_panel.collect([str(tmp_path / "a")]))
    _write_goal(str(tmp_path / "d"), status="done")
    assert not gk_panel.should_show(gk_panel.collect([str(tmp_path / "d")]))


def test_panel_startup_script(tmp_path):
    import gk_panel
    s = gk_panel.startup_script(r"C:\py\pythonw.exe", r"C:\k\gk_panel.py")
    assert s.startswith("@echo off")
    assert "pythonw.exe" in s and 'gk_panel.py" --auto' in s
    assert s.isascii(), "启动脚本必须是纯 ASCII，中文目录走配置文件"


def test_write_startup_merges_config(tmp_path, monkeypatch):
    import gk_panel
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(gk_panel, "_script", lambda: r"C:\kit\gk_panel.py")
    monkeypatch.setattr(gk_panel, "_pythonw", lambda: r"C:\py\pythonw.exe")
    gk_panel.save_config({"roots": ["old"], "taskbar": False, "poll": 7})
    proj = str(tmp_path / "proj")
    os.makedirs(proj, exist_ok=True)
    gk_panel.write_startup([proj])
    cfg = gk_panel.load_config()
    assert cfg["roots"] == [proj]
    assert cfg["panel"]["taskbar"] is False and cfg["panel"]["poll"] == 7, "写启动项不能吞掉其它配置键"
    cmd = os.path.join(gk_panel.startup_dir(), "goalkit-panel.cmd")
    assert os.path.isfile(cmd)
    assert open(cmd, "rb").read().decode("ascii").count("--auto") == 1


def test_strip_parts_states(tmp_path):
    import gk_panel
    _write_goal(str(tmp_path / "a"), goal="进行中目标")
    parts = gk_panel.strip_parts(gk_panel.collect([str(tmp_path / "a")]))
    assert parts["state"] == "active"
    assert parts["chip"] == "第 3 轮 · 1/2"
    assert parts["title"] == "进行中目标"

    _write_goal(str(tmp_path / "b"), status="done", items=("- [x] 唯一项",), goal="已完成目标")
    parts = gk_panel.strip_parts(gk_panel.collect([str(tmp_path / "b")]))
    assert parts["state"] == "done" and parts["chip"] == "第 3 轮 · 1/1"

    _write_goal(str(tmp_path / "c"), items=("- [x] 唯一项",), goal="待收口目标")
    parts = gk_panel.strip_parts(gk_panel.collect([str(tmp_path / "c")]))
    assert parts["state"] == "pending" and parts["chip"] == "第 3 轮 · 1/1"


# ---------- inject（CDP 注入的数据层） ----------

def test_inject_payload(monkeypatch):
    import gk_inject
    fake = {"goals": [{"path": "p", "goal": " 目标 A ", "used": 3, "max_rounds": 20,
                       "checked": 2, "total": 5, "status": "active", "evidence": 4,
                       "next": "继续", "items": [{"t": "a", "done": True}]}],
            "driver": "p", "active": 1}
    monkeypatch.setattr(gk_inject, "collect", lambda roots: fake)
    d = gk_inject.payload(["x"])
    assert d["title"] == "目标 A" and d["chip"] == "第 3 轮 · 2/5"
    monkeypatch.setattr(gk_inject, "collect", lambda roots: {"goals": [], "driver": None, "active": 0})
    assert gk_inject.payload(["x"])["total"] == 0


def test_cdp_pick_page(monkeypatch):
    import gk_cdp
    monkeypatch.setattr(gk_cdp, "targets", lambda port=9222: [
        {"type": "page", "title": "设置", "url": "file:///x?windowKind=settings"},
        {"type": "page", "title": "WorkBuddy", "url": "file:///index.html"},
        {"type": "other", "title": "WorkBuddy", "url": "ws://x"},
    ])
    assert gk_cdp.pick_page()["title"] == "WorkBuddy"


def test_inject_only_active(monkeypatch):
    import gk_inject
    base = {"path": "p", "goal": "g", "used": 1, "max_rounds": 20, "checked": 1,
            "total": 3, "evidence": 1, "next": "n", "items": []}
    for st in ("done", "paused", "blocked"):
        fake = {"goals": [dict(base, status=st)], "driver": "p", "active": 1}
        monkeypatch.setattr(gk_inject, "collect", lambda roots, f=fake: f)
        assert gk_inject.payload(["x"])["total"] == 0, st
    fake = {"goals": [dict(base, status="active")], "driver": "p", "active": 1}
    monkeypatch.setattr(gk_inject, "collect", lambda roots, f=fake: f)
    assert gk_inject.payload(["x"])["total"] == 3


def test_find_project(tmp_path):
    import gk_inject
    gk_inject._FIND_CACHE.clear()
    deep = tmp_path / "a" / "b" / "myproj"
    deep.mkdir(parents=True)
    assert gk_inject.find_project("myproj", [str(tmp_path)]) == str(deep)
    assert gk_inject.find_project("missing", [str(tmp_path)]) is None


def test_items_strip_verify(tmp_path):
    import gk_panel
    _write_goal(str(tmp_path), items=("- [ ] 做 A verify: node -e \"x\"",))
    g = gk_panel.collect([str(tmp_path)])["goals"][0]
    assert g["items"][0]["t"] == "做 A"


def test_config_v2_migrates(tmp_path, monkeypatch):
    import gk_panel
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    gk_panel.save_config({"roots": ["D:/x"], "taskbar": False, "poll": "9s"})
    cfg = gk_panel.load_config()
    assert cfg["version"] == 2
    assert cfg["roots"] == ["D:/x"]
    assert cfg["panel"]["taskbar"] is False and cfg["panel"]["poll"] == 9
    gk_panel.save_config({"roots": ["D:/x"], "panel": {"poll": 999}})
    assert gk_panel.load_config()["panel"]["poll"] == 30


def test_view_states(tmp_path):
    import gk_view
    base = {"goal": "标题", "used": 2, "max_rounds": 10, "checked": 1, "total": 3,
            "opened": 2, "evidence": 4, "next": "n", "items": [], "segments": 1}
    v = gk_view.view(dict(base, status="paused"))
    assert v["state"] == "paused" and "已暂停" in gk_view.panel_text(v)
    v = gk_view.view(dict(base, status="active", checked=0, total=0, opened=0))
    assert v["state"] == "empty" and gk_view.chip_text(v) == "无验收项"
    v = gk_view.view(dict(base, status="active"), active_count=3)
    assert v["extra"] == "+2"


def _session_file(home, slug, name, title, cwd):
    d = home / ".workbuddy" / "projects" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / (name + ".jsonl")).write_text(
        json.dumps({"type": "x", "aiTitle": title, "cwd": str(cwd)}, ensure_ascii=False) + "\n",
        encoding="utf-8")


def test_sessions_resolve(tmp_path, monkeypatch):
    import gk_sessions
    home = tmp_path / "home"
    proj = tmp_path / "projA"
    proj.mkdir(parents=True)
    _session_file(home, "slug", "s1", "会话 A", proj)
    monkeypatch.setenv("GOALKIT_PROJECTS", str(home / ".workbuddy" / "projects"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    gk_sessions._CACHE.update({"at": 0.0, "files": {}})
    cwd, src = gk_sessions.resolve("会话 A")
    assert src == "session"
    assert os.path.normcase(cwd) == os.path.normcase(str(proj))


def test_sessions_disambiguate_by_project(tmp_path, monkeypatch):
    import gk_sessions
    home = tmp_path / "home"
    a = tmp_path / "alpha"; b = tmp_path / "beta"
    a.mkdir(); b.mkdir()
    _session_file(home, "s1", "one", "同名会话", a)
    _session_file(home, "s2", "two", "同名会话", b)
    monkeypatch.setenv("GOALKIT_PROJECTS", str(home / ".workbuddy" / "projects"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    gk_sessions._CACHE.update({"at": 0.0, "files": {}})
    cwd, _ = gk_sessions.resolve("同名会话", "beta")
    assert os.path.normcase(cwd) == os.path.normcase(str(b))


def test_remember_cwd(tmp_path, monkeypatch):
    import goal_gate
    monkeypatch.setenv("GOALKIT_HOME", str(tmp_path / ".workbuddy"))
    proj = tmp_path / "demo" / "proj"
    proj.mkdir(parents=True)
    goal_gate.remember_cwd({"cwd": str(proj)}, "sid-x")
    p = tmp_path / ".workbuddy" / "goalkit-current.sid-x.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    assert d["cwd"] == str(proj) and d["ts"] > 0 and d["sid"] == "sid-x"
    # 不再产生全局指针文件
    assert not (tmp_path / ".workbuddy" / "goalkit-current.json").exists()


def test_remember_cwd_skips_missing(tmp_path, monkeypatch):
    """没有 cwd / 没有 sid / 路径不存在，一律不写。"""
    import goal_gate
    home = tmp_path / ".workbuddy"
    monkeypatch.setenv("GOALKIT_HOME", str(home))
    goal_gate.remember_cwd({}, "sid-x")
    goal_gate.remember_cwd({"cwd": "   "}, "sid-x")
    goal_gate.remember_cwd({"cwd": str(tmp_path / "nope")}, "sid-x")
    goal_gate.remember_cwd({"cwd": str(tmp_path)}, "")
    assert not (home / "goalkit-current.sid-x.json").exists()
    assert not (home / "goalkit-current.json").exists()


def test_resolve_prefers_pointer(tmp_path, monkeypatch):
    import time
    import gk_inject
    monkeypatch.setattr(gk_inject.lc, "HOME", str(tmp_path))
    monkeypatch.setenv("GOALKIT_PROJECTS", str(tmp_path / "projects"))
    proj = tmp_path / "A"
    proj.mkdir()
    p = tmp_path / "goalkit-current.sid1.json"     # lc.HOME 就是 ~/.workbuddy 这一层
    p.write_text(json.dumps({"cwd": str(proj), "ts": time.time(), "sid": "sid1"}), encoding="utf-8")
    assert gk_inject.pointer_state("sid1") == (str(proj), False)
    # 别的会话读不到这个指针（多窗口互不覆盖）
    assert gk_inject.pointer_state("sid2") == (None, False)
    assert gk_inject.resolve_dir(
        {"conversation_id": "sid1", "title": "whatever", "project": ""}, []) == (str(proj), "current")
    # 指针过期且没有 transcript：隐藏，不猜侧栏
    p.write_text(json.dumps({"cwd": str(proj), "ts": time.time() - 99999}), encoding="utf-8")
    assert gk_inject.resolve_dir(
        {"conversation_id": "sid1", "title": "whatever", "project": "x"}, []) == (None, "miss")


def test_resolve_sid_reads_transcript(tmp_path, monkeypatch):
    """会话 ID → transcript 里的 cwd（钩子没写指针时也能定位）。"""
    import gk_sessions
    proj = tmp_path / "B"
    proj.mkdir()
    home = tmp_path / "home"
    d = home / ".workbuddy" / "projects" / "slug"
    d.mkdir(parents=True)
    (d / "abc.jsonl").write_text(
        json.dumps({"aiTitle": "t", "cwd": str(proj)}, ensure_ascii=False) + "\n", encoding="utf-8")
    monkeypatch.setenv("GOALKIT_PROJECTS", str(home / ".workbuddy" / "projects"))
    gk_sessions._CACHE.update({"at": 0.0, "files": {}, "index": {}, "by_sid": {}})
    cwd, src = gk_sessions.resolve_sid("abc")
    assert src == "session-id"
    assert os.path.normcase(cwd) == os.path.normcase(str(proj))


def test_fix_path_mojibake(tmp_path):
    """宿主把 UTF-8 路径按 GBK 解码的经典 mojibake，能救回来。"""
    import gk_consts
    real = tmp_path / "作品"
    real.mkdir()
    try:
        bad = str(real).encode("utf-8").decode("gbk")
    except UnicodeDecodeError:
        pytest.skip("本机代码页复现不了这段 mojibake")
    assert gk_consts.fix_path(bad) == str(real)
    assert gk_consts.fix_path(str(real)) == str(real)
    assert gk_consts.fix_path("") == ""


# ---------- 生命周期：pid 复用防护 ----------

def test_lifecycle_rejects_stale_or_legacy_pid(tmp_path, monkeypatch):
    import gk_lifecycle as lc
    monkeypatch.setattr(lc, "HOME", str(tmp_path))
    # 旧格式（纯数字）无法校验：清文件、不杀进程（这里拿自己的 pid 冒充，杀了测试就挂了）
    lc.pid_path("x")
    path = lc.pid_path("x")
    open(path, "w", encoding="utf-8").write(str(os.getpid()))
    assert lc.read_pid("x") is None
    assert not os.path.exists(path)
    # 创建时间对不上：同样拒绝
    import json as _json
    open(path, "w", encoding="utf-8").write(_json.dumps({"pid": os.getpid(), "ct": 1}))
    assert lc.read_pid("x") is None
    assert not os.path.exists(path)


def test_lifecycle_stop_kills_matching_child(tmp_path, monkeypatch):
    if os.name != "nt":
        return
    import subprocess
    import json as _json
    import gk_lifecycle as lc
    monkeypatch.setattr(lc, "HOME", str(tmp_path))
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ct = lc._creation_time(p.pid)
        assert ct is not None
        open(lc.pid_path("t"), "w", encoding="utf-8").write(_json.dumps({"pid": p.pid, "ct": ct}))
        assert lc.read_pid("t") == p.pid
        assert lc.stop("t") is True
        p.wait(timeout=10)
        assert p.poll() is not None
    finally:
        if p.poll() is None:
            p.kill()


def test_config_cache_sees_external_change(tmp_path, monkeypatch):
    import gk_config
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    gk_config._CACHE.update({"key": None, "cfg": None})
    gk_config.save_config({"roots": ["D:/a"]})
    assert gk_config.load_config()["roots"] == ["D:/a"]
    cfg = gk_config.load_config()
    cfg["roots"].append("mutated")          # 返回的是深拷贝
    assert gk_config.load_config()["roots"] == ["D:/a"]
    os.remove(gk_config.config_path())
    assert gk_config.load_config()["roots"] == []


def test_version_single_source():
    import json as _json
    import re
    import gk_version
    pyproject = open("pyproject.toml", encoding="utf-8").read()
    assert 'version = "%s"' % gk_version.__version__ in pyproject
    plugin = _json.load(open("plugin/.codebuddy-plugin/plugin.json", encoding="utf-8"))
    assert plugin["version"] == gk_version.__version__


def test_inject_js_is_escaped_and_valid():
    js = open("hooks/inject.js", encoding="utf-8").read()
    assert "const esc = " in js and "esc(it.t)" in js and "esc(data.title)" in js
    assert "GKS_V" in js, "脚本要带版本号，升级时才能替换页面里的旧实例"
    assert "' + it.t + '" not in js
    node = shutil.which("node")
    if node:
        r = subprocess.run([node, "--check", "hooks/inject.js"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_write_startup_crlf(tmp_path, monkeypatch):
    """自启 .cmd 只能是 CRLF，不能出现 \r\r\n（cmd 会把多余回车带进命令）。"""
    import gk_lifecycle as lc
    monkeypatch.setattr(lc, "startup_dir", lambda: str(tmp_path))
    p = lc.write_startup("demo", "C:/py/pythonw.exe", "C:/a/gk.py")
    b = open(p, "rb").read()
    assert b.count(b"\r\n") == 2
    assert b"\r\r\n" not in b
    assert b.startswith(b"@echo off\r\n")
