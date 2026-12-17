#!/bin/sh
# B16: Zeitreihe eines Agenten und der Übersicht aus der API, eine Zeile je Sekunde.
# Aufruf: sh docs/pruefung/phase2/b16/zeitreihe.sh http://localhost:8081 intake-klassifizierer 40
BASE="$1"; AGENT="$2"; SEK="${3:-30}"
i=0
while [ "$i" -lt "$SEK" ]; do
  A=$(curl -s -m 2 -w ' http=%{http_code}' "$BASE/api/agents")
  O=$(curl -s -m 2 -w ' http=%{http_code}' "$BASE/api/overview")
  printf '%s t=%02d ' "$(date +%H:%M:%S)" "$i"
  printf '%s\n%s\n%s\n' "$AGENT" "$A" "$O" | python3 -c "
import json,sys
agent=sys.stdin.readline().strip(); a=sys.stdin.readline(); o=sys.stdin.readline()
def split(s):
    body,_,code=s.rpartition(' http='); return body,code.strip()
ab,ac=split(a); ob,oc=split(o)
out=[]
try:
    x=[e for e in json.loads(ab) if e['agent']==agent][0]
    out.append('agent[%s]: status=%r detail=%r restarts=%s age_s=%s'%(ac,x['status'],x['detail'],x['restarts'],x['age_s']))
except Exception:
    out.append('agents[%s]: %s'%(ac,ab[:80]))
try:
    d=json.loads(ob); out.append('overview[%s]: agents=%s'%(oc,json.dumps(d['agents'])))
except Exception:
    out.append('overview[%s]: %s'%(oc,ob[:80]))
print(' | '.join(out))
"
  i=$((i+1)); sleep 1
done
