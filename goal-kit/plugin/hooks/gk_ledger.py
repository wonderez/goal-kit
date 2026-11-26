# -*- coding: utf-8 -*-
"""账本解析：frontmatter、段落、勾选项、证据匹配、指纹。

纯函数，不碰文件系统以外的状态，方便单测与复用。
"""

import hashlib
import re

DEFAULT_MAX = 50
DEFAULT_NOPROG = 3
DEFAULT_RETRY = 3

FUZZY = ("做好", "优化", "完善", "满意", "清晰", "合理", "美观", "稳定", "良好",
         "尽快", "适当", "正确", "高质量", "符合预期")
TOKEN_RE = re.compile(r"`([^`]+)`|([A-Za-z0-9_./\\-]+\.[A-Za-z0-9]+)|(\d+(?:\.\d+)?)")
ITEM_OPEN = r"^[ \t]*[-*][ \t]*\[[ \t]\][ \t]*(.+)$"
ITEM_DONE = r"^[ \t]*[-*][ \t]*\[[xX]\][ \t]*(.+)$"


def split_front(text):
    m = re.match(r"^\ufeff?---\r?\n(.*?)\r?\n---\r?\n?(.*)\Z", text, re.S)
    if not m:
        return None, text
    return m.group(1), m.group(2)


def fget(fm, key, default=""):
    m = re.search(r"^" + re.escape(key) + r":[ \t]*(.*)$", fm, re.M)
    if not m:
        return default
    v = m.group(1).strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v or default


def fset(fm, key, value):
    pat = r"^" + re.escape(key) + r":[^\n]*$"
    line = "%s: %s" % (key, value)
    if re.search(pat, fm, re.M):
        return re.sub(pat, lambda _: line, fm, count=1, flags=re.M)
    return fm.rstrip("\n") + "\n" + line


def as_int(value, default):
    try:
        return int(str(value).strip())
    except Exception:
        return default


def section(body, name):
    m = re.search(r"^##[ \t]*" + re.escape(name) + r"[ \t]*\r?\n(.*?)(?=^##[ \t]|\Z)",
                  body, re.M | re.S)
    return m.group(1) if m else ""


def section_prefix(body, prefix):
    """取第一个标题以 prefix 开头的 ## 段，允许「验收项（第一轮）」这类后缀。"""
    m = re.search(r"^##[ \t]*" + re.escape(prefix) + r"[^\n]*\r?\n(.*?)(?=^##[ \t]|\Z)",
                  body, re.M | re.S)
    return m.group(1) if m else ""


def accept_sections(body):
    """「## 验收项」出现几次。>1 说明账本被当日志写，统计会跨段累加。"""
    return len(re.findall(r"^##[ \t]*验收项", body, re.M))


def items_body(body):
    """只统计第一段「## 验收项」；没有该段时退回全文（兼容无标准段的旧账本）。

    历史段（「验收项（第一轮）」）与归档子段（### 验收项）不再计入当前进度。
    """
    seg = section_prefix(body, "验收项")
    return seg if seg.strip() else body


def append_line(body, name, line):
    pat = r"^##[ \t]*" + re.escape(name) + r"[ \t]*\r?\n"
    m = re.search(pat, body, re.M)
    if not m:
        # 追加到文件末尾。旧实现插到首个 ## 之前，会把「自动记录」顶到「验收项」上面
        return body.rstrip("\n") + "\n\n## %s\n\n%s\n" % (name, line)
    start = m.end()
    nxt = re.search(r"^##[ \t]", body[start:], re.M)
    end = start + nxt.start() if nxt else len(body)
    chunk = body[start:end].rstrip("\n")
    merged = (chunk + "\n" + line + "\n\n") if chunk.strip() else ("\n" + line + "\n\n")
    return body[:start] + merged + body[end:]


def fingerprint(body):
    evidence = section(body, "证据")
    if not evidence.strip():
        # 回退到正文时，必须剔除「下一步」与「自动记录」——它们每轮都会被钩子改写，
        # 若计入指纹，空转轮也会被误判成"有进展"，无进展熔断随之失效
        evidence = re.sub(r"^##[ \t]*(?:下一步|自动记录)[ \t]*\r?\n.*?(?=^##[ \t]|\Z)", "", body,
                          flags=re.M | re.S)
    checked = "".join(re.findall(ITEM_DONE, items_body(body), re.M))
    return hashlib.sha1(re.sub(r"\s+", "", evidence + "|" + checked).encode("utf-8")).hexdigest()[:12]


def open_items(body):
    return len(re.findall(r"^[ \t]*[-*][ \t]*\[[ \t]\]", items_body(body), re.M))


def checked_items(body):
    return len(re.findall(r"^[ \t]*[-*][ \t]*\[[xX]\]", items_body(body), re.M))


def evidence_lines(body):
    return len([ln for ln in section(body, "证据").splitlines()
                if re.match(r"^[ \t]*[-*][ \t]+\S", ln)])


