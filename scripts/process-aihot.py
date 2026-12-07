#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""process-aihot.py —— 把 AIHOT 原始 RSS 改成「处理过再展示」的结构。

用户要求（2026-12-07 原话）：
  「不要根据 RSS 的规则来，不要列出来而是要处理过才给我看」
  「重复内容只留一个」

所以这一步不是照搬 feed，而是用 AI 做三件事：
  ① 按事件聚类：同一件事的多条报道合并成一条（去重）；
  ② 每类起一个主题名；
  ③ 每条给一句话提炼「发生了什么」——不是抄 RSS 摘要。

输出 data/aihot.json：{ generated, source, themes:[{name, items:[{id,title,link,brief,importance}]}] }
前端只读这份处理后的结构，原始 50 条不再直接铺给用户。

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


def collect():
    xml = fetch(FEED)
    root = ET.fromstring(xml)
    ch = root.find("channel")
    if ch is None:
        raise RuntimeError("缺少 channel")
    items, local, dup = [], set(), 0
    for it in ch.findall("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = re.sub(r"<[^>]+>", " ", it.findtext("description") or "")
        desc = re.sub(r"\s+", " ", desc).strip()
        if not title or not link:
            continue
        k = norm(title) or link
        if k in local:
            dup += 1
            continue
        local.add(k)
        items.append({"title": title, "link": link, "desc": desc[:180]})
    return items, dup


def ai_process(raw_items):
    """给 AI 原始条目，要求返回 {themes:[{name, items:[{title, link, brief, importance}]}]}"""
    if not AI_KEY or not AI_BASE:
        return None
    payload_items = [{"i": n, "t": x["title"], "d": x["desc"]} for n, x in enumerate(raw_items)]
    prompt = (
        "下面是一批 AI 新闻（编号 i、标题 t、摘要 d）。请把它们整理成给用户看的日报，规则：\n"
        "1) 按事件聚类：同一件事的多条报道合并成一条，只保留信息最全的一条；不同事件分开；\n"
        "2) 每个主题给一个不超过 8 字的中文主题名；\n"
        "3) 每条写一句话提炼『发生了什么』，20~40 字，不要照抄标题或摘要；\n"
        "4) importance 取 高/中/低；\n"
        "5) 只输出 JSON：{\"themes\":[{\"name\":\"\",\"items\":[{\"i\":编号,\"brief\":\"\",\"importance\":\"中\"}]}]}。\n\n"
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
                        idx = it.get("i")
                        if not isinstance(idx, int) or idx < 0 or idx >= len(pool):
                            continue
                        src = pool[idx]
                        items.append({
                            "id": str(abs(hash(src["link"])) % 10**10),
                            "title": src["title"], "link": src["link"],
                            "brief": it.get("brief", ""), "importance": it.get("importance", "中"),
                        })
                    if items:
                        themes.append({"name": th.get("name", "未分类"), "items": items})
                print(f"AI 处理完成：{len(themes)} 个主题 / {sum(len(t['items']) for t in themes)} 条", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"AI 处理失败（{e}），退回按原始条目分组", flush=True)

    if not themes:
        # 退化：不做 AI 时按原顺序分组，仍然只保留前 20 条，且 brief 用截断摘要
        themes = [{"name": "最新", "items": [
            {"id": str(abs(hash(x["link"])) % 10**10), "title": x["title"], "link": x["link"],
             "brief": x["desc"][:60], "importance": "中"} for x in pool[:20]]}]

    out = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "source": "AIHOT（AI 聚类整理）",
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
