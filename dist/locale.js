// Interface language is independent of OCR languages and document contents.
const preference='folio.interfaceLanguage';
export let zh=true;
try{zh=localStorage.getItem(preference)!=='en'}catch{}

// Use only for literal strings owned by Folio. Insert case data separately.
const labels=new Map(Object.entries({
  'Folio · Bundle converter':'Folio · 案件文件冊',
  'Workspace':'工作區','Converter':'處理文件冊','Session history':'處理紀錄',
  'Conversion guide':'使用指南','Personal workspace':'個人工作區','Private session':'只在本機處理',
  'Local processing':'本機處理','Document workspace':'文件工作區','Bundle converter':'案件文件冊',
  'Turn multilingual case bundles into structured, AI-ready Markdown.':'將文件冊轉成可搜尋的 PDF，或選出相關頁面交給 AI 閱讀。',
  'Source document':'原卷','Import a PDF to start your conversion.':'選擇原本的 PDF。Folio 會另存新檔，保留原件。',
  'Drop your PDF here':'將 PDF 拖到這裏','or browse a file from your device':'或從電腦選擇檔案',
  'Choose PDF':'選擇 PDF','Text':'文字','Scans':'掃描文件','Charts':'圖表','Photos':'照片',
  'Choose documents':'選取文件交給 AI','Search a saved handover, select pages or get P1 images.':'已有謄本或交接包？可直接閱卷、複製引註、整理爭議及比較版本。',
  'Before sharing':'交付前覆核','Preview text before download':'預覽今次下載的文字','Close preview':'關閉預覽',
  'Open AI transcript or ZIP':'開啟謄本或交接包','Opening locally…':'正在開啟…',
  'Try a sample bundle':'先試用範例','Explore a mixed-language case file.':'用中英文範例熟習操作。','Load sample':'開啟範例',
  'Conversion settings':'處理選項','Processing quality':'辨認方式',
  'Basic Offline Mode (No GPU Required)':'只用瀏覽器（基本功能）',
  'Runs in your browser. Double-click start_folio_gpu.bat for High Accuracy AI.':'如需製作可搜尋的 PDF 或 AI 交接包，請在電腦上開啟 start_folio_gpu.bat。',
  'Extraction mode':'如何讀取文字','Smart extraction':'自動判斷（建議）','Full-page OCR':'每頁重新辨認','Embedded text only':'只讀取 PDF 現有文字',
  'Use embedded text and OCR for scans.':'有文字就直接讀取，掃描頁才辨認。','Read the rendered image of every page.':'逐頁看圖辨認，需時較長。',
  'Read only the existing PDF text layer.':'跳過圖像辨認，掃描頁可能沒有文字。',
  'OCR languages':'文件語文','Select all languages in your scans.':'選擇掃描頁用到的語文，可選多項。',
  'Searchable PDF':'另存可搜尋的 PDF','Lossless OCR text layer (.pdf)':'保留原頁外觀，可用 Ctrl+F 搜尋文字。',
  'Save finished files to':'完成後儲存到','Folio default folder':'Folio 預設資料夾',
  'Choose folder…':'選擇資料夾','Reset':'還原預設','Opening picker…':'正在開啟…',
  'Only finished PDF, Markdown & split files go here — progress checkpoints stay hidden inside Folio.':'完成的檔案存放在這裏，進度會另行保存。',
  'Visual references':'一併儲存頁面圖片','Include page images in ZIP':'下載壓縮檔時附上圖片。',
  'Large bundle & Gemini tools':'進階選項｜指定頁數、抽頁或分拆',
  'Specific pages (optional)':'指定 PDF 頁碼（可留空）','Leave blank for all, or e.g. 22, 30, 83-106':'留空處理全卷，例如 22, 30, 83-106',
  'File path on this PC (for large bundles)':'大型文件可直接貼上 PDF 的完整位置',
  'e.g. C:\\PaddleOCR\\test.pdf':'例如 D:\\案件\\文件冊.pdf','Convert from PC path':'處理這份 PDF',
  'Extract pages (.pdf for Gemini)':'抽出指定原頁','Split PDF by bookmarks':'按書籤分拆 PDF',
  'Output format':'另存檔案','Markdown':'文字稿','Files stay on your device throughout conversion.':'文件只在這部電腦處理。Folio 不會自動傳送給 AI。',
  'Reopen conversions from this tab. Closing or refreshing the tab clears this list.':'本機保存的工作可以繼續處理。只用瀏覽器處理的紀錄會在關閉或重新整理分頁後清除。',
  'Technical details':'技術資料','Close dialog':'關閉','Close document picker':'關閉文件選擇視窗',
  'Download index':'下載文件索引','Documents & pages':'按文件或頁碼選取','Search text':'搜尋全卷',
  'Filter documents':'篩選文件','Filter titles, groups or IDs':'按標題、書籤或代號篩選','Category':'文件類別',
  'All categories':'全部類別','Select shown':'選取畫面上的全部文件','Clear selection':'清除選取','Document list':'文件清單',
  'Add document IDs or original PDF pages':'亦可直接輸入文件代號或原 PDF 頁碼',
  'e.g. D003, D012, 22, 83-90':'例如 D003、第 3 至 5 頁、8',
  'Phrase or Folio Search request':'輸入字詞、日期、金額，或貼上 AI 列出的搜尋要求',
  'e.g. "retention" OR "保留金"':'例如 保留金 或 retention',
  'Pages either side, within section':'同一文件內，前後各多取幾頁',
  'Include unverified recovery readings':'同時查找未核實的補讀文字',
  'Searches all sections. A title match selects the start page. Pasted options can set context or turn readings off. Check nearby pages if the section boundary is uncertain.':'搜尋多個字詞時，在「或」字兩旁留空格。若只有標題吻合，會選取該段首頁。分段可能有誤，請留意前後頁。',
  'Handover':'交給 AI 的內容','Conversation':'AI 對話','New chat':'新對話',
  'Include previously sent text':'再次包括已交給 AI 的頁面',
  'Tokens per part':'每份字量上限（tokens）','No limit':'不設上限',
  'Leave blank for one file. Enter 10000 for smaller parts.':'留空可合成一份。想分批交給 AI，可填 10000。',
  'Review page ranges':'核對選取及略過的頁碼','Part to download':'選擇下載哪一份',
  'Download selected .md':'下載所選文字稿','Mark as sent':'記為已交給 AI','Download P1 images':'下載須核對的原圖',
  'High Accuracy AI':'仔細辨認','Balanced':'自動兼顧速度及準確度','Fast Draft':'快速辨認','Basic Offline':'瀏覽器辨認',
  'English':'英文','Chinese (Traditional)':'繁體中文','Chinese (Simplified)':'簡體中文','Arabic':'阿拉伯文',
  'French':'法文','German':'德文','Hindi':'印地文','Italian':'意大利文','Japanese':'日文','Korean':'韓文',
  'Portuguese':'葡萄牙文','Russian':'俄文','Spanish':'西班牙文',
  'Output folder updated.':'已更改儲存位置。','Reset to Folio default folder.':'已還原預設資料夾。',
  'Open working draft':'開啟工作草稿','Convert again':'重新處理','Convert to Markdown':'開始處理','Choose another PDF':'改選其他 PDF',
  'Checking the PDF version…':'正在比對原卷版本…','PDF version matched. Working draft opened.':'已核對原卷版本並開啟草稿。',
  'Legacy draft opened. No original SHA-256 recorded.':'已開啟舊草稿，欠缺紀錄，未能確定原卷版本。',
  'PDF ready for conversion.':'已開啟 PDF，可以開始處理。','Conversion complete. Review pages or export.':'已完成，可核對原文或下載檔案。',
  'Converting':'處理中','Completed':'已完成','Failed':'未能完成','Paused':'已暫停','Done':'完成',
  'IN PROGRESS':'處理中','FAILED':'未能完成','PAUSED':'已暫停','COMPLETED':'已完成',
  'Unlock PDF':'開啟受密碼保護的 PDF','Password':'密碼','Unlock':'開啟',
  'That password did not unlock this PDF.':'密碼不符，請再試一次。','This document requires a password.':'請輸入這份 PDF 的密碼。',
  'Checking page type':'檢查頁面','Reading page':'正在讀取頁面','Pause requested…':'正在暫停…',
  'Pausing & saving…':'正在儲存進度…','Stopping current page immediately and saving all completed pages…':'正在暫停，已完成的頁面會自動儲存。',
  'Local GPU conversion complete.':'文件冊已處理完畢。','Opened output folder in File Explorer.':'已開啟儲存檔案的資料夾。',
  'Extracting lossless PDF pages…':'正在從原卷抽頁…','Splitting original PDF losslessly by bookmarks…':'正在按書籤分拆原卷…',
  'AI handover from this draft':'用這份草稿製作 AI 交接包','Draft ZIP':'下載草稿壓縮檔',
  'Review priority':'按待核事項篩選','Next flagged page':'下一頁待核事項',
  'No pending pages in this group. Choose another review group.':'這類頁面已全部核對，可選其他類別。',
  'Reviewed ✓':'已核對 ✓','Mark as reviewed':'標記為已核對',
  'Compare OCR readings · unverified, separate from transcript':'對照其他辨認結果（未核實，與正文分開）',
  'Click to zoom':'按一下放大或縮小','Rotate original':'旋轉原頁','Rotate comparison':'旋轉對照頁','Close comparison':'關閉對照頁',
  'Automatic assessment unavailable. Compare the readings with the original.':'未能自動比對，請對照原圖。',
  'Rebuilding Searchable .pdf from OCR checkpoints…':'正在用已辨認的文字更新可搜尋 PDF…',
  'Preparing review images and transcript on this PC…':'正在整理謄本及核對用的原圖…',
  'Rechecking rows, aligned columns, amounts and blurred text on this PC. Large bundles may take several minutes…':'正在補讀表格、金額及模糊文字。大型文件冊可能需時數分鐘。',
  'Start with 02 Transcript.md. Any automatic changes are in 09 Corrections.jsonl. See 07 for differences and 04 for raw readings.':'已製成交接包。選讀部分文件可先看 10 索引，全卷謄本見 02。修訂紀錄見 09，補讀資料見 04 及 07。',
  'Exported Markdown without page images.':'已下載文字稿，沒有附圖。'
}));

