# -*- coding: utf-8 -*-
"""纯函数单测：不启子进程，直接验证解析、指纹、归档这些最容易回归的地方。"""

import json
import os
import re
import sys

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
