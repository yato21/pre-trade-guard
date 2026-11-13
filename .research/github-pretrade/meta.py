import json,sys,urllib.request,time
UA={"User-Agent":"Mozilla/5.0 research"}
out=[]
for r in sys.argv[1:]:
    try:
        d=json.load(urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{r}",headers=UA),timeout=30))
        rec=dict(full=d["full_name"],stars=d["stargazers_count"],lang=d["language"],
                 license=(d.get("license") or {}).get("spdx_id"),
                 pushed=d["pushed_at"],archived=d["archived"],
                 desc=(d.get("description") or "")[:120])
        out.append(rec)
        print(f"{r:<50} {rec['stars']:>7}* {rec['lang']} | {rec['license']} | pushed {rec['pushed'][:10]} | arch={rec['archived']}")
    except Exception as e:
        print(f"{r}: ERR {e}")
    sys.stdout.flush(); time.sleep(0.5)
json.dump(out,open("meta.json","w"),indent=1)
