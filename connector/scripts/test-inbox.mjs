import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import app from '../worker/index.js';

const db=new DatabaseSync(':memory:');
db.exec(readFileSync(new URL('../drizzle/0000_bridge.sql',import.meta.url),'utf8'));
db.exec(readFileSync(new URL('../drizzle/0001_groups.sql',import.meta.url),'utf8'));
function fake(db){
 function prepare(sql){return {bind(...args){const s=db.prepare(sql);return {first:async()=>s.get(...args)??null,run:async()=>({meta:{changes:Number(s.run(...args).changes)}}),all:async()=>({results:s.all(...args)})};},all:async()=>({results:db.prepare(sql).all()})};}
 return {prepare,batch:async stmts=>Promise.all(stmts.map(s=>s.run()))};
}
const env={DB:fake(db),BRIDGE_RELAY_KEY:'2'.repeat(64),BRIDGE_RELAY_TOKEN:'3'.repeat(64)};
async function http(path,payload,headers={}){
 return app.fetch(new Request('https://owner-qa.example'+path,{method:'POST',headers:{'content-type':'application/json',...headers},body:JSON.stringify(payload)}),env);
}
const relay=async p=>(await http('/api/relay',{auth:env.BRIDGE_RELAY_TOKEN,...p})).json();
const rpc=async (name,args={})=>{
 const r=await (await http('/mcp',{jsonrpc:'2.0',id:1,method:'tools/call',params:{name,arguments:args}},{'oai-authenticated-user-id':'synthetic-owner'})).json();
 return JSON.parse(r.result.content[0].text);
};
const denied=await http('/mcp',{jsonrpc:'2.0',id:1,method:'tools/list'});
assert.equal(denied.status,403);
const announce=await (await http('/mcp',{jsonrpc:'2.0',id:1,method:'events/list'},{'oai-authenticated-user-id':'synthetic-owner'})).json();
assert.equal(announce.result.events[0].name,'dots.telegram.message');
const advertised=await (await http('/mcp',{jsonrpc:'2.0',id:1,method:'tools/list'},{'oai-authenticated-user-id':'synthetic-owner'})).json();
assert.deepEqual(advertised.result.tools.map(x=>x.name),['dots_telegram_read','dots_telegram_reply','dots_telegram_media','dots_telegram_group_read','dots_telegram_group_reply']);
assert.equal((await http('/api/relay',{op:'get_verified',auth:'0'.repeat(64)})).status,403);
const companion='jt_'+'a'.repeat(32), anchor='jt_'+'b'.repeat(32);
const part={op:'tg_enqueue',id:companion,message_id:12,text:'Forwarded product photo',forwarded:true,quoted:false,bundle_companion:true};
const own={op:'tg_enqueue',id:anchor,message_id:13,text:'Find a price for this',forwarded:false,quoted:false,owner_instruction:'Find a price for this'};
await relay(part);
assert.equal((await relay({...own,bundle_members:[companion,companion]})).error,'invalid_bundle');
assert.equal((await relay({...own,bundle_members:[companion]})).accepted,true);
assert.equal((await rpc('dots_telegram_read',{message_key:companion})).status,'companion');
const envelope=await rpc('dots_telegram_read',{message_key:anchor});
assert.deepEqual(envelope.bundle.map(x=>[x.message_key,x.forwarded,x.owner_instruction]),[
 [companion,true,null],[anchor,false,'Find a price for this']
]);
assert.equal(envelope.bundle_incomplete,false);
assert.equal((await rpc('dots_telegram_reply',{message_key:companion,text:'Wrong'})).status,'already_handled');
assert.equal((await rpc('dots_telegram_reply',{message_key:anchor,text:'One reply'})).status,'queued');
assert.equal((await rpc('dots_telegram_reply',{message_key:anchor,text:'Duplicate'})).status,'already_handled');
const bundledJob=(await relay({op:'tg_claim_reply'})).job;
assert.equal(bundledJob.message_id,13);
assert.equal(bundledJob.text,'One reply');
assert.equal((await relay({op:'tg_finish_reply',id:anchor,state:'sent'})).accepted,true);
assert.equal((await rpc('dots_telegram_read',{message_key:anchor})).status,'sent');
assert.equal((await rpc('dots_telegram_read',{message_key:companion})).status,'not_found');
assert.equal((await relay({op:'tg_claim_reply'})).job,null);
console.log('Bundle uses one reply, preserves source trust flags, and erases companion content.');
const draft='jt_'+'c'.repeat(32), addition='jt_'+'d'.repeat(32), next='jt_'+'e'.repeat(32);
const now=Date.now;
const t0=Date.now();
Date.now=()=>t0;
try {
  assert.equal((await relay({...own,id:draft,message_id:101,live_draft:true})).accepted,true);
  const initial=await rpc('dots_telegram_read',{message_key:draft});
  assert.equal(initial.bundle_revision,0);
  assert.equal(initial.bundle.length,1);
  assert.equal((await rpc('dots_telegram_reply',{message_key:draft,text:'too fast',bundle_revision:0})).status,'bundle_wait');
  Date.now=()=>t0+3000;
  assert.equal((await relay({op:'tg_draft_append',id:draft,member:addition})).status,'appended');
  assert.equal((await relay({op:'tg_draft_append',id:draft,member:addition})).status,'appended');
  assert.equal((await rpc('dots_telegram_read',{message_key:draft})).bundle_incomplete,true);
  assert.equal((await rpc('dots_telegram_reply',{message_key:draft,text:'stale',bundle_revision:0})).status,'bundle_changed');
  Date.now=()=>t0+5000;
  assert.equal((await rpc('dots_telegram_reply',{message_key:draft,text:'still staging',bundle_revision:1})).status,'bundle_staging');
  assert.equal((await relay({...part,id:addition,message_id:102})).accepted,true);
  const after=await rpc('dots_telegram_read',{message_key:draft});
  assert.deepEqual(after.bundle.map(x=>x.message_key),[draft,addition]);
  assert.equal(after.bundle_revision,1);
  assert.equal(after.bundle_incomplete,false);
  assert.equal((await rpc('dots_telegram_reply',{message_key:draft,text:'missing revision'})).status,'bundle_changed');
  assert.equal((await rpc('dots_telegram_reply',{message_key:draft,text:'first and follow-up',bundle_revision:1})).status,'queued');
  assert.equal((await relay({op:'tg_draft_append',id:draft,member:next})).status,'closed');
  assert.equal((await relay({op:'tg_claim_reply'})).job.message_id,101);
  assert.equal((await relay({op:'tg_claim_reply'})).job,null);
  assert.equal((await relay({op:'tg_finish_reply',id:draft,state:'sent'})).accepted,true);
  assert.equal((await rpc('dots_telegram_read',{message_key:addition})).status,'not_found');
  await relay({...own,id:next,message_id:103,live_draft:true});
  Date.now=()=>t0+18000;
  assert.equal((await relay({op:'tg_draft_append',id:next,member:addition})).status,'closed');
} finally {Date.now=now;}
console.log('Immediate read, delayed append, stale reply blocked, one final send and bounded open time verified.');
const firstOfTen='jt_'+'f'.repeat(32);
const nine=Array.from({length:9},(_,i)=>'jt_'+(100+i).toString(16).padStart(32,'0'));
Date.now=()=>t0;
try {
  await relay({...own,id:firstOfTen,message_id:201,live_draft:true});
  Date.now=()=>t0+3200;
  assert.deepEqual((await relay({op:'tg_draft_append',id:firstOfTen,members:nine})).members,nine);
  for(const [i,id] of nine.entries())await relay({...part,id,message_id:202+i});
  const ten=await rpc('dots_telegram_read',{message_key:firstOfTen});
  assert.equal(ten.bundle_revision,9);
  assert.deepEqual(ten.bundle.map(x=>x.message_key),[firstOfTen,...nine]);
  Date.now=()=>t0+4500;
  assert.equal((await rpc('dots_telegram_reply',{message_key:firstOfTen,text:'one answer for ten',bundle_revision:9})).status,'queued');
  assert.equal((await relay({op:'tg_claim_reply'})).job.message_id,201);
  assert.equal((await relay({op:'tg_claim_reply'})).job,null);
} finally {Date.now=now;}
console.log('Nine additional messages are read together in one revision check, one final reply.');
const artAnchor='jt_'+'11223344'.repeat(4), wrongAnchor='jt_'+'55667788'.repeat(4), art='jf_'+'a'.repeat(32);
await relay({...own,id:artAnchor,message_id:311});
await relay({...own,id:wrongAnchor,message_id:312});
const artdata='JVBERi0xLjQKJSVFT0Y=';
assert.equal((await relay({op:'tg_artifact_part',id:art,index:0,data:artdata})).accepted,true);
assert.equal((await relay({op:'tg_artifact_commit',id:art,anchor:artAnchor,name:'A.pdf',bytes:14,sha256:'4'.repeat(64)})).accepted,true);
assert.equal((await relay({op:'tg_artifact_get',id:art,index:0})).data,null);
assert.equal((await rpc('dots_telegram_reply',{message_key:wrongAnchor,text:'Wrong anchor',artifact_id:art})).status,'artifact_unavailable');
assert.equal((await rpc('dots_telegram_reply',{message_key:artAnchor,text:'One attachment',artifact_id:art})).status,'queued');
const artJob=(await relay({op:'tg_claim_reply'})).job;
assert.equal(artJob.artifact.id,art);
assert.equal(artJob.message_id,311);
assert.equal((await relay({op:'tg_artifact_get',id:art,index:0})).data,artdata);
assert.equal((await relay({op:'tg_finish_reply',id:artAnchor,state:'sent'})).accepted,true);
assert.equal(db.prepare('SELECT COUNT(*) AS n FROM dots_telegram_media_part WHERE id=?').get(art).n,0);
assert.equal((await relay({op:'tg_artifact_get',id:art,index:0})).data,null);
console.log('Outbound attachment exact anchor, private claimed access, duplicate and cleanup verified.');
const group='jg_'+'12345678'.repeat(4);
const g={op:'tg_group_enqueue',id:group,message_id:7,actor_id:11,chat_id:-1234,thread_id:9,text:'Group fixture'};
assert.equal((await relay(g)).accepted,true);
assert.equal((await rpc('dots_telegram_group_read',{group_message_key:group})).text,'Group fixture');
assert.equal((await rpc('dots_telegram_group_reply',{group_message_key:group,text:'Public answer'})).status,'queued');
const gr=(await relay({op:'tg_group_claim'})).job;
assert.deepEqual([gr.chat_id,gr.actor_id,gr.message_id,gr.thread_id],[-1234,11,7,9]);
assert.equal((await relay({op:'tg_claim_reply'})).job,null);
assert.equal((await relay({op:'tg_group_finish',id:group,state:'sent'})).accepted,true);
const extractId='jt_'+'ef'.repeat(16);
await relay({...own,id:extractId,message_id:401,processed_attachment:{kind:'pdf_text',text:'Sample only'}});
assert.deepEqual((await rpc('dots_telegram_read',{message_key:extractId})).processed_attachment,{kind:'pdf_text',text:'Sample only'});
console.log('Group transport isolated; local extraction text round trip verified.');
