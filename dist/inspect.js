import {zh,problem} from './locale.js';

// Use the exact prepared bytes or a single checked page of the saved P1 PDF.
// Neither action modifies the export selection or the receipt.
export function inspection({on,signal,request,book}){
  const $=id=>document.getElementById(id);
  const modal=$('docinspect'),title=$('docinspecttitle'),bar=$('docinspectswitch'),body=$('docinspectbody');
  const recent=new Map();
  let pending;
  function clear(){
    pending?.abort();
    body.replaceChildren();bar.replaceChildren();title.textContent='';
  }
  on($('docback'),'click',()=>modal.close());
  on(modal,'close',()=>{if(!modal.open)clear()});
  signal.addEventListener('abort',()=>{
    if(modal.open)modal.close();
    clear();recent.clear();
  },{once:true});

  function text(result,part){
    clear();
    title.textContent=zh?'下載內容預覽':'Download preview';
    const pre=document.createElement('pre');
    function read(i){
      pre.textContent=result.texts[i];
      body.scrollTop=0;
    }
    if(part==='all'&&result.texts.length>1){
      const select=document.createElement('select');
      select.setAttribute('aria-label',zh?'預覽分冊':'Preview part');
      for(const p of result.budget.parts)select.add(new Option(
        (zh?'第 '+p.number+' 份':'Part '+p.number)+' · PDF '+p.ranges,String(p.number-1)));
      select.onchange=()=>read(Number(select.value));
      bar.append(select);
    }
    body.append(pre);
    read(part==='all'?0:Number(part)-1);
    modal.showModal();
  }

  async function showImage(n){
    if(!book.archive||!Number.isInteger(n)||n<1||n>book.pages)return;
    clear();
    const task=pending=new AbortController();
    title.textContent='PDF '+n+(zh?' · 交接包內的原頁圖片':' · Saved source image');
    body.textContent=zh?'正在核對圖冊及讀取圖片…':'Checking saved image…';
    modal.showModal();
    let pdf;
    try{
      let blob=recent.get(n);
      if(!blob){
        blob=await request('images',{key:book.key,pages:String(n)},task.signal);
        if(task.signal.aborted)return;
        if(recent.size>=3)recent.delete(recent.keys().next().value);
        recent.set(n,blob);
      }
      const {openPDF,renderPage}=await import('./extract.js');
      if(task.signal.aborted)return;
      pdf=openPDF(await blob.arrayBuffer());
      const doc=await pdf.promise;
      if(task.signal.aborted)return;
      const canvas=await renderPage(await doc.getPage(1),2400);
      if(task.signal.aborted)return;
      const zoom=document.createElement('button');
      zoom.textContent=zh?'放大':'Zoom in';
      zoom.onclick=()=>{
        const large=canvas.classList.toggle('enlarged');
        zoom.textContent=large?(zh?'配合視窗':'Fit width'):(zh?'放大':'Zoom in');
      };
      canvas.setAttribute('aria-label',title.textContent);
      bar.append(zoom,zh?'這是縮圖，細節請核對原 PDF。':'Scaled image. Check fine detail in the source PDF.');
      body.replaceChildren(canvas);body.scrollTop=body.scrollLeft=0;
    }catch(e){
      if(!task.signal.aborted)body.textContent=problem(e.message);
    }finally{if(pdf)await pdf.destroy()}
  }
  return {text,showImage};
}
