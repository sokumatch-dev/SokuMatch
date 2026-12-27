// Offline JS behavior tests with a minimal DOM and mocked fetch; no network.
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const source=fs.readFileSync(require("node:path").join(__dirname,"../web/ranking.js"),"utf8");
const snapshot={scope:"trial",generated_at:"2026-12-19T00:00:00Z",players:[
 {name:"Alpha",rating:1530,wins:3,losses:2},
 {name:"<img src=x onerror=alert(1)>",rating:1510,wins:1,losses:0},
 {name:"Beta",rating:1490,wins:0,losses:2}
],history:[{mode:"ranked",completed:"2026-12-19T00:00:00Z",host:"Alpha",guest:"Beta",host_character:"レミリア",guest_character:"霊夢",host_rounds:2,guest_rounds:1,winner:"host",host_delta:16,guest_delta:-16}],
 characters:[{name:"Alpha",mode:"ranked",character:"レミリア",wins:3,losses:1},{name:"Beta",mode:"ranked",character:"レミリア",wins:1,losses:0}]};
function element(){
 return {children:[],textContent:"",value:"",hidden:true,events:{},append(x){this.children.push(x);},replaceChildren(){this.children=[];},addEventListener(name,cb){this.events[name]=cb;}};
}
async function run(config,body){
 const els=Object.fromEntries(["search","sort","rows","empty","players","top","games","status","historyMode","historySearch","historyRows","historyEmpty","character","characterMode","characterSort","characterRows","characterEmpty","profilePlayer","profileSummary","profileCharacters","profileMatches"].map(i=>[i,element()]));
 els.sort.value="rating";els.historyMode.value="all";els.characterMode.value="ranked";els.characterSort.value="wins";
 const calls=[];
 const ctx=vm.createContext({document:{getElementById:i=>els[i],createElement:()=>element()},fetch:async(url,options)=>{calls.push([url,options]);return {ok:true,json:async()=>url.endsWith("config.json")?config:body};}});
 await vm.runInContext(source,ctx);
 return {els,calls};
}
(async()=>{
 const {els,calls}=await run({source:"local"},snapshot);
 assert.equal(els.players.textContent,3);
 assert.equal(els.top.textContent,1530);
 assert.equal(els.games.textContent,4);
 assert.equal(calls.length,2);
 els.profilePlayer.value="Alpha";els.profilePlayer.events.change();
 assert.match(els.profileSummary.textContent,/R 1530/);
 assert.equal(els.profileCharacters.children.length,1);
 assert.equal(els.profileMatches.children.length,1);
 assert.equal(els.profileMatches.children[0].children[4].textContent,"勝利");
 assert.equal(els.historyRows.children.length,1);
 assert.equal(els.historyRows.children[0].children[2].textContent,"2 - 1");
 els.historyMode.value="free";els.historyMode.events.change();assert.equal(els.historyRows.children.length,0);
 els.character.value="レミリア";els.character.events.change();assert.equal(els.characterRows.children.length,2);
 assert.equal(els.characterRows.children[0].children[1].textContent,"Alpha");
 els.characterSort.value="rate";els.characterSort.events.change();assert.equal(els.characterRows.children[0].children[1].textContent,"Beta");
 assert.equal(els.rows.children[1].children[1].textContent,snapshot.players[1].name);
 els.sort.value="rate";els.sort.events.change();
 assert.equal(els.rows.children[0].children[1].textContent,snapshot.players[1].name);
 els.search.value="Beta";els.search.events.input();
 assert.equal(els.rows.children.length,1);
 assert.equal(els.rows.children[0].children[0].textContent,"3");
 els.search.value="missing";els.search.events.input();assert.equal(els.empty.hidden,false);
 const s=await run({source:"supabase",url:"https://example.supabase.co",key:"sb_publishable_EXAMPLE"},[snapshot]);
 assert.equal(s.calls[1][1].headers.apikey,"sb_publishable_EXAMPLE");
 assert.equal(s.els.players.textContent,3);
 const bad=await run({source:"supabase",url:"https://example.supabase.co",key:"sb_secret_EXAMPLE"},[snapshot]);
 assert.equal(bad.calls.length,1);assert.match(bad.els.status.textContent,/取得できません/);
 const invalid=await run({source:"local"},{scope:"production",players:[]});
 assert.match(invalid.els.status.textContent,/取得できません/);
 console.log("Web ranking/history/character filter/sort/escaped text/public-key validation: PASS");
})().catch(e=>{console.error(e);process.exitCode=1;});
