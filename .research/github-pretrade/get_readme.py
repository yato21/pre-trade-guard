#!/usr/bin/env python3
"""Fetch README (and optional specific files) for repos, save to ./readmes."""
import os, sys, urllib.request, time

UA = {"User-Agent": "Mozilla/5.0 (research)"}
os.makedirs("readmes", exist_ok=True)


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def readme(repo, branch):
    for name in ("README.md", "README.rst", "readme.md", "README.MD", "README"):
        try:
            txt = get(f"https://raw.githubusercontent.com/{repo}/{branch}/{name}")
            if len(txt) > 200:
                out = "readmes/" + repo.replace("/", "__") + ".md"
                open(out, "w").write(txt)
                print(f"OK {repo:<46} {len(txt):>7} chars -> {out}")
                return txt
        except Exception:
            continue
    print(f"-- {repo}: README not found on {branch}")
    return None


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        repo, branch = arg.split("@")
        readme(repo, branch)
        time.sleep(0.6)
