// Local reader. Case text is always inserted as text, never as HTML.
import {zh,problem} from './locale.js';

function el(tag,text,cls){
  const item=document.createElement(tag);
  if(text)item.textContent=text;
  if(cls)item.className=cls;
  return item;
}
function button(title,run){
  const node=el('button',title);
  node.type='button';
  node.onclick=run;
  return node;
}
function position(row){
  const para=row.para?(zh?'第 '+row.para+' 段':'para. '+row.para):'';
  return [(zh?'頁標籤 ':'Label ')+row.label,'PDF '+row.page,para].filter(Boolean).join(' · ');
}

// Do not infer a volume, a paragraph number or a recovered amount. Include
// the page locator, with provenance flags attached to the copied reference.
export function citationFor(row){
  const source=[row.group,row.title].filter(Boolean).join(' / ');
  const provisional=row.basis&&row.basis!=='書籤'?(zh?'文件界線待核':'Check section boundaries'):'';
  const controls=/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g;
  const warning=row.in_readings&&!row.in_body&&!row.in_title?
    (zh?'僅見於未核實補讀，須看原圖':'Unverified reading only, check image'):
    row.priority==='P1'||row.unreadable?(zh?'須核對原圖':'Check source image'):'';
  return [source,position(row),warning,provisional].filter(Boolean).join(' · ').replace(controls,' ');
}

function pageActions(row,{book,showImage}){
  const actions=el('div',null,'rd-line');
  const feedback=el('small');
  feedback.setAttribute('role','status');
  const copy=button(zh?'複製出處':'Copy reference',async()=>{
    const ref=citationFor(row);
    try{
      await navigator.clipboard.writeText(ref);
      feedback.textContent=zh?'已複製出處，引用前請核對原頁。':'Copied. Verify against the original before citing.';
    }catch{
      const value=el('textarea');
      value.readOnly=true;value.value=ref;
      value.setAttribute('aria-label',zh?'出處':'Reference');
      feedback.replaceChildren(zh?'請手動複製':'Copy manually',value);
      value.select();
    }
  });
  actions.append(copy);
  if(book.archive&&row.image){
    const image=button(zh?'查看原圖':'View source image',async()=>{
      image.disabled=true;
      try{await showImage(row.page)}
      catch(e){feedback.textContent=problem(e.message)}
      finally{image.disabled=false}
    });
    actions.append(image);
  }else if(row.priority==='P1'||row.in_readings){
    actions.append(el('small',zh?'須查原卷':'Check original PDF','rd-warn'));
  }
  actions.append(feedback);
  return actions;
}

// One page at a time. Browsing nearby pages cannot broaden the export.
function pageView(options,hit){
  const {book,request,choose}=options;
  const view=el('div',null,'rd-page');
  let serial=0;
  async function read(target){
    const id=++serial;
    view.replaceChildren(el('small',zh?'正在開啟…':'Opening…'));
    try{
      const row=await request('read',{key:book.key,...target});
      if(id!==serial)return;
      if(row.choices){
        const choices=el('div',null,'rd-line');
        choices.append(el('small',row.choices.length?
          (zh?'有多頁使用同一標籤，請選原 PDF 頁碼。':'Several pages share this label. Choose the PDF page.'):
          (zh?'找不到這個頁標籤。':'No page with that label.')));
        for(const page of row.choices)choices.append(button('PDF '+page,()=>read({page})));
        view.replaceChildren(choices);
        return;
      }
      const header=el('div',null,'rd-line');
      const prev=button(zh?'上一頁':'Previous',()=>read({page:row.page-1}));
      const next=button(zh?'下一頁':'Next',()=>read({page:row.page+1}));
      prev.disabled=row.page<=row.start;next.disabled=row.page>=row.end;
      header.append(el('strong',position(row)),prev,next);
      if(choose)header.append(button(zh?'只選本頁':'Select only this page',()=>choose(String(row.page))));
      const note=el('small',row.priority+' · '+row.note,row.priority==='P1'?'rd-warn':'');
      const text=el('pre',row.body||(zh?'未能辨認文字':'No readable text'));
      // Carry over the matching line's locator and recovery flags only when
      // this is the same physical page as the search result.
      const reference=hit?.page===row.page?hit:row;
      view.replaceChildren(header,el('small',row.id+' · '+row.title),note,text,pageActions(reference,options));
    }catch(e){if(id===serial)view.textContent=problem(e.message)}
  }
  function clear(){serial++;view.replaceChildren()}
  return {view,read,clear};
}

export function createLocator(options){
  const {root,book,on}=options;
  const box=el('details',null,'folio-reader');
  box.append(el('summary',zh?'按卷內頁標籤或 PDF 頁碼閱卷':'Read by bundle label or PDF page'));
  const line=el('div',null,'rd-line'),kind=el('select'),value=el('input');
  kind.setAttribute('aria-label',zh?'頁碼種類':'Page numbering');
  kind.add(new Option(zh?'卷內頁標籤':'Page label','label'));
  kind.add(new Option(zh?'原 PDF 頁碼':'PDF page','page'));
  value.type='text';value.autocomplete='off';value.maxLength=256;
  value.setAttribute('aria-label',zh?'要查看的頁碼或標籤':'Page or label to read');
  value.placeholder=zh?'例如 A/37-7 或 657':'e.g. A/37-7 or 657';
  const {view,read,clear}=pageView(options);
  function open(){
    const input=value.value.normalize('NFKC').trim();
    if(!input){value.focus();return}
    if(kind.value==='page'&&(!/^\d+$/.test(input)||Number(input)<1||Number(input)>book.pages)){
      clear();
      view.textContent=(zh?'請輸入原 PDF 頁碼 ':'Enter a PDF page from ')+'1–'+book.pages;
      return;
    }
    read(kind.value==='label'?{label:input}:{page:Number(input)});
  }
  on(kind,'change',()=>{
    clear();value.value='';
    value.placeholder=kind.value==='page'?'1–'+book.pages:(zh?'例如 A/37-7 或 657':'e.g. A/37-7 or 657');
    value.focus();
  });
  on(value,'input',clear);
  on(value,'keydown',e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();open()}});
  line.append(kind,value,button(zh?'查看':'Read',open));
  box.append(line,el('small',zh?'頁標籤按謄本記載，未必與紙本頁碼相同。':'Labels come from the transcript and may differ from printed numbers.'),view);
  root.replaceChildren(box);
}

