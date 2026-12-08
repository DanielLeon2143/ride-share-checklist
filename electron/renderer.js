(() => {
  'use strict';
  const api = window.api;
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  const COL_GAP = 12;                 // matches .list column-gap
  let D = null, S = null;             // data.json contents / its settings
  let page = 'list';
  let dataFile = '';
  let listening = false, inspectTab = null, aliases = null;
  let whisper = { installed: false, inst: null };
  let lastLayout = '';

  const activeIndex = () => Math.min(Math.max(D.active_tab | 0, 0), D.tabs.length - 1);
  const curTab = () => D.tabs[activeIndex()];
  const persist = () => api.save(D);

  // ------------------------------------------------------------------ settings → UI
  function applySettings() {
    const b = document.body;
    b.classList.toggle('light', S.theme === 'light');
    b.classList.toggle('strike', !!S.strike_completed);
    b.style.setProperty('--item-size', S.font_size + 'pt');
    b.style.setProperty('--missing-size', S.missing_size + 'pt');
    $('#pin').classList.toggle('on', !!S.always_on_top);
    api.setOpacity(Math.max(30, S.opacity) / 100);
  }
  function setTop(on) {
    S.always_on_top = !!on;
    api.setTop(S.always_on_top);
    applySettings();
    persist();
    if (page === 'settings') renderSettings();
  }

  // ------------------------------------------------------------------ tabs
  function renderTabs() {
    const box = $('#tabs');
    box.textContent = '';
    D.tabs.forEach((t, i) => {
      const el = document.createElement('div');
      el.className = 'tab' + (i === activeIndex() ? ' active' : '');
      el.dataset.i = i;
      el.innerHTML = '<span class="t"></span><span class="x" title="Delete tab">✕</span>';
      el.querySelector('.t').textContent = t.name;
      el.title = t.name;
      box.appendChild(el);
    });
  }
  function restyleTabs() {   // don't rebuild on click: it would break double-click
    document.querySelectorAll('.tab').forEach(el => el.classList.toggle('active', +el.dataset.i === activeIndex()));
  }
  function selectTab(i) {
    if (listening && D.tabs[i] !== inspectTab) stopInspection();
    D.active_tab = i;
    showPage('list');
    restyleTabs();
    renderList();
    persist();
  }
  function cycleTab(d) { selectTab((activeIndex() + d + D.tabs.length) % D.tabs.length); }

  function newTab() {
    const names = new Set(D.tabs.map(t => t.name));
    let n = D.tabs.length + 1;
    while (names.has(`Tab ${n}`)) n++;
    D.tabs.push({ name: `Tab ${n}`, items: [] });
    D.active_tab = D.tabs.length - 1;
    renderTabs();
    showPage('list');
    renderList();
    persist();
    renameTab(D.active_tab);
  }
  function renameTab(i) {
    const el = document.querySelector(`.tab[data-i="${i}"]`);
    if (!el) return;
    const t = el.querySelector('.t');
    const input = document.createElement('input');
    input.value = D.tabs[i].name;
    t.replaceWith(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      const v = input.value.trim();
      if (save && v) { D.tabs[i].name = v; persist(); }
      renderTabs();
    };
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter') finish(true);
      else if (e.key === 'Escape') finish(false);
      e.stopPropagation();
    });
    input.addEventListener('blur', () => finish(true));
    input.addEventListener('pointerdown', e => e.stopPropagation());
  }
  function moveTab(i, j) {
    if (j < 0 || j >= D.tabs.length || i === j) return;
    const [t] = D.tabs.splice(i, 1);
    D.tabs.splice(j, 0, t);
    D.active_tab = j;
    renderTabs();
    renderList();
    persist();
  }
  async function deleteTab(i) {
    const t = D.tabs[i];
    if (S.confirm_delete && !await confirmBox(`Delete "${t.name}" and its ${t.items.length} item(s)?`, 'Delete')) return;
    if (t === inspectTab) stopInspection();
    D.tabs.splice(i, 1);
    if (!D.tabs.length) D.tabs.push({ name: 'Tab 1', items: [] });
    const a = D.active_tab | 0;
    if (a > i || a >= D.tabs.length) D.active_tab = Math.max(a - 1, 0);
    renderTabs();
    renderList();
    persist();
  }
  function clearCompleted(tab) {
    const n = tab.items.filter(x => x.done).length;
    if (!n) return;
    (async () => {
      if (S.confirm_delete && !await confirmBox(`Remove ${n} completed item(s)?`, 'Remove')) return;
      tab.items = tab.items.filter(x => !x.done);
      renderList();
      persist();
    })();
  }

  let tabDrag = null;
  function bindTabs() {
    const box = $('#tabs');
    box.addEventListener('pointerdown', e => {
      const el = e.target.closest('.tab');
      if (!el || e.button !== 0 || e.target.closest('input')) return;
      const i = +el.dataset.i;
      if (e.target.closest('.x')) { deleteTab(i); return; }
      if (i !== activeIndex()) selectTab(i);
      tabDrag = { i, x: e.clientX, on: false, target: null };
      el.setPointerCapture(e.pointerId);
    });
    box.addEventListener('pointermove', e => {
      if (!tabDrag) return;
      if (!tabDrag.on && Math.abs(e.clientX - tabDrag.x) < 6) return;
      tabDrag.on = true;
      document.body.classList.add('dragging');
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('drop-before', 'drop-after'));
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest('.tab');
      tabDrag.target = null;
      if (over && +over.dataset.i !== tabDrag.i) {
        const j = +over.dataset.i;
        over.classList.add(j < tabDrag.i ? 'drop-before' : 'drop-after');
        tabDrag.target = j;
      }
    });
    box.addEventListener('pointerup', () => {
      const d = tabDrag;
      tabDrag = null;
      document.body.classList.remove('dragging');
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('drop-before', 'drop-after'));
      if (d && d.on && d.target !== null) moveTab(d.i, d.target);
    });
    box.addEventListener('dblclick', e => {
      const el = e.target.closest('.tab');
      if (el && !e.target.closest('.x, input')) renameTab(+el.dataset.i);
    });
    box.addEventListener('contextmenu', e => {
      const el = e.target.closest('.tab');
      if (!el) return;
      e.preventDefault();
      const i = +el.dataset.i;
      if (i !== activeIndex()) selectTab(i);
      showMenu(e.clientX, e.clientY, [
        ['Rename', () => renameTab(i)],
        ['Move left', () => moveTab(i, i - 1)],
        ['Move right', () => moveTab(i, i + 1)],
        ['Clear completed', () => clearCompleted(D.tabs[i])],
        '-',
        ['New tab', newTab],
        ['Delete tab', () => deleteTab(i)],
      ]);
    });
  }

  // ------------------------------------------------------------------ list
  const listWidth = () => $('#scroll').clientWidth - 10;      // minus .scroll side padding
  function layout(n) {
    const w = listWidth(), colw = S.column_width;
    let c = Math.max(1, Math.floor((w + COL_GAP) / (colw + COL_GAP)));
    c = Math.min(c, Math.max(n, 1));
    return { c, key: `${c}|${colw}` };
  }

  function itemEl(it) {
    const el = document.createElement('div');
    el.className = 'item';
    el.innerHTML = '<span class="cb"></span><span class="txt"></span><span class="x" title="Delete">✕</span>';
    el.querySelector('.txt').textContent = it.text;
    el._item = it;
    paintItem(el);
    return el;
  }
  function paintItem(el) {
    const it = el._item;
    el.classList.toggle('done', !!it.done);
    el.classList.toggle('heard', !!it.heard);
    el.querySelector('.cb').classList.toggle('on', !!it.done);
  }
  function itemEls() { return [...document.querySelectorAll('#list .item')]; }
  const elFor = (it) => itemEls().find(el => el._item === it);

  function renderList() {
    const tab = curTab(), list = $('#list');
    const items = tab.items.slice();
    if (S.completed_to_bottom) items.sort((a, b) => (a.done ? 1 : 0) - (b.done ? 1 : 0));
    const { c, key } = layout(items.length);
    lastLayout = key;
    list.style.columnCount = c;
    list.style.width = c === 1 ? `min(${S.column_width}px, 100%)`
                               : `${c * S.column_width + (c - 1) * COL_GAP}px`;
    list.textContent = '';
    if (!items.length) list.innerHTML = '<div class="empty">No items yet</div>';
    for (const it of items) list.appendChild(itemEl(it));
    updateMissing();
  }
  function updateMissing() {
    const items = curTab().items;
    const left = items.filter(x => !x.done).length;
    $('#missing').innerHTML = items.length
      ? `<span class="n${left ? ' open' : ''}">${left}</span> missing` : '';   // red while any are unticked
  }

  function toggleItem(el) {
    const it = el._item;
    it.done = !it.done;
    persist();
    if (S.completed_to_bottom) renderList(); else { paintItem(el); updateMissing(); }
  }
  async function deleteItem(it) {
    if (S.confirm_delete && !await confirmBox(`Delete "${it.text}"?`, 'Delete')) return;
    const items = curTab().items;
    const i = items.indexOf(it);             // identity: two items can share text
    if (i >= 0) items.splice(i, 1);
    renderList();
    persist();
  }
  function moveItem(it, d) {
    const items = curTab().items, i = items.indexOf(it), j = i + d;
    if (j < 0 || j >= items.length) return;
    [items[i], items[j]] = [items[j], items[i]];
    renderList();
    persist();
  }
  function addItem() {
    showPage('list');
    const it = { text: '', done: false };
    curTab().items.push(it);
    renderList();
    const el = elFor(it);
    el.scrollIntoView({ block: 'nearest' });
    editItem(el, true);
  }
  function editItem(el, isNew = false) {
    const it = el._item, txt = el.querySelector('.txt');
    if (!txt) return;
    const input = document.createElement('input');
    input.className = 'edit';
    input.value = it.text;
    txt.replaceWith(input);
    input.focus();
    input.select();
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      const v = input.value.trim();
      if (save && v) it.text = v;
      else if (isNew || !it.text) {
        const items = curTab().items, i = items.indexOf(it);
        if (i >= 0) items.splice(i, 1);
      }
      renderList();
      persist();
    };
    input.addEventListener('keydown', e => {
      if (e.key === 'Enter') finish(true);
      else if (e.key === 'Escape') finish(false);
      e.stopPropagation();
    });
    input.addEventListener('blur', () => finish(true));
    input.addEventListener('pointerdown', e => e.stopPropagation());
  }

  // click = toggle (delayed so a double-click can edit instead); press + move = drag to reorder
  let clickTimer = null, drag = null;
  const cancelClick = () => { clearTimeout(clickTimer); clickTimer = null; };

  function dropTarget(x, y) {
    let best = null;
    for (const el of itemEls()) {
      const r = el.getBoundingClientRect();
      const dx = x >= r.left && x < r.right ? 0 : Math.min(Math.abs(x - r.left), Math.abs(x - r.right));
      const mid = r.top + r.height / 2;
      const key = [dx, Math.abs(y - mid)];
      if (!best || key[0] < best.key[0] || (key[0] === best.key[0] && key[1] < best.key[1])) {
        best = { key, el, after: y >= mid };
      }
    }
    return best;
  }

  function bindList() {
    const list = $('#list'), scroll = $('#scroll'), line = $('#dropline');
    list.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      const el = e.target.closest('.item');
      if (!el || e.target.closest('input')) return;
      if (e.target.closest('.cb')) { cancelClick(); toggleItem(el); return; }
      if (e.target.closest('.x')) { cancelClick(); deleteItem(el._item); return; }
      drag = { el, x: e.clientX, y: e.clientY, on: false, target: null };
      el.setPointerCapture(e.pointerId);
    });
    list.addEventListener('pointermove', e => {
      const d = drag;
      if (!d) return;
      if (!d.on) {
        if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) < 6) return;
        d.on = true;
        cancelClick();
        d.el.classList.add('dragging');
        document.body.classList.add('dragging');
      }
      const sr = scroll.getBoundingClientRect();
      if (e.clientY < sr.top + 24) scroll.scrollTop -= 12;
      else if (e.clientY > sr.bottom - 24) scroll.scrollTop += 12;
      d.target = dropTarget(e.clientX, e.clientY);
      if (d.target && d.target.el !== d.el) {
        const r = d.target.el.getBoundingClientRect();
        line.style.display = 'block';
        line.style.left = (r.left - sr.left + scroll.scrollLeft) + 'px';
        line.style.width = r.width + 'px';
        line.style.top = (r.top - sr.top + scroll.scrollTop + (d.target.after ? r.height + 1 : -3)) + 'px';
      } else {
        line.style.display = 'none';
      }
    });
    const end = () => {
      const d = drag;
      drag = null;
      if (!d) return;
      if (!d.on) {                       // a plain click
        cancelClick();
        clickTimer = setTimeout(() => { clickTimer = null; toggleItem(d.el); }, 220);
        return;
      }
      line.style.display = 'none';
      document.body.classList.remove('dragging');
      d.el.classList.remove('dragging');
      const t = d.target;
      if (!t || t.el === d.el) return;
      const items = curTab().items, it = d.el._item;
      items.splice(items.indexOf(it), 1);
      items.splice(items.indexOf(t.el._item) + (t.after ? 1 : 0), 0, it);
      renderList();
      persist();
    };
    list.addEventListener('pointerup', end);
    list.addEventListener('pointercancel', end);
    list.addEventListener('dblclick', e => {
      const el = e.target.closest('.item');
      if (!el || e.target.closest('.cb, .x, input')) return;
      cancelClick();
      editItem(el);
    });
    list.addEventListener('contextmenu', e => {
      const el = e.target.closest('.item');
      if (!el) return;
      e.preventDefault();
      const it = el._item;
      showMenu(e.clientX, e.clientY, [
        ['Edit', () => editItem(elFor(it))],
        ['Move up', () => moveItem(it, -1)],
        ['Move down', () => moveItem(it, 1)],
        '-',
        ['Delete', () => deleteItem(it)],
      ]);
    });
    new ResizeObserver(() => {
      if (page === 'list' && listWidth() > 0 && layout(curTab().items.length).key !== lastLayout) renderList();
      if (page === 'settings') drawPreview();
    }).observe($('#card'));
  }

  // ------------------------------------------------------------------ voice inspection
  function setStatus(text, kind = '') {
    const s = $('#status');
    s.textContent = text;
    s.title = text;
    s.className = 'status' + (kind ? ' ' + kind : '');
  }
  function updateInspectBtn() {
    const b = $('#inspect');
    b.textContent = listening ? 'Stop Inspection' : 'Start Inspection';
    b.classList.toggle('primary', listening);
  }
  function clearChecks(tab = curTab()) {
    for (const it of tab.items) { it.done = false; delete it.heard; }
    renderList();
    persist();
  }
  function startInspection() {
    const tab = curTab();
    if (!tab.items.length) { setStatus('No items to inspect'); return; }
    aliases = new Map(tab.items.map(it => [it, speechAliases(it.text)]));
    const phrases = [...new Set([...aliases.values()].flat())].sort();
    for (const it of tab.items) delete it.heard;
    renderList();
    persist();
    inspectTab = tab;
    listening = true;
    updateInspectBtn();
    setStatus('Starting mic…');
    const prompt = ('Vehicle inspection checklist: ' + tab.items.map(i => i.text).join(', ')).slice(0, 800);
    api.speechStart({ engine: whisper.installed ? S.speech_engine : 'windows', phrases, prompt, mic: S.mic_name });
  }
  function stopInspection(msg = '') {
    if (listening) api.speechStop();
    listening = false;
    inspectTab = null;
    updateInspectBtn();
    setStatus(msg);
  }
  function onSpeech(line) {
    if (!listening) return;
    if (line.startsWith('READY')) {
      setStatus(('Listening… ' + (line.split('|')[1] || '')).trim(), 'accent');
    } else if (line.startsWith('INFO|')) {
      setStatus(line.slice(5));
    } else if (line.startsWith('HEARD|')) {
      const [, , conf, ...rest] = line.split('|');
      const text = rest.join('|');
      const hits = matchItems(text, aliases, parseInt(conf, 10) || 0)
        .filter(it => inspectTab.items.includes(it));
      if (hits.length) {
        hits.forEach(it => { it.heard = true; });
        persist();
        if (inspectTab === curTab()) hits.forEach(it => { const el = elFor(it); if (el) paintItem(el); });
        setStatus('✓ ' + hits.map(it => it.text).join(', '), 'ok');
      } else {
        setStatus(`? ${text} (${conf}%)`);
      }
    } else if (line.startsWith('ERR|')) {
      stopInspection('Mic error: ' + line.slice(4));
      $('#status').classList.add('err');
    } else if (line === 'END' || line === 'EXIT') {
      stopInspection('Stopped');
    }
  }

  // ------------------------------------------------------------------ settings page
  function showPage(p) {
    page = p;
    $('#listPage').hidden = p !== 'list';
    $('#settingsPage').hidden = p !== 'settings';
    $('#settingsBtn').classList.toggle('on', p === 'settings');
    if (p === 'settings') renderSettings();
    else if (layout(curTab().items.length).key !== lastLayout) renderList();
  }
  const toggleSettings = () => showPage(page === 'settings' ? 'list' : 'settings');

  const checkRow = (key, label) =>
    `<label class="check" data-check="${key}"><span class="cb${S[key] ? ' on' : ''}"></span>${label}</label>`;
  const stepper = (key) =>
    `<span class="step"><button class="btn small" data-step="${key}" data-d="-1">−</button><span>${S[key]}</span><button class="btn small" data-step="${key}" data-d="1">+</button></span>`;

  function renderSettings() {
    const p = $('#settingsPage');
    const top = p.scrollTop;
    p.innerHTML = `
      <div class="set-head"><h1>Settings</h1><button class="btn" data-act="back">Back</button></div>
      <div class="sec">Window</div>
      ${checkRow('always_on_top', 'Always on top')}
      <div class="row"><span class="k">Opacity</span>
        <input type="range" min="30" max="100" value="${S.opacity}" data-range="opacity">
        <span class="val" id="val-opacity">${S.opacity}%</span></div>
      <div class="sec">Appearance</div>
      <div class="row"><span class="k">Theme</span>
        <button class="btn ${S.theme === 'dark' ? 'accent' : ''}" data-theme="dark">Dark</button>
        <button class="btn ${S.theme === 'light' ? 'accent' : ''}" data-theme="light">Light</button></div>
      <div class="row"><span class="k">Text size</span>${stepper('font_size')}</div>
      <div class="row"><span class="k">Missing size</span>${stepper('missing_size')}</div>
      <div class="sec">Checklist</div>
      ${checkRow('strike_completed', 'Strike through completed items')}
      ${checkRow('completed_to_bottom', 'Move completed items to the bottom')}
      ${checkRow('confirm_delete', 'Confirm before deleting')}
      <div class="row"><span class="k">Column width</span>
        <input type="range" min="120" max="600" step="10" value="${S.column_width}" data-range="column_width">
        <span class="val" id="val-column_width">${S.column_width}px</span></div>
      <div class="preview" id="preview"></div>
      <div class="hint" id="previewCap"></div>
      <div class="sec">Voice inspection</div>
      <div id="voice"></div>
      <div class="sec">Data</div>
      <div class="path">${esc(dataFile)}</div>
      <div class="row"><button class="btn" data-act="openData">Open folder</button></div>
      <div class="sec">Shortcuts</div>
      <div class="hint">Ctrl+N add item · Ctrl+T new tab · F2 rename tab · Ctrl+Tab next tab<br>
        Ctrl+P always on top · Ctrl+, settings<br>
        Double-click tab: rename · drag tab: reorder<br>
        Click item: tick · double-click: edit · drag: reorder · right-click: more</div>`;
    p.scrollTop = top;
    drawPreview();
    renderVoice();
  }

  function drawPreview() {
    const pv = $('#preview');
    if (!pv) return;
    const avail = Math.max($('#card').clientWidth - 2 - 10, 1);
    const colw = Math.min(S.column_width, avail);
    const c = Math.max(1, Math.floor((avail + COL_GAP) / (S.column_width + COL_GAP)));
    const k = (pv.clientWidth - 12) / avail;
    let html = '';
    for (let i = 0; i < c; i++) {
      if (i) html += `<div class="pdiv" style="margin:0 ${Math.max(1, (COL_GAP * k - 1) / 2)}px"></div>`;
      html += `<div class="pcol" style="width:${colw * k}px">${'<div class="prow"></div>'.repeat(3)}</div>`;
    }
    pv.innerHTML = html;
    $('#previewCap').textContent = `${c} column${c === 1 ? ' fits' : 's fit'} at the current window width (${avail}px)`;
  }

  async function renderVoice() {
    const box = $('#voice');
    if (!box) return;
    whisper = await api.whisperStatus();
    const inst = whisper.inst;
    const engine = whisper.installed ? S.speech_engine : 'windows';
    let wrow;
    if (inst && !inst.done) {
      wrow = `<span class="note accent">${esc(inst.status)}</span>`;
    } else if (whisper.installed) {
      wrow = `<span class="note ok">Installed ✓</span><button class="btn" data-act="removeWhisper">Remove</button>`;
    } else {
      const err = inst && inst.error;
      wrow = `<button class="btn accent" data-act="installWhisper">Download (~2 GB)</button>
              <span class="note ${err ? 'err' : ''}">${esc(err ? 'Failed: ' + err : 'Not installed')}</span>`;
    }
    box.innerHTML = `
      <div class="row"><span class="k">Engine</span>
        <button class="btn ${engine === 'windows' ? 'accent' : ''}" data-engine="windows">Windows</button>
        <button class="btn ${engine === 'whisper' ? 'accent' : ''}" data-engine="whisper" ${whisper.installed ? '' : 'disabled'}>Whisper (GPU)</button></div>
      <div class="row"><span class="k">Whisper</span>${wrow}</div>
      ${whisper.installed ? `<div class="row"><span class="k">Microphone</span>
        <button class="btn" data-act="mic">${esc(S.mic_name || 'Windows default')}</button></div>` : ''}
      <div class="hint">Windows: built-in, uses the Windows default mic.<br>
        Whisper: more accurate, runs on the NVIDIA GPU (CPU fallback), ~0.5 s delay, lets you pick the mic.</div>`;
  }

  function bindSettings() {
    const p = $('#settingsPage');
    p.addEventListener('click', async e => {
      const t = e.target.closest('[data-check],[data-theme],[data-step],[data-act],[data-engine]');
      if (!t || t.disabled) return;
      if (t.dataset.check) {
        const key = t.dataset.check;
        if (key === 'always_on_top') { setTop(!S.always_on_top); return; }
        S[key] = !S[key];
        applySettings();
        renderList();
      } else if (t.dataset.theme) {
        S.theme = t.dataset.theme;
        applySettings();
      } else if (t.dataset.step) {
        const key = t.dataset.step, [lo, hi] = key === 'font_size' ? [8, 20] : [8, 40];
        S[key] = Math.min(hi, Math.max(lo, (S[key] | 0) + +t.dataset.d));
        applySettings();
      } else if (t.dataset.engine) {
        S.speech_engine = t.dataset.engine;
      } else {
        const act = t.dataset.act;
        if (act === 'back') { showPage('list'); return; }
        if (act === 'openData') { api.openDataFolder(); return; }
        if (act === 'installWhisper') { api.whisperInstall(); setTimeout(renderVoice, 100); return; }
        if (act === 'removeWhisper') {
          if (!await confirmBox('Remove Whisper and its downloaded files (~2.7 GB)?', 'Remove')) return;
          if (listening) stopInspection();
          await api.whisperRemove();
          S.speech_engine = 'windows';
        }
        if (act === 'mic') { pickMic(t); return; }
      }
      persist();
      renderSettings();
    });
    p.addEventListener('input', e => {
      const key = e.target.dataset.range;
      if (!key) return;
      S[key] = +e.target.value;
      $(`#val-${key}`).textContent = S[key] + (key === 'opacity' ? '%' : 'px');
      if (key === 'opacity') applySettings(); else drawPreview();
    });
    p.addEventListener('change', e => {
      if (!e.target.dataset.range) return;
      persist();
      if (e.target.dataset.range === 'column_width') lastLayout = '';
    });
  }

  async function pickMic(btn) {
    btn.textContent = 'Loading…';
    const names = await api.mics();
    btn.textContent = S.mic_name || 'Windows default';
    const r = btn.getBoundingClientRect();
    showMenu(r.left, r.bottom + 2, ['Windows default', ...names].map(n => {
      const val = n === 'Windows default' ? '' : n;
      return [n, () => { S.mic_name = val; persist(); renderVoice(); }, val === S.mic_name];
    }));
  }

  // ------------------------------------------------------------------ menu + confirm
  let menuEl = null;
  function closeMenu() { if (menuEl) { menuEl.remove(); menuEl = null; } }
  function showMenu(x, y, entries) {
    closeMenu();
    const m = document.createElement('div');
    m.className = 'menu';
    for (const e of entries) {
      if (e === '-') { m.appendChild(document.createElement('hr')); continue; }
      const b = document.createElement('button');
      b.textContent = e[0];
      if (e[2]) b.classList.add('cur');
      b.addEventListener('click', () => { closeMenu(); e[1](); });
      m.appendChild(b);
    }
    document.body.appendChild(m);
    const r = m.getBoundingClientRect();
    m.style.left = Math.max(2, Math.min(x, innerWidth - r.width - 2)) + 'px';
    m.style.top = Math.max(2, Math.min(y, innerHeight - r.height - 2)) + 'px';
    menuEl = m;
  }
  document.addEventListener('pointerdown', e => { if (menuEl && !menuEl.contains(e.target)) closeMenu(); }, true);
  window.addEventListener('blur', closeMenu);

  function confirmBox(msg, okText = 'OK') {
    return new Promise(resolve => {
      const modal = $('#modal'), form = $('#modalForm');
      $('#modalMsg').textContent = msg;
      $('#modalOk').textContent = okText;
      modal.classList.add('open');
      $('#modalOk').focus();
      const done = (v) => {
        modal.classList.remove('open');
        form.onsubmit = modal.onpointerdown = $('#modalCancel').onclick = form.onkeydown = null;
        resolve(v);
      };
      form.onsubmit = (e) => { e.preventDefault(); done(true); };
      $('#modalCancel').onclick = () => done(false);
      modal.onpointerdown = (e) => { if (e.target === modal) done(false); };
      form.onkeydown = (e) => { if (e.key === 'Escape') { e.stopPropagation(); done(false); } };
    });
  }

  // ------------------------------------------------------------------ wiring
  function bindChrome() {
    $('#newTab').onclick = newTab;
    $('#pin').onclick = () => setTop(!S.always_on_top);
    $('#settingsBtn').onclick = toggleSettings;
    $('#min').onclick = () => api.minimize();
    $('#close').onclick = () => api.close();
    $('#add').onclick = addItem;
    $('#clear').onclick = () => clearChecks();
    $('#inspect').onclick = () => {
      if (listening) { stopInspection(); clearChecks(); } else startInspection();
    };
    document.addEventListener('keydown', e => {
      if ($('#modal').classList.contains('open')) return;
      const k = e.key.toLowerCase();
      if (e.ctrlKey && k === 'n') addItem();
      else if (e.ctrlKey && k === 't') newTab();
      else if (e.ctrlKey && k === 'p') setTop(!S.always_on_top);
      else if (e.ctrlKey && k === ',') toggleSettings();
      else if (e.ctrlKey && k === 'tab') cycleTab(e.shiftKey ? -1 : 1);
      else if (k === 'f2') renameTab(activeIndex());
      else if (k === 'escape') closeMenu();
      else return;
      e.preventDefault();
    });
    api.onSpeech(onSpeech);
    api.onWhisperProgress(st => {
      whisper.inst = st;
      if (st.done && !st.error) { S.speech_engine = 'whisper'; persist(); }
      if (page === 'settings') renderVoice();
    });
  }

  (async () => {
    D = await api.load();
    S = D.settings;
    dataFile = await api.dataFile();
    whisper = await api.whisperStatus();
    applySettings();
    api.setTop(!!S.always_on_top);
    renderTabs();
    renderList();
    bindTabs();
    bindList();
    bindSettings();
    bindChrome();
    window.__app = { get D() { return D; }, renderList, selectTab, toggleSettings, startInspection,
                     stopInspection, clearChecks, onSpeech, matchItems, speechAliases };   // for tests
  })();
})();
