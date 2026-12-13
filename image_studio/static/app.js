'use strict';
const $ = id => document.getElementById(id);
const sleep = ms => new Promise(r => setTimeout(r, ms));
const S = { refs: [], mode: 'create', status: null, current: null, source: null, job: null, jobKind: null, jobMode: null,
            history: [], next: null, view: 'source', size: 0, magicWanted: undefined, modelsFilled: false, sizesFilled: false };
const store = (k, v) => { try { return v === undefined ? localStorage.getItem('ids.' + k) : localStorage.setItem('ids.' + k, v); } catch { return null; } };
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const limits = () => S.status?.limits || { maxUploadMb: 25, maxPrompt: 4000, maxRefs: 3 };

function toast(msg, kind = '') {
  const t = el('div', { className: 'toast ' + kind, textContent: msg });
  if (kind === 'err') t.setAttribute('role', 'alert');
  $('toasts').appendChild(t);
  setTimeout(() => t.remove(), kind === 'err' ? 9000 : 3500);
}

// ---------------------------------------------------------------- network
async function api(path, opts = {}) {
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), opts.timeout || 30000);
  let r;
  try {
    r = await fetch(path, { method: opts.method || 'GET', signal: ctl.signal,
      headers: opts.json ? { 'Content-Type': 'application/json' } : {}, body: opts.json ? JSON.stringify(opts.json) : undefined });
  } catch (e) {
    throw new Error(e.name === 'AbortError' ? 'The server took too long to answer' : 'Server not reachable');
  } finally { clearTimeout(timer); }
  if (r.status === 401) { location.reload(); throw new Error('Signed out'); }
  let data = null; try { data = await r.json(); } catch { /* not JSON */ }
  if (!r.ok) { const e = new Error(data?.error || `Request failed (${r.status})`); e.status = r.status; throw e; }
  return data;
}
const imgUrl = n => '/images/' + encodeURIComponent(n), thumbUrl = n => '/thumbs/' + encodeURIComponent(n);

// ---------------------------------------------------------------- backend status
async function refreshStatus() {
  try { S.status = await api('/api/status'); } catch { setBackend('failed', 'Server not reachable'); return; }
  const b = S.status.backend, dev = deviceLabel(S.status.device); S.device = S.status.device || {};
  setBackend(b.state, b.state === 'ready' && dev ? `Ready · ${dev}` : b.message, b.state === 'ready' && dev ? `${b.message} · ${dev}` : b.message);
  const blocking = !!S.status.blocking || b.state === 'failed';
  if (blocking !== S.blocking) { S.blocking = blocking; renderStage(); }
  $('logout').hidden = !S.status.auth;
  const w = S.status.warnings || [], blockingNow = !!S.status.blocking; $('warn').hidden = !w.length || blockingNow; $('warn').textContent = w.join(' ');
  $('prompt').maxLength = limits().maxPrompt;
  if (!S.sizesFilled) fillStatic();
  if (b.state === 'ready' && !S.modelsFilled) fillModels();
  const m = S.status.magic; $('magic').disabled = !m.available;
  $('magicSub').textContent = m.available
    ? 'Experimental. Rewrites a short prompt into a detailed caption. Very slow with the INT8 encoder on a Mac (minutes).'
    : 'Needs the LoRA file in ComfyUI/models/loras (see the README)';
  if (!m.available) $('magic').checked = false;
  else if (S.magicWanted === undefined) { S.magicWanted = store('magic') === '1'; $('magic').checked = S.magicWanted; }
  updateMagicWarn(); updateGo();
}
function setBackend(state, msg, tip) {
  $('dot').className = 'dot ' + (state === 'ready' ? 'ready' : state === 'failed' ? 'failed' : '');
  $('backend').textContent = msg; $('backend').title = tip || msg; $('retry').hidden = state !== 'failed';
}
function deviceLabel(d) {
  if (!d || !d.type) return '';
  if (d.type === 'mps') return 'Apple GPU';
  if (d.type === 'cpu') return 'CPU (slow)';
  if (d.type === 'cuda') return (d.name || '').replace(/^cuda:\d+\s*/i, '').replace(/\s*:\s*cuda\w*$/i, '').trim() || 'NVIDIA GPU';
  return d.type.toUpperCase();
}
function fillStatic() {
  S.sizesFilled = true;
  const wrap = $('sizes'); wrap.replaceChildren();
  S.status.sizes.forEach((s, i) => {
    const k = 26 / Math.max(s.w, s.h), box = el('i');
    box.style.width = Math.round(s.w * k) + 'px'; box.style.height = Math.round(s.h * k) + 'px';
    const b = el('button', { className: 'chip', type: 'button', title: s.name }, box, el('span', { textContent: s.name.replace(/^\w+ /, '') }));
    b.onclick = () => { S.size = i; store('size', i); markSize(); updateEta(); }; wrap.appendChild(b);
  });
  S.size = Math.min(+(store('size') || 0), S.status.sizes.length - 1); markSize(); renderExamples();
}
function markSize() { [...$('sizes').children].forEach((c, i) => { c.classList.toggle('on', i === S.size); c.setAttribute('aria-pressed', i === S.size); }); }
function renderExamples() {
  const ex = S.mode === 'edit' ? S.status.editExamples.map(t => ({ name: t, text: t })) : S.status.examples;
  const sel = $('examples'); sel.replaceChildren(el('option', { value: '', textContent: 'Examples…' }));
  ex.forEach((e, i) => sel.appendChild(el('option', { value: i, textContent: e.name.slice(0, 40) })));
  sel.onchange = () => { const v = sel.value; if (v !== '') setPrompt(ex[v].text); sel.value = ''; };
}
function setPrompt(t) { $('prompt').value = t; store('prompt', t); updateGo(); $('prompt').focus(); }
function fillModels() {
  S.modelsFilled = true;
  for (const k of ['unet', 'clip', 'vae']) {
    const items = S.status.models[k], sel = $(k);
    sel.replaceChildren(...(items.length ? items.map(i => el('option', { value: i, textContent: i })) : [el('option', { value: '', textContent: 'None found' })]));
    const saved = store('model.' + k); sel.value = items.includes(saved) ? saved : S.status.defaults[k];
    sel.onchange = () => store('model.' + k, sel.value);
  }
}
$('retry').onclick = async () => { try { await api('/api/backend/restart', { method: 'POST' }); S.modelsFilled = false; toast('Restarting ComfyUI…'); } catch (e) { toast(e.message, 'err'); } };
$('logout').onclick = async () => { try { await fetch('/logout', { method: 'POST' }); } finally { location.reload(); } };

