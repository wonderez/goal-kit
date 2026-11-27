# -*- coding: utf-8 -*-
"""把目标进度嵌进 WorkBuddy 的输入框工具栏（CDP 运行时注入）。

参考 WorkDaddy 的思路：不改进程、不改安装包，用本机调试端口连渲染进程，
Runtime.evaluate 挂一个自己的 DOM 节点。这里只做只读展示，不碰宿主与其它插件的节点。

  goalkit inject                # 注入并每 3 秒刷新
  goalkit inject --once         # 注入一次就退出（调试）
  goalkit inject --remove       # 移除注入的节点
  goalkit inject --port 9222

前置：WorkBuddy 以 --remote-debugging-port=9222 启动（WorkDaddy 启动器会带）。
端口不在就报错退出，底部窄条仍然是兜底。
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from gk_cdp import CDP, CDPError
from gk_panel import collect, load_config, log_error

CIRC = 37.699  # 2πr, r=6

BOOT = r"""
(() => {
  if (window.__gksGoal) { window.__gksGoal.mount(); return 'exists'; }
  const CHIP = 'gks-goal-chip';
  const style = document.createElement('style');
  style.id = 'gks-goal-style';
  style.textContent = `
  .gks-chip{display:none;align-items:center;gap:6px;height:26px;padding:0 9px;margin-left:6px;
    border-radius:8px;border:1px solid rgba(255,255,255,.10);background:rgba(255,255,255,.05);
    color:#d6d6dc;font:12px/1 -apple-system,"Microsoft YaHei UI",sans-serif;white-space:nowrap;
    user-select:none;cursor:default;flex:0 0 auto}
  .gks-chip:hover{background:rgba(255,255,255,.09);border-color:rgba(255,255,255,.16)}
  .gks-ring{width:14px;height:14px;display:inline-flex;flex:0 0 14px}
  .gks-ring svg{width:14px;height:14px;transform:rotate(-90deg)}
  .gks-track{fill:none;stroke:rgba(255,255,255,.18);stroke-width:2}
  .gks-arc{fill:none;stroke:#7cc4a4;stroke-width:2;stroke-linecap:round;
    stroke-dasharray:37.699;stroke-dashoffset:37.699;transition:stroke-dashoffset .4s}
  .gks-pop{position:fixed;z-index:2147483000;width:332px;padding:10px 12px;border-radius:10px;
    background:#1c1c20;border:1px solid rgba(255,255,255,.12);box-shadow:0 12px 32px rgba(0,0,0,.45);
    color:#e6e6ea;font:12px/1.5 -apple-system,"Microsoft YaHei UI",sans-serif;display:none}
  .gks-pop h4{margin:0 0 4px;font-size:12px;font-weight:600;color:#f0f0f4;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .gks-pop .gks-meta{color:#8f8f98;font-size:11px;margin-bottom:8px}
  .gks-pop ul{list-style:none;margin:0;padding:0;max-height:220px;overflow:auto}
  .gks-pop li{display:flex;gap:6px;padding:2px 0;color:#c9c9d1;min-width:0}
  .gks-pop li .gks-t{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .gks-pop li .gks-mark{width:14px;flex:0 0 14px;color:#6f6f78;text-align:center}
  .gks-pop li.done .gks-mark{color:#7cc4a4}
  .gks-pop li.done .gks-t{color:#8b8b94;text-decoration:line-through}
  .gks-pop .gks-sep{height:1px;background:rgba(255,255,255,.08);margin:8px 0}
  `;
  document.head.appendChild(style);

  const el = document.createElement('div');
  el.id = CHIP;
  el.className = 'gks-chip';
  el.innerHTML = '<span class="gks-ring"><svg viewBox="0 0 16 16">'
    + '<circle class="gks-track" cx="8" cy="8" r="6"></circle>'
    + '<circle class="gks-arc" cx="8" cy="8" r="6"></circle></svg></span>'
    + '<span class="gks-txt"></span>';

  const pop = document.createElement('div');
  pop.className = 'gks-pop';
  document.body.appendChild(pop);

  const mount = () => {
    const left = document.querySelector('.cr-input-toolbar__left')
      || document.querySelector('.cr-input-toolbar');
    if (left && !left.contains(el)) left.appendChild(el);
  };
  mount();
  const mo = new MutationObserver(() => { if (!document.getElementById(CHIP)) mount(); });
  mo.observe(document.body, { childList: true, subtree: true });

  let data = null;
  let hideTimer = 0;

  const render = () => {
    if (!data || !data.total) { el.style.display = 'none'; return; }
    el.style.display = 'inline-flex';
    el.querySelector('.gks-txt').textContent = data.used + '/' + data.max + ' · ' + data.left + ' 项';
    const arc = el.querySelector('.gks-arc');
    const ratio = Math.max(0, Math.min(1, data.checked / data.total));
    arc.style.strokeDashoffset = String(37.699 * (1 - ratio));
    arc.style.stroke = data.status === 'active' ? '#7cc4a4' : '#8a8a93';
    el.title = '目标：' + data.title;
  };

  const showPop = () => {
    if (!data) return;
    const all = data.items || [];
    const items = all.slice(0, 6).map(it =>
      '<li class="' + (it.done ? 'done' : '') + '"><span class="gks-mark">'
      + (it.done ? '✓' : '○') + '</span><span class="gks-t">' + it.t + '</span></li>').join('')
      + (all.length > 6 ? '<li><span class="gks-mark">…</span><span class="gks-t">还有 '
         + (all.length - 6) + ' 项，见账本</span></li>' : '');
    pop.innerHTML = '<h4>' + data.title + '</h4>'
      + '<div class="gks-meta">第 ' + data.used + ' / ' + data.max + ' 轮 · 已勾 '
      + data.checked + ' / ' + data.total + ' · 证据 ' + data.evidence + ' 条</div>'
      + '<ul>' + items + '</ul>'
      + '<div class="gks-sep"></div>'
      + '<div class="gks-meta" style="margin:0">下一步：' + data.next + '</div>';
    const r = el.getBoundingClientRect();
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 348)) + 'px';
    pop.style.top = Math.max(8, r.top - pop.offsetHeight - 10) + 'px';
    pop.style.display = 'block';
  };
  const hidePop = () => { pop.style.display = 'none'; };

  el.addEventListener('mouseenter', () => { clearTimeout(hideTimer); showPop(); });
  el.addEventListener('mouseleave', () => { hideTimer = setTimeout(hidePop, 150); });
  pop.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  pop.addEventListener('mouseleave', hidePop);
  window.addEventListener('scroll', hidePop, true);

  window.__gksGoal = {
    update(d) { data = d; render(); if (pop.style.display === 'block') showPop(); },
    mount,
    remove() {
      mo.disconnect();
      el.remove(); pop.remove();
      const s = document.getElementById('gks-goal-style'); if (s) s.remove();
      delete window.__gksGoal;
    }
  };
  return 'ok';
})()
"""


def payload(roots):
    snap = collect(roots)
    g = next((x for x in snap["goals"] if x["path"] == snap["driver"]), None)
    if not g:
        return {"total": 0}
    body_items = g.get("items") or []
    return {
        "title": " ".join(g["goal"].split()),
        "used": g["used"],
        "max": g["max_rounds"],
        "checked": g["checked"],
        "total": g["total"],
        "left": max(g["total"] - g["checked"], 0),
        "status": g["status"],
        "evidence": g["evidence"],
        "next": g["next"],
        "items": body_items[:10],
    }


def run(port, roots, interval, once=False):
    try:
        c = CDP(port)
    except Exception as exc:
        print("连不上 CDP（%s）。WorkBuddy 需以 --remote-debugging-port=%d 启动。" % (exc, port))
        return 2
    try:
        boot = c.eval(BOOT)
        log_error("inject: boot=%s port=%d" % (boot, port))
        if once:
            data = payload(roots)
            print(c.eval("window.__gksGoal.update(%s); 'ok'" % json.dumps(data, ensure_ascii=False)))
            return 0
        while True:
            data = payload(roots)
            c.eval("window.__gksGoal.update(%s)" % json.dumps(data, ensure_ascii=False))
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    except CDPError as exc:
        print("注入中断：%s" % exc)
        return 1
    finally:
        try:
            c.eval("window.__gksGoal && window.__gksGoal.remove()")
        except Exception:
            pass
        c.close()
    return 0


def remove(port):
    try:
        c = CDP(port)
        print(c.eval("window.__gksGoal ? (window.__gksGoal.remove(), 'removed') : 'not-injected'"))
        c.close()
    except Exception as exc:
        print("移除失败：%s" % exc)
        return 1
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="goalkit inject")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--watch", action="append", default=[], help="额外扫描目录（可重复）")
    ap.add_argument("--once", action="store_true", help="注入一次后退出")
    ap.add_argument("--remove", action="store_true", help="移除注入的节点")
    args = ap.parse_args(argv)

    if args.remove:
        return remove(args.port)
    roots = [os.getcwd()] + [os.path.abspath(p) for p in args.watch]
    for r in load_config().get("roots", []):
        if r not in roots:
            roots.append(r)
    return run(args.port, roots, max(1.0, args.interval), once=args.once)


if __name__ == "__main__":
    sys.exit(main())