def unchecked(body):
    return [i.strip() for i in re.findall(ITEM_OPEN, items_body(body), re.M)]


def checked_list(body):
    return [i.strip() for i in re.findall(ITEM_DONE, items_body(body), re.M)]


def fuzzy_items(body):
    return [i for i in unchecked(body) if any(w in i for w in FUZZY)]


# 全称量词：一条验收项同时覆盖 N 个交付物 = 拆得太粗（提示用，不拦截）
QUANT_RE = re.compile(
    r"全部|所有|每个|每一|任意|一律|都要|均要"
    r"|\d+\s*(?:个|条|篇|期|集|张|台|件|项)\s*(?:都|全部|均)"
    r"|(?:\ball\b|\bevery\b|\bany\b)", re.I)


def quant_items(body):
    """含全称量词的验收项——建议拆成逐条原子项。"""
    out = []
    for i in unchecked(body) + checked_list(body):
        if QUANT_RE.search(i):
            out.append(i[:40])
    return out


def item_tokens(item):
    toks = []
    for m in TOKEN_RE.finditer(item):
        t = next((g for g in m.groups() if g), "").strip()
        if len(t) >= 3 and t not in toks:
            toks.append(t)
    # 优先保留路径 / 文件名（高辨识度），纯数字最后——否则数字噪声会把凭证 token 挤出配额
    def rank(t):
        if "/" in t or "\\" in t:
            return 0
        if "." in t and not t.replace(".", "").isdigit():
            return 1
        return 2
    toks.sort(key=lambda t: (rank(t), -len(t)))
    return toks[:8]


def norm_text(s):
    """路径归一化：统一斜杠、去盘符、小写、压缩重复分隔符。"""
    t = s.replace("\\", "/").lower()
    t = re.sub(r"^[a-z]:/", "", t)
    t = re.sub(r"/+", "/", t)
    return t.strip("./ ")


def token_hit(token, evidence):
    """token 能否在证据里找到：原文 / 归一化 / 文件名 三种判据任一成立。"""
    if token in evidence:
        return True
    nt, nev = norm_text(token), norm_text(evidence)
    if nt and nt in nev:
        return True
    base = nt.rsplit("/", 1)[-1]
    return bool(base) and len(base) >= 4 and base in nev


def unbacked(body):
    """勾选项带可检索标记（反引号 / 文件名 / 数字），但证据里找不到它。"""
    ev = section(body, "证据")
    if not ev.strip():
        return []
    bad = []
    for item in checked_list(body):
        toks = item_tokens(item)
        if toks and not any(token_hit(t, ev) for t in toks):
            bad.append(item[:40])
    return bad


def first_line(body, name, limit=60):
    for ln in section(body, name).splitlines():
        t = ln.strip().lstrip("-* ").strip()
        if not t or (t.startswith("（") and t.endswith("）")):
            continue
        return t[:limit]
    return ""


def task_pairs(body):
    return re.findall(r"^[ \t]*[-*][ \t]*\[(T\d+)\][ \t]*(.+)$", section(body, "任务映射"), re.M)


# ---------- 逐条可执行验收 ----------

VERIFY_RE = re.compile(r"\bverify:\s*(.+)$", re.I)
ITEM_ANY = r"^[ \t]*[-*][ \t]*\[[ xX]\][ \t]*(.+)$"


def verify_items(body):
    """验收项行内 `verify: <命令>` → [{item, cmd, id}]。id 绑定条目与命令，供结果缓存对账。"""
    out = []
    for m in re.finditer(ITEM_ANY, items_body(body), re.M):
        text = m.group(1).strip()
        vm = VERIFY_RE.search(text)
        if not vm:
            continue
        cmd = vm.group(1).strip().strip("`").strip()
        if not cmd:
            continue
        label = text[: vm.start()].strip().rstrip("；;，,")[:40]
        out.append({"item": label, "cmd": cmd,
                    "id": hashlib.sha1((label + "|" + cmd).encode("utf-8")).hexdigest()[:10]})
    return out


def trim_auto_notes(body, keep):
    """自动记录只留最近 keep 行（完整机读日志在 .goal-state/rounds.jsonl）。"""
    pat = r"(^##[ \t]*自动记录[ \t]*\r?\n)(.*?)(?=^##[ \t]|\Z)"
    m = re.search(pat, body, re.M | re.S)
    if not m:
        return body
    lines = m.group(2).splitlines()
    idx = [i for i, ln in enumerate(lines) if ln.strip().startswith("- [auto]")]
    if len(idx) <= keep:
        return body
    drop = set(idx[: len(idx) - keep])
    kept = [ln for i, ln in enumerate(lines) if i not in drop]
    new = "\n".join(kept)
    if m.group(2).endswith("\n\n") and not new.endswith("\n\n"):
        new += "\n"
    return body[: m.start(2)] + new + body[m.end(2):]
