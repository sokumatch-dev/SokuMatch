"""Version-two trial-only public projection and opt-in polling synchronization."""
import argparse,hashlib,json,os,re,time,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from .internet_lobby import InternetLobby
from .engine import CHARS
from .settings import atomic_write
from .discord_oauth import NoRedirect
def snapshot(lobby):
    with lobby.tx():
        players=[dict(r) for r in lobby.db.execute("SELECT name,rating,wins,losses FROM players ORDER BY rating DESC,wins DESC,id LIMIT 1000")]
        rows=lobby.db.execute("""SELECT m.mode,m.completed,m.host_delta,m.guest_delta,m.host,m.winner,
          h.name host_name,g.name guest_name,a.evidence host_ev,b.evidence guest_ev
          FROM matches m JOIN players h ON h.id=m.host JOIN players g ON g.id=m.guest
          JOIN observed_candidates a ON a.match_id=m.id AND a.role='host'
          JOIN observed_candidates b ON b.match_id=m.id AND b.role='guest'
          WHERE m.state='complete' AND m.reason='matching_candidates_unverified' AND m.winner IS NOT NULL
          ORDER BY m.completed DESC,m.id DESC LIMIT 200""")
        history=[]
        for r in rows:
            a,b=json.loads(r["host_ev"]),json.loads(r["guest_ev"])
            history.append(dict(mode=r["mode"],completed=datetime.fromtimestamp(r["completed"],timezone.utc).isoformat(),
              host=r["host_name"],guest=r["guest_name"],host_character=CHARS[a["own_character"]],guest_character=CHARS[b["own_character"]],
              host_rounds=a["own_rounds"],guest_rounds=b["own_rounds"],winner="host" if r["winner"]==r["host"] else "guest",
              host_delta=r["host_delta"],guest_delta=r["guest_delta"]))
        # All completed ranked/free matches, not merely the recent history window.
        rows=lobby.db.execute("""WITH used AS (
          SELECT p.name,m.mode,CAST(json_extract(c.evidence,'$.own_character') AS INTEGER) character_id,
             CASE WHEN m.winner=p.id THEN 1 ELSE 0 END won
          FROM matches m JOIN observed_candidates c ON c.match_id=m.id
          JOIN players p ON p.id=CASE c.role WHEN 'host' THEN m.host ELSE m.guest END
          WHERE m.state='complete' AND m.reason='matching_candidates_unverified' AND m.winner IS NOT NULL)
          SELECT name,mode,character_id,sum(won) wins,count(*)-sum(won) losses
          FROM used WHERE character_id BETWEEN 0 AND 19 GROUP BY name,mode,character_id
          ORDER BY character_id,mode,wins DESC,losses ASC,name LIMIT 40000""")
        characters=[dict(name=r["name"],mode=r["mode"],character=CHARS[r["character_id"]],wins=r["wins"],losses=r["losses"]) for r in rows]
        return {"scope":"trial","generated_at":datetime.now(timezone.utc).isoformat(),"players":players,"history":history,"characters":characters}
def fingerprint(data):
    return hashlib.sha256(json.dumps({k:v for k,v in data.items() if k!="generated_at"},ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def publish(data,url,key,send=None):
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/?",url) or not key.startswith("sb_secret_"):raise ValueError("expected HTTPS project URL and secret key")
    if data.get("scope")!="trial":raise ValueError("trial only")
    req=urllib.request.Request(url.rstrip("/")+"/rest/v1/sokurank_trial_stats?on_conflict=scope",
        data=json.dumps(data,ensure_ascii=False,separators=(",",":")).encode(),
        headers={"apikey":key,"Content-Type":"application/json","Prefer":"resolution=merge-duplicates,return=minimal"},method="POST")
    if send:return send(req)
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as r:
        if r.status not in (200,201,204):raise OSError("sync failed")
class Sync:
    def __init__(self,folder,out,sender=None,clock=time.monotonic):
        self.folder=Path(folder);self.out=Path(out);self.sender=sender;self.clock=clock
        self.local_hash=None;self.remote_hash=None;self.failures=0;self.retry_at=0
    def tick(self):
        with InternetLobby(self.folder) as lobby:data=snapshot(lobby)
        h=fingerprint(data)
        if self.local_hash!=h:
            atomic_write(self.out,(json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode())
            self.local_hash=h
        if self.sender and h!=self.remote_hash and self.clock()>=self.retry_at:
            try:self.sender(data)
            except Exception:
                self.failures+=1;self.retry_at=self.clock()+min(300,15*2**min(self.failures-1,5))
                return "retry"
            self.remote_hash=h;self.failures=0;self.retry_at=0;return "published"
        return "unchanged" if self.sender else "local"
def main():
    p=argparse.ArgumentParser(description="Trial web export. No external writes without explicit opt-in.")
    p.add_argument("folder");p.add_argument("--out",required=True);p.add_argument("--watch",action="store_true")
    p.add_argument("--interval",type=int,default=15);p.add_argument("--publish-trial",action="store_true")
    p.add_argument("--consent-to-public-stats",action="store_true")
    a=p.parse_args()
    if not 15<=a.interval<=3600:p.error("interval must be 15–3600 seconds")
    sender=None
    if a.publish_trial:
        if not a.consent_to_public_stats:p.error("confirm participant consent before public sync")
        url,key=os.environ["SOKURANK_SUPABASE_URL"],os.environ["SOKURANK_SUPABASE_SECRET"]
        sender=lambda data:publish(data,url,key)
    # Single writer lock per trial DB. Remove a stale lock only after verifying prior process exited.
    lock=Path(a.folder)/"web-stats.sync.lock"
    fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    try:
        os.write(fd,str(os.getpid()).encode());os.close(fd)
        sync=Sync(a.folder,a.out,sender)
        while True:
            status=sync.tick();print("web stats:",status,flush=True)
            if not a.watch:
                if status=="retry":raise SystemExit(1)
                break
            time.sleep(a.interval)
    except KeyboardInterrupt:pass
    finally:lock.unlink(missing_ok=True)
if __name__=="__main__":main()
