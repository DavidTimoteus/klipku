// Klipku UI (tanpa framework).
const $ = (id) => document.getElementById(id);
const isWeb = !window.klipku;
const K = window.klipku || {
  backendInfo: async () => {
    const res = await fetch('/web-info');
    if (!res.ok) throw new Error('Mesin web gagal dihubungi.');
    return res.json();
  },
  openExternal: (url) => window.open(url, '_blank', 'noopener,noreferrer'),
  pickVideo: () => pickBrowserFile('.mp4,.mov,.mkv,.webm,.m4v,.avi'),
  pickImage: () => pickBrowserFile('.png,.jpg,.jpeg,.webp'),
  pathForFile: (file) => file,
};

// Konfigurasi Kreator untuk layar awal & tombol "Dukung Kreator".
const CREATOR = {
  youtubeHandle: '@misterisia',
  youtubeUrl: 'https://www.youtube.com/@misterisia?sub_confirmation=1',
  saweriaUrl: 'https://saweria.co/rayacill',
};

let B = null; // { url, token }
let APP_VERSION = '';
let filePath = null;
let submitting = false;
let current = null; // id sesi yang sedang dibuka
let es = null; // EventSource progres
let settingsCache = null;
let ready = { ok: false, missing: [] };

const FORMAT_LABEL = { face916: 'Face 9:16', gaming916: 'Gaming', blurbg916: 'Blur BG', square: 'Square', landscape: 'Landscape' };
const V2_THEMES = {
  kacaunk: { name: 'Kacaunk', sub: 'Kanit Italic · Emas', active: ['#FFF8BE', '#FFE100', '#FF8E00'], hero: ['#FFFFFF', '#FFE500', '#FF6200'], settled: ['#FFFFFF', '#F2F6FC', '#DAE2F0'], accent: ['#D9FBFF', '#45E0FF', '#0077FF'], danger: ['#FFD6D6', '#FF3B30', '#9E0000'], stroke: '#000000', font: '"Kanit", "Poppins ExtraBold", sans-serif', fontWeight: 900, italic: true },
  'kacaunk-ori': { name: 'Kacaunk Ori', sub: 'Arimo Italic · 1 Baris', active: ['#FFF380', '#FFD600', '#FFB700'], hero: ['#FFF380', '#FFD600', '#FFB700'], settled: ['#FFFFFF', '#EFF2F9', '#E6EBF4'], accent: ['#D9FBFF', '#45E0FF', '#0077FF'], danger: ['#FFD6D6', '#FF3B30', '#9E0000'], stroke: '#000000', font: '"Arimo", "Liberation Sans", Arial, sans-serif', fontWeight: 700, italic: true, activeOnlyUppercase: true, heroScale: 1.055, wordGapBaseEm: 0.31, maxLineWidth: 980 },
  'neon-biru': { name: 'Neon Biru', sub: 'Cyan · Hero Hijau', active: ['#D9FBFF', '#45E0FF', '#0077FF'], hero: ['#FFFFFF', '#9BFF57', '#00B140'], settled: ['#FFFFFF', '#EBF3FF', '#C9D8EE'], accent: ['#FFF8BE', '#FFE100', '#FF8E00'], danger: ['#FFD6D6', '#FF3B30', '#9E0000'], stroke: '#070B18', font: '"Kanit", "Poppins ExtraBold", sans-serif', fontWeight: 900, italic: true },
  'merah-gta': { name: 'Merah GTA', sub: 'Merah · Hero Emas', active: ['#FFE0D6', '#FF5238', '#C80018'], hero: ['#FFFFFF', '#FFE500', '#FF6200'], settled: ['#FFFFFF', '#F5F2F2', '#DFD6D6'], accent: ['#D9FBFF', '#45E0FF', '#0077FF'], danger: ['#FFF0F0', '#FF1E42', '#880015'], stroke: '#0A0404', font: '"Kanit", "Poppins ExtraBold", sans-serif', fontWeight: 900, italic: true },
  'mono-putih': { name: 'Mono Putih', sub: 'Clean Broadcast', active: ['#FFFFFF', '#FFFFFF', '#E6ECF5'], hero: ['#FFF8BE', '#FFE100', '#FF8E00'], settled: ['#D8DEE9', '#C5CEDB', '#AEB8C7'], accent: ['#D9FBFF', '#45E0FF', '#0077FF'], danger: ['#FFD6D6', '#FF3B30', '#9E0000'], stroke: '#000000', font: '"Poppins ExtraBold", sans-serif', fontWeight: 800, italic: false },
};
let createSubEngine = 'gloss_v2';
let createSubTheme = 'kacaunk';
let _kanitLoaded = false;

function ensureKanitFont() {
  if (_kanitLoaded || !B) return;
  _kanitLoaded = true;
  const st = document.createElement('style');
  st.textContent =
    `@font-face { font-family: "Kanit"; src: url("${B.url}/fonts/Kanit-BlackItalic.ttf") format("truetype"); font-weight: 900; font-style: italic; font-display: swap; }\n` +
    `@font-face { font-family: "Arimo"; src: url("${B.url}/fonts/Arimo-Italic.ttf") format("truetype"); font-weight: 400 700; font-style: italic; font-display: swap; }`;
  document.head.append(st);
}

function initTabBars() {
  document.querySelectorAll('.tabbar[data-tabs]').forEach((bar) => {
    const btns = [...bar.querySelectorAll('.tab-btn')];
    btns.forEach((btn) => {
      btn.onclick = () => {
        const target = btn.dataset.tab;
        btns.forEach((b) => {
          const on = b === btn;
          b.classList.toggle('on', on);
          const pane = $(b.dataset.tab);
          if (pane) pane.classList.toggle('on', on);
        });
        if (target === 'ed-tab-layout') { gcRenderBoxes(); drawOverlay(); }
      };
    });
  });
}

function renderV2ThemeCards(boxId, activeId, onPick) {
  const box = $(boxId);
  if (!box) return;
  box.innerHTML = '';
  for (const [tid, th] of Object.entries(V2_THEMES)) {
    const grad = `linear-gradient(180deg, ${th.active.join(', ')})`;
    const sample = el('div', { class: 'tc-sample', style: `font-family:${th.font};font-style:${th.italic ? 'italic' : 'normal'}` },
      el('span', { style: `color:#fff;-webkit-text-stroke:1px ${th.stroke}` }, 'KATA '),
      el('span', { style: `background:${grad};-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent;filter:drop-shadow(0 0 6px ${th.active[1]}88)` }, 'AKTIF'));
    const card = el('button', { type: 'button', class: `theme-card${tid === activeId ? ' on' : ''}`, onclick: () => onPick(tid) },
      sample, el('span', { class: 'tc-name' }, th.name), el('span', { class: 'tc-sub' }, th.sub));
    box.append(card);
  }
}

function syncCreateSubtitleUi() {
  ensureKanitFont();
  const isClassic = createSubEngine === 'classic';
  if ($('create-v2-themes')) $('create-v2-themes').classList.toggle('hidden', isClassic);
  if ($('create-presets')) $('create-presets').classList.toggle('hidden', !isClassic);
  document.querySelectorAll('#create-sub-engine button').forEach((b) => b.classList.toggle('on', b.dataset.v === createSubEngine));
  renderV2ThemeCards('create-v2-themes', createSubTheme, (tid) => {
    createSubTheme = tid;
    if (tid === 'kacaunk-ori' && $('create-sub-motion') && $('create-sub-motion').value === 'kacaunk_duo_alt') {
      $('create-sub-motion').value = 'kacaunk_ori_1line';
    }
    syncCreateSubtitleUi();
  });
  if (typeof updateCloudCpuWarnings === 'function') updateCloudCpuWarnings();
}
document.querySelectorAll('#create-sub-engine button').forEach((b) => {
  b.onclick = () => { createSubEngine = b.dataset.v; syncCreateSubtitleUi(); };
});
initTabBars();
const STAGES = ['fetch', 'transcribe', 'detect', 'render'];
const STAGE_LABEL = { queued: 'Menunggu antrian', fetch: 'Ambil video', transcribe: 'Transkrip', detect: 'Cari momen', render: 'Render', done: 'Selesai', error: 'Gagal', cancelled: 'Dibatalkan' };
// bobot tiap tahap terhadap total progres (render paling lama)
const WEIGHT = { fetch: 0.15, transcribe: 0.30, detect: 0.10, render: 0.45 };
const RUNNING = ['queued', 'fetch', 'transcribe', 'detect', 'render'];

// ---------- util ----------

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(B.url + path, {
    method,
    headers: { 'X-Klipku-Token': B.token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `HTTP ${res.status}`);
  return data;
}
const media = (path) => `${B.url}${path}${path.includes('?') ? '&' : '?'}t=${B.token}`;

function pickBrowserFile(accept) {
  return new Promise((resolve) => {
    const input = el('input', { type: 'file', accept });
    input.onchange = () => resolve(input.files[0]);
    input.oncancel = () => resolve(null);
    input.click();
  });
}

async function uploadFile(kind, file, options) {
  const headers = { 'X-Klipku-Token': B.token };
  if (options) headers['X-Klipku-Session'] = encodeURIComponent(JSON.stringify(options));
  const res = await fetch(`${B.url}/web-upload/${kind}?filename=${encodeURIComponent(file.name)}`, {
    method: 'POST', headers, body: file,
  });
  const result = await res.json();
  if (!res.ok) throw new Error(result.detail || `HTTP ${res.status}`);
  return result;
}

let toastTimer;
function toast(msg, bad = false) {
  const t = $('toast');
  t.textContent = msg;
  t.className = 'toast' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add('hidden'), bad ? 7000 : 3500);
}

let _uiConfirmResolve = null;
window.uiConfirm = function uiConfirm(message, { title = 'Konfirmasi', okText = 'Lanjutkan', cancelText = 'Batal', danger = false } = {}) {
  const modal = $('ui-confirm-modal');
  if (!modal) return Promise.resolve(true);
  if (_uiConfirmResolve) {
    try { _uiConfirmResolve(false); } catch {}
    _uiConfirmResolve = null;
  }
  const prevFocus = document.activeElement;
  const titleEl = $('ui-confirm-title');
  const bodyEl = $('ui-confirm-body');
  const okBtn = $('ui-confirm-ok');
  const cancelBtn = $('ui-confirm-cancel');
  if (titleEl) titleEl.textContent = title;
  if (bodyEl) bodyEl.textContent = String(message || '');
  if (okBtn) {
    okBtn.textContent = okText;
    okBtn.classList.toggle('danger', Boolean(danger));
    okBtn.classList.toggle('primary', !danger);
  }
  if (cancelBtn) cancelBtn.textContent = cancelText;
  modal.classList.remove('hidden');

  return new Promise((resolve) => {
    const cleanup = (ans) => {
      modal.classList.add('hidden');
      window.removeEventListener('keydown', onKey, true);
      if (okBtn) okBtn.onclick = null;
      if (cancelBtn) cancelBtn.onclick = null;
      modal.onclick = null;
      _uiConfirmResolve = null;
      try { if (K && typeof K.focusWindow === 'function') K.focusWindow(); } catch {}
      requestAnimationFrame(() => {
        try { if (prevFocus && typeof prevFocus.focus === 'function' && document.contains(prevFocus)) prevFocus.focus(); } catch {}
      });
      resolve(ans);
    };
    const onKey = (ev) => {
      if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); cleanup(false); }
      else if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); cleanup(true); }
    };
    _uiConfirmResolve = cleanup;
    if (okBtn) okBtn.onclick = () => cleanup(true);
    if (cancelBtn) cancelBtn.onclick = () => cleanup(false);
    modal.onclick = (ev) => { if (ev.target === modal) cleanup(false); };
    window.addEventListener('keydown', onKey, true);
    requestAnimationFrame(() => { try { okBtn && okBtn.focus(); } catch {} });
  });
};

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) e.append(k);
  return e;
}

// grup tombol pilih-satu (format, durasi, dsb.)
function choice(id, onChange) {
  const box = $(id);
  const set = (v) => box.querySelectorAll('button').forEach((x) => {
    const on = x.dataset.v === v;
    x.classList.toggle('on', on);
    if (x.getAttribute('role') === 'radio' || box.getAttribute('role') === 'radiogroup') x.setAttribute('aria-checked', String(on));
  });
  box.addEventListener('click', (ev) => {
    const b = ev.target.closest('button');
    if (!b || !box.contains(b)) return;
    set(b.dataset.v);
    onChange && onChange(b.dataset.v);
  });
  return { get: () => (box.querySelector('button.on') || {}).dataset?.v, set };
}