// ---------------------------------------------------------------- modes & stage
function setMode(m) {
  S.mode = m; store('mode', m);
  for (const [id, on] of [['tabCreate', m === 'create'], ['tabEdit', m === 'edit']]) { $(id).classList.toggle('on', on); $(id).setAttribute('aria-selected', on); }
  $('editBox').hidden = m !== 'edit'; $('sizeRow').hidden = m === 'edit';
  $('promptLab').textContent = m === 'edit' ? 'What should change?' : 'Prompt';
  $('prompt').placeholder = m === 'edit' ? 'e.g. Change the sky to a clear starry night' : 'Describe the image. Put any text you want drawn in quotes.';
  $('go').textContent = m === 'edit' ? 'Edit image' : 'Generate';
  if (m === 'edit') S.view = S.source ? 'source' : 'result';
  if (S.status) renderExamples();
  renderStage(); updateGo();
}
$('tabCreate').onclick = () => setMode('create'); $('tabEdit').onclick = () => setMode('edit');
$('vSource').onclick = () => { S.view = 'source'; renderStage(); }; $('vResult').onclick = () => { S.view = 'result'; renderStage(); };

function renderStage() {
  const body = $('stageBody'); body.replaceChildren(); hideCursor();
  const editing = S.mode === 'edit';
  $('viewsw').hidden = !(editing && S.source && S.current);
  $('vSource').classList.toggle('on', S.view === 'source'); $('vResult').classList.toggle('on', S.view === 'result');
  if (editing && S.view === 'source') {
    if (!S.source) { body.append(el('div', { className: 'dropzone' }, el('b', { textContent: 'Drop an image here' }), el('br'), 'or paste it, or use “Choose image…”')); return; }
    const img = el('img', { src: S.source.data, draggable: false, alt: 'The image you are editing' });
    body.append(el('div', { className: 'srcwrap' }, img, M.canvas)); return;
  }
  if (S.blocking) { body.append(setupCard()); return; }
  if (S.current) {
    const img = el('img', { className: 'result', src: imgUrl(S.current.image), alt: S.current.info?.prompt || 'Generated image' });
    img.onclick = () => openLightbox(S.current); body.append(img); return;
  }
  const e = el('div', { className: 'empty' }, el('h2', { textContent: 'What do you want to make?' }), 'Write a prompt on the left and press Generate. Try one of these:');
  const ex = el('div', { className: 'ex' }); e.append(ex);
  (S.status?.examples || []).forEach(x => ex.append(el('button', { className: 'btn sm', textContent: x.name, onclick: () => setPrompt(x.text) })));
  body.append(e);
}

const HF_PAGES = [['the model files', 'https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy'], ['the GGUF file', 'https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF']];
const gb = n => (n / 1e9).toFixed(n < 1e9 ? 2 : 1);
const hfLink = (text, href) => el('a', { href, target: '_blank', rel: 'noopener noreferrer', textContent: text });

function setupCard() {
  const failed = S.status?.backend.state === 'failed', win = /win/i.test(navigator.userAgent) && !/darwin|mac/i.test(navigator.userAgent);
  const cmd = win ? 'setup.bat' : './setup.sh', why = failed ? [S.status.backend.message] : (S.status?.warnings || []);
  const copy = el('button', { className: 'btn sm', textContent: 'Copy', onclick: async () => { try { await navigator.clipboard.writeText(cmd); toast('Copied'); } catch { toast('Select the text and copy it', 'err'); } } });
  const again = el('button', { className: 'btn', textContent: 'Check again', onclick: recheck });
  const manual = el('ol', {},
    el('li', { textContent: 'Open a terminal in the project folder.' }),
    el('li', {}, 'Run ', el('code', { textContent: cmd }), ' ', copy, el('br'), el('small', { className: 'hint', textContent: 'It installs what is missing and downloads the model files (about 16 GB the first time). It can be run again safely.' })),
    el('li', { textContent: 'When it finishes, come back and click “Check again”.' }));
  const card = el('div', { className: 'setup' },
    el('h2', { textContent: failed ? 'The image engine did not start' : 'One more step before you can create images' }),
    el('p', { textContent: failed ? 'ComfyUI, the engine behind this app, could not start:' : 'The app is running, but something it needs is missing:' }),
    el('ul', {}, ...why.map(t => el('li', { textContent: t }))));
  if (failed) card.append(manual);
  else { card.append(downloadPanel(), el('details', { className: 'manual' }, el('summary', { textContent: 'Or set it up from a terminal instead' }), manual)); setTimeout(resumeDownloadView, 0); }
  card.append(el('div', { className: 'row' }, again));
  return card;
}

