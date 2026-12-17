/* AI 热点：读「AI 处理过」的 data/aihot.json（scripts/process-aihot.py 生成）。
   2026-12-07 重做：按主题聚类、每条一句话提炼，可展开橘鸦正文。
   2026-12-10 修复：
     ① 去掉评分 —— 用户已定「ai-daily 不需要评分功能」，不再有打分点、
        不再往私有仓写评分、不再有「按你的评分排序」这类文案（纯阅读汇总）。
     ② 配色跟随首页深浅主题：改用首页的 --hd-* 变量（缺省回退到旧纸色），
        修掉暗色下「标题隐身 / 深字压深底」看不清楚的问题。
     ③ 插入位置改到「最近更新」与「板块速览」之间，不再夹在「最新一期」
        标签和卡片中间把新首页版式顶乱。 */
(function () {
  'use strict';

  var css = document.createElement('style');
  css.textContent = `
  #aihot{margin:40px 0 8px}
  #aihot .ah-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:0 0 4px}
  #aihot h2{font-size:19px;margin:0;color:var(--hd-text,#15171b)}
  #aihot .ah-sub{font-size:11.5px;color:var(--hd-muted,#6b7178);letter-spacing:.04em}
  #aihot .ah-theme{margin-top:22px}
  #aihot .ah-tname{font-size:14px;font-weight:600;color:var(--hd-accent,#0e6470);letter-spacing:.03em;margin:0 0 6px;
    display:flex;align-items:center;gap:8px}
  #aihot .ah-tname::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--hd-accent,#0e6470)}
  #aihot ul{list-style:none;margin:0;padding:0}
  #aihot li{padding:11px 0;border-top:1px solid var(--hd-line,rgba(21,23,27,.14))}
  #aihot .ah-body{min-width:0}
  #aihot .ah-title{font-size:15px;line-height:1.5;color:var(--hd-text,#15171b);text-decoration:none;display:block}
  #aihot .ah-title:hover{color:var(--hd-accent,#0e6470)}
  #aihot .ah-brief{margin:4px 0 0;font-size:12.5px;line-height:1.65;color:var(--hd-muted,#6b7178)}
  #aihot .ah-toggle{cursor:pointer}
  #aihot .ah-toggle::after{content:"▾";font-size:9px;opacity:.45;margin-left:4px}
  #aihot .ah-detail{margin:8px 0 0;padding:10px 12px;border-left:2px solid var(--hd-accent,#0e6470);
    background:var(--hd-soft,#eae5d9);border-radius:0 6px 6px 0}
  #aihot .ah-detail p{margin:0;font-size:13px;line-height:1.75;color:var(--hd-text,#15171b);white-space:pre-wrap}
  #aihot .ah-src{display:inline-block;margin-top:8px;font-size:12px;color:var(--hd-accent,#0e6470);text-decoration:none}
  #aihot .ah-src:hover{text-decoration:underline}
  #aihot .ah-imp{display:inline-block;font-size:10px;margin-left:6px;padding:0 5px;
    border:1px solid currentColor;border-radius:3px;line-height:1.6;vertical-align:2px;letter-spacing:0}
  #aihot .ah-imp.高{color:#d97706}
  #aihot .ah-imp.中{color:#c99a3d}
  #aihot .ah-imp.低{color:#b8b2a6}
  `;
  document.head.appendChild(css);

  function impStars(v) { return v === '高' ? '高' : (v === '中' ? '中' : (v === '低' ? '低' : '')); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  /* 2026-12-17：链接只允许 http(s) 绝对地址（与 js/md.js 的 safeUrl 同口径）。
     esc 只转义 HTML 实体、不拦 javascript: 协议；AIHOT 数据若含 javascript: 链接，
     点一下就在本站同源执行、可窃取 localStorage 里的令牌。非法链接返回空串，
     调用方降级为纯文本标题（不加 href）。 */
  function safeUrl(u) {
    var s = String(u == null ? '' : u).trim().replace(/[\u0000-\u001f\u007f]/g, '');
    return /^https?:\/\//i.test(s) ? esc(s) : '';
  }

  fetch('data/aihot.json?t=' + Date.now())
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (d) {
      if (!d || !d.themes || !d.themes.length) return;

      var box = document.createElement('section');
      box.id = 'aihot';
      var head = document.createElement('div');
      head.className = 'ah-head';
      head.innerHTML = '<h2>今日 AI 汇总</h2>'
        + '<span class="ah-sub">汇总 AIHOT 与橘鸦早报 · 去重归类 · 一句话读完</span>';
      box.appendChild(head);

      d.themes.forEach(function (th) {
        var items = th.items || [];
        if (!items.length) return;
        var wrap = document.createElement('div');
        wrap.className = 'ah-theme';
        var tname = document.createElement('div');
        tname.className = 'ah-tname';
        tname.textContent = th.name;
        wrap.appendChild(tname);
        var ul = document.createElement('ul');
        items.forEach(function (it) {
          var li = document.createElement('li');
          var imp = it.importance ? '<span class="ah-imp ' + esc(it.importance) + '">' + impStars(it.importance) + '</span>' : '';
          var hasBody = !!it.junya_body;
          /* 有橘鸦介绍：点标题先展开正文；没有：直接开原文（新窗口） */
          var linkHref = safeUrl(it.link);
          var titleHtml = hasBody
            ? '<a class="ah-title ah-toggle" href="javascript:void(0)">' + esc(it.title) + imp + '</a>'
            : (linkHref
                ? '<a class="ah-title" href="' + linkHref + '" target="_blank" rel="noopener">' + esc(it.title) + imp + '</a>'
                : '<span class="ah-title">' + esc(it.title) + imp + '</span>');
          var body = document.createElement('div');
          body.className = 'ah-body';
          body.innerHTML = titleHtml
            + (it.brief ? '<p class="ah-brief">' + esc(it.brief) + '</p>' : '')
            + (hasBody ? '<div class="ah-detail" hidden><p>' + esc(it.junya_body) + '</p>'
                + (linkHref ? '<a class="ah-src" href="' + linkHref + '" target="_blank" rel="noopener">查看原文 ↗</a>' : '') + '</div>' : '');
          if (hasBody) {
            body.querySelector('.ah-toggle').addEventListener('click', function () {
              var dd = body.querySelector('.ah-detail');
              if (dd) dd.hidden = !dd.hidden;
            });
          }
          li.appendChild(body);
          ul.appendChild(li);
        });
        wrap.appendChild(ul);
        box.appendChild(wrap);
      });

      /* 放到「板块速览」（#overview-slot）之前，即「最近更新」和速览之间；
         退而求其次放 #recent 之后、再不行直接追加到正文列末尾。 */
      var anchor = document.querySelector('#overview-slot')
        || document.querySelector('#recent')
        || document.querySelector('.hd-col')
        || document.querySelector('main')
        || document.body;
      if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(box, anchor);
      else if (anchor) anchor.appendChild(box);
    })
    .catch(function () { /* 读不到就静默：首页其余部分不受影响 */ });
})();