function fmtDur(s) {
  if (!s && s !== 0) return '';
  s = Math.round(s);
  return s >= 3600 ? `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
function fmtElapsed(sec) {
  sec = Math.max(0, Math.round(sec));
  const m = Math.floor(sec / 60);
  return m ? `${m} mnt ${sec % 60} dtk` : `${sec} dtk`;
}
function overallPct(stage, pct) {
  if (stage === 'done') return 100;
  const i = STAGES.indexOf(stage);
  if (i < 0) return 0;
  const before = STAGES.slice(0, i).reduce((a, s) => a + WEIGHT[s], 0);
  return Math.min(100, (before + WEIGHT[stage] * (pct || 0) / 100) * 100);
}

// ---------- navigasi ----------

function show(view) {
  document.querySelectorAll('.view').forEach((v) => v.classList.toggle('on', v.id === `view-${view}`));
  const navKey = view === 'session' || view === 'editor' ? 'history' : view;
  document.querySelectorAll('.nav').forEach((n) => {
    const on = n.dataset.view === navKey;
    n.classList.toggle('on', on);
    if (on) n.setAttribute('aria-current', 'page'); else n.removeAttribute('aria-current');
  });
  if (view !== 'session' && view !== 'editor' && es) { es.close(); es = null; }
  if (view !== 'editor') { const v = $('ed-video'); if (v) v.pause(); }
  if (view === 'history') loadHistory();
  if (view === 'settings') loadSettings();
  if (view === 'create') refreshRunNote();
  document.querySelector('main').scrollTop = 0;
}
document.querySelectorAll('.nav').forEach((n) => n.addEventListener('click', () => show(n.dataset.view)));

// ---------- 1. sumber ----------

function setFile(p) {
  filePath = p;
  const name = p ? (isWeb ? p.name : p.split(/[\\/]/).pop()) : '';
  $('drop').classList.toggle('has-file', !!p);
  $('file-chip').classList.toggle('hidden', !p);
  $('source-alt').classList.toggle('hidden', !!p);
  $('file-name').textContent = name;
  $('file-name').title = isWeb ? name : p || '';
  if (p) $('url').value = '';
  updateRunButton();
}
$('pick').onclick = async () => { const p = await K.pickVideo(); if (p) setFile(p); };
$('clear-file').onclick = () => { setFile(null); $('url').focus(); };
$('url').addEventListener('input', () => { if ($('url').value.trim()) setFile(null); updateRunButton(); });
const drop = $('drop');
['dragenter', 'dragover'].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach((e) => drop.addEventListener(e, () => drop.classList.remove('over')));
drop.addEventListener('drop', (ev) => {
  ev.preventDefault();
  const f = ev.dataTransfer.files[0];
  if (!f) return;
  if (!/\.(mp4|mov|mkv|webm|m4v|avi)$/i.test(f.name)) return toast('Format file belum didukung. Pakai MP4, MOV, MKV, atau WEBM.', true);
  setFile(K.pathForFile(f));
});
['dragover', 'drop'].forEach((e) => window.addEventListener(e, (ev) => ev.preventDefault()));

// ---------- 2. format ----------

const FORMAT_SIZES = {
  vertical: [[720, 1280], [1080, 1920], [1440, 2560], [2160, 3840]],
  square: [[720, 720], [1080, 1080], [1440, 1440], [2160, 2160]],
  landscape: [[1280, 720], [1920, 1080], [2560, 1440], [3840, 2160]],
};

function updateResolutionLabels(format) {
  const sizes = FORMAT_SIZES[format] || FORMAT_SIZES.vertical;
  Array.from($('res').options).forEach((option, i) => {
    const label = { '2k': '2K', '4k': '4K' }[option.value] || option.value;
    option.textContent = `${label} · ${sizes[i].join('×')}`;
  });
}

const fmtChoice = choice('format', (v) => {
  $('split-box').classList.toggle('hidden', v !== 'gaming916');
  updateResolutionLabels(v);
});
updateResolutionLabels(fmtChoice.get());
$('split').addEventListener('input', () => { $('split-val').textContent = `${$('split').value}%`; });

// ---------- 3. caption (preset dipilih di sini, dirender oleh renderPresets) ----------

let createStyleId = null;
$('subs').addEventListener('change', () => {
  $('create-presets').classList.toggle('dim', !$('subs').checked);
  $('sub-lang-box').classList.toggle('dim', !$('subs').checked);
});

// ---------- opsi lainnya ----------

const durChoice = choice('duration', updateMoreSummary);
function updateMoreSummary() {
  const d = durChoice.get() || '30-60';
  const label = d.includes('-') ? `${d.replace('-', '–')} dtk` : `${d} dtk`;
  const compile = $('compile-mode').checked;
  $('count').disabled = compile;
  $('compile-hint').textContent = compile
    ? 'Semua potongan yang cocok di seluruh video akan dijahit jadi 1 klip.'
    : 'Kosongkan untuk cari momen viral otomatis seperti biasa.';
  const n = Math.max(1, Math.min(10, parseInt($('count').value, 10) || 5));
  const lang = $('lang').value;
  const langTxt = lang === 'id' ? ' · Indonesia' : lang === 'en' ? ' · Inggris' : '';
  $('more-sum').textContent = `Durasi ${label} · ${compile ? '1 klip kompilasi' : `${n} klip`} · ${$('res').selectedOptions[0].textContent}${langTxt}`;
}
['count', 'res', 'lang'].forEach((id) => $(id).addEventListener('input', () => { updateMoreSummary(); updateCloudCpuWarnings(); }));
$('compile-mode').addEventListener('change', updateMoreSummary);

let sysProfile = null;
let _profileDefaultsApplied = false;

function renderSystemProfileBadge(prof) {
  const badge = $('sys-profile-badge');
  if (!badge || !prof) return;
  const isCloud = prof.name === 'cloud-cpu';
  badge.classList.remove('hidden');
  badge.classList.toggle('is-cloud', isCloud);
  const vis = prof.visible_cpus || prof.cpus;
  const src = prof.cpu_source || 'host';
  const ramTxt = prof.ram_available_mb ? `${prof.ram_available_mb} MB (${prof.ram_source || 'host'})` : 'n/a';
  badge.textContent = isCloud
    ? `☁️ Profil: ${prof.label} (${prof.cpus} vCPU · ${prof.threads}T)`
    : `⚙️ ${prof.label} (${prof.cpus} CPU)`;
  badge.title = [
    `Profil: ${prof.label}`,
    `CPU terlihat: ${vis}`,
    `CPU efektif: ${prof.cpus} (${src})`,
    `Thread pekerjaan berat: ${prof.threads}`,
    `RAM tersedia: ${ramTxt}`,
    (prof.reasons || []).join(' · '),
  ].filter(Boolean).join('\n');
}

function updateCloudCpuWarnings() {
  const box = $('cloud-cpu-warn');
  if (!box) return;
  if (!sysProfile || sysProfile.name !== 'cloud-cpu') {
    box.classList.add('hidden');
    box.textContent = '';
    return;
  }
  const warns = [];
  const resVal = $('res')?.value || '720p';
  if (resVal !== '720p') {
    warns.push(`Resolusi ${resVal.toUpperCase()} di Cloud CPU Hemat memperlambat render 2–4× dibanding 720p.`);
  }
  if (createSubEngine === 'gloss_v2') {
    warns.push('Subtitle "Halus 30fps" (RGBA) sangat berat di CPU-only (±6–15 mnt/klip); pilih "Cepat" (ASS v2) agar ±1–2,5 mnt.');
  }
  if (settingsCache?.settings?.transcribe_mode === 'offline') {
    warns.push('Transkrip Whisper lokal di CPU-only memakan ±35–60 menit untuk video 1 jam; utamakan YouTube VTT / Groq online.');
  }
  if (!warns.length) {
    box.classList.add('hidden');
    box.textContent = '';
    return;
  }
  box.classList.remove('hidden');
  box.textContent = `⚠️ Mode Cloud CPU Hemat: ${warns.join(' ')}`;
}

async function loadSystemProfile() {
  try {
    sysProfile = await api('/system/profile');
    renderSystemProfileBadge(sysProfile);
    if (!_profileDefaultsApplied && sysProfile?.name === 'cloud-cpu') {
      _profileDefaultsApplied = true;
      const resEl = $('res');
      if (resEl && (!settingsCache || settingsCache.settings?.resolution === '720p')) {
        resEl.value = '720p';
        updateMoreSummary();
      }
    }
    updateCloudCpuWarnings();
  } catch { /* endpoint belum siap */ }
}

// ---------- kesiapan + tombol utama ----------

function updateRunButton() {
  const hasSource = !!($('url').value.trim() || filePath);
  $('run').disabled = submitting || !hasSource || !ready.ok;
  $('run').title = !hasSource ? 'Tempel link atau pilih file dulu' : !ready.ok ? 'Lengkapi pengaturan dulu' : '';
}

async function refreshRunNote() {
  try {
    const st = await api('/settings');
    settingsCache = st;
    if (!sysProfile) await loadSystemProfile();
    ensureKanitFont();
    if (!document.querySelector('#create-v2-themes .theme-card')) {
      createSubEngine = st.settings.subtitle_engine || (sysProfile?.defaults?.subtitle_engine || 'gloss_v2');
      createSubTheme = st.settings.subtitle_theme || 'kacaunk';
      syncCreateSubtitleUi();
    }
    if (!_profileDefaultsApplied && st.settings.resolution) {
      const resEl = $('res');
      if (resEl) {
        resEl.value = st.settings.resolution;
        updateMoreSummary();
      }
      _profileDefaultsApplied = true;
    }
    updateCloudCpuWarnings();
    const p = st.settings.provider;
    const pMeta = (st.providers && st.providers[p]) || {};
    const offline = st.settings.transcribe_mode === 'offline';
    const wm = (st.settings.whisper && (st.settings.whisper[st.settings.whisper_model] || st.settings.whisper.small)) || {};
    const missing = [];
    if (!offline && !st.keys.groq) missing.push('API key Groq untuk transkrip online (atau ubah Transkrip ke Offline)');
    if (offline && !wm.installed) missing.push('model transkrip offline');
    const hasAiRoute = Boolean(st.keys[p] || pMeta.key_optional || (st.settings.fallback_enabled && Object.entries(st.providers || {}).some(([k, m]) => st.keys[k] || m.key_optional)));
    if (!hasAiRoute && !(p === 'groq' && missing.length)) missing.push(`API key ${pMeta.label || p}`);
    ready = { ok: !missing.length, missing };
    const box = $('ready');
    box.innerHTML = '';
    if (missing.length) {
      box.append(el('span', { class: 'warn' }, `Belum siap: ${missing.join(', ')}.`),
        el('button', { class: 'ghost sm', onclick: () => show('settings') }, 'Buka Pengaturan'));
    } else {
      const modeTag = st.settings.auto_model ? 'Auto' : st.settings.model;
      const fbTag = st.settings.fallback_enabled ? ' · Fallback aktif' : '';
      box.append(el('span', {}, `AI ${pMeta.label || p} (${modeTag}${fbTag}) · transkrip ${offline ? 'offline' : 'online'} · hasil ke ${st.settings.output_dir_effective}`));
    }
  } catch { /* backend belum siap */ }
  updateRunButton();
}

$('run').onclick = async () => {
  if (submitting) return;
  const url = $('url').value.trim();
  if (!url && !filePath) return toast('Tempel link video atau pilih file dulu.', true);
  if (sysProfile?.name === 'cloud-cpu' && settingsCache?.settings?.transcribe_mode === 'offline') {
    try {
      sysProfile = await api('/system/profile');
      renderSystemProfileBadge(sysProfile);
    } catch { /* gunakan snapshot terakhir */ }
    const ramMb = Number(sysProfile?.ram_available_mb || 0);
    if (ramMb > 0 && ramMb < 1700) {
      return toast(
        `Whisper lokal tidak dimulai. RAM tersedia ${ramMb} MB; kebutuhan minimum 1.700 MB. Gunakan transkrip online (YouTube VTT / Groq) atau kosongkan RAM.`,
        true,
      );
    }
    const ramLbl = ramMb > 0 ? `${(ramMb / 1024).toFixed(1)} GB (${ramMb} MB)` : 'tidak terbaca';
    const ok = await window.uiConfirm(
      `Transkripsi lokal CPU diperkirakan lambat pada perangkat ini.\n`
      + `CPU efektif: ${sysProfile.cpus} core (${sysProfile.threads} thread)\n`
      + `RAM tersedia: ${ramLbl}\n`
      + `Model: Whisper Small int8\n\n`
      + `Lanjutkan? (Klik Batal untuk ganti ke Groq online / YouTube VTT)`,
      { title: 'Konfirmasi Whisper Lokal', okText: 'Tetap Jalankan' },
    );
    if (!ok) return;
  }
  submitting = true;
  $('run').disabled = true;
  try {
    const compile = $('compile-mode').checked;
    const isManualMode = createClipMode === 'manual';
    const manualClips = isManualMode ? collectManualClips() : [];
    if (isManualMode && !manualClips.length) {
      submitting = false;
      updateRunButton();
      return toast('Isi minimal 1 rentang timestamp Mulai & Akhir yang valid (mis. 01:15 – 02:00).', true);
    }
    const createGc = (fmtChoice.get() === 'gaming916' && $('create-fc-place') && $('create-fc-place').value === 'pip')
      ? {
          mode: 'auto',
          placement: 'pip',
          pip_pos: ($('create-pip-pos') && $('create-pip-pos').value) || 'tr',
          pip_shape: ($('create-pip-shape') && $('create-pip-shape').value) || 'rect',
          pip_size: 0.32,
          pip_border: '#FFE100',
        }
      : {};
    const clipStyleSel = ($('create-clip-style') && $('create-clip-style').value) || (compile ? 'compile' : 'single');
    const isCompile = clipStyleSel === 'compile' || compile;
    const options = {
      url: url || null,
      file_path: url || isWeb ? null : filePath,
      clip_count: isManualMode ? manualClips.length : (isCompile ? 1 : Math.max(1, Math.min(10, parseInt($('count').value, 10) || 5))),
      clip_duration: durChoice.get(),
      format: fmtChoice.get(),
      resolution: $('res').value,
      language: $('lang').value || null,
      subtitle_on: $('subs').checked,
      gaming_split: Number($('split').value) / 100,
      caption_style_id: createStyleId,
      subtitle_engine: createSubEngine,
      subtitle_theme: createSubTheme,
      subtitle_motion: ($('create-sub-motion') && $('create-sub-motion').value) || 'kacaunk_duo_alt',
      title_overlay: $('title-ov').checked,
      hook_clip_on: $('hook-clip').checked,
      prompt: isManualMode ? null : ($('prompt').value.trim() || null),
      compile_mode: isManualMode ? false : isCompile,
      clip_style: isManualMode ? 'single' : clipStyleSel,
      scene_transition: ($('create-scene-tr') && $('create-scene-tr').value) || 'cut',
      scene_transition_s: 0.35,
      manual_clips: isManualMode ? manualClips : null,
      gaming_crop: createGc,
      speaker_sub_mode: ($('create-speaker-mode') && $('create-speaker-mode').value) || 'off',
    };
    if (isWeb && !url) toast('Mengunggah video…');
    const s = isWeb && !url
      ? await uploadFile('video', filePath, options)
      : await api('/sessions', { method: 'POST', body: options });
    $('url').value = '';
    $('prompt').value = '';
    $('compile-mode').checked = false;
    updateMoreSummary();
    setFile(null);
    openSession(s.id);
    pollActive();
  } catch (e) {
    toast(e.message, true);
  } finally {
    submitting = false;
    updateRunButton();
  }
};

// ---------- sesi: progres + galeri ----------

const RUN = { start: null, stage: null, pct: 0, detail: '', timer: null };

async function openSession(id) {
  current = id;
  Object.assign(RUN, { start: null, stage: null, pct: 0, detail: '' });
  show('session');
  $('gallery').innerHTML = '';
  $('s-log').textContent = '';
  await renderSession();
  if (es) es.close();
  es = new EventSource(media(`/sessions/${id}/events`));
  es.onmessage = (m) => onEvent(JSON.parse(m.data));
  clearInterval(RUN.timer);
  RUN.timer = setInterval(tickTime, 1000);
}

let renderTimer = null;
function scheduleRender() {
  clearTimeout(renderTimer);
  renderTimer = setTimeout(renderSession, 250);
}

function onEvent(e) {
  if (e.kind === 'log') {
    const pre = $('s-log');
    pre.textContent += e.text + '\n';
    pre.scrollTop = pre.scrollHeight;
    return;
  }
  if (e.kind === 'stage') {
    if (RUNNING.includes(e.stage) && (!RUN.start || ['done', 'error', 'cancelled'].includes(RUN.stage))) RUN.start = e.ts;
    RUN.stage = e.stage;
    if (!RUNNING.includes(e.stage)) RUN.end = e.ts;
    else RUN.end = null;
    RUN.pct = 0;
    RUN.detail = '';
    drawProgress();
    scheduleRender();
    return;
  }
  if (e.kind === 'progress') {
    if (!RUN.start) RUN.start = e.ts;
    RUN.stage = e.stage;
    RUN.pct = e.pct;
    RUN.detail = e.detail || '';
    drawProgress();
    return;
  }
  scheduleRender();
}

function tickTime() {
  if (!RUN.start) { $('p-time').textContent = ''; return; }
  const end = RUN.end || Date.now() / 1000;
  $('p-time').textContent = `${RUNNING.includes(RUN.stage) ? 'Berjalan' : 'Waktu'} ${fmtElapsed(end - RUN.start)}`;
}

function drawProgress(session) {
  const stage = RUN.stage || (session && session.stage) || 'queued';
  const running = RUNNING.includes(stage);
  const box = $('progress');
  box.classList.toggle('done', stage === 'done');
  box.classList.toggle('error', stage === 'error');
  box.classList.toggle('cancelled', stage === 'cancelled');
  box.classList.toggle('compact', stage === 'done');
  const total = stage === 'done' ? 100 : overallPct(stage, RUN.pct);
  $('p-pct').textContent = running || stage === 'done' ? `${Math.floor(total)}%` : STAGE_LABEL[stage];
  $('bar-fill').style.width = `${total}%`;
  if (ACTIVE_ID && ACTIVE_ID === current && running) {
    $('aj-pct').textContent = `${Math.floor(total)}%`;
    $('aj-bar').style.width = `${total}%`;
  }
  let label = STAGE_LABEL[stage] || stage;
  if (running && STAGES.includes(stage)) label = `${label} · ${Math.floor(RUN.pct || 0)}%`;
  if (stage === 'done' && session) {
    const ok = session.clips.filter((c) => c.status === 'done').length;
    label = `${ok} klip selesai`;
  }
  if (!running && stage !== 'done') $('p-pct').textContent = '';
  $('p-stage').textContent = label;
  $('p-detail').textContent = running ? RUN.detail : '';
  const idx = STAGES.indexOf(stage);
  $('steps').querySelectorAll('li').forEach((li, i) => {
    li.classList.toggle('on', i === idx);
    li.classList.toggle('done', idx > i || stage === 'done');
  });
  $('s-cancel').classList.toggle('hidden', !running);
  $('s-retry').classList.toggle('hidden', !['error', 'cancelled'].includes(stage));
  tickTime();
}

async function renderSession() {
  if (!current) return;
  let s;
  try { s = await api(`/sessions/${current}`); } catch (e) { return toast(e.message, true); }
  if (!RUN.stage || !RUNNING.includes(RUN.stage)) RUN.stage = s.stage;
  $('s-title').textContent = s.title || s.source_url || 'Sesi';
  $('s-title').title = s.title || s.source_url || '';
  $('s-meta').textContent = [s.width && `${s.width}×${s.height}`, s.duration_s && fmtDur(s.duration_s),
    s.created_at && s.created_at.replace('T', ' ').slice(0, 16)].filter(Boolean).join(' · ');
  const running = RUNNING.includes(s.stage);
  const softDelN = Number(s.soft_deleted_count || 0);
  if ($('s-softdel-pill')) {
    $('s-softdel-pill').classList.toggle('hidden', softDelN <= 0);
    $('s-softdel-pill').textContent = `🔒 ${softDelN} klip dihapus · terkunci anti-duplikat`;
  }
  if ($('s-clear-temp')) {
    $('s-clear-temp').disabled = running || (!s.clips.length && softDelN <= 0);
    $('s-clear-temp').dataset.activeCount = String(s.clips.length);
    $('s-clear-temp').dataset.softCount = String(softDelN);
  }
  $('s-render').disabled = running || !s.clips.length;
  if ($('s-redetect-btn')) {
    const canRd = Boolean(s.can_redetect) && !running;
    $('s-redetect-btn').disabled = !canRd;
    $('s-redetect-btn').title = s.redetect_reason || 'Cari momen baru dari video yang sudah diunduh (0 download & 0 transkrip ulang)';
  }
  if ($('rd-coverage-info') && s.excluded_stats) {
    const stx = s.excluded_stats;
    const otherTxt = stx.other_session_clips ? ` + ${stx.other_session_clips} klip sesi lain` : '';
    $('rd-coverage-info').textContent = stx.clip_count || stx.other_session_clips
      ? `🔒 ${stx.clip_count} klip sesi ini${otherTxt} terkunci (${fmtDur(stx.covered_s || 0)} · ${stx.covered_pct || 0}% video) — tidak akan terpilih lagi.`
      : 'Belum ada klip sebelumnya. AI akan mencari momen terbaik dari seluruh video.';
  }
  $('s-folder').dataset.path = s.result_dir;
  drawProgress(s);
  const err = $('s-error');
  const failed = s.clips.filter((c) => c.status === 'failed').length;
  const msg = s.stage === 'error' ? s.error : (s.stage === 'done' && failed ? `${failed} klip gagal dirender. Buka kartunya untuk detail, lalu render ulang.` : '');
  err.classList.toggle('hidden', !msg);
  err.textContent = msg || '';

  const g = $('gallery');
  const playing = [...g.querySelectorAll('video')].some((v) => !v.paused);
  if (playing && !running) return; // jangan ganggu video yang sedang diputar
  g.innerHTML = '';
  if (!s.clips.length) {
    if (!running) g.append(el('div', { class: 'empty' }, el('p', {}, s.stage === 'error' ? 'Belum ada klip karena proses berhenti sebelum AI memilih momen.' : 'Belum ada klip.')));
    return;
  }
  for (const c of s.clips) g.append(clipCard(c, running));
}

function clipSegs(c) {
  try {
    const arr = Array.isArray(c.segments) ? c.segments : JSON.parse(c.segments || '[]');
    return Array.isArray(arr) ? arr.filter((x) => x && Number(x.e) > Number(x.s)) : [];
  } catch { return []; }
}

function clipCard(c, running) {
  const shape = c.format === 'square' ? ' square' : c.format === 'landscape' ? ' landscape' : '';
  const ver = encodeURIComponent(c.updated_at);
  let inner;
  if (c.status === 'done') {
    inner = el('video', { src: `${media(`/clips/${c.id}/video`)}&v=${ver}`, controls: true, preload: 'metadata',
      poster: c.thumb_path ? `${media(`/clips/${c.id}/thumb`)}&v=${ver}` : null });
  } else {
    const txt = c.status === 'failed' ? 'Render gagal' : c.status === 'rendering' ? 'Sedang render…'
      : c.status === 'tracking' ? 'Mencari wajah…' : c.status === 'cancelled' ? 'Dibatalkan' : 'Menunggu giliran';
    inner = el('div', { class: 'ph' }, el('span', { class: c.status === 'failed' ? 'state-err' : '' }, txt),
      c.status === 'failed' && c.error ? el('span', { class: 'sub' }, c.error.slice(0, 140)) : null);
  }
  const segs = clipSegs(c);
  const dur = segs.length ? segs.reduce((a, x) => a + (Number(x.e) - Number(x.s)), 0) : (c.end_s - c.start_s);
  const metaTxt = segs.length
    ? `${Math.round(dur)} dtk · ${segs.length} potongan · ${FORMAT_LABEL[c.format]}`
    : `${Math.round(dur)} dtk · ${FORMAT_LABEL[c.format]} · mulai ${fmtDur(c.start_s)}`;
  const note = trackNote(c);
  return el('article', { class: `clip ${c.status}` },
    el('div', { class: `media${shape}` }, inner,
      el('span', { class: 'rank' }, `#${c.rank}`),
      el('span', { class: 'score', title: `Hook ${c.score_hook} · Flow ${c.score_flow} · Value ${c.score_value}` }, String(c.score_total))),
    el('div', { class: 'title', title: c.reason || '' }, c.hook_title),
    el('div', { class: 'meta' }, metaTxt),
    note ? el('div', { class: 'sub' }, note) : null,
    el('div', { class: 'actions' },
      el('button', { class: 'primary sm', disabled: running, onclick: () => openEditor(c.id) }, 'Edit'),
      c.output_path && isWeb ? el('a', { class: 'ghost sm', href: media(`/clips/${c.id}/video`), download: c.output_path.split('/').pop() }, 'Unduh MP4') : null,
      c.output_path && !isWeb ? el('button', { class: 'ghost sm', onclick: () => K.showItem(c.output_path) }, 'Tampilkan file') : null,
      (c.status === 'failed' || c.status === 'pending') ? el('button', { class: 'ghost sm', disabled: running, onclick: () => rerenderClip(c) }, c.status === 'pending' ? 'Render klip' : 'Render ulang') : null,
      el('button', {
        class: 'ghost sm clip-del-btn', disabled: running,
        title: 'Hapus klip dari tampilan (momen tetap dikunci anti-duplikat agar AI tidak memilihnya lagi)',
        onclick: () => softDeleteClip(c),
      }, '🗑')));
}

async function softDeleteClip(c) {
  const ok = await window.uiConfirm(
    `Hapus Klip #${c.rank} ("${c.hook_title}") dari tampilan?\n\n` +
    `• File render klip ini akan dibersihkan.\n` +
    `• Timestamp momennya TETAP dikunci di sistem agar AI tidak memilih momen yang sama lagi.\n` +
    `• Untuk menghapus permanen semua klip & mereset kunci, gunakan tombol "🧹 Clear Temp".`,
    { title: 'Hapus Klip dari Tampilan?', okText: 'Hapus Klip', danger: true },
  );
  if (!ok) return;
  try {
    await api(`/clips/${c.id}`, { method: 'DELETE' });
    toast(`Klip #${c.rank} dihapus dari tampilan (tetap terkunci anti-duplikat).`);
    await renderSession();
  } catch (e) { toast(e.message, true); }
}

if ($('s-clear-temp')) {
  $('s-clear-temp').onclick = async () => {
    if (!current) return;
    const actN = Number($('s-clear-temp').dataset.activeCount || 0);
    const softN = Number($('s-clear-temp').dataset.softCount || 0);
    const ok = await window.uiConfirm(
      `Ini akan MENGHAPUS TOTAL:\n` +
      `• ${actN} klip aktif + ${softN} klip soft-deleted di sesi ini\n` +
      `• Semua file render & file sementara sesi ini\n` +
      `• Kunci anti-duplikat sesi ini akan direset ke 0%\n\n` +
      `(Video sumber & transkrip tetap disimpan agar bisa langsung cari momen ulang tanpa download.)`,
      { title: '🧹 Clear Temp (Hard Delete Permanen)', okText: 'Hapus Permanen', danger: true },
    );
    if (!ok) return;
    try {
      const r = await api(`/sessions/${current}/clear-temp`, { method: 'POST', body: { include_source: false } });
      const mb = ((r.freed_bytes || 0) / (1024 * 1024)).toFixed(1);
      toast(`Clear Temp selesai: ${r.deleted_clips} klip (termasuk ${r.deleted_soft} soft-deleted) dihapus permanen · ${mb} MB dibebaskan.`);
      await renderSession();
    } catch (e) { toast(e.message, true); }
  };
}

async function rerenderClip(c) {
  try {
    await api(`/clips/${c.id}/render`, { method: 'POST' });
    toast(`Klip #${c.rank} masuk antrian render.`);
    scheduleRender();
  } catch (e) { toast(e.message, true); }
}

function trackNote(c) {
  const tags = [];
  const segs = clipSegs(c);
  if (segs.length) tags.push(`✂️ Kompilasi ${segs.length} potongan`);
  if (c.heat_score >= 55) tags.push(`🔥 Most Replayed ${c.heat_score}%`);
  if (c.hook_clip_on) tags.push('⚡ Hook 5 dtk');
  if (c.format === 'gaming916') {
    try {
      const gc = JSON.parse(c.gaming_crop || '{}');
      if (gc.mode === 'manual') {
        tags.push('Crop manual');
        return tags.join(' · ');
      }
    } catch { /* abaikan */ }
  }
  const t = c.tracking;
  if (t && c.face_tracking) {
    if (c.format === 'gaming916') tags.push(t.facecam ? 'Facecam ketemu' : 'Facecam tengah');
    else if (['face916', 'square'].includes(c.format)) {
      if (t.face_shots < t.shots) tags.push(`${t.shots - t.face_shots} shot tanpa wajah`);
      if (c.format === 'face916' && t.dual_shots) tags.push(`${t.dual_shots} shot 2 orang`);
    }
  }
  return tags.join(' · ');
}

$('back').onclick = () => show('history');
$('s-folder').onclick = () => K.openPath($('s-folder').dataset.path);
$('s-cancel').onclick = async () => { await api(`/sessions/${current}/cancel`, { method: 'POST' }); toast('Membatalkan…'); };
$('s-retry').onclick = async () => {
  try { await api(`/sessions/${current}/retry`, { method: 'POST' }); RUN.start = null; scheduleRender(); pollActive(); } catch (e) { toast(e.message, true); }
};
$('s-render').onclick = async () => {
  try { await api(`/sessions/${current}/render-all`, { method: 'POST' }); RUN.start = null; scheduleRender(); pollActive(); } catch (e) { toast(e.message, true); }
};

// ---------- indikator proses di sidebar ----------

let activeTimer = null;
let ACTIVE_ID = null;
async function pollActive() {
  clearTimeout(activeTimer);
  let a = null;
  try { a = (await api('/active')).session; } catch { /* abaikan */ }
  const box = $('active-job');
  box.classList.toggle('hidden', !a);
  ACTIVE_ID = a ? a.id : null;
  if (a) {
    // sesi yang sedang dibuka: pakai angka dari stream supaya sama dengan panel progres
    const pct = a.id === current && RUN.stage ? Math.floor(overallPct(RUN.stage, RUN.pct)) : Math.floor(overallPct(a.stage, a.pct));
    $('aj-pct').textContent = `${pct}%`;
    $('aj-bar').style.width = `${pct}%`;
    $('aj-title').textContent = a.title || a.source_url || 'Video';
    box.onclick = () => openSession(a.id);
    activeTimer = setTimeout(pollActive, 1000);
  }
}

// ---------- history ----------

function statusChip(s) {
  if (RUNNING.includes(s.stage)) return el('span', { class: 'st run' }, 'Sedang diproses');
  if (s.stage === 'done') return el('span', { class: 'st done' }, `Selesai · ${s.done_count} klip`);
  if (s.stage === 'error') return el('span', { class: 'st error', title: s.error || '' }, 'Gagal');
  if (s.stage === 'cancelled') return el('span', { class: 'st cancelled' }, 'Dibatalkan');
  return el('span', { class: 'st' }, s.stage);
}