function downloadPanel() {
  const token = el('input', { id: 'dlToken', type: 'password', autocomplete: 'new-password', spellcheck: false, placeholder: 'hf_…', maxLength: 220 });
  token.setAttribute('aria-label', 'Hugging Face token');
  const ok = el('input', { id: 'dlOk', type: 'checkbox' });
  const go = el('button', { id: 'dlGo', className: 'btn primary shrink', textContent: 'Download the models', onclick: startDownload });
  const stop = el('button', { id: 'dlStop', className: 'btn', textContent: 'Cancel', hidden: true, onclick: async () => { try { await api('/api/setup/cancel', { method: 'POST' }); } catch (e) { toast(e.message, 'err'); } } });
  return el('div', { className: 'dl', id: 'dlBox' },
    el('h3', { textContent: 'Download the model files here (about 16 GB)' }),
    el('ol', {},
      el('li', {}, 'Open ', hfLink(HF_PAGES[0][0], HF_PAGES[0][1]), ' and ', hfLink(HF_PAGES[1][0], HF_PAGES[1][1]), ' and click ', el('b', { textContent: 'Agree' }), ' on both licence pages.'),
      el('li', {}, 'Create a ', el('b', { textContent: 'read' }), ' token at ', hfLink('huggingface.co/settings/tokens', 'https://huggingface.co/settings/tokens'), ' and paste it here.')),
    el('div', { className: 'dlform', id: 'dlForm' },
      el('label', { className: 'lab', htmlFor: 'dlToken', textContent: 'Hugging Face token' }), token,
      el('label', { className: 'check' }, ok, ' I accepted the Ideogram 4.6 Non-Commercial licence on both pages'),
      el('div', { className: 'row' }, go, stop),
      el('div', { className: 'hint', textContent: 'The token is used for this download only: it goes to this app on your computer, is handed to the downloader, and is never saved. Use a read-only token and delete it afterwards if you like.' })),
    el('div', { id: 'dlProg', className: 'dlprog', role: 'status', 'aria-live': 'polite' }));
}

function dlMessage(text, bad) { const m = $('dlProg'); if (m) m.replaceChildren(el('div', { className: bad ? 'dlmsg bad' : 'dlmsg', textContent: text })); }

function renderDownload(v) {
  const box = $('dlProg'); if (!box) return;
  const running = v.state === 'running';
  if ($('dlStop')) $('dlStop').hidden = !running;
  for (const id of ['dlGo', 'dlToken', 'dlOk']) if ($(id)) $(id).disabled = running;
  if (!v.files.length && v.state !== 'error') { box.replaceChildren(el('div', { className: 'dlmsg', textContent: v.message || 'Starting…' })); return; }
  const rows = v.files.map(f => {
    const pct = f.total ? Math.min(100, f.done / f.total * 100) : 0, bar = el('div');
    bar.style.width = pct + '%';
    const state = f.state === 'verifying' ? 'checking…' : f.state === 'done' ? 'done' : `${gb(f.done)} / ${gb(f.total)} GB`;
    return el('div', { className: 'dlrow' }, el('span', { textContent: f.name }), el('em', { textContent: state }), el('div', { className: 'bar' }, bar));
  });
  const now = Date.now(), pct = v.total ? Math.round(v.done / v.total * 100) : 0;
  let eta = '';
  if (running && S.dlLast && v.done > S.dlLast.done && now > S.dlLast.t) {
    const rate = (v.done - S.dlLast.done) / ((now - S.dlLast.t) / 1000);
    S.dlRate = S.dlRate ? S.dlRate * 0.7 + rate * 0.3 : rate;
    eta = ` · about ${fmtDur((v.total - v.done) / S.dlRate)} left at ${(S.dlRate / 1e6).toFixed(1)} MB/s`;
  }
  if (running) S.dlLast = { t: now, done: v.done };
  const head = el('div', { className: 'dlmsg' + (v.state === 'error' ? ' bad' : ''), textContent: running ? `${pct}% · ${gb(v.done)} of ${gb(v.total)} GB${eta}` : v.message });
  box.replaceChildren(head, ...(v.state === 'error' && !rows.length ? [] : rows));
}

