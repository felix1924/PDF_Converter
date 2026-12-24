import assert from 'node:assert/strict';
import {isLocalServer, selectionFor, conversations, mergePages} from '../dist/documents.js';

const book = {pages: 6, documents: [
  {id: 'D001', start: 1, end: 2}, {id: 'D002', start: 3, end: 5}, {id: 'D003', start: 6, end: 6}
]};
assert.equal(selectionFor(book, [], '').count, 0);
assert.deepEqual(selectionFor(book, new Set(['D001']), 'd002，D001, 2–4,6'), {
  ids: ['D001', 'D002'], pages: '2–4,6', count: 6
});
assert.deepEqual(selectionFor(book, [], 'Ｄ００１、第 ３ 至 ５ 頁、6'), {
  ids: ['D001'], pages: '3-5,6', count: 6
});
assert.throws(()=>selectionFor(book, [], '第 6 至 3 頁'));
assert.throws(()=>selectionFor(book, [], '第 4 至 7 頁'));
for (const bad of ['d006', '7', '4-2', '-1', '1,', '0', '1.5', '1–7']) {
  assert.throws(() => selectionFor(book, [], bad));
}
assert.throws(() => selectionFor(book, ['D004'], '1'));
assert.ok(isLocalServer('http://127.0.0.1:8787'));
assert.ok(isLocalServer('http://localhost'));
for (const bad of ['https://example.org', 'http://localhost.example.org', 'http://127.0.0.1@other']) {
  assert.equal(isLocalServer(bad), false);
}
assert.equal(mergePages(6,'2, 3–5','1-2, 6'),'1–6');
assert.throws(()=>mergePages(6,'1-7'));
const memory=new Map();
const store={getItem:key=>memory.get(key)??null,setItem:(key,value)=>memory.set(key,value)};
const source={...book,key:'edition1'};
const chats=conversations(source,store);
assert.equal(chats.sent,'');
assert.equal(memory.size,0);
chats.confirm('1–2');
chats.confirm('2, 5');
assert.equal(chats.sent,'1–2, 5');
chats.add();
assert.equal(chats.sent,'');
chats.confirm('4');
const resumed=conversations(source,store);
assert.equal(resumed.sent,'4');
resumed.switchTo(0);
assert.equal(resumed.sent,'1–2, 5');
assert.equal(conversations({...book,key:'other'},store).sent,'');
const temporary=conversations(source,undefined);
temporary.confirm('2');
assert.equal(temporary.persistent,false);
assert.equal(temporary.sent,'2');
console.log('Document selection, incremental delivery and session isolation passed.');