async function loadHistory() {
  const box = $('history-list');
  box.innerHTML = '';
  let data;
  try { data = await api('/sessions'); } catch (e) { return toast(e.message, true); }
  if (!data.sessions.length) {
    box.append(el('div', { class: 'empty' }, el('p', {}, 'Belum ada sesi. Klip yang kamu buat akan tersimpan di sini.'),
      el('button', { class: 'primary', onclick: () => show('create') }, 'Buat klip pertama')));
    return;
  }
  for (const s of data.sessions) {
    const img = s.cover_clip ? el('img', { src: media(`/clips/${s.cover_clip}/thumb`), alt: '' }) : el('div', { class: 'noimg' });
    const del = el('button', {
      class: 'ghost sm', 'aria-label': 'Hapus sesi',
      onclick: async (ev) => {
        ev.stopPropagation();
        if (!(await window.uiConfirm('Hapus sesi ini dari History? File klip yang sudah jadi tetap ada di folder hasil.', { title: 'Hapus Sesi', okText: 'Hapus', danger: true }))) return;
        await api(`/sessions/${s.id}`, { method: 'DELETE' });
        loadHistory();
      },
    }, 'Hapus');
    const when = new Date(s.created_at).toLocaleString('id-ID', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    box.append(el('div', { class: 'item', role: 'button', tabindex: '0', onclick: () => openSession(s.id),
      onkeydown: (ev) => { if (ev.key === 'Enter') openSession(s.id); } },
      img,
      el('div', { class: 'meta' },
        el('div', { class: 't' }, s.title || s.source_url || s.source_path || 'Tanpa judul'),
        el('div', { class: 'hint' }, [when, s.duration_s ? `video ${fmtDur(s.duration_s)}` : null].filter(Boolean).join(' · '))),
      statusChip(s),
      del));
  }
}

// ---------- pengaturan ----------

async function loadSettings() {
  let st;
  try { st = await api('/settings'); } catch (e) { return toast(e.message, true); }
  settingsCache = st;
  fillTranscribe(st.settings);
  fillWatermark(st.settings);
  fillCookies(st.settings);
  if (APP_VERSION && !$('app-ver-status').dataset.checked) {
    $('app-ver-status').textContent = `Versi ${APP_VERSION}`;
  }
  if (!isWeb) loadYtdlp();
  const prov = $('provider');
  prov.innerHTML = '';
  for (const [k, p] of Object.entries(st.providers)) prov.append(el('option', { value: k, selected: k === st.settings.provider }, p.label));
  $('model').value = st.settings.model;
  fillModels(st.settings.provider);
  if ((st.keys[st.settings.provider] || (st.providers[st.settings.provider] && st.providers[st.settings.provider].key_optional)) && !DYNAMIC_MODELS[st.settings.provider]) {
    fetchProviderModels(st.settings.provider, true);
  }
  $('outdir').textContent = st.settings.output_dir_effective;

  if ($('auto-model')) {
    $('auto-model').checked = st.settings.auto_model !== false;
    $('auto-model').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { auto_model: $('auto-model').checked } });
      toast($('auto-model').checked ? 'Pemilihan model otomatis aktif.' : 'Pemilihan model manual aktif.');
      refreshRunNote();
    };
  }
  if ($('fallback-enabled')) {
    $('fallback-enabled').checked = st.settings.fallback_enabled !== false;
    $('fallback-enabled').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { fallback_enabled: $('fallback-enabled').checked } });
      toast($('fallback-enabled').checked ? 'Fallback multi-key & lintas provider aktif.' : 'Fallback dinonaktifkan.');
      refreshRunNote();
    };
  }
  if ($('fallback-order')) {
    $('fallback-order').value = (st.settings.fallback_order || Object.keys(st.providers)).join(', ');
    $('save-fallback-order').onclick = async () => {
      const order = $('fallback-order').value.split(/[,;\s]+/).map((x) => x.trim()).filter(Boolean);
      try {
        await api('/settings', { method: 'PUT', body: { fallback_order: order } });
        toast('Urutan fallback disimpan.');
        await loadSettings();
      } catch (e) { toast(e.message, true); }
    };
  }
  if ($('set-sub-engine')) {
    $('set-sub-engine').value = st.settings.subtitle_engine || 'gloss_v2';
    $('set-sub-engine').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { subtitle_engine: $('set-sub-engine').value } });
      toast('Engine subtitle default disimpan.');
    };
  }
  if ($('set-sub-theme')) {
    $('set-sub-theme').value = st.settings.subtitle_theme || 'kacaunk';
    $('set-sub-theme').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { subtitle_theme: $('set-sub-theme').value } });
      toast('Tema subtitle v2 default disimpan.');
    };
  }
  if ($('set-sub-motion')) {
    $('set-sub-motion').value = st.settings.subtitle_motion || 'kacaunk_duo_alt';
    if ($('create-sub-motion')) $('create-sub-motion').value = st.settings.subtitle_motion || 'kacaunk_duo_alt';
    $('set-sub-motion').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { subtitle_motion: $('set-sub-motion').value } });
      if ($('create-sub-motion')) $('create-sub-motion').value = $('set-sub-motion').value;
      toast('Gaya animasi subtitle 30fps disimpan.');
    };
  }
  syncQuickWatermarkUi(st.settings);
  if (typeof window.syncV5Settings === 'function') window.syncV5Settings(st.settings);
  if ($('set-vfx-flash')) {
    $('set-vfx-flash').checked = Boolean(st.settings.vfx_peak_flash);
    $('set-vfx-flash').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { vfx_peak_flash: $('set-vfx-flash').checked } });
      toast($('set-vfx-flash').checked ? 'VFX Peak Impact Flash diaktifkan.' : 'VFX Peak Impact Flash dimatikan.');
    };
  }
  if ($('set-vfx-sfx')) {
    $('set-vfx-sfx').checked = Boolean(st.settings.vfx_sfx_hits);
    $('set-vfx-sfx').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { vfx_sfx_hits: $('set-vfx-sfx').checked } });
      toast($('set-vfx-sfx').checked ? 'SFX Impact Thud & Pop diaktifkan.' : 'SFX Impact Thud & Pop dimatikan.');
    };
  }
  if ($('set-gpu-encode')) {
    $('set-gpu-encode').checked = st.settings.gpu_encode !== false;
    $('set-gpu-encode').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { gpu_encode: $('set-gpu-encode').checked } });
      toast($('set-gpu-encode').checked ? 'Encode GPU diaktifkan.' : 'Encode CPU (libx264) dipilih.');
    };
  }
  if ($('set-loudnorm')) {
    $('set-loudnorm').checked = st.settings.audio_loudnorm !== false;
    $('set-loudnorm').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { audio_loudnorm: $('set-loudnorm').checked } });
      toast('Pengaturan audio loudnorm disimpan.');
    };
  }
  if ($('set-censor-beep')) {
    $('set-censor-beep').checked = st.settings.censor_beep !== false;
    $('set-censor-beep').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { censor_beep: $('set-censor-beep').checked } });
      toast('Pengaturan sensor & beep 1000 Hz disimpan.');
    };
  }
  if ($('set-proxy-url')) {
    $('set-proxy-url').value = st.settings.proxy_url || '';
    $('save-proxy-url').onclick = async () => {
      await api('/settings', { method: 'PUT', body: { proxy_url: $('set-proxy-url').value.trim() } });
      toast($('set-proxy-url').value.trim() ? 'Proxy disimpan.' : 'Proxy dihapus.');
    };
  }
  if ($('set-yt-vtt')) {
    $('set-yt-vtt').checked = st.settings.yt_vtt_fast !== false;
    $('set-yt-vtt').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { yt_vtt_fast: $('set-yt-vtt').checked } });
      toast($('set-yt-vtt').checked ? 'Fast-Track YouTube VTT diaktifkan.' : 'Fast-Track YouTube VTT dimatikan.');
    };
  }
  if ($('set-whisper-gpu')) {
    $('set-whisper-gpu').checked = st.settings.whisper_gpu !== false;
    $('set-whisper-gpu').onchange = async () => {
      await api('/settings', { method: 'PUT', body: { whisper_gpu: $('set-whisper-gpu').checked } });
      toast($('set-whisper-gpu').checked ? 'Whisper GPU CUDA diaktifkan.' : 'Whisper dipaksa CPU.');
    };
    const badge = $('whisper-cuda-badge');
    if (badge) {
      const ok = Boolean(st.settings.whisper_cuda_ready);
      badge.textContent = ok ? 'RTX CUDA Siap' : 'CPU Only';
      badge.className = `prov-badge ${ok ? 'ok' : ''}`;
    }
  }
  renderV2ThemeCards('set-v2-themes', st.settings.subtitle_theme || 'kacaunk', async (tid) => {
    if ($('set-sub-theme')) $('set-sub-theme').value = tid;
    await api('/settings', { method: 'PUT', body: { subtitle_theme: tid } });
    createSubTheme = tid;
    syncCreateSubtitleUi();
    toast(`Tema default diatur ke ${V2_THEMES[tid]?.name || tid}.`);
    loadSettings();
  });

  // Visual Fallback Chain with ← / → reorder buttons
  const fbBox = $('fb-chain');
  if (fbBox) {
    fbBox.innerHTML = '';
    const order = (st.settings.fallback_order && st.settings.fallback_order.length)
      ? st.settings.fallback_order.filter((x) => st.providers[x])
      : Object.keys(st.providers);
    const saveOrder = async (next) => {
      await api('/settings', { method: 'PUT', body: { fallback_order: next } });
      toast('Urutan cadangan AI diperbarui.');
      await loadSettings();
    };
    order.forEach((pid, idx) => {
      const lbl = (st.providers[pid] && st.providers[pid].label) || pid;
      const leftBtn = el('button', { type: 'button', title: 'Geser ke prioritas lebih tinggi', disabled: idx === 0, onclick: () => {
        const next = [...order]; [next[idx - 1], next[idx]] = [next[idx], next[idx - 1]]; saveOrder(next);
      } }, '←');
      const rightBtn = el('button', { type: 'button', title: 'Geser ke prioritas lebih rendah', disabled: idx === order.length - 1, onclick: () => {
        const next = [...order]; [next[idx + 1], next[idx]] = [next[idx], next[idx + 1]]; saveOrder(next);
      } }, '→');
      fbBox.append(el('div', { class: 'fb-item' }, el('span', { class: 'fb-num' }, `${idx + 1}.`), el('span', {}, lbl), leftBtn, rightBtn));
    });
  }

  if ($('offline-ai-status')) {
    const refreshOffline = async () => {
      try {
        const o = await api('/offline-ai/status');
        $('offline-ai-status').textContent = !o.installed
          ? `Belum terpasang (${o.models_dir})`
          : (o.running ? `AKTIF · ${o.active_model} (port ${o.port})` : `Siap on-demand · ${o.active_model || 'GGUF'} (hemat RAM saat standby)`);
      } catch { $('offline-ai-status').textContent = 'tidak tersedia'; }
    };
    refreshOffline();
    $('offline-ai-start').onclick = async () => {
      $('offline-ai-status').textContent = 'memuat model ke GPU…';
      try {
        const r = await api('/offline-ai/start', { method: 'POST' });
        toast(r.ok ? 'AI Offline GPU aktif!' : 'Gagal menyalakan AI Offline.', !r.ok);
      } catch (e) { toast(e.message, true); }
      refreshOffline();
    };
    $('offline-ai-stop').onclick = async () => {
      await api('/offline-ai/stop', { method: 'POST' });
      toast('AI Offline dimatikan (RAM & VRAM dibebaskan).');
      refreshOffline();
    };
  }

  const cloudBox = $('keys-cloud');
  const localBox = $('keys-local');
  if (cloudBox) cloudBox.innerHTML = '';
  if (localBox) localBox.innerHTML = '';
  const pools = st.key_pools || {};
  for (const [k, p] of Object.entries(st.providers)) {
    if (k === 'offline_ai') continue;
    const info = pools[k] || { count: st.keys[k] ? 1 : 0, masked: [], key_optional: !!p.key_optional };
    const isLocal = Boolean(p.key_optional);
    const badgeText = info.count > 0 ? `${info.count} key aktif` : (isLocal ? 'Lokal · opsional' : 'Kosong');
    const dotCls = info.count > 0 ? 'ok' : (isLocal ? 'warn' : '');
    const stat = el('span', { class: `prov-badge ${info.count > 0 ? 'ok' : ''}` }, badgeText);

    const body = el('div', { class: 'prov-body collapsed' });
    const toggleBtn = el('button', { type: 'button', class: 'ghost xs', onclick: () => {
      const open = body.classList.toggle('collapsed');
      toggleBtn.textContent = open ? 'Atur ▾' : 'Tutup ▴';
    } }, 'Atur ▾');

    const testBtn = el('button', { type: 'button', class: 'ghost xs', onclick: async () => {
      stat.textContent = 'mengecek…'; stat.className = 'prov-badge';
      try {
        const r = await api(`/settings/test-key/${k}`, { method: 'POST' });
        stat.textContent = r.message; stat.className = `prov-badge ${r.ok ? 'ok' : 'bad'}`;
        if (r.ok && $('provider').value === k) fetchProviderModels(k, true);
      } catch (e) { stat.textContent = e.message; stat.className = 'prov-badge bad'; }
    } }, 'Tes');

    const head = el('div', { class: 'prov-head' },
      el('div', { class: 'prov-title' }, el('span', { class: `prov-dot ${dotCls}` }), el('span', {}, p.label)),
      el('div', { class: 'row', style: 'gap:6px' }, stat, testBtn, toggleBtn));

    if (info.masked && info.masked.length) {
      const chips = el('div', { class: 'key-chips mt-s' });
      info.masked.forEach((mk, idx) => {
        chips.append(el('span', { class: 'key-chip' }, mk, el('button', { type: 'button', title: 'Hapus key ini', onclick: async () => {
          await api(`/settings/keys/${k}/${idx}`, { method: 'DELETE' });
          toast(`Key #${idx + 1} ${p.label} dihapus.`);
          await loadSettings(); refreshRunNote();
        } }, '×')));
      });
      body.append(chips);
    }

    const inp = el('textarea', {
      rows: 2, autocomplete: 'off',
      placeholder: info.count > 0 ? 'Tempel key baru (1 per baris) untuk mengganti atau + Tambah' : (isLocal ? 'Opsional — isi jika gateway lokal memerlukan Bearer token' : 'Tempel 1 atau banyak API key (1 per baris / koma)'),
    });
    const actions = el('div', { class: 'row wrap' },
      el('button', { type: 'button', class: 'ghost sm', onclick: async () => {
        try {
          const val = inp.value.trim();
          await api(`/settings/keys/${k}`, { method: 'PUT', body: { key: val } });
          delete DYNAMIC_MODELS[k];
          toast(val ? `Pool key ${p.label} disimpan.` : `Semua key ${p.label} dihapus.`);
          await loadSettings(); refreshRunNote();
        } catch (e) { toast(e.message, true); }
      } }, 'Simpan'),
      el('button', { type: 'button', class: 'ghost sm', onclick: async () => {
        try {
          const val = inp.value.trim();
          if (!val) return toast('Tempel minimal 1 API key untuk ditambahkan.', true);
          await api(`/settings/keys/${k}/add`, { method: 'POST', body: { key: val } });
          delete DYNAMIC_MODELS[k];
          toast(`Key ditambahkan ke pool ${p.label}.`);
          await loadSettings(); refreshRunNote();
        } catch (e) { toast(e.message, true); }
      } }, '+ Tambah'));
    if (p.key_url) {
      actions.append(el('a', { href: '#', class: 'hint', style: 'margin-left:auto', onclick: (ev) => { ev.preventDefault(); K.openExternal(p.key_url); } }, 'Buka halaman key ↗'));
    }
    body.append(inp, actions);

    if (isLocal) {
      const baseInp = el('input', { type: 'text', value: p.base || '', placeholder: 'http://127.0.0.1:20261/v1', style: 'flex:1;font-family:ui-monospace,Consolas,monospace;font-size:12px' });
      body.append(el('div', { class: 'row wrap' },
        baseInp,
        el('button', { type: 'button', class: 'ghost xs', onclick: async () => {
          try {
            await api('/settings', { method: 'PUT', body: { provider_bases: { [k]: baseInp.value.trim() } } });
            delete DYNAMIC_MODELS[k];
            toast(`Endpoint ${p.label} disimpan.`);
            await loadSettings();
          } catch (e) { toast(e.message, true); }
        } }, 'Set URL')));
    }

    const card = el('div', { class: 'prov-card' }, head, body);
    if (isLocal && localBox) localBox.append(card);
    else if (cloudBox) cloudBox.append(card);
  }
}

const DYNAMIC_MODELS = {};

function syncModelChips() {
  const cur = $('model').value.trim();
  document.querySelectorAll('#model-chips button').forEach((b) => b.classList.toggle('on', b.dataset.m === cur));
}

function fillModels(provider) {
  const dl = $('models');
  const chips = $('model-chips');
  const stEl = $('model-status');
  dl.innerHTML = '';
  if (chips) chips.innerHTML = '';
  const dyn = DYNAMIC_MODELS[provider];
  const list = (dyn && dyn.models) || (settingsCache && settingsCache.providers[provider] && settingsCache.providers[provider].models) || [];
  if (stEl) stEl.textContent = dyn && dyn.fromApi ? `(${list.length} model dari API key)` : '';
  list.forEach((m, idx) => {
    dl.append(el('option', { value: m }));
    if (chips && idx < 18) {
      chips.append(el('button', {
        type: 'button', 'data-m': m, class: $('model').value.trim() === m ? 'on' : '',
        onclick: async () => {
          $('model').value = m;
          syncModelChips();
          await api('/settings', { method: 'PUT', body: { model: m } });
          toast(`Model ${m} dipilih.`);
          refreshRunNote();
        },
      }, m));
    }
  });
  if (chips && list.length > 18) {
    chips.append(el('span', { class: 'hint', style: 'align-self:center;font-size:11.5px' }, `+${list.length - 18} lainnya (ketik di kotak)`));
  }
  syncModelChips();
}

async function fetchProviderModels(provider, silent = false) {
  const btn = $('refresh-models');
  const stEl = $('model-status');
  if (btn) btn.disabled = true;
  if (stEl) stEl.textContent = 'memuat…';
  try {
    const r = await api(`/settings/models/${provider}`);
    if (r.ok && Array.isArray(r.models) && r.models.length) {
      DYNAMIC_MODELS[provider] = { models: r.models, fromApi: true };
      if ($('provider').value === provider) fillModels(provider);
      if (!silent) toast(`${r.models.length} model dimuat dari API key ${settingsCache.providers[provider].label}.`);
    } else {
      if (stEl) stEl.textContent = '';
      if (!silent) toast(r.message || 'Gagal memuat daftar model dari API key.', true);
    }
  } catch (e) {
    if (stEl) stEl.textContent = '';
    if (!silent) toast(e.message, true);
  }
  if (btn) btn.disabled = false;
}

$('refresh-models').onclick = () => fetchProviderModels($('provider').value, false);

$('provider').addEventListener('change', async () => {
  const p = $('provider').value;
  const cached = DYNAMIC_MODELS[p] && DYNAMIC_MODELS[p].models;
  const model = (cached && cached[0]) || settingsCache.providers[p].models[0];
  $('model').value = model;
  fillModels(p);
  await api('/settings', { method: 'PUT', body: { provider: p, model } });
  toast('Provider diganti.');
  refreshRunNote();
  if (settingsCache && settingsCache.keys[p] && !DYNAMIC_MODELS[p]) {
    fetchProviderModels(p, true);
  }
});
$('model').addEventListener('change', async () => {
  const m = $('model').value.trim();
  if (!m) return;
  syncModelChips();
  await api('/settings', { method: 'PUT', body: { model: m } });
  toast('Model disimpan.');
  refreshRunNote();
});
$('pick-out').onclick = async () => {
  const p = await K.pickFolder();
  if (!p) return;
  try { await api('/settings', { method: 'PUT', body: { output_dir: p } }); loadSettings(); toast('Folder hasil diganti.'); } catch (e) { toast(e.message, true); }
};

$('selftest').onclick = async () => {
  const b = $('selftest');
  b.disabled = true; b.textContent = 'Menguji…';
  const t = $('selftest-out');
  t.innerHTML = '';
  try {
    const r = await api('/selftest', { method: 'POST' });
    for (const x of r.results) t.append(el('tr', {}, el('td', { class: x.ok ? 'ok' : 'bad' }, x.ok ? '✓' : '✗'), el('td', {}, x.test, el('div', { class: 'hint' }, x.detail))));
    t.append(el('tr', {}, el('td', { class: r.ok ? 'ok' : 'bad' }, r.ok ? '✓' : '✗'), el('td', {}, r.ok ? 'Semua lulus' : 'Ada yang gagal')));
  } catch (e) { toast(e.message, true); }
  b.disabled = false; b.textContent = 'Jalankan tes';
};

// ---------- preset caption & font ----------

let STYLES = [];
let FONTS = [];
const FONT_FILE = {
  Arimo: 'Arimo-Italic.ttf', Kanit: 'Kanit-BlackItalic.ttf',
  'Poppins ExtraBold': 'Poppins-ExtraBold.ttf', 'Poppins SemiBold': 'Poppins-SemiBold.ttf',
  Anton: 'Anton-Regular.ttf', 'Bebas Neue': 'BebasNeue-Regular.ttf', 'Archivo Black': 'ArchivoBlack-Regular.ttf',
};
const loadedFonts = new Set();
function ensureFont(family) {
  if (loadedFonts.has(family) || !FONT_FILE[family]) return;
  loadedFonts.add(family);
  const f = new FontFace(family, `url(${B.url}/fonts/${FONT_FILE[family]})`);
  f.load().then((ff) => { document.fonts.add(ff); drawOverlay(); }).catch(() => loadedFonts.delete(family));
}

let _measureCtx = null;
function _measureSubWordPx(txt, th, scaleMul = 1.07) {
  if (!_measureCtx) {
    const c = document.createElement('canvas');
    _measureCtx = c.getContext('2d');
  }
  if (!_measureCtx) return (txt.length * 42 + 12) * scaleMul;
  const fw = th.fontWeight || 700;
  _measureCtx.font = `${th.italic ? 'italic ' : ''}${fw} 72px ${th.font}`;
  return (_measureCtx.measureText(txt).width + 12) * scaleMul;
}

async function loadStyles() {
  try {
    const r = await api('/caption-styles');
    STYLES = r.styles;
    FONTS = r.fonts;
    STYLES.forEach((x) => ensureFont(x.font_family));
    ensureFont('Poppins ExtraBold');
    if (!createStyleId || !STYLES.some((x) => x.id === createStyleId)) createStyleId = r.default;
    renderCreatePresets();
  } catch { /* belum siap */ }
}

// ---------- Caption Editor ----------

const ED = {
  clip: null, words: [], overrides: {}, styleId: null, session: null, raf: 0,
  source: { width: 1920, height: 1080, duration_s: 0 }, facecam: null,
  gamingCrop: { mode: 'auto', facecam: null, gameplay: null },
  start_s: 0, end_s: 30, segments: [], curSeg: 0, timeline: [], peak: null, wordsVersion: 0, wordsTimer: null,
};

function groupWords(ws, maxWords, breaks = null, maxLines = 1, lineBudget = null) {
  const br = breaks instanceof Set ? breaks : new Set((breaks || []).map(String));
  const groups = [];
  let cur = [];
  let curW = 0;
  let usedLine2 = false;
  ws.forEach((w, i) => {
    if (lineBudget && lineBudget.widthFn) curW += (cur.length ? lineBudget.wordGapPx : 0) + lineBudget.widthFn(w);
    cur.push(w);
    const nxt = ws[i + 1];
    const nxtBreak = Boolean(nxt && br.has(String(nxt.i)));
    if (nxtBreak && maxLines >= 2 && !usedLine2 && cur.length < maxWords) {
      nxt._breakBefore = true;
      usedLine2 = true;
      return;
    }
    if (nxt) nxt._breakBefore = false;
    const spChange = Boolean(nxt && ED.speakerSubMode && ED.speakerSubMode !== 'off' && ((ED.wordSpeakers?.[String(w.i)] || w.sp || 'streamer') !== (ED.wordSpeakers?.[String(nxt.i)] || nxt.sp || 'streamer')));
    const nxtOverflow = Boolean(
      maxLines === 1 && lineBudget && lineBudget.maxW > 0 && lineBudget.widthFn && nxt
      && (curW + lineBudget.wordGapPx + lineBudget.widthFn(nxt)) > lineBudget.maxW
    );
    if (cur.length >= maxWords || spChange || nxtBreak || nxtOverflow || /[.,?!…;:]$/.test(w.t) || (nxt && nxt.s - w.e > 0.5) || !nxt) {
      groups.push(cur);
      cur = [];
      curW = 0;
      usedLine2 = false;
    }
  });
  return groups;
}

function edStyle() { return STYLES.find((x) => x.id === ED.styleId) || STYLES[0]; }
function edActiveWords() {
  return ED.words
    .map((w) => ({ ...w, t: (ED.overrides[w.i] ?? w.orig).trim() }))
    .filter((w) => w.t);
}

// ---------- Gaming Manual Crop ----------

function gcSourceAR() {
  const v = $('ed-video');
  const w = (v && v.videoWidth) || ED.source.width || 1920;
  const h = (v && v.videoHeight) || ED.source.height || 1080;
  return w / Math.max(1, h);
}
function gcSplit() { return Math.max(0.25, Math.min(0.60, Number($('ed-split').value || 40) / 100)); }
function gcNormRatio(which) {
  const split = gcSplit();
  const outAR = 9 / 16;
  const targetPixelRatio = which === 'facecam' ? (outAR / split) : (outAR / (1 - split));
  return targetPixelRatio / gcSourceAR();
}
function gcFitBox(box, which) {
  const nr = gcNormRatio(which);
  let [x, y, w, h] = box;
  const cx = x + w / 2;
  const cy = y + h / 2;
  h = Math.max(0.08, Math.min(1, h));
  w = h * nr;
  if (w > 1) { w = 1; h = w / nr; }
  if (w < 0.08) { w = 0.08; h = Math.min(1, w / nr); w = h * nr; }
  x = Math.max(0, Math.min(1 - w, cx - w / 2));
  y = Math.max(0, Math.min(1 - h, cy - h / 2));
  return [x, y, w, h];
}
function gcDefaultBoxes() {
  const nrFc = gcNormRatio('facecam');
  const nrGp = gcNormRatio('gameplay');
  let fc;
  if (ED.facecam && ED.facecam.rect && ED.facecam.rect.length === 4) {
    const [x0, y0, x1, y1] = ED.facecam.rect;
    fc = gcFitBox([x0, y0, Math.max(0.12, x1 - x0), Math.max(0.12, y1 - y0)], 'facecam');
  } else if (ED.facecam && typeof ED.facecam.cx === 'number') {
    const h = Math.max(0.22, Math.min(0.45, (ED.facecam.h || 0.12) * 2.5));
    const w = Math.min(0.9, h * nrFc);
    fc = gcFitBox([ED.facecam.cx - w / 2, ED.facecam.cy - h * 0.45, w, h], 'facecam');
  } else {
    const h = 0.30;
    const w = Math.min(0.5, h * nrFc);
    fc = gcFitBox([0.03, 0.04, w, h], 'facecam');
  }
  const gpH = Math.min(1, 1 / Math.max(nrGp, 1));
  const gpW = gpH * nrGp;
  const gp = gcFitBox([(1 - gpW) / 2, (1 - gpH) / 2, gpW, gpH], 'gameplay');
  return { facecam: fc, gameplay: gp };
}
function gcEnsureBoxes() {
  const defs = gcDefaultBoxes();
  if (!Array.isArray(ED.gamingCrop.facecam) || ED.gamingCrop.facecam.length !== 4) ED.gamingCrop.facecam = defs.facecam;
  else ED.gamingCrop.facecam = gcFitBox(ED.gamingCrop.facecam, 'facecam');
  if (!Array.isArray(ED.gamingCrop.gameplay) || ED.gamingCrop.gameplay.length !== 4) ED.gamingCrop.gameplay = defs.gameplay;
  else ED.gamingCrop.gameplay = gcFitBox(ED.gamingCrop.gameplay, 'gameplay');
}
function gcIsManual() { return ED.format === 'gaming916' && ED.gamingCrop.mode === 'manual'; }