async function pollDownload() {
  if (S.dlTimer) return;
  const tick = async () => {
    S.dlTimer = null; let v;
    try { v = await api('/api/setup'); } catch (e) { S.dlTimer = setTimeout(tick, 3000); return; }
    S.dl = v; renderDownload(v);
    if (v.state === 'running') { S.dlTimer = setTimeout(tick, 1000); return; }
    S.dlLast = S.dlRate = null;
    if (v.state === 'done') { toast('Models downloaded', 'ok'); await waitUntilReady(); }
  };
  tick();
}
async function resumeDownloadView() {
  try { const v = await api('/api/setup'); if (v.state === 'idle') return; S.dl = v; renderDownload(v); if (v.state === 'running') pollDownload(); } catch { /* not important */ }
}
async function waitUntilReady() {
  for (let i = 0; i < 45; i++) {
    await refreshStatus();
    if (!S.blocking && S.status?.backend.state === 'ready') { S.modelsFilled = false; await refreshStatus(); renderStage(); toast('Ready. Write a prompt and press Generate.', 'ok'); return; }
    await sleep(1500);
  }
  dlMessage('The files are downloaded, but the engine did not pick them up. Try “Check again”.', true);
}
async function startDownload() {
  const token = $('dlToken').value.trim();
  if (!$('dlOk').checked) return dlMessage('Please tick the licence box first.', true);
  if (!token) return dlMessage('Paste your Hugging Face token first.', true);
  try {
    await api('/api/setup/download', { method: 'POST', json: { token, accepted: true } });
    $('dlToken').value = '';                              // gone from the page at once
    S.dlLast = S.dlRate = null; pollDownload();
  } catch (e) { dlMessage(e.message, true); }
}
async function recheck() {
  try {
    if (S.status?.backend.state === 'failed') await api('/api/backend/restart', { method: 'POST' });
    else await api('/api/backend/recheck', { method: 'POST' });
    S.modelsFilled = false; await refreshStatus(); renderStage();
    toast(S.blocking ? 'Still not ready. Check the steps above.' : 'All set', S.blocking ? 'err' : 'ok');
  } catch (e) { toast(e.message, 'err'); }
}

// ---------------------------------------------------------------- reading images
function fileToDataUrl(file) { return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(new Error('Could not read that file')); r.readAsDataURL(file); }); }
async function readImage(file) {
  if (!file.type.startsWith('image/')) throw new Error('That file is not an image');
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error('Could not read that image')); i.src = url; });
    const scale = Math.min(1, 2048 / Math.max(img.naturalWidth, img.naturalHeight));    // the model works at about 1 megapixel anyway
    const room = limits().maxUploadMb * 1024 * 1024 * 0.7;                              // data URLs are a third bigger
    if (scale === 1 && file.size <= room && /^image\/(png|jpeg|webp)$/.test(file.type))
      return { data: await fileToDataUrl(file), w: img.naturalWidth, h: img.naturalHeight };
    const c = el('canvas', { width: Math.round(img.naturalWidth * scale), height: Math.round(img.naturalHeight * scale) });
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return { data: c.toDataURL(file.type === 'image/jpeg' || file.size > room ? 'image/jpeg' : 'image/png', 0.92), w: c.width, h: c.height };
  } finally { URL.revokeObjectURL(url); }
}

