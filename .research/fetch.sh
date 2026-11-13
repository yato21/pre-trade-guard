#!/bin/bash
# usage: ./fetch.sh URL OUTFILE
u="$1"; o="$2"
curl -skL --max-time 60 -A "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36" "$u" -o "$o.raw" -w "HTTP:%{http_code} bytes:%{size_download} $u\n"
python3 - "$o" <<'PY'
import re,html,sys
o=sys.argv[1]
s=open(o+'.raw',encoding='utf-8',errors='ignore').read()
s2=re.sub(r'(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>',' ',s)
s2=re.sub(r'(?is)<br\s*/?>','\n',s2)
s2=re.sub(r'(?is)</(p|div|h1|h2|h3|h4|h5|li|tr|section|td|th|code|pre|article)>','\n',s2)
t=re.sub(r'(?s)<[^>]+>',' ',s2)
t=html.unescape(t)
out=[]
for l in t.split('\n'):
    l=re.sub(r'[ \t\xa0]+',' ',l).strip()
    if l and (not out or out[-1]!=l): out.append(l)
open(o+'.txt','w',encoding='utf-8').write('\n'.join(out))
print(f"  -> {o}.txt {len(out)} lines")
PY
