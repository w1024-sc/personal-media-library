#!/usr/bin/env python3
"""Legal-source crawler: indexes public-domain / open-license films from the
Internet Archive and writes .strm files Infuse can stream directly.
Also emits catalog.json + a 'where to watch' directory for mainstream titles
(metadata/links only -- no copyrighted streams are fetched or proxied).

Usage: python3 crawler.py [--rows 200] [--query 'collection:feature_films']
"""
import argparse, json, re, urllib.parse, urllib.request
from pathlib import Path

BASE = Path(__file__).parent
OUT = BASE / "media" / "Movies" / "Public Domain"
API = "https://archive.org/advancedsearch.php"
META = "https://archive.org/metadata/{}"

# Mainstream platforms: legitimate destinations only (search links, no streams).
PLATFORMS = [
    ("Netflix", "https://www.netflix.com/search?q={}"),
    ("Prime Video", "https://www.primevideo.com/search/ref=atv_nb_sr?phrase={}"),
    ("Disney+", "https://www.disneyplus.com/search?q={}"),
    ("Max", "https://www.max.com/search?q={}"),
    ("Apple TV", "https://tv.apple.com/search?term={}"),
    ("腾讯视频", "https://v.qq.com/x/search/?q={}"),
    ("爱奇艺", "https://so.iqiyi.com/so/q_{}"),
    ("优酷", "https://so.youku.com/search_video/q_{}"),
    ("哔哩哔哩", "https://search.bilibili.com/all?keyword={}"),
    ("JustWatch (全球平台聚合查询)", "https://www.justwatch.com/us/search?q={}"),
]

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "personal-media-library/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def safe(name): return re.sub(r'[\\/:*?"<>|]', "_", name).strip()[:120]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=100)
    ap.add_argument("--query", default="(collection:feature_films OR collection:prelinger) AND mediatype:movies")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    q = urllib.parse.urlencode({"q": a.query, "rows": a.rows, "output": "json",
        "fl[]": ["identifier", "title", "year"], "sort[]": "downloads desc"}, doseq=True)
    docs = get_json(f"{API}?{q}")["response"]["docs"]
    catalog, made = [], 0
    for d in docs:
        ident, title = d["identifier"], d.get("title", d["identifier"])
        try:
            files = get_json(META.format(ident)).get("files", [])
        except Exception:
            continue
        vids = [f for f in files if f["name"].lower().endswith((".mp4", ".mkv", ".webm"))
                and int(f.get("size", 0)) > 5_000_000]
        if not vids: continue
        best = max(vids, key=lambda f: int(f.get("size", 0)))
        url = "https://archive.org/download/{}/{}".format(
            ident, urllib.parse.quote(best["name"]))
        year = str(d.get("year", ""))[:4]
        fname = safe(f"{title} ({year})" if year else title) + ".strm"
        (OUT / fname).write_text(url + "\n", encoding="utf-8")
        catalog.append({"title": title, "year": year, "source": "Internet Archive (public domain/open)",
                        "stream": url,
                        "where_to_watch": {n: u.format(urllib.parse.quote(title)) for n, u in PLATFORMS}})
        made += 1
        print(f"[{made}] {title} ({year})")
    (BASE / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Done: {made} .strm files in {OUT}, catalog.json written.")

if __name__ == "__main__":
    main()