// ---------------------------------------------------------------- source image & mask
const M = { canvas: el('canvas'), ex: el('canvas'), size: 48, erase: false, has: false, undo: [], drawing: false, last: null };
M.canvas.setAttribute('aria-label', 'Mask: paint over the area that should change');
M.ctx = M.canvas.getContext('2d'); M.ectx = M.ex.getContext('2d', { willReadFrequently: true });
function initMask(w, h) {
  const sc = Math.min(1, 1024 / Math.max(w, h));
  M.canvas.width = M.ex.width = Math.max(1, Math.round(w * sc)); M.canvas.height = M.ex.height = Math.max(1, Math.round(h * sc));
  M.undo = []; updateMaskUi();
}
function redrawMask() {
  const c = M.ctx; c.globalCompositeOperation = 'source-over'; c.clearRect(0, 0, M.canvas.width, M.canvas.height); c.drawImage(M.ex, 0, 0);
  c.globalCompositeOperation = 'source-in'; c.fillStyle = 'rgb(255,70,70)'; c.fillRect(0, 0, M.canvas.width, M.canvas.height); c.globalCompositeOperation = 'source-over';
}
function stroke(a, b) {
  const lw = M.size * (M.canvas.width / 1024) * 2;
  for (const [ctx, col] of [[M.ectx, '#fff'], [M.ctx, 'rgb(255,70,70)']]) {
    ctx.globalCompositeOperation = M.erase ? 'destination-out' : 'source-over'; ctx.strokeStyle = ctx.fillStyle = col; ctx.lineWidth = lw; ctx.lineCap = ctx.lineJoin = 'round';
    ctx.shadowColor = col; ctx.shadowBlur = lw * .18; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x + .01, b.y); ctx.stroke(); ctx.shadowBlur = 0; ctx.globalCompositeOperation = 'source-over';
  }
}
function pt(e) { const r = M.canvas.getBoundingClientRect(); return { x: (e.clientX - r.left) * M.canvas.width / r.width, y: (e.clientY - r.top) * M.canvas.height / r.height }; }
function cursorAt(e) {
  const r = M.canvas.getBoundingClientRect(), cur = $('brushCursor'), d = M.size * 2 * (M.canvas.width / 1024) * r.width / M.canvas.width;
  cur.style.display = 'block'; cur.style.width = cur.style.height = d + 'px'; cur.style.left = e.clientX + 'px'; cur.style.top = e.clientY + 'px';
}
function hideCursor() { $('brushCursor').style.display = 'none'; }
M.canvas.addEventListener('pointerdown', e => {
  e.preventDefault(); try { M.canvas.setPointerCapture(e.pointerId); } catch { /* not all pointers can be captured */ } M.drawing = true;
  M.undo.push(M.ectx.getImageData(0, 0, M.ex.width, M.ex.height)); if (M.undo.length > 20) M.undo.shift();
  M.last = pt(e); stroke(M.last, M.last); M.has = true;
});
M.canvas.addEventListener('pointermove', e => { cursorAt(e); if (!M.drawing) return; const p = pt(e); stroke(M.last, p); M.last = p; });
M.canvas.addEventListener('pointerup', () => { M.drawing = false; updateMaskUi(); });
M.canvas.addEventListener('pointercancel', () => { M.drawing = false; updateMaskUi(); });
M.canvas.addEventListener('pointerleave', hideCursor);
function updateMaskUi() {
  const d = M.ectx.getImageData(0, 0, M.ex.width, M.ex.height).data; let has = false;
  for (let i = 3; i < d.length; i += 4) if (d[i] > 8) { has = true; break; }
  M.has = has;
  $('maskHint').textContent = has ? 'Only the painted area will change. Everything else is kept exactly as it is.'
    : 'Paint over what should change. Everything outside is kept exactly as it is. Leave it empty and the model decides.';
}
function maskDataUrl() {
  if (!M.has) return null;
  const t = el('canvas', { width: M.ex.width, height: M.ex.height }), c = t.getContext('2d');
  c.fillStyle = '#000'; c.fillRect(0, 0, t.width, t.height); c.drawImage(M.ex, 0, 0); return t.toDataURL('image/png');
}
function doUndo() { const s = M.undo.pop(); if (!s) return; M.ectx.putImageData(s, 0, 0); redrawMask(); updateMaskUi(); }
$('undo').onclick = doUndo;
$('clearMask').onclick = () => { M.undo.push(M.ectx.getImageData(0, 0, M.ex.width, M.ex.height)); M.ectx.clearRect(0, 0, M.ex.width, M.ex.height); redrawMask(); updateMaskUi(); };
function setBrush(erase) { M.erase = erase; for (const [id, on] of [['brush', !erase], ['eraser', erase]]) { $(id).classList.toggle('on', on); $(id).setAttribute('aria-pressed', on); } }
$('brush').onclick = () => setBrush(false); $('eraser').onclick = () => setBrush(true);
$('brushSize').oninput = e => { M.size = +e.target.value; store('brush', M.size); };
M.size = +(store('brush') || 48); $('brushSize').value = M.size;
$('aboutBtn').onclick = () => { $('aboutVer').textContent = S.status?.version ? 'v' + S.status.version : ''; if (!$('about').open) $('about').showModal(); };
$('aboutClose').onclick = () => $('about').close();
$('about').addEventListener('click', e => { if (e.target === $('about')) $('about').close(); });
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z' && S.mode === 'edit' && !['TEXTAREA', 'INPUT'].includes(document.activeElement.tagName)) { e.preventDefault(); doUndo(); }
});

async function setSource(file) {
  try { S.source = await readImage(file); } catch (e) { return toast(e.message, 'err'); }
  initMask(S.source.w, S.source.h); S.view = 'source';
  if (S.mode !== 'edit') setMode('edit'); else { renderStage(); updateGo(); }
}
async function addRef(file) {
  if (S.refs.length >= limits().maxRefs) return toast(`Up to ${limits().maxRefs} reference images`, 'err');
  try { S.refs.push(await readImage(file)); renderRefs(); } catch (e) { toast(e.message, 'err'); }
}
$('choose').onclick = () => $('file').click();
$('file').onchange = e => { if (e.target.files[0]) setSource(e.target.files[0]); e.target.value = ''; };
const stage = $('stage');
stage.addEventListener('dragover', e => { if (S.mode === 'edit') { e.preventDefault(); stage.classList.add('over'); } });
stage.addEventListener('dragleave', () => stage.classList.remove('over'));
stage.addEventListener('drop', e => { e.preventDefault(); stage.classList.remove('over'); const f = [...e.dataTransfer.files].find(f => f.type.startsWith('image/')); if (f) setSource(f); });
window.addEventListener('paste', e => {
  const f = [...(e.clipboardData?.files || [])].find(f => f.type.startsWith('image/')); if (!f) return;
  if (S.mode === 'edit' && S.source) addRef(f); else setSource(f);
});
async function useAsSource(name) {
  try { const blob = await (await fetch(imgUrl(name))).blob(); await setSource(new File([blob], name, { type: blob.type })); }
  catch { toast('Could not load that image', 'err'); }
}
$('useCurrent').onclick = () => S.current && useAsSource(S.current.image);