export function createReader(options){
  const {root,update}=options;
  const excluded=new Set(),widths=new Map();
  let rows=[],drawn=0,defaultWidth=0;
  const panel=el('div',null,'folio-reader'),bar=el('div',null,'rd-line');
  const summary=el('small'),warn=el('small',null,'rd-warn');
  const list=el('div',null,'rd-list');
  const more=button(zh?'再顯示 30 頁':'Show 30 more',draw);
  const chooseAll=button(zh?'全選命中頁':'Select all matches',()=>bulk(true));
  const chooseNone=button(zh?'取消全選':'Deselect all',()=>bulk(false));
  bar.append(chooseAll,chooseNone,summary);
  panel.append(bar,warn,list,more);

  function fields(){
    return {review_hits:true,exclude_hits:[...excluded].join(','),hit_context:Object.fromEntries(widths)};
  }
  function reset(keepExcluded=false){
    if(!keepExcluded)excluded.clear();
    widths.clear();rows=[];drawn=0;
    list.replaceChildren();root.replaceChildren();
  }
  function bulk(include){
    excluded.clear();
    if(!include)for(const row of rows)excluded.add(row.page);
    for(const card of list.children){
      card.querySelector('input').checked=include;
      card.querySelector('select').disabled=!include;
    }
    refresh();
  }
  function refresh(){
    summary.textContent=zh?'正在更新選頁…':'Updating selection…';
    warn.textContent='';
    update();
  }
  function card(row){
    const block=el('article'),line=el('div',null,'rd-line');
    const label=el('label'),check=el('input'),width=el('select');
    check.type='checkbox';check.checked=!excluded.has(row.page);
    label.append(check,el('b',position(row)));
    width.setAttribute('aria-label','PDF '+row.page+(zh?' 前後各取頁數':' pages each side'));
    width.add(new Option(zh?'只取本頁':'This page only','0'));
    for(let i=1;i<=10;i++)width.add(new Option(zh?'前後各 '+i+' 頁':i+' each side',String(i)));
    width.value=String(widths.get(row.page)??defaultWidth);
    width.disabled=!check.checked;
    check.onchange=()=>{
      if(check.checked)excluded.delete(row.page);else excluded.add(row.page);
      width.disabled=!check.checked;refresh();
    };
    width.onchange=()=>{
      if(Number(width.value)===defaultWidth)widths.delete(row.page);else widths.set(row.page,Number(width.value));
      refresh();
    };
    line.append(label,width);
    const title=[row.id,row.group,row.title,row.basis,row.in_title?(zh?'標題命中':'Title match'):''].filter(Boolean);
    block.append(line,el('small',title.join(' · ')));
    if(row.in_body)block.append(el('p',row.snippet||(zh?'請展開謄本查看完整文字。':'Open the transcript to review this match.')));
    if(row.in_readings)block.append(el('small',(zh?'補讀待核，須看原圖':'Unverified reading, check image')+
      (row.reading?' · '+row.reading:''),'rd-warn'));
    else if(row.priority==='P1'||row.unreadable)block.append(el('small',zh?'引用前須核對原圖':'Verify image before citing','rd-warn'));
    const details=el('details');
    const {view,read,clear}=pageView(options,row);
    details.append(el('summary',zh?'展開謄本及前後頁':'Read transcript and nearby pages'),view);
    details.ontoggle=()=>details.open?read({page:row.page}):clear();
    block.append(pageActions(row,options),details);
    return block;
  }
  function draw(){
    const end=Math.min(rows.length,drawn+30);
    while(drawn<end)list.append(card(rows[drawn++]));
    more.hidden=drawn===rows.length;
  }
  function render(result){
    const review=result.review;
    if(!review?.rows.length){reset();return}
    if(!rows.length){
      defaultWidth=result.search.context;
      rows=review.rows;
      draw();
      root.replaceChildren(panel);
      list.scrollTop=0;
    }
    chooseAll.disabled=review.count===rows.length;
    chooseNone.disabled=!review.count;
    summary.textContent=zh?'已選 '+review.count+' / '+rows.length+' 個命中頁':
      review.count+' of '+rows.length+' matches selected';
    warn.textContent=[
      result.withheld&&(zh?'交付時略去疑似當事人指示頁 PDF ':'Withholding possible client instructions PDF ')+result.withheld,
      review.excluded&&(zh?'未選命中頁 PDF ':'Excluded hits PDF ')+review.excluded,
      review.skipped&&(zh?'前後文亦略過 PDF ':'Also omitted from context PDF ')+review.skipped
    ].filter(Boolean).join(' · ');
  }
  return {fields,reset,clear:()=>reset(),render};
}
