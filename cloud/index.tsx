import { Database } from "bun:sqlite";
import { randomBytes, createHash } from "node:crypto";

const env=Bun.env, local=env.TF_LOCAL==="1" && !env.RAILWAY_PROJECT_ID;
const port=Number(env.PORT||8080);
const origin=local?"http://127.0.0.1:"+port:"https://"+env.RAILWAY_PUBLIC_DOMAIN;
const key=env.OWNER_HASH||"";
if(!/^[a-f0-9]{64}$/.test(key)||(!local && env.RAILWAY_VOLUME_MOUNT_PATH!=="/data")) throw Error("Configure owner and volume");
const db=new Database(local?":memory:":"/data/forge.sqlite",{create:true});
db.exec(`
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT UNIQUE,role TEXT,hash TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY,member INTEGER,expires INTEGER);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT,member INTEGER,title TEXT,status TEXT,browser TEXT,viewport TEXT,duration INTEGER,steps INTEGER,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY,actor TEXT,action TEXT,created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS billing(id INTEGER PRIMARY KEY, customer TEXT);
`);
const run=(sql,...p)=>db.query(sql).run(...p);
const one=(sql,...p)=>db.query(sql).get(...p) as any;
const all=(sql,...p)=>db.query(sql).all(...p);
run("INSERT INTO members VALUES(1,'Owner','owner',?) ON CONFLICT(id) DO UPDATE SET hash=excluded.hash",key);
const token=()=>randomBytes(32).toString("hex");
const hash=(s:string)=>createHash("sha256").update(s).digest("hex");
const billing=!!(env.STRIPE_TEST_KEY?.startsWith("sk_test_") && /^price_[A-Za-z0-9]+$/.test(env.STRIPE_PRICE||""));
async function stripe(path:string,data?:Record<string,string>){
 const response=await fetch("https://api.stripe.com/v1/"+path,{method:data?"POST":"GET",
 headers:{Authorization:"Bearer "+env.STRIPE_TEST_KEY},body:data?new URLSearchParams(data):undefined,
 signal:AbortSignal.timeout(8000),redirect:"error"});
 if(!response.ok)throw Error("Sandbox unavailable");
 return await response.json() as any;
}
async function plan(){
 const customer=one("SELECT customer FROM billing WHERE id=1")?.customer;
 if(!billing||!customer)return {limit:100,pro:false};
 const subs=await stripe("subscriptions?customer="+encodeURIComponent(customer)+"&status=active&limit=100");
 const pro=subs.data.some(s=>s.livemode===false&&s.items.data.some(i=>i.price.id===env.STRIPE_PRICE));
 return {limit:pro?1000:100,pro};
}
const failures=new Map<string,number>();
let windowStart=0;
const cookie=local?"tf":"__Host-tf";
function session(value:string,age:number){
 return {"Set-Cookie":cookie+"="+value+"; Path=/; HttpOnly; SameSite=Strict; Max-Age="+age+(local?"":"; Secure")};
}
const json=(v:any,h={})=>Response.json(v,{headers:h});
const error=(status:number,message:string)=>Response.json({error:message},{status});
const deny=()=>error(403,"Access denied");
async function handle(req:Request){
 const path=new URL(req.url).pathname;
 if(path==="/health")return json({ok:one("SELECT 1 AS ok").ok===1});
 if(req.headers.get("host")!==new URL(origin).host)return deny();
 if(req.method==="GET"&&path==="/")return new Response(html,{headers:{"Content-Type":"text/html; charset=utf-8"}});
 if(req.method==="GET"&&path==="/app.js")return new Response(js,{headers:{"Content-Type":"text/javascript"}});
 if(req.method!=="POST"||req.headers.get("origin")!==origin||req.headers.get("content-type")!=="application/json")return deny();
 const now=Date.now();
 if(now-windowStart>60000){failures.clear();windowStart=now}
 const bytes=Number(req.headers.get("content-length"));
 if(!bytes||bytes>4096)return error(413,"Payload too large");
 let body:any;
 try{body=await req.json()}catch{return error(400,"Invalid JSON")}
 if(!body||typeof body!=="object")return error(400,"Invalid request");
 if(path==="/login"){
   const ip=local?"local":req.headers.get("x-real-ip")||"shared";
   if((failures.get(ip)||0)>=12||failures.size>5000)return error(429,"Wait one minute before retrying");
   const member=one("SELECT id FROM members WHERE hash=?",hash(String(body.key)));
   if(!member){failures.set(ip,(failures.get(ip)||0)+1);return deny()}
   const sid=token();
   run("DELETE FROM sessions WHERE expires<=? OR member=?",now,member.id);
   run("INSERT INTO sessions VALUES(?,?,?)",hash(sid),member.id,now+28800000);
   return json({ok:true},session(sid,28800));
 }
 const sid=hash((req.headers.get("cookie")||"").split(/; */).find(x=>x.startsWith(cookie+"="))?.split("=")[1]||"");
 const user=()=>one("SELECT id,name,role FROM members JOIN sessions ON member=id WHERE sessions.hash=? AND expires>?",sid,Date.now());
 const actor=user();
 if(!actor)return error(401,"Sign in with your team key");
 const owner=actor.role==="owner";
 function audit(action:string){
  run("INSERT INTO activity(actor,action) VALUES(?,?)",actor.name,action);
  run("DELETE FROM activity WHERE id <= (SELECT max(id)-500 FROM activity)");
 }
 if(path==="/logout"){run("DELETE FROM sessions WHERE hash=?",sid);return json({},session("",0))}
 if(path==="/team"){
   const tier=await plan().catch(()=>({limit:100,pro:false,unavailable:true}));
   if(!user())return deny();
   return json({actor,tier,billing,runs:all("SELECT * FROM runs ORDER BY id DESC LIMIT 100"),
    count:one("SELECT COUNT(*) AS n FROM runs").n,
    members:owner?all("SELECT id,name,role FROM members"):[],
    audit:owner?all("SELECT * FROM activity ORDER BY id DESC LIMIT 12"):[]});
 }
 if(path==="/share"&&actor.role!=="viewer"){
  const {title,status,browser,viewport,duration,steps}=body;
  if(typeof title!=="string"||!title.trim()||title.length>100||!["Passed","Failed"].includes(status)
   ||!["msedge","chrome","firefox"].includes(browser)||!["desktop","phone","tablet"].includes(viewport)
   ||![steps,duration].every(n=>Number.isSafeInteger(n)&&n>=0&&n<=86400000))return error(400,"Invalid run summary");
  const tier=await plan();
  if(!user())return deny();
  if(one("SELECT count(*) AS n FROM runs").n>=tier.limit)return error(409,"Workspace full. Ask the owner to remove older runs.");
  run("INSERT INTO runs(member,title,status,browser,viewport,duration,steps) VALUES(?,?,?,?,?,?,?)",actor.id,title,status,browser,viewport,duration,steps);
  audit("Shared a run");
  return json({ok:true});
 }
 if(!owner)return deny();
 if(path==="/invite"){
  if(typeof body.name!=="string"||!/^[A-Za-z0-9_-]{2,32}$/.test(body.name)||!["editor","viewer"].includes(body.role))return error(400,"Use 2–32 letters, digits, underscores or hyphens");
  if(one("SELECT COUNT(*) AS n FROM members").n>=25||one("SELECT id FROM members WHERE lower(name)=lower(?)",body.name))return error(409,"Name taken or 25 seats in use");
  const secret=token();
  run("INSERT INTO members(name,role,hash) VALUES(?,?,?)",body.name,body.role,hash(secret));
  audit("Invited "+body.name+" as "+body.role);
  return json({key:secret});
 }
 if(path==="/revoke"&&Number.isSafeInteger(body.id)&&body.id>1){
  run("DELETE FROM members WHERE id=?",body.id);run("DELETE FROM sessions WHERE member=?",body.id);
  audit("Revoked seat #"+body.id);return json({});
 }
 if(path==="/remove"&&Number.isSafeInteger(body.id)){
  run("DELETE FROM runs WHERE id=?",body.id);audit("Removed run #"+body.id);return json({});
 }
 if(billing&&(path==="/checkout"||path==="/portal")){
   let customer=one("SELECT customer FROM billing WHERE id=1")?.customer;
   if(!customer){
     const created=await stripe("customers",{description:"TestForge staging"});
     run("INSERT OR IGNORE INTO billing VALUES(1,?)",created.id);
     customer=one("SELECT customer FROM billing WHERE id=1").customer;
   }
   const manage=path==="/portal"||(await plan()).pro;
   const result=manage?await stripe("billing_portal/sessions",{customer,return_url:origin}):
    await stripe("checkout/sessions",{customer,mode:"subscription","line_items[0][price]":env.STRIPE_PRICE!,
     "line_items[0][quantity]":"1",success_url:origin,cancel_url:origin});
   if(!/^https:\/\/(checkout|billing)\.stripe\.com\//.test(result.url))return deny();
   audit("Opened Stripe sandbox");return json({url:result.url});
 }
 return deny();
}

const html="<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content=\"width=device-width,initial-scale=1\"><title>TestForge AI · Team</title>\n<style>\n*{box-sizing:border-box}body{margin:auto;max-width:1090px;padding:4vw;background:#0a0e18;color:#f2f5ff;font:15px/1.6 system-ui}header,.row{display:flex;gap:14px;align-items:center;flex-wrap:wrap}header{border-bottom:1px solid #343b50;padding-bottom:20px}b{font-size:20px}small,label,p{color:#b1bed4}h1{font-size:clamp(28px,5vw,44px);letter-spacing:-1.5px;line-height:1.12}article{background:#121a2b;border:1px solid #28334a;padding:22px;border-radius:16px;margin:18px 0}button,input,select{max-width:100%;background:#1f2a41;color:inherit;border:1px solid #44516b;font:inherit;padding:10px 15px;border-radius:9px}button{cursor:pointer}button:hover{border-color:#77dfc0}.accent{background:#74f0cf;color:#071815;font-weight:700}.tag,.Passed{color:#74f0cf}.Failed,#msg{color:#ffa791}.item{border-top:1px solid #28334a;padding:14px 0;overflow-wrap:anywhere}.item span{flex:1;min-width:110px}#login{max-width:510px;margin:10vh auto}#login input,#secret{width:100%;margin:12px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}#msg{position:sticky;top:0;background:#0a0e18}summary{cursor:pointer}button[hidden],[hidden]{display:none}\n</style><header><b>TestForge <span class=tag>AI</span></b><small>TEAM WORKSPACE &nbsp; / &nbsp; STAGING</small><span style=\"flex:1\"></span><span id=me></span><button hidden id=logout>Sign out</button></header>\n<p id=msg role=alert></p>\n<article id=login><small class=tag>INVITE ONLY</small><h1>Sign in to your team</h1><form id=enter><label>Private access key<input id=key type=password autocomplete=current-password required></label><button class=accent>Sign in</button></form><p>Ask your workspace owner for a personal key. Keep it private.</p></article>\n<main hidden id=home><h1>Shared test runs</h1><div class=row><b id=stats></b><button id=refresh>Refresh</button></div>\n<article id=share><h3>Share a result</h3><p>In the desktop app, choose Team summary. Review the exported file here before sharing. Use a non-sensitive title.</p><input type=file id=file accept=\".json\"><pre id=preview></pre><button class=accent id=upload hidden>Share with team</button></article>\n<article><div class=row><b>Latest 100</b><select id=filter aria-label=\"Filter by result\"><option>All</option><option>Passed</option><option>Failed</option></select></div><div id=runs></div></article>\n<div id=admin><article><h2>People</h2><div id=members></div><form id=invite class=row><input id=name placeholder=\"Teammate name\" required><select id=role aria-label=Role><option>viewer</option><option>editor</option></select><button>Create private key</button></form><label hidden id=issued>Copy once and send privately. Treat this key like a password.<input readonly id=secret><button id=hide>Hide key</button></label></article>\n<article><h2>Plan & usage</h2><p id=plan></p><button hidden id=checkout>Try Pro in Stripe sandbox</button> <button hidden id=portal>Manage test subscription</button></article><article><details><summary>Recent activity</summary><div id=audit></div></details></article></div></main><script src=\"/app.js\"></script></html>";
const js="const $=id=>document.getElementById(id)\nlet team,summary\nasync function api(path,data={}){\n $('msg').textContent=''\n const res=await fetch('/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})\n const out=await res.json()\n if(res.status===401){$('home').hidden=true;$('login').hidden=false;$('logout').hidden=true;$('me').textContent='';$('hide').click()}\n if(!res.ok)throw Error(out.error||'Request unavailable')\n return out\n}\nwindow.onunhandledrejection=e=>{$('msg').textContent=e.reason.message}\nfunction row(id,text,action,handler,tag){\n const line=document.createElement('div'),label=document.createElement('span')\n line.className='row item';label.textContent=text;line.append(label)\n if(tag){const s=document.createElement('strong');s.textContent=tag;s.className=tag;line.append(s)}\n if(action){const btn=document.createElement('button');btn.textContent=action;btn.onclick=handler;line.append(btn)}\n $(id).append(line)\n}\nfunction draw(){\n $('runs').replaceChildren()\n const rows=team.runs.filter(r=>$('filter').value==='All'||r.status===$('filter').value)\n for(const r of rows)row('runs',r.title+' · '+r.browser+' / '+r.viewport+' · '+r.steps+' steps · '+r.duration+' ms · '+r.created+' UTC',team.actor.role==='owner'?'Remove':'',async()=>{if(confirm('Remove this shared result?')){await api('remove',{id:r.id});await refresh()}},r.status)\n if(!rows.length)$('runs').textContent='No shared results for this selection.'\n}\nasync function refresh(){\n team=await api('team')\n const {actor,tier}=team\n $('login').hidden=true;$('logout').hidden=$('home').hidden=false\n $('me').textContent=actor.name+' · '+actor.role\n $('stats').textContent=team.count+' / '+tier.limit+' results stored'\n $('share').hidden=actor.role==='viewer';$('admin').hidden=actor.role!=='owner'\n draw()\n $('members').replaceChildren();$('audit').replaceChildren()\n for(const m of team.members)row('members',m.name+' · '+m.role,m.id===1?'':'Revoke',async()=>{if(confirm('Revoke this key and session?')){await api('revoke',{id:m.id});$('hide').click();await refresh()}})\n for(const a of team.audit)row('audit',a.created+' UTC · '+a.actor+' · '+a.action)\n $('plan').textContent=(tier.pro?'Pro test':'Free')+' · '+tier.limit+' results. Live payments disabled. '+(tier.unavailable?'Stripe unavailable.':team.billing?'Test mode only.':'Stripe sandbox not configured.')\n $('checkout').hidden=!team.billing||tier.pro;$('portal').hidden=!team.billing\n}\n$('filter').onchange=draw;$('refresh').onclick=refresh\n$('enter').onsubmit=async e=>{e.preventDefault();await api('login',{key:$('key').value.trim()});$('key').value='';await refresh()}\n$('logout').onclick=async()=>{await api('logout');location.reload()}\n$('invite').onsubmit=async e=>{e.preventDefault();const r=await api('invite',{name:$('name').value,role:$('role').value});$('secret').value=r.key;$('issued').hidden=false;await refresh()}\n$('hide').onclick=()=>{$('secret').value='';$('issued').hidden=true}\n$('file').onchange=async()=>{\n $('upload').hidden=true;$('preview').textContent=''\n const f=$('file').files[0];if(!f)return\n if(f.size>4096)throw Error('Select a Team summary under 4 KB.')\n const {title,status,browser,viewport,duration,steps}=JSON.parse(await f.text())\n if(!Number.isInteger(steps)||!title)throw Error('Choose a Team summary.')\n summary={title,status,browser,viewport,duration,steps}\n $('preview').textContent=JSON.stringify(summary,null,2);$('upload').hidden=false\n}\n$('upload').onclick=async()=>{await api('share',summary);$('upload').hidden=true;$('file').value='';$('preview').textContent='';await refresh()}\nfor(const id of ['checkout','portal'])$(id).onclick=async()=>location.assign((await api(id)).url)\nrefresh().catch(e=>{if(e.message!=='Sign in with your team key')$('msg').textContent=e.message})";
Bun.serve({port,hostname:local?"127.0.0.1":"0.0.0.0",maxRequestBodySize:4096,
 async fetch(req){
  let r;
  try{r=await handle(req)}catch{r=error(503,"Service temporarily unavailable")}
  r.headers.set("Cache-Control","no-store");
  r.headers.set("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
  r.headers.set("X-Content-Type-Options","nosniff");
  r.headers.set("Referrer-Policy","no-referrer");
  if(!local)r.headers.set("Strict-Transport-Security","max-age=86400");
  return r;
 }
});
