"""Read-only reconciliation of isolated trial rating ledger; no sanctions/remote writes."""
import argparse,json
from pathlib import Path
from .matchmaking import elo_delta
from .settings import atomic_write
def audit(db):
    # Caller supplies a read-only SQLite connection or a consistent transaction.
    players={r["id"]:dict(r) for r in db.execute("SELECT id,name,rating,wins,losses FROM players")}
    expected={p:[1500,0,0] for p in players};issues=[]
    def issue(mid,code):issues.append({"match_id":mid,"code":code})
    rows=db.execute("""SELECT m.*,e.match_id ledger_id,e.host_before,e.guest_before,e.host_delta ledger_host_delta,e.guest_delta ledger_guest_delta
      FROM matches m LEFT JOIN trial_rating_events e ON e.match_id=m.id
      WHERE m.state='complete' OR e.match_id IS NOT NULL ORDER BY m.completed,m.rowid""")
    for m in rows:
        mid=m["id"];h,g=m["host"],m["guest"]
        if m["mode"]!="ranked" or m["state"]!="complete":
            if m["ledger_id"]:issue(mid,"unexpected_rating_event")
            continue
        if not m["ledger_id"]:issue(mid,"missing_rating_event");continue
        if m["winner"] not in (h,g):issue(mid,"invalid_winner");continue
        won=m["winner"]==h;delta=elo_delta(m["host_rating"],m["guest_rating"],won)
        if (m["host_before"],m["guest_before"])!=(m["host_rating"],m["guest_rating"]):issue(mid,"ledger_baseline_mismatch")
        if (m["host_delta"],m["guest_delta"],m["ledger_host_delta"],m["ledger_guest_delta"])!=(delta,-delta,delta,-delta):issue(mid,"delta_mismatch")
        if (expected[h][0],expected[g][0])!=(m["host_rating"],m["guest_rating"]):issue(mid,"rating_chain_mismatch")
        for p,d,w in ((h,delta,won),(g,-delta,not won)):
            expected[p][0]+=d;expected[p][1]+=int(w);expected[p][2]+=int(not w)
    accounts=[]
    for p,r in players.items():
        actual=[r["rating"],r["wins"],r["losses"]]
        if actual!=expected[p]:accounts.append({"name":r["name"],"expected":expected[p],"actual":actual})
    flags=[dict(r) for r in db.execute("SELECT match_id,code,created FROM integrity_flags ORDER BY created,match_id")]
    desync=[dict(r) for r in db.execute("""SELECT p.name,count(*) reports FROM desync_reports d JOIN matches m ON m.id=d.match_id
        JOIN players p ON p.id=CASE d.role WHEN 'host' THEN m.host ELSE m.guest END GROUP BY p.id ORDER BY reports DESC,p.name""")]
    return {"trial_only":True,"ledger_ok":not issues and not accounts,"issues":issues,"account_mismatches":accounts,"review_flags":flags,"desync_report_counts":desync}
def main():
    import sqlite3
    p=argparse.ArgumentParser();p.add_argument("folder");p.add_argument("--out",required=True);a=p.parse_args()
    folder=Path(a.folder).resolve()
    if (folder/"INTERNET_TRIAL_ONLY").is_file():name="sokurank-internet-trial.sqlite"
    elif (folder/"LAN_RANK_TEST_ONLY").is_file():name="sokurank-lan-phase8-trial.sqlite"
    else:raise ValueError("isolated trial folder required")
    from .internet_lobby import DB as internet_db
    if (folder/"INTERNET_TRIAL_ONLY").is_file():name=internet_db
    with sqlite3.connect((folder/name).resolve().as_uri()+"?mode=ro",uri=True) as db:
        db.row_factory=sqlite3.Row;db.execute("BEGIN");result=audit(db)
    atomic_write(Path(a.out),(json.dumps(result,ensure_ascii=False,indent=2)+"\n").encode())
    print("Trial ledger:", "PASS" if result["ledger_ok"] else "REVIEW")
    if not result["ledger_ok"]:raise SystemExit(1)
if __name__=="__main__":main()
