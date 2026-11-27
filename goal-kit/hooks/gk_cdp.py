# -*- coding: utf-8 -*-
"""极小 CDP 客户端：只用标准库连本机 Chrome DevTools Protocol。

用途：给 `goalkit inject` 提供 Runtime.evaluate 能力。
约束：只连 127.0.0.1；不做持久化；失败即抛 CDPError，由调用方决定是否降级。

WebSocket 部分只实现需要的子集：客户端掩码、文本/二进制帧、分片、ping/pong、close。
"""

import base64
import json
import os
import socket
import struct
import urllib.request

import gk_consts
from gk_log import swallow


class CDPError(RuntimeError):
    pass


def _http_json(port, path, timeout=5):
    url = "http://127.0.0.1:%d%s" % (port, path)
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def targets(port=gk_consts.CDP_PORT):
    return _http_json(port, "/json/list")


def pages(port=gk_consts.CDP_PORT):
    """所有可注入的 WorkBuddy 页面（多窗口各一条）；跳过设置工具窗与 devtools。"""
    out = [t for t in targets(port) if t.get("type") == "page"]
    out = [t for t in out if "WorkBuddy" in (t.get("title") or "")]
    out = [t for t in out if "windowKind=settings" not in (t.get("url") or "")]
    return out


def pick_page(port=gk_consts.CDP_PORT):
    ps = pages(port)
    if not ps:
        raise CDPError("没有可注入的页面")
    return ps[0]


class _WS:
    def __init__(self, url, timeout=8):
        if not url.startswith("ws://"):
            raise CDPError("只支持 ws://")
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host or "127.0.0.1", int(port or 80)), timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (path, hostport, key))
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CDPError("握手被关闭")
            buf += chunk
        head = buf.split(b"\r\n\r\n", 1)[0].decode("latin1")
        if " 101 " not in head.split("\r\n")[0]:
            raise CDPError("握手失败：%s" % head.split("\r\n")[0])
        self.buf = buf.split(b"\r\n\r\n", 1)[1]
        self.msgid = 0

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self.buf)))
            if not chunk:
                raise CDPError("连接已关闭")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _frame(self, opcode, payload=b""):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + masked)

    def send_text(self, text):
        self._frame(0x1, text.encode("utf-8"))

    def recv_text(self):
        data = b""
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            masked, n = b2 & 0x80, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            mask = self._read(4) if masked else b""
            payload = self._read(n)
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if opcode == 0x9:
                self._frame(0xA, payload)
                continue
            if opcode == 0x8:
                raise CDPError("服务端关闭")
            if opcode == 0xA:
                continue
            data += payload
            if fin:
                return data.decode("utf-8", errors="replace")

    def close(self):
        try:
            self._frame(0x8, b"")
        except Exception as _e:
            swallow("gk_cdp:128", _e)
        try:
            self.sock.close()
        except Exception as _e:
            swallow("gk_cdp:132", _e)


class CDP:
    def __init__(self, port=gk_consts.CDP_PORT, timeout=8, target=None):
        self.port = port
        self.page = target or pick_page(port)
        self.ws = _WS(self.page.get("webSocketDebuggerUrl"), timeout=timeout)

    def call(self, method, params=None, timeout=8):
        self.ws.msgid += 1
        mid = self.ws.msgid
        self.ws.send_text(json.dumps({"id": mid, "method": method, "params": params or {}}))
        self.ws.sock.settimeout(timeout)
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError("%s: %s" % (method, msg["error"].get("message")))
                return msg.get("result", {})

    def eval(self, expression, await_promise=False, timeout=8):
        res = self.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
        }, timeout=timeout)
        if res.get("exceptionDetails"):
            raise CDPError(res["exceptionDetails"].get("text") or "JS 异常")
        return res.get("result", {}).get("value")

    def close(self):
        self.ws.close()
