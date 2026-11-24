import json,sys,urllib.request
UA={"User-Agent":"Mozilla/5.0 research"}
for arg in sys.argv[1:]:
    repo,br=arg.split("@")
    try:
        req=urllib.request.Request(f"https://api.github.com/repos/{repo}/git/trees/{br}?recursive=1",headers=UA)
        d=json.load(urllib.request.urlopen(req,timeout=40))
        paths=[t["path"] for t in d.get("tree",[]) if t["type"]=="blob"]
        open("trees/"+repo.replace("/","__")+".txt","w").write("\n".join(paths))
        print(f"{repo}: {len(paths)} files, truncated={d.get('truncated')}")
    except Exception as e:
        print(f"{repo}: ERR {e}")
