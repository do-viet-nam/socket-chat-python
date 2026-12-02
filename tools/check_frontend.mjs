// Module/DOM contract test, not a visual browser test.
import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../web');
const html = fs.readFileSync(path.join(root,'index.html'),'utf8');
class Element {
  constructor(id='') { this.id=id; this.value=''; this.childNodes=[]; this.hidden=false; this.classList={toggle(){},add(){},remove(){}}; this.dataset={}; this.scrollHeight=1000;this.scrollTop=0;this.clientHeight=500;this.firstChild={textContent:''};this.lastChild={textContent:''}; }
  append(...x){this.childNodes.push(...x)}
  replaceChildren(...x){this.childNodes=x}
  setAttribute(){} focus(){} close(){this.open=false} showModal(){this.open=true}
  querySelector(){return new Element()}
  get options(){return this.childNodes}
}
const ids=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element(m[1])]));
ids.get('info-panel').hidden=true;
const document={getElementById(id){ if(!id) return null; assert.ok(ids.has(id),'Missing DOM ID: '+id);return ids.get(id)},createElement:()=>new Element(),createElementNS:()=>new Element(),createTextNode:t=>({textContent:t}),createDocumentFragment:()=>new Element(),querySelectorAll:()=>[],addEventListener(){}};
const user={id:1,tag:'12345',display_name:'Thanh',instance:'test'};
const rows=Array.from({length:125},(_,i)=>({id:i+1,sender_id:1,sender:'Thanh',content:'Message '+i,timestamp:'2026-12-01T12:00:00Z'}));
const base={user,people:[],requests:[],rooms:[],conversations:[{key:'#54321',name:'Lan',user_id:2,group:false,online:false,last_id:125,sender_id:1,preview:'hello'}]};
let logged=false;
let timers=[];
const context=vm.createContext({document,console,location:{protocol:'http:',host:'test'},localStorage:{getItem:()=>null,setItem(){}},setTimeout:fn=>(timers.push(fn),timers.length),clearTimeout(){},WebSocket:class{close(){}},fetch:async(url,opts)=>{
 if(!logged)return {ok:false,status:401,json:async()=>({error:'SESSION_EXPIRED'})};
 const u=new URL(url,'http://test'); let result;
 if(u.pathname==='/api/select')result={target:JSON.parse(opts.body).target};
 else if(u.pathname==='/api/history'){const before=Number(u.searchParams.get('before_id'));const messages=rows.filter(r=>r.id<before).slice(-50);result={messages,has_more:messages.length===50};}
 else if(u.pathname==='/api/state'){const target=u.searchParams.get('target')||'';const after=Number(u.searchParams.get('after_id'));result={...base,target,messages:target?(after?rows.filter(r=>r.id>after).slice(0,50):rows.slice(-50)):[]};}
 else throw Error('Unexpected API '+url);
 return {ok:true,status:200,json:async()=>result};
}});
const modules=new Map();
function get(file){file=path.resolve(file);if(!modules.has(file))modules.set(file,new vm.SourceTextModule(fs.readFileSync(file,'utf8'),{context,identifier:file}));return modules.get(file)}
const app=get(path.join(root,'app.js'));
await app.link((specifier,parent)=>get(path.resolve(path.dirname(parent.identifier),specifier)));
await app.evaluate();
assert.equal(typeof ids.get('auth-form').onsubmit,'function');
assert.equal(typeof ids.get('load-older').onclick,'function');
const auth=get(path.join(root,'js/auth.js')).namespace;
const conv=get(path.join(root,'js/conversations.js')).namespace;
const {S}=get(path.join(root,'js/state.js')).namespace;
logged=true;await auth.enter(user);await conv.select('#54321');
assert.equal(S.rows.length,50);assert.equal(S.hasOlder,true);
await conv.loadOlder();await conv.loadOlder();assert.equal(S.rows.length,125);assert.equal(S.hasOlder,false);
rows.push({...rows[0],id:126,content:'new'});await conv.refresh();
assert.equal(S.rows.length,126);assert.equal(new Set(S.rows.map(r=>r.id)).size,126);
assert.equal(ids.get('message-input').disabled,false); // Offline compose enabled.
auth.resetAuth();assert.equal(S.user,null);
console.log('PASS: module exports/imports, DOM bindings, offline composer, 50+50+25 history, incremental merge, logout.');
