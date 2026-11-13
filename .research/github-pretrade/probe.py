#!/usr/bin/env python3
"""Probe GitHub repo pages without API budget: stars/license from HTML JSON,
last commit from commits atom feed. Prints TSV-ish lines."""
import json, re, sys, time, urllib.request

UA = {"User-Agent": "Mozilla/5.0 (research)"}


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def probe(repo):
    out = {"repo": repo, "ok": False}
    try:
        html = fetch(f"https://github.com/{repo}")
    except Exception as e:
        out["err"] = f"html:{e}"
        return out
    if "Page not found" in html[:2000] or "<title>Page not found" in html:
        out["err"] = "404"
        return out
    m = re.search(r"stargazerCount\":(\d+)", html)
    out["stars"] = int(m.group(1)) if m else None
    m = re.search(r"spdxId\":\"([^\"]+)\"", html)
    out["license"] = m.group(1) if m else None
    m = re.search(r'<meta name="description" content="([^"]{0,220})"', html)
    out["meta"] = m.group(1) if m else ""
    out["archived"] = ("This repository has been archived" in html
                       or "repo-archived" in html)
    m = re.search(r'"defaultBranch":"([^"]+)"', html) or re.search(r'"default_branch":"([^"]+)"', html)
    out["branch"] = m.group(1) if m else None
    # last commit via atom feed
    for br in [out.get("branch"), "main", "master"]:
        if not br:
            continue
        try:
            atom = fetch(f"https://github.com/{repo}/commits/{br}.atom")
            m = re.search(r"<entry>.*?<updated>([0-9T:\-]+Z)</updated>", atom, re.S)
            if m:
                out["last_commit"] = m.group(1)[:10]
                out["branch"] = br
                break
        except Exception:
            continue
    out["ok"] = True
    return out


if __name__ == "__main__":
    res = []
    for repo in sys.argv[1:]:
        r = probe(repo)
        res.append(r)
        if r.get("ok"):
            print(f"{repo:<48} {str(r.get('stars')):>7}* {r.get('last_commit','??')} "
                  f"{str(r.get('license')):<14} br={r.get('branch')}"
                  f"{' ARCHIVED' if r.get('archived') else ''}")
        else:
            print(f"{repo:<48} ERROR {r.get('err')}")
        sys.stdout.flush()
        time.sleep(1.2)
    with open("probe_results.jsonl", "a") as f:
        for r in res:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
