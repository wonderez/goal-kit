# -*- coding: utf-8 -*-
"""目标视图模型：所有展示面（窄条 / 胶囊 / 配置窗预览 / status）共用一套字段与文案。

原则：这里只做"把账本字段翻译成人话"，不做 IO、不判断收口；
判定仍由钩子负责，展示面只读。
"""

GLYPH = {"active": "◐", "pending": "◑", "done": "✓", "paused": "⏸", "blocked": "⛔", "empty": "◌"}


def state_of(goal):
    status = (goal.get("status") or "active").lower()
    if status == "done":
        return "done"
    if status == "paused":
        return "paused"
    if status == "blocked":
        return "blocked"
    if not goal.get("total"):
        return "empty"
    if not goal.get("opened"):
        return "pending"
    return "active"


def view(goal, active_count=1):
    """把 collect() 的一条账本变成展示用字段。

    `round` 是本会话轮次（钩子的 max_rounds 用它）；
    `round_total` 是跨会话累计，展示面统一用后者——否则新会话会把"第 62 轮"显示成"第 1 轮"。
    """
    st = state_of(goal)
    total = int(goal.get("total") or 0)
    checked = int(goal.get("checked") or 0)
    used = int(goal.get("used") or 0)
    total_used = int(goal.get("total_used") or 0)
    cap = int(goal.get("max_rounds") or 0)
    left = max(total - checked, 0)
    return {
        "title": " ".join((goal.get("goal") or "").split()),
        "state": st,
        "glyph": GLYPH.get(st, "◌"),
        "round": used,
        "round_total": max(used, total_used),
        "max_rounds": cap,
        "max_total": int(goal.get("max_total") or 0),
        "checked": checked,
        "total": total,
        "left": left,
        "evidence": int(goal.get("evidence") or 0),
        "next": goal.get("next") or "",
        "items": goal.get("items") or [],
        "segments": int(goal.get("segments") or 1),
        "extra": "+%d" % (active_count - 1) if active_count > 1 else "",
    }


def chip_text(v):
    """输入框胶囊：轮次 + 勾选进度。轮次取累计值。"""
    if v["state"] == "empty":
        return "无验收项"
    return "第 %d 轮 · %d/%d" % (v.get("round_total") or v["round"], v["checked"], v["total"])


def panel_text(v):
    """底部窄条：比胶囊多一个剩余项；多项目时带「全局」。"""
    head = chip_text(v)
    if v["state"] == "active" and v["left"]:
        head += " · %d 待办" % v["left"]
    if v["state"] == "paused":
        head += " · 已暂停"
    elif v["state"] == "blocked":
        head += " · 已阻塞"
    elif v["state"] == "done":
        head += " · 已收口"
    return "%s %s" % (v["glyph"], head)


def meta_line(v):
    cap = "∞" if not v["max_rounds"] else str(v["max_rounds"])
    if v.get("max_total"):
        head = "累计 %d/%d 轮（本会话 %d/%s）" % (v.get("round_total") or 0, v["max_total"],
                                              v["round"], cap)
    elif (v.get("round_total") or 0) > v["round"]:
        head = "累计 %d 轮（本会话 %d/%s）" % (v["round_total"], v["round"], cap)
    elif v["max_rounds"]:
        head = "第 %d / %s 轮" % (v["round"], cap)
    else:
        head = "第 %d 轮" % v["round"]
    parts = [head,
             "已勾 %d / %d" % (v["checked"], v["total"]),
             "证据 %d 条" % v["evidence"]]
    return " · ".join(parts)


def warning(v):
    """需要提醒的账本问题；没有就返回空串。"""
    if v["segments"] > 1:
        return "多段「## 验收项」，先跑 goalkit archive"
    return ""
