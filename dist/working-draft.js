// Bound drafts can be reopened against the original local PDF after editing.
export function draftBinding(record) {
  const ids = record.pdf.fingerprints.filter(Boolean).map(value => value.toLowerCase());
  return '<!-- folio-draft-v1 ' + record.size + ' ' + ids.join('/') + ' -->';
}

export function readWorkingDraft(markdown, record, labels) {
  const text = markdown.replace(/\r\n/g, '\n');
  const binding = text.split('\n').find(line => line.startsWith('<!-- folio-draft-v1 '));
  if (binding !== draftBinding(record)) throw Error('Choose a working draft generated for this PDF.');
  const end = '\n<!-- folio-pages-end -->';
  if (!text.includes(end)) throw Error('The working draft is incomplete.');
  const pieces = text.slice(0, text.lastIndexOf(end)).split(/^<!-- folio-page -->\n/gm).slice(1);
  if (pieces.length !== record.pdf.numPages) throw Error('Page count differs from the PDF.');
  return pieces.map((piece, index) => {
    const section = piece.trimEnd().replace(/\n\n---$/, '');
    const match = /^## PDF page (\d+)(?: · ([^\n]+))?\n\nExtraction: ([^\n]+) · (Reviewed|Unreviewed)\n\n/.exec(section);
    const label = labels?.[index] || String(index + 1);
    if (!match || Number(match[1]) !== index + 1 || (match[2] || match[1]) !== label) {
      throw Error('Page number or bundle label differs at PDF page ' + (index + 1) + '.');
    }
    const rest = section.slice(match[0].length);
    const warning = /^> ([^\n]+)\n\n/.exec(rest);
    const content = warning ? rest.slice(warning[0].length) : rest;
    const original = /^<a id="pdf-(\d+)"><\/a>[ \t]*(\[查看原頁\]\([^\n]+\))?(?:[ \t]*·[ \t]*Printed page:[^\n]*)?\n\n/.exec(content);
    const hasOriginal = original && Number(original[1]) === index + 1;
    return {label, method:match[3], checked:match[4]==='Reviewed',
      note:warning?.[1] || '', originalLink:hasOriginal ? original[2] || '' : '',
      body:hasOriginal ? content.slice(original[0].length) : content};
  });
}

export function reviewIndex(pages) {
  const links = [];
  for (const [index, page] of pages.entries()) {
    if (page.note && !page.checked) links.push('['+(index+1)+'](#pdf-'+(index+1)+')');
  }
  const lines = [];
  for (let i=0; i<links.length; i+=20) lines.push(links.slice(i,i+20).join(' · '));
  return '<a id="review-index"></a>\n\n## 覆核提示頁索引\n\n'
    + (lines.join('\n\n') || '全部提示頁已標記為已覆核。');
}
