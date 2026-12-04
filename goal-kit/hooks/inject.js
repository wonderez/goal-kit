(() => {
  const GKS_V = 4;   // 改了脚本就 +1；版本不同会先卸掉旧实例再装新的，不用刷新页面
  if (window.__gksGoal && window.__gksGoal.v === GKS_V) { window.__gksGoal.mount(); return 'exists'; }
  if (window.__gksGoal) { try { window.__gksGoal.remove(); } catch (e) {} }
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
  .gks-pop{position:fixed;z-index:2147483000;width:388px;padding:10px 12px;border-radius:10px;
    background:#1c1c20;border:1px solid rgba(255,255,255,.12);box-shadow:0 12px 32px rgba(0,0,0,.45);
    color:#e6e6ea;font:12px/1.5 -apple-system,"Microsoft YaHei UI",sans-serif;display:none;
    box-sizing:border-box;overflow:auto}
  .gks-pop h4{margin:0 0 4px;font-size:12px;font-weight:600;color:#f0f0f4;
    white-space:normal;word-break:break-word}
  .gks-pop .gks-meta{color:#8f8f98;font-size:11px;margin-bottom:8px}
  .gks-pop ul{list-style:none;margin:0;padding:0;max-height:46vh;overflow:auto}
  .gks-pop li{display:flex;gap:6px;padding:3px 0;color:#c9c9d1;min-width:0}
  .gks-pop li .gks-mark{width:14px;flex:0 0 14px;color:#6f6f78;text-align:center}
  .gks-pop li.done .gks-mark{color:#7cc4a4}
  .gks-pop li.done .gks-t{color:#8b8b94;text-decoration:line-through}
  .gks-pop li .gks-t{flex:1;min-width:0;white-space:normal;word-break:break-word;line-height:1.45}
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

  window.__gksContext = () => {
    try {
      const anchors = ['.cb-agent-card[class*="_selected"]', '[aria-current="true"]',
                       '.conversation-item--active', '.conversation-item [class*="selected"]'];
      let card = null;
      for (const sel of anchors) {
        for (const c of document.querySelectorAll(sel)) {
          if (c.closest('.collapsible-section')) { card = c; break; }
        }
        if (card) break;
      }
      const lines = card ? (card.innerText || '').trim().split(String.fromCharCode(10)) : [];
      const title = (lines[0] || '').trim();
      const sec = card && card.closest('.collapsible-section');
      let project = '';
      if (sec) {
        const h = sec.querySelector('[class*="header"],[class*="title"]') || sec.firstElementChild;
        project = ((h && h.innerText) || '').trim().split(String.fromCharCode(10))[0].trim();
        if (project === '全部') project = '';
      }
      // 会话 ID：侧栏卡片挂在 [data-conversation-id] 容器里；它就是 transcript 文件名，
      // 也是钩子的 session_id。多窗口各读各的，不再靠全局指针猜。
      let conversationId = '';
      if (card) {
        const box = card.closest('[data-conversation-id]') || card.querySelector('[data-conversation-id]');
        if (box) conversationId = box.getAttribute('data-conversation-id') || '';
      }
      return { project: project, title: title, conversationId: conversationId };
    } catch (e) { return { project: '', title: '', conversationId: '' }; }
  };
  window.__gksProject = () => window.__gksContext().project;

  let data = null;
  let hideTimer = 0;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  const fillPop = () => {
    if (!data) return;
    const items = (data.items || []).map(it =>
      '<li class="' + (it.done ? 'done' : '') + '"><span class="gks-mark">'
      + (it.done ? '✓' : '○') + '</span><span class="gks-t">' + esc(it.t) + '</span></li>').join('');
    pop.innerHTML = '<h4>' + esc(data.title) + '</h4>'
      + '<div class="gks-meta">' + esc(data.meta) + '</div>'
      + '<ul>' + items + '</ul>'
      + (data.next ? '<div class="gks-sep"></div><div class="gks-meta" style="margin:0">下一步：'
         + esc(data.next) + '</div>' : '');
  };

  const showPop = () => {
    if (!data || !data.total) return;
    fillPop();
    pop.style.display = 'block';
    const r = el.getBoundingClientRect();
    pop.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 404)) + 'px';
    pop.style.top = 'auto';
    pop.style.bottom = (window.innerHeight - r.top + 8) + 'px';
    pop.style.maxHeight = Math.max(160, r.top - 12) + 'px';
  };
  const hidePop = () => { pop.style.display = 'none'; };

  el.addEventListener('mouseenter', () => { clearTimeout(hideTimer); showPop(); });
  el.addEventListener('mouseleave', () => { hideTimer = setTimeout(hidePop, 150); });
  pop.addEventListener('mouseenter', () => clearTimeout(hideTimer));
  pop.addEventListener('mouseleave', hidePop);
  window.addEventListener('scroll', hidePop, true);

  window.__gksGoal = {
    v: GKS_V,
    update(d) {
      data = d;
      if (!d || !d.total) { el.style.display = 'none'; hidePop(); return; }
      el.style.display = 'inline-flex';
      el.querySelector('.gks-txt').textContent = d.chip || '';
      const arc = el.querySelector('.gks-arc');
      const ratio = Math.max(0, Math.min(1, d.checked / d.total));
      arc.style.strokeDashoffset = String(37.699 * (1 - ratio));
      arc.style.stroke = d.status === 'active' ? '#7cc4a4' : '#8a8a93';
      if (pop.style.display === 'block') fillPop();
    },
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
