# -*- coding: utf-8 -*-
"""状态与 transcript：锁、读写、增量解析、动作归类、失败指纹。"""

import hashlib
import json
import os
import re
import tempfile
import time

STATE_DIR = ".goal-state"
MAX_READ = 4 * 1024 * 1024
SEEN_KEEP = 400
WRITE_TOOLS = ("write", "edit", "multiedit", "notebookedit", "apply_patch",
               "create", "delete", "remove", "move", "rename")


# ---------- 锁 ----------

def lock(path, timeout=1.0):
    """跨进程互斥。抢不到就放行——宁可丢一次计数，也不要把会话卡死。"""
    lock_path = path + ".lock"
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return lock_path
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock_path) > 10:
                    os.remove(lock_path)
                    continue
            except OSError:
                pass
            if time.time() >= deadline:
                return None
            time.sleep(0.02)
        except OSError:
            return None


def unlock(lock_path):
    if lock_path:
        try:
            os.remove(lock_path)
        except OSError:
            pass


# ---------- 读写 ----------

def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return None


def detect_newline(path):
    try:
        with open(path, "rb") as f:
            chunk = f.read(8192)
        return "\r\n" if b"\r\n" in chunk else "\n"
    except OSError:
        return "\n"


def save_text(path, fm, body):
    nl = detect_newline(path)
    text = "---" + nl + fm.strip("\n") + nl + "---" + nl + body
    folder = os.path.dirname(os.path.abspath(path)) or "."
    held = lock(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".goal-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline=nl) as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        unlock(held)


def load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(path, data):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    held = lock(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".st-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        unlock(held)


def state_path(goal_file, sid):
    safe = re.sub(r"[^0-9A-Za-z._-]", "_", str(sid))[:48] or "default"
    stem = os.path.splitext(os.path.basename(goal_file))[0]
    stem = re.sub(r"[^0-9A-Za-z._-]", "_", stem)[:24] or "goal"
    return os.path.join(os.path.dirname(os.path.abspath(goal_file)), STATE_DIR,
                        "%s.%s.json" % (safe, stem))


def cursor_path(goal_file, transcript):
    """游标按「账本 + transcript」存，不按会话存。

    按会话存会让每个新会话从 0 重扫最近 4 MB，把历史动作记成本轮产出
    （实测 11/11 会话首轮占该会话动作 29–100%，中位 85%）。
    """
    key = hashlib.sha1(os.path.normcase(os.path.abspath(transcript)).encode("utf-8")).hexdigest()[:12]
    return os.path.join(os.path.dirname(os.path.abspath(goal_file)), STATE_DIR,
                        "cursor.%s.json" % key)


def load_cursor(goal_file, transcript):
    if not transcript:
        return {}
    return load_state(cursor_path(goal_file, transcript))


def save_cursor(goal_file, transcript, data):
    if not transcript:
        return
    save_state(cursor_path(goal_file, transcript), data)


# ---------- transcript ----------

def try_fix_mojibake(path):
    """宿主生成项目 slug 时可能把 UTF-8 字节按 GBK 解读（如 作品 → 浣滃搧）；尝试还原。"""
    try:
        return path.encode("gbk").decode("utf-8")
    except Exception:
        return path


def resolve_transcript(path, session_id=""):
    """transcript 可能被清理或路径带 mojibake；依次兜底。"""
    if not path:
        return ""
    if os.path.isfile(path):
        return path
    fixed = try_fix_mojibake(path)
    if fixed != path and os.path.isfile(fixed):
        return fixed
    if session_id:
        base = os.path.join(os.path.expanduser("~"), ".workbuddy", "projects")
        if os.path.isdir(base):
            for folder in os.listdir(base):
                cand = os.path.join(base, folder, str(session_id) + ".jsonl")
                if os.path.isfile(cand):
                    return cand
    return ""


def read_new_lines(path, cursor):
    try:
        size = os.path.getsize(path)
    except OSError:
        return [], cursor
    if size < cursor:
        cursor = 0
    if size - cursor > MAX_READ:
        cursor = max(0, size - MAX_READ)
    try:
        with open(path, "rb") as f:
            f.seek(cursor)
            blob = f.read()
    except OSError:
        return [], cursor
    cut = blob.rfind(b"\n")
    if cut < 0:
        return [], cursor
    chunk = blob[: cut + 1]
    return chunk.decode("utf-8", "replace").splitlines(), cursor + len(chunk)


def absorb(node, events, tool):
    kind = "w" if any(w in tool.lower() for w in WRITE_TOOLS) else "r"
    for key in ("file_path", "notebook_path"):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            events.append(("act", kind + ":" + val.strip()))
    cmd = node.get("command")
    if isinstance(cmd, str) and cmd.strip():
        events.append(("act", "cmd:" + " ".join(cmd.split())[:120]))


def is_error_flag(node):
    """错误标记的别名集中在节点自身与 _meta；providerData.toolResult.rawResponse
    由通用递归自然覆盖（其内部就是 is_error/isError 键），这里不重复判，避免一次失败计两次。"""
    if not isinstance(node, dict):
        return None
    for key in ("is_error", "isError"):
        if node.get(key) is True:
            return True
        if node.get(key) is False:
            return False
    meta = node.get("_meta")
    if isinstance(meta, dict):
        for key in ("is_error", "isError"):
            if meta.get(key) is True:
                return True
            if meta.get(key) is False:
                return False
    return None


def collect_events(node, events):
    if isinstance(node, dict):
        tool = node.get("name") if isinstance(node.get("name"), str) else ""
        # 真实 transcript 的 function_call：arguments 是 JSON 字符串，先归一成 dict
        raw_args = node.get("arguments")
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args)
            except Exception:
                raw_args = None
        payload = None
        for key in ("tool_input", "input", "toolUse", "tool_use", "arguments"):
            val = node.get(key)
            if key == "arguments" and isinstance(raw_args, dict):
                val = raw_args
            if isinstance(val, dict):
                payload = val
                absorb(val, events, tool)
        if payload is not None:
            sig = tool + "|" + json.dumps(payload, sort_keys=True, ensure_ascii=False)
            events.append(("call", hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]))
        flag = is_error_flag(node)
        if flag is True:
            events.append(("err", None))
        elif flag is False:
            events.append(("ok", None))
        for val in node.values():
            collect_events(val, events)
    elif isinstance(node, list):
        for val in node:
            collect_events(val, events)


