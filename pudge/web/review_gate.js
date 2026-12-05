'use strict';

(() => {
  let overlay = null;
  let generation = 0;
  let launch = null;
  let busy = false;
  // Grades already shown as done but not yet confirmed by Jiten. They go one after
  // another in the background (submitChain), so the next card can be graded at once.
  let saving = false;
  let pendingSubmits = 0;
  let retryWaiting = 0;
  let submitChain = Promise.resolve();
  const RETRY_MIN_MS = 1000;
  const RETRY_MAX_MS = 60_000;
  const UNKNOWN_CHECK_MS = 5000;
  // Pudge stops settling an unknown grade after its last check (review_unknown.py: about
  // 14 minutes); the page stops asking a little after that.
  const UNKNOWN_CHECK_FOR_MS = 16 * 60_000;
  let authorizing = false;
  let revealed = false;
  let activeCardKey = '';
  let cardQueue = [];
  let currentStatus = null;
  // Jiten action set of the active review mode (native 4 / binary 2). The
  // server sends it with every gate status; the fallback covers old payloads.
  let gateActions = null;
  let optimisticReviewed = 0;
  let optimisticUndoCount = 0;
  let undoing = false;
  let reviewHistory = [];
  let authorizedCardKeys = new Set();
  let lastGradeStateSignature = '';
  let prefetchTimer = null;
  let unknownCheckTimer = null;
  let unknownCheckSince = 0;
  let warmSyncTimer = null;
  const PREFETCH_INTERVAL_MS = 60_000;
  const WARM_SYNC_INTERVAL_MS = 250;
  const WARM_SYNC_MAX_MS = 15_000;

  const uiRef = () => typeof ui !== 'undefined' ? ui : window.ui;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({
    '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
  }[ch]));

  function uiLog(event, details = {}) {
    try {
      const fn = window.pywebview?.api?.review_gate_ui_event;
      if (typeof fn !== 'function') return;
      void Promise.resolve(fn({event:String(event || ''), ...details})).catch(() => {});
    } catch (_) {}
  }

  function cardKeyOf(card) {
    return card ? `${card.wordId ?? ''}:${card.readingIndex ?? ''}` : '';
  }

  function ensureUi() {
    if (overlay?.isConnected) return overlay;
    overlay = document.createElement('div');
    overlay.id = 'pudgeReviewGate';
    overlay.className = 'pudge-review-gate';
    overlay.setAttribute('role', 'dialog');
    overlay.setAttribute('aria-modal', 'true');
    overlay.innerHTML = '<div class="pudge-review-gate-card"></div>';
    document.body.appendChild(overlay);
    overlay.addEventListener('click', event => {
      // The card's picture opens large (a trackpad pinch on it too: cover_preview.js).
      const image = event.target.closest?.('.pudge-review-gate-image img');
      if (image) {
        event.preventDefault();
        window.PudgeCoverPreview?.open?.(image);
        return;
      }
      const jiten = event.target.closest?.('[data-review-gate-jiten]');
      if (jiten) {
        event.preventDefault();
        void window.PudgeJitenWords?.openInJiten?.({wordId:jiten.dataset.wordId, readingIndex:jiten.dataset.readingIndex})
          .catch(error => window.toast?.(error?.message || String(error)));
        return;
      }
      if (event.target === overlay || event.target.closest?.('[data-review-gate-close]')) {
        event.preventDefault();
        event.stopPropagation();
        close();
        return;
      }
      if (event.target.closest?.('[data-review-gate-continue]') && currentStatus?.checked && currentStatus?.reason === 'no_due_cards' && currentStatus?.granted) {
        void finishAndLaunch();
        return;
      }
      if (event.target.closest?.('[data-review-gate-show-answer]')) {
        showAnswer();
        return;
      }
      if (event.target.closest?.('[data-review-gate-undo]')) {
        void undoLastReview();
        return;
      }
      const grade = event.target.closest?.('[data-review-gate-grade]');
      if (grade) void submitGrade(String(grade.dataset.reviewGateGrade || ''));
      const retry = event.target.closest?.('[data-review-gate-retry]');
      if (retry) void loadBatch();
    });
    return overlay;
  }

  function close() {
    const onCancel = launch?.onCancel;
    generation += 1;
    clearTimeout(unknownCheckTimer);
    unknownCheckTimer = null;
    unknownCheckSince = 0;
    gateActions = null;
    busy = false;
    saving = false;
    pendingSubmits = 0;
    retryWaiting = 0;
    authorizing = false;
    launch = null;
    revealed = false;
    activeCardKey = '';
    cardQueue = [];
    currentStatus = null;
    optimisticReviewed = 0;
    optimisticUndoCount = 0;
    undoing = false;
    reviewHistory = [];
    authorizedCardKeys.clear();
    lastGradeStateSignature = '';
    overlay?.classList.remove('open', 'pudge-review-gate-busy');
    onCancel?.();
  }

  function closeIfOpen() {
    if (!overlay?.classList.contains('open')) return false;
    close();
    return true;
  }

  function showAnswer() {
    if (!overlay?.classList.contains('open') || revealed || !activeCardKey) return false;
    revealed = true;
    render({}, {replaceCards:false});
    const root = overlay.querySelector('.pudge-review-gate-card');
    const defaultAction = activeGateActions().actions.find(action => action.wire === 'good');
    if (defaultAction) root?.querySelector(`[data-review-gate-grade="${defaultAction.id}"]`)?.focus?.({preventScroll:true});
    uiLog('show_answer', {card:activeCardKey, authorized:authorizedCardKeys.has(activeCardKey), authorizing, saving, queue:cardQueue.length});
    return true;
  }

  // Escape always closes/cancels the review gate. Revealing the answer is a
  // recall action and belongs to Space / the explicit Show answer button.
  function handleEscape() {
    if (!overlay?.classList.contains('open')) return false;
    close();
    return true;
  }

  function handleKeydown(event) {
    if (!overlay?.classList.contains('open')) return false;
    if (event?.isComposing || event?.repeat) return false;
    if (window.PudgeCoverPreview?.isOpen?.()) return false;  // a picture is open over the card
    if (event?.target?.closest?.('input,textarea,select,[contenteditable="true"]')) return false;

    const key = String(event?.key || '');
    const code = String(event?.code || '');
    const undoChord = event?.metaKey && !event?.ctrlKey && !event?.altKey && !event?.shiftKey
      && key.toLowerCase() === 'z';
    if (undoChord && reviewHistory.length && !undoing) {
      event.preventDefault?.();
      event.stopPropagation?.();
      event.stopImmediatePropagation?.();
      void undoLastReview();
      return true;
    }

    if (!activeCardKey) return false;
    if (!revealed) {
      if (event?.metaKey || event?.ctrlKey || event?.altKey || event?.shiftKey) return false;
      if (event?.code !== 'Space' && event?.key !== ' ') return false;
      event.preventDefault?.();
      event.stopPropagation?.();
      event.stopImmediatePropagation?.();
      showAnswer();
      return true;
    }

    // A grade shortcut only selects its button; Space confirms (unchanged).
    const action = globalThis.PudgeReviewActions?.matchAction?.(event, activeGateActions());
    if (action) {
      const button = overlay.querySelector(`[data-review-gate-grade="${action.id}"]`);
      if (!button || button.disabled) return false;
      event.preventDefault?.();
      event.stopPropagation?.();
      event.stopImmediatePropagation?.();
      button.focus?.({preventScroll:true});
      return true;
    }

    if (event?.metaKey || event?.ctrlKey || event?.altKey || event?.shiftKey) return false;
    if (code === 'Space' || key === ' ') {
      const focused = document.activeElement?.closest?.('[data-review-gate-grade]');
      if (!focused || !overlay.contains(focused) || focused.disabled) return false;
      event.preventDefault?.();
      event.stopPropagation?.();
      event.stopImmediatePropagation?.();
      focused.click();
      return true;
    }
    return false;
  }

  function displayedCompleted(status) {
    const required = Math.max(1, Number(status?.required || 1));
    const confirmed = Math.max(0, Number(status?.completed || 0));
    return Math.max(0, Math.min(required, confirmed + Math.max(0, Number(optimisticReviewed || 0)) - Math.max(0, Number(optimisticUndoCount || 0))));
  }

  // Grading goes on while earlier grades are being saved; only once every required card
  // is graded (the episode would open) does the gate wait for the saves to land.
  function savingBlocks() {
    if (!saving) return false;
    const view = currentStatus || {};
    return displayedCompleted(view) >= Math.max(1, Number(view?.required || 1));
  }

  function progressText(status) {
    if (status?.checked && status?.reason === 'no_due_cards') return PudgeI18n.t('gate.cardsChecked');
    const completed = displayedCompleted(status);
    const required = Math.max(1, Number(status?.required || 1));
    return PudgeI18n.t('gate.reviewedOf',{completed:completed,required:required});
  }

  function selectedReading(card) {
    const rows = Array.isArray(card?.readings) ? card.readings : [];
    const wanted = Number(card?.readingIndex ?? -1);
    return rows.find(row => Number(row?.readingIndex ?? -2) === wanted) || rows[0] || null;
  }

  function readingText(card) {
    if (window.PudgeJitenWords) return window.PudgeJitenWords.readingsLine(card);
    const rows = Array.isArray(card?.readings) ? card.readings : [];
    return [...new Set(rows.map(row => String(row?.text || '').trim()).filter(Boolean))].join(' ・ ');
  }

  function confusableReadings(card) {
    return (Array.isArray(card?.confusableReadings) ? card.confusableReadings : [])
      .map(value => String(value || '').trim())
      .filter(Boolean)
      .filter((value, index, values) => values.indexOf(value) === index)
      .slice(0, 5);
  }

  // Other words of the review spelled like this one (節 as せつ and as ふし): named on
  // the front, as jpdb and Jiten do, so it is clear which one is asked.
  function confusableWordsHtml(card, className) {
    const words = (Array.isArray(card?.pudgeConfusables) ? card.pudgeConfusables : [])
      .map(word => ({reading: String(word?.reading || '').trim(), meaning: String(word?.meaning || '').trim()}))
      .filter(word => word.reading || word.meaning)
      .slice(0, 3);
    if (!words.length) return '';
    const items = words.map(word => `<span><b>${esc(word.reading)}</b>${word.reading && word.meaning ? ' — ' : ''}${esc(word.meaning)}</span>`);
    return `<div class="${className}"><small>${PudgeI18n.t('gate.dontConfuseWith')}</small>${items.join('')}</div>`;
  }

  function rubyHtml(value) {
    const text = String(value || '');
    if (!text.includes('[')) return esc(text);
    let out = '';
    let pending = '';
    for (let i = 0; i < text.length; i += 1) {
      if (text[i] !== '[') {
        pending += text[i];
        continue;
      }
      const close = text.indexOf(']', i + 1);
      if (close < 0) {
        pending += text.slice(i);
        break;
      }
      const reading = text.slice(i + 1, close);
      // Jiten bracket-ruby can annotate Arabic/full-width digits too (e.g.
      // 2[に]時[じ]). Treat a trailing digit run as a ruby base so the raw
      // brackets never leak into the rendered answer. Keep digits and kanji as
      // separate alternatives so 第2[に] annotates only 2, not 第2; digits right before
      // kanji share one reading with them (１０万[じゅうまん] is not 10 + 万[じゅうまん]).
      // One kana can be read by its bracket too (the counter カ in 1[いっ]カ[か]月[げつ]): read as
      // itself it shows plain (no "[か]" after it), read otherwise it gets the reading above it.
      const match = pending.match(/([0-9０-９]+[\u3400-\u9fff々〆ヵヶ]+|[0-9０-９]+|[\u3400-\u9fff々〆ヵヶ]+|[ぁ-ゖァ-ヺ])$/u);
      if (!match || !reading) {
        pending += text.slice(i, close + 1);
        i = close;
        continue;
      }
      const base = match[0];
      const prefix = pending.slice(0, pending.length - base.length);
      const plain = /^[ぁ-ゖァ-ヺ]$/u.test(base) && base.replace(/[ァ-ヶ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60)) === reading;
      out += esc(prefix) + (plain ? esc(base) : `<ruby>${esc(base)}<rt>${esc(reading)}</rt></ruby>`);
      pending = '';
      i = close;
    }
    return out + esc(pending);
  }

  function meaningRows(card) {
    const definitions = Array.isArray(card?.definitions) ? card.definitions : [];
    const values = [];
    for (const definition of definitions) {
      for (const meaning of Array.isArray(definition?.meanings) ? definition.meanings : []) {
        const text = String(meaning || '').trim();
        if (text && !values.includes(text)) values.push(text);
        if (values.length >= 8) return values;
      }
    }
    return values;
  }

  function secondsText(raw) {
    const seconds = Number(raw || 0);
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    if (seconds < 60) return PudgeI18n.t('gate.intervalSeconds', {value: Math.round(seconds)});
    if (seconds < 3600) return PudgeI18n.t('gate.intervalMinutes', {value: Math.round(seconds / 60)});
    if (seconds < 86400) return PudgeI18n.t('gate.intervalHours', {value: Math.round(seconds / 3600)});
    return PudgeI18n.t('gate.intervalDays', {value: Math.round(seconds / 86400)});
  }

  function activeGateActions() {
    if (gateActions?.actions?.length) return gateActions;
    const api = globalThis.PudgeReviewActions;
    return api?.actionSet ? api.actionSet('jiten') : {provider:'jiten', mode:'native', actions:[]};
  }

  function actionLabel(action) {
    const api = globalThis.PudgeReviewActions;
    return api?.label ? api.label(action) : String(action?.id || '');
  }

  function gradeLabel(card, action) {
    const preview = card?.intervalPreview || {};
    // Interval previews are keyed by the provider-native (wire) grade.
    const interval = secondsText(preview?.[`${action.wire}Seconds`]);
    return `${esc(actionLabel(action))}${interval ? `<small>${esc(interval)}</small>` : ''}`;
  }

  function gradeButtonsHtml(card) {
    const set = activeGateActions();
    return `<div class="pudge-review-gate-grades" data-count="${set.actions.length}">
        ${set.actions.map(action => `<button class="${esc(action.tone)}" data-review-gate-grade="${esc(action.id)}"${action.shortcut ? ` title="${esc(action.shortcut)}"` : ''}>${gradeLabel(card, action)}</button>`).join('')}
      </div>`;
  }

  function backDetails(card) {
    const meanings = meaningRows(card);
    const primary = selectedReading(card);
    const ruby = String(primary?.rubyText || '').trim();
    const plainReading = readingText(card);
    const frontWord = String(card?.wordTextPlain || card?.wordText || primary?.text || '').trim();
    const rubySource = ruby || String(primary?.text || frontWord);
    const pitch = Array.isArray(card?.pitchAccents) ? card.pitchAccents.filter(Number.isFinite) : [];
    const pitchReading = String(primary?.text || '').trim();
    const pitchHtml = pitch.length && pitchReading
      ? (window.PudgeReadingTools?.study?.inlinePitch?.({reading:pitchReading, pitchAccents:pitch}) || '')
      : '';
    const meta = [
      Number(card?.frequencyRank || 0) > 0 ? `#${Number(card.frequencyRank)}` : '',
      ...(Array.isArray(card?.partsOfSpeech) ? card.partsOfSpeech.slice(0, 4) : []),
      Number(card?.lapses || 0) > 0 ? PudgeI18n.t('gate.lapsesCount', {count: Number(card.lapses)}) : '',
      card?.isLeech ? (PudgeI18n.t('gate.leech')) : '',
    ].filter(Boolean);
    const source = String(card?.sourceDeckName || '').trim();
    const occurrences = (Array.isArray(card?.deckOccurrences) ? card.deckOccurrences : [])
      .slice(0, 3)
      .map(row => {
        const title = String(row?.originalTitle || row?.englishTitle || row?.romajiTitle || '').trim();
        const count = Number(row?.occurrences || 0);
        return title ? `${title}${count > 0 ? ` ×${count}` : ''}` : '';
      })
      .filter(Boolean);
    const example = String(card?.exampleSentence?.text || card?.pudgeContextSentence || '').replaceAll('**', '').trim();
    const contextImage = String(card?.pudgeContextImage || '').trim();

    return `
      <div class="pudge-review-gate-answer-word">${jitenWordHtml(card, rubyHtml(rubySource))}</div>
      ${plainReading ? `<div class="pudge-review-gate-reading">${esc(plainReading)}</div>` : ''}
      ${pitchHtml ? `<div class="pudge-review-gate-pitch">${pitchHtml}</div>` : ''}
      ${confusableWordsHtml(card, 'pudge-review-gate-dont-confuse pudge-review-gate-back-dont-confuse')}
      ${contextImage ? `<div class="pudge-review-gate-image"><img src="${esc(contextImage)}" alt="" loading="lazy"></div>` : ''}
      ${meta.length ? `<div class="pudge-review-gate-meta">${meta.map(value => `<span>${esc(value)}</span>`).join('')}</div>` : ''}
      ${meanings.length ? `<ol class="pudge-review-gate-meanings">${meanings.map(value => `<li>${esc(value)}</li>`).join('')}</ol>` : ''}
      ${example ? `<div class="pudge-review-gate-example"><small>${PudgeI18n.t('gate.example')}</small>${esc(example)}</div>` : ''}
      ${(source || occurrences.length) ? `<div class="pudge-review-gate-source"><small>${PudgeI18n.t('table.source')}</small>${esc(source || occurrences.join(' · '))}</div>` : ''}
      ${gradeButtonsHtml(card)}`;
  }

  function jitenWordHtml(card, markup, className = '') {
    const wordId = Number(card?.wordId), readingIndex = Number(card?.readingIndex);
    if (!Number.isSafeInteger(wordId) || wordId <= 0 || !Number.isSafeInteger(readingIndex) || readingIndex < 0) return markup;
    const label = PudgeI18n.t('gate.openWordOnJiten');
    return `<button type="button" class="pudge-review-gate-word-link ${className}" data-review-gate-jiten data-word-id="${wordId}" data-reading-index="${readingIndex}" title="${esc(label)}" aria-label="${esc(label)}">${markup}</button>`;
  }

  function frontWordHtml(card, showReading) {
    const primaryReading = selectedReading(card);
    const frontWord = String(card?.wordTextPlain || card?.wordText || primaryReading?.text || '').trim();
    if (!showReading) return esc(frontWord);
    const primaryText = String(primaryReading?.text || '').trim();
    const frontRuby = String(primaryReading?.rubyText || '').trim()
      || (primaryText.includes('[') ? primaryText : frontWord);
    return rubyHtml(frontRuby);
  }

  function previousReviewHtml() {
    const entry = reviewHistory[reviewHistory.length - 1];
    if (!entry) return '';
    const card = entry.card || {};
    const word = String(card.wordTextPlain || card.wordText || selectedReading(card)?.text || '').trim();
    const grade = String(entry.grade || '').toLowerCase();
    const action = (entry.actions?.actions || activeGateActions().actions).find(row => row.id === grade);
    const tone = String(action?.tone || grade);
    return `
      <div class="pudge-review-gate-previous">
        <span class="pudge-review-gate-previous-label">${PudgeI18n.t('gate.previous')}</span>
        <strong>${esc(word)}</strong>
        <span class="pudge-review-gate-previous-grade grade-${esc(tone)}">${esc(action ? actionLabel(action) : grade)}</span>
        <button type="button" data-review-gate-undo ${undoing ? 'disabled' : ''}>${PudgeI18n.t('manga.undo')}</button>
      </div>`;
  }

  function render(status, {replaceCards = true} = {}) {
    const root = ensureUi().querySelector('.pudge-review-gate-card');
    if (replaceCards && Array.isArray(status?.cards)) cardQueue = status.cards.map(card => ({...card}));
    if (status?.review_actions?.actions?.length) gateActions = status.review_actions;
    currentStatus = {...(currentStatus || {}), ...(status || {})};
    const view = currentStatus || {};
    scheduleUnknownCheck(view);
    const completed = displayedCompleted(view);
    const required = Math.max(1, Number(view?.required || 1));
    const width = Math.max(0, Math.min(100, completed / required * 100));
    const episode = Number(view?.episode || 0);
    const card = cardQueue[0] || null;
    const cardKey = cardKeyOf(card);
    const cardAuthorized = Boolean(cardKey && authorizedCardKeys.has(cardKey));
    if (cardKey !== activeCardKey) {
      activeCardKey = cardKey;
      revealed = false;
    }
    const unknownCount = Array.isArray(view?.unknown_card_keys) ? view.unknown_card_keys.length : 0;
    let body = '';
    if (card) {
      const frontWord = String(card.wordTextPlain || card.wordText || selectedReading(card)?.text || '').trim();
      const frontMarkup = frontWordHtml(card, revealed);
      const frontConfusable = confusableReadings(card);
      body = `
        <div class="pudge-review-gate-front">
          <div class="pudge-review-gate-word">${jitenWordHtml(card, frontMarkup, 'pudge-review-gate-word-text')}</div>
          ${frontConfusable.length ? `<div class="pudge-review-gate-front-confusable"><small>${PudgeI18n.t('gate.confusableReadings')}</small><span>${esc(frontConfusable.join(' ・ '))}</span></div>` : ''}
          ${confusableWordsHtml(card, 'pudge-review-gate-dont-confuse')}
          <button class="primary pudge-review-gate-show-answer" data-review-gate-show-answer>${PudgeI18n.t('gate.showAnswer')} <kbd>${PudgeI18n.t('gate.spaceKey')}</kbd></button>
        </div>
        <div class="pudge-review-gate-back"${revealed ? '' : ' hidden'}>${backDetails(card)}</div>`;
    } else {
      activeCardKey = '';
      revealed = false;
      if (view?.loading || saving) {
        const loadingText = saving
          ? (PudgeI18n.t('gate.savingPreviousReview'))
          : (PudgeI18n.t('gate.loadingJitenReviewCard'));
        body = `<div class="pudge-review-gate-loading"><span class="spinner"></span>${esc(loadingText)}</div>`;
      } else {
        const message = view?.message ? PudgeI18n.message(String(view.message)) : PudgeI18n.t('gate.noPreviouslyStudiedCardsAre');
        const checkedEmpty = view.checked && view.reason === 'no_due_cards' && view.granted;
        const action = checkedEmpty
          ? `<button class="primary" data-review-gate-continue>${PudgeI18n.t('gate.continueReading')}</button>`
          : `<button data-review-gate-retry>${PudgeI18n.t('media.retry')}</button>`;
        body = `<div class="pudge-review-gate-empty">${esc(message)}</div><div class="pudge-review-gate-actions">${action}</div>`;
      }
    }
    const stateNote = undoing && card
      ? `<span class="pudge-review-gate-saving">${esc(PudgeI18n.t('gate.undoingPreviousReview'))}</span>`
      : (savingBlocks() && card
        ? `<span class="pudge-review-gate-saving">${esc(PudgeI18n.t('gate.savingPrevious'))}</span>`
        : (retryWaiting > 0 && card
        ? `<span class="pudge-review-gate-saving">${esc(PudgeI18n.t('gate.savingLater'))}</span>`
        : (card && !cardAuthorized
          ? `<span class="pudge-review-gate-saving">${esc(authorizing ? (PudgeI18n.t('gate.authorizingCard')) : (PudgeI18n.t('gate.cardAuthorizationPending')))}</span>`
          : '')));
    // WebKit can retain the focus/hover compositor of a button that is removed
    // by innerHTML. Blur it before replacing the card to avoid transient ghosts.
    const focusedBeforeRender = document.activeElement;
    if (focusedBeforeRender && root.contains(focusedBeforeRender)) {
      focusedBeforeRender.blur?.();
    }
    root.innerHTML = `
      <div class="pudge-review-gate-head">
        <div class="pudge-review-gate-head-copy">
          <div class="pudge-review-gate-title">${launch?.content?(PudgeI18n.t('gate.reviewBeforeReading')):(episode ? PudgeI18n.t('gate.reviewBeforeEpisodeNumber',{episode}) : PudgeI18n.t('gate.reviewBeforeEpisodePlain'))}</div>

        </div>
        <button class="pudge-review-gate-close" data-review-gate-close aria-label="${PudgeI18n.t('action.close')}">×</button>
      </div>
      <div class="pudge-review-gate-progress"><span style="width:${width}%"></span></div>
      <div class="pudge-review-gate-status${unknownCount ? ' warning' : ''}">${esc(progressText(view))}${unknownCount ? ` • ${esc(PudgeI18n.tn('gate.ambiguousAttemptsNotCounted',unknownCount))}` : ''}${stateNote}</div>
      ${previousReviewHtml()}
      ${body}`;
    root.classList.toggle('answer-shown', revealed);
    alignAnswerUnderWord(root);
    root.dataset.wordId = card ? String(card.wordId ?? '') : '';
    root.dataset.readingIndex = card ? String(card.readingIndex ?? '') : '';
    if (card) window.PudgeJitenWords?.hydrateReadings?.(card, root, ".pudge-review-gate-back", "pudge-review-gate-reading", () => cardQueue[0]);
    if (card) void window.PudgeJitenWords?.prefetch?.(cardQueue);
    root.querySelectorAll('[data-review-gate-grade]').forEach(button => {
      button.disabled = savingBlocks() || !cardAuthorized;
      if (undoing) button.disabled = true;
    });
    if (cardKey) {
      const reason = undoing ? 'undoing_previous' : (savingBlocks() ? 'saving_previous' : (cardAuthorized ? 'ready' : (authorizing ? 'authorizing' : 'not_authorized')));
      const signature = `${cardKey}|${reason}|${revealed ? 1 : 0}`;
      if (signature !== lastGradeStateSignature) {
        lastGradeStateSignature = signature;
        uiLog('grade_state', {card:cardKey, reason, enabled:reason === 'ready', revealed, queue:cardQueue.length});
      }
    }
  }

  // The revealed word stays in the front slot (the card's full width) while its pitch and
  // reading lines are in the answer below, which scrolls: a classic (always shown) scrollbar
  // narrowed that one and moved their centre left of the word. They take the scrollbar's
  // width back on the left (--pudge-gate-gutter), measured again whenever the answer resizes.
  let answerResizeObserver = null;
  function alignAnswerUnderWord(root) {
    answerResizeObserver?.disconnect();
    answerResizeObserver = null;
    const back = root?.querySelector?.('.pudge-review-gate-back');
    if (!back) return;
    const apply = () => {
      const gutter = Math.max(0, Number(back.offsetWidth || 0) - Number(back.clientWidth || 0));
      back.style?.setProperty?.('--pudge-gate-gutter', `${gutter}px`);
    };
    apply();
    if (typeof ResizeObserver === 'function') {
      answerResizeObserver = new ResizeObserver(apply);
      answerResizeObserver.observe(back);
    }
  }

  async function prefetch(force = false) {
    try {
      if (!window.pywebview?.api?.review_gate_prefetch) return null;
      const snapshot = await window.pywebview.api.review_gate_prefetch(Boolean(force));
      if (snapshot?.reason === 'episode_due_mode') {
        window.__pudgeReviewGateWarmCards = [];
      } else if (Array.isArray(snapshot?.cards) && snapshot.cards.length) {
        window.__pudgeReviewGateWarmCards = snapshot.cards.map(card => ({...card}));
      }
      return snapshot;
    } catch (error) {
      console.debug('review gate prefetch failed', error);
      return null;
    }
  }

  function startPrefetchLoop() {
    if (prefetchTimer) return;
    const deadline = Date.now() + WARM_SYNC_MAX_MS;
    const syncWarm = async () => {
      warmSyncTimer = null;
      const snapshot = await prefetch(false);
      const ready = Array.isArray(snapshot?.cards) && snapshot.cards.length > 0;
      const noTarget = snapshot?.reason === 'no_ready_anime' || Number(snapshot?.target || 0) <= 0;
      if (!ready && !noTarget && Date.now() < deadline) {
        warmSyncTimer = setTimeout(syncWarm, WARM_SYNC_INTERVAL_MS);
      }
    };
    void syncWarm();
    // Warms cards for the next episode: only while someone looks at the window.
    prefetchTimer = setInterval(() => { if (!document.hidden && document.hasFocus?.() !== false) void prefetch(false); }, PREFETCH_INTERVAL_MS);
  }

  async function finishAndLaunch() {
    const pending = launch;
    generation += 1;
    clearTimeout(unknownCheckTimer);
    unknownCheckTimer = null;
    unknownCheckSince = 0;
    busy = false;
    saving = false;
    pendingSubmits = 0;
    retryWaiting = 0;
    authorizing = false;
    launch = null;
    revealed = false;
    activeCardKey = '';
    cardQueue = [];
    currentStatus = null;
    optimisticReviewed = 0;
    optimisticUndoCount = 0;
    undoing = false;
    reviewHistory = [];
    authorizedCardKeys.clear();
    lastGradeStateSignature = '';
    overlay?.classList.remove('open', 'pudge-review-gate-busy');
    if (!pending) return;
    if(pending.onComplete){pending.onComplete();return;}
    await window.startPlay?.(
      pending.path,
      !!pending.resume,
      !!pending.allowImageSubtitles,
      pending.queueContext || null,
      !!pending.allowUnsyncedSubtitles,
      true,
    );
  }

  async function loadBatch() {
    if (!launch || busy) return;
    const myGeneration = generation;
    const startedAt = performance?.now?.() ?? Date.now();
    busy = true;
    authorizing = true;
    // Warm cards remain visible during authorization. The backdrop stays
    // interactive so a loading review can always cancel content entry.
    overlay?.classList.toggle('pudge-review-gate-busy', cardQueue.length === 0);
    render({}, {replaceCards:false});
    uiLog('begin_start', {
      card:cardKeyOf(cardQueue[0]), warm_queue:cardQueue.length,
      completed:Number(currentStatus?.completed || 0), remaining:Number(currentStatus?.remaining || 0),
    });
    try {
      const status = await (launch.content ? window.pywebview.api.content_review_begin(launch.kind,launch.bookId,launch.part) : window.pywebview.api.review_gate_begin(launch.path));
      if (myGeneration !== generation || !launch) return;
      if (status && status.blocking === false && status.granted !== true && status.reason === 'review_unavailable') {
        // Nothing can be issued (no Jiten, no OCR text, provider down): reading goes on.
        uiLog('begin_done', {granted:false, reason:'review_unavailable', message:String(status.message || ''),
          duration_ms:Math.round((performance?.now?.() ?? Date.now()) - startedAt)});
        await finishAndLaunch();
        return;
      }
      if (!status || (status.granted !== true && status.blocking !== true)) {
        throw new Error(PudgeI18n.t('gate.reviewStatusHasNotBeen'));
      }
      if (launch.content && status.checked && status.reason === 'no_due_cards' && status.granted) {
        authorizing = false;
        busy = false;
        overlay?.classList.remove('pudge-review-gate-busy');
        render({...status, loading:false, message:PudgeI18n.t('gate.noCardsAreDueIn')}, {replaceCards:true});
        uiLog('begin_done', {granted:true, checked:true, reason:'no_due_cards', awaiting_continue:true,
          duration_ms:Math.round((performance?.now?.() ?? Date.now()) - startedAt)});
        return;
      }
      if (status.granted === true) {
        uiLog('begin_done', {granted:true, reason:String(status.reason || 'granted'), duration_ms:Math.round((performance?.now?.() ?? Date.now()) - startedAt)});
        await finishAndLaunch();
        return;
      }
      if(launch.content)launch.token=status.token;
      const issuedCards = Array.isArray(status?.cards) ? status.cards : [];
      authorizedCardKeys = new Set(issuedCards.map(cardKeyOf).filter(Boolean));
      authorizing = false;
      busy = false;
      overlay?.classList.remove('pudge-review-gate-busy');
      render(status || {}, {replaceCards:true});
      uiLog('begin_done', {
        granted:false, prefetched:Boolean(status?.prefetched), available:Number(status?.available || 0),
        issued:Number(status?.issued || issuedCards.length), authorized:authorizedCardKeys.size,
        candidate_fetch_ms:Number(status?.candidate_fetch_ms || 0),
        duration_ms:Math.round((performance?.now?.() ?? Date.now()) - startedAt),
        card:cardKeyOf(cardQueue[0]),
      });
    } catch (error) {
      if (myGeneration !== generation || !launch) return;
      authorizedCardKeys.clear();
      authorizing = false;
      busy = false;
      overlay?.classList.remove('pudge-review-gate-busy');
      render({required:1, completed:0, cards:[], loading:false, message:error?.message || String(error)}, {replaceCards:true});
      uiLog('begin_error', {duration_ms:Math.round((performance?.now?.() ?? Date.now()) - startedAt), error:String(error?.message || error || '')});
    } finally {
      if (myGeneration === generation) {
        const needsRender = busy || authorizing;
        busy = false;
        authorizing = false;
        overlay?.classList.remove('pudge-review-gate-busy');
        if (needsRender && launch) render({}, {replaceCards:false});
      }
    }
  }

  async function submitGrade(grade) {
    if (!activeGateActions().actions.some(action => action.id === String(grade || ''))) {
      uiLog('grade_blocked', {grade:String(grade || ''), reason:'inactive_action'});
      return;
    }
    const root = overlay?.querySelector('.pudge-review-gate-card');
    const wordId = Number(root?.dataset.wordId || 0);
    const readingIndex = Number(root?.dataset.readingIndex || 0);
    const submittedKey = `${wordId}:${readingIndex}`;
    const blockedReason = !launch ? 'no_launch' : (!revealed ? 'answer_hidden' : (undoing ? 'undoing_previous' : (savingBlocks() ? 'saving_previous' : (!authorizedCardKeys.has(submittedKey) ? (authorizing ? 'authorizing' : 'not_authorized') : ''))));
    if (blockedReason) {
      uiLog('grade_blocked', {card:submittedKey, grade:String(grade || ''), reason:blockedReason, busy, authorizing, saving, revealed, queue:cardQueue.length});
      return;
    }
    if (!wordId || !Number.isFinite(readingIndex)) {
      uiLog('grade_blocked', {card:submittedKey, grade:String(grade || ''), reason:'invalid_card_identity'});
      return;
    }
    const myGeneration = generation;
    const submittedCard = cardQueue[0] || null;
    if (!submittedCard || cardKeyOf(submittedCard) !== submittedKey) {
      uiLog('grade_blocked', {card:submittedKey, grade:String(grade || ''), reason:'queue_mismatch', queue_head:cardKeyOf(submittedCard)});
      return;
    }

    const focusedGrade = document.activeElement?.closest?.('[data-review-gate-grade]');
    if (focusedGrade && overlay?.contains(focusedGrade)) focusedGrade.blur?.();

    const attemptId = globalThis.crypto?.randomUUID?.() || `pudge-gate-${Date.now()}-${Math.random().toString(16).slice(2)}`;
    const historyEntry = {
      card: {...submittedCard},
      cardKey: submittedKey,
      grade: String(grade || ''),
      actions: activeGateActions(),
      attemptId,
      wordId,
      readingIndex,
      launch,
      generation: myGeneration,
      submitPromise: null,
      result: null,
      settled: false,
      undone: false,
      state: 'queued',
      wake: null,
    };
    historyEntry.submitPromise = new Promise(resolve => { historyEntry.resolveSubmit = resolve; });

    // Advance visually before network IO. The remaining cards were already
    // prefetched and authorized by review_gate_begin(); the just-submitted card
    // is counted by Jiten only after its save is confirmed. Saves run one after
    // another in the background, so the next card can be graded right away.
    cardQueue.shift();
    authorizedCardKeys.delete(submittedKey);
    pendingSubmits += 1;
    saving = true;
    optimisticReviewed += 1;
    reviewHistory.push(historyEntry);
    revealed = false;
    activeCardKey = '';
    render({loading:false}, {replaceCards:false});

    uiLog('review_optimistic', {
      card:submittedKey, grade:String(grade || 'good'), queue_remaining:cardQueue.length, attempt_id:attemptId,
      displayed_completed:displayedCompleted(currentStatus || {}), confirmed_completed:Number(currentStatus?.completed || 0), optimistic_pending:optimisticReviewed,
      saves_pending:pendingSubmits,
    });
    submitChain = submitChain.then(() => sendReview(historyEntry)).catch(error => console.debug('review gate save', error));
  }

  function settleSubmit(entry, result) {
    entry.result = result;
    entry.settled = true;
    entry.resolveSubmit?.(result);
    entry.resolveSubmit = null;
  }

  // A grade Pudge's Jiten budget held back (outcome "retry": nothing was sent) waits
  // and goes again; an undo wakes the wait and the grade is dropped unsent.
  function waitToRetry(entry, seconds) {
    const ms = Math.max(RETRY_MIN_MS, Math.min(RETRY_MAX_MS, Number(seconds || 0) * 1000 || RETRY_MIN_MS));
    return new Promise(resolve => {
      const timer = setTimeout(() => { entry.wake = null; resolve(); }, ms);
      entry.wake = () => { clearTimeout(timer); entry.wake = null; resolve(); };
    });
  }

  // A grade whose outcome stayed unknown is settled by Pudge in the background (Jiten's
  // review history, or the same grade sent again): the page asks for the count now and
  // then while such a grade is left, and opens the episode once the quota is met.
  function scheduleUnknownCheck(view) {
    const waiting = Array.isArray(view?.unknown_card_keys) && view.unknown_card_keys.length > 0;
    if (!waiting) { unknownCheckSince = 0; return; }
    if (!launch || unknownCheckTimer) return;
    const now = Date.now();
    if (!unknownCheckSince) unknownCheckSince = now;
    if (now - unknownCheckSince > UNKNOWN_CHECK_FOR_MS) return;  // settled or given up by now
    const myGeneration = generation;
    unknownCheckTimer = setTimeout(async () => {
      unknownCheckTimer = null;
      if (myGeneration !== generation || !launch) return;
      const target = launch;
      let status = null;
      try {
        status = target.content
          ? await window.pywebview.api.content_review_status?.(target.token)
          : await window.pywebview.api.review_gate_status?.(target.path);
      } catch (error) {
        console.debug('review gate unknown check', error);
      }
      if (myGeneration !== generation || !launch) return;
      if (!status || typeof status !== 'object') { render({}, {replaceCards:false}); return; }
      const before = Array.isArray(currentStatus?.unknown_card_keys) ? currentStatus.unknown_card_keys.length : 0;
      const after = Array.isArray(status.unknown_card_keys) ? status.unknown_card_keys.length : 0;
      if (after < before) uiLog('review_unknown_counted', {completed:Number(status.completed || 0), remaining:Number(status.remaining || 0), granted:Boolean(status.granted)});
      if ((status.granted || status.blocking === false) && pendingSubmits === 0 && !undoing) {
        currentStatus = {...(currentStatus || {}), ...status};
        void finishAndLaunch();
        return;
      }
      render(status, {replaceCards:false});  // schedules the next check while one is left
    }, UNKNOWN_CHECK_MS);
  }

  async function sendReview(entry) {
    const myGeneration = entry.generation;
    const current = () => myGeneration === generation && Boolean(launch);
    const submittedKey = entry.cardKey;
    const grade = entry.grade;
    const target = entry.launch || {};
    const submitStartedAt = performance?.now?.() ?? Date.now();
    try {
      for (;;) {
        if (entry.undone) {
          if (!entry.cancelled) {
            entry.cancelled = true;
            settleSubmit(entry, {ok:false, outcome:'cancelled'});
            if (current()) optimisticReviewed = Math.max(0, optimisticReviewed - 1);
          }
          uiLog('review_cancelled', {card:submittedKey, grade});
          return;
        }
        entry.state = 'sending';
        uiLog('review_submit', {card:submittedKey, grade:String(grade || 'good'), queue_remaining:cardQueue.length, attempt_id:entry.attemptId});
        let result;
        try {
          result = await (target.content?window.pywebview.api.content_review_review:window.pywebview.api.review_gate_review)(
            target.content?target.token:target.path, entry.wordId, entry.readingIndex, String(grade || 'good'), entry.attemptId,
          );
        } catch (error) {
          settleSubmit(entry, {ok:false, outcome:'error', message:String(error?.message || error || '')});
          entry.error = error;
          if (!entry.undone) {
            const historyIndex = reviewHistory.lastIndexOf(entry);
            if (historyIndex >= 0) reviewHistory.splice(historyIndex, 1);
          }
          if (!current()) return;
          optimisticReviewed = Math.max(0, optimisticReviewed - 1);
          uiLog('review_optimistic_rollback', {card:submittedKey, reason:'exception', displayed_completed:displayedCompleted(currentStatus || {}), confirmed_completed:Number(currentStatus?.completed || 0), optimistic_pending:optimisticReviewed, error:String(error?.message || error || '')});
          uiLog('review_error', {card:submittedKey, grade:String(grade || 'good'), duration_ms:Math.round((performance?.now?.() ?? Date.now()) - submitStartedAt), error:String(error?.message || error || '')});
          window.toast?.(error?.message || String(error));
          return;
        }
        if (String(result?.outcome || '') === 'retry') {
          // Not sent (Pudge's Jiten budget): the card is still on offer, the same grade goes again.
          if (entry.undone) continue;
          entry.state = 'waiting';
          if (current()) {
            retryWaiting += 1;
            render({}, {replaceCards:false});
          }
          uiLog('review_retry', {card:submittedKey, grade, duration_ms:Number(result?.retry_after || 0) * 1000, error:String(result?.message || '')});
          try { await waitToRetry(entry, result?.retry_after); }
          finally { if (current()) retryWaiting = Math.max(0, retryWaiting - 1); }
          continue;
        }
        entry.state = 'done';
        settleSubmit(entry, result);
        if (!current()) return;
        optimisticReviewed = Math.max(0, optimisticReviewed - 1);
        currentStatus = {...(currentStatus || {}), ...(result || {})};
        uiLog('review_result', {card:submittedKey, grade:String(grade || 'good'), outcome:String(result?.outcome || ''), completed:Number(result?.completed || 0), remaining:Number(result?.remaining || 0), granted:Boolean(result?.granted), duration_ms:Math.round((performance?.now?.() ?? Date.now()) - submitStartedAt)});
        if (result?.outcome === 'unknown') {
          uiLog('review_optimistic_rollback', {card:submittedKey, reason:'outcome_unknown', displayed_completed:displayedCompleted(currentStatus), confirmed_completed:Number(currentStatus?.completed || 0), optimistic_pending:optimisticReviewed});
          window.toast?.(PudgeI18n.t('gate.reviewOutcomeIsUnknownIt'));
        } else {
          uiLog('review_optimistic_confirm', {card:submittedKey, displayed_completed:displayedCompleted(currentStatus), confirmed_completed:Number(currentStatus?.completed || 0), optimistic_pending:optimisticReviewed});
          if (result?.ok && ['confirmed', 'already_counted'].includes(String(result?.outcome || ''))) {
            // Only a grade Jiten holds: "pending" and "already_granted" never reached it.
            window.dispatchEvent?.(new CustomEvent('pudge-review-completed',{detail:{backend:'jiten',wordId:entry.wordId,readingIndex:entry.readingIndex}}));
          }
        }
        if ((result?.granted || !result?.blocking) && !entry.undone && pendingSubmits <= 1) {
          // The last save of the quota landed: the episode opens.
          pendingSubmits = Math.max(0, pendingSubmits - 1);
          saving = pendingSubmits > 0;
          entry.counted = true;
          void finishAndLaunch();  // not awaited: later saves never wait for the player
        }
        return;
      }
    } finally {
      if (!entry.counted && myGeneration === generation) {
        pendingSubmits = Math.max(0, pendingSubmits - 1);
        saving = pendingSubmits > 0;
      }
      if (current()) {
        render({}, {replaceCards:false});
        if (!saving && cardQueue.length === 0 && !busy) void loadBatch();  // the save queue never waits for it
      }
    }
  }

  async function undoLastReview() {
    if (!overlay?.classList.contains('open') || !launch || undoing || !reviewHistory.length) return false;

    const entry = reviewHistory.pop();
    entry.undone = true;
    if (entry.state === 'queued' || entry.state === 'waiting') {
      // Not on its way to Jiten (waiting in the queue or for the budget): dropped here and now.
      entry.cancelled = true;
      settleSubmit(entry, {ok:false, outcome:'cancelled'});
      optimisticReviewed = Math.max(0, optimisticReviewed - 1);
    }
    entry.wake?.();
    undoing = true;
    optimisticUndoCount += 1;

    cardQueue.unshift({...entry.card});
    authorizedCardKeys.delete(entry.cardKey);
    revealed = false;
    activeCardKey = '';
    render({loading:false}, {replaceCards:false});
    uiLog('review_undo_optimistic', {card:entry.cardKey, grade:entry.grade, history_remaining:reviewHistory.length});

    // The gate may close (or open for another episode) while the grade is still saving:
    // the undo still goes to the gate that took the grade, and only that gate's view changes.
    const target = entry.launch || launch || {};
    const sameGate = () => entry.generation === undefined || entry.generation === generation;
    try {
      const submitted = entry.submitPromise ? await entry.submitPromise : entry.result;
      const outcome = String(submitted?.outcome || '');
      if (outcome === 'cancelled' || outcome === 'retry') {
        if (!sameGate()) return true;
        // Never reached Jiten (still queued or held back by the budget): nothing to undo there.
        optimisticUndoCount = Math.max(0, optimisticUndoCount - 1);
        authorizedCardKeys.add(entry.cardKey);
        undoing = false;
        render({}, {replaceCards:false});
        uiLog('review_undo_confirm', {card:entry.cardKey, outcome:'not_sent'});
        return true;
      }
      const providerHasReview = Boolean(
        submitted?.ok && (outcome === 'confirmed' || outcome === 'already_counted')
      );
      if (!providerHasReview) {
        throw new Error(
          submitted?.message
          || (PudgeI18n.t('gate.thePreviousReviewWasNot'))
        );
      }

      const result = await (target.content?window.pywebview.api.content_review_undo:window.pywebview.api.review_gate_undo)(
        target.content?target.token:target.path,
        Number(entry.card?.wordId || 0),
        Number(entry.card?.readingIndex || 0),
      );
      if (!result?.ok || String(result?.outcome || '') !== 'undone') {
        throw new Error(result?.message || PudgeI18n.t('gate.undoFailed', {outcome: String(result?.outcome || 'unknown')}));
      }
      if (!sameGate()) {
        uiLog('review_undo_confirm', {card:entry.cardKey, closed:true});
        return true;
      }

      currentStatus = {...(currentStatus || {}), ...(result || {})};
      optimisticUndoCount = Math.max(0, optimisticUndoCount - 1);
      authorizedCardKeys.add(entry.cardKey);
      undoing = false;
      render({}, {replaceCards:false});
      uiLog('review_undo_confirm', {card:entry.cardKey, completed:Number(result?.completed || 0), remaining:Number(result?.remaining || 0)});
      return true;
    } catch (error) {
      if (!sameGate()) {
        uiLog('review_undo_error', {card:entry.cardKey, closed:true, error:String(error?.message || error || '')});
        window.toast?.(
          PudgeI18n.t('gate.couldNotUndoPreviousReviewError', {error: String(error?.message || error || '')})
        );
        return false;
      }
      optimisticUndoCount = Math.max(0, optimisticUndoCount - 1);
      undoing = false;
      authorizedCardKeys.delete(entry.cardKey);
      if (cardKeyOf(cardQueue[0]) === entry.cardKey) cardQueue.shift();
      render({}, {replaceCards:false});
      uiLog('review_undo_error', {card:entry.cardKey, error:String(error?.message || error || '')});
      window.toast?.(
        PudgeI18n.t('gate.couldNotUndoPreviousReviewError', {error: String(error?.message || error || '')})
      );
      if (launch && !busy && cardQueue.length === 0) void loadBatch();
      return false;
    }
  }

  async function open(nextLaunch, initialStatus = null) {
    generation += 1;
    launch = {...(nextLaunch || {})};
    busy = false;
    saving = false;
    pendingSubmits = 0;
    retryWaiting = 0;
    authorizing = false;
    revealed = false;
    activeCardKey = '';
    cardQueue = [];
    authorizedCardKeys.clear();
    lastGradeStateSignature = '';
    currentStatus = initialStatus ? {...initialStatus} : null;
    optimisticReviewed = 0;
    optimisticUndoCount = 0;
    undoing = false;
    reviewHistory = [];
    const node = ensureUi();
    node.classList.add('open');
    const warm = launch.content || initialStatus?.all_due_episode_words
      ? []
      : (Array.isArray(window.__pudgeReviewGateWarmCards) ? window.__pudgeReviewGateWarmCards : []);
    const excludedWarm = new Set([
      ...(Array.isArray(initialStatus?.confirmed_card_keys) ? initialStatus.confirmed_card_keys : []),
      ...(Array.isArray(initialStatus?.unknown_card_keys) ? initialStatus.unknown_card_keys : []),
    ]);
    const warmEligible = warm
      .filter(card => !excludedWarm.has(`${card?.wordId ?? ''}:${card?.readingIndex ?? ''}`))
      .slice(0, Math.max(1, Number(initialStatus?.remaining || initialStatus?.required || 1)));
    if (initialStatus?.blocking && warmEligible.length) {
      // Zero-latency paint from the minute-refresh snapshot. Use the whole local
      // episode quota, not only card #1. review_gate_begin() authorizes the exact
      // queue in parallel; grades stay disabled during that tiny round-trip.
      render({...initialStatus, cards:warmEligible, loading:false}, {replaceCards:true});
    } else if (initialStatus) {
      render(initialStatus?.blocking ? {...initialStatus, loading:true} : initialStatus, {replaceCards:true});
    }
    uiLog('open', {warm_total:warm.length, warm_eligible:warmEligible.length, blocking:Boolean(initialStatus?.blocking), completed:Number(initialStatus?.completed || 0), remaining:Number(initialStatus?.remaining || initialStatus?.required || 0), card:cardKeyOf(cardQueue[0])});
    await loadBatch();
  }

  window.PudgeReviewGate = {
    open,
    require:async(kind,bookId,part)=>{
      const settings=uiRef()?.state?.settings;
      if(settings?.[`review_gate_${kind}_enabled`] === false)return true;
      if(overlay?.classList.contains('open'))return false;
      return await new Promise(resolve=>{
        void open({content:true,kind,bookId:Number(bookId),part:Number(part),onComplete:()=>resolve(true),onCancel:()=>resolve(false)},{blocking:true,required:1,all_due_episode_words:true})
          .catch(error=>{window.toast?.(error?.message||String(error));close();resolve(false);});
      });
    },
    close,
    closeIfOpen,
    handleEscape,
    handleKeydown,
    showAnswer,
    undoLastReview,
    prefetch,
    startPrefetchLoop,
    isOpen:() => Boolean(overlay?.classList.contains('open')),
    isAnswerShown:() => revealed,
    alignAnswerUnderWord,
  };

  window.addEventListener('pywebviewready', startPrefetchLoop, {once:true});
  window.addEventListener('focus', () => void prefetch(false));
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) void prefetch(false);
  });
})();