// ---------------------------------------------------------------- reference images
function renderRefs() {
  const box = $('refs'); box.replaceChildren();
  if (!S.refs.length) box.append(el('span', { className: 'none', textContent: 'Drop images here' }));
  S.refs.forEach((r, i) => {
    const x = el('button', { type: 'button', textContent: '×', title: 'Remove', onclick: () => { S.refs.splice(i, 1); renderRefs(); } });
    x.setAttribute('aria-label', `Remove reference image ${i + 2}`);
    box.append(el('div', { className: 'rf' }, el('img', { src: r.data, alt: `Reference image ${i + 2}`, title: `Image ${i + 2}` }), el('b', { textContent: `#${i + 2}` }), x));
  });
  $('addRef').disabled = S.refs.length >= limits().maxRefs;
}
$('addRef').onclick = () => $('refFile').click();
$('refFile').onchange = e => { [...e.target.files].forEach(addRef); e.target.value = ''; };
const refbox = $('refs');
refbox.addEventListener('dragover', e => { e.preventDefault(); e.stopPropagation(); refbox.classList.add('over'); });
refbox.addEventListener('dragleave', () => refbox.classList.remove('over'));
refbox.addEventListener('drop', e => { e.preventDefault(); e.stopPropagation(); refbox.classList.remove('over'); [...e.dataTransfer.files].filter(f => f.type.startsWith('image/')).forEach(addRef); });

// ---------------------------------------------------------------- magic prompt
$('magic').onchange = () => { S.magicWanted = $('magic').checked; store('magic', S.magicWanted ? '1' : '0'); updateMagicWarn(); updateEta(); };
function showCaption(text, label, canUse = true) { $('cap').value = text; $('capLab').textContent = label; $('capBox').hidden = false; $('capUse').hidden = !canUse; }
$('capClose').onclick = () => { $('capBox').hidden = true; };
$('capUse').onclick = () => { setPrompt($('cap').value); $('magic').checked = false; S.magicWanted = false; store('magic', '0'); $('capBox').hidden = true; toast('Prompt replaced. Magic Prompt is off for this one.', 'ok'); };
$('expandBtn').onclick = () => submit('expand');

