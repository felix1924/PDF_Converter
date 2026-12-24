import {icons,icon} from './icons.js';
import {documentPicker,isLocalServer} from './documents.js';
import {openPDF,renderPage,extractPage,imageName,markdown} from './extract.js';
import {readWorkingDraft,verifyDraftSource,visualGuide} from './working-draft.js';
import {initLanguage,zh,t,problem,methodName,reviewNote,pageSpec} from './locale.js';
initLanguage(refreshLanguage);
icons();
const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const langs={eng:'English',chi_tra:'Chinese (Traditional)',chi_sim:'Chinese (Simplified)',ara:'Arabic',fra:'French',deu:'German',hin:'Hindi',ita:'Italian',jpn:'Japanese',kor:'Korean',por:'Portuguese',rus:'Russian',spa:'Spanish'};
let choices=['eng','chi_tra'],record=null,index=0,busy=false,previewVersion=0;
let backendBase=null,backendInfo=null,activeJob=null,pollTimer=null,savedOutputDir='';
const records=[];
function languageText(){$('#langvalue').textContent=zh?choices.map(code=>t(langs[code])).join('、'):choices.length===1?langs[choices[0]]:choices.length+' languages selected'}
languageText();
function isLocalGpuMode(){return backendBase && $('#engine').value!=='browser'}
const modeNames={vlm:'High Accuracy AI',hybrid:'Balanced',fast:'Fast Draft',browser:'Basic Offline'};
function syncOutputDirUI(){
  const lbl=$('#outdirlabel'),rst=$('#resetoutdir');
  if(!lbl)return;
  if(savedOutputDir){lbl.textContent=savedOutputDir;lbl.title=savedOutputDir;rst.hidden=false}
  else{lbl.textContent=t('Folio default folder');lbl.title=backendInfo?.default_output_dir||t('Folio default folder');rst.hidden=true}
}
function syncEngineUI(){
  const gpu=isLocalGpuMode();
  $('#browserModeWrap').hidden=gpu;
  $('#browserLangWrap').hidden=gpu;
  $('#visualWrap').hidden=gpu;
  $('#pdfExportWrap').hidden=!gpu;
  if($('#outputDirWrap'))$('#outputDirWrap').hidden=!backendBase;
  $('#picktranscript').hidden=!isLocalServer(backendBase);
  $('#gpuAdvanced').hidden=!backendBase;
  syncOutputDirUI();
  const wantPdf=gpu && $('#exportpdf').getAttribute('aria-checked')==='true';
  $('#outputlabel').innerHTML='<i data-icon="code"></i>'+(wantPdf?'PDF + ':'')+t('Markdown')+' <em>'+(wantPdf?'.pdf ':'')+'.md</em>';
  icons();
  const v=$('#engine').value;
  const hw=backendInfo?.hardware||backendInfo?.gpu;
  const hwNote=hw?.advisory?` (${hw.advisory})`:'';
  $('#enginehelp').textContent=zh?{
    vlm:'適合中英文狀書、口供及複雜表格，需時較長。',
    hybrid:'先快速讀取，遇到較難辨認的頁面再仔細處理。',
    fast:'如主要想搜尋原卷，可先選這項。重要數字仍要核對。',
    browser:backendBase?'只製作基本文字稿。要製作 AI 交接包，請選上面其他方式。':t('Runs in your browser. Double-click start_folio_gpu.bat for High Accuracy AI.')
  }[v]:{
    vlm:'Best accuracy for bilingual legal bundles and tables. Runs privately on your PC.'+hwNote,
    hybrid:'Faster pass that automatically upgrades tricky pages to High Accuracy AI.'+hwNote,
    fast:'Quickest local option when you mainly need a Searchable PDF fast.'+hwNote,
    browser:backendBase?'Runs in your browser without using your graphics card.':'Runs in your browser. Double-click start_folio_gpu.bat for High Accuracy AI.'
  }[v]||'';
}
async function detectBackend(){
  const candidates=[location.origin,'http://127.0.0.1:8765'];
  for(const base of candidates){
    try{
      const r=await fetch(base+'/api/health',{signal:AbortSignal.timeout(1500)});
      if(!r.ok)continue;
      const info=await r.json();
      if(info?.ok && info.service==='folio-local-gpu'){
        backendBase=base;backendInfo=info;
        savedOutputDir=info.saved_output_dir||'';
        renderEngines();
        return;
      }
    }catch{}
  }
  syncEngineUI();
}
function renderEngines(selected){
        const g=backendInfo.hardware||backendInfo.gpu||{};
        const vramGb=g.vram_total_mb?` · ${Math.round(g.vram_total_mb/1024)} GB`:'';
        const label=g.cuda_available?`Local AI Ready · ${(g.gpu_name||'NVIDIA').replace('NVIDIA GeForce ','')}${vramGb}`:'Local PC · CPU Mode';
        $('#enginebadge span').textContent=zh?'只在本機處理':label;
        $('#enginebadge').title=zh?(g.cuda_available?'可使用顯示卡加快辨認':'使用電腦處理，速度可能較慢'):label;
        const rec=g.recommended_mode||'vlm';
        const vlmTag=g.vlm_supported?'':' (May be slow on this PC)';
        if(zh){
          const modes={vlm:'仔細辨認',hybrid:'自動兼顧速度及準確度',fast:'快速辨認',browser:'只用瀏覽器（基本功能）'};
          $('#engine').replaceChildren(...Object.entries(modes).map(([id,name])=>
            new Option(name+(id===rec?'（建議）':id==='vlm'&&!g.vlm_supported?'（這部電腦會較慢）':''),id)));
        }else $('#engine').innerHTML=
          `<option value="vlm">High Accuracy AI${rec==='vlm'?' (Recommended)':vlmTag}</option>`+
          `<option value="hybrid">Balanced — Fast + Auto High Accuracy${rec==='hybrid'?' (Recommended)':''}</option>`+
          `<option value="fast">Fast Draft — Quick Searchable PDF${rec==='fast'?' (Recommended)':''}</option>`+
          '<option value="browser">Basic Offline Mode (No GPU Required)</option>';
        $('#engine').value=selected||rec;
        syncEngineUI();
}
$('#engine').onchange=syncEngineUI;
$('#exportpdf').onclick=e=>{const b=e.currentTarget;b.setAttribute('aria-checked',b.getAttribute('aria-checked')!=='true');syncEngineUI()};
if($('#pickoutdir'))$('#pickoutdir').onclick=async()=>{
  if(!backendBase||busy)return;
  const b=$('#pickoutdir');b.disabled=true;b.textContent=t('Opening picker…');report('');
  try{
    const r=await fetch(backendBase+'/api/pick-folder',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({initial_dir:savedOutputDir})});
    const d=await r.json();
    if(!r.ok)throw Error(d.error||'Could not pick folder');
    if(!d.cancelled){savedOutputDir=d.output_dir||'';syncOutputDirUI();status('Output folder updated.')}
  }catch(e){report(e.message)}finally{b.disabled=false;b.textContent=t('Choose folder…')}
};
if($('#resetoutdir'))$('#resetoutdir').onclick=async()=>{
  if(!backendBase||busy)return;
  try{
    const r=await fetch(backendBase+'/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({output_dir:''})});
    if(r.ok){savedOutputDir='';syncOutputDirUI();status('Reset to Folio default folder.')}
  }catch(e){report(e.message)}
};
detectBackend();
let lastProblem='';
function report(s){
  const box=$('#alert'),details=box.querySelector('details');
  lastProblem=s||'';
  const message=problem(lastProblem);
  box.querySelector('span').textContent=message;
  details.open=false;details.hidden=lastProblem===message;
  details.querySelector('pre').textContent=details.hidden?'':lastProblem;
  box.hidden=!lastProblem;
}
function status(s){$('#live').textContent=t(s)}
function lock(on){
  busy=on;
  $('#uiLanguage').disabled=on;
  for(const el of document.querySelectorAll('#engine,#mode,#languages,#visual,#exportpdf,#pickoutdir,#resetoutdir,#browse,#sample,#runlocalpath,#extractlocalpath,#splitlocalpath,[data-view],#file,#selection button,#review button,#review select,#review textarea'))el.disabled=on;
  if(!on)$('#languages').disabled=$('#mode').value==='native';
}
function modal(title,html){$('#dialogtitle').textContent=t(title);$('#dialogbody').innerHTML=html;$('#dialog').showModal()}
$('#close').onclick=()=>$('#dialog').close();
$('#dialog').onclick=e=>{if(e.target===$('#dialog'))$('#dialog').close()};
$('#languages').onclick=()=>{
  modal('OCR languages','<p>'+(zh?'只選文件內有用到的語文，選得越多，辨認時間越長。':'Select the languages present in your scanned pages. Each additional language increases processing time.')+'</p><div class="langlist">'+Object.entries(langs).map(([code,name])=>'<label><input type="checkbox" value="'+code+'" '+(choices.includes(code)?'checked':'')+'>'+t(name)+'</label>').join('')+'</div><button class="primary" id="applylangs">'+(zh?'確定':'Apply languages')+'</button>');
  const valid=()=>$('#applylangs').disabled=!document.querySelector('.langlist input:checked');
  $('.langlist').onchange=valid;
  $('#applylangs').onclick=()=>{choices=Array.from(document.querySelectorAll('.langlist input:checked'),c=>c.value);languageText();$('#dialog').close()};
};
const chineseGuide=`<div class="guide">
  <h3>第一次處理文件冊</h3><p>按「選擇 PDF」，一般沿用建議設定，再按「開始處理」。完成後可下載可搜尋的 PDF。要修改辨認結果，請用工作草稿。</p>
  <h3>只想請 AI 看幾份文件</h3><p>按「選取文件交給 AI」，或開啟之前儲存的交接包。可按文件或頁碼選取，亦可搜尋全卷。下載文字稿後，由你決定交給誰。檔案沒有匿名化。</p>
  <h3>如何避免重複交頁</h3><p>實際交給 AI 後才按「記為已交給 AI」。轉到另一個對話時，按「新對話」。如只想分成小份，可將每份上限填為 10000。</p>
  <h3>引用前看哪幾頁</h3><p>「須看原圖」的頁面要核對原圖才可引用。「核對細節」請留意金額、日期、否定詞和手寫修改。即使沒有提示，仍可能有錯。</p>
  <h3>如何找回文件</h3><p>使用本機程式時可暫停並保存進度，之後到「處理紀錄」繼續。只用瀏覽器時，離開前請先下載文字稿保存修改。</p></div>`;
document.querySelectorAll('[data-guide]').forEach(b=>{
  b.setAttribute('aria-label',t('Conversion guide'));
  b.onclick=()=>zh?modal('文件冊使用指南',chineseGuide):modal('Quick guide (no tech background needed)','<div class="guide"><h3>1. Recommended workflow for large bundles</h3><p>Use <b>High Accuracy AI</b> to turn your bundle into a <b>Searchable PDF</b> (for Ctrl+F in Acrobat) and an AI-ready <b>Markdown (.md)</b> index. When you find the key contentious pages, use <b>Extract .pdf for Gemini</b> or <b>Split by PDF Bookmarks</b> to pull out crisp original pages for deep reading.</p><h3>2. Pausing and resuming anytime</h3><p>Every finished page is saved automatically on your PC. Click <b>Pause &amp; save progress</b> whenever you want to stop. Later—even after closing the browser or restarting your PC—open <b>Session history</b> and click <b>Resume</b>.</p><h3>3. What "Pages to check" means</h3><p>Pages to check are <b>not failures</b>. Folio automatically highlights pages with possible number/percentage quirks, Simplified Chinese characters, drawings/blank scans, or pages auto-recovered after the 120-second limit. Click <b>Pages to check</b> anytime to see the exact breakdown.</p><h3>4. Where your files are saved</h3><p>Use <b>Choose folder…</b> in Conversion settings to save finished Searchable PDF, Markdown, and split PDFs directly into your case folder (temporary progress checkpoints stay hidden inside Folio). Click <b>Open output folder</b> anytime to jump straight there in File Explorer.</p></div>');
});
$('#mode').onchange=()=>{const m=$('#mode').value;$('#modehelp').textContent=t({auto:'Use embedded text and OCR for scans.',ocr:'Read the rendered image of every page.',native:'Read only the existing PDF text layer.'}[m]);$('#languages').disabled=m==='native'};
$('#visual').onclick=e=>{const b=e.currentTarget;b.setAttribute('aria-checked',b.getAttribute('aria-checked')!=='true')};
documentPicker(()=>backendBase,download,report);
function refreshLanguage(){
  // Never reload the tab or touch the draft to switch languages.
  document.querySelectorAll('[data-guide]').forEach(b=>b.setAttribute('aria-label',t('Conversion guide')));
  document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-label',b.textContent.trim()));
  const inHistory=!$('#history').hidden;
  $('#crumb').textContent=t(inHistory?'Session history':'Converter');
  if(backendInfo)renderEngines($('#engine').value);else syncEngineUI();
  $('#mode').onchange();languageText();report(lastProblem);
  if(record)selection();
  if(activeJob&&$('#gpupanel')){
    const pages=$('#geminipages')?.value||'';
    renderGpuJob(activeJob);$('#geminipages').value=pages;
  }
  if(!$('#review').hidden&&record?.pages.length){
    const recover=$('#recovercolumns')?.checked,queue=$('#priority')?.selectedIndex;
    review();
    if($('#recovercolumns'))$('#recovercolumns').checked=!!recover;
    if($('#priority')&&queue!=null)$('#priority').selectedIndex=queue;
  }
  if(inHistory)historyView();
}
function handoverLinks(job){
  const base=backendBase+'/api/jobs/'+encodeURIComponent(job.job_id)+'/download/';
  return ((job.has_transcript||job.has_handover)&&isLocalServer(backendBase)?'<button class="handover-link" data-pickjob="'+esc(job.job_id)+'" data-source="'+esc(job.filename)+'">'+t('Choose documents')+'</button>':'')+
    (job.has_transcript?'<a class="handover-link" href="'+base+'transcript">'+(zh?'全卷 AI 謄本':'AI Transcript .md')+'</a>':'')+
    (job.has_handover?'<a class="handover-link" href="'+base+'handover">'+(zh?'完整交接包':'AI Handover ZIP')+'</a>':'');
}
function navigate(view){
  if(busy)return;
  $('#converter').hidden=view!=='converter';$('#history').hidden=view!=='history';$('#crumb').textContent=t(view==='converter'?'Converter':'Session history');
  document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
  if(view==='history')historyView();window.scrollTo(0,0);
}
document.querySelectorAll('[data-view]').forEach(b=>{b.setAttribute('aria-label',b.textContent.trim());b.onclick=()=>navigate(b.dataset.view)});
$('.brand').onclick=()=>navigate('converter');
async function historyView(){
  let html='';
  if(backendBase){
    try{
      const r=await fetch(backendBase+'/api/jobs');
      if(r.ok){
        const {jobs}=await r.json();
        if(jobs?.length){
          html+='<div class="savedhead">'+(zh?'已儲存在這部電腦的工作':'Saved conversions on this PC (safe across restarts)')+'</div>'+jobs.map(j=>{
            const incomplete=j.total_target&&j.completed<j.total_target;
            const badge=['running','queued','exporting'].includes(j.status)?'IN PROGRESS':
              j.status==='failed'?'FAILED':(incomplete||j.status==='cancelled'?'PAUSED':'COMPLETED');
            return `<div class="record">${icon('files')}<div><b>${esc(j.filename)}</b><small>${t(badge)} · ${j.completed}/${j.total_target||'—'} ${zh?'頁':'pages'} · ${esc(t(modeNames[j.mode])||j.mode)} · ${j.warnings_count} ${zh?'頁待核對':'to check'}</small></div><div class="row">`+
            (j.status!=='running'&&(j.status!=='completed'||incomplete)?`<button class="primary" data-gpuresume="${esc(j.job_id)}">${zh?'繼續處理':'Resume'}</button>`:'')+
            handoverLinks(j)+
            (j.has_pdf?`<a style="text-decoration:none;padding:9px 12px;border-radius:8px;font-size:.84rem;font-weight:600;border:1px solid var(--line);background:#fff;color:#373646" href="${backendBase}/api/jobs/${esc(j.job_id)}/download/pdf">${zh?'可搜尋 PDF':'PDF'}</a>`:'')+
            (j.has_md?`<a style="text-decoration:none;padding:9px 12px;border-radius:8px;font-size:.84rem;font-weight:600;border:1px solid var(--line);background:#fff;color:#373646" href="${backendBase}/api/jobs/${esc(j.job_id)}/download/md">${zh?'工作草稿':'MD'}</a>`:'')+
            `<button data-gpuinspect="${esc(j.job_id)}">${zh?'查看進度及工具':'Open tools'}</button></div></div>`;
          }).join('');
        }
      }
    }catch{}
  }
  if(records.length){
    html+='<div class="savedhead">'+(zh?'只存於本分頁':'Browser tab session')+'</div>'+records.map((r,i)=>'<div class="record">'+icon('files')+'<div><b>'+esc(r.name)+'</b><small>'+r.pages.length+(zh?' 頁 · 已核對 ':' pages · ')+r.pages.filter(p=>p.checked).length+(zh?' 頁':' reviewed')+'</small></div><button data-open="'+i+'">'+(zh?'開啟':'Open')+'</button></div>').join('');
  }
  $('#records').innerHTML=html||(zh?'<div class="empty"><h3>暫無處理紀錄</h3><p>開始處理文件冊後，可在這裏查看進度及下載檔案。</p></div>':'<div class="empty"><h3>No conversions yet</h3><p>Converted documents and saved local GPU checkpoints will appear here.</p></div>');
  document.querySelectorAll('[data-open]').forEach(b=>b.onclick=async()=>{const next=records[Number(b.dataset.open)];if(record&&!records.includes(record))await record.pdf.destroy();record=next;index=0;navigate('converter');selection();review()});
  document.querySelectorAll('[data-gpuresume]').forEach(b=>b.onclick=async()=>{
    const id=b.dataset.gpuresume;navigate('converter');lock(true);
    try{const r=await fetch(backendBase+'/api/jobs/'+id+'/resume',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode:$('#engine').value})});if(r.ok){activeJob=await r.json();pollGpuJob(activeJob.job_id)}else lock(false)}catch(e){lock(false);report(e.message)}
  });
  document.querySelectorAll('[data-gpuinspect]').forEach(b=>b.onclick=async()=>{
    const id=b.dataset.gpuinspect;navigate('converter');
    const r=await fetch(backendBase+'/api/jobs/'+id);
    if(r.ok){activeJob=await r.json();renderGpuJob(activeJob)}
  });
}
function clearPreview(){previewVersion++;$('#review').hidden=true;$('#review').innerHTML=''}
function selection(){
  const d=$('#selection');d.hidden=!record;$('#drop').hidden=!!record;
  if(!record){d.innerHTML='';return}
  d.innerHTML='<div class="selected"><span class="iconbox">'+icon('files')+'</span><div><h3>'+esc(record.name)+'</h3><p>'+record.pdf.numPages+(zh?' 頁 · ':' PDF pages · ')+(record.size/1024/1024<1?Math.ceil(record.size/1024)+' KB':(record.size/1024/1024).toFixed(1)+' MB')+'</p></div><div class="row"><button class="primary" id="convert">'+t(record.pages.length?'Convert again':'Convert to Markdown')+'</button><button id="change">'+t('Choose another PDF')+'</button></div><div id="progress" hidden><p id="progressText" role="status"></p><progress id="bar" max="100" value="0"></progress></div></div>';
  $('#convert').onclick=convert;$('#change').onclick=()=>$('#file').click();
  const openDraft=document.createElement('button');
  openDraft.textContent=t('Open working draft');
  $('#change').before(openDraft);
  openDraft.onclick=()=>$('#draftfile').click();
}
$('#draftfile').onchange=async event=>{
  const file=event.target.files[0];
  event.target.value='';
  if(!file||!record||busy)return;
  lock(true);report('');
  try{
    const labels=await record.pdf.getPageLabels();
    const text=await file.text();
    const pages=readWorkingDraft(text,record,labels);
    status('Checking the PDF version…');
    const verified=await verifyDraftSource(text,record);
    record={...record,pages,boundDraft:true,jobId:null};records.unshift(record);
    index=0;selection();review();status(verified?'PDF version matched. Working draft opened.':'Legacy draft opened. No original SHA-256 recorded.');
    $('#review').scrollIntoView({behavior:'smooth',block:'start'});
  }catch(error){report(error.message)}finally{lock(false)}
};
$('#browse').onclick=()=>$('#file').click();
$('#file').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(f)await loadFile(f)};
const drop=$('#drop');drop.ondragover=e=>{e.preventDefault();drop.classList.add('drag')};drop.ondragleave=()=>drop.classList.remove('drag');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('drag');if(e.dataTransfer.files.length!==1)return report('Choose one PDF at a time.');loadFile(e.dataTransfer.files[0])};
$('#sample').onclick=async()=>{if(busy)return;lock(true);try{const r=await fetch('./assets/sample-bundle.pdf');if(!r.ok)throw Error();const blob=await r.blob();lock(false);await loadFile(new File([blob],'Sample case bundle.pdf',{type:'application/pdf'}))}catch{report('The sample could not be loaded. Choose a PDF from your device.')}finally{lock(false)}};
async function loadFile(f){
  if(busy)return;report('');lock(true);let task;
  try{
    task=openPDF(new Uint8Array(await f.arrayBuffer()));
    task.onPassword=(update,reason)=>{
      modal('Unlock PDF','<form id="unlock"><p>'+ (reason===2?t('That password did not unlock this PDF.'):t('This document requires a password.'))+'</p><label>'+t('Password')+' <input id="pass" type="password" autocomplete="off" required></label><button class="primary">'+t('Unlock')+'</button></form>');
      $('#pass').focus();
      $('#dialog').onclose=()=>{if(task)update(new Error('PDF unlock cancelled.'));$('#dialog').onclose=null};
      $('#unlock').onsubmit=e=>{e.preventDefault();const password=$('#pass').value;$('#dialog').onclose=null;$('#dialog').close();update(password)};
    };
    const pdf=await task.promise;
    if(record&&!records.includes(record))await record.pdf.destroy();
    record={pdf,file:f,name:f.name,size:f.size,pages:[]};index=0;clearPreview();selection();status('PDF ready for conversion.');
  }catch(e){report('Could not open this PDF. '+e.message);if(task)await task.destroy().catch(()=>{})}finally{lock(false)}
}
function fmtTime(sec){if(!sec||sec<0)return '—';const h=Math.floor(sec/3600),m=Math.floor((sec%3600)/60),s=Math.round(sec%60);if(zh)return h?`${h} 小時 ${m} 分鐘`:m?`${m} 分 ${s} 秒`:`${s} 秒`;if(h)return `${h}h ${m}m`;return m?`${m}m ${s}s`:`${s}s`}
function ensureGpuPanel(){
  let p=$('#gpupanel');
  if(!p){p=document.createElement('section');p.id='gpupanel';p.className='card gpupanel';$('#review').before(p)}
  p.hidden=false;return p;
}
function compactSummary(format){
  if(!(format?.original_bytes > format?.compact_bytes && format.compact_bytes > 0))return '';
  const reduction=100*(1-format.compact_bytes/format.original_bytes);
  const parts=[];
  if(format.compact_tables)parts.push(Number(format.compact_tables)+' of '+Number(format.tables)+' HTML tables compacted');
  if(format.coded_notes)parts.push(Number(format.coded_notes)+' page notes shortened');
  return 'File size reduced by '+reduction.toFixed(1)+'% ('+parts.join(', ')+'). ';
}
function chineseSummary(summary){
  const [images,details,other]=summary.handover_counts.map(Number);
  const corrections=Number(summary.automatic_corrections)||0;
  return `<p class="handover-note">只想查某個爭議？按「選取文件交給 AI」，不必交出全卷。檔案仍在本機。<br>
    引用前須看原圖 <b>${images}</b> 頁 · 核對細節 <b>${details}</b> 頁 · 一般覆核 <b>${other}</b> 頁。
    ${corrections?'另有 '+corrections+' 項金額已自動修訂，請對照原圖及交接包內的 09 紀錄。':''}</p>`;
}
function renderGpuJob(job){
  const p=ensureGpuPanel();
  const pct=job.total_target?Math.round(100*job.completed/job.total_target):0;
  const running=job.status==='queued'||job.status==='running'||job.status==='exporting';
  const incomplete=job.total_target&&job.completed<job.total_target;
  const statusLabel=running?'Converting':job.status==='failed'?'Failed':(incomplete||job.status==='cancelled'?'Paused':'Completed');
  const title=`${t(statusLabel)} · ${esc(job.filename)}`;
  const progressText=zh?`已完成 ${job.completed} / ${job.total_target} 頁（${pct}%）`:'';
  const phaseText=zh?({
    queued:'正在準備…',starting:'正在查看已儲存的進度…',processing:progressText,page_done:progressText,
    exporting_md:'正在儲存文字稿…',exporting_pdf:'正在製作可搜尋的 PDF…',
    exporting_handover:'正在整理 AI 謄本及核對用的原圖…',completed:'處理完畢，可以下載檔案。',
    cancelled:`已暫停，已儲存 ${job.completed} / ${job.total_target} 頁。`,
    failed:job.failed_pages?.length?'以下 PDF 頁面未能處理，請重試。'+esc(job.failed_pages.join(', ')):esc(problem(job.error||'Failed'))
  }[job.phase]||progressText):{
    queued:'Preparing local AI…',starting:'Checking saved progress & waking up AI…',
    processing:`Overall progress: ${job.completed} of ${job.total_target} pages done (${pct}%)`,
    page_done:`Overall progress: ${job.completed} of ${job.total_target} pages done (${pct}%)`,
    exporting_md:'Writing AI-ready Markdown (.md)…',exporting_pdf:'Building Searchable PDF (.pdf)…',
    exporting_handover:'Preparing the AI transcript and source images on this PC…',
    completed:'All pages complete. Your exports are ready.',
    cancelled:`Paused at ${job.completed} of ${job.total_target} pages. All finished pages are safely saved.`,
    failed:job.failed_pages?.length?'Incomplete. Retry failed pages: '+esc(job.failed_pages.join(', ')):'Stopped with error: '+esc(job.error||'Unknown error')
  }[job.phase]||esc(job.phase);

  // Per-page live step card while converting
  let pageCard='';
  if(running&&job.current_page&&job.status!=='exporting'){
    const elapsedPage=job.page_started_at?Math.max(0,Math.round(Date.now()/1000-job.page_started_at)):0;
    const limit=Math.round(job.page_timeout_s||120);
    const pagePct=Math.min(100,Math.round(100*elapsedPage/Math.max(1,limit)));
    const stepTxt=zh?({checking_type:'檢查頁面',reading_native:'讀取原有文字',reading_ai:'辨認文字及表格',recovering_fast:'本頁需時較長，正改用快速辨認',local_recovery:'補讀模糊或遺漏的內容'}[job.page_step]||'正在處理這一頁…'):job.page_step_label||`Reading PDF page ${job.current_page}…`;
    pageCard=`<div class="pagestatus"><div class="pagestatushead"><span>${zh?'正在處理':'Current page:'} <b>PDF ${job.current_page}</b>${job.pdf_label?(zh?'（卷內頁碼 ':' (bundle ')+esc(job.pdf_label)+(zh?'）':')'):''}</span><span>${zh?'已用':'This page:'} <b>${elapsedPage}${zh?' 秒':'s'}</b> / ${limit}${zh?' 秒上限':'s limit'}</span></div><small>${esc(stepTxt)}</small><progress max="100" value="${pagePct}"></progress></div>`;
  }

  // Recent completed pages mini-feed
  let feedHtml='';
  if(job.recent_pages?.length){
    const items=job.recent_pages.slice(-5).reverse().map(it=>{
      const tag=zh?(it.warnings?'有 '+it.warnings+' 項待核對':'已完成'):it.warnings?`To check (${it.warnings})`:'OK';
      const detail=zh?(it.warnings?tag:it.engine==='native_pymupdf'?'已讀取原有文字':'已完成'):it.engine==='paddle_fast_routed'&&job.mode==='vlm'?'Auto-recovered via Fast mode':(it.engine==='native_pymupdf'?'Clean digital text':tag);
      return `<div class="recentrow"><span>PDF ${it.pdf_page}${it.pdf_label?' ('+esc(it.pdf_label)+')':''} — ${esc(detail)}</span><span><b>${it.wall_s}${zh?' 秒':'s'}</b></span></div>`;
    }).join('');
    feedHtml=`<div class="recentfeed"><b style="color:#4e495a">${zh?'最近完成的頁面':'Latest finished pages'}</b>${items}</div>`;
  }

  p.innerHTML=`<div class="cardhead"><span class="iconbox">${icon('files')}</span><div><h2>${title}</h2><p>${phaseText}</p></div></div>`+
    `<progress max="100" value="${pct}"></progress>`+
    `<div class="gpustats"><span title="${zh?'辨認方式':'Conversion quality mode'}">${zh?'方式':'Quality:'} <b>${esc(t(modeNames[job.mode])||job.mode)}</b></span><span>${zh?'進度':'Pages:'} <b>${job.completed}/${job.total_target||'—'}</b></span><span title="${zh?'已包括補讀時間':'Real wall-clock average including slow pages and auto-recoveries'}">${zh?'平均每頁':'Real pace:'} <b>${job.avg_page_s?job.avg_page_s.toFixed(1)+(zh?' 秒':'s/page'):(running?(zh?'計算中…':'Calculating…'):'—')}</b></span><span title="${zh?'按目前進度估算':'Estimated remaining time based on real pace'}">${zh?(running?'預計尚需':'狀態'):'Est. left:'} <b>${running?fmtTime(job.eta_s):t(statusLabel)}</b></span></div>`+
    pageCard+feedHtml+
    (job.has_handover&&job.summary?.handover_counts?zh?chineseSummary(job.summary):`<p class="handover-note">Start with AI Transcript .md. ${compactSummary(job.summary.transcript_format)}${job.summary.automatic_corrections ? 'Automatic amount corrections pending review in 09 Corrections.jsonl: '+Number(job.summary.automatic_corrections)+'. ' : ''}The ZIP includes ${job.summary.handover_volumes} source PDF part(s) and a page index. No upload made.<br>Check image / check details / general: <b>${job.summary.handover_counts.join(' / ')}</b> pages.</p>`:'')+
    (job.summary?.handover_error?'<p class="warning">'+(zh?'未能製作交接包。':'AI handover: ')+esc(problem(job.summary.handover_error))+'</p>':'')+
    `<div class="row">`+
    handoverLinks(job)+
    (running?'<button id="gpucancel">'+(zh?'暫停並儲存進度':'Pause &amp; save progress')+'</button>':'')+
    (!running&&(job.status!=='completed'||incomplete)?'<button class="primary" id="gpuresume">'+(zh?'繼續處理':'Resume')+'</button>':'')+
    (job.has_pdf?`<a class="primary" style="text-decoration:none;padding:10px 15px;border-radius:8px;font-size:.9rem;font-weight:600;display:inline-flex;align-items:center;gap:8px" href="${backendBase}/api/jobs/${job.job_id}/download/pdf">${zh?'下載可搜尋 PDF':'Download Searchable .pdf'}</a>`:'')+
    (job.has_md?`<a style="text-decoration:none;padding:10px 15px;border-radius:8px;font-size:.9rem;font-weight:600;display:inline-flex;align-items:center;gap:8px;border:1px solid var(--line);background:#fff;color:#373646" href="${backendBase}/api/jobs/${job.job_id}/download/md">${zh?'下載工作草稿':'Download .md'}</a>`:'')+
    `<button id="gpuflagged" title="${zh?'列出需要核對的頁碼及原因':'View which pages have warnings (not errors)'}">${zh?'待核對頁面':'Pages to check'}</button>`+
    `<button id="gputimings" title="${zh?'查看處理時間':'See slowest pages and startup/processing speed'}">${zh?'處理時間':'Speed &amp; slow pages'}</button>`+
    `<button id="gpuopenfolder" title="${zh?'查看已儲存的檔案':'Open the folder containing your saved PDF and Markdown'}">${zh?'開啟資料夾':'Open output folder'}</button>`+
    (job.has_md&&record?'<button id="gpuopenreview">'+(zh?'對照原卷核對':'Open in Review pane')+'</button>':'')+
    `</div>`+
    `<div class="geminibar"><input id="geminipages" type="text" placeholder="${zh?'輸入要抽出的原 PDF 頁碼，例如 22, 30, 83-106':'Extract original pages for Gemini (e.g. 22, 30, 83-106)'}"><button id="gpuextract">${zh?'抽出指定原頁':'Extract .pdf for Gemini'}</button><button id="gpusplit">${zh?'按書籤分拆 PDF':'Split by PDF Bookmarks'}</button></div>`+
    `<p id="gpumsg" style="margin-top:6px;font-size:.82rem;color:var(--muted)"></p>`;

  if($('#gpucancel'))$('#gpucancel').onclick=async()=>{const b=$('#gpucancel');b.disabled=true;b.textContent=t('Pausing & saving…');if($('#gpumsg'))$('#gpumsg').textContent=t('Stopping current page immediately and saving all completed pages…');await fetch(backendBase+'/api/jobs/'+job.job_id+'/cancel',{method:'POST'});status('Pause requested…')};
  if($('#gpuresume'))$('#gpuresume').onclick=async()=>{
    const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/resume',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mode:$('#engine').value})});
    if(r.ok){activeJob=await r.json();pollGpuJob(activeJob.job_id)}
  };
  if($('#gpuopenreview'))$('#gpuopenreview').onclick=()=>loadGpuDraftIntoReview(job.job_id);
  $('#gpuopenfolder').onclick=async()=>{
    const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/open-folder',{method:'POST'});
    if(r.ok)$('#gpumsg').textContent=t('Opened output folder in File Explorer.');
  };
  $('#gpuflagged').onclick=async()=>{
    try{
      const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/flagged');
      const d=await r.json();
      if(!r.ok)throw Error(d.error||'Could not load pages to check');
      const groups=[
        ['gaps','Possible missing paragraphs or rows'],
        ['regions','Local recovery of rows, aligned columns or blurred text'],
        ['anomalies','Unusual repetitions or text on nearly blank pages'],
        ['forms','Handwriting, interview answers and form choices'],
        ['revisions','Possible crossed-out values'],
        ['visual','Drawings, photographs and low-contrast pages'],
        ['amounts','Amounts or percentages to verify'],
        ['legal_fields','Dates, deadlines, negations or party names to verify'],
        ['screenshots','WhatsApp messages to check against the screenshot'],
        ['invoice_recovery','Handwritten invoices / receipts (auto-recovered — verify amounts against original)'],
        ['watchdog_fallback','Slow pages auto-recovered with Fast mode (check or extract for Gemini)'],
        ['tables','Complex table warnings'],
        ['blank_or_image','Drawings, photos or blank pages (very little text)'],
        ['simplified_chinese','Minor Simplified Chinese characters (read accurately, verify wording before quoting)'],
        ['other','Other notes']
      ];
      const reasons={
        gaps:'可能漏段或漏行',regions:'已嘗試補讀漏行、表格或模糊文字',anomalies:'文字異常重複或空白頁出現文字',
        forms:'手寫、會面問答或表格選項',revisions:'可能有刪改',visual:'圖則、照片或顏色太淡',
        amounts:'金額或百分比',legal_fields:'日期、期限、否定詞或當事人名稱',screenshots:'WhatsApp 訊息須對照截圖',
        invoice_recovery:'手寫發票或收據，須核對原件金額',watchdog_fallback:'曾改用快速辨認，請查看原頁',
        tables:'複雜表格',blank_or_image:'文字很少的圖則、照片或空白頁',simplified_chinese:'簡體字，引用前核對原文',other:'其他提示'
      };
      const blocks=groups.map(([k,lbl])=>{
        const arr=d.categories?.[k]||[];
        if(!arr.length)return '';
        const list=arr.map(x=>`PDF ${x.pdf_page} (${esc(x.pdf_label)})`).join(', ');
        return `<div class="flagcat"><h4>${zh?reasons[k]:lbl} · ${arr.length} ${zh?'頁':arr.length===1?'page':'pages'}</h4><p>${list}</p></div>`;
      }).filter(Boolean).join('');
      $('#dialog').classList.add('wide');
      if(zh)modal(`待核對頁面（共 ${d.total_flagged} 頁）`,
        '<p>請先查有沒有漏段或漏行。同一頁可以涉及多項提示，總數只計一次。括號內是卷內頁碼。</p>'+(blocks||'<p>暫時沒有需要特別核對的頁面。</p>'));
      else modal(`Pages to check (${d.total_flagged} total)`,
        `<p>Check possible omissions first. A page can appear in several groups. The total counts each page once.</p>`+(blocks||'<p>No pages flagged so far.</p>'));
      $('#dialog').addEventListener('close',()=>$('#dialog').classList.remove('wide'),{once:true});
    }catch(e){report(e.message)}
  };
  $('#gputimings').onclick=async()=>{
    try{
      const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/timings');
      const d=await r.json();
      if(!r.ok)throw Error(d.error||'Speed stats unavailable');
      const rows=(d.slowest||[]).map(s=>{
        if(zh)return `<tr><td>PDF ${s.pdf_page}（${esc(s.pdf_label||'')}）</td><td>${s.wall_s||s.duration_s} 秒</td><td>${methodName(s.engine)}</td><td>${s.warnings}</td></tr>`;
        const stages=Object.entries(s.timings||{}).filter(([k])=>k!=='total_s').map(([k,v])=>`${k}=${v}s`).join(', ')||'—';
        const sz=Array.isArray(s.render_size)?`${s.render_size[0]}×${s.render_size[1]}`:'—';
        return `<tr><td>PDF ${s.pdf_page} (${esc(s.pdf_label||'')})</td><td><b>${s.wall_s||s.duration_s}s</b></td><td>${esc(s.engine)}</td><td>${sz}</td><td>${esc(stages)}</td><td>${s.warnings}</td></tr>`;
      }).join('');
      $('#dialog').classList.add('wide');
      if(zh)modal('需時最長的頁面（最多 20 頁）',
        `<p>已完成 ${d.count} 頁，平均每頁 ${d.mean_s} 秒。</p>`+
        (rows?`<table class="timingtbl"><thead><tr><th>頁碼</th><th>時間</th><th>辨認方式</th><th>提示數目</th></tr></thead><tbody>${rows}</tbody></table>`:'<p>暫時未有完成的頁面。</p>'));
      else modal('Speed & slowest pages (Top 20)',
        `<p>Finished: <b>${d.count}</b> pages · Median: <b>${d.median_s}s</b> · Average: <b>${d.mean_s}s</b> · 95th percentile: <b>${d.p95_s}s</b> · AI startup time: <b>${d.model_load_s?d.model_load_s.toFixed(1)+'s':'—'}</b></p>`+
        (rows?`<table class="timingtbl"><thead><tr><th>Page</th><th>Time</th><th>Engine</th><th>Size</th><th>Step breakdown</th><th>Notes</th></tr></thead><tbody>${rows}</tbody></table>`:'<p>No completed pages logged yet.</p>'));
      $('#dialog').addEventListener('close',()=>$('#dialog').classList.remove('wide'),{once:true});
    }catch(e){report(e.message)}
  };
  $('#gpuextract').onclick=async()=>{
    const spec=pageSpec($('#geminipages').value).replace(/–/g,'-');
    if(!spec)return report('Enter page numbers to extract (e.g. 22, 30, 83-106).');
    report('');$('#gpumsg').textContent=t('Extracting lossless PDF pages…');
    try{
      const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/extract-pdf',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pages:spec})});
      if(!r.ok){const e=await r.json().catch(()=>({}));throw Error(e.error||'Extract failed')}
      const blob=await r.blob();
      download(blob,job.filename.replace(/\.pdf$/i,'')+' - Extract (p'+spec.replace(/[^0-9,-]/g,'').slice(0,48)+').pdf');
      $('#gpumsg').textContent=zh?`已抽出原 PDF 第 ${spec} 頁。`:`Extracted pages (${spec}) ready for Gemini (${(blob.size/1048576).toFixed(2)} MB).`;
    }catch(e){report(e.message);$('#gpumsg').textContent=''}
  };
  $('#gpusplit').onclick=async()=>{
    report('');$('#gpumsg').textContent=t('Splitting original PDF losslessly by bookmarks…');
    try{
      const r=await fetch(backendBase+'/api/jobs/'+job.job_id+'/split-bookmarks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({})});
      const info=await r.json();
      if(!r.ok)throw Error(info.error||'Bookmark split failed');
      $('#gpumsg').textContent=zh?`已分拆成 ${info.count} 份 PDF，儲存在 ${info.output_dir}`:`Split ${info.count} lossless PDFs into: ${info.output_dir}`;
    }catch(e){report(e.message);$('#gpumsg').textContent=''}
  };
}
async function loadGpuDraftIntoReview(jobId){
  if(!record)return;
  const owner=record;
  try{
    const r=await fetch(backendBase+'/api/jobs/'+jobId+'/download/md');
    if(!r.ok)throw Error('Could not load generated Markdown.');
    const text=await r.text();
    const labels=await record.pdf.getPageLabels();
    if(record!==owner)return;
    const pages=readWorkingDraft(text,owner,labels);
    record={...owner,pages,boundDraft:true,jobId};records.unshift(record);
    index=0;selection();review();$('#review').scrollIntoView({behavior:'smooth',block:'start'});
  }catch(e){report(e.message)}
}
function pollGpuJob(jobId){
  if(pollTimer)clearInterval(pollTimer);
  const tick=async()=>{
    try{
      const r=await fetch(backendBase+'/api/jobs/'+jobId);
      if(!r.ok)return;
      const job=await r.json();
      activeJob=job;renderGpuJob(job);
      if(!['queued','running','exporting'].includes(job.status)){
        clearInterval(pollTimer);pollTimer=null;lock(false);
        if(job.status==='completed'){
          status('Local GPU conversion complete.');
          if(job.has_md&&record&&!job.pages_spec)await loadGpuDraftIntoReview(job.job_id);
        }
      }
    }catch(e){clearInterval(pollTimer);pollTimer=null;lock(false);report('Lost connection to local GPU server. '+e.message)}
  };
  tick();pollTimer=setInterval(tick,1000);
}
async function convertLocalGpu(){
  if(busy||!record||!backendBase)return;
  report('');lock(true);
  try{
    const wantPdf=$('#exportpdf').getAttribute('aria-checked')==='true';
    const pagesSpec=pageSpec($('#pagerange').value).replace(/–/g,'-');
    const headers={
      'Content-Type':'application/pdf',
      'X-Folio-Filename':encodeURIComponent(record.name),
      'X-Folio-Mode':$('#engine').value,
      'X-Folio-Export-Pdf':String(wantPdf),
      'X-Folio-Export-Md':'true',
    };
    if(pagesSpec)headers['X-Folio-Pages']=pagesSpec;
    if(savedOutputDir)headers['X-Folio-Output-Dir']=encodeURIComponent(savedOutputDir);
    const p=ensureGpuPanel();
    p.innerHTML=zh?'<p>正在本機開啟文件冊…</p>':'<p>Sending PDF to local 127.0.0.1 GPU server…</p>';
    const r=await fetch(backendBase+'/api/jobs',{method:'POST',headers,body:record.file});
    if(!r.ok){const err=await r.json().catch(()=>({}));throw Error(err.error||'Backend rejected request')}
    activeJob=await r.json();
    pollGpuJob(activeJob.job_id);
  }catch(e){lock(false);report('Local GPU start failed: '+e.message)}
}
$('#runlocalpath').onclick=async()=>{
  if(busy||!backendBase)return;
  const pdfPath=$('#localpath').value.trim();
  if(!pdfPath)return report('Enter a local PDF path (e.g. C:\\PaddleOCR\\test.pdf).');
  report('');lock(true);
  try{
    const wantPdf=$('#exportpdf').getAttribute('aria-checked')==='true';
    const pagesSpec=pageSpec($('#pagerange').value).replace(/–/g,'-')||null;
    const r=await fetch(backendBase+'/api/jobs',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({pdf_path:pdfPath,mode:$('#engine').value,pages:pagesSpec,export_pdf:wantPdf,export_md:true,output_dir:savedOutputDir||null})
    });
    if(!r.ok){const err=await r.json().catch(()=>({}));throw Error(err.error||'Could not start local path job')}
    activeJob=await r.json();
    pollGpuJob(activeJob.job_id);
  }catch(e){lock(false);report('Local GPU start failed: '+e.message)}
};
$('#extractlocalpath').onclick=async()=>{
  if(busy||!backendBase)return;
  const pdfPath=$('#localpath').value.trim(),spec=pageSpec($('#pagerange').value).replace(/–/g,'-');
  if(!pdfPath||!spec)return report('Enter both Local PDF path and Page range (e.g. 22, 30, 83-106).');
  report('');lock(true);
  try{
    const r=await fetch(backendBase+'/api/extract-pdf',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pdf_path:pdfPath,pages:spec})});
    if(!r.ok){const e=await r.json().catch(()=>({}));throw Error(e.error||'Extract failed')}
    const blob=await r.blob();
    download(blob,pdfPath.split(/[\\/]/).pop().replace(/\.pdf$/i,'')+' - Extract (p'+spec.replace(/[^0-9,-]/g,'').slice(0,48)+').pdf');
    status(zh?`已抽出原 PDF 第 ${spec} 頁。`:`Extracted pages (${spec}) cleanly (${(blob.size/1048576).toFixed(2)} MB).`);
  }catch(e){report(e.message)}finally{lock(false)}
};
$('#splitlocalpath').onclick=async()=>{
  if(busy||!backendBase)return;
  const pdfPath=$('#localpath').value.trim();
  if(!pdfPath)return report('Enter a Local PDF path to split by bookmarks.');
  report('');lock(true);
  try{
    const r=await fetch(backendBase+'/api/split-bookmarks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pdf_path:pdfPath,output_dir:savedOutputDir||null})});
    const info=await r.json();
    if(!r.ok)throw Error(info.error||'Bookmark split failed');
    const p=ensureGpuPanel();
    p.innerHTML=`<div class="cardhead"><span class="iconbox">${icon('files')}</span><div><h2>${zh?'已按書籤分拆 PDF':'Bookmark Split Complete'}</h2><p>${zh?'已分拆成 '+info.count+' 份 PDF。':'Split '+info.count+' lossless PDFs ready for Gemini.'}</p></div></div><p style="margin-top:10px;font-size:.85rem">${zh?'檔案位置':'Output folder:'} <code>${esc(info.output_dir)}</code></p>`;
  }catch(e){report(e.message)}finally{lock(false)}
};
async function convert(){
  if(isLocalGpuMode())return convertLocalGpu();
  if(busy||!record)return;report('');lock(true);$('#progress').hidden=false;
  let worker,current=1;
  const src=record,config={mode:$('#mode').value},pages=[];
  function progress(msg,fraction=0){$('#progressText').textContent=zh?`第 ${current} 頁，共 ${src.pdf.numPages} 頁 · ${msg==='Reading page'?'讀取頁面':msg==='recognizing text'?'辨認文字':'準備辨認文字'}`:'Page '+current+' of '+src.pdf.numPages+' · '+msg;$('#bar').value=100*(current-1+fraction)/src.pdf.numPages}
  try{
    const labels=await src.pdf.getPageLabels().catch(()=>null);
    async function getWorker(){
      if(!worker){const base=new URL('.',location.href).href;worker=await Tesseract.createWorker(choices,1,{workerPath:base+'vendor/ocr/worker.min.js',corePath:base+'vendor/ocr/',langPath:base+'vendor/models',workerBlobURL:false,logger:m=>progress(m.status,m.progress||0)})}
      return worker;
    }
    for(current=1;current<=src.pdf.numPages;current++){
      progress('Reading page');const page=await src.pdf.getPage(current);
      try{const out=await extractPage(page,config,getWorker);out.label=labels?.[current-1];pages.push(out)}finally{page.cleanup()}
    }
    record={...src,pages,boundDraft:false,jobId:null};records.unshift(record);index=0;selection();review();status('Conversion complete. Review pages or export.');
    $('#review').scrollIntoView({behavior:'smooth',block:'start'});
  }catch(e){report('Conversion stopped at PDF page '+current+'. '+e.message+' Try a different extraction mode or a smaller PDF.');$('#progress').hidden=true}finally{if(worker)await worker.terminate();lock(false)}
}
function review(){
  clearPreview();if(!record?.pages.length)return;
  $('#review').hidden=false;$('#review').innerHTML='<div class="cardhead"><span class="iconbox">'+icon('bookopen')+'</span><div><h2>'+(zh?'核對原卷及下載':'Review & export')+'</h2><p>'+(zh?'請逐頁比對謄本與原頁。改好後請下載工作草稿，保留修改。':'Check the transcript against the original. Add descriptions for visual evidence.')+'</p></div></div><div class="reviewtools"><select id="page" aria-label="'+(zh?'PDF 頁碼':'PDF page')+'">'+record.pages.map((_,i)=>'<option value="'+i+'">'+(zh?`PDF 第 ${i+1} 頁，共 ${record.pages.length} 頁`:`PDF page ${i+1} of ${record.pages.length}`)+'</option>').join('')+'</select><p id="method"></p></div><p id="warning" class="warning" hidden></p><div class="reproctools" id="compare"></div><div class="panes"><div><h3 id="sourceTitle">Original page</h3><div class="paperpreview" id="original"></div></div><div id="peerPane" hidden><h3 id="peerTitle"></h3><div class="paperpreview" id="peer"></div></div><div id="transcript"><label for="body">'+(zh?'可修改的文字稿':'Markdown transcript')+'</label><textarea dir="auto" spellcheck="false" id="body"></textarea></div></div><div class="row footeractions"><button id="checked"></button><button class="primary" id="md">'+(zh?'下載工作草稿':'Download .md')+'</button><button id="zip">'+(zh?'下載壓縮檔':'Download ZIP')+'</button></div><p id="exportstatus" role="status"></p>';
  $('#page').onchange=e=>{index=Number(e.target.value);showPage()};$('#body').oninput=e=>{record.pages[index].body=e.target.value;record.pages[index].edited=true;record.pages[index].checked=false;checkBtn()};
  $('#body').addEventListener('input',()=>updateAssessment(record.pages[index],400));
  if(record.boundDraft){
    if(backendBase&&record.file){
      const pack=document.createElement('button');
      pack.id='aihandover';pack.textContent=t('AI handover from this draft');
      pack.onclick=exportHandover;
      $('#zip').textContent=t('Draft ZIP');
      const recover=document.createElement('label');
      recover.innerHTML='<input type="checkbox" id="recovercolumns"> '+(zh?'再辨認可能遺漏的內容（可選，需時較長）':'Run extra local OCR for missing readings (optional)')+'';
      $('#zip').after(pack,recover);
    }
    for(const option of $('#page').options){
      const page=record.pages[Number(option.value)];
      option.textContent='PDF '+(Number(option.value)+1)+(zh?' · 卷內頁碼 ':' · Bundle ')+page.label;
    }
    const queue=document.createElement('select');queue.id='priority';
    queue.setAttribute('aria-label',t('Review priority'));
    const categories=[
      [zh?'金額欄補讀結果':'Amount column recovery', /金額欄補讀/],
      [zh?'漏行或無框線表格':'Row and borderless table recovery', /疑似漏行|對齊欄位/],
      [zh?'末欄金額有不同讀法':'Conflicting final amounts', /末欄金額有異文/],
      [zh?'模糊文字補讀結果':'Blurred text recovery', /模糊文字/],
      [zh?'未能補讀的部分':'Local recovery issues', /局部補讀失敗|局部補讀未取得|無法檢查局部影像/],
      [zh?'表格漏行或金額留空':'Table gaps / blank amounts', /金額欄連續空白|表格橫線約|無法檢查表格圖像/],
      [zh?'頁邊批註或責任分配欄':'Margin notes / responsibility fields', /頁邊批註|責任分配或選項/],
      [zh?'可能漏段或漏行':'Possible missing paragraphs / rows', /疑似漏段/],
      [zh?'文字重複或接近空白':'Repetition / near-blank pages', /異常長串|疑似虛構文字/],
      [zh?'手寫、問答或選項':'Handwriting / answers / choices', /手寫／選項覆核/],
      [zh?'可能有刪改':'Possible strikeouts',/疑似劃線刪改/],
      [zh?'須看原圖':'Visual review',/圖像補讀/],
      [zh?'1 · 未能辨認或缺字':'1 · Missing text / failed', /未能辨認正文|未能辨認文字|處理失敗/],
      [zh?'2 · 截圖或改用其他方式辨認':'2 · Screenshots / fallback', /WhatsApp|手寫發票|降級/],
      [zh?'3 · 關鍵字眼或數字有差異':'3 · Legal or numeric differences', /交叉核對|異常金額/],
      [zh?'所有待核對頁面':'All flagged pages', /./]
    ];
    const matches=(page,re)=>!page.checked&&re.test(page.note||'');
    for(const [i,[title,re]] of categories.entries()){
      queue.add(new Option(title,String(i)));
    }
    queue.selectedIndex=categories.findIndex(([,re])=>record.pages.some(p=>matches(p,re)));
    if(queue.selectedIndex<0)queue.selectedIndex=categories.length-1;
    const next=document.createElement('button');
    next.textContent=t('Next flagged page');
    next.onclick=()=>{
      for(let offset=1;offset<=record.pages.length;offset++){
        const i=(index+offset)%record.pages.length;
        if(matches(record.pages[i],categories[queue.selectedIndex][1])){index=i;showPage();return}
      }
      status('No pending pages in this group. Choose another review group.');
    };
    $('#page').after(queue,next);
  }
  if(backendBase&&record.jobId){
    const owner=record,jobId=record.jobId;
    const bar=document.createElement('div');
    bar.className='reproctools';
    bar.innerHTML='<button id="reproc300" type="button">'+(zh?'重新辨認這頁（高清）':'Re-read page (Extra Sharp)')+'</button><button id="reproctile" type="button">'+(zh?'分四區重讀表格':'Re-read page (4-Part Table)')+'</button><button id="rebuildpdf" type="button">'+(zh?'更新可搜尋 PDF':'Update Searchable .pdf')+'</button>';
    $('.reviewtools').after(bar);
    const runReproc=async preset=>{
      if(busy||owner!==record)return;
      const number=index+1,target=owner.pages[index],previous=target.body;
      if((target.checked||target.edited)&&!confirm(zh?'要用新的辨認結果取代這頁已核對或修改的文字嗎？如要保留現有版本，請先取消並下載工作草稿。':'Replace the reviewed or edited text on this page? Download your .md first to keep a copy.'))return;
      report('');lock(true);$('#exportstatus').textContent=zh?`正在重新辨認 PDF 第 ${index+1} 頁…`:`Reprocessing PDF page ${index+1} (${preset})…`;
      try{
        const r=await fetch(backendBase+'/api/jobs/'+jobId+'/reprocess-page',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({page:number,preset})});
        const res=await r.json();if(!r.ok)throw Error(res.error||'Reprocess failed');
        if(res.pdf_page!==number||target.body!==previous||owner!==record)throw Error('Review changed. Kept your current text.');
        target.body=[res.markdown||'[No transcribed text]',res.visual].filter(Boolean).join('\n\n');
        target.alternative=res.alternative||'';
        target.method=res.method||preset;
        target.note=(res.warnings||[]).join(' ');
        target.printedPage=res.printed_page||target.printedPage;
        target.checked=false;
        target.edited=false;
        showPage();$('#exportstatus').textContent=zh?`已更新第 ${number} 頁。請下載工作草稿保存修改。如要更新 PDF 內的辨認結果，請按「更新可搜尋 PDF」。`:'Page '+number+' updated. Download .md to save edits. Update Searchable .pdf to refresh the OCR layer.';
      }catch(e){report(e.message);$('#exportstatus').textContent=''}finally{lock(false)}
    };
    $('#reproc300').onclick=()=>runReproc('vlm_300dpi');
    $('#reproctile').onclick=()=>runReproc('vlm_tiled');
    $('#rebuildpdf').onclick=async()=>{
      if(busy)return;report('');lock(true);$('#exportstatus').textContent=t('Rebuilding Searchable .pdf from OCR checkpoints…');
      try{
        const r=await fetch(backendBase+'/api/jobs/'+jobId+'/rebuild-exports',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({export_pdf:true,export_md:false})});
        const res=await r.json();if(!r.ok)throw Error(res.error||'Rebuild failed');
        $('#exportstatus').textContent=zh?`已更新 ${res.completed_pages} 頁，請在上方下載 PDF。手動修改的文字請另存為工作草稿。`:`Rebuilt ${res.completed_pages} pages. Download the PDF above. Use Download .md here to save manual edits.`;
        const jr=await fetch(backendBase+'/api/jobs/'+jobId);if(jr.ok){activeJob=await jr.json();renderGpuJob(activeJob)}
      }catch(e){report(e.message);$('#exportstatus').textContent=''}finally{lock(false)}
    };
  }
  $('#checked').onclick=()=>{record.pages[index].checked=!record.pages[index].checked;checkBtn()};$('#md').onclick=()=>download(new Blob([markdown(record,false)],{type:'text/markdown;charset=utf-8'}),stem()+'.md');$('#zip').onclick=exportZip;
  showPage();
}
function checkBtn(){const yes=record.pages[index].checked;$('#checked').textContent=yes?t('Reviewed ✓'):t('Mark as reviewed');$('#checked').setAttribute('aria-pressed',yes)}
let assessmentTimer, assessmentRequest;
function updateAssessment(page, delay=0){
  clearTimeout(assessmentTimer);
  assessmentRequest?.abort();
  const note=$('#assessment');
  if(!note)return;
  note.textContent='';
  note.hidden=true;
  if(!page?.alternative || !/局部補讀候選|金額欄補讀候選/.test(page.alternative))return;
  if(!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(backendBase))return;
  const controller=new AbortController();
  assessmentRequest=controller;
  assessmentTimer=setTimeout(async()=>{
    try{
      const r=await fetch(backendBase+'/api/assess-reading',{method:'POST',signal:controller.signal,
        headers:{'Content-Type':'application/json'},body:JSON.stringify({body:page.body,candidate:page.alternative})});
      if(!r.ok)throw Error();
      const result=await r.json();
      if(controller.signal.aborted || !result.summary)return;
      note.textContent=['自動評估（未核實）　'+result.summary,...result.conflicts].join('\n');
      note.hidden=false;
    }catch{
      if(!controller.signal.aborted){
        note.textContent=t('Automatic assessment unavailable. Compare the readings with the original.');
        note.hidden=false;
      }
    }
  },delay);
}
async function showPage(){
  const version=++previewVersion,owner=record,number=index+1,p=owner.pages[index];
  $('#page').value=index;$('#method').textContent=methodName(p.method);$('#warning').textContent=reviewNote(p.note);
  $('#warning').hidden=!p.note;$('#body').value=p.body;checkBtn();
  let reading=$('#fastReading');
  if(!reading){
    reading=document.createElement('details');
    reading.id='fastReading';
    reading.innerHTML='<summary>'+t('Compare OCR readings · unverified, separate from transcript')+'</summary><pre></pre>';
    $('#transcript').prepend(reading);
    const note=document.createElement('p');
    note.id='assessment';note.className='warning';note.style.whiteSpace='pre-line';
    reading.before(note);
  }
  reading.open=false;
  reading.hidden=!p.alternative;
  reading.querySelector('pre').textContent=p.alternative||'';
  updateAssessment(p);
  const guide=n=>visualGuide(owner.pages[n-1].body,n,owner.pages.length);
  const bar=$('#compare'),peerPane=$('#peerPane');
  const active=()=>version===previewVersion&&owner===record;
  bar.replaceChildren();
  peerPane.hidden=true;
  $('#peer').replaceChildren();
  $('#sourceTitle').textContent=(zh?'原卷 · PDF ':'Original · PDF ')+number;
  function action(label,run){
    const b=document.createElement('button');
    b.type='button';b.textContent=label;b.onclick=run;bar.append(b);
    return b;
  }
  // Each pane has its own render sequence so late responses cannot replace a newer page.
  function viewer(target){
    let sequence=0,n,angle;
    async function render(){
      const seq=++sequence;
      target.textContent=zh?`正在顯示第 ${n} 頁…`:'Rendering PDF '+n+'…';
      try{
        const page=await owner.pdf.getPage(n);
        if(!active()||seq!==sequence)return;
        const canvas=await renderPage(page,1800,9500000,angle);
        if(!active()||seq!==sequence)return;
        canvas.title=t('Click to zoom');
        canvas.setAttribute('aria-label','PDF '+n);
        canvas.onclick=()=>canvas.classList.toggle('zoomed');
        target.replaceChildren(canvas);
        target.scrollTop=target.scrollLeft=0;
      }catch(e){if(active()&&seq===sequence)target.textContent=zh?'未能顯示這頁，請查看原卷。':'Preview unavailable. '+e.message}
    }
    return {open(page){n=page;angle=guide(n).angle;return render()},
      turn(){angle=(angle+90)%360;return render()},close(){sequence++;target.replaceChildren()}};
  }
  const original=viewer($('#original')),peer=viewer($('#peer'));
  action(t('Rotate original'),original.turn);
  const rotate=action(t('Rotate comparison'),peer.turn);
  rotate.hidden=true;
  for(const n of guide(number).peers){
    action((zh?'對照 PDF 第 '+n+' 頁':'Compare PDF '+n),()=>{
      peerPane.hidden=false;rotate.hidden=false;close.hidden=false;
      $('#peerTitle').textContent=(zh?'疑似相同頁 · PDF '+n+' · 卷內頁碼 ':'Possible match · PDF '+n+' · Bundle ')+owner.pages[n-1].label;
      peer.open(n);
    });
  }
  const close=action(t('Close comparison'),()=>{
    peer.close();peerPane.hidden=true;rotate.hidden=true;close.hidden=true;
  });
  close.hidden=true;
  await original.open(number);
}
function stem(){return record.name.replace(/\.pdf$/i,'').replace(/[\\/]/g,'_')||'bundle'}
function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),60000)}
async function exportHandover(){
  if(busy||!record?.boundDraft||!record.file||!backendBase)return;
  const draft=new TextEncoder().encode(markdown(record,false));
  const filename=stem()+' - AI Handover.zip';
  const recover=$('#recovercolumns').checked;
  lock(true);report('');$('#recovercolumns').disabled=true;
  $('#exportstatus').textContent=recover?t('Rechecking rows, aligned columns, amounts and blurred text on this PC. Large bundles may take several minutes…'):t('Preparing review images and transcript on this PC…');
  try{
    const r=await fetch(backendBase+'/api/handover'+(recover?'?recover=1':''),{method:'POST',
      headers:{'Content-Type':'application/octet-stream','X-Folio-Draft-Bytes':String(draft.byteLength)},
      body:new Blob([draft,record.file])});
    if(!r.ok)throw Error((await r.json()).error||'Cannot package this draft.');
    download(await r.blob(),filename);
    $('#exportstatus').textContent=t('Start with 02 Transcript.md. Any automatic changes are in 09 Corrections.jsonl. See 07 for differences and 04 for raw readings.');
  }catch(e){report(e.message);$('#exportstatus').textContent=''}finally{lock(false);$('#recovercolumns').disabled=false}
}
async function exportZip(){
  if(busy)return;report('');lock(true);const images=$('#visual').getAttribute('aria-checked')==='true';
  try{
    const entries={[stem()+'.md']:new TextEncoder().encode(markdown(record,images))};
    if(images)for(let i=0;i<record.pages.length;i++){
      $('#exportstatus').textContent=zh?`正在儲存原圖（${i+1} / ${record.pages.length}）…`:'Packaging image '+(i+1)+' of '+record.pages.length+'…';
      const page=await record.pdf.getPage(i+1);const canvas=await renderPage(page,1800);
      const blob=await new Promise((ok,fail)=>canvas.toBlob(b=>b?ok(b):fail(Error('Unable to encode page image.'))));canvas.width=canvas.height=0;entries[imageName(i+1)]=new Uint8Array(await blob.arrayBuffer());page.cleanup();
    }
    download(new Blob([fflate.zipSync(entries,{level:0})],{type:'application/zip'}),stem()+'.zip');$('#exportstatus').textContent=images?(zh?`已下載文字稿及 ${record.pages.length} 頁圖片。`:'Exported Markdown and '+record.pages.length+' page images.'):t('Exported Markdown without page images.');
  }catch(e){report('ZIP export failed. '+e.message);$('#exportstatus').textContent=''}finally{lock(false)}
}