function gcRenderBoxes() {
  if (!gcIsManual()) return;
  gcEnsureBoxes();
  $('gc-board').style.aspectRatio = String(gcSourceAR());
  for (const [key, id] of [['facecam', 'gc-box-fc'], ['gameplay', 'gc-box-gp']]) {
    const [x, y, w, h] = ED.gamingCrop[key];
    const b = $(id);
    b.style.left = `${x * 100}%`;
    b.style.top = `${y * 100}%`;
    b.style.width = `${w * 100}%`;
    b.style.height = `${h * 100}%`;
  }
}

let layoutRequest = 0;
let layoutTimer;
let currentLayout;

function refreshLayout() {
  closeRenderedFrame();
  const revision = ++layoutRequest;
  clearTimeout(layoutTimer);
  currentLayout = null;
  if (!ED.clip || gcIsManual()) return;
  const cid = ED.clip.id;
  const body = {
    format: ED.format, face_tracking: $('ed-face').checked, gaming_split: gcSplit(), gaming_crop: ED.gamingCrop,
    start_s: ED.start_s, end_s: ED.end_s, segments: ED.segments,
    hook_clip_on: $('ed-hook-clip').checked, peak_s: ED.peak, format_options: ED.formatOptions,
  };
  $('ed-stage-hint').textContent = 'Memuat framing…';
  layoutTimer = setTimeout(async () => {
    try {
      const layout = await api(`/clips/${cid}/layout`, { method: 'POST', body });
      if (revision !== layoutRequest) return;
      currentLayout = layout;
      $('ed-stage-hint').textContent = layout.provisional
        ? 'Framing sementara. Render akan menganalisis wajah untuk potongan ini.'
        : 'Preview mengikuti susunan panel dan area crop ekspor.';
      drawOverlay();
    } catch (err) {
      if (revision === layoutRequest) $('ed-stage-hint').textContent = `Framing belum tersedia. ${err.message}`;
    }
  }, 80);
}

function currentShot() {
  if (!currentLayout) return null;
  const t = edRel();
  return currentLayout.shots.find((s) => s.e > t) || currentLayout.shots.at(-1);
}

function drawLayoutFrame(canvas, video) {
  const layout = currentLayout;
  const shot = currentShot();
  if (!shot || video.readyState < 2) return;
  const stage = $('ed-stage');
  const w = Math.max(2, Math.round(stage.clientWidth * devicePixelRatio));
  const h = Math.max(2, Math.round(stage.clientHeight * devicePixelRatio));
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const ctx = canvas.getContext('2d');
  const vw = video.videoWidth, vh = video.videoHeight;
  ctx.fillStyle = shot.color || 'black';
  ctx.fillRect(0, 0, w, h);
  if (shot.boxes) {
    const sx = vw / layout.source_width, sy = vh / layout.source_height;
    const top = shot.boxes.length === 1 ? h : Math.round(h * (shot.top || layout.height / 2) / layout.height);
    shot.boxes.forEach((box, i) => {
      if (!box) {
        drawVideoFit(ctx, video, w, i ? h - top : top, i ? top : 0);
        return;
      }
      const [bw, bh, x, y] = box;
      ctx.drawImage(video, x * sx, y * sy, bw * sx, bh * sy, 0, i ? top : 0, w, i ? h - top : top);
    });
    return;
  }
  if (shot.kind === 'blur') {
    const fill = Math.max(w / vw, h / vh);
    ctx.save();
    ctx.filter = `blur(${Math.max(1, shot.blur * w / layout.width)}px) brightness(${1 - shot.dim})`;
    ctx.drawImage(video, (w - vw * fill) / 2, (h - vh * fill) / 2, vw * fill, vh * fill);
    ctx.restore();
  }
  const fit = Math.min(w / vw, h / vh);
  ctx.drawImage(video, (w - vw * fit) / 2, (h - vh * fit) * (shot.y ?? 0.5), vw * fit, vh * fit);
}

function drawVideoFit(ctx, video, w, h, y) {
  const vw = video.videoWidth, vh = video.videoHeight;
  const fit = Math.min(w / vw, h / vh);
  ctx.drawImage(video, (w - vw * fit) / 2, y + (h - vh * fit) / 2, vw * fit, vh * fit);
}

function gcDrawCanvases() {
  const manual = gcIsManual();
  const prev = $('ed-gaming-preview');
  prev.classList.toggle('hidden', !manual && !currentLayout);
  if (!manual) {
    if (currentLayout) drawLayoutFrame(prev, $('ed-video'));
    return;
  }
  gcEnsureBoxes();
  const v = $('ed-video');
  const hasVideo = v && v.readyState >= 2 && v.videoWidth > 0 && v.videoHeight > 0;

  // 1. Papan crop (video sumber penuh)
  const board = $('gc-board');
  const c1 = $('gc-canvas');
  const bw = Math.max(2, Math.round(board.clientWidth * (window.devicePixelRatio || 1)));
  const bh = Math.max(2, Math.round(board.clientHeight * (window.devicePixelRatio || 1)));
  if (c1.width !== bw || c1.height !== bh) { c1.width = bw; c1.height = bh; }
  const ctx1 = c1.getContext('2d');
  ctx1.clearRect(0, 0, bw, bh);
  if (hasVideo) {
    ctx1.drawImage(v, 0, 0, bw, bh);
    // sedikit redupkan keseluruhan supaya kotak crop makin jelas terbaca
    ctx1.fillStyle = 'rgba(5, 8, 15, 0.34)';
    ctx1.fillRect(0, 0, bw, bh);
    // tampilkan area crop dengan kecerahan penuh
    for (const key of ['gameplay', 'facecam']) {
      const [x, y, w, h] = ED.gamingCrop[key];
      ctx1.drawImage(v, x * v.videoWidth, y * v.videoHeight, w * v.videoWidth, h * v.videoHeight,
        x * bw, y * bh, w * bw, h * bh);
    }
  }

  // 2. Preview 9:16 langsung (atas Facecam, bawah Gameplay)
  const stage = $('ed-stage');
  const pw = Math.max(2, Math.round(stage.clientWidth * (window.devicePixelRatio || 1)));
  const ph = Math.max(2, Math.round(stage.clientHeight * (window.devicePixelRatio || 1)));
  if (prev.width !== pw || prev.height !== ph) { prev.width = pw; prev.height = ph; }
  const ctx2 = prev.getContext('2d');
  ctx2.fillStyle = '#06090f';
  ctx2.fillRect(0, 0, pw, ph);
  if (hasVideo) {
    const faceH = Math.round(ph * gcSplit());
    const gameplayH = ph - faceH;
    const faceY = ED.gamingCrop.swap ? gameplayH : 0;
    const gameplayY = ED.gamingCrop.swap ? 0 : faceH;
    for (const [key, y, h] of [['facecam', faceY, faceH], ['gameplay', gameplayY, gameplayH]]) {
      if (key === 'gameplay' && ED.gamingCrop.gameplay_fit) {
        drawVideoFit(ctx2, v, pw, h, y);
        continue;
      }
      const [x, sy, sw, sh] = ED.gamingCrop[key];
      ctx2.drawImage(v, x * v.videoWidth, sy * v.videoHeight, sw * v.videoWidth, sh * v.videoHeight, 0, y, pw, h);
    }
  }
}

function gcSetupInteractions() {
  const board = $('gc-board');
  let drag = null;
  board.addEventListener('pointerdown', (ev) => {
    const boxEl = ev.target.closest('.crop-box');
    if (!boxEl) return;
    ev.preventDefault();
    const which = boxEl.dataset.box;
    const handle = ev.target.dataset.h || 'move';
    board.querySelectorAll('.crop-box').forEach((b) => b.classList.toggle('active', b === boxEl));
    const rect = board.getBoundingClientRect();
    drag = {
      which, handle, rect,
      startX: ev.clientX, startY: ev.clientY,
      orig: [...ED.gamingCrop[which]],
      nr: gcNormRatio(which),
    };
    boxEl.setPointerCapture(ev.pointerId);
  });
  board.addEventListener('pointermove', (ev) => {
    if (!drag) return;
    const { which, handle, rect, startX, startY, orig, nr } = drag;
    const [ox, oy, ow, oh] = orig;
    const dx = (ev.clientX - startX) / Math.max(1, rect.width);
    const dy = (ev.clientY - startY) / Math.max(1, rect.height);
    if (handle === 'move') {
      const nx = Math.max(0, Math.min(1 - ow, ox + dx));
      const ny = Math.max(0, Math.min(1 - oh, oy + dy));
      ED.gamingCrop[which] = [nx, ny, ow, oh];
    } else {
      const ax = handle.includes('w') ? ox + ow : ox;
      const ay = handle.includes('n') ? oy + oh : oy;
      const maxW = handle.includes('w') ? ax : 1 - ax;
      const maxH = handle.includes('n') ? ay : 1 - ay;
      const px = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
      const py = Math.max(0, Math.min(1, (ev.clientY - rect.top) / Math.max(1, rect.height)));
      const candW = handle.includes('w') ? ax - px : px - ax;
      const candH = handle.includes('n') ? ay - py : py - ay;
      let nh = Math.max(candH, candW / nr);
      const minH = Math.max(0.08, 0.08 / nr);
      const capH = Math.min(maxH, maxW / nr);
      nh = Math.max(Math.min(minH, capH), Math.min(capH, nh));
      const nw = nh * nr;
      const nx = handle.includes('w') ? ax - nw : ax;
      const ny = handle.includes('n') ? ay - nh : ay;
      ED.gamingCrop[which] = [Math.max(0, nx), Math.max(0, ny), nw, nh];
    }
    gcRenderBoxes();
    gcDrawCanvases();
  });
  const endDrag = () => { drag = null; };
  board.addEventListener('pointerup', endDrag);
  board.addEventListener('pointercancel', endDrag);

  document.querySelectorAll('[data-fc-corner]').forEach((btn) => {
    btn.addEventListener('click', () => {
      gcEnsureBoxes();
      const [, , w, h] = ED.gamingCrop.facecam;
      const m = 0.02;
      const c = btn.dataset.fcCorner;
      const x = c.includes('r') ? Math.max(0, 1 - w - m) : m;
      const y = c.includes('b') ? Math.max(0, 1 - h - m) : m;
      ED.gamingCrop.facecam = [x, y, w, h];
      gcRenderBoxes();
      gcDrawCanvases();
    });
  });
  $('gc-reset').onclick = () => {
    const defs = gcDefaultBoxes();
    ED.gamingCrop.facecam = defs.facecam;
    ED.gamingCrop.gameplay = defs.gameplay;
    gcRenderBoxes();
    gcDrawCanvases();
  };
  $('gc-apply-all').onclick = async () => {
    if (!ED.clip) return;
    gcEnsureBoxes();
    const b = $('gc-apply-all');
    b.disabled = true;
    try {
      const r = await api(`/sessions/${ED.clip.session_id}/gaming-crop`, {
        method: 'PUT',
        body: { gaming_crop: ED.gamingCrop, gaming_split: gcSplit(), set_format: true },
      });
      toast(`Crop Gaming diterapkan ke semua ${r.updated} klip di sesi ini.`);
    } catch (e) { toast(e.message, true); }
    b.disabled = false;
  };
}
gcSetupInteractions();

function fmtDurDec(s) {
  if (!Number.isFinite(s)) return '0:00.0';
  s = Math.max(0, s);
  const whole = Math.floor(s);
  const tenths = Math.floor((s - whole) * 10 + 1e-6);
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const sec = String(whole % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${sec}.${tenths}` : `${m}:${sec}.${tenths}`;
}

function edIsCompiled() { return Array.isArray(ED.segments) && ED.segments.length > 0; }
function edSourceDur() {
  const v = $('ed-video');
  const vd = v && Number.isFinite(v.duration) && v.duration > 0 ? v.duration : 0;
  return Math.max(vd, Number(ED.source.duration_s) || 0, ED.end_s || 0, 10);
}
function edTotalDur() {
  const last = ED.timeline.at(-1);
  return last ? last.offset + (last.e - last.s) : 0;
}
function edMapRelToSrc(relT) {
  const idx = ED.timeline.findIndex((sg, i) => i + 1 === ED.timeline.length || relT < ED.timeline[i + 1].offset);
  if (idx < 0) return null;
  const sg = ED.timeline[idx];
  return {srcT: Math.max(sg.s, Math.min(sg.e, sg.s + (relT - sg.offset))), segIdx: idx};
}
function edRel() {
  const sg = ED.timeline[ED.curSeg];
  return sg ? sg.offset + Math.max(0, Math.min(sg.e - sg.s, $('ed-video').currentTime - sg.s)) : 0;
}
function edSegmentIndex(idx) {
  return idx + ED.timeline.length - ED.segments.length;
}
function edSyncPeakBounds() {
  const peak = $('ed-peak');
  peak.min = 0;
  peak.max = edSourceDur();
  peak.step = 'any';
  peak.value = ED.peak ?? (ED.start_s + (ED.end_s - ED.start_s) * 0.65);
}

function edRefreshWords(segmentIndex = null, sourceTime = null) {
  clearTimeout(ED.wordsTimer);
  const version = ++ED.wordsVersion;
  const video = $('ed-video');
  video.pause();
  ED.timeline = [];
  ED.words = [];
  renderWords();
  edRenderDurUi();
  drawOverlay();
  ED.wordsTimer = setTimeout(async () => {
    try {
      const q = new URLSearchParams({
        start_s: ED.start_s, end_s: ED.end_s, segments: JSON.stringify(ED.segments),
        hook_clip_on: $('ed-hook-clip').checked,
      });
      if (ED.peak != null) q.set('peak_s', ED.peak);
      const r = await api(`/clips/${ED.clip.id}/words?${q}`);
      if (version !== ED.wordsVersion) return;
      ED.timeline = r.timeline;
      ED.words = r.words;
      ED.curSeg = segmentIndex == null ? 0 : edSegmentIndex(segmentIndex);
      const sg = ED.timeline[ED.curSeg] || ED.timeline[0];
      video.currentTime = sourceTime != null && sourceTime >= sg.s && sourceTime < sg.e ? sourceTime : sg.s;
      edRenderDurUi();
      renderWords();
      drawOverlay();
    } catch (e) { if (version === ED.wordsVersion) toast(e.message, true); }
  }, 150);
}

function edRenderDurUi() {
  if (!ED.clip) return;
  const compiled = edIsCompiled();
  $('ed-trim-box').classList.toggle('hidden', compiled);
  $('ed-segs-box').classList.toggle('hidden', !compiled);
  const tot = edTotalDur();
  const srcD = edSourceDur();
  if (!compiled) {
    $('ed-dur-badge').textContent = `${tot.toFixed(1)} dtk · sumber ${fmtDur(srcD)}`;
    $('ed-start-val').textContent = fmtDurDec(ED.start_s);
    $('ed-end-val').textContent = fmtDurDec(ED.end_s);
    if ($('ed-ts-start') && document.activeElement !== $('ed-ts-start')) $('ed-ts-start').value = fmtDur(ED.start_s);
    if ($('ed-ts-end') && document.activeElement !== $('ed-ts-end')) $('ed-ts-end').value = fmtDur(ED.end_s);
  } else {
    $('ed-dur-badge').textContent = `${ED.segments.length} potongan · total ${tot.toFixed(1)} dtk`;
    const box = $('ed-segs-list');
    box.innerHTML = '';
    ED.segments.forEach((sg, idx) => {
      const d = Math.max(0.5, sg.e - sg.s);
      const adjust = (edge, delta) => {
        const lim = edSourceDur();
        if (edge === 's') {
          const ns = Math.max(0, Math.min(sg.e - 0.8, sg.s + delta));
          sg.s = Math.round(ns * 100) / 100;
        } else {
          const ne = Math.min(lim, Math.max(sg.s + 0.8, sg.e + delta));
          sg.e = Math.round(ne * 100) / 100;
        }
        edOnRangeUpdated(idx, edge === 's' ? sg.s : Math.max(sg.s, sg.e - 1.5));
      };
      box.append(el('div', { class: `seg-item${edSegmentIndex(idx) === ED.curSeg ? ' now' : ''}`, 'data-seg': String(idx) },
        el('span', { class: 'seg-idx tnum' }, `#${idx + 1}`),
        el('div', { class: 'seg-meta' },
          el('span', { class: 'seg-time tnum' }, `${fmtDurDec(sg.s)} – ${fmtDurDec(sg.e)} (${d.toFixed(1)} dtk)`),
          sg.note ? el('span', { class: 'seg-note', title: sg.note }, sg.note) : null),
        el('div', { class: 'seg-acts' },
          el('button', { type: 'button', class: 'ghost xs', title: 'Putar potongan ini', onclick: () => {
            if (!ED.timeline.length) return;
            ED.curSeg = edSegmentIndex(idx);
            const v = $('ed-video');
            v.currentTime = sg.s;
            v.play().catch(() => {});
            edRenderDurUi();
          } }, '▶'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Mundurkan awal 2 detik', onclick: () => adjust('s', -2) }, 'Awal −2s'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Majukan awal 2 detik', onclick: () => adjust('s', 2) }, '+2s'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Pendekkan akhir 2 detik', onclick: () => adjust('e', -2) }, 'Akhir −2s'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Perpanjang akhir 2 detik', onclick: () => adjust('e', 2) }, '+2s'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Pindah scene lebih awal', disabled: idx === 0, onclick: () => {
            if (idx <= 0) return;
            const tmp = ED.segments[idx - 1]; ED.segments[idx - 1] = ED.segments[idx]; ED.segments[idx] = tmp;
            edOnRangeUpdated(idx - 1);
          } }, '↑'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Pindah scene lebih akhir', disabled: idx === ED.segments.length - 1, onclick: () => {
            if (idx >= ED.segments.length - 1) return;
            const tmp = ED.segments[idx + 1]; ED.segments[idx + 1] = ED.segments[idx]; ED.segments[idx] = tmp;
            edOnRangeUpdated(idx + 1);
          } }, '↓'),
          el('button', { type: 'button', class: 'ghost xs', title: 'Hapus potongan ini', disabled: ED.segments.length <= 1, onclick: () => {
            if (ED.segments.length <= 1) return;
            ED.segments.splice(idx, 1);
            edOnRangeUpdated(Math.min(idx, ED.segments.length - 1));
          } }, '×'))));
    });
  }
  $('ed-seek').max = tot.toFixed(2);
  edSyncPeakBounds();
  edHookUi();
}

function edOnRangeUpdated(segmentIndex = null, sourceTime = null) {
  if (edIsCompiled()) {
    ED.start_s = Math.min(...ED.segments.map((x) => x.s));
    ED.end_s = Math.max(...ED.segments.map((x) => x.e));
  }
  refreshLayout();
  edRefreshWords(segmentIndex, sourceTime);
}

document.querySelectorAll('[data-trim]').forEach((btn) => {
  btn.addEventListener('click', () => {
    if (!ED.clip || edIsCompiled()) return;
    const edge = btn.dataset.trim;
    const delta = Number(btn.dataset.delta);
    const lim = edSourceDur();
    if (edge === 'start') {
      const ns = Math.max(0, Math.min(ED.end_s - 3, ED.start_s + delta));
      if (Math.abs(ns - ED.start_s) < 0.05) return toast(delta > 0 ? 'Durasi minimal 3 detik.' : 'Sudah di awal video.', true);
      ED.start_s = Math.round(ns * 100) / 100;
      $('ed-video').currentTime = ED.start_s;
    } else {
      const ne = Math.min(lim, Math.max(ED.start_s + 3, ED.end_s + delta));
      if (Math.abs(ne - ED.end_s) < 0.05) return toast(delta < 0 ? 'Durasi minimal 3 detik.' : 'Sudah di akhir video.', true);
      ED.end_s = Math.round(ne * 100) / 100;
      $('ed-video').currentTime = Math.max(ED.start_s, ED.end_s - 2.0);
    }
    edOnRangeUpdated(null, $('ed-video').currentTime);
  });
});

$('ed-set-start').onclick = () => {
  if (!ED.clip || edIsCompiled()) return;
  const ct = $('ed-video').currentTime;
  const ns = Math.max(0, Math.min(ED.end_s - 3, ct));
  ED.start_s = Math.round(ns * 100) / 100;
  edOnRangeUpdated(null, ct);
  toast(`Awal klip diatur ke ${fmtDurDec(ED.start_s)}.`);
};
$('ed-set-end').onclick = () => {
  if (!ED.clip || edIsCompiled()) return;
  const ct = $('ed-video').currentTime;
  const lim = edSourceDur();
  const ne = Math.min(lim, Math.max(ED.start_s + 3, ct));
  ED.end_s = Math.round(ne * 100) / 100;
  edOnRangeUpdated(null, ct);
  toast(`Akhir klip diatur ke ${fmtDurDec(ED.end_s)}.`);
};
$('ed-seg-add').onclick = () => {
  if (!ED.clip || !edIsCompiled()) return;
  const lim = edSourceDur();
  const s = Math.max(0, Math.min(lim - 1.5, $('ed-video').currentTime || 0));
  const e = Math.min(lim, s + 5.0);
  if (ED.segments.length >= 30) return toast('Maksimal 30 potongan.', true);
  const added = { s: Math.round(s * 100) / 100, e: Math.round(e * 100) / 100, note: 'Potongan tambahan' };
  ED.segments.push(added);
  ED.segments.sort((a, b) => a.s - b.s);
  edOnRangeUpdated(ED.segments.indexOf(added));
  toast('Potongan 5 detik ditambahkan.');
};