// ---------------------------------------------------------------- generate
function updateGo() {
  const ready = S.status?.backend.state === 'ready' && !S.blocking, text = $('prompt').value.trim().length > 0, need = S.mode === 'edit' && !S.source;
  $('go').disabled = !ready || !!S.job || !text || need;
  $('expandBtn').disabled = !S.status?.magic.available || !ready || !!S.job || !text || need;
  $('useCurrent').disabled = !S.current;
  const n = $('prompt').value.length, max = limits().maxPrompt;
  $('count').hidden = n < max * 0.8; $('count').textContent = `${n} / ${max}`; $('count').classList.toggle('bad', n >= max);
  updateEta();
}
function fmtDur(sec) { sec = Math.max(1, Math.round(sec)); if (sec < 90) return sec + ' s'; const m = Math.floor(sec / 60); if (m < 120) return `${m} min ${sec % 60 ? (sec % 60) + ' s' : ''}`.trim(); return `${(sec / 3600).toFixed(1)} hours`; }
function updateEta() {
  const box = $('eta'); if (!S.status || S.job || S.blocking) { box.textContent = ''; return; }
  const steps = +$('steps').value || 12, size = S.status.sizes[S.size] || S.status.sizes[0];
  const mp = S.mode === 'edit' ? 1 : size.w * size.h / 1e6;
  const rates = S.history.map(h => h.info).filter(i => i && i.seconds && i.steps && i.width && i.height && i.mode === S.mode && !i.magic)
    .slice(0, 8).map(i => i.seconds / (i.width * i.height / 1e6 * i.steps)).sort((a, b) => a - b);
  const type = S.device?.type; let t;
  if (rates.length) t = `About ${fmtDur(rates[rates.length >> 1] * mp * steps)}, based on your recent images`;
  else if (type === 'cpu') t = 'On the CPU, expect several minutes per step. Start small: 512×512 and 6-8 steps.';
  else t = 'The first image also loads the models, so it takes a bit longer';
  if ($('magic').checked && !$('magic').disabled) t += ' (Magic Prompt adds a slow captioning step)';
  box.textContent = t;
}
function updateMagicWarn() {
  const w = $('magicWarn'), on = $('magic').checked && !$('magic').disabled;
  w.hidden = !(on && S.device?.type !== 'cuda');
  if (!w.hidden) w.textContent = 'Heads up: on this machine Magic Prompt can take many minutes before your image even starts (it writes the caption one token at a time). Turn it off for normal use.';
}
$('prompt').oninput = () => { store('prompt', $('prompt').value); updateGo(); };
$('steps').oninput = () => { $('stepsVal').textContent = $('steps').value; store('steps', $('steps').value); updateEta(); };
$('dice').onclick = () => { $('seed').value = ''; };
function payload(kind) {
  const size = S.status.sizes[S.size] || S.status.sizes[0], seedTxt = $('seed').value.trim();
  const b = { mode: kind || S.mode, prompt: $('prompt').value, steps: +$('steps').value || 12, seed: /^\d+$/.test(seedTxt) ? +seedTxt : 0,
    width: size.w, height: size.h, magic: $('magic').checked && !$('magic').disabled,
    models: { unet: $('unet').value, clip: $('clip').value, vae: $('vae').value } };
  if (S.mode === 'edit' && S.source) {
    b.image = S.source.data; b.image_w = S.source.w; b.image_h = S.source.h;
    if (S.refs.length) b.refs = S.refs.map(r => ({ data: r.data, w: r.w, h: r.h }));
    if (kind !== 'expand') { const m = maskDataUrl(); if (m) b.mask = m; }
  }
  return b;
}
async function submit(kind) {
  if (S.job) return;
  const b = payload(kind); if (!b.prompt.trim()) return toast('Write a prompt first', 'err');
  setStatus(kind === 'expand' ? 'Expanding prompt…' : 'Sending…'); $('go').disabled = true; $('expandBtn').disabled = true;
  try {
    const j = await api('/api/jobs', { method: 'POST', json: b, timeout: 180000 });
    track(j.id, kind || S.mode, S.mode);
  } catch (e) { setStatus(e.message, true); toast(e.message, 'err'); updateGo(); }
}
function track(id, kind, mode) {
  S.job = id; S.jobKind = kind; S.jobMode = mode; store('job', JSON.stringify({ id, kind, mode }));
  $('cancel').disabled = false; showBusy(true); poll(id);
}
function endJob() { S.job = null; store('job', ''); showBusy(false); document.title = 'Private Image Studio'; }
async function poll(id) {
  let failures = 0;
  while (S.job === id) {
    await sleep(failures ? Math.min(5000, 800 * (failures + 1)) : 800);
    if (S.job !== id) return;
    let j;
    try { j = await api('/api/jobs/' + id); failures = 0; }
    catch (e) {
      if (e.status === 404) { endJob(); setStatus('The server no longer knows this job (it may have restarted).', true); updateGo(); return; }
      if (++failures > 1) setStatus('Reconnecting…'); continue;
    }
    if (j.state === 'running' && j.stopping) {            // Stop was pressed; wait until the server confirms it
      const text = `Stopping · ${j.elapsed || 0}s`;
      $('busyText').textContent = text; setStatus(text); setBar(null); $('cancel').disabled = true;
      continue;
    }
    if (j.state === 'queued' || j.state === 'running') {
      const verb = S.jobKind === 'expand' ? 'Expanding prompt' : S.jobMode === 'edit' ? 'Editing' : 'Generating';
      const part = j.state === 'queued' ? (j.ahead ? `waiting, ${j.ahead} ahead` : 'waiting')
        : j.max ? (j.unit === 'tokens' ? `writing caption (Magic Prompt), token ${j.step}/${j.max} (it may stop earlier)` : `step ${j.step}/${j.max}`)
        : (S.jobKind === 'expand' ? 'thinking' : 'preparing');
      const text = `${verb} · ${part} · ${j.elapsed || 0}s`;
      $('busyText').textContent = text; setStatus(text); setBar(j.progress);
      document.title = (j.max && j.unit !== 'tokens' ? `(${j.step}/${j.max}) ` : '') + 'Private Image Studio';
      continue;
    }
    const kind = S.jobKind; endJob();
    if (j.state === 'done') {
      setStatus(j.message);
      if (kind === 'expand') showCaption(j.expanded || '(empty)', 'Expanded prompt (edit it, then “Use this prompt”)');
      else { if (j.expanded) showCaption(j.expanded, 'Caption used for this image', false); S.view = 'result'; toast('Done · ' + j.message, 'ok'); await loadHistory(j.image); }
    } else if (j.state === 'cancelled') { setStatus(j.message || 'Cancelled'); if (/restarted|still finishing/.test(j.message || '')) toast(j.message); }
    else { setStatus('Error: ' + j.message, true); toast(j.message, 'err'); }
    updateGo();
  }
}
async function resume() {
  let saved; try { saved = JSON.parse(store('job') || 'null'); } catch { saved = null; }
  if (!saved?.id) return;
  try {
    const j = await api('/api/jobs/' + saved.id);
    if (j.state === 'queued' || j.state === 'running') { if (saved.mode === 'edit' && S.mode !== 'edit') setMode('edit'); track(saved.id, saved.kind, saved.mode); toast('Picked up the job that was running'); return; }
    if (j.state === 'done' && j.image && saved.kind !== 'expand') { toast('Your image finished while you were away', 'ok'); await loadHistory(j.image); }
  } catch { /* the server forgot it */ }
  store('job', '');
}
function showBusy(b) { $('busy').style.display = b ? 'block' : 'none'; $('cancel').hidden = !b; if (b) setBar(null); }
function setBar(p) { const bar = $('bar'); bar.classList.toggle('indet', p == null); bar.firstElementChild.style.width = p == null ? '' : (p * 100) + '%'; }
function setStatus(t, err) { $('status').textContent = t; $('status').className = 'status' + (err ? ' err' : ''); }
$('go').onclick = () => { if (!$('go').disabled) submit(); };
$('cancel').onclick = async () => {
  if (!S.job) return; $('cancel').disabled = true; setStatus('Stopping…'); $('busyText').textContent = 'Stopping…';
  try { await api('/api/jobs/' + S.job + '/cancel', { method: 'POST' }); } catch (e) { $('cancel').disabled = false; toast(e.message, 'err'); }
};
document.addEventListener('keydown', e => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !$('go').disabled) submit(); });

