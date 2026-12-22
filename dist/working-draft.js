// Bound drafts can be reopened against the original local PDF after editing.
export function draftBinding(record) {
  const ids = record.pdf.fingerprints.filter(Boolean).map(value => value.toLowerCase());
  return '<!-- folio-draft-v1 ' + record.size + ' ' + ids.join('/') + ' -->';
}

// Check a manually opened v0.9 draft before accepting edits. Older drafts
// still undergo ID, length, page count, ordering and label checks below.
export async function verifyDraftSource(markdown, record) {
  const header = markdown.split('<!-- folio-page -->', 1)[0];
  const markers = header.split(/\r?\n/).filter(s => s.startsWith('<!-- folio-sha256'));
  if(!markers.length)return false;
  const hash = markers[0].match(/^<!-- folio-sha256 ([a-f0-9]{64}) -->$/);
  if(!hash || markers.length!==1)throw Error('Invalid PDF version marker.');
  if(!record.sha256){
    const digest=await crypto.subtle.digest('SHA-256',await record.file.arrayBuffer());
    record.sha256=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
  }
  if(record.sha256!==hash[1])throw Error('PDF version mismatch. Open the original PDF used for this draft.');
  return true;
}

export function readingBlock(text) {
  if(!text)return '';
  return '<!-- folio-reading -->\n**快速補讀候選（未核對，非正文）**\n\n'
    +text.replace(/\r\n?/g,'\n').split('\n').map(line=>'    '+line).join('\n')
    +'\n<!-- /folio-reading -->';
}

export function readWorkingDraft(markdown, record, labels) {
  const text = markdown.replace(/\r\n/g, '\n');
  const binding = text.split('\n').find(line => line.startsWith('<!-- folio-draft-v1 '));
  if (binding !== draftBinding(record)) throw Error('Choose a working draft generated for this PDF.');
  const end = '\n<!-- folio-pages-end -->';
  if (!text.includes(end)) throw Error('The working draft is incomplete.');
  const pieces = text.slice(0, text.lastIndexOf(end)).split(/^<!-- folio-page -->\n/gm).slice(1);
  if (pieces.length !== record.pdf.numPages) throw Error('Page count differs from the PDF.');
  const pages = pieces.map((piece, index) => {
    const section = index === pieces.length-1 ? piece : piece.replace(/\n\n---\n\n$/, '');
    const match = /^## PDF page (\d+)(?: · ([^\n]+))?\n\nExtraction: ([^\n]+) · (Reviewed|Unreviewed)\n\n/.exec(section);
    const label = labels?.[index] || String(index + 1);
    if (!match || Number(match[1]) !== index + 1 || (match[2] || match[1]) !== label) {
      throw Error('Page number or bundle label differs at PDF page ' + (index + 1) + '.');
    }
    const rest = section.slice(match[0].length);
    const warning = /^> ([^\n]+)\n\n/.exec(rest);
    const content = warning ? rest.slice(warning[0].length) : rest;
    const original = /^<a id="pdf-(\d+)"><\/a>[ \t]*(\[查看原頁\]\([^\n]+\))?(?:[ \t]*·[ \t]*Printed page:[ \t]*`?([^`\n]+)`?)?\n\n/.exec(content);
    const hasOriginal = original && Number(original[1]) === index + 1;
    const transcript = hasOriginal ? content.slice(original[0].length) : content;
    const reading = /^<!-- folio-reading -->\n[^\n]+\n\n((?:    [^\n]*\n)+)<!-- \/folio-reading -->\n\n/.exec(transcript);
    return {label, method:match[3], checked:match[4]==='Reviewed',
      note:warning?.[1] || '', originalLink:hasOriginal ? original[2] || '' : '',
      printedPage:hasOriginal ? original[3] || '' : '',
      alternative:reading ? reading[1].slice(0,-1).replace(/^    /gm,'') : '',
      body:transcript.slice(reading?.[0].length || 0).replace(/^\u200b$/, '')};
  });
  // Preserve the original title, source, binding and full bookmark table.
  pages.header = text.slice(0, text.search(/^<!-- folio-page -->\n/m));
  return pages;
}

// Only recognize in-document page references. Never follow links supplied by OCR.
export function visualGuide(body, current, total){
  const text=body||'';
  const angle=Number(text.match(/^建議順時針旋轉 (90|180|270)° 查看。$/m)?.[1]||0);
  const peers=new Set();
  for(const line of text.split('\n')){
    if(!line.startsWith('相似頁候選（須分別核對）')&&!line.includes('相似頁（須獨立核對）'))continue;
    for(const match of line.matchAll(/\[PDF (\d+)\]\(#pdf-(\d+)\)/g)){
      const n=Number(match[1]);
      if(match[1]===match[2]&&n>0&&n<=total&&n!==current)peers.add(n);
    }
  }
  return {angle,peers:Array.from(peers).slice(0,3)};
}

export function reviewIndex(pages) {
  const lines = [];
  for(const [title, filter] of [
    ['疑似漏段', p=>p.note.includes('疑似漏段')],
    ['異常長串或疑似虛構文字', p=>/異常長串|疑似虛構文字/.test(p.note)],
    ['手寫／選項覆核', p=>p.note.includes('手寫／選項覆核')],
    ['疑似劃線刪改', p=>p.note.includes('疑似劃線刪改')],
    ['圖像補讀', p=>p.note.includes('圖像補讀：')],
    ['未能辨認正文', p=>/未能辨認正文|未能辨認文字/.test(p.note+p.body.slice(0,24))],
    ['WhatsApp 截圖', p=>p.note.includes('WhatsApp')],
    ['全部待覆核提示頁', p=>p.note]
  ]){
    const links = [];
    for(const [i,p] of pages.entries()){
      if(!p.checked&&filter(p))links.push('['+(i+1)+'](#pdf-'+(i+1)+')');
    }
    if(links.length)lines.push('### '+title+'（'+links.length+' 頁）');
    for(let i=0;i<links.length;i+=20)lines.push(links.slice(i,i+20).join(' · '));
  }
  return '<a id="review-index"></a>\n\n## 覆核提示頁索引\n\n'
    + (lines.join('\n\n') || '目前沒有待覆核的提示頁。');
}