async function openEditor(cid) {
  clearTimeout(ED.wordsTimer);
  const version = ++ED.wordsVersion;
  let r;
  try { r = await api(`/clips/${cid}/words`); } catch (e) { return toast(e.message, true); }
  if (version !== ED.wordsVersion) return;
  ED.timeline = r.timeline;
  ED.peak = r.clip.peak_s;
  ED.clip = r.clip;
  ED.formatOptions = JSON.parse(r.clip.format_options || '{}');
  ED.words = r.words;
  ED.overrides = JSON.parse(r.clip.caption_overrides || '{}');
  ED.wordStyles = JSON.parse(r.clip.word_styles || '{}');
  ED.wordTimings = JSON.parse(r.clip.word_timings || '{}');
  ED.subPos = JSON.parse(r.clip.sub_pos || '{}');
  ED.sceneTransition = r.clip.scene_transition || 'cut';
  ED.sceneTransitionS = Number(r.clip.scene_transition_s || 0.35);
  if ($('ed-scene-tr')) $('ed-scene-tr').value = ED.sceneTransition;
  if ($('ed-scene-tr-s')) $('ed-scene-tr-s').value = ED.sceneTransitionS;
  ED.outroOn = r.clip.outro_on != null ? Boolean(r.clip.outro_on) : Boolean(settingsCache && settingsCache.settings && settingsCache.settings.outro && settingsCache.settings.outro.enabled);
  ED.dirty = false;
  if ($('ed-dirty-badge')) $('ed-dirty-badge').classList.add('hidden');
  ED.subEngine = r.clip.subtitle_engine || (settingsCache && settingsCache.settings && settingsCache.settings.subtitle_engine) || 'gloss_v2';
  ED.subTheme = r.clip.subtitle_theme || (settingsCache && settingsCache.settings && settingsCache.settings.subtitle_theme) || 'kacaunk';
  ED.subMotion = r.clip.subtitle_motion || (settingsCache && settingsCache.settings && settingsCache.settings.subtitle_motion) || 'kacaunk_duo_alt';
  ED.vfxFlash = r.clip.vfx_peak_flash != null ? Boolean(r.clip.vfx_peak_flash) : Boolean(settingsCache && settingsCache.settings && settingsCache.settings.vfx_peak_flash);
  ED.vfxSfx = r.clip.vfx_sfx_hits != null ? Boolean(r.clip.vfx_sfx_hits) : Boolean(settingsCache && settingsCache.settings && settingsCache.settings.vfx_sfx_hits);
  ED.selectedWordIdx = null;
  if ($('ed-sub-engine')) $('ed-sub-engine').value = ED.subEngine;
  if ($('ed-sub-theme')) $('ed-sub-theme').value = ED.subTheme;
  if ($('ed-sub-motion')) $('ed-sub-motion').value = ED.subMotion;
  if ($('ed-vfx-flash')) $('ed-vfx-flash').checked = ED.vfxFlash;
  if ($('ed-vfx-sfx')) $('ed-vfx-sfx').checked = ED.vfxSfx;
  _syncEdEngineUi();
  if (settingsCache && settingsCache.settings) syncQuickWatermarkUi(settingsCache.settings);
  if ($('th-title')) $('th-title').value = r.clip.hook_title || '';
  if ($('th-img')) { $('th-img').style.display = 'none'; $('th-img').src = ''; }
  if ($('th-placeholder')) $('th-placeholder').classList.remove('hidden');
  if ($('th-variants-grid')) { $('th-variants-grid').innerHTML = ''; $('th-variants-grid').classList.add('hidden'); }
  if ($('th-status')) $('th-status').textContent = '';
  ED.styleId = r.clip.caption_style_id || (r.style && r.style.id);
  ED.source = r.source || { width: 1920, height: 1080, duration_s: r.clip.end_s };
  ED.facecam = r.facecam || null;
  ED.start_s = Number(r.clip.start_s);
  ED.end_s = Number(r.clip.end_s);
  ED.segments = clipSegs(r.clip).map((x) => ({ s: Number(x.s), e: Number(x.e), note: x.note || '' }));
  ED.curSeg = 0;
  let gc = {};
  try { gc = JSON.parse(r.clip.gaming_crop || '{}'); } catch { gc = {}; }
  ED.gamingCrop = {
    ...gc,
    mode: gc.mode === 'manual' ? 'manual' : 'auto',
    facecam: Array.isArray(gc.facecam) ? gc.facecam : null,
    gameplay: Array.isArray(gc.gameplay) ? gc.gameplay : null,
  };
  let wsp = {};
  try { wsp = JSON.parse(r.clip.word_speakers || '{}'); } catch { wsp = {}; }
  ED.wordSpeakers = wsp;
  ED.speakerSubMode = r.clip.speaker_sub_mode || 'off';
  ED.titles = [];
  if (!STYLES.length) await loadStyles();
  show('editor');
  const c = ED.clip;
  $('ed-head').textContent = `Edit klip #${c.rank}`;
  initExports(c);
  ED.format = c.format;
  edFmt.set(c.format);
  edGmode.set(ED.gamingCrop.mode);
  $('ed-face').checked = !!c.face_tracking;
  $('ed-split').value = Math.round((c.gaming_split || 0.4) * 100);
  $('ed-hook-clip').checked = !!c.hook_clip_on;
  edRenderDurUi();
  edFormatUi();
  $('ed-title').value = c.hook_title;
  $('ed-title-ov').checked = !!c.title_overlay;
  $('ed-subs').checked = !!c.subtitle_on;
  $('ed-titles').innerHTML = '';
  edStageShape();
  const v = $('ed-video');
  v.src = media(`/sessions/${c.session_id}/source`);
  v.onloadedmetadata = () => {
    if (Number.isFinite(v.duration) && v.duration > 0 && !ED.source.duration_s) ED.source.duration_s = v.duration;
    if (ED.timeline.length) v.currentTime = ED.timeline[0].s;
    edRenderDurUi();
    gcRenderBoxes();
    drawOverlay();
  };
  v.onloadeddata = () => { gcRenderBoxes(); drawOverlay(); };
  v.onerror = () => toast('Video sumber tidak bisa diputar (mungkin sudah dihapus). Caption tetap bisa diedit.', true);
  renderPresets();
  renderWords();
  fillCustomForm(edStyle());
  if (typeof window.syncV5OnOpen === 'function') window.syncV5OnOpen();
  drawOverlay();
}

const edFmt = choice('ed-format', (v) => { ED.format = v; edFormatUi(); });
const edGmode = choice('ed-gmode', (v) => {
  ED.gamingCrop.mode = v === 'manual' ? 'manual' : 'auto';
  if (ED.gamingCrop.mode === 'manual') gcEnsureBoxes();
  edFormatUi();
});
function edStageShape() {
  const f = ED.format;
  $('ed-stage').className = 'stage' + (f === 'square' ? ' square' : f === 'landscape' ? ' landscape' : f === 'blurbg916' ? ' blur' : '');
}
function edHookUi() {
  const c = ED.clip;
  if (!c) return;
  const on = $('ed-hook-clip').checked;
  $('ed-peak-box').classList.toggle('hidden', !on);
  if (!on) return;
  $('ed-peak-val').textContent = fmtDur(Number($('ed-peak').value));
  $('ed-peak-info').textContent = ED.timeline.map(sg => `${fmtDurDec(sg.s)}–${fmtDurDec(sg.e)}`).join(' → ');

}
const FRAMING_FIELDS = ['mode', 'x', 'y', 'zoom', 'background', 'color', 'blur', 'dim'];

function framingSettings() {
  const background = ED.formatOptions?.[ED.format]?.background;
  return {
    mode: 'auto', x: 0.5, y: 0.5, zoom: 1, blur: 24, dim: 0.08, color: '#000000',
    ...(ED.formatOptions?.[ED.format] || {}),
    background: background === 'black' ? 'solid' : background || (ED.format === 'blurbg916' ? 'blur' : 'solid'),
  };
}

function showShotFraming() {
  const shot = currentShot();
  const options = framingSettings();
  const panel = $('ed-shot-framing');
  const visible = ED.format === 'face916' && options.mode === 'auto' && shot?.e > shot?.s;
  panel.classList.toggle('hidden', !visible);
  if (!visible) { delete panel.dataset.range; return; }
  const range = `${shot.s}-${shot.e}`;
  if (panel.dataset.range === range) return;
  panel.dataset.range = range;
  const saved = options.shots?.find((item) => item.s === shot.s && item.e === shot.e);
  $('ed-shot-range').textContent = `Shot ${fmtDur(shot.s)}–${fmtDur(shot.e)}`;
  for (const key of ['x', 'y', 'zoom']) $(`ed-shot-${key}`).value = saved?.[key] ?? (key === 'zoom' ? 1 : 0.5);
}

function setShotFraming(reset) {
  const shot = currentShot();
  if (!shot || shot.e <= shot.s) return;
  const options = framingSettings();
  const shots = (options.shots || []).filter((item) => item.s !== shot.s || item.e !== shot.e);
  if (!reset && shots.length >= 150) return toast('Maksimal 150 override shot.', true);
  if (!reset) shots.push({ s: shot.s, e: shot.e, x: Number($('ed-shot-x').value),
    y: Number($('ed-shot-y').value), zoom: Number($('ed-shot-zoom').value) });
  ED.formatOptions.face916 = { ...options, shots };
  delete $('ed-shot-framing').dataset.range;
  refreshLayout();
}
$('ed-shot-apply').onclick = () => setShotFraming(false);
$('ed-shot-reset').onclick = () => setShotFraming(true);

function showFraming() {
  const blurPreset = ED.format === 'blurbg916';
  const options = framingSettings();
  const fit = blurPreset || options.mode === 'fit' || (ED.format === 'landscape' && options.mode === 'auto');
  const fill = !blurPreset && options.mode === 'fill';
  const visible = { mode: !blurPreset, x: fill, y: fill || fit, zoom: fill,
    background: fit, color: fit && options.background === 'solid', blur: fit && options.background === 'blur', dim: fit && options.background === 'blur' };
  $('ed-framing').classList.toggle('hidden', ED.format === 'gaming916');
  for (const key of FRAMING_FIELDS) {
    $(`ed-framing-${key}`).value = options[key];
    $(`ed-framing-${key}-label`).classList.toggle('hidden', !visible[key]);
  }
}

for (const key of FRAMING_FIELDS) {
  $(`ed-framing-${key}`).addEventListener('input', (event) => {
    if (!ED.clip) return;
    const input = event.target;
    const value = input.type === 'range' ? Number(input.value) : input.value;
    ED.formatOptions[ED.format] = { ...framingSettings(), [key]: value };
    if (input.tagName === 'SELECT') showFraming();
    refreshLayout();
  });
}

function edFormatUi() {
  const f = ED.format;
  const isGaming = f === 'gaming916';
  const manual = gcIsManual();
  const isPip = isGaming && ED.gamingCrop.placement === 'pip';
  $('ed-split-box').classList.toggle('hidden', !isGaming || isPip);
  if ($('ed-fc-place-box')) $('ed-fc-place-box').classList.toggle('hidden', !isGaming);
  if ($('ed-pip-controls')) $('ed-pip-controls').classList.toggle('hidden', !isPip);
  if (typeof edFcPlace !== 'undefined') edFcPlace.set(isPip ? 'pip' : 'split');
  if ($('ed-pip-x')) $('ed-pip-x').value = ED.gamingCrop.pip_x ?? 0.92;
  if ($('ed-pip-y')) $('ed-pip-y').value = ED.gamingCrop.pip_y ?? 0.06;
  if ($('ed-pip-size')) $('ed-pip-size').value = ED.gamingCrop.pip_size ?? 0.32;
  if ($('ed-pip-shape')) $('ed-pip-shape').value = ED.gamingCrop.pip_shape || 'rect';
  $('ed-gmode-box').classList.toggle('hidden', !isGaming);
  $('ed-gaming-layout').classList.toggle('hidden', !isGaming || isPip);
  $('ed-gameplay-fit').checked = !!ED.gamingCrop.gameplay_fit;
  $('ed-gaming-swap').checked = !!ED.gamingCrop.swap;
  $('ed-no-facecam').checked = ED.gamingCrop.no_facecam === 'fit';
  $('ed-no-facecam').disabled = manual;
  $('ed-crop-box').classList.toggle('hidden', !manual);
  $('ed-split-val').textContent = `${$('ed-split').value}%`;
  $('ed-face').disabled = !['face916', 'square', 'gaming916'].includes(f) || manual;
  $('ed-stage-hint').textContent = manual
    ? 'Preview langsung sesuai area Facecam (atas) dan Gameplay (bawah) yang kamu pilih.'
    : 'Preview memakai video sumber dengan crop tengah. Posisi wajah dan layout 2 orang terlihat di hasil render.';
  edStageShape();
  showFraming();
  refreshLayout();
  edHookUi();
  if (manual) gcRenderBoxes();
  drawOverlay();
}
$('ed-split').addEventListener('input', edFormatUi);
$('ed-face').addEventListener('change', edFormatUi);
for (const [id, key] of [['ed-gameplay-fit', 'gameplay_fit'], ['ed-gaming-swap', 'swap'], ['ed-no-facecam', 'no_facecam']]) {
  $(id).addEventListener('change', () => {
    ED.gamingCrop[key] = $(id).checked ? (key === 'no_facecam' ? 'fit' : true) : false;
    edFormatUi();
  });
}
$('ed-hook-clip').addEventListener('change', () => { refreshLayout(); edRefreshWords(); });
$('ed-peak').addEventListener('input', () => {
  ED.peak = Number($('ed-peak').value);
  refreshLayout();
  edRefreshWords();
});

function drawOverlay() {
  if (!ED.clip || !$('view-editor').classList.contains('on')) return;
  gcDrawCanvases();
  showShotFraming();
  const st = edStyle();
  if (!st) return;
  const t = edRel();
  const dur = edTotalDur();
  const stage = $('ed-stage');
  const H = stage.clientHeight;
  const land = ED.format === 'landscape';
  const px = st.font_size * (land ? 0.75 * H / 1080 : H / 1920);
  const cap = $('ed-ov-cap');
  cap.innerHTML = '';
  let y = st.position_y;
  if (currentShot()?.kind === 'dual') y = 0.5;
  if (ED.format === 'gaming916' && ED.gamingCrop.placement !== 'pip') {
    const shot = currentShot();
    let splitY = null;
    if (gcIsManual()) splitY = ED.gamingCrop.swap ? 1 - gcSplit() : gcSplit();
    else if (shot?.kind === 'gaming') splitY = shot.top / currentLayout.height;
    if (splitY != null) y = ED.gamingCrop.swap ? Math.max(0.12, splitY - 0.08) : Math.min(0.88, splitY + 0.08);
  }
  const sp = ED.subPos || {};
  if (sp.y != null) y = sp.y;
  cap.style.top = `${y * 100}%`;
  cap.style.left = `${(sp.x != null ? sp.x : 0.5) * 100}%`;
  cap.style.transform = `translate(-50%, -50%) scale(${sp.scale || 1})`;
  drawPipAndWatermarkPreview(stage);
  if ($('ed-subs').checked) {
    const useV2 = (ED.subEngine || 'gloss_v2') !== 'classic';
    const thPreview = V2_THEMES[ED.subTheme || 'kacaunk'] || V2_THEMES.kacaunk;
    const motion = ED.subMotion || 'kacaunk_duo_alt';
    const isOri = motion === 'kacaunk_ori_1line';
    const isDuo = useV2 && ['kacaunk_duo_alt', 'kacaunk_duo_progressive', 'kacaunk_duo_swap'].includes(motion);
    const maxLines = Math.max(1, Math.min(2, Number(sp.lines || 1)));
    const userWpl = Math.max(0, Math.min(5, Number(sp.words_per_line || 0)));
    const effWpl = maxLines === 2 ? (userWpl > 0 ? userWpl : 2) : (userWpl > 0 ? userWpl : (isDuo ? 2 : (isOri ? 5 : Math.max(1, st.words_per_line || 3))));
    const maxW = effWpl * maxLines;
    const align = ['left', 'center', 'right'].includes(sp.align) ? sp.align : 'center';
    const lineGap = Math.max(0.6, Math.min(1.8, Number(sp.line_gap || 1.0)));
    const wordGap = Math.max(0.30, Math.min(2.40, Number(sp.word_gap != null ? sp.word_gap : 1.0)));
    const gapBase = thPreview.wordGapBaseEm || (isOri ? 0.31 : 0.26);
    const rowGapCss = `${(gapBase * wordGap).toFixed(3)}em`;
    const brSet = new Set((sp.breaks || []).map(String));
    const spMode = ED.speakerSubMode || 'off';
    const segWords = edActiveWords().filter((w) => {
      if (w.seg !== ED.curSeg) return false;
      const wsp = (ED.wordSpeakers && ED.wordSpeakers[String(w.i)]) || w.sp || 'streamer';
      if (wsp === 'hide') return false;
      if (spMode === 'streamer_only' && wsp === 'game') return false;
      if (spMode === 'game_only' && wsp !== 'game') return false;
      return true;
    });
    const budget = (useV2 && maxLines === 1 && (isOri || thPreview.maxLineWidth)) ? {
      maxW: (thPreview.maxLineWidth || 980) / Math.max(0.65, Number(sp.scale || 1)),
      wordGapPx: 24 * wordGap,
      widthFn: (w) => _measureSubWordPx(w.t, thPreview, thPreview.popScale || 1.07),
    } : null;
    const groups = groupWords(segWords, maxW, brSet, maxLines, budget);
    for (let gi = 0; gi < groups.length; gi++) {
      const g = groups[gi];
      const nxt = gi + 1 < groups.length ? groups[gi + 1][0].s : (ED.timeline[ED.curSeg + 1]?.offset ?? dur);
      const hold = Math.min(nxt, g[g.length - 1].e + 0.4);
      if (t < g[0].s || t >= hold) continue;
      let active = 0;
      for (let k = 0; k < g.length; k++) if (t >= g[k].s) active = k;
      // Pisah chunk ke 1 atau 2 baris persis seperti motion_v3._split_sprites_into_rows
      let rows = [g.map((w, k) => ({ w, k }))];
      if (maxLines >= 2 && g.length >= 2) {
        const brIdx = g.findIndex((w, k) => k > 0 && (w._breakBefore || brSet.has(String(w.i))));
        const cut = brIdx > 0 ? brIdx : (effWpl >= 1 && g.length > effWpl ? effWpl : Math.ceil(g.length / 2));
        rows = [g.slice(0, cut).map((w, k) => ({ w, k })), g.slice(cut).map((w, j) => ({ w, k: cut + j }))].filter((r) => r.length);
      }
      const line = el('div', { class: `cap-block align-${align}` });
      line.style.gap = `${Math.round(4 * lineGap)}px`;
      if (useV2) {
        ensureKanitFont();
        const th = thPreview;
        const basePx = 72 * (land ? 0.72 * H / 1080 : H / 1920);
        const chunkP = Math.min(1, Math.max(0, (t - g[0].s) / 0.14));
        const chunkEase = 1 - Math.pow(1 - chunkP, 3);
        line.style.fontFamily = th.font;
        line.style.fontWeight = String(th.fontWeight || 900);
        line.style.fontStyle = th.italic ? 'italic' : 'normal';
        line.style.fontSize = `${basePx}px`;
        line.style.opacity = isOri ? '1' : String(Math.min(1, chunkP * 1.4));
        line.style.transform = isOri ? '' : `translateY(${((1 - chunkEase) * 10).toFixed(1)}px) scale(${(0.94 + 0.06 * chunkEase).toFixed(3)})`;
        const stageScaleY = land ? (0.72 * H / 1080) : (H / 1920);
        rows.forEach((rowItems) => {
          const rowEl = el('div', { class: 'cap-row' });
          rowEl.style.gap = rowGapCss;
          rowItems.forEach(({ w, k }) => {
            if ((motion === 'word_pop' || motion === 'kacaunk_duo_progressive') && k > active) return;
            const ws = (ED.wordStyles || {})[String(w.i)] || {};
            const wsp = (ED.wordSpeakers && ED.wordSpeakers[String(w.i)]) || w.sp || 'streamer';
            const role = ws.role || '';
            const isAct = k === active;
            const isHero = role === 'hero';
            const isGameDual = spMode === 'dual_style' && wsp === 'game' && !role && !ws.color;
            const isSwapYellow = motion === 'kacaunk_duo_swap' ? ((k + gi) % 2 === 0) : isAct;
            let stops = isGameDual ? (isAct ? ['#B5F4FF', '#45E0FF', '#12B5E5'] : ['#D6F7FF', '#8EEBFF', '#57D4F5']) : (th[role] || (isSwapYellow ? th.active : th.settled));
            if (ws.color) stops = [ws.color, ws.color, ws.color];
            const rawUpper = ws.uppercase !== undefined ? Boolean(ws.uppercase) : (isHero || role === 'danger');
            const upper = (th.activeOnlyUppercase && isHero && ws.uppercase === undefined && !isSwapYellow) ? false : rawUpper;
            const txt = upper ? w.t.toUpperCase() : w.t;
            const sw = Math.max(2, (isHero ? 7 : 6) * stageScaleY);
            const glowCol = ws.color || stops[1];
            let tf = '';
            let extraCls = 'gloss-w';
            let pillBg = '';
            if (isAct) {
              const wp = Math.min(1, Math.max(0, (t - w.s) / (isOri ? 0.20 : 0.22)));
              const smoother = (x) => x * x * x * (x * (6 * x - 15) + 10);
              const decay = 1 - smoother(wp);
              const sign = k % 2 === 0 ? 1 : -1;
              let sc = 1.0, dy = 0, rot = 0;
              if (isOri) {
                if (wp <= 0.50) {
                  const u = smoother(wp / 0.50);
                  sc = 0.75 + (1.14 - 0.75) * u;
                  dy = (19 + (-5 - 19) * u) * stageScaleY;
                } else {
                  const v = smoother((wp - 0.50) / 0.50);
                  sc = 1.14 + (1.07 - 1.14) * v;
                  dy = (-5 + (-2 - -5) * v) * stageScaleY;
                }
              } else if (motion === 'bounce_karaoke') {
                const arc = Math.sin(Math.PI * Math.min(1, wp * 1.15));
                sc = 1.0 + 0.14 * arc + 0.04; dy = -14 * arc; rot = sign * 2.8 * arc;
              } else if (motion === 'word_pop') {
                const u = wp - 1; const bo = 1 + 3.1 * u * u * u + 2.1 * u * u;
                sc = 0.65 + 0.42 * bo; dy = (1 - wp) * 10; rot = sign * 2.2 * decay;
              } else if (motion === 'glow_pill') {
                sc = 1.0 + 0.05 * Math.sin(Math.PI * wp); extraCls += ' pill-active';
                pillBg = `background:${glowCol}dd;box-shadow:0 0 16px ${glowCol}aa;`;
              } else {
                const u = wp - 1; const bo = 1 + 2.55 * u * u * u + 1.55 * u * u;
                sc = 0.84 + (isHero && motion === 'hero_punch' ? 0.30 : 0.21) * bo; dy = -9 * decay; rot = sign * 3.1 * decay;
              }
              const boxSc = isOri ? 1.07 : 1.0;
              tf = `transform:translateY(${dy.toFixed(1)}px) scale(${(sc / boxSc).toFixed(3)}) rotate(${rot.toFixed(2)}deg);`;
            }
            const heroEm = th.heroScale ? `${th.heroScale}em` : '1.12em';
            const actLayoutEm = (isOri && isAct && !isHero) ? 'font-size:1.07em;' : '';
            const wWrap = el('span', { class: extraCls, style: `${isHero ? `font-size:${heroEm};` : (isGameDual ? 'font-size:0.86em;' : actLayoutEm)}${pillBg}${tf}` },
              el('span', { class: 'gw-stroke', 'aria-hidden': 'true', style: `-webkit-text-stroke:${sw * 2}px ${th.stroke}` }, txt),
              el('span', { class: 'gw-fill', style: `background-image:linear-gradient(180deg,${stops.join(',')});filter:${(isSwapYellow || isHero || ws.color || isGameDual) ? `drop-shadow(0 0 8px ${glowCol}${isOri ? '66' : '99'})` : 'drop-shadow(0 2px 4px rgba(0,0,0,0.75))'}` }, txt));
            rowEl.append(wWrap);
          });
          if (rowEl.childNodes.length) line.append(rowEl);
        });
      } else {
        rows.forEach((rowItems) => {
          const rowEl = el('div', { class: 'cap-row' });
          rowEl.style.gap = rowGapCss;
          rowItems.forEach(({ w, k }) => {
            const txt = st.uppercase ? w.t.toUpperCase() : w.t;
            rowEl.append(el('span', { style: `color:${k === active ? st.highlight_color : st.color}` }, txt));
          });
          line.append(rowEl);
        });
        Object.assign(line.style, {
          fontFamily: `"${st.font_family}"`, fontSize: `${px}px`, fontWeight: st.bold ? '700' : '400',
          color: st.color,
        });
        const o = Math.max(0, st.outline_px * (land ? 0.75 * H / 1080 : H / 1920));
        if (st.box) {
          Object.assign(line.style, { background: st.outline_color, padding: `${o * 0.6}px ${o}px`, boxDecorationBreak: 'clone' });
        } else if (o > 0) {
          line.style.webkitTextStroke = `${o * 2}px ${st.outline_color}`;
          line.style.paintOrder = 'stroke fill';
        }
      }
      cap.append(line);
      break;
    }
  }
  const ti = $('ed-ov-title');
  const showTitle = $('ed-title-ov').checked && t < 3 && $('ed-title').value.trim();
  ti.classList.toggle('hidden', !showTitle);
  if (showTitle) {
    ti.innerHTML = '';
    ti.style.top = `${(ED.format === 'gaming916' ? 0.06 : 0.10) * 100}%`;
    const sp = el('span', {}, $('ed-title').value.trim());
    sp.style.fontSize = `${76 * (land ? 0.75 * H / 1080 : H / 1920)}px`;
    ti.append(sp);
  }
  $('ed-seek').value = t.toFixed(2);
  $('ed-time').textContent = `${fmtDur(t)} / ${fmtDur(dur)}`;
  document.querySelectorAll('#ed-words .wchip').forEach((chip) => {
    chip.classList.toggle('now', t >= Number(chip.dataset.s) && t < Number(chip.dataset.e));
  });
  if (edIsCompiled()) {
    document.querySelectorAll('#ed-segs-list .seg-item').forEach((row, i) => {
      row.classList.toggle('now', edSegmentIndex(i) === ED.curSeg);
    });
  }
}

