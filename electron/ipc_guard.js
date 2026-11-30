// Guard murni untuk IPC path allowlist & loopback port firewall (dapat diuji unit test langsung).
const fs = require('fs');
const path = require('path');

const SAFE_FILE_EXTS = new Set([
  '.mp4', '.mov', '.mkv', '.webm', '.m4v', '.avi',
  '.png', '.jpg', '.jpeg', '.webp', '.gif',
  '.srt', '.ass', '.vtt', '.txt', '.json', '.log', '.md',
]);

const FORBIDDEN_EXTS = new Set([
  '.exe', '.bat', '.cmd', '.ps1', '.psm1', '.vbs', '.vbe',
  '.js', '.jse', '.wsf', '.wsh', '.msi', '.msp', '.scr',
  '.com', '.pif', '.hta', '.lnk', '.cpl', '.dll', '.reg', '.sh',
]);

function _resolveSafe(p) {
  const abs = path.resolve(String(p || ''));
  try {
    return fs.realpathSync(abs);
  } catch {
    return abs;
  }
}

function isSubpath(parentDir, targetPath) {
  if (!parentDir || !targetPath) return false;
  const root = _resolveSafe(parentDir);
  const tgt = _resolveSafe(targetPath);
  const rel = path.relative(root, tgt);
  if (rel === '') return true;
  return !rel.startsWith('..') && !path.isAbsolute(rel);
}

function validateSafeOpenPath(rawPath, allowedRoots, { allowAnyDir = false } = {}) {
  const s = String(rawPath || '').trim();
  if (!s || s.includes('\0')) {
    return { ok: false, reason: 'Path kosong atau mengandung karakter null.' };
  }
  const resolved = _resolveSafe(s);
  const inAllowed = (allowedRoots || []).some((root) => isSubpath(root, resolved));
  if (!inAllowed) {
    return { ok: false, reason: 'Path berada di luar direktori output/data Klipku yang diizinkan.' };
  }
  let stat = null;
  try {
    stat = fs.statSync(resolved);
  } catch {
    return { ok: false, reason: 'File atau folder tidak ditemukan.' };
  }
  if (stat.isDirectory()) {
    return allowAnyDir || inAllowed ? { ok: true, path: resolved } : { ok: false, reason: 'Folder ditolak.' };
  }
  const ext = path.extname(resolved).toLowerCase();
  if (FORBIDDEN_EXTS.has(ext) || !SAFE_FILE_EXTS.has(ext)) {
    return { ok: false, reason: `Ekstensi file tidak diizinkan dibuka lewat shell: ${ext || '(tanpa ekstensi)'}` };
  }
  return { ok: true, path: resolved };
}

function isAllowedLoopbackUrl(rawUrl, activePort) {
  try {
    const u = new URL(String(rawUrl || ''));
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return true;
    const host = (u.hostname || '').toLowerCase();
    const isLoopback = host === '127.0.0.1' || host === 'localhost' || host === '[::1]' || host === '::1';
    if (!isLoopback) return false;
    return Number(u.port) === Number(activePort);
  } catch {
    return false;
  }
}

function isTrustedSenderUrl(rawUrl) {
  try {
    const u = new URL(String(rawUrl || ''));
    return u.protocol === 'file:';
  } catch {
    return false;
  }
}

module.exports = {
  SAFE_FILE_EXTS,
  FORBIDDEN_EXTS,
  isSubpath,
  validateSafeOpenPath,
  isAllowedLoopbackUrl,
  isTrustedSenderUrl,
};