export function t(label){
  return zh ? labels.get(label)??label : label;
}

// Only for page fields. Never normalize names, filesystem paths or OCR data.
export function pageSpec(input){
  return input.normalize('NFKC').split(/[,、]/).map(item=>{
    const part=item.trim();
    const match=/^(?:第\s*)?(\d{1,8})\s*頁?(?:\s*[-–—至到]\s*(?:第\s*)?(\d{1,8})\s*頁?)?$/.exec(part);
    if(!match)return part;
    if(!/[第頁至到—]/.test(part))return part;
    return match[1]+(match[2]?'-'+match[2]:'');
  }).join(',');
}

// Keep the original diagnostics available without making people interpret them.
export function problem(raw){
  if(!zh||!raw)return raw;
  if(/[\u3400-\u9fff]/.test(raw)&&!/[a-z]{4,}/i.test(raw))return raw;
  for(const [pattern,message] of [
    [/Restart Folio to use the updated document picker/i,'請先關閉舊版 Folio，再雙擊 start_folio_gpu.bat，重新整理網頁後開啟文件冊。'],
    [/Choose one PDF/,'請每次只選一份 PDF。'],
    [/sample could not/,'未能開啟範例，請改選電腦上的 PDF。'],
    [/unlock cancelled/,'已取消開啟這份 PDF。'],
    [/Could not open this PDF|Invalid PDF structure/,'未能開啟這份 PDF。請先確認原檔可以正常開啟。'],
    [/Enter both Local PDF/,'請填寫 PDF 的完整位置及要抽出的頁碼。'],
    [/Enter a local PDF|pdf path|file not found/i,'請檢查 PDF 的完整位置和檔名。'],
    [/Check the ID or page range|Unknown document ID|ascending PDF pages/,'請核對文件代號和原 PDF 頁碼。頁碼由 1 開始，範圍由小至大。'],
    [/Enter page numbers|page range|page spec/i,'請輸入要抽出的原 PDF 頁碼，例如 3, 8-12。'],
    [/no .*bookmarks|bookmark split/i,'未能分拆文件。請檢查原 PDF 是否有書籤。'],
    [/folder|directory|Permission denied/i,'未能使用這個資料夾。請檢查儲存權限，或另選資料夾。'],
    [/PDF version|generated for this PDF|Page count differs|bundle label differs|fingerprint|different transcript|source manifest|review log differs/i,'文件版本或頁碼不符。請選擇配對的原卷及草稿，或重新開啟同一版本的交接包。'],
    [/working draft|incomplete draft/i,'請選擇這份 PDF 的完整工作草稿（Folio.md）。'],
    [/over 128 MiB/i,'圖片太多，請分幾次選取較少頁面。'],
    [/no saved P1/i,'所選頁面沒有儲存原圖，請查閱原卷。'],
    [/choose a ZIP up to/i,'交接包超過 4 GB，請從原有處理紀錄開啟。'],
    [/checksum|^Changed |invalid image|corrupt|inconsistent merged|restored text|image.*mismatch/i,'檔案內容與紀錄不符或已損壞。請重新開啟原來的交接包。'],
    [/transcript|handover|archive|\\.zip|ZIP entry|candidate page|compact|review log/i,'請選擇完整的 AI 謄本或原來的 AI 交接包，不能用節錄或工作草稿。'],
    [/search|phrase|quotation|Folio Search|candidate setting|context pages/i,'請輸入搜尋字詞，例如「保留金 或 retention」。前後頁數請填 0 至 10。'],
    [/token limit|positive whole/,'每份字量上限請填正整數，留空即不設上限。'],
    [/review changed/i,'這頁的草稿已有改動，已保留你現有的文字。'],
    [/Conversion stopped at PDF page (\d+)/,'處理中斷。請試用另一種辨認方式或分開幾次處理。'],
    [/failed to fetch|connection|local companion|network|load failed/i,'未能連接 Folio。請在電腦上重新開啟 start_folio_gpu.bat，再試一次。'],
    [/Extract failed/i,'未能抽頁，請檢查原 PDF 及頁碼。'],
    [/reprocess|rebuild/i,'未能更新，請保留現有草稿再試一次。'],
    [/rejected|start failed/i,'未能開始處理。請檢查原卷和儲存位置。'],
  ])if(pattern.test(raw))return message;
  return '未能完成這個步驟。請查看技術資料，或重新選擇檔案。';
}

