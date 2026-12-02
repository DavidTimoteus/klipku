// Klipku - proses utama Electron (Hardened P0: sandbox, exact-port firewall, IPC allowlist, process-tree stop).
const { app, BrowserWindow, ipcMain, shell, dialog, session } = require('electron');
const { spawn, execFile } = require('child_process');
const crypto = require('crypto');
const net = require('net');
const path = require('path');
const fs = require('fs');
const { validateSafeOpenPath, isAllowedLoopbackUrl, isTrustedSenderUrl } = require('./ipc_guard');

function loadVersion() {
  for (const rel of ['../version.json', '../package.json']) {
    try {
      const data = JSON.parse(fs.readFileSync(path.join(__dirname, rel), 'utf-8'));
      if (data && data.version) return String(data.version);
    } catch { /* fallback */ }
  }
  return '5.0.0-preview.1';
}

const SHELL_VERSION = loadVersion();

let backend = null;
let backendInfo = null;
let activeBackendPort = 0;
let lastLog = [];
let mainWin = null;
let activePatchDir = null;
let customAllowedDirs = new Set();
let firewallInstalled = false;

function verTuple(v) {
  const nums = String(v || '').replace(/^[vV]/, '').match(/\d+/g);
  return nums ? nums.slice(0, 4).map(Number) : [0];
}

function cmpVer(a, b) {
  const pa = verTuple(a);
  const pb = verTuple(b);
  const n = Math.max(pa.length, pb.length);
  for (let i = 0; i < n; i += 1) {
    const da = pa[i] || 0;
    const db = pb[i] || 0;
    if (da !== db) return da > db ? 1 : -1;
  }
  return 0;
}

function engineDir() {
  return app.isPackaged
    ? path.join(process.resourcesPath, 'engine')
    : path.join(__dirname, '..', 'engine');
}

function patchRoot() {
  return path.join(app.getPath('appData'), 'Klipku', 'patch');
}

function clearPatchPointer() {
  try { fs.unlinkSync(path.join(patchRoot(), 'current.json')); } catch { /* abaikan */ }
}

function resolveActivePatch() {
  const root = path.resolve(patchRoot());
  const curFile = path.join(root, 'current.json');
  if (!fs.existsSync(curFile)) return null;
  try {
    const meta = JSON.parse(fs.readFileSync(curFile, 'utf-8'));
    const ver = String(meta.version || '').trim();
    const minShell = String(meta.min_shell_version || '1.5.0').trim();
    const dirName = String(meta.dir || '').trim();
    if (!ver || !dirName || dirName.includes('..') || dirName.includes('/') || dirName.includes('\\')) {
      clearPatchPointer();
      return null;
    }
    if (cmpVer(ver, SHELL_VERSION) <= 0 || cmpVer(SHELL_VERSION, minShell) < 0) {
      clearPatchPointer();
      return null;
    }
    const dir = path.resolve(path.join(root, dirName));
    const rel = path.relative(root, dir);
    if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) {
      clearPatchPointer();
      return null;
    }
    const server = path.join(dir, 'backend', 'server.py');
    const ui = path.join(dir, 'ui', 'index.html');
    if (!fs.existsSync(server) || !fs.existsSync(ui)) {
      clearPatchPointer();
      return null;
    }
    return { version: ver, dir, server, ui };
  } catch {
    clearPatchPointer();
    return null;
  }
}

