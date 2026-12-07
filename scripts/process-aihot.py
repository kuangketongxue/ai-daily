#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""process-aihot.py —— 汇总多个 AI 资讯源，用 AI 统一处理后输出一份。

用户要求（2026-12-07 原话）：
  「不要根据 RSS 的规则来，不要列出来而是要处理过才给我看」
  「重复内容只留一个」
  「不应该要 AI 日报、AI 热点，而是汇总所有信息用 AI 处理」

所以这一步做三件事：
  ① 汇总两个源：AIHOT 精选 RSS + 橘鸦 AI 早报（daily.juya.uk）最新一期；
  ② 跨源按事件聚类去重、起主题名、每条一句话提炼「发生了什么」（不是抄摘要）；
  ③ 输出一份结构，前端只读这一份 —— 页面上不再有「AI 日报 / AI 热点」两个并存的块。

输出 data/aihot.json：{ generated, source, themes:[{name, items:[{id,title,link,brief,importance}]}] }

AI 在构建期调用，key 只在环境变量里，不进前端、不进仓库。
"""
import gzip, json, os, re, sys, time, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEED = "https://aihot.news/feed.xml?aihot_actor=9d611906-d369-43b4-bf20-6932ea5d05c9"
ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SEEN_MAX = 1500

AI_KEY = os.environ.get("AI_API_KEY", "")
AI_BASE = (os.environ.get("AI_BASE_URL", "") or "").rstrip("/")
AI_MODEL = os.environ.get("AI_MODEL", "agnes-3.0-flash")
AI_URL = AI_BASE + "/chat/completions" if not AI_BASE.endswith("/chat/completions") else AI_BASE


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ai-daily-aihot/1.0",
        "Accept-Encoding": "gzip",
        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        if (r.headers.get("Content-Encoding") or "").lower() == "gzip":
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", "replace")


def norm(s):
    return re.sub(r"[\s\W_]+", "", (s or "").lower())


def stable_id(link):
    """链接 → 稳定的数字 id。
    🔴 不能用内置 hash()：Python 每次进程 hash 种子随机，同一链接每期算出不同 id，
    导致历史评分永远关联不上、板块倾斜形同虚设（2026-12-07 实测发现）。"""
    import hashlib
    return str(int(hashlib.md5((link or "").encode("utf-8")).hexdigest(), 16) % 10**10)


def _is_today(pubdate, tz_hours=8):
    """RFC822 pubDate 是否等于「北京时间的今天」。解析不出来时返回 True（宁可多留不误杀）。"""
    try:
        from email.utils import parsedate_to_datetime
        from datetime import datetime, timedelta, timezone
        dt = parsedate_to_datetime(pubdate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        bj = dt.astimezone(timezone(timedelta(hours=tz_hours)))
        today = datetime.now(timezone(timedelta(hours=tz_hours))).date()
        return bj.date() == today
    except Exception:
        return True


def collect_aihot():
    """AIHOT 精选 RSS：取最新一批原始条目（只保留当天的，见下方日期过滤）。"""
    xml = fetch(FEED)
    root = ET.fromstring(xml)
    ch = root.find("channel")
    if ch is None:
        raise RuntimeError("缺少 channel")
    items, local, dup = [], set(), 0
    old = 0
    for it in ch.findall("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
        desc = re.sub(r"\s+", " ", desc).strip()
        if not title or not link:
            continue
        # 2026-12-07：用户要求「只要当天的」。feed 里混着几天前的条目，按 pubDate 过滤掉。
        pd = (it.findtext("pubDate") or "").strip()
        if pd and not _is_today(pd):
            old += 1
            continue
        k = norm(title) or link
        if k in local:
            dup += 1
            continue
        local.add(k)
        items.append({"title": title, "link": link, "desc": desc[:180], "src": "AIHOT"})
    if old:
        print(f"  按日期过滤掉 {old} 条非当天条目", flush=True)
    return items, dup


JY_FEED = "https://daily.juya.uk/rss.xml"


def collect_juya():
    """橘鸦 AI 早报（daily.juya.uk）最新一期：从 content:encoded 的概览区提取每条新闻。
    结构：<h3>板块名</h3><ul><li>标题 <a href=链接>↗</a> <code>#N</code></li></ul>"""
    xml = fetch(JY_FEED)
    root = ET.fromstring(xml)
    ch = root.find("channel")
    if ch is None:
        return [], 0
    # 只取当天的期；最新一期若是昨天/更早，就跳过（用户要求「只要当天的」）
    it = None
    for cand in ch.findall("item"):
        pd = (cand.findtext("pubDate") or "").strip()
        if not pd or _is_today(pd):
            it = cand
            break
    if it is None:
        return [], 0
    c = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
    items = []
    # 按 <h3>板块</h3> 分段，提取其后 <li>标题 <a href> 链接 </li>
    for m in re.finditer(r"<h3[^>]*>(.*?)</h3>\s*<ul>(.*?)</ul>", c, re.S):
        section = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        for li in re.finditer(r"<li>(.*?)</li>", m.group(2), re.S):
            block = li.group(1)
            a = re.search(r'<a href="([^"]+)"', block)
            if not a:
                continue
            link = a.group(1).strip()
            title = re.sub(r"<[^>]+>", "", block)
            title = re.sub(r"#\d+\s*$", "", title).strip()
            title = re.sub(r"\s+", " ", title).replace("↗", "").strip()
            if title and link:
                items.append({"title": title, "link": link, "desc": section, "src": "橘鸦早报"})
    # 正文区（<hr> 之后）：每条新闻的「介绍」——点标题先给用户看这段，而不是直接跳原文
    body_map = _juya_bodies(c)
    for it2 in items:
        b = body_map.get(norm(it2["title"]))
        if b:
            it2["junya_body"] = b
    return items, 0