// ---------------------------------------------------------------- gallery
function thumb(h) {
  const b = el('button', { className: 'th', type: 'button', title: (h.info.prompt || '').slice(0, 200) }, el('img', { src: thumbUrl(h.image), alt: '', loading: 'lazy' }));
  b.setAttribute('role', 'listitem'); b.setAttribute('aria-label', (h.info.prompt || h.image).slice(0, 120)); b.dataset.name = h.image;
  if (h.info.mode === 'edit') b.append(el('em', { textContent: 'EDIT' }));
  b.onclick = () => { S.view = 'result'; show(h); };
  return b;
}
function renderGallery() {
  const gal = $('gallery'); gal.replaceChildren();
  if (!S.history.length) gal.append(el('span', { className: 'none', textContent: 'Your images will appear here.' }));
  S.history.forEach(h => gal.append(thumb(h)));
  if (S.next) gal.append(el('button', { className: 'btn sm more', textContent: 'Load more', onclick: loadMore }));
  markSelected();
}
function markSelected() { document.querySelectorAll('.gallery .th').forEach(x => { const on = x.dataset.name === S.current?.image; x.classList.toggle('sel', on); on ? x.setAttribute('aria-current', 'true') : x.removeAttribute('aria-current'); }); }
async function loadHistory(select) {
  let page; try { page = await api('/api/history?limit=40'); } catch (e) { return toast(e.message, 'err'); }
  S.history = page.items; S.next = page.next; renderGallery();
  const target = S.history.find(h => h.image === select) || (S.current && S.history.find(h => h.image === S.current.image)) || S.history[0];
  if (target) show(target); else { S.current = null; renderStage(); $('tools').hidden = true; updateGo(); }
}
async function loadMore() {
  try { const page = await api('/api/history?limit=40&before=' + encodeURIComponent(S.next)); S.history.push(...page.items); S.next = page.next; renderGallery(); }
  catch (e) { toast(e.message, 'err'); }
}
function show(h) {
  S.current = h; $('tools').hidden = false; $('download').href = imgUrl(h.image); $('download').setAttribute('download', h.image);
  const i = h.info || {}, meta = $('meta'); meta.replaceChildren();
  if (i.seed) {
    meta.append(`seed ${i.seed} · ${i.steps} steps · ${i.size || ''}`);
    [i.mode === 'edit' && 'edit', i.magic && 'magic', i.masked && 'masked', i.refs && `${i.refs} ref${i.refs > 1 ? 's' : ''}`].filter(Boolean)
      .forEach(t => meta.append(el('span', { className: 'tag', textContent: t })));
  }
  markSelected(); renderStage(); updateGo();
}
$('reuse').onclick = () => {
  const i = S.current?.info || {}; if (!i.prompt) return; setPrompt(i.prompt);
  if (i.steps) { $('steps').value = i.steps; $('stepsVal').textContent = i.steps; }
  if (i.seed) $('seed').value = i.seed;
  const idx = S.status.sizes.findIndex(s => s.w === i.width && s.h === i.height); if (idx >= 0) { S.size = idx; markSize(); }
  toast('Settings restored');
};
$('editThis').onclick = async () => { if (!S.current) return; await useAsSource(S.current.image); $('prompt').value = ''; $('prompt').focus(); updateGo(); };
$('del').onclick = async () => {
  if (!S.current || !confirm('Delete this image? This cannot be undone.')) return;
  try { await api('/api/history/' + encodeURIComponent(S.current.image), { method: 'DELETE' }); S.current = null; await loadHistory(); toast('Deleted'); }
  catch (e) { toast(e.message, 'err'); }
};

// ---------------------------------------------------------------- lightbox
let lbOpener = null;
function openLightbox(h) {
  lbOpener = document.activeElement; S.lb = h; $('lbImg').src = imgUrl(h.image); $('lbImg').alt = h.info?.prompt || 'Generated image';
  $('lbCap').textContent = h.info?.prompt || ''; $('lightbox').style.display = 'flex'; $('lbClose').focus();
}
function closeLightbox() { $('lightbox').style.display = 'none'; if (lbOpener?.isConnected) lbOpener.focus(); }
function lbStep(d) { const i = S.history.findIndex(h => h.image === S.lb.image) + d; if (S.history[i]) openLightbox(S.history[i]); }
$('lightbox').onclick = e => { if (e.target.id !== 'lbImg') closeLightbox(); };
$('lbClose').onclick = closeLightbox; $('lbImg').onclick = () => lbStep(1);
document.addEventListener('keydown', e => {
  if ($('lightbox').style.display !== 'flex') return;
  if (e.key === 'Escape') closeLightbox(); else if (e.key === 'ArrowRight') lbStep(1); else if (e.key === 'ArrowLeft') lbStep(-1);
  else if (e.key === 'Tab') { e.preventDefault(); $('lbClose').focus(); }
});

// ---------------------------------------------------------------- init
$('prompt').value = store('prompt') || ''; $('steps').value = store('steps') || 12; $('stepsVal').textContent = $('steps').value;
renderRefs(); renderStage(); updateMaskUi();
(async () => {
  await refreshStatus();
  if (store('mode') === 'edit') setMode('edit');
  await loadHistory(); await resume(); updateGo();
})();
setInterval(() => { if (!document.hidden) refreshStatus(); }, 5000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refreshStatus(); });