function pythonBin() {
  const eng = engineDir();
  const candidates = [
    path.join(eng, 'python', 'python.exe'),
    path.join(eng, 'python', 'bin', 'python3'),
    path.join(eng, 'python', 'bin', 'python'),
  ];
  return candidates.find((p) => fs.existsSync(p)) || candidates[0];
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

function log(line) {
  lastLog.push(line);
  if (lastLog.length > 200) lastLog = lastLog.slice(-200);
}

function allowedOpenRoots() {
  const roots = [
    path.join(app.getPath('appData'), 'Klipku'),
    path.join(app.getPath('videos'), 'Klipku'),
    ...customAllowedDirs,
  ];
  return roots.filter(Boolean);
}

function assertTrustedSender(event) {
  const url = event && event.senderFrame ? event.senderFrame.url : '';
  if (!isTrustedSenderUrl(url)) {
    throw new Error('Permintaan IPC dari origin tidak tepercaya ditolak.');
  }
}

function installNetworkFirewall() {
  if (firewallInstalled) return;
  firewallInstalled = true;
  const ses = session.defaultSession;
  // Blokir semua permintaan HTTP/HTTPS renderer ke host eksternal atau port loopback selain backend aktif
  ses.webRequest.onBeforeRequest({ urls: ['http://*/*', 'https://*/*', 'ws://*/*', 'wss://*/*'] }, (details, callback) => {
    const ok = activeBackendPort > 0 && isAllowedLoopbackUrl(details.url, activeBackendPort);
    callback({ cancel: !ok });
  });
  // Injeksi CSP exact-port pada header respons HTTP lokal
  ses.webRequest.onHeadersReceived((details, callback) => {
    const headers = { ...(details.responseHeaders || {}) };
    if (activeBackendPort > 0) {
      const origin = `http://127.0.0.1:${activeBackendPort}`;
      headers['Content-Security-Policy'] = [
        `default-src 'self'; connect-src 'self' ${origin}; img-src 'self' data: blob: ${origin}; ` +
        `media-src 'self' blob: ${origin}; font-src 'self' ${origin}; style-src 'self' 'unsafe-inline'; script-src 'self'`,
      ];
    }
    callback({ responseHeaders: headers });
  });
}

async function startBackend(patch = null, attempt = 0) {
  const eng = engineDir();
  const py = pythonBin();
  const server = patch ? patch.server : path.join(eng, 'backend', 'server.py');
  if (!fs.existsSync(py)) throw new Error(`Python tidak ditemukan: ${py}`);
  if (!fs.existsSync(server)) throw new Error(`Server backend tidak ditemukan: ${server}`);

  const port = await freePort();
  const token = crypto.randomBytes(24).toString('hex');
  const dataDir = path.join(app.getPath('appData'), 'Klipku');
  const outDir = path.join(app.getPath('videos'), 'Klipku');
  fs.mkdirSync(dataDir, { recursive: true });

  activePatchDir = patch ? patch.dir : null;
  activeBackendPort = port;
  const startedAt = Date.now();
  const proc = spawn(py, [server, '--port', String(port)], {
    cwd: path.dirname(server),
    windowsHide: true,
    env: {
      ...process.env,
      KLIPKU_TOKEN: token,
      KLIPKU_ENGINE: eng,
      KLIPKU_DATA: dataDir,
      KLIPKU_OUTPUT: outDir,
      KLIPKU_SHELL_VERSION: SHELL_VERSION,
      PYTHONUTF8: '1',
      PYTHONDONTWRITEBYTECODE: '1',
    },
  });
  backend = proc;
  proc.stdout.on('data', (d) => log(d.toString()));
  proc.stderr.on('data', (d) => log(d.toString()));
  proc.on('exit', (code) => {
    log(`[backend keluar, kode ${code}]\n`);
    const fastCrash = backend === proc && code && Date.now() - startedAt < 5000;
    if (fastCrash && patch) {
      log(`[rollback] patch v${patch.version} gagal dijalankan, kembali ke versi bawaan v${SHELL_VERSION}\n`);
      clearPatchPointer();
      startBackend(null, 0)
        .then((info) => {
          if (mainWin && !mainWin.isDestroyed()) {
            mainWin.webContents.send('backend:restarted', info);
            mainWin.loadFile(path.join(__dirname, '..', 'ui', 'index.html'));
          }
        })
        .catch((err) => log(`[rollback gagal] ${err.message}\n`));
    } else if (fastCrash && attempt < 2) {
      // Mitigasi port TOCTOU: coba port baru otomatis hingga 2x
      log(`[retry] backend gagal bind port ${port}, mencoba port baru (${attempt + 1}/2)\n`);
      startBackend(null, attempt + 1)
        .then((info) => {
          if (mainWin && !mainWin.isDestroyed()) {
            mainWin.webContents.send('backend:restarted', info);
          }
        })
        .catch((err) => log(`[retry gagal] ${err.message}\n`));
    }
  });

  backendInfo = { url: `http://127.0.0.1:${port}`, token };
  return backendInfo;
}

function stopBackend() {
  if (!backend) return;
  const p = backend;
  backend = null;
  if (p.killed || !p.pid) return;
  if (process.platform === 'win32') {
    try {
      execFile('taskkill', ['/PID', String(p.pid), '/T', '/F'], { windowsHide: true }, () => {});
    } catch {
      try { p.kill(); } catch { /* abaikan */ }
    }
  } else {
    try { p.kill('SIGTERM'); } catch { /* abaikan */ }
  }
}

function createWindow(patch = null) {
  const uiFile = patch ? patch.ui : path.join(__dirname, '..', 'ui', 'index.html');
  const iconFile = patch && fs.existsSync(path.join(patch.dir, 'ui', 'assets', 'icon-64.png'))
    ? path.join(patch.dir, 'ui', 'assets', 'icon-64.png')
    : path.join(__dirname, '..', 'ui', 'assets', 'icon-64.png');
  const win = new BrowserWindow({
    width: 1100,
    height: 760,
    title: 'Klipku',
    backgroundColor: '#070b12',
    icon: iconFile,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  mainWin = win;
  win.setMenuBarVisibility(false);
  // Cegah navigasi sembarang & window.open() baru dari renderer
  win.webContents.on('will-navigate', (e, targetUrl) => {
    if (!isTrustedSenderUrl(targetUrl)) e.preventDefault();
  });
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  win.loadFile(uiFile);
}

ipcMain.handle('backend:info', (e) => {
  assertTrustedSender(e);
  return backendInfo;
});
ipcMain.handle('backend:log', (e) => {
  assertTrustedSender(e);
  return lastLog.join('');
});
ipcMain.handle('win:focus', (e) => {
  assertTrustedSender(e);
  if (mainWin && !mainWin.isDestroyed()) {
    try { mainWin.focus(); } catch {}
    try { mainWin.webContents.focus(); } catch {}
  }
  return { ok: true };
});
ipcMain.handle('shell:openPath', (e, p) => {
  assertTrustedSender(e);
  const check = validateSafeOpenPath(p, allowedOpenRoots(), { allowAnyDir: true });
  if (!check.ok) throw new Error(check.reason);
  return shell.openPath(check.path);
});
ipcMain.handle('shell:showItem', (e, p) => {
  assertTrustedSender(e);
  const check = validateSafeOpenPath(p, allowedOpenRoots(), { allowAnyDir: true });
  if (!check.ok) throw new Error(check.reason);
  return shell.showItemInFolder(check.path);
});
ipcMain.handle('shell:openExternal', (e, url) => {
  assertTrustedSender(e);
  if (/^https:\/\//.test(String(url || ''))) return shell.openExternal(url);
  throw new Error('Hanya URL https:// yang diizinkan.');
});
ipcMain.handle('dialog:pickVideo', async (e) => {
  assertTrustedSender(e);
  const r = await dialog.showOpenDialog({
    properties: ['openFile'],
    filters: [{ name: 'Video', extensions: ['mp4', 'mov', 'mkv', 'webm', 'm4v', 'avi'] }],
  });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('dialog:pickImage', async (e) => {
  assertTrustedSender(e);
  const r = await dialog.showOpenDialog({
    properties: ['openFile'],
    filters: [{ name: 'Gambar', extensions: ['png', 'jpg', 'jpeg', 'webp'] }],
  });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle('app:relaunch', (e) => {
  assertTrustedSender(e);
  stopBackend();
  app.relaunch();
  app.exit(0);
});
ipcMain.handle('app:installUpdate', (e, installerPath) => {
  assertTrustedSender(e);
  const updatesDir = path.resolve(path.join(app.getPath('appData'), 'Klipku', 'updates'));
  const target = path.resolve(String(installerPath || ''));
  const rel = path.relative(updatesDir, target);
  const isWin = process.platform === 'win32';
  const allowed = isWin ? ['.exe'] : ['.dmg', '.zip'];
  const validExt = allowed.some((ext) => target.toLowerCase().endsWith(ext));
  if (!rel || rel.startsWith('..') || path.isAbsolute(rel) || !validExt || !fs.existsSync(target)) {
    throw new Error('File installer update tidak valid.');
  }
  stopBackend();
  setTimeout(async () => {
    if (isWin) {
      const child = spawn(target, [], { detached: true, stdio: 'ignore' });
      child.unref();
    } else {
      await shell.openPath(target).catch(() => {});
    }
    app.exit(0);
  }, 250);
  return { ok: true };
});
ipcMain.handle('dialog:pickFolder', async (e) => {
  assertTrustedSender(e);
  const r = await dialog.showOpenDialog({ properties: ['openDirectory', 'createDirectory'] });
  if (!r.canceled && r.filePaths[0]) {
    customAllowedDirs.add(path.resolve(r.filePaths[0]));
  }
  return r.canceled ? null : r.filePaths[0];
});

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.whenReady().then(async () => {
    installNetworkFirewall();
    const patch = resolveActivePatch();
    try {
      await startBackend(patch);
    } catch (err) {
      log(`[gagal start backend] ${err.message}\n`);
      if (patch) {
        clearPatchPointer();
        try { await startBackend(null); } catch (e2) { log(`[gagal fallback] ${e2.message}\n`); }
      }
    }
    createWindow(activePatchDir ? patch : null);
  });
  app.on('window-all-closed', () => {
    stopBackend();
    app.quit();
  });
  app.on('before-quit', stopBackend);
}
