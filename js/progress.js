/* ==========================================================================
   顶部阅读进度条 · 零依赖
   --------------------------------------------------------------------------
   滚动到哪儿，页面顶端那条线就走到哪儿。整页读完走满 100%。
   页面内容是异步渲染的，所以高度变化（ResizeObserver + 图片加载）也要重算。
   ========================================================================== */
(function () {
  'use strict';
  if (window.__readProgress) return;
  window.__readProgress = 1;

  var bar = null, frame = 0, lastPct = -1;

  function mount() {
    if (bar || !document.body) return bar;
    bar = document.createElement('div');
    bar.className = 'read-progress';
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-label', '阅读进度');
    bar.setAttribute('aria-valuemin', '0');
    bar.setAttribute('aria-valuemax', '100');
    bar.setAttribute('aria-valuenow', '0');
    bar.innerHTML = '<span class="read-progress-fill"></span>';
    document.body.appendChild(bar);
    return bar;
  }

  function calc() {
    var doc = document.documentElement;
    var body = document.body;
    var top = window.pageYOffset || doc.scrollTop || (body ? body.scrollTop : 0) || 0;
    var view = window.innerHeight || doc.clientHeight || 0;
    var full = Math.max(doc.scrollHeight, body ? body.scrollHeight : 0) - view;
    if (full <= 8) return 100;            // 一屏读完，直接算读完
    var pct = (top / full) * 100;
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    return pct;
  }

  function update() {
    frame = 0;
    var el = mount();
    if (!el) return;
    var pct = calc();
    if (Math.abs(pct - lastPct) < 0.05) return;
    lastPct = pct;
    var fill = el.firstChild;
    if (fill) fill.style.width = pct.toFixed(2) + '%';
    el.setAttribute('aria-valuenow', String(Math.round(pct)));
    el.classList.toggle('is-full', pct > 99.5);
  }

  function schedule() {
    if (frame) return;
    frame = window.requestAnimationFrame ? window.requestAnimationFrame(update)
      : setTimeout(update, 16);
  }

  window.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule);
  window.addEventListener('orientationchange', schedule);
  window.addEventListener('load', schedule);
  document.addEventListener('DOMContentLoaded', schedule);

  // 正文是 JS 渲染出来的：高度一变就重算，不用等用户滚动
  if (window.ResizeObserver) {
    try { new ResizeObserver(schedule).observe(document.documentElement); }
    catch (e) { /* 老浏览器忽略 */ }
  }
  // 图片撑高页面
  document.addEventListener('load', function (e) {
    if (e.target && e.target.tagName === 'IMG') schedule();
  }, true);

  if (document.readyState !== 'loading') schedule();
})();