function edLoop() {
  const v = $('ed-video');
  const sg = ED.timeline[ED.curSeg];
  if (sg && !v.seeking && v.currentTime >= sg.e) edAdvance();
  drawOverlay();
  if (!v.paused) ED.raf = requestAnimationFrame(edLoop);
}

function edAdvance() {
  const v = $('ed-video');
  const next = ED.curSeg + 1;
  const finished = next >= ED.timeline.length;
  if (finished) v.pause();
  ED.curSeg = finished ? 0 : next;
  v.currentTime = ED.timeline[ED.curSeg].s;
  if (!finished && v.paused) v.play().catch(() => {});
}

$('ed-video').addEventListener('ended', () => {
  if (ED.timeline.length && $('ed-video').ended) edAdvance();
});
$('ed-play').onclick = () => {
  const v = $('ed-video');
  const sg = ED.timeline[ED.curSeg];
  if (!sg) return;
  if (v.paused) {
    if (v.currentTime < sg.s || v.currentTime >= sg.e) v.currentTime = sg.s;
    v.play().catch(() => {});
  } else v.pause();
};
$('ed-video').addEventListener('play', () => { $('ed-play').textContent = 'Jeda'; ED.raf = requestAnimationFrame(edLoop); });
$('ed-video').addEventListener('pause', () => { $('ed-play').textContent = 'Putar'; cancelAnimationFrame(ED.raf); drawOverlay(); });
$('ed-video').addEventListener('seeked', drawOverlay);
$('ed-seek').addEventListener('input', () => {
  const m = edMapRelToSrc(Number($('ed-seek').value));
  if (!m) return;
  ED.curSeg = m.segIdx;
  $('ed-video').currentTime = m.srcT;
});
['ed-title', 'ed-title-ov', 'ed-subs'].forEach((id) => $(id).addEventListener('input', drawOverlay));
window.addEventListener('resize', () => { gcRenderBoxes(); drawOverlay(); });

function _wsPreviewColor(ws) {
  if (!ws) return '';
  if (ws.color) return ws.color;
  if (ws.role === 'hero') return '#FFE500';
  if (ws.role === 'accent') return '#45E0FF';
  if (ws.role === 'danger') return '#FF3B30';
  return '';
}

function getTargetWordKeys() {
  if (window._bulkSelected && window._bulkSelected.size > 0) return [...window._bulkSelected];
  return ED.selectedWordIdx != null ? [String(ED.selectedWordIdx)] : [];
}
window.getTargetWordKeys = getTargetWordKeys;

function _syncWordStyleBar() {
  const lbl = $('ed-ws-label');
  const txtInp = $('ed-ws-text');
  const upChk = $('ed-ws-upper');
  const upBtn = $('ed-ws-upper-btn');
  const brBtn = $('ed-ws-break');
  if (!lbl) return;
  const selCount = window._bulkSelected ? window._bulkSelected.size : 0;
  if (selCount > 0) {
    const firstKey = [...window._bulkSelected][0];
    const wsFirst = (ED.wordStyles || {})[firstKey] || {};
    const allUp = [...window._bulkSelected].every((k) => {
      const s = (ED.wordStyles || {})[k] || {};
      return Boolean(s.uppercase || s.role === 'hero' || s.role === 'danger');
    });
    lbl.textContent = `${selCount} kata dipilih — klik warna / ★ Hero / aksi untuk terapkan sekaligus`;
    if (txtInp) { txtInp.value = ''; txtInp.disabled = true; txtInp.placeholder = 'Edit inline via 2× klik pada 1 kata…'; }
    if ($('ed-ws-color') && _wsPreviewColor(wsFirst)) $('ed-ws-color').value = _wsPreviewColor(wsFirst);
    if (upChk) upChk.checked = allUp;
    if (upBtn) upBtn.classList.toggle('on', allUp);
    if (brBtn) brBtn.classList.remove('on');
    return;
  }
  if (ED.selectedWordIdx == null) {
    lbl.textContent = 'Pilih atau seret kata di bawah:';
    if (txtInp) { txtInp.value = ''; txtInp.disabled = true; txtInp.placeholder = 'Edit ejaan kata aktif…'; }
    if (upChk) upChk.checked = false;
    if (upBtn) upBtn.classList.remove('on');
    if (brBtn) brBtn.classList.remove('on');
    return;
  }
  const key = String(ED.selectedWordIdx);
  const w = (ED.words || []).find((x) => String(x.i) === key);
  const ws = (ED.wordStyles || {})[key] || {};
  const curText = ED.overrides[key] ?? (w && w.orig) ?? '';
  lbl.textContent = `Kata aktif: "${curText || '(dihapus)'}"${ws.role ? ` [${ws.role}]` : ''}`;
  if (txtInp) {
    txtInp.disabled = false;
    txtInp.placeholder = 'Edit ejaan kata aktif…';
    if (document.activeElement !== txtInp) txtInp.value = curText;
  }
  if ($('ed-ws-color') && _wsPreviewColor(ws)) $('ed-ws-color').value = _wsPreviewColor(ws);
  const isUp = Boolean(ws.uppercase || ws.role === 'hero' || ws.role === 'danger');
  if (upChk) upChk.checked = isUp;
  if (upBtn) upBtn.classList.toggle('on', isUp);
  const hasBr = Array.isArray(ED.subPos && ED.subPos.breaks) && ED.subPos.breaks.map(String).includes(key);
  if (brBtn) brBtn.classList.toggle('on', hasBr);
  if (typeof window.syncV5WordTimingBar === 'function') window.syncV5WordTimingBar(w);
}
window._syncWordStyleBar = _syncWordStyleBar;

function _applyWordStyle(patch) {
  const targets = getTargetWordKeys();
  if (!targets.length) return toast('Pilih atau seret kata di transkrip dulu.', true);
  if (typeof window.edRecordWordMutation === 'function') window.edRecordWordMutation();
  ED.wordStyles = ED.wordStyles || {};
  for (const k of targets) {
    if (patch === null) {
      delete ED.wordStyles[k];
      delete ED.overrides[k];
      if (ED.subPos && Array.isArray(ED.subPos.breaks)) {
        ED.subPos.breaks = ED.subPos.breaks.filter((x) => String(x) !== k);
      }
    } else {
      ED.wordStyles[k] = { ...(ED.wordStyles[k] || {}), ...patch };
    }
  }
  patchWordChips(targets);
  _syncWordStyleBar();
  drawOverlay();
  if (targets.length > 1) {
    toast(patch === null ? `${targets.length} kata direset.` : `Gaya diterapkan ke ${targets.length} kata.`);
  }
}
window._applyWordStyleBatch = _applyWordStyle;

function _syncEdEngineUi() {
  const isClassic = (ED.subEngine || 'gloss_v2') === 'classic';
  if ($('ed-classic-box')) $('ed-classic-box').classList.toggle('hidden', !isClassic);
  if ($('ed-sub-theme')) $('ed-sub-theme').classList.toggle('hidden', isClassic);
  if ($('ed-sub-motion')) $('ed-sub-motion').classList.toggle('hidden', (ED.subEngine || 'gloss_v2') !== 'gloss_v2');
}
if ($('ed-sub-engine')) $('ed-sub-engine').onchange = () => { ED.subEngine = $('ed-sub-engine').value; _syncEdEngineUi(); drawOverlay(); };
if ($('ed-sub-theme')) {
  $('ed-sub-theme').onchange = () => {
    ED.subTheme = $('ed-sub-theme').value;
    if (ED.subTheme === 'kacaunk-ori' && $('ed-sub-motion') && ED.subMotion === 'kacaunk_duo_alt') {
      ED.subMotion = 'kacaunk_ori_1line';
      $('ed-sub-motion').value = 'kacaunk_ori_1line';
      toast('Tema Kacaunk Ori + animasi 1-baris diaktifkan.');
    }
    drawOverlay();
  };
}
if ($('ed-sub-motion')) $('ed-sub-motion').onchange = () => { ED.subMotion = $('ed-sub-motion').value; drawOverlay(); };
if ($('ed-vfx-flash')) $('ed-vfx-flash').onchange = () => { ED.vfxFlash = $('ed-vfx-flash').checked; };
if ($('ed-vfx-sfx')) $('ed-vfx-sfx').onchange = () => { ED.vfxSfx = $('ed-vfx-sfx').checked; };
if ($('ed-scene-tr')) $('ed-scene-tr').onchange = () => { ED.sceneTransition = $('ed-scene-tr').value || 'cut'; };
if ($('ed-scene-tr-s')) $('ed-scene-tr-s').oninput = () => { ED.sceneTransitionS = Math.max(0.15, Math.min(0.80, Number($('ed-scene-tr-s').value) || 0.35)); };
document.querySelectorAll('[data-ws-role]').forEach((b) => { b.onclick = () => _applyWordStyle({ role: b.dataset.wsRole, color: undefined }); });
document.querySelectorAll('[data-ws-swatch]').forEach((b) => { b.onclick = () => _applyWordStyle({ role: 'custom', color: b.dataset.wsSwatch }); });
if ($('ed-ws-color')) $('ed-ws-color').oninput = () => _applyWordStyle({ role: 'custom', color: $('ed-ws-color').value });
if ($('ed-ws-upper')) $('ed-ws-upper').onchange = () => _applyWordStyle({ uppercase: $('ed-ws-upper').checked });
if ($('ed-ws-upper-btn')) {
  $('ed-ws-upper-btn').onclick = () => {
    if (!getTargetWordKeys().length) return toast('Pilih atau seret kata di transkrip dulu.', true);
    const next = !$('ed-ws-upper').checked;
    $('ed-ws-upper').checked = next;
    _applyWordStyle({ uppercase: next });
  };
}
if ($('ed-ws-text')) {
  $('ed-ws-text').oninput = () => {
    if (ED.selectedWordIdx == null) return;
    const k = String(ED.selectedWordIdx);
    const w = (ED.words || []).find((x) => String(x.i) === k);
    const v = $('ed-ws-text').value;
    if (w && v === w.orig) delete ED.overrides[k];
    else ED.overrides[k] = v;
    if ($('ed-ws-label')) $('ed-ws-label').textContent = `Kata aktif: "${v || '(dihapus)'}"`;
    patchWordChips([k]);
    drawOverlay();
  };
  $('ed-ws-text').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== 'Tab') return;
    e.preventDefault();
    if (typeof window.edRecordWordMutation === 'function') window.edRecordWordMutation();
    const list = ED.words || [];
    const curPos = list.findIndex((x) => String(x.i) === String(ED.selectedWordIdx));
    const step = e.shiftKey ? -1 : 1;
    if (curPos >= 0 && curPos + step >= 0 && curPos + step < list.length) {
      selectWordByPos(curPos + step, { seek: Boolean($('ed-word-seek-on')?.checked ?? true) });
      $('ed-ws-text').focus();
      $('ed-ws-text').select();
    }
  });
}
if ($('ed-ws-del-one')) {
  $('ed-ws-del-one').onclick = () => {
    const targets = getTargetWordKeys();
    if (!targets.length) return toast('Pilih atau seret kata di transkrip dulu.', true);
    if (typeof window.edRecordWordMutation === 'function') window.edRecordWordMutation();
    const allDel = targets.every((k) => (ED.overrides[k] ?? 'x').trim() === '');
    for (const k of targets) {
      if (allDel) delete ED.overrides[k];
      else ED.overrides[k] = '';
    }
    patchWordChips(targets);
    _syncWordStyleBar();
    drawOverlay();
    if (targets.length > 1) toast(allDel ? `${targets.length} kata dipulihkan.` : `${targets.length} kata dihapus.`);
  };
}
if ($('ed-ws-break')) {
  $('ed-ws-break').onclick = () => {
    if (ED.selectedWordIdx == null) return toast('Klik salah satu kata di transkrip dulu.', true);
    if (typeof window.edRecordWordMutation === 'function') window.edRecordWordMutation();
    const k = String(ED.selectedWordIdx);
    ED.subPos = ED.subPos || {};
    const cur = new Set((ED.subPos.breaks || []).map(String));
    if (cur.has(k)) cur.delete(k);
    else cur.add(k);
    ED.subPos.breaks = [...cur];
    patchWordChips([k]);
    _syncWordStyleBar();
    drawOverlay();
  };
}
if ($('ed-ws-clear')) $('ed-ws-clear').onclick = () => _applyWordStyle(null);

