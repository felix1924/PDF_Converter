import * as pdfjs from './vendor/pdf/pdf.min.mjs';
import {draftBinding,readingBlock,reviewIndex} from './working-draft.js';
pdfjs.GlobalWorkerOptions.workerSrc=new URL('./vendor/pdf/pdf.worker.min.mjs',import.meta.url).href;
const base=new URL('.',import.meta.url).href;
export function openPDF(data){
  return pdfjs.getDocument({data,cMapUrl:base+'vendor/pdf/cmaps/',cMapPacked:true,standardFontDataUrl:base+'vendor/pdf/standard_fonts/',isEvalSupported:false});
}
export async function renderPage(page,targetWidth,maxPixels=9500000,turn=0){
  const rotation=((page.rotate||0)+turn)%360;
  const shape=page.getViewport({scale:1,rotation});
  const scale=Math.min(targetWidth/shape.width,Math.sqrt(maxPixels/(shape.width*shape.height)),8192/Math.max(shape.width,shape.height));
  const viewport=page.getViewport({scale,rotation});
  const canvas=document.createElement('canvas');
  canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
  await page.render({canvasContext:canvas.getContext('2d'),viewport,annotationMode:pdfjs.AnnotationMode.ENABLE}).promise;
  return canvas;
}
const eastAsian=/[\u2e80-\u9fff\uf900-\ufaff\u3040-\u30ff]/u;
export function nativeText(items){
  let text='',last=null;
  for(const item of items){
    if(typeof item.str!=='string')continue;
    if(item.str){
      if(last && text && !/\s$/u.test(text) && !/^\s/u.test(item.str)){
        const h=Math.max(1,item.height,last.height);
        const delta=Math.abs(item.transform[5]-last.transform[5]);
        if(delta>h*.65)text+=delta>h*1.65?'\n\n':'\n';
        else {
          const gap=item.dir==='rtl'?last.transform[4]-(item.transform[4]+item.width):item.transform[4]-(last.transform[4]+last.width);
          if(gap>h*.13 && !(eastAsian.test(text.slice(-1))&&eastAsian.test(item.str[0])))text+=' ';
        }
      }
      text+=item.str;
      last=item;
    }
    if(item.hasEOL)text+='\n';
  }
  return text.replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n').trim();
}
const rasterOps=new Set(['paintImageXObject','paintInlineImageXObject','paintImageXObjectRepeat','paintInlineImageXObjectGroup','paintImageMaskXObject','paintImageMaskXObjectRepeat','paintImageMaskXObjectGroup'].map(k=>pdfjs.OPS[k]));
function garbageRatio(s){
  const c=s.replace(/\s+/g,'');
  if(!c)return 0;
  const weird=(c.match(/[\uFFFD\ue000-\uf8ff~`^|\\]/g)||[]).length;
  return weird/c.length;
}
export async function extractPage(page,config,getWorker){
  let raw='',image=false,hasInvisibleText=false,contentFailed=false;
  try{raw=nativeText((await page.getTextContent({disableNormalization:true})).items)}catch{contentFailed=true}
  if(config.mode==='auto'){
    const ops=await page.getOperatorList();
    image=ops.fnArray.some(op=>rasterOps.has(op));
    for(let i=0;i<ops.fnArray.length;i++){
      if(ops.fnArray[i]===pdfjs.OPS.setTextRenderingMode && ops.argsArray[i]?.[0]===3){hasInvisibleText=true;break}
    }
  }
  const sparse=raw.replace(/\s/g,'').length<18;
  const bad=raw.includes('\uFFFD')||/[\ue000-\uf8ff]/u.test(raw)||garbageRatio(raw)>0.03;
  const defectivePreOCR=image&&(hasInvisibleText||bad);
  const ocr=config.mode==='ocr'||(config.mode==='auto'&&(sparse||bad||image||contentFailed));
  let body=raw,method='Embedded text',note='';
  if(ocr){
    const canvas=await renderPage(page,2450);
    try{
      const worker=await getWorker();
      const {data}=await worker.recognize(canvas,{}, {text:true});
      const recognized=data.text.trim();
      method='OCR';
      if(raw && config.mode==='auto' && !defectivePreOCR){
        const norm=s=>s.normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
        const original=norm(raw);
        const extra=recognized.split(/\n+/).filter(s=>norm(s)&&!original.includes(norm(s))).join('\n');
        body=raw+(extra?'\n\n### OCR supplement (verify against source)\n\n'+extra:'');
        method='Embedded text + OCR';
      } else {
        body=recognized;
        if(defectivePreOCR && recognized)method='OCR (replaced hidden text layer)';
      }
      note=recognized?'OCR transcription requires review'+(Number.isFinite(data.confidence)?' · engine confidence '+Math.round(data.confidence)+'%':'')+'.':'OCR found no readable text. Check the source image.';
      if(!recognized && raw && !defectivePreOCR){
        method='Embedded text (OCR empty)';
        body=raw;
      }
      if(recognized && raw && !defectivePreOCR){
        const amounts=s=>s.match(/(?<![\d.,])(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}(?![\d.,]\d)/g)||[];
        const visible=new Set(amounts(recognized));
        const missing=[...new Set(amounts(raw))].filter(value=>!visible.has(value));
        if(missing.length){
          note+=' Check amounts against the original. The PDF text layer contains values missing from OCR, including '+missing.slice(0,4).join(' / ')+'.';
        }
      }
    }finally{canvas.width=canvas.height=0}
  }
  if(!body)note='No text extracted. Inspect the original page and add a transcription or description.';
  if(bad&&!note)note='Unusual font encoding detected. Check the text against the source.';
  return {body,method,note,checked:false};
}
export function imageName(num){return 'pages/page-'+String(num).padStart(4,'0')+'.png'}
export function markdown(record,withImages){
  const sections=record.pages.map((p,i)=>{
    const heading='## PDF page '+(i+1)+(p.label&&p.label!==String(i+1)?' · '+p.label:'');
    const original=record.boundDraft?'<a id="pdf-'+(i+1)+'"></a> '+(p.originalLink||'')+(p.printedPage?' · Printed page: `'+p.printedPage+'`':''):'';
    const section=[heading,'Extraction: '+p.method+' · '+(p.checked?'Reviewed':'Unreviewed'),p.note&&(!p.checked||record.boundDraft)?'> '+p.note:'',original,readingBlock(p.alternative),p.body||(record.boundDraft?'\u200b':'[No transcribed text]'),withImages?'![Source image, PDF page '+(i+1)+']('+imageName(i+1)+')':''].filter(Boolean).join('\n\n');
    return record.boundDraft?'<!-- folio-page -->\n'+section:section;
  });
  const binding=record.boundDraft?draftBinding(record)+'\n\n':'';
  const end=record.boundDraft?'\n<!-- folio-pages-end -->\n\n'+reviewIndex(record.pages)+'\n':'\n';
  const queue=record.boundDraft?'\n\n[覆核提示頁索引](#review-index)':'';
  if(record.boundDraft&&record.pages.header){
    const count=record.pages.filter(p=>p.note&&!p.checked).length;
    const header=record.pages.header.replace(/（[\d,]+ 頁有提示；/, '（'+count.toLocaleString('en-US')+' 頁有提示；');
    return header+sections.join('\n\n---\n\n')+end;
  }
  return '# '+record.name+'\n\n'+binding+'Source: '+record.name+'  \nPDF pages: '+record.pages.length+queue+'\n\n'+sections.join('\n\n---\n\n')+end;
}
