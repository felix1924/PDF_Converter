import * as pdfjs from './vendor/pdf/pdf.min.mjs';
pdfjs.GlobalWorkerOptions.workerSrc=new URL('./vendor/pdf/pdf.worker.min.mjs',import.meta.url).href;
const base=new URL('.',import.meta.url).href;
export function openPDF(data){
  return pdfjs.getDocument({data,cMapUrl:base+'vendor/pdf/cmaps/',cMapPacked:true,standardFontDataUrl:base+'vendor/pdf/standard_fonts/',isEvalSupported:false});
}
export async function renderPage(page,targetWidth,maxPixels=9500000){
  const shape=page.getViewport({scale:1});
  const scale=Math.min(targetWidth/shape.width,Math.sqrt(maxPixels/(shape.width*shape.height)),8192/Math.max(shape.width,shape.height));
  const viewport=page.getViewport({scale});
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
export async function extractPage(page,config,getWorker){
  let raw='',image=false,contentFailed=false;
  if(config.mode!=='ocr'){
    try{raw=nativeText((await page.getTextContent({disableNormalization:true})).items)}catch{contentFailed=true}
    if(config.mode==='auto'){const ops=await page.getOperatorList();image=ops.fnArray.some(op=>rasterOps.has(op))}
  }
  const sparse=raw.replace(/\s/g,'').length<18;
  const bad=raw.includes('\uFFFD')||/[\ue000-\uf8ff]/u.test(raw);
  const ocr=config.mode==='ocr'||(config.mode==='auto'&&(sparse||bad||image||contentFailed));
  let body=raw,method='Embedded text',note='';
  if(ocr){
    const canvas=await renderPage(page,2450);
    try{
      const worker=await getWorker();
      const {data}=await worker.recognize(canvas,{}, {text:true});
      const recognized=data.text.trim();
      method='OCR';
      if(raw && config.mode==='auto'){
        const norm=s=>s.normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu,'');
        const original=norm(raw);
        const extra=recognized.split(/\n+/).filter(s=>norm(s)&&!original.includes(norm(s))).join('\n');
        body=raw+(extra?'\n\n### OCR supplement (verify against source)\n\n'+extra:'');
        method='Embedded text + OCR';
      } else body=recognized;
      note=recognized?'OCR transcription requires review'+(Number.isFinite(data.confidence)?' · engine confidence '+Math.round(data.confidence)+'%':'')+'.':'OCR found no readable text. Check the source image.';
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
    return [heading,'Extraction: '+p.method+' · '+(p.checked?'Reviewed':'Unreviewed'),p.note&&!p.checked?'> '+p.note:'',p.body||'[No transcribed text]',withImages?'![Source image, PDF page '+(i+1)+']('+imageName(i+1)+')':''].filter(Boolean).join('\n\n');
  });
  return '# '+record.name+'\n\nSource: '+record.name+'  \nPDF pages: '+record.pages.length+'\n\n'+sections.join('\n\n---\n\n')+'\n';
}