let _thBlobUrl = null;
let _thFaceB64 = null;
async function _runThumbnailStudio(autoFrame, save) {
  if (!ED.clip) return;
  const stEl = $('th-status');
  if (stEl) stEl.textContent = save ? 'menyimpan PNG…' : 'merender thumbnail…';
  try {
    const res = await fetch(`${B.url}/clips/${ED.clip.id}/thumbnail`, {
      method: 'POST',
      headers: { 'X-Klipku-Token': B.token, 'Content-Type': 'application/json' },
      body: JSON.stringify({
        template: ($('th-tpl') && $('th-tpl').value) || 'depth_behind',
        text_style: ($('th-text-style') && $('th-text-style').value) || 'beast_white',
        ratio: ($('th-ratio') && $('th-ratio').value) || '916',
        theme_id: ED.subTheme || 'kacaunk',
        title: ($('th-title') && $('th-title').value) || ED.clip.hook_title || '',
        badge: ($('th-badge') && $('th-badge').value) || '',
        highlight_color: ($('th-color') && $('th-color').value) || '#FFE100',
        timestamp: autoFrame ? null : ($('ed-video') ? $('ed-video').currentTime : null),
        auto_frame: autoFrame,
        face_image_b64: _thFaceB64,
        save,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${res.status}`);
    }
    const savedPath = res.headers.get('X-Klipku-Thumb-Path');
    const blob = await res.blob();
    if (_thBlobUrl) URL.revokeObjectURL(_thBlobUrl);
    _thBlobUrl = URL.createObjectURL(blob);
    const img = $('th-img');
    if (img) { img.src = _thBlobUrl; img.style.display = 'inline-block'; }
    if ($('th-placeholder')) $('th-placeholder').classList.add('hidden');
    if (stEl) stEl.textContent = save && savedPath ? `Tersimpan: ${savedPath.split(/[\\/]/).pop()}` : 'Preview siap';
    if (save) toast('Thumbnail PNG disimpan ke folder hasil klip!');
  } catch (e) {
    if (stEl) stEl.textContent = '';
    toast(e.message, true);
  }
}
if ($('th-auto')) $('th-auto').onclick = () => _runThumbnailStudio(true, false);
if ($('th-preview-btn')) $('th-preview-btn').onclick = () => _runThumbnailStudio(false, false);
if ($('th-save-btn')) $('th-save-btn').onclick = () => _runThumbnailStudio(false, true);

async function _runThumbnailVariants() {
  if (!ED.clip) return;
  const btn = $('th-variants-btn');
  const stEl = $('th-status');
  const grid = $('th-variants-grid');
  if (btn) { btn.disabled = true; btn.textContent = '✨ AI Director sedang merancang 3 konsep…'; }
  if (stEl) stEl.textContent = 'AI Director + Cutout ONNX…';
  try {
    const r = await api(`/clips/${ED.clip.id}/thumbnail-variants`, {
      method: 'POST',
      body: {
        ratio: ($('th-ratio') && $('th-ratio').value) || '916',
        theme_id: ED.subTheme || 'kacaunk',
        use_ai: true,
        face_image_b64: _thFaceB64,
      },
    });
    const list = r.variants || [];
    if (!grid) return;
    grid.innerHTML = '';
    grid.classList.remove('hidden');
    list.forEach((v, idx) => {
      const card = el('button', { type: 'button', class: `th-var-card${idx === 0 ? ' on' : ''}` },
        el('img', { src: v.data_url, alt: v.archetype_name || v.template }),
        el('div', { class: 'th-var-title' }, v.title || ''),
        el('div', { class: 'th-var-meta' },
          el('span', {}, v.archetype_name || v.template),
          el('span', { style: `color:${v.highlight_color || '#FFE100'};font-weight:700` }, v.badge || '●')));
      card.onclick = () => {
        grid.querySelectorAll('.th-var-card').forEach((c) => c.classList.remove('on'));
        card.classList.add('on');
        if ($('th-tpl')) $('th-tpl').value = v.template;
        if ($('th-text-style') && v.text_style) $('th-text-style').value = v.text_style;
        if ($('th-title')) $('th-title').value = v.title || '';
        if ($('th-badge')) $('th-badge').value = v.badge || '';
        if ($('th-color') && v.highlight_color) $('th-color').value = v.highlight_color;
        if ($('th-img')) { $('th-img').src = v.data_url; $('th-img').style.display = 'inline-block'; }
        if ($('th-placeholder')) $('th-placeholder').classList.add('hidden');
        if (stEl) stEl.textContent = `Konsep aktif: ${v.archetype_name || v.template}`;
      };
      grid.append(card);
      if (idx === 0) card.click();
    });
    if (stEl) stEl.textContent = `${list.length} variasi siap — klik kartu untuk memilih`;
  } catch (e) {
    if (stEl) stEl.textContent = '';
    toast(e.message, true);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '✨ AI Director: Buat 3 Variasi Berbeda'; }
  }
}
if ($('th-variants-btn')) $('th-variants-btn').onclick = _runThumbnailVariants;

function _paintChip(btn, w) {
  const key = String(w.i);
  const val = ED.overrides[key] ?? w.orig;
  const ws = (ED.wordStyles || {})[key] || {};
  const sp = (ED.wordSpeakers || {})[key] || w.sp || 'streamer';
  const col = _wsPreviewColor(ws);
  const breaks = (ED.subPos && Array.isArray(ED.subPos.breaks)) ? ED.subPos.breaks : [];
  const isUp = ws.uppercase !== undefined ? Boolean(ws.uppercase) : (ws.role === 'hero' || ws.role === 'danger');
  const shown = val.trim() === '' ? w.orig : (isUp ? val.toUpperCase() : val);
  btn.textContent = ws.role === 'hero' ? `★ ${shown}` : shown;
  btn.style.borderBottom = col ? `3px solid ${col}` : '';
  btn.style.background = col ? `${col}1e` : '';
  btn.classList.toggle('is-hero', ws.role === 'hero');
  btn.classList.toggle('edited', val.trim() !== '' && val !== w.orig);
  btn.classList.toggle('deleted', val.trim() === '');
  btn.classList.toggle('is-active', ED.selectedWordIdx != null && String(ED.selectedWordIdx) === key);
  btn.classList.toggle('bulk-sel', Boolean(window._bulkSelected && window._bulkSelected.has(key)));
  btn.classList.toggle('has-break', breaks.map(String).includes(key));
  const q = (($('ed-word-search')?.value) || '').trim().toLowerCase();
  btn.classList.toggle('search-hit', Boolean(q && shown.toLowerCase().includes(q)));
  const showSp = Boolean(ED.speakerSubMode && ED.speakerSubMode !== 'off');
  btn.classList.toggle('sp-game', showSp && sp === 'game');
  btn.classList.toggle('sp-streamer', showSp && sp !== 'game');
}

function patchWordChips(keys = null) {
  const box = $('ed-words');
  if (!box) return;
  const byKey = new Map((ED.words || []).map((w) => [String(w.i), w]));
  if (Array.isArray(keys)) {
    const kset = new Set(keys.map(String));
    box.querySelectorAll('.wchip').forEach((btn) => {
      if (kset.has(btn.dataset.i)) {
        const w = byKey.get(btn.dataset.i);
        if (w) _paintChip(btn, w);
      }
    });
    return;
  }
  box.querySelectorAll('.wchip').forEach((btn) => {
    const w = byKey.get(btn.dataset.i);
    if (w) _paintChip(btn, w);
  });
}
window.patchWordChips = patchWordChips;

function selectWordByPos(pos, { seek = true } = {}) {
  const list = ED.words || [];
  if (pos < 0 || pos >= list.length) return;
  const prevKey = ED.selectedWordIdx != null ? String(ED.selectedWordIdx) : null;
  const w = list[pos];
  ED.selectedWordIdx = w.i;
  patchWordChips(prevKey ? [prevKey, String(w.i)] : [String(w.i)]);
  _syncWordStyleBar();
  if (seek) {
    if (w.seg != null) ED.curSeg = w.seg;
    $('ed-video').currentTime = w.src_s;
  }
}
window.selectWordByPos = selectWordByPos;

function renderWords() {
  const box = $('ed-words');
  if (!box) return;
  const frag = document.createDocumentFragment();
  const list = ED.words || [];
  list.forEach((w, pos) => {
    if (pos > 0) {
      const prev = list[pos - 1];
      const gap = Number(w.s) - Number(prev.e);
      if (/[.?!…]$/.test(prev.orig || '') || gap > 0.85) {
        frag.append(el('span', { class: 'w-sep', 'aria-hidden': 'true' }, '·'));
      }
    }
    const btn = el('button', {
      type: 'button', class: 'wchip',
      'data-pos': String(pos), 'data-i': String(w.i), 'data-s': String(w.s), 'data-e': String(w.e),
      'aria-label': `Kata ${w.orig}`,
      title: `Asli: ${w.orig} · Klik = pilih · Klik lagi / 2× klik = edit inline · Seret = blok banyak`,
    });
    _paintChip(btn, w);
    frag.append(btn);
  });
  box.replaceChildren(frag);
}
window.renderWords = renderWords;
$('ed-reset').onclick = () => {
  ED.overrides = {}; ED.wordStyles = {}; ED.selectedWordIdx = null;
  if (ED.subPos && ED.subPos.breaks) ED.subPos.breaks = [];
  if (window._bulkSelected) window._bulkSelected.clear();
  renderWords(); _syncWordStyleBar(); drawOverlay();
};
$('ed-tr-btn').onclick = async () => {
  if (!ED.clip) return;
  const lang = $('ed-tr-lang').value;
  const langName = $('ed-tr-lang').selectedOptions[0].textContent;
  const b = $('ed-tr-btn');
  b.disabled = true;
  b.textContent = 'Menerjemahkan…';
  try {
    const body = { target_lang: lang, translate_title: true };
    if (edIsCompiled()) body.segments = ED.segments;
    else { body.start_s = ED.start_s; body.end_s = ED.end_s; }
    const r = await api(`/clips/${ED.clip.id}/translate`, { method: 'POST', body });
    const ov = r.overrides || {};
    for (const [k, v] of Object.entries(ov)) ED.overrides[k] = v;
    if (r.hook_title) $('ed-title').value = r.hook_title;
    renderWords();
    drawOverlay();
    toast(`Subtitle diterjemahkan ke ${langName}. Cek teks lalu klik Simpan & render.`);
  } catch (e) {
    toast(e.message, true);
  }
  b.disabled = false;
  b.textContent = 'Terjemahkan AI';
};

function presetButton(st, on, onPick) {
  const sample = el('span', {}, st.uppercase ? 'KATA ' : 'Kata ', el('span', { style: `color:${st.highlight_color}` }, st.uppercase ? 'AKTIF' : 'aktif'));
  Object.assign(sample.style, { fontFamily: `"${st.font_family}"`, fontSize: '17px', color: st.color });
  if (st.box) Object.assign(sample.style, { background: st.outline_color, padding: '2px 6px' });
  else { sample.style.webkitTextStroke = `3px ${st.outline_color}`; sample.style.paintOrder = 'stroke fill'; }
  return el('button', { class: on ? 'on' : '', role: 'radio', 'aria-checked': String(on), onclick: onPick },
    sample, el('span', { class: 'nm' }, st.name));
}

function renderCreatePresets() {
  const box = $('create-presets');
  box.innerHTML = '';
  for (const st of STYLES.filter((x) => x.id !== '__draft')) {
    box.append(presetButton(st, st.id === createStyleId, () => { createStyleId = st.id; renderCreatePresets(); }));
  }
}

function renderPresets() {
  const box = $('ed-presets');
  box.innerHTML = '';
  for (const st of STYLES.filter((x) => x.id !== '__draft')) {
    const b = presetButton(st, st.id === ED.styleId, () => { ED.styleId = st.id; renderPresets(); fillCustomForm(st); drawOverlay(); });
    if (!st.builtin) {
      b.append(el('span', {
        class: 'del', title: 'Hapus preset', role: 'button',
        onclick: async (ev) => {
          ev.stopPropagation();
          if (!(await window.uiConfirm(`Hapus preset "${st.name}"?`, { title: 'Hapus Preset', okText: 'Hapus', danger: true }))) return;
          try { await api(`/caption-styles/${st.id}`, { method: 'DELETE' }); await loadStyles(); if (ED.styleId === st.id) ED.styleId = STYLES[0].id; renderPresets(); drawOverlay(); } catch (e) { toast(e.message, true); }
        },
      }, '×'));
    }
    box.append(b);
  }
}

function fillCustomForm(st) {
  if (!st) return;
  const f = $('cs-font');
  f.innerHTML = '';
  FONTS.forEach((n) => f.append(el('option', { value: n, selected: n === st.font_family }, n)));
  $('cs-size').value = st.font_size;
  $('cs-color').value = st.color.toLowerCase();
  $('cs-hi').value = st.highlight_color.toLowerCase();
  $('cs-outline').value = st.outline_color.toLowerCase();
  $('cs-opx').value = st.outline_px;
  $('cs-wpl').value = st.words_per_line;
  $('cs-pos').value = Math.round(st.position_y * 100);
  $('cs-upper').checked = !!st.uppercase;
  $('cs-box').checked = !!st.box;
  $('cs-name').value = '';
}

function customFromForm() {
  return {
    font_family: $('cs-font').value, font_size: Number($('cs-size').value),
    color: $('cs-color').value.toUpperCase(), highlight_color: $('cs-hi').value.toUpperCase(),
    outline_color: $('cs-outline').value.toUpperCase(), outline_px: Number($('cs-opx').value),
    words_per_line: Number($('cs-wpl').value), position_y: Number($('cs-pos').value) / 100,
    uppercase: $('cs-upper').checked ? 1 : 0, box: $('cs-box').checked ? 1 : 0, bold: 0,
  };
}
// edit form = preview langsung (sementara, belum disimpan)
['cs-font', 'cs-size', 'cs-color', 'cs-hi', 'cs-outline', 'cs-opx', 'cs-wpl', 'cs-pos', 'cs-upper', 'cs-box'].forEach((id) =>
  $(id).addEventListener('input', () => {
    const tmp = { ...edStyle(), ...customFromForm(), id: '__draft', name: 'draft' };
    ensureFont(tmp.font_family);
    STYLES = STYLES.filter((x) => x.id !== '__draft').concat(tmp);
    ED.prevStyle = ED.styleId === '__draft' ? ED.prevStyle : ED.styleId;
    ED.styleId = '__draft';
    drawOverlay();
  }));
$('cs-save').onclick = async () => {
  const name = $('cs-name').value.trim();
  if (!name) return toast('Isi nama preset dulu.', true);
  try {
    const st = await api('/caption-styles', { method: 'POST', body: { name, ...customFromForm() } });
    await loadStyles();
    ED.styleId = st.id;
    renderPresets();
    drawOverlay();
    toast(`Preset "${name}" disimpan.`);
  } catch (e) { toast(e.message, true); }
};

$('ed-regen').onclick = async () => {
  const b = $('ed-regen');
  b.disabled = true; b.textContent = 'Membuat…';
  try {
    const r = await api(`/clips/${ED.clip.id}/regenerate-title`, { method: 'POST', body: {} });
    const box = $('ed-titles');
    box.innerHTML = '';
    r.titles.forEach((t) => box.append(el('button', { class: 'sm', onclick: () => { $('ed-title').value = t; drawOverlay(); } }, t)));
  } catch (e) { toast(e.message, true); }
  b.disabled = false; b.textContent = 'Buat ulang dengan AI';
};

let frameRevision = 0;

function closeRenderedFrame() {
  frameRevision++;
  const img = $('ed-frame');
  if (img.getAttribute('src')) URL.revokeObjectURL(img.src);
  img.removeAttribute('src');
  $('ed-frame-result').classList.add('hidden');
  $('ed-close-frame').classList.add('hidden');
}
$('ed-close-frame').onclick = closeRenderedFrame;
$('ed-show-safe-area').addEventListener('change', (event) => {
  $('ed-safe-area').classList.toggle('hidden', !event.target.checked);
});
$('view-editor').addEventListener('input', closeRenderedFrame);

$('ed-check-frame').onclick = async () => {
  if (!ED.clip || ED.styleId === '__draft') return toast('Pilih preset caption yang tersimpan.', true);
  closeRenderedFrame();
  const revision = frameRevision;
  const button = $('ed-check-frame');
  const draft = edPayload();
  button.disabled = true;
  try {
    const result = await fetch(B.url + `/clips/${ED.clip.id}/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Klipku-Token': B.token },
      body: JSON.stringify({ ...draft, timestamp: edRel() }),
    });
    if (!result.ok) throw new Error((await result.json()).detail);
    const image = await result.blob();
    if (revision !== frameRevision) return;
    $('ed-frame').src = URL.createObjectURL(image);
    $('ed-frame-msg').textContent = result.headers.get('X-Klipku-Provisional') === 'true'
      ? 'Framing sementara. Analisis wajah belum tersedia untuk potongan ini.'
      : 'Frame FFmpeg dengan caption dan watermark.';
    $('ed-frame-result').classList.remove('hidden');
    $('ed-close-frame').classList.remove('hidden');
  } catch (err) {
    if (revision === frameRevision) toast(err.message, true);
  } finally {
    button.disabled = false;
  }
};

function edPayload() {
  if (gcIsManual()) gcEnsureBoxes();
  return {
    hook_title: $('ed-title').value, title_overlay: $('ed-title-ov').checked, subtitle_on: $('ed-subs').checked,
    caption_style_id: ED.styleId, caption_overrides: ED.overrides,
    word_styles: ED.wordStyles || {}, word_timings: ED.wordTimings || {},
    word_speakers: ED.wordSpeakers || {}, speaker_sub_mode: ED.speakerSubMode || 'off',
    sub_pos: ED.subPos || {},
    outro_on: Boolean(ED.outroOn),
    scene_transition: ED.sceneTransition || 'cut',
    scene_transition_s: Number(ED.sceneTransitionS || 0.35),
    subtitle_engine: ED.subEngine || 'gloss_v2',
    subtitle_theme: ED.subTheme || 'kacaunk', subtitle_motion: ED.subMotion || 'kacaunk_duo_alt',
    vfx_peak_flash: Boolean(ED.vfxFlash), vfx_sfx_hits: Boolean(ED.vfxSfx),
    format: ED.format, face_tracking: $('ed-face').checked, gaming_split: gcSplit(), gaming_crop: ED.gamingCrop,
    hook_clip_on: $('ed-hook-clip').checked, peak_s: ED.peak, format_options: ED.formatOptions,
    start_s: ED.start_s, end_s: ED.end_s,
    ...(edIsCompiled() ? { segments: ED.segments } : {}),
  };
}

async function edSave(render) {
  if (ED.styleId === '__draft') return toast('Simpan preset baru dulu, atau pilih salah satu preset.', true);
  const payload = edPayload();
  try {
    await api(`/clips/${ED.clip.id}`, { method: 'PATCH', body: payload });
    ED.dirty = false;
    if ($('ed-dirty-badge')) $('ed-dirty-badge').classList.add('hidden');
    if (render) {
      await api(`/clips/${ED.clip.id}/render`, { method: 'POST' });
      toast(`Klip #${ED.clip.rank} masuk antrian render.`);
      pollActive();
      openSession(ED.clip.session_id);
    } else if (render === false) toast('Tersimpan.');
    return true;
  } catch (e) { toast(e.message, true); }
}
$('ed-save').onclick = () => edSave(false);
$('ed-render').onclick = () => edSave(true);
$('ed-back').onclick = async () => {
  if (ED.dirty && !(await window.uiConfirm('Ada perubahan yang belum disimpan. Yakin keluar tanpa menyimpan?', { title: 'Perubahan Belum Disimpan', okText: 'Keluar Tanpa Simpan', danger: true }))) return;
  ED.dirty = false;
  openSession(ED.clip.session_id);
};

// ---------- Pengaturan: transkrip offline ----------

let modelTimer = null;
function fillTranscribe(st) {
  $('tr-mode').value = st.transcribe_mode || 'online';
  const sel = $('tr-model');
  sel.innerHTML = '';
  Object.entries(st.whisper).forEach(([k, m]) => {
    const opt = el('option', { value: k, selected: k === st.whisper_model }, m.disabled ? `${m.label} (nonaktif)` : m.label);
    if (m.disabled) {
      opt.disabled = true;
      opt.title = m.disabled_reason || 'Dinonaktifkan pada profil ini';
    }
    sel.append(opt);
  });
  renderModels(st.whisper);
}

function renderModels(ws) {
  const box = $('tr-models');
  box.innerHTML = '';
  let busy = false;
  for (const [k, m] of Object.entries(ws)) {
    let right;
    if (m.disabled) {
      right = el('span', { class: 'hint', title: m.disabled_reason || '' }, 'Nonaktif (Cloud CPU)');
    } else if (m.installed) {
      right = el('span', { class: 'row' }, el('span', { class: 'ok' }, 'terpasang'),
        el('button', { class: 'ghost sm', onclick: async () => {
          if (!(await window.uiConfirm(`Hapus model ${m.label}?`, { title: 'Hapus Model', okText: 'Hapus', danger: true }))) return;
          renderModels(await api(`/models/whisper/${k}`, { method: 'DELETE' }));
        } }, 'Hapus'));
    } else if (m.downloading) {
      busy = true;
      const bar = el('span', { class: 'meter' }, el('span', { style: `width:${m.pct}%` }));
      right = el('span', { class: 'row' }, bar, el('span', { class: 'hint' }, `${m.pct}%`));
    } else {
      right = el('span', { class: 'row' }, m.error ? el('span', { class: 'bad hint' }, m.error) : null,
        el('button', { class: 'ghost sm', onclick: async () => {
          renderModels(await api(`/models/whisper/${k}/download`, { method: 'POST' }));
        } }, 'Unduh'));
    }
    box.append(el('div', { class: 'model' }, el('span', { class: 'nm' }, m.label), right));
  }
  clearTimeout(modelTimer);
  if (busy) modelTimer = setTimeout(async () => renderModels(await api('/models/whisper')), 1500);
}

$('tr-mode').addEventListener('change', async () => {
  const mode = $('tr-mode').value;
  const st = await api('/settings', { method: 'PUT', body: { transcribe_mode: mode } });
  const m = st.settings.whisper[st.settings.whisper_model];
  toast(mode === 'offline' && !m.installed ? 'Mode offline aktif. Unduh modelnya dulu sebelum Run pipeline.' : 'Mode transkrip disimpan.');
  refreshRunNote();
});
$('tr-model').addEventListener('change', async () => {
  await api('/settings', { method: 'PUT', body: { whisper_model: $('tr-model').value } });
  toast('Model offline dipilih.');
  refreshRunNote();
});

// ---------- Pengaturan: watermark ----------

function fillWatermark(st) {
  const w = st.watermark || {};
  $('wm-mode').value = w.mode || 'off';
  $('wm-pos').value = w.position || 'tr';
  $('wm-text').value = w.text || '';
  $('wm-op').value = Math.round((w.opacity ?? 0.85) * 100);
  $('wm-size').value = Math.round((w.size ?? 0.18) * 100);
  const img = $('wm-preview');
  img.classList.toggle('hidden', !st.watermark_image);
  if (st.watermark_image) img.src = media('/settings/watermark-image') + `&v=${Date.now()}`;
  wmUi();
}
function wmUi() {
  const mode = $('wm-mode').value;
  document.querySelectorAll('.wm-text').forEach((e) => e.classList.toggle('hidden', mode !== 'text'));
  document.querySelectorAll('.wm-img').forEach((e) => e.classList.toggle('hidden', mode !== 'image'));
  $('wm-op-val').textContent = `${$('wm-op').value}%`;
  $('wm-size-val').textContent = `${$('wm-size').value}% lebar video`;
}
['wm-mode', 'wm-op', 'wm-size'].forEach((id) => $(id).addEventListener('input', wmUi));
$('wm-pick').onclick = async () => {
  const p = await K.pickImage();
  if (!p) return;
  try {
    if (isWeb) await uploadFile('logo', p);
    else await api('/settings/watermark-image', { method: 'PUT', body: { path: p } });
    const img = $('wm-preview');
    img.src = media('/settings/watermark-image') + `&v=${Date.now()}`;
    img.classList.remove('hidden');
    toast('Logo disimpan.');
  } catch (e) { toast(e.message, true); }
};
$('wm-save').onclick = async () => {
  const mode = $('wm-mode').value;
  if (mode === 'text' && !$('wm-text').value.trim()) return toast('Isi teks watermark dulu.', true);
  if (mode === 'image' && $('wm-preview').classList.contains('hidden')) return toast('Pilih gambar logo dulu.', true);
  try {
    await api('/settings', { method: 'PUT', body: { watermark: {
      mode, text: $('wm-text').value.trim(), position: $('wm-pos').value,
      opacity: Number($('wm-op').value) / 100, size: Number($('wm-size').value) / 100,
    } } });
    toast(mode === 'off' ? 'Watermark dimatikan.' : 'Watermark disimpan.');
  } catch (e) { toast(e.message, true); }
};

// ---------- Pengaturan: Cookies YouTube ----------

function renderCookiesFileStatus(cf) {
  const info = cf || { exists: false, entries: 0, yt_entries: 0 };
  const st = $('ck-file-st');
  const del = $('ck-del');
  if (info.exists) {
    st.textContent = info.yt_entries
      ? `Tersimpan (${info.yt_entries} cookies YouTube/Google)`
      : `Tersimpan (${info.entries} baris · belum ada youtube.com)`;
    st.className = info.yt_entries ? 'ok' : 'warn';
    del.classList.remove('hidden');
  } else {
    st.textContent = 'Belum ada file';
    st.className = 'hint';
    del.classList.add('hidden');
  }
}

function ckUi() {
  const mode = $('ck-mode').value;
  document.querySelectorAll('.ck-file').forEach((e) => e.classList.toggle('hidden', mode !== 'file'));
  document.querySelectorAll('.ck-browser').forEach((e) => e.classList.toggle('hidden', mode !== 'browser'));
}

function fillCookies(st) {
  $('ck-mode').value = st.cookies_mode || 'off';
  $('ck-browser').value = st.cookies_browser || 'firefox';
  renderCookiesFileStatus(st.cookies_file);
  $('ck-test-st').textContent = '';
  $('ck-test-st').className = 'hint';
  ckUi();
}

$('ck-mode').addEventListener('change', async () => {
  ckUi();
  const mode = $('ck-mode').value;
  try {
    await api('/settings', { method: 'PUT', body: { cookies_mode: mode } });
    $('ck-test-st').textContent = '';
    toast(mode === 'off' ? 'Cookies YouTube dimatikan.' : 'Mode Cookies YouTube disimpan.');
  } catch (e) { toast(e.message, true); }
});

$('ck-browser').addEventListener('change', async () => {
  try {
    await api('/settings', { method: 'PUT', body: { cookies_browser: $('ck-browser').value } });
    $('ck-test-st').textContent = '';
    toast(`Browser cookies diatur ke ${$('ck-browser').selectedOptions[0].textContent}.`);
  } catch (e) { toast(e.message, true); }
});

$('ck-pick').onclick = () => {
  $('ck-file-inp').value = '';
  $('ck-file-inp').click();
};

$('ck-file-inp').addEventListener('change', async (ev) => {
  const f = ev.target.files && ev.target.files[0];
  if (!f) return;
  try {
    const content = await f.text();
    const r = await api('/settings/cookies', { method: 'PUT', body: { content } });
    $('ck-mode').value = 'file';
    ckUi();
    renderCookiesFileStatus(r.cookies_file);
    $('ck-test-st').textContent = r.message || 'Tersimpan.';
    $('ck-test-st').className = r.yt_entries > 0 ? 'ok' : 'warn';
    toast(r.yt_entries > 0 ? 'cookies.txt berhasil disimpan.' : (r.message || 'cookies.txt disimpan.'), r.yt_entries === 0);
  } catch (e) {
    toast(e.message, true);
  }
});

$('ck-del').onclick = async () => {
  if (!(await window.uiConfirm('Hapus file cookies.txt yang tersimpan?', { title: 'Hapus Cookies', okText: 'Hapus', danger: true }))) return;
  try {
    const r = await api('/settings/cookies', { method: 'DELETE' });
    $('ck-mode').value = 'off';
    ckUi();
    renderCookiesFileStatus(r.cookies_file);
    $('ck-test-st').textContent = '';
    toast('File cookies.txt dihapus.');
  } catch (e) { toast(e.message, true); }
};

$('ck-test').onclick = async () => {
  const b = $('ck-test');
  const st = $('ck-test-st');
  b.disabled = true;
  st.textContent = 'Mengecek…';
  st.className = 'hint';
  try {
    const r = await api('/settings/test-cookies', { method: 'POST' });
    st.textContent = r.message || (r.ok ? 'OK' : 'Gagal');
    st.className = r.ok ? 'ok' : 'bad';
  } catch (e) {
    st.textContent = e.message;
    st.className = 'bad';
  }
  b.disabled = false;
};

// ---------- Pengaturan: yt-dlp ----------

async function loadYtdlp() {
  $('yt-ver').textContent = 'Mengecek versi…';
  try {
    const r = await api('/engine/ytdlp');
    $('yt-ver').textContent = r.latest
      ? (r.active === r.latest ? `Versi ${r.active} (terbaru)` : `Versi ${r.active}, terbaru ${r.latest}`)
      : `Versi ${r.active} (tidak bisa cek versi terbaru)`;
  } catch { $('yt-ver').textContent = 'Versi tidak diketahui'; }
}
$('yt-update').onclick = async () => {
  const b = $('yt-update');
  b.disabled = true; b.textContent = 'Mengupdate…';
  try {
    const r = await api('/engine/update-ytdlp', { method: 'POST' });
    if (!r.updated) toast(`yt-dlp sudah versi terbaru (${r.latest}).`);
    else if (await window.uiConfirm(`yt-dlp ${r.latest} terpasang. Buka ulang Klipku sekarang supaya dipakai?`, { title: 'Update yt-dlp', okText: 'Buka Ulang Sekarang' })) K.relaunch();
    else toast('Update berlaku setelah Klipku dibuka ulang.');
  } catch (e) { toast(e.message, true); }
  b.disabled = false; b.textContent = 'Update yt-dlp';
  loadYtdlp();
};

// ---------- Pengaturan: auto-update Klipku di dalam aplikasi ----------

const APP_UP = { info: null, dl: null, timer: null };

function fmtSize(bytes) {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function renderAppUpdate() {
  const info = APP_UP.info;
  const dl = APP_UP.dl || { state: 'idle' };
  const st = $('app-ver-status');
  const dlBtn = $('app-download-update');
  const instBtn = $('app-install-update');
  const box = $('app-up-box');
  const txt = $('app-up-text');
  const pct = $('app-up-pct');
  const bar = $('app-up-bar');
  const cancelBtn = $('app-up-cancel');
  const sideBtn = $('side-update');
  const sideLbl = $('side-update-lbl');

  const hasUp = Boolean(info && info.has_update && info.latest);
  const busy = dl.state === 'downloading' || dl.state === 'verifying';
  const isPatch = (dl.mode || (info && info.update_mode)) === 'patch';
  const ready = dl.state === 'ready' && (dl.mode === 'patch' || Boolean(dl.installer_path));

  if (hasUp || busy || ready) {
    sideBtn.classList.remove('hidden');
    if (dl.state === 'downloading') sideLbl.textContent = `Mengunduh ${Math.floor(dl.pct || 0)}%`;
    else if (dl.state === 'verifying') sideLbl.textContent = 'Memverifikasi…';
    else if (ready) sideLbl.textContent = dl.mode === 'patch' ? `Restart v${dl.version || info.latest}` : `Pasang v${dl.version || info.latest}`;
    else sideLbl.textContent = `Update v${info.latest}`;
  } else {
    sideBtn.classList.add('hidden');
  }

  if (info) {
    st.dataset.checked = '1';
    if (hasUp) {
      const sz = info.asset_size ? ` · ${fmtSize(info.asset_size)}` : '';
      const modeTag = info.update_mode === 'patch' ? ' · update cepat tanpa installer' : '';
      st.textContent = `Tersedia v${info.latest} (terpasang v${info.current}${sz}${modeTag})`;
      st.className = 'ok';
    } else if (!info.latest) {
      st.textContent = `Versi ${info.current} · ${info.message || 'Belum ada rilis di GitHub'}`;
      st.className = 'hint';
    } else {
      st.textContent = `Versi ${info.current} (sudah terbaru)`;
      st.className = 'ok';
    }
  }

  dlBtn.classList.toggle('hidden', !hasUp || busy || ready);
  if (hasUp) {
    dlBtn.textContent = info.can_download
      ? (info.update_mode === 'patch' ? 'Update cepat' : 'Update sekarang')
      : 'Buka rilis ↗';
  }
  instBtn.classList.toggle('hidden', !ready);
  if (ready) instBtn.textContent = dl.mode === 'patch' ? 'Restart sekarang' : 'Pasang & restart';
  $('app-check-update').disabled = busy;

  const showBox = busy || ready || dl.state === 'error';
  box.classList.toggle('hidden', !showBox);
  cancelBtn.classList.toggle('hidden', dl.state !== 'downloading');
  if (dl.state === 'downloading') {
    const prog = dl.total ? `${fmtSize(dl.bytes || 0)} / ${fmtSize(dl.total)}` : fmtSize(dl.bytes || 0);
    txt.textContent = `${isPatch ? 'Mengunduh update cepat' : 'Mengunduh Klipku'} v${dl.version} · ${prog}`;
    txt.className = 'hint';
    pct.textContent = `${Math.floor(dl.pct || 0)}%`;
    bar.style.width = `${dl.pct || 0}%`;
  } else if (dl.state === 'verifying') {
    txt.textContent = `Memverifikasi checksum SHA256 v${dl.version}…`;
    txt.className = 'hint';
    pct.textContent = '99%';
    bar.style.width = '99%';
  } else if (ready) {
    txt.textContent = dl.mode === 'patch'
      ? `Update cepat v${dl.version} terpasang (terverifikasi SHA256). Klik Restart sekarang untuk memakai versi baru.`
      : `Klipku v${dl.version} siap dipasang (terverifikasi SHA256).`;
    txt.className = 'ok hint';
    pct.textContent = '100%';
    bar.style.width = '100%';
  } else if (dl.state === 'error') {
    txt.textContent = dl.error || 'Unduhan pembaruan gagal.';
    txt.className = 'bad hint';
    pct.textContent = '';
    bar.style.width = '0%';
  }
}

async function pollAppUpdate() {
  clearTimeout(APP_UP.timer);
  try {
    APP_UP.dl = await api('/engine/app-update/status');
    renderAppUpdate();
    if (APP_UP.dl.state === 'downloading' || APP_UP.dl.state === 'verifying') {
      APP_UP.timer = setTimeout(pollAppUpdate, 400);
    } else if (APP_UP.dl.state === 'ready') {
      toast(APP_UP.dl.mode === 'patch'
        ? `Update cepat v${APP_UP.dl.version} siap! Klik "Restart sekarang" (tanpa installer).`
        : `Klipku v${APP_UP.dl.version} selesai diunduh! Klik "Pasang & restart" untuk memperbarui.`);
    } else if (APP_UP.dl.state === 'error') {
      toast(APP_UP.dl.error || 'Unduh update gagal.', true);
    }
  } catch { /* abaikan error sementara */ }
}

async function checkAppUpdate(silent = false) {
  const b = $('app-check-update');
  const st = $('app-ver-status');
  if (!silent) {
    b.disabled = true;
    b.textContent = 'Mengecek…';
    st.textContent = 'Menghubungi GitHub…';
    st.className = 'hint';
  }
  try {
    const r = await api('/engine/app-update');
    APP_UP.info = r;
    if (r.download) APP_UP.dl = r.download;
    renderAppUpdate();
    if (APP_UP.dl && (APP_UP.dl.state === 'downloading' || APP_UP.dl.state === 'verifying')) pollAppUpdate();
    if (!silent) {
      if (r.has_update && r.latest) toast(`Versi baru Klipku v${r.latest} tersedia!`);
      else if (!r.latest) toast(`Klipku v${r.current}. ${r.message || ''}`);
      else toast(`Klipku sudah versi terbaru (v${r.current}).`);
    }
  } catch (e) {
    if (!silent) {
      st.textContent = `Versi ${APP_VERSION || '?'} · gagal cek update`;
      st.className = 'bad hint';
      toast(e.message, true);
    }
  }
  if (!silent) {
    b.disabled = false;
    b.textContent = 'Cek versi terbaru';
  }
}

$('app-check-update').onclick = () => checkAppUpdate(false);
$('app-download-update').onclick = async () => {
  if (!APP_UP.info) return;
  if (!APP_UP.info.can_download) {
    if (APP_UP.info.url && K) K.openExternal(APP_UP.info.url);
    return;
  }
  try {
    APP_UP.dl = await api('/engine/app-update/download', { method: 'POST' });
    renderAppUpdate();
    pollAppUpdate();
  } catch (e) { toast(e.message, true); }
};
$('app-up-cancel').onclick = async () => {
  try {
    APP_UP.dl = await api('/engine/app-update/cancel', { method: 'POST' });
    clearTimeout(APP_UP.timer);
    renderAppUpdate();
    toast('Unduhan update dibatalkan.');
  } catch (e) { toast(e.message, true); }
};
$('app-install-update').onclick = async () => {
  const dl = APP_UP.dl;
  if (!dl || !K) return;
  if (ACTIVE_ID && !(await window.uiConfirm('Sedang ada proses video berjalan. Tutup Klipku dan pasang update sekarang?', { title: 'Pasang Update', okText: 'Pasang & Tutup', danger: true }))) return;
  try {
    if (dl.mode === 'patch') {
      toast(`Membuka ulang Klipku dengan v${dl.version}…`);
      await K.relaunch();
      return;
    }
    if (!dl.installer_path || !K.installUpdate) return;
    toast('Menutup Klipku dan menjalankan installer pembaruan…');
    await K.installUpdate(dl.installer_path);
  } catch (e) { toast(e.message, true); }
};
$('side-update').onclick = () => {
  show('settings');
  setTimeout(() => {
    const p = $('panel-engine');
    if (p) p.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, 120);
};

// ---------- Layar awal & Dukung Kreator (YouTube + Saweria) ----------

const WL = { gate: false, unlocked: false, timer: null };

function openSupportModal(gateMode = false) {
  WL.gate = gateMode;
  WL.unlocked = !gateMode;
  clearInterval(WL.timer);
  $('wl-yt-handle').textContent = CREATOR.youtubeHandle;
  $('wl-title').textContent = gateMode ? 'Selamat datang di Klipku' : 'Dukung Kreator Klipku';
  $('wl-desc').innerHTML = gateMode
    ? 'Aplikasi ini <b>100% gratis</b> untuk publik. Sebelum mulai bikin klip, yuk dukung pengembangannya dengan subscribe YouTube atau traktir seikhlasnya lewat Saweria.'
    : 'Terima kasih sudah memakai <b>Klipku</b>! Dukunganmu lewat subscribe YouTube atau gift Saweria seikhlasnya bikin app ini terus mendapat update fitur baru.';

  const enter = $('wl-enter');
  const skip = $('wl-skip');
  if (gateMode) {
    enter.disabled = true;
    enter.textContent = 'Klik YouTube atau Saweria dulu';
    skip.classList.remove('hidden');
    skip.disabled = true;
    let sec = 5;
    skip.textContent = `Sudah subscribe? Lanjut dalam ${sec}d…`;
    WL.timer = setInterval(() => {
      sec -= 1;
      if (sec <= 0) {
        clearInterval(WL.timer);
        skip.disabled = false;
        skip.textContent = 'Saya sudah subscribe, lanjut ke aplikasi';
      } else {
        skip.textContent = `Sudah subscribe? Lanjut dalam ${sec}d…`;
      }
    }, 1000);
  } else {
    enter.disabled = false;
    enter.textContent = 'Tutup';
    skip.classList.add('hidden');
  }
  $('welcome-modal').classList.remove('hidden');
}

function markSupported(cardId, pillId) {
  $(cardId).classList.add('done');
  $(pillId).textContent = '✓ Terima kasih!';
  if (WL.gate && !WL.unlocked) {
    WL.unlocked = true;
    clearInterval(WL.timer);
    const enter = $('wl-enter');
    enter.disabled = false;
    enter.textContent = 'Terima kasih! Mulai Pakai Klipku →';
    $('wl-skip').classList.add('hidden');
  }
}

async function finishWelcome() {
  clearInterval(WL.timer);
  $('welcome-modal').classList.add('hidden');
  if (WL.gate) {
    try { localStorage.setItem('klipku_welcome_seen', '1'); } catch { /* abaikan */ }
    try { await api('/settings', { method: 'PUT', body: { welcome_seen: true } }); } catch { /* abaikan */ }
  }
}

$('wl-yt').onclick = () => {
  if (K) K.openExternal(CREATOR.youtubeUrl);
  markSupported('wl-yt', 'wl-yt-pill');
};
$('wl-saweria').onclick = () => {
  if (K) K.openExternal(CREATOR.saweriaUrl);
  markSupported('wl-saweria', 'wl-saweria-pill');
};
$('wl-enter').onclick = finishWelcome;
$('wl-skip').onclick = finishWelcome;
$('open-support').onclick = () => openSupportModal(false);
$('welcome-modal').addEventListener('click', (ev) => {
  if (ev.target === $('welcome-modal') && !WL.gate) finishWelcome();
});
window.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && !$('welcome-modal').classList.contains('hidden') && !WL.gate) finishWelcome();
});

async function checkWelcome() {
  let seen = false;
  try { seen = localStorage.getItem('klipku_welcome_seen') === '1'; } catch { /* abaikan */ }
  try {
    const st = settingsCache || await api('/settings');
    settingsCache = st;
    if (st.settings && st.settings.welcome_seen) seen = true;
  } catch { /* abaikan */ }
  if (!seen) openSupportModal(true);
}

// ---------- start ----------

async function init() {
  if (isWeb) {
    document.querySelectorAll('.desktop-only').forEach((node) => node.classList.add('hidden'));
    $('web-keys-note').classList.remove('hidden');
  }
  try { B = await K.backendInfo(); window.B = B; } catch (e) { toast(e.message, true); return; }
  if (K.onBackendRestarted) {
    K.onBackendRestarted((info) => {
      if (info && info.url && info.token) {
        B = info;
        window.B = B;
        toast('Backend terhubung ulang dengan port & token baru.');
      }
    });
  }
  if (!B) { toast('Mesin app gagal start. Tutup lalu buka lagi Klipku.', true); return; }
  for (let i = 0; i < 60; i++) {
    try {
      const h = await api('/health');
      APP_VERSION = h.app;
      $('ver').textContent = `v${h.app}`;
      await refreshRunNote();
      loadStyles();
      updateMoreSummary();
      pollActive();
      checkWelcome();
      if (!isWeb) setTimeout(() => checkAppUpdate(true), 2500);
      return;
    } catch { await new Promise((r) => setTimeout(r, 500)); }
  }
  toast('Mesin app tidak merespons. Buka Pengaturan > Tes mesin.', true);
}
// ---------- v4: Klip Manual Timestamp, Watermark Upload Cepat, Facecam PiP & Custom Face Thumbnail ----------

function parseTsInput(raw) {
  const s = String(raw || '').trim();
  if (!s) return NaN;
  if (!s.includes(':')) return Number(s.replace(',', '.'));
  const parts = s.split(':').map((p) => Number(p.trim()));
  if (parts.some((n) => !Number.isFinite(n) || n < 0)) return NaN;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return NaN;
}

let createClipMode = 'ai';
if ($('create-clip-mode')) {
  choice('create-clip-mode', (v) => {
    createClipMode = v;
    if ($('create-ai-box')) $('create-ai-box').classList.toggle('hidden', v === 'manual');
    if ($('create-manual-box')) $('create-manual-box').classList.toggle('hidden', v !== 'manual');
    if (v === 'manual' && $('manual-rows') && !$('manual-rows').children.length) addManualRow();
  });
}

function addManualRow(sVal = '', eVal = '', tVal = '') {
  const box = $('manual-rows');
  if (!box) return;
  const row = el('div', { class: 'manual-row' },
    el('input', { class: 'm-start', placeholder: 'Mulai (01:15)', value: sVal, style: 'max-width:120px' }),
    el('span', { class: 'hint' }, '→'),
    el('input', { class: 'm-end', placeholder: 'Akhir (02:05)', value: eVal, style: 'max-width:120px' }),
    el('input', { class: 'm-title grow', placeholder: 'Judul klip (opsional)', value: tVal }),
    el('button', { type: 'button', class: 'ghost xs', onclick: () => { if (box.children.length > 1) row.remove(); } }, '✕'));
  box.append(row);
}
if ($('manual-add-row')) $('manual-add-row').onclick = () => addManualRow();

function collectManualClips() {
  const out = [];
  document.querySelectorAll('#manual-rows .manual-row').forEach((r) => {
    const s = parseTsInput(r.querySelector('.m-start')?.value);
    const e = parseTsInput(r.querySelector('.m-end')?.value);
    const title = (r.querySelector('.m-title')?.value || '').trim();
    if (Number.isFinite(s) && Number.isFinite(e) && e - s >= 1.5) out.push({ start_s: s, end_s: e, title });
  });
  return out;
}

if ($('create-fc-place')) {
  $('create-fc-place').onchange = () => {
    const isPip = $('create-fc-place').value === 'pip';
    if ($('create-split-row')) $('create-split-row').classList.toggle('hidden', isPip);
    if ($('create-pip-row')) $('create-pip-row').classList.toggle('hidden', !isPip);
  };
}

// Tambah Klip Manual dari halaman Sesi
if ($('s-add-manual')) {
  $('s-add-manual').onclick = () => {
    const panel = $('s-manual-panel');
    if (!panel) return;
    const willShow = panel.classList.contains('hidden');
    panel.classList.toggle('hidden');
    if ($('s-redetect-panel')) $('s-redetect-panel').classList.add('hidden');
    if (willShow) {
      try { if (K && typeof K.focusWindow === 'function') K.focusWindow(); } catch {}
      requestAnimationFrame(() => $('sm-start')?.focus());
    }
  };
}
if ($('sm-close')) $('sm-close').onclick = () => { if ($('s-manual-panel')) $('s-manual-panel').classList.add('hidden'); };
if ($('sm-submit')) {
  $('sm-submit').onclick = async () => {
    if (!current) return;
    const s0 = parseTsInput($('sm-start')?.value);
    const e0 = parseTsInput($('sm-end')?.value);
    if (!Number.isFinite(s0) || !Number.isFinite(e0) || e0 - s0 < 1.5) {
      return toast('Isi waktu Mulai & Akhir yang valid (minimal 1.5 detik, mis. 01:15 dan 02:00).', true);
    }
    const b = $('sm-submit');
    b.disabled = true; b.textContent = 'Membuat klip…';
    try {
      await api(`/sessions/${current}/clips/manual`, {
        method: 'POST',
        body: { start_s: s0, end_s: e0, title: ($('sm-title')?.value || '').trim(), render_now: true },
      });
      if ($('sm-start')) $('sm-start').value = '';
      if ($('sm-end')) $('sm-end').value = '';
      if ($('sm-title')) $('sm-title').value = '';
      if ($('s-manual-panel')) $('s-manual-panel').classList.add('hidden');
      toast('Klip manual ditambahkan & masuk antrian render!');
      renderSession();
      pollActive();
    } catch (e) { toast(e.message, true); }
    b.disabled = false; b.textContent = 'Potong & Render Klip';
  };
}

// Input Timestamp Langsung di Editor
if ($('ed-ts-apply')) {
  $('ed-ts-apply').onclick = () => {
    if (!ED.clip) return;
    const s0 = parseTsInput($('ed-ts-start')?.value);
    const e0 = parseTsInput($('ed-ts-end')?.value);
    const lim = edSourceDur();
    if (!Number.isFinite(s0) || !Number.isFinite(e0) || e0 - s0 < 3.0) {
      return toast('Durasi klip minimal 3 detik (format MM:SS, mis. 01:15 – 02:00).', true);
    }
    ED.start_s = Math.max(0, Math.min(lim - 3, s0));
    ED.end_s = Math.max(ED.start_s + 3, Math.min(lim, e0));
    edRefreshWords();
    toast(`Timestamp klip diubah ke ${fmtDur(ED.start_s)} – ${fmtDur(ED.end_s)}`);
  };
}

// Editor Facecam Placement (Split vs Floating PiP)
const PIP_PRESET_XY = { tl: [0.04, 0.04], tc: [0.50, 0.04], tr: [0.96, 0.04], bl: [0.04, 0.84], bc: [0.50, 0.84], br: [0.96, 0.84] };
const edFcPlace = $('ed-fc-place') ? choice('ed-fc-place', (v) => {
  ED.gamingCrop.placement = v === 'pip' ? 'pip' : 'split';
  if (v === 'pip') {
    ED.gamingCrop.pip_pos = ED.gamingCrop.pip_pos || 'tr';
    ED.gamingCrop.pip_size = ED.gamingCrop.pip_size || 0.32;
    ED.gamingCrop.pip_shape = ED.gamingCrop.pip_shape || 'rect';
    if (ED.gamingCrop.pip_border === undefined) ED.gamingCrop.pip_border = '#FFE100';
  }
  edFormatUi();
}) : { set() {} };

document.querySelectorAll('[data-pip-pos]').forEach((btn) => {
  btn.onclick = () => {
    const p = btn.dataset.pipPos;
    const xy = PIP_PRESET_XY[p] || [0.96, 0.04];
    ED.gamingCrop.placement = 'pip';
    ED.gamingCrop.pip_pos = p;
    ED.gamingCrop.pip_x = xy[0];
    ED.gamingCrop.pip_y = xy[1];
    edFormatUi();
  };
});
if ($('ed-pip-x')) $('ed-pip-x').oninput = () => { ED.gamingCrop.pip_pos = 'custom'; ED.gamingCrop.pip_x = Number($('ed-pip-x').value); drawOverlay(); };
if ($('ed-pip-y')) $('ed-pip-y').oninput = () => { ED.gamingCrop.pip_pos = 'custom'; ED.gamingCrop.pip_y = Number($('ed-pip-y').value); drawOverlay(); };
if ($('ed-pip-size')) $('ed-pip-size').oninput = () => { ED.gamingCrop.pip_size = Number($('ed-pip-size').value); drawOverlay(); };
if ($('ed-pip-shape')) $('ed-pip-shape').onchange = () => { ED.gamingCrop.pip_shape = $('ed-pip-shape').value; drawOverlay(); };
document.querySelectorAll('[data-pip-border]').forEach((b) => {
  b.onclick = () => { ED.gamingCrop.pip_border = b.dataset.pipBorder; drawOverlay(); };
});

// Quick Watermark Upload & Live Sync (Create + Editor)
let _wmRev = 0;
function _readFileAsDataUrl(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result);
    fr.onerror = () => rej(new Error('Gagal membaca file gambar'));
    fr.readAsDataURL(file);
  });
}

