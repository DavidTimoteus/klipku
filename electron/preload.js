const { contextBridge, ipcRenderer, webUtils } = require('electron');

contextBridge.exposeInMainWorld('klipku', {
  backendInfo: () => ipcRenderer.invoke('backend:info'),
  backendLog: () => ipcRenderer.invoke('backend:log'),
  onBackendRestarted: (cb) => {
    if (typeof cb !== 'function') return () => {};
    const handler = (_e, info) => cb(info);
    ipcRenderer.on('backend:restarted', handler);
    return () => ipcRenderer.removeListener('backend:restarted', handler);
  },
  openPath: (p) => ipcRenderer.invoke('shell:openPath', p),
  showItem: (p) => ipcRenderer.invoke('shell:showItem', p),
  openExternal: (url) => ipcRenderer.invoke('shell:openExternal', url),
  pickVideo: () => ipcRenderer.invoke('dialog:pickVideo'),
  pickFolder: () => ipcRenderer.invoke('dialog:pickFolder'),
  pickImage: () => ipcRenderer.invoke('dialog:pickImage'),
  relaunch: () => ipcRenderer.invoke('app:relaunch'),
  installUpdate: (p) => ipcRenderer.invoke('app:installUpdate', p),
  focusWindow: () => ipcRenderer.invoke('win:focus'),
  // path asli file yang di-drag ke jendela (Electron 32+)
  pathForFile: (file) => webUtils.getPathForFile(file),
});
