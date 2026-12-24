import assert from 'node:assert/strict';
import {initLanguage,zh,t,pageSpec,reviewNote,methodName,problem} from '../dist/locale.js';

// The initial page contains UI labels only. Opening a file later must never
// make document text eligible for translation, even when it equals a label.
const label={data:'  Choose PDF '}, title={data:'Folio · Bundle converter'}, nodes=[title,label];
const aria=new Map([['aria-label','Workspace']]);
const nav={getAttribute:key=>aria.get(key),setAttribute:(key,value)=>aria.set(key,value)};
const button={...nav,querySelector:()=>({})};
let walks=0,refreshes=0;
globalThis.NodeFilter={SHOW_TEXT:4};
globalThis.document={
  documentElement:{},
  getElementById:()=>button,
  createTreeWalker:()=>{
    walks++;
    let index=0;
    return {nextNode(){return this.currentNode=nodes[index++]}};
  },
  querySelectorAll:()=>[nav]
};
const saved=new Map();
globalThis.localStorage={setItem:(k,v)=>saved.set(k,v),getItem:k=>saved.get(k)};
initLanguage(()=>refreshes++);
assert.equal(zh,true);
assert.equal(document.documentElement.lang,'zh-HK');
assert.equal(label.data,'  選擇 PDF ');
assert.equal(t('Choose documents'),'選取文件交給 AI');
assert.match(problem('PDF version mismatch.'),/版本/);
assert.equal(methodName('PDF text layer'),'原 PDF 文字');
assert.equal(reviewNote('OCR transcription requires review · engine confidence 91%.'),'請對照原頁核對文字。');
assert.equal(pageSpec('第１頁、第 ３ 到 第 ８ 頁，9'),'1,3-8,9');
const body={data:'Choose PDF'};
nodes.push(body);
button.onclick();
assert.equal(zh,false);
assert.equal(label.data,'  Choose PDF ');
assert.equal(document.documentElement.lang,'en');
assert.equal(saved.get('folio.interfaceLanguage'),'en');
assert.equal(problem('PDF version mismatch.'),'PDF version mismatch.');
assert.equal((await import('../dist/locale.js?reopen')).zh,false);
button.onclick();
assert.equal(zh,true);
assert.equal(body.data,'Choose PDF');
assert.equal(refreshes,2);
assert.equal(walks,1);
assert.deepEqual([...saved.values()],['zh-HK']);
console.log('Traditional Chinese, English, page entry and document preservation passed.');