function syncQuickWatermarkUi(st) {
  const wm = (st && st.watermark) || { mode: 'off', text: '', position: 'tr', opacity: 0.85, size: 0.16 };
  const hasImg = Boolean(st && st.watermark_image);
  const imgUrl = hasImg ? `${media('/settings/watermark-image')}&r=${_wmRev}` : '';
  if ($('cwm-badge')) $('cwm-badge').textContent = wm.mode === 'image' ? '(Logo Aktif)' : wm.mode === 'text' ? `(Teks: ${wm.text || ''})` : '(Mati)';
  for (const pfx of ['cwm', 'ewm']) {
    if ($(`${pfx}-mode`)) $(`${pfx}-mode`).value = wm.mode || 'off';
    if ($(`${pfx}-pos`)) $(`${pfx}-pos`).value = wm.position || 'tr';
    if ($(`${pfx}-text`)) $(`${pfx}-text`).value = wm.text || '';
    if ($(`${pfx}-size`)) $(`${pfx}-size`).value = Math.round((wm.size || 0.16) * 100);
    if ($(`${pfx}-op`)) $(`${pfx}-op`).value = Math.round((wm.opacity || 0.85) * 100);
    const prev = $(`${pfx}-prev`);
    if (prev) {
      prev.classList.toggle('hidden', !hasImg);
      if (hasImg) prev.src = imgUrl;
    }
  }
  drawOverlay();
}

async function _handleWatermarkUpload(fileInput) {
  const file = fileInput.files && fileInput.files[0];
  if (!file) return;
  try {
    const dataUrl = await _readFileAsDataUrl(file);
    const r = await api('/settings/watermark-upload', { method: 'POST', body: { data_url: dataUrl } });
    _wmRev++;
    if (settingsCache && settingsCache.settings) {
      settingsCache.settings.watermark = r.watermark;
      settingsCache.settings.watermark_image = true;
      syncQuickWatermarkUi(settingsCache.settings);
    }
    toast('Logo watermark berhasil diunggah & diaktifkan!');
  } catch (e) { toast(e.message, true); }
  fileInput.value = '';
}

async function _saveQuickWatermark(pfx) {
  const wm = {
    mode: $(`${pfx}-mode`)?.value || 'off',
    position: $(`${pfx}-pos`)?.value || 'tr',
    text: ($(`${pfx}-text`)?.value || '').trim(),
    size: Number($(`${pfx}-size`)?.value || 16) / 100,
    opacity: Number($(`${pfx}-op`)?.value || 85) / 100,
  };
  try {
    const r = await api('/settings', { method: 'PUT', body: { watermark: wm } });
    settingsCache = r;
    syncQuickWatermarkUi(r.settings);
    toast('Watermark tersimpan & siap dipakai saat render.');
  } catch (e) { toast(e.message, true); }
}

for (const pfx of ['cwm', 'ewm']) {
  if ($(`${pfx}-file`)) $(`${pfx}-file`).onchange = () => _handleWatermarkUpload($(`${pfx}-file`));
  if ($(`${pfx}-save`)) $(`${pfx}-save`).onclick = () => _saveQuickWatermark(pfx);
}

// Live Stage Preview untuk Floating PiP & Watermark
function drawPipAndWatermarkPreview(stage) {
  const pipEl = $('ed-ov-pip');
  if (pipEl) {
    const showPip = ED.format === 'gaming916' && ED.gamingCrop.placement === 'pip';
    pipEl.classList.toggle('hidden', !showPip);
    if (showPip) {
      const sw = stage.clientWidth || 260;
      const sh = stage.clientHeight || 460;
      const sf = Math.max(0.16, Math.min(0.55, Number(ED.gamingCrop.pip_size || 0.32)));
      const shape = ED.gamingCrop.pip_shape || 'rect';
      const pw = sw * sf;
      const ph = shape === 'rect' ? pw * 9 / 16 : pw;
      const pos = ED.gamingCrop.pip_pos || 'tr';
      const xy = pos === 'custom' ? [Number(ED.gamingCrop.pip_x ?? 0.92), Number(ED.gamingCrop.pip_y ?? 0.06)] : (PIP_PRESET_XY[pos] || [0.96, 0.04]);
      const ox = Math.max(0, Math.min(sw - pw, (sw - pw) * xy[0]));
      const oy = Math.max(0, Math.min(sh - ph, (sh - ph) * xy[1]));
      const bcol = ED.gamingCrop.pip_border || '#FFE100';
      Object.assign(pipEl.style, {
        left: `${ox}px`, top: `${oy}px`, width: `${pw}px`, height: `${ph}px`,
        borderRadius: shape === 'circle' ? '50%' : '10px',
        borderColor: bcol, borderStyle: ED.gamingCrop.pip_border ? 'solid' : 'dashed',
      });
    }
  }
  const st = settingsCache && settingsCache.settings;
  const wm = (st && st.watermark) || { mode: 'off' };
  const slots = Array.isArray(wm.slots) && wm.slots.length ? wm.slots : [
    { id: 1, enabled: true, x: wm.x ?? 0.94, y: wm.y ?? 0.04, size: wm.size ?? 0.18, opacity: wm.opacity ?? 0.85, has_image: Boolean(st && st.watermark_image) },
  ];
  const sw = stage.clientWidth || 260;
  const sh = stage.clientHeight || 460;
  const slotEls = [1, 2, 3].map((id) => ({ id, node: $(id === 1 ? 'ed-ov-wm' : `ed-ov-wm-${id}`) }));
  for (const { id, node } of slotEls) {
    if (!node) continue;
    const sl = slots.find((x) => Number(x.id) === id);
    const isTextSlot1 = id === 1 && wm.mode === 'text' && (wm.text || '').trim();
    const isImgSlot = wm.mode === 'image' && sl && sl.enabled !== false && sl.has_image;
    const showThis = Boolean(isTextSlot1 || isImgSlot);
    node.classList.toggle('hidden', !showThis);
    if (!showThis) continue;
    const pos = id === 1 ? (wm.position || 'custom') : 'custom';
    const wFrac = Math.max(0.05, Math.min(1.50, Number((sl && sl.size) ?? wm.size ?? 0.18)));
    const boxW = isImgSlot ? sw * wFrac : 110;
    const fx = pos === 'custom' ? Number((sl && sl.x) ?? wm.x ?? 0.94) : (pos.includes('l') ? 0.04 : 0.96);
    const fy = pos === 'custom' ? Number((sl && sl.y) ?? wm.y ?? 0.04) : (pos.includes('t') ? 0.04 : 0.92);
    const leftPx = wFrac > 1.0 ? ((sw - boxW) / 2 + sw * (fx - 0.5)) : Math.max(0, Math.min(sw - boxW, (sw - boxW) * fx));
    const topPx = wFrac > 1.0 ? ((sh - Math.min(sh, boxW)) / 2 + sh * (fy - 0.5)) : Math.max(0, Math.min(sh - 36, (sh - 36) * fy));
    Object.assign(node.style, {
      left: `${leftPx}px`, top: `${topPx}px`, right: 'auto', bottom: 'auto',
      width: isImgSlot ? `${Math.round(wFrac * 100)}%` : 'auto',
      opacity: String((sl && sl.opacity) ?? wm.opacity ?? 0.85),
    });
    node.replaceChildren();
    if (isImgSlot) node.append(el('img', { src: `${media(`/settings/watermark-image?slot=${id}`)}&r=${_wmRev}`, alt: `Watermark #${id}` }));
    else node.append(el('span', { style: `font-size:${Math.max(10, Math.round(sh * 0.032))}px` }, wm.text));
    node.append(el('i', { class: 'ov-resize-h', 'data-resize': `wm-${id}`, title: `Tarik untuk ubah ukuran Watermark #${id}` }));
  }
}

// Custom Face Upload di Thumbnail Studio v3
if ($('th-face-file')) {
  $('th-face-file').onchange = async () => {
    const f = $('th-face-file').files && $('th-face-file').files[0];
    if (!f) return;
    try {
      _thFaceB64 = await _readFileAsDataUrl(f);
      if ($('th-face-clear')) $('th-face-clear').classList.remove('hidden');
      toast('Foto wajah siap di-cutout & ditempel ke thumbnail!');
    } catch (e) { toast(e.message, true); }
    $('th-face-file').value = '';
  };
}
if ($('th-face-clear')) {
  $('th-face-clear').onclick = () => {
    _thFaceB64 = null;
    $('th-face-clear').classList.add('hidden');
    toast('Foto wajah custom dihapus (kembali pakai frame video).');
  };
}

init();
