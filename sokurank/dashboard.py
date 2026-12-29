"""Bounded client-only view of the v0.27 dashboard; no new server API."""
from pathlib import Path
import json
import time
from datetime import datetime,timezone,timedelta
from .settings import atomic_write

_CHAR_NAMES = {'霊夢': {'en': 'Reimu', 'zh-CN': '灵梦'}, '魔理沙': {'en': 'Marisa', 'zh-CN': '魔理沙'}, '咲夜': {'en': 'Sakuya', 'zh-CN': '咲夜'}, 'アリス': {'en': 'Alice', 'zh-CN': '爱丽丝'}, 'パチュリー': {'en': 'Patchouli', 'zh-CN': '帕秋莉'}, '妖夢': {'en': 'Youmu', 'zh-CN': '妖梦'}, 'レミリア': {'en': 'Remilia', 'zh-CN': '蕾米莉亚'}, '幽々子': {'en': 'Yuyuko', 'zh-CN': '幽幽子'}, '紫': {'en': 'Yukari', 'zh-CN': '紫'}, '萃香': {'en': 'Suika', 'zh-CN': '萃香'}, '鈴仙': {'en': 'Reisen', 'zh-CN': '铃仙'}, '文': {'en': 'Aya', 'zh-CN': '文'}, '小町': {'en': 'Komachi', 'zh-CN': '小町'}, '衣玖': {'en': 'Iku', 'zh-CN': '衣玖'}, '天子': {'en': 'Tenshi', 'zh-CN': '天子'}, '早苗': {'en': 'Sanae', 'zh-CN': '早苗'}, 'チルノ': {'en': 'Cirno', 'zh-CN': '琪露诺'}, '美鈴': {'en': 'Meiling', 'zh-CN': '美铃'}, '空': {'en': 'Utsuho', 'zh-CN': '空'}, '諏訪子': {'en': 'Suwako', 'zh-CN': '诹访子'}}

def clean(value):
    return "".join(c if c.isprintable() else " " for c in str(value))[:100]

def publish(folder,rows,filename="dashboard-status.ini"):
    atomic_write(Path(folder)/filename,("[Dashboard]\n"+"".join(f"{k}={clean(v)}\n" for k,v in rows.items())).encode("utf-16"))

def _render_rows(d,now,lang):
    if d.get("trial_only") is not True:raise ValueError("trial snapshot required")
    me=d["me"]
    rows={"updated_at":int(time.time() if now is None else now),
          "summary":f'{me["name"]}  R {me["rating"]}  {me["wins"]}W/{me["losses"]}L'}
    def t(ja,en,zh):
        return en if lang=="en" else zh if lang=="zh-CN" else ja
    def record(w,l):
        return t(f"{w}勝 {l}敗",f"{w}W {l}L",f"{w}胜 {l}负")
    def games(n):
        return t(f"{n}戦",f"{n} games",f"{n}场")
    def char_name(name):
        return _CHAR_NAMES.get(name,{}).get(lang,name)
    def rate(w,l):
        return f'{100*w/(w+l):.1f}%' if w+l else t("未対戦","No games","未对战")
    rows["summary_detail"]=f'{t("ランク","Ranked","排位")} {games(me["wins"]+me["losses"])} / {t("勝率","Win rate","胜率")} {rate(me["wins"],me["losses"])}'
    def put(prefix,items):
        rows[prefix+"_count"]=len(items)
        for i,(a,b) in enumerate(items):
            rows[f"{prefix}{i}"]=a
            rows[f"{prefix}{i}_detail"]=b
    put("rank",[(f'{i+1}. {p["name"]}  R{p["rating"]}',f'{record(p["wins"],p["losses"])} / {rate(p["wins"],p["losses"])}') for i,p in enumerate(d["ranking"][:24])])
    histories={"hist":[],"hist_rank":[],"hist_free":[]}
    for h in d["history"][:24]:
        if h["mode"] not in ("ranked","free"):continue
        mode="R" if h["mode"]=="ranked" else "F"
        state=h["state"]
        result={"win":t("勝利","Win","胜利"),"loss":t("敗北","Loss","失败"),"disputed":t("保留","Pending","待定"),"cancelled":t("中止","Cancelled","已取消"),"expired":t("失効","Expired","已失效")}.get(h["result"] if state=="complete" else state,t("未確定","Unconfirmed","未确认"))
        if h.get("reason")=="result_confirmation_timeout":result=t("未確定","Unconfirmed","未确认")
        elif h.get("reason")=="desync_reported":result=t("同期ズレ","Desync","同步异常")
        elif h.get("reason")=="game_interrupted":result=t("中断","Interrupted","中断")
        score=f'{h["score_own"]}-{h["score_peer"]}' if state=="complete" and h["score_own"] is not None and h["score_peer"] is not None else "-"
        delta=(f'R{h["delta"]:+d}' if h["delta"] is not None else t("R未確定","R pending","积分待定")) if state=="complete" and mode=="R" else t("レート変動なし","No rating change","积分不变")
        day=datetime.fromtimestamp(h["created"],timezone(timedelta(hours=9))).strftime("%m/%d %H:%M")
        # Character from a disputed candidate is not a settled result.
        char=h.get("character") if state=="complete" else None
        item=(f'{day} {mode} {result} {score} {h["opponent"]}', f'{char_name(char) if char else t("キャラ未確定","Character unconfirmed","角色未确认")} / {delta}')
        histories["hist"].append(item)
        histories["hist_"+("rank" if mode=="R" else "free")].append(item)
    for prefix,items in histories.items():put(prefix,items)
    rows["char_count"]=min(20,len(d["characters"]))
    for mode in ("ranked","free"):
        items=[]
        for c in d["characters"][:20]:
            w,l=c[mode+"_wins"],c[mode+"_losses"]
            items.append((f'{char_name(c["name"])}  {games(w+l)}',f'{record(w,l)} / {t("勝率","Win rate","胜率")} {rate(w,l)}'))
        put("char_rank" if mode=="ranked" else "char_free",items)
    return rows

def render_snapshot(folder,d,now=None):
    # Publish localized snapshots from structured values, never replace words within player names.
    now=int(time.time() if now is None else now)
    folder=Path(folder)
    rows=_render_rows(d,now,"ja")
    for lang in ("en","zh-CN"):
        publish(folder,_render_rows(d,now,lang),f"dashboard-status.{lang}.ini")
    # Do not persist unprojected server data. All values here are view-only.
    folder=Path(folder)
    publish(folder,rows)
    atomic_write(folder/"dashboard.json",json.dumps(rows,ensure_ascii=False,indent=2).encode("utf-8"))
