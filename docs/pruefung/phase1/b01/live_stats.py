import json, sqlite3, time, sys
from redis import Redis
r = Redis.from_url("redis://redis:6379/0", decode_responses=True)
wait = float(sys.argv[1]) if len(sys.argv) > 1 else 0
time.sleep(wait)
now = time.time()
beats = {k: json.loads(r.get(k)) for k in r.scan_iter("hb:*") if r.get(k)}
ages = {k: round(now - v["ts"], 1) for k, v in beats.items()}
stale = {k: a for k, a in ages.items() if a > 8}
print("heartbeats:", len(ages), "stale(>8s):", stale)
print("restarts>0:", {k: v["restarts"] for k, v in beats.items() if v.get("restarts")})
tot_len = tot_pend = tot_lag = 0
worst = []
for s in r.scan_iter("stream:agent:*"):
    n = r.xlen(s); tot_len += n
    for g in r.xinfo_groups(s):
        tot_pend += g["pending"]; tot_lag += g.get("lag") or 0
        if g["pending"] or (g.get("lag") or 0): worst.append((s.split(":")[-1], g["pending"], g.get("lag")))
print(f"agent-streams: XLEN gesamt={tot_len} pending={tot_pend} lag={tot_lag} {worst[:8]}")
print("events XLEN:", r.xlen("stream:events"), "delayed:", r.zcard("bus:delayed"),
      "deliveries-keys:", {k: r.hlen(k) for k in r.scan_iter("deliveries:*")},
      "control:", {k: r.llen(k) for k in r.scan_iter("control:*")})
db = sqlite3.connect("/data/medic.db", timeout=15)
print("cases:", db.execute("select count(*) from cases").fetchone()[0],
      "ohne case_state:", db.execute("select count(*) from cases c where not exists(select 1 from case_state s where s.case_id=c.case_id)").fetchone()[0],
      "status:", dict(db.execute("select status,count(*) from case_state group by 1").fetchall()),
      "steps:", db.execute("select count(*) from steps").fetchone()[0],
      "dead_letter:", db.execute("select count(*) from dead_letter").fetchone()[0],
      db.execute("select agent,reason from dead_letter limit 3").fetchall())
old = db.execute("select count(*), min(updated_real) from case_state where status='laeuft' and updated_real < ?", (now - 30,)).fetchone()
print("laeuft und seit >30s unverändert:", old[0], db.execute("select case_id, step_id, agent, round(?-updated_real) from case_state where status='laeuft' and updated_real < ? limit 5", (now, now - 30)).fetchall())
