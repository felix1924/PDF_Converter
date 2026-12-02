import {icons,icon} from './icons.js';
import {openPDF,renderPage,extractPage,imageName,markdown} from './extract.js';
icons();
const $=s=>document.querySelector(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const langs={eng:'English',chi_tra:'Chinese (Traditional)',chi_sim:'Chinese (Simplified)',ara:'Arabic',fra:'French',deu:'German',hin:'Hindi',ita:'Italian',jpn:'Japanese',kor:'Korean',por:'Portuguese',rus:'Russian',spa:'Spanish'};
let choices=['eng','chi_tra'],record=null,index=0,busy=false,previewVersion=0,previewURL=null;
const records=[];
function languageText(){$('#langvalue').textContent=choices.length===1?langs[choices[0]]:choices.length+' languages selected'}
languageText();
function report(s){$('#alert').textContent=s;$('#alert').hidden=!s}
function status(s){$('#live').textContent=s}
function lock(on){
  busy=on;
  for(const el of document.querySelectorAll('#mode,#languages,#visual,#browse,#sample,[data-view],#file,#selection button,#review button,#review select,#review textarea'))el.disabled=on;
  if(!on)$('#languages').disabled=$('#mode').value==='native';
}
function modal(title,html){$('#dialogtitle').textContent=title;$('#dialogbody').innerHTML=html;$('#dialog').showModal()}
$('#close').onclick=()=>$('#dialog').close();
$('#dialog').onclick=e=>{if(e.target===$('#dialog'))$('#dialog').close()};
$('#languages').onclick=()=>{
  modal('OCR languages','<p>Select the languages present in your scanned pages. Each additional language increases processing time.</p><div class="langlist">'+Object.entries(langs).map(([code,name])=>'<label><input type="checkbox" value="'+code+'" '+(choices.includes(code)?'checked':'')+'>'+name+'</label>').join('')+'</div><button class="primary" id="applylangs">Apply languages</button>');
  const valid=()=>$('#applylangs').disabled=!document.querySelector('.langlist input:checked');
  $('.langlist').onchange=valid;
  $('#applylangs').onclick=()=>{choices=Array.from(document.querySelectorAll('.langlist input:checked'),c=>c.value);languageText();$('#dialog').close()};
};
document.querySelectorAll('[data-guide]').forEach(b=>{b.setAttribute('aria-label','Conversion guide');b.onclick=()=>modal('Conversion guide','<div class="guide"><h3>1. Choose your languages</h3><p>Embedded text extraction works across scripts without language selection. For scans, select each language you expect. The default OCR pair is English and Traditional Chinese.</p><h3>2. Choose an extraction mode</h3><p>Smart extraction retains the text layer and checks raster pages for additional text. Full-page OCR reads the visible page, including flattened documents. Embedded text only skips scans.</p><h3>3. Check the evidence</h3><p>Compare each page with its editable Markdown. Verify names, numbers, reading order, and table structure. Add a description for charts or photographs when a text-only model needs their meaning.</p><h3>4. Export your bundle</h3><p>Download Markdown for text, or choose ZIP with visual references enabled for Markdown and linked page images. Use the PDF page headings for citations. Files and edits are held in this tab until it closes or reloads.</p></div>')});
$('#mode').onchange=()=>{const m=$('#mode').value;$('#modehelp').textContent={auto:'Use embedded text and OCR for scans.',ocr:'Read the rendered image of every page.',native:'Read only the existing PDF text layer.'}[m];$('#languages').disabled=m==='native'};
$('#visual').onclick=e=>{const b=e.currentTarget;b.setAttribute('aria-checked',b.getAttribute('aria-checked')!=='true')};
function navigate(view){
  if(busy)return;
  $('#converter').hidden=view!=='converter';$('#history').hidden=view!=='history';$('#crumb').textContent=view==='converter'?'Converter':'Session history';
  document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===view));
  if(view==='history')historyView();window.scrollTo(0,0);
}
document.querySelectorAll('[data-view]').forEach(b=>{b.setAttribute('aria-label',b.textContent.trim());b.onclick=()=>navigate(b.dataset.view)});
$('.brand').onclick=()=>navigate('converter');
function historyView(){
  $('#records').innerHTML=records.length?records.map((r,i)=>'<div class="record">'+icon('files')+'<div><b>'+esc(r.name)+'</b><small>'+r.pages.length+' pages · '+r.pages.filter(p=>p.checked).length+' reviewed</small></div><button data-open="'+i+'">Open</button></div>').join(''):'<div class="empty"><h3>No conversions yet</h3><p>Converted documents will appear here during this session.</p></div>';
  document.querySelectorAll('[data-open]').forEach(b=>b.onclick=async()=>{const next=records[Number(b.dataset.open)];if(record&&!records.includes(record))await record.pdf.destroy();record=next;index=0;navigate('converter');selection();review()});
}
function clearPreview(){previewVersion++;if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;$('#review').hidden=true;$('#review').innerHTML=''}
function selection(){
  const d=$('#selection');d.hidden=!record;$('#drop').hidden=!!record;
  if(!record){d.innerHTML='';return}
  d.innerHTML='<div class="selected"><span class="iconbox">'+icon('files')+'</span><div><h3>'+esc(record.name)+'</h3><p>'+record.pdf.numPages+' PDF pages · '+(record.size/1024/1024<1?Math.ceil(record.size/1024)+' KB':(record.size/1024/1024).toFixed(1)+' MB')+'</p></div><div class="row"><button class="primary" id="convert">'+(record.pages.length?'Convert again':'Convert to Markdown')+'</button><button id="change">Choose another PDF</button></div><div id="progress" hidden><p id="progressText" role="status"></p><progress id="bar" max="100" value="0"></progress></div></div>';
  $('#convert').onclick=convert;$('#change').onclick=()=>$('#file').click();
}
$('#browse').onclick=()=>$('#file').click();
$('#file').onchange=async e=>{const f=e.target.files[0];e.target.value='';if(f)await loadFile(f)};
const drop=$('#drop');drop.ondragover=e=>{e.preventDefault();drop.classList.add('drag')};drop.ondragleave=()=>drop.classList.remove('drag');drop.ondrop=e=>{e.preventDefault();drop.classList.remove('drag');if(e.dataTransfer.files.length!==1)return report('Choose one PDF at a time.');loadFile(e.dataTransfer.files[0])};
$('#sample').onclick=async()=>{if(busy)return;lock(true);try{const r=await fetch('./assets/sample-bundle.pdf');if(!r.ok)throw Error();const blob=await r.blob();lock(false);await loadFile(new File([blob],'Sample case bundle.pdf',{type:'application/pdf'}))}catch{report('The sample could not be loaded. Choose a PDF from your device.')}finally{lock(false)}};
async function loadFile(f){
  if(busy)return;report('');lock(true);let task;
  try{
    task=openPDF(new Uint8Array(await f.arrayBuffer()));
    task.onPassword=(update,reason)=>{
      modal('Unlock PDF','<form id="unlock"><p>'+ (reason===2?'That password did not unlock this PDF.':'This document requires a password.')+'</p><label>Password <input id="pass" type="password" autocomplete="off" required></label><button class="primary">Unlock</button></form>');
      $('#pass').focus();
      $('#dialog').onclose=()=>{if(task)update(new Error('PDF unlock cancelled.'));$('#dialog').onclose=null};
      $('#unlock').onsubmit=e=>{e.preventDefault();const password=$('#pass').value;$('#dialog').onclose=null;$('#dialog').close();update(password)};
    };
    const pdf=await task.promise;
    if(record&&!records.includes(record))await record.pdf.destroy();
    record={pdf,name:f.name,size:f.size,pages:[]};index=0;clearPreview();selection();status('PDF ready for conversion.');
  }catch(e){report('Could not open this PDF. '+e.message);if(task)await task.destroy().catch(()=>{})}finally{lock(false)}
}
async function convert(){
  if(busy||!record)return;report('');lock(true);$('#progress').hidden=false;
  let worker,current=1;
  const src=record,config={mode:$('#mode').value},pages=[];
  function progress(msg,fraction=0){$('#progressText').textContent='Page '+current+' of '+src.pdf.numPages+' · '+msg;$('#bar').value=100*(current-1+fraction)/src.pdf.numPages}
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
    record={...src,pages};records.unshift(record);index=0;selection();review();status('Conversion complete. Review pages or export.');
    $('#review').scrollIntoView({behavior:'smooth',block:'start'});
  }catch(e){report('Conversion stopped at PDF page '+current+'. '+e.message+' Try a different extraction mode or a smaller PDF.');$('#progress').hidden=true}finally{if(worker)await worker.terminate();lock(false)}
}
function review(){
  clearPreview();if(!record?.pages.length)return;
  $('#review').hidden=false;$('#review').innerHTML='<div class="cardhead"><span class="iconbox">'+icon('bookopen')+'</span><div><h2>Review & export</h2><p>Check the transcript against the original. Add descriptions for visual evidence.</p></div></div><div class="reviewtools"><select id="page" aria-label="PDF page">'+record.pages.map((_,i)=>'<option value="'+i+'">PDF page '+(i+1)+' of '+record.pages.length+'</option>').join('')+'</select><p id="method"></p></div><p id="warning" class="warning" hidden></p><div class="panes"><div><h3>Original page</h3><div class="paperpreview" id="original"></div></div><div><label for="body">Markdown transcript</label><textarea dir="auto" spellcheck="false" id="body"></textarea></div></div><div class="row footeractions"><button id="checked"></button><button class="primary" id="md">Download .md</button><button id="zip">Download ZIP</button></div><p id="exportstatus" role="status"></p>';
  $('#page').onchange=e=>{index=Number(e.target.value);showPage()};$('#body').oninput=e=>{record.pages[index].body=e.target.value;record.pages[index].checked=false;checkBtn()};
  $('#checked').onclick=()=>{record.pages[index].checked=!record.pages[index].checked;checkBtn()};$('#md').onclick=()=>download(new Blob([markdown(record,false)],{type:'text/markdown;charset=utf-8'}),stem()+'.md');$('#zip').onclick=exportZip;
  showPage();
}
function checkBtn(){const yes=record.pages[index].checked;$('#checked').textContent=yes?'Reviewed ✓':'Mark as reviewed';$('#checked').setAttribute('aria-pressed',yes)}
async function showPage(){
  const version=++previewVersion,p=record.pages[index];
  $('#page').value=index;$('#method').textContent=p.method;$('#warning').textContent=p.note;$('#warning').hidden=!p.note;$('#body').value=p.body;checkBtn();$('#original').textContent='Rendering original page…';
  try{
    const page=await record.pdf.getPage(index+1);const canvas=await renderPage(page,1100);
    const blob=await new Promise((ok,fail)=>canvas.toBlob(b=>b?ok(b):fail(Error('Image unavailable'))));canvas.width=canvas.height=0;
    if(version!==previewVersion)return;
    if(previewURL)URL.revokeObjectURL(previewURL);previewURL=URL.createObjectURL(blob);
    const img=new Image();img.alt='Original PDF page '+(index+1);img.src=previewURL;$('#original').replaceChildren(img);
  }catch(e){if(version===previewVersion)$('#original').textContent='Page preview unavailable. '+e.message}
}
function stem(){return record.name.replace(/\.pdf$/i,'').replace(/[\\/]/g,'_')||'bundle'}
function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),60000)}
async function exportZip(){
  if(busy)return;report('');lock(true);const images=$('#visual').getAttribute('aria-checked')==='true';
  try{
    const entries={[stem()+'.md']:new TextEncoder().encode(markdown(record,images))};
    if(images)for(let i=0;i<record.pages.length;i++){
      $('#exportstatus').textContent='Packaging image '+(i+1)+' of '+record.pages.length+'…';
      const page=await record.pdf.getPage(i+1);const canvas=await renderPage(page,1800);
      const blob=await new Promise((ok,fail)=>canvas.toBlob(b=>b?ok(b):fail(Error('Unable to encode page image.'))));canvas.width=canvas.height=0;entries[imageName(i+1)]=new Uint8Array(await blob.arrayBuffer());page.cleanup();
    }
    download(new Blob([fflate.zipSync(entries,{level:0})],{type:'application/zip'}),stem()+'.zip');$('#exportstatus').textContent=images?'Exported Markdown and '+record.pages.length+' page images.':'Exported Markdown without page images.';
  }catch(e){report('ZIP export failed. '+e.message);$('#exportstatus').textContent=''}finally{lock(false)}
}
