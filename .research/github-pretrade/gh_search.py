#!/usr/bin/env python3
"""Unauthenticated GitHub search helper: prints compact repo rows."""
import json, sys, time, urllib.parse, urllib.request

UA = {"User-Agent": "Mozilla/5.0 research"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def search(q, sort="stars", n=20):
    url = ("https://api.github.com/search/repositories?q="
           + urllib.parse.quote(q) + f"&sort={sort}&order=desc&per_page={n}")
    try:
        d = get(url)
    except Exception as e:
        print(f"!! {q} -> {e}")
        return []
    rows = []
    for it in d.get("items", []):
        lic = (it.get("license") or {}).get("spdx_id") or "-"
        rows.append(dict(
            full=it["full_name"], stars=it["stargazers_count"],
            pushed=it["pushed_at"][:10], lang=it.get("language"),
            lic=lic, arch=it.get("archived"),
            desc=(it.get("description") or "")[:150].replace("\n", " "),
            topics=",".join(it.get("topics", [])[:6]),
        ))
    print(f"\n### {q}  (total={d.get('total_count')})")
    for r in rows:
        flag = " [ARCHIVED]" if r["arch"] else ""
        print(f"{r['full']:<52} {r['stars']:>6}* {r['pushed']} {str(r['lang'])[:12]:<12} {r['lic']:<14}{flag} | {r['desc']}")
    return rows


if __name__ == "__main__":
    for q in sys.argv[1:]:
        search(q)
        time.sleep(7)  # stay under 10 req/min search limit
