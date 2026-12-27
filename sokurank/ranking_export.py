"""Opt-in snapshot exporter. SQLite remains authoritative; no network by default."""
import argparse,json,os,re,urllib.request
from datetime import datetime,timezone
from pathlib import Path
from .internet_lobby import InternetLobby
from .settings import atomic_write
from .discord_oauth import NoRedirect
def snapshot(lobby):
    rows=lobby.db.execute("SELECT name,rating,wins,losses FROM players ORDER BY rating DESC,wins DESC,id LIMIT 1000")
    return {"scope":"trial","generated_at":datetime.now(timezone.utc).isoformat(),"players":[dict(r) for r in rows]}
def publish(data,url,key,send=None):
    # Only project-hosted HTTPS and an elevated server-only modern key.
    if not re.fullmatch(r"https://[a-z0-9-]+\.supabase\.co/?",url) or not key.startswith("sb_secret_"):
        raise ValueError("expected project HTTPS URL and sb_secret_ server key")
    if data.get("scope")!="trial":raise ValueError("trial export only")
    req=urllib.request.Request(url.rstrip("/")+"/rest/v1/sokurank_trial_ranking?on_conflict=scope",
        data=json.dumps(data,ensure_ascii=False).encode(),
        headers={"apikey":key,"Content-Type":"application/json","Prefer":"resolution=merge-duplicates,return=minimal"},method="POST")
    if send: return send(req)
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as r:
        if r.status not in (200,201,204):raise OSError("ranking synchronization failed")
def main():
    p=argparse.ArgumentParser(description="Export isolated trial ranking; local JSON by default")
    p.add_argument("folder");p.add_argument("--out",required=True);p.add_argument("--publish-trial",action="store_true")
    a=p.parse_args()
    with InternetLobby(a.folder) as l:data=snapshot(l)
    atomic_write(Path(a.out),(json.dumps(data,ensure_ascii=False,indent=2)+"\n").encode())
    if a.publish_trial:
        publish(data,os.environ["SOKURANK_SUPABASE_URL"],os.environ["SOKURANK_SUPABASE_SECRET"])
        print("Trial snapshot synchronized")
    else:print("Local JSON only; no remote writes")
if __name__=="__main__":main()
