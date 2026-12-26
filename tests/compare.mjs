import assert from 'node:assert/strict';
import {deltaMarkdown} from '../dist/compare.js';

const identity={key:'f'.repeat(64),pages:2,sha256:'a'.repeat(64)};
const page={label:'A/12',pdf:1,priority:'P2'};
const data={
  previous:identity,current:{...identity,sha256:'b'.repeat(64)},
  counts:{removed:1,changed:1},fixed:false,index_changed:true,review:'3',
  rows:[
    {kind:'changed',previous:page,current:{...page,pdf:2,label:'B/4',priority:'P1'},
     basis:'label',fields:['note'],snippets:['£120','£129']},
    {kind:'removed',previous:{...page,pdf:2,label:'A/13'},current:null,
     basis:'unmatched',fields:[],snippets:['Old\r\n\n# Unexpected\n<img src="test">','']},
    {kind:'changed',previous:{...page,instructions:true},current:page,
     basis:'label',fields:[],snippets:['Private old notes','Private new notes']},
  ],
};
const text=deltaMarkdown(data);
for (const expected of ['PDF 1','A/12','B/4','£120','£129','舊版','本版','P1','A/13','當事人指示',
  '按卷頁暫配',identity.sha256,data.current.sha256,'補讀索引','    # Unexpected','    <img']) {
  assert.ok(text.includes(expected),expected);
}
assert.doesNotMatch(text,/^(?:# Unexpected|<img)/m);
assert.doesNotMatch(text,/Private/);
assert.equal(deltaMarkdown({...data,rows:[]}).includes('Old'),false);
const blank={...page,unreadable:true};
const grouped=deltaMarkdown({...data,counts:{review:1},fixed:true,review:'1',previous_review:'1',
  rows:[{kind:'review',basis:'pdf',previous:blank,current:blank,fields:[],snippets:['','']}]});
assert.match(grouped,/舊版無正文 · PDF 1/);
assert.match(grouped,/本版無正文 · PDF 1/);
assert.ok(!grouped.includes(blank.label));
console.log('Edition delta labels, old-only excerpts and source warnings passed.');
