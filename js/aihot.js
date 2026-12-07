/* AI 热点：读「AI 处理过」的 data/aihot.json（scripts/process-aihot.py 生成）。
   2026-12-07 重做：不再原样罗列 RSS 标题，而是按主题聚类、每条一句话提炼；每条可评分，
   评分存本机并（配了令牌时）自动同步到私有仓；每个主题内按评分从高到低排，喂给选品偏好。 */
(function () {
  'use strict';
  var LS_RATE = 'ai-daily:aihot-ratings';
  var REPO = { owner: 'kuangketongxue', repo: 'kuangketongxue', path: 'data/aihot-ratings.json', branch: 'main' };
  var API = 'https://api.github.com';
  var syncTimer = null, syncing = null;

  var css = document.createElement('style');
  css.textContent = `
  #aihot{margin:48px auto 10px;max-width:var(--wrap,1080px);padding:0 16px}
  #aihot .ah-head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin:0 0 4px}
  #aihot h2{font-size:19px;margin:0;color:var(--ink)}
  #aihot .ah-sub{font-size:11.5px;color:var(--muted);letter-spacing:.04em}
  #aihot .ah-sync{margin-left:auto;font-size:11.5px;color:var(--muted)}
  #aihot .ah-sync b{color:var(--accent);font-weight:600}
  #aihot .ah-theme{margin-top:22px}
  #aihot .ah-tname{font-size:14px;font-weight:600;color:var(--accent);letter-spacing:.03em;margin:0 0 6px;
    display:flex;align-items:center;gap:8px}
  #aihot .ah-tname::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--accent)}
  #aihot ul{list-style:none;margin:0;padding:0}
  #aihot li{display:flex;gap:14px;align-items:flex-start;padding:11px 0;border-top:1px solid var(--line)}
  #aihot .ah-body{flex:1;min-width:0}
  #aihot .ah-title{font-size:15px;line-height:1.5;color:var(--ink);text-decoration:none;display:block}
  #aihot .ah-title:hover{color:var(--accent)}
  #aihot .ah-brief{margin:4px 0 0;font-size:12.5px;line-height:1.65;color:var(--muted)}
  #aihot .ah-toggle{cursor:pointer}
  #aihot .ah-toggle::after{content:"▾";font-size:9px;opacity:.45;margin-left:4px}
  #aihot .ah-detail{margin:8px 0 0;padding:10px 12px;border-left:2px solid var(--accent);
    background:var(--soft);border-radius:0 6px 6px 0}
  #aihot .ah-detail p{margin:0;font-size:13px;line-height:1.75;color:var(--ink-2,var(--ink));white-space:pre-wrap}
  #aihot .ah-src{display:inline-block;margin-top:8px;font-size:12px;color:var(--accent);text-decoration:none}
  #aihot .ah-src:hover{text-decoration:underline}
  #aihot .ah-imp{display:inline-block;font-size:11px;margin-left:6px;vertical-align:1px;letter-spacing:1px}
  #aihot .ah-imp.高{color:#d97706}
  #aihot .ah-imp.中{color:#c99a3d}
  #aihot .ah-imp.低{color:#b8b2a6}
  #aihot .ah-rate{flex:0 0 auto;display:flex;gap:3px;padding-top:2px}
  #aihot .ah-dot{width:16px;height:16px;border-radius:50%;border:1px solid var(--line);background:transparent;
    cursor:pointer;padding:0;transition:.12s}
  #aihot .ah-dot:hover{border-color:var(--accent)}
  #aihot .ah-dot.on{background:var(--accent);border-color:var(--accent)}
  @media(max-width:600px){#aihot li{flex-wrap:wrap}#aihot .ah-rate{order:-1}}
  `;
  document.head.appendChild(css);

  function hasToken() { return !!(window.CloudFavorites && window.CloudFavorites.getToken && window.CloudFavorites.getToken()); }
  function token() { return window.CloudFavorites && window.CloudFavorites.getToken ? window.CloudFavorites.getToken() : ''; }
  function loadRates() { try { return JSON.parse(localStorage.getItem(LS_RATE) || '{}'); } catch (e) { return {}; } }
  function saveRates(o) { try { localStorage.setItem(LS_RATE, JSON.stringify(o)); } catch (e) {} }

  /* 同步评分到私有仓（只存 id→分数，不含任何隐私） */
  /* 写一份 JSON 到指定仓的文件：先 GET 现有 sha，再 PUT（带 sha 才能覆盖） */
  function putJson(owner, repo, path, obj, branch) {
    var url = API + '/repos/' + owner + '/' + repo + '/contents/' + path;
    var h = { 'Authorization': 'Bearer ' + token(), 'Accept': 'application/vnd.github+json' };
    return fetch(url + '?ref=' + branch, { headers: h, cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (cur) {
        var remote = {};
        if (cur && cur.content) { try { remote = JSON.parse(decodeURIComponent(escape(atob(cur.content.replace(/\n/g, ''))))) || {}; } catch (e) { remote = {}; } }
        var merged = Object.assign({}, remote, obj);
        var payload = { message: 'update aihot ratings', content: btoa(unescape(encodeURIComponent(JSON.stringify(merged)))), branch: branch };
        if (cur && cur.sha) payload.sha = cur.sha;
        return fetch(url, { method: 'PUT', headers: Object.assign({ 'Content-Type': 'application/json' }, h), body: JSON.stringify(payload) });
      })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return true; });
  }

  function pushRates() {
    if (!token()) return Promise.resolve(false);
    var local = loadRates();
    // 1) 私有仓：隐私备份（必须成功）
    return putJson(REPO.owner, REPO.repo, REPO.path, local, REPO.branch)
      .then(function () {
        // 2) 本仓公开镜像：只存 id→分数（无隐私），供每日构建按板块均分做「长期倾斜」。
        //    令牌没勾这个仓也不影响：失败了静默跳过。
        return putJson('kuangketongxue', 'ai-daily', 'data/aihot-ratings.json', local, 'main')
          .catch(function () {});
      })
      .then(function () { return true; });
  }
  function scheduleSync($s) {
    if (!hasToken()) { if ($s) $s.textContent = '评分已存本机；配令牌后自动同步'; return; }
    clearTimeout(syncTimer);
    syncTimer = setTimeout(function () {
      if (syncing) return;
      if ($s) $s.innerHTML = '正在同步…';
      syncing = pushRates().then(function () { if ($s) $s.innerHTML = '✓ 已同步'; })
        .catch(function (e) { if ($s) $s.textContent = '同步失败：' + (e.message || ''); })
        .then(function () { syncing = null; });
    }, 700);
  }

  function impStars(v) { return v === '高' ? '★ ★ ★' : (v === '中' ? '★ ★' : '★'); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }

  function restoreOld() {
    /* 汇总读不到 / 当天没有内容时，把被隐藏的外部日报放回来，别让首页空着 */
    ['#today', '#overview-slot'].forEach(function (sel) {
      var el = document.querySelector(sel);
      if (el) el.style.setProperty('display', 'block', 'important');
    });
  }

  fetch('data/aihot.json?t=' + Date.now())
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (d) {
      if (!d || !d.themes || !d.themes.length) { restoreOld(); return; }
      var rates = loadRates();
      var box = document.createElement('section');
      box.id = 'aihot';
      var head = document.createElement('div');
      head.className = 'ah-head';
      head.innerHTML = '<h2>今日 AI 汇总</h2><span class="ah-sub">汇总 AIHOT 与橘鸦早报 · 去重归类 · 按你的评分排序</span>'
        + '<span class="ah-sync" id="ah-sync">' + (hasToken() ? '' : '评分已存本机；配令牌后自动同步') + '</span>';
      box.appendChild(head);
      var $sync = head.querySelector('#ah-sync');

      var byTheme = {};
      d.themes.forEach(function (th) {
        var list = (th.items || []).map(function (it, ii) { return { it: it, ii: ii, sc: Number(rates[it.id] || 0) }; });
        list.sort(function (a, b) { return (b.sc - a.sc) || (a.ii - b.ii); });
        byTheme[th.name] = list;
      });

      Object.keys(byTheme).forEach(function (name) {
        var wrap = document.createElement('div');
        wrap.className = 'ah-theme';
        wrap.innerHTML = '<div class="ah-tname">' + esc(name) + '</div>';
        var ul = document.createElement('ul');
        byTheme[name].forEach(function (x) {
          var it = x.it;
          var li = document.createElement('li');
          var imp = it.importance ? '<span class="ah-imp ' + esc(it.importance) + '">' + impStars(it.importance) + '</span>' : '';
          var hasBody = !!it.junya_body;
          /* 有橘鸦介绍：点标题先展开正文；没有：直接开原文（新窗口） */
          var titleHtml = hasBody
            ? '<a class="ah-title ah-toggle" href="javascript:void(0)">' + esc(it.title) + imp + '</a>'
            : '<a class="ah-title" href="' + esc(it.link) + '" target="_blank" rel="noopener">' + esc(it.title) + imp + '</a>';
          li.innerHTML = '<div class="ah-body">' + titleHtml
            + (it.brief ? '<p class="ah-brief">' + esc(it.brief) + '</p>' : '')
            + (hasBody ? '<div class="ah-detail" hidden><p>' + esc(it.junya_body) + '</p>'
                + '<a class="ah-src" href="' + esc(it.link) + '" target="_blank" rel="noopener">查看原文 ↗</a></div>' : '')
            + '</div><div class="ah-rate"></div>';
          if (hasBody) {
            li.querySelector('.ah-toggle').addEventListener('click', function () {
              var d = li.querySelector('.ah-detail');
              if (d) d.hidden = !d.hidden;
            });
          }
          var rate = li.querySelector('.ah-rate');
          for (var k = 1; k <= 5; k++) {
            (function (score) {
              var b = document.createElement('button');
              b.className = 'ah-dot' + (score <= x.sc ? ' on' : '');
              b.type = 'button';
              b.setAttribute('aria-label', '给这条打 ' + score + ' 分');
              b.addEventListener('click', function () {
                var all = loadRates();
                var cur = Number(all[it.id] || 0);
                var next = cur === score ? 0 : score;
                if (next > 0) all[it.id] = next; else delete all[it.id];
                saveRates(all);
                rate.querySelectorAll('.ah-dot').forEach(function (d, i2) { d.classList.toggle('on', i2 < next); });
                scheduleSync($sync);
              });
              rate.appendChild(b);
            })(k);
          }
          ul.appendChild(li);
        });
        wrap.appendChild(ul);
        box.appendChild(wrap);
      });

      /* 2026-12-07：不再插到页脚前另起一块 —— 那样和上方「AI 早报」重复成两个区块。
         现在放到 #today 的位置当主内容，外部日报的重复卡片由 CSS 隐藏（见 index.html）。 */
      var anchor = document.querySelector('#today') || document.querySelector('main.wrap') || document.body;
      anchor.parentNode.insertBefore(box, anchor);
    })
    .catch(function () { restoreOld(); });
})();
