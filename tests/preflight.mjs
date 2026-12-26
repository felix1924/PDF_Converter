import assert from 'node:assert/strict';
import {checkScope} from '../dist/preflight.js';
import {conversations} from '../dist/documents.js';

const result={
  remaining:'1, 3–5',omitted:'2',images:{pages:'1–3'},
  budget:{parts:[{ranges:'1',tokens:150},{ranges:'3–5',tokens:800}],tokens:950},
  checks:{p1:'1–3, 5',p2:'4',unreadable:'3',unreadable_outside:'7',instructions:'2, 4',
    partial:'3–5',same_text:['1, 4–5']},
  search:{candidate_only:'1, 3'},review:{context:'4–5',skipped:'6',excluded:'6, 8'}
};
const first=checkScope(result,'1','2',{pending:'4–5'});
assert.equal(first.scope,'1');
assert.equal(first.tokens,150);
assert.equal(first.instructions,'');
assert.equal(first.imageInstructions,'2');
assert.equal(first.imageExtra,'2–3');
assert.equal(first.same,'');
assert.equal(first.candidates,'1');
assert.equal(first.more,'3–5');
assert.equal(first.pending,'');
const last=checkScope(result,'2','2',{reviewed:'3',pending:'5'});
assert.equal(last.unresolved,'5');
assert.equal(last.p1,'3, 5');
assert.equal(last.noImage,'5');
assert.equal(last.instructions,'4');
assert.equal(last.pending,'5');
assert.equal(last.candidates,'3');
assert.equal(last.same,'4–5');
assert.equal(last.outside,'7');
assert.equal(last.blocked,'6');
assert.equal(last.count,3);
assert.equal(last.tokens,800);
const all=checkScope(result,'all','1–2');
assert.equal(all.same,'1, 4–5');
assert.equal(all.sentAgain,'1');
assert.equal(all.skipped,'2');
assert.equal(all.more,'');
assert.equal(all.count,4);
assert.equal(all.tokens,950);
const chats=conversations({pages:8,key:'example'},undefined);
chats.restore({active:1,chats:['1, 2','3–5']});
const copy=chats.snapshot();
copy.chats[1]='6';
assert.equal(chats.sent,'3–5');
for(const bad of [null,{}, {active:0,chats:['1','9']},{active:1,chats:['2']},{active:0,chats:[false]}]){
  assert.throws(()=>chats.restore(bad));
  assert.equal(chats.sent,'3–5');
}
console.log('Per-part checklist, retained images, omissions and chat snapshots passed.');
