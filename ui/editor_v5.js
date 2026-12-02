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
        : e.target.closest('#ed-ov-wm, #ed-ov-wm-2, #ed-ov-wm-3, #ed-ov-cap, #ed-ov-pip');
      if (!targetOv || targetOv.classList.contains('hidden')) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = stage.getBoundingClientRect();
      const wmSlot = Number(targetOv.dataset.wmSlot || 0);
      const kind = wmSlot ? 'wm' : targetOv.id === 'ed-ov-pip' ? 'pip' : 'sub';
      const mode = resizeHandle ? 'resize' : 'move';
      const stWm = (settingsCache && settingsCache.settings && settingsCache.settings.watermark) || {};
      const slotObj = (stWm.slots || []).find((s) => Number(s.id) === wmSlot) || stWm;
      activeDrag = {
        kind, mode, wmSlot: wmSlot || 1, el: targetOv, rect,
        startX: e.clientX, startY: e.clientY,
        origWmSize: Number(slotObj.size || stWm.size || 0.18),
        origPipSize: Number((ED.gamingCrop && ED.gamingCrop.pip_size) || 0.32),
      };
      targetOv.classList.add('dragging');
      stage.setPointerCapture(e.pointerId);
    });

    stage.addEventListener('pointermove', (e) => {
      if (!activeDrag) return;
      const { kind, mode, rect, wmSlot } = activeDrag;
      const fx = Math.max(0.0, Math.min(1.0, (e.clientX - rect.left) / Math.max(1, rect.width)));
      const fy = Math.max(0.0, Math.min(1.0, (e.clientY - rect.top) / Math.max(1, rect.height)));

      if (kind === 'sub') {
        ED.subPos = { ...(ED.subPos || {}), x: Number(Math.max(0.05, Math.min(0.95, fx)).toFixed(3)), y: Number(Math.max(0.08, Math.min(0.94, fy)).toFixed(3)) };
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
        const slots = Array.isArray(wm.slots) && wm.slots.length ? wm.slots : [{ id: 1, enabled: true, x: wm.x ?? 0.94, y: wm.y ?? 0.04, size: wm.size ?? 0.18, opacity: wm.opacity ?? 0.85 }];
        let sl = slots.find((s) => Number(s.id) === wmSlot);
        if (!sl) { sl = { id: wmSlot, enabled: true, x: 0.5, y: 0.5, size: 0.18, opacity: 0.85 }; slots.push(sl); }
        if (mode === 'resize') {
          const dx = (e.clientX - activeDrag.startX) / Math.max(1, rect.width);
          sl.size = Number(Math.max(0.05, Math.min(1.50, activeDrag.origWmSize + dx)).toFixed(3));
          if (wmSlot === 1) wm.size = sl.size;
          if (wmSlot === _activeWmSlot) {
            const pct = Math.round(sl.size * 100);
            if ($('ewm-size')) $('ewm-size').value = pct;
            if ($('ewm-size-num')) $('ewm-size-num').value = pct;
          }
          if (wmSlot === 1 && $('cwm-size')) $('cwm-size').value = Math.round(sl.size * 100);
        } else {
          if (wmSlot === 1) { wm.position = 'custom'; wm.x = Number(fx.toFixed(3)); wm.y = Number(fy.toFixed(3)); }
          sl.x = Number(fx.toFixed(3));
          sl.y = Number(fy.toFixed(3));
          if ($('ewm-pos') && wmSlot === 1) $('ewm-pos').value = 'custom';
        }
        wm.slots = slots;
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

  // ---------- 2. Subtitle Manual Position, Scale, & 1/2-Line Layout Controls ----------
  function _defaultAutoSubY() {
    if (typeof ED !== 'undefined' && ED.format === 'gaming916' && ED.gamingCrop && ED.gamingCrop.placement !== 'pip') {
      const split = typeof gcSplit === 'function' ? gcSplit() : 0.40;
      return ED.gamingCrop.swap ? Math.max(0.12, 1 - split - 0.08) : Math.min(0.88, split + 0.08);
    }
    return 0.70;
  }
  function syncSubPosSliders() {
    const sp = ED.subPos || {};
    if ($('ed-sub-x')) $('ed-sub-x').value = Math.round((sp.x != null ? sp.x : 0.5) * 100);
    if ($('ed-sub-y')) $('ed-sub-y').value = Math.round((sp.y != null ? sp.y : _defaultAutoSubY()) * 100);
    const sc = Math.round((sp.scale != null ? sp.scale : 1.0) * 100);
    if ($('ed-sub-scale')) $('ed-sub-scale').value = sc;
    if ($('ed-sub-scale-val')) $('ed-sub-scale-val').textContent = `${sc}%`;
    const lines = Number(sp.lines || 1);
    const wpl = Number(sp.words_per_line || 0);
    const lgPct = Math.round((sp.line_gap != null ? sp.line_gap : 1.0) * 100);
    const wgPct = Math.round((sp.word_gap != null ? sp.word_gap : 1.0) * 100);
    if ($('ed-sub-lines')) $('ed-sub-lines').value = String(lines);
    if ($('ed-sub-wpl')) $('ed-sub-wpl').value = String(wpl);
    if ($('ed-sub-align')) $('ed-sub-align').value = sp.align || 'center';
    if ($('ed-sub-linegap')) $('ed-sub-linegap').value = String(lgPct);
    if ($('ed-sub-linegap-val')) $('ed-sub-linegap-val').textContent = `${lgPct}%`;
    if ($('ed-sub-wordgap')) $('ed-sub-wordgap').value = String(wgPct);
    if ($('ed-sub-wordgap-val')) $('ed-sub-wordgap-val').textContent = `${wgPct}%`;
    const curPreset = `${lines}x${wpl}`;
    document.querySelectorAll('#ed-sub-layout-presets [data-sub-preset]').forEach((b) => {
      b.classList.toggle('on', b.dataset.subPreset === curPreset);
    });
  }
  function _setSubPos(patch) {
    ED.subPos = { ...(ED.subPos || {}), ...patch };
    syncSubPosSliders();
    markDirty();
    drawOverlay();
  }
  if ($('ed-sub-x')) $('ed-sub-x').oninput = () => _setSubPos({ x: Number($('ed-sub-x').value) / 100 });
  if ($('ed-sub-y')) $('ed-sub-y').oninput = () => _setSubPos({ y: Number($('ed-sub-y').value) / 100 });
  if ($('ed-sub-scale')) $('ed-sub-scale').oninput = () => _setSubPos({ scale: Number($('ed-sub-scale').value) / 100 });
  if ($('ed-sub-lines')) $('ed-sub-lines').onchange = () => _setSubPos({ lines: Number($('ed-sub-lines').value) || 1 });
  if ($('ed-sub-wpl')) $('ed-sub-wpl').onchange = () => _setSubPos({ words_per_line: Number($('ed-sub-wpl').value) || 0 });
  if ($('ed-sub-align')) $('ed-sub-align').onchange = () => _setSubPos({ align: $('ed-sub-align').value || 'center' });
  if ($('ed-sub-linegap')) $('ed-sub-linegap').oninput = () => _setSubPos({ line_gap: Number($('ed-sub-linegap').value) / 100 });
  if ($('ed-sub-wordgap')) $('ed-sub-wordgap').oninput = () => _setSubPos({ word_gap: Number($('ed-sub-wordgap').value) / 100 });
  document.querySelectorAll('#ed-sub-layout-presets [data-sub-preset]').forEach((btn) => {
    btn.onclick = () => {
      const [ln, wp] = btn.dataset.subPreset.split('x').map(Number);
      _setSubPos({ lines: ln || 1, words_per_line: wp || 0 });
      toast(`Susunan subtitle: ${btn.textContent} (langsung terlihat di preview).`);
    };
  });
  if ($('ed-sub-pos-reset')) {
    $('ed-sub-pos-reset').onclick = () => {
      ED.subPos = {};
      syncSubPosSliders();
      if (typeof window.patchWordChips === 'function') window.patchWordChips();
      markDirty();
      drawOverlay();
      toast('Susunan & posisi subtitle dikembalikan ke default.');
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
    if (typeof window.patchWordChips === 'function') window.patchWordChips([String(w.i)]);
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
    if (typeof window.patchWordChips === 'function') window.patchWordChips();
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

  // ---------- 7. Outro Video & Smooth Transition Panel + Live Preview ----------
  let _outroRev = 1;
  function _getBackendRef() {
    return window.B || (typeof B !== 'undefined' ? B : null);
  }
  function _syncOutroModeFields(mode) {
    const isMedia = mode === 'media';
    if ($('outro-card-fields')) $('outro-card-fields').classList.toggle('hidden', isMedia);
    if ($('outro-dur-wrap')) $('outro-dur-wrap').classList.toggle('hidden', isMedia);
  }
  function refreshOutroPreview(st) {
    const vid = $('outro-prev-vid');
    const img = $('outro-prev-img');
    const emp = $('outro-prev-empty');
    if (!vid || !img || !emp || !_getBackendRef()) return;
    const o = (st && st.outro) || {};
    const om = (st && st.outro_media) || {};
    const mode = ($('outro-mode') && $('outro-mode').value) || o.mode || (om.has_media ? 'media' : 'auto_card');
    _syncOutroModeFields(mode);
    if (mode === 'media' && om.has_media) {
      emp.classList.add('hidden');
      const url = `${media('/settings/outro-media/file')}&r=${_outroRev}`;
      if (om.media_kind === 'video') {
        img.classList.add('hidden');
        vid.classList.remove('hidden');
        vid.onerror = () => {
          vid.classList.add('hidden');
          emp.classList.remove('hidden');
          emp.textContent = `Preview video "${om.media_name}" belum didukung browser, namun file tetap valid saat render.`;
        };
        if (vid.dataset.src !== url) {
          vid.src = url;
          vid.dataset.src = url;
          try { vid.load(); } catch {}
        }
      } else {
        vid.classList.add('hidden');
        try { vid.pause(); } catch {}
        img.classList.remove('hidden');
        img.onerror = () => {
          img.classList.add('hidden');
          emp.classList.remove('hidden');
          emp.textContent = 'Gagal memuat gambar outro.';
        };
        img.src = url;
      }
      return;
    }
    if (mode === 'auto_card') {
      vid.classList.add('hidden');
      try { vid.pause(); } catch {}
      emp.classList.add('hidden');
      img.classList.remove('hidden');
      const t = encodeURIComponent(($('outro-title') && $('outro-title').value) || o.title || 'FOLLOW & SUBSCRIBE!');
      const sub = encodeURIComponent(($('outro-sub') && $('outro-sub').value) || o.subtitle || '');
      img.src = `${media(`/settings/outro-card/preview?title=${t}&subtitle=${sub}`)}&r=${_outroRev}`;
      return;
    }
    vid.classList.add('hidden');
    img.classList.add('hidden');
    emp.classList.remove('hidden');
    emp.textContent = 'Klik 📁 Pilih File Outro untuk upload video/gambar, atau klik Preview Auto-Card.';
  }
  if ($('outro-preview-box')) {
    $('outro-preview-box').addEventListener('click', (ev) => {
      if (ev.target && ev.target.tagName === 'VIDEO') return;
      const emp = $('outro-prev-empty');
      if (emp && !emp.classList.contains('hidden') && $('outro-file')) $('outro-file').click();
    });
  }
  document.querySelectorAll('[data-tab="ed-tab-brand"]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (settingsCache && settingsCache.settings) {
        _outroRev += 1;
        syncOutroUi(settingsCache.settings);
        syncWmSlotUi();
      }
    });
  });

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
    refreshOutroPreview(st);
  }
  if ($('outro-mode')) $('outro-mode').onchange = () => { _outroRev += 1; refreshOutroPreview(settingsCache && settingsCache.settings); };
  if ($('outro-card-prev-btn')) {
    $('outro-card-prev-btn').onclick = () => {
      if ($('outro-mode')) $('outro-mode').value = 'auto_card';
      _outroRev += 1;
      refreshOutroPreview(settingsCache && settingsCache.settings);
    };
  }
  if ($('ed-outro-on')) $('ed-outro-on').onchange = () => { ED.outroOn = $('ed-outro-on').checked; markDirty(); };
  if ($('outro-file')) {
    $('outro-file').onchange = async () => {
      const f = $('outro-file').files && $('outro-file').files[0];
      if (!f) return;
      try {
        toast('Mengunggah & memvalidasi file outro…');
        const dataUrl = await _readFileAsDataUrl(f);
        const r = await api('/settings/outro-upload', { method: 'POST', body: { filename: f.name, data_url: dataUrl } });
        _outroRev += 1;
        if (settingsCache && settingsCache.settings) {
          settingsCache.settings.outro = r.outro;
          settingsCache.settings.outro_media = r.outro_media;
          syncOutroUi(settingsCache.settings);
        }
        ED.outroOn = true;
        if ($('ed-outro-on')) $('ed-outro-on').checked = true;
        toast('File outro berhasil diunggah & siap di-preview!');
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
    syncWmSlotUi();
    syncSetupReadiness(st);
  };

  window.syncV5OnOpen = function () {
    syncSubPosSliders();
    if ($('ed-outro-on')) $('ed-outro-on').checked = Boolean(ED.outroOn);
    if ($('ed-peak-ts') && ED.peak != null) $('ed-peak-ts').value = fmtDur(ED.peak);
    if ($('ed-speaker-mode')) $('ed-speaker-mode').value = ED.speakerSubMode || 'off';
    if ($('th-scene-strip')) { $('th-scene-strip').replaceChildren(); $('th-scene-strip').classList.add('hidden'); }
    _clearBulkSelection();
    if (settingsCache && settingsCache.settings) {
      syncOutroUi(settingsCache.settings);
      syncWmSlotUi();
    }
    _resetUndoHistory();
    _checkDraftRecovery();
  };

  // ---------- 12. Paket B: Panel "Cari Momen Lain (AI)" di Galeri Sesi ----------
  if ($('s-redetect-btn')) {
    $('s-redetect-btn').onclick = () => {
      const panel = $('s-redetect-panel');
      if (!panel) return;
      const willShow = panel.classList.contains('hidden');
      panel.classList.toggle('hidden');
      if ($('s-manual-panel')) $('s-manual-panel').classList.add('hidden');
      if (willShow) {
        try { if (typeof K !== 'undefined' && K && typeof K.focusWindow === 'function') K.focusWindow(); } catch {}
        requestAnimationFrame(() => {
          const inp = $('rd-prompt');
          if (inp) { inp.disabled = false; inp.readOnly = false; inp.focus(); inp.select(); }
        });
      }
    };
  }
  if ($('rd-prompt')) {
    $('rd-prompt').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        $('rd-submit')?.click();
      }
    });
  }
  if ($('rd-prompt-clear')) {
    $('rd-prompt-clear').onclick = () => {
      const inp = $('rd-prompt');
      if (inp) { inp.value = ''; inp.focus(); }
    };
  }
  document.querySelectorAll('#rd-prompt-chips [data-rdchip]').forEach((btn) => {
    btn.onclick = () => {
      const inp = $('rd-prompt');
      if (inp) { inp.value = btn.dataset.rdchip || ''; inp.focus(); }
      toast('Contoh prompt AI diisikan — silakan ubah sesuai keinginan!');
    };
  });
  if ($('rd-close')) $('rd-close').onclick = () => $('s-redetect-panel')?.classList.add('hidden');
  if ($('rd-compile')) {
    $('rd-compile').onchange = () => {
      if ($('rd-count')) $('rd-count').disabled = $('rd-compile').checked;
    };
  }
  if ($('rd-submit')) {
    $('rd-submit').onclick = async () => {
      if (!current) return;
      const btn = $('rd-submit');
      btn.disabled = true; btn.textContent = 'Memulai analisis AI…';
      try {
        const rdStyle = $('rd-clip-style')?.value || ($('rd-compile')?.checked ? 'compile' : 'single');
        const isComp = rdStyle === 'compile' || Boolean($('rd-compile')?.checked);
        const body = {
          prompt: ($('rd-prompt')?.value || '').trim(),
          clip_count: isComp ? 1 : Math.max(1, Math.min(10, Number($('rd-count')?.value || 3))),
          clip_duration: $('rd-duration')?.value || '30-60',
          format: $('rd-format')?.value || null,
          compile_mode: isComp,
          clip_style: rdStyle,
          scene_transition: $('rd-scene-tr')?.value || 'cut',
          scene_transition_s: 0.35,
          exclude_existing: Boolean($('rd-exclude')?.checked),
          exclude_other_sessions: Boolean($('rd-exclude-other')?.checked),
          subtitle_lang: $('rd-sub-lang')?.value || '',
          speaker_sub_mode: $('rd-speaker-mode')?.value || '',
          render_now: Boolean($('rd-render-now')?.checked),
        };
        await api(`/sessions/${current}/redetect`, { method: 'POST', body });
        $('s-redetect-panel')?.classList.add('hidden');
        toast('AI sedang mencari momen baru (tanpa download & transkrip ulang)…');
        pollActive();
        renderSession();
      } catch (e) { toast(e.message, true); }
      btn.disabled = false; btn.textContent = 'Mulai Cari Momen Baru';
    };
  }

  // ---------- 13. Paket C: Pemisah Subtitle Streamer vs Karakter Game ----------
  if ($('ed-speaker-mode')) {
    $('ed-speaker-mode').onchange = () => {
      _pushUndoSnapshot();
      ED.speakerSubMode = $('ed-speaker-mode').value || 'off';
      markDirty();
      renderWords();
      drawOverlay();
    };
  }
  if ($('ed-sp-detect')) {
    $('ed-sp-detect').onclick = async () => {
      if (!ED.clip) return;
      const btn = $('ed-sp-detect');
      btn.disabled = true; btn.textContent = 'Mendeteksi suara…';
      try {
        const r = await api(`/clips/${ED.clip.id}/classify-speakers`, { method: 'POST', body: { use_llm: true } });
        _pushUndoSnapshot();
        ED.wordSpeakers = r.word_speakers || {};
        ED.speakerSubMode = r.speaker_sub_mode || 'dual_style';
        if ($('ed-speaker-mode')) $('ed-speaker-mode').value = ED.speakerSubMode;
        const sm = r.summary || {};
        if ($('ed-sp-status')) {
          $('ed-sp-status').textContent = `Terdeteksi: 🎤 ${sm.streamer_words || 0} kata Streamer · 🎮 ${sm.game_words || 0} kata Game (${sm.method || 'hybrid'})`;
        }
        renderWords();
        drawOverlay();
        toast(`Pemisahan suara selesai: ${sm.streamer_words || 0} Streamer vs ${sm.game_words || 0} Game.`);
      } catch (e) { toast(e.message, true); }
      btn.disabled = false; btn.textContent = '⚡ Deteksi Streamer vs Game';
    };
  }

  // ---------- 14. Paket D1: Studio Word Editor v2 (Natural Lasso, Inline Edit, Tab-Next & Batch Styling) ----------
  let _bulkMode = false;
  let _lastAnchorPos = -1;
  let _dragBulk = null;
  let _dragPending = null;
  let _activeInlineInput = null;
  window._bulkSelected = new Set();
  window.edRecordWordMutation = () => { markDirty(); _pushUndoSnapshot(); };

  function _wordSeekEnabled() {
    return $('ed-word-seek-on') ? Boolean($('ed-word-seek-on').checked) : true;
  }

  function _syncBulkCounter() {
    const cnt = $('ed-bulk-count');
    if (cnt) {
      cnt.textContent = `${window._bulkSelected.size} dipilih`;
      cnt.classList.toggle('has-sel', window._bulkSelected.size > 0);
    }
    if ($('ed-bulk-toggle')) $('ed-bulk-toggle').classList.toggle('on', _bulkMode);
    if (typeof window._syncWordStyleBar === 'function') window._syncWordStyleBar();
  }
  function _clearBulkSelection() {
    const oldKeys = [...window._bulkSelected];
    window._bulkSelected.clear();
    _syncBulkCounter();
    if (oldKeys.length && typeof window.patchWordChips === 'function') window.patchWordChips(oldKeys);
  }
  function _applyDragRange(targetPos) {
    if (!_dragBulk) return;
    const list = ED.words || [];
    const a = Math.min(_dragBulk.anchor, targetPos);
    const b = Math.max(_dragBulk.anchor, targetPos);
    const changed = new Set();
    for (const k of window._bulkSelected) {
      if (!_dragBulk.base.has(k)) { window._bulkSelected.delete(k); changed.add(k); }
    }
    for (const k of _dragBulk.base) {
      if (!window._bulkSelected.has(k)) { window._bulkSelected.add(k); changed.add(k); }
    }
    for (let p = a; p <= b; p++) {
      if (!list[p]) continue;
      const k = String(list[p].i);
      if (_dragBulk.action === 'add') { window._bulkSelected.add(k); changed.add(k); }
      else { window._bulkSelected.delete(k); changed.add(k); }
    }
    _syncBulkCounter();
    if (changed.size && typeof window.patchWordChips === 'function') window.patchWordChips([...changed]);
  }

  function _closeInlineEdit({ commit = true, nextStep = 0 } = {}) {
    if (!_activeInlineInput) return;
    const { inp, chip, pos, w, origVal } = _activeInlineInput;
    _activeInlineInput = null;
    const key = String(w.i);
    if (commit) {
      const nv = inp.value;
      if (nv !== origVal) {
        _pushUndoSnapshot();
        if (nv === w.orig) delete ED.overrides[key];
        else ED.overrides[key] = nv;
        markDirty();
      }
    }
    if (inp.parentNode) inp.replaceWith(chip);
    if (typeof window.patchWordChips === 'function') window.patchWordChips([key]);
    if (typeof window._syncWordStyleBar === 'function') window._syncWordStyleBar();
    drawOverlay();
    const list = ED.words || [];
    if (nextStep !== 0) {
      const npos = pos + nextStep;
      if (npos >= 0 && npos < list.length) {
        openInlineWordEdit(npos);
        return;
      }
    }
    requestAnimationFrame(() => { try { $('ed-words')?.focus({ preventScroll: true }); } catch {} });
  }

  function openInlineWordEdit(pos) {
    const box = $('ed-words');
    const list = ED.words || [];
    if (!box || pos < 0 || pos >= list.length) return;
    if (_activeInlineInput) {
      if (_activeInlineInput.pos === pos) { _activeInlineInput.inp.focus(); return; }
      _closeInlineEdit({ commit: true });
    }
    if (typeof window.selectWordByPos === 'function') window.selectWordByPos(pos, { seek: false });
    const chip = box.querySelector(`.wchip[data-pos="${pos}"]`);
    const w = list[pos];
    if (!chip || !w) return;
    const key = String(w.i);
    const curVal = ED.overrides[key] ?? w.orig;
    const inp = el('input', {
      type: 'text',
      class: 'wchip-inline-input',
      value: curVal,
      maxlength: '60',
      'aria-label': `Edit kata ${curVal}`,
    });
    inp.style.width = `${Math.max(70, Math.min(220, curVal.length * 10 + 28))}px`;
    chip.replaceWith(inp);
    _activeInlineInput = { inp, chip, pos, w, origVal: curVal };
    inp.oninput = () => {
      inp.style.width = `${Math.max(70, Math.min(220, inp.value.length * 10 + 28))}px`;
      if (inp.value === w.orig) delete ED.overrides[key];
      else ED.overrides[key] = inp.value;
      if ($('ed-ws-text')) $('ed-ws-text').value = inp.value;
      drawOverlay();
    };
    inp.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); ev.stopPropagation(); _closeInlineEdit({ commit: true }); }
      else if (ev.key === 'Tab') { ev.preventDefault(); ev.stopPropagation(); _closeInlineEdit({ commit: true, nextStep: ev.shiftKey ? -1 : 1 }); }
      else if (ev.key === 'Escape') {
        ev.preventDefault(); ev.stopPropagation();
        if (curVal === w.orig) delete ED.overrides[key];
        else ED.overrides[key] = curVal;
        _closeInlineEdit({ commit: false });
      }
    });
    inp.addEventListener('blur', () => {
      if (_activeInlineInput && _activeInlineInput.inp === inp) _closeInlineEdit({ commit: true });
    });
    inp.focus();
    inp.select();
  }
  window._openInlineWordEdit = openInlineWordEdit;

  const wordsBox = $('ed-words');
  if (wordsBox) {
    wordsBox.addEventListener('pointerdown', (ev) => {
      if (ev.target && ev.target.closest('.wchip-inline-input')) return;
      if (_activeInlineInput) _closeInlineEdit({ commit: true });
      const chip = ev.target && ev.target.closest('.wchip');
      if (!chip) return;
      ev.preventDefault();
      wordsBox.focus({ preventScroll: true });
      const pos = Number(chip.dataset.pos);
      const key = String(chip.dataset.i);
      const list = ED.words || [];
      if (!Number.isInteger(pos) || pos < 0 || pos >= list.length) return;
      if (ev.shiftKey && _lastAnchorPos >= 0) {
        const a = Math.min(_lastAnchorPos, pos), b = Math.max(_lastAnchorPos, pos);
        const changed = [];
        for (let k = a; k <= b; k++) {
          const idStr = String(list[k].i);
          window._bulkSelected.add(idStr);
          changed.push(idStr);
        }
        _syncBulkCounter();
        if (typeof window.patchWordChips === 'function') window.patchWordChips(changed);
        return;
      }
      if (_bulkMode || ev.ctrlKey || ev.metaKey) {
        const willAdd = !window._bulkSelected.has(key);
        _dragBulk = { anchor: pos, action: willAdd ? 'add' : 'remove', base: new Set(window._bulkSelected) };
        if (willAdd) window._bulkSelected.add(key);
        else window._bulkSelected.delete(key);
        _lastAnchorPos = pos;
        _syncBulkCounter();
        if (typeof window.patchWordChips === 'function') window.patchWordChips([key]);
        return;
      }
      _dragPending = { anchor: pos, key, wasActive: ED.selectedWordIdx != null && String(ED.selectedWordIdx) === key && window._bulkSelected.size === 0 };
      _lastAnchorPos = pos;
    });
    wordsBox.addEventListener('pointermove', (ev) => {
      if (!(ev.buttons & 1)) return;
      const elAt = document.elementFromPoint(ev.clientX, ev.clientY);
      const chip = elAt && elAt.closest && elAt.closest('.wchip');
      if (!chip || !wordsBox.contains(chip)) return;
      const pos = Number(chip.dataset.pos);
      if (!Number.isInteger(pos)) return;
      if (_dragPending && pos !== _dragPending.anchor) {
        _dragBulk = { anchor: _dragPending.anchor, action: 'add', base: new Set() };
        _dragPending = null;
      }
      if (_dragBulk) _applyDragRange(pos);
    });
    wordsBox.addEventListener('dblclick', (ev) => {
      const chip = ev.target && ev.target.closest('.wchip');
      if (!chip) return;
      const pos = Number(chip.dataset.pos);
      if (Number.isInteger(pos)) openInlineWordEdit(pos);
    });
    wordsBox.addEventListener('keydown', (ev) => {
      if (ev.target && ev.target.closest('.wchip-inline-input')) return;
      const list = ED.words || [];
      if (!list.length) return;
      let curPos = list.findIndex((x) => String(x.i) === String(ED.selectedWordIdx));
      if (curPos < 0) curPos = 0;
      if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') {
        ev.preventDefault();
        const nextPos = Math.max(0, Math.min(list.length - 1, curPos + (ev.key === 'ArrowRight' ? 1 : -1)));
        if (ev.shiftKey) {
          const a = Math.min(_lastAnchorPos >= 0 ? _lastAnchorPos : curPos, nextPos);
          const b = Math.max(_lastAnchorPos >= 0 ? _lastAnchorPos : curPos, nextPos);
          window._bulkSelected.clear();
          for (let k = a; k <= b; k++) window._bulkSelected.add(String(list[k].i));
          _syncBulkCounter();
          if (typeof window.patchWordChips === 'function') window.patchWordChips();
        } else {
          _clearBulkSelection();
          _lastAnchorPos = nextPos;
        }
        if (typeof window.selectWordByPos === 'function') window.selectWordByPos(nextPos, { seek: _wordSeekEnabled() });
        boxScrollActiveWord(wordsBox, nextPos);
      } else if (ev.key === 'Enter' || ev.key === 'F2') {
        ev.preventDefault();
        openInlineWordEdit(curPos);
      } else if (ev.key === 'Delete' || ev.key === 'Backspace') {
        ev.preventDefault();
        $('ed-ws-del-one')?.click();
      } else if (ev.key.toLowerCase() === 'b') {
        ev.preventDefault();
        $('ed-ws-break')?.click();
      } else if (ev.key === ' ') {
        ev.preventDefault();
        $('ed-play')?.click();
      } else if (ev.key === '1') {
        ev.preventDefault(); window._applyWordStyleBatch?.({ role: 'hero', color: undefined });
      } else if (ev.key === '2') {
        ev.preventDefault(); window._applyWordStyleBatch?.({ role: 'accent', color: undefined });
      } else if (ev.key === '3') {
        ev.preventDefault(); window._applyWordStyleBatch?.({ role: 'danger', color: undefined });
      } else if (ev.key === '0') {
        ev.preventDefault(); window._applyWordStyleBatch?.(null);
      }
    });
    window.addEventListener('pointerup', () => {
      if (_dragPending) {
        const pend = _dragPending;
        _dragPending = null;
        if (window._bulkSelected.size > 0) _clearBulkSelection();
        if (pend.wasActive) openInlineWordEdit(pend.anchor);
        else if (typeof window.selectWordByPos === 'function') window.selectWordByPos(pend.anchor, { seek: _wordSeekEnabled() });
      }
      _dragBulk = null;
    });
  }
  function boxScrollActiveWord(box, pos) {
    const ch = box && box.querySelector(`.wchip[data-pos="${pos}"]`);
    if (ch && typeof ch.scrollIntoView === 'function') ch.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  if ($('ed-word-search')) {
    $('ed-word-search').oninput = () => {
      const q = ($('ed-word-search').value || '').trim().toLowerCase();
      if (typeof window.patchWordChips === 'function') window.patchWordChips();
      const hits = q ? document.querySelectorAll('#ed-words .wchip.search-hit').length : 0;
      if ($('ed-word-search-info')) {
        $('ed-word-search-info').textContent = q ? (hits ? `${hits} kata cocok` : 'Tidak ada yang cocok') : '';
      }
    };
  }
  if ($('ed-word-replace-btn')) {
    $('ed-word-replace-btn').onclick = () => {
      const q = ($('ed-word-search')?.value || '').trim();
      const rep = ($('ed-word-replace')?.value ?? '');
      if (!q) return toast('Ketik kata yang ingin dicari di kotak 🔍 Cari kata dulu.', true);
      const qLow = q.toLowerCase();
      const list = ED.words || [];
      const changed = [];
      list.forEach((w) => {
        const key = String(w.i);
        const cur = ED.overrides[key] ?? w.orig;
        if (cur.toLowerCase().includes(qLow)) changed.push(key);
      });
      if (!changed.length) return toast(`Tidak ditemukan kata "${q}".`, true);
      _pushUndoSnapshot();
      const rx = new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
      list.forEach((w) => {
        const key = String(w.i);
        const cur = ED.overrides[key] ?? w.orig;
        if (cur.toLowerCase().includes(qLow)) {
          const next = cur.replace(rx, rep).trim();
          if (next === w.orig) delete ED.overrides[key];
          else ED.overrides[key] = next;
        }
      });
      markDirty();
      if (typeof window.patchWordChips === 'function') window.patchWordChips(changed);
      if (typeof window._syncWordStyleBar === 'function') window._syncWordStyleBar();
      drawOverlay();
      toast(`${changed.length} kata "${q}" diganti.`);
    };
  }
  if ($('ed-bulk-toggle')) {
    $('ed-bulk-toggle').onclick = () => {
      _bulkMode = !_bulkMode;
      _syncBulkCounter();
      toast(_bulkMode ? 'Mode Pilih Banyak aktif: klik atau seret melintasi kata (Shift+Klik untuk rentang).' : 'Mode Pilih Banyak dimatikan.');
    };
  }
  if ($('ed-bulk-sentence')) {
    $('ed-bulk-sentence').onclick = () => {
      const list = ED.words || [];
      if (!list.length) return;
      let pos = list.findIndex((x) => String(x.i) === String(ED.selectedWordIdx));
      if (pos < 0) pos = _lastAnchorPos >= 0 ? _lastAnchorPos : 0;
      let a = pos, b = pos;
      while (a > 0 && !/[.?!…]$/.test(list[a - 1].orig || '') && (list[a].s - list[a - 1].e) <= 0.65) a--;
      while (b + 1 < list.length && !/[.?!…]$/.test(list[b].orig || '') && (list[b + 1].s - list[b].e) <= 0.65) b++;
      const changed = [];
      for (let k = a; k <= b; k++) { const idStr = String(list[k].i); window._bulkSelected.add(idStr); changed.push(idStr); }
      _lastAnchorPos = b;
      _syncBulkCounter();
      if (typeof window.patchWordChips === 'function') window.patchWordChips(changed);
      toast(`${b - a + 1} kata dalam 1 kalimat dipilih.`);
    };
  }
  if ($('ed-bulk-all')) {
    $('ed-bulk-all').onclick = () => {
      (ED.words || []).forEach((w) => window._bulkSelected.add(String(w.i)));
      _syncBulkCounter();
      if (typeof window.patchWordChips === 'function') window.patchWordChips();
    };
  }
  if ($('ed-bulk-clear')) {
    $('ed-bulk-clear').onclick = () => { _clearBulkSelection(); };
  }
  if ($('ed-bulk-del')) {
    $('ed-bulk-del').onclick = () => {
      if (!window._bulkSelected.size) return toast('Pilih minimal 1 kata dulu.', true);
      _pushUndoSnapshot();
      const keys = [...window._bulkSelected];
      keys.forEach((k) => { ED.overrides[k] = ''; });
      window._bulkSelected.clear();
      _syncBulkCounter();
      markDirty();
      if (typeof window.patchWordChips === 'function') window.patchWordChips(keys);
      drawOverlay();
      toast(`${keys.length} kata dihapus sekaligus (tekan Ctrl+Z untuk Undo).`);
    };
  }
  if ($('ed-bulk-restore')) {
    $('ed-bulk-restore').onclick = () => {
      if (!window._bulkSelected.size) return toast('Pilih kata yang ingin dipulihkan.', true);
      _pushUndoSnapshot();
      const keys = [...window._bulkSelected];
      keys.forEach((k) => { delete ED.overrides[k]; });
      window._bulkSelected.clear();
      _syncBulkCounter();
      markDirty();
      if (typeof window.patchWordChips === 'function') window.patchWordChips(keys);
      drawOverlay();
      toast(`${keys.length} kata dipulihkan ke teks asli.`);
    };
  }
  function _bulkTagSpeaker(role) {
    if (!window._bulkSelected.size) return toast('Pilih minimal 1 kata dulu.', true);
    _pushUndoSnapshot();
    ED.wordSpeakers = ED.wordSpeakers || {};
    const keys = [...window._bulkSelected];
    keys.forEach((k) => { ED.wordSpeakers[k] = role; });
    if (!ED.speakerSubMode || ED.speakerSubMode === 'off') {
      ED.speakerSubMode = 'dual_style';
      if ($('ed-speaker-mode')) $('ed-speaker-mode').value = 'dual_style';
    }
    window._bulkSelected.clear();
    _syncBulkCounter();
    markDirty();
    if (typeof window.patchWordChips === 'function') window.patchWordChips();
    drawOverlay();
    toast(`${keys.length} kata ditandai sebagai ${role === 'game' ? 'Karakter Game' : 'Streamer'}.`);
  }
  if ($('ed-bulk-sp-streamer')) $('ed-bulk-sp-streamer').onclick = () => _bulkTagSpeaker('streamer');
  if ($('ed-bulk-sp-game')) $('ed-bulk-sp-game').onclick = () => _bulkTagSpeaker('game');

  // ---------- 15. Paket D2: Multi-Watermark 3 Slot & Ukuran Bebas 5%-150% ----------
  let _activeWmSlot = 1;
  function _getWmSlots() {
    const wm = (settingsCache && settingsCache.settings && settingsCache.settings.watermark) || {};
    if (!Array.isArray(wm.slots) || !wm.slots.length) {
      wm.slots = [
        { id: 1, enabled: true, x: wm.x ?? 0.94, y: wm.y ?? 0.04, size: wm.size ?? 0.18, opacity: wm.opacity ?? 0.85, has_image: Boolean(settingsCache?.settings?.watermark_image) },
        { id: 2, enabled: true, x: 0.06, y: 0.04, size: 0.18, opacity: 0.85, has_image: false },
        { id: 3, enabled: true, x: 0.50, y: 0.92, size: 0.22, opacity: 0.85, has_image: false },
      ];
    }
    return wm.slots;
  }
  function syncWmSlotUi() {
    const slots = _getWmSlots();
    const sl = slots.find((s) => Number(s.id) === _activeWmSlot) || slots[0];
    if ($('ewm-slot-lbl')) $('ewm-slot-lbl').textContent = String(_activeWmSlot);
    if ($('ewm-slot-on')) $('ewm-slot-on').checked = sl.enabled !== false;
    const pct = Math.round((sl.size ?? 0.18) * 100);
    if ($('ewm-size')) $('ewm-size').value = pct;
    if ($('ewm-size-num')) $('ewm-size-num').value = pct;
    if ($('ewm-op')) $('ewm-op').value = Math.round((sl.opacity ?? 0.85) * 100);
    if ($('ewm-del-slot')) $('ewm-del-slot').classList.toggle('hidden', !sl.has_image);
    if ($('ewm-prev')) {
      $('ewm-prev').classList.toggle('hidden', !sl.has_image);
      if (sl.has_image && _getBackendRef()) $('ewm-prev').src = `${media(`/settings/watermark-image?slot=${_activeWmSlot}`)}&r=${Date.now()}`;
    }
    document.querySelectorAll('#ewm-slot-tabs button').forEach((b) => {
      const id = Number(b.dataset.slot);
      const sObj = slots.find((x) => Number(x.id) === id);
      b.classList.toggle('on', id === _activeWmSlot);
      b.textContent = `Logo #${id}${sObj && sObj.has_image ? ' ✓' : ''}`;
    });
  }
  document.querySelectorAll('#ewm-slot-tabs button').forEach((b) => {
    b.onclick = () => { _activeWmSlot = Number(b.dataset.slot) || 1; syncWmSlotUi(); };
  });
  function _applyWmSizeChange(pct) {
    const clamped = Math.max(5, Math.min(150, Number(pct) || 18));
    if ($('ewm-size')) $('ewm-size').value = clamped;
    if ($('ewm-size-num')) $('ewm-size-num').value = clamped;
    const slots = _getWmSlots();
    const sl = slots.find((s) => Number(s.id) === _activeWmSlot);
    if (sl) sl.size = Number((clamped / 100).toFixed(3));
    if (_activeWmSlot === 1 && settingsCache?.settings?.watermark) settingsCache.settings.watermark.size = sl.size;
    drawOverlay();
  }
  if ($('ewm-size')) $('ewm-size').oninput = () => _applyWmSizeChange($('ewm-size').value);
  if ($('ewm-size-num')) $('ewm-size-num').oninput = () => _applyWmSizeChange($('ewm-size-num').value);
  if ($('ewm-op')) {
    $('ewm-op').oninput = () => {
      const sl = _getWmSlots().find((s) => Number(s.id) === _activeWmSlot);
      if (sl) sl.opacity = Number($('ewm-op').value) / 100;
      if (_activeWmSlot === 1 && settingsCache?.settings?.watermark) settingsCache.settings.watermark.opacity = sl.opacity;
      drawOverlay();
    };
  }
  if ($('ewm-slot-on')) {
    $('ewm-slot-on').onchange = () => {
      const sl = _getWmSlots().find((s) => Number(s.id) === _activeWmSlot);
      if (sl) sl.enabled = $('ewm-slot-on').checked;
      drawOverlay();
    };
  }
  if ($('ewm-file')) {
    $('ewm-file').onchange = async () => {
      const f = $('ewm-file').files && $('ewm-file').files[0];
      if (!f) return;
      try {
        toast(`Mengunggah Logo Watermark #${_activeWmSlot}…`);
        const dataUrl = await _readFileAsDataUrl(f);
        const r = await api('/settings/watermark-upload', { method: 'POST', body: { data_url: dataUrl, slot: _activeWmSlot } });
        if (settingsCache && settingsCache.settings) {
          settingsCache.settings.watermark = r.watermark;
          settingsCache.settings.watermark_image = r.watermark_image;
        }
        if ($('ewm-mode')) $('ewm-mode').value = 'image';
        syncWmSlotUi();
        drawOverlay();
        toast(`Watermark Slot #${_activeWmSlot} siap! Seret langsung di preview.`);
      } catch (e) { toast(e.message, true); }
      $('ewm-file').value = '';
    };
  }
  if ($('ewm-del-slot')) {
    $('ewm-del-slot').onclick = async () => {
      try {
        const r = await api(`/settings/watermark-image?slot=${_activeWmSlot}`, { method: 'DELETE' });
        if (settingsCache && settingsCache.settings) settingsCache.settings.watermark = r.watermark;
        syncWmSlotUi();
        drawOverlay();
        toast(`Watermark Slot #${_activeWmSlot} dihapus.`);
      } catch (e) { toast(e.message, true); }
    };
  }
  if ($('ewm-save')) {
    $('ewm-save').onclick = async () => {
      const wm = {
        ...(settingsCache?.settings?.watermark || {}),
        mode: $('ewm-mode')?.value || 'image',
        position: $('ewm-pos')?.value || 'custom',
        text: ($('ewm-text')?.value || '').trim(),
        slots: _getWmSlots().map(({ id, enabled, x, y, size, opacity }) => ({ id, enabled, x, y, size, opacity })),
      };
      const s1 = wm.slots.find((s) => s.id === 1);
      if (s1) Object.assign(wm, { x: s1.x, y: s1.y, size: s1.size, opacity: s1.opacity });
      try {
        const r = await api('/settings', { method: 'PUT', body: { watermark: wm } });
        settingsCache = r;
        syncWmSlotUi();
        drawOverlay();
        toast('Semua slot Watermark (1–3) tersimpan & diterapkan!');
      } catch (e) { toast(e.message, true); }
    };
  }

  // ---------- 16. Paket F: Quick-Start Banner, 3 Preset Pemula, & Setup Checklist ----------
  if ($('qs-banner')) {
    try {
      if (localStorage.getItem('klipku_qs_hidden') === '1') $('qs-banner').classList.add('hidden');
    } catch {}
  }
  if ($('qs-dismiss')) {
    $('qs-dismiss').onclick = () => {
      $('qs-banner')?.classList.add('hidden');
      try { localStorage.setItem('klipku_qs_hidden', '1'); } catch {}
    };
  }
  if ($('open-guide')) {
    $('open-guide').onclick = () => {
      show('create');
      $('qs-banner')?.classList.remove('hidden');
      try { localStorage.removeItem('klipku_qs_hidden'); } catch {}
      toast('Panduan cepat 3 langkah ditampilkan di atas.');
    };
  }
  document.querySelectorAll('#create-quick-presets [data-qpreset]').forEach((btn) => {
    btn.onclick = () => {
      const p = btn.dataset.qpreset;
      document.querySelectorAll('#create-quick-presets .preset-pill').forEach((b) => b.classList.toggle('on', b === btn));
      if (p === 'gaming') {
        document.querySelector('#format button[data-v="gaming916"]')?.click();
        document.querySelector('#create-clip-mode button[data-v="ai"]')?.click();
        // Audit §5: Pemisah CC Streamer vs Game bersifat opt-in eksperimental, tidak dipaksa aktif otomatis
        if ($('create-speaker-mode')) $('create-speaker-mode').value = 'off';
        if ($('create-sub-motion')) $('create-sub-motion').value = 'kacaunk_duo_alt';
        toast('Preset Gaming / Streamer aktif (Gaming 9:16 + Kacaunk Duo).');
      } else if (p === 'podcast') {
        document.querySelector('#format button[data-v="face916"]')?.click();
        document.querySelector('#create-clip-mode button[data-v="ai"]')?.click();
        if ($('create-speaker-mode')) $('create-speaker-mode').value = 'off';
        if ($('create-sub-motion')) $('create-sub-motion').value = 'kacaunk_duo_alt';
        toast('Preset Podcast / Talkshow aktif (Face 9:16 + Ikuti Wajah + Kacaunk Duo).');
      } else if (p === 'manual') {
        document.querySelector('#create-clip-mode button[data-v="manual"]')?.click();
        toast('Mode Potong Manual aktif — masukkan timestamp Mulai & Akhir di blok 4.');
      }
    };
  });

  // Prompt example chips di blok 4 (+ Buat Klip)
  document.querySelectorAll('#prompt-chips [data-pchip]').forEach((btn) => {
    btn.onclick = () => {
      if ($('prompt')) {
        $('prompt').value = btn.dataset.pchip;
        $('prompt').focus();
        toast('Contoh prompt AI diisikan — silakan sesuaikan bebas!');
      }
    };
  });
  if ($('create-clip-style')) {
    $('create-clip-style').onchange = () => {
      const v = $('create-clip-style').value;
      if ($('compile-mode')) $('compile-mode').checked = v === 'compile';
      if ($('compile-hint')) {
        $('compile-hint').textContent = v === 'jump_cut'
          ? 'Smart Jump-Cut: AI memilih 2–5 scene terkuat per klip (boleh loncat jeda) dan menyambungnya dengan transisi pilihanmu.'
          : (v === 'compile' ? 'Mode Kompilasi: AI gabungkan banyak momen terbaik sepanjang video menjadi 1 klip utuh.' : 'Kosongkan prompt untuk cari momen viral otomatis, atau ketik perintah spesifik ke AI.');
      }
    };
  }

  function syncSetupReadiness(st) {
    if (!st) return;
    const keysObj = (settingsCache && settingsCache.keys) || {};
    const anyKey = Object.values(keysObj).some(Boolean);
    const offlineOk = Boolean(st.models && st.models.offline_llm && st.models.offline_llm.state === 'ready');
    const aiOk = anyKey || offlineOk;
    const trOk = Boolean(st.yt_vtt_fast) || Object.values(st.whisper || {}).some((w) => w && w.installed) || Boolean(keysObj.groq);
    const vidOk = Boolean(st.models && st.models.yunet_face && st.models.yunet_face.state === 'ready');
    const setChip = (id, ok, txtOk, txtWarn) => {
      const n = $(id);
      if (!n) return;
      n.className = `rd-chip ${ok ? 'ok' : 'warn'}`;
      n.textContent = ok ? `✅ ${txtOk}` : `⚠️ ${txtWarn}`;
    };
    setChip('rd-chk-ai', aiOk, '1. Mesin AI Siap', '1. Mesin AI: Isi 1 API Key / AI Offline');
    setChip('rd-chk-tr', trOk, '2. Transkrip Siap', '2. Transkrip: Aktifkan VTT / Whisper');
    setChip('rd-chk-vid', vidOk, '3. Video & Face Track Siap', '3. Cek Tes Mesin');
  }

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
      overrides: ED.overrides || {},
      wordSpeakers: ED.wordSpeakers || {},
      speakerSubMode: ED.speakerSubMode || 'off',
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
      if (s.overrides) ED.overrides = s.overrides;
      if (s.wordSpeakers) ED.wordSpeakers = s.wordSpeakers;
      if (s.speakerSubMode) ED.speakerSubMode = s.speakerSubMode;
      ED.gamingCrop = s.gamingCrop || {};
      ED.outroOn = Boolean(s.outroOn);
      if (s.peak != null) ED.peak = s.peak;
      syncSubPosSliders();
      if ($('ed-speaker-mode')) $('ed-speaker-mode').value = ED.speakerSubMode || 'off';
      if ($('ed-outro-on')) $('ed-outro-on').checked = ED.outroOn;
      if ($('ed-peak-ts') && ED.peak != null) $('ed-peak-ts').value = fmtDur(ED.peak);
      renderWords();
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
  async function _checkDraftRecovery() {
    const k = _draftKey();
    if (!k) return;
    try {
      const saved = localStorage.getItem(k);
      const cur = _captureEdState();
      if (saved && cur && saved !== cur) {
        if (await window.uiConfirm('Ditemukan draf editan yang belum tersimpan dari sesi sebelumnya. Pulihkan draf ini?', { title: 'Pulihkan Draf Editan?', okText: 'Pulihkan' })) {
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
