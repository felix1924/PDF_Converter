// Local-only checklist. Scope findings to the file actually being downloaded.
// The image download has a separate scope, even when all text was sent earlier.
import {zh} from './locale.js';

function pages(spec){
  const result=new Set();
  if(spec)for(const run of spec.split(',')){
    const [a,b=a]=run.split(/[-–]/).map(Number);
    for(let i=a;i<=b;i++)result.add(i);
  }
  return result;
}
function ranges(numbers){
  const runs=[];
  for(const n of [...numbers].sort((a,b)=>a-b)){
    const last=runs.at(-1);
    if(last&&last[1]===n-1)last[1]=n;
    else runs.push([n,n]);
  }
  return runs.map(([a,b])=>a===b?a:a+'–'+b).join(', ');
}

export function checkScope(result,part,sent,marks={}){
  const {checks,search,review,images,budget}=result;
  const batch=part==='all'?null:budget?.parts[Number(part)-1];
  const selected=pages(batch?batch.ranges:result.remaining);
  const within=spec=>[...pages(spec)].filter(n=>selected.has(n));
  const imageSet=pages(images.pages);
  const already=pages(sent),verified=pages(marks.reviewed),p1=within(checks.p1);
  const duplicateGroups=checks.same_text.map(within).filter(g=>g.length>1);
  return {
    scope:ranges(selected),count:selected.size,tokens:batch?.tokens??budget?.tokens??0,
    more:batch?ranges([...pages(result.remaining)].filter(n=>!selected.has(n))):'',
    sentAgain:ranges([...selected].filter(n=>already.has(n))),
    skipped:result.omitted,unchecked:review?.excluded,blocked:review?.skipped,
    context:ranges(within(review?.context)),instructions:ranges(within(checks.instructions)),
    imageInstructions:ranges([...pages(checks.instructions)].filter(n=>imageSet.has(n)&&!selected.has(n))),
    imageExtra:ranges([...imageSet].filter(n=>!selected.has(n))),
    unresolved:ranges(p1.filter(n=>!verified.has(n))),p1:ranges(p1),
    noImage:ranges(p1.filter(n=>!imageSet.has(n))),
    p2:ranges(within(checks.p2)),unreadable:ranges(within(checks.unreadable)),
    outside:search?checks.unreadable_outside:'',pending:ranges(within(marks.pending)),
    candidates:ranges(within(search?.candidate_only)),partial:ranges(within(checks.partial)),
    same:duplicateGroups.map(ranges).join(' / ')
  };
}

export function showChecks(result,part,sent,marks,archive){
  const $=id=>document.getElementById(id);
  $('docpreflight').hidden=!result?.checks;
  $('docchecks').replaceChildren();
  $('docflags').textContent='';
  if(!result?.checks)return;
  const c=checkScope(result,part,sent,marks);
  $('docpreview').hidden=!c.count;
  const notices=[];
  function row(value,cn,en,flag=''){
    if(!value)return;
    const box=document.createElement('div'),label=document.createElement('b'),range=document.createElement('span');
    label.textContent=zh?cn:en;
    range.textContent='PDF '+value;
    box.append(label,range);$('docchecks').append(box);
    if(flag)notices.push(flag);
  }
  row(c.scope,'本次文字','This text');
  row(c.instructions,'可能包含當事人指示，先確認可否交付','Possible client instructions. Check before sharing',zh?'可能包含當事人指示':'Possible client instructions');
  if(archive)row(c.imageInstructions,'另存圖片可能包含當事人指示','Separate images may include client instructions',zh?'另存圖片可能含當事人指示':'Check images for client instructions');
  row(c.unreadable,'沒有可用正文，查原頁','No readable text. Check source',zh?'有頁面沒有正文':'Missing text');
  row(c.candidates,'只在未核實的補讀找到','Unverified readings only',zh?'補讀待核':'Unverified reading');
  row(c.pending,'你標記為待核的頁面','Marked pending',zh?'已標記待核':'Pending checks');
  row(c.unresolved,'須看原圖，尚未標記已核對','Image check outstanding',zh?'尚須看原圖':'Image checks due');
  row(c.p1,'須查原圖的頁面（包括已核對）','Image checks, including reviewed');
  row(archive?c.noImage:c.p1,'請另查原卷，這裏沒有可用圖片','Consult original, image unavailable here');
  row(c.p2,'核對細節，例如數字、日期或欄位','Check dates, numbers or columns');
  row(c.sentAgain,'今次會重交的文字','Text being sent again',zh?'有重交文字':'Resending text');
  row(c.same,'正文相同，已保留各頁。原圖可能不同','Same transcript text. Pages retained, images can differ',zh?'有相同正文':'Repeated text');
  row(c.partial,'只選了部分文件，請留意接續頁','Partial sections. Check for continuations');
  row(c.context,'另附前後文','Added context');
  row(c.unchecked,'未選取的搜尋結果','Unselected matches');
  row(c.blocked,'已剔除，前後文有缺頁','Excluded matches leave gaps in context',zh?'前後文有缺頁':'Gaps in context');
  row(c.outside,'範圍外沒有可用正文，搜尋可能遺漏','Outside selection without usable text. Search can miss these',
    zh?'另有 '+pages(c.outside).size+' 頁沒有可搜尋正文':pages(c.outside).size+' other pages without searchable text');
  row(c.skipped,'已交過，文字已略去','Previously sent text omitted');
  row(c.more,'其他分冊的文字','Text in other parts');
  if(archive)row(c.imageExtra,'另存圖片也包括這些本份文字以外的頁面','Separate images also include these pages outside this text',zh?'另存圖片範圍較大':'Image scope is wider');
  const summary=$('docchecklist').querySelector('summary');
  summary.textContent=zh?'交付前覆核':'Before sharing';
  if(part!=='all')summary.textContent+=zh?' · 本份 '+c.count+' 頁 · '+c.tokens.toLocaleString('en-US')+' tokens':
    ' · '+c.count+' pages · '+c.tokens.toLocaleString('en-US')+' tokens';
  $('docflags').textContent=notices.join(' · ');
}
