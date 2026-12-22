// The file stays in this dialog and is posted only to the local companion.
export const isLocalServer=base=>/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base);

export function selectionFor(book,checked,value){
  const ids=new Set(checked),pages=new Set(),ranges=[];
  const known=new Map(book.documents.map(d=>[d.id,d]));
  if(value.trim())for(const raw of value.split(/[,，]/)){
    const part=raw.trim().toUpperCase();
    if(known.has(part)){ids.add(part);continue}
    const m=/^(\d{1,8})(?:\s*[-–]\s*(\d{1,8}))?$/.exec(part);
    const start=Number(m?.[1]),end=Number(m?.[2]??start);
    if(!m||start<1||end<start||end>book.pages)throw Error('Check the ID or page range (1–'+book.pages+').');
    for(let n=start;n<=end;n++)pages.add(n);
    ranges.push(part);
  }
  for(const id of ids){
    const d=known.get(id);
    if(!d)throw Error('Unknown document ID.');
    for(let n=d.start;n<=d.end;n++)pages.add(n);
  }
  return {ids:[...ids],pages:ranges.join(','),count:pages.size};
}

export function documentPicker(getBase,download,report){
  const $=id=>document.getElementById(id);
  const dialog=$('documents'),file=$('transcriptfile'),list=$('doclist');
  const status=$('docstatus'),submit=$('docexport'),filter=$('docquery'),type=$('doctype'),manual=$('docpages');
  let active=null;
  function save(text,name){download(new Blob([text],{type:'text/markdown;charset=utf-8'}),name+'.md')}
  async function open(name,load){
    const base=getBase();
    if(!isLocalServer(base))return report('Open Folio using the local companion.');
    const controller=new AbortController(),signal=controller.signal;
    active?.abort();active=controller;
    report('');
    const stem=name.replace(/\.(pdf|md)$/i,'').replace(/[\\/]/g,'_');
    try{
      const transcript=await load(signal);
      async function request(action,fields={}){
        const r=await fetch(base+'/api/documents',{method:'POST',signal,redirect:'error',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({transcript,action,...fields})});
        const data=await r.json();
        if(!r.ok)throw Error(data.error||'Cannot open this transcript.');
        return data;
      }
      const book=await request('list');
      if(signal.aborted)return;
      const checked=new Set();
      let exporting=false;
      $('docsource').textContent=name+' · '+book.pages+' pages';
      filter.value=manual.value='';
      type.replaceChildren(new Option('All categories',''));
      for(const [key,label] of Object.entries(book.categories)){
        const count=book.documents.filter(d=>d.category===key).length;
        if(count)type.add(new Option(key[0].toUpperCase()+key.slice(1)+' · '+label+' ('+count+')',key));
      }
      const rows=book.documents.map(d=>{
        const label=document.createElement('label'),input=document.createElement('input');
        input.type='checkbox';input.value=d.id;
        const details=document.createElement('span'),title=document.createElement('b'),meta=document.createElement('small');
        title.textContent=d.id+'  '+d.title;
        meta.textContent=[book.categories[d.category],d.basis,d.group,d.p1?'P1 × '+d.p1:'',d.unreadable?d.unreadable+' without text':''].filter(Boolean).join(' · ');
        const span=document.createElement('strong');
        span.textContent='PDF '+d.start+(d.end===d.start?'':'–'+d.end);
        details.append(title,meta);label.append(input,details,span);
        input.onchange=()=>{if(input.checked)checked.add(d.id);else checked.delete(d.id);update()};
        return {d,label,input,search:[d.id,d.title,d.group].join(' ').toLowerCase()};
      });
      list.replaceChildren(...rows.map(r=>r.label));
      function update(){
        let visible=0,hiddenSelected=0;
        for(const r of rows){
          r.label.hidden=!!((type.value&&type.value!==r.d.category)||!r.search.includes(filter.value.trim().toLowerCase()));
          r.input.checked=checked.has(r.d.id);
          if(!r.label.hidden)visible++;else if(r.input.checked)hiddenSelected++;
        }
        $('docmatches').textContent=visible+' of '+rows.length+' shown';
        $('docall').disabled=!visible;
        try{
          const s=selectionFor(book,checked,manual.value);
          submit.disabled=!s.count||exporting;
          status.textContent=s.count+' of '+book.pages+' pages selected'+(hiddenSelected?' · '+hiddenSelected+' selected outside filter':'');
        }catch(e){submit.disabled=true;status.textContent=e.message}
      }
      filter.oninput=type.onchange=()=>{list.scrollTop=0;update()};
      manual.oninput=update;
      $('docall').onclick=()=>{for(const r of rows)if(!r.label.hidden)checked.add(r.d.id);update()};
      $('docclear').onclick=()=>{checked.clear();manual.value='';update()};
      $('docindex').onclick=()=>save(book.index,stem+' - Document index');
      submit.onclick=async()=>{
        try{
          const {ids,pages}=selectionFor(book,checked,manual.value);
          exporting=true;submit.disabled=true;
          const result=await request('excerpt',{ids,pages});
          if(!signal.aborted)save(result.markdown,stem+' - Selected documents');
        }catch(e){if(!signal.aborted)status.textContent=e.message}
        finally{
          exporting=false;
          if(!signal.aborted){
            try{submit.disabled=!selectionFor(book,checked,manual.value).count}
            catch{submit.disabled=true}
          }
        }
      };
      update();dialog.showModal();list.scrollTop=0;filter.focus();
    }catch(e){if(!signal.aborted)report(e.message)}
  }
  $('docclose').onclick=()=>dialog.close();
  dialog.onclose=()=>{
    active?.abort();active=null;
    list.replaceChildren();$('docsource').textContent='';
    filter.oninput=manual.oninput=type.onchange=submit.onclick=null;
    $('docall').onclick=$('docclear').onclick=$('docindex').onclick=null;
    filter.value=manual.value='';
  };
  $('opentranscript').onclick=()=>file.click();
  file.onchange=()=>{
    const source=file.files[0];file.value='';
    if(source)open(source.name,()=>source.text());
  };
  document.addEventListener('click',e=>{
    const button=e.target.closest('[data-pickjob]');
    if(button)open(button.dataset.source,async signal=>{
      const r=await fetch(getBase()+'/api/jobs/'+encodeURIComponent(button.dataset.pickjob)+'/download/transcript',
        {signal,cache:'no-store',redirect:'error'});
      if(!r.ok)throw Error('This transcript is no longer available.');
      return r.text();
    });
  });
}
