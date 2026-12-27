"""Bounded client-only view of the v0.27 dashboard; no new server API."""
from pathlib import Path
import json
import time
from datetime import datetime,timezone,timedelta
from .settings import atomic_write

def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))[:100]

def publish(folder,rows):
    atomic_write(Path(folder)/"dashboard-status.ini",("[Dashboard]\n"+"".join(f"{k}={clean(v)}\n" for k,v in rows.items())).encode("utf-16"))

def render_snapshot(folder,d,now=None):
    if d.get("trial_only") is not True:raise ValueError("trial snapshot required")
    me=d["me"]
    rows={"updated_at":int(time.time() if now is None else now),
          "summary":f'{me["name"]}  R {me["rating"]}  {me["wins"]}W/{me["losses"]}L'}
    def rate(w,l):
        return f'{100*w/(w+l):.1f}%' if w+l else "未対戦"
    rows["summary_detail"]=f'ランク {me["wins"]+me["losses"]}戦 / 勝率 {rate(me["wins"],me["losses"])}'
    def put(prefix,items):
        rows[prefix+"_count"]=len(items)
        for i,(a,b) in enumerate(items):
            rows[f"{prefix}{i}"]=a
            rows[f"{prefix}{i}_detail"]=b
    put("rank",[(f'{i+1}. {p["name"]}  R{p["rating"]}',f'{p["wins"]}勝 {p["losses"]}敗 / {rate(p["wins"],p["losses"])}') for i,p in enumerate(d["ranking"][:24])])
    histories={"hist":[],"hist_rank":[],"hist_free":[]}
    for h in d["history"][:24]:
        if h["mode"] not in ("ranked","free"):continue
        mode="R" if h["mode"]=="ranked" else "F"
        state=h["state"]
        result={"win":"勝利","loss":"敗北","disputed":"保留","cancelled":"中止","expired":"失効"}.get(h["result"] if state=="complete" else state,"未確定")
        if h.get("reason")=="result_confirmation_timeout":result="未確定"
        elif h.get("reason")=="desync_reported":result="同期ズレ"
        elif h.get("reason")=="game_interrupted":result="中断"
        score=f'{h["score_own"]}-{h["score_peer"]}' if state=="complete" and h["score_own"] is not None and h["score_peer"] is not None else "-"
        delta=(f'R{h["delta"]:+d}' if h["delta"] is not None else "R未確定") if state=="complete" and mode=="R" else "レート変動なし"
        day=datetime.fromtimestamp(h["created"],timezone(timedelta(hours=9))).strftime("%m/%d %H:%M")
        # Character from a disputed candidate is not a settled result.
        char=h.get("character") if state=="complete" else None
        item=(f'{day} {mode} {result} {score} {h["opponent"]}', f'{char or "キャラ未確定"} / {delta}')
        histories["hist"].append(item)
        histories["hist_"+("rank" if mode=="R" else "free")].append(item)
    for prefix,items in histories.items():put(prefix,items)
    rows["char_count"]=min(20,len(d["characters"]))
    for mode in ("ranked","free"):
        items=[]
        for c in d["characters"][:20]:
            w,l=c[mode+"_wins"],c[mode+"_losses"]
            items.append((f'{c["name"]}  {w+l}戦',f'{w}勝 {l}敗 / 勝率 {rate(w,l)}'))
        put("char_rank" if mode=="ranked" else "char_free",items)
    # Do not persist unprojected server data. All values here are view-only.
    folder=Path(folder)
    publish(folder,rows)
    atomic_write(folder/"dashboard.json",json.dumps(rows,ensure_ascii=False,indent=2).encode("utf-8"))
