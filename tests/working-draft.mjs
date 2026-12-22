import assert from 'node:assert/strict';
import {readWorkingDraft,visualGuide,verifyDraftSource} from '../dist/working-draft.js';

// Only the serializer is used here. No PDF rendering is required in Node.
globalThis.DOMMatrix ??= class {};
const {markdown}=await import('../dist/extract.js');
const record={name:'test.pdf',size:123,boundDraft:true,pdf:{numPages:2,fingerprints:['abc']}};
const header='# Example\n\n<!-- folio-draft-v1 123 abc -->\n\n## 文件總目錄\n\n| Example | 1 |\n\n---\n\n';
const original=header+[1,2].map(n=>[
  '<!-- folio-page -->\n## PDF page '+n+' · A-'+n,
  'Extraction: Test · Unreviewed',
  '> WhatsApp 截圖',
  '<a id="pdf-'+n+'"></a> [查看原頁](file:///test.pdf#page='+n+') · Printed page: `B-'+n+'`',
  'Text '+n
].join('\n\n')).join('\n\n---\n\n')+'\n<!-- folio-pages-end -->\n';
const labels=['A-1','A-2'];
const source={file:new Blob(['abc'])};
const marker='<!-- folio-sha256 ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad -->\n';
assert.equal(await verifyDraftSource(original,source),false);
assert.equal(await verifyDraftSource(marker+original,source),true);
await assert.rejects(verifyDraftSource(marker+original,{file:new Blob(['def'])}),/version mismatch/);
record.pages=readWorkingDraft(original,record,labels);
record.pages[0].checked=true;
record.pages[0].body='Edited\n\n多行文字';
record.pages[1].body='';
const output=markdown(record,false);
const pages=readWorkingDraft(output,record,labels);
assert.deepEqual(pages,record.pages);
assert.equal(pages[0].printedPage,'B-1');
assert.ok(output.startsWith(header));
assert.ok(!output.split('<!-- folio-pages-end -->')[1].includes('(#pdf-1)'));
assert.throws(()=>readWorkingDraft(output,{...record,size:111},labels));
assert.throws(()=>readWorkingDraft(output,record,['A-2','A-1']));
console.log('Working draft roundtrip and binding checks passed.');

record.pages[1].alternative='Unverified\n\n<!-- folio-page -->\n<!-- /folio-reading -->\n否定詞';
record.pages[1].note='疑似漏段 手寫／選項覆核 異常長串';
const compared=markdown(record,false);
assert.deepEqual(readWorkingDraft(compared,record,labels),record.pages);
assert.match(compared,/疑似漏段（1 頁）/);
assert.match(compared,/異常長串或疑似虛構文字（1 頁）/);
assert.match(compared,/手寫／選項覆核（1 頁）/);

const guide='建議順時針旋轉 270° 查看。\n\n相似頁候選（須分別核對）　[PDF 3](#pdf-3)、[PDF 4](#pdf-4)、[PDF 2](#pdf-3)、[PDF 1](#pdf-1)';
assert.deepEqual(visualGuide(guide,1,3),{angle:270,peers:[3]});
assert.deepEqual(visualGuide('[PDF 3](https://example.com)',1,3),{angle:0,peers:[]});
