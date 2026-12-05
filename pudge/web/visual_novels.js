'use strict';

(() => {
  const $ = id => document.getElementById(id);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  let activeWindow = null, selecting = false, pollTimer = null, pollGeneration = 0, renderRequestId = 0;
  let lastLineId = 0, lastCurrentKey = '', transcriptRows = [];
  const regionPresets={lower62:[0,0.38,1,0.62],lower50:[0,0.5,1,0.5],lower40:[0,0.6,1,0.4],full:[0,0,1,1]};
  // Parsed lines by their text (the same line committed after being current is not parsed or
  // drawn again); the oldest go once there are many.
  const parsed = new Map();
  const PARSED_LIMIT = 300;
  // Asked often: text that keeps growing (Umineko adds sentence after sentence) shows soon after
  // it appears. The state call is cheap.
  const POLL_MS = 300;
  // OCR read the same line slightly differently (a stray mark or two): not a new line.
  const compactText=value=>String(value||'').replace(/[\s、。，．,.!！?？…‥「」『』（）()〜~ー－-]/g,'');
  function sameLine(a,b){
    const x=compactText(a),y=compactText(b);
    if(x===y)return true;
    if(Math.abs(x.length-y.length)>2||x.startsWith(y)||y.startsWith(x))return false;
    let differ=0;
    for(let i=0;i<Math.min(x.length,y.length);i+=1)if(x[i]!==y[i]&&++differ>2)return false;
    return true;
  }
  let transcriptSignature = '', pendingCurrent = '', pendingSeen = 0;
  // A dialogue box wraps a sentence over several rows, and OCR returns each row as a line: a
  // word broken over two rows was split as two halves and never recognised. Rows are joined
  // (a space only between two Latin letters or digits).
  function joinRows(text){
    const rows=String(text||'').split(/\r?\n/).map(row=>row.trim()).filter(Boolean);
    let out='';
    for(const row of rows){
      const latin=/[A-Za-z0-9]$/.test(out)&&/^[A-Za-z0-9]/.test(row);
      out+=(out&&latin?' ':'')+row;
    }
    return out;
  }
  window.PudgeVisualNovelText={joinRows};

  function shell() {
    const root = $('visualNovelsContent');
    if (!root) return null;
    // Built once (it holds the running capture's state); its labels carry data-i18n, so a
    // language switch relabels them in place (applyStaticLanguage, and relabel() on load).
    const label = key => `<span data-i18n="${key}">${esc(PudgeI18n.t(key))}</span>`;
    const option = (value, key) => `<option value="${value}" data-i18n="${key}">${esc(PudgeI18n.t(key))}</option>`;
    if (!root.firstChild) root.innerHTML = `<div class="vn-shell"><div class="vn-head"><label>${label('vn.gameTitle')}<input id="vnGameTitle" type="text" placeholder="${esc(PudgeI18n.t('vn.visualNovel'))}" data-i18n-placeholder="vn.visualNovel"></label><label>${label('vn.dialogueArea')}<select id="vnRegion">${option('lower62','vn.lower62')}${option('lower50','vn.lower50')}${option('lower40','vn.lower40')}${option('full','vn.fullWindow')}</select></label><button id="vnStart" class="primary" data-i18n="vn.chooseGameWindow">${esc(PudgeI18n.t('vn.chooseGameWindow'))}</button><button id="vnStop" hidden data-i18n="vn.stop">${esc(PudgeI18n.t('vn.stop'))}</button></div><div id="vnStatus" class="vn-status"></div><div id="vnGrid" class="vn-grid" hidden><section class="vn-live"><h3 data-i18n="vn.currentLine">${esc(PudgeI18n.t('vn.currentLine'))}</h3><div class="pudge-text-actions"><button id="vnTranslateAll" type="button" data-pudge-translate-all="#vnCurrent" data-i18n="reading.translate">${esc(PudgeI18n.t('reading.translate'))}</button><button id="vnGrammarAll" type="button" data-pudge-grammar-all="#vnCurrent" data-i18n="reading.explainGrammar">${esc(PudgeI18n.t('reading.explainGrammar'))}</button></div><div id="vnSpeaker" class="vn-speaker"></div><div id="vnCurrent" class="vn-current" data-pudge-study-hover data-pudge-translate-root></div></section><section class="vn-transcript"><h3 data-i18n="vn.transcript">${esc(PudgeI18n.t('vn.transcript'))}</h3><div id="vnTranscript" class="vn-transcript-list"></div></section></div></div>`;
    else relabel(root);
    return root;
  }

  function relabel(root) {
    for (const node of root.querySelectorAll('[data-i18n]')) node.textContent = PudgeI18n.t(node.dataset.i18n);
    for (const node of root.querySelectorAll('[data-i18n-placeholder]')) node.setAttribute('placeholder', PudgeI18n.t(node.dataset.i18nPlaceholder));
  }

  function studyContextOptions(text,lineId){
    const index=transcriptRows.findIndex(row=>Number(row.id)===Number(lineId));
    if(index<0)return {backend:'jiten'};
    const previous=joinRows(transcriptRows[index-1]?.text),next=joinRows(transcriptRows[index+1]?.text);
    const contextText=[previous,joinRows(text),next].filter(Boolean).join('\n');
    return {backend:'jiten',contextText,contextOffset:previous?previous.length+1:0};
  }

  async function renderCurrent(text,lineId,sessionGeneration=pollGeneration,frameId=0) {
    const root=$('vnCurrent'); if(!root)return;
    const requestId=++renderRequestId;
    if(sessionGeneration!==pollGeneration)return;
    text=joinRows(text);
    if(!text){root.textContent='';delete root.dataset.vnShown;return;}
    // The same text already drawn with its words: left as it is (redrawing it every poll closed
    // the word card under the pointer and made the line flicker).
    if(root.dataset.vnShown===text&&parsed.has(text))return;
    // A word card made from this line gets the game frame it was read from as its picture.
    const options={...studyContextOptions(text,lineId),mediaContext:{kind:'vn',frame_id:Number(frameId||0)}};
    if(parsed.has(text)){
      if(requestId===renderRequestId&&sessionGeneration===pollGeneration){
        root.innerHTML=window.PudgeReadingTools?.study?.renderParsedText(parsed.get(text),options)||esc(text);
        root.dataset.vnShown=text;
      }
      return;
    }
    const before=root.dataset.vnShown||'';
    if(before&&text.startsWith(before)&&root.querySelector('[data-pudge-study-token]')){
      // The line grew (the game typed more): the words already drawn stay, the new part shows
      // at once, and the whole line gets its words when the parse returns.
      root.querySelector('.vn-pending-tail')?.remove();
      const tail=document.createElement('span');
      tail.className='vn-pending-tail';
      tail.textContent=text.slice(before.length);
      root.lastElementChild?root.lastElementChild.appendChild(tail):root.appendChild(tail);
    }else{
      root.textContent=text;
      delete root.dataset.vnShown;
    }
    try{
      const payload=await pywebview.api.visual_novel_parse(text);
      if(sessionGeneration!==pollGeneration||requestId!==renderRequestId)return;
      parsed.set(text,payload);
      while(parsed.size>PARSED_LIMIT)parsed.delete(parsed.keys().next().value);
      const currentKey=`current:${lastCurrentKey}`;
      const stillCurrent=Number(lastLineId)===Number(lineId)||String(lineId)===currentKey;
      if(stillCurrent){
        root.innerHTML=window.PudgeReadingTools?.study?.renderParsedText(payload,options)||esc(text);
        root.dataset.vnShown=text;
      }
    }catch(error){console.debug?.('VN parse',error);}
  }

  async function applyRegionPreset(key){
    const region=regionPresets[String(key||'lower62')]||regionPresets.lower62;
    await pywebview.api.visual_novel_set_dialogue_region(...region);
  }

  function schedulePoll(generation) {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer=setTimeout(()=>{
      pollTimer=null;
      void update(generation).catch(error=>{
        const status=$('vnStatus');
        if(status){status.textContent=PudgeI18n.message(String(error?.message||error));status.classList.add('error');}
      });
    },POLL_MS);
  }

  function renderStatus(state){
    const status=$('vnStatus');if(!status)return;
    const errored=state.status==='error';
    const code=String(state.error_code||'');
    status.classList.toggle('error',errored);
    if(errored){
      const permission=code==='permission_required';
      const windowGone=code==='window_unavailable';
      const picker=state.capture_selection==='system_picker';
      const detail=permission?(picker?(PudgeI18n.t('vn.theWindowWasSelectedBut')):(PudgeI18n.t('vn.macosDeclinedCaptureOfThe'))):(state.detail?PudgeI18n.message(String(state.detail)):PudgeI18n.t('vn.captureFailed'));
      status.innerHTML=`${esc(detail)}${permission?` <button id="vnPermission">${PudgeI18n.t('vn.openScreenRecordingSettings')}</button>`:''}${permission||windowGone||code==='capture_timeout'?` <button id="vnPickAgain">${PudgeI18n.t('vn.chooseWindowWithMacos')}</button>`:''}`;
      return;
    }
    if(state.running){
      const captures=Number(state.capture_count||0),ocrCount=Number(state.ocr_count||0),emptyCount=Number(state.empty_ocr_count||0);
      const width=Number(state.last_frame_width||0),height=Number(state.last_frame_height||0),contrast=Number(state.last_frame_contrast||0);
      if(captures>0 && !state.current_text && !(state.transcript||[]).length){
        const frame=width&&height?`${width}×${height}`:'';
        const blankish=contrast>0&&contrast<1.5;
        const attempts=emptyCount?` ${PudgeI18n.tn('vn.emptyAttempts',emptyCount)}`:'';
        status.textContent=`${PudgeI18n.t('vn.noTextYet',{frame:frame?` (${frame})`:'',attempts})} ${PudgeI18n.t(blankish?'vn.frameBlank':'vn.retryingStaticFrame')} `;
      }else{
        status.textContent=PudgeI18n.t('vn.readingThroughScreencapturekitFramesOcr',{captures:captures,ocrCount:ocrCount});
      }
    }else{
      // Idle: how to start, with the configured Screen text shortcut (the picker explains itself).
      const settings=(typeof ui!=='undefined'?ui:window.ui)?.state?.settings||{};
      const shortcut=String(settings.shortcut_screen_text??'Meta+Alt+Shift+v').trim();
      if(shortcut){
        const keys=typeof shortcutDisplay==='function'?shortcutDisplay(shortcut):esc(shortcut);
        status.innerHTML=esc(PudgeI18n.t('vn.idleShortcutHint',{shortcut:'\u0000'})).replace('\u0000',`<span class="vn-shortcut">${keys}</span>`);
      }else{
        status.textContent=PudgeI18n.t('vn.idleNoShortcut');
      }
    }
  }

  async function update(generation=pollGeneration) {
    if(generation!==pollGeneration)return;
    const state=await pywebview.api.visual_novel_state();
    if(generation!==pollGeneration)return;
    activeWindow=state.window_id?{id:Number(state.window_id),title:state.window_title||'Visual Novel'}:activeWindow;
    $('vnStart').hidden=!!state.running; $('vnStop').hidden=!state.running;
    // A capture started by the Screen text shortcut names the game after its window.
    const titleInput=$('vnGameTitle');
    if(state.running&&titleInput&&state.window_title&&document.activeElement!==titleInput)titleInput.value=String(state.window_title);
    renderStatus(state);
    if($('vnSpeaker'))$('vnSpeaker').textContent=String(state.speaker_text||'');
    // Translate / Explain grammar of the whole line (grammar needs the LLM).
    const hasText=Boolean($('vnCurrent')?.textContent?.trim());
    if($('vnTranslateAll'))$('vnTranslateAll').disabled=!hasText;
    if($('vnGrammarAll')){$('vnGrammarAll').hidden=!window.PudgeReadingTools?.llmAvailable?.();$('vnGrammarAll').disabled=!hasText;}

    const rows=state.transcript||[];
    transcriptRows=rows;
    // Current line / Transcript only once a capture runs (and while this session has text).
    $('vnGrid').hidden=!(state.running||rows.length||state.current_text);
    const newest=rows.at(-1);
    // The line the pointer is on (or its word card) is never replaced under it: the update waits.
    const reading=Boolean($('vnCurrent')?.matches?.(':hover')||document.querySelector('.pudge-study-card.open'));
    const activeId=newest&&Number(newest.id)!==lastLineId&&!reading?Number(newest.id):lastLineId;
    // The transcript is redrawn only when it changed (every half second it was rebuilt).
    const signature=`${activeId}|${rows.map(row=>`${Number(row.id)}:${String(row.text)}`).join('|')}`;
    if(signature!==transcriptSignature){
      transcriptSignature=signature;
      $('vnTranscript').innerHTML=rows.slice().reverse().map(row=>`<button class="vn-line ${Number(row.id)===activeId?'active':''}" data-vn-line="${Number(row.id)}">${esc(row.text)}</button>`).join('');
    }

    if(reading){
      // Nothing changes while the person reads this line.
    } else if(newest&&Number(newest.id)!==lastLineId){
      lastLineId=Number(newest.id);
      lastCurrentKey='';pendingCurrent='';
      void renderCurrent(newest.text,lastLineId,generation,newest.frame_id);
    } else if(state.current_text) {
      const key=`${Number(state.generation||0)}:${Number(state.current_text_id||0)}:${String(state.current_text)}`;
      // A line still being typed (or read slightly differently by each OCR pass) is shown once it
      // has held for two polls, not redrawn at every step.
      const text=joinRows(state.current_text);
      if(text!==pendingCurrent){pendingCurrent=text;pendingSeen=1;}
      else pendingSeen+=1;
      const shown=$('vnCurrent')?.dataset?.vnShown||'';
      // New or grown text shows at once; a re-read of the same line that differs by a mark or
      // two (OCR noise) waits until it holds.
      const settled=!shown||!sameLine(text,shown)||pendingSeen>=2;
      if(key!==lastCurrentKey&&text!==shown&&!(shown&&compactText(text)===compactText(shown))&&settled){
        lastCurrentKey=key;
        void renderCurrent(state.current_text,`current:${key}`,generation,state.current_frame_id);
      }
    } else if(!newest && lastCurrentKey) {
      lastCurrentKey='';
      void renderCurrent('', 'current:empty',generation);
    }
    if(state.running)schedulePoll(generation);
  }

  async function start(){
    if(selecting)return;
    selecting=true;
    const button=$('vnStart');if(button)button.disabled=true;
    pollGeneration+=1;renderRequestId+=1;
    const generation=pollGeneration;
    if(pollTimer)clearTimeout(pollTimer);pollTimer=null;
    try{
      await applyRegionPreset($('vnRegion')?.value||'lower62');
      const gameTitle=String($('vnGameTitle')?.value||'').trim();
      const state=await pywebview.api.visual_novel_start(0,gameTitle,'',true);
      if(generation!==pollGeneration)return;
      if(!state.selection_cancelled){
        activeWindow={id:Number(state.window_id||0),title:String(state.window_title||'Visual Novel')};
        if($('vnGameTitle'))$('vnGameTitle').value=activeWindow.title;
        lastLineId=0;lastCurrentKey='';parsed.clear();
      }
      await update(generation);
    }finally{selecting=false;if(button)button.disabled=false;}
  }

  async function stop(){
    pollGeneration+=1;renderRequestId+=1;
    if(pollTimer)clearTimeout(pollTimer);pollTimer=null;
    await pywebview.api.visual_novel_stop();
    await update(pollGeneration);
  }

  document.addEventListener('change',event=>{if(event.target.id==='vnRegion')void applyRegionPreset(event.target.value).catch(error=>window.toast?.(String(error?.message||error)));});
  document.addEventListener('click',event=>{void (async()=>{if(event.target.id==='vnStart'||event.target.id==='vnPickAgain')await start();else if(event.target.id==='vnStop')await stop();else if(event.target.id==='vnPermission')await pywebview.api.open_screen_recording_settings();else{const line=event.target.closest?.('[data-vn-line]');if(line){const state=await pywebview.api.visual_novel_state();transcriptRows=state.transcript||[];const row=transcriptRows.find(item=>Number(item.id)===Number(line.dataset.vnLine));if(row){lastLineId=Number(row.id);lastCurrentKey='';void renderCurrent(row.text,lastLineId,pollGeneration,row.frame_id);}}}})().catch(error=>window.toast?.(String(error?.message||error)));});
  async function load(){
    shell();
    // Opened before the bridge exists: wait for it; a bridge without the call is shown as an error.
    if(!window.pywebview?.api?.visual_novel_state&&!window.pywebview?.api?.get_state)await window.pudgeWhenBridgeReady?.();
    if(!window.pywebview?.api?.visual_novel_state)throw new Error('visual_novel_state is not available');
    pollGeneration+=1;renderRequestId+=1;await update(pollGeneration);
  }
  // The backend started or stopped a capture (the Screen text shortcut).
  async function refresh(){if(!$('visualNovelsContent')||!window.pywebview?.api?.visual_novel_state)return;await load();}
  window.PudgeVisualNovels={load,refresh,stop};
})();
