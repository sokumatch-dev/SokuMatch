"use strict";
const $=id=>document.getElementById(id);
let data=[],history=[],characters=[];
const pct=p=>p.wins+p.losses?100*p.wins/(p.wins+p.losses):null;
const numeric=n=>Number.isSafeInteger(n)&&n>=0;
function validate(s){
 if(s?.scope!=="trial"||!Array.isArray(s.players)||s.players.length>1000||!Number.isFinite(Date.parse(s.generated_at)))throw Error("invalid snapshot");
 if(!s.players.every(p=>typeof p.name==="string"&&p.name.length<=100&&numeric(p.rating)&&numeric(p.wins)&&numeric(p.losses)))throw Error("invalid players");
 if(s.history!==undefined&&(!Array.isArray(s.history)||s.history.length>200||!s.history.every(h=>["ranked","free"].includes(h.mode)&&["host","guest"].includes(h.winner)&&Number.isFinite(Date.parse(h.completed))&&[h.host,h.guest,h.host_character,h.guest_character].every(x=>typeof x==="string"&&x.length<=100)&&[h.host_rounds,h.guest_rounds].every(x=>numeric(x)&&x<=2)&&[h.host_delta,h.guest_delta].every(Number.isSafeInteger))))throw Error("invalid history");
 if(s.characters!==undefined&&(!Array.isArray(s.characters)||s.characters.length>40000||!s.characters.every(c=>["ranked","free"].includes(c.mode)&&typeof c.name==="string"&&c.name.length<=100&&typeof c.character==="string"&&c.character.length<=20&&numeric(c.wins)&&numeric(c.losses))))throw Error("invalid characters");
 return s;
}
function render(){
 const q=$("search").value.trim().toLocaleLowerCase();
 const sort=$("sort").value;
 const rows=data.filter(p=>p.name.toLocaleLowerCase().includes(q)).sort((a,b)=>
  (sort==="wins"?b.wins-a.wins:sort==="rate"?(pct(b)??-1)-(pct(a)??-1):0)||a.rank-b.rank);
 $("rows").replaceChildren();
 for(const p of rows){
  const tr=document.createElement("tr");
  for(const x of [p.rank,p.name,p.rating,p.wins,p.losses,pct(p)===null?"—":pct(p).toFixed(1)+"%"]){
   const td=document.createElement("td");td.textContent=String(x);tr.append(td);
  }
  $("rows").append(tr);
 }
 $("empty").hidden=rows.length!==0;
}
function appendRow(body,values){
 const tr=document.createElement("tr");
 for(const x of values){const td=document.createElement("td");td.textContent=String(x);tr.append(td);}
 body.append(tr);
}
function renderHistory(){
 if(!$("historyRows"))return;
 const q=$("historySearch").value.trim().toLocaleLowerCase(),mode=$("historyMode").value;
 const rows=history.filter(h=>(mode==="all"||mode===h.mode)&&[h.host,h.guest].some(n=>n.toLocaleLowerCase().includes(q)));
 $("historyRows").replaceChildren();
 for(const h of rows)appendRow($("historyRows"),[new Date(h.completed).toLocaleString("ja-JP"),h.host+" / "+h.host_character,h.host_rounds+" - "+h.guest_rounds,h.guest+" / "+h.guest_character,h[h.winner],h.host_delta+" / "+h.guest_delta]);
 $("historyEmpty").hidden=rows.length!==0;
}
function renderCharacters(){
 if(!$("characterRows"))return;
 const c=$("character").value,mode=$("characterMode").value,sort=$("characterSort").value;
 const rows=characters.filter(p=>p.character===c&&p.mode===mode).sort((a,b)=>(sort==="rate"?(pct(b)??-1)-(pct(a)??-1):sort==="games"?b.wins+b.losses-a.wins-a.losses:b.wins-a.wins)||b.wins-a.wins||a.name.localeCompare(b.name));
 $("characterRows").replaceChildren();
 rows.forEach((p,i)=>appendRow($("characterRows"),[i+1,p.name,p.wins,p.losses,pct(p)?.toFixed(1)+"%"]));
 $("characterEmpty").textContent=c?"該当する戦績がありません。":"キャラクターを選択してください。";$("characterEmpty").hidden=rows.length!==0;
}
function renderProfile(){
 if(!$("profilePlayer"))return;
 const p=data.find(x=>x.name===$("profilePlayer").value);
 $("profileCharacters").replaceChildren();$("profileMatches").replaceChildren();
 if(!p){$("profileSummary").textContent="プレイヤーを選択してください。";return;}
 $("profileSummary").textContent=p.name+" ｜ "+p.rank+"位 ｜ R "+p.rating+" ｜ "+p.wins+"勝 "+p.losses+"敗 ｜ "+(pct(p)===null?"—":pct(p).toFixed(1)+"%");
 const byChar=new Map();
 for(const c of characters.filter(c=>c.name===p.name)){
  if(!byChar.has(c.character))byChar.set(c.character,{character:c.character,ranked:{wins:0,losses:0},free:{wins:0,losses:0}});
  byChar.get(c.character)[c.mode]=c;
 }
 for(const c of [...byChar.values()].sort((a,b)=>b.ranked.wins+b.ranked.losses-a.ranked.wins-a.ranked.losses))appendRow($("profileCharacters"),[c.character,c.ranked.wins,c.ranked.losses,pct(c.ranked)===null?"—":pct(c.ranked).toFixed(1)+"%",c.free.wins+"勝 "+c.free.losses+"敗"]);
 for(const h of history.filter(h=>h.host===p.name||h.guest===p.name).slice(0,30)){
  const role=h.host===p.name?"host":"guest",other=role==="host"?"guest":"host";
  appendRow($("profileMatches"),[new Date(h.completed).toLocaleString("ja-JP"),h[other],h[role+"_character"],h[role+"_rounds"]+" - "+h[other+"_rounds"],h.winner===role?"勝利":"敗北",h[role+"_delta"]]);
 }
}
async function get(url,options){const r=await fetch(url,{cache:"no-store",...options});if(!r.ok)throw Error("fetch failed");return r.json();}
async function init(){
 try{
  const cfg=await get("./config.json");
  let s;
  if(cfg.source==="supabase"){
   if(!/^https:\/\/[a-z0-9-]+\.supabase\.co$/.test(cfg.url)||!/^sb_publishable_/.test(cfg.key))throw Error("invalid public config");
   const rows=await get(cfg.url+"/rest/v1/sokurank_trial_stats?scope=eq.trial&select=scope,generated_at,players,history,characters",{headers:{apikey:cfg.key},redirect:"error"});
   if(rows.length!==1)throw Error("snapshot missing");
   s=rows[0];
  }else if(cfg.source==="local")s=await get("./ranking.json");
  else throw Error("invalid source");
  validate(s);history=s.history??[];characters=s.characters??[];
  if($("character")){
   for(const c of [...new Set(characters.map(p=>p.character))]){const opt=document.createElement("option");opt.value=c;opt.textContent=c;$("character").append(opt);}
  }
  data=s.players.slice().sort((a,b)=>b.rating-a.rating||b.wins-a.wins).map((p,i)=>({...p,rank:i+1}));
  if($("profilePlayer"))for(const p of data){const opt=document.createElement("option");opt.value=p.name;opt.textContent=p.name;$("profilePlayer").append(opt);}
  $("players").textContent=data.length;$("top").textContent=data[0]?.rating??"—";
  $("games").textContent=data.reduce((n,p)=>n+p.wins+p.losses,0)/2;
  $("status").textContent="取得元："+(cfg.source==="local"?"ローカル":"Supabase")+" ｜ "+new Date(s.generated_at).toLocaleString("ja-JP");
  render();renderHistory();renderCharacters();
 }catch(e){$("status").textContent="ランキングを取得できません。設定と試験データを確認してください。";$("empty").hidden=false;}
}
$("search").addEventListener("input",render);$("sort").addEventListener("change",render);for(const id of ["historyMode","historySearch"])if($(id))$(id).addEventListener(id==="historySearch"?"input":"change",renderHistory);
for(const id of ["character","characterMode","characterSort"])if($(id))$(id).addEventListener("change",renderCharacters);
if($("profilePlayer"))$("profilePlayer").addEventListener("change",renderProfile);
init();
