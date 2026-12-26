import assert from 'node:assert/strict';
import {citationFor} from '../dist/reader.js';

const row={page:9,label:'B/10-7',title:'Statement',group:'Vol B',basis:'書籤',para:'5A',
  in_body:true,priority:'P2',snippet:'private case text'};
const ref=citationFor(row);
for(const part of ['Vol B','Statement','B/10-7','PDF 9','5A'])assert.ok(ref.includes(part));
assert.ok(!ref.includes('private case text'));
const recovery=citationFor({...row,in_body:false,in_readings:true,para:'',reading:'98,100.50'});
assert.match(recovery,/未核實補讀|Unverified reading/);
assert.doesNotMatch(recovery,/98,100|5A/);
assert.match(citationFor({...row,priority:'P1'}),/須核對原圖|Check source image/);
assert.match(citationFor({...row,basis:'頁首推算'}),/文件界線待核|Check section boundaries/);
assert.doesNotMatch(citationFor({...row,title:'Unsafe\nline\u202e'}),/[\n\u202e]/);
console.log('Page labels, paragraph references and unverified-reading citation safeguards passed.');
