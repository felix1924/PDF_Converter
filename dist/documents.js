// Requests, including handover files, go only to the local companion.
import {zh,t,problem,pageSpec} from './locale.js';
import {createReader,createLocator} from './reader.js';
import {createMatter} from './matter.js';
import {createCompare} from './compare.js';
import {showChecks} from './preflight.js';
import {inspection} from './inspect.js';
export const isLocalServer=base=>/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base);

export function selectionFor(book,checked,value){
  const ids=new Set(checked),pages=new Set(),ranges=[];
  const known=new Map(book.documents.map(d=>[d.id,d]));
  if(value.trim())for(const raw of pageSpec(value).split(',')){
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

// Keep only page ranges per conversation for this exact input in this tab.
// The case log may explicitly archive/restore snapshots for the same edition.
// A download alone never changes the delivery record.
export function mergePages(total,...specs){
  const numbers=new Set();
  for(const spec of specs){
    if(!spec)continue;
    const book={pages:total,documents:[]};
    for(const item of selectionFor(book,[],spec).pages.split(',')){
      const [a,b=a]=item.split(/[-–]/).map(Number);
      for(let n=a;n<=b;n++)numbers.add(n);
    }
  }
  const runs=[];
  for(const n of [...numbers].sort((a,b)=>a-b)){
    const last=runs.at(-1);
    if(last&&last[1]===n-1)last[1]=n;
    else runs.push([n,n]);
  }
  return runs.map(([a,b])=>a===b?String(a):a+'–'+b).join(', ');
}

export function conversations(book,storage){
  const key='folio.sent.v1.'+book.key;
  let active=0, chats=[''], persistent=true;
  function load(prev){
    if(!prev||!Array.isArray(prev.chats)||!Number.isInteger(prev.active)||prev.active<0||
      prev.active>=prev.chats.length||prev.chats.some(v=>typeof v!=='string'))throw Error('Invalid chat record.');
    chats=prev.chats.map(v=>mergePages(book.pages,v));
    active=prev.active;
  }
  try{
    const prev=JSON.parse(storage.getItem(key));
    if(prev)load(prev);
  }catch{persistent=false}
  function save(){
    try{storage.setItem(key,JSON.stringify({active,chats}))}catch{persistent=false}
  }
  return {
    get count(){return chats.length},
    get active(){return active},
    get sent(){return chats[active]},
    get persistent(){return persistent},
    snapshot(){return {active,chats:chats.slice()}},
    restore(value){load(value);save()},
    add(){active=chats.push('')-1;save()},
    switchTo(i){if(Number.isInteger(i)&&i>=0&&i<chats.length){active=i;save()}},
    confirm(spec){chats[active]=mergePages(book.pages,chats[active],spec);save()}
  };
}

export function documentPicker(getBase,download,report){
  const $=id=>document.getElementById(id);
  const dialog=$('documents'),file=$('transcriptfile'),list=$('doclist');
  const status=$('docstatus'),submit=$('docexport'),filter=$('docquery'),type=$('doctype'),manual=$('docpages');
  const terms=$('docterms'),context=$('doccontext'),include=$('docreadings'),limit=$('doclimit');
  const part=$('docpart'),sent=$('docsent'),images=$('docimages'),chat=$('docchat'),repeat=$('docinclude');
  const error=$('docerror'),estimate=$('docestimate'),opener=$('opentranscript');
  const withhold=$('docwithhold');
  const format=n=>n.toLocaleString('en-US');
  let active=null,opened=null;

  async function open(name,source,archive=null){
    const base=getBase();
    if(!isLocalServer(base))return report('Open Folio using the local companion.');
    active?.abort();
    const controller=new AbortController(),signal=controller.signal;
    active=controller;
    const on=(el,event,handler)=>el.addEventListener(event,handler,{signal});
    const click=(id,handler)=>on($(id),'click',handler);
    const stem=name.replace(/\.(pdf|md|zip)$/i,'').replace(/[\\/]/g,'_');
    const save=(data,filename,mime='text/markdown;charset=utf-8')=>download(new Blob([data],{type:mime}),stem+' - '+filename);
    report('');
    opener.textContent=t('Opening locally…');
    opener.disabled=true;
    try{
      async function request(action,fields={},cancel=signal,file=archive){
        const raw=file&&(action==='list'||action==='images');
        const body=raw?new Blob([JSON.stringify({action,...fields})+'\n',file],{type:'application/octet-stream'}):
          JSON.stringify({...source,action,...fields});
        const r=await fetch(base+'/api/documents'+(raw?'/archive':''),{
          method:'POST',signal:cancel,redirect:'error',cache:'no-store',body,
          headers:raw?{}:{'Content-Type':'application/json'}
        });
        if(!r.ok)throw Error((await r.json()).error||'Cannot read this handover.');
        if(action==='images')return r.blob();
        return r.json();
      }
      const book=await request('list');
      if(signal.aborted)return;
      // An older running Python process can serve the new static assets while
      // ignoring the new exclusion fields. Never offer an unfiltered export.
      if(book.workspace!==1)throw Error('Restart Folio to use the updated document picker.');
      if(book.source){source=book.source;delete book.source}
      let storage;
      try{storage=window.sessionStorage}catch{}
      const records=conversations(book,storage);
      const checked=new Set();
      let byTopic=false,current=null,timer,preview,loadingPDF=false;
      const notify=message=>{if(!signal.aborted)error.textContent=message};
      const inspect=inspection({on,signal,request,book});
      const common={book,on,request,save,notify,showImage:inspect.showImage};
      const reader=createReader({...common,root:$('docreader'),update});
      createLocator({...common,root:$('doclocator'),choose});
      const matter=createMatter({...common,root:$('docmatter'),choose,selection:()=>current,records,
        onRestore:()=>{showChats();update()},onReview:review});
      async function compareFile(file){
        const previous=/\.zip$/i.test(file.name)?
          (await request('list',{},signal,file)).source:{transcript:await file.text()};
        return request('compare',{key:book.key,previous});
      }
      createCompare({...common,root:$('doccompare'),choose,compareFile});
      signal.addEventListener('abort',()=>{
        clearTimeout(timer);preview?.abort();reader.clear();matter.dispose();
      },{once:true});
      $('docsource').textContent=name+' · '+book.pages+(zh?' 頁':' pages')+' · Folio v'+book.version;
      $('docscope').textContent=zh?'只下載到電腦，不會自動交給 AI。請先核對頁碼。'+(!book.archive?'如要查補讀紀錄或下載原圖，請開啟交接包。':
        book.hashed?'已比對交接包內的文字檔。抽取圖片時會再核對圖冊。':'這是舊版交接包，可比對頁碼和頁腳，未能逐檔核實版本。'):
        'Check inferred ranges before sharing. '+(!book.archive?
        'Open the AI Handover ZIP for recovery readings and P1 images.':
        book.hashed?'ZIP text checked. Image parts are checked when requested.':
        'Older ZIP. Page references can be checked, but individual file checksums are unavailable.');
      filter.value=manual.value=terms.value=limit.value='';
      repeat.checked=withhold.checked=false;context.value='1';
      include.disabled=!book.archive;include.checked=book.archive;
      $('docdetails').open=$('docchecklist').open=false;
      type.replaceChildren(new Option(t('All categories'),''));
      for(const [key,label] of Object.entries(book.categories)){
        const count=book.documents.filter(d=>d.category===key).length;
        if(count)type.add(new Option((zh?'':key[0].toUpperCase()+key.slice(1)+' · ')+label+' ('+count+')',key));
      }
      const rows=book.documents.map(d=>{
        const label=document.createElement('label'),input=document.createElement('input');
        input.type='checkbox';input.value=d.id;
        const details=document.createElement('span'),title=document.createElement('b'),meta=document.createElement('small');
        title.textContent=d.id+'  '+d.title;
        meta.textContent=[book.categories[d.category],d.basis,d.group,
          d.possible_instructions&&d.category!=='instructions'?(zh?'可能包含當事人指示':'Possible client instructions'):'',
          d.p1?(zh?d.p1+' 頁須看原圖':'P1 × '+d.p1):'',
          d.unreadable?d.unreadable+(zh?' 頁沒有文字':' without text'):''].filter(Boolean).join(' · ');
        const span=document.createElement('strong');
        span.textContent='PDF '+d.start+(d.end===d.start?'':'–'+d.end);
        details.append(title,meta);label.append(input,details,span);
        on(input,'change',()=>{if(input.checked)checked.add(d.id);else checked.delete(d.id);filterRows();update()});
        return {d,label,input,search:[d.id,d.title,d.group].join(' ').toLowerCase()};
      });
      list.replaceChildren(...rows.map(r=>r.label));
      function filterRows(){
        let visible=0,hidden=0;
        for(const r of rows){
          r.label.hidden=!!((type.value&&type.value!==r.d.category)||!r.search.includes(filter.value.trim().toLowerCase()));
          r.input.checked=checked.has(r.d.id);
          if(!r.label.hidden)visible++;else if(r.input.checked)hidden++;
        }
        $('docmatches').textContent=zh?`顯示 ${visible} / ${rows.length} 份`+(hidden?` · 另已選 ${hidden} 份未顯示的文件`:''):
          visible+' of '+rows.length+' shown'+(hidden?' · '+hidden+' selected outside filter':'');
        $('docall').disabled=!visible;
      }
      function showChats(){
        chat.replaceChildren(...Array.from({length:records.count},(_,i)=>new Option((zh?'對話 ':'Chat ')+(i+1),String(i))));
        chat.value=String(records.active);
        const count=selectionFor(book,[],records.sent).count;
        $('doctracking').textContent=zh?(count?`已交給 AI ${count} 頁。`:'暫未記錄已交的頁面。')+(matter.tracked()?'已啟用本機紀錄。':records.persistent?'紀錄只保留在本分頁。':'關閉視窗後紀錄會消失。')+'換對話時，請按「新對話」。':
          count+' marked sent · '+(matter.tracked()?'local records enabled':records.persistent?'this tab only':'this dialog only')+
          '. Start a new chat when context changes.';
        $('docrepeat').hidden=!count;
        repeat.checked=false;
      }
      function review(){
        showChecks(current,part.hidden?'all':part.value,records.sent,matter.review(),book.archive);
        const risk=current?.withheld||current?.checks?.instructions;
        $('docprivacy').hidden=!risk&&!withhold.checked;
        $('docprivatehint').textContent=(zh?'文字及原圖略去疑似當事人指示頁':'Skip possible client instructions in text and images')+
          (risk?'\n'+(withhold.checked?(zh?'已略去 ':'Withheld '):'')+'PDF '+risk:'');
      }
      function partLabel(){
        sent.hidden=true;
        review();
        const multi=current?.texts.length>1;
        submit.textContent=!multi?t('Download selected .md'):zh?(part.value==='all'?'一併下載全部文字稿':'下載第 '+part.value+' 份文字稿'):
          part.value==='all'?'Download all parts .zip':'Download part '+part.value+' .md';
      }
      function showResult(result){
        current=result;
        matter.refresh(result);
        const {budget,images:refs,search}=result;
        if(search){
          reader.render(result);
          const info=zh?[`找到 ${search.hits} 頁，實選連前後文共 ${result.count} 頁`,
            search.body&&'正文 · '+search.body,search.titles&&'標題或書籤 · '+search.titles,
            search.scanned?(search.candidates&&search.candidates!==search.candidate_only&&'未核實的補讀文字 · '+search.candidates):'沒有搜尋補讀紀錄',
            search.candidate_only&&'只在補讀紀錄找到，須看原圖 · '+search.candidate_only]:
            [search.hits+' matched · '+result.count+' selected with context',
            search.body&&'Page text · '+search.body,search.titles&&'Section titles · '+search.titles,
            search.scanned?(search.candidates&&search.candidates!==search.candidate_only&&'Unverified readings · '+search.candidates):'Recovery readings not searched',
            search.candidate_only&&'Only in unverified readings · '+search.candidate_only];
          $('dochits').textContent=info.filter(Boolean).join('\n');
        }
        $('docdetails').hidden=!result.count;
        const ranges=zh?['已選頁碼 · '+result.selected,result.omitted&&'已交過，今次略過 · '+result.omitted,
          result.remaining&&'今次文字稿 · '+result.remaining,refs.pages&&'須看原圖 · '+refs.pages,
          refs.missing&&'沒有另存圖片 · '+refs.missing]:
          ['Selected · '+result.selected,result.omitted&&'Already sent · '+result.omitted,
          result.remaining&&'Text to send · '+result.remaining,refs.pages&&'P1 images · '+refs.pages,
          refs.missing&&'No saved image · '+refs.missing];
        $('docranges').textContent=ranges.filter(Boolean).join('\n');
        images.disabled=loadingPDF||!refs.count||!book.archive;
        imageLabel(refs.count);
        $('docimageinfo').textContent=zh?(!book.archive?'請開啟交接包，才可下載原圖。':
          '按全部所選頁碼抽圖，包括已交過的頁面。'+(refs.missing_count?
            `\n${refs.missing_count} 頁沒有另存圖片，請查原卷`+(refs.missing.length<=62?' · PDF '+refs.missing:'（見上方頁碼）'):''))
          :!book.archive?'Use a ZIP to extract P1 images.':
          'Uses the full selection across all parts, including sent pages.'+
          (refs.missing_count?'\nNo image for '+refs.missing_count+' pages · '+
            (refs.missing.length<=62?'PDF '+refs.missing:'see page ranges above'):'');
        if(!budget){
          status.textContent=zh?(result.count?'所選頁面已全部交過。':result.withheld?'已按選項略去全部所選頁。':search?.hits?'尚未選取命中頁。':'找不到相符的文字，請試用其他字詞。'):
            result.count?'All selected text already sent':result.withheld?'All selected pages withheld':search?.hits?'No matches selected':'No matches';
          review();
          return;
        }
        status.textContent=zh?`今次選取 ${budget.pages} 頁 · ${budget.estimated?'約 ':''}${format(budget.tokens)} tokens`:
          budget.pages+' of '+book.pages+' pages · '+format(budget.tokens)+' tokens';
        estimate.classList.toggle('warn',budget.oversized.length>0);
        estimate.textContent=zh?`共 ${budget.count} 份文字稿，未計圖片。`+(budget.estimated?'字量按檔案大小保守估算。':'不同 AI 計算的用量可能有出入。')+
          (result.omitted?'\n已略過交給 AI 的頁面。':'')+
          (budget.oversized.length?'\n以下單頁超過上限，已保留全頁 · PDF '+mergePages(book.pages,budget.oversized.join(',')):''):
          (budget.estimated?'Conservative UTF-8 byte estimate':'o200k_base')+
          ' · '+budget.count+' part'+(budget.count===1?'':'s')+' · text only'+
          (result.omitted?'\nSkipped pages already sent.':'')+
          (budget.oversized.length?'\nOver limit, kept whole · PDF '+mergePages(book.pages,budget.oversized.join(',')):'');
        part.replaceChildren(new Option(zh?'全部文字稿':'All parts','all'));
        if(budget.count>1){
          for(const p of budget.parts)part.add(new Option((zh?'第 '+p.number+' 份':p.number)+' · '+format(p.tokens)+' tokens · PDF '+p.ranges,String(p.number)));
          part.hidden=false;
        }
        submit.disabled=false;
        partLabel();
      }
      function imageLabel(count){
        images.textContent=zh?(loadingPDF?'正在抽取原圖…':`下載原圖（${count} 頁）`):
          loadingPDF?'Preparing PDF…':'P1 images ('+count+') · PDF';
      }
      function update(){
        current=null;
        matter.refresh(null);
        clearTimeout(timer);preview?.abort();
        submit.disabled=images.disabled=true;
        part.hidden=sent.hidden=$('docdetails').hidden=true;
        estimate.textContent=error.textContent=$('dochits').textContent=$('docimageinfo').textContent='';
        images.textContent=t('Download P1 images');
        partLabel();
        const fields={key:book.key,preflight:true,skip_instructions:withhold.checked};
        try{
          if(byTopic){
            if(!terms.value.trim()){status.textContent=zh?'請輸入搜尋字詞':'Enter a search phrase';return}
            if(!context.value||!context.validity.valid)throw Error('Use 0–10 context pages.');
            Object.assign(fields,{query:terms.value,context:Number(context.value),include_candidates:include.checked},reader.fields());
          }else{
            const pick=selectionFor(book,checked,manual.value);
            if(!pick.count){status.textContent=zh?'請選擇文件或輸入頁碼':'Choose documents or pages';return}
            Object.assign(fields,{ids:pick.ids,pages:pick.pages});
          }
          if(!limit.validity.valid)throw Error('Use a positive whole number or leave the limit blank.');
          if(limit.value)fields.limit=Number(limit.value);
          if(records.sent&&!repeat.checked)fields.receipt={key:book.key,pages:records.sent};
        }catch(e){status.textContent=problem(e.message);return}
        status.textContent=zh?'正在整理所選內容…':'Preparing selection…';
        const task=preview=new AbortController();
        timer=setTimeout(async()=>{
          try{
            const result=await request('prepare',fields,task.signal);
            if(!result.checks||(fields.review_hits&&!result.review)){
              throw Error('Restart Folio to use the updated document picker.');
            }
            if(!task.signal.aborted)showResult(result);
          }catch(e){if(!task.signal.aborted)status.textContent=problem(e.message)}
        },280);
      }
      function choose(pages){
        if(signal.aborted)return;
        const pick=selectionFor(book,[],pages);
        if(!pick.count||pick.ids.length)throw Error('Check the ID or page range.');
        checked.clear();
        manual.value=pick.pages;
        filterRows();mode(false,false);
      }
      function mode(topic,focus=true){
        byTopic=topic;
        $('docbrowse').setAttribute('aria-pressed',String(!topic));
        $('docsearch').setAttribute('aria-pressed',String(topic));
        $('docpick').hidden=topic;$('doctopic').hidden=!topic;
        update();if(focus)(topic?terms:filter).focus();
      }
      click('docbrowse',()=>mode(false));
      click('docsearch',()=>mode(true));
      on(terms,'input',()=>{
        reader.reset();
        // Reflect valid pasted options in the controls. The server still
        // validates the entire request, including duplicate or invalid lines.
        const ctx=terms.value.match(/^[ \t]*Context[ \t]*:[ \t]*(10|\d)[ \t]*$/im);
        if(ctx)context.value=ctx[1];
        if(/^[ \t]*Include recovery candidates[ \t]*:[ \t]*no[ \t]*$/im.test(terms.value))include.checked=false;
        update();
      });
      on(context,'input',()=>{
        reader.reset(true);
        if(context.value&&context.validity.valid)terms.value=terms.value.replace(
          /^[ \t]*Context[ \t]*:[ \t]*(10|\d)[ \t]*$/im,'Context: '+context.value);
        update();
      });
      on(include,'change',()=>{
        reader.reset();
        terms.value=terms.value.replace(/^[ \t]*Include recovery candidates[ \t]*:[ \t]*(yes|no)[ \t]*$/im,
          'Include recovery candidates: '+(include.checked?'Yes':'No'));
        update();
      });
      for(const el of [manual,limit])on(el,'input',update);
      on(repeat,'change',update);
      on(withhold,'change',update);
      on(part,'change',partLabel);
      function changedChat(){matter.saveRecords();showChats();update()}
      on(chat,'change',()=>{records.switchTo(Number(chat.value));changedChat()});
      click('docnew',()=>{records.add();changedChat()});
      on(filter,'input',()=>{list.scrollTop=0;filterRows()});
      on(type,'change',()=>{list.scrollTop=0;filterRows()});
      click('docall',()=>{for(const r of rows)if(!r.label.hidden)checked.add(r.d.id);filterRows();update()});
      click('docclear',()=>{checked.clear();manual.value='';filterRows();update()});
      click('docindex',()=>save(book.index,'Document index.md'));
      click('docpreview',()=>{if(current?.texts.length)inspect.text(current,part.value)});
      click('docexport',()=>{
        const {texts}=current;
        const i=Number(part.value)-1;
        if(texts.length>1&&part.value==='all'){
          const files={};
          texts.forEach((s,n)=>{files[String(n+1).padStart(3,'0')+' of '+String(texts.length).padStart(3,'0')+'.md']=fflate.strToU8(s)});
          save(fflate.zipSync(files),'Selected documents.zip','application/zip');
          sent.textContent=zh?'全部記為已交給 AI':'Mark all parts as sent';
        }else{
          save(texts.length===1?texts[0]:texts[i],texts.length===1?'Selected documents.md':'Part '+(i+1)+' of '+texts.length+'.md');
          sent.textContent=zh?'標記這份已交給 AI':'Mark downloaded text as sent';
        }
        sent.hidden=false;
      });
      click('docsent',()=>{
        const ranges=part.value==='all'?current.remaining:current.budget.parts[Number(part.value)-1].ranges;
        records.confirm(ranges);changedChat();
      });
      click('docimages',async()=>{
        const selection=current;
        loadingPDF=images.disabled=true;error.textContent='';imageLabel();
        try{
          const blob=await request('images',{pages:selection.selected,key:book.key});
          if(!signal.aborted&&current===selection)download(blob,stem+' - P1 images.pdf');
        }catch(e){if(!signal.aborted)error.textContent=problem(e.message)}
        finally{
          loadingPDF=false;
          if(!signal.aborted){
            images.disabled=!current?.images.count;
            imageLabel(current?.images.count||0);
          }
        }
      });
      filterRows();showChats();
      dialog.showModal();opened=controller;dialog.scrollTop=list.scrollTop=0;mode(false);
    }catch(e){if(!signal.aborted){controller.abort();report(e.message)}}
    finally{
      if(active===controller){opener.textContent=t('Open AI transcript or ZIP');opener.disabled=false}
    }
  }
  $('docclose').onclick=()=>dialog.close();
  dialog.onclose=()=>{
    // Native close events can arrive after the next file has begun loading.
    // Never cancel the new file or clear a picker already showing it.
    if(dialog.open)return;
    opened?.abort();
    if(active===opened)active=null;
    opened=null;
    for(const id of ['docsource','dochits','docranges','docpart','doclist','docstatus','docerror','docestimate','docimageinfo',
      'docmatter','doccompare','doclocator','docreader','docchecks','docflags','doctracking','docprivatehint'])$(id).replaceChildren();
    filter.value=manual.value=terms.value='';
  };
  opener.onclick=()=>file.click();
  file.onchange=async()=>{
    const source=file.files[0];file.value='';
    if(!source)return;
    try{
      if(/\.zip$/i.test(source.name))await open(source.name,{},source);
      else await open(source.name,{transcript:await source.text()});
    }catch(e){report(e.message)}
  };
  document.addEventListener('click',e=>{
    const button=e.target.closest('[data-pickjob]');
    if(button)open(button.dataset.source,{job:button.dataset.pickjob});
  });
}
