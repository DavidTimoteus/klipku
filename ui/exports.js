const exportStatus = { queued: 'Menunggu', running: 'Sedang render', done: 'Selesai', failed: 'Gagal', cancelled: 'Dibatalkan' };
let exportTimer;
let exportRequest = 0;

function initExports(clip) {
  clearTimeout(exportTimer);
  $('export-list').replaceChildren();
  function choices(id, options, selected) {
    $(id).replaceChildren(...Object.entries(options).map(([value, label]) =>
      el('label', {}, el('input', { type: 'checkbox', value, checked: selected === value }), label, ' ')));
  }
  choices('export-formats', FORMAT_LABEL, clip.format);
  choices('export-resolutions', { '720p': '720p', '1080p': '1080p', '2k': '2K', '4k': '4K' }, clip.resolution);
  refreshExports(clip.id);
}

async function refreshExports(cid) {
  if (ED.clip?.id !== cid || !$('view-editor').classList.contains('on')) return;
  const request = ++exportRequest;
  clearTimeout(exportTimer);
  try {
    const jobs = await api(`/clips/${cid}/exports`);
    if (request !== exportRequest || ED.clip?.id !== cid || !$('view-editor').classList.contains('on')) return;
    $('export-list').replaceChildren(...jobs.map(job => {
      const action = ['queued', 'running'].includes(job.status) ? 'cancel' : 'retry';
      const button = job.status === 'done'
        ? el('a', { href: media(`/exports/${job.id}/download`), download: '', class: 'ghost sm' }, 'Unduh MP4')
        : el('button', { class: 'ghost sm', onclick: async () => {
          try { await api(`/exports/${job.id}/${action}`, { method: 'POST' }); }
          catch (e) { toast(e.message, true); }
          refreshExports(cid);
        } }, action === 'cancel' ? 'Batalkan' : 'Coba lagi');
      return el('div', {}, `${FORMAT_LABEL[job.format]} · ${job.resolution} · ${job.revision.slice(0, 8)} · ${exportStatus[job.status]} `,
        job.error || '', button);
    }));
    if (jobs.some(job => ['queued', 'running'].includes(job.status))) {
      exportTimer = setTimeout(() => refreshExports(cid), 1200);
    }
  } catch (e) {
    if (request !== exportRequest || ED.clip?.id !== cid || !$('view-editor').classList.contains('on')) return;
    toast(e.message, true);
    exportTimer = setTimeout(() => refreshExports(cid), 5000);
  }
}

$('export-submit').onclick = async () => {
  const choices = id => Array.from($(id).querySelectorAll('input:checked'), e => e.value);
  const variants = choices('export-formats').flatMap(format =>
    choices('export-resolutions').map(resolution => ({ format, resolution })));
  if (!variants.length) return toast('Pilih format dan resolusi.', true);
  const cid = ED.clip.id;
  $('export-submit').disabled = true;
  try {
    if (!await edSave(null)) return;
    await api(`/clips/${cid}/exports`, { method: 'POST', body: { variants } });
    await refreshExports(cid);
  } catch (e) { toast(e.message, true); }
  finally { $('export-submit').disabled = false; }
};
