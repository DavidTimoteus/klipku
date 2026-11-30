/* Klipku Pro v5 Studio Module:
 * - Direct-manipulation Drag & Resize di Stage (Watermark, Subtitle, Floating PiP)
 * - Per-Word Timing Editor + Global Sync Offset
 * - Platform Frame Preview Mockups (TikTok / IG Reels / YT Shorts)
 * - Manual Hook Timestamp Input
 * - Thumbnail Scene Strip Picker (8 frame)
 * - Outro Video & Smooth Transition Studio
 * - Multi-Layer Backup Downloader Status & 1-Click Install
 * - Unsaved Changes Guard (dirty state)
 */
(function () {
  function markDirty() {
    if (!window.ED || !ED.clip) return;
    ED.dirty = true;
    const b = $('ed-dirty-badge');
    if (b) b.classList.remove('hidden');
  }

  // Tandai dirty saat user mengubah input/select apa pun di Editor
  const edView = $('view-editor');
  if (edView) {
    edView.addEventListener('change', (e) => {
      if (e.target && e.target.id !== 'ed-platform-preview' && e.target.id !== 'ed-seek') markDirty();
    });
  }

  // ---------- 1. Direct-Manipulation Drag & Resize di #ed-stage ----------
  function attachStageInteraction() {
    const stage = $('ed-stage');
    if (!stage) return;
    let activeDrag = null;

    stage.addEventListener('pointerdown', (e) => {
      const resizeHandle = e.target.closest('.ov-resize-h');
      const targetOv = resizeHandle
        ? resizeHandle.closest('.draggable-ov')
        : e.target.closest('#ed-ov-wm, #ed-ov-cap, #ed-ov-pip');
      if (!targetOv || targetOv.classList.contains('hidden')) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = stage.getBoundingClientRect();
      const kind = targetOv.id === 'ed-ov-wm' ? 'wm' : targetOv.id === 'ed-ov-pip' ? 'pip' : 'sub';
      const mode = resizeHandle ? 'resize' : 'move';
      const stWm = (settingsCache && settingsCache.settings && settingsCache.settings.watermark) || {};
      activeDrag = {
        kind, mode, el: targetOv, rect,
        startX: e.clientX, startY: e.clientY,
        origWmSize: Number(stWm.size || 0.18),
        origPipSize: Number((ED.gamingCrop && ED.gamingCrop.pip_size) || 0.32),
      };
      targetOv.classList.add('dragging');
      stage.setPointerCapture(e.pointerId);
    });

    stage.addEventListener('pointermove', (e) => {
      if (!activeDrag) return;
      const { kind, mode, rect } = activeDrag;
      const fx = Math.max(0.02, Math.min(0.98, (e.clientX - rect.left) / Math.max(1, rect.width)));
      const fy = Math.max(0.02, Math.min(0.96, (e.clientY - rect.top) / Math.max(1, rect.height)));

      if (kind === 'sub') {
        ED.subPos = { ...(ED.subPos || {}), x: Number(fx.toFixed(3)), y: Number(fy.toFixed(3)) };
        syncSubPosSliders();
        markDirty();
        drawOverlay();
        return;
      }
      if (kind === 'pip') {
        ED.gamingCrop.placement = 'pip';
        if (mode === 'resize') {
          const dx = (e.clientX - activeDrag.startX) / Math.max(1, rect.width);
          ED.gamingCrop.pip_size = Number(Math.max(0.16, Math.min(0.55, activeDrag.origPipSize + dx)).toFixed(3));
          if ($('ed-pip-size')) $('ed-pip-size').value = ED.gamingCrop.pip_size;
        } else {
          ED.gamingCrop.pip_pos = 'custom';
          ED.gamingCrop.pip_x = Number(fx.toFixed(3));
          ED.gamingCrop.pip_y = Number(fy.toFixed(3));
          if ($('ed-pip-x')) $('ed-pip-x').value = ED.gamingCrop.pip_x;
          if ($('ed-pip-y')) $('ed-pip-y').value = ED.gamingCrop.pip_y;
        }
        markDirty();
        drawOverlay();
        return;
      }
      if (kind === 'wm' && settingsCache && settingsCache.settings) {
        const wm = settingsCache.settings.watermark || { mode: 'image' };
        if (mode === 'resize') {
          const dx = (e.clientX - activeDrag.startX) / Math.max(1, rect.width);
          wm.size = Number(Math.max(0.06, Math.min(0.55, activeDrag.origWmSize + dx)).toFixed(3));
          if ($('ewm-size')) $('ewm-size').value = Math.round(wm.size * 100);
          if ($('cwm-size')) $('cwm-size').value = Math.round(wm.size * 100);
        } else {
          wm.position = 'custom';
          wm.x = Number(fx.toFixed(3));
          wm.y = Number(fy.toFixed(3));
          if ($('ewm-pos')) $('ewm-pos').value = 'custom';
        }
        settingsCache.settings.watermark = wm;
        drawOverlay();
      }
    });

    stage.addEventListener('pointerup', async (e) => {
      if (!activeDrag) return;
      const done = activeDrag;
      activeDrag = null;
      done.el.classList.remove('dragging');
      try { stage.releasePointerCapture(e.pointerId); } catch {}
      if (done.kind === 'wm' && settingsCache && settingsCache.settings) {
        try {
          const wm = settingsCache.settings.watermark;
          await api('/settings', { method: 'PUT', body: { watermark: wm } });
          toast('Posisi & ukuran watermark disimpan.');
        } catch (err) { toast(err.message, true); }
      }
    });
  }
  attachStageInteraction();

  // ---------- 2. Subtitle Manual Position & Scale Sliders ----------
  function syncSubPosSliders() {
    const sp = ED.subPos || {};
    if ($('ed-sub-x')) $('ed-sub-x').value = Math.round((sp.x != null ? sp.x : 0.5) * 100);
    if ($('ed-sub-y')) $('ed-sub-y').value = Math.round((sp.y != null ? sp.y : 0.70) * 100);
    const sc = Math.round((sp.scale != null ? sp.scale : 1.0) * 100);
    if ($('ed-sub-scale')) $('ed-sub-scale').value = sc;
    if ($('ed-sub-scale-val')) $('ed-sub-scale-val').textContent = `${sc}%`;
  }
  if ($('ed-sub-x')) $('ed-sub-x').oninput = () => { ED.subPos = { ...(ED.subPos || {}), x: Number($('ed-sub-x').value) / 100 }; markDirty(); drawOverlay(); };
  if ($('ed-sub-y')) $('ed-sub-y').oninput = () => { ED.subPos = { ...(ED.subPos || {}), y: Number($('ed-sub-y').value) / 100 }; markDirty(); drawOverlay(); };
  if ($('ed-sub-scale')) {
    $('ed-sub-scale').oninput = () => {
      const v = Number($('ed-sub-scale').value);
      ED.subPos = { ...(ED.subPos || {}), scale: v / 100 };
      if ($('ed-sub-scale-val')) $('ed-sub-scale-val').textContent = `${v}%`;
      markDirty();
      drawOverlay();
    };
  }
  if ($('ed-sub-pos-reset')) {
    $('ed-sub-pos-reset').onclick = () => {
      ED.subPos = {};
      syncSubPosSliders();
      markDirty();
      drawOverlay();
      toast('Posisi subtitle dikembalikan ke tengah default.');
    };
  }

  // ---------- 3. Word-Level Timing Editor + Global Sync Shift ----------
  window.syncV5WordTimingBar = function (w) {
    if (!$('ed-wt-s') || !$('ed-wt-e')) return;
    if (!w) { $('ed-wt-s').value = ''; $('ed-wt-e').value = ''; return; }
    $('ed-wt-s').value = Number(w.s).toFixed(2);
    $('ed-wt-e').value = Number(w.e).toFixed(2);
  };

  function applySelectedWordTiming(ns, ne) {
    if (ED.selectedWordIdx == null) return toast('Klik salah satu kata di transkrip dulu.', true);
    const w = (ED.words || []).find((x) => String(x.i) === String(ED.selectedWordIdx));
    if (!w) return;
    const s = Math.max(0, Number(ns.toFixed(3)));
    const e = Math.max(s + 0.05, Number(ne.toFixed(3)));
    w.s = s; w.e = e;
    ED.wordTimings = ED.wordTimings || {};
    ED.wordTimings[String(w.i)] = { s, e };
    window.syncV5WordTimingBar(w);
    renderWords();
    markDirty();
    drawOverlay();
  }

  if ($('ed-wt-s')) {
    $('ed-wt-s').onchange = () => {
      const ns = Number($('ed-wt-s').value), ne = Number($('ed-wt-e').value);
      if (Number.isFinite(ns) && Number.isFinite(ne)) applySelectedWordTiming(ns, Math.max(ns + 0.05, ne));
    };
  }
  if ($('ed-wt-e')) {
    $('ed-wt-e').onchange = () => {
      const ns = Number($('ed-wt-s').value), ne = Number($('ed-wt-e').value);
      if (Number.isFinite(ns) && Number.isFinite(ne)) applySelectedWordTiming(ns, Math.max(ns + 0.05, ne));
    };
  }
  document.querySelectorAll('[data-wt-nudge]').forEach((btn) => {
    btn.onclick = () => {
      if (ED.selectedWordIdx == null) return toast('Pilih kata dulu.', true);
      const w = (ED.words || []).find((x) => String(x.i) === String(ED.selectedWordIdx));
      if (!w) return;
      const d = Number(btn.dataset.wtNudge);
      applySelectedWordTiming(Math.max(0, w.s + d), Math.max(0.05, w.e + d));
    };
  });
  if ($('ed-wt-now')) {
    $('ed-wt-now').onclick = () => {
      if (ED.selectedWordIdx == null) return toast('Pilih kata dulu.', true);
      const w = (ED.words || []).find((x) => String(x.i) === String(ED.selectedWordIdx));
      if (!w) return;
      const durW = Math.max(0.15, w.e - w.s);
      const nowT = edRel();
      applySelectedWordTiming(nowT, nowT + durW);
    };
  }
  function shiftAllWords(delta) {
    if (!ED.words || !ED.words.length) return;
    ED.wordTimings = ED.wordTimings || {};
    ED.words.forEach((w) => {
      w.s = Math.max(0, Number((w.s + delta).toFixed(3)));
      w.e = Math.max(w.s + 0.05, Number((w.e + delta).toFixed(3)));
      ED.wordTimings[String(w.i)] = { s: w.s, e: w.e };
    });
    const sel = (ED.words || []).find((x) => String(x.i) === String(ED.selectedWordIdx));
    if (sel) window.syncV5WordTimingBar(sel);
    renderWords();
    markDirty();
    drawOverlay();
    toast(`Semua kata digeser ${delta > 0 ? '+' : ''}${Math.round(delta * 1000)}ms.`);
  }
  if ($('ed-wt-shift-m')) $('ed-wt-shift-m').onclick = () => shiftAllWords(-0.10);
  if ($('ed-wt-shift-p')) $('ed-wt-shift-p').onclick = () => shiftAllWords(0.10);

  // ---------- 4. Preview Platform Mockup (TikTok / IG Reels / YT Shorts) ----------
  function _platRailItem(icon, label) {
    return label ? el('div', {}, icon, el('small', {}, label)) : el('div', {}, icon);
  }
  function renderPlatformMockup(mode) {
    const box = $('ed-safe-area');
    if (!box) return;
    box.classList.toggle('hidden', !mode || mode === 'off');
    box.replaceChildren();
    if (!mode || mode === 'off') return;
    if (mode === 'tiktok') {
      box.append(
        el('div', { class: 'plat-top' }, el('span', {}, 'Following'), el('span', { style: 'text-decoration:underline' }, 'For You')),
        el('div', { class: 'plat-rail' },
          _platRailItem('👤', '+'), _platRailItem('♥', '24.8K'), _platRailItem('💬', '412'),
          _platRailItem('🔖', '1.9K'), _platRailItem('↗', 'Share'), _platRailItem('💿')),
        el('div', { class: 'plat-bot' },
          el('b', {}, '@channelkamu'),
          el('span', {}, 'Safe-area caption TikTok (hindari meletakkan subtitle di sini)'),
          el('span', {}, '♪ Original Sound')),
      );
    } else if (mode === 'reels') {
      box.append(
        el('div', { class: 'plat-top', style: 'justify-content:space-between;padding:0 10px' }, el('span', {}, 'Reels'), el('span', {}, '📷')),
        el('div', { class: 'plat-rail' },
          _platRailItem('♥', '18K'), _platRailItem('💬', '305'), _platRailItem('✈', 'Send'), _platRailItem('⋮')),
        el('div', { class: 'plat-bot' },
          el('b', {}, '@channelkamu · Ikuti'),
          el('span', {}, 'Safe-area deskripsi Instagram Reels & audio bar')),
      );
    } else if (mode === 'shorts') {
      box.append(
        el('div', { class: 'plat-top', style: 'justify-content:flex-end;padding:0 10px' }, el('span', {}, '🔍 ⋮')),
        el('div', { class: 'plat-rail' },
          _platRailItem('👍', '32K'), _platRailItem('👎', 'Dislike'), _platRailItem('💬', '510'),
          _platRailItem('↗', 'Share'), _platRailItem('🔄', 'Remix')),
        el('div', { class: 'plat-bot' },
          el('div', {}, el('b', {}, '@channelkamu'), el('span', { class: 'plat-sub-btn' }, 'Subscribe')),
          el('span', {}, 'Safe-area judul YouTube Shorts & bar navigasi bawah')),
      );
    }
  }
  if ($('ed-platform-preview')) {
    $('ed-platform-preview').onchange = () => renderPlatformMockup($('ed-platform-preview').value);
  }

  // ---------- 5. Hook Moment Input Manual ----------
  if ($('ed-peak-apply')) {
    $('ed-peak-apply').onclick = () => {
      const sec = parseTsInput($('ed-peak-ts')?.value);
      if (!Number.isFinite(sec)) return toast('Format waktu hook tidak valid (gunakan MM:SS, mis. 01:24).', true);
      ED.peak = Math.max(0, Math.min(edSourceDur(), sec));
      if ($('ed-peak')) $('ed-peak').value = ED.peak;
      markDirty();
      refreshLayout();
      edRefreshWords();
      toast(`Momen hook disetel ke ${fmtDur(ED.peak)}`);
    };
  }
  if ($('ed-peak-now')) {
    $('ed-peak-now').onclick = () => {
      const v = $('ed-video');
      if (!v) return;
      ED.peak = Number(v.currentTime.toFixed(2));
      if ($('ed-peak')) $('ed-peak').value = ED.peak;
      if ($('ed-peak-ts')) $('ed-peak-ts').value = fmtDur(ED.peak);
      markDirty();
      refreshLayout();
      edRefreshWords();
      toast(`Momen hook diambil dari posisi video (${fmtDur(ED.peak)})`);
    };
  }

  // ---------- 6. Thumbnail Scene Strip Picker ----------
  let _selectedSceneTs = null;
  if ($('th-scene-load')) {
    $('th-scene-load').onclick = async () => {
      if (!ED.clip) return;
      const btn = $('th-scene-load');
      const strip = $('th-scene-strip');
      btn.disabled = true; btn.textContent = 'Memuat 8 scene…';
      try {
        const r = await api(`/clips/${ED.clip.id}/scene-strip?count=8`);
        strip.replaceChildren();
        strip.classList.remove('hidden');
        (r.scenes || []).forEach((sc) => {
          const b = el('button', { type: 'button', class: 'scene-item' },
            el('img', { src: sc.data_url, alt: fmtDur(sc.ts) }),
            el('span', {}, fmtDur(sc.ts)));
          b.onclick = () => {
            strip.querySelectorAll('.scene-item').forEach((x) => x.classList.remove('on'));
            b.classList.add('on');
            _selectedSceneTs = sc.ts;
            if ($('ed-video')) $('ed-video').currentTime = sc.ts;
            _runThumbnailStudio(false, false);
          };
          strip.append(b);
        });
      } catch (e) { toast(e.message, true); }
      btn.disabled = false; btn.textContent = '🎞 Pilih Scene dari Video (8 Frame)';
    };
  }

  // ---------- 7. Outro Video & Smooth Transition Panel ----------
  function syncOutroUi(st) {
    const o = (st && st.outro) || {};
    const om = (st && st.outro_media) || {};
    if ($('outro-mode')) $('outro-mode').value = o.mode || 'auto_card';
    if ($('outro-tr')) $('outro-tr').value = o.transition || 'fade';
    if ($('outro-title')) $('outro-title').value = o.title || 'FOLLOW & SUBSCRIBE!';
    if ($('outro-sub')) $('outro-sub').value = o.subtitle || '';
    if ($('outro-dur')) $('outro-dur').value = o.duration_s || 2.5;
    if ($('outro-tdur')) $('outro-tdur').value = o.transition_s || 0.6;
    if ($('outro-media-st')) $('outro-media-st').textContent = om.has_media ? `File aktif: ${om.media_name}` : 'Belum ada file upload (pakai Auto-Card)';
    if ($('outro-del')) $('outro-del').classList.toggle('hidden', !om.has_media);
  }
  if ($('ed-outro-on')) $('ed-outro-on').onchange = () => { ED.outroOn = $('ed-outro-on').checked; markDirty(); };
  if ($('outro-file')) {
    $('outro-file').onchange = async () => {
      const f = $('outro-file').files && $('outro-file').files[0];
      if (!f) return;
      try {
        toast('Mengunggah file outro…');
        const dataUrl = await _readFileAsDataUrl(f);
        const r = await api('/settings/outro-upload', { method: 'POST', body: { filename: f.name, data_url: dataUrl } });
        if (settingsCache && settingsCache.settings) {
          settingsCache.settings.outro = r.outro;
          settingsCache.settings.outro_media = r.outro_media;
          syncOutroUi(settingsCache.settings);
        }
        ED.outroOn = true;
        if ($('ed-outro-on')) $('ed-outro-on').checked = true;
        toast('File outro berhasil diunggah & diaktifkan!');
      } catch (e) { toast(e.message, true); }
      $('outro-file').value = '';
    };
  }
  if ($('outro-del')) {
    $('outro-del').onclick = async () => {
      try {
        const r = await api('/settings/outro-media', { method: 'DELETE' });
        if (settingsCache && settingsCache.settings) {
          settingsCache.settings.outro_media = r.outro_media;
          syncOutroUi(settingsCache.settings);
        }
        toast('File outro dihapus.');
      } catch (e) { toast(e.message, true); }
    };
  }
  if ($('outro-save')) {
    $('outro-save').onclick = async () => {
      const outro = {
        enabled: Boolean($('ed-outro-on')?.checked),
        mode: $('outro-mode')?.value || 'auto_card',
        transition: $('outro-tr')?.value || 'fade',
        title: ($('outro-title')?.value || 'FOLLOW & SUBSCRIBE!').trim(),
        subtitle: ($('outro-sub')?.value || '').trim(),
        duration_s: Number($('outro-dur')?.value || 2.5),
        transition_s: Number($('outro-tdur')?.value || 0.6),
        bg_color: '#0B0F19',
        accent_color: '#FFE100',
      };
      try {
        const r = await api('/settings', { method: 'PUT', body: { outro } });
        settingsCache = r;
        ED.outroOn = outro.enabled;
        syncOutroUi(r.settings);
        toast('Pengaturan Outro & transisi tersimpan!');
      } catch (e) { toast(e.message, true); }
    };
  }

  // ---------- 8. Mesin Downloader Cadangan (Pengaturan) ----------
  function syncDownloaderUi(st) {
    const dl = st && st.downloader;
    const elSt = $('dl-backup-st');
    if (!elSt || !dl) return;
    elSt.textContent = dl.backup_installed
      ? `Cadangan siap: yt-dlp.exe v${dl.backup_version} · Rotasi client aktif (${dl.client_rotation.length} profil)`
      : `Rotasi client aktif (${dl.client_rotation.length} profil) · Binary cadangan belum terpasang`;
    elSt.className = dl.backup_installed ? 'ok' : 'hint';
  }
  if ($('dl-backup-install')) {
    $('dl-backup-install').onclick = async () => {
      const b = $('dl-backup-install');
      b.disabled = true; b.textContent = 'Mengunduh yt-dlp.exe…';
      try {
        const r = await api('/settings/downloader/install-backup', { method: 'POST' });
        if (settingsCache && settingsCache.settings) settingsCache.settings.downloader = r;
        syncDownloaderUi({ downloader: r });
        toast(`Mesin cadangan yt-dlp.exe v${r.backup_version} berhasil dipasang!`);
      } catch (e) { toast(e.message, true); }
      b.disabled = false; b.textContent = 'Pasang / Update Cadangan';
    };
  }

  window.syncV5Settings = function (st) {
    syncOutroUi(st);
    syncDownloaderUi(st);
    syncPrivacyAndModelsUi(st);
  };

  window.syncV5OnOpen = function () {
    syncSubPosSliders();
    if ($('ed-outro-on')) $('ed-outro-on').checked = Boolean(ED.outroOn);
    if ($('ed-peak-ts') && ED.peak != null) $('ed-peak-ts').value = fmtDur(ED.peak);
    if ($('th-scene-strip')) { $('th-scene-strip').replaceChildren(); $('th-scene-strip').classList.add('hidden'); }
    if (settingsCache && settingsCache.settings) syncOutroUi(settingsCache.settings);
    _resetUndoHistory();
    _checkDraftRecovery();
  };

  // ---------- 9. Keyboard Arrow Nudging (A11y: 1% / Shift 5%) ----------
  function attachKeyboardNudge() {
    ['ed-ov-cap', 'ed-ov-pip', 'ed-ov-wm'].forEach((id) => {
      const node = $(id);
      if (!node) return;
      node.addEventListener('keydown', async (e) => {
        const dirs = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
        const d = dirs[e.key];
        if (!d) return;
        e.preventDefault();
        const step = e.shiftKey ? 0.05 : 0.01;
        _pushUndoSnapshot();
        if (id === 'ed-ov-cap') {
          const sp = ED.subPos || {};
          const nx = Math.max(0.05, Math.min(0.95, Number(((sp.x ?? 0.5) + d[0] * step).toFixed(3))));
          const ny = Math.max(0.08, Math.min(0.94, Number(((sp.y ?? 0.70) + d[1] * step).toFixed(3))));
          ED.subPos = { ...sp, x: nx, y: ny };
          syncSubPosSliders();
          markDirty();
          drawOverlay();
        } else if (id === 'ed-ov-pip' && ED.gamingCrop) {
          ED.gamingCrop.placement = 'pip';
          ED.gamingCrop.pip_pos = 'custom';
          ED.gamingCrop.pip_x = Math.max(0.02, Math.min(0.98, Number(((ED.gamingCrop.pip_x ?? 0.8) + d[0] * step).toFixed(3))));
          ED.gamingCrop.pip_y = Math.max(0.02, Math.min(0.96, Number(((ED.gamingCrop.pip_y ?? 0.14) + d[1] * step).toFixed(3))));
          if ($('ed-pip-x')) $('ed-pip-x').value = ED.gamingCrop.pip_x;
          if ($('ed-pip-y')) $('ed-pip-y').value = ED.gamingCrop.pip_y;
          markDirty();
          drawOverlay();
        } else if (id === 'ed-ov-wm' && settingsCache && settingsCache.settings) {
          const wm = settingsCache.settings.watermark || { mode: 'image' };
          wm.position = 'custom';
          wm.x = Math.max(0.02, Math.min(0.98, Number(((wm.x ?? 0.94) + d[0] * step).toFixed(3))));
          wm.y = Math.max(0.02, Math.min(0.96, Number(((wm.y ?? 0.04) + d[1] * step).toFixed(3))));
          settingsCache.settings.watermark = wm;
          drawOverlay();
          try { await api('/settings', { method: 'PUT', body: { watermark: wm } }); } catch {}
        }
      });
    });
  }
  attachKeyboardNudge();

  // ---------- 10. Undo / Redo Stack (Ctrl+Z / Ctrl+Y) & Draft Crash Recovery ----------
  const _undoStack = [];
  const _redoStack = [];
  function _captureEdState() {
    if (!window.ED || !ED.clip) return null;
    return JSON.stringify({
      subPos: ED.subPos || {},
      wordTimings: ED.wordTimings || {},
      gamingCrop: ED.gamingCrop || {},
      outroOn: Boolean(ED.outroOn),
      peak: ED.peak,
    });
  }
  function _applyEdState(raw) {
    if (!raw || !window.ED) return;
    try {
      const s = JSON.parse(raw);
      ED.subPos = s.subPos || {};
      ED.wordTimings = s.wordTimings || {};
      ED.gamingCrop = s.gamingCrop || {};
      ED.outroOn = Boolean(s.outroOn);
      if (s.peak != null) ED.peak = s.peak;
      syncSubPosSliders();
      if ($('ed-outro-on')) $('ed-outro-on').checked = ED.outroOn;
      if ($('ed-peak-ts') && ED.peak != null) $('ed-peak-ts').value = fmtDur(ED.peak);
      markDirty();
      drawOverlay();
    } catch {}
  }
  function _draftKey() {
    return window.ED && ED.clip ? `klipku_draft_${ED.clip.id}` : null;
  }
  function _saveDraftLocal() {
    const k = _draftKey();
    const raw = _captureEdState();
    if (!k || !raw) return;
    try { localStorage.setItem(k, raw); } catch {}
  }
  function _clearDraftLocal() {
    const k = _draftKey();
    if (k) { try { localStorage.removeItem(k); } catch {} }
  }
  function _checkDraftRecovery() {
    const k = _draftKey();
    if (!k) return;
    try {
      const saved = localStorage.getItem(k);
      const cur = _captureEdState();
      if (saved && cur && saved !== cur) {
        if (confirm('Ditemukan draf editan yang belum tersimpan dari sesi sebelumnya. Pulihkan draf ini?')) {
          _applyEdState(saved);
          toast('Draf editan berhasil dipulihkan.');
        } else {
          _clearDraftLocal();
        }
      }
    } catch {}
  }
  function _pushUndoSnapshot() {
    const snap = _captureEdState();
    if (!snap) return;
    if (_undoStack.length && _undoStack[_undoStack.length - 1] === snap) return;
    _undoStack.push(snap);
    if (_undoStack.length > 40) _undoStack.shift();
    _redoStack.length = 0;
    _saveDraftLocal();
  }
  function _resetUndoHistory() {
    _undoStack.length = 0;
    _redoStack.length = 0;
    const snap = _captureEdState();
    if (snap) _undoStack.push(snap);
  }
  function doUndo() {
    if (_undoStack.length < 2) return toast('Tidak ada langkah untuk di-undo.', true);
    const cur = _undoStack.pop();
    _redoStack.push(cur);
    _applyEdState(_undoStack[_undoStack.length - 1]);
    toast('Undo diterapkan.');
  }
  function doRedo() {
    if (!_redoStack.length) return toast('Tidak ada langkah untuk di-redo.', true);
    const next = _redoStack.pop();
    _undoStack.push(next);
    _applyEdState(next);
    toast('Redo diterapkan.');
  }
  if ($('ed-undo')) $('ed-undo').onclick = doUndo;
  if ($('ed-redo')) $('ed-redo').onclick = doRedo;
  if ($('ed-save')) $('ed-save').addEventListener('click', _clearDraftLocal);
  if ($('ed-render')) $('ed-render').addEventListener('click', _clearDraftLocal);
  if (edView) {
    edView.addEventListener('change', () => _pushUndoSnapshot());
  }
  document.addEventListener('keydown', (e) => {
    const v = $('view-editor');
    if (!v || !v.classList.contains('on')) return;
    const tag = (e.target && e.target.tagName) || '';
    if (tag === 'INPUT' || tag === 'TEXTAREA') return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); doUndo(); }
    if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) { e.preventDefault(); doRedo(); }
  });

  // ---------- 11. Mode AI Lokal Saja + Model Portabel & Resource Telemetry ----------
  function syncPrivacyAndModelsUi(st) {
    if (!st) return;
    if ($('st-local-only')) $('st-local-only').checked = Boolean(st.local_only);
    const rt = st.last_ai_route;
    if ($('ai-route-st')) {
      $('ai-route-st').textContent = rt && rt.provider
        ? `Rute terakhir: ${rt.label || rt.provider} (${rt.model}) · ${rt.local ? 'Lokal' : 'Cloud'}${rt.fallback_used ? ' · Fallback' : ''}`
        : 'Rute terakhir: belum ada pemanggilan AI pada sesi ini';
    }
    const m = st.models;
    const res = st.resources;
    if ($('models-res-st') && m) {
      const sil = m.silueta_onnx || {};
      const gpuUse = res && res.gpu_compute ? res.gpu_compute.in_use : 0;
      $('models-res-st').textContent = `Cutout ONNX: ${sil.state || 'not_installed'} · Offline LLM: ${(m.offline_llm && m.offline_llm.state) || 'not_installed'} · GPU lease aktif: ${gpuUse}/1`;
      if ($('dl-silueta-btn')) {
        $('dl-silueta-btn').disabled = sil.state === 'downloading' || sil.state === 'verifying';
        $('dl-silueta-btn').textContent = sil.state === 'ready' ? 'Cutout ONNX Siap ✓' : (sil.state === 'downloading' ? `Mengunduh ${sil.pct || 0}%…` : 'Pasang Cutout ONNX');
      }
    }
  }
  if ($('st-local-only')) {
    $('st-local-only').onchange = async () => {
      try {
        const r = await api('/settings', { method: 'PUT', body: { local_only: $('st-local-only').checked } });
        settingsCache = r;
        syncPrivacyAndModelsUi(r.settings);
        toast($('st-local-only').checked ? 'Mode AI Lokal Saja aktif (zero cloud fallback).' : 'Mode AI Lokal Saja dimatikan.');
      } catch (e) { toast(e.message, true); }
    };
  }
  if ($('dl-silueta-btn')) {
    $('dl-silueta-btn').onclick = async () => {
      const b = $('dl-silueta-btn');
      b.disabled = true; b.textContent = 'Mengunduh silueta.onnx…';
      try {
        await api('/models/silueta/install', { method: 'POST' });
        toast('Unduhan silueta.onnx dimulai di latar belakang.');
      } catch (e) { toast(e.message, true); b.disabled = false; b.textContent = 'Pasang Cutout ONNX'; }
    };
  }
})();