export function methodName(method){
  if(!zh)return method;
  if(/embedded text \+ ocr/i.test(method))return '原有文字加圖像辨認';
  if(/ocr empty/i.test(method))return '未能從圖片辨認，沿用原有文字';
  if(/embedded text|PDF text layer|native_pymupdf/i.test(method))return '原 PDF 文字';
  if(/vlm|paddleocr-vl/i.test(method))return '仔細辨認';
  if(/fast/i.test(method))return '快速辨認';
  if(/error/i.test(method))return '未能辨認';
  return '從圖片辨認';
}

export function reviewNote(note){
  if(!zh||!note)return note;
  return note.replace(/^OCR transcription requires review( · engine confidence \d+%)?\./,'請對照原頁核對文字。')
    .replace('OCR found no readable text. Check the source image.','未能辨認文字，請查看原圖。')
    .replace('Check amounts against the original. The PDF text layer contains values missing from OCR, including ',
      '原 PDF 有以下數字未能從圖片辨認，請核對金額，例如 ')
    .replace('No text extracted. Inspect the original page and add a transcription or description.','本頁沒有可讀文字，請查看原頁，按需要補寫文字或描述。')
    .replace('Unusual font encoding detected. Check the text against the source.','字形可能有誤，請對照原頁。');
}

// Capture the empty shell once, before opening files. Never walk a rendered
// case, OCR text, user input, file path, or server-supplied bookmark title.
export function initLanguage(refresh){
  const button=document.getElementById('uiLanguage'),bindings=[];
  const walker=document.createTreeWalker(document.documentElement,NodeFilter.SHOW_TEXT);
  while(walker.nextNode()){
    const node=walker.currentNode,original=node.data,key=original.trim();
    if(labels.has(key))bindings.push(()=>{node.data=original.replace(key,t(key))});
  }
  for(const el of document.querySelectorAll('[placeholder],[aria-label]')){
    for(const attr of ['placeholder','aria-label']){
      const key=el.getAttribute(attr);
      if(labels.has(key))bindings.push(()=>el.setAttribute(attr,t(key)));
    }
  }
  function apply(){
    document.documentElement.lang=zh?'zh-HK':'en';
    for(const write of bindings)write();
    button.lang=zh?'en':'zh-HK';
    button.setAttribute('aria-label',zh?'Switch interface to English':'轉用繁體中文介面');
    button.querySelector('span').textContent=zh?'English':'繁體中文';
  }
  button.onclick=()=>{
    zh=!zh;
    try{localStorage.setItem(preference,zh?'zh-HK':'en')}catch{}
    apply();refresh();
  };
  apply();
}