def _juya_bodies(content):
    """从正文区提取 {规范化标题: 介绍文本}。
    结构：<hr>\n<h2>板块</h2>\n<h3><a>标题</a> <code>#N</code></h3>\n<blockquote>摘要</blockquote><p>正文</p>…\n<hr>"""
    out = {}
    idx = content.find("<hr>")
    if idx < 0:
        return out
    zone = content[idx:]
    for seg in zone.split("<hr>"):
        m = re.search(r"<h3[^>]*>(.*?)</h3>", seg, re.S)
        if not m:
            continue
        raw_h = m.group(1)
        title = re.sub(r"<[^>]+>", "", raw_h)
        title = re.sub(r"#\d+", "", title).strip()
        body_html = seg[m.end():]
        # 去图片、去「相关链接」段与链接列表，只留摘要+正文
        body_html = re.sub(r"<img[^>]*>", "", body_html)
        body_html = re.sub(r"<ul>.*?</ul>", "", body_html, flags=re.S)
        body_html = re.sub(r"<p[^>]*>\s*相关链接[：:]\s*</p>", "", body_html)
        text = re.sub(r"<[^>]+>", "\u3000", body_html)
        text = re.sub(r"[\u3000]{2,}", "\u3000", text)
        text = re.sub(r"[ \t]+", " ", text).strip()
        if title and text:
            out[norm(title)] = text[:1200]
    return out


def collect():
    """汇总两源，按规范化标题跨源去重。"""
    a, da = collect_aihot()
    try:
        j, _ = collect_juya()
    except Exception as e:  # noqa: BLE001
        print(f"  橘鸦源读取失败（{e}），仅用 AIHOT", flush=True)
        j = []
    merged, seen = [], set()
    for x in j + a:  # 橘鸦是人工精选，优先在前
        k = norm(x["title"]) or x["link"]
        if k in seen:
            continue
        seen.add(k)
        merged.append(x)
    print(f"  汇总：AIHOT {len(a)} 条 + 橘鸦 {len(j)} 条 → 去重后 {len(merged)} 条", flush=True)
    return merged, da