def scan_transcript(path, limit=MAX_READ):
    """整篇扫一遍（用于体检），返回事件列表。"""
    events = []
    try:
        size = os.path.getsize(path)
    except OSError:
        return events
    start = max(0, size - limit)
    with open(path, "rb") as f:
        f.seek(start)
        blob = f.read()
    text = blob.decode("utf-8", "replace")
    for line in text.splitlines():
        if not any(k in line for k in ("file_path", "notebook_path", "command", "is_error")):
            continue
        try:
            collect_events(json.loads(line), events)
        except Exception:
            continue
    return events


def auto_note(round_no, fresh):
    writes = [a[2:] for a in fresh if a.startswith("w:")]
    reads = [a[2:] for a in fresh if a.startswith("r:")]
    cmds = [a[4:] for a in fresh if a.startswith("cmd:")]
    bits = []
    if writes:
        bits.append("改动 %d 个文件：%s" % (len(writes), "、".join(os.path.basename(f) for f in writes[:3])))
    if reads:
        bits.append("查看 %d 个文件" % len(reads))
    if cmds:
        bits.append("执行 %d 条命令：%s" % (len(cmds), "、".join(c[:40] for c in cmds[:2])))
    return "- [auto] 第 %d 轮 · %s" % (round_no, "；".join(bits) or "无动作")


def tail_record(path):
    """只读最后一行，用于给 allow 记录去重（避免每次 Stop 都追加一条相同的放行原因）。"""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 4096))
            blob = f.read()
    except OSError:
        return {}
    lines = blob.decode("utf-8", "replace").strip().splitlines()
    if not lines:
        return {}
    try:
        return json.loads(lines[-1])
    except Exception:
        return {}


def append_round_log(goal_path, record, dedup_window=0):
    """每轮一行的机读日志：.goal-state/rounds.jsonl。账本里的自动记录是人读摘要。

    dedup_window > 0 时，若与上一条 kind/why 相同且间隔小于窗口，则跳过（用于 allow 记录）。
    """
    path = os.path.join(os.path.dirname(os.path.abspath(goal_path)), STATE_DIR, "rounds.jsonl")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if dedup_window:
        last = tail_record(path)
        same = last.get("kind") == record.get("kind") and last.get("why") == record.get("why")
        if same and 0 <= int(record.get("at", 0)) - int(last.get("at", 0)) < dedup_window:
            return False
    held = lock(path)
    try:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    finally:
        unlock(held)
    return True
