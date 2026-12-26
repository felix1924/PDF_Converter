import assert from 'node:assert/strict';
import {
  emptyMatter, markReview, matterStore, parseMatter, suggest, taskPrompt, without
} from '../dist/matter.js';

const book={pages:20,key:'edition-1',documents:[
  {id:'D001',title:'Index',category:'index',start:1,end:1},
  {id:'D002',title:'Charge sheet',category:'facts',start:2,end:4},
  {id:'D003',title:'Statement of PW1',category:'witness',start:5,end:8},
  {id:'D004',title:'Confidential client text',category:'instructions',start:8,end:10},
  {id:'D005',title:'Interview',group:'PW2',category:'interview',start:11,end:13},
  {id:'D006',title:'Defence',category:'pleadings',start:14,end:17},
  {id:'D007',title:'Receipts',category:'accounts',start:18,end:20}
]};
const chats={active:1,chats:['1, 3-5','8–9']};
assert.equal(suggest({...book,documents:[{category:'witness',possible_instructions:true,start:1,end:4}]},'cross').excluded,'1–4');
const entry=emptyMatter(book,chats);
entry.issues.push({name:'付款',roles:{general:'1, 2',claim:'4–8',defence:'16',witness:'6,7',
  contemporaneous:'18–20',check:'19'}});
entry.focus=0;

assert.equal(without(25,'4-8, 1–2, 20-25','2–5, 7, 21-22, 24-25'),'1, 6, 8, 20, 23');
assert.equal(without(25,'2–4,7,11–15,18,23–25','3–18,21–24'),'2, 25');
assert.equal(without(25,'1-12,5-23,24–25','1–25'),'');
assert.equal(without(25,'5–9, 9, 1-3, 3–4',''),'1–9');
for(const bad of ['21','0','3–1','1,','x','1–21','1,2,3.2',null,{},[1]]){
  assert.throws(()=>without(20,bad,''));
}
markReview(entry,'2, 5–8, 10','pending');
markReview(entry,'3–6, 12','reviewed');
markReview(entry,'5–7','clear');
assert.deepEqual([entry.pending,entry.reviewed],['2, 8, 10','3–4, 12']);
assert.deepEqual(entry.records,{active:1,chats:['1, 3-5','8–9']});
assert.throws(()=>markReview(entry,'1','sent'));

const raw=JSON.stringify(entry);
const restored=parseMatter(book,raw);
assert.equal(restored.issues[0].roles.general,'1–2');
assert.deepEqual(restored.records,{active:1,chats:['1, 3–5','8–9']});
assert.throws(()=>parseMatter({...book,key:'edition-2'},raw));
assert.throws(()=>parseMatter({...book,pages:19},raw));
for(const partial of [
  {format:'v0'}, {active:1}, {focus:null}, {focus:4}, {pending:'1-22'},
  {pending:'4,8'}, {reviewed:null}, {issues:[{}]}, {records:{active:0,chats:[]}},
  {records:{active:2,chats:['1']}}, {records:{active:0,chats:['1','x']}},
  {records:{active:0,chats:[5]}}, {issues:[...entry.issues,...entry.issues]},
  {issues:[{...entry.issues[0],name:'bad\nlabel'}]},
  {issues:[{...entry.issues[0],roles:{...entry.issues[0].roles,defence:'0'}}]},
  {issues:[{...entry.issues[0],roles:{...entry.issues[0].roles,another:'5'}}]},
  {transcript:'not allowed'}
])assert.throws(()=>parseMatter(book,JSON.stringify({...entry,...partial})));
for(const value of ['{','null','[]',' '.repeat(2*1024*1024+1)])assert.throws(()=>parseMatter(book,value));

const memory=new Map();
const storage={
  getItem:k=>memory.get(k)??null,setItem:(k,v)=>memory.set(k,v),removeItem:k=>memory.delete(k)
};
const store=matterStore(book,storage);
assert.equal(store.read(),null);
assert.equal(memory.size,0);
store.write(entry);
assert.equal(memory.size,1);
assert(!JSON.stringify([...memory]).includes('Confidential client text'));
const other=matterStore({...book,key:'edition-2'},storage);
assert.equal(other.read(),null);
const concurrent=matterStore(book,storage);
assert.deepEqual(concurrent.read(),restored);
store.write({...entry,pending:'8'});
assert.throws(()=>concurrent.write(entry));
assert.throws(()=>concurrent.write(null));
assert.equal(concurrent.read().pending,'8');
store.write(null);
assert.equal(store.read(),null);
assert.throws(()=>concurrent.write(entry));

assert.deepEqual(suggest(book,'overview').missing,['orders']);
assert.equal(suggest(book,'overview').pages,'1, 14–17');
assert.equal(suggest(book,'criminal').pages,'2–7, 11–13');
assert.equal(suggest(book,'criminal').excluded,'8');
assert.equal(suggest(book,'amounts').pages,'18–20');
assert.equal(suggest(book,'opening').pages,'2–7, 14–17');
assert.equal(suggest(book,'cross','Ｐｗ１').pages,'5–7');
assert.equal(suggest(book,'cross','pw2').pages,'11–13');
assert.equal(suggest(book,'cross','D003').count,3);
assert.equal(suggest(book,'cross','missing').count,0);
assert.equal(suggest(book,'issue').pages,'');
assert.equal(suggest(book,'issue','',entry.issues[0]).pages,'1–2, 4–7, 16, 18–20');
for(const task of ['overview','opening','criminal','cross','issue','amounts']){
  assert.match(taskPrompt(task),/PDF/);
  assert.doesNotMatch(taskPrompt(task),/PW1|Confidential/);
}
console.log('Issue groups, task scopes, review marks, exact-edition backups and storage conflicts passed.');