def ai_process(raw_items):
    """给 AI 原始条目，要求返回 {themes:[{name, items:[{title, link, brief, importance}]}]}"""
    if not AI_KEY or not AI_BASE:
        return None
    payload_items = [{"i": n, "t": x["title"], "d": x["desc"]} for n, x in enumerate(raw_items)]
    prompt = (
        "下面是一批 AI 新闻（编号 i、标题 t、摘要 d，可能来自多个资讯源）。"
        "请把它们汇总整理成一份给用户看的日报，规则：\n"
        "1) 按事件聚类：同一件事的多条报道合并成一条，只保留信息最全的一条；不同事件分开；\n"
        "2) 分组只用这四个固定板块，板块名必须原样使用：『开发生态』『产品应用』『技术与洞察』『前瞻与传闻』；"
        "无法归入的放『技术与洞察』；\n"
        "3) 每条写一句话提炼『发生了什么』，20~40 字，不要照抄标题或摘要；\n"
        "4) importance 取 高/中/低；\n"
        "5) 只输出 JSON：{\"themes\":[{\"name\":\"开发生态\",\"items\":[{\"i\":编号,\"brief\":\"\",\"importance\":\"中\"}]}]}。\n\n"
        "数据：\n" + json.dumps(payload_items, ensure_ascii=False)
    )
    body = json.dumps({
        "model": AI_MODEL,
        "messages": [
            {"role": "system", "content": "你是中文科技编辑，只输出 JSON，不要代码块、不要解释。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "max_tokens": 4000,
    }).encode("utf-8")
    req = urllib.request.Request(AI_URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {AI_KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        j = json.loads(r.read().decode("utf-8"))
    c = (j["choices"][0]["message"]["content"] or "").strip()
    c = re.sub(r"^```(?:json)?|```$", "", c).strip()
    s, e = c.find("{"), c.rfind("}")
    if s < 0:
        return None
    try:
        return json.loads(c[s:e + 1])
    except Exception:
        return None


def theme_affinity():
    """按历史评分给板块算均分，用于「长期往你打高分的主题倾斜」。
    评分来源：本仓镜像 data/aihot-ratings.json（前端每次打分同步写入，{id:分数}）。
    id 是链接哈希、跨期稳定，所以用上一期 aihot.json 的 id→板块映射算板块均分。
    数据不足或没文件时返回 {}，不干预排序。"""
    try:
        prev = json.loads((DATA / "aihot.json").read_text(encoding="utf-8"))
        id2theme = {}
        for t in prev.get("themes") or []:
            for it in t.get("items") or []:
                if it.get("id"):
                    id2theme[str(it["id"])] = t.get("name")
        rates = json.loads((DATA / "aihot-ratings.json").read_text(encoding="utf-8"))
        agg = {}
        for k, v in (rates or {}).items():
            try:
                sc = float(v)
            except (TypeError, ValueError):
                continue
            th = id2theme.get(str(k))
            if th:
                agg.setdefault(th, []).append(sc)
        return {th: sum(x) / len(x) for th, x in agg.items() if x}
    except Exception:
        return {}


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    raw, dup = collect()
    print(f"RSS 原始 {len(raw)} 条（feed 内去重 {dup} 条）", flush=True)

    # 与历史 seen 去重（只留没见过的新事件；seen 记录规范化标题）
    seen_path = DATA / "aihot-seen.json"
    seen = []
    if seen_path.exists():
        try:
            seen = json.loads(seen_path.read_text(encoding="utf-8"))
        except Exception:
            seen = []
    seen_set = set(seen)
    fresh = [x for x in raw if norm(x["title"]) not in seen_set]
    pool = fresh if len(fresh) >= 8 else raw    # 新东西太少就整批处理，别让页面空
    print(f"历史去重后新条目 {len(fresh)} 条 → 处理池 {len(pool)} 条", flush=True)

    themes = None
    if AI_KEY and AI_BASE:
        try:
            res = ai_process(pool[:40])
            if res and res.get("themes"):
                themes = []
                for th in res["themes"]:
                    items = []
                    for it in (th.get("items") or []):
                        # AI 偶尔把编号写成字符串（"3"），统一转 int 再越界判断
                        try:
                            idx = int(it.get("i"))
                        except (TypeError, ValueError):
                            continue
                        if idx < 0 or idx >= len(pool):
                            continue
                        src = pool[idx]
                        items.append({
                            "id": stable_id(src["link"]),
                            "title": src["title"], "link": src["link"],
                            "brief": it.get("brief", ""), "importance": it.get("importance", "中"),
                            # 橘鸦有正文本期介绍的带上；前端点标题先展示这段，没有才跳原文
                            "junya_body": src.get("junya_body", ""),
                        })
                    if items:
                        themes.append({"name": th.get("name", "未分类"), "items": items})
                print(f"AI 处理完成：{len(themes)} 个主题 / {sum(len(t['items']) for t in themes)} 条", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"AI 处理失败（{e}），退回按原始条目分组", flush=True)

    if not themes:
        # 退化：不做 AI 时按原顺序分组，仍然只保留前 20 条，且 brief 用截断摘要
        themes = [{"name": "最新", "items": [
            {"id": stable_id(x["link"]), "title": x["title"], "link": x["link"],
             "brief": x["desc"][:60], "importance": "中"} for x in pool[:20]]}]

    # 长期倾斜：按你历史打分的板块均分，高分的板块排前面（无数据时保持原序）
    aff = theme_affinity()
    if aff:
        themes.sort(key=lambda t: -aff.get(t.get("name", ""), 0))
        print("  板块偏好排序：" + " > ".join(t["name"] for t in themes), flush=True)

    out = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "source": "AIHOT + 橘鸦早报（AI 汇总归类）",
        "count": sum(len(t["items"]) for t in themes),
        "themes": themes,
    }
    (DATA / "aihot.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    # 更新 seen（保留最近 SEEN_MAX 条）
    new_seen = list(dict.fromkeys([norm(x["title"]) for x in raw] + seen))
    (seen_path).write_text(json.dumps(new_seen[:SEEN_MAX], ensure_ascii=False), encoding="utf-8")
    print(f"✓ 写出 data/aihot.json：{out['count']} 条 / {len(themes)} 主题", flush=True)


if __name__ == "__main__":
    main()
